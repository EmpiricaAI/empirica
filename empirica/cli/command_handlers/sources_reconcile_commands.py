"""`empirica sources-reconcile` — adopt catalogue uuids for matched local sources.

Empirica slice of the unified source-identity model: a source has ONE
uuid shared with the central catalogue. Local rows minted before the
shared-identity era (or on a second device) carry their own uuid4; this
verb matches them against the catalogue by content identity and PK-swaps
the local row to the catalogue uuid so daemon content reads resolve by
the shared id.

Four phases:

  1. **Backfill** — local rows missing content identity get it computed
     (file-backed rows only; lazy half of migration 050). Runs even in
     dry-run: identity columns are additive metadata, not the swap.
  2. **Discovery** — catalogue candidates looked up by content_hash via
     ``POST /v1/sources/catalogue`` (a lookup: the hashes go in the body, up
     to 500 a call). This endpoint is NOT yet part of the
     pinned cross-component contract — discovery degrades gracefully
     (reports rows-ready-for-matching) until the catalogue side deploys.
  3. **Confirm** — proposed {local_uuid, cortex_uuid} pairs POSTed to
     ``/v1/sources/reconcile`` (pinned contract). The catalogue validates
     hash + tenancy; rejections come back typed (cortex_uuid_not_found →
     re-register as fresh; hash_mismatch → divergent fork, no swap).
  4. **Adopt** (``--apply``) — per confirmed pair. The DEFAULT is a
     non-destructive ALIAS: the local row keeps its PK and stores the
     catalogue uuid in ``cortex_uuid`` (the daemon resolves ``id OR
     cortex_uuid``, so both address the same source — no cascade, no
     Qdrant change, offline-safe). ``--converge`` instead PK-SWAPS in one
     SQLite transaction — epistemic_sources PK, artifact_edges
     from_id/to_id, archive_target_id supersession pointers,
     project_findings.source_refs JSON arrays, plus best-effort
     workspace-DB entity_artifacts. Qdrant points are NOT re-pointed on
     swap — ``empirica rebuild`` regenerates them from SQLite.

Dry-run by default; ``--apply`` adopts (alias), ``--apply --converge`` swaps.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from empirica.core.cortex_capability import unavailable_from_error

CATALOGUE_LOOKUP_PATH = "/v1/sources/catalogue"
RECONCILE_PATH = "/v1/sources/reconcile"

# Bodies up to this size are pushed to cortex. Cortex keeps every body except video up to its own cap
# (CORTEX_SOURCE_BODY_MAX_BYTES, default 50 MB, cortex 2cd39c22, David 2026-12-03: "1 MB is too little"), so the default
# matches it; EMPIRICA_SMALL_BODY_THRESHOLD overrides. A 413 carries cortex's real limit (limit_bytes): it is learned for
# the rest of the run, so a smaller cap on the server is followed without hard-coding it here.
CORTEX_DEFAULT_BODY_CAP = 50 * 1024 * 1024


def _default_threshold() -> int:
    try:
        return int(os.environ.get("EMPIRICA_SMALL_BODY_THRESHOLD", CORTEX_DEFAULT_BODY_CAP))
    except ValueError:
        return CORTEX_DEFAULT_BODY_CAP


_SMALL_BODY_THRESHOLD = _default_threshold()
_learned_limit: int | None = None


def _upload_timeout(size: int) -> float:
    """Seconds for one body upload: urlopen's timeout bounds the whole send, so it grows with the body (30 s, plus a
    second per 256 KiB, about 2 Mbit/s): a 50 MB body gets ~230 s instead of needing 14 Mbit/s (sweep 3)."""
    return 30.0 + max(0, size) / (256 * 1024) if size > 256 * 1024 else 30.0


def _push_source_body_to_cortex(
    cortex_url, api_key, cortex_uuid: str, content: bytes, mime_type: str | None, replace: bool = False
) -> dict:
    """Best-effort POST /v1/sources/{id}/body — upload a small source body so a
    remote peer can fetch it (P2 sync-when-small). Idempotent cortex-side
    (dedupe on body_hash); server verifies its own SHA-256. Never raises.

    ``replace`` is for a source whose file changed since its body was stored: Cortex refuses a different body (409
    hash_mismatch) unless the OWNER sends ``X-Replace-Body: true`` (cortex 1d1aad426), then swaps the body, re-indexes and keeps
    the id and every edge."""
    headers = {"Content-Type": mime_type or "application/octet-stream", "Authorization": f"Bearer {api_key}"}
    if replace:
        headers["X-Replace-Body"] = "true"
    req = urllib.request.Request(
        f"{cortex_url}/v1/sources/{cortex_uuid}/body", data=content, method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=_upload_timeout(len(content))) as resp:
            return {"pushed": True, "status": resp.status, "size_bytes": len(content)}
    except urllib.error.HTTPError as e:
        if (
            e.code in (409, 413, 415)
        ):  # too_large carries limit_bytes; pointer_only for video (cortex 2cd39c22); 409 is hash_mismatch: the row's registered hash is not this body's
            try:
                body = json.loads(e.read().decode("utf-8") or "{}")
            except Exception:
                body = {}
            out = {"pushed": False, "status": e.code, "error": body.get("error") or f"HTTP {e.code}"}
            if isinstance(body.get("limit_bytes"), int):
                out["limit_bytes"] = body["limit_bytes"]
            return out
        return {"pushed": False, "status": e.code, "error": unavailable_from_error(e) or f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"pushed": False, "error": f"{type(e).__name__}: {e}"}


_FILE_HASH_CHUNK = 1024 * 1024


def _file_sha256(path: str | None) -> str | None:
    """sha256 (hex) of the file a source points at now, read in chunks (a file that grew since registration is not read
    whole); None when there is no readable file here. Any resolution error is 'no file': one odd row (pathlib raises
    RuntimeError for `~nouser`) must not abort a report over the rest."""
    import hashlib

    try:
        from empirica.core.sources.canonical_path import resolve

        found = resolve(str(path).replace("file://", "")) if path else None
        if found is None or not found.is_file():
            return None
        digest = hashlib.sha256()
        with found.open("rb") as fh:
            for block in iter(lambda: fh.read(_FILE_HASH_CHUNK), b""):
                digest.update(block)
        return digest.hexdigest()
    except Exception:
        return None


def _body_cap() -> int:
    return min(_SMALL_BODY_THRESHOLD, _learned_limit) if _learned_limit else _SMALL_BODY_THRESHOLD


def _body_skip_reason(row: dict) -> str | None:
    """Why this source's body cannot be sent, or None when it can: the one rule the real push and the dry run share, so
    the listing a person reviews is what the push then does (goal a6bdeaa1)."""
    size = row.get("size_bytes")
    path = row.get("canonical_path")
    cap = min(_SMALL_BODY_THRESHOLD, _learned_limit) if _learned_limit else _SMALL_BODY_THRESHOLD
    if not path:
        return "no_file"
    if size is None or size > cap:
        return "too_large"
    from empirica.core.source_display import display_class

    if (
        display_class(row.get("mime_type"), row.get("source_type"), str(path)) == "video"
    ):  # audio is kept (cortex 54319afa5)
        return "pointer_only"  # cortex keeps these as pointers
    try:
        from empirica.core.sources.canonical_path import resolve

        found = resolve(str(path).replace("file://", ""))
    except Exception:  # OSError, and pathlib's RuntimeError for an unresolvable ~user
        return "file_missing"
    return None if found is not None and found.is_file() else "file_missing"


def _pending_adoption_bodies(*, push_bodies: bool, apply: bool, confirmed: list) -> int:
    """How many bodies a real run would push for the catalogue matches it adopts. Those local rows are not stamped yet, so
    the listing of stamped rows cannot name them: the dry run says how many there are."""
    return len(confirmed) if (push_bodies and not apply) else 0


def _held_state(cortex_uuid: str, row: dict, held) -> str:
    """'absent' (Cortex does not hold this body: send it), 'current' (it holds the file's text: nothing to do) or 'stale' (it
    holds an older text than the file now has: send the new one as a REPLACEMENT). A plain set of ids, or a row with no body hash,
    carries nothing to compare, so it is 'current': a body is never guessed to be behind."""
    if held is None or cortex_uuid not in held:
        return "absent"
    body_hash = held.get(cortex_uuid) if isinstance(held, dict) else None
    if not body_hash:
        return "current"
    now = _file_sha256(row.get("canonical_path"))
    return "current" if now is None or now == str(body_hash).removeprefix("sha256:") else "stale"


def _bodies_to_push(db_conn, held, already: set | None = None) -> tuple[list[dict], dict[str, int]]:
    """(the bodies a real run would send, counts of the registered shared sources it would not, by reason). Sends nothing."""
    rows = db_conn.execute(
        "SELECT id, cortex_uuid, size_bytes, canonical_path, mime_type, source_type, source_url FROM epistemic_sources "
        "WHERE cortex_uuid IS NOT NULL AND visibility IN ('shared', 'public', 'people') AND COALESCE(archived, 0) = 0"
    ).fetchall()
    keys = ("id", "cortex_uuid", "size_bytes", "canonical_path", "mime_type", "source_type", "source_url")
    would: list[dict] = []
    skipped: dict[str, int] = {}
    for raw in rows:
        row = dict(raw) if hasattr(raw, "keys") else dict(zip(keys, raw, strict=False))
        cu = row["cortex_uuid"]
        state = _held_state(cu, row, held)
        if cu in (already or set()) or state == "current":
            continue
        reason = _body_skip_reason(row)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        would.append(
            {
                "id": row["id"],
                "cortex_uuid": cu,
                "size_bytes": row["size_bytes"],
                "mime_type": row["mime_type"],
                "path": str(row["canonical_path"]),
                "replace": state == "stale",
            }
        )
    return would, skipped


def _maybe_push_small_body(
    cortex_url, api_key, cortex_uuid: str, row: dict | None, replace: bool = False
) -> dict | None:
    """Upload a source's body to cortex IF it is small (<= threshold) and has
    readable local content. Returns a per-source status dict, or None when
    skipped (too large / no size / no local path / unreadable). Best-effort."""
    if not row or not cortex_url or not api_key:
        return None
    global _learned_limit
    path = row.get("canonical_path")
    reason = _body_skip_reason(row)  # the rule the dry run's listing uses, so the two cannot drift
    if reason == "pointer_only":
        return {
            "pushed": False,
            "skipped": "pointer_only",
            "cortex_uuid": cortex_uuid,
        }  # cortex keeps these as pointers
    if reason:
        return None
    try:
        # `canonical_path` is stored repo-relative for a file inside the project; opening it as-is only worked from the repo root.
        from empirica.core.sources.canonical_path import resolve

        p = resolve(str(path).replace("file://", ""))
        if p is None or not p.is_file():
            return None
        if p.stat().st_size > _body_cap():  # size_bytes is the size at registration: a file that grew is not read whole
            return None
        content = p.read_bytes()
    except OSError:
        return None
    extra = {"replace": True} if replace else {}
    result = _push_source_body_to_cortex(cortex_url, api_key, cortex_uuid, content, row.get("mime_type"), **extra)
    if result.get("status") == 413 and isinstance(result.get("limit_bytes"), int):
        _learned_limit = result["limit_bytes"]  # cortex's real cap: larger bodies are skipped for the rest of the run
    result["cortex_uuid"] = cortex_uuid
    return result


def _run_register_shared_backfill(args, project_id, output, practice_scope: bool = True) -> int:
    """One-time convergence: push existing local-only shared/public sources up to
    cortex's catalogue (POST /v1/sources/register) + stamp cortex_uuid.

    For sources logged before `source-add` started auto-registering shared
    sources — materializes them on the shared surface the extension + sources-map
    read. Skips already-registered (cortex_uuid IS NOT NULL) rows.
    """
    from empirica.cli.command_handlers.artifact_log_commands import _register_source_in_cortex, _registered_uuid
    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config
    from empirica.data.session_database import SessionDatabase

    cortex_url, api_key = _resolve_cortex_config(args)
    if not (cortex_url and api_key):
        _emit(output, {"ok": False, "error": "no Cortex sign-in on this machine (run `empirica auth login`)"})
        return 1

    db = SessionDatabase()
    try:
        cols = (
            "id",
            "title",
            "source_type",
            "visibility",
            "content_hash",
            "size_bytes",
            "canonical_path",
            "mime_type",
            "project_id",
            "source_url",
            "description",
            "source_metadata",
            "epistemic_layer",
        )
        # Practice-scoped candidate read (same class as 75f0663c5). A practice's
        # project_id drifts, so `WHERE project_id = ?` made a bare run report
        # `candidates: 0, registered: 0` — which reads as "nothing to do" and is
        # actually "looked in the wrong place" (cortex, prop_4qwhtflam5h27gyty2prerbflq).
        #
        # Safe to widen WITHOUT touching the write below, unlike the --apply path:
        # this function owns both, and its UPDATE is `WHERE id = ?` with no project
        # filter, so the stamp cannot silently miss. Verified by resolving each SQL
        # line to its enclosing def — my first reading of the grep hits paired them
        # wrongly and would have blocked this one-liner behind the trio.
        #
        # An explicit --project-id keeps the strict read: a deliberate cross-project
        # query must not silently return the local practice.
        scoped = "1=1" if practice_scope else "project_id = ?"
        params: list = [] if practice_scope else [project_id]
        rows = db.conn.execute(
            f"SELECT {', '.join(cols)} FROM epistemic_sources "
            f"WHERE {scoped} AND COALESCE(archived, 0) = 0 "
            "AND visibility IN ('shared', 'public', 'people') AND cortex_uuid IS NULL",
            params,
        ).fetchall()
        rows = [dict(raw) if hasattr(raw, "keys") else dict(zip(cols, raw, strict=False)) for raw in rows]
        _backfill_identity(db, rows)  # identity first, so register sends the hash Cortex matches on (pass-1 audit)
        registered, failed, rehomed = 0, [], []
        for r in rows:
            identity = {k: r.get(k) for k in ("content_hash", "size_bytes", "canonical_path", "mime_type")}
            web = r.get("source_url") if str(r.get("source_url") or "").startswith(("http://", "https://")) else None
            res = _register_source_in_cortex(
                cortex_url, api_key, r["id"], project_id, r["title"], r["source_type"], r["visibility"], identity,
                url=web, address=r.get("source_url"), description=r.get("description"), ai_generated=r.get("epistemic_layer") == "praxic",
            )  # fmt: skip
            if res.get("registered"):
                # Registered under the ACTIVE project_id, not the row's stored one.
                # Deliberate: cortex's catalogue is keyed per project, so registering
                # a drifted row under its stale id would propagate the drift onto the
                # shared surface instead of converging it. Reported per row below —
                # re-homing provenance silently would be the same defect class this
                # whole fix is about.
                if r.get("project_id") and r["project_id"] != project_id:
                    rehomed.append({"id": str(r["id"])[:8], "was": str(r["project_id"])[:8]})
                db.conn.execute(
                    "UPDATE epistemic_sources SET cortex_uuid = ? WHERE id = ?",
                    (_registered_uuid(res, r["id"]), r["id"]),
                )
                # Commit per-source: the backfill is a long network loop that can
                # be interrupted/reaped; a single end-of-loop commit would lose
                # ALL progress on interruption. Per-source persist makes it
                # resumable (re-run skips cortex_uuid IS NOT NULL rows).
                db.conn.commit()
                registered += 1
            else:
                failed.append({"id": str(r["id"])[:8], "error": res.get("error")})
        payload = {"ok": True, "candidates": len(rows), "registered": registered, "failed": failed}
        if rehomed:
            payload["rehomed"] = rehomed
            payload["rehomed_note"] = (
                f"{len(rehomed)} source(s) were stored under a drifted project_id and are now "
                f"registered in cortex under the active id {str(project_id)[:8]}"
            )
        _emit(output, payload)
        return 0 if not failed else 2
    finally:
        db.close()


def handle_sources_reconcile_command(args) -> int:
    from empirica.cli.command_handlers.projects_commands import (
        _resolve_cortex_config,
    )
    from empirica.data.session_database import SessionDatabase

    output = getattr(args, "output", "human")
    apply = bool(getattr(args, "apply", False))
    converge = bool(getattr(args, "converge", False))
    push_bodies = bool(getattr(args, "push_bodies", False))
    if getattr(args, "sync_bodies", False):  # standalone: needs no project
        return _run_sync_bodies(args, output)

    project_id = getattr(args, "project_id", None)
    if not project_id:
        project_id = _resolve_active_project_id()
    if not project_id:
        _emit(
            output,
            {
                "ok": False,
                "error": "Could not resolve project_id",
                "hint": "Pass --project-id or run inside an active project",
            },
        )
        return 1

    if getattr(args, "register_shared", False):
        return _run_register_shared_backfill(
            args, project_id, output, practice_scope=getattr(args, "project_id", None) is None
        )

    if getattr(args, "backfill_citations", False):
        # Purely local (no cortex) — dispatch before the catalogue path so any
        # practice can run it offline.
        #
        # `--project-id` selects the DATABASE here, not just a row filter. A bare
        # SessionDatabase() resolves the db from SESSION context (transaction →
        # active_work → TTY → instance_projects) and deliberately ignores CWD
        # ("CWD is unreliable with Claude Code", get_session_db_path), so gardening
        # another practice by cd-ing into it silently re-reads the ACTIVE practice's
        # db and reports its numbers under the other practice's name. Resolving the
        # path from the registry is what makes this usable per-practice.
        db_path = _project_db_path(project_id)
        db = SessionDatabase(db_path=db_path) if db_path else SessionDatabase()
        try:
            payload = _run_citation_backfill(db, project_id, apply)
            payload["db_path"] = str(getattr(db, "db_path", "") or "")
        finally:
            db.close()
        _emit(output, payload, _render_citation_human(payload))
        return 0 if payload.get("ok") else 1

    db = SessionDatabase()
    try:
        rows = _load_local_sources(db, project_id, practice_scope=getattr(args, "project_id", None) is None)
        local_left_out = _count_local_sources(db, project_id, practice_scope=getattr(args, "project_id", None) is None)
        backfilled = _backfill_identity(db, rows)

        cortex_url, api_key = _resolve_cortex_config(args)
        candidates, discovery_status = _discover_candidates(
            cortex_url,
            api_key,
            rows,
        )

        proposed = _propose_matches(rows, candidates)
        confirmed: list[dict] = []
        rejected: list[dict] = []
        if proposed:
            confirmed, rejected, confirm_status = _confirm_matches(
                cortex_url,
                api_key,
                proposed,
            )
        else:
            confirm_status = "skipped_no_matches"

        swapped: list[dict] = []
        aliased: list[dict] = []
        bodies_pushed: list[dict] = []
        by_id = {r["id"]: r for r in rows}
        if apply and confirmed:
            for pair in confirmed:
                if converge:
                    # Opt-in: destructive one-uuid PK-swap + cascade.
                    swapped.append(_swap_source_id(db, project_id, pair["local_uuid"], pair["cortex_uuid"]))
                else:
                    # Default: non-destructive alias adopt (daemon resolves id OR cortex_uuid).
                    aliased.append(_set_cortex_uuid_alias(db, pair["local_uuid"], pair["cortex_uuid"]))
                # P2 sync-when-small: push the body for small sources so remote peers can fetch it.
                if push_bodies:
                    pushed = _maybe_push_small_body(
                        cortex_url, api_key, pair["cortex_uuid"], by_id.get(pair["local_uuid"])
                    )
                    if pushed is not None:
                        bodies_pushed.append(pushed)
        if apply and push_bodies and cortex_url and api_key:
            already = {b.get("cortex_uuid") for b in bodies_pushed}
            bodies_pushed.extend(
                _push_registered_bodies(db.conn, cortex_url, api_key, already, _catalogue_held(cortex_url, api_key))
            )

        # measured after any pushes above, so an --apply run reports what it achieved, not what it intended
        remote_rows = _catalogue_rows(cortex_url, api_key) if (cortex_url and api_key) else None
        reach = reach_report(db.conn, remote_rows)
        # the file's current hash, beside the body's, so Cortex's screen can say a body is behind its file (cortex 1d1aad426)
        hash_updates = file_hash_updates(db.conn, remote_rows)
        file_hashes_sent = (
            [
                {"id": u["id"], **_patch_file_body_hash(cortex_url, api_key, u["cortex_uuid"], u["file_body_hash"])}
                for u in hash_updates
            ]
            if (apply and hash_updates and cortex_url and api_key)
            else []
        )
        would_push: list[dict] = []
        body_skips: dict[str, int] = {}
        if push_bodies and not apply:
            would_push, body_skips = _bodies_to_push(
                db.conn, _catalogue_held(cortex_url, api_key) if (cortex_url and api_key) else None
            )

        unreached = _reconcile_unreached(discovery_status, confirm_status)
        payload = {
            "ok": not unreached,
            **({"error": unreached} if unreached else {}),
            "dry_run": not apply,
            "mode": "converge" if converge else "alias",
            "project_id": project_id,
            "local_sources": len(rows),
            "local_left_out": local_left_out,
            "backfilled_identity": backfilled,
            "discovery": discovery_status,
            "candidates": len(candidates),
            "proposed": len(proposed),
            "confirm": confirm_status,
            "confirmed": confirmed,
            "rejected": rejected,
            "swapped": swapped,
            "aliased": aliased,
            "bodies_pushed": bodies_pushed,
            "reach": reach,
            "file_hashes": (
                {
                    "sent": sum(1 for s in file_hashes_sent if s.get("sent")),
                    "failed": [s for s in file_hashes_sent if not s.get("sent")],
                }
                if apply
                else {"would_send": len(hash_updates)}
            ),
            **(
                {
                    "bodies_would_push": would_push,
                    "bodies_not_sendable": body_skips,
                    "bodies_pending_adoption": _pending_adoption_bodies(
                        push_bodies=push_bodies, apply=apply, confirmed=confirmed
                    ),
                }
                if push_bodies and not apply
                else {}
            ),
        }
        _emit(output, payload, _render_human(payload))
        return 1 if unreached else 0
    finally:
        db.close()


def _resolve_active_project_id() -> str | None:
    try:
        from empirica.data.session_database import SessionDatabase
        from empirica.utils.session_resolver import InstanceResolver as R

        session_id = R.session_id()
        if not session_id:
            return None
        db = SessionDatabase()
        try:
            from empirica.utils.yaml_cache import correct_session_row

            return correct_session_row(db.conn, session_id)  # a shared practice's stale binding first (c4714d29)
        finally:
            db.close()
    except Exception:
        return None


def _count_local_sources(db, project_id: str, practice_scope: bool = True) -> int:
    """How many sources the reconcile leaves out because they are local (or untagged): kept off Cortex, so said, not hidden."""
    cur = db.conn.cursor()
    if not any(r[1] == "visibility" for r in cur.execute("PRAGMA table_info(epistemic_sources)")):
        return 0
    row = cur.execute(
        "SELECT COUNT(*) FROM epistemic_sources WHERE "
        f"{'1=1' if practice_scope else 'project_id = ?'} AND COALESCE(archived, 0) = 0 "
        "AND COALESCE(visibility, 'local') = 'local'",
        [] if practice_scope else [project_id],
    ).fetchone()
    return int(row[0] or 0)


_CATALOGUE_PAGE = 1000  # Cortex clamps a catalogue page here


def _rows_from_answer(data) -> list[dict] | None:
    """The catalogue rows in a Cortex answer, or None when the answer is not a complete list of them: a dict with no list of
    sources (an error body that came back 200) is not an empty catalogue, and a page with more behind it is not the whole one."""
    if isinstance(data, dict):
        if data.get("has_more"):
            return None
        rows = data.get("sources")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else None
    if not isinstance(data, list):
        return None
    if len(data) >= _CATALOGUE_PAGE:  # a bare list says nothing about more: a full page may be the first of several
        return None
    return [r for r in data if isinstance(r, dict)]


def _catalogue_rows(cortex_url, api_key) -> list[dict] | None:
    """This practice's whole catalogue on Cortex, or None when it cannot be read or does not fit one page (an incomplete
    list would re-push held bodies AND hide missing ones, so a partial answer is no answer)."""
    return _rows_from_answer(_catalogue_answer(cortex_url, api_key))


def _catalogue_answer(cortex_url, api_key, root=None):
    """What Cortex answers when asked for a practice's catalogue: the practice at ``root``, else the one this runs in. None when
    it cannot be asked."""
    try:
        from pathlib import Path as _P

        from empirica.core.loop_scheduler.practitioner_heartbeat import resolve_canonical_ai_id
        from empirica.utils.yaml_cache import _practice_root, load_yaml_cached

        root = (
            _P(root) if root else _practice_root(_P.cwd())
        )  # ``root``: the practice asked for, whatever folder this runs in
        basename = (load_yaml_cached(root / ".empirica" / "project.yaml") or {}).get("ai_id") if root else None
        canonical = resolve_canonical_ai_id(basename or (root.name if root else None))
        if not canonical:
            return None
        req = urllib.request.Request(
            f"{cortex_url.rstrip('/')}/v1/practices/{canonical}/sources?limit=1000",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8") or "[]")
        return data
    except Exception:
        return None


def _catalogue_held(cortex_url, api_key) -> dict[str, str | None] | None:
    """Source ids whose body Cortex already holds, each with the hash of the body it holds (None when the row carries none),
    from this practice's catalogue; None when it cannot be read (then every registered body is pushed, which Cortex
    deduplicates by body hash). A mapping, so `in` still asks 'is it held' and the hash says whether it is current."""
    rows = _catalogue_rows(cortex_url, api_key)
    if rows is None:
        return None
    return {
        str(r.get("source_id") or r.get("id")): (str(r["body_hash"]) if r.get("body_hash") else None)
        for r in rows
        if (r.get("source_id") or r.get("id")) and (r.get("body_hash") or r.get("retained_at"))
    }


def _check_body_current(out: dict, sid: str, path: str | None, body_hash: str) -> None:
    """Count one held body as current, stale (the file on disk has changed since the upload) or unchecked (no readable file
    here to compare). The local content_hash is the hash at registration, so it cannot tell: the CURRENT file's sha256 is
    compared with Cortex's body_hash (measured on 13 held bodies: 8 match, 3 stale, 2 no file, the same 3 by byte compare)."""
    now = _file_sha256(path)
    if now is None:
        out["body_unchecked"] += 1
    elif now != body_hash.removeprefix("sha256:"):
        out["body_stale"] += 1
        out["stale_ids"].append(sid)


