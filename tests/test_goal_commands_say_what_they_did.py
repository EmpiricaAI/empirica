"""The goal commands practices use most, run with every option and compared with the store (goal c4d36b1f).

Found on 2026-12-28 by running them: a goal could wait for itself, dependencies that did not parse were dropped behind an ok, a search
without its index reported that there is nothing, and --run-preflight loaded a module that does not exist."""

from __future__ import annotations

import json
import sqlite3
import sys

import pytest

from tests.practice_box import _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]

# ruff: noqa: F811 (a test takes the fixture it imports by name)

CLI = (sys.executable, "-m", "empirica.cli.cli_core")


@pytest.fixture
def lab(box):
    practice, run = box
    session = _preflight(run)["session_id"]

    def say(*command, code=0):
        done = run(*CLI, *command, "--output", "json")
        assert done.returncode == code, done.stdout + done.stderr[-400:]
        return json.loads(done.stdout)

    def rows(query, *values):
        store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
        store.row_factory = sqlite3.Row
        return [dict(r) for r in store.execute(query, values)]

    def goal(objective, *more, **kw):
        return say("goals-create", "--session-id", session, "--objective", objective, *more, **kw)

    return say, rows, goal, run


def test_a_goal_and_its_tasks_are_stored_as_said(lab):
    say, rows, goal, _ = lab
    made = goal(
        "Ünï goal", "--description", "BODY **md**", "--scope-breadth", "0.7", "--scope-duration", "0.6", "--scope-coordination", "0.5",
        "--success-criteria", '["first", "second"]', "--estimated-complexity", "0.4", "--constraints", '["no network"]',
        "--metadata", '{"k": "v"}', "--kind", "fix", "--due", "2030-01-02", "--status", "planned", "--engagement-id", "eng-1",
    )["goal_id"]  # fmt: skip
    (row,) = rows("SELECT * FROM goals")
    data = json.loads(row["goal_data"])
    assert (row["objective"], row["description"], row["status"], row["due_at"]) == (
        "Ünï goal",
        "BODY **md**",
        "planned",
        "2030-01-02",
    )
    assert json.loads(row["scope"]) == {"breadth": 0.7, "duration": 0.6, "coordination": 0.5}
    assert (data["constraints"], data["metadata"], data["estimated_complexity"]) == (
        ["no network"],
        {"k": "v", "kind": "fix"},
        0.4,
    )
    assert (row["engagement_id"], data["engagement_id"]) == ("eng-1", "eng-1")
    assert [c["description"] for c in data["success_criteria"]] == ["first", "second"]
    first = say(
        "goals-add-task",
        "--goal-id",
        made,
        "--description",
        "T1",
        "--importance",
        "high",
        "--kind",
        "fix",
        "--estimated-tokens",
        "500",
    )
    second = say(
        "goals-add-task",
        "--goal-id",
        made[:8],
        "--description",
        "T2",
        "--dependencies",
        json.dumps([first["task_id"][:8]]),
    )
    assert second["goal_id"] == made
    one, two = rows("SELECT * FROM subtasks ORDER BY created_timestamp")
    assert (
        one["goal_id"],
        one["epistemic_importance"],
        one["estimated_tokens"],
        json.loads(one["subtask_data"])["kind"],
    ) == (made, "high", 500, "fix")
    assert two["goal_id"] == made and json.loads(two["subtask_data"])["dependencies"] == [first["task_id"]]


@pytest.mark.parametrize(
    ("option", "value"),
    [("--constraints", "x y"), ("--constraints", '{"a": 1}'), ("--metadata", "[1]"), ("--metadata", "{broken")],
)
def test_an_option_that_is_no_json_is_refused_and_nothing_is_made(lab, option, value):
    _say, rows, goal, _ = lab
    said = goal("G", option, value, code=1)
    assert option in said["error"] and rows("SELECT * FROM goals") == []


@pytest.mark.parametrize("value", ["not json", '"text"', '["ghost-task-id"]'])
def test_a_task_that_would_wait_for_nothing_is_refused(lab, value):
    say, rows, goal, _ = lab
    made = goal("G")["goal_id"]
    assert (
        "--dependencies"
        in say("goals-add-task", "--goal-id", made, "--description", "T", "--dependencies", value, code=1)["error"]
    )
    assert rows("SELECT * FROM subtasks") == []


def test_goals_wait_for_others_and_never_for_themselves(lab):
    say, rows, goal, _ = lab
    a, b, c = (goal(f"Goal {name} about {name * 5}", "--force")["goal_id"] for name in "abc")
    say("goals-add-dependency", "--goal-id", a[:8], "--depends-on", b[:8], "--type", "informs", "--description", "why")
    say("goals-add-dependency", "--goal-id", b, "--depends-on", c)
    stored = [
        tuple(r.values())
        for r in rows("SELECT goal_id, depends_on_goal_id, dependency_type, description FROM goal_dependencies")
    ]
    assert sorted(stored) == sorted([(a, b, "informs", "why"), (b, c, "blocks", None)])
    for goal_id, other in ((a, a), (b, a), (c, a)):
        refused = say("goals-add-dependency", "--goal-id", goal_id, "--depends-on", other, code=1)
        assert "Circular" in refused["error"] and goal_id[:8] in refused["detail"]
    assert "already exists" in say("goals-add-dependency", "--goal-id", a, "--depends-on", b, code=1)["error"]
    assert len(rows("SELECT * FROM goal_dependencies")) == 2


def test_a_search_without_the_index_still_finds_what_is_there(lab):
    say, _rows, goal, run = lab
    made = goal("Repair the harbour crane", "--description", "It stopped **twice**")["goal_id"]
    task = say("goals-add-task", "--goal-id", made, "--description", "Order a new crane rope")["task_id"]
    goal("Something else entirely")
    found = say("goals-search", "CRANE")
    assert found["searched_by"] == "words" and [r["id"] for r in found["results"]] == [task, made]
    assert [r["id"] for r in say("goals-search", "crane twice")["results"]] == [made]
    assert [r["id"] for r in say("goals-search", "crane", "--type", "task")["results"]] == [task]
    assert say("goals-search", "crane", "--type", "goal", "--status", "completed")["results"] == []
    seen = run(*CLI, "goals-search", "crane").stdout
    assert "Repair the harbour crane" in seen and "Order a new crane rope" in seen
    assert say("goals-search", "crane", "--project-id", "00000000-0000-0000-0000-000000000000")["results"] == []


def test_a_goal_is_claimed_by_the_first_characters_of_its_id(lab):
    say, _rows, goal, run = lab
    made = goal("G")["goal_id"]
    said = say("goals-claim", "--goal-id", made[:8], "--create-branch")
    assert said["goal_id"] == made and run("git", "branch", "--show-current").stdout.strip() == said["branch_name"]
