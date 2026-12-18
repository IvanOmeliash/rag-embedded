"""Chroma persistent store (decision 19).

One persistent client under data/index/chroma; one collection per
(embedder, chunking strategy, parser version), cosine space. Chroma stores only
ids (chunk_id), vectors and minimal metadata; chunk text is always read from
chunks.jsonl. A no-op embedding function is installed so nothing ever triggers the
default ONNX model download — embeddings are always supplied explicitly.
"""

from __future__ import annotations

import re
from pathlib import Path

import chromadb
from chromadb import EmbeddingFunction, PersistentClient
from chromadb.config import Settings


class _NoopEF(EmbeddingFunction):  # type: ignore[misc]
    """Embedding function that refuses to embed: we always pass vectors explicitly."""

    def __init__(self) -> None:
        pass

    def __call__(self, input: list[str]) -> list[list[float]]:
        raise RuntimeError("NoopEF: embeddings must be supplied explicitly")

    @staticmethod
    def name() -> str:
        return "docsqa-noop"

    @staticmethod
    def is_legacy() -> bool:
        return False

    def get_config(self) -> dict:
        return {}

    @classmethod
    def build_from_config(cls, config: dict) -> _NoopEF:
        return cls()


def collection_name(embedder: str, strategy: str, parser_version: str) -> str:
    raw = f"{embedder}__{strategy}__p{parser_version}"
    name = re.sub(r"[^a-z0-9._-]", "_", raw.lower())
    name = name.strip("._-") or "c"
    return name[:63].strip("._-") or "c"


class ChromaStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.client: PersistentClient = chromadb.PersistentClient(
            path=str(self.root), settings=Settings(anonymized_telemetry=False)
        )

    def has_collection(self, name: str) -> bool:
        return any(c.name == name for c in self.client.list_collections())

    def rebuild(
        self,
        name: str,
        ids: list[str],
        vectors: list[list[float]],
        metadatas: list[dict] | None = None,
    ) -> None:
        """Full rebuild: delete the collection if it exists, recreate with cosine space."""
        if self.has_collection(name):
            self.client.delete_collection(name)
        col = self.client.create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
            embedding_function=_NoopEF(),
        )
        if ids:
            col.add(
                ids=list(ids),
                embeddings=[list(map(float, v)) for v in vectors],
                metadatas=metadatas,
            )

    def get_collection(self, name: str):
        if not self.has_collection(name):
            raise KeyError(f"collection {name!r} does not exist — run `docsqa index` first")
        return self.client.get_collection(name, embedding_function=_NoopEF())

    def query(self, name: str, vector: list[float], n: int) -> list[tuple[str, float]]:
        """Return [(chunk_id, score)] with score = 1 - cosine_distance, sorted by
        (-score, chunk_id) for determinism."""
        col = self.get_collection(name)
        res = col.query(
            query_embeddings=[list(map(float, vector))],
            n_results=max(1, n),
            include=["distances"],
        )
        ids = res["ids"][0]
        dists = res["distances"][0]
        hits = [(cid, 1.0 - float(d)) for cid, d in zip(ids, dists, strict=True)]
        hits.sort(key=lambda x: (-x[1], x[0]))
        return hits

    def count(self, name: str) -> int:
        return self.get_collection(name).count()

    def all_ids(self, name: str) -> list[str]:
        """All ids in the collection, fetched WITHOUT embeddings (stale-index guard)."""
        col = self.get_collection(name)
        out: list[str] = []
        offset = 0
        while True:
            res = col.get(include=[], limit=1000, offset=offset)
            out.extend(res["ids"])
            if len(res["ids"]) < 1000:
                break
            offset += 1000
        return out
