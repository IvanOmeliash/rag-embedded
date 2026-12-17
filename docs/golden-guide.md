# Golden set authoring guide (Stage 4)

The golden set lives in `eval/golden/dev.yaml` and `eval/golden/test.yaml`
(decision 23): one YAML file per split, each a plain list of question mappings.
The split is determined by the file, not by a field. Validate at any time with
`docsqa golden check` (add `--strict` to make quota and leakage failures hard
errors). Char ranges are never stored in the YAML; resolve them on demand with
`docsqa golden show "<section_id>"`.

## The three question types

- **factual** — exactly one gold section answers it. Use for what-is, single
  config values, single how-to steps.
- **multi** — needs at least 2 gold sources from at least 2 distinct headings
  (e.g. a comparison, or a how-to that spans "concept" + "procedure" + "config").
- **unanswerable** — the corpus does not contain the answer. Must be plausible
  and in-domain, and provably absent (see below). Empty `gold_sources`, at least
  one `absence_terms`.

## Writing questions

Write every question **in your own words**. Never copy a section heading into
the question (`docsqa golden check` warns when the question contains a full gold
heading or is >60% token-identical to one). Aim for a mix of:

- how-to ("how do I ..."),
- what-is ("what does ... do"),
- config values ("which Kconfig option / default value ..."),
- troubleshooting ("why does ... fail / what does this error mean"),
- comparison ("what is the difference between ...").

Avoid questions whose only correct answer depends on chip-specific templated
values that the parser rendered as `[KEY]` placeholders — the neutral
substitution (decision 12) makes those answers ambiguous by design.

## Picking gold_sources, and when to use `multi`

`gold_sources` are `section_id` strings **exactly as the parser produces them**
(decision 14): `docs/en/.../uart.rst > UART > Set Communication Pins`. Find
candidates with:

```
docsqa golden sample --n 5 --seed 0                 # stratified sample, full text
docsqa golden find "deep sleep"                     # locate candidate sections
docsqa golden show "docs/en/.../uart.rst > UART"     # full text + char range
```

Pick the section(s) whose own body actually contains the answer. Use `multi`
only when the answer genuinely spans several headings; the validator requires
at least 2 sources from 2 distinct headings.

## Writing must_include

`must_include` is a list of **synonym groups**: a group matches if ANY variant
appears (normalized) in the concatenated gold-section text. Contain only
**language-independent** items: identifiers, function names, config keys, numbers,
English technical terms. Ukrainian questions therefore use English terms in
`must_include`. Examples:

```yaml
must_include:
  - ["uart_set_pin", "uart_set_pins"]   # either spelling is fine
  - ["CONFIG_ESP_CONSOLE_UART_NUM"]
  - ["115200"]
```

`docsqa golden check --strict` errors if some group has no variant in the gold
text. Leave the list empty for unanswerable questions.

## Writing unanswerable questions

Good candidates (decision 11): exact function signatures and parameters (they
live in build-generated `.inc` files that are not in the corpus), features or
chips not supported by the pinned tag, anything else plausibly asked but absent.
The question must still be plausible and in-domain.

**Prove absence** before adding: run `docsqa golden find "<term>"` for each
candidate term; it must report `0 occurrences in N sections`. Put every
checked term into `absence_terms` — `check --strict` re-runs the absence check
over the whole normalized corpus and errors if any term is found.

## reference_answer

1-3 sentences, in the question's own language, technical terms (function names,
config keys) in English. It is the human reference for judging answers, not a
retrieval target — do not paste large doc excerpts.

## dev/test discipline (decisions 24-25)

- The gold sections of dev and test must be **disjoint** — `check` errors if one
  section appears in both. When sampling for one split, use
  `--exclude-used` (with `--split dev|test`) to skip sections already used and
  files already touched by the other split.
- Both splits need both languages and the type quotas (>= 5 unanswerable,
  >= 5 multi each); totals target 80-100 questions at about 55/45 dev/test.
- The test split is sacred (decision 25): the eval runner refuses
  `--split test` unless `--final` is given and the config id is in
  `eval/final_configs.yaml`; every test run is logged to `runs/test_runs.log`.

## Worked examples (FICTITIOUS — do not store these; ids g000 are reserved as examples)

```yaml
# factual, English
- id: g000
  question: "Which GPIO pins can the UART0 console be routed to on an ESP32-series chip, and how is the routing configured?"
  lang: en
  type: factual
  gold_sources: ["docs/en/api-reference/peripherals/uart.rst > UART > Set Communication Pins"]  # fictitious example id
  must_include:
    - ["uart_set_pin", "uart_set_pins"]
    - ["GPIO_NUM_1", "GPIO1"]
  reference_answer: "Call uart_set_pin() with the UART port and the desired TX/RX GPIO numbers; the section lists the allowed pins."
  absence_terms: []
```

```yaml
# multi, Ukrainian
- id: g000
  question: "Яка різниця між deep sleep і light sleep за енергоспоживанням і поведінкою після прокидання?"
  lang: uk
  type: multi
  gold_sources:
    - "docs/en/api-guides/deep-sleep.rst > Deep Sleep > ..."        # fictitious example ids
    - "docs/en/api-guides/light-sleep.rst > Light Sleep > ..."
  must_include:
    - ["esp_deep_sleep_start"]
    - ["esp_light_sleep_start"]
    - ["RTC peripherals", "RTC Периферія"]
  reference_answer: "Deep sleep вимикає більшість доменів і зберігає стан у RTC пам'яті, light sleep зберігає RAM і частину периферії; deep sleep дає менше споживання."
```

```yaml
# unanswerable, English
- id: g000
  question: "What is the exact C signature and parameter list of esp_deep_sleep_start()?"
  lang: en
  type: unanswerable
  gold_sources: []
  must_include: []
  reference_answer: "Not in the corpus: API signatures live in build-generated .inc files (decision 11)."
  absence_terms: ["esp_deep_sleep_start(", "void esp_deep_sleep_start"]
```

(Reminder: verify each `absence_terms` entry with `docsqa golden find "<term>"`
— it must report 0 occurrences — before committing the question.)
