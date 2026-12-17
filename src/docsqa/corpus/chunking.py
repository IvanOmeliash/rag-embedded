"""Chunking strategies over parsed sections (Stage 2c, decisions 16-17).

Token counting (decision 17): number of matches of ``\\w+|[^\\w\\s]`` — one deterministic
approximation used everywhere (chunk limits, context budget); calibrated against the real
tokenizers in Stage 3.

Strategies: ``heading`` (one chunk per fitting section, else greedy block packing, oversized
blocks split by kind), ``heading_overlap`` (same + trailing-unit overlap within a section),
``fixed`` (heading-agnostic token windows over the flat per-file block stream).
Dedup (decision 16) is applied per strategy run, order-stable.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field

from docsqa.config import ResolvedChunking
from docsqa.corpus.rst import Block, ParsedDoc, Section

TOKEN_RE = re.compile(r"\w+|[^\w\s]")  # decision 17
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def count_tokens(text: str) -> int:
    return len(TOKEN_RE.findall(text))


def whitespace_normalize(text: str) -> str:
    return " ".join(text.split())


def chunk_id_for(
    body: str, strategy: str, file: str, char_start: int, index_in_section: int
) -> str:
    """Chunk id = hash of (normalized body, strategy, file, char_start, index_in_section).

    The location disambiguator is required: without it, two chunks that start from the
    same body (e.g. heading_overlap windows mutated after creation) collide (Stage 5
    bug: c_f6b8921c8936 twice in heading_overlap). Stable between runs for unchanged input.
    """
    key = f"{whitespace_normalize(body)}|{strategy}|{file}|{char_start}|{index_in_section}"
    return "c_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def ensure_unique_chunk_ids(chunks: list) -> None:
    """Raise ValueError listing any repeated chunk_id (ingest must fail loudly on these)."""
    seen: dict[str, int] = {}
    for c in chunks:
        seen[c.chunk_id] = seen.get(c.chunk_id, 0) + 1
    dups = sorted(k for k, v in seen.items() if v > 1)
    if dups:
        raise ValueError(f"duplicate chunk_id(s): {dups}")


def dedup_key(body: str) -> str:
    """Decision 16: sha256 of the whitespace-normalized chunk body text."""
    return hashlib.sha256(whitespace_normalize(body).encode("utf-8")).hexdigest()


@dataclass
class Chunk:
    chunk_id: str
    strategy: str
    file: str
    section_ids: list[str]
    heading_path: list[str]
    kind: str  # text | code | mixed
    index_in_section: int
    body: str
    text: str  # heading_prefix ? "A > B > C\n\n" + body : body
    tokens: int  # of text
    char_start: int
    char_end: int  # union of source ranges of contained blocks, includer coordinates
    locations: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        d = asdict(self)
        d["heading_path"] = list(self.heading_path)
        return d


def _kind_of(blocks: list[Block]) -> str:
    kinds = {b.kind for b in blocks}
    if kinds == {"code"}:
        return "code"
    if kinds <= {"paragraph", "list", "table"}:
        return "text"
    return "mixed"


def _heading_prefix_text(heading_path: tuple[str, ...], cfg: ResolvedChunking) -> str:
    if cfg.heading_prefix and heading_path:
        return " > ".join(heading_path) + "\n\n"
    return ""


def _make_chunk(
    strategy: str,
    file: str,
    section: Section,
    blocks: list[Block],
    index_in_section: int,
    body: str,
    cfg: ResolvedChunking,
) -> Chunk:
    text = _heading_prefix_text(section.heading_path, cfg) + body
    loc = {
        "file": file,
        "section_ids": [section.section_id],
        "heading_path": list(section.heading_path),
        "char_start": min(b.char_start for b in blocks),
        "char_end": max(b.char_end for b in blocks),
    }
    return Chunk(
        chunk_id=chunk_id_for(body, strategy, file, loc["char_start"], index_in_section),
        strategy=strategy,
        file=file,
        section_ids=[section.section_id],
        heading_path=list(section.heading_path),
        kind=_kind_of(blocks),
        index_in_section=index_in_section,
        body=body,
        text=text,
        tokens=count_tokens(text),
        char_start=loc["char_start"],
        char_end=loc["char_end"],
        locations=[loc],
    )


def _split_units(kind: str, text: str) -> list[str]:
    """Split a block's text into splittable units: code/table by line (row), others by
    sentence then line; a unit still too big is hard-split by words."""
    if kind in ("code", "table"):
        units = text.split("\n")
    else:
        units = []
        for sent in _SENTENCE_RE.split(text):
            units.extend(sent.split("\n"))
    out: list[str] = []
    for u in units:
        if count_tokens(u) <= 0:
            continue
        out.append(u)
    return out


def _hard_split(unit: str, max_tokens: int) -> list[str]:
    """Last resort: split one oversized unit at word boundaries (token regex spans)."""
    spans = list(TOKEN_RE.finditer(unit))
    parts = []
    for i in range(0, len(spans), max_tokens):
        win = spans[i : i + max_tokens]
        parts.append(unit[win[0].start() : win[-1].end()])
    return parts or [""]


def _pack_units(units: list[str], max_tokens: int) -> list[list[str]]:
    """Greedy packing of units into groups of at most max_tokens tokens."""
    groups: list[list[str]] = []
    cur: list[str] = []
    cur_tokens = 0
    for u in units:
        ut = count_tokens(u)
        if ut > max_tokens:
            if cur:
                groups.append(cur)
                cur, cur_tokens = [], 0
            for part in _hard_split(u, max_tokens):
                groups.append([part])
            continue
        if cur and cur_tokens + ut > max_tokens:
            groups.append(cur)
            cur, cur_tokens = [], 0
        cur.append(u)
        cur_tokens += ut
    if cur:
        groups.append(cur)
    return groups


def _chunk_section_heading(
    doc: ParsedDoc, section: Section, cfg: ResolvedChunking, stats: dict
) -> list[Chunk]:
    blocks = [b for b in section.blocks if b.text.strip()]
    if not blocks:
        stats["empty_sections"] += 1
        return []
    body = "\n\n".join(b.text for b in blocks)
    prefix = _heading_prefix_text(section.heading_path, cfg)
    if count_tokens(prefix + body) <= cfg.max_tokens:
        return [_make_chunk(cfg.strategy, doc.file, section, blocks, 0, body, cfg)]
    # greedy packing of whole blocks; oversized blocks are split into units
    chunks: list[Chunk] = []
    cur_blocks: list[Block] = []
    cur_texts: list[str] = []
    cur_tokens = count_tokens(prefix)

    def flush() -> None:
        nonlocal cur_blocks, cur_texts, cur_tokens
        if cur_blocks:
            chunks.append(
                _make_chunk(
                    cfg.strategy,
                    doc.file,
                    section,
                    cur_blocks,
                    len(chunks),
                    "\n\n".join(cur_texts),
                    cfg,
                )
            )
        cur_blocks, cur_texts, cur_tokens = [], [], count_tokens(prefix)

    for b in blocks:
        bt = count_tokens(b.text)
        if cur_blocks and cur_tokens + bt > cfg.max_tokens:
            flush()
        if bt + count_tokens(prefix) <= cfg.max_tokens:
            cur_blocks.append(b)
            cur_texts.append(b.text)
            cur_tokens += bt + 2  # separator
            continue
        # oversized block: split into units, pack greedily (may flush first)
        if cur_blocks:
            flush()
        units = _split_units(b.kind, b.text)
        for group in _pack_units(units, cfg.max_tokens - count_tokens(prefix)):
            part_text = "\n".join(group) if b.kind in ("code", "table") else " ".join(group)
            chunks.append(
                _make_chunk(cfg.strategy, doc.file, section, [b], len(chunks), part_text, cfg)
            )
    flush()
    stats["sections_split"] += 1 if len(chunks) > 1 else 0
    if cfg.strategy == "heading_overlap" and len(chunks) > 1:
        _apply_overlap(chunks, cfg, prefix)
    return chunks


def _apply_overlap(chunks: list[Chunk], cfg: ResolvedChunking, prefix: str) -> None:
    """Each chunk after the first starts with trailing whole units of the previous chunk,
    bounded by overlap_tokens; never crosses a section (chunks here are one section).
    The overlapped source range is folded into the chunk's char range (union)."""
    for i in range(1, len(chunks)):
        prev_body = chunks[i - 1].body
        units = prev_body.split("\n\n")
        taken: list[str] = []
        taken_tokens = 0
        for u in reversed(units):
            ut = count_tokens(u)
            if ut > cfg.overlap_tokens:
                # oversized unit: take its trailing lines instead
                for ln in reversed(u.split("\n")):
                    lt = count_tokens(ln)
                    if taken_tokens + lt > cfg.overlap_tokens:
                        break
                    taken.insert(0, ln)
                    taken_tokens += lt
                break
            if taken and taken_tokens + ut > cfg.overlap_tokens:
                break
            taken.insert(0, u)
            taken_tokens += ut
        if taken:
            chunks[i].body = "\n\n".join(taken) + "\n\n" + chunks[i].body
            chunks[i].text = prefix + chunks[i].body
            chunks[i].tokens = count_tokens(chunks[i].text)
            chunks[i].char_start = min(chunks[i].char_start, chunks[i - 1].char_start)
            chunks[i].char_end = max(chunks[i].char_end, chunks[i - 1].char_end)
            chunks[i].locations[0]["char_start"] = chunks[i].char_start
            chunks[i].locations[0]["char_end"] = chunks[i].char_end
            # overlap mutated the body AFTER the id was computed at creation -> recompute
            chunks[i].chunk_id = chunk_id_for(
                chunks[i].body,
                chunks[i].strategy,
                chunks[i].file,
                chunks[i].char_start,
                chunks[i].index_in_section,
            )


