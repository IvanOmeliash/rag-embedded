#!/usr/bin/env python3
"""Corpus-wide parse report for Stage 2b (not run in CI)."""

from __future__ import annotations

import sys
from collections import Counter

from _corpus_util import corpus_available, corpus_chip_roles, load_mapping, parse_corpus


def main() -> int:
    if not corpus_available():
        print("SKIP: corpus/esp-idf missing — run `docsqa fetch` first")
        return 0
    mapping = load_mapping()
    roles = corpus_chip_roles()
    docs = parse_corpus()

    n_files = len(docs)
    n_sections = sum(len(d.sections) for d in docs)
    block_kinds: Counter = Counter()
    dropped: Counter = Counter()
    dropped_chars: Counter = Counter()
    subs: Counter = Counter()
    unmapped: Counter = Counter()
    complex_subs = 0
    inc_opts: Counter = Counter()
    includes = 0
    warnings: list[str] = []
    coverage: list[tuple[str, float, int, int]] = []  # file, ratio, kept, source
    src_total = kept_total = 0
    per_folder_src: Counter = Counter()
    per_folder_kept: Counter = Counter()

    for d in docs:
        top = d.file.split("/")[2] if d.file.startswith("docs/en/") else d.file.split("/")[0]
        src = d.text_length
        kept = sum(len(b.text) for s in d.sections for b in s.blocks)
        src_total += src
        kept_total += kept
        per_folder_src[top] += src
        per_folder_kept[top] += kept
        coverage.append((d.file, kept / src if src else 1.0, kept, src))
        for s in d.sections:
            for b in s.blocks:
                block_kinds[b.kind] += 1
        for kind, (cnt, chars) in d.stats["dropped"].items():
            dropped[kind] += cnt
            dropped_chars[kind] += chars
        subs.update(d.stats["substitutions"])
        unmapped.update(d.stats["unmapped_substitutions"])
        complex_subs += d.stats["complex_substitutions"]
        inc_opts.update(d.stats["include_options"])
        includes += d.stats["includes"]
        warnings.extend(d.warnings)

    print(f"files parsed: {n_files}")
    print(f"sections: {n_sections}")
    print(f"blocks by kind: {dict(block_kinds.most_common())}")
    print(
        f"source chars: {src_total}, chars kept in blocks: {kept_total}, "
        f"coverage: {kept_total / src_total:.3f}"
    )
    print("coverage per top-level folder:")
    for top in sorted(per_folder_src):
        print(
            f"  {top}: {per_folder_kept[top] / per_folder_src[top]:.3f} "
            f"({per_folder_kept[top]}/{per_folder_src[top]})"
        )
    print("\ntop 15 dropped construct kinds (occurrences, dropped chars):")
    for kind, cnt in dropped.most_common(15):
        print(f"  {kind}: {cnt} occurrences, {dropped_chars[kind]} chars")
    print(f"\nincludes expanded: {includes}, include options: {dict(inc_opts)}")
    print(f"\n{IDF_TARGET_KEYS} substitutions (key: count -> mapped value):")
    for k, v in subs.most_common():
        print(f"  {v:5d}  {{{k}}} -> {mapping.get(k, TARGET_NAME_PLACEHOLDER)!r}")
    print(f"complex {{IDF_TARGET_*:...}} left as-is: {complex_subs}")
    print(f"unmapped keys left as-is: {dict(unmapped) or 'none'}")
    print(f"\nchip roles discovered from data: {sorted(roles)}")
    print(f"\nwarnings total: {len(warnings)}")
    reasons: Counter = Counter(w.split(": ", 1)[-1] for w in warnings)
    print("top 10 warning reasons:")
    for r, c in reasons.most_common(10):
        print(f"  {c:5d}  {r}")
    print("\n10 files with lowest coverage ratio:")
    for f, ratio, kept, src in sorted(coverage, key=lambda x: x[1])[:10]:
        print(f"  {ratio:.3f}  {f}  ({kept}/{src})")
    return 0


IDF_TARGET_KEYS = "{IDF_TARGET_*}"
TARGET_NAME_PLACEHOLDER = "ESP32-series chip"

if __name__ == "__main__":
    sys.exit(main())
