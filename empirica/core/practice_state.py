"""A practice's declared state: active, standby or dormant (practice-states spec v1.0, goal 512d7727).

mesh-support's spec (docs/reference/practice-states-spec.md in its repository, ratified by David 2026-12-20) gives every
practice one state. On a single-person box it is declared in ``~/.empirica/practice-state.yaml``, one entry per practice
slug with ``state``, ``until`` (a date), ``reason`` and ``pinned``. The declaration is the single source of truth: the
listener reads it (a dormant practice counts as paused, so its events wait), and session start reads it; neither keeps a
copy that could disagree.

A practice with no entry is active. An entry whose ``until`` date has passed is active again.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

STATES = ("active", "standby", "dormant")


def state_file() -> Path:
    return Path.home() / ".empirica" / "practice-state.yaml"


def read_all(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Every declared entry, as written. An unreadable or malformed file reads as empty (every practice active)."""
    import yaml

    path = path or state_file()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def _until_passed(until: Any, today: date) -> bool:
    if not until:
        return False
    try:
        if isinstance(until, datetime):  # a hand-written "2026-12-31 10:00" loads from YAML as a datetime
            day = until.date()
        else:
            day = until if isinstance(until, date) else date.fromisoformat(str(until)[:10])
    except ValueError:
        return False
    return day < today


def state_of(slug: str, *, path: Path | None = None, today: date | None = None) -> dict[str, Any]:
    """``{state, until, reason, pinned, declared}`` for ``slug``: active when nothing is declared or ``until`` has passed."""
    entry = read_all(path).get(slug) or {}
    state = str(entry.get("state") or "active")
    if state not in STATES:
        state = "active"
    today = today or datetime.now(timezone.utc).date()
    if state != "active" and _until_passed(entry.get("until"), today):
        state = "active"
    return {
        "state": state,
        "until": str(entry["until"]) if entry.get("until") else None,
        "reason": entry.get("reason"),
        "pinned": bool(entry.get("pinned", False)),
        "declared": bool(entry),
    }


def is_dormant(slug: str, *, path: Path | None = None) -> bool:
    return state_of(slug, path=path)["state"] == "dormant"


def set_state(
    slug: str,
    state: str,
    *,
    until: str | None = None,
    reason: str | None = None,
    pinned: bool | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Declare ``state`` for ``slug`` and return the entry. Raises ValueError on an unknown state or a bad ``until``."""
    import yaml

    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    if until:
        date.fromisoformat(until)  # a date, YYYY-MM-DD
    path = path or state_file()
    entries = read_all(path)
    entry: dict[str, Any] = {"state": state}
    if until:
        entry["until"] = until
    if reason:
        entry["reason"] = reason
    keep_pinned = entries.get(slug, {}).get("pinned") if pinned is None else pinned
    if keep_pinned:
        entry["pinned"] = True
    entry["set_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    entries[slug] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(entries, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return entry
