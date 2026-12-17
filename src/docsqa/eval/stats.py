"""Bootstrap statistics — decision 29. Stdlib only (no numpy/scipy).

- bootstrap_ci(values, B, seed): unpaired-style 95% percentile CI of the mean.
- paired_bootstrap(a, b, B, seed): a/b are {question_id: value} dicts; resamples
  questions as units, computes per-question differences, returns mean difference,
  95% percentile CI of the mean difference, and the share of resamples with a
  positive difference. A difference is "significant" iff the CI excludes 0.
"""

from __future__ import annotations

import random
import statistics


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def bootstrap_ci(values: list[float], B: int = 10000, seed: int = 0) -> dict[str, float]:
    """95% percentile bootstrap CI of the mean of `values` (B resamples, stdlib RNG)."""
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    rng = random.Random(seed)
    means = []
    for _ in range(B):
        s = 0.0
        for _ in range(n):
            s += values[rng.randrange(n)]
        means.append(s / n)
    means.sort()
    return {
        "n": n,
        "mean": statistics.fmean(values),
        "ci_low": _percentile(means, 0.025),
        "ci_high": _percentile(means, 0.975),
    }


def paired_bootstrap(
    a: dict[str, float], b: dict[str, float], B: int = 10000, seed: int = 0
) -> dict[str, float]:
    """Paired bootstrap over question ids (decision 29).

    a/b map question id -> per-question metric value. Raises ValueError on
    unequal lengths or mismatched ids.
    """
    if len(a) != len(b):
        raise ValueError(f"unequal lengths: {len(a)} vs {len(b)} question ids")
    if set(a) != set(b):
        only_a = sorted(set(a) - set(b))
        only_b = sorted(set(b) - set(a))
        raise ValueError(f"mismatched question ids: only in a: {only_a}, only in b: {only_b}")
    ids = sorted(a)
    diffs = [a[qid] - b[qid] for qid in ids]
    n = len(ids)
    rng = random.Random(seed)
    means: list[float] = []
    positive = 0
    for _ in range(B):
        s = 0.0
        for _ in range(n):
            s += diffs[rng.randrange(n)]
        m = s / n
        means.append(m)
        if m > 0:
            positive += 1
    means.sort()
    return {
        "n": n,
        "mean_diff": statistics.fmean(diffs),
        "ci_low": _percentile(means, 0.025),
        "ci_high": _percentile(means, 0.975),
        "share_positive": positive / B,
    }
