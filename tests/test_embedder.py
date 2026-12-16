"""Embedder tests: FakeEmbedder determinism, OllamaEmbedder caching with a stub client."""

from __future__ import annotations

import math

import pytest

from docsqa.config import EmbedderEntry
from docsqa.index.embed_cache import EmbedCache
from docsqa.index.embedder import FakeEmbedder, OllamaEmbedder
from docsqa.llm import ModelInfo, OllamaError


def test_fake_embedder_deterministic_unit_norm():
    e = FakeEmbedder(dim=64)
    a = e.embed_documents(["hello", "world"])
    b = e.embed_documents(["hello", "world"])
    assert a == b
    assert a[0] != a[1]
    assert all(abs(math.sqrt(sum(v * v for v in vec)) - 1.0) < 1e-9 for vec in a)
    assert len(a[0]) == 64


def test_fake_embedder_prefixes_change_vector():
    e = FakeEmbedder(doc_prefix="search_document: ", query_prefix="search_query: ")
    assert e.embed_documents(["x"])[0] != e.embed_query("x")


class StubClient:
    """Stands in for OllamaClient: records calls, returns fixed-dim vectors."""

    def __init__(self, dim=8, fail_on_overlong=False, context=2048):
        self.dim = dim
        self.calls: list[list[str]] = []
        self.fail_on_overlong = fail_on_overlong
        self.context = context

    def model_info(self, model):
        return ModelInfo(
            name=model,
            digest="deadbeef",
            context_length=self.context,
            embedding_length=self.dim,
            capabilities=["embedding"],
        )

    def embed(self, model, inputs, truncate=False):
        assert truncate is False
        self.calls.append(list(inputs))
        if self.fail_on_overlong and any(len(t) > 100 for t in inputs):
            raise OllamaError(
                "Ollama POST /api/embed -> HTTP 400: the input length exceeds the context length"
            )
        from docsqa.llm import EmbedResult

        return EmbedResult(
            embeddings=[[float(len(t))] * self.dim for t in inputs],
            prompt_eval_count=sum(len(t.split()) for t in inputs),
        )


def test_ollama_embedder_caches_and_counts(tmp_path):
    client = StubClient()
    entry = EmbedderEntry(doc_prefix="doc: ", query_prefix="q: ", batch_size=2)
    with EmbedCache(tmp_path / "c.sqlite") as cache:
        emb = OllamaEmbedder(client, "fake-embed", entry, cache=cache)
        assert emb.dim == 8
        v1 = emb.embed_documents(["aa", "bb", "cc"])
        assert emb.misses == 3 and emb.hits == 0
        assert len(client.calls) == 2  # batch_size=2 -> 2 requests
        assert client.calls[0] == ["doc: aa", "doc: bb"]  # doc prefix applied
        v2 = emb.embed_documents(["aa", "bb", "cc"])
        assert v1 == v2
        assert emb.hits == 3 and emb.misses == 3  # all from cache, no new calls
        assert len(client.calls) == 2
        q = emb.embed_query("aa")
        assert q != v1[0]  # query prefix -> different vector than doc prefix
        assert client.calls[-1] == ["q: aa"]


def test_ollama_embedder_missing_model():
    class NoModel(StubClient):
        def model_info(self, model):
            raise OllamaError(f"model {model!r} not found — `ollama pull {model}`")

    with pytest.raises(OllamaError, match="ollama pull"):
        OllamaEmbedder(NoModel(), "nope", EmbedderEntry())


def test_ollama_embedder_overlong_fails_loudly(tmp_path):
    client = StubClient(fail_on_overlong=True)
    emb = OllamaEmbedder(client, "fake-embed", EmbedderEntry(), cache=EmbedCache(tmp_path / "c.db"))
    with pytest.raises(OllamaError, match="exceeds the context length"):
        emb.embed_documents(["x" * 500])
