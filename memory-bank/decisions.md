# Decisions

All entries dated 2026-12-15.

1. Run metadata: record `git rev-parse HEAD` and a dirty flag (`git status --porcelain`; write `<hash>-dirty` if non-empty). Runs never create commits. runs/ is gitignored.
2. eval/baselines are committed and updated only by an explicit `docsqa baseline update` command, reviewed and committed manually.
3. Retrieval evaluation uses a FIXED retrieval depth of 20. Recall@k, MRR@10, Precision@5 are all computed from that one ranking. Context size for generation is a separate parameter, measured in TOKENS (not chunk count), tested only on final configurations.
4. A retrieved chunk is a hit if its source character range OVERLAPS the gold section's character range. gold_sources are (file, heading path) converted to character ranges by a script. For ranking metrics, chunks from the same section collapse into one entry (best rank).
5. Golden set target 80-100 questions, stratified dev/test split about 55/45, quotas in BOTH splits: at least 5 unanswerable, at least 5 multi, uk and en both present. Fields: id, question, lang, type, gold_sources, must_include, reference_answer. must_include is a list of SYNONYM GROUPS (a group matches if any variant appears) containing only language-independent items: identifiers, function names, config keys, numbers, English terms. Questions are phrased in my own words, not copied headings. LLM may draft questions, but gold_sources and must_include are verified manually.
6. Experiments run one axis at a time from a baseline (bge-m3, heading chunking, vector), then combine the winners; no full grid. Differences are judged by PAIRED bootstrap confidence intervals on per-question differences. Choose the simplest configuration whose metric is within the CI of the best. Log how many configurations were tried. The test set is run only for 2-3 pre-named final configurations, one of them declared primary in advance.
7. The CI regression threshold is derived from the bootstrap CI of the first baseline, not a fixed 0.05 (decide after the baseline exists).
8. Generation evaluation stays local (CPU runners are too slow); document this in the README.
9. Chat model: qwen3:4b (replaces qwen2.5:3b from the original spec).
10. Corpus pin: ESP-IDF tag v6.1.1, commit 051e4c4eb20346e043cdd47bc388fde75ff8af63, license Apache-2.0 (repo-root LICENSE). Sparse checkout stays: docs/en/get-started, docs/en/api-guides, docs/en/api-reference/peripherals (Stage 0 showed all plain `.. include::` targets resolve inside these folders).
11. Scope is prose only; no Sphinx/doxygen docs build. API signatures are absent from the corpus (they come from build-generated `include-build-file` .inc files). Questions about exact function signatures/parameters are therefore candidates for the `unanswerable` type. Every unanswerable question must be verified by grep to be absent from the corpus before it is added to the golden set.
12. Parser policy: keep ALL `.. only::` bodies, prefixed inline with a marker `[only: <condition>]`; replace `{IDF_TARGET_NAME}` with the neutral text "ESP32-series chip". Other `{IDF_TARGET_*}` keys are listed and mapped in Stage 2.
