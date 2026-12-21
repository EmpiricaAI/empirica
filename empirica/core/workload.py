"""One ranked workload list: what asks this practice for an action, in the order to take it (goal 6d62b917).

David, 2026-12-10: "a dynamic self-evaluated workload list". Core owns the ranking; Cortex vendors this file unchanged
for connector seats and ``GET /v1/workload``, so it is pure and stdlib-only: :func:`rank` reads no database and does no
I/O. The collectors that build the items live elsewhere (core's read the local store; Cortex's read its own).

An item is a dict; absent fields count as None:

- ``kind``: goal, task, message, unknown, assumption, falsifier, source_review, note, decision_grade
- ``id``, ``title``, ``practice``
- ``created_at``, ``last_activity_at``: ISO timestamps
- ``due_at``: an ISO date, or ``after:<tag>``; ``fired``: True when the date has come or the release is tagged
- ``impact``: 0 to 1
- ``blocks``, ``blocked_by``: goal ids
- ``awaiting_reply_since``: ISO, for a message that needs this practice's answer
- ``delivered``: True when the work is done (every task closed, a commit or result cited) but the item is still open

Each ranked item gains ``score``, ``reasons`` (why, in words a person reads) and ``action``: ``do_now``, ``ask``
(snooze or drop: the practitioner decides), ``close`` (a suggestion; nothing closes itself), or ``later``. Every result
carries :data:`RANKING_VERSION`; ``tests/fixtures/workload_cases.json`` holds items and the order and actions they must
give, so a copy that drifts fails a case rather than differing silently.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

#: Bumped whenever a rule below changes, together with the fixture's expected results.
RANKING_VERSION = 2  # 2: after:<tag> counts as a date; 'blocks' needs the goal listed open; epoch timestamps

#: Planned work this many days past its date with no activity since is asked about, not pushed.
STALE_OVERDUE_DAYS = 14
#: Open work with no date and no activity for this many days is asked about.
UNTOUCHED_DAYS = 30

_KIND_WEIGHT = {
    "mutual_wait": 1.0,  # two practices each waiting on the other
    "message": 0.9,  # a peer or person is waiting
    "falsifier": 0.7,
    "goal": 0.6,
    "task": 0.6,
    "unknown": 0.5,
    "assumption": 0.5,
    "decision_grade": 0.4,
    "source_review": 0.3,
    "note": 0.3,
}


def _when(value) -> datetime | None:
    """An ISO date or timestamp, or epoch seconds, as an aware datetime; None for anything else (including ``after:<tag>``)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not value or not isinstance(value, str) or value.startswith("after:"):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.combine(date.fromisoformat(value[:10]), datetime.min.time())
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _days(since: datetime | None, now: datetime) -> float | None:
    return None if since is None else (now - since).total_seconds() / 86400


def _assess(item: dict, now: datetime, open_goals: set[str]) -> tuple[float, list[str], str]:
    kind = item.get("kind") or ""
    impact = item.get("impact")
    impact = float(impact) if isinstance(impact, (int, float)) else 0.5
    score = _KIND_WEIGHT.get(kind, 0.3) * 0.5 + impact * 0.5
    reasons: list[str] = []

    waiting = _days(_when(item.get("awaiting_reply_since")), now)
    if kind == "mutual_wait":  # two practices each waiting on the other: neither moves until one replies
        reasons.append(f"you and {item.get('peer')} each wait on the other ({waiting or 0:.0f} day(s)): reply first")
        return 2.5 + min(waiting or 0, 30) / 30, reasons, "do_now"
    if kind == "message" and waiting is not None:
        reasons.append(f"awaiting your reply for {waiting:.0f} day(s)")
        return 2.0 + min(waiting, 30) / 30, reasons, "do_now"

    if item.get("delivered"):
        reasons.append("the work looks delivered but the item is still open")
        return 1.5 + impact * 0.1, reasons, "close"

    last = _when(item.get("last_activity_at")) or _when(item.get("created_at"))
    idle = _days(last, now)
    due = _when(item.get("due_at"))
    overdue = _days(due, now) if due else None

    if item.get("fired") or (overdue is not None and overdue >= 0):
        if overdue is not None and overdue > STALE_OVERDUE_DAYS and idle is not None and idle > STALE_OVERDUE_DAYS:
            reasons.append(f"{overdue:.0f} days past its date with no activity: snooze it or drop it")
            return 1.2 + impact * 0.1, reasons, "ask"
        reasons.append("due" if overdue is None else f"due {overdue:.0f} day(s) ago")
        return 1.8 + min(overdue or 0, 30) / 100 + impact * 0.1, reasons, "do_now"

    blocks = [g for g in (item.get("blocks") or []) if g in open_goals]
    if kind in ("unknown", "assumption") and blocks:
        reasons.append(f"blocks {len(blocks)} open goal(s)")
        score += 0.3 * min(len(blocks), 3)

    if item.get("blocked_by"):
        reasons.append("blocked by other work")
        score -= 0.4

    waits_on_release = str(item.get("due_at") or "").startswith("after:")  # dated by a release, not undated (v2)
    if due is None and not waits_on_release and idle is not None and idle > UNTOUCHED_DAYS:
        reasons.append(f"untouched for {idle:.0f} days and no date: still wanted?")
        return 1.0 + impact * 0.1, reasons, "ask"

    if not reasons:
        reasons.append(f"impact {impact:.1f}")
    return score, reasons, "later"


def rank(items: list[dict], now: datetime | None = None) -> list[dict]:
    """``items`` ranked highest first, each a copy carrying ``score``, ``reasons``, ``action`` and ``ranking_version``.

    Ties break on due date (sooner first, none last), then age (older first), then id, so the order is the same on every
    machine for the same items and ``now``."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    open_goals = {str(i.get("id")) for i in items if i.get("kind") == "goal"}
    ranked = []
    for item in items:
        score, reasons, action = _assess(item, now, open_goals)
        ranked.append(
            {**item, "score": round(score, 4), "reasons": reasons, "action": action, "ranking_version": RANKING_VERSION}
        )

    far = datetime.max.replace(tzinfo=timezone.utc)

    def order(r: dict):
        return (
            -r["score"],
            _when(r.get("due_at")) or far,
            _when(r.get("created_at")) or far,
            str(r.get("id") or ""),
        )

    return sorted(ranked, key=order)


def top_actionable(ranked: list[dict], n: int = 5, max_asks: int = 2) -> list[dict]:
    """What to show where space is short (session start, compaction): do_now and close items first, then goals in progress,
    then at most ``max_asks`` 'still wanted?' questions. Old questions filled all five places on core's first run and hid
    the goals being worked; they belong to a gardening pass, not to resuming work (goal 7882d4a3). Ranking is unchanged."""
    first = [r for r in ranked if r.get("action") in ("do_now", "close")]
    active = [
        r for r in ranked if r.get("action") == "later" and r.get("kind") == "goal" and r.get("status") == "in_progress"
    ]
    asks = [r for r in ranked if r.get("action") == "ask"][:max_asks]
    return (first + active + asks)[:n]
