"""A check is not a review (goal 15ad49c2, 2026-12-08): sources-check stamped last_reviewed_at whenever a file merely
existed, so every present source read as reviewed in its standing. The check gets its own columns; a review is a
practitioner's verdict (valid, stale, superseded, irrelevant) recorded with source-update --review."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import sources_check_commands as sc
from empirica.data.migrations import migrations as m


def _table(conn, review_cols=True):
    cols = "id TEXT PRIMARY KEY, title TEXT, source_url TEXT, canonical_path TEXT, content_hash TEXT, size_bytes INT, "
    cols += "mime_type TEXT, lifecycle_audit_log TEXT, archived INT DEFAULT 0"
    if review_cols:
        cols += ", last_reviewed_at, review_verdict TEXT"
    conn.execute(f"CREATE TABLE epistemic_sources ({cols})")


def test_migration_moves_mechanical_stamps_out_of_review_and_keeps_real_reviews():
    conn = sqlite3.connect(":memory:")
    _table(conn)
    rows = [("a", "2026-12-01T10:00:00+00:00", "ok"), ("b", "2026-12-01T10:00:00+00:00", "missing"),
            ("c", 1764600000.0, "valid"), ("d", None, None)]  # fmt: skip
    conn.executemany("INSERT INTO epistemic_sources (id, last_reviewed_at, review_verdict) VALUES (?, ?, ?)", rows)
    cur = conn.cursor()
    m.migration_082_source_check_vs_review(cur)
    m.migration_082_source_check_vs_review(cur)  # idempotent
    got = {r[0]: r[1:] for r in conn.execute(
        "SELECT id, last_reviewed_at, review_verdict, last_checked_at, check_verdict FROM epistemic_sources")}  # fmt: skip
    assert got["a"] == (None, None, "2026-12-01T10:00:00+00:00", "ok")
    assert got["b"] == (None, None, "2026-12-01T10:00:00+00:00", "missing")
    assert got["c"] == (1764600000.0, "valid", None, None)
    assert got["d"] == (None, None, None, None)


def test_the_migration_is_registered():
    assert any(name == "082_source_check_vs_review" for name, *_ in m.ALL_MIGRATIONS)


@pytest.fixture
def fake_db(tmp_path, monkeypatch):
    db_file = tmp_path / "s.db"
    conn = sqlite3.connect(str(db_file))
    _table(conn)
    m.migration_082_source_check_vs_review(conn.cursor())
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    conn.execute(
        "INSERT INTO epistemic_sources (id, title, source_url, canonical_path) VALUES ('s1', 'Plan', ?, ?)",
        (str(doc), str(doc)),
    )
    conn.commit()
    conn.close()

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(str(db_file))

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    monkeypatch.setattr("empirica.core.canonical.empirica_git.due_note.restamp_source", lambda *a, **k: None)
    return db_file


def test_a_check_stamps_the_check_columns_and_never_the_review(fake_db):
    assert sc._stamp_checks({"s1": "ok"}) == 1
    row = (
        sqlite3.connect(str(fake_db))
        .execute("SELECT check_verdict, last_checked_at, review_verdict, last_reviewed_at FROM epistemic_sources")
        .fetchone()
    )
    assert row[0] == "ok" and row[1] and row[2] is None and row[3] is None


def test_source_update_review_records_a_practitioner_verdict(fake_db, capsys):
    from empirica.cli.command_handlers.sources_update_commands import handle_source_update_command

    rc = handle_source_update_command(SimpleNamespace(source_id="s1", url=None, review="valid", output="json"))
    assert rc == 0
    verdict, at, log = (
        sqlite3.connect(str(fake_db))
        .execute("SELECT review_verdict, last_reviewed_at, lifecycle_audit_log FROM epistemic_sources")
        .fetchone()
    )
    assert verdict == "valid" and isinstance(at, float)
    assert any(e.get("event") == "reviewed" and e.get("verdict") == "valid" for e in json.loads(log))
    assert json.loads(capsys.readouterr().out)["review_verdict"] == "valid"


def test_review_due_lists_the_most_cited_never_reviewed_first():
    conn = sqlite3.connect(":memory:")
    _table(conn)
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT)")
    for sid, reviewed in (("few", None), ("many", None), ("done", 1764600000.0), ("none", None)):
        conn.execute(
            "INSERT INTO epistemic_sources (id, title, last_reviewed_at) VALUES (?, ?, ?)", (sid, sid, reviewed)
        )
    edges = [("f1", "many"), ("f2", "many"), ("f3", "many"), ("f4", "few"), ("f5", "done"), ("f6", "done")]
    conn.executemany("INSERT INTO artifact_edges VALUES (?, ?, 'sourced_from')", edges)
    due = sc.review_due(conn, limit=5)
    assert [d["id"] for d in due] == ["many", "few"]  # cited and never reviewed; an uncited one is not urgent
    assert due[0]["citations"] == 3 and "--review valid" in due[0]["command"]
