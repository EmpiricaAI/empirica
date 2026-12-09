"""A bibliography for a goal or a document (goal e48f3a0f, asked by research 2026-12-09).

Research's client deliverables need every claim traceable to what was read: each entry carries a number, the title, the
address (URL or path), the date it was read (a web snapshot's fetch date, else when the source was registered) and the
snapshot's hash, so a reader can check the copy we read against the page today.

- A goal's bibliography: the sources cited (sourced_from) by the goal's artifacts (its goal_id, or an attached_to edge
  to it), in order of first citation.
- A document's: the registered sources whose address appears in its text, in order of appearance.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

_TABLES = ("project_findings", "project_unknowns", "assumptions", "decisions", "project_dead_ends", "mistakes_made")


def _goal_artifacts(conn, goal_id: str) -> set[str]:
    ids: set[str] = set()
    for table in _TABLES:
        try:
            ids |= {str(r[0]) for r in conn.execute(
                f"SELECT id FROM {table} WHERE goal_id = ? OR goal_id LIKE ?", (goal_id, f"{goal_id}%"))}  # fmt: skip
        except Exception:
            continue
    try:
        ids |= {str(r[0]) for r in conn.execute(
            "SELECT from_id FROM artifact_edges WHERE relation = 'attached_to' AND (to_id = ? OR to_id LIKE ?)",
            (goal_id, f"{goal_id}%"))}  # fmt: skip
    except Exception:
        return ids  # a store without artifact_edges: only goal_id links the goal's artifacts
    return ids


def _sources(conn) -> dict[str, dict]:
    try:
        cur = conn.execute(
            "SELECT id, title, source_url, canonical_path, content_hash, discovered_at, source_metadata "
            "FROM epistemic_sources"
        )
    except Exception:
        return {}
    names = [d[0] for d in cur.description]
    return {str(r[0]): dict(zip(names, r, strict=False)) for r in cur.fetchall()}


def _resolve(ref: str, sources: dict[str, dict]) -> str | None:
    """A cited id as stored (full, or a prefix of 8 or more characters) to the source's full id."""
    if ref in sources:
        return ref
    if len(ref) >= 8:
        hits = [sid for sid in sources if sid.startswith(ref)]
        return hits[0] if len(hits) == 1 else None
    return None


def _date(value) -> str | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value), tz=timezone.utc).date().isoformat()
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except (ValueError, OSError):
        return None


def _entry(number: int, src: dict) -> dict:
    try:
        meta = json.loads(src.get("source_metadata") or "{}")
    except (TypeError, ValueError):
        meta = {}
    snap = (meta or {}).get("snapshot") if isinstance(meta, dict) else None
    url = str(src.get("source_url") or "")
    address = url if url.startswith(("http://", "https://")) else (src.get("canonical_path") or url or None)
    if address and " " in str(address) and not _is_path(str(address)):
        address = None  # a title in the address field: there is no address to give (sources-check suggests one)
    content_hash = str(src.get("content_hash") or "")
    return {
        "number": number,
        "id": src["id"],
        "title": src.get("title") or address,
        "address": address,
        "read": _date((snap or {}).get("fetched_at")) or _date(src.get("discovered_at")),
        "snapshot": content_hash[: len("sha256:") + 8] if content_hash.startswith("sha256:") else None,
    }


def for_goal(conn, goal_id: str) -> list[dict]:
    """The sources a goal's artifacts cite, in order of first citation."""
    artifacts = _goal_artifacts(conn, goal_id)
    sources = _sources(conn)
    first: dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT from_id, to_id, created_at FROM artifact_edges WHERE relation = 'sourced_from' ORDER BY created_at"
        ).fetchall()
    except Exception:
        rows = []
    for from_id, to_id, created in rows:
        if str(from_id) not in artifacts:
            continue
        sid = _resolve(str(to_id), sources)
        if sid and sid not in first:
            first[sid] = str(created or "")
    ordered = sorted(first, key=lambda sid: first[sid])
    return [_entry(i, sources[sid]) for i, sid in enumerate(ordered, 1)]


def _is_path(value: str) -> bool:
    """An absolute path or a file:// address: a space in it is part of a folder name, not a title (Drive folders)."""
    return value.startswith(("/", "file://", "~/"))


_ADDRESS_CHAR = re.compile(r"[A-Za-z0-9_./%~+-]")
#: Characters that, touching the address, make it part of a longer word ('olddocs/x.md', 'https://x.com/abc').
_WORD_CHAR = re.compile(r"[A-Za-z0-9_%~+-]")


def _find_whole(text: str, address: str) -> int:
    """Where ``address`` appears in ``text`` as a whole address, or -1: not inside a longer one (https://mistral.ai/
    in https://mistral.ai/news/x, docs/x.md in olddocs/x.md; 1.18.2 sweep). A sentence's full stop may follow it."""
    start = 0
    while (i := text.find(address, start)) >= 0:
        before = text[i - 1] if i else ""
        after = text[i + len(address) : i + len(address) + 2]
        # A slash may precede a relative address (./docs/x.md, ../docs) and follow any (a trailing slash); a letter,
        # digit or dash may not touch either end; a full stop ends it unless an address character follows (second pass).
        touches_after = bool(after) and (
            bool(_WORD_CHAR.match(after[0]))
            or (after[0] in "./" and bool(_ADDRESS_CHAR.match(after[1:2] or " ")))  # more path after a dot or slash
        )
        touches_before = bool(before) and bool(_WORD_CHAR.match(before))
        if not touches_before and before == "/" and not address.startswith(("http://", "https://", "/")):
            token = re.split(r"[\s(\[<\"']", text[:i])[-1]
            touches_before = "://" in token  # a relative path inside a web address is not that path (third pass)
        if not touches_before and not touches_after:
            return i
        start = i + 1
    return -1


def for_document(conn, path: Path, root: Path | None = None) -> list[dict]:
    """The registered sources whose address appears in the document's text, in order of appearance."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    found: dict[str, int] = {}
    for sid, src in _sources(conn).items():
        spots = []
        for loc in {src.get("source_url"), src.get("canonical_path")}:
            loc = str(loc or "").removeprefix("file://")
            if len(loc) < 6 or (" " in loc and not _is_path(loc)):
                continue  # a title in the address field, or too short to find safely
            candidates = [loc]
            if root and Path(loc).is_absolute():
                try:
                    candidates.append(str(Path(loc).relative_to(Path(root))))
                except ValueError:
                    pass
            spots += [i for c in candidates if (i := _find_whole(text, c)) >= 0]
        if spots:
            found[sid] = min(spots)
    sources = _sources(conn)
    ordered = sorted(found, key=lambda sid: found[sid])
    return [_entry(i, sources[sid]) for i, sid in enumerate(ordered, 1)]


def render(entries: list[dict], fmt: str = "markdown") -> str:
    """Numbered lines: 'N. Title. Address. Read YYYY-MM-DD. Snapshot sha256:xxxxxxxx.'"""
    if fmt == "json":
        return json.dumps(entries, indent=2)
    lines = []
    for e in entries:
        parts = [f"{e['number']}. {e['title']}.", f"{e['address']}." if e.get("address") else "No address recorded."]
        parts.append(f"Read {e['read']}." if e.get("read") else "")
        parts.append(f"Snapshot {e['snapshot']}." if e.get("snapshot") else "")
        lines.append(" ".join(p for p in parts if p))
    return "\n".join(lines)
