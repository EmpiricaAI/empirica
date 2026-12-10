"""Workload collectors over a real store (goal 6d62b917): what asks this practice for an action becomes ranked items."""

from __future__ import annotations

import json
import time

import pytest

from empirica.data.session_database import SessionDatabase
from empirica.data.workload_items import collect

PID = "proj-1"
DAY = 86400


@pytest.fixture
def db(tmp_path):
    database = SessionDatabase(db_path=str(tmp_path / "sessions.db"))
    yield database
    database.close()


def _goal(conn, gid, status="in_progress", due=None, age_days=1):
    conn.execute(
        "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, is_completed, goal_data, status, project_id, due_at)"
        " VALUES (?, 's', ?, '{}', ?, 0, '{}', ?, ?, ?)",
        (gid, f"goal {gid}", time.time() - age_days * DAY, status, PID, due),
    )


def _task(conn, tid, gid, status):
    conn.execute(
        "INSERT INTO subtasks (id, goal_id, description, status, epistemic_importance, created_timestamp, completed_timestamp,"
        " subtask_data) VALUES (?, ?, ?, ?, 'medium', ?, ?, '{}')",
        (tid, gid, f"task {tid}", status, time.time() - DAY, time.time() if status == "completed" else None),
    )


def test_each_kind_is_collected_and_closed_work_is_not(db):
    c = db.conn
    _goal(c, "g-active")
    _goal(c, "g-done-tasks")
    _task(c, "t1", "g-done-tasks", "completed")
    _goal(c, "g-closed", status="completed")
    _task(c, "t2", "g-active", "pending")
    c.execute(
        "INSERT INTO project_unknowns (id, project_id, session_id, goal_id, unknown, is_resolved, created_timestamp, unknown_data)"
        " VALUES ('u1', ?, 's', 'g-active', 'open question', 0, ?, '{}')",
        (PID, time.time()),
    )
    c.execute(
        "INSERT INTO notes (note_id, session_id, project_id, text, created_at, triaged) VALUES ('n1', 's', ?, 'a doubt', ?, 0)",
        (PID, time.time()),
    )
    c.execute(
        "INSERT INTO decisions (id, choice, rationale, project_id, session_id, created_timestamp)"
        " VALUES ('d-old', 'chose A', 'r', ?, 's', ?)",
        (PID, time.time() - 40 * DAY),
    )
    c.execute(
        "INSERT INTO decisions (id, choice, rationale, project_id, session_id, created_timestamp)"
        " VALUES ('d-new', 'chose B', 'r', ?, 's', ?)",
        (PID, time.time() - 2 * DAY),
    )
    c.commit()
    messages = [{"id": "prop_x", "title": "please look", "status": "accepted", "created_at": "2026-12-09T10:00:00Z"}]
    items = {i["id"]: i for i in collect(c, PID, messages=messages)}
    assert {"g-active", "g-done-tasks", "t2", "u1", "n1", "d-old", "prop_x"} <= set(items)
    assert "g-closed" not in items and "d-new" not in items and "t1" not in items
    assert items["g-done-tasks"]["delivered"] is True and not items["g-active"].get("delivered")
    assert items["u1"]["blocks"] == ["g-active"]
    assert items["prop_x"]["kind"] == "message" and items["prop_x"]["awaiting_reply_since"] == "2026-12-09T10:00:00Z"
    assert items["d-old"]["kind"] == "decision_grade"
    assert all(i.get("practice") == PID for i in items.values())


def test_a_store_missing_a_table_or_column_still_collects_the_rest(db):
    db.conn.execute("DROP TABLE falsifiers")
    _goal(db.conn, "g1")
    db.conn.commit()
    assert [i["id"] for i in collect(db.conn, PID)] == ["g1"]


def test_the_items_rank(db):
    from empirica.core.workload import rank

    _goal(db.conn, "g1", due="2020-01-01")
    db.conn.commit()
    ranked = rank(collect(db.conn, PID))
    assert ranked[0]["id"] == "g1" and ranked[0]["action"] in ("do_now", "ask")
    json.dumps(ranked)  # serialisable for --output json and for Cortex


def test_ungraded_decisions_come_a_few_at_a_time_most_retrieved_first(db):
    for n in range(8):
        db.conn.execute(
            "INSERT INTO decisions (id, choice, rationale, project_id, session_id, created_timestamp, retrieval_count)"
            " VALUES (?, 'c', 'r', ?, 's', ?, ?)",
            (f"d{n}", PID, time.time() - 60 * DAY, n),
        )
    db.conn.commit()
    got = [i["id"] for i in collect(db.conn, PID) if i["kind"] == "decision_grade"]
    assert got == ["d7", "d6", "d5", "d4", "d3"]


def test_mail_follows_the_cockpit_rules(db):
    """Answered, read-FYI and acked-by-us mail does not wait; an unread brief (a question can be sent as one) does; another
    tenant's same-named practice still owing its part is not this practice (second pass)."""
    from empirica.core.cockpit.bar import _names

    def msg(mid, typ="code_change_request", **extra):
        return {"id": mid, "type": typ, "status": "accepted", "created_at": "2026-12-01T00:00:00Z", **extra}

    msgs = [
        msg("p-read-fyi", "collab_brief"),
        msg("p-unread-question", "collab_brief"),
        msg("p-answered"),
        msg("p-acked", pending_targets=["empirica.philipp.empirica"]),
        msg("p-mine", pending_targets=["empirica.david.empirica"]),
    ]
    items = {
        i["id"]: i
        for i in collect(
            db.conn, PID, messages=msgs, answered={"p-answered"}, read={"p-read-fyi"},
            is_self=lambda w: _names("empirica", w, "empirica.david.empirica"),
        )
    }  # fmt: skip
    assert set(items) >= {"p-unread-question", "p-mine"}
    assert not {"p-read-fyi", "p-answered", "p-acked"} & set(items)
    assert items["p-unread-question"]["awaiting_reply_since"]


def test_skipped_tasks_are_not_open_and_count_as_done(db):
    _goal(db.conn, "g1")
    _task(db.conn, "t-done", "g1", "completed")
    _task(db.conn, "t-skip", "g1", "skipped")
    db.conn.commit()
    items = {i["id"]: i for i in collect(db.conn, PID)}
    assert "t-skip" not in items and items["g1"]["delivered"] is True
