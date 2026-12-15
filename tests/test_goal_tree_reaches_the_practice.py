"""get_goal_tree, read by CHECK's intent gaps, blindspot-scan and the session snapshot, includes the practice's goals in
progress, not only this session's (1.19, goal b7b089cf)."""

from __future__ import annotations

import time

from empirica.data.session_database import SessionDatabase


def test_goals_from_an_earlier_session_in_progress_are_in_the_tree(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        for sid, project in (("before", "P"), ("after", "P"), ("other", "Q")):
            db.conn.execute(
                "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES (?, 'x', ?, 0, ?)",
                (sid, time.time(), project),
            )
        insert = (
            "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, status, project_id) "
            "VALUES (?, ?, 'o', '{}', ?, '{}', ?, ?)"
        )
        for gid, sid, status, project in (
            ("g-open", "before", "in_progress", "P"),
            ("g-done", "before", "completed", "P"),
            ("g-mine", "after", "planned", "P"),
            ("g-other", "other", "in_progress", "Q"),
        ):
            db.conn.execute(insert, (gid, sid, time.time(), status, project))
        db.conn.commit()
        ids = sorted(g.get("goal_id") or g.get("id") for g in db.goals.get_goal_tree("after"))
    finally:
        db.close()
    assert ids == ["g-mine", "g-open"], "this session's goals plus the practice's goals in progress"


def test_project_goals_include_a_goal_made_from_another_project(tmp_path):
    """get_project_goals joined goals through sessions only, so a goal created cross-project (session_id 'cross-project',
    project_id set) never showed in the practice's open work (1.19, goal b7b089cf)."""
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        db.conn.execute(
            "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES ('s', 'x', ?, 0, 'P')",
            (time.time(),),
        )
        insert = (
            "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, status, project_id, is_completed) "
            "VALUES (?, ?, ?, '{}', ?, '{}', 'in_progress', 'P', 0)"
        )
        db.conn.execute(insert, ("g-here", "s", "made here", time.time()))
        db.conn.execute(insert, ("g-cross", "cross-project", "made from elsewhere", time.time()))
        db.conn.commit()
        out = db.goals.get_project_goals("P")
    finally:
        db.close()
    ids = {g["id"] for g in out["goals"]}
    assert {"g-here", "g-cross"} <= ids, out
