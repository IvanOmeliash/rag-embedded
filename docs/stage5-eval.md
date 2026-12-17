# Stage 5 — retrieval evaluation (decisions 26-30)

Pipeline: `docsqa eval --config <id> --split dev|test --golden-dir eval/golden`
writes `runs/<UTC>_<config>_<split>/{meta.json, per_question.jsonl, metrics.json}`;
`docsqa report <run_dir>... [--baseline R] [--metric recall@5] [--mode any] [--markdown]`
reads those directories. All metrics are computed at **section level**, not chunk
level, after collapsing.

## S(chunk): which sections a chunk belongs to (decision 26)

A chunk record carries `locations` (file + char range per dedup location,
decision 16). `S(chunk)` = the set of parsed sections whose own-body range
(decision 14) overlaps **any** location of the chunk. Two modes:

- `any` (primary): all overlapping sections.
- `dominant` (sensitivity mode): only the section with the largest total overlap
  (summed over locations; ties broken by sorted section_id). Reported alongside
  `any` so we can see whether multi-section `fixed` chunks inflate results.

The section index is built once per run from the parsed corpus (197 files / 2819
sections in ~1.8 s) with per-file sorted ranges + bisect; `chunk_sections` costs
~2 us/chunk. Measured on the real corpus: `heading` chunks have empty S for
0/2902 chunks and |S|>1 for 49/2902 (1.7%); `fixed` chunks 0/2068 empty and
1327/2068 (64.2%) with |S|>1 in `any` mode (the Stage 2 figure 62.4% counted the
parser's own `section_ids`; the difference is 36 chunks whose block ranges spill
past the next heading because included lines carry the include directive's range).

## Collapsing to a section-level ranking (decision 27)

Walk the chunk ranking in order. A chunk yields an **entry** only if `S(chunk)`
contains at least one section not yet seen; then all of `S(chunk)` are marked
seen. The entry's rank is its 1-based position among entries. Chunks with empty
S are counted (`chunks_with_empty_S` in meta.json) and yield no entry — never
silently dropped. Everything downstream uses entries, not raw chunks.

Worked example: ranking c1 c2 c3 with S(c1)={A}, S(c2)={A}, S(c3)={B} collapses to
entries 1:{A} (from c1), 2:{B} (from c3); c2 adds nothing.

## Per-question metrics (decision 28)

Only `factual` and `multi` questions get retrieval metrics; `unanswerable` questions
are excluded and reported separately (top-1/top-3 scores). Retrieval depth is
fixed at 20 (decision 3). For gold set G and entries E1..En:

- `recall@k` = |G covered by E1..Ek| / |G|, k in {1,3,5,10,20}. A section of G is
  covered when some entry among E1..Ek has it in its S.
- `allrecall@k` (multi only) = 1 if all of G is covered by E1..Ek else 0.
- `mrr@10` = 1/rank of the first hit entry within rank 10, else 0 (a hit at rank
  11 gives 0).
- `precision@5` = (hit entries among the first 5) / min(5, number of entries).

Worked example: G={A,B}, entries 1:{A} 2:{C} 3:{B} → recall@1=1/2,
recall@3=1, allrecall@1=0, allrecall@3=1, mrr@10=1, precision@5=2/min(5,3)=2/3.
Aggregates are macro-averages over questions (each question counts once).

## Statistics (decision 29)

`bootstrap_ci(values, B=10000, seed)`: unpaired 95% percentile CI of the mean.
`paired_bootstrap(a, b, B, seed)`: resamples **questions** (units) with replacement
using stdlib `random.Random(seed)`; returns mean difference, 95% percentile CI of
the mean difference, and the share of resamples with positive difference. A
difference is "significant" only if the CI excludes 0. Timing: B=10000 with n=100
runs in ~0.32 s pure Python. Slices (lang / type / gold top-level folder) get their
own CIs and are flagged `low_n` when n < 15. Reports always state n.

## Config ids (decision 30) and the test-split guard (decision 25)

`eval/configs.yaml` maps ids to {embedder, chunking, retriever, notes} (extra keys
rejected; embedder required unless retriever=bm25). Seed configs: base (bge-m3,
heading, vector), bm25, hybrid, nomic-vector, fixed-vector, overlap-vector.
`eval/final_configs.yaml` lists the ids allowed on the test split.

`docsqa eval --split test` is refused unless `--final` is given AND the config id
is in `eval/final_configs.yaml`; every allowed test run appends a line (UTC, config
id, git hash+dirty, run dir) to `runs/test_runs.log`.

## Run artifacts

- `meta.json`: config id + full config, git hash (+dirty), Ollama version and
  model digest (vector/hybrid only; bm25 records `used: false` and makes zero
  network calls), index refs + parser version + corpus tag/commit, seed, B,
  sha256 of the golden file(s), question count, retrieval depth, timings,
  `chunks_with_empty_S`.
- `per_question.jsonl`: id, lang, type, gold_sources, ranked hits (chunk_id, score),
  collapsed entries per mode, per-metric values per mode; unanswerable questions
  carry top-1/top-3 scores instead of metrics. Deterministic for a fixed seed.
- `metrics.json`: macro averages with bootstrap CIs per mode, slices with n and
  low-n flags, and the separate unanswerable block (n, top-1 mean/min/max).

Determinism: two runs of the same config produce byte-identical
`per_question.jsonl` and `metrics.json` (verified by sha256); only `meta.json`
carries timestamps.

## How to read a report

`docsqa report R` prints the metric table with CIs for one mode, the slices, the
unanswerable block, and a comparison of `any` vs `dominant`. With several runs it
checks they share split and question ids, prints one row per run, and with
`--baseline` adds the paired-bootstrap difference per run with a
significant / not significant verdict plus the count of configurations compared
(multiple-comparisons reminder). `--markdown` prints a paste-ready table.

## Limitations

Small n (the golden set targets 80-100 questions; slices are often n<15 and flagged
`low n`), so CIs are wide and only large differences are significant; many
config comparisons inflate the chance of a significant-looking difference — read
the "configurations compared" count. The synthetic set under `data/tmp_smoke/`
exists only to exercise the plumbing; its numbers are not results. `dominant`
mode can only lower recall for multi-section chunks; a gap between `any` and
`dominant` on `fixed` chunking is expected and is exactly what the mode pair is
for.
