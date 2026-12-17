"""Golden set schema (decision 23).

One YAML file per split (eval/golden/dev.yaml, eval/golden/test.yaml), each a list
of question mappings. Extra keys are rejected. The split is determined by the
file, not a field.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ID_RE = re.compile(r"^g\d{3,}$")

LANGS = ("uk", "en")
TYPES = ("factual", "multi", "unanswerable")


def heading_key(section_id: str) -> str:
    """The heading path of a section_id, without file prefix or '#N' duplicate suffix.

    Used to require `multi` questions to span at least 2 distinct headings.
    """
    _, sep, rest = section_id.partition(" > ")
    heading = rest if sep else section_id
    return re.sub(r"#\d+$", "", heading)


class GoldenQuestion(BaseModel):
    """One golden question. Field rules implement decision 23."""

    model_config = ConfigDict(extra="forbid")

    id: str
    question: str
    lang: Literal["uk", "en"]
    type: Literal["factual", "multi", "unanswerable"]
    gold_sources: list[str]
    must_include: list[list[str]]
    reference_answer: str
    absence_terms: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("id")
    @classmethod
    def _id_format(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError(f"id must match ^g\\d{{3,}}$ (e.g. g001), got {v!r}")
        return v

    @field_validator("question", "reference_answer")
    @classmethod
    def _non_empty(cls, v: str, info) -> str:
        if not v.strip():
            raise ValueError(f"{info.field_name} must not be empty")
        return v

    @field_validator("gold_sources")
    @classmethod
    def _sources_non_empty_strings(cls, v: list[str]) -> list[str]:
        for s in v:
            if not s.strip():
                raise ValueError("gold_sources entries must be non-empty section_id strings")
        return v

    @field_validator("must_include")
    @classmethod
    def _groups(cls, v: list[list[str]]) -> list[list[str]]:
        for group in v:
            if not group:
                raise ValueError("must_include groups must be non-empty lists of strings")
            for variant in group:
                if not variant.strip():
                    raise ValueError("must_include variants must be non-empty strings")
        return v

    @field_validator("absence_terms")
    @classmethod
    def _absence_non_empty_strings(cls, v: list[str]) -> list[str]:
        for t in v:
            if not t.strip():
                raise ValueError("absence_terms entries must be non-empty strings")
        return v

    @model_validator(mode="after")
    def _type_rules(self) -> GoldenQuestion:
        if self.type == "unanswerable":
            if self.gold_sources:
                raise ValueError("unanswerable questions must have empty gold_sources")
            if not self.absence_terms:
                raise ValueError("unanswerable questions need at least 1 absence_term")
        elif self.type == "factual":
            if len(self.gold_sources) != 1:
                raise ValueError(
                    f"factual questions need exactly 1 gold source, got {len(self.gold_sources)}"
                )
        elif self.type == "multi":
            if len(self.gold_sources) < 2:
                raise ValueError(
                    f"multi questions need at least 2 gold sources, got {len(self.gold_sources)}"
                )
            if len({heading_key(s) for s in self.gold_sources}) < 2:
                raise ValueError(
                    "multi questions need gold sources from at least 2 distinct headings, "
                    f"got {self.gold_sources}"
                )
        return self


class SplitFileError(ValueError):
    """A golden split file failed to load or validate (clean message, no traceback)."""


def load_split(path: Path | str) -> list[GoldenQuestion]:
    """Load one split file (a YAML list). Raises SplitFileError with a clean message."""
    path = Path(path)
    if not path.is_file():
        raise SplitFileError(f"{path}: file not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SplitFileError(f"{path}: invalid YAML: {exc}") from exc
    if data is None:
        return []
    if not isinstance(data, list):
        raise SplitFileError(f"{path}: expected a YAML list of questions at top level")
    questions: list[GoldenQuestion] = []
    for i, item in enumerate(data):
        where = f"{path}: entry {i}"
        if not isinstance(item, dict):
            raise SplitFileError(f"{where}: expected a mapping, got {type(item).__name__}")
        try:
            questions.append(GoldenQuestion(**item))
        except Exception as exc:
            raise SplitFileError(f"{where}: {exc}") from exc
    return questions
