"""BM25 tests (decision 20): tokenizer, hand-computed scoring, deterministic save/load."""

import math

from docsqa.index.bm25 import FORMAT, BM25Index, tokenize


def test_tokenize_underscore_identifier_whole_and_parts():
    toks = tokenize("Call esp_deep_sleep_start now!")
    assert "esp_deep_sleep_start" in toks  # whole identifier
    for part in ("esp", "deep", "sleep", "start"):
        assert part in toks
    assert "call" in toks  # case folding
    assert "now" in toks
    assert "!" not in toks  # punctuation is not a token


def test_tokenize_runs_of_letters_digits():
    assert tokenize("UART0 @ 115200 baud") == ["uart0", "115200", "baud"]


def _hand_computed():
    # 2 docs, k1=1.5, b=0.75
    docs_ids = ["d1", "d2"]
    docs = ["apple apple banana", "apple cherry"]  # lens 3 and 2, avgdl 2.5
    idx = BM25Index.build(docs_ids, docs, k1=1.5, b=0.75)
    # df: apple=2, banana=1, cherry=1; N=2
    idf_apple = math.log(1 + (2 - 2 + 0.5) / (2 + 0.5))
    idf_banana = math.log(1 + (2 - 1 + 0.5) / (1 + 0.5))
    # query "apple banana" on d1 (dl=3): tf apple=2, banana=1
    tf_a, tf_b = 2, 1
    dl = 3
    norm = 1.5 * (1 - 0.75 + 0.75 * dl / 2.5)
    s_d1 = idf_apple * (tf_a * 2.5) / (tf_a + norm) + idf_banana * (tf_b * 2.5) / (tf_b + norm)
    # d2 (dl=2): tf apple=1, banana=0
    norm2 = 1.5 * (1 - 0.75 + 0.75 * 2 / 2.5)
    s_d2 = idf_apple * (1 * 2.5) / (1 + norm2)
    return idx, s_d1, s_d2


def test_hand_computed_scores():
    idx, s_d1, s_d2 = _hand_computed()
    assert abs(idx.score(["apple", "banana"], 0) - s_d1) < 1e-12
    assert abs(idx.score(["apple", "banana"], 1) - s_d2) < 1e-12
    hits = idx.search("apple banana", depth=10)
    assert [h[0] for h in hits] == ["d1", "d2"]  # d1 scores higher
    assert hits[0][1] > hits[1][1] > 0.0


def test_search_sorted_deterministic_tiebreak():
    idx = BM25Index.build(["b", "a"], ["same text", "same text"])
    h1 = idx.search("same", depth=20)
    h2 = idx.search("same", depth=20)
    assert h1 == h2
    assert [c for c, _ in h1] == ["a", "b"]  # equal scores -> chunk_id ascending


def test_search_depth_limit_and_empty():
    idx = BM25Index.build([f"d{i}" for i in range(30)], ["word"] * 30)
    assert len(idx.search("word", depth=20)) == 20
    assert idx.search("nonexistent-term", depth=20) == []


def test_save_load_roundtrip_deterministic(tmp_path):
    idx = BM25Index.build(["d1", "d2"], ["esp_deep_sleep_start now", "other"], k1=1.5, b=0.75)
    p = tmp_path / "index.json"
    idx.save(p)
    idx.save(p)  # overwrite must be byte-identical
    import json

    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["format"] == FORMAT
    p2 = tmp_path / "index2.json"
    idx.save(p2)
    assert p.read_bytes() == p2.read_bytes()
    loaded = BM25Index.load(p)
    assert loaded.doc_ids == idx.doc_ids
    assert loaded.search("esp_deep_sleep", 10) == idx.search("esp_deep_sleep", 10)
