"""Embedder interface (decision 18): documents and queries are embedded with their own
prefix and must never be mixed. OllamaEmbedder goes through llm.OllamaClient + the
SQLite cache; FakeEmbedder is deterministic and hash-based for CI (no Ollama needed).
"""

from __future__ import annotations

import hashlib
import math
import random
from typing import Protocol

from docsqa.config import EmbedderEntry
from docsqa.index.embed_cache import EmbedCache
from docsqa.llm import OllamaClient, OllamaError


class Embedder(Protocol):
    name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    """Embeds via Ollama /api/embed with truncate=False (loud failure on overlong input,
    decision 22), cached in SQLite keyed by (model digest, prefix, text)."""

    def __init__(
        self,
        client: OllamaClient,
        model: str,
        entry: EmbedderEntry,
        cache: EmbedCache | None = None,
    ) -> None:
        self.client = client
        self.name = model
        self.entry = entry
        self.cache = cache
        self._info = client.model_info(model)  # raises OllamaError if model missing
        self.dim = self._info.embedding_length or 0
        self.context_length = self._info.context_length
        self.hits = 0
        self.misses = 0

    def _embed_with_prefix(self, prefix: str, texts: list[str]) -> list[list[float]]:
        digest = self._info.digest
        out: list[list[float] | None] = [None] * len(texts)
        missing: list[int] = []
        if self.cache is not None:
            for i, t in enumerate(texts):
                vec = self.cache.lookup(digest, prefix, t)
                if vec is not None:
                    out[i] = vec
                    self.hits += 1
                else:
                    missing.append(i)
                    self.misses += 1
        else:
            missing = list(range(len(texts)))
            self.misses += len(texts)
        batch_size = max(1, self.entry.batch_size)
        for start in range(0, len(missing), batch_size):
            idxs = missing[start : start + batch_size]
            # decision 22: never silently truncate; truncate=False makes overlong input
            # a loud HTTP 400 from the server.
            res = self.client.embed(self.name, [prefix + texts[i] for i in idxs], truncate=False)
            for i, vec in zip(idxs, res.embeddings, strict=True):
                out[i] = vec
                if self.cache is not None:
                    self.cache.store(digest, prefix, texts[i], vec)
            # belt and braces: if the server reported a token count above the model's
            # context size, fail loudly even if it did not error (decision 22).
            if res.prompt_eval_count is not None and self.context_length is not None:
                per_input = res.prompt_eval_count / max(1, len(idxs))
                if per_input > self.context_length:
                    raise OllamaError(
                        f"model {self.name} embedded {res.prompt_eval_count} tokens for "
                        f"{len(idxs)} input(s) but context length is {self.context_length}"
                    )
        result: list[list[float]] = []
        for v in out:
            if v is None:  # only possible on a cache/batch bug — fail loudly, never guess
                raise OllamaError(f"internal error: missing embedding for model {self.name}")
            result.append(v)
        return result

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed_with_prefix(self.entry.doc_prefix, texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed_with_prefix(self.entry.query_prefix, [text])[0]


class FakeEmbedder:
    """Deterministic hash-based vectors for tests/CI. dim defaults to 64.

    The vector is a seeded PRNG stream normalised to unit length, so cosine similarity
    behaves sanely; identical texts give identical vectors, different texts (almost
    surely) differ. Prefixes are part of the hashed input, so doc/query prefixes still
    produce different vectors (decision 18 semantics preserved).
    """

    def __init__(
        self, name: str = "fake", dim: int = 64, doc_prefix: str = "", query_prefix: str = ""
    ) -> None:
        self.name = name
        self.dim = dim
        self.doc_prefix = doc_prefix
        self.query_prefix = query_prefix

    def _vec(self, prefix: str, text: str) -> list[float]:
        seed = int.from_bytes(
            hashlib.sha256((prefix + "\x00" + text).encode("utf-8")).digest()[:8], "big"
        )
        rng = random.Random(seed)
        vec = [rng.uniform(-1.0, 1.0) for _ in range(self.dim)]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(self.doc_prefix, t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(self.query_prefix, text)
