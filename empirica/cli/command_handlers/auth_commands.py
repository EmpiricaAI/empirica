"""`empirica auth` — OAuth for the proprietary Cortex service (login/status/logout).

Cortex (getempirica.com) is Empirica's PROPRIETARY serving layer — not part of
this open-source core. Connecting to it requires a Cortex account; these verbs
authenticate that account via OAuth. Empirica core runs fully without Cortex
(single-AI measurement); Cortex is what lights up the mesh.

The path that makes api_key retirement structurally possible on a CLI box:
the CLI holds its own DCR client and refreshes its own tokens. The api_key
is never touched here — retirement is a separate per-seat act gated on the
per-surface survival matrix (lesson
destructive-ops-need-per-surface-survival-signoff).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _loader():
    from empirica.config.credentials_loader import get_credentials_loader

    return get_credentials_loader()


def _remote_reason() -> str | None:
    """Why this terminal's browser is elsewhere, or None: an SSH session, or Linux with no display. Inside tmux the pane
    may predate the ssh attach, so tmux's own session environment (refreshed on each attach) is asked too (2c4f4f97)."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return "SSH session"
    if os.environ.get("TMUX"):
        try:
            out = subprocess.run(
                ["tmux", "show-environment", "SSH_CONNECTION"], capture_output=True, text=True, timeout=2, check=False
            ).stdout.strip()
            if out.startswith("SSH_CONNECTION="):
                return "SSH session"
        except (OSError, subprocess.SubprocessError):
            pass  # no tmux answer: the display check below decides
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return "no display"
    return None


def _print_seat(seat: dict) -> None:
    """One line on the signed seat proof (3796fe5f): verified, or why not."""
    if seat.get("verified"):
        print(f"   seat: verified with Empirica's key ({seat.get('kid')})")
    elif seat:
        print(f"   seat: unverified: {seat.get('reason')}")


def _print_ntfy(ntfy: dict) -> None:
    """One line on the listeners' ntfy credentials (mesh-support prop_ajiz272z): written, kept, or why not."""
    if ntfy.get("written"):
        print(f"   ntfy: credentials written for the listeners ({ntfy.get('url')})")
    elif ntfy.get("reason"):
        print(f"   ntfy: {ntfy['reason']}")


def _choose_remote(args) -> bool:
    """--remote, or chosen by itself over SSH unless --local says otherwise, saying so on stderr."""
    if getattr(args, "remote", False):
        return True
    reason = None if getattr(args, "local", False) else _remote_reason()
    if reason is None:
        return False
    # Over SSH a localhost callback cannot be reached by the browser on the other machine (mesh-support prop_wrg7as6d)
    print(
        f"{reason}: sign in with a link you open on any device, then paste the code back here"
        " (--local to use this machine's browser)",
        file=sys.stderr,
    )
    return True


def _print_listeners(listeners: dict) -> None:
    if listeners.get("restarted"):
        print(f"   listeners restarted to pick up the sign-in: {', '.join(listeners['restarted'])}")
    elif listeners.get("note"):
        print(f"   note: {listeners['note']}")


