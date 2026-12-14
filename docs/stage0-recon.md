# Stage 0 — corpus reconnaissance (ESP-IDF docs)

Date: 2026-12-15. All commands run in `C:\rag-embedded` (Git Bash paths shown as `/c/rag-embedded`). All outputs below are raw command output (trimmed where long).

## 1. Environment check

```
$ python --version
Python 3.13.1
$ git --version
git version 2.50.1.windows.1
$ ollama --version
ollama version is 0.40.14
$ ollama list
NAME                       ID              SIZE      MODIFIED
qwen3:4b                   359d7dd4bcda    2.5 GB    7 minutes ago
qwen2.5:7b                 845dbda0ea48    4.7 GB    3 weeks ago
bge-m3:latest              790764642607    1.2 GB    3 weeks ago
nomic-embed-text:latest    0a109f422b47    274 MB    6 weeks ago
qwen2.5:3b                 357c53fb659c    1.9 GB    6 weeks ago
```

Model presence: **qwen3:4b present, bge-m3 (latest) present, nomic-embed-text (latest) present.** Nothing was pulled.

## 2. Corpus tag selection

```
$ git ls-remote --tags --refs https://github.com/espressif/esp-idf.git   # 198 tag refs
$ grep -E 'refs/tags/v[0-9]+\.[0-9]+\.[0-9]+$' ... | sort -V | tail -10
v5.5.1
v5.5.2
v5.5.3
v5.5.4
v5.5.5
v5.5.6
v6.0.1
v6.0.2
v6.0.3
v6.1.1
```

101 plain `vX.Y.Z` tags exist; pre-release names (beta/rc/dev, e.g. `v3.1-beta1`, `v2.0-rc1`, `v3.0-dev`) were excluded by the regex. The 10 newest final releases are listed above.

```
$ git ls-remote ... | grep 'v6.1.1'
28569fea03f8059256af6cf37d2651b030382c06	refs/tags/v6.1.1
```

`v6.1.1` is an annotated tag: tag object `28569fea03f8059256af6cf37d2651b030382c06`, peeled commit **`051e4c4eb20346e043cdd47bc388fde75ff8af63`** (verified after clone: `git rev-parse 'v6.1.1^{}'` -> `051e4c4e...`, `git log -1` -> `051e4c4e... (grafted, HEAD, tag: v6.1.1) change(version): Update version to 6.1.1`).

**Proposed pinned tag: `v6.1.1` @ commit `051e4c4eb20346e043cdd47bc388fde75ff8af63`.**

## 3. Sparse shallow fetch

```
$ git clone --depth 1 --branch v6.1.1 --filter=blob:none --sparse \
    https://github.com/espressif/esp-idf.git corpus/esp-idf
$ cd corpus/esp-idf && git sparse-checkout set \
    docs/en/get-started docs/en/api-guides docs/en/api-reference/peripherals
$ git rev-parse HEAD
051e4c4eb20346e043cdd47bc388fde75ff8af63
$ git sparse-checkout list
docs/en/api-guides
docs/en/api-reference/peripherals
docs/en/get-started
$ du -sh --exclude=.git .     # 4.3M   (working tree incl. root files)
$ du -sh .git                 # 4.9M
```

Checkout disk size: **4.3 MB** (excl. .git). HEAD commit: `051e4c4eb20346e043cdd47bc388fde75ff8af63` (tag v6.1.1). `corpus/` is gitignored: `git check-ignore -v corpus/esp-idf` -> `.gitignore:2:corpus/ corpus/esp-idf`.

## 4. License

Only one license file at repo root: `LICENSE` (no COPYING/PATENTS). First lines:

```
                                 Apache License
                           Version 2.0, January 2004
                        http://www.apache.org/licenses/
...
```

No `SPDX-License-Identifier` anywhere in the sparse checkout. `docs/en/COPYRIGHT.rst:9`: "All original source code in this repository is Copyright (C) 2015-2023 Espressif Systems. This source code is licensed under the Apache License 2.0 as described in the file LICENSE."

**License name: Apache License 2.0.**

## 5. Corpus statistics (197 .rst in the 3 folders; computed with a throwaway Python script over `docs/en`)

```
=== .rst files per folder ===
get-started: 13
api-guides: 119
api-reference/peripherals: 65
TOTAL: 197
=== total size: 3104.7 KB (3179182 bytes) ===
```

