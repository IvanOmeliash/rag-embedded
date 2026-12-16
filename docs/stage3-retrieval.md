# Stage 3 — indexing and retrieval (3a/3b/3c)

All numbers below come from commands run on this machine (2026-12-16); commands are quoted.
Environment: Python 3.13.1, git 2.50.1, Ollama server 0.40.14 (`GET /api/version` ->
`{"version":"0.40.14"}`), models present per `ollama list`: qwen3:4b, bge-m3,
nomic-embed-text (plus qwen2.5:7b, qwen2.5:3b).

## Dependency: chromadb pin and wheel availability

- `pip index versions chromadb` -> latest 1.5.9. Pinned `chromadb==1.5.9` in
  pyproject.toml. PyPI metadata: `Requires-Python: >=3.9` (so 3.10-3.13 OK),
  `Requires-Dist: pydantic>=2.0` (compatible with pinned pydantic==2.14.4),
  plus onnxruntime>=1.14.1, tokenizers, grpcio, numpy, ...
- Wheels (PyPI JSON API + `pip download --only-binary=:all:`):
  chromadb 1.5.9 ships `cp39-abi3` wheels for win_amd64 and
  manylinux_2_17_x86_64/manylinux2014 (abi3 -> cp310/cp312/cp313 all fine).
  Verified binary-only resolution for py3.10/3.12/3.13 x {manylinux_2_28, manylinux_2_17,
  manylinux2014, win_amd64} for chromadb + onnxruntime + tokenizers + grpcio + numpy + mmh3
  + bcrypt, and full dep trees for py3.10 linux, py3.12 linux, py3.13 win, py3.10 win
  (84-90 wheels, 82-102 MB download per combo).
  Note: latest onnxruntime (1.32.0) requires Python >=3.11 and only manylinux_2_28
  wheels; pip resolves an older onnxruntime for 3.10. GitHub runners (ubuntu-latest,
  glibc >= 2.28) accept manylinux_2_28, so all matrix versions install binary-only.
- CI install cost (clean venvs on this machine): old deps (pydantic, PyYAML, pytest, ruff)
  13.9 s / 67 MB; full `.[dev]` with chromadb ~102 s / 453 MB. GitHub Actions itself was
  NOT run here; the workflow is unchanged because it installs `.[dev]` (ci.yml validated
  with `yaml.safe_load`).

## Ollama endpoints used (verified against the real server)

- `GET /api/version` -> `{"version":"0.40.14"}`
- `GET /api/tags` -> per-model `digest` and `details.context_length` /
  `details.embedding_length` (this is where 0.40.14 exposes the digest; `POST /api/show`
  returns the Modelfile but no top-level `digest` field on this version — code falls back
  to /api/tags).
  - bge-m3: digest `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`,
    context_length 8192, embedding_length 1024.
  - nomic-embed-text: digest `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`,
    context_length 2048, embedding_length 768.
- `POST /api/embed` with `{"model":..., "input":[...], "truncate":false}` ->
  `{"embeddings": [[...]], "prompt_eval_count": N, ...}`. Verified:
  - with a list input, `prompt_eval_count` is the TOTAL over all inputs
    ("hello world" + "second input here" -> 4 + 5 = 9), so per-input counts need
    one-at-a-time calls (calibration does exactly that).
  - `truncate: false` on an overlong input (20000 words vs nomic ctx 2048) ->
    HTTP 400 `{"error":"the input length exceeds the context length"}` — loud failure,
    as decision 22 requires. With the default truncate=true the same input silently
    returns `prompt_eval_count: 2048` (truncated). We always send truncate=false.
- `POST /api/embeddings` (legacy) returns no token counts — not used.

## Embedder prefixes (decision 18) — verification status

- bge-m3: no prefixes. Its Ollama Modelfile is `TEMPLATE {{ .Prompt }}` (verified via
  `POST /api/show`) — no task prefix exists.
- nomic-embed-text: `ollama show` Modelfile is also bare `{{ .Prompt }}`, so the
  prefixes are NOT visible there. Verified instead from Nomic's official documentation
  (docs.nomic.ai, "Text Embedding" / Embed Text API reference): queries use
  `search_query: ` and documents use `search_document: ` (task prefixes for asymmetric
  retrieval). These exact strings are in `config/default.yaml` under
  `embedders.nomic-embed-text`.

## Token calibration (decision 17) — scripts/calibrate_tokens.py

100 random chunks from data/chunks/heading (seed 0), embedded ONE AT A TIME per model,
real count = `prompt_eval_count` of the single-input /api/embed response; regex count =
`len(re.findall(r"\w+|[^\w\s]", text))` (decision 17):

- bge-m3 (ctx 8192): ratio real/regex min=0.681 median=1.357 p95=2.150 max=2.525;
  chunks with real > 8192: 0 of 100.
- nomic-embed-text (ctx 2048): min=0.461 median=1.228 p95=2.084 max=2.400;
  chunks with real > 2048: 0 of 100.

Interpretation: the regex UNDERCOUNTS by ~23-36% at the median (real ~= 1.23-1.36x
regex); worst observed 2.5x. Max heading chunk is 400 regex tokens -> real ~1000 max,
comfortably inside nomic's 2048. Proposal (NOT applied, decision 17 unchanged): keep the
regex for chunking limits; for the generation context budget use a safety factor of
~2.2x on the regex count (p95 ~2.15) when budgeting against a real context window.

