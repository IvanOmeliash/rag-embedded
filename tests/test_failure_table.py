"""Smoke test for scripts/failure_table.py on a fixture run directory.

Builds the same BM25 fixture workspace as tests/test_eval.py (fixture corpus,
BM25 index, golden dev.yaml), runs the real eval runner (bm25, no Ollama), then
runs failure_table.main on the produced run dir and checks the table output.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
from pathlib import Path

import yaml

from docsqa.eval.runner import run_eval
from docsqa.index.bm25 import BM25Index

FIX = Path(__file__).parent / "fixtures" / "golden"
CORPUS = FIX / "corpus"
UART = "docs/en/api-reference/peripherals/uart.rst"
SID_PINS = f"{UART} > UART > UART Pins"
SID_DEEP = "docs/en/api-guides/power.rst > Power Management > Deep Sleep"
SID_LIGHT = "docs/en/api-guides/power.rst > Power Management > Light Sleep"

SCRIPT = Path(__file__).parent.parent / "scripts" / "failure_table.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("failure_table", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_workspace(tmp_path: Path) -> Path:
    corpus_root = tmp_path / "corpus" / "esp-idf"
    shutil.copytree(CORPUS, corpus_root)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "corpus.yaml").write_text(
        "repo_url: x\ntag: t\ncommit: c\nsparse_paths: ['docs/en']\n"
        "license_name: l\nlicense_file: f\n",
        encoding="utf-8",
    )
    from docsqa.corpus.ingest import parse_corpus

    docs = parse_corpus(corpus_root, ["docs/en"], {})
    chunks = []
    for doc in docs:
        for sec in doc.sections:
            if not sec.blocks:
                continue
            body = "\n\n".join(b.text for b in sec.blocks)
            chunks.append(
                {
                    "chunk_id": "c_"
                    + sec.section_id.split(" > ")[-1].replace(" ", "_")[:8]
                    + str(len(chunks)),
                    "strategy": "heading",
                    "file": sec.file,
                    "section_ids": [sec.section_id],
                    "heading_path": list(sec.heading_path),
                    "kind": "text",
                    "index_in_section": 0,
                    "body": body,
                    "text": (sec.title + "\n\n" if sec.title else "") + body,
                    "tokens": 10,
                    "char_start": sec.char_start,
                    "char_end": sec.char_end,
                    "locations": [
                        {
                            "file": sec.file,
                            "section_ids": [sec.section_id],
                            "heading_path": list(sec.heading_path),
                            "char_start": sec.char_start,
                            "char_end": sec.char_end,
                        }
                    ],
                }
            )
    chunks_root = tmp_path / "chunks" / "heading"
    chunks_root.mkdir(parents=True)
    (chunks_root / "chunks.jsonl").write_text(
        "".join(json.dumps(c, sort_keys=True) + "\n" for c in chunks), encoding="utf-8"
    )
    (chunks_root / "meta.json").write_text(
        json.dumps({"parser_version": "2d.1", "corpus": {"tag": "t", "commit": "c"}}),
        encoding="utf-8",
    )
    bm25 = BM25Index.build([c["chunk_id"] for c in chunks], [c["text"] for c in chunks])
    bm25.save(tmp_path / "index" / "bm25" / "heading" / "index.json")
    gdir = tmp_path / "golden"
    gdir.mkdir()
    dev = [
        {
            "id": "g001",
            "question": "How do I route UART TX and RX lines to GPIO pins?",
            "lang": "en",
            "type": "factual",
            "gold_sources": [SID_PINS],
            "must_include": [["uart_set_pin"]],
            "reference_answer": "Use uart_set_pin.",
        },
        {
            "id": "g002",
            "question": "Deep sleep versus light sleep: wake sources and RAM?",
            "lang": "en",
            "type": "multi",
            "gold_sources": [SID_DEEP, SID_LIGHT],
            "must_include": [["esp_deep_sleep_start"], ["esp_light_sleep_start"]],
            "reference_answer": "Deep sleep keeps RTC memory; light sleep keeps RAM.",
        },
        {
            "id": "g003",
            "question": "What is the exact C signature of esp_uart_read_bytes()?",
            "lang": "en",
            "type": "unanswerable",
            "gold_sources": [],
            "must_include": [],
            "reference_answer": "Not in corpus (build-generated).",
            "absence_terms": ["esp_uart_read_bytes("],
        },
    ]
    (gdir / "dev.yaml").write_text(
        yaml.safe_dump(dev, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (gdir / "test.yaml").write_text("[]\n", encoding="utf-8")
    (tmp_path / "configs.yaml").write_text(
        yaml.safe_dump(
            {
                "configs": {
                    "bm25a": {
                        "id": "bm25a",
                        "embedder": None,
                        "chunking": "heading",
                        "retriever": "bm25",
                        "notes": "a",
                    }
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "final.yaml").write_text("[]\n", encoding="utf-8")
    return tmp_path


def test_failure_table_smoke(tmp_path, capsys):
    _make_workspace(tmp_path)
    args = argparse.Namespace(
        config="bm25a",
        split="dev",
        golden_dir=str(tmp_path / "golden"),
        modes="any,dominant",
        final=False,
        out=str(tmp_path / "runs"),
        configs=str(tmp_path / "configs.yaml"),
        final_configs=str(tmp_path / "final.yaml"),
        default_config="config/default.yaml",
        corpus_config=str(tmp_path / "config" / "corpus.yaml"),
        chunks_root=str(tmp_path / "chunks"),
        index_root=str(tmp_path / "index"),
        cache=str(tmp_path / "cache.sqlite"),
    )
    assert run_eval(args) == 0, capsys.readouterr()
    run_dir = next((tmp_path / "runs").iterdir())

    ft = _load_script()
    rc = ft.main(
        [
            str(run_dir),
            "--mode",
            "any",
            "--golden",
            str(tmp_path / "golden" / "dev.yaml"),
            "--chunks-root",
            str(tmp_path / "chunks"),
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "failure table" in out
    assert "g001" in out and "g002" in out  # retrieval-scored rows
    assert "uart.rst" in out  # shortened section ids use file name
    assert "unanswerable" in out and "g003" in out and "top1=" in out
    # question text truncated to 70 chars appears
    assert "How do I route UART TX and RX lines to GPIO pins?" in out
