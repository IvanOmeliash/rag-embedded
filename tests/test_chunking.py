"""Chunking + ingest tests (no corpus, no network)."""

import json
from pathlib import Path

from docsqa.config import ChunkingConfig, resolve_chunking
from docsqa.corpus.chunking import chunk_corpus, count_tokens
from docsqa.corpus.ingest import run_ingest
from docsqa.corpus.rst import parse_file


def make_doc(tmp_path: Path, name: str, text: str):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return parse_file(p, file_rel=name, corpus_root=tmp_path, mapping={})


def cfg(strategy: str, **kw) -> object:
    base = {"strategy": strategy}
    base.update(kw)
    return resolve_chunking(ChunkingConfig(**base))


SMALL = """Title
=====

Short body text.

Second
------

Another short body.
"""

BIG = (
    """Big
===

"""
    + "\n\n".join(f"Paragraph number {i} with some words to fill tokens." for i in range(30))
    + """

Other
-----

Other section body here.
"""
)

CODE_BIG = (
    """Code
====

.. code-block:: c

"""
    + "\n".join(f"    int var_{i} = {i};" for i in range(40))
    + "\n"
)

TABLE_BIG = (
    """Table
=====

.. list-table::

"""
    + "\n".join(f"   * - cell {i} alpha\n     - cell {i} beta" for i in range(40))
    + "\n"
)


def test_heading_fits_one_chunk():
    doc = make_doc(Path("/tmp/never"), "a.rst", SMALL) if False else None
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", SMALL)
        chunks, stats = chunk_corpus([doc], cfg("heading", max_tokens=400))
        assert len(chunks) == 2  # two sections, each fits
        assert chunks[0].text.startswith("Title\n\n")
        assert chunks[0].kind == "text"
        assert chunks[0].section_ids == [chunks[0].section_ids[0]]
        assert stats["empty_sections"] == 1  # empty preamble


def test_heading_split_respects_max_tokens_and_sections():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", BIG)
        c = cfg("heading", max_tokens=25)
        chunks, stats = chunk_corpus([doc], c)
        assert stats["sections_split"] >= 1
        for ch in chunks:
            assert ch.tokens <= 25 + count_tokens(ch.text.split("\n\n")[0]) + 2  # prefix slack
            assert len(ch.section_ids) == 1  # never crosses a section
        # section order preserved
        assert chunks[0].section_ids[0].endswith("> Big") or "Big" in chunks[0].section_ids[0]
        assert any("Other" in sid for ch in chunks for sid in ch.section_ids)


def test_oversized_code_split_by_lines():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", CODE_BIG)
        chunks, _ = chunk_corpus([doc], cfg("heading", max_tokens=15))
        assert len(chunks) > 1
        assert all(c.kind == "code" for c in chunks)
        # line-boundary split: each chunk body is whole lines
        for c in chunks:
            assert all(ln.strip().startswith("int var_") for ln in c.body.split("\n") if ln.strip())


def test_oversized_table_split_by_rows():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", TABLE_BIG)
        chunks, _ = chunk_corpus([doc], cfg("heading", max_tokens=20))
        assert len(chunks) > 1
        assert all(c.kind in ("text", "mixed") for c in chunks)  # table is not "code"
        for c in chunks:
            assert "cell" in c.body


def test_heading_overlap_present_and_bounded():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", BIG)
        c = cfg("heading_overlap", max_tokens=25, overlap_tokens=12)
        chunks, _ = chunk_corpus([doc], c)
        assert len(chunks) > 2
        prev_units = chunks[0].body.split("\n\n")
        nxt = chunks[1].body
        # some trailing unit of chunk 0 starts chunk 1
        overlap_unit = next(u for u in reversed(prev_units) if nxt.startswith(u))
        assert count_tokens(overlap_unit) <= 12  # bounded by overlap_tokens


def test_fixed_windows_exact_max_tokens():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", BIG)
        chunks, _ = chunk_corpus([doc], cfg("fixed", max_tokens=10, overlap_tokens=0))
        assert len(chunks) > 1
        for c in chunks[:-1]:
            assert c.tokens == 10
        assert chunks[-1].tokens <= 10
        # headings NOT inserted in fixed
        assert "Big\n\n" not in chunks[0].text or not chunks[0].text.startswith("Big")


