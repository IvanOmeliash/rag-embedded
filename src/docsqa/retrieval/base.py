"""Retriever interface: all retrievers return chunk-level hits (decision 21).
Section collapsing happens only in evaluation, never here."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    score: float
    rank: int  # 1-based
    source: str  # "vector" | "bm25" | "hybrid"


class Retriever(Protocol):
    def retrieve(self, query: str, depth: int = 20) -> list[Hit]: ...
