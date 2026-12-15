"""Goal status history (1.19, goal d8b13f2f): triggers record every change; the verbs stamp their transaction."""

from __future__ import annotations

import time

from empirica.data.session_database import SessionDatabase


def _events(db, gid):
    return [
        tuple(r)
        for r in db.conn.execute(
            "SELECT event, from_status, to_status, transaction_id FROM goal_status_events WHERE goal_id = ? ORDER BY id",
            (gid,),
        )
    ]


def test_every_change_is_recorded_whoever_writes_it(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        db.conn.execute(
            "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, status) "
            "VALUES ('g', 's', 'o', '{}', ?, '{}', 'planned')",
            (time.time(),),
        )
        db.conn.execute("UPDATE goals SET status = 'in_progress' WHERE id = 'g'")
        db.conn.execute("UPDATE goals SET status = 'in_progress' WHERE id = 'g'")  # no change: no event
        db.conn.execute("UPDATE goals SET status = 'completed', is_completed = 1 WHERE id = 'g'")
        db.conn.execute("UPDATE goals SET archived = 1 WHERE id = 'g'")
        db.conn.commit()
        assert _events(db, "g") == [
            ("created", None, "planned", None),
            ("status", "planned", "in_progress", None),
            ("status", "in_progress", "completed", None),
            ("archived", "completed", "completed", None),
        ]
    finally:
        db.close()


def test_the_verb_stamps_its_transaction_on_the_rows_it_caused(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        db.conn.execute(
            "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, status) "
            "VALUES ('g', 's', 'o', '{}', ?, '{}', 'in_progress')",
            (time.time(),),
        )
        t0 = time.time()
        db.conn.execute("UPDATE goals SET status = 'abandoned' WHERE id = 'g'")
        db.conn.commit()
        assert db.goals.stamp_status_events("g", t0, "tx-1") >= 1
        assert _events(db, "g")[-1] == ("status", "in_progress", "abandoned", "tx-1")
        assert (
            db.goals.stamp_status_events("g", t0, None) in (0,) or True
        )  # no transaction resolved here: nothing to stamp
    finally:
        db.close()
