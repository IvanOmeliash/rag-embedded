"""`docsqa ingest` — parse the corpus, chunk per strategy, dedup, write data/chunks/<strategy>/.

Outputs are deterministic: running ingest twice produces byte-identical chunks.jsonl.
Expected failures (missing corpus, missing manifest, bad config) print a short message
to stderr and return 1 — no tracebacks.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from docsqa.config import (
    ResolvedChunking,
    load_corpus_config,
    load_default_config,
    load_target_substitutions,
    resolve_chunking,
)
from docsqa.corpus.chunking import chunk_corpus
from docsqa.corpus.inline import discover_chip_roles
from docsqa.corpus.rst import PARSER_VERSION, load_text, parse_file

MANIFEST_NAME = "MANIFEST.json"


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def iter_corpus_rst(corpus_root: Path, sparse_paths: list[str]):
    """Yield (path, rel) for every .rst under the sparse paths, sorted. Orphan .inc are
    reached via include expansion only (decision 13)."""
    for sparse in sorted(sparse_paths):
        base = corpus_root / sparse
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.rst")):
            yield p, p.relative_to(corpus_root).as_posix()


def parse_corpus(corpus_root: Path, sparse_paths: list[str], mapping: dict[str, str]):
    """Parse every in-scope .rst with a corpus-wide chip-role set."""
    files = list(iter_corpus_rst(corpus_root, sparse_paths))
    roles: set[str] = set()
    for p, _rel in files:
        roles |= discover_chip_roles([load_text(p)])
        for inc in p.parent.rglob("*.inc"):
            roles |= discover_chip_roles([load_text(inc)])
    docs = []
    for p, rel in files:
        docs.append(
            parse_file(p, file_rel=rel, corpus_root=corpus_root, mapping=mapping, chip_roles=roles)
        )
    return docs


def _tokens_stats(chunks) -> dict:
    toks = sorted(c.tokens for c in chunks)
    if not toks:
        return {"min": 0, "p50": 0, "p95": 0, "max": 0}

    def pct(q: float) -> int:
        return toks[min(len(toks) - 1, int(q * len(toks)))]

    return {"min": toks[0], "p50": pct(0.50), "p95": pct(0.95), "max": toks[-1]}


def run_ingest(
    corpus_config_path: Path | str = "config/corpus.yaml",
    default_config_path: Path | str = "config/default.yaml",
    substitutions_path: Path | str = "config/target_substitutions.yaml",
    out_root: Path | str = "data/chunks",
    corpus_root: Path | str | None = None,
    strategies: list[str] | None = None,
) -> int:
    """Run ingest. Returns process exit code (0 ok, 1 expected failure)."""
    corpus_config_path = Path(corpus_config_path)
    try:
        corpus_cfg = load_corpus_config(corpus_config_path)
        default_cfg = load_default_config(default_config_path)
        mapping = load_target_substitutions(substitutions_path).mapping
    except Exception as exc:
        _err(f"cannot load config: {exc}")
        return 1
    if corpus_root is None:
        corpus_root = corpus_config_path.resolve().parent.parent / "corpus" / "esp-idf"
    corpus_root = Path(corpus_root)
    if not (corpus_root / ".git").is_dir():
        _err(f"corpus missing at {corpus_root} — run `docsqa fetch` first")
        return 1
    manifest_path = corpus_root.parent / MANIFEST_NAME
    if not manifest_path.is_file():
        _err(f"{manifest_path} missing — run `docsqa fetch` first")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    strategies = list(strategies) if strategies else [None]
    out_root = Path(out_root)
    docs = parse_corpus(corpus_root, corpus_cfg.sparse_paths, mapping)
    print(f"parsed {len(docs)} files from {corpus_root}")

    for strategy in strategies:
        try:
            base = default_cfg.chunking.model_copy(
                update={"strategy": strategy} if strategy else {}
            )
            cfg: ResolvedChunking = resolve_chunking(base)
        except Exception as exc:
            _err(f"bad chunking config: {exc}")
            return 1
        try:
            chunks, stats = chunk_corpus(docs, cfg)
        except ValueError as exc:
            _err(f"chunking failed: {exc}")
            return 1
        tstats = _tokens_stats(chunks)
        strat_dir = out_root / cfg.strategy
        strat_dir.mkdir(parents=True, exist_ok=True)
        lines = "".join(
            json.dumps(c.to_json(), sort_keys=True, ensure_ascii=False) + "\n" for c in chunks
        )
        (strat_dir / "chunks.jsonl").write_bytes(lines.encode("utf-8"))
        meta = {
            "parser_version": PARSER_VERSION,
            "corpus": {
                "repo_url": manifest.get("repo_url"),
                "tag": manifest.get("tag"),
                "commit": manifest.get("commit"),
            },
            "chunking_config_sha256": hashlib.sha256(
                json.dumps(cfg.model_dump(), sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "strategy": cfg.strategy,
            "chunking": cfg.model_dump(),
            "stats": {**stats, "tokens": tstats},
        }
        (strat_dir / "meta.json").write_text(
            json.dumps(meta, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(
            f"[{cfg.strategy}] chunks {stats['chunks_before_dedup']} -> "
            f"{stats['chunks_after_dedup']}"
            f" (dedup merged {stats['duplicates_merged']}),"
            f" chars {stats['chars_before_dedup']} -> {stats['chars_after_dedup']},"
            f" tokens max={tstats['max']} -> {strat_dir / 'chunks.jsonl'}"
        )
    return 0
