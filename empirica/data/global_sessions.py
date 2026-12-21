"""Closing sessions in the workspace registry (``global_sessions``), and reconciling the rows that were never closed (goal 119e2972).

A session is registered in ``~/.empirica/workspace/workspace.db`` when it is created, and nothing closed it: every path that ends a
session wrote ``end_time`` to the practice's own database only. By 2026-10-29 the registry held 10,870 active rows against 1,053
closed ones, the closed ones all from before April 2026. Readers take the most recent *active* row, and ``projects-unregister
--local`` counted the dead rows as references.

:func:`close_global_sessions` is called wherever a session ends. :func:`plan_reconcile` / :func:`apply_reconcile` close the
backlog (``doctor --reconcile-sessions``): an active row is closed when its session ended in its practice's database, when the
session is absent from every database it names, or when its practice is gone from disk. A database that cannot be read is
*unknown* and its rows stay active: unknown is not ended.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path

logger = logging.getLogger(__name__)


def workspace_db_path() -> Path:
    return Path.home() / ".empirica" / "workspace" / "workspace.db"


def close_global_sessions(session_ids: Iterable[str], *, closed_at: float | None = None) -> int:
    """Mark these sessions closed in the registry. Returns how many rows changed; never raises (a session still ends when the
    registry cannot be written, and the warning says so)."""
    ids = [s for s in session_ids if s]
    path = workspace_db_path()
    if not ids or not path.exists():
        return 0
    try:
        conn = sqlite3.connect(str(path), timeout=5)
        try:
            from empirica.data.repositories.workspace_db import ensure_global_sessions_closed_at

            ensure_global_sessions_closed_at(conn)
            cur = conn.executemany(
                "UPDATE global_sessions SET status = 'closed', closed_at = ? WHERE session_id = ? AND status = 'active'",
                [(closed_at or time.time(), s) for s in ids],
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("global session registry not updated for %d ended session(s): %s", len(ids), e)
        return 0


def _ended_at(value) -> float | None:
    if value in (None, ""):
        return None
    from empirica.utils.session_times import parse_session_time

    parsed = parse_session_time(value)  # epoch REAL rows read too (they fell back to 'now')
    return parsed.timestamp() if parsed else time.time()  # ended, at a time we cannot read: closed now


def _local_state(db: Path, session_id: str) -> tuple[str, float | None]:
    """('ended', when) | ('live', last reflex or None) | ('absent', None) for one practice database; raises sqlite3.Error when unreadable."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    try:
        for table in ("sessions", "subagent_sessions"):
            try:
                row = conn.execute(f"SELECT end_time FROM {table} WHERE session_id = ?", (session_id,)).fetchone()
            except sqlite3.OperationalError as e:
                if "no such table" in str(e):
                    continue
                raise
            if row is not None:
                return ("ended", _ended_at(row[0])) if row[0] else ("live", _last_reflex(conn, session_id))
        return "absent", None
    finally:
        conn.close()


def _last_reflex(conn: sqlite3.Connection, session_id: str) -> float | None:
    """When the session last measured anything in this practice. The registry's last_activity is written only when the
    session registers again or switches project, so a long-lived session at work in one practice keeps its creation time
    there; its reflexes are the activity it actually leaves (one live pane's session was two months old)."""
    try:
        (when,) = conn.execute("SELECT MAX(timestamp) FROM reflexes WHERE session_id = ?", (session_id,)).fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e) or "no such column" in str(e):
            return None
        raise
    return when if isinstance(when, (int, float)) else None


#: A session the practice store still calls live but that has done nothing for this long is closed in the registry: its
#: process ended without saying so. Registering again (`_register_session_globally`, at session-create or the
#: auto-heal mirror) reopens it; a session that measures nothing for this long and never registers again stays closed.
STALE_DAYS = 30


