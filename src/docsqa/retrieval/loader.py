"""Load retrievers + chunk lookup from disk, shared by `docsqa search` and eval later."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from docsqa.config import DefaultConfig
from docsqa.index.bm25 import BM25Index
from docsqa.index.build import load_chunks
from docsqa.index.chroma_store import ChromaStore, collection_name
from docsqa.index.embed_cache import EmbedCache
from docsqa.index.embedder import Embedder, OllamaEmbedder
from docsqa.llm import OllamaClient, OllamaError
from docsqa.retrieval.base import Retriever
from docsqa.retrieval.bm25 import BM25Retriever
from docsqa.retrieval.hybrid import HybridRetriever
from docsqa.retrieval.vector import VectorRetriever


class RetrievalSetupError(Exception):
    """Clean one-line failure (missing index, Ollama down, ...)."""


def load_chunks_map(chunks_root: Path, strategy: str) -> tuple[dict[str, dict], dict]:
    chunks, meta = load_chunks(chunks_root, strategy)
    return {c["chunk_id"]: c for c in chunks}, meta


def guard_index_ids(
    kind: str,
    index_ids: set[str],
    chunks_by_id: dict[str, dict],
    strategy: str,
    embedder_name: str,
) -> None:
    """Stale-index guard: the index must contain EXACTLY the chunk_id set of the current
    chunks.jsonl (chunk_id depends on the chunk text, so any text change shows up here).
    Raises RetrievalSetupError with the rebuild command on any difference."""
    cur = set(chunks_by_id)
    missing = sorted(cur - index_ids)  # in chunks.jsonl but not in the index
    extra = sorted(index_ids - cur)  # in the index but no longer in chunks.jsonl
    if missing or extra:
        raise RetrievalSetupError(
            f"stale index ({kind}, chunking={strategy}): chunks.jsonl has {len(cur)} ids, "
            f"index has {len(index_ids)}; missing from index: {len(missing)} "
            f"{missing[:5]}{'...' if len(missing) > 5 else ''}, "
            f"extra in index: {len(extra)} {extra[:5]}{'...' if len(extra) > 5 else ''} — "
            f"rebuild with `docsqa index --embedder {embedder_name} --chunking {strategy}`"
        )


def make_embedder(cfg: DefaultConfig, embedder_name: str, cache_path: Path) -> Embedder:
    if embedder_name not in cfg.embedders:
        raise RetrievalSetupError(
            f"unknown embedder {embedder_name!r} — known: {sorted(cfg.embedders)}"
        )
    client = OllamaClient(cfg.ollama_host)
    try:
        cache = EmbedCache(cache_path)
        return OllamaEmbedder(client, embedder_name, cfg.embedders[embedder_name], cache=cache)
    except OllamaError as exc:
        raise RetrievalSetupError(str(exc)) from exc


EmbedderFactory = Callable[[DefaultConfig, str, Path], Embedder]


def load_retriever(
    kind: str,
    embedder_name: str,
    strategy: str,
    cfg: DefaultConfig,
    chunks_root: Path,
    index_root: Path,
    cache_path: Path,
    embedder: Embedder | None = None,  # deprecated convenience: direct injection
    embedder_factory: EmbedderFactory | None = None,  # tests inject a FakeEmbedder factory
) -> tuple[Retriever, dict[str, dict], dict]:
    """Build a retriever over the on-disk indexes.

    Returns (retriever, chunks_by_id, chunks_meta).

    The BM25 path is pure local file reads: it never constructs a Chroma client or an
    Ollama client/embedder and makes NO network call (CI must not need Ollama).
    Vector/hybrid obtain their embedder via `embedder_factory` (default make_embedder);
    tests pass a factory returning FakeEmbedder.
    """
    if kind not in ("vector", "bm25", "hybrid"):
        raise RetrievalSetupError(f"unknown retriever {kind!r} — expected vector | bm25 | hybrid")
    chunks_by_id, chunks_meta = load_chunks_map(chunks_root, strategy)
    bm25_path = index_root / "bm25" / strategy / "index.json"
    if not bm25_path.is_file():
        raise RetrievalSetupError(
            f"{bm25_path} missing — run `docsqa index --chunking {strategy}` first"
        )
    bm25_index = BM25Index.load(bm25_path)
    if kind == "bm25":
        guard_index_ids(kind, set(bm25_index.doc_ids), chunks_by_id, strategy, embedder_name)
        # NO Chroma store, NO embedder, NO Ollama: metadata comes from chunks meta.json.
        return BM25Retriever(bm25_index), chunks_by_id, chunks_meta

    parser_version = chunks_meta.get("parser_version", "unknown")
    col_name = collection_name(embedder_name, strategy, parser_version)
    store = ChromaStore(index_root / "chroma")
    if not store.has_collection(col_name):
        raise RetrievalSetupError(
            f"collection {col_name!r} not found under {index_root / 'chroma'} — "
            f"run `docsqa index --embedder {embedder_name} --chunking {strategy}` first"
        )
    guard_index_ids(kind, set(store.all_ids(col_name)), chunks_by_id, strategy, embedder_name)
    if kind == "hybrid":
        guard_index_ids(kind, set(bm25_index.doc_ids), chunks_by_id, strategy, embedder_name)
    if embedder is None:
        factory = embedder_factory or make_embedder
        embedder = factory(cfg, embedder_name, cache_path)
    vector = VectorRetriever(store, col_name, embedder)
    bm25 = BM25Retriever(bm25_index)
    if kind == "vector":
        return vector, chunks_by_id, chunks_meta
    return (
        HybridRetriever(
            vector, bm25, rrf_k=cfg.hybrid.rrf_k, candidate_depth=cfg.hybrid.candidate_depth
        ),
        chunks_by_id,
        chunks_meta,
    )
