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
    (repo / "empirica").mkdir()
    hook = repo / ".git/hooks/pre-commit"
    hook.write_text(_HOOK.read_text())
    hook.chmod(0o755)
    return repo, env


def _commit(repo: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=repo, env=env, capture_output=True, text=True)


def test_an_unformatted_staged_file_is_refused_and_a_clean_one_commits(tmp_path):
    repo, env = _repo(tmp_path)
    (repo / "empirica" / "a.py").write_text("x=1\n\n\n\ny = 2\n")
    subprocess.run(["git", "add", "empirica/a.py"], cwd=repo, env=env, check=True)
    refused = _commit(repo, env)
    assert refused.returncode != 0 and "ruff-format:empirica/a.py" in refused.stderr
    (repo / "empirica" / "a.py").write_text("x = 1\n\n\ny = 2\n")
    subprocess.run(["git", "add", "empirica/a.py"], cwd=repo, env=env, check=True)
    assert _commit(repo, env).returncode == 0


def test_the_staged_copy_is_checked_not_the_working_tree(tmp_path):
    repo, env = _repo(tmp_path)
    (repo / "empirica" / "b.py").write_text("import os\n")  # F401: unused import
    subprocess.run(["git", "add", "empirica/b.py"], cwd=repo, env=env, check=True)
    (repo / "empirica" / "b.py").write_text("x = 1\n")  # fixed on disk, never staged
    refused = _commit(repo, env)
    assert refused.returncode != 0 and "ruff-check:empirica/b.py" in refused.stderr


def _stage(repo: Path, env: dict, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    subprocess.run(["git", "add", rel], cwd=repo, env=env, check=True)


def test_a_non_ascii_file_name_is_checked_not_skipped(tmp_path):
    """git quoted the name, git show failed, ruff passed the empty input, and the commit went through (1.18.3 sweep)."""
    repo, env = _repo(tmp_path)
    _stage(repo, env, "empirica/café.py", "import os\n")
    refused = _commit(repo, env)
    assert refused.returncode != 0 and "café.py" in refused.stderr


def test_a_file_outside_what_ci_lints_is_not_gated(tmp_path):
    repo, env = _repo(tmp_path)
    _stage(repo, env, "scripts/tool.py", "import os\n")  # CI and make lint check only empirica/ and tests/
    assert _commit(repo, env).returncode == 0


def test_installing_twice_never_saves_our_own_hooks_as_the_beads_ones(tmp_path):
    """A second run saved our pre-push (which mentions beads) as pre-push.beads, and it then delegated to itself."""
    repo, env = _repo(tmp_path)
    src = Path(__file__).resolve().parents[1] / "scripts/git-hooks"
    dest = repo / "scripts/git-hooks"
    dest.mkdir(parents=True)
    for name in ("install.sh", "pre-push", "pre-commit"):
        (dest / name).write_text((src / name).read_text())
    for _ in range(2):
        subprocess.run(["bash", str(dest / "install.sh")], cwd=repo, env=env, check=True, capture_output=True)
    assert not (repo / ".git/hooks/pre-push.beads").exists()
    assert not (repo / ".git/hooks/pre-commit.beads").exists()


def test_a_beads_copy_of_our_own_pre_push_is_removed(tmp_path):
    """An older installer saved our pre-push as pre-push.beads; it delegated to itself on every push."""
    repo, env = _repo(tmp_path)
    src = Path(__file__).resolve().parents[1] / "scripts/git-hooks"
    dest = repo / "scripts/git-hooks"
    dest.mkdir(parents=True)
    for name in ("install.sh", "pre-push", "pre-commit"):
        (dest / name).write_text((src / name).read_text())
    (repo / ".git/hooks/pre-push.beads").write_text((src / "pre-push").read_text())
    subprocess.run(["bash", str(dest / "install.sh")], cwd=repo, env=env, check=True, capture_output=True)
    assert not (repo / ".git/hooks/pre-push.beads").exists()
