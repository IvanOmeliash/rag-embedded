"""Run metadata: git commit hash plus a dirty flag (decision 1).

Runs never create commits; runs/ is gitignored.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def _git(args: list[str], cwd: Path | None) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def git_head(repo: Path | str | None = None) -> str:
    """Return ``<hash>`` or ``<hash>-dirty`` per decision 1.

    Returns ``"unknown"`` when git is missing or the directory is not a git repo.
    """
    cwd = Path(repo) if repo is not None else None
    try:
        head = _git(["rev-parse", "HEAD"], cwd)
        status = _git(["status", "--porcelain"], cwd)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head}-dirty" if status else head


# TODO: extend run metadata to also record the Ollama version, model digests
# (`ollama show`) and a config copy — see memory-bank/techContext.md
# ("Every run records: ..."). Comes with llm.py in a later stage.
