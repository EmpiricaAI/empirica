"""Sources are tied to the goal they were added for (goal cbdb24d9, David 2026-12-09): no source in four practices was
linked to any goal, so 'unused' could not be told from 'used for a goal's work'. A new source attaches to the goal in
play, past ones are back-filled where the transaction says which goal, and an open goal counts as use."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from empirica.core import source_importance as si


def _store():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, session_id TEXT, "
        "discovered_at TEXT, archived INT DEFAULT 0, importance TEXT, importance_confirmed INT DEFAULT 0, "
        "visibility TEXT, content_hash TEXT, size_bytes INT, mime_type TEXT, source_metadata TEXT)"
    )
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT, created_at TEXT, metadata TEXT, "
                 "UNIQUE(from_id, to_id, relation))")  # fmt: skip
    conn.execute("CREATE TABLE goals (id TEXT, status TEXT, transaction_id TEXT, completed_timestamp REAL)")
    conn.execute("CREATE TABLE reflexes (session_id TEXT, phase TEXT, timestamp REAL, transaction_id TEXT)")
    return conn


class _Crumbs:
    def __init__(self, conn):
        self.conn = conn

    def create_source(self, **kw):
        self.conn.execute("INSERT INTO epistemic_sources (id, title, source_url) VALUES ('new', ?, ?)",
                          (kw["title"], kw["url"]))  # fmt: skip
        return "new"

    def _attach_to_goal(self, artifact_id, goal_id):
        if goal_id:
            self.conn.execute("INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'attached_to')",
                              (artifact_id, goal_id))  # fmt: skip


def test_an_inline_citation_attaches_the_source_to_the_artifacts_goal():
    from empirica.cli.command_handlers import artifact_log_commands as alc

    conn = _store()
    db = SimpleNamespace(conn=conn, breadcrumbs=_Crumbs(conn))
    args = SimpleNamespace(cite_title="Plan", cite_url="docs/plan.md", cite_type=None)
    sid = alc._create_inline_source(args, {"visibility": "local", "goal_id": "G1"}, db, {})
    assert conn.execute("SELECT to_id FROM artifact_edges WHERE from_id = ? AND relation = 'attached_to'",
                        (sid,)).fetchone() == ("G1",)  # fmt: skip


def test_back_fill_links_a_source_to_the_goal_of_the_transaction_open_when_it_was_added():
    conn = _store()
    conn.execute("INSERT INTO reflexes VALUES ('sess', 'PREFLIGHT', 1000.0, 'tx1')")
    conn.execute("INSERT INTO reflexes VALUES ('sess', 'PREFLIGHT', 5000.0, 'tx2')")
    conn.execute("INSERT INTO goals VALUES ('G1', 'completed', 'tx1', 2000.0)")
    conn.execute(
        "INSERT INTO epistemic_sources (id, session_id, discovered_at) VALUES ('s1', 'sess', '1970-01-01 00:25:00')"
    )  # ts 1500
    conn.execute(
        "INSERT INTO epistemic_sources (id, session_id, discovered_at) VALUES ('s2', 'sess', '1970-01-01 02:00:00')"
    )  # tx2, no goal
    assert si.backfill_goal_links(conn) == 1
    edge = conn.execute("SELECT from_id, to_id, metadata FROM artifact_edges").fetchone()
    assert edge[:2] == ("s1", "G1") and '"inferred": true' in edge[2]
    assert si.backfill_goal_links(conn) == 0  # idempotent


def test_an_open_goal_counts_as_use_and_archive_candidates_need_all_four_conditions(tmp_path):
    conn = _store()
    old, now = "2026-06-01 00:00:00", 1796810400.0  # registered six months before 2026-12-09
    rows = [("p-open", "peripheral", 1, old), ("p-idle", "peripheral", 1, old), ("p-new", "peripheral", 1, "2026-12-01 00:00:00"),
            ("p-unconf", "peripheral", 0, old), ("c-idle", "core", 1, old)]  # fmt: skip
    for sid, imp, conf, disc in rows:
        conn.execute("INSERT INTO epistemic_sources (id, source_url, importance, importance_confirmed, discovered_at) "
                     "VALUES (?, ?, ?, ?, ?)", (sid, f"https://x.example/{sid}", imp, conf, disc))  # fmt: skip
    conn.execute("INSERT INTO goals VALUES ('G-open', 'in_progress', NULL, NULL)")
    conn.execute("INSERT INTO artifact_edges (from_id, to_id, relation) VALUES ('p-open', 'G-open', 'attached_to')")
    bands = si.relevance_bands(conn, tmp_path, now=now)
    assert bands["p-open"] == "active"  # attached to an open goal: in use
    assert [c["id"] for c in si.archive_candidates(conn, tmp_path, now=now)] == ["p-idle"]
