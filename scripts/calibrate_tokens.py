"""Stage 3a probe: calibrate the decision-17 token regex against the REAL embedder
tokenizers. Not run in CI. Embeds 100 random chunks (seed 0) from a strategy ONE AT A
TIME per model, reading prompt_eval_count from the /api/embed response (verified:
with a list input it is the total; one-at-a-time makes it per-input).

Usage: python scripts/calibrate_tokens.py [--strategy heading] [--n 100] [--seed 0]
"""

from __future__ import annotations

import argparse
import json
import random
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docsqa.llm import OllamaClient, OllamaError  # noqa: E402

TOKEN_RE = re.compile(r"\w+|[^\w\s]")  # decision 17


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="heading")
    ap.add_argument("--chunks-root", default="data/chunks")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--models", default="bge-m3,nomic-embed-text")
    ap.add_argument("--ollama-host", default="http://localhost:11434")
    args = ap.parse_args()

    chunks_path = Path(args.chunks_root) / args.strategy / "chunks.jsonl"
    chunks = [
        json.loads(line) for line in chunks_path.read_text(encoding="utf-8").splitlines() if line
    ]
    sample = random.Random(args.seed).sample(chunks, min(args.n, len(chunks)))
    print(f"sampled {len(sample)} of {len(chunks)} chunks from {chunks_path} (seed {args.seed})")

    client = OllamaClient(args.ollama_host)
    print(f"ollama version: {client.version()}")
    for model in args.models.split(","):
        model = model.strip()
        try:
            info = client.model_info(model)
        except OllamaError as exc:
            print(f"[{model}] ERROR: {exc}")
            return 1
        ctx = info.context_length
        print(
            f"\n=== {model} === digest={info.digest[:16]}... context_length={ctx} "
            f"(source: GET /api/tags details.context_length) "
            f"embedding_length={info.embedding_length}"
        )
        ratios: list[float] = []
        over: list[tuple[str, int, int]] = []
        for c in sample:
            vec, real = client.embed_one(model, c["text"])
            assert len(vec) == info.embedding_length
            regex_count = len(TOKEN_RE.findall(c["text"]))
            if real is None:
                print("server did not return prompt_eval_count — cannot calibrate this model")
                return 1
            ratios.append(real / regex_count)
            if ctx is not None and real > ctx:
                over.append((c["chunk_id"], real, ctx))
        ratios.sort()
        med = statistics.median(ratios)
        p95 = ratios[min(len(ratios) - 1, int(0.95 * len(ratios)))]
        print(
            f"ratio real/regex over {len(ratios)} chunks: min={ratios[0]:.3f} "
            f"median={med:.3f} p95={p95:.3f} max={ratios[-1]:.3f}"
        )
        print(f"chunks with real tokens > context_length ({ctx}): {len(over)}")
        for cid, real, c in over[:10]:
            print(f"  {cid}: real={real} > ctx={c}")
        # a few raw examples
        for c, r in zip(sample[:3], ratios[:3], strict=True):
            print(
                f"  e.g. {c['chunk_id']}: regex={len(TOKEN_RE.findall(c['text']))} "
                f"real~ratio={r:.3f}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
