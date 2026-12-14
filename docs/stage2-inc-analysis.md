# Stage 2a — `.inc` file analysis (feeds the include-handling design decision)

Date: 2026-12-15. All commands run against `corpus/esp-idf` (ESP-IDF v6.1.1 @
051e4c4eb20346e043cdd47bc388fde75ff8af63) under `docs/en/{get-started,api-guides,api-reference/peripherals}`.
Counts computed with throwaway Python scripts over the 197 `.rst` + 69 `.inc` files.

## a. The 69 `.inc` files: sizes, includers, include options

- 36 plain `.. include::` sites total (in .rst and .inc). **21 of 36 use options:
  `:start-after:` 21x, `:end-before:` 20x** (no `:literal:`/`:code:`).
- Mapping each site to its target(s), expanding `{IDF_TARGET_PATH_NAME}.inc` templates to all
  matching per-chip files: **68 of 69 `.inc` files are included; 1 true orphan**
  (`api-guides/tools/idf-tools-notes.inc`).
- Largest .inc files: `api-reference/peripherals/spi_flash/auto_suspend.inc` (8940 B),
  `api-guides/jtag-debugging/esp32s31.inc` (4945 B), `api-guides/jtag-debugging/esp32p4.inc`
  (4884 B), `api-reference/peripherals/gpio/esp32.inc` (4704 B),
  `api-reference/peripherals/gpio/esp32s31.inc` (4630 B).

## b. Includers per `.inc`

Distribution over the 68 included .inc files: **once = 55, twice = 0, 3+ = 13**.
The 13 "3+" files are the per-chip JTAG files `api-guides/jtag-debugging/espXX.inc`, each
included by the **same 6 includers** (via `.. include:: {IDF_TARGET_PATH_NAME}.inc`):
`configure-builtin-jtag.rst`, `configure-ft2232h-jtag.rst`, `configure-other-jtag.rst`,
`index.rst`, `tips-and-quirks.rst`, `using-debugger.rst`.
Top 5 most-included (all 6x, same includers): `jtag-debugging/esp32.inc`, `esp32c2.inc`,
`esp32c3.inc`, `esp32c5.inc`, `esp32c6.inc`.

## c. `.inc` content features (69 files)

| feature | files |
|---|---|
| tables (list-table or grid) | 53 |
| code blocks | 26 |
| `{IDF_TARGET_*}` substitutions | 13 |
| RST headings | 2 |
| `.. only::` | 0 |

Heading examples (only 2 files have headings):
`api-reference/peripherals/spi_flash/auto_suspend.inc:4` — `Flash Auto Suspend Feature`
(underline `---`, subsection at :55 with `^^^`); `.../xip_from_psram.inc:4` —
`Executing Code from PSRAM` (subsection at :11).

## d. Where the include directive sits (4 examples)

1. Directly under a heading, with `:start-after:` — `get-started/start-project.rst:66`:
   ```
   Normal Operation
   ~~~~~~~~~~~~~~~~
   When flashing, you will see the output log similar to the following:
   .. include:: {IDF_TARGET_PATH_NAME}_output_log.inc
      :start-after: output_log
   ```
2. Inside a list item (indented) — `api-guides/jtag-debugging/configure-ft2232h-jtag.rst:21`:
   ```
   * Verify if {IDF_TARGET_NAME} pins used for JTAG communication ...:
       .. include:: {IDF_TARGET_PATH_NAME}.inc
           :start-after: jtag-pins
           :end-before: ---
   ```
3. Inside an `.. only::` block — `api-guides/low-power-mode/low-power-mode-wifi.rst:18`:
   ```
   .. only:: not esp32c61 and not esp32s31
     .. include:: ../sleep-current/{IDF_TARGET_PATH_NAME}_summary.inc
   ```
4. Inside an `.. only::` block — `api-reference/peripherals/spi_flash/spi_flash_concurrency.rst:120`:
   ```
   .. only:: SOC_SPI_MEM_SUPPORT_AUTO_SUSPEND
      .. include:: auto_suspend.inc
   ```
   (also `api-reference/peripherals/gpio.rst:9` under heading `GPIO Summary` with
   `:start-after: gpio-summary` / `:end-before: ---`)

## e. Sizes and orphans

- Total `.inc`: **153 882 B (150.3 KB)** vs total `.rst`: **3 179 182 B (3104.7 KB)** → .inc is
  **4.6%** of source text.
- Orphan .inc files (no includer even after template expansion): **1**
  (`api-guides/tools/idf-tools-notes.inc`).

## f. Nested includes

**0** `.inc` files contain `.. include::` lines.

## Options comparison (evidence-based; NO choice made)

| | A: index each .inc standalone | B: expand inline with source map | C: ignore .inc |
|---|---|---|---|
| What happens to duplicate text | The 13 jtag per-chip .inc files (~4–5 KB each) are near-identical chip variants; standalone indexing keeps all 13 (plus 55 single-includer files) as separate docs — ~150 KB (4.6%) added, jtag content duplicated 13x | Included text is duplicated per includer only when one .inc has several includers: only the 13 jtag files (6 includers each, but all via the same template — one expansion per chip or one canonical chip avoids 6x duplication); 55 files have exactly 1 includer → no duplication. 21/36 sites use start-after/end-before, so expansion must honor those markers | No duplication; 150.3 KB (4.6%) of text lost |
| Effect on gold_sources / char ranges (decision 4) | gold_sources are (file, heading path); only 2 .inc files have headings, so most .inc content has NO heading path — gold sections inside .inc can't be expressed as (includer file, heading path); char ranges would live in .inc coordinates, breaking the overlap rule unless .inc files are treated as first-class source files | Every expanded section carries the includer's (file, heading path); char ranges stay in the includer's own coordinates and the included text maps to the include directive's line range — decision 4 works unchanged | 36 include sites become empty; questions whose gold lives only in .inc (JTAG pin tables, sleep-current tables, GPIO summary, flash auto-suspend section, boot output log) become unanswerable-from-corpus |
| Implementation complexity | Low: treat .inc as documents like .rst; but heading-path attribution is missing for 67/69 files and per-chip duplication inflates the index | Medium: recursive inline expansion (no nesting here: 0 nested includes), start-after/end-before marker extraction, source map (chunk → includer file + directive line range), {IDF_TARGET_PATH_NAME} resolution policy (one chip vs all chips) | Trivial |

Key numbers for the decision: 69 .inc = 4.6% of bytes; 53 with tables, 26 with code blocks,
2 with their own headings (full sections: flash auto-suspend, XIP-from-PSRAM); 68/69 are
referenced by exactly the 36 plain include sites; 21 sites slice the .inc with
start-after/end-before markers.
