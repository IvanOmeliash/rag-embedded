"""Configuration models and YAML loaders for DocsQA.

All models use ``extra="forbid"`` so unknown keys are rejected.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, model_validator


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


class ChunkingConfig(BaseModel):
    """Chunking section of config/default.yaml (Stage 2c).

    ``max_tokens``/``overlap_tokens`` may be omitted (None) and are then resolved from the
    per-strategy presets in STRATEGY_PRESETS (explicit values always win).
    """

    model_config = ConfigDict(extra="forbid")

    strategy: str = "heading"  # heading | heading_overlap | fixed
    max_tokens: int | None = None
    overlap_tokens: int | None = None
    heading_prefix: bool = True
    dedup: bool = True


STRATEGY_PRESETS: dict[str, dict[str, int]] = {
    "heading": {"max_tokens": 400, "overlap_tokens": 0},
    "heading_overlap": {"max_tokens": 400, "overlap_tokens": 50},
    "fixed": {"max_tokens": 256, "overlap_tokens": 0},
}
STRATEGIES = tuple(STRATEGY_PRESETS)


class ResolvedChunking(BaseModel):
    """ChunkingConfig with presets applied."""

    model_config = ConfigDict(extra="forbid")

    strategy: str
    max_tokens: int
    overlap_tokens: int
    heading_prefix: bool
    dedup: bool


def resolve_chunking(cfg: ChunkingConfig) -> ResolvedChunking:
    if cfg.strategy not in STRATEGY_PRESETS:
        raise ValueError(
            f"unknown chunking strategy {cfg.strategy!r}; expected one of {STRATEGIES}"
        )
    preset = STRATEGY_PRESETS[cfg.strategy]
    return ResolvedChunking(
        strategy=cfg.strategy,
        max_tokens=cfg.max_tokens if cfg.max_tokens is not None else preset["max_tokens"],
        overlap_tokens=(
            cfg.overlap_tokens if cfg.overlap_tokens is not None else preset["overlap_tokens"]
        ),
        heading_prefix=cfg.heading_prefix,
        dedup=cfg.dedup,
    )


class EmbedderEntry(BaseModel):
    """Per-embedder settings (decision 18): prefixes are config, never mixed up."""

    model_config = ConfigDict(extra="forbid")

    doc_prefix: str = ""
    query_prefix: str = ""
    batch_size: int = 32


class Bm25Config(BaseModel):
    """BM25 parameters (decision 20)."""

    model_config = ConfigDict(extra="forbid")

    k1: float = 1.5
    b: float = 0.75


class HybridConfig(BaseModel):
    """Hybrid RRF parameters (decision 21)."""

    model_config = ConfigDict(extra="forbid")

    rrf_k: int = 60
    candidate_depth: int = 50


class DefaultConfig(BaseModel):
    """config/default.yaml — default run configuration."""

    model_config = ConfigDict(extra="forbid")

    llm: LlmConfig
    embedder: str  # active embedder name; must be a key of `embedders`
    embedders: dict[str, EmbedderEntry]  # per-embedder prefixes/batch (decision 18)
    chunking: ChunkingConfig
    retriever: str  # vector / bm25 / hybrid
    retrieval_depth: int  # FIXED at 20 for all retrieval metrics (decision 3)
    context_budget_tokens: int  # PLACEHOLDER: in tokens, tuned only on final configs (decision 3)
    seed: int
    ollama_host: str = "http://localhost:11434"
    bm25: Bm25Config = Bm25Config()
    hybrid: HybridConfig = HybridConfig()

    @model_validator(mode="after")
    def _embedder_known(self) -> DefaultConfig:
        if self.embedder not in self.embedders:
            raise ValueError(
                f"active embedder {self.embedder!r} is not defined in `embedders` "
                f"(known: {sorted(self.embedders)})"
            )
        return self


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
    bad = sorted(k for k in cfg.mapping if not k.startswith("IDF_TARGET_"))
    if bad:
        raise ValueError(
            "target_substitutions.yaml keys must start with IDF_TARGET_ "
            f"(ordinary variables like IDF_PATH would corrupt $ENV{{...}} text): {bad}"
        )
    return cfg