def test_range_invariants():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", BIG + "\n" + CODE_BIG)
        for strat in ("heading", "heading_overlap", "fixed"):
            chunks, _ = chunk_corpus([doc], cfg(strat, max_tokens=20))
            for c in chunks:
                assert 0 <= c.char_start <= c.char_end <= doc.text_length
                assert c.tokens == count_tokens(c.text)


def test_heading_prefix_on_off():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = make_doc(Path(td), "a.rst", SMALL)
        on, _ = chunk_corpus([doc], cfg("heading", max_tokens=400, heading_prefix=True))
        off, _ = chunk_corpus([doc], cfg("heading", max_tokens=400, heading_prefix=False))
        assert on[0].text.startswith("Title\n\n")
        assert off[0].text == off[0].body


def test_dedup_merges_and_locations():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        body = "Identical body text for dedup."
        d1 = make_doc(Path(td), "a.rst", f"S\n===\n\n{body}\n")
        d2 = make_doc(Path(td), "b.rst", f"S\n===\n\n{body}  \n")  # whitespace differs
        chunks, stats = chunk_corpus([d1, d2], cfg("heading", max_tokens=100, dedup=True))
        assert stats["chunks_before_dedup"] == 2  # one non-empty section per file
        merged = [c for c in chunks if c.body == body]
        assert len(merged) == 1
        assert len(merged[0].locations) == 2
        loc_files = sorted(loc["file"] for loc in merged[0].locations)
        assert loc_files == ["a.rst", "b.rst"]  # canonical = first sorted (file, char_start)


def test_dedup_off_keeps_both():
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        body = "Identical body text for dedup."
        d1 = make_doc(Path(td), "a.rst", f"S\n===\n\n{body}\n")
        d2 = make_doc(Path(td), "b.rst", f"S\n===\n\n{body}\n")
        chunks, stats = chunk_corpus([d1, d2], cfg("heading", max_tokens=100, dedup=False))
        assert stats["duplicates_merged"] == 0
        assert all(len(c.locations) == 1 for c in chunks)


# --------------------------------------------------------------------------- ingest


def _make_project(tmp_path: Path, with_manifest: bool = True) -> Path:
    proj = tmp_path / "proj"
    (proj / "config").mkdir(parents=True)
    (proj / "config" / "corpus.yaml").write_text(
        "repo_url: https://example.com/x.git\n"
        'tag: v1.0.0\ncommit: "abc123"\nsparse_paths:\n  - docs/en\n'
        "license_name: Apache-2.0\nlicense_file: LICENSE\n",
        encoding="utf-8",
    )
    (proj / "config" / "default.yaml").write_text(
        "llm: {model: qwen3:4b, think: false}\n"
        "embedder: bge-m3\n"
        "embedders: {bge-m3: {doc_prefix: '', query_prefix: '', batch_size: 32}}\n"
        "chunking: {strategy: heading, heading_prefix: true, dedup: true}\n"
        "retriever: vector\nretrieval_depth: 20\ncontext_budget_tokens: 2048\nseed: 42\n",
        encoding="utf-8",
    )
    (proj / "config" / "target_substitutions.yaml").write_text("mapping: {}\n", encoding="utf-8")
    docs = proj / "corpus" / "esp-idf" / "docs" / "en"
    docs.mkdir(parents=True)
    (proj / "corpus" / "esp-idf" / ".git").mkdir()
    (docs / "one.rst").write_text("One\n===\n\nBody one.\n", encoding="utf-8")
    (docs / "two.rst").write_text("Two\n===\n\nBody two.\n", encoding="utf-8")
    if with_manifest:
        (proj / "corpus" / "MANIFEST.json").write_text(
            json.dumps({"repo_url": "x", "tag": "v1.0.0", "commit": "abc123", "files": []}),
            encoding="utf-8",
        )
    return proj


