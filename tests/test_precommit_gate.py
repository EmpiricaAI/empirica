"""The pre-commit gate (goal 65b6f560, 2026-12-10): ruff and format run on what is STAGED, so a command chain that loses a
check's exit status (';', a pipe through tail) can no longer carry an unformatted or lint-failing file into a commit."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_HOOK = Path(__file__).resolve().parents[1] / "scripts/git-hooks/pre-commit"


def _ruff_dir() -> str:
    beside = Path(sys.executable).parent / "ruff"
    found = str(beside) if beside.exists() else shutil.which("ruff")
    if not found:
        pytest.fail("ruff is a dev dependency and must be installed for this test")
    return str(Path(found).parent)


def _repo(tmp_path: Path) -> tuple[Path, dict]:
    repo = tmp_path / "r"
    repo.mkdir()
    env = {
        "PATH": f"{_ruff_dir()}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        "EMPIRICA_PRECOMMIT_PYRIGHT": "0",
    }
    run = lambda *a: subprocess.run(a, cwd=repo, env=env, check=True, capture_output=True)  # noqa: E731
    run("git", "init", "-q")
    run("git", "config", "user.email", "t@example.invalid")
    run("git", "config", "user.name", "t")
    hook = repo / ".git/hooks/pre-commit"
    hook.write_text(_HOOK.read_text())
    hook.chmod(0o755)
    return repo, env


def _commit(repo: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=repo, env=env, capture_output=True, text=True)


def test_an_unformatted_staged_file_is_refused_and_a_clean_one_commits(tmp_path):
    repo, env = _repo(tmp_path)
    (repo / "a.py").write_text("x=1\n\n\n\ny = 2\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, env=env, check=True)
    refused = _commit(repo, env)
    assert refused.returncode != 0 and "ruff-format:a.py" in refused.stderr
    (repo / "a.py").write_text("x = 1\n\n\ny = 2\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, env=env, check=True)
    assert _commit(repo, env).returncode == 0


def test_the_staged_copy_is_checked_not_the_working_tree(tmp_path):
    repo, env = _repo(tmp_path)
    (repo / "b.py").write_text("import os\n")  # F401: unused import
    subprocess.run(["git", "add", "b.py"], cwd=repo, env=env, check=True)
    (repo / "b.py").write_text("x = 1\n")  # fixed on disk, never staged
    refused = _commit(repo, env)
    assert refused.returncode != 0 and "ruff-check:b.py" in refused.stderr
