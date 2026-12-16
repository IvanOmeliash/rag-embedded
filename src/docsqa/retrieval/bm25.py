"""BM25 retriever over the on-disk stdlib BM25 index (decision 20/21)."""

from __future__ import annotations

from docsqa.index.bm25 import BM25Index
from docsqa.retrieval.base import Hit


class BM25Retriever:
    def __init__(self, index: BM25Index) -> None:
        self.index = index

    def retrieve(self, query: str, depth: int = 20) -> list[Hit]:
        hits = self.index.search(query, depth)
        return [
            Hit(chunk_id=cid, score=score, rank=i + 1, source="bm25")
            for i, (cid, score) in enumerate(hits)
        ]
