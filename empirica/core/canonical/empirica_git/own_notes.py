"""An entry with no note of its own gets one (goal 121b04f9).

The commands write an entry's note as they log it. Whatever stores an entry another way leaves it in SQLite only, and a rebuild from the
notes loses it whole: on core on 2026-12-27 that was 801 entries, from the batch path before 2026-09, and still every finding a
subagent's work was recorded as. So the POSTFLIGHT exporter writes the notes that are missing, whoever stored the entry.

The payloads carry the keys the stores write and the rebuild reads, the entry's own time and its present state. A note that exists is
never touched here, and an entry whose note was archived stays without one.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timezone

from empirica.core.canonical.empirica_git import graph_note_export as notes
from empirica.core.canonical.empirica_git.note_lifecycle import ARCHIVE_PREFIX
from empirica.core.redaction import redact_for_storage
from empirica.data.artifact_fields import ARTIFACT_NOTE_NAMESPACES, ARTIFACT_TABLES

#: Notes written in one POSTFLIGHT.
DEFAULT_NOTES = 50
#: The state of an entry a person closed, for the kinds whose closing is an invalidation.
_INVALIDATED = ("invalidation_reason", "invalidated_at", "invalidated_by")


def _iso(value) -> str | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    return str(value) if value else None


def _finding(row: dict) -> dict:
    text = redact_for_storage(row["finding"])
    done = bool(row.get("is_resolved"))
    return {
        "finding": text,
        "impact": row.get("impact"),
        "subject": redact_for_storage(row.get("subject")),
        "finding_data": {"finding": text, "impact": row.get("impact")},
        "is_resolved": done,
        "resolution": row.get("resolution"),
        "superseded_by": row.get("superseded_by"),
        "resolution_kind": row.get("resolution_kind"),
        "resolved_at": _iso(row.get("resolved_timestamp")) if done else None,
    }


def _unknown(row: dict) -> dict:
    done = bool(row.get("is_resolved"))
    due = {"due_at": row["due_at"]} if row.get("due_at") else {}
    return {
        "unknown": redact_for_storage(row["unknown"]),
        "resolved": done,
        "resolved_by": row.get("resolved_by"),
        "resolved_at": _iso(row.get("resolved_timestamp")) if done else None,
    } | due


def _invalidation(row: dict) -> dict:
    return {"is_invalidated": True} | {k: row.get(k) for k in _INVALIDATED} if row.get("is_invalidated") else {}


def _dead_end(row: dict) -> dict:
    said = {k: redact_for_storage(row.get(k)) for k in ("approach", "why_failed")}
    return said | _invalidation(row)


def _mistake(row: dict) -> dict:
    said = ("mistake", "why_wrong", "prevention", "cost_estimate", "root_cause_vector")
    return {k: redact_for_storage(row.get(k)) for k in said} | _invalidation(row)


def _decision(row: dict) -> dict:
    said = {k: redact_for_storage(row.get(k)) for k in ("choice", "rationale", "alternatives")}
    state = ("confidence_at_decision", "reversibility", "outcome", "outcome_assessed_at", "regret_score")
    return said | {k: row.get(k) for k in state}


def _assumption(row: dict) -> dict:
    due = {"due_at": row["due_at"]} if row.get("due_at") else {}
    state = ("confidence", "status", "resolved_timestamp", "resolution_finding_id")
    return {"assumption": redact_for_storage(row["assumption"])} | {k: row.get(k) for k in state} | due


_PAYLOADS: dict[str, Callable[[dict], dict]] = {
    "finding": _finding,
    "unknown": _unknown,
    "dead_end": _dead_end,
    "mistake": _mistake,
    "decision": _decision,
    "assumption": _assumption,
}


def without_a_note(conn, root: str) -> dict[str, list[str]]:
    """{kind: the ids in the store with neither a note nor an archived one, oldest first}. Raises NotesUnreadable when git cannot
    list the notes, which is never to be taken for "there are none"."""
    listed = notes._git(["for-each-ref", "--format=%(refname)", "refs/notes/empirica/", f"{ARCHIVE_PREFIX}/"], root)
    if not listed or listed.returncode != 0:
        raise notes.NotesUnreadable("the entries' own notes could not be listed")
    noted: dict[str, set[str]] = {}
    for ref in listed.stdout.split():
        namespace, _, artifact_id = ref.rpartition("/")
        noted.setdefault(namespace.rpartition("/")[2], set()).add(artifact_id)
    out = {}
    for kind in _PAYLOADS:
        table, id_col = ARTIFACT_TABLES[kind]
        there = noted.get(ARTIFACT_NOTE_NAMESPACES[kind], set())
        rows = conn.execute(f"SELECT {id_col} FROM {table} ORDER BY created_timestamp").fetchall()
        out[kind] = [
            r[0] for r in rows if r[0] and r[0] not in there and re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z-]*", r[0])
        ]
    return out


def export_missing_notes(conn, root: str, *, limit: int | None = DEFAULT_NOTES, full: bool = False) -> dict:
    """Write a note for ``limit`` of the entries that have none (all of them when ``full``). ``{"written", "failed", "remaining"}``."""
    missing = [(kind, artifact_id) for kind, ids in without_a_note(conn, root).items() for artifact_id in ids]
    batch = missing if full or limit is None else missing[:limit]
    who = dict(conn.execute("SELECT session_id, ai_id FROM sessions").fetchall()) if batch else {}
    written = failed = 0
    for kind, artifact_id in batch:
        table, id_col = ARTIFACT_TABLES[kind]
        found = conn.execute(f"SELECT * FROM {table} WHERE {id_col} = ?", (artifact_id,))
        names = [d[0] for d in found.description]
        row = dict(zip(names, found.fetchone(), strict=True))
        payload = {
            f"{kind}_id": artifact_id,
            "project_id": row.get("project_id"),
            "session_id": row.get("session_id"),
            "ai_id": row.get("created_by_ai") or who.get(row.get("session_id")) or "unknown",
            "created_at": _iso(row.get("created_timestamp")),
            "goal_id": row.get("goal_id"),
            "subtask_id": row.get("subtask_id"),
        } | _PAYLOADS[kind](row)
        if notes._write_note(root, f"empirica/{ARTIFACT_NOTE_NAMESPACES[kind]}/{artifact_id}", payload):
            written += 1
        else:
            failed += 1
            break  # no commit yet, or git refuses: the next run tries again
    return {"written": written, "failed": failed, "remaining": len(batch) < len(missing) or failed > 0}
