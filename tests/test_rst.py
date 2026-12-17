"""Parser tests (no corpus, no network) over tests/fixtures/rst/."""

from pathlib import Path

from docsqa.corpus.inline import discover_chip_roles
from docsqa.corpus.rst import load_text, parse_file

FIX = Path(__file__).resolve().parent / "fixtures" / "rst"
MAPPING = {"IDF_TARGET_SOC_UART_HP_NUM": "[UART_NUM]"}
CHIP_ROLES = {"esp32", "esp32s3"}


def parse(name: str, mapping=None, chip_roles=CHIP_ROLES):
    return parse_file(
        FIX / name,
        file_rel=name,
        corpus_root=FIX,
        mapping=MAPPING if mapping is None else mapping,
        chip_roles=chip_roles,
    )


def test_headings_levels_and_paths():
    doc = parse("headings.rst")
    titles = [(s.level, s.title, s.heading_path) for s in doc.sections]
    assert titles[0] == (0, "", ())  # preamble
    assert ("Document Title",) in [t[2] for t in titles]
    sec1 = next(s for s in doc.sections if s.title == "Section One")
    assert (
        sec1.level == 2
    )  # "=" overline? no: "=====" underline is first style -> level 1? checked below
    sub = next(s for s in doc.sections if s.title == "Subsection A")
    assert sub.heading_path == ("Document Title", "Section One", "Subsection A")
    # duplicate heading paths get #2
    ones = [s for s in doc.sections if s.title == "Section One"]
    assert len(ones) == 2
    assert ones[0].section_id != ones[1].section_id
    assert ones[1].section_id.endswith("#2")


def test_overline_heading():
    text = "=======\nTitle\n=======\n\nBody.\n"
    from docsqa.corpus.rst import parse_text

    doc = parse_text(text, file_rel="t.rst", file_dir=FIX, mapping={})
    sec = next(s for s in doc.sections if s.title == "Title")
    assert sec.char_start == 0  # includes the overline


def test_crlf_identical_ranges(tmp_path):
    lf = (FIX / "blocks.rst").read_text(encoding="utf-8")
    lf_path = tmp_path / "lf.rst"
    crlf_path = tmp_path / "crlf.rst"
    lf_path.write_text(lf, encoding="utf-8")
    crlf_path.write_bytes(lf.replace("\n", "\r\n").encode("utf-8"))
    d_lf = parse_file(lf_path, file_rel="same.rst", corpus_root=tmp_path, mapping={})
    d_crlf = parse_file(crlf_path, file_rel="same.rst", corpus_root=tmp_path, mapping={})
    assert d_lf.text_length == d_crlf.text_length == len(lf)
    r_lf = [
        (
            s.section_id,
            s.char_start,
            s.char_end,
            [(b.kind, b.char_start, b.char_end) for b in s.blocks],
        )
        for s in d_lf.sections
    ]
    r_crlf = [
        (
            s.section_id,
            s.char_start,
            s.char_end,
            [(b.kind, b.char_start, b.char_end) for b in s.blocks],
        )
        for s in d_crlf.sections
    ]
    assert r_lf == r_crlf


def test_blocks_kinds():
    doc = parse("blocks.rst")
    sec = next(s for s in doc.sections if s.title == "Blocks")
    kinds = [b.kind for b in sec.blocks]
    assert "paragraph" in kinds
    assert "list" in kinds
    assert kinds.count("code") == 2  # code-block + literal ::
    assert "table" in kinds  # grid + list-table
    code = next(b for b in sec.blocks if b.kind == "code" and b.lang == "c")
    assert "int x = 1;" in code.text
    lit = next(b for b in sec.blocks if b.kind == "code" and b.lang is None)
    assert "literal code here" in lit.text
    lst = next(b for b in sec.blocks if b.kind == "list")
    assert "- item one" in lst.text and "- nested item" in lst.text
    tables = [b for b in sec.blocks if b.kind == "table"]
    assert any("a | b" in t.text and "1 | 2" in t.text for t in tables)
    assert any("H1 | H2" in t.text for t in tables)


def test_admonition_and_only():
    doc = parse("admonition.rst")
    sec = next(s for s in doc.sections if s.title == "Admonitions")
    texts = [b.text for b in sec.blocks]
    assert any(t.startswith("Note: This is a note.") for t in texts)
    assert any(t.startswith("Warning: This is a warning body.") for t in texts)
    assert any(t.startswith("[only: SOC_FOO_SUPPORTED] Only content here.") for t in texts)


def test_substitutions_and_inline():
    doc = parse("subs.rst")
    sec = next(s for s in doc.sections if s.title == "Substitutions")
    text = "\n".join(b.text for b in sec.blocks)
    assert "ESP32-series chip" in text  # decision 12
    assert "[UART_NUM]" in text  # mapped key
    assert "{IDF_TARGET_UNKNOWN_KEY}" in text  # unmapped left as-is
    assert doc.stats["unmapped_substitutions"].get("IDF_TARGET_UNKNOWN_KEY") == 1
    assert "[only: esp32s3] chip specific text" in text
    assert "[only: esp32]" in text  # bare chip label
    assert "the guide" in text and "some-target" not in text
    assert "a link" in text and "https://example.com" not in text
    assert "sub" in text  # |sub| -> sub


