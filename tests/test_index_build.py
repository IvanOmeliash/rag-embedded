"""Index build tests with FakeEmbedder — no Ollama, no network (CI-safe)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docsqa.index.bm25 import BM25Index
from docsqa.index.build import load_chunks, run_index
from docsqa.index.chroma_store import ChromaStore, collection_name
from docsqa.index.embedder import FakeEmbedder


def _write_chunks(root: Path, strategy: str = "heading", n: int = 6) -> None:
    d = root / "chunks" / strategy
    d.mkdir(parents=True, exist_ok=True)
    chunks = []
    for i in range(n):
        chunks.append(
            {
                "chunk_id": f"c_{i:04d}",
                "strategy": strategy,
                "file": f"docs/en/api-guides/f{i}.rst",
                "section_ids": [f"f{i}.rst > S{i}"],
                "heading_path": [f"S{i}"],
                "kind": "text",
                "index_in_section": 0,
                "body": f"body text {i} about uart pins and jtag",
                "text": f"S{i}\n\nbody text {i} about uart pins and jtag",
                "tokens": 10 + i,
                "char_start": 0,
                "char_end": 20,
                "locations": [],
            }
        )
    (d / "chunks.jsonl").write_text(
        "".join(json.dumps(c, sort_keys=True) + "\n" for c in chunks), encoding="utf-8"
    )
    (d / "meta.json").write_text(
        json.dumps(
            {
                "parser_version": "2d.1",
                "corpus": {"repo_url": "x", "tag": "v6.1.1", "commit": "abc"},
                "chunking_config_sha256": "00" * 32,
                "strategy": strategy,
            }
        ),
        encoding="utf-8",
    )


def _write_manifest(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "MANIFEST.json").write_text(
        json.dumps({"repo_url": "x", "tag": "v6.1.1", "commit": "abc"}), encoding="utf-8"
    )


def _default_yaml(root: Path) -> Path:
    # reuse the repo's real default.yaml
    return Path(__file__).resolve().parents[1] / "config" / "default.yaml"


def test_run_index_builds_everything(tmp_path, capsys):
    _write_chunks(tmp_path, n=6)
    _write_manifest(tmp_path / "corpus")
    rc = run_index(
        embedder_name="bge-m3",
        strategy="heading",
        default_config_path=_default_yaml(tmp_path),
        chunks_root=tmp_path / "chunks",
        out_root=tmp_path / "index",
        cache_path=tmp_path / "cache.sqlite",
        manifest_path=tmp_path / "corpus" / "MANIFEST.json",
        embedder=FakeEmbedder(dim=32),
    )
    assert rc == 0, capsys.readouterr().err
    meta = json.loads((tmp_path / "index" / "bge-m3__heading" / "meta.json").read_text())
    assert meta["chunk_count"] == 6
    assert meta["vector_dim"] == 32
    assert meta["parser_version"] == "2d.1"
    assert meta["corpus"]["tag"] == "v6.1.1"
    assert meta["embedder"]["doc_prefix"] == ""  # bge-m3: no prefix (decision 18)
    assert meta["model_digest"] == "fake:fake"
    # injected FakeEmbedder has no cache -> no hits/misses counted
    assert meta["cache"]["hits"] == 0 and meta["cache"]["misses"] == 0
    col = collection_name("bge-m3", "heading", "2d.1")
    assert meta["collection"] == col
    store = ChromaStore(tmp_path / "index" / "chroma")
    assert store.count(col) == 6
    bm25 = BM25Index.load(tmp_path / "index" / "bm25" / "heading" / "index.json")
    assert bm25.doc_ids == [f"c_{i:04d}" for i in range(6)]
    assert "sizes_bytes" in meta and meta["sizes_bytes"]["bm25_index"] > 0


def test_run_index_rebuild_idempotent(tmp_path):
    _write_chunks(tmp_path, n=6)
    _write_manifest(tmp_path / "corpus")
    kwargs = dict(
        embedder_name="bge-m3",
        strategy="heading",
        default_config_path=_default_yaml(tmp_path),
        chunks_root=tmp_path / "chunks",
        out_root=tmp_path / "index",
        cache_path=tmp_path / "cache.sqlite",
        manifest_path=tmp_path / "corpus" / "MANIFEST.json",
        embedder=FakeEmbedder(dim=32),
    )
    assert run_index(**kwargs) == 0
    store = ChromaStore(tmp_path / "index" / "chroma")
    col = collection_name("bge-m3", "heading", "2d.1")
    assert store.count(col) == 6
    assert run_index(**kwargs) == 0  # rebuild: warm cache, same count, no duplicates
    assert store.count(col) == 6
    meta = json.loads((tmp_path / "index" / "bge-m3__heading" / "meta.json").read_text())
    assert meta["chunk_count"] == 6  # warm-cache rebuild: same chunk count, no duplicates


def test_run_index_missing_chunks_clean_error(tmp_path, capsys):
    _write_manifest(tmp_path / "corpus")
    rc = run_index(
        embedder_name="bge-m3",
        strategy="heading",
        default_config_path=_default_yaml(tmp_path),
        chunks_root=tmp_path / "chunks",
        out_root=tmp_path / "index",
        cache_path=tmp_path / "cache.sqlite",
        manifest_path=tmp_path / "corpus" / "MANIFEST.json",
        embedder=FakeEmbedder(),
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "docsqa ingest" in err and "Traceback" not in err


def test_run_index_missing_manifest_clean_error(tmp_path, capsys):
    _write_chunks(tmp_path)
    rc = run_index(
        embedder_name="bge-m3",
        strategy="heading",
        default_config_path=_default_yaml(tmp_path),
        chunks_root=tmp_path / "chunks",
        out_root=tmp_path / "index",
        cache_path=tmp_path / "cache.sqlite",
        manifest_path=tmp_path / "corpus" / "MANIFEST.json",
        embedder=FakeEmbedder(),
    )
    assert rc == 1
    assert "docsqa fetch" in capsys.readouterr().err


def test_run_index_unknown_embedder(tmp_path, capsys):
    _write_chunks(tmp_path)
    _write_manifest(tmp_path / "corpus")
    rc = run_index(
        embedder_name="nope",
        strategy="heading",
        default_config_path=_default_yaml(tmp_path),
        chunks_root=tmp_path / "chunks",
        out_root=tmp_path / "index",
        cache_path=tmp_path / "cache.sqlite",
        manifest_path=tmp_path / "corpus" / "MANIFEST.json",
        embedder=FakeEmbedder(),
    )
    assert rc == 1
    assert "unknown embedder" in capsys.readouterr().err


def test_load_chunks_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="docsqa ingest"):
        load_chunks(tmp_path, "heading")
