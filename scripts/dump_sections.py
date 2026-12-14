#!/usr/bin/env python3
"""Dump the section tree of one corpus file: id, level, range, and each block (first 100 chars).

Usage: python scripts/dump_sections.py <file-relative-to-corpus-root-or-absolute>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _corpus_util import CORPUS_DIR, corpus_available, load_mapping, parse_file


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", help="corpus file path (absolute or relative to corpus root)")
    args = ap.parse_args()
    if not corpus_available():
        print("corpus missing: run `docsqa fetch` first", file=sys.stderr)
        return 1
    p = Path(args.file)
    if not p.is_absolute():
        p = CORPUS_DIR / args.file
    rel = p.relative_to(CORPUS_DIR).as_posix()
    doc = parse_file(p, file_rel=rel, corpus_root=CORPUS_DIR, mapping=load_mapping())
    print(f"# {doc.file}  text_length={doc.text_length}  sections={len(doc.sections)}")
    for s in doc.sections:
        print(f"{'  ' * s.level}[L{s.level}] {s.section_id}  range=[{s.char_start}:{s.char_end}]")
        for b in s.blocks:
            first = b.text[:100].replace("\n", "\\n")
            lang = f" lang={b.lang}" if b.lang else ""
            print(f"    {b.kind}{lang} [{b.char_start}:{b.char_end}] {first}")
    if doc.warnings:
        print(f"warnings ({len(doc.warnings)}):")
        for w in doc.warnings[:20]:
            print(f"  {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
