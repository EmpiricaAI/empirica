"""source-update — re-fetch a source, recompute its content identity, refresh it.

The ACT half of David's source-lifecycle gap: ``sources-check`` DETECTS a stale /
broken source; ``source-update`` RE-FETCHES it (local ``canonical_path`` first,
else an http(s) ``source_url``), recomputes the content identity written by
migration 050 (``content_hash`` / ``size_bytes`` / ``mime_type``), and appends an
``updated`` event to ``lifecycle_audit_log`` (migration 044). A failed re-fetch
updates NOTHING — an existing content_hash is never wiped by an unreachable
source. Mirrors the source-archive handler's prefix-resolve + audit-append shape.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import time
import urllib.error
import urllib.request
from pathlib import Path

from empirica.cli.cli_utils import handle_cli_error

# Don't hash unbounded blobs — cap the re-fetch. A source over the cap keeps its
# existing identity + reports the cap (rather than silently truncating a hash).
_MAX_FETCH_BYTES = 25 * 1024 * 1024  # 25 MiB


def _fetch_content(
    source_url: str | None, canonical_path: str | None, timeout: float = 10.0
) -> tuple[bytes | None, str | None]:
    """Re-fetch a source's raw bytes. Returns ``(content, error)``.

    Prefers a local ``canonical_path`` (fast, offline); falls back to an http(s)
    ``source_url``. ``(None, reason)`` on any failure — the caller must NOT touch
    the stored hash when the fetch fails.
    """
    # `canonical_path` may be repo-relative now, so resolve it against the project
    # root before opening. Without this the re-fetch would fail on every normalised
    # row while continuing to work on the legacy absolutes — a half-migrated column
    # where the rows that still work hide the rows that do not.
    from empirica.core.sources.canonical_path import resolve as _resolve_cpath

    resolved_local = _resolve_cpath(canonical_path)
    for candidate in (str(resolved_local) if resolved_local else None, source_url):
        if candidate and not candidate.startswith(("http://", "https://")):
            p = Path(candidate.replace("file://", ""))
            try:
                if p.is_file():
                    data = p.read_bytes()
                    if len(data) > _MAX_FETCH_BYTES:
                        return None, f"file exceeds {_MAX_FETCH_BYTES}-byte cap"
                    return data, None
            except OSError as e:
                return None, f"file read failed: {e}"
    if source_url and source_url.startswith(("http://", "https://")):
        try:
            req = urllib.request.Request(source_url, method="GET", headers={"User-Agent": "empirica-source-update"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read(_MAX_FETCH_BYTES + 1)
            if len(data) > _MAX_FETCH_BYTES:
                return None, f"content exceeds {_MAX_FETCH_BYTES}-byte cap"
            return data, None
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, TimeoutError, ValueError) as e:
            return None, f"fetch failed: {e}"
    return None, "no fetchable source_url or canonical_path"


def _guess_mime(source_url: str | None, canonical_path: str | None) -> str | None:
    for c in (canonical_path, source_url):
        if c:
            mt, _ = mimetypes.guess_type(c)
            if mt:
                return mt
    return None


def _content_hash(data: bytes) -> str:
    """sha256-prefixed, matching migration 050's content_hash convention."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _special_update(db, args, source_id, source_url, canonical_path, content_hash, audit_json) -> int | None:
    """The updates that fetch nothing: deleting a snapshot on request, pointing at the owning practice. None otherwise."""
    if getattr(args, "delete_snapshot", False):
        return _delete_snapshot(db, source_id, canonical_path, content_hash, getattr(args, "reason", None))
    new_url = getattr(args, "url", None)
    if new_url and str(new_url).lower().startswith("practice://"):
        return _repoint_to_owner(db, source_id, source_url or canonical_path, new_url, audit_json)
    return None


