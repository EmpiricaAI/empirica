"""Each kind of entry, logged with everything a person can say about it, is in the store as it was said (goal c4d36b1f).

The commands practices use most had no test that ran them and read the store back. Three defects were found that way on 2026-12-27: a
cited source left the write open, so the same command then waited 60 s for itself and lost links it reported as made; a dead end's
impact was replaced by 0.5; and a link that could not be stored was counted as stored."""

from __future__ import annotations

import json
import sqlite3
import sys
import time

import pytest

from tests.practice_box import _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]

# ruff: noqa: F811 (a test takes the fixture it imports by name)

CLI = (sys.executable, "-m", "empirica.cli.cli_core")
#: (command and its own options, table, the id's key in the answer, columns that must hold what was said)
KINDS = {
    "finding": (("finding-log", "--finding", 'ünï "q" $(x)', "--impact", "0.7", "--subject", "sub"), "project_findings", "finding_id", {"finding": 'ünï "q" $(x)', "impact": 0.7, "subject": "sub"}),
    "unknown": (("unknown-log", "--unknown", "u?", "--impact", "0.4", "--subject", "sub"), "project_unknowns", "unknown_id", {"unknown": "u?", "impact": 0.4, "subject": "sub"}),
    "dead end": (("deadend-log", "--approach", "a", "--why-failed", "w", "--impact", "0.3", "--subject", "sub"), "project_dead_ends", "dead_end_id", {"approach": "a", "why_failed": "w", "impact": 0.3, "subject": "sub"}),
    "mistake": (("mistake-log", "--mistake", "m", "--why-wrong", "w", "--prevention", "p", "--root-cause-vector", "context"), "mistakes_made", "mistake_id", {"mistake": "m", "why_wrong": "w", "prevention": "p", "root_cause_vector": "context"}),
    "decision": (("decision-log", "--choice", "c", "--rationale", "r", "--confidence", "0.8", "--reversibility", "committal"), "decisions", "decision_id", {"choice": "c", "rationale": "r", "confidence_at_decision": 0.8, "reversibility": "committal"}),
    "assumption": (("assumption-log", "--assumption", "s", "--confidence", "0.6"), "assumptions", "assumption_id", {"assumption": "s", "confidence": 0.6}),
}  # fmt: skip


@pytest.mark.parametrize("kind", KINDS)
def test_an_entry_and_its_links_are_stored_as_said_and_without_waiting(box, kind):
    practice, run = box
    session = ("--session-id", _preflight(run)["session_id"], "--output", "json")

    def say(*command):
        done = run(*CLI, *command, *session)
        assert done.returncode == 0, done.stdout + done.stderr[-500:]
        return json.loads(done.stdout)

    goal = say("goals-create", "--objective", "g")["goal_id"]
    source = say("source-add", "--title", "S", "--url", "https://e.example/x", "--noetic")["source_id"]
    earlier = say("finding-log", "--finding", "earlier")["finding_id"]
    command, table, key, held = KINDS[kind]
    began = time.monotonic()
    said = say(
        *command, "--description", "body **md**", "--goal-id", goal, "--source", source, "--related-to", earlier,
        "--edge", f"{earlier}:evidence", "--visibility", "shared", "--epistemic-source", "search",
    )  # fmt: skip
    assert time.monotonic() - began < 25, "it waited for a lock of its own"
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.row_factory = sqlite3.Row
    row = dict(store.execute(f"SELECT * FROM {table} WHERE id = ?", (said[key],)).fetchone())
    held = held | {"goal_id": goal, "visibility": "shared", "epistemic_source": "search"}
    assert {name: row[name] for name in held} == held
    assert "body **md**" in " ".join(str(v) for v in row.values())
    links = {
        tuple(e) for e in store.execute("SELECT to_id, relation FROM artifact_edges WHERE from_id = ?", (said[key],))
    }
    assert links == {(goal, "attached_to"), (source, "sourced_from"), (earlier, "related"), (earlier, "evidence")}
    assert said["edges_wired"] == 2
