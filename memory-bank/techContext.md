# Tech context

Stack: Python 3.10+, Ollama, Chroma, BM25 index, Pydantic, pytest, ruff, GitHub Actions, Docker (multi-stage, non-root, OLLAMA_HOST from host).

Chat model qwen3:4b: the "thinking" mode must be a config flag (default off, `think: false` in the Ollama API) and be recorded in every run.

Every run records: git commit hash plus a dirty flag, Ollama version, model digests (from `ollama show`), config copy, corpus tag, seed.

Repo layout: src/docsqa/{cli.py, llm.py, corpus/, index/, retrieval/, qa/, eval/}, config/{corpus.yaml, default.yaml}, eval/{golden/dev.jsonl, golden/test.jsonl, baselines/}, tests/, runs/ (gitignored), docs/results/, .github/workflows/{ci.yml, eval.yml, release.yml}.
