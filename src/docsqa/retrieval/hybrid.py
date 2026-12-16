"""Hybrid retriever: Reciprocal Rank Fusion, k=60 (decision 21).

RRF score = sum over lists of 1 / (rrf_k + rank). Vector and BM25 candidate lists are
fetched at candidate_depth (default 50 each, configurable), ties broken by chunk_id,
final result depth defaults to 20 (decision 3).
"""

from __future__ import annotations

from docsqa.retrieval.base import Hit, Retriever


def rrf_fuse(
    lists: list[list[Hit]],
    rrf_k: int = 60,
    depth: int = 20,
) -> list[Hit]:
    """Fuse ranked hit lists. Ties broken by chunk_id (ascending) for determinism."""
    scores: dict[str, float] = {}
    for hits in lists:
        for h in hits:
            scores[h.chunk_id] = scores.get(h.chunk_id, 0.0) + 1.0 / (rrf_k + h.rank)
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return [
        Hit(chunk_id=cid, score=score, rank=i + 1, source="hybrid")
        for i, (cid, score) in enumerate(ordered[:depth])
    ]


class HybridRetriever:
    def __init__(
        self,
        vector: Retriever,
        bm25: Retriever,
        rrf_k: int = 60,
        candidate_depth: int = 50,
    ) -> None:
        self.vector = vector
        self.bm25 = bm25
        self.rrf_k = rrf_k
        self.candidate_depth = candidate_depth

    def retrieve(self, query: str, depth: int = 20) -> list[Hit]:
        v = self.vector.retrieve(query, self.candidate_depth)
        b = self.bm25.retrieve(query, self.candidate_depth)
        return rrf_fuse([v, b], rrf_k=self.rrf_k, depth=depth)
