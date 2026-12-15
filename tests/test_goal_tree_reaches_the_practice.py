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
