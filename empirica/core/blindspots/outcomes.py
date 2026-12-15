"""Blindspot outcome resolution — the POSTFLIGHT learning half (T4).

Closes the loop the CHECK advisory opened: a surfaced blindspot is advanced to
``acknowledged`` (its flagged task got engaged) or ``dismissed`` (the goal closed
with the task still bare — you proceeded past the nudge). That makes
``blindspot-report``'s acknowledge/dismiss rates real, which is what tunes how
loud the detector earns the right to be.

``regretted`` — the training label (a *dismissed* blindspot that later became a
mistake/dead-end) — is applied automatically by ``apply_blindspot_regret`` at
POSTFLIGHT (goal-level correlation, causally ordered); ``mark_blindspot_regretted``
is the direct-subtask primitive it and callers use.

All fail-open — the blindspot machinery must never affect POSTFLIGHT.
"""

from __future__ import annotations

import logging
import time

from empirica.utils.fail_loud import warn_unless_missing_table

from .intent_gap import _TERMINAL_GOAL_STATUS

logger = logging.getLogger(__name__)

_ENGAGED_TASK_STATUS = frozenset({"completed", "complete", "done"})


def resolve_blindspot_outcomes(db, session_id: str) -> int:
    """Advance this session's ``surfaced`` blindspots at POSTFLIGHT.

    For each subtask with a surfaced blindspot, re-read the goal tree:
    - **engaged** (the subtask now has a finding, unknown, dead_end, or a complete
      status) → ``acknowledged`` — the practitioner did something with the flagged
      task (the nudge, or the work, addressed it).
    - else, if the **parent goal is terminal** but the subtask stayed bare →
      ``dismissed`` — the goal closed while the flagged gap was ignored.
    - else → stay ``surfaced`` (work may still be in-flight; don't dismiss early).

    Fail-open: returns the number of rows updated, or 0 on any error.
    """
    try:
        # Surfaced in any session of this practice, not only this one: a compaction starts a new session, and blindspots
        # raised before it stayed 'surfaced' for ever (1.19, goal b7b089cf). Each is judged against the goal tree of the
        # session that raised it, where its goal lives.
        cur = db.conn.execute(
            "SELECT DISTINCT session_id, subtask_id FROM blindspot_events WHERE outcome = 'surfaced' AND ("
            "session_id = ? OR session_id IN (SELECT s2.session_id FROM sessions s1 JOIN sessions s2 "
            "ON s2.project_id = s1.project_id WHERE s1.session_id = ? AND s1.project_id IS NOT NULL))",
            (session_id, session_id),
        )
        surfaced = [(row[0], row[1]) for row in cur.fetchall()]
        if not surfaced:
            return 0

        # (session_id, subtask_id) -> (engaged, goal_terminal)
        state: dict = {}
        for event_session in {sess for sess, _ in surfaced}:
            for goal in db.goals.get_goal_tree(event_session) or []:
                gterm = (goal.get("status") or "").strip().lower() in _TERMINAL_GOAL_STATUS
                for st in goal.get("subtasks") or []:
                    engaged = (
                        bool(st.get("findings") or st.get("unknowns") or st.get("dead_ends"))
                        or (st.get("status") or "").strip().lower() in _ENGAGED_TASK_STATUS
                    )
                    state[(event_session, st.get("subtask_id"))] = (engaged, gterm)

        now = time.time()
        updated = 0
        for event_session, sid in surfaced:
            engaged, gterm = state.get((event_session, sid), (False, False))
            outcome = "acknowledged" if engaged else ("dismissed" if gterm else None)
            if outcome is None:
                continue
            db.conn.execute(
                "UPDATE blindspot_events SET outcome = ?, resolved_timestamp = ? "
                "WHERE session_id = ? AND subtask_id = ? AND outcome = 'surfaced'",
                (outcome, now, event_session, sid),
            )
            updated += 1
        if updated:
            db.conn.commit()
        return updated
    except Exception as e:
        warn_unless_missing_table(logger, "blindspots.resolve_blindspot_outcomes", e)
        return 0


def mark_blindspot_regretted(db, session_id: str, subtask_id: str) -> int:
    """Flip a ``dismissed`` blindspot to ``regretted`` — the training label.

    Called when a mistake or dead-end lands on a subtask that had a dismissed
    blindspot (we warned, it was ignored, and the gap bit). Fail-open; returns
    rows updated. The automatic trigger (``apply_blindspot_regret``, run at
    POSTFLIGHT) shipped alongside this; that path runs its own scoped UPDATE,
    so this remains the direct/manual entry point.
    """
    try:
        cur = db.conn.execute(
            "UPDATE blindspot_events SET outcome = 'regretted', resolved_timestamp = ? "
            "WHERE session_id = ? AND subtask_id = ? AND outcome = 'dismissed'",
            (time.time(), session_id, subtask_id),
        )
        db.conn.commit()
        return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    except Exception as e:
        warn_unless_missing_table(logger, "blindspots.mark_blindspot_regretted", e)
        return 0


def apply_blindspot_regret(db, session_id: str) -> int:
    """Auto-flip dismissed blindspots to ``regretted`` — the training label.

    For each ``dismissed`` blindspot, if a mistake (``mistakes_made``) or dead-end
    (``project_dead_ends``) with the same ``goal_id`` was logged *after* the
    blindspot was dismissed (``resolved_timestamp``), the warned-about gap bit:
    flip it to ``regretted``. The ``created_timestamp > resolved_timestamp`` guard
    enforces the causal order (the mistake came after the dismissal). Cross-
    transaction by construction — both the dismissal and the mistake persist.

    Fail-open: returns rows flipped, or 0 on any error (including absent tables on
    a partial DB). Runs at POSTFLIGHT after ``resolve_blindspot_outcomes``.
    """
    try:
        dismissed = db.conn.execute(
            "SELECT goal_id, subtask_id, resolved_timestamp FROM blindspot_events "
            "WHERE session_id = ? AND outcome = 'dismissed'",
            (session_id,),
        ).fetchall()
        if not dismissed:
            return 0

        flipped = 0
        now = time.time()
        for goal_id, subtask_id, resolved_ts in dismissed:
            since = resolved_ts or 0
            mistake_hit = db.conn.execute(
                "SELECT 1 FROM mistakes_made WHERE session_id = ? AND goal_id = ? AND created_timestamp > ? "
                "AND COALESCE(epistemic_source, '') != 'harvested' LIMIT 1",
                (session_id, goal_id, since),
            ).fetchone()
            dead_end_hit = None
            if not mistake_hit:
                dead_end_hit = db.conn.execute(
                    "SELECT 1 FROM project_dead_ends WHERE session_id = ? "
                    "AND (goal_id = ? OR subtask_id = ?) AND created_timestamp > ? "
                    "AND COALESCE(epistemic_source, '') != 'harvested' LIMIT 1",
                    (session_id, goal_id, subtask_id, since),
                ).fetchone()
            if mistake_hit or dead_end_hit:
                db.conn.execute(
                    "UPDATE blindspot_events SET outcome = 'regretted', resolved_timestamp = ? "
                    "WHERE session_id = ? AND goal_id = ? AND subtask_id = ? AND outcome = 'dismissed'",
                    (now, session_id, goal_id, subtask_id),
                )
                flipped += 1
        if flipped:
            db.conn.commit()
        return flipped
    except Exception as e:
        warn_unless_missing_table(logger, "blindspots.apply_blindspot_regret", e)
        return 0
