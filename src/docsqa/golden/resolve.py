"""Corpus-backed section resolution for the golden set (decisions 14, 23).

The corpus is parsed ONCE per command run with the existing parser; the section
index is cached in memory. section_id -> (file, char_start, char_end, text).
Char ranges are computed on demand and never stored in the YAML (decision 23).
"""

from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass
from pathlib import Path

from docsqa.config import load_corpus_config, load_target_substitutions
from docsqa.corpus.chunking import count_tokens
from docsqa.corpus.ingest import parse_corpus
from docsqa.corpus.rst import load_text

FOLDERS = ("get-started", "api-guides", "peripherals")

# file path prefix -> folder label for stratification
_FOLDER_PREFIXES = {
    "docs/en/get-started/": "get-started",
    "docs/en/api-guides/": "api-guides",
    "docs/en/api-reference/peripherals/": "peripherals",
}

_NORM_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase + whitespace-collapse; used for all substring/Jaccard matching."""
    return _NORM_RE.sub(" ", text.lower()).strip()


def folder_of(file_rel: str) -> str:
    for prefix, folder in _FOLDER_PREFIXES.items():
        if file_rel.startswith(prefix):
            return folder
    return "other"


@dataclass
class SectionEntry:
    section_id: str
    file: str
    title: str
    heading_path: tuple[str, ...]
    level: int
    char_start: int
    char_end: int
    from_include: bool
    text: str  # full cleaned section text: title + own body (decision 14 range)
    tokens: int

    @property
    def body_text(self) -> str:
        return self.text

    def is_stub(self) -> bool:
        """Index/toctree stub or include-derived section (never eligible for sampling)."""
        if self.from_include:
            return True
        if Path(self.file).name == "index.rst":
            return True
        if self.title.strip().lower() in {"index", "contents", "table of contents"}:
            return True
        return not self.text.strip()


class UnknownSectionError(KeyError):
    """Unknown section_id; message carries the 3 closest known section ids."""


class SectionIndex:
    """In-memory index over one parsed corpus."""

    def __init__(
        self,
        entries: list[SectionEntry],
        file_texts: dict[str, str],
        parse_seconds: float,
        n_files: int,
    ):
        self.entries = entries
        self.by_id: dict[str, SectionEntry] = {e.section_id: e for e in entries}
        self.file_texts = file_texts
        self.parse_seconds = parse_seconds
        self.n_files = n_files

    def resolve(self, section_id: str) -> SectionEntry:
        entry = self.by_id.get(section_id)
        if entry is not None:
            return entry
        close = difflib.get_close_matches(section_id, self.by_id.keys(), n=3, cutoff=0.5)
        hint = f" Did you mean: {', '.join(close)}?" if close else ""
        raise UnknownSectionError(f"unknown section_id {section_id!r}.{hint}")

    def corpus_text(self) -> str:
        """Normalized concatenation of ALL file texts (absence checks, decision 24)."""
        return normalize("\n".join(self.file_texts[f] for f in sorted(self.file_texts)))


def build_index(
    corpus_root: Path | str,
    sparse_paths: list[str],
    mapping: dict[str, str],
) -> SectionIndex:
    """Parse the corpus once and index every section. Reports parse time via parse_seconds."""
    corpus_root = Path(corpus_root)
    start = time.perf_counter()
    docs = parse_corpus(corpus_root, sparse_paths, mapping)
    parse_seconds = time.perf_counter() - start

    entries: list[SectionEntry] = []
    file_texts: dict[str, str] = {}
    for doc in docs:
        file_texts[doc.file] = load_text(corpus_root / doc.file)
        for sec in doc.sections:
            body = "\n\n".join(b.text for b in sec.blocks if b.text.strip())
            text = f"{sec.title}\n\n{body}" if sec.title else body
            entries.append(
                SectionEntry(
                    section_id=sec.section_id,
                    file=sec.file,
                    title=sec.title,
                    heading_path=sec.heading_path,
                    level=sec.level,
                    char_start=sec.char_start,
                    char_end=sec.char_end,
                    from_include=sec.from_include,
                    text=text,
                    tokens=count_tokens(text),
                )
            )
    return SectionIndex(entries, file_texts, parse_seconds, len(docs))


def default_corpus_paths(
    corpus_config_path: Path | str = "config/corpus.yaml",
    substitutions_path: Path | str = "config/target_substitutions.yaml",
) -> tuple[Path, list[str], dict[str, str]]:
    """(corpus_root, sparse_paths, mapping) from the repo config, like `docsqa ingest`."""
    corpus_config_path = Path(corpus_config_path)
    corpus_cfg = load_corpus_config(corpus_config_path)
    mapping = load_target_substitutions(substitutions_path).mapping
    corpus_root = corpus_config_path.resolve().parent.parent / "corpus" / "esp-idf"
    return corpus_root, corpus_cfg.sparse_paths, mapping
