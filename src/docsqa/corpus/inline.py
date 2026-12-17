"""Inline markup stripping and chip substitutions for the DocsQA RST parser.

Plain-text policy (Stage 2b): roles and links keep their visible text, chip roles become
``[only: <chip>]`` markers, literals lose backticks, emphasis markers are dropped.
Identifiers, function names, config keys and numbers are kept intact.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# decision 12
TARGET_NAME_PLACEHOLDER = "ESP32-series chip"

# NOTE: key charset is \w (letters, digits, underscore) — [A-Z_]* missed digit-bearing keys
# like {IDF_TARGET_SOC_HP_I2C_NUM} and lowercase ones like {IDF_TARGET_JTAG_PIN_Dneg}.
SIMPLE_SUB_RE = re.compile(r"\{(IDF_TARGET\w*|IDF_PATH)\}")
COMPLEX_SUB_RE = re.compile(r"\{IDF_TARGET\w*:[^}]*\}")
CHIP_ROLE_NAME_RE = re.compile(r"^esp32[a-z0-9]*$")

_LINK_RE = re.compile(r"`([^`<]*?)\s*<[^`]*>`_")  # `text <url>`_
_REF_LINK_RE = re.compile(r"`([^`<]+)`_")  # `named reference`_ (no target): keep the text
# roles may carry a domain prefix: :cpp:func:`x` — the optional (?:[\w-]+:) consumes it
_ROLE_TARGET_RE = re.compile(r":(?:[\w-]+:)?([\w-]+):\s*`([^`<]*?)\s*<[^`]*>`_?")
_ROLE_RE = re.compile(r":(?:[\w-]+:)?([\w-]+):\s*`([^`]*)`")  # :role:`text`, optional domain
_LITERAL_RE = re.compile(r"``([^`]*)``")  # ``literal``
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_EM_RE = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_SUBREF_RE = re.compile(r"\|([^|]+)\|")
_NAMED_REF_RE = re.compile(r"(?<![\w])([A-Za-z][\w.-]*|\[[^\]\n]{1,40}\])_(?!\w)")  # word_ / [X]_
# malformed role without backticks (seen in corpus: :cpp:member:twai_...::range_low) —
# restricted to known role names so CMake "TARGET_EXISTS:tgt"-style text is untouched
_ROLE_NOBACKTICK_RE = re.compile(
    r":(?:[\w-]+:)?(?:func|member|type|macro|class|enum|struct|enumerator|ref|any|data|attr|exc|obj):"
    r"(?=[A-Za-z_~!])"
)
_CHIP_BARE_RE = re.compile(r"(?<![\w:]):(esp32[a-z0-9]*):(?![`:\w])")

# sentinel around the IDF_TARGET_NAME placeholder so "ESP32-series chip chip" (from source
# "{IDF_TARGET_NAME} chip") can be collapsed only where the substitution actually happened
_NAME_SENTINEL = "\x00"


def discover_chip_roles(texts: Iterable[str]) -> set[str]:
    """Derive chip role names from the data (no hardcoded chip list).

    A role/label name counts as a chip role if it matches ``esp32[a-z0-9]*`` — the set of
    names actually occurring in the given texts is what the parser then treats as chips.
    """
    roles: set[str] = set()
    for t in texts:
        for m in re.finditer(r"(?<![\w:]):([a-zA-Z][\w-]*):(?![`:\w])", t):
            if CHIP_ROLE_NAME_RE.match(m.group(1)):
                roles.add(m.group(1))
        for m in re.finditer(r":([\w-]+):`", t):
            if CHIP_ROLE_NAME_RE.match(m.group(1)):
                roles.add(m.group(1))
    return roles


_PLACEHOLDER_RE = re.compile(r"not\s+updated|needs?\s+to\s+be\s+updated", re.IGNORECASE)
_COMPLEX_PART_RE = re.compile(
    r'^\s*(?P<label>[^=]+?)\s*=\s*(?:"(?P<dq>[^"]*)"|\'(?P<sq>[^\']*)\'|(?P<bare>[^,]+?))\s*$'
)


def _split_top_level(s: str) -> list[str]:
    """Split on commas that are not inside quotes."""
    parts, cur, quote = [], [], None
    for ch in s:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch == ",":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def render_complex_substitution(form: str) -> tuple[str, bool]:
    """Render one complex `{KEY:...}` form per decision 15.

    Returns (rendered, left_untouched). Labels are kept verbatim (incl. comma groups);
    placeholder values are dropped; if every value is a placeholder the original form is
    returned untouched and flagged.
    """
    inner = form[1:-1]  # strip { }
    _key, _, rest = inner.partition(":")
    # merge comma-separated label groups: a part without "=" is a leading label of the
    # NEXT part (e.g. "esp32s2, esp32s3 = ..." splits into " esp32s2" + ' esp32s3 = "..."')
    raw_parts = _split_top_level(rest)
    parts: list[str] = []
    pending = ""
    for part in raw_parts:
        if "=" not in part:
            pending = f"{pending},{part}" if pending else part
        else:
            parts.append(f"{pending},{part}" if pending else part)
            pending = ""
    entries: list[tuple[str, str]] = []  # (label verbatim, value unquoted)
    for part in parts:
        m = _COMPLEX_PART_RE.match(part)
        if not m:
            return form, True  # unparseable -> leave untouched
        label = m.group("label").strip()
        value = (
            m.group("dq")
            if m.group("dq") is not None
            else (m.group("sq") if m.group("sq") is not None else (m.group("bare") or "").strip())
        )
        entries.append((label, value))
    kept = [(label, value) for label, value in entries if not _PLACEHOLDER_RE.search(value)]
    if not kept:
        return form, True  # all placeholders -> untouched, counted
    default = next((v for label, v in kept if label.lower() == "default"), None)
    overrides = [f"{label}: {value}" for label, value in kept if label.lower() != "default"]
    if default is not None:
        return f"{default} ({'; '.join(['default'] + overrides)})", False
    return f"({'; '.join(overrides)})", False


def apply_substitutions(text: str, mapping: dict[str, str]) -> tuple[str, dict[str, int], int, int]:
    """Replace ``{IDF_TARGET_*}`` keys. Returns (text, counts, complex_left, complex_rendered).

    ``IDF_TARGET_NAME`` always maps to the neutral placeholder (decision 12); other simple keys
    use ``mapping`` (config/target_substitutions.yaml); unmapped keys are left as-is and
    counted. Complex ``{KEY:...}`` forms are rendered per decision 15 (all values), or left
    as-is and counted when every value is a placeholder.
    """
    counts: dict[str, int] = {}
    complex_left = 0
    complex_rendered = 0

    def repl_complex(m: re.Match) -> str:
        nonlocal complex_left, complex_rendered
        form = m.group(0)
        key = form[1:].split(":", 1)[0]
        counts[key] = counts.get(key, 0) + 1
        rendered, untouched = render_complex_substitution(form)
        if untouched:
            complex_left += 1
        else:
            complex_rendered += 1
        return rendered

    def repl(m: re.Match) -> str:
        key = m.group(1)
        counts[key] = counts.get(key, 0) + 1
        if key == "IDF_TARGET_NAME":
            return _NAME_SENTINEL + TARGET_NAME_PLACEHOLDER + _NAME_SENTINEL
        return mapping.get(key, m.group(0))

    out = COMPLEX_SUB_RE.sub(repl_complex, text)
    out = SIMPLE_SUB_RE.sub(repl, out)
    # collapse the duplicated word from "{IDF_TARGET_NAME} chip" -> "ESP32-series chip chip"
    # exactly at substitution time (sentinel guarantees only substituted occurrences match)
    out = re.sub(
        rf"{_NAME_SENTINEL}{re.escape(TARGET_NAME_PLACEHOLDER)}{_NAME_SENTINEL}(\s+)chips\b",
        rf"{_NAME_SENTINEL}{TARGET_NAME_PLACEHOLDER}s{_NAME_SENTINEL}",  # "chip chips" -> "chips"
        out,
    )
    out = re.sub(
        rf"{_NAME_SENTINEL}{re.escape(TARGET_NAME_PLACEHOLDER)}{_NAME_SENTINEL}(\s+)chip\b",
        rf"{_NAME_SENTINEL}{TARGET_NAME_PLACEHOLDER}{_NAME_SENTINEL}",
        out,
    )
    out = out.replace(_NAME_SENTINEL, "")
    return out, counts, complex_left, complex_rendered


def strip_inline(text: str, chip_roles: frozenset[str] | set[str] = frozenset()) -> str:
    """Strip RST inline markup to plain text (see module docstring)."""
    # explicit-title roles must run BEFORE plain links: _LINK_RE would otherwise eat the
    # backticked "text <target>" part of :role:`text <target>`_ and leave the role prefix
    t = _ROLE_TARGET_RE.sub(lambda m: m.group(2), text)  # keep the visible title text
    t = _LINK_RE.sub(lambda m: m.group(1), t)
    t = _REF_LINK_RE.sub(lambda m: m.group(1), t)  # `name`_ -> name

    def role(m: re.Match) -> str:
        name, body = m.group(1), m.group(2)
        if body[:1] == "~":
            # docutils semantics: ~ shows only the last component of the target
            body = re.split(r"::|\.", body[1:])[-1]
        elif body[:1] == "!":
            body = body[1:]  # ! hides the domain prefix but keeps the full target
        if name in chip_roles:
            return f"[only: {name}] {body}"
        if name == "link_to_translation":  # language-switch link: drop its body
            return ""
        return body

    t = _ROLE_RE.sub(role, t)
    t = _LITERAL_RE.sub(lambda m: m.group(1), t)
    t = _BOLD_RE.sub(lambda m: m.group(1), t)
    t = _EM_RE.sub(lambda m: m.group(1), t)
    t = _SUBREF_RE.sub(lambda m: m.group(1), t)
    t = _NAMED_REF_RE.sub(lambda m: m.group(1), t)  # word_ / [X]_ -> keep visible text
    t = _ROLE_NOBACKTICK_RE.sub("", t)  # malformed :domain:role:target (no backticks)

    def bare_chip(m: re.Match) -> str:
        name = m.group(1)
        return f"[only: {name}]" if name in chip_roles else m.group(0)

    t = _CHIP_BARE_RE.sub(bare_chip, t)
    t = t.replace("`", "")
    return t


def clean_text(
    raw: str, mapping: dict[str, str], chip_roles: set[str]
) -> tuple[str, dict[str, int], int, int]:
    """Substitute chip keys, strip inline markup, and join wrapped lines with single spaces."""
    substituted, counts, complex_left, complex_rendered = apply_substitutions(raw, mapping)
    stripped = strip_inline(substituted, chip_roles)
    text = re.sub(r"\s*\n\s*", " ", stripped).strip()
    return text, counts, complex_left, complex_rendered
