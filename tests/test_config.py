"""Config loader tests: real YAML files load, unknown keys and bad types are rejected."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from docsqa.config import load_corpus_config, load_default_config

ROOT = Path(__file__).resolve().parents[1]


def test_repo_config_files_load():
    corpus = load_corpus_config(ROOT / "config" / "corpus.yaml")
    assert corpus.repo_url == "https://github.com/espressif/esp-idf.git"
    assert corpus.tag == "v6.1.1"
    assert corpus.commit == "051e4c4eb20346e043cdd47bc388fde75ff8af63"
    assert corpus.sparse_paths == [
        "docs/en/get-started",
        "docs/en/api-guides",
        "docs/en/api-reference/peripherals",
    ]
    assert corpus.license_name == "Apache-2.0"
    assert corpus.license_file == "LICENSE"

    default = load_default_config(ROOT / "config" / "default.yaml")
    assert default.llm.model == "qwen3:4b"
    assert default.llm.think is False
    assert default.embedder == "bge-m3"
    assert set(default.embedders) == {"bge-m3", "nomic-embed-text"}
    assert default.embedders["bge-m3"].doc_prefix == ""
    assert default.embedders["nomic-embed-text"].doc_prefix == "search_document: "
    assert default.embedders["nomic-embed-text"].query_prefix == "search_query: "
    assert default.bm25.k1 == 1.5 and default.bm25.b == 0.75
    assert default.hybrid.rrf_k == 60 and default.hybrid.candidate_depth == 50
    assert default.chunking.strategy == "heading"
    assert default.chunking.heading_prefix is True
    assert default.chunking.dedup is True
    assert default.retriever == "vector"
    assert default.retrieval_depth == 20
    assert default.context_budget_tokens > 0
    assert default.ollama_host == "http://localhost:11434"


def test_unknown_key_rejected(tmp_path):
    p = tmp_path / "corpus.yaml"
    p.write_text(
        "repo_url: https://example.com/x.git\n"
        "tag: v1.0.0\n"
        "commit: abc123\n"
        "sparse_paths: [docs/en]\n"
        "license_name: Apache-2.0\n"
        "license_file: LICENSE\n"
        "unknown_key: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_corpus_config(p)


def test_unknown_key_rejected_default(tmp_path):
    p = tmp_path / "default.yaml"
    p.write_text(
        "llm: {model: qwen3:4b, think: false}\n"
        "embedder: bge-m3\n"
        "chunking: heading\n"
        "retriever: vector\n"
        "retrieval_depth: 20\n"
        "context_budget_tokens: 2048\n"
        "seed: 42\n"
        "surprise: true\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_default_config(p)


def test_bad_type_rejected(tmp_path):
    p = tmp_path / "default.yaml"
    p.write_text(
        "llm: {model: qwen3:4b, think: false}\n"
        "embedder: bge-m3\n"
        "chunking: heading\n"
        "retriever: vector\n"
        "retrieval_depth: not-an-int\n"
        "context_budget_tokens: 2048\n"
        "seed: 42\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_default_config(p)


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_default_config(tmp_path / "nope.yaml")


_BASE = (
    "llm: {model: qwen3:4b, think: false}\n"
    "embedder: bge-m3\n"
    "embedders: {bge-m3: {doc_prefix: '', query_prefix: '', batch_size: 32}}\n"
    "chunking: {strategy: heading}\n"
    "retriever: vector\n"
    "retrieval_depth: 20\n"
    "context_budget_tokens: 2048\n"
    "seed: 42\n"
)


def test_active_embedder_must_be_known(tmp_path):
    p = tmp_path / "default.yaml"
    p.write_text(_BASE.replace("embedder: bge-m3", "embedder: nope"), encoding="utf-8")
    with pytest.raises(ValidationError, match="embedder"):
        load_default_config(p)


def test_embedder_entry_unknown_key_rejected(tmp_path):
    p = tmp_path / "default.yaml"
    p.write_text(_BASE.replace("batch_size: 32}", "batch_size: 32, bogus: 1}"), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_default_config(p)


def test_bm25_hybrid_sections_validate(tmp_path):
    p = tmp_path / "default.yaml"
    p.write_text(
        _BASE + "bm25: {k1: 2.0, b: 0.5}\nhybrid: {rrf_k: 42, candidate_depth: 30}\n",
        encoding="utf-8",
    )
    cfg = load_default_config(p)
    assert cfg.bm25.k1 == 2.0 and cfg.hybrid.rrf_k == 42 and cfg.hybrid.candidate_depth == 30
    p2 = tmp_path / "default2.yaml"
    p2.write_text(_BASE + "bm25: {k1: 2.0, nope: 1}\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_default_config(p2)


def test_target_substitutions_rejects_non_idf_target_keys(tmp_path):
    from docsqa.config import load_target_substitutions

    p = tmp_path / "subs.yaml"
    p.write_text('mapping:\n  IDF_PATH: "[IDF_PATH]"\n  IDF_TARGET_XTAL_FREQ: "[X]"\n')
    with pytest.raises(ValueError, match="IDF_TARGET_"):
        load_target_substitutions(p)
    p.write_text('mapping:\n  IDF_TARGET: "[IDF_TARGET]"\n')
    with pytest.raises(ValueError, match="IDF_TARGET_"):
        load_target_substitutions(p)
    p.write_text('mapping:\n  IDF_TARGET_XTAL_FREQ: "[X]"\n')
    assert load_target_substitutions(p).mapping == {"IDF_TARGET_XTAL_FREQ": "[X]"}
