"""Vector retriever over the Chroma collection (decision 19/21)."""

from __future__ import annotations

from docsqa.index.chroma_store import ChromaStore
from docsqa.index.embedder import Embedder
from docsqa.retrieval.base import Hit


class VectorRetriever:
    def __init__(self, store: ChromaStore, collection: str, embedder: Embedder) -> None:
        self.store = store
        self.collection = collection
        self.embedder = embedder

    def retrieve(self, query: str, depth: int = 20) -> list[Hit]:
        qvec = self.embedder.embed_query(query)  # query prefix, never the doc prefix (decision 18)
        hits = self.store.query(self.collection, qvec, depth)
        return [
            Hit(chunk_id=cid, score=score, rank=i + 1, source="vector")
            for i, (cid, score) in enumerate(hits)
        ]