File types in the 3 folders: `197 rst`, `69 inc`, `1 txt` (`api-guides/SYSVIEW_FreeRTOS.txt`).

10 largest files (KB):
```
111.5  api-guides/build-system.rst
 84.9  api-reference/peripherals/mcpwm.rst
 84.0  api-reference/peripherals/i2s.rst
 70.1  api-guides/wifi-driver/overview.rst
 58.0  api-guides/esp-wifi-mesh.rst
 57.0  api-reference/peripherals/isp.rst
 54.9  api-reference/peripherals/rmt.rst
 50.8  api-guides/wifi-driver/wifi-performance-and-power-save.rst
 48.0  api-guides/esp-ble-audio/ble-audio-architecture-iso.rst
 46.1  api-reference/peripherals/spi_master.rst
```

10 smallest non-empty files (bytes):
```
198  api-guides/bt-architecture/index.rst
226  api-guides/general-notes.rst
226  api-guides/tools/index.rst
269  api-guides/classic-bt/index.rst
279  api-guides/wifi-driver/index.rst
447  api-guides/code-quality/index.rst
614  get-started/eim-gui-activate-env.rst
647  api-guides/inc/linux-host-requirements.rst
720  api-guides/low-power-mode/index.rst
871  api-reference/peripherals/parlio/index.rst
```

Code blocks and tables (regex heuristics over .rst):
```
files with code blocks ('.. code*::' incl. language arg, or literal '::'): 119 / 197
files with .. list-table::/.. table:: : 60
files with grid tables (+---+): 23
files with simple-table markers (=== ===): 0
files with ANY table marker: 73
```

## 6. Sphinx pitfalls

### 6a. `.. include::` / `.. include-build-file::`

Resolution script (targets resolved relative to the including file; `{IDF_TARGET_PATH_NAME}`/`{IDF_TARGET_NAME}` expanded to any existing per-chip variant):

```
=== include targets per folder ===
  ('api-guides', 'include', 'exists'): 24
  ('api-guides', 'include-build-file', 'MISSING'): 3
  ('api-reference/peripherals', 'include', 'exists'): 4
  ('api-reference/peripherals', 'include-build-file', 'MISSING'): 167
  ('get-started', 'include', 'exists'): 8
  ('get-started', 'include-build-file', 'MISSING'): 2
```

- **All 36 plain `.. include::` targets resolve INSIDE the three sparse folders and exist on disk. 0 point outside.** Example targets: `{IDF_TARGET_PATH_NAME}.inc` (18x, per-chip files exist, e.g. `api-guides/jtag-debugging/esp32.inc`), `inc/linux-host-requirements.rst`, `start-project.rst`, `../sleep-current/{IDF_TARGET_PATH_NAME}_summary.inc` (3x — still inside api-guides).
- **All 172 `.. include-build-file::` targets are MISSING on disk** (167 in peripherals, 3 in api-guides, 2 in get-started). They are build-generated (e.g. `uart.rst:442: .. include-build-file:: inc/uart.inc`; `api-reference/peripherals/inc/` does not exist in sources). 57 of 65 peripherals .rst files use them.

### 6b. Doxygen directives

```
$ grep -rE '^\s*\.\. doxygen[a-z]+::' get-started api-guides api-reference/peripherals | wc -l
0
```

**Zero doxygen directives in the sources.** The only 14 lines mentioning "doxygen" are openocd doc URLs inside `api-guides/jtag-debugging/*.inc`. In v6.1.1 the API reference content (function signatures etc.) is generated into the `.inc` files at docs-build time and pulled in via `include-build-file`; it is NOT in the git sources.

### 6c. Chip-conditional content

```
.. only:: lines: 763 in 101 files; :esp32X: roles: 59; {IDF_TARGET_*} substitutions: 988
```

Examples:
```
get-started/establish-serial-connection.rst:6:  .. only:: not SOC_USB_OTG_SUPPORTED and not SOC_USB_SERIAL_JTAG_SUPPORTED
get-started/index.rst:18:  .. only:: esp32
api-guides/coexist.rst:262:  :esp32: - To ensure better communication performance of Wi-Fi and Bluetooth ...
api-guides/external-ram.rst:223:  :esp32s3: - Although {IDF_TARGET_NAME} has hardware support for DMA ...
api-reference/peripherals/uart.rst:13:  The {IDF_TARGET_NAME} chip has {IDF_TARGET_SOC_UART_HP_NUM} UART controllers ...
api-reference/peripherals/temp_sensor.rst:9:  The {IDF_TARGET_NAME} has a built-in sensor ...
```

