"""Stage 3a probe: embedding timing. Embeds N chunks (seed 0) per model in batches of
batch_size and extrapolates to the full chunk count. Not run in CI.

Usage: python scripts/time_embed.py [--strategy heading] [--n 50] [--seed 0]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docsqa.llm import OllamaClient, OllamaError  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="heading")
    ap.add_argument("--chunks-root", default="data/chunks")
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--models", default="bge-m3,nomic-embed-text")
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--ollama-host", default="http://localhost:11434")
    args = ap.parse_args()

    chunks_path = Path(args.chunks_root) / args.strategy / "chunks.jsonl"
    all_chunks = [
        json.loads(line) for line in chunks_path.read_text(encoding="utf-8").splitlines() if line
    ]
    sample = random.Random(args.seed).sample(all_chunks, min(args.n, len(all_chunks)))
    total = len(all_chunks)
    print(f"timing on {len(sample)} of {total} chunks from {chunks_path} (seed {args.seed})")

    client = OllamaClient(args.ollama_host)
    for model in args.models.split(","):
        model = model.strip()
        try:
            info = client.model_info(model)
        except OllamaError as exc:
            print(f"[{model}] ERROR: {exc}")
            return 1
        texts = [c["text"] for c in sample]
        t0 = time.perf_counter()
        n_vec = 0
        for start in range(0, len(texts), args.batch_size):
            res = client.embed(model, texts[start : start + args.batch_size], truncate=False)
            n_vec += len(res.embeddings)
        dt = time.perf_counter() - t0
        per_chunk = dt / max(1, n_vec)
        extrap = per_chunk * total
        print(
            f"[{model}] {n_vec} chunks in {dt:.2f}s -> {per_chunk * 1000:.1f} ms/chunk; "
            f"extrapolated for {total} chunks: {extrap:.0f}s = {extrap / 60:.1f} min "
            f"(context_length={info.context_length})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
