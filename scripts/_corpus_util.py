"""Shared helpers for the Stage 2 scripts (not part of the package, not run in CI)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from docsqa.config import load_corpus_config, load_target_substitutions  # noqa: E402
from docsqa.corpus.inline import discover_chip_roles  # noqa: E402
from docsqa.corpus.rst import load_text, parse_file  # noqa: E402

CORPUS_DIR = ROOT / "corpus" / "esp-idf"


def corpus_available() -> bool:
    return (CORPUS_DIR / ".git").is_dir()


def iter_rst_files():
    """Yield (path, rel) per .rst under the sparse paths. Orphan .inc not indexed (dec. 13)."""
    cfg = load_corpus_config(ROOT / "config" / "corpus.yaml")
    for sparse in cfg.sparse_paths:
        base = CORPUS_DIR / sparse
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.rst")):
            yield p, p.relative_to(CORPUS_DIR).as_posix()


def load_mapping() -> dict[str, str]:
    return load_target_substitutions(ROOT / "config" / "target_substitutions.yaml").mapping


def corpus_chip_roles() -> set[str]:
    roles: set[str] = set()
    for p, _rel in iter_rst_files():
        roles |= discover_chip_roles([load_text(p)])
        for inc in p.parent.rglob("*.inc"):
            roles |= discover_chip_roles([load_text(inc)])
    return roles


def parse_corpus():
    """Parse every in-scope .rst with the corpus-wide chip-role set. Returns list[ParsedDoc]."""
    mapping = load_mapping()
    roles = corpus_chip_roles()
    docs = []
    for p, rel in iter_rst_files():
        docs.append(
            parse_file(p, file_rel=rel, corpus_root=CORPUS_DIR, mapping=mapping, chip_roles=roles)
        )
    return docs
