"""Stage 5 tests: sections/metrics (decisions 26-28), bootstrap (29), runner + report.

No real corpus, no Ollama: fixture corpus under tests/fixtures/golden/corpus, tmp
on-disk chunks/indexes, FakeEmbedder / StubRetriever injection. The autouse network
guard proves the bm25 path makes zero network calls.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from docsqa.eval import metrics as M
from docsqa.eval.configs import EvalConfig, load_configs
from docsqa.eval.report import run_report
from docsqa.eval.runner import evaluate, run_eval
from docsqa.eval.sections import build_section_index, chunk_sections
from docsqa.eval.stats import bootstrap_ci, paired_bootstrap
from docsqa.golden.schema import GoldenQuestion
from docsqa.index.bm25 import BM25Index

FIX = Path(__file__).parent / "fixtures" / "golden"
CORPUS = FIX / "corpus"
UART = "docs/en/api-reference/peripherals/uart.rst"
SID_PINS = f"{UART} > UART > UART Pins"
SID_INTRO = f"{UART} > UART > UART Intro"
SID_DEEP = "docs/en/api-guides/power.rst > Power Management > Deep Sleep"
SID_LIGHT = "docs/en/api-guides/power.rst > Power Management > Light Sleep"
SID_HELLO = "docs/en/get-started/hello.rst > Hello World > Getting Started"


@pytest.fixture(scope="module")
def sec_index():
    return build_section_index(CORPUS, ["docs/en"], {})


def _q(**kw) -> GoldenQuestion:
    base = {
        "id": "g001",
        "question": "How do I route UART TX/RX to GPIO?",
        "lang": "en",
        "type": "factual",
        "gold_sources": [SID_PINS],
        "must_include": [["uart_set_pin"]],
        "reference_answer": "Use uart_set_pin.",
    }
    base.update(kw)
    return GoldenQuestion(**base)


# --------------------------------------------------------------------------- Part A: metrics


def test_collapse_two_chunks_same_section():
    # ranking c1..c6; S: c1={A} c2={A} c3={B} c4={C} c5={D} c6={E}; gold={A}
    chunk_s = {f"c{i}": {s} for i, s in enumerate(["A", "A", "B", "C", "D", "E"], start=1)}
    entries, n_empty = M.collapse([f"c{i}" for i in range(1, 7)], chunk_s)
    # c2 shares section A with the c1 entry -> no new entry; 5 entries total
    assert [e.chunk_id for e in entries] == ["c1", "c3", "c4", "c5", "c6"]
    assert [e.rank for e in entries] == [1, 2, 3, 4, 5]
    assert n_empty == 0
    m = M.question_metrics(entries, {"A"})
    # recall@1 = 1/1 (A covered by entry 1); recall@k=1 for all k; mrr@10 = 1/1
    # precision@5 = 1 hit among 5 entries / min(5,5) = 1/5 = 0.2
    assert m["recall@1"] == 1.0 and m["recall@20"] == 1.0
    assert m["mrr@10"] == 1.0
    assert m["precision@5"] == pytest.approx(1 / 5)


def test_chunk_sections_any_vs_dominant(sec_index):
    # a "fixed"-style chunk spanning two sections of uart.rst
    f = UART
    a = sec_index.by_id[SID_INTRO]
    b = sec_index.by_id[SID_PINS]
    assert a[0] == f and b[0] == f
    # chunk covering the last 30 chars of INTRO and the first 60 of PINS
    loc = {
        "file": f,
        "char_start": b[1] - 60,
        "char_end": b[1] + 30,
        "section_ids": [],
        "heading_path": [],
    }
    chunk = {"chunk_id": "cx", "locations": [loc]}
    any_mode = chunk_sections(chunk, sec_index, "any")
    dom_mode = chunk_sections(chunk, sec_index, "dominant")
    assert any_mode == {SID_INTRO, SID_PINS}
    # overlap INTRO: 30 chars (b[1]-60 .. b[1] is inside INTRO? INTRO ends where PINS starts)
    # INTRO range ends at PINS start, so overlap with INTRO = 60-30? compute: loc spans
    # [b1-60, b1+30); INTRO = [a1, b1) -> overlap 60; PINS = [b1, b2) -> overlap 30
    assert dom_mode == {SID_INTRO}  # 60 > 30
    # tie: chunk covering equal chars of both -> sorted section_id wins
    tie = {
        "chunk_id": "cy",
        "locations": [
            {
                "file": f,
                "char_start": b[1] - 40,
                "char_end": b[1] + 40,
                "section_ids": [],
                "heading_path": [],
            }
        ],
    }
    assert chunk_sections(tie, sec_index, "dominant") == {min(SID_INTRO, SID_PINS)}
    # unknown mode
    with pytest.raises(ValueError):
        chunk_sections(chunk, sec_index, "nope")


def test_metrics_miss_and_empty_ranking():
    chunk_s = {"c1": {"A"}, "c2": {"B"}}
    entries, _ = M.collapse(["c1", "c2"], chunk_s)
    m = M.question_metrics(entries, {"Z"})  # gold section not covered at all
    assert all(m[f"recall@{k}"] == 0.0 for k in M.RECALL_KS)
    assert m["mrr@10"] == 0.0 and m["precision@5"] == 0.0
    empty, n_empty = M.collapse([], {})
    assert empty == [] and n_empty == 0
    m0 = M.question_metrics([], {"A"})
    assert m0["recall@5"] == 0.0 and m0["precision@5"] == 0.0  # min(5,0) guard -> 0


def test_metrics_empty_s_chunk_counted_not_dropped():
    chunk_s = {"c1": {"A"}, "c2": set()}  # c2 touches no known section
    entries, n_empty = M.collapse(["c1", "c2"], chunk_s)
    assert n_empty == 1
    assert [e.chunk_id for e in entries] == ["c1"]  # c2 yields no entry


def test_metrics_multi_partial_then_full_coverage():
    # gold={A,B}; ranking: c1{A} c2{C} c3{B} -> entries 1:{A} 2:{C} 3:{B}
    chunk_s = {"c1": {"A"}, "c2": {"C"}, "c3": {"B"}}
    entries, _ = M.collapse(["c1", "c2", "c3"], chunk_s)
    m = M.question_metrics(entries, {"A", "B"}, multi=True)
    # recall@1 = 1/2; recall@3 = 2/2 = 1; allrecall@1 = 0; allrecall@3 = 1
    assert m["recall@1"] == pytest.approx(0.5)
    assert m["recall@3"] == 1.0 and m["recall@20"] == 1.0
    assert m["allrecall@1"] == 0.0 and m["allrecall@3"] == 1.0 and m["allrecall@20"] == 1.0
    # mrr@10 = 1/1 (entry 1 hits); precision@5 = 2 hits / min(5, 3 entries) = 2/3
    assert m["mrr@10"] == 1.0
    assert m["precision@5"] == pytest.approx(2 / 3)


def test_metrics_mrr_rank3_and_rank11():
    # first hit at rank 3: c1{X} c2{Y} c3{A}
    chunk_s = {"c1": {"X"}, "c2": {"Y"}, "c3": {"A"}}
    entries, _ = M.collapse(["c1", "c2", "c3"], chunk_s)
    assert M.question_metrics(entries, {"A"})["mrr@10"] == pytest.approx(1 / 3)
    # first hit at rank 11: 11 single-section chunks, gold last -> mrr@10 = 0, recall@20 = 1
    ids = [f"c{i}" for i in range(1, 12)]
    chunk_s = {f"c{i}": {f"S{i}"} for i in range(1, 12)}
    entries, _ = M.collapse(ids, chunk_s)
    m = M.question_metrics(entries, {"S11"})
    assert m["mrr@10"] == 0.0
    assert m["recall@10"] == 0.0 and m["recall@20"] == 1.0


def test_metrics_multi_three_gold_partial():
    # gold={A,B,C}; entries: {A} {D} {B} -> recall@1=1/3, recall@3=2/3, allrecall@20=0
    chunk_s = {"c1": {"A"}, "c2": {"D"}, "c3": {"B"}}
    entries, _ = M.collapse(["c1", "c2", "c3"], chunk_s)
    m = M.question_metrics(entries, {"A", "B", "C"}, multi=True)
    assert m["recall@1"] == pytest.approx(1 / 3)
    assert m["recall@3"] == pytest.approx(2 / 3)
    assert m["recall@20"] == pytest.approx(2 / 3)
    assert m["allrecall@20"] == 0.0
    assert m["precision@5"] == pytest.approx(2 / 3)  # 2 hits / min(5,3)


# --------------------------------------------------------------------------- Part B: bootstrap


def test_bootstrap_ci_constant_and_identical():
    vals = [0.7] * 10
    ci = bootstrap_ci(vals, B=2000, seed=0)
    assert ci["mean"] == pytest.approx(0.7)
    assert ci["ci_low"] == pytest.approx(0.7) and ci["ci_high"] == pytest.approx(0.7)
    a = {f"q{i}": 0.5 for i in range(8)}
    pb = paired_bootstrap(a, dict(a), B=2000, seed=0)
    assert pb["mean_diff"] == 0.0 and pb["ci_low"] <= 0.0 <= pb["ci_high"]


def test_paired_bootstrap_constant_difference_collapsed_ci():
    a = {f"q{i}": 1.0 for i in range(5)}
    b = {f"q{i}": 0.25 for i in range(5)}
    pb = paired_bootstrap(a, b, B=2000, seed=1)
    assert pb["mean_diff"] == 0.75
    assert pb["ci_low"] == 0.75 and pb["ci_high"] == 0.75  # every resample identical
    assert pb["share_positive"] == 1.0


def test_paired_bootstrap_deterministic_and_handchecked():
    a = {"x": 1.0, "y": 0.0}
    b = {"x": 0.0, "y": 0.0}
    # diffs = [1.0, 0.0] (ids sorted: x, y). Resampling n=2 with replacement:
    # mean = 0 w.p. 1/4, 0.5 w.p. 1/2, 1 w.p. 1/4 -> exact 95% percentile CI = [0, 1].
    pb1 = paired_bootstrap(a, b, B=10000, seed=42)
    pb2 = paired_bootstrap(a, b, B=10000, seed=42)
    assert pb1 == pb2  # deterministic
    assert pb1["mean_diff"] == 0.5
    assert pb1["ci_low"] <= 0.001 and pb1["ci_high"] >= 0.999  # matches exact enumeration
    assert pb1["share_positive"] == pytest.approx(0.75, abs=0.02)


def test_paired_bootstrap_mismatched_ids():
    with pytest.raises(ValueError, match="mismatched question ids"):
        paired_bootstrap({"a": 1.0}, {"b": 1.0}, B=10, seed=0)
    with pytest.raises(ValueError, match="unequal lengths"):
        paired_bootstrap({"a": 1.0, "b": 2.0}, {"a": 1.0}, B=10, seed=0)


def test_bootstrap_timing_B10000_n100():
    vals = [i / 100 for i in range(100)]
    t0 = time.perf_counter()
    ci = bootstrap_ci(vals, B=10000, seed=0)
    dt = time.perf_counter() - t0
    print(f"\nbootstrap_ci B=10000 n=100: {dt:.2f}s")
    assert dt < 3.0
    assert 0.4 < ci["ci_low"] < ci["mean"] < ci["ci_high"] < 0.6


# --------------------------------------------------------------------------- Part C: runner


def _make_eval_workspace(tmp_path):
    """Fixture corpus copied to tmp layout + chunks/index/golden/configs."""
    corpus_root = tmp_path / "corpus" / "esp-idf"
    shutil.copytree(CORPUS, corpus_root)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "corpus.yaml").write_text(
        "repo_url: x\ntag: t\ncommit: c\nsparse_paths: ['docs/en']\n"
        "license_name: l\nlicense_file: f\n",
        encoding="utf-8",
    )
    # chunks: one per section of the fixture corpus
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
    # golden dir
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
    # configs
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
                    },
                    "bm25b": {
                        "id": "bm25b",
                        "embedder": None,
                        "chunking": "heading",
                        "retriever": "bm25",
                        "notes": "b",
                    },
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "final.yaml").write_text("[]\n", encoding="utf-8")
    return tmp_path, chunks


def _eval_args(tmp_path, **kw):
    defaults = dict(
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
    defaults.update(kw)
    return argparse.Namespace(**defaults)


def test_run_eval_bm25_end_to_end_and_determinism(tmp_path, capsys):
    _make_eval_workspace(tmp_path)
    rc = run_eval(_eval_args(tmp_path))
    assert rc == 0, capsys.readouterr()
    runs = sorted((tmp_path / "runs").iterdir())
    assert len(runs) == 1
    run_dir = runs[0]
    for name in ("meta.json", "per_question.jsonl", "metrics.json"):
        assert (run_dir / name).is_file()
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["config_id"] == "bm25a" and meta["split"] == "dev"
    assert meta["golden"]["n_questions"] == 3 and meta["retrieval_depth"] == 20
    assert meta["ollama"]["used"] is False  # bm25 never touches Ollama
    lines = (run_dir / "per_question.jsonl").read_text(encoding="utf-8").splitlines()
    pq = [json.loads(line) for line in lines]
    assert [r["id"] for r in pq] == ["g001", "g002", "g003"]
    assert set(pq[0]["modes"]) == {"any", "dominant"}
    assert "unanswerable" in pq[2] and "modes" not in pq[2]
    assert "top1_score" in pq[2]["unanswerable"]
    mets = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert mets["n_answerable"] == 2 and mets["unanswerable"]["n"] == 1
    assert set(mets["modes"]) == {"any", "dominant"}
    assert "recall@5" in mets["modes"]["any"]["metrics"]
    assert "allrecall@5" in mets["modes"]["any"]["metrics"]  # multi present
    # determinism: second run into another out root -> identical per_question/metrics
    rc2 = run_eval(_eval_args(tmp_path, out=str(tmp_path / "runs2")))
    assert rc2 == 0
    run_dir2 = next((tmp_path / "runs2").iterdir())
    assert (run_dir / "per_question.jsonl").read_bytes() == (
        run_dir2 / "per_question.jsonl"
    ).read_bytes()
    assert (run_dir / "metrics.json").read_bytes() == (run_dir2 / "metrics.json").read_bytes()


def test_run_eval_handcheckable_with_stub_retriever(sec_index):
    chunks_by_id = {
        "cA": {
            "chunk_id": "cA",
            "locations": [
                {
                    "file": UART,
                    "char_start": sec_index.by_id[SID_PINS][1],
                    "char_end": sec_index.by_id[SID_PINS][2],
                }
            ],
        },
        "cB": {
            "chunk_id": "cB",
            "locations": [
                {
                    "file": UART,
                    "char_start": sec_index.by_id[SID_INTRO][1],
                    "char_end": sec_index.by_id[SID_INTRO][2],
                }
            ],
        },
    }

    class Stub:
        def retrieve(self, query, depth=20):
            from docsqa.retrieval.base import Hit

            return [Hit("cB", 2.0, 1, "stub"), Hit("cA", 1.0, 2, "stub")]

    qs = [_q(id="g001", gold_sources=[SID_PINS])]
    records, mets, n_empty = evaluate(qs, Stub(), chunks_by_id, sec_index, 20, ["any"], 0, 100)
    # ranking cB(intro), cA(pins); gold=PINS: entry1={INTRO} miss, entry2={PINS} hit rank 2
    m = records[0]["modes"]["any"]["metrics"]
    assert m["recall@1"] == 0.0 and m["recall@3"] == 1.0
    assert m["mrr@10"] == 0.5  # 1/rank 2
    assert m["precision@5"] == 0.5  # 1 hit / min(5, 2 entries)
    assert n_empty == 0
    assert mets["modes"]["any"]["metrics"]["recall@3"]["mean"] == 1.0


def test_eval_guard_test_split(tmp_path, capsys):
    _make_eval_workspace(tmp_path)
    # 1) test without --final -> refused
    rc = run_eval(_eval_args(tmp_path, split="test"))
    assert rc == 1
    assert "--final" in capsys.readouterr().err
    # 2) test with --final but config not listed -> refused
    rc = run_eval(_eval_args(tmp_path, split="test", final=True))
    assert rc == 1
    assert "not listed" in capsys.readouterr().err
    # 3) listed + --final -> allowed and logged
    (tmp_path / "final.yaml").write_text(yaml.safe_dump(["bm25a"]), encoding="utf-8")
    rc = run_eval(_eval_args(tmp_path, split="test", final=True))
    # test.yaml is empty -> the empty-golden error fires AFTER the guard passed
    assert rc == 1
    err = capsys.readouterr().err
    assert "empty" in err and "not listed" not in err
    # put questions into test.yaml (fresh ids: ids must be unique across splits), rerun
    dev = yaml.safe_load((tmp_path / "golden" / "dev.yaml").read_text(encoding="utf-8"))
    for i, q in enumerate(dev, start=101):
        q["id"] = f"g{i}"
    (tmp_path / "golden" / "test.yaml").write_text(
        yaml.safe_dump(dev, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    rc = run_eval(_eval_args(tmp_path, split="test", final=True))
    assert rc == 0, capsys.readouterr().err
    log = (tmp_path / "runs" / "test_runs.log").read_text(encoding="utf-8")
    assert "config=bm25a" in log and "run_dir=" in log


def test_eval_clean_errors(tmp_path, capsys):
    _make_eval_workspace(tmp_path)
    # unknown config id
    rc = run_eval(_eval_args(tmp_path, config="nope"))
    assert rc == 1 and "unknown config id" in capsys.readouterr().err
    # empty golden split
    (tmp_path / "golden" / "dev.yaml").write_text("[]\n", encoding="utf-8")
    rc = run_eval(_eval_args(tmp_path))
    assert rc == 1 and "empty" in capsys.readouterr().err
    # missing index (chunks exist, bm25 index does not)
    _make_eval_workspace(tmp_path / "ws2")
    rc = run_eval(_eval_args(tmp_path / "ws2", index_root=str(tmp_path / "ws2" / "no-index")))
    assert rc == 1
    err = capsys.readouterr().err
    assert "docsqa index" in err and "Traceback" not in err


@pytest.mark.localhttp  # real connection attempt to unused port 59999 (refused, not Ollama)
def test_eval_vector_config_ollama_unreachable_uses_unused_port(tmp_path, capsys):
    """No-Ollama check: default config copy points ollama_host at unused port 59999."""
    _make_eval_workspace(tmp_path)
    cfg = (Path("config/default.yaml")).read_text(encoding="utf-8")
    cfg = cfg.replace("http://localhost:11434", "http://localhost:59999")
    bad_cfg = tmp_path / "default_noollama.yaml"
    bad_cfg.write_text(cfg, encoding="utf-8")
    (tmp_path / "configs.yaml").write_text(
        yaml.safe_dump(
            {
                "configs": {
                    "vec": {
                        "id": "vec",
                        "embedder": "bge-m3",
                        "chunking": "heading",
                        "retriever": "vector",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    rc = run_eval(_eval_args(tmp_path, config="vec", default_config=str(bad_cfg)))
    assert rc == 1
    err = capsys.readouterr().err
    assert "ollama serve" in err and "59999" in err and "Traceback" not in err


def test_configs_yaml_validates_and_rejects_extra():
    cf = load_configs("eval/configs.yaml")
    assert "base" in cf.configs
    assert isinstance(cf.configs["base"], EvalConfig)
    with pytest.raises(ValidationError):
        EvalConfig(id="x", embedder="bge-m3", chunking="heading", retriever="vector", bogus=1)
    with pytest.raises(ValidationError):
        # embedder required for non-bm25 retrievers
        EvalConfig(id="x", embedder=None, chunking="heading", retriever="vector")


# --------------------------------------------------------------------------- Part D: report


def test_report_single_and_compare(tmp_path, capsys):
    _make_eval_workspace(tmp_path)
    assert run_eval(_eval_args(tmp_path, out=str(tmp_path / "r1"))) == 0
    assert run_eval(_eval_args(tmp_path, config="bm25b", out=str(tmp_path / "r2"))) == 0
    r1 = next((tmp_path / "r1").iterdir())
    r2 = next((tmp_path / "r2").iterdir())
    # single run
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1)], baseline=None, metric="recall@5", mode="any", markdown=False
        )
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "metrics (mode=any)" in out and "unanswerable (n=1)" in out
    # compare two runs with baseline -> paired bootstrap verdict
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1), str(r2)],
            baseline=str(r1),
            metric="recall@5",
            mode="any",
            markdown=False,
        )
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "paired bootstrap" in out and "not significant" in out  # identical bm25 runs
    assert "configurations compared against baseline: 1" in out
    # markdown
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1)], baseline=None, metric="recall@5", mode="any", markdown=True
        )
    )
    assert rc == 0
    assert "metric | mean |" in capsys.readouterr().out
    # mismatched metric -> clean error
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1)], baseline=None, metric="recall@99", mode="any", markdown=False
        )
    )
    assert rc == 1
    assert "not found" in capsys.readouterr().err
    # missing dir -> clean error
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(tmp_path / "nope")],
            baseline=None,
            metric="recall@5",
            mode="any",
            markdown=False,
        )
    )
    assert rc == 1
    assert "not a run directory" in capsys.readouterr().err


def _write_run(run_dir: Path, per_q: list[dict], config_id: str = "cfg") -> Path:
    """Minimal run directory: factual rows have no allrecall keys, multi rows do."""
    run_dir.mkdir(parents=True)
    (run_dir / "meta.json").write_text(
        json.dumps({"config_id": config_id, "split": "dev", "git": "x", "retrieval_depth": 20}),
        encoding="utf-8",
    )
    metrics = {
        "n_questions": len(per_q),
        "seed": 0,
        "B": 100,
        "modes": {
            "any": {
                "n": len(per_q),
                "n_multi": sum(1 for r in per_q if r["type"] == "multi"),
                "metrics": {
                    "recall@5": {"mean": 1.0, "ci_low": 1.0, "ci_high": 1.0, "n": len(per_q)},
                    "allrecall@5": {
                        "mean": 0.5,
                        "ci_low": 0.0,
                        "ci_high": 1.0,
                        "n": sum(1 for r in per_q if r["type"] == "multi"),
                    },
                },
                "slices": {},
            }
        },
        "unanswerable": {"n": 0, "top1_score": None, "top3_mean_score": None},
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    (run_dir / "per_question.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in per_q), encoding="utf-8"
    )
    return run_dir


def _pq(qid: str, qtype: str, allrecall: float | None) -> dict:
    m = {"recall@5": 1.0}
    if allrecall is not None:
        m["allrecall@5"] = allrecall
    return {
        "id": qid,
        "type": qtype,
        "lang": "en",
        "gold_sources": ["s"],
        "modes": {"any": {"metrics": m}},
    }


def test_report_allrecall_mixed_factual_multi(tmp_path, capsys):
    """Part A: allrecall@k aggregates over multi questions only, prints n, and the
    paired bootstrap pairs by question id over those questions only."""
    r1 = _write_run(
        tmp_path / "r1",
        [_pq("g001", "factual", None), _pq("g002", "multi", 1.0), _pq("g003", "multi", 0.0)],
        "base",
    )
    r2 = _write_run(
        tmp_path / "r2",
        [_pq("g001", "factual", None), _pq("g002", "multi", 0.0), _pq("g003", "multi", 0.0)],
        "other",
    )
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1)], baseline=None, metric="allrecall@5", mode="any", markdown=False
        )
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "allrecall@5" in out and "n=2" in out  # only the 2 multi questions
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1), str(r2)],
            baseline=str(r1),
            metric="allrecall@5",
            mode="any",
            markdown=False,
        )
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "n=2 questions with this metric" in out  # paired over multi only
    assert "mean_diff=+0.5000" in out and "n=2" in out


def test_report_allrecall_no_multi_clean_error(tmp_path, capsys):
    """Part A: metric that exists for no question -> clean error, no KeyError."""
    r1 = _write_run(tmp_path / "r1", [_pq("g001", "factual", None)], "base")
    r2 = _write_run(tmp_path / "r2", [_pq("g001", "factual", None)], "other")
    rc = run_report(
        argparse.Namespace(
            run_dirs=[str(r1), str(r2)],
            baseline=str(r1),
            metric="allrecall@5",
            mode="any",
            markdown=False,
        )
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "exists for no question" in err and "Traceback" not in err
