"""When two registrations are the same source (goal e193e39b).

A source is a place; its content is a version of it. Nothing looked for an existing one when a source was registered, so the same page or
file became another source each time: 83 of 709 in seven practices on one machine (2026-12-27).

* a web page: its address, without scheme, sign-in, default port, trailing slash and an anchor in the page (one with a slash is kept,
  ``#/route`` or ``#inbox/id``: there it names the page);
* any other address with a scheme (``crm://...``): that address;
* a file: where it lies. A tracked one is the same in every worktree of its repository; two agents that each write an untracked
  ``REPORT.md`` in their own worktree have two. Registered with an address on the web beside it, it is still the file.

Two things taken for one are worse than one thing registered twice: a citation would point at the wrong document. So nothing else counts.
Not the content: two files from one template are two. Not the repository's first commit, which every project made from a template shares.
The place is worked out from the address a source has now, never stored: a stored one went stale when a source was pointed elsewhere.

The store is the practice, whatever project id a row carries: ids drift over a practice's life.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]+://")
_TIER = {"local": 0, "people": 1, "shared": 2, "public": 3}
_COLUMNS = (
    "id", "project_id", "source_url", "canonical_path", "content_hash", "visibility", "cortex_uuid", "title", "description",
    "discovered_at", "importance", "importance_confirmed", "importance_at", "last_reviewed_at", "review_verdict", "source_metadata",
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
    route = f"#{parts.fragment}" if "/" in parts.fragment or parts.fragment.startswith("!") else ""
    query = f"?{parts.query}" if parts.query else ""
    return (parts.hostname or "").lower() + port + parts.path.rstrip("/") + query + route


class Places:
    """Works out places for one operation, asking git once for each folder; a daemon lives longer than those answers."""

    def __init__(self, root: Path | None) -> None:
        self._root = root
        self._folders: dict[Path, tuple[Path, str] | None] = {}
        self._tracked: dict[Path, frozenset[str]] = {}

    def of(self, address: str | None) -> tuple[str, str] | None:
        """What this address names: ("web", page), ("uri", address) or ("file", place); None when it cannot be told."""
        address = (address or "").strip()
        page = web_page(address)
        if page:
            return "web", page
        if _SCHEME.match(address) and not address.lower().startswith("file://"):
            return "uri", address.rstrip("/")
        from empirica.core.source_view import _local_path

        path = Path(_local_path(address)).expanduser() if address else None
        if path is None or not (path.is_absolute() or self._root):
            return None
        whole = Path(os.path.normpath(path if path.is_absolute() else self._root / path))  # type: ignore[operator]
        return "file", self._in_repository(whole) or str(whole)

    def of_source(self, row: dict) -> tuple[str, str] | None:
        """The place of a registered source. A cited page keeps a snapshot in canonical_path, so its address counts, unless the source
        was registered as a file. A relative path a person typed says nothing without the folder it was typed in; canonical_path is
        relative to the practice."""
        url = row["source_url"] or ""
        if _SCHEME.match(url) and not url.lower().startswith("file://") and not _registered_as_file(row):
            return self.of(url)
        if row["canonical_path"]:
            return self.of(row["canonical_path"])
        return self.of(url) if url and (Path(url).is_absolute() or url.lower().startswith("file://")) else None

    def _in_repository(self, path: Path) -> str | None:
        """The path in its repository, the same in every worktree: they share one git folder."""
        folder = path.parent
        if folder not in self._folders:
            self._folders[folder] = self._ask_git(folder)
        found = self._folders[folder]
        if not found:
            return None
        top, shared = found
        if top not in self._tracked:
            self._tracked[top] = frozenset((self._git(top, "ls-files", "-z") or "").split("\0"))
        try:
            inside = (folder.resolve() / path.name).relative_to(top).as_posix()
        except (OSError, ValueError):
            return None
        return f"{shared}//{inside}" if inside in self._tracked[top] else None

    def tracked(self, path: Path) -> tuple[list[str], str] | None:
        """(the remotes of its repository, the path in it) of a tracked file, else None."""
        found = self._folders.get(path.parent) if self._in_repository(path) else None
        if not found:
            return None
        said = self._git(found[0], "config", "--get-regexp", r"^remote\..*\.url$") or ""
        remotes = [line.split(" ", 1)[1] for line in said.splitlines() if " " in line]
        return remotes, (path.parent.resolve() / path.name).relative_to(found[0]).as_posix()

    @staticmethod
    def _ask_git(folder: Path) -> tuple[Path, str] | None:
        if not folder.is_dir():
            return None
        said = Places._git(folder, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
        lines = (said or "").splitlines()
        return (Path(lines[0]).resolve(), str(Path(lines[1]).resolve())) if len(lines) == 2 else None

    @staticmethod
    def _git(folder: Path, *args: str) -> str | None:
        try:
            said = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return said.stdout if said.returncode == 0 else None


def _registered_as_file(row: dict) -> bool:
    try:
        said = json.loads(row["source_metadata"] or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(said, dict) and bool(said.get("doc_path"))


def _file_name(row: dict) -> str:
    return (row["canonical_path"] or row["source_url"] or "").replace("\\", "/").rpartition("/")[2]


def typed_path(address: str) -> str:
    """A path as a person types it: from the folder they are in. Only when nothing is there does it stay relative, to the practice.
    Read from the practice first, ``plan.md`` typed in ``docs/`` was taken for the one at the root."""
    from empirica.core.source_view import _local_path

    path = Path(_local_path(address)).expanduser()
    here = path.absolute()
    return str(here) if path.is_absolute() or here.exists() else str(path)


def is_path(address: str | None) -> bool:
    return bool(address) and (not _SCHEME.match(address or "") or (address or "").lower().startswith("file://"))


def _live(conn) -> list[dict]:
    found = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM epistemic_sources WHERE COALESCE(archived, 0) = 0")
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
    places = Places(root)
    wanted = places.of(address)
    if not wanted:
        return None
    rows = _live(conn)
    if (
        wanted[0] == "file"
    ):  # git is asked about each file, so only about those that can be it: a rename changes its name too
        name = wanted[1].rpartition("/")[2]
        rows = [row for row in rows if _file_name(row) == name]
    return min((row for row in rows if places.of_source(row) == wanted), key=_age, default=None)


def register_again(
    conn, source: dict, *, identity: dict | None = None, share_as: str | None = None, session_id=None
) -> dict:
    """The place is registered already: keep the source, take the content it has now, and share it further only when a person asked for
    that (``share_as``); never less. ``{"content_changed", "widened_to"}``."""
    out: dict = {"content_changed": False, "widened_to": None}
    event: dict = {"event": "registered_again", "session_id": session_id}
    new_hash, old_hash = (identity or {}).get("content_hash"), source["content_hash"]
    if new_hash and new_hash != old_hash:
        out["content_changed"] = bool(old_hash)
        event |= {"old_content_hash": old_hash, "new_content_hash": new_hash}
        conn.execute(
            "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, mime_type = ? WHERE id = ?",
            (new_hash, (identity or {}).get("size_bytes"), (identity or {}).get("mime_type"), source["id"]),
        )
    if _TIER.get(share_as or "local", 0) > _TIER.get(source["visibility"] or "local", 0):
        conn.execute("UPDATE epistemic_sources SET visibility = ? WHERE id = ?", (share_as, source["id"]))
        out["widened_to"] = event["widened_to"] = share_as
    log_event(conn, source["id"], event)
    conn.commit()
    return out


def log_event(conn, source_id: str, event: dict) -> None:
    row = conn.execute("SELECT lifecycle_audit_log FROM epistemic_sources WHERE id = ?", (source_id,)).fetchone()
    try:
        log = json.loads(row[0]) if row and row[0] else []
    except ValueError:
        log = []
    log = [*(log if isinstance(log, list) else []), {**event, "timestamp": time.time()}]
    conn.execute("UPDATE epistemic_sources SET lifecycle_audit_log = ? WHERE id = ?", (json.dumps(log), source_id))


def copies(conn, root: Path | None) -> list[dict]:
    """The sources registered more than once: ``{"keep": row, "copies": [rows], "sharing_differs": bool}``. The oldest is kept, so two
    machines that both merge keep the same one. Where the copies are shared differently a person decides first: merging would share
    one further or take it back."""
    groups: dict[tuple[str, str], list[dict]] = {}
    places = Places(root)
    for row in _live(conn):
        place = places.of_source(row)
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
        differs = len({row["visibility"] or "local" for row in rows}) > 1
        out.append({"keep": rows[0], "copies": rows[1:], "sharing_differs": differs})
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
