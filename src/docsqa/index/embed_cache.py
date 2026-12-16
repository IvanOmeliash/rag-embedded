"""SQLite embedding cache (decision 22).

Location: data/embed_cache.sqlite (stdlib sqlite3 only).
Key: sha256(model_digest + "\\x00" + prefix + "\\x00" + text) — so a different model
digest or a different prefix (doc vs query, decision 18) never collides.
Value: the vector as little-endian float32 bytes, plus dim for sanity checks.
"""

from __future__ import annotations

import hashlib
import sqlite3
from array import array
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    model_digest TEXT NOT NULL,
    prefix TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    created_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
)
"""


def cache_key(model_digest: str, prefix: str, text: str) -> str:
    h = hashlib.sha256()
    h.update(model_digest.encode("utf-8"))
    h.update(b"\x00")
    h.update(prefix.encode("utf-8"))
    h.update(b"\x00")
    h.update(text.encode("utf-8"))
    return h.hexdigest()


class EmbedCache:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> EmbedCache:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def lookup(self, model_digest: str, prefix: str, text: str) -> list[float] | None:
        key = cache_key(model_digest, prefix, text)
        row = self._db.execute("SELECT dim, vector FROM cache WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        dim, blob = row
        vec = array("f")
        vec.frombytes(blob)
        if len(vec) != dim:
            return None
        return list(vec)

    def store(self, model_digest: str, prefix: str, text: str, vector: list[float]) -> None:
        key = cache_key(model_digest, prefix, text)
        blob = array("f", vector).tobytes()
        self._db.execute(
            "INSERT OR REPLACE INTO cache (key, model_digest, prefix, dim, vector) "
            "VALUES (?, ?, ?, ?, ?)",
            (key, model_digest, prefix, len(vector), blob),
        )
        self._db.commit()

    def size(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM cache").fetchone()[0])
