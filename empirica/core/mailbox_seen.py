"""Which mesh messages a practice has read, recorded on this machine (goal f5148923).

Cortex keeps no read marker on a proposal, so an FYI collab_brief, which needs no reply, stayed in the cockpit's mail count
until someone archived it. `empirica mailbox show` records the id here for the practice reading it, and the cockpit's
count drops a collab_brief once read (David, 2026-11-25). Best-effort: a store that cannot be read is empty, and a write
that fails changes nothing but the count.

Two readers are kept apart (goal fb1b5b1f, David 2026-12-12): ``ai`` (the practice, via `mailbox show`) and ``human`` (the
person, via the cockpit's messages view). The cockpit's count follows the human: an FYI the AI read but the person never
saw stays counted.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

MAX_IDS = 1000


READERS = ("ai", "human")


def _path(ai_id: str, home: Path | None = None, reader: str = "ai") -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", ai_id) or "_"
    base = (home or Path.home()) / ".empirica" / "mailbox_seen"
    # The person's reads live in their own folder: a suffix let the AI file of 'foo.human' be the human file of 'foo'.
    return (base if reader == "ai" else base / reader) / f"{safe}.json"


def _read(path: Path) -> dict[str, float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        ids = data.get("ids") if isinstance(data, dict) else None
        return {str(k): float(v) for k, v in ids.items()} if isinstance(ids, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def mark_seen(ai_id: str, proposal_id: str, *, home: Path | None = None, reader: str = "ai") -> None:
    """Record that ``reader`` (the practice's AI, or the human) has read ``proposal_id``; keeps the newest MAX_IDS. Never raises."""
    if not (ai_id and proposal_id) or reader not in READERS:
        return
    path = _path(ai_id, home, reader)
    ids = _read(path)
    ids[proposal_id] = time.time()
    if len(ids) > MAX_IDS:
        ids = dict(sorted(ids.items(), key=lambda kv: kv[1])[-MAX_IDS:])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ids": ids}), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def seen_ids(ai_id: str, *, home: Path | None = None, reader: str = "ai") -> set[str]:
    """The ids ``reader`` has read for this practice on this machine."""
    return set(_read(_path(ai_id, home, reader))) if ai_id and reader in READERS else set()