def mark_auto_body(db_conn, source_id: str) -> bool:
    """Record that this source was shared since bodies travel by themselves (source_metadata.auto_body). It is what tells a
    share-time upload that left no body (to retry) from the old default-shared backlog (which stays a reviewed run). One atomic
    UPDATE (json_set), so another writer of source_metadata is not clobbered; a column that is not a JSON object starts afresh.
    True when the row now carries the marker, False when it could not be written (no such row, a closed or locked database):
    said, not swallowed. Never raises."""
    try:
        cur = db_conn.execute(
            "UPDATE epistemic_sources SET source_metadata = json_set("
            "CASE WHEN json_valid(source_metadata) AND json_type(source_metadata) = 'object' THEN source_metadata ELSE '{}' END, "
            "'$.auto_body', json('true')) WHERE id = ?",
            (source_id,),
        )
        db_conn.commit()
        return cur.rowcount > 0
    except Exception:
        return False


def sync_candidates(db_conn, remote_rows: list[dict] | None) -> list[dict]:
    """The bodies that go up by themselves: {cortex_uuid, row, replace}. A source is picked when it is shared, listed on Cortex,
    its file is here and sendable, and ONE of: Cortex says the body is behind (or the file's hash says so: replace), someone asked
    for the text (body_wanted_at), or it has no body and core marked it at share time (a retry). A shared source with no body and
    no marker is the old default-shared backlog and is NOT picked: that is a reviewed run (David 2026-12-21). Read-only."""
    if not remote_rows:
        return []
    remote = {str(r.get("source_id") or r.get("id")): r for r in remote_rows}
    rows = db_conn.execute(
        "SELECT id, cortex_uuid, size_bytes, canonical_path, mime_type, source_type, source_url, source_metadata "
        "FROM epistemic_sources "
        "WHERE cortex_uuid IS NOT NULL AND visibility IN ('shared', 'public', 'people') AND COALESCE(archived, 0) = 0"
    ).fetchall()
    keys = (
        "id",
        "cortex_uuid",
        "size_bytes",
        "canonical_path",
        "mime_type",
        "source_type",
        "source_url",
        "source_metadata",
    )
    picked: list[dict] = []
    for raw in rows:
        row = dict(raw) if hasattr(raw, "keys") else dict(zip(keys, raw, strict=False))
        cu = str(row["cortex_uuid"])
        listed = remote.get(cu)
        if listed is None or _body_skip_reason(row):
            continue
        try:
            meta = json.loads(row.get("source_metadata") or "{}")
        except ValueError:
            meta = {}
        marked = isinstance(meta, dict) and meta.get("auto_body") is True
        body_hash = listed.get("body_hash")
        has_body = bool(
            body_hash or listed.get("retained_at")
        )  # the same test as _catalogue_held: a retained body is held
        held = {cu: str(body_hash)} if body_hash else None
        stale = bool(body_hash) and (
            listed.get("body_behind") is True or (held is not None and _held_state(cu, row, held) == "stale")
        )
        if stale:
            picked.append({"cortex_uuid": cu, "row": row, "replace": True})
        elif not has_body and (listed.get("body_wanted_at") or marked):
            picked.append({"cortex_uuid": cu, "row": row, "replace": False})
    return picked


