"""Artifact list endpoints for the local daemon (v0.5 LOCAL-ARTIFACTS).

Eight per-type GETs sharing project-scoping + edge attachment:
  /api/v1/goals
  /api/v1/findings
  /api/v1/decisions
  /api/v1/unknowns
  /api/v1/dead-ends
  /api/v1/mistakes
  /api/v1/assumptions
  /api/v1/sources

All endpoints are scoped to the daemon's active project (resolved at startup
via `daemon_project.get_cached_daemon_project()`). If the daemon is launched
outside any project, every endpoint returns 503 with a hint.

Each row carries `related_to[]` populated from the `artifact_edges` table
(post-migration 041). Inverse-edge queries are cheap thanks to the
`(to_id, relation)` index.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from empirica.api.daemon_project import (
    get_cached_daemon_project,
    resolve_for_request,
)
from empirica.api.entity_mint_auth import verify_mint_bearer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["artifacts"], dependencies=[Depends(verify_mint_bearer)])


# ── Project-scope resolution ─────────────────────────────────────────


def _resolve_project_dict(
    project_id: str | None = None,
    path: str | None = None,
) -> dict:
    """Resolve the project dict for one request.

    Precedence:
      1. `?path=Y` — power-user bypass, opens Y/.empirica/ directly.
      2. `?project_id=X` — registry lookup. 404 if X not in registry.
      3. Neither — falls back to daemon's cached CWD-bound project. 503
         if daemon wasn't launched inside any project tree.

    Returns a project dict (project_id / project_path / project_name /
    project_slug / repo_url) or raises HTTPException (404 / 503).
    """
    if project_id or path:
        project = resolve_for_request(project_id=project_id, project_path_override=path)
        if not project or not project.get("project_path"):
            if path:
                raise HTTPException(
                    status_code=404,
                    detail={
                        "error": "path is not an Empirica project",
                        "hint": (
                            f"No .empirica/project.yaml found at or above {path}. "
                            "Use ?project_id=X with a registered project, or omit "
                            "both params to use the daemon's CWD-bound project."
                        ),
                    },
                )
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "project not registered with daemon",
                    "hint": (
                        "Run `empirica projects-discover --register` or add the project to ~/.empirica/registry.yaml"
                    ),
                },
            )
        return project

    project = get_cached_daemon_project()
    if not project or not project.get("project_path"):
        raise HTTPException(
            status_code=503,
            detail=(
                "Daemon not bound to a project. Run `empirica serve` from inside "
                "a project tree, register projects via `empirica projects-discover "
                "--register`, or pass ?project_id=X / ?path=Y per request."
            ),
        )
    return project


# ── DB connection (per-request) ──────────────────────────────────────


class _ReadOnlyDB:
    """Lightweight sqlite3 wrapper for daemon read endpoints.

    Daemon doesn't need SessionDatabase's migration runner / repositories /
    schema-create behavior — it's a read-only consumer of a project's existing
    sqlite. Direct sqlite3 keeps the route handlers fast and avoids dragging
    in the full SessionDatabase init chain.
    """

    def __init__(self, db_path: str):
        import sqlite3

        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row

    def close(self):
        if self.conn:
            self.conn.close()


def _open_db_for(project: dict) -> _ReadOnlyDB:
    """Open a read-only sqlite connection to the resolved project's sqlite."""
    from pathlib import Path

    project_path = project["project_path"]
    db_path = str(Path(project_path) / ".empirica" / "sessions" / "sessions.db")
    return _ReadOnlyDB(db_path)


# `_open_db()` — the single-project backward-compat alias — was REMOVED 2026-07-31.
#
# Its own docstring said "endpoints that haven't been threaded with per-request
# ?project_id= / ?path= yet", and that TODO quietly became a capability boundary:
# every read route migrated to `_open_db_for(_resolve_project_dict(...))` and every
# WRITE route stayed behind. With one daemon serving the fleet, a practice could
# read any project's artifacts and correct only the daemon's own — reported by a
# peer as a missing capability, because from where they stood it was.
#
# Deleted rather than deprecated: leaving two ways to open a database is what let
# the two sets of routes drift apart in the first place, and a comment saying
# "prefer the other one" had already failed to prevent exactly that.


# ── Edge attachment ──────────────────────────────────────────────────


def _attach_related_to(db, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """For each row in `rows`, populate `related_to` + `related_from` from artifact_edges.

    Both use the same wire shape (per spec wire contract):
        [{"id": "<other-artifact-id>", "type": "<type>", "relation": "<rel>"}, ...]

    - ``related_to``   — edges where this artifact is the SOURCE (outgoing).
    - ``related_from`` — edges where this artifact is the TARGET (incoming).

    Both directions are needed because edges are stored once, directionally. An
    artifact that cites a source is written as ``finding --sourced_from--> source``,
    so the SOURCE's own row has no outgoing edge at all — querying only `from_id`
    left every source with ``related_to: []`` even when many findings cited it, and
    consumers had to scan the whole artifact graph client-side to rebuild "citing
    artifacts". ``related_from`` projects that server-side.

    Two queries for all rows (`from_id IN (...)`, `to_id IN (...)`), then in-memory
    grouping; counterpart types are resolved in a single pass over the union of ids,
    so adding the direction costs one query, not one per row. Edge rows whose
    counterpart type can't be inferred (not found in any artifact table) get
    `type: "unknown"` so the wire contract still holds.
    """
    if not rows or not db.conn:
        return rows
    from_ids = [r["id"] for r in rows]
    if not from_ids:
        return rows

    placeholders = ",".join("?" * len(from_ids))
    cursor = db.conn.cursor()
    # Older project sessions.db files (pre-edges schema) lack artifact_edges.
    # Treat as no-edges rather than 500ing — the daemon's job is to serve
    # what each project's DB actually has. Schema drift is normal across
    # projects registered at different times. The per-table type lookups
    # below already use the same defensive pattern.
    import sqlite3 as _sqlite3

    try:
        cursor.execute(
            f"SELECT from_id, to_id, relation FROM artifact_edges WHERE from_id IN ({placeholders})",
            from_ids,
        )
        raw_edges = cursor.fetchall()
        cursor.execute(
            f"SELECT from_id, to_id, relation FROM artifact_edges WHERE to_id IN ({placeholders})",
            from_ids,
        )
        raw_in_edges = cursor.fetchall()
    except _sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            for row in rows:
                row["related_to"] = []
                row["related_from"] = []
            return rows
        raise

    # Resolve counterpart id → type, checking each artifact table once for the union
    # of BOTH directions' counterparts (outgoing targets + incoming sources).
    to_ids = list({e[1] for e in raw_edges} | {e[0] for e in raw_in_edges})
    type_index: dict[str, str] = {}
    if to_ids:
        type_lookups = [
            ("finding", "project_findings"),
            ("unknown", "project_unknowns"),
            ("dead_end", "project_dead_ends"),
            ("mistake", "mistakes_made"),
            ("assumption", "assumptions"),
            ("decision", "decisions"),
            ("source", "epistemic_sources"),
            ("goal", "goals"),
        ]
        ph = ",".join("?" * len(to_ids))
        for type_label, table in type_lookups:
            try:
                cursor.execute(f"SELECT id FROM {table} WHERE id IN ({ph})", to_ids)
                for row in cursor.fetchall():
                    type_index[row[0]] = type_label
            except Exception as e:
                logger.debug(f"_attach_related_to: type lookup on {table} failed: {e}")

    # Group outgoing edges by from_id (counterpart = to_id)
    edges_by_from: dict[str, list[dict[str, str]]] = {}
    for from_id, to_id, relation in raw_edges:
        edges_by_from.setdefault(from_id, []).append(
            {
                "id": to_id,
                "type": type_index.get(to_id, "unknown"),
                "relation": relation,
            }
        )

    # Group incoming edges by to_id (counterpart = from_id — the artifact pointing AT us)
    edges_by_to: dict[str, list[dict[str, str]]] = {}
    for from_id, to_id, relation in raw_in_edges:
        edges_by_to.setdefault(to_id, []).append(
            {
                "id": from_id,
                "type": type_index.get(from_id, "unknown"),
                "relation": relation,
            }
        )

    for row in rows:
        row["related_to"] = edges_by_from.get(row["id"], [])
        row["related_from"] = edges_by_to.get(row["id"], [])
    return rows


# ── Common shape helpers ──────────────────────────────────────────────


def _to_iso(epoch_or_iso: Any) -> str | None:
    """Normalize timestamp to ISO 8601 string. Accepts REAL epoch or already-ISO TEXT."""
    if epoch_or_iso is None:
        return None
    if isinstance(epoch_or_iso, str):
        return epoch_or_iso  # assume already ISO
    try:
        from datetime import datetime, timezone

        return datetime.fromtimestamp(float(epoch_or_iso), tz=timezone.utc).isoformat()
    except (ValueError, TypeError):
        return None


def _parse_data_json(raw: Any) -> dict:
    """Parse JSON data column to dict, returning {} on any error."""
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}


