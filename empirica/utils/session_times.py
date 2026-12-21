"""One reading of a session's stored time (goal 86f5d1ae).

``sessions.start_time`` and ``end_time`` hold three conventions in existing stores: zoned UTC ISO text (the current
writers), naive ISO text (older writers; naive local from session-create's auto-close, naive UTC from end_session) and
epoch seconds as REAL (about 3% of rows). A naive value cannot be told apart by looking at it, so this reads it as
local time, the majority writer, and says so through ``zone_known``. Every reader that subtracts, compares or displays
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
    return parsed if parsed.tzinfo else parsed.astimezone()  # naive: local, as the majority writer wrote it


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
