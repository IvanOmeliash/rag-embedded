#!/usr/bin/env python3
"""Report-only failure table for a docsqa eval run directory.

Usage:
    python scripts/failure_table.py <run_dir> [--mode any|dominant]
                                    [--golden eval/golden/dev.yaml]
                                    [--chunks-root data/chunks]

For each retrieval-scored question (factual/multi) prints: id, lang, type,
first 70 chars of the question, gold section ids (shortened to file name plus
last two heading components), rank of the first hit entry within depth 20
(or "miss"), own rank of each gold section (or "-"), and the top-3 entries
(shortened). Misses sort first, then by first-hit rank.
For unanswerable questions prints the top-1 score and top-1 section.
Read-only: never writes into the run directory.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

DEPTH = 20


def short_section(section_id: str) -> str:
    """file name plus last two heading components."""
    parts = [p.strip() for p in section_id.split(" > ")]
    fname = os.path.basename(parts[0])
    head = parts[1:]
    return " > ".join([fname] + head[-2:])


def load_questions(golden_path: Path) -> dict[str, dict]:
    data = yaml.safe_load(golden_path.read_text(encoding="utf-8")) or []
    return {q["id"]: q for q in data}


def load_chunk_sections(chunks_root: Path, chunking: str) -> dict[str, list[str]]:
    path = chunks_root / chunking / "chunks.jsonl"
    out: dict[str, list[str]] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            c = json.loads(line)
            out[c["chunk_id"]] = c.get("section_ids", [])
    return out


def failure_rows(run_dir: Path, mode: str, questions: dict[str, dict]) -> list[dict]:
    rows = []
    pq_path = run_dir / "per_question.jsonl"
    with pq_path.open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("type") == "unanswerable" or "modes" not in rec:
                continue
            gold = set(rec.get("gold_sources", []))
            entries = rec["modes"][mode]["entries"][:DEPTH]
            first_hit = None
            gold_rank: dict[str, int] = {}
            for e in entries:
                if first_hit is None and gold & set(e["sections"]):
                    first_hit = e["rank"]
                for s in e["sections"]:
                    if s in gold and s not in gold_rank:
                        gold_rank[s] = e["rank"]
            q = questions.get(rec["id"], {})
            rows.append(
                {
                    "id": rec["id"],
                    "lang": rec.get("lang", "?"),
                    "type": rec.get("type", "?"),
                    "question": (q.get("question") or "")[:70],
                    "gold": [short_section(s) for s in rec.get("gold_sources", [])],
                    "first_hit": first_hit if first_hit is not None else "miss",
                    "gold_ranks": [
                        f"{short_section(s)}:{gold_rank.get(s, '-')}"
                        for s in rec.get("gold_sources", [])
                    ],
                    "top3": [
                        short_section(e["sections"][0]) if e["sections"] else "?"
                        for e in entries[:3]
                    ],
                }
            )
    rows.sort(
        key=lambda r: (r["first_hit"] == "miss", r["first_hit"] if r["first_hit"] != "miss" else 0)
    )
    return rows


def unanswerable_rows(
    run_dir: Path, mode_unused: str, chunk_sections: dict[str, list[str]]
) -> list[dict]:
    rows = []
    with (run_dir / "per_question.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("type") != "unanswerable":
                continue
            u = rec.get("unanswerable", {})
            top1_chunk = rec.get("hits", [{}])[0].get("chunk_id")
            secs = chunk_sections.get(top1_chunk, [])
            rows.append(
                {
                    "id": rec["id"],
                    "lang": rec.get("lang", "?"),
                    "top1_score": u.get("top1_score"),
                    "top1_section": short_section(secs[0]) if secs else "?",
                }
            )
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--mode", choices=["any", "dominant"], default="any")
    ap.add_argument("--golden", type=Path, default=Path("eval/golden/dev.yaml"))
    ap.add_argument("--chunks-root", type=Path, default=Path("data/chunks"))
    args = ap.parse_args(argv)

    run_dir: Path = args.run_dir
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    questions = load_questions(args.golden)
    chunk_sections = load_chunk_sections(args.chunks_root, meta["index"]["chunking"])

    rows = failure_rows(run_dir, args.mode, questions)
    print(
        f"# failure table: {run_dir.name} mode={args.mode} (misses first, then by first-hit rank)"
    )
    hdr = f"{'id':<6} {'lang':<3} {'type':<12} {'first-hit':<9} gold(rank)  top-3  question"
    print(hdr)
    for r in rows:
        gold = "; ".join(
            f"{g}={rk.split(':', 1)[1]}" for g, rk in zip(r["gold"], r["gold_ranks"], strict=True)
        )
        print(
            f"{r['id']:<6} {r['lang']:<3} {r['type']:<12} {str(r['first_hit']):<9} "
            f"{gold}  | {'; '.join(r['top3'])} | {r['question']}"
        )

    urows = unanswerable_rows(run_dir, args.mode, chunk_sections)
    if urows:
        print("\n# unanswerable (mode-independent): top-1 score / top-1 section")
        for r in urows:
            print(f"{r['id']:<6} {r['lang']:<3} top1={r['top1_score']:.4f}  {r['top1_section']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
