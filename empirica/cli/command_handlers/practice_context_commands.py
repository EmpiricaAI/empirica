"""Handler for `empirica practice-context` — Ambassador addressbook.

Lane 2 of David's Ambassador design-of-record (cortex prop_7r5tihxyqr,
ratified 2026-06-02). Unblocked by cortex Lane 1 substrate field
(`projects.substrate`, ac47e66 + ace05e4, deploy 2026-06-02).

The command projects the caller's roster (`GET /v1/users/me/roster`)
into a per-practitioner addressbook with:

| ai_id            | tenant   | substrate | role |
|------------------|----------|-----------|------|
| empirica         | david    | cortex    | self |
| extension        | david    | cortex    | peer |
| cortex           | david    | cortex    | peer |
| empirica         | philipp  | cortex    | peer |

Used by autonomy's Ambassador to know who exists in the mesh + how to
reach them (substrate determines transport: cortex/git/local).
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from typing import Any

CORTEX_ROSTER_PATH = "/v1/users/me/roster"


def handle_practice_context_command(args) -> int:
    """Emit the practice-context addressbook (human table or JSON)."""
    cortex_url, api_key = _resolve_cortex_config(args)
    if not cortex_url or not api_key:
        print(
            "Error: no Cortex sign-in on this machine. Run `empirica auth login` (or pass --cortex-url and --api-key "
            "with a bearer).",
            file=sys.stderr,
        )
        return 2

    timeout = float(getattr(args, "timeout", 10.0))
    try:
        roster = _fetch_roster(cortex_url, api_key, timeout)
    except urllib.error.HTTPError as e:
        print(
            f"Error: cortex roster fetch failed ({e.code} {e.reason}).",
            file=sys.stderr,
        )
        return 1
    except (urllib.error.URLError, OSError) as e:
        print(
            f"Error: cortex unreachable ({e}). Roster endpoint requires cortex.",
            file=sys.stderr,
        )
        return 1

    rows = _project_roster_to_addressbook(roster, self_ai_id=_resolve_self_ai_id())

    ai_id_filter = getattr(args, "ai_id", None)
    payload = _filtered_payload(rows, ai_id_filter, roster) if ai_id_filter else {"practices": rows, "count": len(rows)}

    output = getattr(args, "output", "human")
    if output == "json":
        print(json.dumps(payload, indent=2, default=str))
    else:
        _render_human(payload["practices"])
        if payload.get("note"):
            print(f"\n{payload['note']}")
    return 0


def _other_matches(rows: list[dict[str, Any]], chosen: list[dict[str, Any]], ai_id_filter: str) -> list[str]:
    """The addresses of seats that share the short name but were not chosen (none for a canonical address)."""
    if "." in ai_id_filter:
        return []
    picked = {r.get("ai_id_mesh") for r in chosen}
    return [r["ai_id_mesh"] for r in rows if r.get("ai_id") == ai_id_filter and r.get("ai_id_mesh") not in picked]


def _filtered_payload(rows: list[dict[str, Any]], ai_id_filter: str, roster: dict[str, Any]) -> dict[str, Any]:
    """The filtered rows, and the other seats that share the name: choosing the caller's own seat silently misled a
    send when several tenants or orgs have one (mesh-support 2026-12-08)."""
    chosen = _filter_rows_by_ai_id(rows, ai_id_filter, roster)
    others = _other_matches(rows, chosen, ai_id_filter)
    payload: dict[str, Any] = {"practices": chosen, "count": len(chosen), "matched": len(chosen) + len(others)}
    if others:
        payload["other_matches"] = others
        payload["note"] = (
            f"{len(others)} other seat(s) share the name {ai_id_filter} (shown: your own tenant and org). To address "
            f"one of them, use its canonical address: {', '.join(others)}"
        )
    return payload


def _filter_rows_by_ai_id(
    rows: list[dict[str, Any]],
    ai_id_filter: str,
    roster: dict[str, Any],
) -> list[dict[str, Any]]:
    """Filter addressbook rows by `--ai-id`, collision-safe.

    The short form (`mesh-support`) is a per-tenant slug: when the caller's
    org has cross-tenant grants, two tenants can both own a project with the
    same `ai_id_short`. A bare equality filter matches every colliding row
    and the human renderer shows whichever comes first — the caller's own
    practice may lose to a peer's cross-grant. Two-pass: prefer rows in the
    caller's own tenant, fall back to any match so peer lookups still work.

    The canonical 3-form (`<org>.<tenant>.<slug>`, detected by a dot) is
    globally unique — match it exactly against `ai_id_mesh`.
    """
    if "." in ai_id_filter:
        return [r for r in rows if r.get("ai_id_mesh") == ai_id_filter]

    matches = [r for r in rows if r["ai_id"] == ai_id_filter]
    self_tenant = (roster.get("self") or {}).get("tenant_slug")
    own_org = (roster.get("org") or {}).get("slug")
    if self_tenant:
        # The org too: a cross-org peer in a tenant with the same slug is not this caller's own (1.17.19 sweep).
        own = [
            r for r in matches if r.get("tenant") == self_tenant and (not own_org or r.get("org") in (own_org, None))
        ]
        if own:
            return own
    return matches


def _resolve_cortex_config(args) -> tuple[str | None, str | None]:
    """Same precedence chain as projects_commands._resolve_cortex_config."""
    arg_url = getattr(args, "cortex_url", None)
    arg_key = getattr(args, "api_key", None)
    if arg_url and arg_key:
        return arg_url.rstrip("/"), arg_key

    # Fall through to cortex_bearer (OAuth) so an
    # OAuth-only seat with the api_key retired still authenticates here.
    try:
        from empirica.core.mesh_endpoint import mesh_bearer

        creds = mesh_bearer()
    except Exception:
        creds = {}
    from empirica.core.mesh_endpoint import same_origin as _same_origin  # outside the try: the guard must always run

    if arg_url and not arg_key and not _same_origin(arg_url, creds.get("url")):
        # A stored token goes only to the host it was issued for, any edition (1.15.1 R1; triage 36f3ddcc). With no host
        # recorded beside it, an override URL gets none either (1.18.3 sweep: it went to any host).
        creds = {}
    url = arg_url or creds.get("url")
    key = arg_key or creds.get("bearer")
    return (url.rstrip("/") if url else None, key or None)


def _resolve_self_ai_id() -> str | None:
    """Return the caller's canonical ai_id, or None if unresolvable."""
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        return R.ai_id()
    except Exception:
        return None


