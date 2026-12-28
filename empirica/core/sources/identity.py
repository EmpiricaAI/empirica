"""When two registrations are the same source (goal e193e39b).

A source is a place; its content is a version of it. Nothing looked for an existing one when a source was registered, so the same page or
file became another source each time: 83 of 709 in seven practices on one machine (2026-12-27).

* a web page: its address, without scheme, sign-in, default port and trailing slash. What follows # stays: it can name the message or the
  document in an app, and nothing tells that from a heading;
* any other address with a scheme (``record:org/contact/42``): that address;
* a file: where it lies on this machine, symbolic links followed. Registered with an address on the web beside it, it is still the file.

Two things taken for one are worse than one thing registered twice: a citation would point at the wrong document. So nothing else counts.
Not the content: two files from one template are two. Not the same path in another worktree: two agents each commit their own REPORT.md.
The place is worked out from the address a source has now, never stored: a stored one went stale when a source was pointed elsewhere.

The store is the practice, whatever project id a row carries: ids drift over a practice's life.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: With // behind it, or one of the few that have none: ``RFC:12.md`` is the name of a file.
_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]+://|(?:record|doi|urn):\S)")
#: file://server/share/x: two servers can have the same path.
_FILE_SERVER = re.compile(r"file://(?!localhost/)[^/]", re.IGNORECASE)
_TIER = {"local": 0, "people": 1, "shared": 2, "public": 3}
_COLUMNS = (
    "id", "project_id", "source_url", "canonical_path", "content_hash", "visibility", "cortex_uuid", "title", "description",
    "discovered_at", "importance", "importance_confirmed", "importance_at", "last_reviewed_at", "review_verdict", "source_metadata", "epistemic_layer",
)  # fmt: skip


def web_page(address: str) -> str | None:
    """A web address reduced to the page it names, or None when it is none."""
    address = address.strip()
    if not address.lower().startswith(("http://", "https://")):
        return None
    try:
        parts = urlsplit(address)
        port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    except ValueError:
        return None
    inside = (
        f"#{parts.fragment}" if parts.fragment and not parts.fragment.startswith(":~:") else ""
    )  # :~: marks a passage
    query = f"?{parts.query}" if parts.query else ""
    return (parts.hostname or "").lower() + port + parts.path.rstrip("/") + query + inside


def place_of(address: str | None, root: Path | None) -> tuple[str, str] | None:
    """What this address names: ("web", page), ("uri", address) or ("file", path); None when it cannot be told."""
    address = (address or "").strip()
    page = web_page(address)
    if page:
        return "web", page
    if not address:
        return None
    if not is_path(address):
        return "uri", address.rstrip("/")
    from empirica.core.source_view import _local_path

    path = Path(_local_path(address)).expanduser()
    if not path.is_absolute() and root is None:
        return None
    return "file", os.path.realpath(path if path.is_absolute() or root is None else root / path)


def place_of_source(row: dict, root: Path | None) -> tuple[str, str] | None:
    """The place of a registered source. A cited page keeps a snapshot in canonical_path, so its address counts, unless the source was
    registered as a file. A relative path a person typed says nothing without the folder it was typed in; canonical_path is relative
    to the practice."""
    url, path = row["source_url"] or "", row["canonical_path"]
    if url and not is_path(url) and not _registered_as_file(row):
        return place_of(url, root)
    if path:
        return place_of(path, root)
    return place_of(url, root) if url and (Path(url).is_absolute() or url.lower().startswith("file://")) else None


def is_snapshot(path: str | None) -> bool:
    """Whether a stored path is the copy core keeps of a web page (core/web_snapshot.py)."""
    return "/.empirica/sources/web/" in f"/{path or ''}"


def _registered_as_file(row: dict) -> bool:
    try:
        said = json.loads(row["source_metadata"] or "{}")
    except (TypeError, ValueError):
        return False
    return (
        isinstance(said, dict)
        and bool(said.get("doc_path") and row["canonical_path"])
        and not is_snapshot(row["canonical_path"])
    )


def typed_path(address: str) -> str:
    """A path as a person types it: from the folder they are in. Only when nothing is there does it stay relative, to the practice.
    Read from the practice first, ``plan.md`` typed in ``docs/`` was taken for the one at the root."""
    from empirica.core.source_view import _local_path

    path = Path(_local_path(address)).expanduser()
    here = path.absolute()
    return str(here) if path.is_absolute() or here.exists() else str(path)


def is_path(address: str | None) -> bool:
    address = address or ""
    scheme = _SCHEME.match(address)
    return bool(address) and (not scheme or address.lower().startswith("file://")) and not _FILE_SERVER.match(address)


def _live(conn, naming: str = "") -> list[dict]:
    """The live sources; with ``naming`` only those whose address or path holds that text, which the store finds in no time."""
    found = conn.execute(
        f"SELECT {', '.join(_COLUMNS)} FROM epistemic_sources WHERE COALESCE(archived, 0) = 0 "
        "AND (? = '' OR instr(lower(source_url), lower(?)) > 0 OR instr(lower(canonical_path), lower(?)) > 0)",
        (naming, naming, naming),
    )
    return [dict(zip(_COLUMNS, row, strict=True)) for row in found.fetchall()]


def _age(row: dict) -> tuple[float, str]:
    """Oldest first, the same on every machine: both are in the source's note."""
    when = row["discovered_at"]
    try:
        seconds = float(when) if isinstance(when, (int, float)) else datetime.fromisoformat(str(when)).timestamp()
    except ValueError:
        seconds = float("inf")
    return round(seconds), str(row["id"])


