"""Configuration models and YAML loaders for DocsQA.

All models use ``extra="forbid"`` so unknown keys are rejected.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict


class CorpusConfig(BaseModel):
    """config/corpus.yaml — pinned corpus source (decision 10)."""

    model_config = ConfigDict(extra="forbid")

    repo_url: str
    tag: str
    commit: str
    sparse_paths: list[str]
    license_name: str
    license_file: str


class LlmConfig(BaseModel):
    """LLM section of config/default.yaml."""

    model_config = ConfigDict(extra="forbid")

    model: str
    think: bool  # qwen3 "thinking" flag; default off; recorded in every run (techContext.md)


class DefaultConfig(BaseModel):
    """config/default.yaml — default run configuration."""

    model_config = ConfigDict(extra="forbid")

    llm: LlmConfig
    embedder: str  # placeholder for now (bge-m3 vs nomic-embed-text compared later)
    chunking: str  # placeholder; chunking strategies decided in Stage 2
    retriever: str  # placeholder; vector / bm25 / rrf in Stage 3
    retrieval_depth: int  # FIXED at 20 for all retrieval metrics (decision 3)
    context_budget_tokens: int  # PLACEHOLDER: in tokens, tuned only on final configs (decision 3)
    seed: int
    ollama_host: str = "http://localhost:11434"


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping at top level")
    return data


class TargetSubstitutions(BaseModel):
    """config/target_substitutions.yaml — neutral mapping for {IDF_TARGET_*} keys.

    ``IDF_TARGET_NAME`` is special-cased in the parser (decision 12) and must not appear
    here. Unknown top-level keys are rejected.
    """

    model_config = ConfigDict(extra="forbid")

    mapping: dict[str, str]


def load_corpus_config(path: Path | str) -> CorpusConfig:
    return CorpusConfig(**_load_yaml(Path(path)))


def load_default_config(path: Path | str) -> DefaultConfig:
    return DefaultConfig(**_load_yaml(Path(path)))


def load_target_substitutions(path: Path | str) -> TargetSubstitutions:
    cfg = TargetSubstitutions(**_load_yaml(Path(path)))
    if "IDF_TARGET_NAME" in cfg.mapping:
        raise ValueError("IDF_TARGET_NAME is handled by the parser (decision 12), remove it")
    return cfg
