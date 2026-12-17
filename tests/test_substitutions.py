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


# --------------------------------------------------------------------------- 2e.1 fixes


def test_domain_role_prefix_stripped_real_forms():
    from docsqa.corpus.inline import clean_text

    cases = {
        ":cpp:func:`esp_ldo_acquire_channel`": "esp_ldo_acquire_channel",
        ":cpp:func:`uart_set_pin`": "uart_set_pin",
        ":cpp:member:`esp_ldo_channel_config_t::voltage_mv`": (
            "esp_ldo_channel_config_t::voltage_mv"
        ),
        ":cpp:type:`uart_config_t`": "uart_config_t",
        ":py:func:`os.path.join`": "os.path.join",
        ":ref:`some-label`": "some-label",  # no domain: unchanged behavior
    }
    for src, want in cases.items():
        assert clean_text(src, {}, frozenset())[0] == want, src


def test_role_tilde_bang_and_explicit_title():
    from docsqa.corpus.inline import clean_text

    # ~ shows only the last component (docutils semantics); ! keeps the full target
    assert clean_text(":cpp:func:`~esp_ldo_acquire_channel`", {}, frozenset())[0] == (
        "esp_ldo_acquire_channel"
    )
    assert clean_text(":cpp:member:`~esp_ldo_channel_config_t::voltage_mv`", {}, frozenset())[
        0
    ] == ("voltage_mv")
    assert clean_text(":cpp:func:`!esp_ldo_acquire_channel`", {}, frozenset())[0] == (
        "esp_ldo_acquire_channel"
    )
    # explicit-title form: keep the visible title, drop domain/role/target/underscore
    assert clean_text(":cpp:func:`some text <esp_real_target>`_", {}, frozenset())[0] == "some text"


def test_digit_and_lowercase_target_keys_matched():
    from docsqa.corpus.inline import SIMPLE_SUB_RE, apply_substitutions

    assert SIMPLE_SUB_RE.fullmatch("{IDF_TARGET_SOC_HP_I2C_NUM}")
    assert SIMPLE_SUB_RE.fullmatch("{IDF_TARGET_JTAG_PIN_Dneg}")
    mapping = {"IDF_TARGET_SOC_HP_I2C_NUM": "[I2C_NUM]"}
    out, counts, _l, _r = apply_substitutions(
        "{IDF_TARGET_NAME} has {IDF_TARGET_SOC_HP_I2C_NUM} I2C", mapping
    )
    assert out == "ESP32-series chip has [I2C_NUM] I2C"
    assert counts["IDF_TARGET_SOC_HP_I2C_NUM"] == 1


def test_chip_chip_collapsed_only_at_substitution():
    from docsqa.corpus.inline import apply_substitutions

    out, _c, _l, _r = apply_substitutions("{IDF_TARGET_NAME} chip needs", {})
    assert out == "ESP32-series chip needs"
    out2, _c, _l, _r = apply_substitutions(
        "{IDF_TARGET_NAME} chip series on {IDF_TARGET_NAME} chip", {}
    )
    assert out2 == "ESP32-series chip series on ESP32-series chip"
    # a literal "ESP32-series chip chip" without a key must NOT be collapsed
    out3, _c, _l, _r = apply_substitutions("ESP32-series chip chip is literal", {})
    assert out3 == "ESP32-series chip chip is literal"


def test_dangling_named_references_stripped():
    from docsqa.corpus.inline import clean_text

    assert clean_text("please contact our customer support team_ for a problem", {}, frozenset())[
        0
    ] == ("please contact our customer support team for a problem")
    assert (
        clean_text("see note [1]_ and [2]_ here", {}, frozenset())[0] == "see note [1] and [2] here"
    )
    # identifiers with internal/trailing double underscores are untouched
    assert clean_text("call __init__ now", {}, frozenset())[0] == "call __init__ now"
    assert clean_text("value a_1 stays", {}, frozenset())[0] == "value a_1 stays"


def test_backticked_named_reference_and_plural_chip():
    from docsqa.corpus.inline import apply_substitutions, clean_text

    assert clean_text("use the `network_provisioning`_ component", {}, frozenset())[0] == (
        "use the network_provisioning component"
    )
    assert clean_text("See `Local Directory Dependencies`_ specified", {}, frozenset())[0] == (
        "See Local Directory Dependencies specified"
    )
    out, _c, _l, _r = apply_substitutions("{IDF_TARGET_NAME} chips", {})
    assert out == "ESP32-series chips"


def test_malformed_role_without_backticks():
    from docsqa.corpus.inline import clean_text

    # real corpus form (twai.rst): missing backticks around the target
    assert clean_text(
        "- Setting :cpp:member:twai_range_filter_config_t::range_low to 0", {}, frozenset()
    )[0] == ("- Setting twai_range_filter_config_t::range_low to 0")
    # CMake generator expressions in prose must survive untouched
    assert clean_text("the $<TARGET_EXISTS:tgt> expression", {}, frozenset())[0] == (
        "the $<TARGET_EXISTS:tgt> expression"
    )


