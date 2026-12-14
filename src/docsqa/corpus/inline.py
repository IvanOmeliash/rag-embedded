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

SIMPLE_SUB_RE = re.compile(r"\{(IDF_TARGET[A-Z_]*|IDF_PATH)\}")
COMPLEX_SUB_RE = re.compile(r"\{IDF_TARGET[A-Z_]*:[^}]*\}")
CHIP_ROLE_NAME_RE = re.compile(r"^esp32[a-z0-9]*$")

_LINK_RE = re.compile(r"`([^`<]*?)\s*<[^`]*>`_")  # `text <url>`_
_ROLE_TARGET_RE = re.compile(r":[\w-]+:`([^`<]*?)\s*<[^`]*>`")  # :role:`text <target>`
_ROLE_RE = re.compile(r":([\w-]+):`([^`]*)`")  # :role:`text`
_LITERAL_RE = re.compile(r"``([^`]*)``")  # ``literal``
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_EM_RE = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_SUBREF_RE = re.compile(r"\|([^|]+)\|")
_CHIP_BARE_RE = re.compile(r"(?<![\w:]):(esp32[a-z0-9]*):(?![`:\w])")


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


def apply_substitutions(
    text: str, mapping: dict[str, str]
) -> tuple[str, dict[str, int], int]:
    """Replace ``{IDF_TARGET_*}`` keys. Returns (text, substitution counts, complex-left count).

    ``IDF_TARGET_NAME`` always maps to the neutral placeholder (decision 12); other keys use
    ``mapping`` (config/target_substitutions.yaml); unmapped keys are left as-is and counted.
    Complex ``{KEY:...}`` substitutions are left as-is and counted.
    """
    counts: dict[str, int] = {}

    def repl(m: re.Match) -> str:
        key = m.group(1)
        counts[key] = counts.get(key, 0) + 1
        if key == "IDF_TARGET_NAME":
            return TARGET_NAME_PLACEHOLDER
        return mapping.get(key, m.group(0))

    out = SIMPLE_SUB_RE.sub(repl, text)
    complex_left = len(COMPLEX_SUB_RE.findall(out))
    return out, counts, complex_left


def strip_inline(text: str, chip_roles: frozenset[str] | set[str] = frozenset()) -> str:
    """Strip RST inline markup to plain text (see module docstring)."""
    t = _LINK_RE.sub(lambda m: m.group(1), text)
    t = _ROLE_TARGET_RE.sub(lambda m: m.group(1), t)

    def role(m: re.Match) -> str:
        name, body = m.group(1), m.group(2)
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

    def bare_chip(m: re.Match) -> str:
        name = m.group(1)
        return f"[only: {name}]" if name in chip_roles else m.group(0)

    t = _CHIP_BARE_RE.sub(bare_chip, t)
    t = t.replace("`", "")
    return t


def clean_text(raw: str, mapping: dict[str, str], chip_roles: set[str]) -> tuple[str, dict[str, int], int]:
    """Substitute chip keys, strip inline markup, and join wrapped lines with single spaces."""
    substituted, counts, complex_left = apply_substitutions(raw, mapping)
    stripped = strip_inline(substituted, chip_roles)
    text = re.sub(r"\s*\n\s*", " ", stripped).strip()
    return text, counts, complex_left
