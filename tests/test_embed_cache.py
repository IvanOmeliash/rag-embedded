"""EmbedCache tests (decision 22): hit/miss, prefix separates keys, persistence."""

import pytest

from docsqa.index.embed_cache import EmbedCache, cache_key


def test_miss_then_hit(tmp_path):
    with EmbedCache(tmp_path / "c.sqlite") as cache:
        assert cache.lookup("digestA", "doc: ", "hello") is None
        cache.store("digestA", "doc: ", "hello", [0.1, 0.2, 0.3])
        # vectors are stored as float32 (decision 22 compactness) -> compare approximately
        assert cache.lookup("digestA", "doc: ", "hello") == pytest.approx([0.1, 0.2, 0.3])
        assert cache.size() == 1


def test_prefix_and_digest_separate_keys(tmp_path):
    with EmbedCache(tmp_path / "c.sqlite") as cache:
        cache.store("digestA", "doc: ", "text", [1.0])
        assert cache.lookup("digestA", "query: ", "text") is None  # different prefix
        assert cache.lookup("digestB", "doc: ", "text") is None  # different digest
        assert cache.lookup("digestA", "doc: ", "text ") is None  # different text


def test_key_is_stable_sha256():
    k1 = cache_key("d", "p", "t")
    k2 = cache_key("d", "p", "t")
    assert k1 == k2 and len(k1) == 64
    assert k1 != cache_key("d", "p", "t2")


def test_persistence_across_reopen(tmp_path):
    p = tmp_path / "c.sqlite"
    with EmbedCache(p) as cache:
        cache.store("d", "", "x", [0.5] * 8)
    with EmbedCache(p) as cache2:
        assert cache2.lookup("d", "", "x") == pytest.approx([0.5] * 8)
        assert cache2.size() == 1
