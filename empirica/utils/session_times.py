"""One reading of a session's stored time (goal 86f5d1ae).

``sessions.start_time`` and ``end_time`` hold three conventions in existing stores: zoned UTC ISO text (the current
writers), naive ISO text (older writers; naive local from session-create's auto-close, naive UTC from end_session) and
epoch seconds as REAL (about 3% of rows). A naive value cannot be told apart by looking at it, so this reads it as UTC:
measured on core's store (2026-12-21), naive end times read as UTC give 0 sessions ending before they start, read as
local 4 do; SQLite's julianday() reads them as UTC too, so the two kinds of reader agree. ``zone_known`` says which
values were a reading rather than a statement. Every reader that subtracts, compares or displays
these values goes through here, so a mix never raises "can't subtract offset-naive and offset-aware datetimes".
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def parse_session_time(value: Any) -> datetime | None:
    """An aware datetime for a stored session time, or None when there is none or it cannot be read."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromtimestamp(float(str(value)), tz=timezone.utc)  # epoch stored as text
        except (OverflowError, OSError, ValueError):
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)  # naive: UTC (see the module docstring)


def zone_known(value: Any) -> bool:
    """Whether the stored value says its own zone (zoned text or epoch), as opposed to a naive guess."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    text = str(value or "")
    return text.endswith("Z") or "+" in text[10:] or text[10:].count("-") > 0


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def stored_now() -> str:
    """What a writer stores for 'now': zoned UTC ISO text, the one convention from 1.20.2."""
    return datetime.now(timezone.utc).isoformat()
