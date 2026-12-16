"""Tests for the autouse network guard itself (tests/conftest.py)."""

from __future__ import annotations

import socket
import urllib.request

import pytest
from conftest import (
    NetworkBlockedError,  # tests/ has no __init__.py; pytest prepends it to sys.path
)


def test_guard_blocks_urlopen():
    with pytest.raises(NetworkBlockedError, match="no Ollama server"):
        urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=1)


def test_guard_blocks_raw_socket_connect():
    with pytest.raises(NetworkBlockedError):
        socket.create_connection(("127.0.0.1", 11434), timeout=1)
    s = socket.socket()
    try:
        with pytest.raises(NetworkBlockedError):
            s.connect(("127.0.0.1", 11434))
    finally:
        s.close()


def test_guard_does_not_block_local_files(tmp_path):
    # file I/O (SQLite, JSON) must keep working under the guard
    p = tmp_path / "x.json"
    p.write_text('{"ok": true}', encoding="utf-8")
    assert p.read_text(encoding="utf-8") == '{"ok": true}'


@pytest.mark.ollama
def test_ollama_marker_is_skipped_by_default():
    # There are currently NO tests that need a real Ollama server; this placeholder
    # proves the marker machinery works: it is skipped unless `pytest -m ollama`.
    urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=1)