## Embedding timing — scripts/time_embed.py

50 chunks (seed 0), batches of 32, truncate=false:

- bge-m3: 50 chunks in 32.91s -> 658.2 ms/chunk; extrapolated 2902 chunks = 1910s = 31.8 min.
- nomic-embed-text: 50 chunks in 14.63s -> 292.5 ms/chunk; extrapolated 2902 = 849s = 14.1 min.

Both < 60 min, so Stage 3 proceeded. Real full builds: see below.

## Index builds (`docsqa index --chunking heading`)

Cold builds (cache empty):

- bge-m3: `embedded 2902 chunks in 2017.5s (cache hits 0, misses 2902)`; collection
  `bge-m3__heading__p2d.1` (2902 vectors, dim 1024); BM25 -> data/index/bm25/heading/index.json
  (2785730 bytes); chroma_root 26890692 bytes; total 2019.6s. meta.json at
  data/index/bge-m3__heading/meta.json records parser_version 2d.1, corpus v6.1.1 @
  051e4c4e..., chunking_config_sha256 44b112b8..., model digest, ollama 0.40.14.
- nomic-embed-text: `embedded 2902 chunks in 927.0s (hits 0, misses 2902)`; collection
  `nomic-embed-text__heading__p2d.1` (2902 vectors, dim 768); chroma_root 36387720 bytes;
  total 928.7s.
- Warm-cache rebuild of bge-m3: `embedded 2902 chunks in 0.3s (cache hits 2902,
  misses 0)` — rebuild is fast as required. Cache: data/embed_cache.sqlite, 5804 entries
  after both builds (2902 per model digest; keys never collide across digest/prefix).

BM25 on-disk format (deterministic JSON, sort_keys): data/index/bm25/<strategy>/index.json,
`{"format": "docsqa-bm25/1", k1, b, n_docs, avgdl, doc_ids, doc_len, postings}`.

## Smoke retrieval (scripts/stage3_smoke.py, sanity checks — NOT golden questions)

7 queries x {vector, bm25, hybrid} x {bge-m3, nomic-embed-text}, top 5 shown per
retriever, full log kept in the run transcript. Highlights (bge-m3):

- "How do I install ESP-IDF on Windows?" -> all three retrievers rank
  `windows-setup.rst / Installation of ESP-IDF and Tools on Windows` #1
  (vector 0.784, bm25 22.41, hybrid 0.0328).
- "What is the maximum clock speed for SPI master?" -> bm25 #1 is
  spi_master.rst "Transfer Speed Considerations" (22.62); vector #1 is spi_slave SCLK
  requirements (0.721) — vector misses the exact "clock frequency" section at #1 here.
- "Як встановити ESP-IDF на Windows?" (Ukrainian): vector still #1 windows-setup.rst
  (0.761) — cross-lingual works via bge-m3. BM25: the tokenizer (Unicode `\w+` on
  lowercased text) DOES emit Cyrillic tokens, but they never occur in the English
  corpus, so they contribute 0; ranking falls back to the Latin tokens
  (ESP-IDF, Windows) and BM25 still returns windows-setup.rst #1 (12.32). So BM25 does
  not crash on Ukrainian — it silently ignores the non-matching tokens. Hybrid follows
  vector (#1 windows-setup, 0.0328); BM25 does not drag hybrid down here.
- "Як налаштувати піни UART?": vector #1 = uart.rst "Set Communication Pins" (0.693);
  BM25 #1 = uart.rst "Application Examples" (7.33, only "UART" matched — visibly weaker);
  hybrid #1 = "Install Drivers" (0.0317) — hybrid tracked the vector side.

Near-duplicate check (top-20 hybrid per query, Jaccard > 0.9 on body token sets vs any
better-ranked result, plus exact-identity count): identical=0 near=0 for ALL 7 queries
on BOTH embedders. The earlier duplicate worry (decision 16/18) does not show up in
real retrieval: dedup at chunk level is sufficient for these queries.

Latency (7 queries x 5 repeats, search time only; query-embed shown separately):

- bge-m3: vector search p50=2.5ms p95=3.4ms; bm25 p50=3.7ms p95=8.4ms; hybrid p50=6.8ms
  p95=11.5ms; query-embed p50=0.2ms (cache hits — a COLD query embed costs ~660ms bge-m3 /
  ~293ms nomic per the timing probe).
- nomic-embed-text: vector p50=1.9ms p95=2.7ms; bm25 p50=3.8ms p95=9.0ms; hybrid
  p50=6.3ms p95=10.4ms; query-embed p50=0.2ms (cache hits).

## Layout

- src/docsqa/llm.py — OllamaClient (urllib only, retries+backoff on transient errors,
  clean OllamaError on 4xx/connect failures).
- src/docsqa/index/{embed_cache.py, embedder.py, bm25.py, chroma_store.py, build.py}.
- src/docsqa/retrieval/{base.py, vector.py, bm25.py, hybrid.py, loader.py, cli.py}.
- `docsqa search` is a NEW debugging command beyond the planned
  fetch/ingest/index/ask/eval/report/baseline list (flagged to the user in the report).
- CI uses FakeEmbedder (hash-based deterministic vectors) for all index/retriever
  tests — no Ollama needed in CI.
