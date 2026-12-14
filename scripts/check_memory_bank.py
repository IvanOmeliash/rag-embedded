#!/usr/bin/env python3
"""Verify that all 6 memory-bank files exist, are non-empty and are at most 150 lines each.

Exit code 0 when all checks pass, 1 with a clear message otherwise.
"""

import sys
from pathlib import Path

FILES = [
    "projectbrief.md",
    "techContext.md",
    "decisions.md",
    "activeContext.md",
    "progress.md",
    "experiments.md",
]
MAX_LINES = 150


def main() -> int:
    root = Path(__file__).resolve().parents[1] / "memory-bank"
    ok = True
    for name in FILES:
        path = root / name
        if not path.is_file():
            print(f"FAIL: missing memory-bank file: {path}")
            ok = False
            continue
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            print(f"FAIL: empty memory-bank file: {path}")
            ok = False
            continue
        n_lines = len(text.splitlines())
        if n_lines > MAX_LINES:
            print(f"FAIL: {path} has {n_lines} lines (max {MAX_LINES})")
            ok = False
            continue
        print(f"OK: {name} ({n_lines} lines)")
    if not ok:
        print("memory-bank check FAILED")
        return 1
    print("memory-bank check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
