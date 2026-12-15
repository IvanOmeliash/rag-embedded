#!/usr/bin/env python3
"""Chunk report over data/chunks/<strategy>/ (Stage 2c, not run in CI).

Usage: python scripts/chunk_report.py [strategy ...]   (default: all three)
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from docsqa.config import STRATEGIES  # noqa: E402


def load(strategy: str):
    path = ROOT / "data" / "chunks" / strategy / "chunks.jsonl"
    if not path.is_file():
        print(f"SKIP {strategy}: {path} missing — run `docsqa ingest --all` first")
        return None, None
    chunks = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    meta = json.loads((path.parent / "meta.json").read_text(encoding="utf-8"))
    return chunks, meta


def main() -> int:
    strategies = sys.argv[1:] or list(STRATEGIES)
    for strat in strategies:
        chunks, meta = load(strat)
        if chunks is None:
            continue
        st = meta["stats"]
        toks = sorted(c["tokens"] for c in chunks)

        def pct(q, _t=toks):
            return _t[min(len(_t) - 1, int(q * len(_t)))]

        over = sum(1 for t in toks if t > meta["chunking"]["max_tokens"])
        kinds = Counter(c["kind"] for c in chunks)
        split = st.get("sections_split", 0)
        multi_loc = [c for c in chunks if len(c["locations"]) > 1]
        multi_loc.sort(key=lambda c: -len(c["locations"]))
        pv = meta["parser_version"]
        cinfo = f"{meta['corpus']['tag']}@{meta['corpus']['commit'][:8]}"
        print(f"\n===== strategy: {strat} (parser {pv}, corpus {cinfo})")
        print(
            f"  chunks before dedup: {st['chunks_before_dedup']}, "
            f"after: {st['chunks_after_dedup']} (merged {st['duplicates_merged']})"
        )
        dup = (
            100
            * (st["chars_before_dedup"] - st["chars_after_dedup"])
            / max(1, st["chars_before_dedup"])
        )
        print(
            f"  chars before dedup: {st['chars_before_dedup']}, after: {st['chars_after_dedup']}"
            f"  (duplicated share {dup:.2f}%)"
        )
        print(f"  tokens/chunk min/p50/p95/max: {toks[0]}/{pct(0.5)}/{pct(0.95)}/{toks[-1]}")
        print(f"  chunks above max_tokens ({meta['chunking']['max_tokens']}): {over}")
        print(f"  kind distribution: {dict(kinds.most_common())}")
        print(
            f"  sections split into >1 chunk: {split} (files: {st.get('files', '?')}; "
            f"empty sections skipped: {st.get('empty_sections', 0)})"
        )
        print("  top 10 canonical chunks by location count:")
        for c in multi_loc[:10]:
            n = len(c["locations"])
            print(
                f"    {n:3d} locations  {c['chunk_id']}  {c['file']}  body[:60]={c['body'][:60]!r}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
