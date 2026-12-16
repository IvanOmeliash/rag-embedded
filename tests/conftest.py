"""Test-wide guards.

1. Network guard (autouse): any real network access from a test fails loudly.
   Tests must pass in a clean clone with no Ollama server, no corpus/, no data/
   (AGENTS.md working rule). We patch urllib.request.urlopen AND the socket
   layer (socket.create_connection, socket.socket.connect/connect_ex), so both
   HTTP clients and raw TCP are blocked — including loopback, because Ollama
   itself listens on localhost:11434 and must not be reachable from tests.

   Exemptions (explicit markers, registered in pyproject.toml):
   - @pytest.mark.ollama   — needs a real Ollama server; SKIPPED by default,
                           runs only with `pytest -m ollama`.
   - @pytest.mark.localhttp — uses a test-controlled stdlib HTTP server on
                           127.0.0.1 (tests/test_llm.py); not Ollama.

   What the guard does NOT cover: subprocesses (e.g. the `git` binary in
   tests/test_fetch.py talking to a file:// remote) — those are separate
   processes with their own sockets and are unaffected by monkeypatching this
   process. Chroma's persistent client is in-process (local files, no socket).
"""

from __future__ import annotations

import socket
import urllib.request

import pytest


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to make a real network call."""


def _blocked(*args, **kwargs):
    raise NetworkBlockedError(
        "test attempted a real network call — tests must run with no Ollama server "
        "and no network (see AGENTS.md working rules). If this test genuinely needs "
        "Ollama, mark it @pytest.mark.ollama (runs only with `pytest -m ollama`); "
        "if it needs a test-controlled loopback HTTP stub, mark it @pytest.mark.localhttp."
    )


@pytest.fixture(autouse=True)
def _no_network_unless_marked(monkeypatch, request):
    if request.node.get_closest_marker("ollama") or request.node.get_closest_marker("localhttp"):
        yield
        return
    monkeypatch.setattr(urllib.request, "urlopen", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    yield


def pytest_collection_modifyitems(config, items):
    """Skip @pytest.mark.ollama tests unless the run selects them (`-m ollama`)."""
    markexpr = config.getoption("markexpr") or ""  # `-m` dest is "markexpr"
    if markexpr.strip() == "ollama":
        return
    skip_ollama = pytest.mark.skip(reason="needs a real Ollama server; run with `pytest -m ollama`")
    for item in items:
        if "ollama" in item.keywords:
            item.add_marker(skip_ollama)