# ── Per-type read helpers ────────────────────────────────────────────


def _list_findings(db, project_id: str, limit: int, artifact_id: str | None = None) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    where = "project_id = ?"
    params: list[Any] = [project_id]
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, finding, finding_data, impact, epistemic_source, "
        f"session_id, goal_id, subtask_id, transaction_id, "
        f"subject, created_timestamp "
        f"FROM project_findings WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    return [
        {
            "id": r[0],
            "type": "finding",
            "title": (r[1] or "")[:100],
            "body": r[1] or "",
            "impact": r[3],
            "epistemic_source": r[4],
            "session_id": r[5],
            "goal_id": r[6],
            "subtask_id": r[7],
            "transaction_id": r[8],
            "subject": r[9],
            "created_at": _to_iso(r[10]),
            "data": _parse_data_json(r[2]),
        }
        for r in rows
    ]


def _list_unknowns(
    db, project_id: str, status: str, limit: int, artifact_id: str | None = None
) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    where = "project_id = ?"
    params: list[Any] = [project_id]
    if status == "open":
        where += " AND is_resolved = 0"
    elif status == "resolved":
        where += " AND is_resolved = 1"
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, unknown, unknown_data, impact, epistemic_source, "
        f"session_id, goal_id, subtask_id, transaction_id, "
        f"is_resolved, resolved_by, resolved_timestamp, created_timestamp "
        f"FROM project_unknowns WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    return [
        {
            "id": r[0],
            "type": "unknown",
            "title": (r[1] or "")[:100],
            "body": r[1] or "",
            "impact": r[3],
            "epistemic_source": r[4],
            "session_id": r[5],
            "goal_id": r[6],
            "subtask_id": r[7],
            "transaction_id": r[8],
            "status": "resolved" if r[9] else "open",
            "resolved_by": r[10],
            "resolved_at": _to_iso(r[11]),
            "created_at": _to_iso(r[12]),
            "data": _parse_data_json(r[2]),
        }
        for r in rows
    ]


def _list_dead_ends(db, project_id: str, limit: int, artifact_id: str | None = None) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    where = "project_id = ?"
    params: list[Any] = [project_id]
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, approach, why_failed, dead_end_data, impact, epistemic_source, "
        f"session_id, goal_id, subtask_id, transaction_id, created_timestamp "
        f"FROM project_dead_ends WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    return [
        {
            "id": r[0],
            "type": "dead_end",
            "title": (r[1] or "")[:100],
            "body": r[1] or "",
            "why_failed": r[2],
            "impact": r[4],
            "epistemic_source": r[5],
            "session_id": r[6],
            "goal_id": r[7],
            "subtask_id": r[8],
            "transaction_id": r[9],
            "created_at": _to_iso(r[10]),
            "data": _parse_data_json(r[3]),
        }
        for r in rows
    ]


def _list_mistakes(db, project_id: str, limit: int, artifact_id: str | None = None) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    where = "project_id = ?"
    params: list[Any] = [project_id]
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, mistake, why_wrong, prevention, mistake_data, epistemic_source, "
        f"session_id, goal_id, transaction_id, created_timestamp "
        f"FROM mistakes_made WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    return [
        {
            "id": r[0],
            "type": "mistake",
            "title": (r[1] or "")[:100],
            "body": r[1] or "",
            "why_wrong": r[2],
            "prevention": r[3],
            "epistemic_source": r[5],
            "session_id": r[6],
            "goal_id": r[7],
            "transaction_id": r[8],
            "created_at": _to_iso(r[9]),
            "data": _parse_data_json(r[4]),
        }
        for r in rows
    ]


def _table_has_column(db, table: str, column: str) -> bool:
    """Cheap PRAGMA-based column existence check.

    Used to keep daemon endpoints schema-resilient: the same query shape
    must work on old project DBs (migration 043/045 hasn't run yet —
    no `description` column) and new ones (column present). Falls back
    to False on any error so callers default to the old-shape SELECT.

    Driver: David, 2026-05-17 — daemon's _list_goals/_list_assumptions/
    _list_decisions all forgot to SELECT `description` after migrations
    043+045 added the column. Extension rendered title-only goals even
    when bodies were stored. This helper lets each list endpoint
    conditionally include description without breaking old-schema DBs.
    """
    try:
        cursor = db.conn.cursor()
        cursor.execute(f"PRAGMA table_info({table})")
        return any(row[1] == column for row in cursor.fetchall())
    except Exception:
        return False


def _list_assumptions(
    db, project_id: str, confidence_min: float, limit: int, artifact_id: str | None = None
) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    has_desc = _table_has_column(db, "assumptions", "description")
    desc_col = ", description" if has_desc else ""
    where = "project_id = ? AND confidence >= ?"
    params: list[Any] = [project_id, confidence_min]
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, assumption, confidence, status, resolution_finding_id, "
        f"session_id, goal_id, transaction_id, created_timestamp, resolved_timestamp, "
        f"epistemic_source{desc_col} "
        f"FROM assumptions WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    return [
        {
            "id": r[0],
            "type": "assumption",
            "title": (r[1] or "")[:100],
            "body": r[1] or "",
            "description": (r[11] if has_desc and len(r) > 11 else None),
            "confidence": r[2],
            "status": r[3],
            "resolution_finding_id": r[4],
            "session_id": r[5],
            "goal_id": r[6],
            "transaction_id": r[7],
            "created_at": _to_iso(r[8]),
            "resolved_at": _to_iso(r[9]),
            "epistemic_source": r[10],
        }
        for r in rows
    ]


def _list_decisions(db, project_id: str, limit: int, artifact_id: str | None = None) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    has_desc = _table_has_column(db, "decisions", "description")
    desc_col = ", description" if has_desc else ""
    where = "project_id = ?"
    params: list[Any] = [project_id]
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, choice, rationale, alternatives, confidence_at_decision, "
        f"reversibility, outcome, regret_score, "
        f"session_id, goal_id, transaction_id, created_timestamp, epistemic_source{desc_col} "
        f"FROM decisions WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    return [
        {
            "id": r[0],
            "type": "decision",
            "title": (r[1] or "")[:100],
            "choice": r[1],
            "rationale": r[2],
            "alternatives": r[3],
            "confidence_at_decision": r[4],
            "reversibility": r[5],
            "outcome": r[6],
            "regret_score": r[7],
            "session_id": r[8],
            "goal_id": r[9],
            "transaction_id": r[10],
            "created_at": _to_iso(r[11]),
            "epistemic_source": r[12],
            "description": (r[13] if has_desc and len(r) > 13 else None),
        }
        for r in rows
    ]