def find_source(conn, address: str | None, root: Path | None) -> dict | None:
    """The live source this practice already has for what this address names; the oldest when there are copies."""
    wanted = place_of(address, root)
    if not wanted:
        return None
    # What both spellings share: the file's own name (a link to the file itself is a name of its own), the host, the address.
    kind, place = wanted
    naming = place.rpartition("/")[2] if kind == "file" else re.split(r"[/:?#]", place)[0] if kind == "web" else place
    rows = _live(conn, naming)
    if kind == "file" and not rows and Path(place).name != Path(address or "").name:
        rows = _live(conn, Path(address or "").name)
    return min((row for row in rows if place_of_source(row, root) == wanted), key=_age, default=None)


def register_again(
    conn,
    source: dict,
    *,
    identity: dict | None = None,
    share_as: str | None = None,
    said: dict | None = None,
    session_id=None,
) -> dict:
    """The place is registered already: keep the source, take the content it has now, and share it further only when a person asked for
    that (``share_as``); never less. ``said``: title, description, source_url and praxic as given this time. What the source lacks is
    added; its title and description stay, except when it is shared now: then others see what was written for them, not what was noted
    in private. ``{"content_changed", "widened_to", "title", "added"}``."""
    out: dict = {"content_changed": False, "widened_to": None, "title": source["title"], "added": []}
    asked, now = _TIER.get(share_as or "local", 0), _TIER.get(source["visibility"] or "local", 0)
    wider = asked > now
    # The first time others see it, also when a former default marked it as shared and Cortex never got it.
    shown = wider or bool(asked and not source["cortex_uuid"])
    # Text and address given without asking to share are private: on a source others see they are not added.
    may_add = bool(asked) or not now
    said = said or {}
    new: dict = {}
    if said.get("title") and shown:
        new["title"] = out["title"] = said["title"]
    if said.get("description") and may_add and (shown or not source["description"]):
        new["description"] = said["description"]
    if shown and source["description"] and not said.get("description"):
        new["description"] = None
    if not may_add and (said.get("description") or web_page(said.get("source_url") or "")):
        out["kept_out"] = "it is shared already: what is new was not added. With --visibility it is"
    if (
        may_add
        and web_page(said.get("source_url") or "")
        and is_path(source["source_url"])
        and source["canonical_path"]
    ):
        new["source_url"] = said["source_url"]
        new["source_metadata"] = _as_file(source)
    if said.get("praxic") and source["epistemic_layer"] != "praxic":
        new["epistemic_layer"] = "praxic"
    if new:
        conn.execute(
            f"UPDATE epistemic_sources SET {', '.join(f'{k} = ?' for k in new)} WHERE id = ?",
            (*new.values(), source["id"]),
        )
        out["added"] = sorted(k for k in new if k != "source_metadata")
    event: dict = {"event": "registered_again", "session_id": session_id}
    new_hash, old_hash = (identity or {}).get("content_hash"), source["content_hash"]
    if new_hash and new_hash != old_hash:
        out["content_changed"] = bool(old_hash)
        event |= {"old_content_hash": old_hash, "new_content_hash": new_hash}
        conn.execute(
            "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, mime_type = ? WHERE id = ?",
            (new_hash, (identity or {}).get("size_bytes"), (identity or {}).get("mime_type"), source["id"]),
        )
    if new.keys() & {"title", "description"}:
        event |= {"old_title": source["title"], "old_description": source["description"]}
    if wider:
        conn.execute("UPDATE epistemic_sources SET visibility = ? WHERE id = ?", (share_as, source["id"]))
        out["widened_to"] = event["widened_to"] = share_as
    log_event(conn, source["id"], event)
    conn.commit()
    return out


def _as_file(source: dict) -> str:
    """Its metadata, saying that it was registered as a file: an address stands beside it now."""
    try:
        said = json.loads(source["source_metadata"] or "{}")
    except (TypeError, ValueError):
        said = {}
    return json.dumps({**(said if isinstance(said, dict) else {}), "doc_path": source["canonical_path"]})


