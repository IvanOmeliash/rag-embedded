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
parsed 197 files, 2819 sections, 9546 blocks
all invariants hold: 0 violations
blocks by kind: {'paragraph': 6839, 'list': 1375, 'code': 985, 'table': 347}
source chars: 3106584, chars kept in blocks: 2584739, coverage: 0.832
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
warnings: 0 (after the heading-eligibility fix below)
10 lowest-coverage files are index.rst toctree stubs, as expected
```

Heading detection runs on an eligibility mask (`_compute_eligible`): lines inside
code/literal bodies, list items, tables, comments and non-`only`/admonition directive
bodies can never be headings. Before this fix, 56 "underline too short" warnings fired on
code/log lines (e.g. a boot-log line followed by `...`), and 34 phantom sections were
silently created inside code blocks (2819 vs 2853 sections after the fix). Regression test:
`tests/fixtures/rst/code_trap.rst`.

Range sanity (seed 0): 5 random sections' `text[char_start:char_end][:200]` start exactly at the
heading line and cover the body; blocks from included files have range == the include
directive line (e.g. `[901:938]` = `.. include:: eim-gui-activate-env.rst`).

## Stage 2c additions (Part A)

- Decision 15 implemented: complex `{KEY:default="v", chipA="x", ...}` forms render with ALL
  values as `v (default; chipA: x; chipB: y)`; override labels kept verbatim (incl. comma
  groups like `esp32s2, esp32s3`); placeholder values ("Not Updated!", "[NEEDS TO BE
  UPDATED]") dropped; all-placeholder forms left untouched and counted. Real corpus:
  53 rendered, 1 left as-is.
- list-table cells: leading `.. centered::` (and any `.. name::`) residue stripped. Corpus-wide
  noise scan of all 9546 block texts afterwards: 0 leftover `.. name::` lines; 161 leftover
  role fragments (mostly figure options `:align:`/`:alt:`/`:scale:` leaking from dropped
  figure bodies inside list items, plus `:header-rows:`/`:widths:` from list-table options,
  `:example:`, `:idf:`); 229 leftover `{...}` fragments (mostly `{COMPONENT_TARGET}` etc.
  inside VERBATIM code blocks — expected — plus `%{r}` log formats and 1 unsubstituted
  `{IDF_TARGET_NAME}` inside a note). Reported only, not fixed (per task scope).
- `PARSER_VERSION = "2d.1"` in `src/docsqa/corpus/rst.py` (bumped from 2c.1 in Stage 2d),
  written into every ingest `meta.json`.

## Stage 2d parser fixes (PARSER_VERSION 2c.1 -> 2d.1)

- Admonition text on the directive line (`.. note:: inline text`) is now cleaned like any
  other text (previously roles like `:idf:` leaked raw).
- Role regexes allow a space between role name and backtick (`:example: `path`` form).
- A directive nested inside a list item (figure, list-table, code-block, ...) now ends the
  list and is parsed as its own block — previously its lines leaked into the list item text
  (figure options `:alt:`/`:align:`/... and list-table options `:header-rows:` etc.).
- Noise scan after fix (all block texts): 0 leftover `.. name::` lines (was 0), option-leaks
  0 (was folded into role-fragment count), role fragments 161 -> 79, brace fragments 235
  (151 of them inside verbatim code blocks, by design). Blocks: 9723, sections: 2819,
  invariants: 0 violations.

## Stage 2e parser fixes (PARSER_VERSION 2d.1 -> 2e.1)

Four real-output defects found via `docsqa golden sample` / `golden show`, fixed in
`src/docsqa/corpus/inline.py` (+ `config/target_substitutions.yaml`, `chunking.py`):

1. **Domain-role prefix leak.** `:cpp:func:`name`` rendered as `:cppname` because the
   role regex matched only the inner `:func:` part. Corpus inventory of
   `:domain:role:`...`` forms: 3115 total (func 1406, member 850, type 464, macro 232,
   enumerator 118, ref 21, class 13, enum 6, struct 5). Role regexes now consume an
   optional `:domain:` prefix; `~` shows only the last target component (docutils
   semantics), `!` keeps the full target, explicit-title `` :role:`text <tgt>`_ `` keeps
   the visible title (run before plain-link stripping so the backticked part is not
   eaten first), and a restricted fallback strips malformed backtick-less
   `:cpp:member:target` (2 occurrences, twai.rst). Post-fix corpus scan (non-code
   blocks): 0 glued `:cppfoo` leaks, 0 `:cpp:...:` colon leftovers. Zero `~`/`!`/
   explicit-title forms exist in this corpus tag; covered by unit tests.
2. **Unmapped target key.** `SIMPLE_SUB_RE`/`COMPLEX_SUB_RE` used `[A-Z_]*`, which
   excludes digits and lowercase — so `{IDF_TARGET_SOC_HP_I2C_NUM}` (i2c.rst:11) and 13
   other keys (`IDF_TARGET_DAC_CH_1/2`, `I2S_NUM`, `I2S_STD_TDM`,
   `I3C_INTERNAL_PULLUP_PIN`, `JTAG_PIN_Dneg/Dpos`, `SPI2_IOMUX_PIN_*`) never matched
   and never appeared in the unmapped-key discovery either (same regex). Regexes now use
   `\w*`; all 14 keys added to `config/target_substitutions.yaml` (85 keys total).
   Remaining `{...}` fragments in non-code blocks are all non-IDF_TARGET CMake vars
   (`{CONFIG_XTAL_FREQ}` 8, `{IDF_TOOLS_PATH}` 6, `{out}` 4, `{var_name}` 3, `{host}` 2,
   `{func_name}` 2, `{rx}` 2, `{tx}` 2, `{COMPONENT_DIR}`, `{PROJECT_NAME}`,
   `{COMPONENT_LIB}`, `{IDF_GITHUB_ASSETS}`, `{arctanh}`, `{x}` — 1 each) — out of scope.
3. **"ESP32-series chip chip"** from source `{IDF_TARGET_NAME} chip`: 40 occurrences
   in block texts (plus 1 "chip chips"). Fixed by collapsing exactly the placeholder +
   "chip(s)" pattern at substitution time via a sentinel, so literal text is never
   touched. Post-fix: 0 remaining.
4. **Dangling reference markers** (`[1]_`, `team_`, `` `network_provisioning`_ ``):
   219 in block texts (96 in non-code after earlier fixes). Named references `word_` /
   `[X]_` and backticked `` `name`_ `` now keep the visible text and drop the trailing
   underscore. Post-fix non-code scan: 1 remaining — `[IDF_TARGET_CFG_PREFIX]_` inside
   a reference name (deep-sleep-stub.rst); left as-is: ambiguous form, visible text kept.

Chunk-id collision fix (Stage 5 task C): `heading_overlap` mutated chunk bodies in
`_apply_overlap` AFTER the id was computed from the pre-overlap body, so two chunks
from the same base shared `c_f6b8921c8936` (both from i2s.rst; recomputing the id from
either row's final body gives different hashes — the earlier "same text" explanation was
wrong). `chunk_id_for` now hashes (normalized body, strategy, file, char_start,
index_in_section) and is recomputed after overlap; `chunk_corpus` fails loudly on any
duplicate id; `docsqa index` rejects duplicate-id chunks.jsonl and verifies the Chroma
collection count equals the row count. Post-fix ingest: heading 2896, heading_overlap
2897 (was 2903 rows/2902 ids), fixed 2052 — all unique, byte-identical reruns.

**Section-id stability check (2d.1 -> 2e.1): 2 of 2819 section_ids changed**, both
because a heading TITLE contained a defect-1 role: `... > Preconditions of Using
:cppesp_wifi_80211_tx()` -> `... > Preconditions of Using esp_wifi_80211_tx()`
(wifi-vendor-features.rst) and `... > About the :cppSPI_FLASH_MMAP_FLAG_BLOCKS_WRITE
flag` -> `... About the SPI_FLASH_MMAP_FLAG_BLOCKS_WRITE flag` (spi_flash/index.rst).
All other 2817 ids identical. No golden question references the two changed ids
(eval/golden/*.yaml is empty).

Re-ingest stats (2e.1): heading 2970 -> 2896 chunks (74 dedup merged), heading_overlap
2970 -> 2897 (73), fixed 2052 -> 2052 (0); byte-identical rerun verified by sha256.
Changed chunk texts vs 2d.1: heading 999/2896, heading_overlap 1018/2897, fixed
1292/2052 — these are the new embeddings per embedder (cache is text-keyed): ~11.6/5.3 min
(bge-m3/nomic) for heading, ~11.8/5.4 for heading_overlap, ~15.0/6.9 for fixed at the
measured Stage 3 rates. Indexes are NOT rebuilt automatically; new collections are
named `...__p2e.1`.

## Known limitations

- "heading underline too short" warnings are false positives from code/log lines followed by
  dash runs inside code blocks; they do not split sections (the line stays a paragraph/code).
- Sections whose heading comes from an include share the directive line's range
  (`from_include=True`); they can coincide with the including section's range. This is the
  designed consequence of decision 13 and matters for gold-source overlap (decision 4).
- Admonition label prefixes the first block even when it is a list ("Note: - ...").
- Figure captions are dropped with the figure; `.. list::` directive bodies render as lists.
- Coverage counts block TEXT chars, so include-heavy files can exceed 1.0.
