"""Which Empirica sessions ran in a host conversation or thread (goal c923896f, ecodex-lab prop_n6ypdg7pp5gyrkhevn4obqihnq).

A host (Claude Code, codex) knows its own conversation or thread id. Two columns record it: ``sessions.practitioner_id``
(Claude Code's, from CLAUDE_CODE_SESSION_ID, or any harness's from ``session-create --host-session-id``) and
``sessions.instance_id`` (codex sets EMPIRICA_INSTANCE_ID to its thread id; a Claude Code pane's instance id is a pane name
such as tmux_21, never id-shaped). Each match says which column it came from (``matched_on``). The files under
~/.empirica keyed by host id are internal and go when a session ends; this is the durable read.

The answer is never "one session": a host thread can span several (each compaction starts one), so every match comes back
in start order with its lifecycle timestamps. Absence has two meanings, kept apart: ``none`` (this store records host ids,
since ``recorded_since``, and this one is not among them) and ``unrecorded`` (the store has never recorded one, so absence
proves nothing).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

#: A host conversation or thread id: Claude Code's are UUIDs, codex's are UUID-shaped (v7). Pane and display instance ids
#: (tmux_21, x11:..., a practice name) are not, so an id-shaped instance_id is a host id.
_HOST_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


def is_host_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_HOST_ID.match(value.strip()))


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
    starts = [
        start
        for start, practitioner, instance in conn.execute(
            "SELECT start_time, practitioner_id, instance_id FROM sessions"
        )
        if (practitioner or "").strip() or is_host_id(instance)
    ]
    recorded_since = _iso(min(starts, key=str)) if starts else None
    has_reflexes = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reflexes'").fetchone()
    activity = (
        "(SELECT COUNT(*) FROM reflexes r WHERE r.session_id = s.session_id AND r.phase = 'POSTFLIGHT'), "
        "(SELECT MAX(r.timestamp) FROM reflexes r WHERE r.session_id = s.session_id)"
        if has_reflexes
        else "NULL, NULL"
    )
    rows = conn.execute(
        f"SELECT s.session_id, s.ai_id, s.project_id, s.start_time, s.end_time, s.parent_session_id, s.instance_id, {activity}, "
        "CASE WHEN s.practitioner_id = ? THEN 'practitioner_id' ELSE 'instance_id' END "
        "FROM sessions s WHERE s.practitioner_id = ? OR (? AND s.instance_id = ?) ORDER BY s.start_time, s.rowid",
        # an instance_id counts only when it is id-shaped: `--host-session tmux_21` listed a pane's sessions as a
        # thread's (1.20.0 sweep)
        (host_session_id, host_session_id, 1 if is_host_id(host_session_id) else 0, host_session_id),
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
            "matched_on": r[9],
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


def pointer_files_naming(session_id: str, home: Any = None) -> list[dict[str, Any]]:
    """The ~/.empirica pointer files that name ``session_id`` (active_session_*, active_work_*, instance_projects/*), newest
    first, with their dates. A session named only here, and in no store, is a stale pointer, not a session."""
    from pathlib import Path

    base = Path(home or Path.home()) / ".empirica"
    out = []
    candidates = [
        *base.glob("active_session_*"),
        *base.glob("active_work_*.json"),
        *base.glob("instance_projects/*.json"),
    ]
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if session_id not in text:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        out.append({"file": str(path), "written_at": _iso(mtime), "_mtime": mtime})
    out.sort(key=lambda d: -d["_mtime"])
    for d in out:
        d.pop("_mtime")
    return out


def current_identity(conn=None, home: Any = None, environ: Any = None) -> dict[str, Any]:
    """Which host conversation this process runs in, which Empirica session it is bound to, and where each answer came
    from: so a person (or a GUI) never has to assume a host id and an Empirica id are the same thing."""
    import json
    import os
    from pathlib import Path

    env = os.environ if environ is None else environ
    host_type, host_id, host_source = "none", None, None
    try:
        from empirica.utils.session_resolver import get_claude_session_id

        claude = get_claude_session_id() if environ is None else (env.get("CLAUDE_CODE_SESSION_ID") or None)
    except Exception:
        claude = None
    if claude:
        host_type, host_id = "claude-code", claude
        host_source = (
            "CLAUDE_CODE_SESSION_ID" if env.get("CLAUDE_CODE_SESSION_ID") == claude else "terminal session file"
        )
    elif env.get("CODEX_THREAD_ID"):
        host_type, host_id, host_source = "codex", env["CODEX_THREAD_ID"], "CODEX_THREAD_ID"
    elif is_host_id(env.get("EMPIRICA_INSTANCE_ID")):
        host_type, host_id, host_source = "codex", env["EMPIRICA_INSTANCE_ID"], "EMPIRICA_INSTANCE_ID"

    base = Path(home or Path.home()) / ".empirica"
    bindings = []
    keys = [
        k
        for k in (
            host_id,
            env.get("EMPIRICA_INSTANCE_ID"),
            env.get("TMUX_PANE") and f"tmux_{env['TMUX_PANE'].lstrip('%')}",
        )
        if k
    ]
    for key in dict.fromkeys(keys):
        for path in (
            base / f"active_work_{key}.json",
            base / "instance_projects" / f"{key}.json",
            base / f"active_session_{key}",
        ):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            sid = data.get("empirica_session_id") or data.get("session_id")
            if sid:
                bindings.append(
                    {"file": str(path), "empirica_session_id": sid, "written_at": _iso(path.stat().st_mtime)}
                )
    bound = bindings[0]["empirica_session_id"] if bindings else None
    exists = is_open = None
    if bound and conn is not None:
        row = conn.execute("SELECT end_time FROM sessions WHERE session_id = ?", (bound,)).fetchone()
        exists = row is not None
        is_open = exists and row[0] is None
    disagree = len({b["empirica_session_id"] for b in bindings}) > 1
    return {
        "host_type": host_type,
        "host_id": host_id,
        "host_id_source": host_source,
        "empirica_session_id": bound,
        "bindings": bindings,
        "bindings_disagree": disagree,
        "session_in_store": exists,
        "session_open": is_open,
    }