def handle_auth_login_command(args) -> int:
    from empirica.core.auth import login

    output = getattr(args, "output", "human")
    timeout_s = float(getattr(args, "timeout", None) or 300)
    remote = _choose_remote(args)
    try:
        result = login(
            timeout_s=timeout_s,
            url=getattr(args, "url", None),
            invite=getattr(args, "invite", None),
            org=getattr(args, "org", None),
            remote=remote,
        )
    except Exception as e:
        if output == "json":
            print(json.dumps({"ok": False, "error": str(e)}))
        else:
            print(f"❌ auth login failed: {e}")
        return 1

    # A URL that came from --url or the hosted default is saved, so the listener and every later command find it.
    if result.get("url_source") in ("flag", "default") and result.get("cortex_url"):
        try:
            from empirica.config.credentials_loader import get_credentials_loader

            saved_to = get_credentials_loader().save_cortex_config(url=result["cortex_url"])
            result["cortex_url_saved"] = True
            result["cortex_url_saved_to"] = str(saved_to)
        except Exception as e:  # the sign-in stands; say the URL was not kept
            result["cortex_url_saved"] = f"not saved: {type(e).__name__}: {e}"

    # Rung 4 inline: the credential is proven by a real authenticated call
    # from this seat, not by the token existing.
    identity: dict = {}
    verify = _verify_token(identity, org_id=result.get("org_id"))  # the set just stored, which may not be the default
    result["verified_against_api"] = verify
    try:  # running listeners re-read their credentials and topic (prop_z2qcr27 #1)
        from empirica.core.loop_scheduler.persistent_listener import restart_after_signin

        result["listeners"] = restart_after_signin()
    except Exception as e:
        result["listeners"] = {"restarted": [], "note": f"not restarted: {type(e).__name__}"}
    if identity.get("org_id"):
        result["org"] = {"org_id": identity["org_id"], "org_name": identity.get("org_name")}
    if output == "json":
        print(json.dumps(result))
    else:
        exp = result.get("expires_at")
        exp_s = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp)) if exp else "unknown"
        print(
            f"✅ logged in to {result.get('cortex_url')} (client {result['client_id'][:12]}…, token valid until {exp_s})"
        )
        if result.get("note"):
            print(f"   note: {result['note']}")
        _print_seat(result.get("seat") or {})
        _print_ntfy(result.get("ntfy") or {})
        _print_listeners(result.get("listeners") or {})
        if result.get("cortex_url_saved") is True:
            hosted = " (the hosted Cortex; pass --url for another)" if result.get("url_source") == "default" else ""
            print(
                f"   Cortex URL set to {result.get('cortex_url')}{hosted}, saved to {result.get('cortex_url_saved_to')}"
            )
        if isinstance(result.get("cortex_url_saved"), str):
            print(f"⚠️  Cortex URL {result['cortex_url_saved']}: set cortex.url in ~/.empirica/credentials.yaml")
        if not result.get("has_refresh_token"):
            print("⚠️  no refresh_token issued — token dies at expiry; run `empirica auth login` again then")
        if verify is True:
            print("✅ verified: authenticated call succeeded with the new token")
            org = result.get("org")
            if org:
                name = f"{org['org_name']} ({org['org_id']})" if org.get("org_name") else org["org_id"]
                print(f"   {'joined by invite' if result.get('invite') else 'signed in to'}: org {name}")
        elif verify is False:
            print("❌ token stored but an authenticated call FAILED — run `empirica auth login` again")
    return 0