### 6d. Most frequent directives and roles (all .rst in the 3 folders)

Top 15 `.. directive::`:
```
763  .. only::
542  .. code-block::
476  .. note::
200  .. list-table::
180  .. code::
172  .. include-build-file::
169  .. figure::
117  .. list::
 55  .. toctree::
 46  .. highlight::
 36  .. warning::
 36  .. include::
 29  .. important::
 29  .. wavedrom::
 21  .. mermaid::
```

Top 10 `:role:` names:
```
1770  :ref:`
1411  :func:`
 850  :member:`
 463  :type:`
 375  :doc:`
 303  :example:`
 232  :macro:`
 179  :link_to_translation:`
 117  :enumerator:`
 101  :math:`
```

## 7. Feasibility verdict — deliberately simple RST parser (headings, paragraphs, lists, tables, code blocks; everything else dropped)

What would be lost or distorted:

- **API Reference sections in peripherals are empty in the sources.** 57/65 peripherals .rst files end with `.. include-build-file:: inc/*.inc` and all 167 peripherals targets (of 172 total across the 3 folders) are build-generated (missing). Example: `uart.rst` "API Reference" section = 3 include-build-file lines only. **Decisive problem for golden-set questions: API function signatures do NOT exist in the source tree at all in v6.1.1** (doxygen directives: 0). Questions whose gold answer is a function signature/parameter list cannot be grounded in this corpus unless we later run a docs build to obtain the generated .inc files.
- **Chip-conditional content**: 763 `.. only::` lines in 101 files and 988 `{IDF_TARGET_*}` substitutions. A simple parser either drops the `only::` bodies (loses chip-specific text) or keeps all bodies (merged all-chips superset) and leaves `{IDF_TARGET_NAME}` literal (distorted). Either choice distorts ~a few % of lines; not fatal for prose questions.
- **Includes are NOT broken by the sparse checkout**: all 36 `.. include::` targets exist inside the 3 folders. The missing 172 targets are build-generated, not sparse-checkout casualties — widening sparse paths would not fix them.
- Everything else dropped by the simple parser (figure/wavedrom/mermaid/highlight/toctree, :ref:/:func: roles as inline markup) is mostly navigational or diagram content: roles degrade to plain text, acceptable for retrieval; figures lose images (no images in scope anyway).
- Code blocks (119/197 files) and tables (73/197 files) are kept by the parser, so code samples and list-tables survive.

**Recommendation (not a decision):**
- (b) **Keep the sparse paths as is** — includes are intact (36/36 inside, 0 outside). Widening sparse paths would not recover any content, because the 172 missing `include-build-file` targets are generated at docs-build time, not stored in the repo.
- Accept that peripherals "API Reference" sections are empty in the raw corpus; golden questions should target prose (concepts, configuration, behavior) in get-started/api-guides and the prose parts of peripherals, OR we add a docs-build step later to materialize the generated .inc files (bigger scope, needs doxygen/breathe + full repo).
- Parser policy to decide at Stage 2: substitute `{IDF_TARGET_NAME}` with a placeholder (e.g. "ESP32") and keep all `.. only::` bodies (all-chips superset).

## Recommendations

1. Pin tag **v6.1.1** @ commit `051e4c4eb20346e043cdd47bc388fde75ff8af63` (Apache-2.0 licensed).
2. Keep sparse checkout of exactly the three folders; it breaks zero `.. include::`.
3. Treat `.. include-build-file::` as empty (build-generated); do not expect API signatures in the raw corpus.
4. Simple RST parser is feasible for prose/code/table questions; plan `{IDF_TARGET_*}` substitution and all-chips `.. only::` policy at Stage 2.

## Open questions for the user

1. Confirm pin `v6.1.1` (vs. an older LTS like v5.5.x)?
2. Golden-set scope: prose-only (no API signatures) OK, or should we later add a docs build to get the generated .inc files?
3. `{IDF_TARGET_NAME}` substitution policy: replace with a fixed chip (which one?) or a placeholder token?
4. `.. only::` policy: keep all bodies (all-chips superset) or drop chip-specific bodies?
