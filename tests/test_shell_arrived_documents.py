"""Documents that arrive by shell (cp, mv, git mv, a script, a commit) are seen at POSTFLIGHT (goal 29e55107): 29 of 52
.md documents added to practice repos 2026-12-03..08 arrived that way and bypassed the Write hook."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import time

import pytest

from empirica.cli.command_handlers import _workflow_postflight as wp
from empirica.core import source_prompt as sp


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def practice(tmp_path):
    root = tmp_path / "practice"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    (root / "docs").mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "T")
    (root / "docs" / "kept.md").write_text("# Kept\n")
    (root / ".gitignore").write_text(".empirica/\nscratch/\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    (root / "docs" / "old-untracked.md").write_text("# Old\n")
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, session_id TEXT)"
    )
    conn.execute("INSERT INTO epistemic_sources VALUES ('src-kept-0001', 'Kept', 'docs/kept.md', 'docs/kept.md', 's')")
    conn.commit()
    time.sleep(0.05)
    since = time.time()
    time.sleep(0.05)
    return root, conn, since


def _paths(root, conn, since):
    return [
        (os.path.relpath(p, root), old and os.path.relpath(old, root)) for p, old in sp.arrived_in_repo(conn, since)
    ]


def test_a_copied_document_is_seen_until_registered(practice):
    root, conn, since = practice
    (root / "docs" / "brief.md").write_text("# Brief\n")  # what cp or a heredoc leaves
    assert _paths(root, conn, since) == [("docs/brief.md", None)]
    refusal = wp.unregistered_sources_refusal(conn, "no-hook-entries", since, None)
    assert refusal and any(p.endswith("docs/brief.md") for p in refusal["unregistered"])
    assert "source-add --path" in refusal["message"]
    conn.execute("INSERT INTO epistemic_sources VALUES ('src-brief', 'Brief', 'docs/brief.md', 'docs/brief.md', 's')")
    assert _paths(root, conn, since) == []


def test_old_untracked_code_and_ignored_files_are_not_listed(practice):
    root, conn, since = practice
    (root / "notes.py").write_text("x = 1\n")
    (root / "tests").mkdir()
    (root / "tests" / "fixture.md").write_text("# fixture\n")
    (root / "skills" / "x").mkdir(parents=True)
    (root / "skills" / "x" / "SKILL.md").write_text("# skill\n")  # agent instructions, not a document
    (root / "scratch").mkdir()
    (root / "scratch" / "draft.md").write_text("# draft\n")
    assert _paths(root, conn, since) == []  # old-untracked.md predates the window


def test_a_git_mv_of_a_registered_document_asks_to_repoint_it(practice):
    root, conn, since = practice
    _git(root, "mv", "docs/kept.md", "docs/kept-renamed.md")
    assert _paths(root, conn, since) == [("docs/kept-renamed.md", "docs/kept.md")]
    refusal = wp.unregistered_sources_refusal(conn, "no-hook-entries", since, None)
    assert "source-update --source-id src-kept-0001" in refusal["message"]


def test_a_document_committed_in_the_window_is_seen_and_can_be_exempted(practice):
    root, conn, since = practice
    (root / "docs" / "plan.md").write_text("# Plan\n")
    _git(root, "add", "docs/plan.md")
    _git(root, "commit", "-qm", "plan")
    assert _paths(root, conn, since) == [("docs/plan.md", None)]
    ref = str(root / "docs" / "plan.md")
    assert wp.unregistered_sources_refusal(conn, "x", since, [{"ref": ref, "reason": "working notes"}]) is None


def test_outside_a_repo_or_without_a_window_nothing_is_listed(practice, tmp_path):
    root, conn, _since = practice
    (root / "docs" / "brief.md").write_text("# Brief\n")
    assert sp.arrived_in_repo(conn, 0.0) == []
    assert sp.arrived_in_repo(sqlite3.connect(":memory:"), time.time() - 5) == []
