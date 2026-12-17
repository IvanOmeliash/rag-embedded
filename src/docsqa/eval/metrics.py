"""Section-level collapsing and per-question retrieval metrics — decisions 27-28.

Pure functions: ranked chunk ids + a chunk->S mapping + the gold set in, numbers out.
No I/O here.
"""

from __future__ import annotations

from dataclasses import dataclass

RECALL_KS = (1, 3, 5, 10, 20)
MRR_K = 10
PRECISION_K = 5


@dataclass
class Entry:
    """One collapsed section-level entry (decision 27)."""

    rank: int  # 1-based position among entries
    chunk_id: str
    sections: set[str]  # S(chunk) in the active mode


def collapse(ranking: list[str], chunk_s: dict[str, set[str]]) -> tuple[list[Entry], int]:
    """Decision 27. Walk the chunk ranking in order; a chunk yields an entry only if
    S(chunk) contains an unseen section, then all of S(chunk) are marked seen.

    Returns (entries, n_empty_s): chunks with empty S are counted, never silently
    dropped — they yield no entry.
    """
    seen: set[str] = set()
    entries: list[Entry] = []
    n_empty_s = 0
    for chunk_id in ranking:
        s = chunk_s.get(chunk_id, set())
        if not s:
            n_empty_s += 1
            continue
        if s & seen:
            if s <= seen:
                continue  # fully seen: no new section -> no entry
        entries.append(Entry(rank=len(entries) + 1, chunk_id=chunk_id, sections=set(s)))
        seen |= s
    return entries, n_empty_s


def question_metrics(entries: list[Entry], gold: set[str], multi: bool = False) -> dict[str, float]:
    """Decision 28. `gold` is the question's gold section set (1 for factual, 2+ for
    multi). Per-question metric values; aggregates elsewhere are macro-averages."""
    if not gold:
        raise ValueError(
            "gold set must not be empty (unanswerable questions are excluded upstream)"
        )
    g = len(gold)
    out: dict[str, float] = {}
    covered_so_far: set[str] = set()
    for e in entries:
        covered_so_far |= e.sections & gold
        for k in RECALL_KS:
            if e.rank <= k:
                out[f"recall@{k}"] = len(covered_so_far) / g
                if multi:
                    out[f"allrecall@{k}"] = 1.0 if len(covered_so_far) == g else 0.0
    # entries beyond the last rank leave the k-metrics at their final value
    for k in RECALL_KS:
        out.setdefault(f"recall@{k}", len(covered_so_far) / g)
        if multi:
            out.setdefault(f"allrecall@{k}", 1.0 if len(covered_so_far) == g else 0.0)
    # MRR@10: 1/rank of the first hit entry within rank 10, else 0
    mrr = 0.0
    for e in entries:
        if e.rank > MRR_K:
            break
        if e.sections & gold:
            mrr = 1.0 / e.rank
            break
    out[f"mrr@{MRR_K}"] = mrr
    # Precision@5: hit entries among the first 5 / min(5, number of entries)
    top = entries[:PRECISION_K]
    denom = min(PRECISION_K, len(entries))
    hits = sum(1 for e in top if e.sections & gold)
    out[f"precision@{PRECISION_K}"] = (hits / denom) if denom else 0.0
    return out


def metric_keys(multi_present: bool) -> list[str]:
    keys = [f"recall@{k}" for k in RECALL_KS] + [f"mrr@{MRR_K}", f"precision@{PRECISION_K}"]
    if multi_present:
        keys += [f"allrecall@{k}" for k in RECALL_KS]
    return keys
