"""`docsqa golden ...` — golden set tooling (Stage 4, decisions 23-24).

Subcommands: check, sample, find, show, stats. All expected failures print a
short message and return exit code 1 — no tracebacks.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

from docsqa.corpus.chunking import TOKEN_RE
from docsqa.golden.resolve import (
    FOLDERS,
    SectionIndex,
    UnknownSectionError,
    build_index,
    default_corpus_paths,
    folder_of,
    normalize,
)
from docsqa.golden.schema import GoldenQuestion, SplitFileError, load_split

CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")  # Cyrillic block (covers uk incl. іїєґ)
DEFAULT_DEV = "eval/golden/dev.yaml"
DEFAULT_TEST = "eval/golden/test.yaml"

QUOTA_TOTAL = (80, 100)
QUOTA_DEV_SHARE = (0.50, 0.60)  # "about 55/45"
QUOTA_MIN_TYPE = 5  # unanswerable and multi, in BOTH splits


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _tokens(text: str) -> set[str]:
    return set(TOKEN_RE.findall(text.lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# --------------------------------------------------------------------------- loading


def _load_splits(
    dev_path: Path, test_path: Path
) -> tuple[dict[str, list[GoldenQuestion]], list[str]]:
    splits: dict[str, list[GoldenQuestion]] = {}
    errors: list[str] = []
    for split, path in (("dev", dev_path), ("test", test_path)):
        try:
            splits[split] = load_split(path)
        except SplitFileError as exc:
            errors.append(str(exc))
    return splits, errors


def _get_index(args) -> SectionIndex | None:
    """Build the section index once per command run; clean error if corpus missing."""
    try:
        corpus_root, sparse_paths, mapping = default_corpus_paths(args.corpus_config)
    except Exception as exc:
        _err(f"cannot load corpus config: {exc}")
        return None
    if args.corpus_root:
        corpus_root = Path(args.corpus_root)
    if not corpus_root.is_dir():
        _err(f"corpus missing at {corpus_root} — run `docsqa fetch` first")
        return None
    try:
        return build_index(corpus_root, sparse_paths, mapping or {})
    except Exception as exc:
        _err(f"corpus parse failed: {exc}")
        return None


def _index_or_exit(args) -> SectionIndex | None:
    index = _get_index(args)
    if index is not None:
        print(
            f"corpus parsed: {index.n_files} files, {len(index.entries)} sections "
            f"in {index.parse_seconds:.2f}s"
        )
    return index


# --------------------------------------------------------------------------- quotas


def quota_lines(splits: dict[str, list[GoldenQuestion]]) -> list[tuple[str, bool]]:
    """Quota report vs targets (decision 5). Returns (line, ok) pairs."""
    dev, test = splits.get("dev", []), splits.get("test", [])
    total = len(dev) + len(test)
    lines: list[tuple[str, bool]] = []
    ok = QUOTA_TOTAL[0] <= total <= QUOTA_TOTAL[1]
    lines.append((f"total questions {total} (target {QUOTA_TOTAL[0]}-{QUOTA_TOTAL[1]})", ok))
    if total:
        share = len(dev) / total
        ok = QUOTA_DEV_SHARE[0] <= share <= QUOTA_DEV_SHARE[1]
        lines.append(
            (f"dev/test split {len(dev)}/{len(test)} = {share:.0%} dev (target about 55/45)", ok)
        )
    for split, qs in (("dev", dev), ("test", test)):
        for qtype in ("unanswerable", "multi"):
            n = sum(1 for q in qs if q.type == qtype)
            lines.append(
                (f"{split}: {n} {qtype} (target >= {QUOTA_MIN_TYPE})", n >= QUOTA_MIN_TYPE)
            )
        langs = {q.lang for q in qs}
        ok = {"uk", "en"} <= langs
        lines.append((f"{split}: languages present {sorted(langs)} (target uk+en)", ok))
    return lines


# --------------------------------------------------------------------------- check


def run_check(
    dev_path: Path | str = DEFAULT_DEV,
    test_path: Path | str = DEFAULT_TEST,
    strict: bool = False,
    index: SectionIndex | None = None,
) -> tuple[int, list[str]]:
    """`docsqa golden check`. Returns (exit_code, output_lines)."""
    out: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []

    splits, load_errors = _load_splits(Path(dev_path), Path(test_path))
    errors.extend(load_errors)
    dev, test = splits.get("dev", []), splits.get("test", [])
    all_q = [("dev", q) for q in dev] + [("test", q) for q in test]

    # unique ids across both files
    seen: dict[str, str] = {}
    for split, q in all_q:
        if q.id in seen:
            errors.append(f"duplicate id {q.id!r} in both {seen[q.id]} and {split}")
        else:
            seen[q.id] = split

    # section resolution + decision 24 checks need the corpus
    needs_corpus = any(q.gold_sources or q.type == "unanswerable" for _, q in all_q)
    if index is None and needs_corpus:
        out.append("note: no corpus index supplied; section checks skipped")
    if index is not None:
        resolved: dict[str, object] = {}
        for split, q in all_q:
            for sid in q.gold_sources:
                if sid in resolved:
                    continue
                try:
                    resolved[sid] = index.resolve(sid)
                except UnknownSectionError as exc:
                    errors.append(f"{split}/{q.id}: {exc.args[0]}")

        # dev/test gold sections disjoint (error always, decision 24)
        dev_secs = {s for q in dev for s in q.gold_sources}
        test_secs = {s for q in test for s in q.gold_sources}
        overlap = sorted(dev_secs & test_secs)
        if overlap:
            errors.append(f"dev/test gold section overlap (decision 24): {overlap}")

        # must_include satisfiable (decision 24: error in strict mode)
        for split, q in all_q:
            if not q.gold_sources:
                continue
            gold_text = normalize(
                "\n".join(str(resolved[s].text) for s in q.gold_sources if s in resolved)
            )
            for group in q.must_include:
                if not any(normalize(v) in gold_text for v in group):
                    msg = (
                        f"{split}/{q.id}: must_include group {group} has no variant in the "
                        "gold section text"
                    )
                    (errors if strict else warnings).append(msg)

        # absence check for unanswerable (decision 24: error in strict mode)
        corpus_norm = index.corpus_text()
        for split, q in all_q:
            if q.type != "unanswerable":
                continue
            present = [t for t in q.absence_terms if normalize(t) in corpus_norm]
            if present:
                msg = (
                    f"{split}/{q.id}: absence_terms present in corpus (absence check failed): "
                    f"{present}"
                )
                (errors if strict else warnings).append(msg)

    # near-duplicate questions (token Jaccard > 0.8, within and across splits): warning
    tok_cache = {q.id: _tokens(q.question) for _, q in all_q}
    for i, (s1, q1) in enumerate(all_q):
        for s2, q2 in all_q[i + 1 :]:
            if _jaccard(tok_cache[q1.id], tok_cache[q2.id]) > 0.8:
                warnings.append(
                    f"near-duplicate questions {q1.id} ({s1}) and {q2.id} ({s2}) "
                    f"Jaccard={_jaccard(tok_cache[q1.id], tok_cache[q2.id]):.2f}"
                )

    # heading-copy check: question contains full gold section title, or Jaccard > 0.6
    if index is not None:
        for split, q in all_q:
            qnorm = normalize(q.question)
            for sid in q.gold_sources:
                entry = resolved.get(sid)
                if entry is None:
                    continue
                title_norm = normalize(entry.title)  # type: ignore[attr-defined]
                if title_norm and title_norm in qnorm:
                    warnings.append(
                        f"{split}/{q.id}: question contains the full heading {entry.title!r} "
                        "of a gold section"
                    )
                elif _jaccard(tok_cache[q.id], _tokens(entry.title)) > 0.6:  # type: ignore[attr-defined]
                    warnings.append(
                        f"{split}/{q.id}: question too similar to heading "
                        f"{entry.title!r} (Jaccard>0.6)"  # type: ignore[attr-defined]
                    )

    # language sanity: uk requires Cyrillic, en requires none (error)
    for split, q in all_q:
        has_cyr = bool(CYRILLIC_RE.search(q.question))
        if q.lang == "uk" and not has_cyr:
            errors.append(f"{split}/{q.id}: lang=uk but the question has no Cyrillic letters")
        if q.lang == "en" and has_cyr:
            errors.append(f"{split}/{q.id}: lang=en but the question contains Cyrillic letters")

    # quotas: warnings in normal mode, errors in --strict
    quota = quota_lines(splits)
    for line, ok in quota:
        if not ok:
            (errors if strict else warnings).append(f"quota: {line}")

    out.append("== errors ==")
    out.extend(f"  {e}" for e in errors) if errors else out.append("  (none)")
    out.append("== warnings ==")
    out.extend(f"  {w}" for w in warnings) if warnings else out.append("  (none)")
    out.append("== quotas ==")
    out.extend(f"  [{'ok' if ok else 'FAIL'}] {line}" for line, ok in quota)
    out.append(
        f"result: {'FAIL' if errors else 'OK'} ({len(errors)} errors, {len(warnings)} warnings)"
    )
    return (1 if errors else 0), out


def cmd_check(args) -> int:
    index = None
    splits, load_errors = _load_splits(Path(args.dev), Path(args.test))
    if not load_errors and any(
        q.gold_sources or q.type == "unanswerable" for qs in splits.values() for q in qs
    ):
        index = _index_or_exit(args)
        if index is None:
            return 1
    code, lines = run_check(args.dev, args.test, strict=args.strict, index=index)
    print("\n".join(lines))
    return code


# --------------------------------------------------------------------------- sample


def _largest_remainder(total: int, weights: list[int]) -> list[int]:
    wsum = sum(weights) or 1
    quotas = [total * w / wsum for w in weights]
    base = [int(q) for q in quotas]
    rem = total - sum(base)
    order = sorted(range(len(weights)), key=lambda i: quotas[i] - base[i], reverse=True)
    for i in order[:rem]:
        base[i] += 1
    return base


def eligible_sections(
    index: SectionIndex,
    folder: str | None,
    min_tokens: int,
    exclude_used: bool = False,
    split: str = "dev",
    dev_path: Path | str = DEFAULT_DEV,
    test_path: Path | str = DEFAULT_TEST,
) -> list:
    entries = [e for e in index.entries if not e.is_stub() and e.tokens >= min_tokens]
    if folder:
        entries = [e for e in entries if folder_of(e.file) == folder]
    if exclude_used:
        splits, _ = _load_splits(Path(dev_path), Path(test_path))
        used_any = {s for qs in splits.values() for q in qs for s in q.gold_sources}
        other = "test" if split == "dev" else "dev"
        other_files = {s.split(" > ", 1)[0] for q in splits.get(other, []) for s in q.gold_sources}
        entries = [e for e in entries if e.section_id not in used_any and e.file not in other_files]
    return entries


def sample_sections(
    index: SectionIndex,
    n: int,
    seed: int,
    folder: str | None = None,
    min_tokens: int = 120,
    exclude_used: bool = False,
    split: str = "dev",
    dev_path: Path | str = DEFAULT_DEV,
    test_path: Path | str = DEFAULT_TEST,
) -> list:
    entries = eligible_sections(index, folder, min_tokens, exclude_used, split, dev_path, test_path)
    strata: dict[str, list] = {}
    for e in entries:
        strata.setdefault(folder_of(e.file), []).append(e)
    rng = random.Random(seed)
    picked: list = []
    folders = sorted(strata) if folder is None else [folder]
    weights = [len(strata[f]) for f in folders]
    quotas = _largest_remainder(min(n, len(entries)), weights)
    for f, k in zip(folders, quotas, strict=True):
        pool = list(strata[f])
        rng.shuffle(pool)
        picked.extend(pool[:k])
    return picked


def cmd_sample(args) -> int:
    index = _index_or_exit(args)
    if index is None:
        return 1
    picked = sample_sections(
        index,
        n=args.n,
        seed=args.seed,
        folder=args.folder,
        min_tokens=args.min_tokens,
        exclude_used=args.exclude_used,
        split=args.split,
        dev_path=args.dev,
        test_path=args.test,
    )
    print(
        f"sampled {len(picked)} section(s) (n={args.n} seed={args.seed} "
        f"folder={args.folder or 'all'} min_tokens={args.min_tokens} "
        f"exclude_used={args.exclude_used})"
    )
    for e in picked:
        print(f"\n===== {e.section_id} =====")
        print(
            f"file: {e.file}  chars: [{e.char_start}, {e.char_end})  tokens: {e.tokens}  "
            f"folder: {folder_of(e.file)}"
        )
        print(e.text)
    return 0


# --------------------------------------------------------------------------- find


def _snippet(text: str, term: str, width: int = 100) -> str:
    m = re.search(re.escape(term), text, re.IGNORECASE)
    if not m:
        return ""
    s = max(0, m.start() - width // 3)
    e = min(len(text), m.end() + width)
    snip = " ".join(text[s:e].split())
    return f"...{snip}..."


def find_lines(
    index: SectionIndex, terms: list[str], all_matches: bool = False, limit: int = 20
) -> list[str]:
    """Core of `docsqa golden find`: returns output lines."""
    out: list[str] = []
    hits: list[tuple[str, str, int, str]] = []  # (kind_id, term, count, snippet)
    for term in terms:
        tnorm = normalize(term)
        for e in index.entries:
            c = e.text.lower().count(tnorm)
            if c:
                hits.append((e.section_id, term, c, _snippet(e.text, term)))
        # file-level matches catch terms spanning section boundaries
        for fname, ftext in sorted(index.file_texts.items()):
            c = ftext.lower().count(tnorm)
            if c and not any(h[0].startswith(fname + " > ") and h[1] == term for h in hits):
                hits.append((f"{fname} (file-level)", term, c, _snippet(ftext, term)))
    if all_matches and len(terms) > 1:
        by_unit: dict[str, set[str]] = {}
        for sid, term, _c, _s in hits:
            by_unit.setdefault(sid, set()).add(term)
        keep = {u for u, ts in by_unit.items() if set(terms) <= ts}
        hits = [h for h in hits if h[0] in keep]
    total = sum(h[2] for h in hits)
    if not hits:
        out.append(
            f"0 occurrences of {terms} in {len(index.entries)} sections "
            f"({len(index.file_texts)} files)"
        )
        return out
    out.append(
        f"{total} occurrence(s) of {terms} in {len({h[0] for h in hits})} section(s)/file(s):"
    )
    for sid, term, c, snip in hits[:limit]:
        out.append(f"  {sid}  [{term}] x{c}")
        out.append(f"    {snip}")
    if len(hits) > limit:
        out.append(f"  ... and {len(hits) - limit} more (use --limit)")
    return out


def cmd_find(args) -> int:
    index = _index_or_exit(args)
    if index is None:
        return 1
    print("\n".join(find_lines(index, args.terms, args.all, args.limit)))
    return 0


# --------------------------------------------------------------------------- show


def show_lines(index: SectionIndex, section_id: str) -> tuple[int, list[str]]:
    """Core of `docsqa golden show`: (exit_code, output lines)."""
    try:
        e = index.resolve(section_id)
    except UnknownSectionError as exc:
        return 1, [f"error: {exc.args[0]}"]
    lines = [
        f"section_id: {e.section_id}",
        f"file: {e.file}  chars: [{e.char_start}, {e.char_end})  tokens: {e.tokens}  "
        f"level: {e.level}  from_include: {e.from_include}",
        f"heading_path: {' > '.join(e.heading_path) if e.heading_path else '(file preamble)'}",
        "",
        e.text,
    ]
    return 0, lines


def cmd_show(args) -> int:
    index = _index_or_exit(args)
    if index is None:
        return 1
    code, lines = show_lines(index, args.section_id)
    print("\n".join(lines))
    return code


# --------------------------------------------------------------------------- stats


def _pct(sorted_vals: list[int], q: float) -> int:
    if not sorted_vals:
        return 0
    return sorted_vals[min(len(sorted_vals) - 1, int(q * len(sorted_vals)))]


def stats_lines(
    dev_path: Path | str = DEFAULT_DEV,
    test_path: Path | str = DEFAULT_TEST,
) -> tuple[int, list[str]]:
    out: list[str] = []
    splits, errors = _load_splits(Path(dev_path), Path(test_path))
    for e in errors:
        out.append(f"error: {e}")
    if errors:
        return 1, out
    dev, test = splits["dev"], splits["test"]
    for split, qs in (("dev", dev), ("test", test)):
        out.append(f"== {split}: {len(qs)} questions ==")
        by_type: dict[str, int] = {}
        by_lang: dict[str, int] = {}
        by_folder: dict[str, int] = {}
        for q in qs:
            by_type[q.type] = by_type.get(q.type, 0) + 1
            by_lang[q.lang] = by_lang.get(q.lang, 0) + 1
            folder = folder_of(q.gold_sources[0].split(" > ", 1)[0]) if q.gold_sources else "-"
            by_folder[folder] = by_folder.get(folder, 0) + 1
        out.append(f"  by type: {dict(sorted(by_type.items()))}")
        out.append(f"  by lang: {dict(sorted(by_lang.items()))}")
        out.append(f"  by folder: {dict(sorted(by_folder.items()))}")

    all_q = dev + test
    gold = [s for q in all_q for s in q.gold_sources]
    distinct = sorted(set(gold))
    per_section: dict[str, int] = {}
    for s in gold:
        per_section[s] = per_section.get(s, 0) + 1
    src_hist: dict[int, int] = {}
    for q in all_q:
        src_hist[len(q.gold_sources)] = src_hist.get(len(q.gold_sources), 0) + 1
    qlens = sorted(len(_tokens(q.question)) for q in all_q)
    shared = sorted(s for s, c in per_section.items() if c > 1)
    shared_set = set(shared)
    n_sharing = sum(1 for q in all_q if any(s in shared_set for s in q.gold_sources))
    out.append(
        f"distinct gold sections: {len(distinct)}; questions sharing a section with another "
        f"question: {n_sharing}"
    )
    out.append(f"gold-source count histogram: {dict(sorted(src_hist.items()))}")
    out.append(
        f"question length (tokens): min={qlens[0] if qlens else 0} "
        f"p50={_pct(qlens, 0.5)} max={qlens[-1] if qlens else 0}"
    )
    out.append(f"sections used by more than one question: {shared if shared else '(none)'}")
    out.append("== quotas ==")
    for line, ok in quota_lines(splits):
        out.append(f"  [{'ok' if ok else 'FAIL'}] {line}")
    return 0, out


def cmd_stats(args) -> int:
    code, lines = stats_lines(args.dev, args.test)
    print("\n".join(lines))
    return code


# --------------------------------------------------------------------------- argparse wiring


def add_golden_parser(sub) -> None:
    golden = sub.add_parser("golden", help="golden set tooling (Stage 4)")
    gsub = golden.add_subparsers(dest="golden_command", required=True)

    def common(p, corpus=True):
        if corpus:
            p.add_argument("--corpus-config", default="config/corpus.yaml")
            p.add_argument("--corpus-root", default=None, help="override corpus root")
        p.add_argument("--dev", default=DEFAULT_DEV)
        p.add_argument("--test", default=DEFAULT_TEST)

    p_check = gsub.add_parser("check", help="validate both splits (decisions 23-24)")
    p_check.add_argument("--strict", action="store_true", help="quota/leakage failures are errors")
    common(p_check)

    p_sample = gsub.add_parser("sample", help="stratified random sample of sections")
    p_sample.add_argument("--n", type=int, required=True)
    p_sample.add_argument("--seed", type=int, required=True)
    p_sample.add_argument("--folder", choices=list(FOLDERS), default=None)
    p_sample.add_argument("--min-tokens", type=int, default=120)
    p_sample.add_argument("--exclude-used", action="store_true")
    p_sample.add_argument(
        "--split",
        choices=["dev", "test"],
        default="dev",
        help="target split for --exclude-used (default dev)",
    )
    common(p_sample)

    p_find = gsub.add_parser("find", help="substring search over section/file texts")
    p_find.add_argument("terms", nargs="+")
    p_find.add_argument("--all", action="store_true", help="require ALL terms in the same unit")
    p_find.add_argument("--limit", type=int, default=20)
    common(p_find, corpus=True)

    p_show = gsub.add_parser("show", help="print one section's full cleaned text and char range")
    p_show.add_argument("section_id")
    common(p_show, corpus=True)

    p_stats = gsub.add_parser("stats", help="statistics over the golden set (no corpus needed)")
    common(p_stats, corpus=False)


def run_golden(args) -> int:
    cmd = args.golden_command
    if cmd == "check":
        return cmd_check(args)
    if cmd == "sample":
        return cmd_sample(args)
    if cmd == "find":
        return cmd_find(args)
    if cmd == "show":
        return cmd_show(args)
    if cmd == "stats":
        return cmd_stats(args)
    _err(f"unknown golden command {cmd!r}")
    return 2