def _list_sources(
    db,
    project_id: str,
    limit: int,
    include_archived: bool = False,
    practice_scope: bool = True,
    artifact_id: str | None = None,
) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    # Optional columns are schema-resilient (same pattern as _list_goals, David
    # 2026-05-17): archived (hide by default), cortex_uuid + visibility (bridge keys
    # to the cortex-cloud source population) were added by later migrations, so old
    # project DBs may lack them.
    has_archived = _table_has_column(db, "epistemic_sources", "archived")
    has_cuuid = _table_has_column(db, "epistemic_sources", "cortex_uuid")
    has_vis = _table_has_column(db, "epistemic_sources", "visibility")
    extra_cols = ""
    if has_cuuid:
        extra_cols += ", cortex_uuid"
    if has_vis:
        extra_cols += ", visibility"
    # Archived filter: previously absent, so a DELETE-archived source kept surfacing
    # (indistinguishable from active) — the "archived sources still surface in
    # extension" bug. Hidden by default; opt-in via include_archived.
    archived_clause = "AND (archived IS NOT 1) " if (has_archived and not include_archived) else ""
    # Practice-scoped read (sources-in-extension under-read).
    #
    # A practice's project_id drifts over its life, so its OWN sources end up under
    # several ids. Measured on empirica 2026-07-24: 63 sources, 49 under the canonical
    # id and 14 under three stale ids (3be592bd/258aa934/e0b752ae) that aren't in
    # registry.yaml at all — the rows are this repo's own artifacts (CANONICAL_SYSTEM_
    # PROMPT.md, session_database.py, …). Filtering to the ONE canonical project_id hid
    # them from the extension pane.
    #
    # Safe to read the whole table because `_open_db_for` opens a PER-PROJECT database
    # (`{project_path}/.empirica/sessions/sessions.db`): the db path IS the practice
    # boundary, so every row in it belongs to this practice by construction. There is no
    # other practice's data to leak.
    #
    # NOT keyed on `discovered_by_ai` — that column holds the TOOL identity
    # (`claude-code` / `rovodev` / NULL), not the practice, so keying on it would match
    # nothing and silently no-op.
    #
    # Non-destructive: rows keep their stored project_id (returned per row below), so the
    # drift stays visible and `epistemic gardening` can reconcile/archive/prune it. Pass
    # `practice_scope=False` for the strict single-project read.
    where = "1=1" if practice_scope else "project_id = ?"
    params: list[Any] = [] if practice_scope else [project_id]
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    cursor.execute(
        f"SELECT id, title, source_url, source_type, description, confidence, "
        f"epistemic_layer, session_id, discovered_by_ai, discovered_at, project_id{extra_cols} "
        f"FROM epistemic_sources WHERE {where} {archived_clause}"
        f"ORDER BY discovered_at DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d: dict[str, Any] = {
            "id": r[0],
            "type": "source",
            "title": r[1],
            "url": r[2],
            "source_type": r[3],
            "description": r[4],
            "confidence": r[5],
            "epistemic_layer": r[6],
            "session_id": r[7],
            "discovered_by_ai": r[8],
            "created_at": _to_iso(r[9]),
            # Stored project_id, surfaced so drift is visible rather than silently
            # aggregated away — gardening needs to see which sources sit under a stale id.
            "project_id": r[10],
        }
        idx = 11
        if has_cuuid:
            d["cortex_uuid"] = r[idx]
            idx += 1
        if has_vis:
            d["visibility"] = r[idx]
            idx += 1
        out.append(d)
    return out


def _list_goals(db, project_id: str, status: str, limit: int, artifact_id: str | None = None) -> list[dict[str, Any]]:
    cursor = db.conn.cursor()
    where = "project_id = ?"
    params: list[Any] = [project_id]
    if status == "active":
        where += " AND is_completed = 0 AND COALESCE(status, '') != 'abandoned'"
    elif status == "completed":
        where += " AND is_completed = 1"
    elif status == "planned":
        where += " AND status = 'planned'"
    if artifact_id:
        where += " AND id = ?"
        params.append(artifact_id)
    has_desc = _table_has_column(db, "goals", "description")
    desc_col = ", description" if has_desc else ""
    cursor.execute(
        f"SELECT id, objective, status, is_completed, goal_data, "
        f"session_id, transaction_id, created_timestamp, completed_timestamp{desc_col} "
        f"FROM goals WHERE {where} "
        f"ORDER BY created_timestamp DESC LIMIT ?",
        (*params, limit),
    )
    rows = cursor.fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        gd = _parse_data_json(r[4])
        out.append(
            {
                "id": r[0],
                "type": "goal",
                "objective": r[1],
                "description": (r[9] if has_desc and len(r) > 9 else None),
                "status": r[2],
                "is_completed": bool(r[3]),
                "tasks": gd.get("subtasks", []),
                "session_id": r[5],
                "transaction_id": r[6],
                "created_at": _to_iso(r[7]),
                "completed_at": _to_iso(r[8]),
                "data": gd,
            }
        )
    return out


# ── Endpoint handlers ────────────────────────────────────────────────


