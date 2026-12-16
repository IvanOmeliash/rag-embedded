"""Stdlib BM25 index (decision 20).

Tokenizer: lowercase, runs of word characters (``\\w+``, Unicode letters/digits plus
underscore). Identifiers containing underscores are emitted BOTH whole and split into
their parts (e.g. ``esp_deep_sleep_start`` -> ``esp_deep_sleep_start``, ``esp``,
``deep``, ``sleep``, ``start``). No stemming, no stopwords (possible experiment axes).

Scoring: classic BM25 with idf = ln(1 + (N - df + 0.5) / (df + 0.5)),
score(q, d) = sum_t idf(t) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avgdl)).
k1/b are configurable (config/default.yaml `bm25:`).

On-disk format (deterministic JSON, sort_keys=True), file data/index/bm25/<strategy>/index.json:
{
  "format": "docsqa-bm25/1",
  "k1": ..., "b": ..., "n_docs": N, "avgdl": ...,
  "doc_ids": [...],            # chunk_id per row, input order
  "doc_len": [...],            # token count per doc
  "postings": {term: [[doc_idx, tf], ...]}   # doc_idx ascending
}
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

FORMAT = "docsqa-bm25/1"
_WORD_RE = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    """Decision-20 tokenizer: lowercase runs of word chars; underscore identifiers are
    emitted whole AND as their parts."""
    tokens: list[str] = []
    for raw in _WORD_RE.findall(text.lower()):
        tokens.append(raw)
        if "_" in raw:
            tokens.extend(p for p in raw.split("_") if p)
    return tokens


class BM25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = float(k1)
        self.b = float(b)
        self.doc_ids: list[str] = []
        self.doc_len: list[int] = []
        self.avgdl: float = 0.0
        self.postings: dict[str, dict[int, int]] = {}  # term -> {doc_idx: tf}
        self.df: dict[str, int] = {}

    # -- build -------------------------------------------------------------

    @classmethod
    def build(
        cls, doc_ids: list[str], texts: list[str], k1: float = 1.5, b: float = 0.75
    ) -> BM25Index:
        if len(doc_ids) != len(texts):
            raise ValueError("doc_ids and texts must have the same length")
        idx = cls(k1=k1, b=b)
        idx.doc_ids = list(doc_ids)
        for i, text in enumerate(texts):
            toks = tokenize(text)
            idx.doc_len.append(len(toks))
            tf: dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            for term, count in tf.items():
                idx.postings.setdefault(term, {})[i] = count
        n = len(idx.doc_ids)
        idx.avgdl = (sum(idx.doc_len) / n) if n else 0.0
        idx.df = {term: len(p) for term, p in idx.postings.items()}
        return idx

    # -- scoring -----------------------------------------------------------

    def _idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        n = len(self.doc_ids)
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def score(self, query_terms: list[str], doc_idx: int) -> float:
        dl = self.doc_len[doc_idx]
        denom_norm = self.k1 * (1.0 - self.b + self.b * (dl / self.avgdl if self.avgdl else 0.0))
        total = 0.0
        for term in query_terms:
            tf = self.postings.get(term, {}).get(doc_idx, 0)
            if tf:
                total += self._idf(term) * (tf * (self.k1 + 1.0)) / (tf + denom_norm)
        return total

    def search(self, query: str, depth: int = 20) -> list[tuple[str, float]]:
        """Return up to `depth` (chunk_id, score) sorted by (-score, chunk_id)."""
        terms = tokenize(query)
        scored: list[tuple[str, float]] = []
        if terms and self.doc_ids:
            seen: set[int] = set()
            for term in set(terms):
                for doc_idx in self.postings.get(term, {}):
                    seen.add(doc_idx)
            for doc_idx in seen:
                s = self.score(terms, doc_idx)
                if s > 0.0:
                    scored.append((self.doc_ids[doc_idx], s))
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:depth]

    # -- persistence (deterministic) ----------------------------------------

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "k1": self.k1,
            "b": self.b,
            "n_docs": len(self.doc_ids),
            "avgdl": self.avgdl,
            "doc_ids": self.doc_ids,
            "doc_len": self.doc_len,
            "postings": {
                term: [[i, tf] for i, tf in sorted(p.items())]
                for term, p in sorted(self.postings.items())
            },
        }

    def save(self, path: Path | str) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path | str) -> BM25Index:
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise ValueError(f"{path}: unknown BM25 format {data.get('format')!r}")
        idx = cls(k1=data["k1"], b=data["b"])
        idx.doc_ids = list(data["doc_ids"])
        idx.doc_len = list(data["doc_len"])
        idx.avgdl = float(data["avgdl"])
        idx.postings = {t: {i: tf for i, tf in pairs} for t, pairs in data["postings"].items()}
        idx.df = {t: len(p) for t, p in idx.postings.items()}
        return idx
