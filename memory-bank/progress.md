# Progress

Stages (all unchecked):

- [x] 0 corpus recon (docs/stage0-recon.md; tag v6.1.1 @ 051e4c4e, Apache-2.0)
- [x] 1 skeleton + CI (ci.yml)
- [x] 2a fetch (`docsqa fetch`, verified: 267 files, manifest byte-identical to Stage 0 checkout)
- [x] 2b RST parser producing sections with exact char ranges (197 files, 2819 sections, 9546 blocks, 0 warnings, 0 invariant violations; docs/stage2-parser.md)
- [x] 2c chunking (heading/heading_overlap/fixed) + `docsqa ingest` (heading 2911 chunks, fixed 2079, byte-identical reruns; docs/stage2-chunking.md)
- [x] 2d chunk quality cleanup (dedup share 0.77% <= 5% -> decision 18 segments skipped; option leaks fixed, PARSER_VERSION 2d.1; tiny chunks reported: 327 < 50 tokens of 2902)
- [ ] 3 Chroma + BM25 index and retrievers (vector, BM25, RRF)
  - [ ] 3a Ollama client + embed cache + tokenizer calibration
  - [ ] 3b Chroma + BM25 index
  - [ ] 3c retrievers (vector, BM25, RRF hybrid) + `docsqa search`
- [ ] 4 golden set schema, validator, labelling helper
- [ ] 5 retrieval metrics, paired bootstrap, runner, report
- [ ] 6 experiments by axis and failure analysis
- [ ] 7 generation (prompt, JSON, citations, abstention) and answer metrics
- [ ] 8 eval.yml, baselines, Docker, release, README
