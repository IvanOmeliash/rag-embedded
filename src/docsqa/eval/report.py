"""`docsqa report` — read run directories and compare (decision 29).

Single run: metric table with CIs, slices, unanswerable block, mode comparison.
Several runs: same split + same question ids required; per-run table of the chosen
metric; with --baseline, paired bootstrap differences with significance verdicts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from docsqa.eval.stats import paired_bootstrap


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def load_run(run_dir: Path | str) -> dict:
    run_dir = Path(run_dir)
    try:
        meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
        per_q = [
            json.loads(line)
            for line in (run_dir / "per_question.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except FileNotFoundError as exc:
        raise ValueError(f"{run_dir}: not a run directory ({exc.filename} missing)") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{run_dir}: corrupt JSON: {exc}") from exc
    return {"dir": run_dir, "meta": meta, "metrics": metrics, "per_question": per_q}


def _fmt_ci(d: dict) -> str:
    return f"{d['mean']:.4f} [{d['ci_low']:.4f}, {d['ci_high']:.4f}] (n={int(d['n'])})"


def _per_question_values(run: dict, metric: str, mode: str) -> dict[str, float]:
    """Per-question values for `metric`, skipping questions that do not have it
    (e.g. allrecall@k exists only on multi questions — decision 28)."""
    out = {}
    for r in run["per_question"]:
        if r["type"] == "unanswerable":
            continue
        m = r["modes"][mode]["metrics"]
        if metric in m:
            out[r["id"]] = m[metric]
    return out


def run_report(args) -> int:
    try:
        runs = [load_run(d) for d in args.run_dirs]
    except ValueError as exc:
        _err(str(exc))
        return 1
    metric = args.metric
    mode = args.mode
    md = args.markdown

    # validate metric/mode against the first run
    first = runs[0]
    available = sorted(first["metrics"]["modes"].get(mode, {}).get("metrics", {}))
    if mode not in first["metrics"]["modes"]:
        _err(
            f"mode {mode!r} not in run {first['dir']} — "
            f"available: {sorted(first['metrics']['modes'])}"
        )
        return 1
    if metric not in available:
        _err(f"metric {metric!r} not found — available: {available}")
        return 1

    if len(runs) > 1:
        split = first["meta"]["split"]
        ids = {r["id"] for r in first["per_question"]}
        for r in runs[1:]:
            if r["meta"]["split"] != split:
                _err(
                    f"runs use different splits: {first['dir']} is {split!r}, "
                    f"{r['dir']} is {r['meta']['split']!r}"
                )
                return 1
            if {x["id"] for x in r["per_question"]} != ids:
                _err(f"runs use different question ids: {first['dir']} vs {r['dir']}")
                return 1

    sep = "|" if md else "  "
    lines: list[str] = []
    if len(runs) == 1:
        r = first
        meta, mets = r["meta"], r["metrics"]
        lines.append(
            f"run: {r['dir']}  config={meta['config_id']} split={meta['split']} "
            f"git={meta['git']} n={mets['n_questions']} depth={meta['retrieval_depth']}"
        )
        lines.append(f"== metrics (mode={mode}) ==")
        if md:
            lines.append(f"metric {sep} mean {sep} CI95 low {sep} CI95 high {sep} n")
            for k in available:
                d = mets["modes"][mode]["metrics"][k]
                lines.append(
                    f"{k} {sep} {d['mean']:.4f} {sep} {d['ci_low']:.4f} {sep} "
                    f"{d['ci_high']:.4f} {sep} {int(d['n'])}"
                )
        else:
            for k in available:
                lines.append(f"  {k}: {_fmt_ci(mets['modes'][mode]['metrics'][k])}")
        lines.append("== slices (low_n flags n<15) ==")
        for slice_name, groups in mets["modes"][mode]["slices"].items():
            for gname, g in groups.items():
                flag = " LOW-N" if g["low_n"] else ""
                lines.append(
                    f"  {slice_name}={gname} (n={g['n']}){flag}: "
                    f"{metric}={_fmt_ci(g['metrics'][metric])}"
                )
        u = mets["unanswerable"]
        lines.append(f"== unanswerable (n={u['n']}) ==")
        lines.append(f"  top1_score: {u['top1_score']}  top3_mean_score: {u['top3_mean_score']}")
        other_modes = [m for m in mets["modes"] if m != mode]
        if other_modes:
            lines.append(f"== mode comparison for {metric} ==")
            lines.append(f"  {mode}: {_fmt_ci(mets['modes'][mode]['metrics'][metric])}")
            for m in other_modes:
                lines.append(f"  {m}: {_fmt_ci(mets['modes'][m]['metrics'][metric])}")
    else:
        lines.append(
            f"runs compared: {len(runs)} (split={first['meta']['split']}, "
            f"same {len(ids)} question ids)"
        )
        if md:
            lines.append(f"run {sep} config {sep} {metric} mean {sep} CI low {sep} CI high {sep} n")
        for r in runs:
            d = r["metrics"]["modes"][mode]["metrics"][metric]
            row = (
                f"{r['dir'].name} {sep} {r['meta']['config_id']} {sep} "
                if md
                else f"  {r['dir'].name} (config={r['meta']['config_id']}): "
            )
            if md:
                lines.append(
                    f"{row}{d['mean']:.4f} {sep} {d['ci_low']:.4f} {sep} "
                    f"{d['ci_high']:.4f} {sep} {int(d['n'])}"
                )
            else:
                lines.append(f"{row}{_fmt_ci(d)}")
        if args.baseline:
            baseline = load_run(args.baseline)
            base_vals = _per_question_values(baseline, metric, mode)
            seed = first["metrics"].get("seed", 0)
            B = first["metrics"].get("B", 10000)
            if not base_vals:
                _err(
                    f"metric {metric!r} exists for no question in baseline {args.baseline} "
                    f"(mode={mode}) — nothing to compare"
                )
                return 1
            lines.append(
                f"== paired bootstrap vs baseline {args.baseline} "
                f"({metric}, mode={mode}, B={B}, seed={seed}, "
                f"n={len(base_vals)} questions with this metric) =="
            )
            n_compared = 0
            for r in runs:
                if r["dir"] == baseline["dir"]:
                    continue
                vals = _per_question_values(r, metric, mode)
                # pair by question id over the questions that HAVE the metric in both runs
                common = sorted(set(base_vals) & set(vals))
                if not common:
                    _err(
                        f"metric {metric!r} exists for no common question between "
                        f"{baseline['dir']} and {r['dir']} (mode={mode})"
                    )
                    return 1
                a = {qid: base_vals[qid] for qid in common}
                b = {qid: vals[qid] for qid in common}
                try:
                    pb = paired_bootstrap(a, b, B, seed)
                except ValueError as exc:
                    _err(f"cannot compare {r['dir']} with baseline: {exc}")
                    return 1
                n_compared += 1
                verdict = (
                    "significant" if (pb["ci_low"] > 0 or pb["ci_high"] < 0) else "not significant"
                )
                lines.append(
                    f"  {r['meta']['config_id']}: mean_diff={pb['mean_diff']:+.4f} "
                    f"CI95=[{pb['ci_low']:+.4f}, {pb['ci_high']:+.4f}] "
                    f"share_positive={pb['share_positive']:.3f} n={pb['n']} -> {verdict}"
                )
            lines.append(
                f"configurations compared against baseline: {n_compared} "
                "(multiple-comparisons reminder: more configs tried = more chances of "
                "a significant-looking difference)"
            )
    print("\n".join(lines))
    return 0
