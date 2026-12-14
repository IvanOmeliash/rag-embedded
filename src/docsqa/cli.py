"""DocsQA command line interface.

Stage 1: all subcommands are stubs that report their planned stage and exit with code 2.
"""

from __future__ import annotations

import argparse
import sys

# Planned stage for each subcommand (memory-bank/progress.md).
STAGES = {
    "fetch": 2,
    "ingest": 2,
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
    for name, stage in STAGES.items():
        sub.add_parser(name, help=f"{name} (planned for Stage {stage})")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(f"not implemented yet (planned for Stage {STAGES[args.command]})")
    return 2


if __name__ == "__main__":
    sys.exit(main())