def log_event(conn, source_id: str, event: dict) -> None:
    row = conn.execute("SELECT lifecycle_audit_log FROM epistemic_sources WHERE id = ?", (source_id,)).fetchone()
    try:
        log = json.loads(row[0]) if row and row[0] else []
    except ValueError:
        log = []
    log = [*(log if isinstance(log, list) else []), {**event, "timestamp": time.time()}]
    conn.execute("UPDATE epistemic_sources SET lifecycle_audit_log = ? WHERE id = ?", (json.dumps(log), source_id))


def _why_wait(rows: list[dict]) -> str | None:
    if len({row["visibility"] or "local" for row in rows}) > 1:
        return "they are shared differently. Give them one visibility (update-artifacts), then merge"
    # Before 1.20.9 a name typed in a subfolder was noted as the file of that name at the root. Two contents may be two files then.
    short = [
        row
        for row in rows
        if row["source_url"] == row["canonical_path"] and not Path(row["canonical_path"] or "/").is_absolute()
    ]
    if short and len({row["content_hash"] for row in rows if row["content_hash"]}) > 1:
        return "their content differs, and an older version may have noted another file of that name. Archive the copy yourself if not"
    return None


def copies(conn, root: Path | None) -> list[dict]:
    """The sources registered more than once: ``{"keep": row, "copies": [rows], "wait": reason or None}``. The oldest is kept, so two
    machines that both merge keep the same one. With a reason to ``wait`` a person decides first."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in _live(conn):
        place = place_of_source(row, root)
        if place:
            groups.setdefault(place, []).append(row)
    cited = dict(conn.execute("SELECT to_id, COUNT(*) FROM artifact_edges GROUP BY to_id").fetchall())
    out = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        rows.sort(key=_age)
        for row in rows:
            row["citations"] = cited.get(row["id"], 0)
        out.append({"keep": rows[0], "copies": rows[1:], "wait": _why_wait(rows)})
    return out


def move_references(conn, copy: dict, keep: dict) -> int:
    """Everything that names the copy names the kept source, and what a person said only about the copy goes to it too; how many links
    moved. One transaction. The caller archives the copy."""
    from empirica.cli.command_handlers.sources_reconcile_commands import (
        _swap_finding_source_refs,
        _swap_workspace_entity_links,
    )
    from empirica.core.canonical.empirica_git.graph_note_export import edge_sources_touching, mark_edges_dirty

    old, new = copy["id"], keep["id"]
    touched = edge_sources_touching(conn, old) | {new}
    cursor = conn.cursor()
    try:
        moved = cursor.execute(
            "SELECT COUNT(*) FROM artifact_edges WHERE from_id = ? OR to_id = ?", (old, old)
        ).fetchone()[0]
        for end in ("from_id", "to_id"):
            cursor.execute(f"UPDATE OR IGNORE artifact_edges SET {end} = ? WHERE {end} = ?", (new, old))
            cursor.execute(f"DELETE FROM artifact_edges WHERE {end} = ?", (old,))
        cursor.execute("DELETE FROM artifact_edges WHERE from_id = to_id AND from_id = ?", (new,))
        cursor.execute("UPDATE epistemic_sources SET archive_target_id = ? WHERE archive_target_id = ?", (new, old))
        _swap_finding_source_refs(cursor, old, new)
        if copy["description"] and not keep["description"]:
            cursor.execute("UPDATE epistemic_sources SET description = ? WHERE id = ?", (copy["description"], new))
            keep["description"] = copy["description"]
        if copy["importance_confirmed"] and not keep["importance_confirmed"]:
            cursor.execute(
                "UPDATE epistemic_sources SET importance = ?, importance_confirmed = 1, importance_at = ? WHERE id = ?",
                (copy["importance"], copy["importance_at"], new),
            )
            keep["importance_confirmed"] = 1
        if copy["last_reviewed_at"] and not keep["last_reviewed_at"]:
            cursor.execute(
                "UPDATE epistemic_sources SET last_reviewed_at = ?, review_verdict = ? WHERE id = ?",
                (copy["last_reviewed_at"], copy["review_verdict"], new),
            )
            keep["last_reviewed_at"] = copy["last_reviewed_at"]
        if (
            copy["cortex_uuid"] and not keep["cortex_uuid"]
        ):  # Cortex has it as the copy: that row stays, and is the kept one's now
            cursor.execute("UPDATE epistemic_sources SET cortex_uuid = ? WHERE id = ?", (copy["cortex_uuid"], new))
            keep["cortex_uuid"] = copy["cortex_uuid"]
            if json.loads(copy["source_metadata"] or "{}").get(
                "auto_body"
            ):  # a failed upload of its text is still to be repeated
                cursor.execute(
                    "UPDATE epistemic_sources SET source_metadata = json_set(COALESCE(source_metadata, '{}'), '$.auto_body', "
                    "json('true')) WHERE id = ?",
                    (new,),
                )
        log_event(
            conn, new, {"event": "merged", "copy": old, "title": copy["title"], "content_hash": copy["content_hash"]}
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    mark_edges_dirty(conn, touched)
    _swap_workspace_entity_links(old, new)
    return moved