def _repoint_to_owner(db, source_id: str, old_location, pointer: str, audit_json) -> int:
    """Point a source at the owning practice's source (goal 5523eef5). Nothing is fetched: the content lives with the
    owner, read through the pointer under its visibility. The move is audited and the note restamped."""
    from empirica.core.practice_pointer import parse

    if not parse(pointer):
        print(json.dumps({"ok": False, "source_id": source_id, "error": "expected practice://<owner>/<source id>"}))
        return 1
    try:
        audit = json.loads(audit_json) if audit_json else []
    except (TypeError, ValueError):
        audit = []
    audit = audit if isinstance(audit, list) else []
    audit.append({"event": "repointed", "at": time.time(), "old_location": old_location, "new_location": pointer})
    db.conn.execute(
        "UPDATE epistemic_sources SET source_url = ?, canonical_path = NULL, lifecycle_audit_log = ? WHERE id = ?",
        (pointer, json.dumps(audit), source_id),
    )
    db.conn.commit()
    from empirica.core.canonical.empirica_git.due_note import restamp_source

    restamp_source(db.conn, source_id)
    print(json.dumps({"ok": True, "source_id": source_id, "action": "pointed_at_owner", "url": pointer}, indent=2))
    return 0


def _find_source(cur, source_id: str):
    """The source row for an id or unique prefix, or None after saying why (not found, or ambiguous)."""
    cur.execute(
        "SELECT id, title, source_url, canonical_path, content_hash, lifecycle_audit_log "
        "FROM epistemic_sources WHERE id = ? OR id LIKE ? LIMIT 2",
        (source_id, f"{source_id}%"),
    )
    rows = cur.fetchall()
    if not rows:
        print(json.dumps({"ok": False, "error": f"Source not found: {source_id}"}))
        return None
    if len(rows) > 1:
        print(json.dumps({"ok": False, "error": f"Source ID '{source_id}' is ambiguous — use the full UUID."}))
        return None
    return rows[0]


def _resolves_to(base: Path, stored, target: Path) -> bool:
    """Whether a stored path names ``target``; a path that cannot be resolved names nothing (second pass)."""
    try:
        return (base / str(stored)).resolve() == target
    except (OSError, ValueError, RuntimeError):
        return False


def _delete_snapshot(db, source_id: str, canonical_path, content_hash, reason) -> int:
    """Delete a web snapshot on request (goal e48f3a0f): the file under <practice>/.empirica/sources/web/ goes, and every
    source sharing it (snapshots are stored by content) loses its content identity and gains a
    snapshot_deleted_on_request audit event with the reason and the deleted copy's hash; the citations stay. Anything
    outside the snapshot folder is refused: this never deletes a practice's own documents. Cortex's copies are named,
    for cortex to delete."""
    from empirica.core.source_prompt import _db_practice_root

    def say(payload: dict) -> int:
        print(json.dumps(payload, indent=2))
        return 0 if payload.get("ok") else 1

    if not str(reason or "").strip():
        return say({"ok": False, "source_id": source_id, "error": "--reason is required (who asked, and why)"})
    root = _db_practice_root(db.conn)
    folder = (root / ".empirica" / "sources" / "web").resolve() if root else None
    named = (root / str(canonical_path or "")) if root and canonical_path else None
    target = named.resolve() if named else None
    if (
        not (folder and named and target and target.parent == folder)
        or named.is_symlink()
        or target.name == ".gitignore"
    ):
        return say({"ok": False, "source_id": source_id, "error": "not a web snapshot: nothing deleted"})
    # Every source holding this copy, however its path was spelled (one copy per content, 1.18.2 sweep).
    rows = db.conn.execute(
        "SELECT id, lifecycle_audit_log, cortex_uuid, canonical_path FROM epistemic_sources "
        "WHERE canonical_path IS NOT NULL"
    ).fetchall()
    base = Path(root) if root else Path()  # root is set here: the guard above needed it to resolve `named`
    sharing = [r for r in rows if _resolves_to(base, r[3], target)]
    now = time.time()
    for sid, log, _cuuid, _path in sharing:
        try:
            audit = json.loads(log) if log else []
        except (TypeError, ValueError):
            audit = []
        audit = audit if isinstance(audit, list) else []
        audit.append({"event": "snapshot_deleted_on_request", "at": now, "reason": str(reason).strip(),
                      "content_hash": content_hash})  # fmt: skip
        db.conn.execute(
            "UPDATE epistemic_sources SET canonical_path = NULL, content_hash = NULL, size_bytes = NULL, "
            "lifecycle_audit_log = ? WHERE id = ?",
            (json.dumps(audit), sid),
        )
    db.conn.commit()
    try:  # after the store records why: a failed update leaves the copy, not a gap
        target.unlink(missing_ok=True)
        left = None
    except OSError as e:
        left = f"{type(e).__name__}: {e}"  # the rows say it was deleted on request; the file could not be: said
    cortex = [c for _s, _l, c, _p in sharing if c]
    return say({
        "ok": True, "source_id": source_id, "deleted": None if left else str(target), "cleared": [s for s, _l, _c, _p in sharing],
        "cortex_copies": cortex,
        "file_not_removed": left,
        "next": "Cortex may hold copies of these: ask cortex to delete the bodies of " + ", ".join(cortex) if cortex else None,
    })  # fmt: skip


