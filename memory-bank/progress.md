# Progress

Stages (all unchecked):

- [x] 0 corpus recon (docs/stage0-recon.md; tag v6.1.1 @ 051e4c4e, Apache-2.0)
- [x] 1 skeleton + CI (ci.yml)
- [x] 2a fetch (`docsqa fetch`, verified: 267 files, manifest byte-identical to Stage 0 checkout)
- [x] 2b RST parser producing sections with exact char ranges (197 files, 2819 sections, 9546 blocks, 0 warnings, 0 invariant violations; docs/stage2-parser.md)
- [x] 2c chunking (heading/heading_overlap/fixed) + `docsqa ingest` (heading 2911 chunks, fixed 2079, byte-identical reruns; docs/stage2-chunking.md)
- [x] 2d chunk quality cleanup (dedup share 0.77% <= 5% -> decision 18 segments skipped; option leaks fixed, PARSER_VERSION 2d.1; tiny chunks reported: 327 < 50 tokens of 2902)
- [x] 3 Chroma + BM25 index and retrievers (vector, BM25, RRF)
  - [x] 3a Ollama client + embed cache + tokenizer calibration (bge-m3 658.2 ms/chunk, nomic 292.5 ms/chunk; regex/real ratio median 1.36/1.23; docs/stage3-retrieval.md)
  - [x] 3b Chroma + BM25 index (bge-m3: 2902 vectors dim 1024 in 2017.5s; nomic-embed-text: 2902 vectors dim 768 in 927.0s; data/index/{bge-m3,nomic-embed-text}__heading)
  - [x] 3c retrievers (vector, BM25, RRF hybrid) + `docsqa search` (docs/stage3-retrieval.md)
- [x] 4 golden set tooling (schema, validator, sample/find/show, stats) — src/docsqa/golden/, `docsqa golden ...`, 20 tests, docs/golden-guide.md; corpus parse 197 files/2819 sections ~9.7s cold / ~1.8s warm
- [ ] 4b golden set content (dev, then test) written by me
- [x] 5 retrieval metrics, paired bootstrap, runner, report — src/docsqa/eval/, 19 tests, section index 2819 sections in 1.8 s, 2 µs/chunk, `fixed` multi-section share (any mode) 64.2%, docs/stage5-eval.md
  - [x] 5a retrieval metrics + section collapsing
  - [x] 5b paired bootstrap
  - [x] 5c eval runner + run artifacts + test-split guard
  - [x] 5d report/compare
- [x] 2e parser fixes (role-leak, key regex, chip-chip, dangling refs) + chunk_id collision fix; PARSER_VERSION 2e.1; 2 section ids changed (role leak in 2 titles); indexes still on 2d.1
- [x] 2f parser pass 2: PARSER_VERSION 2e.2; 0 section ids changed; golden check 0 errors; 69 substitution definitions consumed, 91 usages resolved, 1081 usages of 74 build-time keys left as [KEY]
- [x] 3r rebuild heading indexes on parser 2e.2 (bge-m3, nomic-embed-text)
- [ ] 6 experiments by axis and failure analysis
- [x] 6a first real dev run (base, bm25, hybrid, nomic-vector)
- [ ] 7 generation (prompt, JSON, citations, abstention) and answer metrics
- [ ] 8 eval.yml, baselines, Docker, release, README
