# Progress

Stages (all unchecked):

- [x] 0 corpus recon (docs/stage0-recon.md; tag v6.1.1 @ 051e4c4e, Apache-2.0)
- [x] 1 skeleton + CI (ci.yml)
- [x] 2a fetch (`docsqa fetch`, verified: 267 files, manifest byte-identical to Stage 0 checkout)
- [ ] 2b RST parser producing sections with exact char ranges (decisions 13-14)
- [ ] 2c chunking (heading-based, heading+overlap, fixed 256) + `docsqa ingest`
- [ ] 3 Chroma + BM25 index and retrievers (vector, BM25, RRF)
- [ ] 4 golden set schema, validator, labelling helper
- [ ] 5 retrieval metrics, paired bootstrap, runner, report
- [ ] 6 experiments by axis and failure analysis
- [ ] 7 generation (prompt, JSON, citations, abstention) and answer metrics
- [ ] 8 eval.yml, baselines, Docker, release, README
