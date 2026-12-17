# Tech context

Stack: Python 3.10+, Ollama, Chroma, BM25 index, Pydantic, pytest, ruff, GitHub Actions, Docker (multi-stage, non-root, OLLAMA_HOST from host).

Chat model qwen3:4b: the "thinking" mode must be a config flag (default off, `think: false` in the Ollama API) and be recorded in every run.

Every run records: git commit hash plus a dirty flag, Ollama version, model digests (from `ollama show`), config copy, corpus tag, seed.

Repo layout: src/docsqa/{cli.py, llm.py, corpus/, index/, retrieval/, qa/, eval/}, config/{corpus.yaml, default.yaml}, eval/{golden/{dev,test}.yaml, baselines/}, tests/, runs/ (gitignored), docs/{results/,golden-guide.md}, .github/workflows/{ci.yml, eval.yml, release.yml}.

## Testing
Tests must pass in a clean clone with no Ollama server, no corpus/ and no data/ directory. Run the clean-clone check before reporting that tests pass. Enforced in tests/conftest.py: an autouse fixture blocks urllib.request.urlopen and socket connect/create_connection (loopback included) unless the test is marked @pytest.mark.ollama (skipped by default, runs only with `pytest -m ollama`) or @pytest.mark.localhttp (test-controlled loopback HTTP stub only, e.g. tests/test_llm.py).