def _chunk_fixed(doc: ParsedDoc, cfg: ResolvedChunking, stats: dict) -> list[Chunk]:
    """Heading-agnostic token windows over the flat per-file block stream."""
    stream_parts: list[tuple[Block, Section, int]] = []  # block, section, offset in stream
    stream = ""
    for section in doc.sections:
        for b in section.blocks:
            if not b.text.strip():
                continue
            if stream:
                stream += "\n\n"
            off = len(stream)
            stream += b.text
            stream_parts.append((b, section, off))
    if not stream_parts:
        stats["empty_sections"] += 1
        return []
    spans = list(TOKEN_RE.finditer(stream))
    chunks: list[Chunk] = []
    stride = max(1, cfg.max_tokens - cfg.overlap_tokens)
    i = 0
    while i < len(spans):
        win = spans[i : i + cfg.max_tokens]
        w_start, w_end = win[0].start(), win[-1].end()
        text = stream[w_start:w_end]
        touched = [
            (b, s) for b, s, off in stream_parts if off < w_end and off + len(b.text) > w_start
        ]
        if touched:
            blocks = [b for b, _s in touched]
            first_section = touched[0][1]
            section_ids = []
            for _b, s in touched:
                if s.section_id not in section_ids:
                    section_ids.append(s.section_id)
            stats["sections_split"] += 1 if len(section_ids) > 1 else 0
            chunks.append(
                Chunk(
                    chunk_id=chunk_id_for(
                        text,
                        cfg.strategy,
                        doc.file,
                        min(b.char_start for b in blocks),
                        len(chunks),
                    ),
                    strategy=cfg.strategy,
                    file=doc.file,
                    section_ids=section_ids,
                    heading_path=list(first_section.heading_path),
                    kind=_kind_of(blocks),
                    index_in_section=len(chunks),
                    body=text,
                    text=text,
                    tokens=count_tokens(text),
                    char_start=min(b.char_start for b in blocks),
                    char_end=max(b.char_end for b in blocks),
                    locations=[
                        {
                            "file": doc.file,
                            "section_ids": section_ids,
                            "heading_path": list(first_section.heading_path),
                            "char_start": min(b.char_start for b in blocks),
                            "char_end": max(b.char_end for b in blocks),
                        }
                    ],
                )
            )
        i += stride
    return chunks


