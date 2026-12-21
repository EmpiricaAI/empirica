"""Workload items from the local store, for :func:`empirica.core.workload.rank` (goal 6d62b917).

Everything that asks this practice for an action, as the item dicts ``workload.rank`` takes: open goals, pending tasks of
active goals, open unknowns and unverified assumptions (each blocking the open goal it belongs to), registered falsifiers,
untriaged notes, decisions older than :data:`GRADE_AFTER_DAYS` with no outcome, cited sources nobody has reviewed, and
messages from a mailbox poll the caller passes in (this module makes no network call).

A message's ``awaiting_reply_since`` is its ``created_at`` until Cortex exposes when it started waiting for this seat
(asked in prop_mgscn7t3). Each read stands alone: a store older than a table or column loses that kind, not the list.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

#: A decision this old with no outcome recorded is due a grade.
GRADE_AFTER_DAYS = 30
#: Ungraded decisions offered per refresh, the most retrieved first: core held 773 at once (2026-12-10), which buried the
#: rest of the list. Grading a few each time works the backlog down; listing all of it does not.
DECISIONS_PER_REFRESH = 5

_OPEN_GOAL = "status IN ('in_progress', 'planned') AND COALESCE(is_completed, 0) = 0 AND COALESCE(archived, 0) = 0"
_OPEN_GOAL_G = (
    "g.status IN ('in_progress', 'planned') AND COALESCE(g.is_completed, 0) = 0 AND COALESCE(g.archived, 0) = 0"
)


def _iso(epoch) -> str | None:
    try:
        return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[tuple]:
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.OperationalError as e:
        if "no such" not in str(e):
            logger.warning("workload: a read failed (%s): %s", e, sql[:60])  # locked or damaged, not 'nothing here'
        return []


def _impact(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _goals(conn, project_id: str, fired: set[str]) -> tuple[list[dict], set[str], set[str]]:
    goals, open_ids, active_ids = [], set(), set()
    tasks: dict[str, list[tuple]] = {}
    for gid, status, completed_ts in _rows(
        conn,
        f"SELECT s.goal_id, s.status, s.completed_timestamp FROM subtasks s JOIN goals g ON g.id = s.goal_id "
        f"WHERE g.project_id = ? AND {_OPEN_GOAL_G}",
        (project_id,),
    ):
        tasks.setdefault(gid, []).append((status, completed_ts))
    for gid, objective, status, created, due in _rows(
        conn,
        f"SELECT id, objective, status, created_timestamp, due_at FROM goals WHERE project_id = ? AND {_OPEN_GOAL}",
        (project_id,),
    ):
        mine = tasks.get(gid, [])
        last = max([created or 0] + [ts or 0 for _, ts in mine])
        goals.append(
            {
                "kind": "goal",
                "id": gid,
                "title": objective,
                "status": status,
                "created_at": _iso(created),
                "last_activity_at": _iso(last),
                "due_at": due,
                "fired": gid in fired,
                "delivered": bool(mine) and all(s in ("completed", "skipped") for s, _ in mine),
            }
        )
        open_ids.add(gid)
        if status == "in_progress":
            active_ids.add(gid)
    return goals, open_ids, active_ids


def collect(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    messages: list[dict] | None = None,
    outbox: list[dict] | None = None,
    answered: set[str] | None = None,
    is_self=None,
    read: set[str] | None = None,
    root: str | None = None,
    now: datetime | None = None,
) -> list[dict]:
    """The practice's workload items, unranked. ``messages``: proposals from ``mailbox poll`` (accepted, awaiting this seat)."""
    now = now or datetime.now(timezone.utc)
    fired: set[str] = set()
    try:
        from empirica.data.due import due_items

        fired = {str(i["id"]) for i in due_items(conn, project_id, limit=10_000, root=root, today=now.date())}
    except Exception as e:
        logger.warning("workload: due items not read: %s", e)

    items, open_goals, active_goals = _goals(conn, project_id, fired)

    for tid, gid, desc, created in _rows(
        conn,
        "SELECT s.id, s.goal_id, s.description, s.created_timestamp FROM subtasks s JOIN goals g ON g.id = s.goal_id "
        "WHERE g.project_id = ? AND g.status = 'in_progress' AND s.status NOT IN ('completed', 'skipped')",
        (project_id,),
    ):
        if gid in active_goals:
            items.append(
                {
                    "kind": "task",
                    "id": tid,
                    "title": desc,
                    "created_at": _iso(created),
                    "last_activity_at": _iso(created),
                }
            )

    for uid, text, gid, impact, created, due in _rows(
        conn,
        "SELECT id, unknown, goal_id, impact, created_timestamp, due_at FROM project_unknowns "
        "WHERE project_id = ? AND COALESCE(is_resolved, 0) = 0",
        (project_id,),
    ):
        items.append(
            {
                "kind": "unknown",
                "id": uid,
                "title": text,
                "impact": _impact(impact),
                "created_at": _iso(created),
                "last_activity_at": _iso(created),
                "due_at": due,
                "fired": uid in fired,
                "blocks": [gid] if gid in open_goals else [],
            }
        )

    for aid, text, gid, created, due in _rows(
        conn,
        "SELECT id, assumption, goal_id, created_timestamp, due_at FROM assumptions "
        "WHERE project_id = ? AND COALESCE(status, 'unverified') = 'unverified'",
        (project_id,),
    ):
        items.append(
            {
                "kind": "assumption",
                "id": aid,
                "title": text,
                "created_at": _iso(created),
                "last_activity_at": _iso(created),
                "due_at": due,
                "fired": aid in fired,
                "blocks": [gid] if gid in open_goals else [],
            }
        )

    for fid, statement, registered in _rows(
        conn,
        "SELECT id, statement, registered_at FROM falsifiers WHERE project_id = ? AND state = 'registered'",
        (project_id,),
    ):
        items.append(
            {
                "kind": "falsifier",
                "id": fid,
                "title": statement,
                "created_at": _iso(registered),
                "last_activity_at": _iso(registered),
            }
        )

    for nid, text, created in _rows(
        conn,
        "SELECT note_id, text, created_at FROM notes WHERE project_id = ? AND COALESCE(triaged, 0) = 0",
        (project_id,),
    ):
        items.append(
            {
                "kind": "note",
                "id": nid,
                "title": text,
                "created_at": _iso(created) if isinstance(created, (int, float)) else created,
            }
        )

    cutoff = now.timestamp() - GRADE_AFTER_DAYS * 86400
    for did, choice, created in _rows(
        conn,
        "SELECT id, choice, created_timestamp FROM decisions WHERE project_id = ? AND outcome IS NULL AND created_timestamp < ? "
        "ORDER BY COALESCE(retrieval_count, 0) DESC, created_timestamp LIMIT ?",
        (project_id, cutoff, DECISIONS_PER_REFRESH),
    ):
        items.append(
            {
                "kind": "decision_grade",
                "id": did,
                "title": f"grade: {choice}",
                "created_at": _iso(created),
                "last_activity_at": now.isoformat(),
            }
        )

    for sid, title, citations in _rows(
        conn,
        "SELECT s.id, s.title, COUNT(e.from_id) FROM epistemic_sources s "
        "JOIN artifact_edges e ON e.to_id = s.id AND e.relation = 'sourced_from' "
        "WHERE s.project_id = ? AND COALESCE(s.archived, 0) = 0 AND s.last_reviewed_at IS NULL GROUP BY s.id ORDER BY 3 DESC LIMIT 5",
        (project_id,),
    ):
        items.append(
            {
                "kind": "source_review",
                "id": sid,
                "title": f"review: {title} (cited {citations}x)",
                "last_activity_at": now.isoformat(),
            }
        )

    for m in messages or []:
        mid = m.get("id") or m.get("proposal_id")
        if m.get("status") not in (None, "accepted") or m.get("is_archived") or mid in (answered or set()):
            continue
        # The cockpit's mail-count rules (core/cockpit/bar.py), so the two never disagree: a collab_brief this practice has
        # read is done; a multi-target proposal counts only while this practice still owes its part, matched by its exact
        # or canonical name (a suffix match read another tenant's same-named practice as this one, 1.16.3 sweep A4).
        if m.get("type") == "collab_brief" and mid in (read or set()):
            continue
        pending = m.get("pending_targets") or []
        if pending and is_self is not None and not any(is_self(t) for t in pending):
            continue
        items.append(
            {
                "kind": "message",
                "id": mid,
                "title": m.get("title"),
                "awaiting_reply_since": m.get("created_at"),
                "created_at": m.get("created_at"),
                "last_activity_at": m.get("created_at"),
            }
        )

    items.extend(mutual_waits(messages or [], outbox or [], answered or set(), read or set(), is_self))

    for item in items:
        item.setdefault("practice", project_id)
    return items


