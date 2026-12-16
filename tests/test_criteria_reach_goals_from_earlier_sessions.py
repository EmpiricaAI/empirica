"""POSTFLIGHT evaluates the success criteria of the practice's goals in progress, not only this session's
(1.19, goal b7b089cf, task 1e08cff3)."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

from empirica.core.goals import types as goal_types
from empirica.core.goals.repository import GoalRepository
from empirica.data.session_database import SessionDatabase


def test_a_goal_opened_before_a_compaction_is_evaluated(tmp_path, monkeypatch):
    path = str(tmp_path / "s.db")
    db = SessionDatabase(db_path=path)
    for sid, project in (("before", "P"), ("after", "P"), ("elsewhere", "Q")):
        db.conn.execute(
            "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES (?, 'x', ?, 0, ?)",
            (sid, time.time(), project),
        )
    rows = [
        ("g-before", "before", "in_progress", "P"),  # opened before the compaction: evaluated
        ("g-now", "after", "in_progress", "P"),  # this session's: evaluated
        ("g-planned", "before", "planned", "P"),  # not in play
        ("g-other", "elsewhere", "in_progress", "Q"),  # another practice
    ]
    for gid, sid, status, project in rows:
        db.conn.execute(
            "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, is_completed, status, project_id)"
            " VALUES (?, ?, 'o', '{}', ?, ?, 0, ?, ?)",
            (gid, sid, time.time(), json.dumps({"id": gid}), status, project),
        )
    db.conn.commit()
    db.close()
    monkeypatch.setattr(
        goal_types.Goal,
        "from_dict",
        classmethod(lambda cls, d: SimpleNamespace(id=d["id"], success_criteria=[d["id"]])),
    )
    pairs = GoalRepository(db_path=path).list_active_criteria_for_session("after")
    assert sorted(g.id for g, _ in pairs) == ["g-now"]  # no transaction: this session's goals only


def _store(tmp_path, monkeypatch):
    path = str(tmp_path / "s.db")
    db = SessionDatabase(db_path=path)
    for sid, project in (("before", "P"), ("after", "P")):
        db.conn.execute(
            "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES (?, 'x', ?, 0, ?)",
            (sid, time.time(), project),
        )
    for gid in ("g-named", "g-created-here", "g-task-touched", "g-idle"):
        db.conn.execute(
            "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, is_completed, status, project_id,"
            " transaction_id) VALUES (?, 'before', 'o', '{}', ?, ?, 0, 'in_progress', 'P', ?)",
            (gid, time.time(), json.dumps({"id": gid}), "tx" if gid == "g-created-here" else "older-tx"),
        )
    t0 = time.time()
    db.conn.execute(
        "INSERT INTO reflexes (session_id, phase, timestamp, transaction_id, reflex_data, project_id) VALUES (?, 'PREFLIGHT', ?, 'tx', ?, 'P')",
        ("after", t0, json.dumps({"goal_ids": ["g-named"]})),
    )
    db.conn.execute(
        "INSERT INTO subtasks (id, goal_id, description, status, created_timestamp, completed_timestamp, subtask_data)"
        " VALUES ('t1', 'g-task-touched', 'd', 'completed', ?, ?, '{}')",
        (t0 - 100, t0 + 5),
    )
    db.conn.commit()
    db.close()
    monkeypatch.setattr(
        goal_types.Goal,
        "from_dict",
        classmethod(lambda cls, d: SimpleNamespace(id=d["id"], success_criteria=[d["id"]])),
    )
    return path


def test_a_goal_from_an_earlier_session_is_evaluated_only_when_in_play_this_transaction(tmp_path, monkeypatch):
    """This transaction's evidence (commits, test results) says nothing about a goal it did not work on: scoring every goal
    in progress marked an idle goal's committed criterion met by an unrelated commit (1.19 pre-publish sweep, f88852d2)."""
    path = _store(tmp_path, monkeypatch)
    pairs = GoalRepository(db_path=path).list_active_criteria_for_session("after", transaction_id="tx")
    assert sorted(g.id for g, _ in pairs) == ["g-created-here", "g-named", "g-task-touched"]


def test_an_unreadable_criteria_store_raises_instead_of_reading_as_no_criteria(tmp_path):
    """The lookup logged and returned [], so the evaluator's raise (an unreadable store must not look like 'no criteria',
    1.17.9 sweep) never fired and POSTFLIGHT reported nothing evaluated (1.19.0 sweep leftover, goal cd279a45)."""
    import sqlite3

    import pytest

    repo = GoalRepository(db_path=str(tmp_path / "s.db"))
    repo.db.conn.execute("DROP TABLE goals")
    with pytest.raises(sqlite3.OperationalError):
        repo.list_active_criteria_for_session("s", transaction_id="tx")
