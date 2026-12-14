"""fetch tests — no network: a tiny local git repo acts as the remote via a file:// URL.

file:// forces the transport protocol, so --filter=blob:none works with
uploadpack.allowFilter=true set on the remote (plain local paths ignore --filter).
The real `docsqa fetch` against https://github.com is unchanged by this fallback.
"""

import hashlib
import json
import subprocess
from pathlib import Path

from docsqa.corpus.fetch import MANIFEST_NAME, run_fetch

SPARSE = ["docs/en/get-started", "docs/en/api-guides", "docs/en/api-reference/peripherals"]


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def _make_remote(proj: Path) -> tuple[Path, str, str]:
    """Create a tiny 'remote' repo inside proj; return (remote_path, head, tag)."""
    remote = proj / "remote"
    remote.mkdir(parents=True)
    _git(remote, "init")
    _git(remote, "config", "user.email", "t@example.com")
    _git(remote, "config", "user.name", "t")
    _git(remote, "config", "uploadpack.allowFilter", "true")
    _git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
    docs = remote / "docs" / "en"
    (docs / "get-started").mkdir(parents=True)
    (docs / "api-guides").mkdir(parents=True)
    (docs / "api-reference" / "peripherals").mkdir(parents=True)
    (docs / "get-started" / "a.rst").write_text("hello a\n" * 50, encoding="utf-8")
    (docs / "api-guides" / "b.rst").write_text("hello b\n", encoding="utf-8")
    (docs / "api-reference" / "peripherals" / "c.rst").write_text("hello c\n", encoding="utf-8")
    outside = remote / "components"
    outside.mkdir()
    (outside / "outside.txt").write_text("not in sparse paths\n", encoding="utf-8")
    _git(remote, "add", ".")
    _git(remote, "commit", "-m", "init")
    head = _git(remote, "rev-parse", "HEAD").stdout.strip()
    _git(remote, "tag", "v9.9.9")
    return remote, head, "v9.9.9"


def _write_config(proj: Path, remote: Path, commit: str, tag: str = "v9.9.9") -> Path:
    cfg_dir = proj / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg = cfg_dir / "corpus.yaml"
    cfg.write_text(
        f'repo_url: file:///{remote.as_posix()}\ntag: {tag}\ncommit: "{commit}"\nsparse_paths:\n'
        + "".join(f"  - {p}\n" for p in SPARSE)
        + "license_name: Apache-2.0\nlicense_file: LICENSE\n",
        encoding="utf-8",
    )
    return cfg


def _setup(tmp_path: Path) -> tuple[Path, Path, str]:
    remote, head, tag = _make_remote(tmp_path)
    cfg = _write_config(tmp_path, remote, head, tag)
    dest = tmp_path / "corpus" / "esp-idf"
    return cfg, dest, head


def test_successful_fetch_and_manifest(tmp_path, capsys):
    cfg, dest, head = _setup(tmp_path)
    assert run_fetch(cfg, dest) == 0
    assert (dest / "docs/en/get-started/a.rst").is_file()
    assert (dest / "docs/en/api-guides/b.rst").is_file()
    # file outside the sparse folders must NOT be checked out
    assert not (dest / "components/outside.txt").exists()
    assert "fetched v9.9.9" in capsys.readouterr().out

    manifest = json.loads((dest.parent / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["repo_url"].startswith("file:///")
    assert manifest["tag"] == "v9.9.9"
    assert manifest["commit"] == head
    assert manifest["sparse_paths"] == sorted(SPARSE)
    assert manifest["license_name"] == "Apache-2.0"
    assert "fetched_at_utc" in manifest
    paths = [f["path"] for f in manifest["files"]]
    assert paths == sorted(paths), "manifest file list must be sorted"
    assert "docs/en/get-started/a.rst" in paths
    assert not any("outside" in p for p in paths)
    for entry in manifest["files"]:
        p = dest / entry["path"]
        assert p.stat().st_size == entry["size_bytes"]
        assert hashlib.sha256(p.read_bytes()).hexdigest() == entry["sha256"]


def test_manifest_deterministic_apart_from_fetch_time(tmp_path):
    # one shared remote => identical commit and repo_url in both manifests
    remote, head, tag = _make_remote(tmp_path)
    manifests = []
    for name in ("proj1", "proj2"):
        proj = tmp_path / name
        cfg = _write_config(proj, remote, head, tag)
        dest = proj / "corpus" / "esp-idf"
        assert run_fetch(cfg, dest) == 0
        m = json.loads((dest.parent / MANIFEST_NAME).read_text(encoding="utf-8"))
        m.pop("fetched_at_utc")
        manifests.append(m)
    assert manifests[0] == manifests[1]


def test_idempotent_second_run(tmp_path, capsys):
    cfg, dest, _head = _setup(tmp_path)
    assert run_fetch(cfg, dest) == 0
    manifest_path = dest.parent / MANIFEST_NAME
    first = manifest_path.read_text(encoding="utf-8")
    capsys.readouterr()
    assert run_fetch(cfg, dest) == 0
    assert "nothing to do" in capsys.readouterr().out
    assert manifest_path.read_text(encoding="utf-8") == first, "idempotent run must not rewrite"


def test_commit_mismatch_is_clean_error(tmp_path, capsys):
    remote, _head, tag = _make_remote(tmp_path)
    cfg = _write_config(tmp_path, remote, "0" * 40, tag)  # wrong pinned commit
    dest = tmp_path / "corpus" / "esp-idf"
    assert run_fetch(cfg, dest) == 1
    err = capsys.readouterr().err
    assert "does not match pinned commit" in err
    assert "Traceback" not in err
    assert not dest.exists(), "failed fetch must clean up the created folder"


def test_unknown_tag_is_clean_error(tmp_path, capsys):
    remote, head, _tag = _make_remote(tmp_path)
    cfg = _write_config(tmp_path, remote, head, tag="v0.0.0-does-not-exist")
    dest = tmp_path / "corpus" / "esp-idf"
    assert run_fetch(cfg, dest) == 1
    err = capsys.readouterr().err
    assert "git clone failed" in err
    assert "Traceback" not in err


def test_existing_mismatch_without_force_refuses(tmp_path, capsys):
    cfg, dest, _head = _setup(tmp_path)
    assert run_fetch(cfg, dest) == 0
    _git(dest, "config", "user.email", "t@example.com")
    _git(dest, "config", "user.name", "t")
    _git(dest, "commit", "--allow-empty", "-m", "move HEAD")
    capsys.readouterr()
    assert run_fetch(cfg, dest) == 1
    assert "--force" in capsys.readouterr().err


def test_force_refuses_outside_corpus(tmp_path, capsys):
    cfg, _dest, _head = _setup(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    assert run_fetch(cfg, outside, force=True) == 1
    assert (outside / "keep.txt").exists()
    assert "refusing to delete" in capsys.readouterr().err


def test_force_refetch_inside_corpus(tmp_path):
    cfg, dest, _head = _setup(tmp_path)
    dest.mkdir(parents=True)
    (dest / "junk.txt").write_text("junk", encoding="utf-8")
    assert run_fetch(cfg, dest, force=True) == 0
    assert not (dest / "junk.txt").exists()
    assert (dest / "docs/en/get-started/a.rst").is_file()


def test_git_missing_is_clean_error(tmp_path, monkeypatch, capsys):
    cfg, dest, _head = _setup(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))  # no git on PATH
    assert run_fetch(cfg, dest) == 1
    err = capsys.readouterr().err
    assert "git executable not found" in err
    assert "Traceback" not in err
