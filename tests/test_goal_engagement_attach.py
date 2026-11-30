"""A goal started before its CRM engagement existed can be attached later (Easy Computers via mesh-support, prop_w5px4oq7).

update-artifacts sets engagement_id on a goal: the column, the goal_data body Goal.to_dict carries, and the goal's git note
move together, or a rebuild from notes would bring the old value back. An empty value detaches. goals-list filters by it.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from empirica.cli.command_handlers import graph_commands as gcmd

NOTES: list = []


@pytest.fixture
def conn(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.execute(
        "CREATE TABLE goals (id TEXT, goal_data TEXT, objective TEXT, status TEXT, due_at TEXT, engagement_id TEXT)"
    )
    c.execute(
        "INSERT INTO goals VALUES ('g1', ?, 'o', 'in_progress', NULL, NULL)",
        (json.dumps({"metadata": {"kind": "fix"}}),),
    )
    NOTES.clear()
    from empirica.core.canonical.empirica_git import goal_note_state

    monkeypatch.setattr(
        goal_note_state, "restamp_goal_note", lambda conn, gid, action, **k: NOTES.append((gid, action, k)) or True
    )
    return c


def _set(conn, value):
    errors = []
    n = gcmd._apply_session_row(
        conn.cursor(), "goal", "g1", {"type": "goal", "id": "g1", "engagement_id": value}, errors, []
    )
    return n, errors


def test_a_goal_is_attached_to_an_engagement_in_column_body_and_note(conn):
    n, errors = _set(conn, "easy-clients-07")
    assert n == 1 and errors == []
    col, body = conn.execute("SELECT engagement_id, goal_data FROM goals").fetchone()
    assert col == "easy-clients-07" and json.loads(body)["engagement_id"] == "easy-clients-07"
    assert json.loads(body)["metadata"] == {"kind": "fix"}  # the rest of the body is kept
    assert ("g1", "engagement", {"extra": {"engagement_id": "easy-clients-07"}}) in NOTES


def test_an_empty_value_detaches(conn):
    _set(conn, "easy-clients-07")
    _set(conn, "")
    col, body = conn.execute("SELECT engagement_id, goal_data FROM goals").fetchone()
    assert col is None and json.loads(body)["engagement_id"] is None


def test_a_missing_goal_is_reported(conn):
    errors = []
    n = gcmd._apply_session_row(
        conn.cursor(), "goal", "nope", {"type": "goal", "id": "nope", "engagement_id": "e"}, errors, []
    )
    assert n == 0 and any("not found" in e for e in errors)


def test_goals_list_takes_an_engagement_filter():
    from empirica.cli.cli_core import create_argument_parser

    args = create_argument_parser().parse_args(["goals-list", "--engagement-id", "easy-clients-07"])
    assert args.engagement_id == "easy-clients-07"
