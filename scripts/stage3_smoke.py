"""Stage 3c probe: smoke queries, near-duplicate check, latency. NOT run in CI.

Usage: python scripts/stage3_smoke.py [--strategy heading] [--top 5] [--depth 20]
       [--embedders bge-m3,nomic-embed-text] [--repeat 5]
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docsqa.config import load_default_config  # noqa: E402
from docsqa.index.bm25 import BM25Index  # noqa: E402
from docsqa.index.chroma_store import ChromaStore, collection_name  # noqa: E402
from docsqa.retrieval.base import Hit  # noqa: E402
from docsqa.retrieval.bm25 import BM25Retriever  # noqa: E402
from docsqa.retrieval.hybrid import HybridRetriever  # noqa: E402
from docsqa.retrieval.loader import load_chunks_map, make_embedder  # noqa: E402
from docsqa.retrieval.vector import VectorRetriever  # noqa: E402

QUERIES = [
    "How do I install ESP-IDF on Windows?",
    "What is the maximum clock speed for SPI master?",
    "How can I debug my board over JTAG?",
    "How does LEDC fade work?",
    "What pins does the UART use by default?",
    "Як встановити ESP-IDF на Windows?",
    "Як налаштувати піни UART?",
]

WORD = re.compile(r"\w+", re.UNICODE)


def jaccard(a: str, b: str) -> float:
    sa, sb = set(WORD.findall(a.lower())), set(WORD.findall(b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(q * len(vals)))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="heading")
    ap.add_argument("--chunks-root", default="data/chunks")
    ap.add_argument("--index-root", default="data/index")
    ap.add_argument("--cache", default="data/embed_cache.sqlite")
    ap.add_argument("--default-config", default="config/default.yaml")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--depth", type=int, default=20)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--embedders", default="bge-m3,nomic-embed-text")
    args = ap.parse_args()

    cfg = load_default_config(args.default_config)
    chunks_by_id, chunks_meta = load_chunks_map(Path(args.chunks_root), args.strategy)
    parser_version = chunks_meta.get("parser_version", "unknown")
    store = ChromaStore(Path(args.index_root) / "chroma")
    bm25 = BM25Index.load(Path(args.index_root) / "bm25" / args.strategy / "index.json")

    for embedder_name in args.embedders.split(","):
        embedder = make_embedder(cfg, embedder_name, Path(args.cache))
        col = collection_name(embedder_name, args.strategy, parser_version)
        vector = VectorRetriever(store, col, embedder)
        bm25r = BM25Retriever(bm25)
        hybrid = HybridRetriever(
            vector, bm25r, rrf_k=cfg.hybrid.rrf_k, candidate_depth=cfg.hybrid.candidate_depth
        )
        retrievers = {"vector": vector, "bm25": bm25r, "hybrid": hybrid}
        print(
            f"\n########## embedder={embedder_name} "
            f"strategy={args.strategy} collection={col} ##########"
        )
        for q in QUERIES:
            print(f"\n=== QUERY: {q} ===")
            hybrid_hits: list[Hit] = []
            for kind, r in retrievers.items():
                hits = r.retrieve(q, depth=args.depth)
                if kind == "hybrid":
                    hybrid_hits = hits
                print(f"--- {kind} top {args.top} ---")
                for h in hits[: args.top]:
                    c = chunks_by_id[h.chunk_id]
                    heading = " > ".join(c["heading_path"])
                    body = " ".join(c["body"].split())[:120]
                    print(f"  {h.rank:>2} {h.score:.6f} {h.chunk_id} {c['file']}")
                    if heading:
                        print(f"       {heading}")
                    print(f"       {body}")
            # near-duplicate check on top-`depth` hybrid: Jaccard on token sets of body
            top = hybrid_hits[: args.depth]
            bodies = [chunks_by_id[h.chunk_id]["body"] for h in top]
            identical = 0
            near = 0
            for i in range(len(top)):
                for j in range(i):
                    if bodies[i] == bodies[j]:
                        identical += 1
                        break
                    if jaccard(bodies[i], bodies[j]) > 0.9:
                        near += 1
                        break
            print(
                f"  near-dup (top {len(top)} hybrid, Jaccard>0.9 on body tokens vs any "
                f"better-ranked): identical={identical} near={near}"
            )
        # latency: repeat each query, split query-embedding vs search time
        print(f"\n--- latency embedder={embedder_name} (repeat {args.repeat}) ---")
        for kind, r in retrievers.items():
            emb_times: list[float] = []
            search_times: list[float] = []
            for q in QUERIES:
                for _ in range(args.repeat):
                    if kind == "bm25":
                        t0 = time.perf_counter()
                        r.retrieve(q, depth=args.depth)
                        search_times.append(time.perf_counter() - t0)
                    else:
                        t0 = time.perf_counter()
                        qvec = embedder.embed_query(q)
                        emb_times.append(time.perf_counter() - t0)
                        t1 = time.perf_counter()
                        if kind == "vector":
                            store.query(col, qvec, args.depth)
                        else:
                            v = [
                                Hit(chunk_id=c, score=s, rank=i + 1, source="vector")
                                for i, (c, s) in enumerate(
                                    store.query(col, qvec, cfg.hybrid.candidate_depth)
                                )
                            ]
                            b = bm25r.retrieve(q, cfg.hybrid.candidate_depth)
                            from docsqa.retrieval.hybrid import rrf_fuse

                            rrf_fuse([v, b], rrf_k=cfg.hybrid.rrf_k, depth=args.depth)
                        search_times.append(time.perf_counter() - t1)
            line = (
                f"  {kind}: search p50={pct(search_times, 0.5) * 1000:.1f}ms "
                f"p95={pct(search_times, 0.95) * 1000:.1f}ms"
            )
            if emb_times:
                line += (
                    f" | query-embed p50={pct(emb_times, 0.5) * 1000:.1f}ms "
                    f"p95={pct(emb_times, 0.95) * 1000:.1f}ms"
                )
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
