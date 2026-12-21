"""Switch MCP connectors from a stored `Authorization` bearer to `headersHelper`.

A connector in `~/.claude.json` that stores `headers.Authorization` holds a credential that a key
rotation signs out (2026-09-29). `headersHelper: "empirica auth token --headers"` presents the seat's
own OAuth token, fresh, on every connection, so nothing is stored. Tested against cortex and
crm.getempirica.com (headless scratch connector: connected with the real token, failed with an invalid
one).

Rules this module enforces, each because the alternative is a way to hurt a seat or leak the token:

- **Plan first.** ``plan_switches`` is pure and changes nothing; the caller shows it and applies only on
  an explicit request.
- **Never present the seat's token to a host that is not ours.** Switching a connector makes the OAuth
  token travel to that connector's URL. Only the seat's own cortex host and ``*.getempirica.com``
  qualify; any other host is left exactly as it is.
- **Never switch a seat that cannot authenticate.** With no valid OAuth token now, nothing is switched.
- **Only what was named.** Applying needs explicit names; no connector is switched because it merely
  looks switchable.
- **No value is ever read into a plan or a report.** Names, scopes and hosts only.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

HELPER_COMMAND = "empirica auth token --headers"
OUR_DOMAIN = "getempirica.com"
_ORG_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")  # it goes into a shell command: a plain id only


def helper_command(org: str | None = None) -> str:
    """The helper a connector runs. With several teams on the machine it names the team, so the connector does not sign as
    whichever team is the default (the ambient-principal pattern, 29f5c58f3; goal b77f010f)."""
    if org is None:
        return HELPER_COMMAND
    if not _ORG_ID.match(org):
        raise ValueError(f"not a plain team id: {org!r}")
    return f"{HELPER_COMMAND} --org {org}"


def _host(url: object) -> str:
    try:
        return (urlparse(str(url)).hostname or "").lower()
    except ValueError:
        return ""


def _scheme(url: object) -> str:
    try:
        return urlparse(str(url)).scheme.lower()
    except ValueError:
        return ""


def host_is_ours(url: object, cortex_url: str | None = None) -> bool:
    """Is ``url`` an https URL served by the seat's cortex or by a ``*.getempirica.com`` host?

    https only: switching presents the OAuth token to that URL, and over ``http://`` it would travel in
    the clear.
    """
    if _scheme(url) != "https":
        return False
    host = _host(url)
    if not host:
        return False
    if host == OUR_DOMAIN or host.endswith("." + OUR_DOMAIN):
        return True
    return bool(cortex_url) and host == _host(cortex_url)


#: An Authorization value that is ONLY an environment reference (`${VAR}`, optionally after `Bearer `).
#: Not "contains `${`": `Bearer abc${X}` and `${X:-literal-default}` still store a secret in the file.
_ENV_ONLY = re.compile(r"(?i)(?:bearer\s+)?\$\{[A-Za-z_][A-Za-z0-9_]*\}")


def has_static_authorization(cfg: object) -> bool:
    """Does this connector store a literal ``Authorization`` header value?

    The one definition, shared by the switcher and `empirica doctor`; they were two hand-kept copies.
    """
    if not isinstance(cfg, dict) or not isinstance(cfg.get("headers"), dict):
        return False
    return any(
        str(k).strip().lower() == "authorization"
        and isinstance(v, str)
        and v.strip()
        and not _ENV_ONLY.fullmatch(v.strip())
        for k, v in cfg["headers"].items()
    )


def plan_switches(
    config: dict,
    names: list[str],
    token_valid: bool,
    cortex_url: str | None = None,
    org: str | None = None,
    several_teams: bool = False,
) -> list[dict[str, Any]]:
    """One row per user-scope connector that stores a static Authorization header.

    Each row: ``name``, ``host``, ``action`` (``switch`` or ``leave``) and, for a leave, ``why``.
    A connector is switched only when it was named, the host is ours and the seat has a valid OAuth
    token now; every other candidate is listed and left alone.
    """
    servers = config.get("mcpServers") if isinstance(config.get("mcpServers"), dict) else {}
    rows: list[dict[str, Any]] = []
    for name, cfg in servers.items():
        bare_helper = isinstance(cfg, dict) and cfg.get("headersHelper") == HELPER_COMMAND
        if bare_helper and several_teams:
            # Already on the helper, but without --org: on this machine it signs as the default team.
            row = {"name": name, "host": _host(cfg.get("url")) or None}
            if name in names and org and token_valid:
                row.update(action="switch", why=None)
            elif name in names and org:
                # 1.20.0 sweep: re-scoping skipped the token check, so a mistyped --org rewrote the connector to a team
                # this machine holds no sign-in for, and the helper then refused to serve it
                row.update(action="leave", why=f"this machine has no valid sign-in for team {org}; sign in to it first")
            else:
                row.update(
                    action="leave",
                    why="uses the helper without --org, so it signs as this machine's default team; name it with --org "
                    "<team> to re-scope it",
                )
            rows.append(row)
            continue
        if not has_static_authorization(cfg):
            continue
        host = _host(cfg.get("url"))
        row: dict[str, Any] = {"name": name, "host": host or None}
        if not host_is_ours(cfg.get("url"), cortex_url):
            row.update(
                action="leave",
                why="not an https URL on a host that is ours; the seat's token is never presented elsewhere",
            )
        elif cfg.get("headersHelper"):
            row.update(
                action="leave",
                why="already has its own headersHelper, which is not overwritten; the stored header is yours to remove",
            )
        elif not token_valid:
            row.update(action="leave", why="no valid OAuth token on this seat (run `empirica auth login`)")
        elif name not in names:
            row.update(action="leave", why="not named; pass --name to switch it")
        elif several_teams and not org:
            row.update(
                action="leave",
                why="this machine holds several teams; pass --org <team> so the connector signs as that team",
            )
        else:
            row.update(action="switch", why=None)
        rows.append(row)
    return rows


def apply_switches(config: dict, rows: list[dict[str, Any]], org: str | None = None) -> int:
    """Rewrite ``config`` in place for every ``switch`` row; return how many connectors changed.

    The Authorization header is removed (other headers stay) and ``headersHelper`` is set. A connector
    that already has a ``headersHelper`` of its own is not overwritten.
    """
    helper = helper_command(org)  # validates the team id before anything is written
    changed = 0
    servers = config.get("mcpServers", {})
    for row in rows:
        if row.get("action") != "switch":
            continue
        cfg = servers.get(row["name"])
        if not isinstance(cfg, dict):
            continue
        if cfg.get("headersHelper") and cfg["headersHelper"] != HELPER_COMMAND:
            continue  # a helper of the connector's own is never overwritten; only our bare one is re-scoped
        if isinstance(cfg.get("headers"), dict):
            headers = {k: v for k, v in cfg["headers"].items() if str(k).lower() != "authorization"}
            if headers:
                cfg["headers"] = headers
            else:
                del cfg["headers"]
        cfg["headersHelper"] = helper
        changed += 1
    return changed
