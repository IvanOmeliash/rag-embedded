#!/usr/bin/env python3
"""Parse the whole corpus scope and assert range invariants. Exit 1 on any violation.

Skips with a clear message when the corpus is missing. Invariants (decision 14):
  - 0 <= char_start <= char_end <= text_length for every section and block
  - sections ordered by char_start and non-overlapping
  - every block range inside its section's own range
  - section_ids unique per file
"""

from __future__ import annotations

import sys

from _corpus_util import corpus_available, parse_corpus


def main() -> int:
    if not corpus_available():
        print("SKIP: corpus/esp-idf missing — run `docsqa fetch` first")
        return 0
    docs = parse_corpus()
    violations: list[str] = []
    n_sections = n_blocks = 0
    for doc in docs:
        if doc.text_length < 0:
            violations.append(f"{doc.file}: negative text_length")
        ids = set()
        prev_end = -1
        prev_from_include = False
        for s in doc.sections:
            n_sections += 1
            if not (0 <= s.char_start <= s.char_end <= doc.text_length):
                violations.append(
                    f"{doc.file}: section {s.section_id!r} range [{s.char_start}:{s.char_end}] "
                    f"out of bounds [0:{doc.text_length}]"
                )
            # sections whose heading came from an include sit at the directive line, inside
            # the previous section's (extended) range — overlap is expected there (dec. 13)
            if s.char_start < prev_end and not (prev_from_include or s.from_include):
                violations.append(
                    f"{doc.file}: section {s.section_id!r} overlaps previous "
                    f"(start {s.char_start} < {prev_end})"
                )
            prev_end = s.char_end
            prev_from_include = s.from_include
            if s.section_id in ids:
                violations.append(f"{doc.file}: duplicate section_id {s.section_id!r}")
            ids.add(s.section_id)
            for b in s.blocks:
                n_blocks += 1
                if not (0 <= b.char_start <= b.char_end <= doc.text_length):
                    violations.append(
                        f"{doc.file}: block in {s.section_id!r} "
                        f"[{b.char_start}:{b.char_end}] out of bounds"
                    )
                if not (s.char_start <= b.char_start and b.char_end <= s.char_end):
                    violations.append(
                        f"{doc.file}: block [{b.char_start}:{b.char_end}] outside section "
                        f"{s.section_id!r} [{s.char_start}:{s.char_end}]"
                    )
    print(f"parsed {len(docs)} files, {n_sections} sections, {n_blocks} blocks")
    if violations:
        print(f"VIOLATIONS: {len(violations)}")
        for v in violations[:50]:
            print(f"  {v}")
        return 1
    print("all invariants hold: 0 violations")
    return 0


if __name__ == "__main__":
    sys.exit(main())
