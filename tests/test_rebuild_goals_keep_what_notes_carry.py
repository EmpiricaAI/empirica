"""A rebuilt goal keeps what its note carries and says what the note cannot (goal d897e750, medium item).

``_rebuild_ensure_goals`` stamped every goal with the rebuild instant, left ``project_id`` NULL and ``ai_id`` empty, and reported
nothing about the fact that the note records no status: a goal note is written once at creation and never updated (lineage only
ever records "resumed"), so a completed goal rebuilds as ``in_progress`` and returns to the active list as if it were current.

The note carries the creation time and the creating AI (kept in goal_data: the goals table has no creator column); the project is recoverable from the artifacts that name the goal. The
status is NOT recoverable, so the rebuild counts those goals and marks each one rather than letting the default read as a fact.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest

import empirica.cli.command_handlers.sync_commands as sc
from empirica.data.session_database import SessionDatabase

WHEN = "2026-03-04T05:06:07+00:00"
WHEN_TS = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc).timestamp()
PID, SID = str(uuid.uuid4()), str(uuid.uuid4())


@pytest.fixture
def db(tmp_path):
    d = SessionDatabase(db_path=str(tmp_path / "s.db"))
    d.conn.execute("PRAGMA foreign_keys=OFF")
    yield d
    d.close()


def _store(monkeypatch, goals):
    class _Store:
        def discover_goals(self, *a, **k):
            return goals

    monkeypatch.setattr("empirica.core.canonical.empirica_git.goal_store.GitGoalStore", _Store)


def _goal(**data):
    return {
        "goal_id": str(uuid.uuid4()),
        "session_id": SID,
        "ai_id": "empirica",
        "created_at": WHEN,
        "goal_data": {"objective": "ship it", **data},
    }


def _row(db, gid):
    return db.conn.execute(
        "SELECT created_timestamp, project_id, status, goal_data FROM goals WHERE id = ?", (gid,)
    ).fetchone()


def test_the_creation_time_and_creator_come_from_the_note(db, monkeypatch):
    g = _goal()
    _store(monkeypatch, [g])
    rebuilt = {"goals": 0}
    sc._rebuild_ensure_goals(db, 1.0, rebuilt)
    created, _, _, data = _row(db, g["goal_id"])
    assert created == pytest.approx(WHEN_TS) and json.loads(data)["created_by_ai"] == "empirica"
    assert rebuilt["goals"] == 1


def test_the_project_is_recovered_from_the_artifacts_that_name_the_goal(db, monkeypatch):
    g = _goal()
    _store(monkeypatch, [g])
    finding = {"project_id": PID, "session_id": SID, "goal_id": g["goal_id"], "finding": "x"}
    sc._rebuild_ensure_goals(db, 1.0, {"goals": 0}, [[finding]])
    assert _row(db, g["goal_id"])[1] == PID


def test_a_goal_no_artifact_names_keeps_a_null_project(db, monkeypatch):
    g = _goal()
    _store(monkeypatch, [g])
    other = {"project_id": PID, "session_id": SID, "goal_id": str(uuid.uuid4()), "finding": "x"}
    sc._rebuild_ensure_goals(db, 1.0, {"goals": 0}, [[other]])
    assert _row(db, g["goal_id"])[1] is None, "control: only a goal an artifact names inherits its project"


def test_a_goal_whose_note_carries_a_status_keeps_it_and_is_not_flagged(db, monkeypatch):
    g = _goal(status="completed", project_id=PID)
    _store(monkeypatch, [g])
    rebuilt = {"goals": 0}
    sc._rebuild_ensure_goals(db, 1.0, rebuilt)
    _, project, status, data = _row(db, g["goal_id"])
    assert status == "completed" and project == PID
    assert "status_unknown" not in json.loads(data) and not rebuilt.get("goals_status_unknown")


def test_a_goal_whose_note_has_no_status_is_marked_and_counted(db, monkeypatch):
    g = _goal()
    _store(monkeypatch, [g])
    rebuilt = {"goals": 0}
    sc._rebuild_ensure_goals(db, 1.0, rebuilt)
    assert json.loads(_row(db, g["goal_id"])[3])["status_unknown"] is True
    assert rebuilt["goals_status_unknown"] == 1


def test_the_unknown_status_count_is_not_a_record_count(db, monkeypatch, capsys):
    """It rides in the rebuild result, so the total and the human listing must not treat it as rebuilt records."""
    monkeypatch.setattr(sc, "_rebuild_from_notes", lambda: {"goals": 2, "goals_status_unknown": 2})
    import types

    rc = sc.handle_rebuild_command(
        types.SimpleNamespace(output="json", from_notes=True, qdrant=False, qdrant_only=False, verbose=False)
    )
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["total"] == 2


def test_a_rebuilt_goal_is_local_like_every_other_rebuilt_type(db, monkeypatch):
    """1.17.12 follow-up (goal e6af2ba2): the notes carry no visibility, and the goal INSERTs took the column default
    'shared', so a local goal became eligible for Cortex after a rebuild. Every other type already comes back local."""
    g = _goal()
    _store(monkeypatch, [g])
    sc._rebuild_ensure_goals(db, 1.0, {"goals": 0})
    assert db.conn.execute("SELECT visibility FROM goals WHERE id = ?", (g["goal_id"],)).fetchone()[0] == "local"


def test_an_orphan_goal_stub_is_local_too(db, monkeypatch):
    gid = str(uuid.uuid4())
    sc._rebuild_ensure_orphan_goals(db, {gid}, [], 1.0, {"goals": 0})
    assert db.conn.execute("SELECT visibility FROM goals WHERE id = ?", (gid,)).fetchone()[0] == "local"


@pytest.mark.parametrize("atype", ["goal", "source"])
def test_a_rebuilt_goal_or_source_can_be_re_tagged_shared(atype):
    """The rebuild note says to re-tag with update-artifacts; goals and sources had no visibility field there (1.17.13)."""
    from empirica.data.artifact_fields import updatable_fields, value_problems

    assert "visibility" in updatable_fields(atype)
    assert value_problems(atype, {"visibility": "shared"}) == {} and "visibility" in value_problems(
        atype, {"visibility": "x"}
    )


def test_the_human_rebuild_output_says_it_too(capsys):
    sc._print_rebuild_human({"ok": True, "visibility_note": sc.REBUILD_VISIBILITY_NOTE}, {"goals": 1}, 1, False, None)
    assert "kept off Cortex" in capsys.readouterr().out


def test_the_engagement_comes_back_in_its_column(db, monkeypatch):
    """goals-list --engagement-id reads the column; the note carries the engagement in goal_data (1.17.21 sweep)."""
    g = _goal(engagement_id="eng-acme-01")
    _store(monkeypatch, [g])
    sc._rebuild_ensure_goals(db, 1.0, {"goals": 0})
    row = db.conn.execute("SELECT engagement_id FROM goals WHERE id = ?", (g["goal_id"],)).fetchone()
    assert row[0] == "eng-acme-01"
