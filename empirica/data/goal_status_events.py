"""Stamping the transaction onto goal status history (migration 087).

Triggers on ``goals`` record every creation, status change and archive change, whoever writes it, but a trigger cannot
know the transaction making the change. A writer that does know it takes a mark before its change and stamps the rows
written after the mark for that goal, so another writer's change a moment earlier keeps its own (NULL) transaction. A
1-second time window used before did not (1.19 pre-publish sweep, goal f88852d2).
"""

from __future__ import annotations

import logging
import sqlite3

logger = logging.getLogger(__name__)


def event_mark(conn: sqlite3.Connection) -> int | None:
    """The highest event id now, or None when the store has no events table (a store before migration 087)."""
    try:
        return conn.execute("SELECT COALESCE(MAX(id), 0) FROM goal_status_events").fetchone()[0]
    except Exception:  # never fail the change being described; no mark means nothing is stamped
        return None


def stamp(
    conn: sqlite3.Connection,
    goal_id: str,
    mark: int | None,
    transaction_id: str | None = None,
    to_status: str | None = None,
) -> int:
    """Stamp ``transaction_id`` (the open transaction when None) onto ``goal_id``'s unstamped events after ``mark``.

    ``to_status`` narrows it to the transition the caller made: the mark is taken outside the write lock, so another
    writer's change to the same goal can land after it. Returns the rows stamped: 0 with no transaction or no events
    table. Never raises: stamping must not fail the change it describes. The caller commits.
    """
    if mark is None:
        return 0
    if transaction_id is None:
        try:
            from empirica.utils.session_resolver import read_active_transaction

            transaction_id = read_active_transaction()
        except Exception:
            transaction_id = None
    if not transaction_id:
        return 0
    try:
        sql = "UPDATE goal_status_events SET transaction_id = ? WHERE goal_id = ? AND transaction_id IS NULL AND id > ?"
        params: tuple = (transaction_id, goal_id, mark)
        if to_status:
            sql += " AND to_status = ?"
            params += (to_status,)
        cur = conn.execute(sql, params)
        return cur.rowcount or 0
    except Exception as e:
        logger.warning(f"goal status events not stamped with the transaction: {e}")
        return 0
