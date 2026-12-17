"""Section index and S(chunk) — decision 26.

Built once from the parsed corpus: per file, the parsed sections' own-body char
ranges (decision 14) are a partition of the file, so starts/ends are sorted and
overlap queries are answered with bisect: sections overlapping [qs, qe) are exactly
the index range [bisect_right(ends, qs), bisect_left(starts, qe)).

S(chunk) modes (decision 26):
- "any":      every section whose range overlaps ANY chunk location
- "dominant": only the section with the largest total overlap (summed over the
              chunk's locations); ties broken by sorted section_id
"""

from __future__ import annotations

import bisect
import time
from dataclasses import dataclass
from pathlib import Path

from docsqa.corpus.ingest import parse_corpus


@dataclass
class SectionIndex:
    """section_id -> (file, char_start, char_end); per-file sorted range arrays."""

    by_id: dict[str, tuple[str, int, int]]
    _starts: dict[str, list[int]]  # file -> sorted section starts
    _ends: dict[str, list[int]]  # file -> sorted section ends (same order)
    _ids: dict[str, list[str]]  # file -> section ids (same order)
    build_seconds: float
    n_sections: int

    def overlapping(self, file: str, qs: int, qe: int) -> list[tuple[str, int]]:
        """Sections of `file` overlapping [qs, qe): (section_id, overlap_chars)."""
        starts = self._starts.get(file)
        if starts is None:
            return []
        ends = self._ends[file]
        ids = self._ids[file]
        lo = bisect.bisect_right(ends, qs)  # first end > qs
        hi = bisect.bisect_left(starts, qe)  # first start >= qe
        return [
            (ids[i], min(ends[i], qe) - max(starts[i], qs)) for i in range(lo, hi)
        ]  # overlap > 0 by construction


def build_section_index(
    corpus_root: Path | str,
    sparse_paths: list[str],
    mapping: dict[str, str],
) -> SectionIndex:
    """Parse the corpus once and index every section's own-body range."""
    start = time.perf_counter()
    docs = parse_corpus(Path(corpus_root), sparse_paths, mapping)
    by_id: dict[str, tuple[str, int, int]] = {}
    starts: dict[str, list[int]] = {}
    ends: dict[str, list[int]] = {}
    ids: dict[str, list[str]] = {}
    for doc in docs:
        for sec in doc.sections:
            by_id[sec.section_id] = (sec.file, sec.char_start, sec.char_end)
            starts.setdefault(doc.file, []).append(sec.char_start)
            ends.setdefault(doc.file, []).append(sec.char_end)
            ids.setdefault(doc.file, []).append(sec.section_id)
    for f in starts:
        order = sorted(range(len(starts[f])), key=lambda i: starts[f][i])
        starts[f] = [starts[f][i] for i in order]
        ends[f] = [ends[f][i] for i in order]
        ids[f] = [ids[f][i] for i in order]
    return SectionIndex(
        by_id=by_id,
        _starts=starts,
        _ends=ends,
        _ids=ids,
        build_seconds=time.perf_counter() - start,
        n_sections=len(by_id),
    )


def chunk_sections(chunk: dict, index: SectionIndex, mode: str = "any") -> set[str]:
    """S(chunk) per decision 26. `chunk` is a chunks.jsonl record (has `locations`)."""
    if mode == "any":
        out: set[str] = set()
        for loc in chunk.get("locations", []):
            out.update(
                sid
                for sid, _ov in index.overlapping(loc["file"], loc["char_start"], loc["char_end"])
            )
        return out
    if mode == "dominant":
        best: dict[str, int] = {}
        for loc in chunk.get("locations", []):
            for sid, ov in index.overlapping(loc["file"], loc["char_start"], loc["char_end"]):
                best[sid] = best.get(sid, 0) + ov
        if not best:
            return set()
        max_ov = max(best.values())
        return {min(sid for sid, ov in best.items() if ov == max_ov)}
    raise ValueError(f"unknown mode {mode!r} — expected 'any' | 'dominant'")