def test_role_shapes_all_handled_real_strings():
    """Task F regression: the four real leaked strings from `docsqa golden find` must not
    survive in cleaned block text, in any role shape."""
    from docsqa.corpus.inline import clean_text

    cases = [
        # exact leaked strings (no backticks / explicit title without backticks)
        (
            ":example:protocols/sockets/tcp_client_multi_net",
            "protocols/sockets/tcp_client_multi_net",
        ),
        (":idf_file:/tools/cmake/project.cmake", "/tools/cmake/project.cmake"),
        (":cpp:func:touch_sensor_config_filter", "touch_sensor_config_filter"),
        (":component_file:prov_pvnr.c <bt/esp_ble_mesh/core/prov_pvnr.c>", "prov_pvnr.c"),
        # same roles in their proper backticked forms
        (
            ":example:`protocols/sockets/tcp_client_multi_net`",
            "protocols/sockets/tcp_client_multi_net",
        ),
        (":idf_file:`/tools/cmake/project.cmake`", "/tools/cmake/project.cmake"),
        (":cpp:func:`touch_sensor_config_filter`", "touch_sensor_config_filter"),
        (":component_file:`prov_pvnr.c <bt/esp_ble_mesh/core/prov_pvnr.c>`", "prov_pvnr.c"),
    ]
    for raw, expected in cases:
        out = clean_text(raw, {}, frozenset())[0]
        assert out == expected, (raw, out)
        assert ":" not in out.split(expected)[0], (raw, out)  # no role prefix leaked
    # all role shapes: plain, domain-prefixed, explicit title, ~/! prefixes
    assert clean_text("a :ref:`some-label` b", {}, frozenset())[0] == "a some-label b"
    assert clean_text("a :cpp:func:`x` b", {}, frozenset())[0] == "a x b"
    assert clean_text("a :role:`T <tgt>`_ b", {}, frozenset())[0] == "a T b"
    assert clean_text("a :cpp:func:`~ns::thing` b", {}, frozenset())[0] == "a thing b"
    assert clean_text("a :cpp:func:`!ns::thing` b", {}, frozenset())[0] == "a ns::thing b"
    # no-backtick role: prefix dropped, target kept; CMake/MAC forms untouched
    assert clean_text("set :cpp:member:cfg::flag to 1", {}, frozenset())[0] == (
        "set cfg::flag to 1"
    )
    assert clean_text("the $<TARGET_EXISTS:tgt> expr", {}, frozenset())[0] == (
        "the $<TARGET_EXISTS:tgt> expr"
    )
    assert clean_text("mac F0:F5:BD:06:F5:46 here", {}, frozenset())[0] == (
        "mac F0:F5:BD:06:F5:46 here"
    )


def test_dollar_env_and_braced_vars_never_substituted():
    """Task G: {KEY} preceded by $ or $ENV stays raw (protects $ENV{IDF_PATH})."""
    from docsqa.corpus.inline import apply_substitutions

    mapping = {"IDF_TARGET_XTAL_FREQ": "[XTAL]", "IDF_PATH": "[IDF_PATH]"}
    out, counts, _l, _r = apply_substitutions(
        "include($ENV{IDF_PATH}/tools/cmake/project.cmake) and ${IDF_TARGET_XTAL_FREQ} MHz",
        mapping,
    )
    assert out == (
        "include($ENV{IDF_PATH}/tools/cmake/project.cmake) and ${IDF_TARGET_XTAL_FREQ} MHz"
    )
    assert counts == {}  # guarded forms are not even counted as substitutions
    out2, counts2, _l, _r = apply_substitutions("{IDF_TARGET_XTAL_FREQ} MHz", mapping)
    assert out2 == "[XTAL] MHz" and counts2 == {"IDF_TARGET_XTAL_FREQ": 1}


def test_in_file_definition_usages_resolve():
    """Decision 33: {KEY} with an in-file definition resolves to the rendered value."""
    from docsqa.corpus.inline import apply_substitutions

    defs = {"IDF_TARGET_MAX_FREQ": "60 (default; esp32: 10; esp32s2: 40)"}
    out, counts, _l, _r = apply_substitutions(
        "operate at up to {IDF_TARGET_MAX_FREQ} MHz", {}, defs
    )
    assert out == "operate at up to 60 (default; esp32: 10; esp32s2: 40) MHz"
    assert counts == {"IDF_TARGET_MAX_FREQ": 1}
    # without a definition the neutral mapping token remains
    out2, _c, _l, _r = apply_substitutions(
        "up to {IDF_TARGET_MAX_FREQ} MHz", {"IDF_TARGET_MAX_FREQ": "[IDF_TARGET_MAX_FREQ]"}
    )
    assert out2 == "up to [IDF_TARGET_MAX_FREQ] MHz"
    # $ENV guard applies to definition usages too
    out3, _c, _l, _r = apply_substitutions("$ENV{IDF_TARGET_MAX_FREQ}", {}, defs)
    assert out3 == "$ENV{IDF_TARGET_MAX_FREQ}"
