"""Which Empirica sessions ran in a host conversation or thread (goal c923896f, ecodex-lab prop_n6ypdg7pp5gyrkhevn4obqihnq).

A host (Claude Code, codex) knows its own conversation or thread id; ``sessions.practitioner_id`` records it at
session-create (Claude Code's from CLAUDE_CODE_SESSION_ID, another harness's from ``--host-session-id``). The files under
~/.empirica keyed by host id are internal and go when a session ends; this is the durable read.

The answer is never "one session": a host thread can span several (each compaction starts one), so every match comes back
in start order with its lifecycle timestamps. Absence has two meanings, kept apart: ``none`` (this store records host ids,
since ``recorded_since``, and this one is not among them) and ``unrecorded`` (the store has never recorded one, so absence
proves nothing).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _iso(ts: Any) -> str | None:
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
    return str(ts)


def _zoneless(value: Any) -> bool:
    """A text timestamp with no zone. end_time has three writers in three conventions (naive local, naive UTC, zoned UTC;
    goal for the writers logged 2026-12-19), so a naive value cannot be converted honestly: it is passed through and named."""
    if not isinstance(value, str) or not value:
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is None
    except ValueError:
        return True


def sessions_for_host(conn, host_session_id: str) -> dict[str, Any]:
    """Every session in this store that ran in ``host_session_id``, oldest first, with ``state`` found / none / unrecorded."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    if "practitioner_id" not in cols:
        return {"state": "unrecorded", "recorded_since": None, "sessions": [],
                "note": "this store predates host-session recording (1.17.23): absence here proves nothing"}  # fmt: skip
    since_row = conn.execute(
        "SELECT MIN(start_time) FROM sessions WHERE practitioner_id IS NOT NULL AND practitioner_id != ''"
    ).fetchone()
    recorded_since = _iso(since_row[0]) if since_row else None
    has_reflexes = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reflexes'").fetchone()
    activity = (
        "(SELECT COUNT(*) FROM reflexes r WHERE r.session_id = s.session_id AND r.phase = 'POSTFLIGHT'), "
        "(SELECT MAX(r.timestamp) FROM reflexes r WHERE r.session_id = s.session_id)"
        if has_reflexes
        else "NULL, NULL"
    )
    rows = conn.execute(
        f"SELECT s.session_id, s.ai_id, s.project_id, s.start_time, s.end_time, s.parent_session_id, s.instance_id, {activity} "
        "FROM sessions s WHERE s.practitioner_id = ? ORDER BY s.start_time, s.rowid",
        (host_session_id,),
    ).fetchall()
    sessions = [
        {
            "session_id": r[0],
            "ai_id": r[1],
            "project_id": r[2],
            "started_at": _iso(r[3]),
            "ended_at": _iso(r[4]),
            "ended": r[4] is not None,
            "postflights": r[7],
            "last_activity_at": _iso(r[8]),
            "parent_session_id": r[5],
            "instance_id": r[6],
            # fields stored without a zone, as stored: do not read them as UTC
            "zone_unknown": [name for name, raw in (("started_at", r[3]), ("ended_at", r[4])) if _zoneless(raw)],
        }
        for r in rows
    ]
    if sessions:
        state = "found"
    elif recorded_since:
        state = "none"
    else:
        state = "unrecorded"
    return {"state": state, "recorded_since": recorded_since, "sessions": sessions}
