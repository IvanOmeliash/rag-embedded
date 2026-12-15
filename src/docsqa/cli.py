"""DocsQA command line interface.

Stage 1: all subcommands are stubs that report their planned stage and exit with code 2.
"""

from __future__ import annotations

import argparse
import sys

from docsqa.config import STRATEGIES
from docsqa.corpus.fetch import run_fetch

# Planned stage for each subcommand (memory-bank/progress.md). "fetch" and "ingest" are real.
STAGES = {
    "index": 3,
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
    print(f"not implemented yet (planned for Stage {STAGES[args.command]})")
    return 2


if __name__ == "__main__":
    sys.exit(main())
