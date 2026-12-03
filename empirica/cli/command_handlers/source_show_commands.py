"""``empirica source-show --id <id>``: send one source or artifact to the person's phone (goal 30306836, David 2026-12-03).

Cortex's ``POST /v1/show`` resolves the ref as the caller, within the caller's practices, and sends one notification on the
person's own phone topic (the decision-card topic); its link opens a read-only view of that one item for 24 h. The link is
never returned here: it travels only in the notification.

Core resolves the id first, in this practice's store: a source by its id or its ``cortex_uuid`` (Cortex knows it by that),
else an artifact. A local item never reached Cortex, so it is not sent; how a local item is shown on request is still
being designed with David (an opt-in per request, possibly without Cortex).
"""

from __future__ import annotations

import json
from typing import Any

ARTIFACT_TABLES = (
    "project_findings",
    "project_unknowns",
    "project_dead_ends",
    "mistakes_made",
    "assumptions",
    "decisions",
    "goals",
)


def _open_db():
    from empirica.data.session_database import SessionDatabase

    return SessionDatabase()


def _cortex(args) -> tuple[str | None, str | None]:
    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    return _resolve_cortex_config(args)


def _post_json(url: str, bearer: str, payload: dict, timeout: float = 30.0) -> tuple[int, dict]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            return e.code, {"error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return 0, {"error": f"{type(e).__name__}: {e}"}


def _one(conn, sql: str, ref: str) -> tuple | None:
    """The single row whose id is ``ref`` or starts with it (8 characters at least); None when none or several match."""
    try:
        rows = conn.execute(sql + " = ?", (ref,)).fetchall()
        if not rows and len(ref) >= 8:
            prefix = ref.replace("%", "").replace("_", "")  # ids are hex and dashes: a wildcard is never part of one
            rows = conn.execute(sql + " LIKE ?", (prefix + "%",)).fetchall()
    except Exception:
        return None
    return rows[0] if len(rows) == 1 else None


def resolve(conn, ref: str) -> dict | None:
    """{kind, ref, visibility, id} for an id held here: a source (by id, then cortex_uuid), else an artifact."""
    row = _one(conn, "SELECT id, visibility, cortex_uuid FROM epistemic_sources WHERE id", ref) or _one(
        conn, "SELECT id, visibility, cortex_uuid FROM epistemic_sources WHERE cortex_uuid", ref
    )
    if row:
        return {"kind": "source", "id": row[0], "ref": row[2] or row[0], "visibility": row[1] or "local"}
    for table in ARTIFACT_TABLES:
        row = _one(conn, f"SELECT id, visibility FROM {table} WHERE id", ref)
        if row:
            return {"kind": "artifact", "id": row[0], "ref": row[0], "visibility": row[1] or "local"}
    return None


def _when(value) -> str:
    """Cortex returns the expiry as epoch seconds; say it as a local time."""
    from datetime import datetime

    try:
        return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return str(value)


def handle_source_show_command(args) -> int:
    output = getattr(args, "output", "human")

    def done(payload: dict[str, Any], human: str) -> int:
        print(json.dumps(payload) if output == "json" else human)
        return 0 if payload.get("ok") else 1

    ref = (getattr(args, "id", None) or "").strip()
    db = _open_db()
    try:
        item = resolve(db.conn, ref) if ref else None
    finally:
        db.close()
    if item is None:
        return done(
            {"ok": False, "error": f"{ref or 'no id'}: not in this practice (or the prefix matches several)"},
            f"❌ {ref or 'no id'}: not in this practice (or the prefix matches several)",
        )
    if item["visibility"] == "local":
        hint = (
            "local items stay on this machine and Cortex does not hold them; showing a local item on request is "
            "being designed (goal 30306836). To send it now, share it first: update-artifacts with visibility shared."
        )
        return done({"ok": False, "error": "local", "kind": item["kind"], "id": item["id"], "hint": hint}, f"❌ {hint}")
    cortex_url, bearer = _cortex(args)
    if not (cortex_url and bearer):
        hint = "Cortex is not configured here: run `empirica auth login`"
        return done({"ok": False, "error": "no_cortex", "hint": hint}, f"❌ {hint}")
    payload: dict[str, Any] = {"kind": item["kind"], "ref": item["ref"]}
    if getattr(args, "practice", None):
        payload["practice"] = args.practice
    status, body = _post_json(f"{cortex_url.rstrip('/')}/v1/show", bearer, payload)
    if status == 200 and body.get("ok"):
        result = {"ok": True, **{k: body.get(k) for k in ("kind", "ref", "practice", "sent", "link_expires_at")}}
        return done(
            result,
            f"📱 sent to your phone: {item['kind']} {item['id'][:8]} (link valid until {_when(body.get('link_expires_at'))})",
        )
    error = body.get("error") or f"HTTP {status}"
    return done({"ok": False, "error": error, "status": status}, f"❌ {error}")
