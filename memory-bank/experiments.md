# Experiments

| date | run id | config summary | key metrics | conclusion |
|------|--------|----------------|-------------|------------|
| 2026-12-16 | plumbing | 3 plumbing runs (bm25/base/hybrid, recall@5 0.70/0.70/0.90, n=5) on a SYNTHETIC smoke set to verify the pipeline | NOT results | No real experiment has been run yet |
| 2026-12-16 | base (first dev run, n=19, not final) | bge-m3, heading, vector; mode any, dev split, baseline = base | recall@5 0.9474 / mrr@10 0.7509 | first real dev run |
| 2026-12-16 | bm25 (first dev run, n=19, not final) | bge-m3, heading, bm25 | recall@5 0.7895 / mrr@10 0.7803 | first real dev run |
| 2026-12-16 | hybrid (first dev run, n=19, not final) | bge-m3, heading, hybrid RRF | recall@5 0.9474 / mrr@10 0.7430 | first real dev run |
| 2026-12-16 | nomic-vector (first dev run, n=19, not final) | nomic-embed-text, heading, vector | recall@5 0.7105 / mrr@10 0.6654 | first real dev run; scores 0.50 on the Ukrainian slice (n=7) |
