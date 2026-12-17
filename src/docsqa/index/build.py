"""`docsqa index` — embed chunks, build the Chroma collection and the BM25 index.

Reads data/chunks/<strategy>/{chunks.jsonl,meta.json} (clean error if missing ->
run `docsqa ingest`), embeds chunk `text` with the configured embedder + SQLite cache,
writes:
  data/index/chroma/                         persistent Chroma client (decision 19)
  data/index/bm25/<strategy>/index.json      stdlib BM25 over chunk text (decision 20)
  data/index/<embedder>__<strategy>/meta.json  build metadata (techContext.md run record)

Expected failures (missing chunks/manifest, Ollama down, model missing, overlong input)
print a one-line message to stderr and return 1 — no tracebacks.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from docsqa.config import load_default_config
from docsqa.index.bm25 import BM25Index
from docsqa.index.chroma_store import ChromaStore, collection_name
from docsqa.index.embed_cache import EmbedCache
from docsqa.index.embedder import Embedder, OllamaEmbedder
from docsqa.llm import OllamaClient, OllamaError

# measured ms/chunk from Stage 3a calibration (docs/stage3-retrieval.md), used only by
# `docsqa index --dry-run` for the time estimate
MEASURED_MS_PER_CHUNK = {"bge-m3": 658.0, "nomic-embed-text": 292.0}


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def load_chunks(chunks_root: Path, strategy: str) -> tuple[list[dict], dict]:
    strat_dir = chunks_root / strategy
    chunks_path = strat_dir / "chunks.jsonl"
    meta_path = strat_dir / "meta.json"
    if not chunks_path.is_file() or not meta_path.is_file():
        raise FileNotFoundError(
            f"{strat_dir} is missing chunks.jsonl/meta.json — "
            f"run `docsqa ingest --chunking {strategy}` first"
        )
    chunks = [
        json.loads(line) for line in chunks_path.read_text(encoding="utf-8").splitlines() if line
    ]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    return chunks, meta


def run_index_dry_run(
    embedder_name: str,
    strategy: str,
    default_config_path: Path | str = "config/default.yaml",
    chunks_root: Path | str = "data/chunks",
    cache_path: Path | str = "data/embed_cache.sqlite",
    model_digest: str | None = None,  # tests inject a digest; None -> read from Ollama
) -> int:
    """`docsqa index --dry-run`: count cache hits/misses for the given embedder+chunking
    using the SAME cache_key function and doc prefix as the real indexing, print the
    estimated embedding time from measured ms/chunk, and write NOTHING."""
    try:
        cfg = load_default_config(default_config_path)
    except Exception as exc:
        _err(f"cannot load config: {exc}")
        return 1
    if embedder_name not in cfg.embedders:
        _err(f"unknown embedder {embedder_name!r} — known: {sorted(cfg.embedders)}")
        return 1
    entry = cfg.embedders[embedder_name]
    try:
        chunks, _meta = load_chunks(Path(chunks_root), strategy)
    except FileNotFoundError as exc:
        _err(str(exc))
        return 1
    if model_digest is None:
        client = OllamaClient(cfg.ollama_host)
        try:
            model_digest = client.model_info(embedder_name).digest
        except OllamaError as exc:
            _err(str(exc))
            return 1
    cache_path = Path(cache_path)
    cache = EmbedCache(cache_path) if cache_path.is_file() else None
    prefix = entry.doc_prefix  # same prefix embed_documents uses (decision 18)
    hits = misses = 0
    for c in chunks:
        # EmbedCache.lookup uses the same cache_key(model_digest, prefix, text) as the real run
        if cache is not None and cache.lookup(model_digest, prefix, c["text"]) is not None:
            hits += 1
        else:
            misses += 1
    if cache is not None:
        cache.close()
    ms = MEASURED_MS_PER_CHUNK.get(embedder_name)
    if ms is None:
        _err(
            f"no measured ms/chunk for embedder {embedder_name!r} — known: "
            f"{sorted(MEASURED_MS_PER_CHUNK)}"
        )
        return 1
    est_seconds = misses * ms / 1000.0
    print(
        f"[dry-run {embedder_name}/{strategy}] chunks {len(chunks)}: cache hits {hits}, "
        f"misses {misses}; model digest {model_digest}; "
        f"estimated embed time {est_seconds:.1f}s ({ms:.0f} ms/chunk x {misses} misses); "
        "nothing written"
    )
    return 0


def run_index(
    embedder_name: str,
    strategy: str,
    default_config_path: Path | str = "config/default.yaml",
    chunks_root: Path | str = "data/chunks",
    out_root: Path | str = "data/index",
    cache_path: Path | str = "data/embed_cache.sqlite",
    manifest_path: Path | str = "corpus/MANIFEST.json",
    embedder: Embedder | None = None,  # tests inject a FakeEmbedder; None -> real Ollama
    progress_every: int = 200,
) -> int:
    """Build the indexes. Returns process exit code (0 ok, 1 expected failure)."""
    try:
        cfg = load_default_config(default_config_path)
    except Exception as exc:
        _err(f"cannot load config: {exc}")
        return 1
    if embedder_name not in cfg.embedders:
        _err(
            f"unknown embedder {embedder_name!r} — known: {sorted(cfg.embedders)} "
            "(see `embedders` in config/default.yaml)"
        )
        return 1
    entry = cfg.embedders[embedder_name]
    chunks_root = Path(chunks_root)
    out_root = Path(out_root)
    try:
        chunks, chunks_meta = load_chunks(chunks_root, strategy)
    except FileNotFoundError as exc:
        _err(str(exc))
        return 1
    ids_seen = [c["chunk_id"] for c in chunks]
    if len(set(ids_seen)) != len(ids_seen):
        from collections import Counter

        dups = sorted(k for k, v in Counter(ids_seen).items() if v > 1)
        _err(
            f"{chunks_root / strategy / 'chunks.jsonl'} contains duplicate chunk_id(s) {dups} "
            f"({len(ids_seen)} rows, {len(set(ids_seen))} distinct) — re-run `docsqa ingest`"
        )
        return 1
    manifest_path = Path(manifest_path)
    if not manifest_path.is_file():
        _err(f"{manifest_path} missing — run `docsqa fetch` first")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    ollama_version: str | None = None
    model_digest: str | None = None
    cache: EmbedCache | None = None
    if embedder is None:
        client = OllamaClient(cfg.ollama_host)
        try:
            ollama_version = client.version()
            cache = EmbedCache(cache_path)
            embedder = OllamaEmbedder(client, embedder_name, entry, cache=cache)
        except OllamaError as exc:
            _err(str(exc))
            return 1
        model_digest = embedder._info.digest
    else:
        model_digest = f"fake:{embedder.name}"
    assert embedder is not None

    texts = [c["text"] for c in chunks]
    t0 = time.perf_counter()
    vectors: list[list[float]] = []
    try:
        step = max(1, progress_every)
        for start in range(0, len(texts), step):
            batch = texts[start : start + step]
            vectors.extend(embedder.embed_documents(batch))
            done = len(vectors)
            if done % step < len(batch) or done == len(texts):
                print(
                    f"  embedded {done}/{len(texts)} "
                    f"(cache hits {getattr(embedder, 'hits', 0)}, "
                    f"misses {getattr(embedder, 'misses', 0)})",
                    flush=True,
                )
    except OllamaError as exc:
        _err(str(exc))
        return 1
    if len(vectors) != len(chunks):
        _err(f"embedder returned {len(vectors)} vectors for {len(chunks)} chunks")
        return 1
    embed_seconds = time.perf_counter() - t0
    hits = getattr(embedder, "hits", 0)
    misses = getattr(embedder, "misses", 0)
    print(
        f"embedded {len(chunks)} chunks in {embed_seconds:.1f}s "
        f"(cache hits {hits}, misses {misses})"
    )

    parser_version = chunks_meta.get("parser_version", "unknown")
    col_name = collection_name(embedder_name, strategy, parser_version)
    store = ChromaStore(out_root / "chroma")
    ids = [c["chunk_id"] for c in chunks]
    metadatas = [{"file": c["file"]} for c in chunks]  # minimal metadata (decision 19)
    t1 = time.perf_counter()
    store.rebuild(col_name, ids, vectors, metadatas)
    chroma_seconds = time.perf_counter() - t1
    if store.count(col_name) != len(chunks):
        _err(
            f"Chroma collection {col_name!r} has {store.count(col_name)} ids but "
            f"chunks.jsonl has {len(chunks)} rows — refusing to write a mismatched index"
        )
        return 1

    t2 = time.perf_counter()
    bm25 = BM25Index.build(ids, texts, k1=cfg.bm25.k1, b=cfg.bm25.b)
    bm25_path = out_root / "bm25" / strategy / "index.json"
    bm25.save(bm25_path)
    bm25_seconds = time.perf_counter() - t2

    meta = {
        "parser_version": parser_version,
        "corpus": {
            "repo_url": manifest.get("repo_url"),
            "tag": manifest.get("tag"),
            "commit": manifest.get("commit"),
        },
        "chunking_config_sha256": chunks_meta.get("chunking_config_sha256"),
        "strategy": strategy,
        "embedder": {
            "name": embedder_name,
            "doc_prefix": entry.doc_prefix,
            "query_prefix": entry.query_prefix,
        },
        "model_digest": model_digest,
        "ollama_version": ollama_version,
        "chunk_count": len(chunks),
        "vector_dim": embedder.dim,
        "collection": col_name,
        "timings_seconds": {
            "embed": round(embed_seconds, 3),
            "chroma": round(chroma_seconds, 3),
            "bm25": round(bm25_seconds, 3),
            "total": round(time.perf_counter() - t0, 3),
        },
        "sizes_bytes": {
            "chroma_root": _dir_size(out_root / "chroma"),
            "bm25_index": bm25_path.stat().st_size,
        },
        "cache": {
            "path": str(cache_path) if cache is not None else None,
            "entries": cache.size() if cache is not None else None,
            "hits": hits,
            "misses": misses,
        },
    }
    meta_dir = out_root / f"{embedder_name}__{strategy}"
    meta_dir.mkdir(parents=True, exist_ok=True)
    (meta_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"[{embedder_name}/{strategy}] collection {col_name}: {len(chunks)} vectors, "
        f"dim {embedder.dim}; bm25 -> {bm25_path} ({bm25_path.stat().st_size} bytes); "
        f"meta -> {meta_dir / 'meta.json'}"
    )
    if cache is not None:
        cache.close()
    return 0
