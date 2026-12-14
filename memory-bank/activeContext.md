# Active context

Current stage: 1 (skeleton + CI). Next step: Stage 1 skeleton and CI workflow.

Stage 0 answers (see docs/stage0-recon.md): tag v6.1.1 @ 051e4c4eb20346e043cdd47bc388fde75ff8af63, Apache-2.0; sparse checkout breaks zero `.. include::` (36/36 resolve inside the three folders); doxygen-generated files are NOT in sources (0 doxygen directives; 172 `include-build-file` targets are build-generated and missing).

Open question for Stage 2: how to treat the 69 `.inc` files pulled in by `.. include::`: index as standalone documents vs inline with a source map, which affects gold_sources and char ranges.