def handle_source_update_command(args):
    """source-update --source-id <id> — re-fetch + recompute content identity + audit."""
    db = None
    try:
        from empirica.data.session_database import SessionDatabase

        source_id = args.source_id
        output_format = getattr(args, "output", "human")

        db = SessionDatabase()
        cur = db.conn.cursor()
        # Resolve full id from a prefix (matches source-archive / log-artifacts UX).
        row = _find_source(cur, source_id)
        if row is None:
            return 1
        full_id, title, source_url, canonical_path, old_hash, audit_json = row
        special = _special_update(db, args, full_id, source_url, canonical_path, old_hash, audit_json)
        if special is not None:
            return special

        # Re-point (gardening "replant"): a source whose file MOVED is not dead, it is
        # mislocated — and until now the CLI could only re-fetch, never re-target, so a
        # moved doc had to be archived and re-added, losing its id and every
        # `sourced_from` edge pointing at it. `--url` retargets in place.
        new_url = getattr(args, "url", None)
        repointed_from = None
        if new_url:
            repointed_from = source_url or canonical_path
            source_url = new_url
            canonical_path = new_url if not str(new_url).startswith(("http://", "https://")) else None

        content, err = _fetch_content(source_url, canonical_path)
        if content is None:
            # Never wipe an existing hash on a failed re-fetch.
            print(json.dumps({"ok": False, "source_id": full_id, "error": err, "action": "unchanged_unreachable"}))
            return 1

        new_hash = _content_hash(content)
        new_size = len(content)
        mime = _guess_mime(source_url, canonical_path)
        changed = new_hash != old_hash

        audit = json.loads(audit_json) if audit_json else []
        if not isinstance(audit, list):
            audit = []
        if repointed_from is not None:
            audit.append(
                {
                    "event": "repointed",
                    "at": time.time(),
                    "old_location": repointed_from,
                    "new_location": new_url,
                }
            )
        audit.append(
            {
                "event": "updated",
                "at": time.time(),
                "old_content_hash": old_hash,
                "new_content_hash": new_hash,
                "changed": changed,
            }
        )
        review = getattr(args, "review", None)
        if review:  # a practitioner's verdict, not a check (goal 15ad49c2)
            audit.append({"event": "reviewed", "at": time.time(), "verdict": review})
        if repointed_from is not None:
            cur.execute(
                "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, "
                "mime_type = COALESCE(?, mime_type), lifecycle_audit_log = ?, "
                "source_url = ?, canonical_path = ? WHERE id = ?",
                (new_hash, new_size, mime, json.dumps(audit), source_url, canonical_path, full_id),
            )
        else:
            cur.execute(
                "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, "
                "mime_type = COALESCE(?, mime_type), lifecycle_audit_log = ? WHERE id = ?",
                (new_hash, new_size, mime, json.dumps(audit), full_id),
            )
        if review:
            cur.execute(
                "UPDATE epistemic_sources SET last_reviewed_at = ?, review_verdict = ? WHERE id = ?",
                (time.time(), review, full_id),
            )
        db.conn.commit()
        if (
            repointed_from is not None or review
        ):  # the note carries the new location and the review, or a rebuild restores the old ones (25f4ab9a, 1.18.2)
            from empirica.core.canonical.empirica_git.due_note import restamp_source

            restamp_source(db.conn, full_id)

        result = {
            "ok": True,
            "source_id": full_id,
            "title": title,
            "changed": changed,
            "old_content_hash": old_hash,
            "new_content_hash": new_hash,
            "size_bytes": new_size,
            "action": "updated" if changed else "refreshed_unchanged",
        }
        if review:
            result["review_verdict"] = review
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            verb = "content CHANGED" if changed else "unchanged"
            print(f"source-update: {full_id[:8]} '{title}' — {verb} ({new_hash[:19]}…, {new_size} bytes)")
        return 0
    except Exception as e:
        handle_cli_error(e, "Source update", getattr(args, "verbose", False))
        return 1
    finally:
        if db:
            db.close()