def chunk_document(doc: ParsedDoc, cfg: ResolvedChunking, stats: dict) -> list[Chunk]:
    if cfg.strategy == "fixed":
        return _chunk_fixed(doc, cfg, stats)
    chunks: list[Chunk] = []
    for section in doc.sections:
        chunks.extend(_chunk_section_heading(doc, section, cfg, stats))
    return chunks


def dedup_chunks(chunks: list[Chunk]) -> tuple[list[Chunk], dict]:
    """Decision 16: keep one canonical chunk per whitespace-normalized body; merge locations.

    Input must be in sorted (file, char_start) order so the first occurrence is canonical.
    """
    by_key: dict[str, Chunk] = {}
    out: list[Chunk] = []
    dup = 0
    for c in chunks:
        key = dedup_key(c.body)
        if key in by_key:
            canon = by_key[key]
            canon.locations.extend(c.locations)
            dup += 1
        else:
            by_key[key] = c
            out.append(c)
    stats = {
        "chunks_before_dedup": len(chunks),
        "chunks_after_dedup": len(out),
        "duplicates_merged": dup,
        "chars_before_dedup": sum(len(c.body) for c in chunks),
        "chars_after_dedup": sum(len(c.body) for c in out),
    }
    return out, stats


def chunk_corpus(docs: list[ParsedDoc], cfg: ResolvedChunking) -> tuple[list[Chunk], dict]:
    """Chunk all docs (sorted by file) and dedup if cfg.dedup. Returns (chunks, stats)."""
    stats: dict = {"empty_sections": 0, "sections_split": 0}
    all_chunks: list[Chunk] = []
    for doc in sorted(docs, key=lambda d: d.file):
        all_chunks.extend(chunk_document(doc, cfg, stats))
    stats["files"] = len(docs)
    if cfg.dedup:
        chunks, dstats = dedup_chunks(all_chunks)
        stats.update(dstats)
    else:
        chunks = all_chunks
        stats["chunks_before_dedup"] = len(chunks)
        stats["chunks_after_dedup"] = len(chunks)
        stats["duplicates_merged"] = 0
        stats["chars_before_dedup"] = sum(len(c.body) for c in chunks)
        stats["chars_after_dedup"] = stats["chars_before_dedup"]
    ensure_unique_chunk_ids(chunks)  # fail loudly on any repeated id (Stage 5 bug guard)
    stats["chunks"] = len(chunks)
    stats["chars"] = sum(len(c.body) for c in chunks)
    return chunks, stats
