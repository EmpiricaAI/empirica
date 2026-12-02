"""Open issues in the bootstrap rank by IssueSeverity's own names (blocker, high, medium, low), unknown ones last.

The ranking named 'critical', which IssueSeverity never produces; blocker came first only because SQLite sorts the
unmatched NULL first, and any other unknown value would have jumped the queue with it (doc review 2026-12-02).
"""

from __future__ import annotations

import sqlite3

from empirica.core.issue_capture import IssueSeverity
from empirica.data.session_database import SessionDatabase


def test_every_issue_severity_has_a_rank_and_blocker_comes_first(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "sessions.db"))
    conn: sqlite3.Connection = db.conn
    conn.execute(
        "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) "
        "VALUES ('s', 'a', '2026-12-02', 0, 'p')"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS auto_captured_issues (id TEXT PRIMARY KEY, session_id TEXT, severity TEXT, "
        "category TEXT, code_location TEXT, message TEXT, stack_trace TEXT, context TEXT, status TEXT, "
        "assigned_to_ai TEXT, root_cause_id TEXT, resolution TEXT, created_at TEXT, updated_at TEXT)"
    )
    rows = [("u", "unknown-level"), ("l", "low"), ("h", "high"), ("b", "blocker"), ("m", "medium")]
    for i, (rid, sev) in enumerate(rows):
        conn.execute(
            "INSERT INTO auto_captured_issues (id, session_id, severity, category, message, status, created_at) "
            "VALUES (?, 's', ?, 'bug', ?, 'new', ?)",
            (rid, sev, f"message {rid}", f"2026-12-02T00:00:0{i}"),
        )
    conn.commit()
    ranked = [i["severity"] for i in db.get_auto_captured_issues("p", limit=10)]
    assert ranked == ["blocker", "high", "medium", "low", "unknown-level"]
    assert {s.value for s in IssueSeverity} <= set(ranked)
