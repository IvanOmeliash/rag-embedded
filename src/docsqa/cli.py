"""DocsQA command line interface.

Stage 1: all subcommands are stubs that report their planned stage and exit with code 2.
"""

from __future__ import annotations

import argparse
import sys

from docsqa.config import STRATEGIES
from docsqa.corpus.fetch import run_fetch

# Planned stage for each subcommand (memory-bank/progress.md).
# Real so far: fetch, ingest, index, search.
STAGES = {
    "ask": 7,
    "eval": 5,
    "report": 5,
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
        from docsqa.index.build import run_index

        try:
            cfg = load_default_config(args.default_config)
        except Exception as exc:
            print(f"error: cannot load config: {exc}", file=sys.stderr)
            return 1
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
    print(f"not implemented yet (planned for Stage {STAGES[args.command]})")
    return 2


if __name__ == "__main__":
    sys.exit(main())
