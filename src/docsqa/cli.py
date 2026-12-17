"""DocsQA command line interface.

Stage 1: all subcommands are stubs that report their planned stage and exit with code 2.
"""

from __future__ import annotations

import argparse
import sys

from docsqa.config import STRATEGIES
from docsqa.corpus.fetch import run_fetch

# Planned stage for each subcommand (memory-bank/progress.md).
# Real so far: fetch, ingest, index, search, golden, eval, report.
STAGES = {
    "ask": 7,
    "baseline": 8,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docsqa",
        description="Local RAG assistant over ESP-IDF docs with measured quality.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="fetch the pinned corpus (Stage 2)")
    fetch.add_argument("--dest", default="corpus/esp-idf", help="destination folder")
    fetch.add_argument(
        "--force", action="store_true", help="re-fetch even if dest exists (only inside corpus/)"
    )
    fetch.add_argument("--config", default="config/corpus.yaml", help="corpus config file")
    ingest = sub.add_parser("ingest", help="parse + chunk the corpus into data/chunks/ (Stage 2c)")
    ingest.add_argument("--chunking", choices=list(STRATEGIES), default=None, help="strategy")
    ingest.add_argument("--all", action="store_true", help="run all three strategy presets")
    ingest.add_argument("--config", default="config/corpus.yaml", help="corpus config file")
    ingest.add_argument(
        "--default-config", default="config/default.yaml", help="default config file"
    )
    ingest.add_argument("--out", default="data/chunks", help="output root")
    index = sub.add_parser("index", help="embed chunks + build Chroma/BM25 indexes (Stage 3b)")
    index.add_argument("--embedder", default=None, help="embedder name (default: config)")
    index.add_argument("--chunking", choices=list(STRATEGIES), default=None, help="strategy")
    index.add_argument(
        "--default-config", default="config/default.yaml", help="default config file"
    )
    index.add_argument("--chunks-root", default="data/chunks", help="chunk data root")
    index.add_argument("--out", default="data/index", help="index output root")
    index.add_argument("--cache", default="data/embed_cache.sqlite", help="embed cache path")
    index.add_argument("--manifest", default="corpus/MANIFEST.json", help="corpus manifest")
    index.add_argument(
        "--dry-run",
        action="store_true",
        help="only count embed-cache hits/misses and estimate time; write nothing",
    )
    search = sub.add_parser("search", help="debugging retrieval over a built index (Stage 3c)")
    search.add_argument("query", help="the query text")
    search.add_argument(
        "--retriever", choices=["vector", "bm25", "hybrid"], default=None, help="retriever kind"
    )
    search.add_argument("--embedder", default=None, help="embedder name (default: config)")
    search.add_argument("--chunking", choices=list(STRATEGIES), default=None, help="strategy")
    search.add_argument("--top", type=int, default=None, help="result depth (default: 20)")
    search.add_argument("--json", action="store_true", help="machine-readable JSON output")
    search.add_argument(
        "--default-config", default="config/default.yaml", help="default config file"
    )
    search.add_argument("--chunks-root", default="data/chunks", help="chunk data root")
    search.add_argument("--index-root", default="data/index", help="index root")
    search.add_argument("--cache", default="data/embed_cache.sqlite", help="embed cache path")
    from docsqa.golden.cli import add_golden_parser

    add_golden_parser(sub)
    ev = sub.add_parser("eval", help="run a config over a golden split (Stage 5)")
    ev.add_argument("--config", required=True, help="config id from eval/configs.yaml")
    ev.add_argument("--split", choices=["dev", "test"], required=True)
    ev.add_argument("--golden-dir", default="eval/golden", help="dir with dev.yaml/test.yaml")
    ev.add_argument("--modes", default="any,dominant", help="comma-separated S(chunk) modes")
    ev.add_argument("--final", action="store_true", help="required for --split test (decision 25)")
    ev.add_argument("--out", default="runs", help="run output root")
    ev.add_argument("--configs", default="eval/configs.yaml", help="configs file (decision 30)")
    ev.add_argument(
        "--final-configs",
        default="eval/final_configs.yaml",
        help="final config ids allowed on test (decision 25)",
    )
    ev.add_argument("--default-config", default="config/default.yaml")
    ev.add_argument("--corpus-config", default="config/corpus.yaml")
    ev.add_argument("--chunks-root", default="data/chunks")
    ev.add_argument("--index-root", default="data/index")
    ev.add_argument("--cache", default="data/embed_cache.sqlite")
    rep = sub.add_parser("report", help="compare eval run directories (Stage 5)")
    rep.add_argument("run_dirs", nargs="+", help="runs/<...> directories")
    rep.add_argument("--baseline", default=None, help="baseline run dir for paired bootstrap")
    rep.add_argument("--metric", default="recall@5", help="e.g. recall@5, mrr@10, precision@5")
    rep.add_argument("--mode", default="any", choices=["any", "dominant"])
    rep.add_argument("--markdown", action="store_true", help="print a paste-ready markdown table")
    for name, stage in STAGES.items():
        sub.add_parser(name, help=f"{name} (planned for Stage {stage})")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "fetch":
        return run_fetch(args.config, args.dest, force=args.force)
    if args.command == "ingest":
        from docsqa.corpus.ingest import run_ingest

        strategies = list(STRATEGIES) if args.all else [args.chunking]
        return run_ingest(
            corpus_config_path=args.config,
            default_config_path=args.default_config,
            out_root=args.out,
            strategies=strategies,
        )
    if args.command == "index":
        from docsqa.config import load_default_config
        from docsqa.index.build import run_index, run_index_dry_run

        try:
            cfg = load_default_config(args.default_config)
        except Exception as exc:
            print(f"error: cannot load config: {exc}", file=sys.stderr)
            return 1
        if args.dry_run:
            return run_index_dry_run(
                embedder_name=args.embedder or cfg.embedder,
                strategy=args.chunking or cfg.chunking.strategy,
                default_config_path=args.default_config,
                chunks_root=args.chunks_root,
                cache_path=args.cache,
            )
        return run_index(
            embedder_name=args.embedder or cfg.embedder,
            strategy=args.chunking or cfg.chunking.strategy,
            default_config_path=args.default_config,
            chunks_root=args.chunks_root,
            out_root=args.out,
            cache_path=args.cache,
            manifest_path=args.manifest,
        )
    if args.command == "search":
        from docsqa.retrieval.cli import run_search

        return run_search(args)
    if args.command == "golden":
        from docsqa.golden.cli import run_golden

        return run_golden(args)
    if args.command == "eval":
        from docsqa.eval.runner import run_eval

        return run_eval(args)
    if args.command == "report":
        from docsqa.eval.report import run_report

        return run_report(args)
    print(f"not implemented yet (planned for Stage {STAGES[args.command]})")
    return 2


if __name__ == "__main__":
    sys.exit(main())
