"""Decision 15 tests: complex {KEY:default=..., chip=...} substitution rendering."""

from docsqa.corpus.inline import apply_substitutions, render_complex_substitution


def test_default_plus_overrides():
    form = (
        '{IDF_TARGET_MAX_FREQ:default="60", esp32="10", esp32s2="40", esp32c6="40", esp32h2="32"}'
    )
    out, untouched = render_complex_substitution(form)
    assert not untouched
    assert out == "60 (default; esp32: 10; esp32s2: 40; esp32c6: 40; esp32h2: 32)"


def test_no_default_omits_default_part():
    form = '{IDF_TARGET_X:esp32="1", esp32s3="2"}'
    out, untouched = render_complex_substitution(form)
    assert not untouched
    assert out == "(esp32: 1; esp32s3: 2)"


def test_placeholder_values_dropped():
    form = '{IDF_TARGET_BOOT_PIN:default = "Not Updated!", esp32c3 = "GPIO9", esp32s3 = "GPIO0"}'
    out, untouched = render_complex_substitution(form)
    assert not untouched
    # default was a placeholder -> dropped; no default remains -> no leading value
    assert out == "(esp32c3: GPIO9; esp32s3: GPIO0)"


def test_all_placeholders_left_untouched():
    form = '{IDF_TARGET_Z:default="Not Updated!", esp32="NEEDS TO BE UPDATED"}'
    out, untouched = render_complex_substitution(form)
    assert untouched
    assert out == form


def test_grouped_labels_kept_verbatim():
    form = (
        '{IDF_TARGET_MAX_BOOTLOADER_SIZE:default = "80 KB (0x14000 bytes)", '
        'esp32 = "48 KB (0xC000 bytes)", esp32s2, esp32s3 = "64 KB (0x10000 bytes)"}'
    )
    out, untouched = render_complex_substitution(form)
    assert not untouched
    assert out == (
        "80 KB (0x14000 bytes) (default; esp32: 48 KB (0xC000 bytes); "
        "esp32s2, esp32s3: 64 KB (0x10000 bytes))"
    )


def test_apply_substitutions_counts():
    text = (
        "{IDF_TARGET_NAME} {IDF_TARGET_SOC_UART_HP_NUM} "
        '{IDF_TARGET_MAX_FREQ:default="60", esp32="10"} '
        '{IDF_TARGET_Z:default="Not Updated!"}'
    )
    out, counts, left, rendered = apply_substitutions(
        text, {"IDF_TARGET_SOC_UART_HP_NUM": "[UART_NUM]"}
    )
    assert out == (
        'ESP32-series chip [UART_NUM] 60 (default; esp32: 10) {IDF_TARGET_Z:default="Not Updated!"}'
    )
    assert counts["IDF_TARGET_NAME"] == 1
    assert counts["IDF_TARGET_MAX_FREQ"] == 1
    assert left == 1
    assert rendered == 1