def _open_to(p: dict, peer: str, replied: set[tuple[str, str]]) -> bool:
    """Whether my outbox proposal ``p`` still waits on ``peer``: open, addressed to it, not acked by it, not replied to."""
    if p.get("completed_at") or p.get("is_archived") or p.get("status") not in (None, "accepted"):
        return False
    if p.get("type") == "collab_brief":  # an FYI or a discussion: nothing is owed, so nobody waits on it
        return False
    if peer not in (p.get("target_claudes") or []) or peer in (p.get("target_acks") or {}):
        return False
    return ((p.get("id") or p.get("proposal_id")), peer) not in replied  # only THIS peer's reply answers it


def _when(value) -> float:
    """Epoch seconds of an ISO time (zone honoured; a naive one read as UTC), or +inf when unreadable, so it is never
    chosen as the older (1.20.1 sweep: comparing the text put 09:00+05:00 after 06:00Z)."""
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return float("inf")
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def mutual_waits(
    messages: list[dict], outbox: list[dict], answered: set[str], read: set[str], is_self=None
) -> list[dict]:
    """One item per peer that waits on my reply while I wait on its reply (roadmap 'mesh-mutual-waits', goal 39eda7df).

    Theirs: an accepted inbox message from the peer that I have not answered (a read collab_brief is not waiting).
    Mine: an open typed proposal (a request, not a collab_brief) to the peer that it has neither acknowledged nor
    replied to (an inbox message whose parent is mine). The wait starts at the older of the two: my proposal's ``pending_since`` for that peer when the
    envelope carries it (core 1.20.1), else its ``created_at``."""
    replied = {(m.get("parent_id"), m.get("source_claude")) for m in messages if m.get("parent_id")}
    theirs: dict[str, dict] = {}
    for m in messages:
        mid = m.get("id") or m.get("proposal_id")
        if m.get("status") not in (None, "accepted") or m.get("is_archived") or mid in answered:
            continue
        if m.get("type") == "collab_brief":  # an FYI owes nothing on either side (1.20.1 sweep)
            continue
        pending = m.get("pending_targets") or []
        if pending and is_self is not None and not any(is_self(t) for t in pending):
            continue  # a multi-target message whose part I have acked: not waiting on me (the message rule)
        peer = m.get("source_claude")
        if peer and (peer not in theirs or _when(m.get("created_at")) < _when(theirs[peer].get("created_at"))):
            theirs[peer] = m
    found = []
    for peer, their in sorted(theirs.items()):
        mine = [p for p in outbox if _open_to(p, peer, replied)]
        if not mine:
            continue
        oldest = min(mine, key=lambda p: _when((p.get("pending_since") or {}).get(peer) or p.get("created_at")))
        my_since = (oldest.get("pending_since") or {}).get(peer) or oldest.get("created_at")
        since = min((s for s in (my_since, their.get("created_at")) if s), key=_when, default=None)
        found.append(
            {
                "kind": "mutual_wait",
                "id": f"mutual:{peer}",
                "peer": peer,
                "title": f"you and {peer} wait on each other: they await your reply to '{their.get('title')}', "
                f"you await theirs to '{oldest.get('title')}'",
                "awaiting_reply_since": since,
                "created_at": since,
                "last_activity_at": since,
                "theirs": their.get("id") or their.get("proposal_id"),
                "mine": oldest.get("id") or oldest.get("proposal_id"),
            }
        )
    return found