def test_ingest_byte_identical_rerun(tmp_path, capsys):
    proj = _make_project(tmp_path)
    rc1 = run_ingest(
        corpus_config_path=proj / "config" / "corpus.yaml",
        default_config_path=proj / "config" / "default.yaml",
        substitutions_path=proj / "config" / "target_substitutions.yaml",
        out_root=proj / "data" / "chunks",
        corpus_root=proj / "corpus" / "esp-idf",
        strategies=["heading"],
    )
    assert rc1 == 0
    first = (proj / "data" / "chunks" / "heading" / "chunks.jsonl").read_bytes()
    meta1 = json.loads((proj / "data" / "chunks" / "heading" / "meta.json").read_text())
    from docsqa.corpus.rst import PARSER_VERSION

    assert meta1["parser_version"] == PARSER_VERSION
    assert meta1["corpus"]["commit"] == "abc123"
    rc2 = run_ingest(
        corpus_config_path=proj / "config" / "corpus.yaml",
        default_config_path=proj / "config" / "default.yaml",
        substitutions_path=proj / "config" / "target_substitutions.yaml",
        out_root=proj / "data" / "chunks",
        corpus_root=proj / "corpus" / "esp-idf",
        strategies=["heading"],
    )
    assert rc2 == 0
    second = (proj / "data" / "chunks" / "heading" / "chunks.jsonl").read_bytes()
    assert first == second, "ingest must be byte-identical on re-run"
    # chunks.jsonl is valid JSONL with sorted keys
    for ln in first.decode("utf-8").splitlines():
        obj = json.loads(ln)
        assert list(obj) == sorted(obj)


def test_ingest_missing_manifest_clean_error(tmp_path, capsys):
    proj = _make_project(tmp_path, with_manifest=False)
    rc = run_ingest(
        corpus_config_path=proj / "config" / "corpus.yaml",
        default_config_path=proj / "config" / "default.yaml",
        substitutions_path=proj / "config" / "target_substitutions.yaml",
        out_root=proj / "data" / "chunks",
        corpus_root=proj / "corpus" / "esp-idf",
        strategies=["heading"],
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "docsqa fetch" in err
    assert "Traceback" not in err


def test_overlap_chunks_get_unique_ids(tmp_path):
    """Regression (Stage 5): heading_overlap mutates chunk bodies after id creation; ids
    must still be unique. A big section splits into several chunks, overlap applied."""
    from docsqa.corpus.chunking import ensure_unique_chunk_ids

    paras = "\n\n".join(
        f"Paragraph number {i} with some words to make it long enough." for i in range(40)
    )
    doc = make_doc(tmp_path, "big.rst", f"Big\n===\n\n{paras}\n")
    chunks, stats = chunk_corpus([doc], cfg("heading_overlap", max_tokens=60, overlap_tokens=20))
    assert len(chunks) > 1
    ids = [c.chunk_id for c in chunks]
    assert len(set(ids)) == len(ids)  # no collisions
    ensure_unique_chunk_ids(chunks)  # does not raise
    # and the ids match the final (post-overlap) bodies
    from docsqa.corpus.chunking import chunk_id_for

    for c in chunks:
        assert c.chunk_id == chunk_id_for(
            c.body, c.strategy, c.file, c.char_start, c.index_in_section
        )


def test_ensure_unique_chunk_ids_raises_on_duplicate():
    from docsqa.corpus.chunking import ensure_unique_chunk_ids

    doc = make_doc(Path("/tmp"), "x.rst", SMALL)  # only need two chunk-like objects
    c1 = next(iter(chunk_corpus([doc], cfg("heading"))[0]))
    next(iter(chunk_corpus([doc], cfg("heading"))[0]))

    class Fake:
        chunk_id = c1.chunk_id

    import pytest

    with pytest.raises(ValueError, match="duplicate chunk_id"):
        ensure_unique_chunk_ids([c1, Fake()])


def test_run_index_fails_loudly_on_duplicate_ids(tmp_path, capsys):
    from docsqa.index.build import run_index
    from docsqa.index.embedder import FakeEmbedder

    strat_dir = tmp_path / "chunks" / "heading"
    strat_dir.mkdir(parents=True)
    row = {
        "chunk_id": "c_dup",
        "file": "f.rst",
        "heading_path": ["H"],
        "body": "b",
        "text": "H\n\nb",
    }
    (strat_dir / "chunks.jsonl").write_text(
        json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8"
    )
    (strat_dir / "meta.json").write_text(json.dumps({"parser_version": "2e.1"}), encoding="utf-8")
    (tmp_path / "MANIFEST.json").write_text(
        json.dumps({"repo_url": "x", "tag": "t", "commit": "c"})
    )
    rc = run_index(
        "bge-m3",
        "heading",
        default_config_path=Path("config/default.yaml"),
        chunks_root=tmp_path / "chunks",
        out_root=tmp_path / "index",
        cache_path=tmp_path / "c.sqlite",
        manifest_path=tmp_path / "MANIFEST.json",
        embedder=FakeEmbedder(dim=8),
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "duplicate chunk_id" in err and "Traceback" not in err
