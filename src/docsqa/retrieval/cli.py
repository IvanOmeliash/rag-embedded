"""`docsqa search` — debugging tool over a built index. NOT one of the planned pipeline
commands (fetch/ingest/index/ask/eval/report/baseline); added for Stage 3c inspection."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from docsqa.config import load_default_config
from docsqa.retrieval.loader import EmbedderFactory, RetrievalSetupError, load_retriever


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def run_search(args, embedder_factory: EmbedderFactory | None = None) -> int:
    """embedder_factory is the single injection point for tests (FakeEmbedder);
    production leaves it None and gets the real Ollama-backed embedder."""
    try:
        cfg = load_default_config(args.default_config)
    except Exception as exc:
        _err(f"cannot load config: {exc}")
        return 1
    embedder_name = args.embedder or cfg.embedder
    strategy = args.chunking or cfg.chunking.strategy
    retriever_kind = args.retriever or cfg.retriever
    if retriever_kind not in ("vector", "bm25", "hybrid"):
        _err(f"unknown retriever {retriever_kind!r} — expected vector | bm25 | hybrid")
        return 1
    top = args.top if args.top is not None else cfg.retrieval_depth
    try:
        retriever, chunks_by_id, _meta = load_retriever(
            retriever_kind,
            embedder_name,
            strategy,
            cfg,
            chunks_root=Path(args.chunks_root),
            index_root=Path(args.index_root),
            cache_path=Path(args.cache),
            embedder_factory=embedder_factory,
        )
        hits = retriever.retrieve(args.query, depth=top)
    except RetrievalSetupError as exc:
        _err(str(exc))
        return 1
    except Exception as exc:  # Ollama down etc. — clean message, no traceback
        _err(f"{type(exc).__name__}: {exc}")
        return 1

    if args.json:
        out = [
            {
                "rank": h.rank,
                "chunk_id": h.chunk_id,
                "score": h.score,
                "source": h.source,
                "file": chunks_by_id[h.chunk_id]["file"] if h.chunk_id in chunks_by_id else None,
                "heading_path": chunks_by_id[h.chunk_id]["heading_path"]
                if h.chunk_id in chunks_by_id
                else None,
                "body_preview": " ".join(chunks_by_id[h.chunk_id]["body"].split())[:120]
                if h.chunk_id in chunks_by_id
                else None,
            }
            for h in hits
        ]
        print(
            json.dumps(
                {"query": args.query, "retriever": retriever_kind, "results": out},
                ensure_ascii=False,
            )
        )
        return 0

    print(
        f"query: {args.query!r}  retriever={retriever_kind} "
        f"embedder={embedder_name} chunking={strategy} top={top}"
    )
    for h in hits:
        c = chunks_by_id.get(h.chunk_id, {})
        heading = " > ".join(c.get("heading_path", []))
        body = " ".join(c.get("body", "").split())[:120]
        print(f"{h.rank:>3}  {h.score:.6f}  {h.chunk_id}  {c.get('file', '?')}")
        if heading:
            print(f"      {heading}")
        print(f"      {body}")
    return 0
