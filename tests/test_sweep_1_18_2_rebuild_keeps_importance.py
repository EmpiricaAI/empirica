"""1.18.2 sweep: a person's importance confirmation and a practitioner's review live in the source's git note, so a
rebuild from notes restores them instead of asking again."""

from __future__ import annotations

import sqlite3

from empirica.core.canonical.empirica_git import due_note
from empirica.core.canonical.empirica_git import source_store as ss


def _table(conn):
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT PRIMARY KEY, project_id TEXT, session_id TEXT, source_type TEXT, "
        "source_url TEXT, title TEXT, description TEXT, confidence REAL, epistemic_layer TEXT, discovered_by_ai TEXT, "
        "discovered_at REAL, archived INT, archive_reason TEXT, archive_target_id TEXT, archived_at REAL, "
        "visibility TEXT, importance TEXT, importance_confirmed INT DEFAULT 0, importance_at REAL, "
        "last_reviewed_at REAL, review_verdict TEXT)"
    )


def test_an_importance_change_rewrites_the_note():
    assert due_note.note_needs_restamp("source", {"importance"})


def test_a_rebuild_restores_importance_and_review_from_the_note():
    conn = sqlite3.connect(":memory:")
    _table(conn)
    note = {"source_id": "s1", "title": "Plan", "project_id": "p", "importance": "core", "importance_confirmed": True,
            "importance_at": 1796810400.0, "last_reviewed_at": 1796810500.0, "review_verdict": "valid"}  # fmt: skip
    assert ss.insert_source_from_note(conn, note, 1796000000.0) == 1
    row = conn.execute("SELECT importance, importance_confirmed, importance_at, last_reviewed_at, review_verdict "
                       "FROM epistemic_sources").fetchone()  # fmt: skip
    assert row == ("core", 1, 1796810400.0, 1796810500.0, "valid")


def test_the_note_restamp_carries_importance_and_review(monkeypatch):
    conn = sqlite3.connect(":memory:")
    _table(conn)
    conn.execute("INSERT INTO epistemic_sources (id, title, project_id, importance, importance_confirmed, importance_at, "
                 "review_verdict, last_reviewed_at) VALUES ('s1', 'Plan', 'p', 'peripheral', 1, 5.0, 'stale', 6.0)")  # fmt: skip
    stored = {}

    class Store:
        def __init__(self, workspace_root=None):
            pass

        def load_source(self, sid):
            return {"source_id": sid, "title": "Plan", "project_id": "p"}

        def store_source(self, **kw):
            stored.update(kw)
            return True

    monkeypatch.setattr("empirica.core.canonical.empirica_git.goal_note_state._project_root", lambda conn: "/tmp")
    monkeypatch.setattr("empirica.core.canonical.empirica_git.source_store.GitSourceStore", Store)
    assert due_note.restamp_source(conn, "s1")
    extra = stored["extra"]
    assert extra["importance"] == "peripheral" and extra["importance_confirmed"] is True
    assert extra["review_verdict"] == "stale" and extra["last_reviewed_at"] == 6.0
