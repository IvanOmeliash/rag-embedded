# Stage 2c — chunking, dedup, token counting, ingest (real numbers)

Date: 2026-12-15. Implementation: `src/docsqa/corpus/chunking.py`, `src/docsqa/corpus/ingest.py`,
config in `config/default.yaml` (`chunking` section, unknown keys rejected).

## Policies

- Token counting (decision 17): `len(re.findall(r"\w+|[^\w\s]", text))` everywhere; documented
  approximation, calibrated against real tokenizers in Stage 3.
- Presets (`STRATEGY_PRESETS` in config.py): heading 400/0, heading_overlap 400/50, fixed 256/0
  (max_tokens/overlap_tokens). Explicit config values win over the preset of the chosen strategy.
- `heading`: per section in document order; one chunk if the rendered text fits max_tokens,
  else greedy whole-block packing; oversized blocks split (code/table by line=row, paragraph/list
  by sentence then line, last resort words). Never crosses a section boundary. Empty sections
  skipped (counted). `heading_prefix=true`: chunk `text` = `"A > B > C\n\n" + body`.
- `heading_overlap`: same, plus each chunk after the first in a split section starts with
  trailing whole units (blocks, else lines of an oversized block) of the previous chunk, bounded
  by overlap_tokens; never crosses a section.
- `fixed`: per file, flat block stream (blank-line separated, no headings), token windows of
  max_tokens (stride max_tokens - overlap_tokens) via `re.finditer` spans; text taken by char
  offsets of first/last token of the window; source range = union of touched blocks' ranges.
- Dedup (decision 16): per strategy run, after chunking; key = sha256 of whitespace-normalized
  body; canonical = first in sorted (file, char_start); other occurrences merged into
  `locations`; retrieval metrics will operate on the deduplicated set; a chunk is a hit if ANY
  location overlaps a gold range.
- `chunk_id` = `"c_" + sha256(normalized body + "|" + strategy)[:12]`.
- `docsqa ingest [--chunking X] [--all]` writes `data/chunks/<strategy>/{chunks.jsonl, meta.json}`
  (JSONL, sorted keys, UTF-8, `\n`); meta has parser_version, corpus tag/commit from
  `corpus/MANIFEST.json` (clean error if missing — run `docsqa fetch`), sha256 of the resolved
  chunking config, strategy, stats. Byte-identical on re-run (verified: identical sha256 of all
  three chunks.jsonl before/after a second `docsqa ingest --all`).

## Real corpus numbers (`docsqa ingest --all`, corpus v6.1.1 @ 051e4c4e, parser 2d.1)

```
[heading]          chunks 2976 -> 2902 (merged 74), chars 2589176 -> 2532944 (dup share 2.18%), tokens 3/155/382/400, above-max 0
[heading_overlap]  chunks 2976 -> 2903 (merged 73), chars 2670865 -> 2611389 (2.20%), tokens 3/158/391/450, above-max 85 (all = max 450 = 400+50 overlap, documented exception)
[fixed]            chunks 2069 -> 2068 (merged 1),  chars 2593044 -> 2593043 (0.00%), tokens 1/256/256/256, above-max 0
kind distribution: heading text/mixed/code = 2253/553/96 approx (see chunk_report); fixed similar
sections total 2819; split into >1 chunk (heading, max 400): 307 (10.9%); empty sections skipped: 480
heading_overlap chunks carrying overlap text (index>0, body differs from heading twin): 439
fixed chunks touching >1 section: 1291/2068 (62.4%); >2 sections: 540 (26.1%)
tiny chunks (heading): <10 tokens: 1, <20: 36, <50: 327 of 2902
byte-identical re-run: sha256 of all three chunks.jsonl identical across two runs
```

## Dedup effectiveness analysis (Stage 2d, Part 1)

- Block-level duplication inside canonical `heading` chunks (parser blocks >= 100 chars
  whose normalized text occurs in >1 canonical chunk): 19,416 of 2,532,944 chars = **0.77%**.
  Fragment-level (split on blank lines): 3.02%. Both <= 5%, so decision 18 (segments) was
  NOT implemented (per the agreed threshold).
- Why chunk-level dedup is weak vs the ~987K block-level jtag duplication: two chunks containing
  the same jtag `esp32.inc` variant at different sites differ because (a) greedy packing mixes
  the included blocks with neighbouring locally-authored blocks of the section (differs per
  site) and (b) include re-indentation to the directive's indentation differs per site
  (7 spaces in one file vs 4 in another). Hypothesis confirmed by unified diff of
  c_ed757a3f4312 (configure-ft2232h-jtag.rst) vs c_719087476f75 (index.rst).

Note: chunk-level duplicated share (2.2%) is much lower than the block-level estimate (39.1%)
because chunk bodies carry heading prefixes and `[only: <chip>]` markers, so cross-variant
jtag copies no longer dedup; only exact body matches merge. The 39.1% figure counts raw
expanded characters; the chunk view is what retrieval sees.

jtag reconciliation: 24 templated include sites in 10 distinct includer files; the jtag
template `{IDF_TARGET_PATH_NAME}.inc` has 18 sites in 6 files (tips-and-quirks 5, index 4,
configure-ft2232h 3, others 1 each) × 13 chip variants = 234 expansions. Earlier "6 times" counted
distinct includer FILES; "18 sites" counts directive occurrences.

Decision-4 mechanics verified on real data: for 5 random sections (seed 0), the `fixed` chunks
whose locations overlap the section range were computed — each section is hit by 1-2 fixed chunks
(e.g. `ble-connection.rst > ... > Maximum Transmission Unit` [6479:8397] hit by c_a8df9579334d
[5316:6951] and c_164b3708fbc2 [6750:8686]).

## Known limitations

- Split parts of an oversized block all carry the whole block's char range (approximation).
- Overlap folds the previous chunk's source range into the next chunk's char range (union).
- `fixed` "sections split" stat actually counts windows spanning >1 section.
- heading_overlap chunks can reach max_tokens + overlap_tokens (450) — the 85 "above max"
  chunks are exactly this.
- Tiny chunks exist (327 chunks < 50 tokens under heading, e.g. a 3-token `:orphan:` chunk);
  not merged yet (Stage 2d report-only).
- The manifest's `fetched_at_utc` records when the manifest FILE was written; on the
  idempotent fetch path (`nothing to do`) the manifest may be regenerated, so the field
  means "manifest created at", not "corpus fetched at".
