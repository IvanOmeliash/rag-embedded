# Stage 2b — simple RST parser: policies, numbers, known limitations

Date: 2026-12-15. Implementation: `src/docsqa/corpus/rst.py` + `src/docsqa/corpus/inline.py`
(stdlib only, Python 3.10+). Corpus: ESP-IDF v6.1.1 sparse checkout (197 .rst under the 3
sparse folders; 69 .inc reached via include expansion only).

## Policies (decisions 13-14)

- `load_text()` is the only file reader: UTF-8 decode, CRLF/CR -> LF. All offsets index that
  normalized text (decision 14); manifest sha256 stays over raw bytes.
- Sections: a heading (underline-only or overline+underline) starts a section whose range is
  its OWN body: from the start of the heading line (overline included) to the start of the
  next heading of ANY level, or EOF. Text before the first heading is a section with empty
  heading_path. Levels = order of first appearance of each adornment style, one shared stack
  across expanded includes. `section_id = file > h1 > h2 ...`, duplicates get `#2`, `#3`.
- `.. include::` is expanded inline at parse time (decision 13): included lines are re-indented
  to the directive's indentation, `:start-after:`/`:end-before:` slice the included text (after
  the first line containing the start marker, up to the first line containing the end marker),
  and every included line carries the char range of the include directive line in the includer.
  Templated targets (`{IDF_TARGET_PATH_NAME}.inc`) expand to every existing variant, each
  preceded by a `[only: <chip>]` marker line. Recursion depth limit 5; a cycle is a warning, not
  a crash. Orphan .inc files are never parsed standalone.
- `.. only:: <cond>` bodies are kept and the first block is prefixed `[only: <cond>]`.
- `{IDF_TARGET_NAME}` -> "ESP32-series chip" (decision 12). All other `{IDF_TARGET_*}` keys map
  via `config/target_substitutions.yaml` to neutral `[KEY]` placeholders (71 keys, proposed
  for review); unmapped keys would be left as-is and counted (currently: none). Complex
  `{KEY:...}` substitutions are left as-is and counted (54 occurrences).
- Chip roles derived from the data (not hardcoded): `:esp32:` etc. found in the corpus are
  esp32, esp32c2, esp32c3, esp32h2, esp32p4, esp32s2, esp32s3 (59 occurrences). They render as
  `[only: <chip>] text` (backtick form) or `[only: <chip>]` (bare label form).
- Inline markup stripped to plain text: roles/links keep visible text (except
  `link_to_translation`, dropped), literals lose backticks, emphasis dropped; identifiers,
  config keys, numbers kept. Code blocks stay VERBATIM (no substitutions inside).
- Admonitions (note/warning/...) keep their body, parsed recursively, label prefixed to the
  first block ("Note: ...").
- Blocks: paragraph | list (one block per top-level list, "- item" lines, nesting indented)
  | table (grid / simple / list-table, one line per row, cells joined " | ") | code
  (code-block/code/sourcecode/literal `::`, verbatim, lang kept).
- Dropped but counted in `stats["dropped"]` (kind -> [occurrences, chars]): comments, targets,
  transitions, toctree, figure/image, include-build-file (172, build-generated), literalinclude,
  index/meta, substitution defs, unknown directives.
- Malformed constructs never crash: fallback to paragraph + warning (file:line: reason).

## Real-corpus numbers (scripts/parse_report.py, scripts/check_parse_invariants.py)

```
parsed 197 files, 2853 sections, 9503 blocks
all invariants hold: 0 violations
blocks by kind: {'paragraph': 6830, 'list': 1352, 'code': 985, 'table': 336}
source chars: 3106584, chars kept in blocks: 2583002, coverage: 0.831
coverage per folder: api-guides 0.805, api-reference 0.825, get-started 1.527
  (get-started > 1.0 because start-project.rst is included by 3 files — included text is
   counted as kept in each includer while source chars count the includer file only)
top dropped kinds: target 619/19322 chars, comment 341/34190, figure 177/30745,
  include-build-file 172/8670, directive:list 115/116392, toctree 57/11845,
  directive:highlight 46, directive:wavedrom 30, directive:mermaid 21, ...
includes expanded: 38 sites; include options: start-after 23, end-before 20
substitutions: IDF_TARGET_NAME 754 -> 'ESP32-series chip'; 71 other keys -> '[KEY]';
  complex {IDF_TARGET_*:...} left as-is: 54; unmapped: none
chip roles: esp32, esp32c2, esp32c3, esp32h2, esp32p4, esp32s2, esp32s3
warnings: 56 total, all "heading underline too short" false positives from code/log lines
  (e.g. 'void app_main(void) {' followed by a short dash line inside a code block)
10 lowest-coverage files are index.rst toctree stubs (0.000-0.072), as expected
```

Range sanity (seed 0): 5 random sections' `text[char_start:char_end][:200]` start exactly at the
heading line and cover the body; blocks from included files have range == the include
directive line (e.g. `[901:938]` = `.. include:: eim-gui-activate-env.rst`).

## Known limitations

- "heading underline too short" warnings are false positives from code/log lines followed by
  dash runs inside code blocks; they do not split sections (the line stays a paragraph/code).
- Sections whose heading comes from an include share the directive line's range
  (`from_include=True`); they can coincide with the including section's range. This is the
  designed consequence of decision 13 and matters for gold-source overlap (decision 4).
- Substitution inside prose can read awkwardly ("ESP32-series chip chip features ...").
- Admonition label prefixes the first block even when it is a list ("Note: - ...").
- Figure captions are dropped with the figure; `.. list::` directive bodies render as lists.
- Coverage counts block TEXT chars, so include-heavy files can exceed 1.0.
