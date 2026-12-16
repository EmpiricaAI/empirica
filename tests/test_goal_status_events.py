"""Goal status history (1.19, goal d8b13f2f): triggers record every change; the writer that knows the transaction stamps
it onto exactly the rows its change wrote (1.19 pre-publish sweep, goal f88852d2)."""

from __future__ import annotations

import time

import pytest

from empirica.core.goals.repository import GoalRepository
from empirica.core.goals.types import Goal
from empirica.data import goal_status_events as gse
from empirica.data.session_database import SessionDatabase


def _criterion():
    from empirica.cli.command_handlers.goal_commands import _parse_criterion_entry

    return _parse_criterion_entry("done")


def _events(conn, gid):
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT event, from_status, to_status, transaction_id FROM goal_status_events WHERE goal_id = ? ORDER BY id",
            (gid,),
        )
    ]


@pytest.fixture
def db(tmp_path):
    d = SessionDatabase(db_path=str(tmp_path / "s.db"))
    yield d
    d.close()


def _insert(db, gid, status):
    db.conn.execute(
        "INSERT INTO goals (id, session_id, objective, scope, created_timestamp, goal_data, status) "
        "VALUES (?, 's', 'o', '{}', ?, '{}', ?)",
        (gid, time.time(), status),
    )


def test_every_change_is_recorded_whoever_writes_it(db):
    _insert(db, "g", "planned")
    db.conn.execute("UPDATE goals SET status = 'in_progress' WHERE id = 'g'")
    db.conn.execute("UPDATE goals SET status = 'in_progress' WHERE id = 'g'")  # no change: no event
    db.conn.execute("UPDATE goals SET status = 'completed', is_completed = 1 WHERE id = 'g'")
    db.conn.execute("UPDATE goals SET archived = 1 WHERE id = 'g'")
    db.conn.commit()
    assert _events(db.conn, "g") == [
        ("created", None, "planned", None),
        ("status", "planned", "in_progress", None),
        ("status", "in_progress", "completed", None),
        ("archived", "completed", "completed", None),
    ]


def test_the_stamp_covers_only_the_rows_written_after_the_mark(db):
    """A change made a moment earlier by another writer keeps its own (NULL) transaction: a 1-second time window stamped
    the goal's created event and an earlier change with the later transaction (sweep finding)."""
    _insert(db, "g", "planned")
    db.conn.execute("UPDATE goals SET status = 'blocked' WHERE id = 'g'")  # another writer, same second
    mark = gse.event_mark(db.conn)
    db.conn.execute("UPDATE goals SET status = 'in_progress' WHERE id = 'g'")
    assert gse.stamp(db.conn, "g", mark, "tx-B") == 1
    assert _events(db.conn, "g") == [
        ("created", None, "planned", None),
        ("status", "planned", "blocked", None),
        ("status", "blocked", "in_progress", "tx-B"),
    ]


def test_no_transaction_stamps_nothing(db):
    _insert(db, "g", "planned")
    assert gse.stamp(db.conn, "g", 0, "") == 0
    assert _events(db.conn, "g")[0][3] is None


def test_a_store_without_the_events_table_is_left_alone(tmp_path):
    import sqlite3

    conn = sqlite3.connect(str(tmp_path / "bare.db"))
    assert gse.event_mark(conn) is None
    assert gse.stamp(conn, "g", None, "tx") == 0


def test_a_goal_created_planned_has_one_true_first_entry(tmp_path):
    """save_goal wrote the default in_progress and the starting status came after: the history claimed a state the goal
    never held (sweep finding)."""
    repo = GoalRepository(db_path=str(tmp_path / "s.db"))
    goal = Goal.create(objective="o", success_criteria=[_criterion()])
    assert repo.save_goal(goal, "s", transaction_id="tx-1", status="planned")
    assert _events(repo.db.conn, goal.id) == [("created", None, "planned", "tx-1")]


def test_a_goal_saved_into_another_practice_keeps_that_practice(tmp_path):
    """goals-create --project-id P saves under a session id that has no row in P's store; project_id came only from that
    row, so it was NULL and the practice-wide reads could never see the goal (sweep finding)."""
    repo = GoalRepository(db_path=str(tmp_path / "s.db"))
    goal = Goal.create(objective="o", success_criteria=[_criterion()])
    assert repo.save_goal(goal, "cross-project", project_id="P")
    assert repo.db.conn.execute("SELECT project_id FROM goals WHERE id = ?", (goal.id,)).fetchone()[0] == "P"


def test_a_concurrent_change_after_the_mark_keeps_its_own_transaction(db):
    """The mark is taken outside the write lock, so another writer's change to the same goal could land between the mark
    and this verb's change; the stamp takes only the transition this verb made (1.19.0 sweep leftover, cd279a45)."""
    _insert(db, "g", "in_progress")
    mark = gse.event_mark(db.conn)
    db.conn.execute("UPDATE goals SET status = 'blocked' WHERE id = 'g'")  # another process, inside the window
    db.conn.execute("UPDATE goals SET status = 'completed' WHERE id = 'g'")  # this verb's change
    assert gse.stamp(db.conn, "g", mark, "tx-mine", to_status="completed") == 1
    assert _events(db.conn, "g")[1:] == [
        ("status", "in_progress", "blocked", None),
        ("status", "blocked", "completed", "tx-mine"),
    ]
