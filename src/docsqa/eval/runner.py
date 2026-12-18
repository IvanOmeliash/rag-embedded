"""`docsqa eval` — run one config over a golden split, write run artifacts.

Decisions 25-30. Expected failures print a short message and exit 1 — no tracebacks.
Artifacts per run (runs/<UTC>_<config>_<split>/): meta.json, per_question.jsonl,
metrics.json. per_question.jsonl and metrics.json are deterministic for a fixed
seed; only meta.json carries timestamps.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from docsqa.config import load_default_config
from docsqa.eval.configs import load_configs, load_final_configs
from docsqa.eval.metrics import collapse, metric_keys, question_metrics
from docsqa.eval.sections import SectionIndex, build_section_index, chunk_sections
from docsqa.eval.stats import bootstrap_ci, paired_bootstrap  # noqa: F401 (re-exported for report)
from docsqa.golden.cli import run_check as golden_check
from docsqa.golden.resolve import default_corpus_paths, folder_of
from docsqa.golden.schema import load_split
from docsqa.retrieval.loader import RetrievalSetupError, load_retriever
from docsqa.run_meta import git_head

DEFAULT_GOLDEN_DIR = "eval/golden"
DEFAULT_CONFIGS = "eval/configs.yaml"
DEFAULT_FINAL_CONFIGS = "eval/final_configs.yaml"
LOW_N = 15  # decision 29


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- core (pure, testable)


def evaluate(
    questions: list,
    retriever,
    chunks_by_id: dict[str, dict],
    section_index: SectionIndex,
    depth: int,
    modes: list[str],
    seed: int,
    B: int,
) -> tuple[list[dict], dict, int]:
    """Run every question through the retriever and compute per-question + aggregate
    metrics per mode. Returns (per_question_records, metrics_json_dict, n_chunks_empty_s)."""
    chunk_s: dict[str, dict[str, set[str]]] = {
        mode: {cid: chunk_sections(c, section_index, mode) for cid, c in chunks_by_id.items()}
        for mode in modes
    }
    n_empty_s = sum(1 for cid in chunks_by_id if not chunk_s[modes[0]][cid])
    records: list[dict] = []
    for q in questions:
        hits = retriever.retrieve(q.question, depth=depth)
        ranking = [h.chunk_id for h in hits]
        rec: dict = {
            "id": q.id,
            "lang": q.lang,
            "type": q.type,
            "gold_sources": list(q.gold_sources),
            "hits": [{"chunk_id": h.chunk_id, "score": h.score} for h in hits],
        }
        if q.type == "unanswerable":
            scores = [h.score for h in hits]
            rec["unanswerable"] = {
                "top1_score": scores[0] if scores else None,
                "top3_scores": scores[:3],
            }
        else:
            gold = set(q.gold_sources)
            rec["modes"] = {}
            for mode in modes:
                entries, _ = collapse(ranking, chunk_s[mode])
                rec["modes"][mode] = {
                    "entries": [
                        {"rank": e.rank, "chunk_id": e.chunk_id, "sections": sorted(e.sections)}
                        for e in entries
                    ],
                    "metrics": question_metrics(entries, gold, multi=(q.type == "multi")),
                }
        records.append(rec)
    return records, aggregate_metrics(records, modes, seed, B), n_empty_s


def aggregate_metrics(records: list[dict], modes: list[str], seed: int, B: int) -> dict:
    """Macro-averages with bootstrap CIs per mode + slices + unanswerable block."""
    answerable = [r for r in records if r["type"] != "unanswerable"]
    multi_qs = [r for r in answerable if r["type"] == "multi"]
    multi_present = bool(multi_qs)
    keys = metric_keys(multi_present)
    out: dict = {"n_answerable": len(answerable), "modes": {}}
    for mode in modes:
        per_q = {r["id"]: r["modes"][mode]["metrics"] for r in answerable}
        per_q_multi = {r["id"]: r["modes"][mode]["metrics"] for r in multi_qs}

        # decision 28: AllRecall@k is defined for multi questions only
        def vals(k: str, pool: dict, multi: dict = per_q_multi) -> list[float]:
            if k.startswith("allrecall@"):
                return [multi[qid][k] for qid in multi]
            return [pool[qid][k] for qid in pool]

        mets = {k: bootstrap_ci(vals(k, per_q), B, seed) for k in keys}
        slices: dict[str, dict[str, dict]] = {}
        groups = {
            "lang": lambda r: r["lang"],
            "type": lambda r: r["type"],
            "folder": lambda r: folder_of(r["gold_sources"][0].split(" > ", 1)[0]),
        }
        for slice_name, keyfn in groups.items():
            buckets: dict[str, list[str]] = {}
            for r in answerable:
                buckets.setdefault(keyfn(r), []).append(r["id"])
            slices[slice_name] = {}
            for gname, ids in sorted(buckets.items()):
                slices[slice_name][gname] = {
                    "n": len(ids),
                    "low_n": len(ids) < LOW_N,
                    "metrics": {
                        k: bootstrap_ci(vals(k, {i: per_q[i] for i in ids}), B, seed) for k in keys
                    },
                }
        out["modes"][mode] = {
            "n": len(answerable),
            "n_multi": len(multi_qs),
            "metrics": mets,
            "slices": slices,
        }
    unans = [r for r in records if r["type"] == "unanswerable"]
    top1 = [
        r["unanswerable"]["top1_score"]
        for r in unans
        if r["unanswerable"]["top1_score"] is not None
    ]
    top3_means = [
        sum(r["unanswerable"]["top3_scores"]) / len(r["unanswerable"]["top3_scores"])
        for r in unans
        if r["unanswerable"]["top3_scores"]
    ]
    out["unanswerable"] = {
        "n": len(unans),
        "top1_score": (
            {"mean": sum(top1) / len(top1), "min": min(top1), "max": max(top1)} if top1 else None
        ),
        "top3_mean_score": (sum(top3_means) / len(top3_means)) if top3_means else None,
    }
    return out


# --------------------------------------------------------------------------- CLI runner


def run_eval(args, embedder_factory=None) -> int:
    """`docsqa eval`. Returns process exit code; embedder_factory is the test injection
    point (FakeEmbedder), production uses the real Ollama-backed factory."""
    out_root = Path(args.out)
    golden_dir = Path(args.golden_dir)
    try:
        cfg = load_default_config(args.default_config)
        configs = load_configs(args.configs)
        final_ids = load_final_configs(args.final_configs)
    except Exception as exc:
        _err(f"cannot load config: {exc}")
        return 1

    config_id = args.config
    if config_id not in configs.configs:
        _err(f"unknown config id {config_id!r} — known: {sorted(configs.configs)}")
        return 1
    ec = configs.configs[config_id]

    # decision 25 guard: test split only with --final and a listed config id
    if args.split == "test":
        if not args.final:
            _err(
                "--split test is refused without --final (decision 25); "
                "list the config in eval/final_configs.yaml and pass --final"
            )
            return 1
        if config_id not in final_ids:
            _err(
                f"--split test refused: config {config_id!r} is not listed in "
                f"{args.final_configs} (decision 25)"
            )
            return 1

    split_path = golden_dir / f"{args.split}.yaml"
    other_path = golden_dir / ("test.yaml" if args.split == "dev" else "dev.yaml")
    if not split_path.is_file():
        _err(f"{split_path}: golden file not found (--golden-dir {golden_dir})")
        return 1
    if not other_path.is_file():
        _err(f"{other_path}: golden file not found (both splits are needed for `golden check`)")
        return 1
    try:
        questions = load_split(split_path)
    except Exception as exc:
        _err(str(exc))
        return 1
    if not questions:
        _err(f"{split_path}: golden split is empty — nothing to evaluate")
        return 1
    code, lines = golden_check(
        golden_dir / "dev.yaml", golden_dir / "test.yaml", strict=False, index=None
    )
    if code != 0:
        _err("golden check reported errors (non-strict); fix them first:")
        for line in lines:
            if line.startswith("  ") and line.strip() != "(none)":
                print(line, file=sys.stderr)
        return 1

    # corpus + section index (parsed once per run)
    try:
        corpus_root, sparse_paths, mapping = default_corpus_paths(args.corpus_config)
        section_index = build_section_index(corpus_root, sparse_paths, mapping)
    except Exception as exc:
        _err(f"cannot parse corpus: {exc} — run `docsqa fetch` first")
        return 1
    missing = sorted({s for q in questions for s in q.gold_sources} - set(section_index.by_id))
    if missing:
        _err(f"gold sections not in the parsed corpus (parser version changed?): {missing}")
        return 1
    print(
        f"section index: {section_index.n_sections} sections from "
        f"{len(section_index._starts)} files in {section_index.build_seconds:.2f}s"
    )

    # retriever (decision 3: fixed depth from config)
    depth = cfg.retrieval_depth
    embedder_name = ec.embedder or cfg.embedder
    ollama_meta: dict = {"used": False}
    if ec.retriever != "bm25":
        from docsqa.llm import OllamaClient, OllamaError

        client = OllamaClient(cfg.ollama_host)
        try:
            ollama_meta = {"used": True, "version": client.version(), "host": cfg.ollama_host}
            info = client.model_info(embedder_name)
            ollama_meta["model_digest"] = info.digest
        except OllamaError as exc:
            _err(
                f"Ollama unreachable at {cfg.ollama_host} — start it with `ollama serve` "
                f"(or fix ollama_host in the default config): {exc}"
            )
            return 1
    try:
        retriever, chunks_by_id, chunks_meta = load_retriever(
            ec.retriever,
            embedder_name,
            ec.chunking,
            cfg,
            chunks_root=Path(args.chunks_root),
            index_root=Path(args.index_root),
            cache_path=Path(args.cache),
            embedder_factory=embedder_factory,
        )
    except RetrievalSetupError as exc:
        _err(str(exc))
        return 1
    except Exception as exc:  # Ollama down mid-run etc. — clean message, no traceback
        _err(f"{type(exc).__name__}: {exc}")
        return 1

    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    B = 10000  # decision 29
    t0 = time.perf_counter()
    records, metrics, n_empty_s = evaluate(
        questions, retriever, chunks_by_id, section_index, depth, modes, cfg.seed, B
    )
    eval_seconds = time.perf_counter() - t0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_root / f"{stamp}_{config_id}_{args.split}"
    run_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "config_id": config_id,
        "config": ec.model_dump(),
        "split": args.split,
        "git": git_head(),
        "ollama": ollama_meta,
        "index": {
            "chunks_root": str(Path(args.chunks_root)),
            "index_root": str(Path(args.index_root)),
            "chunking": ec.chunking,
            "retriever": ec.retriever,
            "chunks_sha256": _sha256_file(Path(args.chunks_root) / ec.chunking / "chunks.jsonl"),
            "chunks_meta": chunks_meta,
        },
        "parser_version": chunks_meta.get("parser_version"),
        "corpus": chunks_meta.get("corpus"),
        "seed": cfg.seed,
        "B": B,
        "golden": {
            "dir": str(golden_dir),
            "file": str(split_path),
            "sha256": _sha256_file(split_path),
            "sha256_other": _sha256_file(other_path),
            "n_questions": len(questions),
        },
        "retrieval_depth": depth,
        "modes": modes,
        "timings": {
            "section_index_seconds": section_index.build_seconds,
            "eval_seconds": eval_seconds,
            "utc": stamp,
        },
        "chunks_with_empty_S": n_empty_s,
        "run_dir": run_dir.name,
    }
    (run_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (run_dir / "per_question.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )
    metrics_doc = {
        "config_id": config_id,
        "split": args.split,
        "n_questions": len(questions),
        "retrieval_depth": depth,
        "seed": cfg.seed,
        "B": B,
        "chunks_with_empty_S": n_empty_s,
        **metrics,
    }
    (run_dir / "metrics.json").write_text(
        json.dumps(metrics_doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    if args.split == "test":
        log = out_root / "test_runs.log"
        with log.open("a", encoding="utf-8") as f:
            f.write(f"{stamp} config={config_id} git={meta['git']} run_dir={run_dir.name}\n")

    m = metrics["modes"][modes[0]]["metrics"]
    print(f"run dir: {run_dir}")
    print(
        f"questions: {len(questions)} (answerable {metrics['n_answerable']}, "
        f"unanswerable {metrics['unanswerable']['n']}), depth={depth}, "
        f"chunks with empty S: {n_empty_s}"
    )
    for k in ("recall@5", "mrr@10", "precision@5"):
        v = m[k]
        print(
            f"  [{modes[0]}] {k}: mean={v['mean']:.4f} "
            f"CI95=[{v['ci_low']:.4f}, {v['ci_high']:.4f}] "
            f"n={int(v['n'])}"
        )
    return 0
