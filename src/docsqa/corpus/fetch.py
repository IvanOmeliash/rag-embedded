"""`docsqa fetch` — restore the pinned ESP-IDF corpus into corpus/ (decision 10).

Shallow, blob-filtered, sparse cone-mode clone at the pinned tag, with HEAD verified
against the pinned commit from config/corpus.yaml. Writes MANIFEST.json next to dest.
Expected failures print a short message to stderr and exit 1 — no tracebacks.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from docsqa.config import CorpusConfig, load_corpus_config

MANIFEST_NAME = "MANIFEST.json"
MAX_WINDOWS_PATH = 260


def _run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run without shell=True; non-zero exits are returned, not raised."""
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _rmtree(path: Path) -> None:
    """rmtree that also removes git's read-only pack files (Windows)."""

    def _onerror(func, p, _exc_info):
        import os
        import stat

        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onerror=_onerror)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_existing(dest: Path, cfg: CorpusConfig) -> tuple[bool, str]:
    """Return (matches, reason) for an already-existing dest."""
    if not (dest / ".git").is_dir():
        return False, f"{dest} exists and is not a git repository"
    head = _run(["git", "-C", str(dest), "rev-parse", "HEAD"])
    if head.returncode != 0:
        return False, f"cannot read HEAD of {dest}: {head.stderr.strip()}"
    if head.stdout.strip() != cfg.commit:
        return False, f"HEAD is {head.stdout.strip()}, expected pinned {cfg.commit}"
    sparse = _run(["git", "-C", str(dest), "sparse-checkout", "list"])
    listed = sorted(sparse.stdout.split())
    if listed != sorted(cfg.sparse_paths):
        return False, f"sparse paths are {listed}, expected {sorted(cfg.sparse_paths)}"
    return True, "ok"


def _build_manifest(dest: Path, cfg: CorpusConfig) -> dict:
    files = []
    for sparse in cfg.sparse_paths:
        base = dest / sparse
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if p.is_file():
                files.append(
                    {
                        "path": p.relative_to(dest).as_posix(),
                        "size_bytes": p.stat().st_size,
                        "sha256": _sha256(p),
                    }
                )
    files.sort(key=lambda e: e["path"])
    return {
        "repo_url": cfg.repo_url,
        "tag": cfg.tag,
        "commit": cfg.commit,
        "sparse_paths": sorted(cfg.sparse_paths),
        "license_name": cfg.license_name,
        "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": files,
    }


def _check_long_paths(dest: Path) -> None:
    """Warn when checked-out paths exceed the legacy Windows limit and longpaths is off."""
    max_len = 0
    for p in dest.rglob("*"):
        if p.is_file() and ".git" not in p.parts:
            max_len = max(max_len, len(str(p)))
    if max_len > MAX_WINDOWS_PATH:
        lp = _run(["git", "-C", str(dest), "config", "--get", "core.longpaths"])
        state = lp.stdout.strip() if lp.returncode == 0 else "unset"
        print(
            f"warning: longest checked-out path is {max_len} chars (>{MAX_WINDOWS_PATH}) and "
            f"core.longpaths={state}; enable Git long paths if git operations fail",
            file=sys.stderr,
        )


def run_fetch(config_path: Path | str, dest: Path | str, force: bool = False) -> int:
    """Fetch the pinned corpus. Returns a process exit code (0 ok, 1 expected failure)."""
    config_path = Path(config_path)
    try:
        cfg = load_corpus_config(config_path)
    except Exception as exc:
        _err(f"cannot load {config_path}: {exc}")
        return 1
    corpus_root = (config_path.resolve().parent.parent / "corpus").resolve()
    dest = Path(dest)
    if not dest.is_absolute():
        dest = Path.cwd() / dest
    dest = dest.resolve()

    try:
        if dest.exists():
            matches, reason = _check_existing(dest, cfg)
            if matches:
                manifest_path = dest.parent / MANIFEST_NAME
                if not manifest_path.exists():
                    manifest_path.write_text(
                        json.dumps(_build_manifest(dest, cfg), indent=2, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    print(
                        f"{dest} already at {cfg.tag} ({cfg.commit}); nothing to do; "
                        f"manifest written: {manifest_path}"
                    )
                else:
                    print(f"{dest} already at {cfg.tag} ({cfg.commit}); nothing to do")
                return 0
            if not force:
                _err(f"{dest} exists but does not match corpus config ({reason}); use --force")
                return 1
            try:
                dest.relative_to(corpus_root)
            except ValueError:
                _err(f"refusing to delete {dest}: --force may only delete inside {corpus_root}")
                return 1
            _rmtree(dest)

        dest.parent.mkdir(parents=True, exist_ok=True)
        created = not dest.exists()
        clone = _run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                cfg.tag,
                "--filter=blob:none",
                "--sparse",
                cfg.repo_url,
                str(dest),
            ]
        )
        if clone.returncode != 0:
            _err(f"git clone failed: {(clone.stderr or clone.stdout).strip()}")
            if created and dest.exists():
                _rmtree(dest)
            return 1
        sparse = _run(["git", "-C", str(dest), "sparse-checkout", "set", *cfg.sparse_paths])
        if sparse.returncode != 0:
            _err(f"git sparse-checkout set failed: {sparse.stderr.strip()}")
            if created:
                _rmtree(dest)
            return 1
        head = _run(["git", "-C", str(dest), "rev-parse", "HEAD"])
        fetched = head.stdout.strip() if head.returncode == 0 else "?"
        if fetched != cfg.commit:
            _err(
                f"fetched HEAD {fetched} does not match pinned commit {cfg.commit} "
                f"(tag {cfg.tag} may have moved upstream)"
            )
            if created:
                _rmtree(dest)
            return 1
    except FileNotFoundError:
        _err("git executable not found on PATH")
        return 1

    _check_long_paths(dest)
    manifest = _build_manifest(dest, cfg)
    manifest_path = dest.parent / MANIFEST_NAME
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"fetched {cfg.tag} ({cfg.commit}) into {dest}: {len(manifest['files'])} files")
    print(f"manifest written: {manifest_path}")
    return 0
