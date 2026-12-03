"""The pre-push hook's suite gate (goal a433e9fd): refuses untracked Python, uncommitted changes, a pushed commit that is not
HEAD, and a failing suite; skips the suite for tag-only pushes and EMPIRICA_PREPUSH_SUITE=0.

Each case runs the tracked hook in a scratch repository with ruff and pyright off PATH, and the suite command replaced by
`true` or `false`, so no test here runs the real suite or touches this checkout.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "scripts" / "git-hooks" / "pre-push"
ZERO = "0" * 40


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "develop")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / "empirica").mkdir()
    (r / "tests").mkdir()
    (r / "README.md").write_text("x\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def _push(repo, suite="true", lref="refs/heads/develop", sha=None, extra_env=None):
    sha = sha or _git(repo, "rev-parse", "HEAD")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(repo.parent), "EMPIRICA_PREPUSH_SUITE_CMD": suite}
    env.update(extra_env or {})
    stdin = f"{lref} {sha} {lref} {ZERO}\n"
    return subprocess.run(
        ["sh", str(HOOK), "origin", "url"], cwd=repo, input=stdin, capture_output=True, text=True, env=env
    )


@pytest.fixture(autouse=True)
def _needs_git():
    if not shutil.which("git", path="/usr/bin:/bin"):
        pytest.skip("git not in /usr/bin or /bin")


def test_a_clean_push_with_a_green_suite_passes(repo):
    r = _push(repo, suite="true")
    assert r.returncode == 0, r.stderr
    assert "suite green" in r.stderr


def test_a_failing_suite_aborts_the_push(repo):
    r = _push(repo, suite="false")
    assert r.returncode == 1 and "the suite failed" in r.stderr


def test_an_untracked_python_file_aborts_the_push(repo):
    (repo / "tests" / "test_new.py").write_text("def test_x():\n    pass\n")
    r = _push(repo)
    assert r.returncode == 1 and "untracked Python files" in r.stderr and "tests/test_new.py" in r.stderr


def test_uncommitted_changes_abort_the_push(repo):
    (repo / "README.md").write_text("changed\n")
    r = _push(repo)
    assert r.returncode == 1 and "uncommitted changes" in r.stderr


def test_an_untracked_non_python_file_does_not_block(repo):
    (repo / "notes.txt").write_text("scratch\n")
    assert _push(repo).returncode == 0


def test_pushing_a_commit_that_is_not_head_is_refused(repo):
    old = _git(repo, "rev-parse", "HEAD")
    (repo / "README.md").write_text("y\n")
    _git(repo, "commit", "-qam", "second")
    r = _push(repo, sha=old)
    assert r.returncode == 1 and "is not the checked-out commit" in r.stderr


def test_a_tag_only_push_skips_the_suite(repo):
    r = _push(repo, suite="false", lref="refs/tags/v9.9.9")
    assert r.returncode == 0 and "full suite" not in r.stderr


def test_the_release_skip_skips_the_suite(repo):
    r = _push(repo, suite="false", extra_env={"EMPIRICA_PREPUSH_SUITE": "0"})
    assert r.returncode == 0 and "full suite" not in r.stderr


def _notes_sha(repo):
    _git(repo, "notes", "--ref=empirica/messages", "add", "-m", "note", "HEAD")
    return _git(repo, "rev-parse", "refs/notes/empirica/messages")


def test_a_notes_only_push_skips_the_suite(repo):
    """sync-push pushes refs/notes/empirica/*: a notes commit is never HEAD, and is not a branch (1.17.21 sweep)."""
    r = _push(repo, suite="false", lref="refs/notes/empirica/messages", sha=_notes_sha(repo))
    assert r.returncode == 0 and "full suite" not in r.stderr and "not the checked-out commit" not in r.stderr


def test_a_branch_pushed_with_notes_still_runs_the_suite_on_the_branch(repo):
    notes = _notes_sha(repo)
    head = _git(repo, "rev-parse", "HEAD")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(repo.parent), "EMPIRICA_PREPUSH_SUITE_CMD": "false"}
    stdin = f"refs/heads/develop {head} refs/heads/develop {ZERO}\nrefs/notes/empirica/messages {notes} refs/notes/empirica/messages {ZERO}\n"
    r = subprocess.run(
        ["sh", str(HOOK), "origin", "url"], cwd=repo, input=stdin, capture_output=True, text=True, env=env
    )
    assert (
        r.returncode == 1 and "the suite failed" in r.stderr
    )  # the branch is gated; the notes ref did not trip not-HEAD


def test_a_notes_only_push_runs_no_lint_gate_either(repo, tmp_path):
    """Sweep 2 (N-3): the suite was skipped for notes, but `make format-check lint` still ran on every push, so sync-push
    failed whenever a half-edited file was unformatted."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, code in (("ruff", 0), ("make", 1)):
        (bin_dir / name).write_text(f"#!/bin/sh\nexit {code}\n")
        (bin_dir / name).chmod(0o755)
    r = _push(repo, suite="false", lref="refs/notes/empirica/messages", sha=_notes_sha(repo),
              extra_env={"PATH": f"{bin_dir}:/usr/bin:/bin"})  # fmt: skip
    assert r.returncode == 0 and "ruff gate failed" not in r.stderr
    r = _push(repo, suite="true", extra_env={"PATH": f"{bin_dir}:/usr/bin:/bin"})  # a branch push is still linted
    assert r.returncode == 1 and "ruff gate failed" in r.stderr


def test_a_tag_push_runs_no_pyright_even_on_a_commit_that_changed_python(repo, tmp_path):
    """Sweep 3: the pyright step listed .py files from every pushed ref, so a tag on a commit that changed Python was
    type-checked (and refused) though the hook said 'no code gates'."""
    (repo / "empirica" / "mod.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "py")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "pyright").write_text("#!/bin/sh\nexit 1\n")
    (bin_dir / "pyright").chmod(0o755)
    head, parent = _git(repo, "rev-parse", "HEAD"), _git(repo, "rev-parse", "HEAD~1")
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(repo.parent), "EMPIRICA_PREPUSH_SUITE_CMD": "false"}
    stdin = f"refs/tags/v9.9.8 {head} refs/tags/v9.9.8 {parent}\n"  # the remote holds the parent: mod.py is new
    r = subprocess.run(
        ["sh", str(HOOK), "origin", "url"], cwd=repo, input=stdin, capture_output=True, text=True, env=env
    )
    assert r.returncode == 0 and "pyright found errors" not in r.stderr


def test_a_commit_made_while_the_suite_runs_refuses_the_push(repo):
    """2026-12-03: b105dab07 was committed while a push's suite ran on the tree before it, and the push carried it to
    develop untested. After the suite the hook checks that HEAD and the pushed tip are still the commit it tested."""
    r = _push(repo, suite="git commit -q --allow-empty -m during-suite")
    assert r.returncode == 1 and "changed while the suite ran" in r.stderr


def test_an_unchanged_tree_still_passes_after_the_suite(repo):
    r = _push(repo, suite="true")
    assert r.returncode == 0
