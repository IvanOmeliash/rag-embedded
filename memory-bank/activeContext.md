# Active context

Current stage: 5 done (metrics, bootstrap, runner, report; decisions 26-30). Plumbing verified on a synthetic set only. Indexes exist for heading, heading_overlap and fixed with both embedders, built on parser 2d.1; they must be rebuilt after the parser 2e.1 fixes. Fixed: chunk_id includes file/char_start/index_in_section and is computed after overlap; ingest and index fail loudly on duplicates. Parser 2e.1 committed; stage 2f (parser pass 2) in progress; indexes are still on 2d.1 and must NOT be rebuilt until 2f is done. Golden dev set has 24 questions (dev.yaml) and `docsqa golden check` passes. Next: I write the golden set (4b); then Stage 6 experiments on dev.

2b verified: fidelity dumps OK, 0 warnings after heading-eligibility fix, 43 include-derived sections in 7 files, 39.1% duplicated chars (decision 13 expand-every-variant), 54 complex substitutions pending policy decision (now decision 15). Parser policies and numbers in docs/stage2-parser.md.

Stage 0 answers (see docs/stage0-recon.md): tag v6.1.1 @ 051e4c4eb20346e043cdd47bc388fde75ff8af63, Apache-2.0; sparse checkout breaks zero `.. include::` (36/36 resolve inside the three folders); doxygen-generated files are NOT in sources (0 doxygen directives; 172 `include-build-file` targets are build-generated and missing).

Open question for Stage 2: how to treat the 69 `.inc` files pulled in by `.. include::`: index as standalone documents vs inline with a source map, which affects gold_sources and char ranges (evidence in docs/stage2-inc-analysis.md).

Parser policy (decision 12): keep ALL `.. only::` bodies, prefixed inline with a marker `[only: <condition>]`; replace `{IDF_TARGET_NAME}` with the neutral text "ESP32-series chip". Other `{IDF_TARGET_*}` keys are listed and mapped in Stage 2.