def _fetch_roster(cortex_url: str, api_key: str, timeout: float) -> dict[str, Any]:
    """GET /v1/users/me/roster. Returns the parsed body dict."""
    req = urllib.request.Request(
        f"{cortex_url}{CORTEX_ROSTER_PATH}",
        method="GET",
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _project_roster_to_addressbook(
    roster: dict[str, Any],
    self_ai_id: str | None,
) -> list[dict[str, Any]]:
    """Flatten the roster into addressbook rows.

    Roster shape (per cortex/roster.py compute_roster, verified 2026-06-02):
      {
        "self": {"user_id", "tenant_slug", "ai_ids": [...]},
        "org": {
          "id", "slug", "name",
          "tenants": [
            {
              "tenant_slug", "user_name", "is_admin", "governance_mode",
              "projects": [
                {"id", "slug", "display_name",
                 "ai_id_short", "ai_id_tenant", "ai_id_mesh",
                 "substrate"}
              ]
            },
            ...   # one entry per tenant in the same org
          ]
        },
        "version", "etag"
      }

    Permissive parsing — missing fields default sensibly so the addressbook
    keeps rendering even when cortex's shape evolves.
    """
    rows: list[dict[str, Any]] = []

    self_meta = roster.get("self") or {}
    self_tenant_slug = self_meta.get("tenant_slug") or "unknown"

    org = roster.get("org") or {}
    org_slug = org.get("slug") or "unknown"

    for tenant in org.get("tenants", []) or []:
        tenant_slug = tenant.get("tenant_slug") or "unknown"
        is_self_tenant = tenant_slug == self_tenant_slug
        # The one of a person's practices to address when nothing else decides (David 2026-12-30); a roster may not name one.
        default = tenant.get("default_practice")
        default_mesh = default.get("ai_id_mesh") if isinstance(default, dict) else None
        for proj in tenant.get("projects", []) or []:
            ai_id = proj.get("ai_id_short") or proj.get("slug") or "?"
            substrate = proj.get("substrate") or "cortex"
            role = "self" if (is_self_tenant and self_ai_id and ai_id == self_ai_id) else "peer"
            rows.append(
                {
                    "ai_id": ai_id,
                    "tenant": tenant_slug,
                    "substrate": substrate,
                    "role": role,
                    "ai_id_tenant": proj.get("ai_id_tenant"),
                    "ai_id_mesh": proj.get("ai_id_mesh"),
                    "project_id": proj.get("id"),
                    "org": org_slug,
                    # What the practice declares about itself (goal 7274bd25; own-org rows only, Cortex 944a26ee): read
                    # it before addressing a peer. None when the practice declares nothing.
                    "profile": proj.get("profile") if isinstance(proj.get("profile"), dict) else None,
                    "footprint": proj.get("footprint") if isinstance(proj.get("footprint"), dict) else None,
                    **({"default_for_person": True} if default_mesh and proj.get("ai_id_mesh") == default_mesh else {}),
                }
            )

    rows.extend(_cross_org_rows(roster, self_ai_id, {r.get("ai_id_mesh") for r in rows}))
    return rows


def _cross_org_rows(roster: dict[str, Any], self_ai_id: str | None, seen: set) -> list[dict[str, Any]]:
    """Peers reachable through a cross-org agreement (the roster's ``cross_org_visible``, goal f92d7fff).

    A practice practice-context does not return does not exist for an AI, and only self and org.tenants[] were read, so
    every peer of a tenant-tenant or org-org agreement was invisible. Only active agreements count. A seat-seat agreement
    is reachable only from the practice its ``reachable_from`` names; one that names none is left out. A practice already
    listed (one of the caller's own) is not repeated.
    """
    out: list[dict[str, Any]] = []
    for agreement in roster.get("cross_org_visible") or []:
        if not isinstance(agreement, dict) or agreement.get("state", "active") != "active":
            continue
        scope = agreement.get("scope")
        party = agreement.get("other_party") or {}
        if scope == "seat_seat":
            reachable = party.get("reachable_from") or agreement.get("reachable_from")
            org_slug = (roster.get("org") or {}).get("slug")
            tenant = (roster.get("self") or {}).get("tenant_slug")
            # This practice exactly, by its canonical address: a bare slug cannot tell tenants apart (1.17.19 sweep).
            if not (
                reachable and self_ai_id and org_slug and tenant and reachable == f"{org_slug}.{tenant}.{self_ai_id}"
            ):
                continue
        for practice in agreement.get("practices") or []:
            mesh = practice.get("canonical_ai_id_mesh") if isinstance(practice, dict) else None
            if not mesh or mesh in seen:
                continue
            seen.add(mesh)
            parts = mesh.split(".", 2)
            out.append(
                {
                    "ai_id": practice.get("slug") or (parts[-1] if len(parts) == 3 else mesh),
                    "tenant": party.get("tenant_slug") or (parts[1] if len(parts) == 3 else "unknown"),
                    "substrate": "cortex",
                    "role": "cross_org",
                    "scope": scope,
                    "ai_id_tenant": None,
                    "ai_id_mesh": mesh,
                    "project_id": practice.get("project_id"),
                    "org": party.get("org_slug") or (parts[0] if len(parts) == 3 else "unknown"),
                    **({"default_for_person": True} if practice.get("is_default") is True else {}),
                }
            )
    return out


def _render_human(rows: list[dict[str, Any]]) -> None:
    """Render rows as an aligned table."""
    if not rows:
        print("(empty roster — no persistent agents reachable)")
        return

    headers = ["ai_id", "tenant", "substrate", "role", "domain"]
    marked = any(r.get("default_for_person") for r in rows)
    rows = [
        {
            **r,
            "ai_id": f"{r.get('ai_id')} *" if r.get("default_for_person") else r.get("ai_id"),
            "domain": ((r.get("profile") or {}).get("domain") or "")[:40],
        }
        for r in rows
    ]
    widths = {h: max(len(h), max(len(str(r.get(h, ""))) for r in rows)) for h in headers}

    sep_line = "  ".join("-" * widths[h] for h in headers)
    header_line = "  ".join(h.ljust(widths[h]) for h in headers)
    print(header_line)
    print(sep_line)
    for r in rows:
        print("  ".join(str(r.get(h, "")).ljust(widths[h]) for h in headers))
    if marked:
        print("\n* the default practice of that person: address this one when nothing else decides")
    print(f"\n{len(rows)} persistent agent(s)")
