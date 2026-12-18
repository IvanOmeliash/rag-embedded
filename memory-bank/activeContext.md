# Active context

Current stage: 6a done; first dev run recorded in docs/results/first-dev-run.md (n=19, not final). Next: guard against stale indexes, report fix, failure analysis, then experiments. heading_overlap and fixed indexes come from the background session. Parser 2e.2 is final for now. Old 2d.1 indexes were deleted by the user; heading indexes for both embedders are rebuilt on 2e.2; heading_overlap and fixed indexes are built in a separate background session. Golden dev set: 24 questions (15 factual, 4 multi, 5 unanswerable; 8 Ukrainian), 19 are retrieval-scored; test split is empty. Known noise, to analyse in failure analysis and NOT to fix now: 313 lone [only: chip] markers from empty .inc variant slices; 83 label-as-link-text lines (all resolvable); tiny chunks.

2b verified: fidelity dumps OK, 0 warnings after heading-eligibility fix, 43 include-derived sections in 7 files, 39.1% duplicated chars (decision 13 expand-every-variant), 54 complex substitutions pending policy decision (now decision 15). Parser policies and numbers in docs/stage2-parser.md.

Stage 0 answers (see docs/stage0-recon.md): tag v6.1.1 @ 051e4c4eb20346e043cdd47bc388fde75ff8af63, Apache-2.0; sparse checkout breaks zero `.. include::` (36/36 resolve inside the three folders); doxygen-generated files are NOT in sources (0 doxygen directives; 172 `include-build-file` targets are build-generated and missing).

Open question for Stage 2: how to treat the 69 `.inc` files pulled in by `.. include::`: index as standalone documents vs inline with a source map, which affects gold_sources and char ranges (evidence in docs/stage2-inc-analysis.md).

Parser policy (decision 12): keep ALL `.. only::` bodies, prefixed inline with a marker `[only: <condition>]`; replace `{IDF_TARGET_NAME}` with the neutral text "ESP32-series chip". Other `{IDF_TARGET_*}` keys are listed and mapped in Stage 2.
