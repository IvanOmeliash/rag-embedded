# Project brief

Goal: local RAG assistant over ESP-IDF docs (reStructuredText sources, docs/en: get-started, api-guides, api-reference/peripherals) at a pinned git tag; honest, reproducible quality measurement.

Non-goals: agent loop, tools, user memory, chat UI, model fine-tuning, PDF datasheets.

Hard constraints: no notebooks; fully local (Ollama + Chroma); Python 3.10+ (dev 3.13, CI 3.10 and 3.12); fixed corpus tag, pinned dependencies, fixed seed; corpus is not committed, a script restores it; chat model qwen3:4b; embedders bge-m3 and nomic-embed-text (compared).

Answer requirements: every claim cites a chunk (file + heading path); if context lacks the answer return answerable=false (abstention); Ollama errors shown as clean messages, no traceback.

Pipeline: fetch -> ingest -> index -> retrieve (vector / BM25 / hybrid RRF / optional reranker) -> answer (numbered chunks, JSON output validated with Pydantic, retries) -> eval.

Planned CLI commands: fetch, ingest, index, ask, eval, report, baseline.
