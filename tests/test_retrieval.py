"""Retriever tests (decision 21): RRF math incl. ties, depth/rank invariants,
determinism, vector/bm25 retrievers over tmp on-disk indexes, `docsqa search` smoke."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docsqa.index.bm25 import BM25Index
from docsqa.index.chroma_store import ChromaStore, collection_name
from docsqa.index.embedder import FakeEmbedder
from docsqa.retrieval.base import Hit
from docsqa.retrieval.bm25 import BM25Retriever
from docsqa.retrieval.cli import run_search
from docsqa.retrieval.hybrid import HybridRetriever, rrf_fuse
from docsqa.retrieval.loader import RetrievalSetupError, load_retriever
from docsqa.retrieval.vector import VectorRetriever


def _hits(pairs, source):
    return [Hit(chunk_id=c, score=s, rank=i + 1, source=source) for i, (c, s) in enumerate(pairs)]


def test_rrf_hand_computed_with_tie():
    # vector: a(1), b(2); bm25: b(1), c(2). k=60, depth 20.
    v = _hits([("a", 0.9), ("b", 0.8)], "vector")
    b = _hits([("b", 5.0), ("c", 1.0)], "bm25")
    out = rrf_fuse([v, b], rrf_k=60, depth=20)
    # scores: b = 1/62 + 1/61; a = 1/61; c = 1/62
    s_b = 1 / 62 + 1 / 61
    s_a = 1 / 61
    s_c = 1 / 62
    assert [h.chunk_id for h in out] == ["b", "a", "c"]
    assert out[0].score == pytest.approx(s_b)
    assert out[1].score == pytest.approx(s_a)
    assert out[2].score == pytest.approx(s_c)
    assert [h.rank for h in out] == [1, 2, 3]
    assert all(h.source == "hybrid" for h in out)


def test_rrf_tie_broken_by_chunk_id():
    v = _hits([("b", 1.0)], "vector")
    b = _hits([("a", 1.0)], "bm25")
    out = rrf_fuse([v, b], rrf_k=60, depth=20)
    assert out[0].score == out[1].score
    assert [h.chunk_id for h in out] == ["a", "b"]  # equal RRF -> chunk_id ascending


def test_rrf_depth_limit():
    v = _hits([(f"c{i}", 1.0) for i in range(30)], "vector")
    b = _hits([(f"d{i}", 1.0) for i in range(30)], "bm25")
    out = rrf_fuse([v, b], rrf_k=60, depth=20)
    assert len(out) == 20
    assert [h.rank for h in out] == list(range(1, 21))


class StubRetriever:
    def __init__(self, hits):
        self._hits = hits

    def retrieve(self, query, depth=20):
        return self._hits[:depth]


def test_hybrid_retriever_uses_candidate_depth_and_depth():
    v = StubRetriever(_hits([(f"v{i}", 1.0 - i * 0.01) for i in range(60)], "vector"))
    b = StubRetriever(_hits([(f"b{i}", 9.0) for i in range(60)], "bm25"))
    h = HybridRetriever(v, b, rrf_k=60, candidate_depth=50)
    out = h.retrieve("q", depth=20)
    assert len(out) == 20
    assert [x.rank for x in out] == list(range(1, 21))
    again = h.retrieve("q", depth=20)
    assert out == again  # deterministic


def _build_tmp_index(tmp_path, n=8):
    chunks_root = tmp_path / "chunks" / "heading"
    chunks_root.mkdir(parents=True)
    chunks = []
    for i in range(n):
        chunks.append(
            {
                "chunk_id": f"c{i}",
                "file": f"f{i}.rst",
                "heading_path": [f"H{i}"],
                "body": f"body about topic {i} uart jtag",
                "text": f"H{i}\n\nbody about topic {i} uart jtag",
            }
        )
    (chunks_root / "chunks.jsonl").write_text(
        "".join(json.dumps(c, sort_keys=True) + "\n" for c in chunks), encoding="utf-8"
    )
    (chunks_root / "meta.json").write_text(json.dumps({"parser_version": "2d.1"}), encoding="utf-8")
    index_root = tmp_path / "index"
    store = ChromaStore(index_root / "chroma")
    emb = FakeEmbedder(dim=32)
    col = collection_name("bge-m3", "heading", "2d.1")
    store.rebuild(
        col,
        [c["chunk_id"] for c in chunks],
        emb.embed_documents([c["text"] for c in chunks]),
        metadatas=[{"file": c["file"]} for c in chunks],
    )
    bm25 = BM25Index.build([c["chunk_id"] for c in chunks], [c["text"] for c in chunks])
    bm25.save(index_root / "bm25" / "heading" / "index.json")
    return chunks, emb, col


def test_vector_and_bm25_retrievers_over_tmp_index(tmp_path):
    chunks, emb, col = _build_tmp_index(tmp_path)
    store = ChromaStore(tmp_path / "index" / "chroma")
    v = VectorRetriever(store, col, emb)
    hits = v.retrieve("uart jtag topic", depth=5)
    assert 1 <= len(hits) <= 5
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))
    assert all(h.source == "vector" for h in hits)
    assert v.retrieve("uart jtag topic", depth=5) == hits  # deterministic

    bm25 = BM25Retriever(BM25Index.load(tmp_path / "index" / "bm25" / "heading" / "index.json"))
    bh = bm25.retrieve("uart jtag", depth=5)
    assert all(h.source == "bm25" for h in bh)
    assert [h.rank for h in bh] == list(range(1, len(bh) + 1))
    # every hit id must exist in the chunk set
    ids = {c["chunk_id"] for c in chunks}
    assert all(h.chunk_id in ids for h in bh + hits)


def _cfg(tmp_path):
    from docsqa.config import load_default_config

    return load_default_config(Path(__file__).resolve().parents[1] / "config" / "default.yaml")


def test_load_retriever_hybrid_and_missing_collection(tmp_path):
    chunks, emb, col = _build_tmp_index(tmp_path)
    cfg = _cfg(tmp_path)
    r, by_id, meta = load_retriever(
        "hybrid",
        "bge-m3",
        "heading",
        cfg,
        chunks_root=tmp_path / "chunks",
        index_root=tmp_path / "index",
        cache_path=tmp_path / "c.sqlite",
        embedder=emb,
    )
    assert isinstance(r, HybridRetriever)
    hits = r.retrieve("uart", depth=20)
    assert len(hits) <= 20 and all(h.source == "hybrid" for h in hits)
    assert set(by_id) == {c["chunk_id"] for c in chunks}
    # a different embedder has no collection -> clean "run docsqa index" error
    with pytest.raises(RetrievalSetupError, match="docsqa index"):
        load_retriever(
            "vector",
            "nomic-embed-text",
            "heading",
            cfg,
            chunks_root=tmp_path / "chunks",
            index_root=tmp_path / "index",
            cache_path=tmp_path / "c.sqlite",
            embedder=emb,
        )


def _search_args(tmp_path, query="uart pins", **kw):
    import argparse

    return argparse.Namespace(
        query=query,
        retriever=kw.get("retriever", "bm25"),
        embedder=kw.get("embedder", "bge-m3"),
        chunking=kw.get("chunking", "heading"),
        top=kw.get("top", 5),
        json=kw.get("json", False),
        default_config=str(Path(__file__).resolve().parents[1] / "config" / "default.yaml"),
        chunks_root=str(tmp_path / "chunks"),
        index_root=str(tmp_path / "index"),
        cache=str(tmp_path / "c.sqlite"),
    )


def _fake_factory(cfg, name, cache_path):
    """Injectable embedder factory: tests never construct a real Ollama client."""
    return FakeEmbedder(dim=32)


def test_search_cli_bm25_makes_zero_network_calls(tmp_path, capsys):
    """BM25 search must work with the network guard active: any urlopen/socket call
    raises NetworkBlockedError, so a green run proves zero network calls."""
    import urllib.request

    from conftest import NetworkBlockedError

    _build_tmp_index(tmp_path)
    with pytest.raises(NetworkBlockedError):
        urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=1)
    rc = run_search(_search_args(tmp_path), embedder_factory=_fake_factory)
    assert rc == 0
    out = capsys.readouterr().out
    assert "retriever=bm25" in out
    assert any(f"c{i}" in out for i in range(8))


def test_search_cli_vector_and_hybrid_with_injected_fake_embedder(tmp_path, capsys):
    """Vector/hybrid search CLI through the injectable factory (FakeEmbedder)."""
    _build_tmp_index(tmp_path)
    for kind in ("vector", "hybrid"):
        rc = run_search(_search_args(tmp_path, retriever=kind), embedder_factory=_fake_factory)
        assert rc == 0
        out = capsys.readouterr().out
        assert f"retriever={kind}" in out


def test_search_cli_json_and_missing_index(tmp_path, capsys):
    _build_tmp_index(tmp_path)
    rc = run_search(
        _search_args(tmp_path, json=True, retriever="bm25"), embedder_factory=_fake_factory
    )
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["retriever"] == "bm25" and data["results"]
    assert set(data["results"][0]) >= {
        "rank",
        "chunk_id",
        "score",
        "file",
        "heading_path",
        "body_preview",
    }
    # missing index -> clean error, exit 1, no traceback
    rc = run_search(_search_args(tmp_path, chunking="fixed"), embedder_factory=_fake_factory)
    assert rc == 1
    err = capsys.readouterr().err
    assert "error:" in err and "Traceback" not in err


def test_stale_index_guard_all_kinds(tmp_path):
    """Part B: load_retriever refuses an index whose id set differs from chunks.jsonl."""
    from docsqa.corpus.chunking import chunk_id_for

    chunks, emb, col = _build_tmp_index(tmp_path)
    cfg = _cfg(tmp_path)

    def load(kind):
        return load_retriever(
            kind,
            "bge-m3",
            "heading",
            cfg,
            chunks_root=tmp_path / "chunks",
            index_root=tmp_path / "index",
            cache_path=tmp_path / "c.sqlite",
            embedder=emb,
        )

    # consistent index passes for every retriever kind
    for kind in ("vector", "bm25", "hybrid"):
        r, by_id, _meta = load(kind)
        assert set(by_id) == {c["chunk_id"] for c in chunks}

    # tamper: change one body and recompute its id (as a re-ingest would)
    p = tmp_path / "chunks" / "heading" / "chunks.jsonl"
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]
    rows[3]["body"] = "completely different body about wifi ble"
    rows[3]["text"] = "H3\n\ncompletely different body about wifi ble"
    rows[3]["chunk_id"] = chunk_id_for(rows[3]["body"], "heading", rows[3]["file"], 0, 0)
    p.write_text("".join(json.dumps(c, sort_keys=True) + "\n" for c in rows), encoding="utf-8")

    for kind in ("vector", "bm25", "hybrid"):
        with pytest.raises(RetrievalSetupError) as ei:
            load(kind)
        msg = str(ei.value)
        assert "stale index" in msg and kind in msg and "heading" in msg
        assert "missing from index: 1" in msg and "extra in index: 1" in msg
        assert "docsqa index --embedder bge-m3 --chunking heading" in msg