def _verify_token(identity: dict | None = None, org_id: str | None = None) -> bool | None:
    """One real /v1/users/me call with the OAuth token ONLY (no api_key
    fallback) — 'stored' is not 'works'. None when the check itself errors.
    ``identity``, when given, receives the response (org_id, org_name, ...)."""
    import urllib.error
    import urllib.request

    try:
        loader = _loader()
        url = (loader.get_cortex_config().get("url") or "").rstrip("/")
        # no refresh: token was just minted
        token = loader.cortex_access_token(org_id=org_id) if org_id else loader.cortex_access_token()
        if not url or not token:
            return None
        req = urllib.request.Request(f"{url}/v1/users/me", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            ok = 200 <= resp.status < 300
            if ok and identity is not None:
                try:
                    body = json.loads(resp.read() or b"{}")
                    identity.update(body if isinstance(body, dict) else {})
                except ValueError:
                    pass  # verified; the org is just not reported
            return ok
    except urllib.error.HTTPError:
        return False
    except Exception:
        return None


def handle_auth_status_command(args) -> int:
    output = getattr(args, "output", "human")
    loader = _loader()
    cfg = loader.get_cortex_config()
    oauth = loader.get_cortex_oauth()
    now = time.time()
    expires_at = oauth.get("expires_at")
    credential_lifecycle = "absent"
    if oauth.get("access_token"):
        try:
            credential_lifecycle = "valid" if expires_at and float(expires_at) > now else "expired"
        except (TypeError, ValueError):
            credential_lifecycle = "unknown-expiry"
    status: dict[str, Any] = {
        "url": cfg.get("url"),
        "api_key_present": bool(cfg.get("api_key")),
        "oauth_token": credential_lifecycle,
        "expires_at": expires_at,
        "has_refresh_token": bool(oauth.get("refresh_token")),
        "client_id": (oauth.get("client_id") or "")[:12] or None,
        # The sentence that matters for retirement planning:
        "retirement_ready": credential_lifecycle == "valid" and bool(oauth.get("refresh_token")),
        # Every team signed in on this machine; the fields above describe the default (goal da0396f8).
        "orgs": [
            {
                "org_id": block.get("org_id") or slot,
                "org_name": block.get("org_name"),
                "default": slot is None,
                "oauth_token": _lifecycle(block, now),
                "expires_at": block.get("expires_at"),
                "refresh_owner": block.get("refresh_owner") or "cli",
            }
            for slot, block in loader.cortex_oauth_sets()
        ],
    }
    if getattr(args, "org_profile", False):
        # The one network read here, and only on request: the org profile Cortex serves in /v1/users/me (2ebe1f39e),
        # context for the onboarding interview (goal 11761d34). Core reads it and never writes it.
        me: dict[str, Any] = {}
        read = _verify_token(identity=me)
        status["org_profile"] = me.get("org_profile") if read else None
        if not read:
            status["org_profile_note"] = "not read: no valid Cortex sign-in, or Cortex did not answer"
    if output == "json":
        print(json.dumps(status))
    else:
        if "org_profile" in status:
            profile = status["org_profile"]
            shown = profile.get("profile", profile) if isinstance(profile, dict) else profile  # any shape Cortex serves
            print(
                f"org profile:       {json.dumps(shown) if shown else status.get('org_profile_note') or '(none declared)'}"
            )
        print(f"cortex url:        {status['url'] or '(none)'}")
        print(f"oauth token:       {credential_lifecycle}")
        print(f"refresh token:     {'held (CLI is sole refresher)' if status['has_refresh_token'] else 'none'}")
        print(f"client:            {status['client_id'] or '(not registered)'}")
        if len(status["orgs"]) > 1 or any(o["org_id"] for o in status["orgs"]):
            print("teams:")
            for o in status["orgs"]:
                name = (
                    f"{o['org_name']} ({o['org_id']})" if o.get("org_name") else (o["org_id"] or "(org not recorded)")
                )
                print(f"  {'*' if o['default'] else ' '} {name}: {o['oauth_token']}")
    return 0


def _lifecycle(block: dict, now: float) -> str:
    if not block.get("access_token"):
        return "absent"
    try:
        return "valid" if block.get("expires_at") and float(block["expires_at"]) > now else "expired"
    except (TypeError, ValueError):
        return "unknown-expiry"


def handle_auth_logout_command(args) -> int:
    """Revoke the refresh token at cortex, then drop the oauth block (and a leftover api_key, retired in goal 739e47b2).
    After logout this seat has no Cortex credential until the next `empirica auth login`."""
    output = getattr(args, "output", "human")
    loader = _loader()
    org = getattr(args, "org", None)
    oauth = _block_for(loader, org)
    if not oauth:
        # A leftover api_key is dropped even with no sign-in (retired, goal 739e47b2; third 1.17.19 pass).
        cleared = None if org else _drop_leftover_api_key(loader)
        note = f"no sign-in present{f' for org {org}' if org else ''}" + (
            "; removed a leftover api_key" if cleared else ""
        )
        if output == "json":
            print(json.dumps({"ok": True, "note": note}))
        else:
            print(f"nothing to log out — {note}")
        return 0

    revoked = _revoke_remote(loader, oauth)
    # Drop the block by rewriting the file without it (save_* only merges). Another team's sign-in stays.
    dropped = _drop_oauth_block(loader, loader.cortex_oauth_slot(org) if org else None)
    if dropped is None:
        # The sign-in was read but is still on disk: saying "logged out" here left people signed in (goal 5f3adb52).
        where = loader._find_config_file()
        error = (
            f"the sign-in was not removed from {where}" if where else "no credentials file holds the sign-in"
        ) + "; you are still signed in"
        if output == "json":
            print(json.dumps({"ok": False, "remote_revoked": revoked, "error": error}))
        else:
            print(f"❌ logout incomplete: {error}")
        return 1
    result = {"ok": True, "remote_revoked": revoked, "credentials_file": str(dropped)}
    if output == "json":
        print(json.dumps(result))
    else:
        print(f"✅ logged out (remote revocation: {'ok' if revoked else 'FAILED — token may live until expiry'})")
    return 0


def _revoke_remote(loader, oauth: dict) -> bool:
    import urllib.parse
    import urllib.request

    try:
        from empirica.core.auth import fetch_discovery

        url = (loader.get_cortex_config().get("url") or "").rstrip("/")
        token = oauth.get("refresh_token") or oauth.get("access_token")
        if not url or not token:
            return False
        endpoint = fetch_discovery(url).get("revocation_endpoint")
        if not endpoint:
            return False
        body = urllib.parse.urlencode({"token": token, "client_id": oauth.get("client_id") or ""}).encode()
        req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def _block_for(loader, org: str | None) -> dict:
    """The sign-in an `--org` command acts on. Strict: a default that does not record that org is not it (reads serve an
    unlabelled default to any org; revoking or printing a token must not)."""
    if not org:
        return loader.get_cortex_oauth()
    block = loader.get_cortex_oauth(org)
    if loader.cortex_oauth_slot(org) is None and block.get("org_id") != org:
        return {}
    return block


def _drop_leftover_api_key(loader) -> Path | None:
    """Remove only a leftover cortex.api_key (retired, goal 739e47b2); None when there is none or no file to read."""
    target = loader._find_config_file()
    if target is None:
        return None
    existing = loader._read_existing(target)
    cortex_block = existing.get("cortex")
    if not isinstance(cortex_block, dict) or "api_key" not in cortex_block:
        return None
    cortex_block.pop("api_key")
    existing["cortex"] = cortex_block
    return loader._write_credentials(target, existing)


def _drop_oauth_block(loader, slot: str | None = None) -> Path | None:
    """Remove cortex.oauth (or cortex.orgs.<slot>) from the credentials file, preserving everything
    else byte-for-byte at the data level (same atomic write as the savers). Returns the file changed, or None when
    nothing was dropped.

    The file is the one the loader READS (``_find_config_file``): with nothing to read there is nothing to drop, and a
    drop must never create a file (goal 5f3adb52)."""
    target = loader._find_config_file()
    if target is None:
        return None
    existing = loader._read_existing(target)
    cortex_block = existing.get("cortex")
    if not isinstance(cortex_block, dict):
        return None
    if slot is None and "oauth" in cortex_block:
        cortex_block.pop("oauth")
        orgs = cortex_block.get("orgs") if isinstance(cortex_block.get("orgs"), dict) else {}
        promotable = sorted(k for k, v in orgs.items() if isinstance(v, dict) and v)
        # Another team stays signed in: it becomes the default, so tools reading cortex.oauth keep working. Only a team
        # readable here (Empirica Cortex); blocks hidden for another server are never made its default.
        if promotable and loader.multi_team_allowed():
            cortex_block["oauth"] = orgs.pop(promotable[0])
            if not orgs:
                cortex_block.pop("orgs")
    elif slot is not None and isinstance(cortex_block.get("orgs"), dict) and slot in cortex_block["orgs"]:
        cortex_block["orgs"].pop(slot)
        if not cortex_block["orgs"]:
            cortex_block.pop("orgs")
    elif "api_key" not in cortex_block:
        return None
    cortex_block.pop(
        "api_key", None
    )  # retired (goal 739e47b2): every write of the block drops it, even with no sign-in
    existing["cortex"] = cortex_block
    return loader._write_credentials(target, existing)


def handle_auth_token_command(args) -> int:
    """Print a valid access token for other tools to present.

    Cortex has one token shape: one audience, no subscription claims, and every
    endpoint authorizes per request from the user behind the token (cortex,
    2026-09-26). So the token `auth login` stored, refreshed when expired, is
    exactly what every ecosystem tool should send, rather than a static key of
    its own. Human output is the bare token, so `$(empirica auth token)` works.
    Nothing is printed to stdout on failure: a caller must never mistake an error
    message for a token.
    """
    from empirica.core.auth import cortex_oauth

    output = getattr(args, "output", "human")
    as_headers = bool(getattr(args, "headers", False))
    loader = _loader()
    org = getattr(args, "org", None)
    org_kw = {"org_id": org} if org else {}
    oauth = _block_for(loader, org)
    # Custody first: a daemon- or extension-owned family is refreshed by its owner, and a second
    # refresher makes cortex revoke it. For those this returns the stored token while it is valid
    # and never refreshes; the same gate `cortex_bearer` applies.
    refresh_cb, owner = cortex_oauth.custody_refresh(loader, **org_kw) if oauth else (None, "cli")
    token = loader.cortex_access_token(refresh=refresh_cb, **org_kw) if oauth else None
    if not token:
        if not oauth.get("access_token"):
            reason, hint = "no token set stored", "run `empirica auth login`"
        elif owner != "cli":
            reason = f"the stored token expired and its refresh belongs to the {owner}, not the CLI"
            hint = (
                f"wait for the {owner} to refresh it (is `empirica serve` running?), or run `empirica auth login` "
                "to take the family over"
            )
        else:
            reason, hint = "the stored token expired and could not be refreshed", "run `empirica auth login`"
        if as_headers:
            # A helper that prints a header on failure presents an empty bearer; printing nothing makes the
            # connection fail where someone can see it.
            sys.stderr.write(f"empirica auth token --headers: {reason}; {hint}\n")
        elif output == "json":
            print(json.dumps({"ok": False, "error": reason, "hint": hint, "refresh_owner": owner}))
        else:
            sys.stderr.write(f"empirica auth token: {reason}; {hint}\n")
        return 1
    # Not for --headers: a headers helper runs on every request where nobody reads stderr (1.19.2 sweep); the connector
    # should name its team instead (goal raised in the same sweep).
    others = [] if (org or as_headers) else loader.other_team_slots()
    if others:
        # A default picked among several teams, said where a script can see it without breaking $(empirica auth token):
        # a consulting seat's updater fetched another org's roster with the default (cortex, prop_7abmxk2jlzamravn77fs3dcqky).
        default = loader.cortex_oauth_org(None) or "the default sign-in"
        sys.stderr.write(
            f"empirica auth token: no --org given; this is {default}'s token, and this machine also holds "
            f"{', '.join(others)}. Pass --org <team> when the request is for a specific team.\n"
        )
    if as_headers:
        print(json.dumps({"Authorization": f"Bearer {token}"}))
        return 0
    if output == "json":
        fresh = loader.get_cortex_oauth(**org_kw)
        print(
            json.dumps(
                {
                    "ok": True,
                    "access_token": token,
                    "token_type": "Bearer",
                    "expires_at": fresh.get("expires_at"),
                    "url": (loader.get_cortex_config().get("url") or None),
                    "other_teams": others,
                }
            )
        )
    else:
        print(token)
    return 0


def _report_connector_plan(
    rows: list[dict], unknown: list[str], applied: dict | None, output: str, backup=None
) -> None:
    if output == "json":
        print(
            json.dumps(
                {
                    "ok": True,
                    "plan": rows,
                    "not_found": unknown,
                    "applied": applied,
                    "backup": str(backup) if backup else None,
                }
            )
        )
        return
    if not rows:
        print("no user-scope connector stores a static Authorization header")
    for r in rows:
        why = f" ({r['why']})" if r.get("why") else ""
        print(f"  {r['action']:7s} {r['name']:20s} {r['host'] or '(no host)'}{why}")
    for name in unknown:
        print(f"  not found: {name!r} has no static Authorization header to switch")
    if applied is not None:
        print(f"switched {applied['changed']} connector(s); backup {backup}")
        print("the backup holds the OLD bearer: delete it once the connector has reconnected")
        print("restart Claude Code (or /mcp reconnect) for the connector to pick up the helper")
    elif any(r["action"] == "switch" for r in rows):
        print("dry run: nothing written. Re-run with --apply to switch the rows marked `switch`.")


def handle_auth_connectors_command(args) -> int:
    """Plan, and on --apply perform, the switch of named connectors to `headersHelper`."""
    import os
    import shutil
    import stat as _stat
    from pathlib import Path

    from empirica.cli.command_handlers.setup_claude_code import (
        ConcurrentlyModified,
        _read_json_with_stamp,
        _write_json_file,
    )
    from empirica.config.credentials_loader import _as_epoch_seconds
    from empirica.core.auth.connector_switch import apply_switches, helper_command, plan_switches

    output = getattr(args, "output", "human")
    names = list(getattr(args, "name", None) or [])
    path = Path.home() / ".claude.json"
    try:
        config, stamp = _read_json_with_stamp(path, {}) if path.is_file() else ({}, None)
    except (OSError, ValueError) as exc:
        sys.stderr.write(
            f"empirica auth connectors: {path} could not be read ({type(exc).__name__}); nothing changed\n"
        )
        return 1
    if not isinstance(config, dict):
        sys.stderr.write(f"empirica auth connectors: {path} is not a JSON object; nothing changed\n")
        return 1

    loader = _loader()
    org = getattr(args, "org", None)
    several_teams = bool(loader.other_team_slots())
    oauth = _block_for(loader, org) if org else loader.get_cortex_oauth()
    try:
        # The loader's own normaliser: an extension bridge has stored expires_at in JS milliseconds,
        # which as seconds reads as year ~58,600, so a dead token looked valid here and the connector was
        # switched to a helper that then refused to serve it (broccoli, 2026-10-03).
        valid = bool(oauth.get("access_token")) and float(_as_epoch_seconds(oauth.get("expires_at")) or 0) > time.time()
    except (TypeError, ValueError):
        valid = False
    try:
        rows = plan_switches(config, names, valid, loader.get_cortex_config().get("url"), org, several_teams)
        helper_command(org)  # a team id that is not plain is refused before anything is planned or written
    except ValueError as exc:
        sys.stderr.write(f"empirica auth connectors: {exc}; nothing changed\n")
        return 1
    listed = {r["name"] for r in rows}
    unknown = [n for n in names if n not in listed]
    to_switch = [r for r in rows if r["action"] == "switch"]

    if not getattr(args, "apply", False) or not to_switch:
        _report_connector_plan(rows, unknown, None, output)
        return 0

    stem = f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
    backup = path.with_name(stem)
    n = 1
    while (
        backup.exists()
    ):  # two applies in one second must not overwrite the first backup, which holds the original header
        n += 1
        backup = path.with_name(f"{stem}-{n}")
    try:
        shutil.copy2(path, backup)
        backup.chmod(0o600)
    except OSError as exc:
        sys.stderr.write(
            f"empirica auth connectors: could not write the backup ({type(exc).__name__}); nothing changed\n"
        )
        return 1
    changed = apply_switches(config, rows, org)
    try:
        _write_json_file(path, config, expect_stamp=stamp)
    except ConcurrentlyModified:
        sys.stderr.write(
            f"empirica auth connectors: {path} changed while this command was preparing its write (Claude Code "
            f"writes it continuously). Nothing was written. Re-run it. The backup {backup.name} was kept and holds "
            "the old header; delete it when you no longer need it.\n"
        )
        return 1
    except OSError as exc:
        sys.stderr.write(
            f"empirica auth connectors: could not write {path} ({type(exc).__name__}); nothing changed. "
            f"The backup {backup.name} was kept.\n"
        )
        return 1
    _report_connector_plan(rows, unknown, {"changed": changed}, output, backup)
    try:
        if _stat.S_IMODE(os.stat(path).st_mode) & 0o077:
            sys.stderr.write(
                f"empirica auth connectors: {path} is readable by other users and holds credentials; "
                f"run `chmod 600 {path}`.\n"
            )
    except OSError:
        pass
    return 0


def handle_auth_group_command(args) -> int:
    action = getattr(args, "auth_action", None)
    if action == "connectors":
        return handle_auth_connectors_command(args)
    if action == "token":
        return handle_auth_token_command(args)
    if action == "login":
        return handle_auth_login_command(args)
    if action == "status":
        return handle_auth_status_command(args)
    if action == "logout":
        return handle_auth_logout_command(args)
    print("usage: empirica auth {login|token|status|connectors|logout}")
    return 2
