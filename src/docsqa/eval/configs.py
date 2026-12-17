"""eval/configs.yaml + eval/final_configs.yaml — decision 30.

Named experiment configurations: id -> {embedder, chunking, retriever, notes}.
Extra keys rejected. `eval/final_configs.yaml` is a plain YAML list of config ids
that are allowed to run on the test split with `--final` (decision 25).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, TypeAdapter, model_validator


class EvalConfig(BaseModel):
    """One named experiment configuration (decision 30)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    embedder: str | None = None  # required unless retriever == "bm25"
    chunking: str  # heading | heading_overlap | fixed
    retriever: Literal["vector", "bm25", "hybrid"]
    notes: str = ""

    @model_validator(mode="after")
    def _embedder_for_non_bm25(self) -> EvalConfig:
        if self.retriever != "bm25" and not self.embedder:
            raise ValueError(
                f"config {self.id!r}: embedder is required for retriever {self.retriever!r}"
            )
        return self


class ConfigsFile(BaseModel):
    """Top level of eval/configs.yaml."""

    model_config = ConfigDict(extra="forbid")

    configs: dict[str, EvalConfig]

    @model_validator(mode="after")
    def _ids_match_keys(self) -> ConfigsFile:
        for key, cfg in self.configs.items():
            if cfg.id != key:
                raise ValueError(f"config key {key!r} but id {cfg.id!r} — they must match")
        return self


class EvalConfigsError(ValueError):
    """Clean one-line failure for bad configs files."""


def load_configs(path: Path | str) -> ConfigsFile:
    path = Path(path)
    if not path.is_file():
        raise EvalConfigsError(f"{path}: file not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise EvalConfigsError(f"{path}: invalid YAML: {exc}") from exc
    try:
        return ConfigsFile(**(data or {}))
    except Exception as exc:
        raise EvalConfigsError(f"{path}: {exc}") from exc


_FINAL_ADAPTER = TypeAdapter(list[str])


def load_final_configs(path: Path | str) -> list[str]:
    """eval/final_configs.yaml — a YAML list of config ids allowed on the test split."""
    path = Path(path)
    if not path.is_file():
        raise EvalConfigsError(f"{path}: file not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise EvalConfigsError(f"{path}: invalid YAML: {exc}") from exc
    if data is None:
        return []
    try:
        return _FINAL_ADAPTER.validate_python(data)
    except Exception as exc:
        raise EvalConfigsError(f"{path}: expected a list of config id strings: {exc}") from exc
