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
