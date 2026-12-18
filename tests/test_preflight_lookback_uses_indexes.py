"""PREFLIGHT's look back across a practice reads the newest rows off an index, not a sort of every POSTFLIGHT
(migration 088, 1.19 pre-publish sweep, goal f88852d2: 47 ms per PREFLIGHT on core's store, growing with history)."""

from __future__ import annotations

import inspect

from empirica.cli.command_handlers import _workflow_preflight as wp
from empirica.data.session_database import SessionDatabase


def _plan(db, sql, params):
    return " | ".join(r[3] for r in db.conn.execute("EXPLAIN QUERY PLAN " + sql, params))


def _sql_in(func, marker):
    src = inspect.getsource(func)
    start = src.index('"""', src.index(marker)) + 3
    return src[start : src.index('"""', start)]


def test_a_fresh_store_has_both_lookback_indexes(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        names = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"idx_reflexes_project_phase_ts", "idx_reflexes_session_phase_ts"} <= names
    finally:
        db.close()


def test_the_turn_average_reads_the_newest_rows_off_the_project_index(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sql = _sql_in(wp._preflight_inject_avg_turns, "avg_cursor.execute(").replace("{scope}", "project_id")
        assert "COVERING INDEX idx_reflexes_project_phase_ts" in _plan(db, sql, ("p",))
    finally:
        db.close()


def test_the_previous_postflight_is_picked_off_the_session_index(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sql = _sql_in(wp._feedback_extract_retrospective, "cursor.execute(\n        f").replace(
            "{same_conversation}", ""
        )
        assert "COVERING INDEX idx_reflexes_session_phase_ts" in _plan(db, sql, ("s", "s"))
    finally:
        db.close()