def test_include_start_after_end_before():
    doc = parse("main.rst")
    text = "\n".join(b.text for s in doc.sections for b in s.blocks)
    assert "included text here" in text
    assert "junk before" not in text and "junk after" not in text
    assert doc.stats["include_options"].get("start-after") == 1
    assert doc.stats["include_options"].get("end-before") == 1


def test_templated_include_variants():
    doc = parse("main.rst")
    text = "\n".join(b.text for s in doc.sections for b in s.blocks)
    assert "[only: esp32] esp32 variant text" in text
    assert "[only: esp32s3] esp32s3 variant text" in text


def test_include_inside_indented_block():
    doc = parse("main.rst")
    lst = next(b for s in doc.sections for b in s.blocks if b.kind == "list")
    assert "- list item" in lst.text
    assert "nested included line" in lst.text


def test_heading_in_include_joins_stack():
    doc = parse("main2.rst")
    inc_sec = next(s for s in doc.sections if s.title == "Included Heading")
    assert inc_sec.heading_path == ("Main2", "Included Heading")
    assert inc_sec.level == 2
    body = next(b for b in inc_sec.blocks if b.kind == "paragraph")
    assert "inc body text" in body.text


def test_include_block_range_equals_directive_line():
    doc = parse("main2.rst")
    main_text = load_text(FIX / "main2.rst")
    directive_line = next(
        ln for ln in main_text.split("\n") if ln.strip().startswith(".. include:: with_heading.inc")
    )
    d_start = main_text.index(directive_line)
    inc_sec = next(s for s in doc.sections if s.title == "Included Heading")
    body_block = next(b for b in inc_sec.blocks if "inc body text" in b.text)
    assert (body_block.char_start, body_block.char_end) == (d_start, d_start + len(directive_line))


def test_include_cycle_warns_not_crashes():
    doc = parse("cyc.rst")
    assert any("cycle" in w for w in doc.warnings)
    text = "\n".join(b.text for s in doc.sections for b in s.blocks)
    assert "a content" in text and "b content" in text


def test_malformed_heading_warns_not_crashes():
    doc = parse("malformed.rst")
    assert any("underline too short" in w for w in doc.warnings)
    text = "\n".join(b.text for s in doc.sections for b in s.blocks)
    assert "LongTitle" in text


def test_range_invariants_on_fixtures():
    for f in sorted(FIX.glob("*.rst")):
        doc = parse(f.name)
        prev_end = -1
        for s in doc.sections:
            assert 0 <= s.char_start <= s.char_end <= doc.text_length
            assert s.char_start >= prev_end
            prev_end = s.char_end
            for b in s.blocks:
                assert 0 <= b.char_start <= b.char_end <= doc.text_length
                assert s.char_start <= b.char_start and b.char_end <= s.char_end


def test_determinism():
    d1 = parse("main.rst")
    d2 = parse("main.rst")
    r1 = [
        (
            s.section_id,
            s.char_start,
            s.char_end,
            [(b.kind, b.text, b.char_start, b.char_end, b.lang) for b in s.blocks],
        )
        for s in d1.sections
    ]
    r2 = [
        (
            s.section_id,
            s.char_start,
            s.char_end,
            [(b.kind, b.text, b.char_start, b.char_end, b.lang) for b in s.blocks],
        )
        for s in d2.sections
    ]
    assert r1 == r2
    assert d1.warnings == d2.warnings


def test_chip_roles_discovered_from_data():
    roles = discover_chip_roles(["x :esp32s3: y and :esp32:`z` and :ref:`q`"])
    assert roles == {"esp32", "esp32s3"}


def test_leaked_options_and_roles_fixed():
    """Regression: admonition args are cleaned; spaced role forms stripped; figure options
    inside a list item are dropped; a list-table inside a list item becomes a table block."""
    doc = parse("leaks.rst")
    text = "\n".join(b.text for s in doc.sections for b in s.blocks)
    assert ":idf:" not in text and "examples" in text
    assert ":example:" not in text and "peripherals/uart" in text
    assert ":alt:" not in text and ":align:" not in text and "figure" not in text
    assert ":header-rows:" not in text
    kinds = [b.kind for s in doc.sections for b in s.blocks]
    assert "table" in kinds  # the nested list-table survived as a table
    tables = [b for s in doc.sections for b in s.blocks if b.kind == "table"]
    assert any("H1 | H2" in t.text for t in tables)