_SYNC_RETRY_AFTER = 6 * 3600  # a body that failed is not tried again for this long


def _failure_memory_path(db) -> Path | None:
    """<practice>/.empirica/source_sync_failed.json for a store at <practice>/.empirica/sessions/*.db, else None: EMPIRICA_SESSION_DB can
    point a store anywhere, and a path derived from an unusual layout would land outside the practice or be shared between runs."""
    raw = getattr(db, "db_path", None)
    if not raw:
        return None
    store = Path(raw)
    if store.parent.name == "sessions" and store.parent.parent.name == ".empirica":
        return store.parent.parent / "source_sync_failed.json"
    return None


def _load_failed(state_path) -> dict[str, float]:
    try:
        raw = json.loads(Path(state_path).read_text()) if state_path else {}
        return {str(k): float(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_failed(state_path, failed: dict[str, float]) -> None:
    if not state_path:
        return
    try:
        Path(state_path).write_text(json.dumps(failed))
    except OSError:
        return


def sync_bodies(
    db_conn,
    cortex_url,
    api_key,
    remote_rows: list[dict] | None,
    limit: int = 5,
    state_path=None,
    now: float | None = None,
) -> dict:
    """Send what sync_candidates picks, at most ``limit`` per run, then the file's current hash for held bodies. One failure never
    stops the rest, and a body that failed is remembered (``state_path``, a small JSON file) and skipped for six hours: failures
    counted against ``limit`` and came first on every run, so a few persistent ones (a 403, a 413) starved everything behind them.
    Returns {pushed, replaced, failed: [{id, error}], remaining, skipped_recent_failures, file_hashes_sent}."""
    import time as _time

    moment = _time.time() if now is None else now
    failed_before = _load_failed(state_path)
    # 0 <= age < six hours: a stamp from the future (a clock that stepped back) or a non-finite one is not 'recent'
    recent = {k for k, ts in failed_before.items() if 0 <= moment - ts < _SYNC_RETRY_AFTER}
    picked = [p for p in sync_candidates(db_conn, remote_rows) if p["cortex_uuid"] not in recent]
    out: dict = {
        "pushed": 0,
        "replaced": 0,
        "failed": [],
        "remaining": max(0, len(picked) - limit),
        "skipped_recent_failures": len(recent),
        "file_hashes_sent": 0,
    }
    failed_now = {k: failed_before[k] for k in recent}
    for item in picked[:limit]:
        result = _maybe_push_small_body(cortex_url, api_key, item["cortex_uuid"], item["row"], replace=item["replace"])
        if result and result.get("pushed"):
            out["pushed"] += 1
            out["replaced"] += 1 if item["replace"] else 0
            failed_now.pop(item["cortex_uuid"], None)
        else:
            out["failed"].append({"id": item["cortex_uuid"], "error": (result or {}).get("error") or "not sent"})
            failed_now[item["cortex_uuid"]] = moment
    _save_failed(state_path, failed_now)
    for update in file_hash_updates(db_conn, remote_rows)[:limit]:
        if _patch_file_body_hash(cortex_url, api_key, update["cortex_uuid"], update["file_body_hash"]).get("sent"):
            out["file_hashes_sent"] += 1
    return out


def _run_sync_bodies(args, output) -> int:
    """sources-reconcile --sync-bodies: the automatic path, on its own (no adopt, no swap, no backlog)."""
    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config
    from empirica.data.session_database import SessionDatabase

    cortex_url, api_key = _resolve_cortex_config(args)
    if not (cortex_url and api_key):
        _emit(output, {"ok": False, "error": "no Cortex sign-in on this machine (run `empirica auth login`)"})
        return 1
    remote_rows = _catalogue_rows(cortex_url, api_key)
    if remote_rows is None:
        _emit(
            output,
            {"ok": False, "error": "Cortex's catalogue could not be read as one complete list; nothing was sent"},
        )
        return 1
    db = SessionDatabase()
    try:
        state = _failure_memory_path(db)
        result = sync_bodies(
            db.conn, cortex_url, api_key, remote_rows, limit=int(getattr(args, "limit", None) or 5), state_path=state
        )
    finally:
        db.close()
    _emit(output, {"ok": not result["failed"], "sync": result})
    return 0 if not result["failed"] else 2


def file_hash_updates(db_conn, remote_rows: list[dict] | None) -> list[dict]:
    """The held bodies whose Cortex row does not yet carry the file's CURRENT sha256: one {id, cortex_uuid, file_body_hash} each.
    Cortex stores it beside body_hash (PATCH file_body_hash, cortex 1d1aad426) so its screen can say a body is behind its file;
    only this machine can read the file. Local and archived rows are never included. Read-only."""
    if not remote_rows:
        return []
    remote = {str(r.get("source_id") or r.get("id")): r for r in remote_rows}
    rows = db_conn.execute(
        "SELECT id, cortex_uuid, canonical_path FROM epistemic_sources "
        "WHERE cortex_uuid IS NOT NULL AND visibility IN ('shared', 'public', 'people') AND COALESCE(archived, 0) = 0"
    ).fetchall()
    out: list[dict] = []
    for raw in rows:
        sid, cu, path = (raw["id"], raw["cortex_uuid"], raw["canonical_path"]) if hasattr(raw, "keys") else tuple(raw)
        row = remote.get(str(cu))
        if not row or not row.get("body_hash"):
            continue
        now = _file_sha256(path)
        if now and row.get("file_body_hash") != now:
            out.append({"id": sid, "cortex_uuid": cu, "file_body_hash": now})
    return out


def _patch_file_body_hash(cortex_url, api_key, cortex_uuid: str, file_body_hash: str) -> dict:
    """PATCH /v1/sources/{id} {"file_body_hash": <64 hex>} (owner only). Never raises."""
    req = urllib.request.Request(
        f"{cortex_url.rstrip('/')}/v1/sources/{cortex_uuid}",
        data=json.dumps({"file_body_hash": file_body_hash}).encode("utf-8"),
        method="PATCH",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {"sent": True, "status": resp.status}
    except urllib.error.HTTPError as e:
        return {"sent": False, "status": e.code, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"sent": False, "error": f"{type(e).__name__}: {e}"}


def reach_report(db_conn, remote_rows: list[dict] | None) -> dict | None:
    """What reached Cortex, from the local rows that should have and Cortex's own catalogue (David 2026-12-21: we must KNOW
    shared sources make it from practices to Cortex). The local stamp says 'registered' once Cortex answers; only the
    catalogue says whether Cortex still lists it, holds its text, and shows it at the scope it was shared at.

    Per active shared/public/people source, exactly one state: with_text (Cortex holds the body, or only chunks of it:
    counted again in chunks_only), title_only (listed, no text), registered_absent (stamped here, not in Cortex's list),
    unregistered (never stamped). scope_mismatch is counted on top, for listed rows whose visibility differs. None when
    Cortex could not be read. Read-only."""
    if remote_rows is None:
        return None
    remote = {str(r.get("source_id") or r.get("id")): r for r in remote_rows}
    rows = db_conn.execute(
        "SELECT id, cortex_uuid, visibility, canonical_path FROM epistemic_sources "
        "WHERE visibility IN ('shared', 'public', 'people') AND COALESCE(archived, 0) = 0"
    ).fetchall()
    out: dict[str, Any] = {
        "checked": 0,
        "with_text": 0,
        "title_only": 0,
        "registered_absent": 0,
        "unregistered": 0,
        "scope_mismatch": 0,
        "chunks_only": 0,
        "body_stale": 0,
        "body_unchecked": 0,
        "stale_ids": [],
        "absent_ids": [],
        "mismatches": [],
    }
    # Cortex shows the most open tier any live row on its row holds (several local rows can share one: graph_commands, 8e8a260b)
    rank = {"local": 0, "people": 1, "shared": 2, "public": 3}
    most_open: dict[str, str] = {}
    for raw in rows:
        r_cu, r_vis = (raw["cortex_uuid"], raw["visibility"]) if hasattr(raw, "keys") else (raw[1], raw[2])
        if r_cu and rank.get(r_vis, 0) >= rank.get(most_open.get(str(r_cu), "local"), 0):
            most_open[str(r_cu)] = r_vis
    for raw in rows:
        sid, cu, vis, path = (
            (raw["id"], raw["cortex_uuid"], raw["visibility"], raw["canonical_path"])
            if hasattr(raw, "keys")
            else tuple(raw)
        )
        out["checked"] += 1
        if not cu:
            out["unregistered"] += 1
            continue
        row = remote.get(str(cu))
        if row is None:
            out["registered_absent"] += 1
            out["absent_ids"].append(sid)
            continue
        body = bool(row.get("body_hash") or row.get("retained_at"))
        chunks = bool(row.get("chunk_count"))
        if body or chunks:
            out["with_text"] += 1
            out["chunks_only"] += 0 if body else 1
            if row.get("body_hash"):
                _check_body_current(out, sid, path, str(row["body_hash"]))
        else:
            out["title_only"] += 1
        if row.get("visibility") != most_open.get(str(cu), vis):
            out["scope_mismatch"] += 1
            out["mismatches"].append({"id": sid, "local": vis, "cortex": row.get("visibility")})
    return out


def push_body_now(cortex_url, api_key, source_id: str, cortex_uuid: str, conn=None) -> dict | None:
    """Upload one source's text to Cortex at the moment it is shared (David 2026-12-21: what is shared from now on goes
    up by itself; the backlog of sources shared by the old default stays a reviewed `--apply --push-bodies` run).
    Small bodies only, as --push-bodies does; None when skipped (no local file, too large). Never raises. ``conn`` is the
    database the row lives in when it is not this practice's (update-artifacts --project-id shares another practice's
    source; the default database never held it and no body was sent)."""
    try:
        query = (
            "SELECT id, cortex_uuid, size_bytes, canonical_path, mime_type, source_type, source_url "
            "FROM epistemic_sources WHERE id = ?"
        )
        if conn is not None:
            raw = conn.execute(query, (source_id,)).fetchone()
        else:
            from empirica.data.session_database import SessionDatabase

            db = SessionDatabase()
            try:
                raw = db.conn.execute(query, (source_id,)).fetchone()
            finally:
                db.close()
        if raw is None:
            return None
        keys = ("id", "cortex_uuid", "size_bytes", "canonical_path", "mime_type", "source_type", "source_url")
        row = dict(raw) if hasattr(raw, "keys") else dict(zip(keys, raw, strict=False))
        return _maybe_push_small_body(cortex_url, api_key, cortex_uuid, row)
    except Exception as e:
        return {"pushed": False, "error": f"{type(e).__name__}: {e}"}


def _push_registered_bodies(db_conn, cortex_url, api_key, already: set, held) -> list[dict]:
    """Push the body of every registered, shared, live source Cortex does not hold yet (audit 2026-12-04: --push-bodies
    reached only id-mismatch pairs, never the rows source-add registered, so no shared file ever reached Cortex). A
    source Cortex asked for (body_wanted_at) is among those it does not hold."""
    rows = db_conn.execute(
        "SELECT id, cortex_uuid, size_bytes, canonical_path, mime_type, source_type, source_url FROM epistemic_sources "
        "WHERE cortex_uuid IS NOT NULL AND visibility IN ('shared', 'public', 'people') AND COALESCE(archived, 0) = 0"
    ).fetchall()
    out: list[dict] = []
    for raw in rows:
        row = dict(raw) if hasattr(raw, "keys") else dict(zip(
            ("id", "cortex_uuid", "size_bytes", "canonical_path", "mime_type", "source_type", "source_url"), raw
        ))  # fmt: skip
        cu = row["cortex_uuid"]
        state = _held_state(cu, row, held)
        if cu in already or state == "current":
            continue
        pushed = (
            _maybe_push_small_body(cortex_url, api_key, cu, row, replace=True)
            if state == "stale"
            else _maybe_push_small_body(cortex_url, api_key, cu, row)
        )
        if pushed is not None:
            out.append(pushed)
    return out


def _load_local_sources(db, project_id: str, practice_scope: bool = True) -> list[dict]:
    """Non-archived rows with everything the matcher needs.

    Practice-scoped by default — see `_run_register_shared_backfill`. Unlike that
    function this read IS coupled to filtered writes downstream
    (`_set_cortex_uuid_alias`, `_swap_source_id` and its finding-ref cascade), so
    widening it alone would leave those writes matching zero rows in silence. They
    are widened in the same commit; the writes now key on `id` only, which is
    unique within a practice because the db path IS the practice boundary.
    """
    cursor = db.conn.cursor()
    has_visibility = any(r[1] == "visibility" for r in cursor.execute("PRAGMA table_info(epistemic_sources)"))
    # local means kept off Cortex (David 2026-11-19): a local source's hash, id and path are not sent for matching.
    not_local = "AND COALESCE(visibility, 'local') != 'local'" if has_visibility else ""
    cursor.execute(
        "SELECT id, title, source_url, content_hash, size_bytes, "
        "canonical_path, mime_type, source_metadata "
        "FROM epistemic_sources "
        f"WHERE {'1=1' if practice_scope else 'project_id = ?'} AND COALESCE(archived, 0) = 0 {not_local}",
        [] if practice_scope else [project_id],
    )
    rows = []
    for r in cursor.fetchall():
        rows.append(
            {
                "id": r[0],
                "title": r[1],
                "source_url": r[2],
                "content_hash": r[3],
                "size_bytes": r[4],
                "canonical_path": r[5],
                "mime_type": r[6],
                "source_metadata": r[7],
            }
        )
    return rows


def _backfill_identity(db, rows: list[dict]) -> int:
    """Lazy half of migration 050: compute identity for file-backed rows
    that predate the columns. Mutates `rows` in place and persists —
    additive metadata, safe in dry-run."""
    from empirica.cli.command_handlers.artifact_log_commands import (
        _compute_content_identity,
    )

    backfilled = 0
    for row in rows:
        if row["content_hash"]:
            continue
        path = row["canonical_path"] or _doc_path_from_metadata(row)
        if not path and row["source_url"] and not str(row["source_url"]).startswith(("http://", "https://")):
            path = row["source_url"]
        if not path:
            continue
        # A stored repo-relative locator must be resolved before it is hashed, or it is read against whatever the cwd is.
        from empirica.core.sources.canonical_path import resolve

        located = resolve(path)
        identity = _compute_content_identity(str(located) if located is not None else path)
        if not identity["content_hash"]:
            continue
        db.conn.execute(
            "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, "
            "canonical_path = ?, mime_type = ? WHERE id = ?",
            (
                identity["content_hash"],
                identity["size_bytes"],
                identity["canonical_path"],
                identity["mime_type"],
                row["id"],
            ),
        )
        row.update(identity)
        backfilled += 1
    if backfilled:
        db.conn.commit()
    return backfilled


# Artifact tables that can carry the legacy `source_refs` citation column.
# (label, table) — label is what the report calls the citing artifact type.
_CITATION_TABLES: tuple[tuple[str, str], ...] = (
    ("finding", "project_findings"),
    ("unknown", "project_unknowns"),
    ("dead_end", "project_dead_ends"),
    ("mistake", "mistakes_made"),
    ("assumption", "assumptions"),
    ("decision", "decisions"),
)


def _parse_source_refs(raw: Any) -> list[str]:
    """Parse a `source_refs` cell into source ids.

    The column has been written both as a JSON list and as a comma-separated
    string over the years, so accept both rather than assuming one shape.
    """
    if not raw:
        return []
    text = str(raw).strip()
    if not text or text in ("[]", "null", "None"):
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [str(v).strip() for v in parsed if str(v).strip()]
        if isinstance(parsed, str):
            text = parsed
    except (json.JSONDecodeError, TypeError):
        pass
    return [part.strip() for part in text.split(",") if part.strip()]


def _project_db_path(project_id: str) -> str | None:
    """Resolve a registered project's session DB from the global registry.

    Returns None when the project isn't registered or has no DB on disk, so the
    caller can fall back to session-context resolution.
    """
    try:
        from empirica.api.registry import find_by_project_id, load_registry

        entry = find_by_project_id(load_registry(), project_id)
    except Exception:
        return None
    path = (entry or {}).get("path")
    if not path:
        return None
    candidate = Path(path) / ".empirica" / "sessions" / "sessions.db"
    return str(candidate) if candidate.is_file() else None


def _run_citation_backfill(db, project_id: str, apply: bool) -> dict:
    """Promote legacy `source_refs` COLUMN citations into real `sourced_from` EDGES,
    and report this practice's citation health.

    Why: `--source` historically serialized ids into the `source_refs` column only,
    so those citations were invisible to the artifact graph — weave/connectivity,
    `sources-map`, the daemon's `related_from` projection, and `sanctify`'s
    zombie-source check all read EDGES. `breadcrumbs._attach_sources` writes the edge
    for new logs; this recovers the ones written before that landed.

    Honest expectation: the recoverable set is small (measured 2026-07-25 across the
    whole local fleet: 446 sources, only 6 artifacts carrying `source_refs`). The
    backfill is cheap, correct and idempotent, but it is NOT what makes a practice's
    sources well-cited — that is citation discipline at log time. Hence the
    `citation_health` block: it reports how many sources nothing references, which is
    the number a practice can actually act on.

    Purely local: no cortex calls, so it works for any practice (tenant or AI) with
    just `--project-id`. Dry-run unless `apply`.
    """
    cur = db.conn.cursor()

    # PRACTICE-scoped, not single-project_id scoped. The session DB lives at
    # {project_path}/.empirica/sessions/sessions.db — one DB per practice — so every
    # row in it is this practice's by construction, while its project_id DRIFTS over
    # the practice's life (measured on empirica: 63 sources across 4 ids, 3 of them
    # absent from registry.yaml). Filtering to the one canonical id would hide the
    # drifted rows from gardening — and would disagree with the daemon, which reads
    # the same set practice-scoped. Run this from within the practice whose DB you
    # want to garden.
    valid_sources: set[str] = set()
    try:
        cur.execute("SELECT id FROM epistemic_sources")
        valid_sources = {r[0] for r in cur.fetchall()}
    except sqlite3.OperationalError as e:
        return {"ok": False, "error": f"epistemic_sources unreadable: {e}"}

    existing: set[tuple[str, str]] = set()
    try:
        cur.execute("SELECT from_id, to_id FROM artifact_edges WHERE relation = 'sourced_from'")
        existing = {(r[0], r[1]) for r in cur.fetchall()}
    except sqlite3.OperationalError:
        pass  # pre-edges schema — everything is "to create"

    to_create: list[dict] = []
    already: int = 0
    dangling: list[dict] = []
    scanned: int = 0

    for label, table in _CITATION_TABLES:
        try:
            cur.execute(
                # `table` interpolates only from the fixed _CITATION_TABLES literal.
                # Practice-scoped (no project_id filter) for the same reason as the
                # source read above — citing artifacts drift across ids too.
                f"SELECT id, source_refs FROM {table} "
                f"WHERE source_refs IS NOT NULL AND source_refs NOT IN ('', '[]', 'null')"
            )
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            continue  # table or column absent on this project's schema — normal drift
        for artifact_id, refs in rows:
            scanned += 1
            for sid in _parse_source_refs(refs):
                if sid not in valid_sources:
                    # Never fabricate an edge to a source that isn't there — that
                    # would plant dangling edges the graph would have to carry.
                    dangling.append({"artifact_id": artifact_id, "type": label, "missing_source_id": sid})
                    continue
                if (artifact_id, sid) in existing:
                    already += 1
                    continue
                to_create.append({"artifact_id": artifact_id, "type": label, "source_id": sid})

    created = 0
    write_failures: list[dict] = []
    if apply and to_create:
        for edge in to_create:
            try:
                db.conn.execute(
                    "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'sourced_from')",
                    (edge["artifact_id"], edge["source_id"]),
                )
                created += 1
            except sqlite3.OperationalError as e:
                # Surface in the receipt rather than a debug log — a partial backfill
                # that reports itself as clean is the failure mode worth avoiding.
                write_failures.append({**edge, "error": str(e)})
        db.conn.commit()

    # Citation health — the number that actually matters. A source nothing references
    # is what `sanctify` calls a zombie; a practice with many is under-citing, which no
    # backfill can fix.
    #
    # Scored over ACTIVE sources only. An archived source is retired: nothing should
    # reference it, so counting it as "uncited" would inflate the number gardening
    # asks the practice to act on. (Backfill itself still writes edges to archived
    # sources — the citation really happened; it just isn't a live gap.)
    cited: set[str] = set()
    try:
        cur.execute(
            "SELECT DISTINCT to_id FROM artifact_edges WHERE relation = 'sourced_from'",
        )
        cited = {r[0] for r in cur.fetchall()}
    except sqlite3.OperationalError:
        pass
    if apply:
        cited |= {e["source_id"] for e in to_create}

    active_sources = valid_sources
    archived_count = 0
    try:
        cur.execute("SELECT id FROM epistemic_sources WHERE COALESCE(archived, 0) = 0")
        active_sources = {r[0] for r in cur.fetchall()}
        archived_count = len(valid_sources) - len(active_sources)
    except sqlite3.OperationalError:
        pass  # pre-archive schema — every source counts as active
    uncited = len(active_sources - cited)

    return {
        "ok": True,
        "dry_run": not apply,
        "mode": "backfill-citations",
        "project_id": project_id,
        "artifacts_with_source_refs": scanned,
        "edges_already_present": already,
        "edges_to_create": len(to_create) if not apply else 0,
        "edges_created": created,
        "write_failures": write_failures,
        "dangling_refs": dangling,
        "citation_health": {
            "sources_active": len(active_sources),
            "sources_archived": archived_count,
            "sources_cited": len(active_sources & cited),
            "sources_uncited": uncited,
            "note": (
                "Uncited sources are invisible as 'citing artifacts' and count as "
                "zombies to `sanctify`. Backfill only recovers legacy source_refs; "
                "closing the gap means citing sources at log time (--source / "
                "sourced_from in log-artifacts)."
            ),
        },
    }


def _doc_path_from_metadata(row: dict) -> str | None:
    try:
        meta = json.loads(row.get("source_metadata") or "{}")
        return meta.get("doc_path")
    except (json.JSONDecodeError, TypeError):
        return None


# Catalogue lookup accepts at most this many hashes per call (server-side
# cap in the pinned contract). Larger practices get chunked requests.
CATALOGUE_LOOKUP_BATCH = 500


def _discover_candidates(
    cortex_url: str | None,
    api_key: str | None,
    rows: list[dict],
) -> tuple[dict[str, dict], str]:
    """Look up catalogue rows by content_hash, chunked to the server cap.

    Returns ({content_hash: catalogue_row}, status). Hashes with no
    catalogue match are simply absent from the response. Connection
    errors degrade to an empty candidate set with an honest status so
    the verb stays useful (backfill still ran).
    """
    if not cortex_url or not api_key:
        return {}, "skipped_no_cortex_config"
    hashes = sorted({r["content_hash"] for r in rows if r["content_hash"]})
    if not hashes:
        return {}, "skipped_no_hashed_rows"
    candidates: dict[str, dict] = {}
    try:
        for i in range(0, len(hashes), CATALOGUE_LOOKUP_BATCH):
            body = _http_json(
                f"{cortex_url}{CATALOGUE_LOOKUP_PATH}",
                api_key,
                method="POST",
                payload={"content_hashes": hashes[i : i + CATALOGUE_LOOKUP_BATCH]},
            )
            candidates.update(
                {c["content_hash"]: c for c in body.get("sources", []) if c.get("content_hash") and c.get("id")}
            )
        return candidates, "ok"
    except urllib.error.HTTPError as e:
        return {}, unavailable_from_error(e) or f"unavailable_http_{e.code}"
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        return {}, f"unavailable: {e}"


def _reconcile_unreached(discovery_status, confirm_status) -> str | None:
    """Why the reconcile could not ask Cortex, or None. A skip (no config, nothing to match) is not a failure; an
    unavailable or HTTP-error status is, and used to print ok and exit 0 (local-server audit, goal 4103d1b1)."""
    for status in (discovery_status, confirm_status):
        text = str(status or "")
        if text and text != "ok" and not text.startswith("skipped"):
            return text
    return None


def _propose_matches(
    rows: list[dict],
    candidates: dict[str, dict],
) -> list[dict]:
    """Pair local rows with catalogue rows by content_hash. Rows whose id
    already equals the catalogue id are reconciled — skip."""
    from empirica.core.sources import outgoing

    proposed = []
    for row in rows:
        cand = candidates.get(row["content_hash"] or "")
        if not cand or cand["id"] == row["id"]:
            continue
        proposed.append(
            {
                "local_uuid": row["id"],
                "cortex_uuid": cand["id"],
                "content_hash": row["content_hash"],
                "canonical_path": outgoing.path(row["canonical_path"]),
            }
        )
    return proposed


def _confirm_matches(
    cortex_url: str | None,
    api_key: str | None,
    proposed: list[dict],
) -> tuple[list[dict], list[dict], str]:
    """POST the pinned reconcile contract. Catalogue validates hash +
    tenancy; we swap only what it confirms."""
    if not cortex_url or not api_key:
        return [], [], "skipped_no_cortex_config"
    try:
        body = _http_json(
            f"{cortex_url}{RECONCILE_PATH}",
            api_key,
            method="POST",
            payload={"matches": proposed},
        )
        return (body.get("confirmed", []), body.get("rejected", []), "ok")
    except urllib.error.HTTPError as e:
        return [], [], unavailable_from_error(e) or f"unavailable_http_{e.code}"
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        return [], [], f"unavailable: {e}"


def _set_cortex_uuid_alias(db, local_uuid: str, cortex_uuid: str) -> dict:
    """Non-destructive adopt (Unified Source Identity, Option A): record the
    catalogue uuid as an ALIAS on the local row WITHOUT rewriting its PK.

    The daemon resolves ``id OR cortex_uuid``, so both address the same source —
    no edge cascade, no Qdrant re-key, offline-safe. Use ``--converge`` for the
    destructive one-uuid PK-swap (``_swap_source_id``) when full convergence is
    wanted. Returns a status dict mirroring ``_swap_source_id``'s shape.
    """
    result = {"local_uuid": local_uuid, "cortex_uuid": cortex_uuid, "aliased": False}
    cursor = db.conn.cursor()
    try:
        cursor.execute(
            # Keyed on id alone: the source came from a practice-scoped read, so a
            # project_id filter here would silently match zero rows for any source
            # sitting under a drifted id — the write half of the under-read.
            "UPDATE epistemic_sources SET cortex_uuid = ? WHERE id = ?",
            (cortex_uuid, local_uuid),
        )
        db.conn.commit()
        if cursor.rowcount == 0:
            result["error"] = "local row not found"
        else:
            result["aliased"] = True
    except Exception as e:
        db.conn.rollback()
        result["error"] = str(e)
    return result


def _swap_source_id(
    db,
    project_id: str,
    local_uuid: str,
    cortex_uuid: str,
) -> dict:
    """PK-swap one source to its catalogue uuid + cascade every local
    reference. One SQLite transaction — all-or-nothing per source.

    Cascade surface (verified against schema):
      - epistemic_sources.id (the row itself)
      - artifact_edges.from_id / to_id (sourced_from edges)
      - epistemic_sources.archive_target_id (supersession pointers)
      - project_findings.source_refs (JSON array of source uuids,
        migration 036 — explicit --source linking; the auto-extracted
        file-path refs in finding data are paths, not uuids, untouched)
      - workspace-DB entity_artifacts (separate database, best-effort)

    Qdrant points keep the old id until `empirica rebuild` regenerates
    them from SQLite.
    """
    result = {
        "local_uuid": local_uuid,
        "cortex_uuid": cortex_uuid,
        "swapped": False,
        "edges": 0,
        "archive_targets": 0,
        "finding_refs": 0,
        "entity_links": "skipped",
    }
    cursor = db.conn.cursor()
    try:
        cursor.execute("BEGIN")
        cursor.execute(
            # id-only, as above. A PK swap that no-ops because the row sits under a
            # drifted project_id would still cascade every REFERENCE to the new id,
            # leaving them pointing at a row that was never renamed.
            "UPDATE epistemic_sources SET id = ? WHERE id = ?",
            (cortex_uuid, local_uuid),
        )
        if cursor.rowcount == 0:
            db.conn.rollback()
            result["error"] = "local row not found (already swapped?)"
            return result

        from empirica.core.canonical.empirica_git.graph_note_export import edge_sources_touching, mark_edges_dirty

        touched = edge_sources_touching(db.conn, local_uuid)
        cursor.execute(
            "UPDATE artifact_edges SET from_id = ? WHERE from_id = ?",
            (cortex_uuid, local_uuid),
        )
        edges = cursor.rowcount
        cursor.execute(
            "UPDATE artifact_edges SET to_id = ? WHERE to_id = ?",
            (cortex_uuid, local_uuid),
        )
        edges += cursor.rowcount
        result["edges"] = edges
        if edges:
            # The old id's note and every note that linked to it are rewritten at the next export (goal b29f37b0).
            mark_edges_dirty(db.conn, touched | {cortex_uuid})

        cursor.execute(
            "UPDATE epistemic_sources SET archive_target_id = ? WHERE archive_target_id = ?",
            (cortex_uuid, local_uuid),
        )
        result["archive_targets"] = cursor.rowcount

        result["finding_refs"] = _swap_finding_source_refs(
            cursor,
            local_uuid,
            cortex_uuid,
        )

        db.conn.commit()
        result["swapped"] = True
    except sqlite3.Error as e:
        db.conn.rollback()
        result["error"] = str(e)
        return result

    result["entity_links"] = _swap_workspace_entity_links(
        local_uuid,
        cortex_uuid,
    )
    # The note is canonical: it follows the id, or a rebuild restores the old one (1.16.x, goal a34eef6d).
    from empirica.core.canonical.empirica_git.goal_note_state import _project_root
    from empirica.core.canonical.empirica_git.source_store import rename_source_note

    root = _project_root(db.conn)
    result["note"] = rename_source_note(local_uuid, cortex_uuid, root) if root else "no project: note not moved"
    return result


def _swap_finding_source_refs(
    cursor,
    local_uuid: str,
    cortex_uuid: str,
) -> int:
    """Rewrite source_refs JSON arrays on findings that cite the old id.

    Practice-scoped, and this one is a data-integrity matter rather than a
    visibility one: findings drift across project_ids exactly as sources do, so a
    `project_id` filter here would rename the source and leave every finding under
    a drifted id still citing the OLD uuid — dangling refs created by the repair.
    The cascade must cover every citation in the practice or it must not run.
    """
    cursor.execute(
        "SELECT id, source_refs FROM project_findings WHERE source_refs LIKE ?",
        (f"%{local_uuid}%",),
    )
    updated = 0
    for finding_id, refs_json in cursor.fetchall():
        try:
            refs = json.loads(refs_json or "[]")
        except json.JSONDecodeError:
            continue
        if local_uuid not in refs:
            continue
        refs = list(dict.fromkeys(cortex_uuid if r == local_uuid else r for r in refs))  # it may cite both
        cursor.execute(
            "UPDATE project_findings SET source_refs = ? WHERE id = ?",
            (json.dumps(refs), finding_id),
        )
        updated += 1
    return updated


def _swap_workspace_entity_links(local_uuid: str, cortex_uuid: str) -> str:
    """Best-effort swap in the global workspace DB's entity_artifacts.
    Separate database — failure here must not unwind the project-DB swap."""
    try:
        from empirica.data.repositories.workspace_db import WorkspaceDBRepository, _get_workspace_db_path

        if not _get_workspace_db_path().exists():
            return "skipped: no workspace database"  # opening would create an empty one
        with WorkspaceDBRepository.open() as repo:
            cursor = repo.conn.cursor()
            # UNIQUE(artifact_type, artifact_id, entity_type, entity_id): where the cortex id is already
            # linked to an entity the local id is linked to, the local row is a duplicate. Drop it, or one
            # such row aborts the whole update and leaves every link on the local id.
            cursor.execute(
                "DELETE FROM entity_artifacts WHERE artifact_type = 'source' AND artifact_id = ? AND EXISTS ("
                "SELECT 1 FROM entity_artifacts o WHERE o.artifact_type = 'source' AND o.artifact_id = ? "
                "AND o.entity_type = entity_artifacts.entity_type AND o.entity_id = entity_artifacts.entity_id)",
                (local_uuid, cortex_uuid),
            )
            cursor.execute(
                "UPDATE entity_artifacts SET artifact_id = ? WHERE artifact_type = 'source' AND artifact_id = ?",
                (cortex_uuid, local_uuid),
            )
            repo.conn.commit()
            return f"updated_{cursor.rowcount}"
    except Exception as e:
        return f"skipped: {e}"


def _http_json(
    url: str,
    api_key: str,
    method: str = "GET",
    payload: dict | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _emit(output: str, payload: dict, human: str | None = None) -> None:
    if output == "json":
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(human or json.dumps(payload, indent=2, default=str))


def _render_citation_human(p: dict) -> str:
    if not p.get("ok"):
        return f"sources-reconcile --backfill-citations — FAILED: {p.get('error')}"
    h = p.get("citation_health", {})
    lines = [
        f"sources-reconcile --backfill-citations — {'DRY RUN' if p['dry_run'] else 'APPLIED'}",
        f"  Artifacts w/ source_refs: {p['artifacts_with_source_refs']}",
        f"  Edges already present:    {p['edges_already_present']}",
    ]
    if p["dry_run"]:
        lines.append(f"  Edges to create:          {p['edges_to_create']}")
        if p["edges_to_create"]:
            lines.append("  Run with --apply to write them.")
    else:
        lines.append(f"  Edges created:            {p['edges_created']}")
    for f in p.get("write_failures", [])[:5]:
        lines.append(f"    ! write failed {str(f.get('artifact_id'))[:8]} → {f.get('error')}")
    for d in p.get("dangling_refs", [])[:5]:
        lines.append(
            f"    - dangling ref {str(d.get('artifact_id'))[:8]} → missing source {str(d.get('missing_source_id'))[:8]}"
        )
    lines += [
        "  Citation health (active sources):",
        f"    active:          {h.get('sources_active', 0)}  (archived, not scored: {h.get('sources_archived', 0)})",
        f"    cited:           {h.get('sources_cited', 0)}",
        f"    UNCITED:         {h.get('sources_uncited', 0)}",
    ]
    if h.get("sources_uncited"):
        lines.append("    ^ nothing references these; backfill can't fix that — cite sources at log time")
    return "\n".join(lines)


def _render_reach(r: dict | None) -> list[str]:
    if r is None:
        return ["  Reach on Cortex:      not measured (Cortex not configured or its catalogue unreadable)"]
    lines = [
        f"  Reach on Cortex:      {r['with_text']} with text, {r['title_only']} title only, "
        f"{r['registered_absent']} stamped but absent, {r['unregistered']} never registered (of {r['checked']} shared)"
    ]
    if r["scope_mismatch"]:
        lines.append(f"    ! {r['scope_mismatch']} listed at a different scope than they were shared at")
    if r.get("body_stale"):
        lines.append(
            f"    ! {r['body_stale']} text(s) on Cortex are older than the file here "
            "(`sources-reconcile --apply --push-bodies` sends the current text as a replacement): "
            + ", ".join(i[:8] for i in r["stale_ids"][:8])
        )
    if r["registered_absent"]:
        lines.append(
            "    ! stamped here but missing from Cortex's list: " + ", ".join(i[:8] for i in r["absent_ids"][:8])
        )
    return lines


def _render_human(p: dict) -> str:
    lines = [
        f"sources-reconcile — {'DRY RUN' if p['dry_run'] else 'APPLIED'}",
        f"  Local sources:        {p['local_sources']}"
        + (f" ({p['local_left_out']} local or untagged left out: kept off Cortex)" if p.get("local_left_out") else ""),
        f"  Identity backfilled:  {p['backfilled_identity']}",
        f"  Catalogue discovery:  {p['discovery']} ({p['candidates']} candidates)",
        f"  Matches proposed:     {p['proposed']}",
        f"  Confirm call:         {p['confirm']}",
        f"  Confirmed:            {len(p['confirmed'])}",
        f"  Rejected:             {len(p['rejected'])}",
    ]
    for r in p["rejected"][:10]:
        lines.append(f"    - {r.get('local_uuid', '?')[:8]} → {r.get('reason')}")
    lines.extend(_render_reach(p.get("reach")))
    if p["dry_run"] and p["confirmed"]:
        lines.append("  Run with --apply to perform the swaps.")
    for s in p["swapped"]:
        tag = "✓" if s.get("swapped") else f"! {s.get('error')}"
        lines.append(
            f"  {tag} {s['local_uuid'][:8]} → {s['cortex_uuid'][:8]} "
            f"(edges={s['edges']}, finding_refs={s['finding_refs']}, "
            f"entity_links={s['entity_links']})"
        )
    if sys.stdout.isatty() and not p["dry_run"] and p["swapped"]:
        lines.append("  Note: run `empirica rebuild` to re-point Qdrant entries.")
    return "\n".join(lines)
