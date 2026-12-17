"""Tests for the golden set tooling (src/docsqa/golden/, Stage 4).

No real corpus: everything runs against the tiny fixture corpus under
tests/fixtures/golden/corpus and YAML written to tmp_path.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from docsqa.golden.cli import find_lines, run_check, sample_sections, show_lines, stats_lines
from docsqa.golden.resolve import build_index
from docsqa.golden.schema import GoldenQuestion

FIX = Path(__file__).parent / "fixtures" / "golden"
CORPUS = FIX / "corpus"

UART = "docs/en/api-reference/peripherals/uart.rst"
SID_PINS = f"{UART} > UART > UART Pins"
SID_INTRO = f"{UART} > UART > UART Intro"
SID_DEEP = "docs/en/api-guides/power.rst > Power Management > Deep Sleep"
SID_LIGHT = "docs/en/api-guides/power.rst > Power Management > Light Sleep"
SID_HELLO = "docs/en/get-started/hello.rst > Hello World > Getting Started"


@pytest.fixture(scope="module")
def index():
    return build_index(CORPUS, ["docs/en"], {})


def make_q(**kw) -> dict:
    base = {
        "id": "g001",
        "question": "How do I route the UART TX and RX lines to GPIO pins?",
        "lang": "en",
        "type": "factual",
        "gold_sources": [SID_PINS],
        "must_include": [["uart_set_pin", "uart_set_pins"]],
        "reference_answer": "Use uart_set_pin to route TX and RX to chosen GPIO numbers.",
    }
    base.update(kw)
    return base


def write_split(path: Path, questions: list[dict]) -> Path:
    path.write_text(
        yaml.safe_dump(questions, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return path


@pytest.fixture()
def valid_splits(tmp_path):
    dev = write_split(
        tmp_path / "dev.yaml",
        [
            make_q(id="g001"),
            make_q(
                id="g002",
                question="What is the exact C signature of esp_deep_sleep_start()?",
                type="unanswerable",
                gold_sources=[],
                must_include=[],
                absence_terms=["esp_deep_sleep_start("],
            ),
            make_q(
                id="g003",
                question="Як направити лінії TX і RX UART наchosen GPIO?",
                lang="uk",
                gold_sources=[SID_INTRO],
                must_include=[["uart_driver_install"]],
            ),
        ],
    )
    test = write_split(
        tmp_path / "test.yaml",
        [
            make_q(id="g004", gold_sources=[SID_DEEP], must_include=[["esp_deep_sleep_start"]]),
            make_q(
                id="g005",
                question="What is the difference between deep sleep and light sleep?",
                type="multi",
                gold_sources=[SID_DEEP, SID_LIGHT],
                must_include=[["esp_deep_sleep_start"], ["esp_light_sleep_start"]],
            ),
            make_q(
                id="g006",
                question="Яка точна сигнатура функції esp_light_sleep_start?",
                lang="uk",
                type="unanswerable",
                gold_sources=[],
                must_include=[],
                absence_terms=["zzz_absent_term_123"],
            ),
        ],
    )
    return dev, test


# --------------------------------------------------------------------------- schema


def test_schema_unanswerable_rules():
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(type="unanswerable", gold_sources=[SID_PINS], absence_terms=["x"]))
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(type="unanswerable", gold_sources=[], absence_terms=[]))


def test_schema_factual_exactly_one_source():
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(gold_sources=[SID_PINS, SID_INTRO]))


def test_schema_multi_needs_two_distinct_headings():
    same_heading_dup = SID_PINS + "#2"  # same heading path after stripping "#N"
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(type="multi", gold_sources=[SID_PINS, same_heading_dup]))
    ok = GoldenQuestion(**make_q(type="multi", gold_sources=[SID_PINS, SID_DEEP]))
    assert ok.type == "multi"


def test_schema_must_include_and_reference_rules():
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(must_include=[[]]))
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(must_include=[["ok", "  "]]))
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(reference_answer="  "))


def test_schema_id_and_extra_key():
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(id="x1"))
    with pytest.raises(ValidationError):
        GoldenQuestion(**make_q(extra_key=1))


# --------------------------------------------------------------------------- check


def test_check_valid_fixture_passes(index, valid_splits):
    dev, test = valid_splits
    code, out = run_check(dev, test, strict=False, index=index)
    text = "\n".join(out)
    assert code == 0, text
    assert "result: OK" in text


def test_check_strict_fails_on_quotas(index, valid_splits):
    dev, test = valid_splits
    code, out = run_check(dev, test, strict=True, index=index)
    assert code == 1
    assert any("quota" in line for line in out)


def test_check_duplicate_id(index, valid_splits, tmp_path):
    dev, test = valid_splits
    qs = yaml.safe_load(test.read_text(encoding="utf-8"))
    qs[0]["id"] = "g001"
    test2 = write_split(tmp_path / "test2.yaml", qs)
    code, out = run_check(dev, test2, strict=False, index=index)
    assert code == 1
    assert any("duplicate id 'g001'" in line for line in out)


def test_check_unknown_section_with_suggestion(index, valid_splits, tmp_path):
    dev, _test = valid_splits
    qs = yaml.safe_load(dev.read_text(encoding="utf-8"))
    qs[0]["gold_sources"] = [f"{UART} > UART > UART Intor"]  # typo
    dev2 = write_split(tmp_path / "dev2.yaml", qs)
    empty = write_split(tmp_path / "test2.yaml", [])
    code, out = run_check(dev2, empty, strict=False, index=index)
    assert code == 1
    text = "\n".join(out)
    assert "unknown section_id" in text
    assert "UART Intro" in text  # difflib suggestion


def test_check_dev_test_overlap(index, valid_splits, tmp_path):
    dev, test = valid_splits
    qs = yaml.safe_load(test.read_text(encoding="utf-8"))
    qs[0]["gold_sources"] = [SID_PINS]  # already used by dev g001
    test2 = write_split(tmp_path / "test2.yaml", qs)
    code, out = run_check(dev, test2, strict=False, index=index)
    assert code == 1
    assert any("overlap" in line for line in out)


def test_check_must_include_unsatisfiable(index, valid_splits, tmp_path):
    dev, _test = valid_splits
    qs = yaml.safe_load(dev.read_text(encoding="utf-8"))
    qs[0]["must_include"] = [["zzz_not_in_gold"]]
    dev2 = write_split(tmp_path / "dev2.yaml", qs)
    empty = write_split(tmp_path / "test2.yaml", [])
    code_strict, out_strict = run_check(dev2, empty, strict=True, index=index)
    assert code_strict == 1
    assert any("must_include group" in line for line in out_strict)
    code_norm, out_norm = run_check(dev2, empty, strict=False, index=index)
    assert code_norm == 0
    assert any("must_include group" in line for line in out_norm)


def test_check_absence_term_present(index, valid_splits, tmp_path):
    dev, _test = valid_splits
    qs = yaml.safe_load(dev.read_text(encoding="utf-8"))
    qs[1]["absence_terms"] = ["uart_set_pin"]  # present in the fixture corpus
    dev2 = write_split(tmp_path / "dev2.yaml", qs)
    empty = write_split(tmp_path / "test2.yaml", [])
    code, out = run_check(dev2, empty, strict=True, index=index)
    assert code == 1
    assert any("absence" in line for line in out)


def test_check_wrong_language(index, valid_splits, tmp_path):
    dev, _test = valid_splits
    qs = yaml.safe_load(dev.read_text(encoding="utf-8"))
    qs[0]["lang"] = "uk"  # question has no Cyrillic
    dev2 = write_split(tmp_path / "dev2.yaml", qs)
    empty = write_split(tmp_path / "test2.yaml", [])
    code, out = run_check(dev2, empty, strict=False, index=index)
    assert code == 1
    assert any("no Cyrillic" in line for line in out)


def test_check_bad_multi_source_count_is_load_error(tmp_path):
    dev = write_split(
        tmp_path / "dev.yaml", [make_q(id="g001", type="multi", gold_sources=[SID_PINS])]
    )
    test = write_split(tmp_path / "test.yaml", [])
    code, out = run_check(dev, test, strict=False, index=None)
    assert code == 1
    assert any("multi questions need at least 2" in line for line in out)


def test_check_heading_copy_warning(index, valid_splits, tmp_path):
    dev, _test = valid_splits
    qs = yaml.safe_load(dev.read_text(encoding="utf-8"))
    qs[0]["question"] = "UART Pins and how to use them with uart_set_pin today"
    dev2 = write_split(tmp_path / "dev2.yaml", qs)
    empty = write_split(tmp_path / "test2.yaml", [])
    code, out = run_check(dev2, empty, strict=False, index=index)
    assert code == 0
    assert any("heading" in line for line in out)


# --------------------------------------------------------------------------- sample


def test_sample_deterministic_and_stratified(index, tmp_path):
    empty_dev = write_split(tmp_path / "dev.yaml", [])
    empty_test = write_split(tmp_path / "test.yaml", [])
    a = sample_sections(index, 4, 0, min_tokens=5, dev_path=empty_dev, test_path=empty_test)
    b = sample_sections(index, 4, 0, min_tokens=5, dev_path=empty_dev, test_path=empty_test)
    assert [e.section_id for e in a] == [e.section_id for e in b]
    periph = sample_sections(
        index, 10, 0, folder="peripherals", min_tokens=5, dev_path=empty_dev, test_path=empty_test
    )
    assert periph and all("peripherals" in e.file for e in periph)


def test_sample_exclude_used(index, tmp_path):
    dev = write_split(tmp_path / "dev.yaml", [make_q(id="g001", gold_sources=[SID_PINS])])
    empty_test = write_split(tmp_path / "test.yaml", [])
    picked = sample_sections(
        index,
        10,
        0,
        min_tokens=5,
        exclude_used=True,
        split="test",
        dev_path=dev,
        test_path=empty_test,
    )
    files = {e.file for e in picked}
    assert UART not in files  # whole file used by the other split is excluded
    assert all(e.section_id != SID_PINS for e in picked)


# --------------------------------------------------------------------------- find / show


def test_find_reports_hits_and_zero_cleanly(index):
    lines = find_lines(index, ["deep sleep"])
    assert any("Deep Sleep" in line for line in lines)
    zero = find_lines(index, ["ThisTermDoesNotExist123"])
    assert zero == [
        f"0 occurrences of ['ThisTermDoesNotExist123'] in {len(index.entries)} sections "
        f"({len(index.file_texts)} files)"
    ]


def test_show_section_and_unknown(index):
    code, lines = show_lines(index, SID_PINS)
    assert code == 0
    text = "\n".join(lines)
    assert "chars: [" in text and "uart_set_pin" in text
    code, lines = show_lines(index, f"{UART} > UART > Nope")
    assert code == 1
    assert "Did you mean" in lines[0]


# --------------------------------------------------------------------------- stats


def test_stats_empty_and_small(tmp_path):
    dev = write_split(tmp_path / "dev.yaml", [])
    test = write_split(tmp_path / "test.yaml", [])
    code, out = stats_lines(dev, test)
    assert code == 0
    assert "distinct gold sections: 0" in "\n".join(out)

    dev2 = write_split(
        tmp_path / "dev2.yaml", [make_q(id="g001"), make_q(id="g002", gold_sources=[SID_INTRO])]
    )
    code, out = stats_lines(dev2, test)
    text = "\n".join(out)
    assert code == 0
    assert "factual" in text and "distinct gold sections: 2" in text
