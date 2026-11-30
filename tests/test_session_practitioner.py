"""A session records its practitioner, and the statusline can count only the practitioner's own (goal 4f71e98b).

David 2026-11-30: in a shared practice every member sees every artifact; search covers the practice; the statusline may count
only what this practitioner (the Claude conversation, claude_session_id) logged, set by .empirica/project.yaml
`statusline.counts: practitioner`. sessions.user_id, meant for this, was empty in every row.
"""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

from empirica.data.migrations import migrations

_SL = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/scripts/statusline_empirica.py"


@pytest.fixture(scope="module")
def sl():
    spec = importlib.util.spec_from_file_location("_sl_practitioner", _SL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_migration_adds_the_column_and_is_idempotent():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT)")
    migrations.migration_081_session_practitioner(conn.cursor())
    migrations.migration_081_session_practitioner(conn.cursor())
    assert "practitioner_id" in [r[1] for r in conn.execute("PRAGMA table_info(sessions)")]


def test_a_new_session_records_the_conversation(monkeypatch):
    from empirica.data.repositories import sessions as repo

    monkeypatch.setattr(repo, "_current_practitioner", lambda: "conv-123")
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase()
    try:
        sid = db.create_session(ai_id="empirica-test")
        row = db.conn.execute("SELECT practitioner_id FROM sessions WHERE session_id = ?", (sid,)).fetchone()
        assert row[0] == "conv-123"
    finally:
        db.close()


class _Db:
    def __init__(self, conn):
        self.conn = conn


@pytest.fixture
def store():
    c = sqlite3.connect(":memory:")
    c.executescript(
        """
        CREATE TABLE sessions (session_id TEXT, practitioner_id TEXT);
        CREATE TABLE goals (id TEXT, session_id TEXT, project_id TEXT, is_completed INT, status TEXT);
        CREATE TABLE project_unknowns (id TEXT, session_id TEXT, project_id TEXT, is_resolved INT, goal_id TEXT);
        CREATE TABLE assumptions (id TEXT, session_id TEXT, project_id TEXT, status TEXT);
        CREATE TABLE reflexes (session_id TEXT, completion REAL, timestamp REAL);
        INSERT INTO sessions VALUES ('s-mine', 'me'), ('s-theirs', 'them');
        INSERT INTO goals VALUES ('g1', 's-mine', 'p', 0, 'in_progress'), ('g2', 's-theirs', 'p', 0, 'in_progress'),
                                 ('g3', 's-theirs', 'p', 0, 'planned');
        INSERT INTO project_unknowns VALUES ('u1', 's-theirs', 'p', 0, NULL);
        INSERT INTO assumptions VALUES ('a1', 's-mine', 'p', 'unverified');
        """
    )
    return _Db(c)


def test_practice_counts_everyone(sl, store):
    counts = sl.get_open_counts(store, "s-mine", project_id="p")
    assert (counts["open_goals"], counts["open_unknowns"], counts["open_assumptions"]) == (3, 1, 1)


def test_practitioner_counts_only_its_own(sl, store):
    counts = sl.get_open_counts(store, "s-mine", project_id="p", practitioner_id="me")
    assert (counts["open_goals"], counts["open_unknowns"], counts["open_assumptions"]) == (1, 0, 1)


@pytest.mark.parametrize(
    "yaml_text, expected",
    [
        ("statusline:\n  counts: practitioner\n", "practitioner"),
        ("statusline:\n  counts: practice\n", "practice"),
        ("project_id: x\n", "practice"),
        ("statusline: [oops]\n", "practice"),
    ],
)
def test_the_scope_comes_from_project_yaml(sl, tmp_path, yaml_text, expected):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text(yaml_text)
    assert sl.statusline_count_scope(str(tmp_path)) == expected
