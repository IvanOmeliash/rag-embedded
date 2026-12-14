# DocsQA

DocsQA is a fully local RAG assistant over the ESP-IDF documentation. Its main deliverable is
measured quality, not chat: a golden question set, retrieval and answer metrics, an experiment
table, and a CI regression check. The pipeline is `fetch -> ingest -> index -> retrieve ->
answer -> eval`; LLM and embeddings go through a local Ollama only (no cloud APIs), answers are
Pydantic-validated JSON with numbered chunk citations and abstention (`answerable=false`) when
the context lacks the answer. Requires Python 3.10+; developed on 3.13, CI runs 3.10 and 3.12.

## Corpus and license

The corpus is the ESP-IDF documentation at pinned tag **v6.1.1** (commit
`051e4c4eb20346e043cdd47bc388fde75ff8af63`), sparse-checked-out folders `docs/en/get-started`,
`docs/en/api-guides`, `docs/en/api-reference/peripherals`. ESP-IDF is licensed under
**Apache-2.0** (repo-root `LICENSE`). The corpus is **not redistributed in this repo**;
`corpus/` is gitignored and `docsqa fetch` restores it.
