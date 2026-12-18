"""PREFLIGHT's look back at the previous transaction survives a compaction (1.19, goal b7b089cf, task 70cd26c6)."""

from __future__ import annotations

import json
import sqlite3

from empirica.cli.command_handlers._workflow_preflight import (
    _feedback_count_untriaged_notes,
    _feedback_extract_retrospective,
)


def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT, practitioner_id TEXT)")
    conn.execute("CREATE TABLE reflexes (session_id TEXT, phase TEXT, timestamp REAL, reflex_data TEXT)")
    conn.execute("CREATE TABLE notes (session_id TEXT, transaction_id TEXT, triaged INTEGER)")
    conn.executemany(
        "INSERT INTO sessions VALUES (?, ?, ?, NULL)",
        [("before", "me", "P"), ("after", "me", "P"), ("other-ai", "you", "P"), ("other-project", "me", "Q")],
    )
    return conn


def _postflight(conn, sid, ts, tx):
    conn.execute(
        "INSERT INTO reflexes VALUES (?, 'POSTFLIGHT', ?, ?)",
        (sid, ts, json.dumps({"transaction_id": tx, "retrospective": {"artifacts_logged": 0}})),
    )


def test_the_previous_transaction_is_found_in_an_earlier_session():
    conn = _db()
    _postflight(conn, "before", 100.0, "tx-mine")
    _postflight(conn, "other-ai", 200.0, "tx-yours")
    _postflight(conn, "other-project", 300.0, "tx-elsewhere")
    _feedback, pf_meta = _feedback_extract_retrospective(conn.cursor(), "after")
    assert pf_meta is not None and pf_meta["transaction_id"] == "tx-mine", "this AI, this practice, not another's"


def test_its_notes_are_counted_whichever_session_wrote_them():
    conn = _db()
    conn.executemany(
        "INSERT INTO notes VALUES (?, ?, 0)", [("before", "tx-mine"), ("before", "tx-mine"), ("after", "tx-x")]
    )
    assert _feedback_count_untriaged_notes(conn.cursor(), "after", {"transaction_id": "tx-mine"}) == 2


def test_a_second_pane_with_the_same_ai_id_does_not_read_this_conversations_retrospective():
    """Two panes in one practice share an ai_id; each reads its own conversation's previous POSTFLIGHT, carried across
    its compactions (the conversation id stays), not the other pane's newer one (6e15d0d4)."""
    conn = _db()
    conn.executemany(
        "INSERT INTO sessions VALUES (?, 'me', 'P', ?)",
        [("pane1-before", "conv-1"), ("pane1-after", "conv-1"), ("pane2", "conv-2")],
    )
    _postflight(conn, "pane1-before", 100.0, "tx-pane1")
    _postflight(conn, "pane2", 200.0, "tx-pane2")
    _f, meta = _feedback_extract_retrospective(conn.cursor(), "pane1-after")
    assert meta["transaction_id"] == "tx-pane1"
    _f, meta = _feedback_extract_retrospective(conn.cursor(), "pane2")
    assert meta["transaction_id"] == "tx-pane2"
