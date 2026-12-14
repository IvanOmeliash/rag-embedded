"""run_meta tests: clean repo, dirty repo, not a repo, git missing. Uses temporary git repos."""

import subprocess
from pathlib import Path

from docsqa.run_meta import git_head


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _make_repo(tmp_path: Path) -> str:
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "test")
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "init")
    out = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def test_clean_repo(tmp_path):
    head = _make_repo(tmp_path)
    assert git_head(tmp_path) == head


def test_dirty_repo(tmp_path):
    head = _make_repo(tmp_path)
    (tmp_path / "untracked.txt").write_text("dirty", encoding="utf-8")
    assert git_head(tmp_path) == f"{head}-dirty"


def test_not_a_repo(tmp_path):
    assert git_head(tmp_path) == "unknown"


def test_git_missing(tmp_path, monkeypatch):
    _make_repo(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))  # no git on PATH anymore
    assert git_head(tmp_path) == "unknown"
