"""The statusline's goal and its completion come from the same work right after a compaction (1.19.0 sweep leftover,
goal cd279a45): the goal came from the earlier session but the completion from this new session's reflexes, of which
there were none, so the bar showed the old goal at 0.0."""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path

from empirica.data.session_database import SessionDatabase

SCRIPT = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/scripts/statusline_empirica.py"


def _statusline():
    spec = importlib.util.spec_from_file_location("statusline_probe", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _store(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    now = time.time()
    for sid in ("before", "after"):
        db.conn.execute(
            "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES (?, 'x', ?, 0, 'P')",
            (sid, now),
        )
    db.conn.execute(
        "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, status, project_id)"
        " VALUES ('g', 'before', 'the goal', '{}', ?, '{}', 'in_progress', 'P')",
        (now,),
    )
    db.conn.execute(
        "INSERT INTO reflexes (session_id, phase, timestamp, completion, project_id) VALUES ('before', 'CHECK', ?, 0.6, 'P')",
        (now - 60,),
    )
    db.conn.commit()
    return db


def test_right_after_a_compaction_the_goal_keeps_its_completion(tmp_path):
    db = _store(tmp_path)
    try:
        goal = _statusline().get_active_goal(db, "after")
        assert goal["objective"] == "the goal" and goal["completion"] == 0.6
    finally:
        db.close()


def test_this_sessions_own_measurement_wins_once_it_has_one(tmp_path):
    db = _store(tmp_path)
    try:
        db.conn.execute(
            "INSERT INTO reflexes (session_id, phase, timestamp, completion, project_id) VALUES ('after', 'PREFLIGHT', ?, 0.1, 'P')",
            (time.time(),),
        )
        db.conn.commit()
        assert _statusline().get_active_goal(db, "after")["completion"] == 0.1
    finally:
        db.close()


def test_a_goal_opened_in_this_session_does_not_borrow_another_sessions_completion(tmp_path):
    """The first fallback took the practice's latest reflex, so a fresh goal showed whatever another goal or another AI
    last reported (1.19.1 sweep)."""
    db = _store(tmp_path)
    try:
        db.conn.execute("UPDATE goals SET session_id = 'after' WHERE id = 'g'")
        db.conn.commit()
        assert _statusline().get_active_goal(db, "after")["completion"] == 0.0
    finally:
        db.close()


def test_after_a_second_compaction_the_latest_measurement_wins(tmp_path):
    """The goal was opened in 'before' at 0.6 and measured at 0.9 in a middle session; a second compaction must show 0.9,
    not the opening session's 0.6 (1.19.1 second pass)."""
    db = _store(tmp_path)
    try:
        db.conn.execute(
            "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES ('middle', 'x', ?, 0, 'P')",
            (time.time(),),
        )
        db.conn.execute(
            "INSERT INTO reflexes (session_id, phase, timestamp, completion, project_id) VALUES ('middle', 'POSTFLIGHT', ?, 0.9, 'P')",
            (time.time() - 10,),
        )
        db.conn.commit()
        assert _statusline().get_active_goal(db, "after")["completion"] == 0.9
    finally:
        db.close()


def test_another_ais_measurement_is_not_shown(tmp_path):
    db = _store(tmp_path)
    try:
        db.conn.execute(
            "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES ('other', 'y', ?, 0, 'P')",
            (time.time(),),
        )
        db.conn.execute(
            "INSERT INTO reflexes (session_id, phase, timestamp, completion, project_id) VALUES ('other', 'CHECK', ?, 1.0, 'P')",
            (time.time(),),
        )
        db.conn.commit()
        assert _statusline().get_active_goal(db, "after")["completion"] == 0.6
    finally:
        db.close()