def plan_reconcile(conn: sqlite3.Connection, *, stale_days: int = STALE_DAYS) -> dict:
    """What a reconcile would close, and why. Reads only."""
    import time

    cutoff = time.time() - stale_days * 86400
    paths = dict(conn.execute("SELECT id, trajectory_path FROM global_projects").fetchall())
    columns = {row[1] for row in conn.execute("PRAGMA table_info(global_sessions)")}
    seen_sql = (
        "COALESCE(last_activity, created_at)" if "last_activity" in columns else "created_at"
    )  # an older registry
    rows = conn.execute(
        f"SELECT session_id, origin_project_id, current_project_id, {seen_sql} FROM global_sessions WHERE status = 'active'"
    ).fetchall()
    close: list[dict] = []
    counts = {"active": len(rows), "ended": 0, "absent": 0, "practice_gone": 0, "live": 0, "stale": 0, "unknown": 0}
    unknown_dbs: dict[str, str] = {}
    for session_id, origin, current, seen in rows:
        project_ids = [p for p in dict.fromkeys((current, origin)) if p]
        dbs, gone = [], 0
        for pid in project_ids:
            traj = paths.get(pid)
            if not traj or not Path(traj).exists():
                gone += 1
                continue
            # Older registrations stored the project root, not <root>/.empirica (session_resolver handles both): reading
            # <root>/sessions/sessions.db found nothing and closed every session of such a practice as absent (1.16.1 sweep).
            base = Path(traj) if Path(traj).name == ".empirica" else Path(traj) / ".empirica"
            dbs.append(base / "sessions" / "sessions.db")
        states = []
        for db in dbs:
            if not db.exists():
                states.append(("absent", None))
                continue
            try:
                states.append(_local_state(db, session_id))
            except sqlite3.Error as e:
                unknown_dbs[str(db)] = str(e)
                states.append(("unknown", None))
        ended = [when for state, when in states if state == "ended"]
        if any(state == "live" for state, _ in states):
            seen_at = [
                w for w in (seen, *(when for state, when in states if state == "live")) if isinstance(w, (int, float))
            ]
            if seen_at and max(seen_at) < cutoff:
                # Never ended in its practice either: the process died. Closed in the registry only (1.16.2 sweep).
                counts["stale"] += 1
                close.append({"session_id": session_id, "reason": "stale", "closed_at": None, "seen": seen})
            else:
                counts["live"] += 1
        elif ended:
            counts["ended"] += 1
            close.append(
                {
                    "session_id": session_id,
                    "reason": "ended",
                    "closed_at": max(w or 0 for w in ended) or None,
                    "seen": seen,
                }
            )
        elif any(state == "unknown" for state, _ in states):
            counts["unknown"] += 1
        elif states:
            counts["absent"] += 1
            close.append({"session_id": session_id, "reason": "absent", "closed_at": None, "seen": seen})
        else:  # no project id, or every practice it names is gone from disk
            counts["practice_gone"] += 1
            close.append({"session_id": session_id, "reason": "practice_gone", "closed_at": None, "seen": seen})
    return {"counts": counts, "close": close, "unknown_dbs": unknown_dbs}


def apply_reconcile(conn: sqlite3.Connection, plan: dict) -> int:
    """Close what the plan names, in one transaction, keeping a row active that was closed or reopened since the plan."""
    from empirica.data.repositories.workspace_db import ensure_global_sessions_closed_at

    ensure_global_sessions_closed_at(conn)
    now = time.time()
    columns = {row[1] for row in conn.execute("PRAGMA table_info(global_sessions)")}
    seen_sql = "COALESCE(last_activity, created_at)" if "last_activity" in columns else "created_at"
    with conn:
        # A row whose registry time moved since the plan registered again (which writes last_activity): it stays open.
        cur = conn.executemany(
            "UPDATE global_sessions SET status = 'closed', closed_at = ? WHERE session_id = ? AND status = 'active'"
            f" AND (? IS NULL OR {seen_sql} IS ?)",
            [
                (item["closed_at"] or now, item["session_id"], 1 if "seen" in item else None, item.get("seen"))
                for item in plan["close"]
            ],
        )
    return cur.rowcount
