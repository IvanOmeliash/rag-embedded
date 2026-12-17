"""Simple RST parser producing sections with exact character ranges (decisions 13-14).

Stdlib only. Line-based: every line carries its origin char range in the INCLUDER's
normalized text coordinates (decision 14). ``.. include::`` is expanded inline before
section splitting, so heading levels resolve against one shared stack (decision 13).
Included lines carry the char range of the include directive line.

Tolerance: a malformed construct never crashes the parser; it falls back to a paragraph
and appends a warning. Dropped constructs are counted in ``stats["dropped"]``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from docsqa.corpus.inline import (
    clean_text,
    discover_chip_roles,
    render_complex_substitution,
)

MAX_INCLUDE_DEPTH = 5  # decision 13
PARSER_VERSION = "2e.2"  # written into every ingest output; bumped when parser output changes

ADMONITIONS = {
    "note",
    "warning",
    "important",
    "tip",
    "hint",
    "attention",
    "caution",
    "danger",
    "seealso",
    "versionadded",
    "versionchanged",
}
CODE_DIRECTIVES = {"code-block", "code", "sourcecode"}
ADORNMENT_CHARS = set("=-^~\"':.#*+_")
_LIST_ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)]|[a-z][.)])\s+(.*)$")
_GRID_LINE_RE = re.compile(r"^\s*[+|]")
_SIMPLE_BORDER_RE = re.compile(r"^=+(?:\s+=+)+\s*$")
_DIRECTIVE_RE = re.compile(r"^(\s*)\.\.\s+([\w-]+)::\s*(.*)$")
_COMMENT_RE = re.compile(r"^\s*\.\.(?:\s|$)")
_TARGET_RE = re.compile(r"^\s*\.\.\s+_[^:]+:\s*$")
_SUBST_DEF_RE = re.compile(r"^\s*\|[^|]+\|\s+(?:replace|image|unicode)::")
# standalone substitution definition line: the whole line is one {KEY:...} form (decision 33)
_STANDALONE_DEF_RE = re.compile(r"^\s*(\{[A-Za-z_][A-Za-z0-9_]*:[^{}]*\})\s*$")
_INCLUDE_RE = re.compile(r"^(\s*)\.\. include::\s*(\S+)(.*)$")
_OPTION_RE = re.compile(r"^\s+:([\w-]+):\s*(.*)$")


@dataclass
class Block:
    kind: str  # paragraph | list | table | code
    text: str
    char_start: int
    char_end: int
    lang: str | None = None


@dataclass
class Section:
    section_id: str
    file: str
    heading_path: tuple[str, ...]
    level: int
    title: str
    char_start: int
    char_end: int
    blocks: list[Block] = field(default_factory=list)
    from_include: bool = False  # heading came from an expanded include (degenerate range)


@dataclass
class ParsedDoc:
    file: str
    sections: list[Section]
    text_length: int
    stats: dict
    warnings: list[str]


@dataclass
class _Line:
    text: str
    start: int  # char offset in the includer's normalized text (decision 14)
    end: int  # start + len(text), newline excluded
    lineno: int  # 1-based line number in the origin (includer) file
    included: bool = False  # line came from an expanded include (range = directive line range)


def load_text(path: Path | str) -> str:
    """The ONLY function used to read corpus files: UTF-8 decode + CRLF/CR -> LF (decision 14)."""
    data = Path(path).read_bytes()
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _split_lines(text: str) -> list[_Line]:
    lines: list[_Line] = []
    pos = 0
    for raw in text.split("\n"):
        lines.append(_Line(raw, pos, pos + len(raw), len(lines) + 1))
        pos += len(raw) + 1
    if text.endswith("\n"):
        lines.pop()  # trailing artifact of split
    return lines


def _is_adornment(s: str) -> bool:
    s = s.strip()
    return len(s) >= 3 and " " not in s and len(set(s)) == 1 and s[0] in ADORNMENT_CHARS


def _indent_of(line: _Line) -> int:
    return len(line.text) - len(line.text.lstrip())


class _Ctx:
    """Shared parse context: stats, warnings, substitutions, chip roles."""

    def __init__(
        self,
        file_rel: str,
        mapping: dict[str, str],
        chip_roles: set[str],
        defs: dict[str, str] | None = None,
    ):
        self.file_rel = file_rel
        self.mapping = mapping
        self.chip_roles = chip_roles
        self.defs = defs or {}  # in-file substitution definitions (decision 33)
        self.pending_only: list[str] = []  # only-conditions waiting for their section's content
        self.stats: dict = {
            "dropped": {},  # kind -> [occurrences, dropped_chars]
            "includes": 0,
            "include_options": {},
            "substitutions": {},
            "substitution_definitions": {},  # decision 33: standalone def lines consumed per key
            "unmapped_substitutions": {},
            "complex_substitutions": 0,
            "complex_substitutions_rendered": 0,
        }
        self.warnings: list[str] = []

    def drop(self, kind: str, lines: list[_Line]) -> None:
        entry = self.stats["dropped"].setdefault(kind, [0, 0])
        entry[0] += 1
        entry[1] += sum(ln.end - ln.start + 1 for ln in lines)

    def warn(self, lineno: int, reason: str) -> None:
        self.warnings.append(f"{self.file_rel}:{lineno}: {reason}")

    def clean(self, raw: str, lineno: int) -> str:
        text, counts, complex_left, complex_rendered = clean_text(
            raw, self.mapping, self.chip_roles, self.defs
        )
        for k, v in counts.items():
            self.stats["substitutions"][k] = self.stats["substitutions"].get(k, 0) + v
        self.stats["complex_substitutions"] += complex_left
        self.stats["complex_substitutions_rendered"] = (
            self.stats.get("complex_substitutions_rendered", 0) + complex_rendered
        )
        return text

    def note_unmapped(self, raw: str, lineno: int) -> None:
        from docsqa.corpus.inline import SIMPLE_SUB_RE

        for m in SIMPLE_SUB_RE.finditer(raw):
            key = m.group(1)
            if key != "IDF_TARGET_NAME" and key not in self.mapping:
                self.stats["unmapped_substitutions"][key] = (
                    self.stats["unmapped_substitutions"].get(key, 0) + 1
                )


# --------------------------------------------------------------------------- includes


def _resolve_include_variants(target: str, file_dir: Path) -> list[tuple[Path, str | None]]:
    """Resolve an include target to (path, chip) variants, expanding {IDF_TARGET_*} templates."""
    if "{IDF_TARGET_PATH_NAME}" in target or "{IDF_TARGET_NAME}" in target:
        ph = "{IDF_TARGET_PATH_NAME}" if "{IDF_TARGET_PATH_NAME}" in target else "{IDF_TARGET_NAME}"
        prefix, suffix = target.split(ph, 1)
        gpat = target.replace(ph, "*")
        variants = []
        for m in sorted(file_dir.glob(gpat)):
            if not m.is_file():
                continue
            rel_name = m.name
            if prefix and not rel_name.startswith(Path(prefix).name):
                pass
            chip = m.name
            if suffix:
                chip = chip[: len(chip) - len(suffix)] if chip.endswith(suffix) else chip
            if prefix:
                pfx_name = Path(prefix).name
                if chip.startswith(pfx_name):
                    chip = chip[len(pfx_name) :]
            variants.append((m, chip or None))
        return variants
    p = file_dir / target
    return [(p, None)] if p.is_file() else []


def _expand_includes(
    lines: list[_Line],
    file_dir: Path,
    file_rel: str,
    ctx: _Ctx,
    depth: int,
    stack: list[Path],
) -> list[_Line]:
    if depth > MAX_INCLUDE_DEPTH:
        ctx.warn(
            lines[0].lineno if lines else 0, f"include depth limit {MAX_INCLUDE_DEPTH} exceeded"
        )
        return lines
    out: list[_Line] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        m = _INCLUDE_RE.match(line.text)
        if not m:
            out.append(line)
            i += 1
            continue
        indent, target, _rest = m.group(1), m.group(2), m.group(3)
        # consume directive options (lines indented deeper than the directive)
        j = i + 1
        opts: dict[str, str] = {}
        while j < n and lines[j].text.strip() and _indent_of(lines[j]) > len(indent):
            om = _OPTION_RE.match(lines[j].text)
            if not om:
                break
            opts[om.group(1)] = om.group(2).strip()
            j += 1
        ctx.stats["includes"] += 1
        for k in opts:
            ctx.stats["include_options"][k] = ctx.stats["include_options"].get(k, 0) + 1
        variants = _resolve_include_variants(target, file_dir)
        if not variants:
            ctx.warn(line.lineno, f"include target not found: {target}")
            i = j
            continue
        for vpath, chip in variants:
            rp = vpath.resolve()
            if rp in stack:
                ctx.warn(line.lineno, f"include cycle detected: {target} -> {vpath.name}")
                continue
            inc_text = load_text(rp)
            inc_lines = _split_lines(inc_text)
            # :start-after: / :end-before: — text after the first start-after marker,
            # up to the first end-before marker after it (documented in docs/stage2-parser.md)
            start = 0
            if "start-after" in opts:
                marker = opts["start-after"]
                for k, il in enumerate(inc_lines):
                    if marker in il.text:
                        start = k + 1
                        break
            end = len(inc_lines)
            if "end-before" in opts:
                marker = opts["end-before"]
                for k in range(start, len(inc_lines)):
                    if marker in inc_lines[k].text:
                        end = k
                        break
            inc_lines = inc_lines[start:end]
            # re-indent to the directive's indentation (decision 13)
            non_empty = [ln for ln in inc_lines if ln.text.strip()]
            base = min((_indent_of(ln) for ln in non_empty), default=0)
            reindented = [
                _Line(
                    (indent + ln.text[base:]) if ln.text.strip() else "",
                    ln.start,
                    ln.end,
                    ln.lineno,
                )
                for ln in inc_lines
            ]
            if chip and reindented:
                # wrap the variant with its own marker line so the first content line keeps
                # its original text (directive detection must still work on it)
                marker = _Line(f"[only: {chip}]", line.start, line.end, line.lineno, included=True)
                reindented.insert(0, marker)
            # recurse for nested includes; included lines carry the directive line's range
            sub = _expand_includes(reindented, rp.parent, file_rel, ctx, depth + 1, stack + [rp])
            out.extend(
                _Line(ln.text, line.start, line.end, line.lineno, included=True) for ln in sub
            )
        i = j
    return out


# --------------------------------------------------------------------------- block parser


class _BlockParser:
    def __init__(self, lines: list[_Line], ctx: _Ctx):
        self.lines = lines
        self.ctx = ctx
        self.pos = 0

    def parse(self) -> list[Block]:
        blocks: list[Block] = []
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if not line.text.strip():
                self.pos += 1
                continue
            blocks.extend(self._parse_one())
        return blocks

    def _range(self, lines: list[_Line]) -> tuple[int, int]:
        return min(ln.start for ln in lines), max(ln.end for ln in lines)

    def _parse_one(self) -> list[Block]:
        line = self.lines[self.pos]
        indent = _indent_of(line)
        m = _DIRECTIVE_RE.match(line.text)
        if m:
            return self._parse_directive(m, indent)
        if _TARGET_RE.match(line.text) or _SUBST_DEF_RE.match(line.text):
            start = self.pos
            self.pos += 1
            while self.pos < len(self.lines) and (
                not self.lines[self.pos].text.strip() or _indent_of(self.lines[self.pos]) > indent
            ):
                self.pos += 1
            kind = "target" if _TARGET_RE.match(line.text) else "substitution-def"
            self.ctx.drop(kind, self.lines[start : self.pos])
            return []
        if _COMMENT_RE.match(line.text):
            start = self.pos
            self.pos += 1
            while self.pos < len(self.lines) and (
                not self.lines[self.pos].text.strip() or _indent_of(self.lines[self.pos]) > indent
            ):
                self.pos += 1
            self.ctx.drop("comment", self.lines[start : self.pos])
            return []
        if _LIST_ITEM_RE.match(line.text) and _indent_of(line) == indent:
            return self._parse_list(indent)
        if _GRID_LINE_RE.match(line.text):
            return [self._parse_grid_table()]
        if _SIMPLE_BORDER_RE.match(line.text.strip()):
            return [self._parse_simple_table()]
        return self._parse_paragraph(indent)

    def _consume_body(self, indent: int) -> tuple[list[_Line], dict[str, str], str]:
        """Consume option lines + indented body of a directive; return (body, options, args)."""
        j = self.pos + 1
        opts: dict[str, str] = {}
        while (
            j < len(self.lines)
            and self.lines[j].text.strip()
            and _indent_of(self.lines[j]) > indent
        ):
            om = _OPTION_RE.match(self.lines[j].text)
            if om:
                opts[om.group(1)] = om.group(2).strip()
                j += 1
            else:
                break
        body_start = j
        while j < len(self.lines) and (
            not self.lines[j].text.strip() or _indent_of(self.lines[j]) > indent
        ):
            j += 1
        body = self.lines[body_start:j]
        return body, opts, j

    def _parse_directive(self, m: re.Match, indent: int) -> list[Block]:
        name = m.group(2).lower()
        args = m.group(3).strip()
        directive_line = self.lines[self.pos]
        body, opts, j = self._consume_body(indent)
        consumed = self.lines[self.pos : j]
        self.pos = j
        if name in CODE_DIRECTIVES:
            lang = args or opts.get("language") or None
            text = "\n".join(ln.text for ln in body)
            start, end = self._range(consumed)
            return [Block("code", text, start, end, lang=lang)]
        if name in ADMONITIONS:
            sub = _BlockParser(body, self.ctx)
            blocks = sub.parse()
            label = name.capitalize()
            if blocks:
                blocks[0].text = f"{label}: {blocks[0].text}"
                start, _ = self._range(consumed)
                blocks[0].char_start = min(blocks[0].char_start, start)
                return blocks
            start, end = self._range(consumed)
            clean_args = self.ctx.clean(args, directive_line.lineno) if args else ""
            return [Block("paragraph", f"{label}: {clean_args}".strip(), start, end)]
        if name == "only":
            sub = _BlockParser(body, self.ctx)
            blocks = sub.parse()
            if blocks:
                blocks[0].text = f"[only: {args}] {blocks[0].text}"
            start, end = self._range(consumed)
            for b in blocks:
                b.char_start = min(b.char_start, start)
                b.char_end = max(b.char_end, end)
            if not blocks:
                # the body starts with a heading (or is empty): the section splitter cuts the
                # body at that heading, so no block exists here. Never emit a dangling
                # marker; hand the condition to the section the heading opens (task H).
                self.ctx.pending_only.append(args)
            return blocks
        if name == "list-table":
            return [self._list_table_block(body, consumed)]
        # dropped-but-counted constructs
        kind = {
            "toctree": "toctree",
            "include-build-file": "include-build-file",
            "literalinclude": "literalinclude",
            "figure": "figure",
            "image": "figure",
            "index": "index",
            "meta": "meta",
        }.get(name, f"directive:{name}")
        self.ctx.drop(kind, consumed)
        return []

    def _list_table_block(self, body: list[_Line], consumed: list[_Line]) -> Block:
        rows: list[list[str]] = []
        for ln in body:
            s = ln.text.strip()
            if not s:
                continue
            if s.startswith("*"):
                rows.append([])
                s = s[1:].strip()
            if not rows:
                continue
            if s.startswith("-"):
                s = s[1:].strip()
            # strip directive residue inside cells, e.g. ".. centered:: Host"
            s = re.sub(r"^\.\.\s+\w[\w-]*::\s*", "", s)
            if s:
                rows[-1].append(self.ctx.clean(s, ln.lineno))
        start, end = self._range(consumed)
        return Block("table", "\n".join(" | ".join(r) for r in rows if r), start, end)

    def _parse_list(self, indent: int) -> list[Block]:
        """Parse a list; a literal block introduced by ``::`` inside an item becomes its own
        verbatim code block between the list items around it (task I)."""
        blocks: list[Block] = []
        lines: list[str] = []
        start_line = self.pos

        def flush_list() -> None:
            nonlocal lines, start_line
            if lines:
                consumed = self.lines[start_line : self.pos]
                start, end = self._range(consumed)
                blocks.append(Block("list", "\n".join(lines), start, end))
            lines = []
            start_line = self.pos

        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if not line.text.strip():
                # blank line: list continues if next non-blank is indented deeper or a marker
                nxt = self.pos + 1
                if (
                    nxt < len(self.lines)
                    and _LIST_ITEM_RE.match(self.lines[nxt].text)
                    and _indent_of(self.lines[nxt]) >= indent
                ):
                    self.pos += 1
                    continue
                if (
                    nxt < len(self.lines)
                    and self.lines[nxt].text.strip()
                    and _indent_of(self.lines[nxt]) > indent
                    and not _LIST_ITEM_RE.match(self.lines[nxt].text)
                ):
                    self.pos += 1
                    continue
                break
            cur_indent = _indent_of(line)
            lm = _LIST_ITEM_RE.match(line.text)
            if lm and cur_indent == indent:
                lines.append("- " + self.ctx.clean(lm.group(2), line.lineno))
                self.pos += 1
                continue
            if lm and cur_indent > indent:
                depth = (cur_indent - indent) // 2 + 1
                lines.append("  " * max(depth, 1) + "- " + self.ctx.clean(lm.group(2), line.lineno))
                self.pos += 1
                continue
            if cur_indent > indent and _DIRECTIVE_RE.match(line.text):
                break  # nested directive (figure, list-table, code-block, ...): end the list
            if cur_indent > indent:
                stripped = line.text.strip()
                if stripped == "::" or (lines and lines[-1].endswith("::")):
                    # literal block inside the list item: close the item text ("::" -> ":"),
                    # emit the indented body verbatim as its own code block, then resume
                    if lines and lines[-1].endswith("::"):
                        lines[-1] = lines[-1][:-2] + ":"
                    flush_list()
                    self.pos += 1
                    body_start = self.pos
                    while self.pos < len(self.lines) and (
                        not self.lines[self.pos].text.strip()
                        or _indent_of(self.lines[self.pos]) > indent
                    ):
                        self.pos += 1
                    body = [ln for ln in self.lines[body_start : self.pos] if ln.text.strip()]
                    if body:
                        cstart, cend = self._range(body)
                        blocks.append(
                            Block(
                                "code",
                                "\n".join(ln.text for ln in body),
                                cstart,
                                cend,
                                lang=None,
                            )
                        )
                    start_line = self.pos
                    continue
                # continuation of previous item
                if lines:
                    lines[-1] += " " + self.ctx.clean(stripped, line.lineno)
                self.pos += 1
                continue
            break
        flush_list()
        return blocks

    def _parse_grid_table(self) -> Block:
        start_line = self.pos
        while self.pos < len(self.lines) and _GRID_LINE_RE.match(self.lines[self.pos].text):
            self.pos += 1
        consumed = self.lines[start_line : self.pos]
        rows: list[str] = []
        for ln in consumed:
            if set(ln.text.strip()) <= set("+-="):
                continue
            cells = [c.strip() for c in re.split(r"[+|]", ln.text) if c.strip()]
            rows.append(" | ".join(self.ctx.clean(c, ln.lineno) for c in cells))
        start, end = self._range(consumed)
        return Block("table", "\n".join(rows), start, end)

    def _parse_simple_table(self) -> Block:
        start_line = self.pos
        # border, then rows until closing border
        self.pos += 1
        while self.pos < len(self.lines) and not _SIMPLE_BORDER_RE.match(
            self.lines[self.pos].text.strip()
        ):
            if self.lines[self.pos].text.strip():
                self.pos += 1
            else:
                break
        if self.pos < len(self.lines) and _SIMPLE_BORDER_RE.match(
            self.lines[self.pos].text.strip()
        ):
            self.pos += 1
        consumed = self.lines[start_line : self.pos]
        rows = []
        for ln in consumed:
            s = ln.text.strip()
            if not s or _SIMPLE_BORDER_RE.match(s):
                continue
            rows.append(self.ctx.clean(s, ln.lineno))
        start, end = self._range(consumed)
        return Block("table", "\n".join(rows), start, end)

    def _parse_paragraph(self, indent: int) -> list[Block]:
        para: list[_Line] = []
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if not line.text.strip():
                break
            if _indent_of(line) < indent:
                break
            if (
                _DIRECTIVE_RE.match(line.text)
                or _COMMENT_RE.match(line.text)
                or _LIST_ITEM_RE.match(line.text)
            ):
                break
            para.append(line)
            self.pos += 1
        raw = "\n".join(ln.text for ln in para)
        for ln in para:
            self.ctx.note_unmapped(ln.text, ln.lineno)
        text = self.ctx.clean(raw, para[0].lineno)
        start, end = self._range(para)
        blocks: list[Block] = []
        # literal block: paragraph ending with "::" -> code block from the indented body
        if text.endswith("::") or text == ":":
            text = text[:-1] if text.endswith("::") else ""
            if text:
                blocks.append(Block("paragraph", text, start, end))
            # consume the indented literal body verbatim
            body_start = self.pos
            while self.pos < len(self.lines) and (
                not self.lines[self.pos].text.strip() or _indent_of(self.lines[self.pos]) > indent
            ):
                self.pos += 1
            body = [ln for ln in self.lines[body_start : self.pos] if ln.text.strip()]
            if body:
                cstart, cend = self._range(body)
                blocks.append(
                    Block("code", "\n".join(ln.text for ln in body), cstart, cend, lang=None)
                )
            return blocks
        if text:
            blocks.append(Block("paragraph", text, start, end))
        return blocks


# --------------------------------------------------------------------------- sections


def _compute_eligible(lines: list[_Line]) -> list[bool]:
    """Which lines may take part in heading detection.

    Everything is eligible EXCEPT lines inside code/literal bodies, list items, tables,
    comments/targets/substitution defs, and directive bodies other than ``only`` and
    admonitions (headings are legal inside those two, matching docutils). This keeps
    code/log text (e.g. a boot log line followed by ``...``) from being mistaken for a
    heading while real malformed top-level headings still warn.
    """
    n = len(lines)
    eligible = [True] * n

    def mark(s: int, e: int) -> None:
        for k in range(s, e):
            eligible[k] = False

    def scan(s: int, e: int) -> None:
        i = s
        while i < e:
            line = lines[i]
            if not line.text.strip():
                i += 1
                continue
            indent = _indent_of(line)
            m = _DIRECTIVE_RE.match(line.text)
            if m:
                name = m.group(2).lower()
                j = i + 1
                while j < e and lines[j].text.strip() and _indent_of(lines[j]) > indent:
                    if not _OPTION_RE.match(lines[j].text):
                        break
                    j += 1
                while j < e and (not lines[j].text.strip() or _indent_of(lines[j]) > indent):
                    j += 1
                if name in CODE_DIRECTIVES or (name != "only" and name not in ADMONITIONS):
                    mark(i, j)
                    i = j
                else:  # only/admonition: body stays eligible, scanned recursively
                    scan(i + 1, j)
                    i = j
                continue
            if (
                _COMMENT_RE.match(line.text)
                or _TARGET_RE.match(line.text)
                or _SUBST_DEF_RE.match(line.text)
            ):
                j = i + 1
                while j < e and (not lines[j].text.strip() or _indent_of(lines[j]) > indent):
                    j += 1
                mark(i, j)
                i = j
                continue
            if _LIST_ITEM_RE.match(line.text):
                j = i
                while j < e:
                    l2 = lines[j]
                    if not l2.text.strip():
                        k2 = j + 1
                        while k2 < e and not lines[k2].text.strip():
                            k2 += 1
                        if k2 < e:
                            ni = _indent_of(lines[k2])
                            if (
                                _LIST_ITEM_RE.match(lines[k2].text) and ni >= indent
                            ) or ni > indent:
                                j += 1
                                continue
                        break
                    if _indent_of(l2) > indent or _LIST_ITEM_RE.match(l2.text):
                        j += 1
                        continue
                    break
                mark(i, j)
                i = j
                continue
            if _GRID_LINE_RE.match(line.text):
                j = i
                while j < e and _GRID_LINE_RE.match(lines[j].text):
                    j += 1
                mark(i, j)
                i = j
                continue
            if _SIMPLE_BORDER_RE.match(line.text.strip()):
                j = i + 1
                while j < e and not _SIMPLE_BORDER_RE.match(lines[j].text.strip()):
                    if not lines[j].text.strip():
                        break
                    j += 1
                if j < e:
                    j += 1
                mark(i, j)
                i = j
                continue
            # paragraph; if it ends with "::" the indented literal body is content
            j = i
            while (
                j < e
                and lines[j].text.strip()
                and _indent_of(lines[j]) >= indent
                and not _DIRECTIVE_RE.match(lines[j].text)
                and not _LIST_ITEM_RE.match(lines[j].text)
                and not _COMMENT_RE.match(lines[j].text)
            ):
                j += 1
            raw = "\n".join(ln.text for ln in lines[i:j])
            if raw.rstrip().endswith("::") or raw.strip() == "::":
                k2 = j
                while k2 < e and (not lines[k2].text.strip() or _indent_of(lines[k2]) > indent):
                    k2 += 1
                mark(j, k2)
                i = k2
                continue
            i = j

    scan(0, n)
    return eligible


def _find_headings(
    lines: list[_Line], ctx: _Ctx, eligible: list[bool]
) -> list[tuple[int, int, str, tuple, int, bool]]:
    """Return heading events: (start_line_idx, char_start, title, style, end_idx, included)."""
    events = []
    i = 0
    n = len(lines)
    while i < n:
        if not eligible[i]:
            i += 1
            continue
        s = lines[i].text
        stripped = s.strip()
        # overline + title + underline
        if (
            i + 2 < n
            and _is_adornment(s)
            and eligible[i + 2]
            and lines[i + 1].text.strip()
            and not _is_adornment(lines[i + 1].text)
            and _is_adornment(lines[i + 2].text)
            and lines[i + 2].text.strip()[0] == stripped[0]
            and len(lines[i + 2].text.strip()) >= len(lines[i + 1].text.strip())
        ):
            events.append(
                (
                    i,
                    lines[i].start,
                    lines[i + 1].text.strip(),
                    ("over", stripped[0]),
                    i + 3,
                    lines[i].included,
                )
            )
            i += 3
            continue
        # title + underline
        if (
            i + 1 < n
            and stripped
            and not _is_adornment(s)
            and eligible[i + 1]
            and _is_adornment(lines[i + 1].text)
        ):
            under = lines[i + 1].text.strip()
            if len(under) >= len(stripped):
                events.append(
                    (i, lines[i].start, stripped, ("under", under[0]), i + 2, lines[i].included)
                )
                i += 2
                continue
            ctx.warn(lines[i].lineno, f"heading underline too short: {stripped!r}")
            i += 1
            continue
        # lone adornment line: transition, dropped but counted
        if _is_adornment(s) and len(stripped) >= 4:
            ctx.drop("transition", [lines[i]])
        i += 1
    return events


def parse_text(
    text: str,
    *,
    file_rel: str,
    file_dir: Path,
    mapping: dict[str, str],
    chip_roles: set[str] | None = None,
) -> ParsedDoc:
    """Parse normalized text of one corpus file (includes resolved relative to file_dir)."""
    if chip_roles is None:
        chip_roles = discover_chip_roles([text])
    ctx = _Ctx(file_rel, mapping, chip_roles)
    lines = _split_lines(text)
    expanded = _expand_includes(lines, file_dir, file_rel, ctx, 0, [])
    # pass 1 (decision 33): collect standalone substitution definition lines. Only lines
    # eligible for content count, so a definition-looking line inside a code block stays.
    pre_eligible = _compute_eligible(expanded)
    defs: dict[str, str] = {}
    def_line_idx: set[int] = set()
    for i, ln in enumerate(expanded):
        if not pre_eligible[i]:
            continue
        m = _STANDALONE_DEF_RE.match(ln.text)
        if not m:
            continue
        form = m.group(1)
        key = form[1:].split(":", 1)[0]
        rendered, untouched = render_complex_substitution(form)
        if not untouched:
            defs[key] = rendered
        ctx.stats["substitution_definitions"][key] = (
            ctx.stats["substitution_definitions"].get(key, 0) + 1
        )
        def_line_idx.add(i)
    if def_line_idx:
        expanded = [ln for i, ln in enumerate(expanded) if i not in def_line_idx]
    ctx.defs = defs
    # pass 2 happens in _Ctx.clean via ctx.defs, so a usage before its definition resolves too
    eligible = _compute_eligible(expanded)
    events = _find_headings(expanded, ctx, eligible)

    style_level: dict[tuple, int] = {}
    next_level = 1
    resolved = []
    for idx, start, title, style, end_idx, included in events:
        if style not in style_level:
            style_level[style] = next_level
            next_level += 1
        resolved.append((idx, start, title, style_level[style], end_idx, included))

    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    seen: dict[tuple[str, ...], int] = {}

    def make_section(
        start: int,
        end: int,
        body: list[_Line],
        heading_path: tuple[str, ...],
        level: int,
        title: str,
        from_include: bool = False,
    ) -> Section:
        key = heading_path
        seen[key] = seen.get(key, 0) + 1
        suffix = "" if seen[key] == 1 else f"#{seen[key]}"
        base = f"{file_rel} > {' > '.join(heading_path)}" if heading_path else file_rel
        # conditions left pending by a previous section's .. only:: (task H)
        pending = ctx.pending_only
        ctx.pending_only = []
        blocks = _BlockParser(body, ctx).parse()
        # a .. only:: whose body starts with this heading left its condition pending (task H):
        # prefix the first content block of the section that heading opens
        if pending and blocks:
            for cond in pending:
                blocks[0].text = f"[only: {cond}] {blocks[0].text}"
        # a body containing expanded include lines can extend past the next heading's
        # start (included lines carry the directive line's range): extend the end so the
        # block-in-section invariant holds (decisions 13-14)
        if body:
            end = max(end, max(ln.end for ln in body))
        return Section(
            section_id=base + suffix,
            file=file_rel,
            heading_path=heading_path,
            level=level,
            title=title,
            char_start=start,
            char_end=end,
            blocks=blocks,
            from_include=from_include,
        )

    text_length = len(text)
    if not resolved:
        sections.append(make_section(0, text_length, expanded, (), 0, ""))
    else:
        sections.append(make_section(0, resolved[0][1], expanded[: resolved[0][0]], (), 0, ""))
        for k, (idx, start, title, level, end_idx, included) in enumerate(resolved):
            clean_title = ctx.clean(title, expanded[idx].lineno)
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, clean_title))
            heading_path = tuple(t for _, t in stack)
            next_start = resolved[k + 1][1] if k + 1 < len(resolved) else text_length
            next_idx = resolved[k + 1][0] if k + 1 < len(resolved) else len(expanded)
            body = expanded[end_idx:next_idx]
            sections.append(
                make_section(start, next_start, body, heading_path, level, clean_title, included)
            )
    return ParsedDoc(
        file=file_rel,
        sections=sections,
        text_length=text_length,
        stats=ctx.stats,
        warnings=ctx.warnings,
    )


def parse_file(
    path: Path | str,
    *,
    file_rel: str,
    corpus_root: Path | str,
    mapping: dict[str, str] | None = None,
    chip_roles: set[str] | None = None,
) -> ParsedDoc:
    """Parse one corpus file. ``file_rel`` is the path relative to the corpus root."""
    path = Path(path)
    text = load_text(path)
    return parse_text(
        text,
        file_rel=file_rel,
        file_dir=path.parent,
        mapping=mapping or {},
        chip_roles=chip_roles,
    )
