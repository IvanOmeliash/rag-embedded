# First real dev run (stage 6a)

Runs (all `--split dev`, depth 20, seed 42, parser 2e.2, heading chunking, indexes rebuilt on 2e.2):

| run dir | config | eval_seconds |
|---|---|---|
| runs/20261217T231254Z_bm25_dev | bm25 | 4.90 |
| runs/20261217T231422Z_base_dev | base (bge-m3, vector) | 70.07 |
| runs/20261217T231447Z_hybrid_dev | hybrid (RRF k=60) | 4.69 |
| runs/20261217T231602Z_nomic-vector_dev | nomic-vector | 60.59 |

Determinism: `base` run twice; sha256 of per_question.jsonl identical
(`0968c2f4a7cb87616bdc2718e617c08a00d41e271334652875b1cc3f214275b7` both times).

## Metrics, mode=any, n=19 (baseline = base)

| run | config | recall@1 | recall@5 | recall@10 | mrr@10 | precision@5 |
|---|---|---|---|---|---|---|
| 20261217T231254Z_bm25_dev | bm25 | 0.6579 [0.4737, 0.8421] | 0.7895 [0.6053, 0.9474] | 0.8421 [0.6842, 0.9737] | 0.7803 [0.5987, 0.9474] | 0.1895 [0.1474, 0.2316] |
| 20261217T231422Z_base_dev | base | 0.5789 [0.3684, 0.7895] | 0.9474 [0.8684, 1.0000] | 0.9737 [0.9211, 1.0000] | 0.7509 [0.5947, 0.8965] | 0.2211 [0.2000, 0.2526] |
| 20261217T231447Z_hybrid_dev | hybrid | 0.5263 [0.3158, 0.7368] | 0.9474 [0.8684, 1.0000] | 0.9737 [0.9211, 1.0000] | 0.7430 [0.6000, 0.8789] | 0.2211 [0.2000, 0.2526] |
| 20261217T231602Z_nomic-vector_dev | nomic-vector | 0.5000 [0.2895, 0.7105] | 0.7105 [0.5263, 0.8947] | 0.7632 [0.5789, 0.9211] | 0.6654 [0.4737, 0.8496] | 0.1684 [0.1263, 0.2105] |

## Paired bootstrap vs base (B=10000, seed=42, n=19)

| comparison | metric | mean_diff | CI95 | significant |
|---|---|---|---|---|
| bm25 | recall@1 | -0.0789 | [-0.3684, +0.2105] | no |
| hybrid | recall@1 | +0.0526 | [-0.1579, +0.2632] | no |
| nomic-vector | recall@1 | +0.0789 | [-0.1316, +0.3158] | no |
| bm25 | recall@5 | +0.1579 | [+0.0000, +0.3158] | no |
| hybrid | recall@5 | +0.0000 | [+0.0000, +0.0000] | no |
| nomic-vector | recall@5 | +0.2368 | [+0.0526, +0.4211] | YES (base better) |
| bm25 | recall@10 | +0.1316 | [+0.0000, +0.2895] | no |
| hybrid | recall@10 | +0.0000 | [+0.0000, +0.0000] | no |
| nomic-vector | recall@10 | +0.2105 | [+0.0526, +0.3947] | YES (base better) |
| bm25 | mrr@10 | -0.0294 | [-0.2632, +0.2149] | no |
| hybrid | mrr@10 | +0.0079 | [-0.1456, +0.1623] | no |
| nomic-vector | mrr@10 | +0.0855 | [-0.1120, +0.3025] | no |
| bm25 | precision@5 | +0.0316 | [+0.0000, +0.0632] | no |
| hybrid | precision@5 | +0.0000 | [+0.0000, +0.0000] | no |
| nomic-vector | precision@5 | +0.0526 | [+0.0211, +0.0947] | YES (base better) |

Mode=dominant gives identical recall@5 and mrr@10 values for all four configs
(heading chunks are single-section, so any == dominant here); the same
significance pattern holds.

AllRecall@5 over the 4 multi questions (mode=any): bm25 0.5000, base 0.5000,
hybrid 0.5000, nomic-vector 0.2500 (n=4, no CI support at this size).

## recall@5 by language (mode=any; all slices low-n, flagged per decision 29)

| config | en mean [CI] n | uk mean [CI] n |
|---|---|---|
| bm25 | 0.9583 [0.8750, 1.0000] n=12 LOW-N | 0.5000 [0.1429, 0.8571] n=7 LOW-N |
| base | 0.9583 [0.8750, 1.0000] n=12 LOW-N | 0.9286 [0.7857, 1.0000] n=7 LOW-N |
| hybrid | 0.9583 [0.8750, 1.0000] n=12 LOW-N | 0.9286 [0.7857, 1.0000] n=7 LOW-N |
| nomic-vector | 0.8333 [0.6250, 1.0000] n=12 LOW-N | 0.5000 [0.1429, 0.8571] n=7 LOW-N |

## Caveats (honest reading)

- n=19 retrieval-scored questions only (15 factual + 4 multi). 8 of the 24
  golden questions are in Ukrainian; the 5 unanswerable questions are not
  retrieval-scored (reported separately via top-1 scores: base mean 0.6335,
  range [0.6045, 0.6768]).
- This is the dev split only; the test split is empty. These numbers are NOT
  final and must not be quoted as system quality.
- Significant by the paired bootstrap (CI excludes 0, n=19, B=10000): base
  beats nomic-vector on recall@5, recall@10 and precision@5 (mode any; same in
  dominant). NOT significant: every comparison involving bm25 vs base and
  hybrid vs base on all five metrics, and nomic-vector vs base on recall@1 and
  mrr@10. With 3 configurations compared against the baseline, the
  multiple-comparisons caveat applies on top.
- All language slices have n < 15 and are flagged low-n; no conclusion is
  drawn from them.
- Known parser noise (313 lone [only: chip] markers, 83 label-as-link-text
  lines, tiny chunks) is recorded in activeContext.md for failure analysis
  and was deliberately not fixed for this run.