@router.get("/findings")
async def list_findings(
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(
        None, description="Registered project_id; falls back to daemon's CWD-bound project if omitted"
    ),
    path: str | None = Query(
        None, description="Filesystem path to project (power-user bypass; .empirica/project.yaml must exist)"
    ),
):
    """List recent findings. Scope: `?project_id=X` (registry), `?path=Y`
    (bypass), or daemon's CWD-bound project (default)."""
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"findings": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_findings(db, proj_pid, limit)
        rows = _attach_related_to(db, rows)
        return {"findings": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/unknowns")
async def list_unknowns(
    status: str = Query("open", pattern="^(open|resolved|all)$"),
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"unknowns": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_unknowns(db, proj_pid, status, limit)
        rows = _attach_related_to(db, rows)
        return {"unknowns": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/dead-ends")
async def list_dead_ends(
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"dead_ends": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_dead_ends(db, proj_pid, limit)
        rows = _attach_related_to(db, rows)
        return {"dead_ends": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/mistakes")
async def list_mistakes(
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"mistakes": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_mistakes(db, proj_pid, limit)
        rows = _attach_related_to(db, rows)
        return {"mistakes": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/assumptions")
async def list_assumptions(
    confidence_min: float = Query(0.0, ge=0.0, le=1.0),
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"assumptions": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_assumptions(db, proj_pid, confidence_min, limit)
        rows = _attach_related_to(db, rows)
        return {"assumptions": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/decisions")
async def list_decisions(
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"decisions": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_decisions(db, proj_pid, limit)
        rows = _attach_related_to(db, rows)
        return {"decisions": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/sources")
async def list_sources(
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
    entity: str | None = Query(None, description="Scope to an entity's linked artifacts (e.g. 'engagement')"),
    entity_id: str | None = Query(None, description="The entity id, required when 'entity' is set"),
    include_archived: bool = Query(False, description="Include archived sources (hidden by default)"),
):
    """List sources. With ``entity=engagement&entity_id=``, scopes to that
    engagement's linked sources via entity_artifacts (ratified boundary §4).
    Archived sources are hidden unless ``include_archived=true``."""
    allowed = _engagement_artifact_ids(entity, entity_id, "source")
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"sources": [], "project_id": None}
    db = _open_db_for(project)
    try:
        rows = _list_sources(db, proj_pid, 500 if allowed is not None else limit, include_archived=include_archived)
        if allowed is not None:
            rows = [r for r in rows if r.get("id") in allowed][:limit]
        rows = _attach_related_to(db, rows)
        return {"sources": rows, "project_id": proj_pid}
    finally:
        db.close()


@router.get("/sources/{source_id}/content")
async def get_source_content(
    source_id: str,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Return the content for a source row, or signal that the client should
    fetch the URL directly.

    Response shapes:
      - URL source (http/https) → ``{"source_id": ..., "kind": "url", "url": ...}``
        Client fetches the URL directly (avoids CORS-on-localhost-proxy
        complexity for the simple case).
      - Local file source → ``{"source_id": ..., "kind": "file", "path": ...,
        "content": <text>, "size_bytes": N, "encoding": "utf-8"}``.
      - 404 — source_id not found in ``epistemic_sources`` for the resolved
        project, OR a file source whose path does not exist on disk.
      - 422 — path source resolves outside the project tree (defense in
        depth against ``../`` traversal).

    Closes the extension blocker reported in prop_fzb63fnlx5 + prop_bcsecxo2rr:
    daemon previously served only metadata, so the extension's source viewer
    rendered empty. With this endpoint a viewer can branch on ``kind`` and
    render inline or hand the URL to the browser.
    """
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        raise HTTPException(
            status_code=503,
            detail="Daemon has no active project. Pass ?project_id= or ?path=.",
        )

    db = _open_db_for(project)
    try:
        row = _fetch_source_row(db, proj_pid, source_id)
        if not row:
            raise HTTPException(
                status_code=404,
                detail=f"source_id {source_id!r} not found in project {proj_pid!r}",
            )

        url = row["source_url"] or ""
        if _looks_like_url(url):
            return {
                "source_id": source_id,
                "kind": "url",
                "url": url,
                "title": row["title"],
                "source_type": row["source_type"],
            }

        return _resolve_file_source(
            source_id,
            row,
            project["project_path"],
        )
    finally:
        db.close()


def _fetch_source_row(db, project_id: str, source_id: str) -> dict | None:
    """Read one ``epistemic_sources`` row, scoped to project.

    Resolves EITHER the local PK ``id`` OR the ``cortex_uuid`` alias (Unified
    Source Identity, Option A) so a client that only holds the catalogue uuid
    still reaches the local source. Falls back to id-only on a DB that predates
    the ``cortex_uuid`` column (migration 055) — ``_open_db_for`` is read-only
    and runs no migrations, so an older daemon DB may lack the column.
    """
    import sqlite3

    # Practice-scoped, matching `_list_sources`. The listing reads the whole
    # per-practice DB (project_id drifts over a practice's life), so scoping this
    # lookup to ONE project_id made the two disagree: a drifted source appeared in
    # the pane and then 404'd the moment you opened it — measured 10 of 50 on this
    # practice. The DB path is the practice boundary either way, so widening the
    # lookup exposes nothing the listing didn't already return.
    del project_id  # kept in the signature for call-site clarity; scope is the DB
    cursor = db.conn.cursor()
    try:
        cursor.execute(
            "SELECT id, title, source_url, source_type, description, canonical_path "
            "FROM epistemic_sources WHERE (id = ? OR cortex_uuid = ?) LIMIT 1",
            (source_id, source_id),
        )
    except sqlite3.OperationalError:
        try:  # a database that predates canonical_path (migration 050) but has cortex_uuid
            cursor.execute(
                "SELECT id, title, source_url, source_type, description "
                "FROM epistemic_sources WHERE (id = ? OR cortex_uuid = ?) LIMIT 1",
                (source_id, source_id),
            )
        except sqlite3.OperationalError:
            cursor.execute(
                "SELECT id, title, source_url, source_type, description FROM epistemic_sources WHERE id = ? LIMIT 1",
                (source_id,),
            )
    r = cursor.fetchone()
    if not r:
        return None
    return {
        "id": r[0],
        "title": r[1],
        "source_url": r[2],
        "source_type": r[3],
        "description": r[4],
        "canonical_path": r[5] if len(r) > 5 else None,
    }


def _looks_like_url(value: str) -> bool:
    """Detect URL sources for the kind branch."""
    return value.startswith(("http://", "https://"))


# Conventional locations a source path may resolve against, relative to
# the project root. First match wins. Order matters: explicit sources
# dir first, then docs, then the project root itself for backwards-
# compatible "path was stored relative to the project" rows.
_SOURCE_PATH_PREFIXES = ("", ".empirica/sources", "docs", "docs/sources")

# Cap bytes returned — file sources are read into memory + JSON-encoded
# for the response. 10MB is generous for a viewer endpoint without
# being a DOS vector. Larger files return a truncation marker so the
# viewer can fall back to "open in editor" UX.
_MAX_SOURCE_CONTENT_BYTES = 10 * 1024 * 1024


def _read_source_content(resolved, raw: str) -> tuple[str, str]:
    """Read a resolved source as text, falling back to base64. Returns (content, encoding).

    Extracted so BOTH reads sit at the same level and neither can be guarded while
    its sibling is not — which is what happened on the first attempt: `read_bytes()`
    lived inside the `except UnicodeDecodeError` handler, where an `except OSError`
    on the same try cannot reach it, because an exception raised in an except block
    propagates past its own try.

    Every OSError becomes a 404 rather than an unhandled 500. This route has careful
    404/422 semantics for the cases it anticipated, and a caller cannot tell a crashed
    handler from a broken server.
    """
    import base64

    try:
        return resolved.read_text(encoding="utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass  # binary or unknown encoding — fall through to base64
    except OSError as e:
        raise HTTPException(status_code=404, detail=f"file source {raw!r} could not be read: {e}") from None

    try:
        return base64.b64encode(resolved.read_bytes()).decode("ascii"), "base64"
    except OSError as e:
        raise HTTPException(status_code=404, detail=f"file source {raw!r} could not be read as binary: {e}") from None


def _is_file_quiet(path) -> bool:
    """Path.is_file without the PermissionError it raises up to Python 3.12 (an unreadable folder is not a file here)."""
    try:
        return path.is_file()
    except OSError:
        return False


def _resolve_file_source(
    source_id: str,
    row: dict,
    project_path: str,
) -> dict:
    """Walk the fallback paths for a non-URL source and return content + meta.

    Raises HTTPException(404) when no candidate resolves, and
    HTTPException(422) when a candidate escapes the project tree.
    """
    from pathlib import Path

    from empirica.core.source_view import _local_path

    # The stored path as given, a file:// URL parsed, and the canonical path source-add recorded (pass-2 audit: a source
    # added from a subfolder 404'd here while source-show found it through canonical_path).
    raw = _local_path(row["source_url"] or "")
    root = Path(project_path).resolve()
    canonical = _local_path(row.get("canonical_path") or "")
    if (
        canonical
        and canonical != raw
        and not any(_is_file_quiet((root / pre / raw) if pre else (root / raw)) for pre in _SOURCE_PATH_PREFIXES if raw)
    ):
        raw = canonical
    resolved: Path | None = None
    candidates: list[Path] = []
    for prefix in _SOURCE_PATH_PREFIXES:
        if not raw:
            continue
        candidate = (root / prefix / raw) if prefix else (root / raw)
        candidates.append(candidate)
        try:
            candidate_resolved = candidate.resolve()
        except (OSError, RuntimeError):
            continue
        # Defense in depth — refuse traversal even if the file exists.
        try:
            candidate_resolved.relative_to(root)
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail=(f"source path {raw!r} resolves outside project root {str(root)!r} — refusing to serve"),
            ) from None
        # Guarded like the `.resolve()` above. `is_file()` raises on EACCES up to
        # CPython 3.12 and swallows it from 3.13, so an unreadable directory anywhere
        # in the candidate path turns a clean "not found" into an unhandled 500 on
        # older interpreters and works silently on newer ones.
        try:
            if candidate_resolved.is_file():
                resolved = candidate_resolved
                break
        except OSError:
            continue

    # Also accept an absolute path that lands inside the project tree.
    if resolved is None and raw.startswith("/"):
        try:
            abs_resolved = Path(raw).resolve()
            abs_resolved.relative_to(root)
            if abs_resolved.is_file():
                resolved = abs_resolved
        except (OSError, RuntimeError, ValueError):
            resolved = None

    if resolved is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"file source {raw!r} not found on disk for project "
                f"{str(root)!r}; tried prefixes {_SOURCE_PATH_PREFIXES!r}"
            ),
        )

    # The remaining stat-family calls, guarded for the same reason. Between the
    # `is_file()` above and this line the file can vanish or lose permissions, and an
    # API route with careful 404/422 semantics should not answer that with a 500 —
    # the caller cannot tell a crashed handler from a broken server.
    try:
        size = resolved.stat().st_size
    except OSError as e:
        raise HTTPException(
            status_code=404,
            detail=f"file source {raw!r} became unreadable while being served: {e}",
        ) from None
    if size > _MAX_SOURCE_CONTENT_BYTES:
        return {
            "source_id": source_id,
            "kind": "file",
            "path": str(resolved.relative_to(root)),
            "size_bytes": size,
            "truncated": True,
            "content": None,
            "title": row["title"],
            "source_type": row["source_type"],
            "hint": (f"file exceeds {_MAX_SOURCE_CONTENT_BYTES} byte cap; open it directly in an editor"),
        }

    content, encoding = _read_source_content(resolved, raw)

    return {
        "source_id": source_id,
        "kind": "file",
        "path": str(resolved.relative_to(root)),
        "size_bytes": size,
        "encoding": encoding,
        "content": content,
        "title": row["title"],
        "source_type": row["source_type"],
    }


def _engagement_artifact_ids(entity: str | None, entity_id: str | None, artifact_type: str) -> set[str] | None:
    """Resolve the artifact ids linked to an entity, from workspace.db entity_artifacts.

    Returns:
      - ``None``  → no entity scoping requested; caller keeps project-wide behavior.
      - ``set()`` → scoping requested but the entity has no linked artifacts of this
        type; caller returns honest-empty, NOT the full project set.
      - ``{ids}`` → the allowed artifact ids.

    The ratified CRM/ERM boundary (§4, decision #2) mandates that an engagement's
    goals/sources resolve via ``entity_artifacts(entity_type='engagement')`` — the
    work FOR the contact — NOT the practitioner's own project artifacts. Without
    this scoping the daemon returned every project goal/source for any engagement
    (the Contact-area data leak: an engagement with 0 linked goals showed all 50).

    Only ``engagement`` scoping is defined today; any other entity with an id is a
    no-match (honest-empty), never a silent full-set return. workspace.db being
    absent/unreadable is likewise honest-empty — we never leak the full set.
    """
    if not entity or not entity_id:
        return None
    if entity != "engagement":
        return set()
    try:
        from empirica.data.repositories.workspace_db import WorkspaceDBRepository

        with WorkspaceDBRepository.open() as repo:
            links = repo.get_entity_artifacts_by_entity("engagement", entity_id, limit=500)
        return {ln["artifact_id"] for ln in links if ln.get("artifact_type") == artifact_type and ln.get("artifact_id")}
    except Exception:
        return set()


@router.get("/goals")
async def list_goals(
    status: str = Query("active", pattern="^(active|completed|planned|all)$"),
    limit: int = Query(50, ge=1, le=500),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
    entity: str | None = Query(None, description="Scope to an entity's linked artifacts (e.g. 'engagement')"),
    entity_id: str | None = Query(None, description="The entity id, required when 'entity' is set"),
):
    """List goals. With ``entity=engagement&entity_id=``, scopes to that
    engagement's linked goals via entity_artifacts (ratified boundary §4) instead
    of returning the daemon project's own goals."""
    allowed = _engagement_artifact_ids(entity, entity_id, "goal")
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"goals": [], "project_id": None}
    db = _open_db_for(project)
    try:
        # When entity-scoping, fetch generously then intersect — the engagement's
        # linked goals may sit beyond the first `limit` of the project list.
        rows = _list_goals(db, proj_pid, status, 500 if allowed is not None else limit)
        if allowed is not None:
            rows = [r for r in rows if r.get("id") in allowed][:limit]
        rows = _attach_related_to(db, rows)
        return {"goals": rows, "project_id": proj_pid}
    finally:
        db.close()


# ── Polymorphic ID lookup (shared by T3 single CRUD + T4 graph) ──────


# (artifact_type, table, id_col) — the polymorphic lookup map. Mirrors
# graph_commands._ARTIFACT_TABLES but adds source for completeness.
_TYPE_TABLE_MAP: list[tuple[str, str, str]] = [
    ("finding", "project_findings", "id"),
    ("unknown", "project_unknowns", "id"),
    ("dead_end", "project_dead_ends", "id"),
    ("mistake", "mistakes_made", "id"),
    ("assumption", "assumptions", "id"),
    ("decision", "decisions", "id"),
    ("source", "epistemic_sources", "id"),
    ("goal", "goals", "id"),
]


def _resolve_artifact_by_id(db, artifact_id: str) -> tuple[str, str, str] | None:
    """Polymorphic lookup: find which table contains `artifact_id`.

    Returns (artifact_type, table, id_col) or None if not found in any table.
    """
    cursor = db.conn.cursor()
    for artifact_type, table, id_col in _TYPE_TABLE_MAP:
        try:
            cursor.execute(f"SELECT 1 FROM {table} WHERE {id_col} = ? LIMIT 1", (artifact_id,))
            if cursor.fetchone():
                return (artifact_type, table, id_col)
        except Exception as e:
            logger.debug(f"_resolve_artifact_by_id: lookup on {table} failed: {e}")
    return None


# ── Graph endpoint (T4) — defined BEFORE /artifacts/{id} so FastAPI ──
# ── matches the static "/graph" path before the dynamic capture. ─────


def _walk_graph(  # noqa: C901 — graph walker has multiple branches but reads linearly
    db,
    seed_id: str | None,
    session_id: str | None,
    depth: int,
    max_nodes: int,
    type_filter: set[str] | None,
    project_id_for_seed: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """BFS over artifact_edges (bidirectional). Returns (nodes, edges).

    project_id_for_seed: used only when neither seed_id nor session_id is
    provided — scopes the project-wide seed scan to a specific project
    (passed by the route handler after resolving ?project_id= / ?path=).
    Falls back to cached daemon project for legacy callers.
    """
    cursor = db.conn.cursor()

    seeds: set[str] = set()
    if seed_id:
        seeds.add(seed_id)
    elif session_id:
        for _type, table, id_col in _TYPE_TABLE_MAP:
            try:
                cursor.execute(f"SELECT {id_col} FROM {table} WHERE session_id = ? LIMIT ?", (session_id, max_nodes))
                for row in cursor.fetchall():
                    seeds.add(row[0])
                    if len(seeds) >= max_nodes:
                        break
            except Exception:
                continue
            if len(seeds) >= max_nodes:
                break
    else:
        project_id = project_id_for_seed
        if project_id is None:
            project = get_cached_daemon_project() or {}
            project_id = project.get("project_id")
        if project_id:
            for _type, table, id_col in _TYPE_TABLE_MAP:
                try:
                    # epistemic_sources has no created_timestamp (it is discovered_at): ordering by the missing column raised, the
                    # bare except below swallowed it, and sources were never seeded in the project-wide graph.
                    order_col = "discovered_at" if table == "epistemic_sources" else "created_timestamp"
                    cursor.execute(
                        f"SELECT {id_col} FROM {table} WHERE project_id = ? ORDER BY {order_col} DESC LIMIT ?",
                        (project_id, max_nodes),
                    )
                    for row in cursor.fetchall():
                        seeds.add(row[0])
                        if len(seeds) >= max_nodes:
                            break
                except Exception:
                    continue
                if len(seeds) >= max_nodes:
                    break

    if not seeds:
        return ([], [])

    visited: set[str] = set(seeds)
    edges_collected: set[tuple[str, str, str]] = set()

    # Pre-edges-schema project DBs lack artifact_edges. Skip the walk in
    # that case — visited stays at seeds, edges_collected stays empty,
    # node resolution below still produces {id, type, title} dicts so the
    # response shape matches. Cheaper than wrapping every cursor.execute
    # in try/except inside the walk loop. Same defensive pattern used in
    # _attach_related_to.
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='artifact_edges'")
    edges_table_exists = cursor.fetchone() is not None

    if edges_table_exists:
        frontier = set(seeds)
        for _ in range(depth):
            if not frontier or len(visited) >= max_nodes:
                break
            ph = ",".join("?" * len(frontier))
            cursor.execute(
                f"SELECT from_id, to_id, relation FROM artifact_edges WHERE from_id IN ({ph})",
                list(frontier),
            )
            new_frontier: set[str] = set()
            for from_id, to_id, relation in cursor.fetchall():
                edges_collected.add((from_id, to_id, relation))
                if to_id not in visited and len(visited) < max_nodes:
                    visited.add(to_id)
                    new_frontier.add(to_id)
            cursor.execute(
                f"SELECT from_id, to_id, relation FROM artifact_edges WHERE to_id IN ({ph})",
                list(frontier),
            )
            for from_id, to_id, relation in cursor.fetchall():
                edges_collected.add((from_id, to_id, relation))
                if from_id not in visited and len(visited) < max_nodes:
                    visited.add(from_id)
                    new_frontier.add(from_id)
            frontier = new_frontier

    nodes_out: list[dict] = []
    title_col_for: dict[str, str] = {
        "finding": "finding",
        "unknown": "unknown",
        "dead_end": "approach",
        "mistake": "mistake",
        "assumption": "assumption",
        "decision": "choice",
        "source": "title",
        "goal": "objective",
    }
    for artifact_id in visited:
        for artifact_type, table, id_col in _TYPE_TABLE_MAP:
            if type_filter and artifact_type not in type_filter:
                continue
            try:
                title_col = title_col_for[artifact_type]
                cursor.execute(
                    f"SELECT {title_col} FROM {table} WHERE {id_col} = ? LIMIT 1",
                    (artifact_id,),
                )
                row = cursor.fetchone()
                if row:
                    title = (row[0] or "")[:100] if row[0] else ""
                    nodes_out.append({"id": artifact_id, "type": artifact_type, "title": title})
                    break
            except Exception:
                continue

    node_ids_kept = {n["id"] for n in nodes_out}
    edges_out = [
        {"from": f, "to": t, "relation": r}
        for (f, t, r) in edges_collected
        if f in node_ids_kept and t in node_ids_kept
    ]
    return (nodes_out, edges_out)


# ── Bootstrap aggregator (v0.6 spec) ─────────────────────────────────


@router.get("/bootstrap")
async def get_bootstrap(
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Three-circle artifact graph bootstrap context. Scope: `?project_id=X`,
    `?path=Y`, or daemon's CWD-bound project (default).
    """
    from empirica.core.bootstrap import build_bootstrap_payload

    project = _resolve_project_dict(project_id, path)
    payload = build_bootstrap_payload(
        project_path=project["project_path"],
        project_id=project.get("project_id"),
    )
    return payload


@router.get("/artifacts/graph")
async def get_artifact_graph(
    seed_id: str | None = Query(None),
    session_id: str | None = Query(None),
    depth: int = Query(2, ge=0, le=10),
    types: str | None = Query(None),
    max_nodes: int = Query(500, ge=1, le=2000),
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Connected component as nodes + edges. Scope: `?project_id=X`, `?path=Y`,
    or daemon's CWD-bound project (default).

    seed_id: BFS from one artifact (depth N).
    session_id: graph of artifacts created in that session.
    Neither: project-wide graph (capped at max_nodes, default 500).
    types: comma-separated type filter (finding,decision,...).
    """
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    if not proj_pid:
        return {"nodes": [], "edges": [], "project_id": None}

    type_filter: set[str] | None = None
    if types:
        type_filter = {t.strip() for t in types.split(",") if t.strip()}

    db = _open_db_for(project)
    try:
        nodes, edges = _walk_graph(
            db,
            seed_id,
            session_id,
            depth,
            max_nodes,
            type_filter,
            project_id_for_seed=proj_pid,
        )
        return {"nodes": nodes, "edges": edges, "project_id": proj_pid}
    finally:
        db.close()


# ── Single-artifact CRUD (T3) — registered AFTER /artifacts/graph ────


def _list_one_by_type(db, artifact_type: str, artifact_id: str, project_id: str | None = None) -> dict | None:
    """Return the single-row dict for an artifact, using the per-type list helpers.

    `project_id` should be passed by the route handler (resolved from
    ?project_id= / ?path= / cached project). Falls back to cached daemon
    project for legacy callers.
    """
    if project_id is None:
        project = get_cached_daemon_project() or {}
        project_id = project.get("project_id")
    if not project_id:
        return None
    if artifact_type == "finding":
        rows = _list_findings(db, project_id, limit=1, artifact_id=artifact_id)
    elif artifact_type == "unknown":
        rows = _list_unknowns(db, project_id, "all", limit=1, artifact_id=artifact_id)
    elif artifact_type == "dead_end":
        rows = _list_dead_ends(db, project_id, limit=1, artifact_id=artifact_id)
    elif artifact_type == "mistake":
        rows = _list_mistakes(db, project_id, limit=1, artifact_id=artifact_id)
    elif artifact_type == "assumption":
        rows = _list_assumptions(db, project_id, confidence_min=0.0, limit=1, artifact_id=artifact_id)
    elif artifact_type == "decision":
        rows = _list_decisions(db, project_id, limit=1, artifact_id=artifact_id)
    elif artifact_type == "source":
        rows = _list_sources(db, project_id, limit=1, artifact_id=artifact_id)
    elif artifact_type == "goal":
        rows = _list_goals(db, project_id, "all", limit=1, artifact_id=artifact_id)
    else:
        return None
    return rows[0] if rows else None


@router.get("/artifacts/{artifact_id}")
async def get_artifact(
    artifact_id: str,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Fetch one artifact + all its edges (full neighborhood). Scope:
    `?project_id=X`, `?path=Y`, or daemon's CWD-bound project (default).

    Type is inferred polymorphically by scanning artifact tables.
    Returns 404 if the id doesn't exist in any table.
    """
    project = _resolve_project_dict(project_id, path)
    proj_pid = project.get("project_id")
    db = _open_db_for(project)
    try:
        resolved = _resolve_artifact_by_id(db, artifact_id)
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Artifact {artifact_id} not found")
        artifact_type, _table, _id_col = resolved
        row = _list_one_by_type(db, artifact_type, artifact_id, project_id=proj_pid)
        if not row:
            raise HTTPException(status_code=404, detail=f"Artifact {artifact_id} not in active project")
        rows = _attach_related_to(db, [row])
        return {"artifact": rows[0]}
    finally:
        db.close()


def _exec_lifecycle_update(cursor, artifact_type: str, sql: str, params: tuple, migration: str) -> None:
    """Run a lifecycle UPDATE, degrading honestly on a project DB that predates it.

    The daemon serves MANY projects, registered at different times and therefore at
    different schema vintages — this module's own docstring calls that normal. The
    lifecycle columns arrived in migrations 057/060/061, so a project DB older than
    those has no `is_resolved` / `is_invalidated` column and the UPDATE raises.

    A raw sqlite error would surface as a 500, which reads as "the daemon is
    broken" rather than "this project's DB needs migrating". 422 with the migration
    named is the difference between a bug report and a one-line fix.
    """
    import sqlite3 as _sqlite3

    try:
        cursor.execute(sql, params)
    except _sqlite3.OperationalError as e:
        if "no such column" not in str(e).lower():
            raise
        raise HTTPException(
            status_code=422,
            detail={
                "error": f"this project's database predates the {artifact_type} lifecycle",
                "hint": (
                    f"Missing columns from migration {migration}. Run any `empirica` command "
                    "inside that project once to apply pending migrations, then retry."
                ),
            },
        ) from e


@router.patch("/artifacts/{artifact_id}/resolve")
async def resolve_artifact(
    artifact_id: str,
    body: dict,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Mark an artifact as resolved.

    Per-type semantics (matches `empirica resolve-artifacts` CLI):
    - unknown:    is_resolved = 1, resolved_by, resolved_timestamp
    - assumption: status = 'verified' | 'falsified' (see below), or 'expired' with body status="expired"
    - goal:       is_completed = 1, status = 'completed', completed_timestamp
    - finding:    is_resolved = 1 + optional `resolution_kind` (migration 061)
    - dead_end /
      mistake:    is_invalidated = 1 (migration 060 — INVALIDATION, not resolution:
                  a dead-end is never "done", it is either still-constraining or wrong)

    For decision/source — 422 (genuinely no resolve semantics).

    **Drifted until 2026-07-31.** This endpoint refused findings, dead_ends and
    mistakes with a 422 reading "no resolve semantics" — true when written, and
    false from migration 057 (finding resolution) and 060 (dead_end/mistake
    invalidation) onward. The CLI gained those lifecycles; this parallel
    implementation did not, so daemon and extension seats could not correct the
    three most numerous artifact types at all. Two-sources-of-truth drift, and the
    422 made it look deliberate.

    `verified` also defaulted unconditionally for assumptions — the same
    always-verified defect fixed in the CLI batch path (6bd55ff5f). Absent an
    explicit `verified: false`, an assumption now resolves as **falsified**: a
    resolved-but-unstated assumption is far more often one that did not hold, and
    defaulting to verified manufactures confirmation the caller never claimed.
    """
    # Scope: ?project_id=X / ?path=Y / daemon's bound project — mirroring
    # get_artifact. Until 2026-07-31 this used the single-project `_open_db()`
    # alias, so READS were multi-project and WRITES were not: a practice could
    # read any project's artifact through the daemon and correct only the one the
    # daemon happened to be bound to. Since one daemon serves the whole fleet,
    # that meant every practice except one had NO correction path at all — the
    # correction surface narrower than the read surface, again.
    project = _resolve_project_dict(project_id, path)
    db = _open_db_for(project)
    try:
        resolved = _resolve_artifact_by_id(db, artifact_id)
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Artifact {artifact_id} not found")
        artifact_type, _table, _id_col = resolved
        return _apply_resolution(db, project, artifact_type, artifact_id, body)
    finally:
        db.close()


def _apply_resolution(db, project: dict, artifact_type: str, artifact_id: str, body: dict) -> dict:
    """Resolve ONE artifact of a known type: the sqlite lifecycle update, the goal / Qdrant follow-ups and the git-note stamp.

    The single route and the bulk route both call this, so they cannot drift again: the bulk route answered findings, dead ends and
    mistakes "no resolve semantics" for months after the single route learned them (migrations 057/060/061), and the refusal read as
    deliberate. Raises HTTPException for a caller's mistake (400 bad kind / bad supersession pointer, 422 a type with no resolve
    semantics); the bulk route turns those into a per-item outcome instead of aborting the batch.
    """
    import time

    resolved_by = body.get("resolved_by", "")
    cursor = db.conn.cursor()
    now = time.time()
    _superseded_by = None
    status = None

    if artifact_type == "unknown":
        cursor.execute(
            "UPDATE project_unknowns SET is_resolved = 1, resolved_by = ?, resolved_timestamp = ? WHERE id = ?",
            (resolved_by, now, artifact_id),
        )
    elif artifact_type == "assumption":
        # Borne out and falsified are OPPOSITE events; defaulting to verified
        # manufactures confirmation the caller never claimed.
        status = "verified" if body.get("verified") is True else "falsified"
        if body.get("status") is not None and body.get("status") != "expired":
            # Only expired is read from `status`; anything else would be recorded as falsified (1.16.1 sweep).
            raise HTTPException(status_code=422, detail='status must be "expired"; use verified: true/false otherwise')
        if body.get("status") == "expired":  # nobody checked it before its subject went away (goal 148d3199)
            status = "expired"
        cursor.execute(
            "UPDATE assumptions SET status = ?, resolved_timestamp = ? WHERE id = ?",
            (status, now, artifact_id),
        )
        if cursor.rowcount > 0:  # the note records the outcome too (goal 1e885685)
            from empirica.core.canonical.empirica_git.due_note import restamp_assumption

            restamp_assumption(db.conn, artifact_id)
    elif artifact_type == "goal":
        cursor.execute(
            "UPDATE goals SET is_completed = 1, status = 'completed', completed_timestamp = ? WHERE id = ?",
            (now, artifact_id),
        )
    elif artifact_type == "finding":
        from empirica.data.resolution_kind import (
            UnresolvableFindingRef,
            canonical_finding_id,
            normalize_resolution_kind,
            require_resolution_kind,
        )

        # An unknown kind used to be coerced to NULL and the call answered ok, misclassifying the very thing the field measures.
        try:
            require_resolution_kind(body.get("resolution_kind"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            _superseded_by = canonical_finding_id(cursor.execute, body.get("superseded_by"))
        except UnresolvableFindingRef as exc:
            # The caller's mistake, said as one: a pointer that names no
            # single finding is refused, never stored.
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _exec_lifecycle_update(
            cursor,
            artifact_type,
            "UPDATE project_findings SET is_resolved = 1, resolution = ?, resolved_timestamp = ?, "
            "resolution_kind = ?, superseded_by = ? WHERE id = ?",
            (
                resolved_by or body.get("resolution") or "resolved",
                now,
                normalize_resolution_kind(body.get("resolution_kind")),
                _superseded_by,
                artifact_id,
            ),
            migration="057/061",
        )
    elif artifact_type in ("dead_end", "mistake"):
        # INVALIDATION, not resolution (migration 060). A dead-end is never
        # "done" — it is either still-constraining or wrong.
        table = "project_dead_ends" if artifact_type == "dead_end" else "mistakes_made"
        _exec_lifecycle_update(
            cursor,
            artifact_type,
            f"UPDATE {table} SET is_invalidated = 1, invalidation_reason = ?, invalidated_at = ? WHERE id = ?",
            (resolved_by or body.get("reason") or "invalidated", now, artifact_id),
            migration="060",
        )
    else:
        raise HTTPException(
            status_code=422,
            detail=f"Artifact type '{artifact_type}' has no resolve semantics",
        )

    db.conn.commit()
    if artifact_type == "goal":
        from empirica.core.canonical.empirica_git.goal_note_state import restamp_goal_note

        restamp_goal_note(db.conn, artifact_id, "completed")
    if artifact_type in ("finding", "unknown"):
        # Second layer after the read-time reconcile: stamp the vector point too.
        from empirica.cli.command_handlers.graph_commands import _sync_resolution_to_qdrant
        from empirica.data.resolution_kind import normalize_resolution_kind as _norm_kind

        _sync_resolution_to_qdrant(
            db,
            "project_findings" if artifact_type == "finding" else "project_unknowns",
            artifact_id,
            _norm_kind(body.get("resolution_kind")) if artifact_type == "finding" else None,
            _superseded_by if artifact_type == "finding" else None,
        )
    _stamp_note_after_resolve(project, artifact_type, artifact_id, resolved_by, body, now, _superseded_by)
    out = {"ok": True, "type": artifact_type, "id": artifact_id, "action": "resolved"}
    if status is not None:
        out["status"] = status
    return out


def _stamp_note_after_resolve(
    project: dict, artifact_type: str, artifact_id: str, resolved_by: str, body: dict, now: float, superseded_by
) -> None:
    """Mirror the sqlite change into the artifact's ACTIVE git note, as the CLI paths do. Best-effort and quiet.

    This route updated sqlite and Qdrant only, so a correction made through the daemon or the extension was undone by the next
    from-notes rebuild (notes are the canonical log). The project root is the one the route already resolved; a project that is
    not a git repository, or an artifact with no note, simply has nothing to stamp.
    """
    from empirica.cli.command_handlers.graph_commands import _stamp_invalidation, _stamp_note_resolution
    from empirica.data.resolution_kind import normalize_resolution_kind

    root = project.get("project_path")
    try:
        if artifact_type in ("dead_end", "mistake"):
            _stamp_invalidation(
                artifact_type, artifact_id, resolved_by or body.get("reason") or "invalidated", now, None, root
            )
        elif artifact_type == "finding":
            _stamp_note_resolution(
                "findings",
                artifact_id,
                {
                    "is_resolved": True,
                    "resolution": resolved_by or body.get("resolution") or "resolved",
                    "resolution_kind": normalize_resolution_kind(body.get("resolution_kind")),
                    "resolved_timestamp": now,
                    "superseded_by": superseded_by,
                },
                root,
            )
        elif artifact_type == "unknown":
            _stamp_note_resolution(
                "unknowns", artifact_id, {"resolved": True, "resolved_by": resolved_by, "resolved_timestamp": now}, root
            )
    except Exception as exc:  # a note the stamp could not reach must not turn a correction into an error
        import logging

        logging.getLogger(__name__).warning(
            f"note stamp after REST resolve failed for {artifact_type}/{artifact_id}: {exc}"
        )


# Whitelisted PATCH fields per artifact type. Anything outside this map is
# silently dropped — defensive, prevents accidental schema mutation from the API.
# Sourced from the SHARED map, not redefined here. This whitelist and the CLI's
# `update-artifacts` are two consumers of one contract, and every defect fixed on
# 2026-07-31 came from exactly that shape — two hand-maintained implementations
# drifting, each complete from inside itself. Importing is what stops the fourth.
from empirica.data.artifact_fields import ARTIFACT_UPDATABLE_FIELDS as _PATCH_WHITELIST  # noqa: E402


@router.patch("/artifacts/{artifact_id}")
async def patch_artifact(
    artifact_id: str,
    body: dict,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Partial update on an artifact. Only whitelisted fields per type.

    Scope: `?project_id=X`, `?path=Y`, or the daemon's bound project (default).

    Body shape: {"<field>": <value>, ...}. Unknown fields are silently dropped.
    Returns 200 with {ok, type, id, updated_fields} or 404 / 422 / 503.

    This is the ONLY path that corrects `epistemic_source` on an existing
    artifact — a provenance fix, distinct from `finding-resolve --kind`, which
    addresses a claim's TRUTH or its TYPE and neither of which touches where the
    belief came from. Reported by a peer as missing entirely; it existed but was
    unreachable from their project, which for a shared daemon is the same thing.
    """
    db = _open_db_for(_resolve_project_dict(project_id, path))
    try:
        resolved = _resolve_artifact_by_id(db, artifact_id)
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Artifact {artifact_id} not found")
        artifact_type, table, id_col = resolved

        whitelist = _PATCH_WHITELIST.get(artifact_type, set())
        updates = {k: v for k, v in body.items() if k in whitelist}
        if not updates:
            raise HTTPException(
                status_code=422,
                detail=(f"No whitelisted fields in body. Allowed for {artifact_type}: {sorted(whitelist)}"),
            )
        # The same value checks `update-artifacts` makes: the whitelist says which columns may change, not what is legal in them.
        from empirica.data.artifact_fields import normalized_values, sibling_updates, value_problems

        problems = value_problems(artifact_type, updates)
        if problems:
            raise HTTPException(
                status_code=422,
                detail="Refused, nothing changed: " + "; ".join(f"{field} {why}" for field, why in problems.items()),
            )
        updates = normalized_values(updates)
        updates = {**updates, **sibling_updates(artifact_type, updates, time.time())}

        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [artifact_id]
        cursor = db.conn.cursor()
        cursor.execute(f"UPDATE {table} SET {set_clause} WHERE {id_col} = ?", params)
        db.conn.commit()

        out = {
            "ok": True,
            "type": artifact_type,
            "id": artifact_id,
            "updated_fields": sorted(updates.keys()),
        }
        from empirica.core.canonical.empirica_git.due_note import note_needs_restamp, restamp_note

        if cursor.rowcount > 0:
            from empirica.core.canonical.empirica_git.detail_notes import said_now

            said_now(db.conn, artifact_type, artifact_id, updates)
        if note_needs_restamp(artifact_type, updates) and cursor.rowcount > 0:
            # The note carries the date and the outcome too (1.16, D3c, 25f4ab9a): say whether it was rewritten.
            out["note_updated"] = restamp_note(db.conn, artifact_type, artifact_id)
        return out
    finally:
        db.close()


# ── Batch endpoints (T4) ─────────────────────────────────────────────


@router.post("/artifacts/log")
async def post_artifacts_log(
    body: dict,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Batch log a graph (nodes + edges). Proxies to log_artifacts_graph().

    Body shape matches `empirica log-artifacts` CLI: {nodes: [...], edges: [...]}.
    Scope: `?project_id=X`, `?path=Y`, or daemon's CWD-bound project (default).
    """
    project = _resolve_project_dict(project_id, path)
    if not project:
        raise HTTPException(status_code=503, detail="Daemon not bound to a project")

    from empirica.cli.command_handlers.graph_commands import log_artifacts_graph

    result = log_artifacts_graph(
        body,
        project_id=project.get("project_id"),
        project_path=project.get("project_path"),
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "log failed"))
    return result


@router.post("/artifacts/resolve")
async def post_artifacts_resolve(
    body: dict,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Batch resolve. Body: {ids: [...], resolved_by?: "..."} or {items: [{id, type}, ...]}.

    Scope: `?project_id=X`, `?path=Y`, or the daemon's bound project (default).
    """
    # `ids` still wins when both are sent (as before); `items` carry a per-item `verified` for assumptions.
    ids = body.get("ids")
    items = (
        [{"id": art_id} for art_id in ids]
        if ids
        else [item for item in body.get("items", []) if isinstance(item, dict)]
    )
    if not items:
        raise HTTPException(status_code=422, detail="Body must include 'ids' or 'items'")

    resolved_by = body.get("resolved_by", "")

    project = _resolve_project_dict(project_id, path)
    db = _open_db_for(project)
    try:
        results: list[dict] = []
        for item in items:
            art_id = item.get("id")
            if not art_id:
                results.append({"outcome": "missing_id"})
                continue
            if not isinstance(art_id, str):
                results.append({"id": str(art_id)[:80], "outcome": "failed", "reason": "id must be a string"})
                continue
            artifact_type = "unknown"
            try:
                resolved = _resolve_artifact_by_id(db, art_id)
                if not resolved:
                    results.append({"id": art_id, "outcome": "not_found"})
                    continue
                artifact_type = resolved[0]
                done = _apply_resolution(
                    db, project, artifact_type, art_id, {**item, "resolved_by": item.get("resolved_by", resolved_by)}
                )
            except HTTPException as exc:
                detail = exc.detail
                # Only the string 422 means "this TYPE has no resolve semantics" (decisions, sources). The other 422 is a dict carrying a
                # migration hint for a project DB that predates the lifecycle columns: a failure to act on, not a type to skip.
                if exc.status_code == 422 and isinstance(detail, str) and "no resolve semantics" in detail:
                    results.append(
                        {"id": art_id, "type": artifact_type, "outcome": "skipped", "reason": "no resolve semantics"}
                    )
                else:
                    entry_failed = {"id": art_id, "type": artifact_type, "outcome": "failed"}
                    if isinstance(detail, dict):
                        entry_failed["reason"] = str(detail.get("error") or detail)
                        if detail.get("hint"):
                            entry_failed["hint"] = str(detail["hint"])
                    else:
                        entry_failed["reason"] = str(detail)
                    results.append(entry_failed)
                continue
            except Exception as exc:
                # (earlier items are already committed, so an escape would report nothing about work that was done)
                db.conn.rollback()
                results.append(
                    {"id": art_id, "type": artifact_type, "outcome": "failed", "reason": f"{type(exc).__name__}: {exc}"}
                )
                continue
            entry = {"id": art_id, "type": artifact_type, "outcome": "resolved"}
            if "status" in done:
                entry["status"] = done["status"]
            results.append(entry)
        return {
            "ok": True,
            "resolved": sum(1 for r in results if r["outcome"] == "resolved"),
            "skipped": sum(1 for r in results if r["outcome"] == "skipped"),
            "failed": sum(1 for r in results if r["outcome"] == "failed"),
            "not_found": sum(1 for r in results if r["outcome"] == "not_found"),
            "results": results,
        }
    finally:
        db.close()


@router.post("/artifacts/delete")
async def post_artifacts_delete(
    body: dict,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Batch delete. Body: {ids: [...]} or {items: [{id, type}, ...]}.

    Scope: `?project_id=X`, `?path=Y`, or the daemon's bound project (default).

    Each delete fans out to all three storage layers via _delete_single_artifact, which commits the row before the
    Qdrant point and git note go; an item that fails is reported as ``failed`` and the others stand. A layer that failed
    after its row was deleted is named under the item's ``layer_errors``.
    """
    project = _resolve_project_dict(project_id, path)
    project_id = project.get("project_id")
    project_path = project.get("project_path")

    raw_items = body.get("items")
    if raw_items is None and body.get("ids"):
        raw_items = [{"id": art_id} for art_id in body["ids"]]
    if not raw_items:
        raise HTTPException(status_code=422, detail="Body must include 'ids' or 'items'")

    db = _open_db_for(project)
    try:
        from empirica.cli.command_handlers.graph_commands import _delete_single_artifact

        cursor = db.conn.cursor()
        results: list[dict] = []
        for raw in raw_items:
            art_id = raw.get("id")
            if not art_id:
                results.append({"outcome": "missing_id"})
                continue
            # Polymorphic resolve if type not provided
            if not raw.get("type"):
                resolved = _resolve_artifact_by_id(db, art_id)
                if not resolved:
                    results.append({"id": art_id, "outcome": "not_found"})
                    continue
                raw = {**raw, "type": resolved[0]}
            try:
                result = _delete_single_artifact(
                    cursor,
                    raw,
                    project_id=project_id,
                    dry_run=False,
                    project_path=project_path,
                )
            except Exception as exc:
                # Each item commits its own row, so one that fails is reported here; an escape would answer 500 about
                # a batch whose earlier items are already gone from every layer.
                db.conn.rollback()
                results.append(
                    {
                        "id": art_id,
                        "type": raw.get("type"),
                        "outcome": "failed",
                        "reason": f"{type(exc).__name__}: {exc}",
                    }
                )
                continue
            if result is None:
                results.append({"id": art_id, "outcome": "skipped"})
            elif result.get("error"):
                results.append({"id": art_id, "outcome": "failed", "reason": result["error"]})
            else:
                results.append({**result, "outcome": "deleted"})
        db.conn.commit()
        return {
            "ok": True,
            "deleted": sum(1 for r in results if r.get("outcome") == "deleted"),
            "not_found": sum(1 for r in results if r.get("outcome") == "not_found"),
            "failed": sum(1 for r in results if r.get("outcome") == "failed"),
            "results": results,
        }
    finally:
        db.close()


@router.delete("/artifacts/{artifact_id}")
async def delete_artifact(
    artifact_id: str,
    project_id: str | None = Query(None),
    path: str | None = Query(None),
):
    """Delete an artifact across all three storage layers.

    Scope: `?project_id=X`, `?path=Y`, or the daemon's bound project (default).

    sqlite (row + dangling edges) + Qdrant (vector point) + git notes
    (refs/notes/empirica/{type}/{id}). Closes the documented delete-git-notes
    gap from `empirica delete-artifacts` CLI.
    """
    project = _resolve_project_dict(project_id, path)
    project_id = project.get("project_id")
    project_path = project.get("project_path")

    db = _open_db_for(project)
    try:
        resolved = _resolve_artifact_by_id(db, artifact_id)
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Artifact {artifact_id} not found")
        artifact_type, _table, _id_col = resolved

        # Reuse the existing _delete_single_artifact (now extended with git-notes cleanup).
        from empirica.cli.command_handlers.graph_commands import _delete_single_artifact

        cursor = db.conn.cursor()
        result = _delete_single_artifact(
            cursor,
            {"type": artifact_type, "id": artifact_id},
            project_id=project_id,
            dry_run=False,
            project_path=project_path,
        )
        db.conn.commit()

        if result is None or result.get("error"):
            raise HTTPException(
                status_code=500,
                detail=result.get("error", "delete failed") if result else "delete failed",
            )

        return {
            "ok": True,
            "type": result["type"],
            "id": result["id"],
            "action": result["action"],
            "edges_removed": result.get("edges_removed", 0),
            "git_notes_cleaned": result.get("git_notes_cleaned", False),
            "qdrant": result.get("qdrant", {}),
            **({"layer_errors": result["layer_errors"]} if result.get("layer_errors") else {}),
        }
    finally:
        db.close()
