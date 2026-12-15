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
    assert sorted(g.id for g, _ in pairs) == ["g-before", "g-now"]