def test_code_content_never_triggers_heading_warnings():
    """Regression: adornment-like lines inside code/literal content must not warn or split."""
    doc = parse("code_trap.rst")
    short_warnings = [w for w in doc.warnings if "underline too short" in w]
    assert len(short_warnings) == 1  # only the real malformed top-level heading
    assert "BadTitle" in short_warnings[0]
    titles = [s.title for s in doc.sections]
    assert titles == ["", "Trap"]  # no phantom sections from code lines
    trap = doc.sections[1]
    code_blocks = [b for b in trap.blocks if b.kind == "code"]
    assert len(code_blocks) == 2
    assert "=====" in code_blocks[0].text and "-----" in code_blocks[0].text
    assert "-----" in code_blocks[1].text


def test_standalone_definition_consumed_and_usage_resolved():
    """Decision 33: a standalone {KEY:...} line is removed (counted, not warned); {KEY}
    usages in the same file resolve to the decision-15 rendered value, even before the
    definition line; keys without in-file definition keep the neutral [KEY] token."""
    from docsqa.corpus.rst import parse_text

    text = (
        "Intro\n=====\n\n"
        "Operate at up to {IDF_TARGET_MAX_FREQ} MHz today.\n\n"
        '{IDF_TARGET_MAX_FREQ:default="60", esp32="10", esp32s2="40"}\n\n'
        "Other key {IDF_TARGET_HEAP_SIZE} stays neutral.\n"
    )
    doc = parse_text(
        text,
        file_rel="t.rst",
        file_dir=FIX,
        mapping={"IDF_TARGET_HEAP_SIZE": "[IDF_TARGET_HEAP_SIZE]"},
    )
    sec = next(s for s in doc.sections if s.title == "Intro")
    body = "\n".join(b.text for b in sec.blocks)
    assert "{IDF_TARGET_MAX_FREQ:" not in body  # definition line removed, no junk paragraph
    assert "60 (default; esp32: 10; esp32s2: 40) MHz" in body  # usage before definition resolved
    assert "[IDF_TARGET_HEAP_SIZE]" in body
    assert doc.stats["substitution_definitions"] == {"IDF_TARGET_MAX_FREQ": 1}
    assert not doc.warnings


def test_only_marker_with_heading_body_prefixes_next_section():
    """Task H: `.. only:: X` whose body starts with a heading must not leave a dangling
    marker in the previous section; the condition prefixes the first content block of the
    section that heading opens."""
    from docsqa.corpus.rst import parse_text

    text = (
        "Sleep Wake-up\n==============\n\n"
        "Some intro paragraph.\n\n"
        ".. only:: SOC_TOUCH_SUPPORT_DENOISE_CHAN\n\n"
        "    .. _touch-denoise-chan:\n\n"
        "    Denoise Channel Configuration\n"
        "    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n\n"
        "    The denoise channel suppresses background noise.\n"
    )
    doc = parse_text(text, file_rel="t.rst", file_dir=FIX, mapping={})
    sleep = next(s for s in doc.sections if s.title == "Sleep Wake-up")
    texts = [b.text for b in sleep.blocks]
    assert not any(t == "[only: SOC_TOUCH_SUPPORT_DENOISE_CHAN]" for t in texts)
    assert not any(t.startswith("[only:") for t in texts)
    den = next(s for s in doc.sections if s.title == "Denoise Channel Configuration")
    assert den.blocks[0].text.startswith("[only: SOC_TOUCH_SUPPORT_DENOISE_CHAN] ")
    assert "denoise channel suppresses background noise" in den.blocks[0].text


def test_literal_block_inside_list_item_becomes_code_block():
    """Task I: `::` inside a list item yields a verbatim code block after the item text,
    and the list continues afterwards."""
    from docsqa.corpus.rst import parse_text

    text = (
        "Steps\n=====\n\n"
        "1. Enable CONFIG_PM_ENABLE\n"
        "2. Configure ``max_freq_mhz`` as follows:\n\n"
        "  ::\n\n"
        "    esp_pm_config_t pm_config = {\n"
        "            .max_freq_mhz = CONFIG_EXAMPLE_MAX_CPU_FREQ_MHZ\n"
        "    };\n"
        "    ESP_ERROR_CHECK(esp_pm_configure(&pm_config));\n"
        "3. Additional parameters\n"
    )
    doc = parse_text(text, file_rel="t.rst", file_dir=FIX, mapping={})
    sec = next(s for s in doc.sections if s.title == "Steps")
    kinds = [b.kind for b in sec.blocks]
    assert kinds == ["list", "code", "list"], kinds
    lst0 = sec.blocks[0].text
    assert "as follows:" in lst0 and "::" not in lst0
    code = sec.blocks[1].text
    assert "esp_pm_config_t pm_config = {" in code
    assert ".max_freq_mhz = CONFIG_EXAMPLE_MAX_CPU_FREQ_MHZ" in code
    assert "ESP_ERROR_CHECK(esp_pm_configure(&pm_config));" in code
    assert "\n" in code  # line breaks kept verbatim
    assert "Additional parameters" in sec.blocks[2].text
    # range invariants: blocks ordered and inside the section range
    for b in sec.blocks:
        assert sec.char_start <= b.char_start <= b.char_end <= sec.char_end
