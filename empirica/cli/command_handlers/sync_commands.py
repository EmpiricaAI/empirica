"""
Sync Commands - Git notes synchronization for multi-device/multi-AI coordination

Commands:
- sync push: Push all epistemic notes to remote
- sync pull: Pull all epistemic notes from remote
- sync status: Show sync status (local vs remote)
- sync config: Configure sync settings
- rebuild: Reconstruct SQLite from git notes
"""

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

from empirica.core.auto_push import SUPPORTED_TRIGGERS
from empirica.core.sync_remotes import CODE, NOTES
from empirica.core.sync_remotes import refusal as _remote_refusal
from empirica.core.sync_remotes import render_refusal as _render_remote_refusal
from empirica.core.sync_remotes import resolve as _resolve_remote
from empirica.data.impact_value import read_impact

from ..cli_utils import handle_cli_error

logger = logging.getLogger(__name__)


# Default sync configuration
#
# NO REMOTE HAS A DEFAULT. `remote`, `notes_remote` and `code_remote` are all None
# until a human sets them, and every verb REFUSES rather than guessing.
#
# The defaults used to be `forgejo` for notes and `origin` for code, and both were
# guesses that read as safe. Measured consequence: on one box `origin` was a PUBLIC
# GitHub repo, so the code default pointed at publication; on another there was no
# `origin` at all, so notes silently synced nowhere for weeks. Same default, opposite
# invisible failures, and in neither case did anything say which remote was in use.
#
# **Guessing wrong here is publishing.** A default that is usually right is the worst
# shape for that, because it works until the seat where it does not and never
# announces which case you are in. David's ruling, 2026-09-02: no guessing anywhere —
# earned confidence, not most-likely prediction.
DEFAULT_SYNC_CONFIG = {
    "enabled": True,
    "remote": None,
    "visibility": "private",  # 'public' refuses notes pushes to any host; 'private' loosens nothing
    "provider": "forgejo",  # 'github', 'gitlab', 'forgejo', 'bitbucket', 'auto'
    # Empty = off. Set via `empirica sync-config auto_push_on postflight`, which
    # validates; a hand-edit of an unsupported value is rejected at read time rather
    # than silently ignored. `session_end` is deliberately unimplemented.
    "auto_push_on": [],
    "code_remote": None,  # where CODE goes. Unset = refuse; see empirica.core.sync_remotes
    "notes_remote": None,  # where NOTES go. Unset = fall through to `remote`, then refuse
}

#: What `sync-config` accepts — and what its own help prints. These were two lists,
#: and the printed one was four keys short of the validated one, so `code_remote`,
#: `notes_remote` and `auto_push_on` were settable and undocumented at the point of
#: use. A key list is exactly the thing that must be derived, not restated.
VALID_CONFIG_KEYS: tuple[str, ...] = tuple(DEFAULT_SYNC_CONFIG)


def _get_config_path() -> Path:
    """Get path to .empirica/config.yaml"""
    workspace_root = _get_workspace_root()
    return Path(workspace_root) / ".empirica" / "config.yaml"


def _load_sync_config() -> dict[str, Any]:
    """Load sync configuration from .empirica/config.yaml"""
    config_path = _get_config_path()

    if not config_path.exists():
        return DEFAULT_SYNC_CONFIG.copy()

    try:
        with open(config_path) as f:
            config = yaml.safe_load(f) or {}

        sync_config = config.get("sync", {})

        # Merge with defaults
        result = DEFAULT_SYNC_CONFIG.copy()
        result.update(sync_config)
        return result
    except Exception as e:
        logger.warning(f"Failed to load sync config: {e}")
        return DEFAULT_SYNC_CONFIG.copy()


def _save_sync_config(sync_config: dict[str, Any]) -> bool:
    """Save sync configuration to .empirica/config.yaml"""
    config_path = _get_config_path()

    try:
        # Load existing config
        if config_path.exists():
            with open(config_path) as f:
                config = yaml.safe_load(f) or {}
        else:
            config = {"version": "2.0"}

        # Update sync section
        config["sync"] = sync_config

        # Ensure directory exists
        config_path.parent.mkdir(parents=True, exist_ok=True)

        # Write back
        with open(config_path, "w") as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)

        return True
    except Exception as e:
        logger.error(f"Failed to save sync config: {e}")
        return False


def _detect_provider(remote_url: str) -> str:
    """Detect git provider from remote URL"""
    remote_lower = remote_url.lower()
    if "github.com" in remote_lower:
        return "github"
    elif "gitlab.com" in remote_lower or "gitlab" in remote_lower:
        return "gitlab"
    elif "forgejo" in remote_lower or "codeberg.org" in remote_lower or "getempirica.com" in remote_lower:
        return "forgejo"
    elif "bitbucket.org" in remote_lower:
        return "bitbucket"
    elif "gitea" in remote_lower:
        return "gitea"
    else:
        # Check configured provider as fallback
        sync_config = _load_sync_config()
        configured = sync_config.get("provider", "auto")
        if configured != "auto":
            return configured
        return "unknown"


def _get_remote_url(remote: str = "origin") -> str | None:
    """Get the URL for a remote"""
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", remote], capture_output=True, cwd=_get_workspace_root(), text=True, timeout=5
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return None


def _list_remotes() -> dict[str, str]:
    """List all git remotes and their URLs"""
    try:
        result = subprocess.run(
            ["git", "remote", "-v"], capture_output=True, cwd=_get_workspace_root(), text=True, timeout=5
        )
        if result.returncode != 0:
            return {}

        remotes = {}
        for line in result.stdout.strip().split("\n"):
            if line and "(push)" in line:
                parts = line.split()
                if len(parts) >= 2:
                    remotes[parts[0]] = parts[1]
        return remotes
    except Exception:
        return {}


# All empirica git notes refs
# Known namespaces, kept at 0 in the counts when empty. The counts also carry any other namespace that exists.
EMPIRICA_NOTES_REFS = [
    "empirica/goals",
    "empirica/tasks",
    "empirica/cascades",
    "empirica/handoff",
    "empirica/findings",
    "empirica/unknowns",
    "empirica/dead_ends",
    "empirica/mistakes",
    "empirica/decisions",
    "empirica/assumptions",
    "empirica/sources",
    "empirica/edges",
    "empirica/falsifiers",
    "empirica/lessons",
    "empirica/session",
    "empirica/checkpoints",
    "empirica/messages",
    "empirica-precompact",
    "breadcrumbs",
]


def _get_workspace_root() -> str:
    """Get workspace root - checks active context, then git root, then cwd"""
    import os

    # Priority 0: Check active project context (respects project-switch)
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        context_project = R.project_path()
        if context_project:
            return context_project
    except Exception:
        pass
    # Priority 1: Git root
    try:
        result = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    # Priority 2: CWD fallback
    return os.getcwd()


def _check_remote(remote: str = "origin") -> bool:
    """Check if remote exists"""
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", remote], capture_output=True, cwd=_get_workspace_root(), text=True, timeout=5
        )
        return result.returncode == 0
    except Exception:
        return False


def _note_namespace(refname: str) -> str:
    """``refs/notes/empirica/findings/<id>`` -> ``empirica/findings``; ``refs/notes/breadcrumbs`` -> ``breadcrumbs``."""
    parts = refname.removeprefix("refs/notes/").split("/")
    if parts[0] == "empirica" and len(parts) >= 2:
        return f"empirica/{parts[1]}"
    return parts[0]


def _count_local_notes(errors: list[str] | None = None) -> dict[str, int] | None:
    """Replicable note refs per namespace, from what EXISTS rather than from a list.

    It walked a fixed list with a trailing-slash pattern: single refs (``breadcrumbs``, ``empirica-precompact``) never
    matched, and namespaces the list did not name (``session``, ``tasks``, ``decisions``, ``assumptions``, ``sources``;
    it named ``sessions`` and ``handoffs``, which no writer uses) were invisible. The known namespaces stay in the answer
    at 0 so "none" can be told from "not looked at"; archive refs are not replicated and not counted.

    None when git could not list the refs: the all-zero answer it gave was exactly "none", which said "Total notes: 0"
    and "would push 0" (silent-handler pass, goal 61da889f). The cause goes to ``errors`` when given.
    """
    counts = dict.fromkeys(EMPIRICA_NOTES_REFS, 0)
    try:
        result = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname)", "refs/notes/"],
            capture_output=True,
            cwd=_get_workspace_root(),
            text=True,
            timeout=15,
        )
    except Exception as e:
        if errors is not None:
            errors.append(f"git for-each-ref failed: {type(e).__name__}: {e}")
        return None
    if result.returncode != 0:
        if errors is not None:
            errors.append(f"git for-each-ref exited {result.returncode}: {(result.stderr or '').strip()[:160]}")
        return None
    for line in result.stdout.splitlines():
        ref = line.strip()
        if ref and _is_replicable_note_ref(ref):
            ns = _note_namespace(ref)
            counts[ns] = counts.get(ns, 0) + 1
    return counts


def _handle_sync_config_command_helper(key, output_format, sync_config, value):
    """Extracted from handle_sync_config_command to reduce complexity."""
    if key and value is not None:
        if key not in VALID_CONFIG_KEYS:
            result = {"ok": False, "error": f"Unknown config key: {key}", "valid_keys": list(VALID_CONFIG_KEYS)}
            print(json.dumps(result, indent=2))
            return 1

        # `value` arrives as a string and each branch below narrows it to that key's
        # own type. Keep the raw string so later branches read it rather than
        # whatever an earlier branch coerced — the branches are exclusive, but
        # reassigning the shared name makes that an assumption rather than a fact.
        raw_value = value

        # Parse boolean values
        if key == "enabled":
            value = raw_value.lower() in ("true", "1", "yes", "on")

        # auto_push_on is the one key that makes empirica push CODE, so enabling it
        # goes through a validating path rather than a hand-edit of config.yaml.
        # It was absent from valid_keys before, which sounds like a safety property
        # and is the opposite: the CLI refused it while a hand-edit set a key nothing
        # read, so the deliberate act produced silence and the accidental one produced
        # a value with no effect.
        #
        # `session_end` is rejected BY NAME rather than accepted-and-ignored. A trigger
        # that fires when a session crashes fires when state is least trustworthy, and
        # silently dropping it would be the advertised-no-op shape again.
        if key == "auto_push_on":
            requested = (
                [v.strip() for v in raw_value.split(",") if v.strip()] if raw_value.lower() not in ("", "none") else []
            )
            unsupported = [t for t in requested if t not in SUPPORTED_TRIGGERS]
            if unsupported:
                result = {
                    "ok": False,
                    "error": (
                        f"Unsupported trigger(s): {', '.join(unsupported)}. "
                        f"Supported: {', '.join(sorted(SUPPORTED_TRIGGERS))}. "
                        "`session_end` is deliberately not implemented — sessions end by crashing too, "
                        "so a trigger that fires on abnormal termination fires when state is least trustworthy."
                    ),
                    "supported": sorted(SUPPORTED_TRIGGERS),
                }
                print(json.dumps(result, indent=2))
                return 1
            value = requested

        # Validate visibility
        if key == "visibility" and value not in ("public", "private"):
            result = {"ok": False, "error": f"visibility must be 'public' or 'private', got '{value}'"}
            print(json.dumps(result, indent=2))
            return 1

        # Validate provider
        if key == "provider" and value not in ("github", "gitlab", "forgejo", "gitea", "bitbucket", "auto", "other"):
            result = {
                "ok": False,
                "error": "provider must be one of: github, gitlab, forgejo, gitea, bitbucket, auto, other",
            }
            print(json.dumps(result, indent=2))
            return 1

        # Update and save
        sync_config[key] = value
        if _save_sync_config(sync_config):
            result = {"ok": True, "message": f"Set sync.{key} = {value}", "config": sync_config}
        else:
            result = {"ok": False, "error": "Failed to save config"}

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print(f"✅ Set sync.{key} = {value}")

        return 0 if result["ok"] else 1


def handle_sync_config_command(args):
    """Handle sync config command - show/set sync configuration"""
    try:
        output_format = getattr(args, "output", "json")
        key = getattr(args, "key", None)
        value = getattr(args, "value", None)

        # Load current config
        sync_config = _load_sync_config()

        # Setting a value answers for itself: the helper prints its own document and returns
        # the exit code. It returns None when nothing was set (a show), which falls through.
        # Discarding this result made every refusal exit 0 and print a second document.
        set_rc = _handle_sync_config_command_helper(key, output_format, sync_config, value)
        if set_rc is not None:
            return set_rc

        # Show config (with optional key filter)
        if key:
            if key in sync_config:
                result = {"ok": True, "key": key, "value": sync_config[key]}
            else:
                result = {"ok": False, "error": f"Unknown config key: {key}"}
            # The single-key path never computed the remote locals, and the human
            # renderer below read them unconditionally — so `sync-config <key> <value>
            # --output human` raised UnboundLocalError on every invocation. Invisible
            # because the default output is json, and `--output human` is what a person
            # reaches for exactly when they are unsure whether the write landed.
            if output_format == "json":
                print(json.dumps(result, indent=2))
            else:
                shown = result.get("value")
                print(f"   {key}: {shown if shown not in (None, []) else '(not set)'}")
            return 0 if result["ok"] else 1
        else:
            # Get remote info for context
            current_remote = _resolve_remote(NOTES, sync_config)
            remote_url = _get_remote_url(current_remote) if current_remote else None
            detected_provider = _detect_provider(remote_url) if remote_url else "unknown"
            all_remotes = _list_remotes()

            result = {
                "ok": True,
                "config": sync_config,
                "remote_url": remote_url,
                "detected_provider": detected_provider,
                "available_remotes": all_remotes,
                "config_path": str(_get_config_path()),
            }

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("📋 Sync Configuration")
            print(f"   enabled: {sync_config.get('enabled', True)}")
            print(f"   remote: {sync_config.get('remote') or '(not set)'}")
            print(f"   visibility: {sync_config.get('visibility', 'private')}")
            print(f"   provider: {sync_config.get('provider', 'auto')}")
            if remote_url:
                print(f"\n   Remote URL: {remote_url}")
                print(f"   Detected provider: {detected_provider}")

            # Show available remotes
            if all_remotes and len(all_remotes) > 1:
                print("\n   Available remotes:")
                for name, url in all_remotes.items():
                    marker = "→" if name == current_remote else " "
                    print(f"   {marker} {name}: {url}")

            print(f"\n   Config file: {_get_config_path()}")

            # Both destinations, ALWAYS — including when unset.
            #
            # `Code: <remote> (public)` used to sit beside the notes line as though both
            # were synced while NOTHING IN EMPIRICA PUSHED CODE, and a practitioner
            # auditing their config saw code listed as configured and stopped looking
            # (~765 commits lived on one laptop). auto_push now makes that label real
            # when it is on, so the line has to say WHICH of the two states it is in.
            #
            # And the block used to be gated on `notes_remote != code_remote`, which
            # hid it in exactly the case that matters most: with both unset they are
            # equal, so a seat that had chosen no destination at all was told nothing.
            code_remote = _resolve_remote(CODE, sync_config)
            _auto = sync_config.get("auto_push_on") or []
            print("\n   Destinations:")
            if current_remote:
                print(f"      Notes: {current_remote} — synced by `empirica sync-push`")
            else:
                print("      Notes: NOT SET — sync-push refuses rather than guessing")
            if code_remote and "postflight" in _auto:
                print(f"      Code:  {code_remote} — auto-pushed on postflight")
            elif code_remote:
                print(
                    f"      Code:  {code_remote} — configured only; auto-push is OFF "
                    f"(enable: empirica sync-config auto_push_on postflight)"
                )
            else:
                print("      Code:  NOT SET — empirica pushes no code")

            # Show private sync hint if notes remote is a public provider
            if detected_provider in ("github", "gitlab", "bitbucket"):
                print("\n   WARNING: Notes remote points to a public provider!")
                print("      Epistemic notes contain private data (findings, mistakes, messages).")
                print("      Switch to a private remote:")
                print("      empirica sync-config notes_remote <private-remote>")

            print("\n   Set with: empirica sync-config <key> <value>")
            print(f"   Keys: {', '.join(VALID_CONFIG_KEYS)}")

        return 0 if result["ok"] else 1

    except Exception as e:
        handle_cli_error(e, "Sync config", getattr(args, "verbose", False))
        return 1


def _resolve_or_refuse(kind: str, sync_config: dict[str, Any], explicit: str | None, output_format: str) -> str | None:
    """The remote for `kind`, or None having already PRINTED the refusal.

    Shared by push and pull so the two cannot drift into refusing differently — the
    original defect in this file was two verbs resolving the same destination by two
    different rules.
    """
    remote = _resolve_remote(kind, sync_config, explicit)
    if remote:
        return remote
    payload = _remote_refusal(kind)
    print(json.dumps(payload, indent=2) if output_format == "json" else _render_remote_refusal(payload))
    return None


#: Hosts where a repository is public by default or by common use. Judged by the remote's HOST: the substring classifier
#: below read codeberg.org (public) as forgejo and let it through, and matched a public name anywhere in the URL.
_PUBLIC_HOSTS = frozenset({"github.com", "gitlab.com", "bitbucket.org", "codeberg.org"})


def _remote_host(remote_url: str) -> str | None:
    """The host of a git remote URL (https://, ssh://, git://, or scp-like user@host:path), lower-cased; None for a path."""
    import re
    from urllib.parse import urlsplit

    url = remote_url.strip()
    if "://" in url:
        return (urlsplit(url).hostname or "").lower() or None
    scp = re.match(r"^(?:[^@/]+@)?([^:/]+):", url)
    return scp.group(1).lower() if scp else None


def _public_host(remote_url: str) -> str | None:
    """The public host this remote points at (one of _PUBLIC_HOSTS, or a subdomain of one), or None."""
    host = _remote_host(remote_url)
    if not host:
        return None
    # host, a subdomain of it, or an SSH config alias of it ('github.com-work', 'gitlab.com_personal': sweep B2)
    return next(
        (h for h in _PUBLIC_HOSTS if host == h or host.endswith("." + h) or host.startswith((h + "-", h + "_"))), None
    )


def public_notes_remote(remote: str) -> str | None:
    """Why ``remote`` is public (a known public host, or a remote declared public), or None. Shared by every command that
    pushes epistemic notes: sync-push and profile-sync --push (the latter had no check; found 2026-11-25)."""
    remote_url = _get_remote_url(remote)
    if not remote_url and re.match(r"^(?:[a-z+]+://|[\w.@-]+:)", remote or "", re.IGNORECASE):
        remote_url = remote  # a URL given as the remote: git pushes to it directly (1.17.19 sweep)
    detected = _public_host(remote_url) if remote_url else None
    if not detected and _load_sync_config().get("visibility") == "public":
        # A self-hosted public instance is invisible to the host list; the owner's declaration covers it. `private`
        # loosens nothing: a public host stays refused whatever the config says.
        detected = "a remote declared public (sync-config visibility: public)"
    return detected


def _refuse_public_notes_remote(remote: str, force: bool, output_format: str) -> bool:
    """True (having printed) when `remote` is a public host and `--force` was not given.

    Notes carry findings, mistakes and mesh messages. `--force` is the override — the
    point is that publishing them has to be an explicit act, not the result of a
    remote whose provider nobody looked at.
    """
    if force:
        return False
    detected = public_notes_remote(remote)
    if not detected:
        return False
    remote_url = _get_remote_url(remote)

    configured = ", ".join(_list_remotes()) or "none"
    result = {
        "ok": False,
        "error": f"Refusing to push epistemic notes to public provider ({detected})",
        "remote": remote,
        "remote_url": remote_url,
        "hint": (
            "Notes contain private epistemic data (findings, mistakes, messages). "
            "Point notes at a private remote: 'empirica sync-config notes_remote <remote>'. "
            f"Configured here: {configured}. Use --force to override."
        ),
    }
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(f"BLOCKED: Won't push notes to {detected} ({remote_url})")
        print("   Notes contain private epistemic data.")
        print("   Set a private remote: empirica sync-config notes_remote <remote>")
        print(f"   Configured here: {configured}")
        print("   Or use --force to override.")
    return True


def _handle_sync_push_command_helper(errors, output_format, push_results, remote, result, success):
    """Extracted from handle_sync_push_command to reduce complexity."""
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        if success:
            print(f"✅ Pushed epistemic notes to {remote}")
            for ref, ok in push_results.items():
                status = "✓" if ok else "✗"
                print(f"   {status} {ref}")
        else:
            print(f"❌ Push failed to {remote}")
            for err in errors:
                print(f"   Error: {err}")


#: The note namespaces `sync-push` replicates, with their timeouts. This IS the
#: replication contract — a namespace absent here never leaves the machine no
#: matter how the remote is configured, which is why `session/*` questions get
#: answered by reading this tuple rather than from memory (they live under
#: `refs/notes/empirica/session/*`, so the wildcard already carries them).
_PUSH_REFSPECS: tuple[tuple[str, str, int], ...] = (
    # This wildcard carries EPISTEMIC artifacts only. CRM rows are deliberately
    # NOT here: a CRM-over-git-notes transport briefly rode this refspec and was
    # ripped out on 2026-09-04, because notes are shaped for append-only
    # per-practice claims and CRM rows are mutable shared state with one identity
    # per real-world thing. Shared CRM identity lives in cortex postgres; what
    # stays local is per-practice KNOWLEDGE about those entities, which is an
    # epistemic artifact and does belong here.
    ("empirica/*", "refs/notes/empirica/*:refs/notes/empirica/*", 60),
    # What was said about an entry beyond its text (goal 121b04f9), one part for each checkout. Outside empirica/ because an
    # older Empirica carries everything under that, other checkouts' parts included.
    ("empirica-details", "refs/notes/empirica-details/*:refs/notes/empirica-details/*", 60),
    ("breadcrumbs", "refs/notes/breadcrumbs:refs/notes/breadcrumbs", 30),
    ("empirica-precompact", "refs/notes/empirica-precompact:refs/notes/empirica-precompact", 30),
)


#: Refs per `git push` for a note wildcard. A single push of thousands of note refs times out (here) or 504s at the
#: gateway (forgejo-publish batches for the same reason), so a store of ~23k refs never replicated in one RPC.
_NOTES_PUSH_BATCH = 250
#: A batch carries up to _NOTES_PUSH_BATCH refs, so it gets at least this long even when the namespace's own limit is short.
_NOTES_BATCH_TIMEOUT = 120


def _note_wildcard_batches(refspec: str) -> list[list[str]] | None:
    """The refspec split into batches of explicit `ref:ref` specs, or None when it is not a notes wildcard."""
    source, _, _dest = refspec.partition(":")
    if not (source.startswith("refs/notes/") and source.endswith("*")):
        return None
    listing = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", source[:-1]],
        capture_output=True,
        cwd=_get_workspace_root(),
        text=True,
        timeout=30,
    )
    if listing.returncode != 0:
        # An empty listing read as 'nothing to push' and the namespace was reported pushed.
        raise RuntimeError((listing.stderr or "git for-each-ref failed").strip()[:200])
    refs = [line.strip() for line in listing.stdout.splitlines() if line.strip()]
    refs = [ref for ref in refs if _pushes_visibility_ref(ref)]
    specs = [f"{ref}:{ref}" for ref in refs]
    return [specs[i : i + _NOTES_PUSH_BATCH] for i in range(0, len(specs), _NOTES_PUSH_BATCH)]


def _fetch_empirica_notes(remote: str, fetch_results: dict, errors: list) -> None:
    """Fetch all empirica notes at once, the visibility notes through _merge_visibility_notes (goal 38510fdd)."""
    try:
        result = subprocess.run(
            ["git", "fetch", remote, *_notes_fetch_refspecs()],
            capture_output=True,
            cwd=_get_workspace_root(),
            text=True,
            timeout=60,
        )
        fetch_results["empirica/*"] = result.returncode == 0
        # "no matching refs" is not an error
        if result.returncode != 0 and result.stderr and "no matching refs" not in result.stderr.lower():
            errors.append(f"empirica/*: {result.stderr.strip()}")
        vis_ok, vis_error = _merge_visibility_notes(remote)
        fetch_results["empirica/visibility"] = vis_ok
        if vis_error:
            errors.append(f"empirica/visibility: {vis_error}")
        details_ok, details_error = _merge_detail_notes(remote)
        fetch_results["empirica-details"] = details_ok
        if details_error:
            errors.append(f"empirica-details: {details_error}")
    except subprocess.TimeoutExpired:
        errors.append("Fetch timed out")
    except Exception as e:
        errors.append(str(e))


def _notes_fetch_refspecs() -> list[str]:
    """The empirica notes to fetch directly: everything but the visibility notes, which _merge_visibility_notes takes
    (goal 38510fdd review). A negative refspec needs git 2.29."""
    return ["refs/notes/empirica/*:refs/notes/empirica/*", "^refs/notes/empirica/visibility/*"]


_VISIBILITY_INCOMING = "refs/empirica-incoming/visibility/"
_DETAILS_INCOMING = "refs/empirica-incoming/details/"
_VISIBILITY_REFS = "refs/notes/empirica/visibility/"
_DETAILS_REFS = "refs/notes/empirica-details/"
#: The notes each checkout writes a part of its own in.
_PER_WRITER_REFS = (_VISIBILITY_REFS, _DETAILS_REFS)


def _merge_visibility_notes(remote: str) -> tuple[bool, str]:
    """The visibility notes of every checkout (goal 38510fdd), see _merge_per_writer_notes. (ok, error)."""
    from empirica.core.canonical.empirica_git.graph_note_export import mark_for_rewrite

    return _merge_per_writer_notes(remote, _VISIBILITY_REFS, _VISIBILITY_INCOMING, mark_for_rewrite, "visibility")


def _merge_detail_notes(remote: str) -> tuple[bool, str]:
    """The detail notes of every checkout (goal 121b04f9), merged as the visibility notes are. (ok, error)."""
    from empirica.core.canonical.empirica_git.detail_notes import mark_details_for_rewrite

    return _merge_per_writer_notes(remote, _DETAILS_REFS, _DETAILS_INCOMING, mark_details_for_rewrite, "detail")


def _merge_per_writer_notes(remote: str, refs: str, scratch: str, mark_for_rewrite, name_of: str) -> tuple[bool, str]:
    """Fetch notes that each checkout writes a part of into a scratch namespace and take each one only where that is a fast-forward:
    a ref missing here, equal, or an ancestor of the fetched one. This writer's own refs are never taken (only it writes
    them), and a ref ahead here (a worktree sharing this ref store exported, or an old writer id not yet pushed) is kept
    rather than refused, so a pull is never refused by its own notes (goal 38510fdd review). (ok, error)."""
    from empirica.core.canonical.empirica_git.graph_note_export import push_writers

    root = _get_workspace_root()

    def git(*args, timeout=60):
        return subprocess.run(["git", *args], capture_output=True, cwd=root, text=True, timeout=timeout)

    stale = git("for-each-ref", "--format=delete %(refname)", scratch)  # left by an earlier failed merge
    if stale.stdout.strip():
        subprocess.run(["git", "update-ref", "--stdin"], input=stale.stdout, capture_output=True, cwd=root, text=True)
    fetched = git("fetch", remote, f"+{refs}*:{scratch}*")
    error = "" if fetched.returncode == 0 or "no matching refs" in fetched.stderr.lower() else fetched.stderr.strip()
    incoming = git("for-each-ref", "--format=%(objectname) %(refname)", scratch)
    local = git("for-each-ref", "--format=%(objectname) %(refname)", refs)
    here = dict(reversed(line.split(" ", 1)) for line in local.stdout.splitlines() if " " in line)
    own = push_writers(root)
    updates: list[str] = []
    rewrite: set[str] = set()
    diverged = 0
    for line in incoming.stdout.splitlines():
        if " " not in line:
            continue
        oid, ref = line.split(" ", 1)
        name = ref[len(scratch) :]
        target = f"{refs}{name}"
        updates.append(f"delete {ref}")
        mine = here.get(target)
        if mine == oid or (mine and git("merge-base", "--is-ancestor", oid, mine).returncode == 0):
            continue  # the same, or ahead here (unpushed, or a worktree sharing this ref store)
        if mine and git("merge-base", "--is-ancestor", mine, oid).returncode != 0:
            # Diverged: only the writer writes its namespace, so the remote's history stands; if it is this checkout's
            # own, its state is written again on top at the next export (goal 38510fdd, third review).
            diverged += 1
            if any(name.startswith(f"{w}/") for w in own):
                rewrite.add(name.rsplit("/", 1)[-1])
        updates.append(f"update {target} {oid}")
    if updates:
        applied = subprocess.run(
            ["git", "update-ref", "--stdin"], input="\n".join(updates) + "\n", capture_output=True, cwd=root, text=True
        )
        if applied.returncode != 0:
            error = error or applied.stderr.strip()
    mark_for_rewrite(root, rewrite)
    if diverged and not error:
        return True, f"{diverged} {name_of} note(s) had diverged and were replaced by the remote's"
    return not error, error[:300]


def _pushes_visibility_ref(ref: str) -> bool:
    """Every ref except another writer's visibility or detail notes (goal 38510fdd): each checkout writes only its own namespace, so
    pushing the copies it fetched of a peer's sent stale refs that the remote refused until this machine pulled. Before a
    checkout's first export it has no writer id and pushes no visibility ref."""
    prefix = next((p for p in _PER_WRITER_REFS if ref.startswith(p)), None)
    if prefix is None:
        return True
    from empirica.core.canonical.empirica_git.graph_note_export import push_writers

    return any(ref.startswith(f"{prefix}{writer}/") for writer in push_writers(_get_workspace_root()))


def _earlier_writer_specs(batches: list[list[str]]) -> set[str]:
    """The push specs for visibility notes under this checkout's earlier writer ids (not its current one)."""
    from empirica.core.canonical.empirica_git.graph_note_export import push_writers

    writers = push_writers(_get_workspace_root())
    earlier = writers[1:]
    return {s for b in batches for s in b if any(s.startswith(f"{p}{w}/") for p in _PER_WRITER_REFS for w in earlier)}


def _push_one(remote: str, specs: list[str], timeout: int) -> tuple[bool, str]:
    """One `git push`; (ok, error text). A timeout is an error here, not an exception for the caller."""
    try:
        proc = subprocess.run(
            ["git", "push", remote, *specs], capture_output=True, cwd=_get_workspace_root(), text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    except Exception as e:
        return False, str(e)
    return proc.returncode == 0, (proc.stderr or "").strip()


def _push_note_namespaces(remote: str) -> tuple[dict[str, bool], list[str]]:
    """Push each note namespace. Returns (per-namespace exit-code result, errors).

    Exit codes only — whether anything REPLICATED is `_verify_push_landed`'s
    question, deliberately kept separate so the two are not confused again.

    Errors from the secondary namespaces used to be swallowed entirely
    (`except Exception: push_results[...] = False`), so a breadcrumbs push that
    failed for a nameable reason reported the same as one that was never tried.

    A wildcard namespace is enumerated and pushed in batches of `_NOTES_PUSH_BATCH`, each with its own timeout:
    one failing batch is named (`batch 2 of 5`) and the others still go.
    """
    results: dict[str, bool] = {}
    errors: list[str] = []
    for name, refspec, timeout in _PUSH_REFSPECS:
        try:
            batches = _note_wildcard_batches(refspec)
        except Exception as e:
            results[name] = False
            errors.append(f"{name}: could not list local note refs: {e}")
            continue
        if batches is None:
            ok, err = _push_one(remote, [refspec], timeout)
            results[name] = ok
            if not ok and err:
                errors.append(f"{name}: {err}")
            continue
        all_ok = True
        earlier = _earlier_writer_specs(batches)
        for index, specs in enumerate(batches, 1):
            specs = [s for s in specs if s not in earlier]
            if not specs:
                continue
            ok, err = _push_one(remote, specs, max(timeout, _NOTES_BATCH_TIMEOUT))
            if not ok:
                all_ok = False
                errors.append(f"{name} (batch {index} of {len(batches)}): {err}")
        if earlier:
            # Notes under an earlier writer id: pushed as fast-forwards when they are this checkout's unpushed work; when
            # a still-living original has pushed further, refused, and that is not this push failing (fourth review).
            ok, err = _push_one(remote, sorted(earlier), max(timeout, _NOTES_BATCH_TIMEOUT))
            if not ok:
                errors.append(f"{name}: notes under an earlier writer id were not pushed (warning): {err}")
        results[name] = all_ok
    return results, errors


def _verify_push_landed(remote: str, remote_before: int | None) -> tuple[dict[str, Any], bool]:
    """Did the remote actually MOVE? Returns (verification, push_refuted).

    `git push <remote> 'refs/notes/empirica/*:refs/notes/empirica/*'` with a
    refspec matching nothing exits **0** and pushes **nothing** — from the exit
    code alone, indistinguishable from replicating the whole graph. Two
    practices carried five-figure local-only counts while every push had
    "succeeded" (5,622 here, 3,617 on a peer's box — 69% of their graph).

    So the verdict comes from counting the remote, not from git's mood.
    `push_refuted` is True only for the case the exit code cannot express:
    it returned success and the remote did not move.
    """
    local_total = _count_all_local_note_refs()
    remote_after, after_err = _count_remote_notes(remote)
    verification: dict[str, Any] = {
        "local_refs": local_total,
        "remote_before": remote_before,
        "remote_after": remote_after,
    }

    if remote_after is None:
        # Unreachable AFTER a push that reported success: unknown, carrying the
        # reason. Degrading to zero would report a healthy seat as catastrophic;
        # degrading to silence is the original defect.
        verification["verdict"] = "unknown"
        verification["reason"] = after_err or "remote unreachable after push"
        return verification, False

    if local_total is None:
        verification["verdict"] = "unknown"
        verification["reason"] = "local note refs could not be counted, so the push cannot be checked"
        return verification, False

    verification["pushed"] = remote_after - remote_before if remote_before is not None else None

    # By NAME when both sides can be listed: a shared remote holds other devices' refs, so a count at or above the local
    # one does not mean the local refs are there. Counts decide only when the names could not be had.
    gap = _note_ref_gap(remote)
    missing = gap if gap is not None else max(local_total - remote_after, 0)
    verification["compared_by"] = "ref_names" if gap is not None else "counts"

    if missing == 0:
        verification["verdict"] = "replicated"
        return verification, False

    if remote_before is not None and remote_after > remote_before:
        verification["verdict"] = "partial"
        verification["missing"] = missing
        return verification, False

    verification["verdict"] = "not_replicating"
    verification["missing"] = missing
    verification["error"] = (
        f"git push reported success but the remote did not move: "
        f"{local_total} local refs, {remote_after} on {remote}. "
        f"A refspec matching nothing exits 0 — check that local refs exist under "
        f"refs/notes/empirica/* and that {remote} accepts note refs."
    )
    return verification, True


def handle_sync_push_command(args):
    """Handle sync push command - push all epistemic notes to remote"""
    try:
        # Load config
        sync_config = _load_sync_config()

        output_format = getattr(args, "output", "json")
        dry_run = getattr(args, "dry_run", False)
        getattr(args, "verbose", False)
        force = getattr(args, "force", False)

        # Check if sync is enabled
        if not sync_config.get("enabled", True) and not force:
            result = {
                "ok": False,
                "error": "Sync is disabled in config",
                "hint": "Run 'empirica sync-config enabled true' to enable or use --force",
            }
            print(json.dumps(result, indent=2))
            return 1

        # Explicit flag, else config, else REFUSE. `--force` overrides the private-provider
        # block below; it does NOT invent a destination, because there is nothing to
        # override here — an unset remote is an absent answer, not a cautious one.
        remote = _resolve_or_refuse(NOTES, sync_config, getattr(args, "remote", None), output_format)
        if not remote:
            return 1

        # Check remote exists
        if not _check_remote(remote):
            result = {
                "ok": False,
                "error": f"Remote '{remote}' not found",
                "hint": "Run 'git remote add origin <url>' to add a remote",
            }
            print(json.dumps(result, indent=2))
            return 1

        # Safety check: block pushing notes to public providers unless forced
        if _refuse_public_notes_remote(remote, force, output_format):
            return 1

        # Count local notes
        count_errors: list[str] = []
        local_counts = _count_local_notes(count_errors)
        if local_counts is None:
            result = {"ok": False, "error": f"the note refs could not be listed: {'; '.join(count_errors)}"}
            print(json.dumps(result, indent=2) if output_format == "json" else f"❌ {result['error']}")
            return 1
        total_refs = sum(1 for c in local_counts.values() if c > 0)

        if dry_run:
            result = {
                "ok": True,
                "dry_run": True,
                "remote": remote,
                "refs_to_push": total_refs,
                "note_counts": local_counts,
                "command": f"git push {remote} 'refs/notes/empirica/*:refs/notes/empirica/*'",
            }
            if output_format == "json":
                print(json.dumps(result, indent=2))
            else:
                print(f"🔍 Dry run - would push {total_refs} note refs to {remote}")
                for ref, count in local_counts.items():
                    if count > 0:
                        print(f"   refs/notes/{ref}: {count} notes")
            return 0

        # Count the remote BEFORE, so success can be judged by whether the remote
        # MOVED rather than by git's exit code. `git push <remote> 'refs/notes/
        # empirica/*:refs/notes/empirica/*'` with a refspec that matches nothing
        # local exits 0 and pushes nothing — indistinguishable, from the exit
        # code alone, from a push that replicated the whole graph. Two practices
        # measured five-figure local-only ref counts while every push had
        # "succeeded": 5,622 here, 3,617 on a peer's box.
        remote_before, _before_err = _count_remote_notes(str(remote))

        push_results, errors = _push_note_namespaces(str(remote))
        success = push_results.get("empirica/*", False)

        # VERIFY THROUGH THE REMOTE, not through the exit code. git having
        # returned 0 says the command ran, not that anything replicated — so
        # re-count and report what actually landed. `local` is every local note
        # ref (the same counter sync-status uses); comparing against a
        # namespace-scoped count is how an earlier version of this reporting
        # printed REPLICATED while 5,622 refs were missing.
        verification, push_refuted = _verify_push_landed(str(remote), remote_before)
        if push_refuted and success:
            errors.append(verification["error"])
            success = False

        result = {
            "ok": success,
            "remote": remote,
            "push_results": push_results,
            "verification": verification,
            "errors": errors if errors else None,
            "message": f"Pushed epistemic notes to {remote}" if success else "Push failed",
        }

        _handle_sync_push_command_helper(errors, output_format, push_results, remote, result, success)

        return 0 if success else 1

    except Exception as e:
        handle_cli_error(e, "Sync push", getattr(args, "verbose", False))
        return 1


def _handle_sync_pull_command_helper(changes, errors, output_format, rebuild, remote, result, success):
    """Extracted from handle_sync_pull_command to reduce complexity."""
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        if success:
            print(f"✅ Pulled epistemic notes from {remote}")
            if changes:
                for ref, change in changes.items():
                    print(f"   {ref}: {change['before']} → {change['after']} ({change['delta']:+d})")
            elif result.get("note_counts_error"):
                print(f"   Changes unknown: the note refs could not be listed ({result['note_counts_error']})")
            else:
                print("   No changes (already up to date)")
            if rebuild and "rebuild" in result:
                print("   🔄 Rebuilt SQLite from notes")
                restored = (result.get("rebuild") or {}).get("visibility_restored")
                if restored:
                    print(f"   visibility: {restored} shared or public tags restored")
                if result.get("visibility_note"):
                    print(f"   ⚠ {result['visibility_note']}")
        else:
            print(f"❌ Pull failed from {remote}")
            for err in errors:
                print(f"   Error: {err}")


def handle_sync_pull_command(args):
    """Handle sync pull command - pull all epistemic notes from remote"""
    try:
        # Load config
        sync_config = _load_sync_config()

        output_format = getattr(args, "output", "json")
        rebuild = getattr(args, "rebuild", False)
        getattr(args, "verbose", False)
        force = getattr(args, "force", False)

        # Check if sync is enabled
        if not sync_config.get("enabled", True) and not force:
            result = {
                "ok": False,
                "error": "Sync is disabled in config",
                "hint": "Run 'empirica sync-config enabled true' to enable or use --force",
            }
            print(json.dumps(result, indent=2))
            return 1

        # Explicit flag, else config, else REFUSE. Pulling from the wrong remote is
        # cheaper than pushing to it, but it is the same guess and it imports a
        # stranger's graph into yours.
        remote = _resolve_or_refuse(NOTES, sync_config, getattr(args, "remote", None), output_format)
        if not remote:
            return 1

        # Check remote exists
        if not _check_remote(remote):
            result = {"ok": False, "error": f"Remote '{remote}' not found"}
            print(json.dumps(result, indent=2))
            return 1

        # Count local notes before pull
        count_errors: list[str] = []
        local_before = _count_local_notes(count_errors)

        # Execute fetch
        fetch_results = {}
        errors = []

        _fetch_empirica_notes(remote, fetch_results, errors)

        # Fetch breadcrumbs separately
        try:
            result = subprocess.run(
                ["git", "fetch", remote, "refs/notes/breadcrumbs:refs/notes/breadcrumbs"],
                capture_output=True,
                cwd=_get_workspace_root(),
                text=True,
                timeout=30,
            )
            fetch_results["breadcrumbs"] = result.returncode == 0
        except Exception:
            fetch_results["breadcrumbs"] = False

        # Fetch empirica-precompact separately
        try:
            result = subprocess.run(
                ["git", "fetch", remote, "refs/notes/empirica-precompact:refs/notes/empirica-precompact"],
                capture_output=True,
                cwd=_get_workspace_root(),
                text=True,
                timeout=30,
            )
            fetch_results["empirica-precompact"] = result.returncode == 0
        except Exception:
            fetch_results["empirica-precompact"] = False

        # Count local notes after pull
        local_after = _count_local_notes(count_errors)

        # Calculate changes (none can be told when either count could not be read: it is said, not shown as no change)
        changes = {}
        for ref in sorted(set(local_before or {}) | set(local_after or {})) if local_before and local_after else []:
            before = local_before.get(ref, 0)
            after = local_after.get(ref, 0)
            if after != before:
                changes[ref] = {"before": before, "after": after, "delta": after - before}

        success = fetch_results.get("empirica/*", False) or not errors

        result = {
            "ok": success,
            "remote": remote,
            "fetch_results": fetch_results,
            "changes": changes if changes else None,
            "errors": (errors + count_errors) or None,
            **({"note_counts_error": "; ".join(count_errors)} if count_errors else {}),
            "message": f"Pulled epistemic notes from {remote}",
        }

        # Rebuild if requested
        if rebuild and success:
            rebuild_result = _rebuild_from_notes()
            result["rebuild"] = rebuild_result
            result.update(_rebuild_visibility_note(rebuild_result))  # the second machine's path says it too
            if "error" in rebuild_result:
                # The fetch landed; the graph the caller asked to have rebuilt did not. "ok" answers whether the whole
                # request was done, and the notes being local while SQLite is stale is the half-state to name.
                success = False
                result["ok"] = False
                errors.append(f"rebuild failed: {rebuild_result['error']}")
                result["errors"] = errors + count_errors

        _handle_sync_pull_command_helper(changes, errors, output_format, rebuild, remote, result, success)

        return 0 if success else 1

    except Exception as e:
        handle_cli_error(e, "Sync pull", getattr(args, "verbose", False))
        return 1


def _is_replicable_note_ref(refname: str) -> bool:
    """A note ref a sync can move: one that some entry of ``_PUSH_REFSPECS`` covers.

    Derived from the refspecs rather than from a list of things to exclude. ``refs/notes/empirica-archive/*`` is written by
    archive_note and deliberately never pushed, and the first fix excluded exactly that; but a ref under ``refs/notes/test/``
    passed that filter while no refspec pushes it, so it counted on the local side for ever and the gap could never reach zero.
    """
    if not refname:
        return False
    for _name, refspec, _timeout in _PUSH_REFSPECS:
        source = refspec.partition(":")[0]
        if source.endswith("*"):
            if refname.startswith(source[:-1]):
                return True
        elif refname == source:
            return True
    return False


def _count_all_local_note_refs() -> int | None:
    """EVERY ref under ``refs/notes/``, not just the enumerated namespaces.

    ``_count_local_notes()`` walks ``EMPIRICA_NOTES_REFS`` and is the right function
    for the per-namespace breakdown. It is the WRONG one to compare against a remote,
    because the remote side counts ``refs/notes/*`` wholesale — and on this repo those
    differ by 11,232 refs (``breadcrumbs`` and ``empirica-precompact`` live outside the
    enumerated list).

    Caught by running it: the first version of the replication check reported
    ``REPLICATED — all 6405 local note refs are on the remote`` while 5,620 refs were
    missing. **Two counts over two different sets is not a comparison**, and the
    direction of the error was the reassuring one.
    """
    try:
        proc = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname)", "refs/notes/"],
            capture_output=True,
            cwd=_get_workspace_root(),
            text=True,
            timeout=15,
            check=False,
        )
    except Exception as e:
        # None, not 0: a local count of 0 reads as "nothing to replicate", and
        # after a push as "replicated" — the reassuring answer to a question
        # this could not ask.
        logger.warning(f"could not count local note refs: {e}")
        return None
    if proc.returncode != 0:
        logger.warning(f"could not count local note refs: git exited {proc.returncode}")
        return None
    return len([ln for ln in proc.stdout.splitlines() if _is_replicable_note_ref(ln.strip())])


def _list_local_note_refs() -> set[str] | None:
    """Names of the replicable note refs in this repo; None when git could not say (unknown, never an empty set)."""
    try:
        proc = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname)", "refs/notes/"],
            capture_output=True,
            cwd=_get_workspace_root(),
            text=True,
            timeout=15,
            check=False,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    return {ln.strip() for ln in proc.stdout.splitlines() if _is_replicable_note_ref(ln.strip())}


def _list_remote_note_refs(remote: str, timeout: int = 20) -> set[str] | None:
    """Names of the replicable note refs on `remote`; None when it could not be reached."""
    try:
        proc = subprocess.run(
            ["git", "ls-remote", remote, "refs/notes/*"],
            capture_output=True,
            cwd=_get_workspace_root(),
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    names = {ln.split("\t")[-1].strip() for ln in proc.stdout.splitlines() if ln.strip()}
    return {n for n in names if _is_replicable_note_ref(n)}


def _note_ref_gap(remote: str) -> int | None:
    """How many local note refs are NOT on `remote`, compared by NAME. None when either side could not be listed.

    A COUNT cannot answer this. A remote shared by several devices holds refs this repo never saw, so its count can equal
    or exceed the local one while local refs never replicated; the verdict then read "replicated" and the gap stayed
    invisible. Presence of each local ref is the question, and it needs no history walk.
    """
    local = _list_local_note_refs()
    remote_refs = _list_remote_note_refs(remote)
    if local is None or remote_refs is None:
        return None
    return len(local - remote_refs)


def _count_remote_notes(remote: str, timeout: int = 20) -> tuple[int | None, str | None]:
    """Note refs present on `remote` — ``(count, unreachable_reason)``.

    Exactly one of the two is None. **An unreachable remote must not read as zero and
    must not read as fine**: a network failure and an empty remote are opposite facts
    and only one of them is a sync problem, so the reason is carried rather than
    swallowed into a number.
    """
    try:
        proc = subprocess.run(
            ["git", "ls-remote", remote, "refs/notes/*"],
            capture_output=True,
            cwd=_get_workspace_root(),
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout}s reaching {remote}"
    except Exception as e:  # broad by design — the reason is REPORTED, never swallowed
        return None, f"{type(e).__name__}: {e}"
    if proc.returncode != 0:
        return None, (proc.stderr.strip().splitlines() or ["git ls-remote failed"])[-1][:200]
    # `git ls-remote` lines are "<sha>\t<refname>"
    return len([ln for ln in proc.stdout.splitlines() if _is_replicable_note_ref(ln.split("\t")[-1].strip())]), None


def _replication_verdict(
    local: int | None, remote_count: int | None, unreachable: str | None, gap: int | None = None
) -> dict[str, Any]:
    """Are local notes actually reaching the remote? Say it in words.

    THE GAP THIS CLOSES. Across four practices measured 2026-09-02, ~9,500 epistemic
    artifact refs had never left the machine they were written on — and `sync-status`
    reported healthy for every one, because "a remote is configured" was the only
    question it could answer. Configuration is not replication. A verb consulted to
    decide whether a thing is working must be able to say *it is not*.

    `gap` is how many local refs are absent from the remote BY NAME (`_note_ref_gap`) and, when it could be computed,
    it decides: counts alone read a remote that holds other devices' refs as caught up. Without it the two counts
    decide, as they always did.
    """
    if unreachable or remote_count is None:
        reason = unreachable or "remote ref count unavailable"
        return {"state": "unknown", "reason": f"remote not reachable — {reason}", "behind": None}
    if local is None:
        return {"state": "unknown", "reason": "local note refs could not be counted", "behind": None}
    behind = local - remote_count if gap is None else gap
    if local == 0:
        return {"state": "nothing_to_replicate", "reason": "no local note refs", "behind": 0}
    if behind > 0:
        # `<1%` rather than a rounded `0%`. A real one-ref gap rendering as
        # "1 of 970 (0%) are NOT on the remote" puts the prose in contradiction with
        # the categorical state beside it, and the predictable repair is to soften the
        # STATE to match the number — fixing the honest half. The integer `behind` is
        # what consumers should threshold on; this only stops the string arguing
        # against it.
        raw = 100 * behind / local
        pct = "<1" if raw < 0.5 else str(round(raw))
        return {
            "state": "not_replicating" if remote_count == 0 else "behind",
            "reason": (
                f"{behind} of {local} local note refs ({pct}%) are NOT on the remote"
                + (" — nothing has ever been pushed" if remote_count == 0 else "")
            ),
            "behind": behind,
        }
    return {"state": "replicated", "reason": f"all {local} local note refs are on the remote", "behind": 0}


def _replication_block(remote: str | None, remote_configured: bool, local_only: bool) -> dict[str, Any]:
    """The `replication` fields for `sync-status`. **Always present, never omitted.**

    Costs one ``git ls-remote``; `--local` opts out. Default-on deliberately — a signal
    nobody turns on is a signal nobody sees, and every seat this was built for would
    have had to know to ask.

    The key is emitted even when nothing could be computed. It used to be omitted when
    no remote was configured — which is the DEFAULT state of every seat after the
    no-default change, so it was the common case at rollout, not an edge. An absent key
    cannot be told apart from *computed and fine* or *this build predates the field*:
    absence defaults to whatever the reader assumes. That is the same collapse as
    PASS-vs-SKIP and unset-vs-misconfigured, one layer down and applied to a JSON key.

    ``sync_available`` is deliberately NOT touched here. "The remote is configured" and
    "the notes are there" are different facts, and the whole defect was one field
    answering both.
    """
    if not remote:
        skipped = "no notes remote configured — nothing to compare against"
    elif not remote_configured:
        skipped = f"'{remote}' is configured but is not a git remote here"
    elif local_only:
        skipped = "skipped by --local (no network call was made)"
    else:
        skipped = ""

    if skipped:
        return {"remote_notes": None, "replication": {"state": "unknown", "reason": skipped, "behind": None}}

    remote_count, unreachable = _count_remote_notes(str(remote))
    # BOTH SIDES OVER THE SAME REF SET. `total_notes` covers the enumerated namespaces
    # only, and comparing it here reported REPLICATED while 5,622 refs were missing.
    all_local = _count_all_local_note_refs()
    gap = None if unreachable else _note_ref_gap(str(remote))
    return {
        "local_note_refs": all_local,
        "remote_notes": remote_count,
        "replication": _replication_verdict(all_local, remote_count, unreachable, gap),
    }


def handle_sync_status_command(args):
    """Handle sync status command - show sync status"""
    try:
        # RESOLVE THROUGH THE SHARED RESOLVER, like every other sync verb.
        #
        # This verb used to take its remote from args with a literal default and never
        # read sync_config at all, so on any seat whose remote was not named origin it
        # reported on a remote nothing else used. A practitioner set the remote
        # correctly, ran this, was told the remote was unconfigured, and concluded the
        # write had failed. It had not.
        #
        # That is the expensive direction of this defect: the STATUS verb is what
        # someone consults to decide whether a thing is working, so when it is the one
        # that is wrong it does not merely fail to inform, it sends the reader to fix
        # something that was not broken — or to trust something that is.
        # STATUS REPORTS, it does not refuse — but it must distinguish the two ways a
        # remote can be absent, because they used to render identically. `remote: null`
        # means nobody chose one; `remote: forgejo, remote_configured: false` means
        # someone chose a remote this repo does not have. The first is a decision not
        # taken, the second is a decision that no longer matches the repo, and the fix
        # differs.
        sync_config = _load_sync_config()
        remote = _resolve_remote(NOTES, sync_config, getattr(args, "remote", None))
        code_remote = _resolve_remote(CODE, sync_config)
        output_format = getattr(args, "output", "json")

        # Check remote exists
        remote_configured = bool(remote) and _check_remote(remote)
        auto_push_on = sync_config.get("auto_push_on") or []

        # Count local notes
        count_errors: list[str] = []
        local_counts = _count_local_notes(count_errors)
        total_notes = None if local_counts is None else sum(local_counts.values())
        refs_with_data = None if local_counts is None else sum(1 for c in local_counts.values() if c > 0)

        result = {
            "ok": True,
            "remote": remote,
            "remote_configured": remote_configured,
            "local_refs": refs_with_data,
            "total_notes": total_notes,
            "note_counts": None if local_counts is None else {k: v for k, v in local_counts.items() if v > 0},
            **({"note_counts_error": "; ".join(count_errors)} if count_errors else {}),
            "sync_available": remote_configured,
            # CODE is reported separately and never folded into `sync_available` —
            # `sync-push` moves notes only, so a configured code remote says nothing
            # about whether notes reach anywhere.
            "code_remote": code_remote,
            "code_auto_push_on": auto_push_on,
            "available_remotes": _list_remotes(),
        }
        if not remote:
            result["hint"] = _remote_refusal(NOTES)["hint"]

        result.update(_replication_block(remote, remote_configured, getattr(args, "local", False)))

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("📊 Empirica Sync Status")
            if remote:
                print(f"   Notes remote: {remote} ({'configured' if remote_configured else 'NOT a git remote here'})")
            else:
                print("   Notes remote: NOT SET — nothing pushes notes anywhere")
            if code_remote:
                fires = "auto-pushed on postflight" if "postflight" in auto_push_on else "auto-push OFF"
                print(f"   Code remote:  {code_remote} ({fires})")
            else:
                print("   Code remote:  NOT SET — empirica pushes no code")
            if local_counts is None:
                print(f"   Local notes: could not be listed ({result.get('note_counts_error')})")
            else:
                print(f"   Local refs with data: {refs_with_data}")
                print(f"   Total notes: {total_notes}")

            # The replication verdict, in words, ABOVE the per-ref counts. It is the
            # thing the reader came for; four seats read a healthy-looking status while
            # thousands of refs had never left the machine.
            rep = result.get("replication")
            if rep:
                state = str(rep["state"])
                icon = {"replicated": "✅", "behind": "⚠️", "not_replicating": "❌", "unknown": "❓"}.get(state, "•")
                if result.get("remote_notes") is not None:
                    print(
                        f"   All note refs: {result.get('local_note_refs')} local / {result.get('remote_notes')} remote"
                    )
                print(f"   {icon} Replication: {state.upper()} — {rep['reason']}")
                if state in ("behind", "not_replicating"):
                    print("      Fix: empirica sync-push")

            if local_counts:
                print("\n   Note counts:")
                for ref, count in sorted(local_counts.items()):
                    if count > 0:
                        print(f"      refs/notes/{ref}: {count}")

            if not remote:
                print(f"\n   ⚠️ {_remote_refusal(NOTES)['hint']}")
            elif not remote_configured:
                print(
                    f"\n   ⚠️ '{remote}' is configured in .empirica but is not a git remote here. "
                    f"Present: {', '.join(_list_remotes()) or 'none'}"
                )

        return 0

    except Exception as e:
        handle_cli_error(e, "Sync status", getattr(args, "verbose", False))
        return 1


def _rebuild_collect_ids(all_items_lists):
    """Collect unique project_ids, session_ids, goal_ids from all breadcrumbs."""
    project_ids = set()
    session_ids = set()
    goal_ids_needed = set()
    for items in all_items_lists:
        for item in items:
            pid = item.get("project_id")
            sid = item.get("session_id")
            gid = item.get("goal_id")
            if pid:
                project_ids.add(pid)
            if sid:
                session_ids.add(sid)
            if gid:
                goal_ids_needed.add(gid)
    return project_ids, session_ids, goal_ids_needed


def _rebuild_ensure_projects(db, project_ids, now, rebuilt):
    """Create stub project records to satisfy FK constraints."""
    import json as _json

    for pid in project_ids:
        try:
            db.adapter.execute(
                # project_type named as NULL (unclassified): left out, migration 017's DEFAULT 'product' filled it (goal 050341d2)
                "INSERT INTO projects (id, name, description, created_timestamp, project_data, project_type) "
                "VALUES (?, ?, ?, ?, ?, NULL)",
                (pid, f"project-{pid[:8]}", "Rebuilt from git notes", now, _json.dumps({"rebuilt": True})),
            )
            db.adapter.commit()
            rebuilt["projects"] += 1
        except Exception:
            db.adapter.conn.rollback() if hasattr(db.adapter, "conn") else None


def _rebuild_ensure_sessions(db, session_ids, all_items_lists, rebuilt):
    """Create stub session records to satisfy FK constraints."""
    from empirica.utils.session_times import stored_now

    for sid in session_ids:
        try:
            pid = None
            for items in all_items_lists:
                for item in items:
                    if item.get("session_id") == sid and item.get("project_id"):
                        pid = item.get("project_id")
                        break
                if pid:
                    break

            now_ts = stored_now()  # zoned UTC, the one convention every writer uses (1.20.2)
            db.adapter.execute(
                "INSERT INTO sessions (session_id, ai_id, start_time, "
                "components_loaded, project_id) VALUES (?, ?, ?, ?, ?)",
                (sid, "rebuilt", now_ts, 0, pid),
            )
            db.adapter.commit()
            rebuilt["sessions"] += 1
        except Exception:
            try:
                db.adapter.conn.rollback()
            except Exception:
                pass


def _rebuild_goal_projects(all_items_lists) -> dict[str, str]:
    """goal_id -> project_id, read off the artifacts that name the goal. A goal note carries no project of its own."""
    projects: dict[str, str] = {}
    for items in all_items_lists:
        for item in items:
            gid, pid = item.get("goal_id"), item.get("project_id")
            if gid and pid:
                projects.setdefault(gid, pid)
    return projects


def _rebuild_ensure_goals(db, now, rebuilt, all_items_lists=()):
    """Insert goals from git notes. Returns (goals, set of inserted goal IDs).

    A goal note is written once, at creation, and never updated (lineage only records "resumed"), so it carries the objective,
    the creating AI and the creation time but NOT whether the goal was completed. A goal whose note has no status is marked
    ``status_unknown`` and counted in ``rebuilt["goals_status_unknown"]``: the ``in_progress`` default would otherwise read as
    a fact and return a finished goal to the active list.
    """
    import json as _json

    from empirica.core.canonical.empirica_git.goal_store import GitGoalStore

    goal_store = GitGoalStore()
    goals = goal_store.discover_goals()
    projects = _rebuild_goal_projects(all_items_lists)
    for g in goals:
        try:
            gid = g.get("goal_id")
            gsid = g.get("session_id", "")
            gdata = dict(g.get("goal_data", {}))
            tasks = gdata.pop("tasks", None)  # carried by the note (25f4ab9a); rows of their own, not goal_data
            status_known = bool(gdata.get("status"))
            if not status_known:
                gdata["status_unknown"] = True
            if g.get("ai_id"):
                gdata.setdefault("created_by_ai", g["ai_id"])  # the goals table has no creator column
            # Lifecycle state rides in the note since goal_note_state: completion, archive, reason. A note nobody restamped
            # carries none of it and keeps the status_unknown fallback above.
            db.adapter.execute(
                "INSERT INTO goals (id, session_id, objective, scope, estimated_complexity, "
                "created_timestamp, goal_data, status, project_id, is_completed, completed_timestamp, "
                "completion_reason, archived, archived_at, due_at, engagement_id, visibility) "
                # 'local': the notes carry no visibility, and the column default 'shared' made a local goal eligible for
                # Cortex after a rebuild; every other type already comes back local (goal e6af2ba2).
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local')",
                (
                    gid,
                    gsid,
                    gdata.get("objective", "Rebuilt from notes"),
                    _json.dumps(gdata.get("scope", {})),
                    gdata.get("estimated_complexity"),
                    _note_time(g.get("created_at")) or now,
                    _json.dumps(gdata),
                    gdata.get("status", "in_progress"),
                    gdata.get("project_id") or projects.get(gid),
                    gdata.get("is_completed") or 0,
                    gdata.get("completed_timestamp"),
                    gdata.get("completion_reason"),
                    gdata.get("archived") or 0,
                    gdata.get("archived_at"),
                    gdata.get("due_at"),  # carried in goal_data since 1.16 (D3); an older note has none
                    gdata.get("engagement_id"),  # goals-list --engagement-id reads the column (1.17.21 sweep)
                ),
            )
            db.adapter.commit()
            rebuilt["goals"] += 1
            _rebuild_tasks(db, gid, tasks, rebuilt)
            if not status_known:
                rebuilt["goals_status_unknown"] = rebuilt.get("goals_status_unknown", 0) + 1
        except Exception:
            try:
                db.adapter.conn.rollback()
            except Exception:
                pass

    return goals, {g.get("goal_id") for g in goals}


def _rebuild_tasks(db, goal_id, tasks, rebuilt) -> None:
    """A goal's tasks from the list its note carries (goal 25f4ab9a)."""
    from empirica.core.canonical.empirica_git.goal_note_state import insert_tasks

    rebuilt["tasks"] = rebuilt.get("tasks", 0) + insert_tasks(db.adapter.conn, goal_id, tasks)


def _rebuild_ensure_orphan_goals(db, orphan_goal_ids, all_items_lists, now, rebuilt):
    """Create stub goal records for goal IDs referenced by breadcrumbs but not in git notes."""
    import json as _json

    for gid in orphan_goal_ids:
        try:
            gsid = ""
            for items in all_items_lists:
                for item in items:
                    if item.get("goal_id") == gid and item.get("session_id"):
                        gsid = item.get("session_id")
                        break
                if gsid:
                    break
            db.adapter.execute(
                "INSERT INTO goals (id, session_id, objective, scope, "
                "created_timestamp, goal_data, visibility) VALUES (?, ?, ?, ?, ?, ?, 'local')",
                (gid, gsid, "Rebuilt stub (orphaned ref)", "{}", now, _json.dumps({"rebuilt": True, "orphan": True})),
            )
            db.adapter.commit()
            rebuilt["goals"] += 1
        except Exception:
            try:
                db.adapter.conn.rollback()
            except Exception:
                pass


# Keys of a rebuild result that are not counts of rebuilt records.
_REBUILD_NOT_RECORDS = frozenset({"error", "goals_status_unknown", "visibility_restored", "details", "details_error"})

# key -> (table, the id field the note carries)
_REBUILD_IDENTITY = {
    "findings": ("project_findings", "finding_id"),
    "unknowns": ("project_unknowns", "unknown_id"),
    "dead_ends": ("project_dead_ends", "dead_end_id"),
    "mistakes": ("mistakes_made", "mistake_id"),
}


def _note_time(value) -> float | None:
    """A note's ``created_at`` / ``resolved_at`` as epoch seconds. A zone-less stamp is UTC, which is what the writers emit."""
    from datetime import datetime, timezone

    if isinstance(value, (int, float)):
        return float(value)
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _resolved_time(item) -> float | None:
    """When a note says its artifact was resolved: `resolved_at` (ISO) or `resolved_timestamp` (the epoch float every resolve verb stamps).

    The rebuild read only `resolved_at`, which the stamped notes do not carry, so it fell back to its own clock and every resolved artifact
    came back resolved "just now"."""
    return _note_time(item.get("resolved_at")) or _note_time(item.get("resolved_timestamp"))


def _closed_time(item) -> float:
    """When a note says its entry was closed; 0 when it gives no time."""
    return _resolved_time(item) or _note_time(item.get("invalidated_at")) or 0.0


#: What tells that an entry is closed, when, and why.
_CLOSING_COLUMNS = {
    "findings": ("is_resolved", "resolved_timestamp", "resolution"),
    "unknowns": ("is_resolved", "resolved_timestamp", "resolved_by"),
    "dead_ends": ("is_invalidated", "invalidated_at", "invalidation_reason"),
    "mistakes": ("is_invalidated", "invalidated_at", "invalidation_reason"),
}


def _closing_is_news(item, closed_here: bool, when_here, said_here: float | None) -> bool:
    """Whether the closing an entry's own note tells of is later than what this store knows of the entry."""
    when = _closed_time(item)
    if closed_here:
        # Seconds apart it is the same closing, written twice. Without a time here nothing says that the note's is another one, and the
        # row may hold a reason the note lacks.
        known = max(_note_time(when_here) or 0.0, said_here or 0.0)
        return known > 0 and when > known + 5
    return said_here is None or when > said_here


def _rebuild_close_existing(db, table: str, artifact_id: str, state: dict[str, Any]) -> None:
    """An assumption or decision that is here takes the assessment in its own note when that is the later one. An Empirica before
    1.20.8 writes it only there. ``state``: the columns, first what tells that it is assessed, then when."""
    from empirica.core.canonical.empirica_git.detail_notes import state_said_here

    names = list(state)
    row = db.adapter.conn.execute(f"SELECT {names[0]}, {names[1]} FROM {table} WHERE id = ?", (artifact_id,)).fetchone()
    if row is None or state[names[0]] in (None, "unverified", row[0]):
        return
    note = {"resolved_timestamp": state[names[1]]}
    if _closing_is_news(
        note, row[0] not in (None, "unverified"), row[1], state_said_here(db.adapter.conn).get(artifact_id)
    ):
        sets = ", ".join(f"{n} = ?" for n in names)
        db.adapter.conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*state.values(), artifact_id))


def _rebuild_restore_identity(db, key, new_id, item, started):
    """Give the row `db.log_*` just created the id and time its NOTE carries; return the id the row now has.

    ``log_*`` mints a fresh id and stamps now. The notes are the canonical log, so a rebuilt database that renames every
    artifact orphans every edge, citation, ``superseded_by`` pointer and vector point that names the old id, and one that
    stamps the rebuild instant on all of them flattens the recency ordering retrieval ranks by.

    Left alone: a row ``log_*`` did not just create (it deduplicated onto an existing artifact, which other rows point at), a
    note whose id is already taken, and a legacy note that carries no id. Those keep the id ``log_*`` returned.
    """
    spec = _REBUILD_IDENTITY.get(key)
    if not spec or not new_id:
        return new_id
    table, id_field = spec
    note_id = item.get(id_field)
    note_time = _note_time(item.get("created_at"))
    try:
        cur = db.adapter.conn.cursor()
        row = cur.execute(f"SELECT created_timestamp FROM {table} WHERE id = ?", (new_id,)).fetchone()
        if row is None or not isinstance(row[0], (int, float)) or row[0] < started:
            return new_id  # not created by this call: a dedupe hit
        rename = bool(note_id) and note_id != new_id
        if rename and cur.execute(f"SELECT 1 FROM {table} WHERE id = ?", (note_id,)).fetchone():
            rename = False  # the note's id is taken by another row
        target = note_id if rename else new_id
        if rename or note_time is not None:
            cur.execute(
                f"UPDATE {table} SET id = ?, created_timestamp = ? WHERE id = ?",
                (target, note_time if note_time is not None else row[0], new_id),
            )
            if rename:
                # A link the store still holds under the old id is the same link: keep it and drop the copy. Failing on it
                # undid the rename, so the entry kept a new id and everything that named the old one pointed at nothing.
                for end in ("from_id", "to_id"):
                    cur.execute(f"UPDATE OR IGNORE artifact_edges SET {end} = ? WHERE {end} = ?", (note_id, new_id))
                    cur.execute(f"DELETE FROM artifact_edges WHERE {end} = ?", (new_id,))
            db.adapter.conn.commit()
        return target
    except Exception as e:
        logger.debug(f"rebuild identity restore skip ({key} {new_id}): {e}")
        try:
            db.adapter.conn.rollback()
        except Exception:
            pass
        return new_id


#: What an entry says, by which a row and a note are the same entry when their ids differ.
_REBUILD_TEXT = {
    "findings": ("finding",),
    "unknowns": ("unknown",),
    "dead_ends": ("approach", "why_failed"),
    "mistakes": ("mistake", "why_wrong"),
}


def _rebuild_text(item, key) -> tuple[str, ...]:
    from empirica.core.redaction import redact_for_storage

    said = (redact_for_storage(str(item.get(column) or "")) for column in _REBUILD_TEXT[key])
    return (str(item.get("project_id") or ""), *(" ".join(text.lower().split()) for text in said))


def _rebuild_rows_here(db, key, items) -> tuple[dict[str, tuple[str, ...]], dict[tuple[str, ...], str]]:
    """({id: text} of what this store already holds; {project and text: id} of the rows whose id no note names). An entry that is here is not created again: mistakes
    came back twice, once more at every rebuild. The second is for notes without an id."""
    table, id_field = _REBUILD_IDENTITY[key]
    noted = {item.get(id_field) for item in items}
    columns = ("id", "project_id", *_REBUILD_TEXT[key])
    here: dict[str, tuple[str, ...]] = {}
    by_text: dict[tuple[str, ...], str] = {}
    for row in db.adapter.conn.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall():
        entry = dict(zip(columns, row, strict=True))
        text = _rebuild_text(entry, key)
        here[entry["id"]] = text[1:]
        if entry["id"] not in noted:
            by_text[text] = entry["id"]
    return here, by_text


def _rebuild_insert_breadcrumbs(db, findings, unknowns, dead_ends, mistakes, valid_goal_ids, rebuilt):
    """Insert breadcrumb records using table-driven approach."""
    import time

    from empirica.core.canonical.empirica_git.detail_notes import state_said_here

    handlers = [
        (
            "findings",
            findings,
            lambda db, item, vg: db.log_finding(
                project_id=item.get("project_id"),
                session_id=item.get("session_id"),
                finding=item.get("finding"),
                subject=item.get("subject"),
                # A note can carry the legacy prose impact the writers now refuse; a rebuild keeps the finding and
                # reads that impact as the neutral default rather than dropping it.
                impact=read_impact(item.get("impact")),
                goal_id=item.get("goal_id") if item.get("goal_id") in vg else None,
                subtask_id=None,
            ),
        ),
        (
            "unknowns",
            unknowns,
            lambda db, item, vg: db.log_unknown(
                project_id=item.get("project_id"),
                session_id=item.get("session_id"),
                unknown=item.get("unknown"),
                impact=0.5,  # not the session's, which nobody gave this entry; its own comes with the details
                subtask_id=None,
                goal_id=item.get("goal_id") if item.get("goal_id") in vg else None,
            ),
        ),
        (
            "dead_ends",
            dead_ends,
            lambda db, item, vg: db.log_dead_end(
                project_id=item.get("project_id"),
                session_id=item.get("session_id"),
                approach=item.get("approach"),
                why_failed=item.get("why_failed"),
                impact=0.5,
                subtask_id=None,
                goal_id=item.get("goal_id") if item.get("goal_id") in vg else None,
            ),
        ),
        (
            "mistakes",
            mistakes,
            lambda db, item, vg: db.log_mistake(
                session_id=item.get("session_id"),
                project_id=item.get("project_id"),
                mistake=item.get("mistake"),
                why_wrong=item.get("why_wrong"),
                prevention=item.get("prevention"),
                cost_estimate=item.get("cost_estimate"),
                root_cause_vector=item.get("root_cause_vector"),
                goal_id=item.get("goal_id") if item.get("goal_id") in vg else None,
            ),
        ),
    ]
    said = state_said_here(db.adapter.conn)
    for key, items, handler in handlers:
        here, by_text = _rebuild_rows_here(db, key, items)
        flag, at, reason = _CLOSING_COLUMNS[key]
        closed = {
            r[0]: r[1:]
            for r in db.adapter.conn.execute(
                f"SELECT id, {at}, {reason} FROM {_REBUILD_IDENTITY[key][0]} WHERE {flag} = 1"
            ).fetchall()
        }
        for item in items:
            try:
                started = time.time()
                note_id, text = item.get(_REBUILD_IDENTITY[key][1]), _rebuild_text(item, key)
                # A legacy note without an id is known by its text only.
                new_id = (
                    note_id if note_id and here.get(note_id) == text[1:] else None if note_id else by_text.get(text)
                )
                if not new_id:
                    db.breadcrumbs.merge_same_text = not note_id
                    db.breadcrumbs.given_id = (
                        note_id if note_id not in here else None
                    )  # taken by another text: a fresh one
                    try:
                        new_id = handler(db, item, valid_goal_ids)
                    finally:
                        db.breadcrumbs.merge_same_text, db.breadcrumbs.given_id = True, None
                    new_id = _rebuild_restore_identity(db, key, new_id, item, started)
                # B2: a from-notes rebuild re-creates artifacts OPEN (log_* make
                # fresh rows). Re-apply the resolution the note carries so
                # resolved/superseded state survives rebuild + multi-device sync.
                # A row that is here and closed keeps what it says unless the note's closing is a later one: an older note knows
                # less, and "resolved, just now" replaced the reason.
                when, why = closed.get(new_id, (None, None))
                same = new_id in closed and item.get(reason) in (
                    None,
                    "",
                    why,
                )  # an older bulk repair dated many notes later
                if not same and _closing_is_news(item, new_id in closed, when, said.get(new_id)):
                    _rebuild_apply_resolution(db, key, new_id, item)
                    _rebuild_apply_due(db, key, new_id, item)
                rebuilt[key] += 1
            except Exception as e:
                logger.debug(f"{key} rebuild skip: {e}")
                try:
                    db.adapter.conn.rollback()
                except Exception:
                    pass


def _rebuild_apply_due(db, key, new_id, item) -> None:
    """An unknown's due date, from a note that carries one (1.16, D3). log_unknown takes no date, so it is set after the
    identity restore, like the resolution. The note is the source here. Best-effort, like the resolution re-apply."""
    if not new_id or key != "unknowns" or not item.get("due_at"):
        return
    try:
        db.adapter.conn.execute("UPDATE project_unknowns SET due_at = ? WHERE id = ?", (str(item["due_at"]), new_id))
        db.adapter.conn.commit()
    except Exception as e:
        logger.debug(f"rebuild due re-apply skip ({key} {new_id}): {e}")


def _rebuild_apply_resolution(db, key, new_id, item) -> None:
    """B2: after a from-notes rebuild re-creates a finding/unknown as OPEN (or a dead end/mistake as VALID),
    re-apply the resolution or invalidation its git note carries. Direct SQL (not the
    note-writing resolve) since the note IS the source here. Best-effort."""
    if not new_id or key not in ("findings", "unknowns", "dead_ends", "mistakes"):
        return
    import time as _t

    try:
        cur = db.adapter.conn.cursor()
        if key == "findings" and item.get("is_resolved"):
            cur.execute(
                "UPDATE project_findings SET is_resolved = 1, resolution = ?, "
                "superseded_by = ?, resolution_kind = ?, resolved_timestamp = ? WHERE id = ?",
                (
                    item.get("resolution") or "resolved",
                    item.get("superseded_by"),
                    item.get("resolution_kind"),
                    _resolved_time(item) or _t.time(),
                    new_id,
                ),
            )
            db.adapter.conn.commit()
        elif key == "unknowns" and (item.get("resolved") or item.get("is_resolved")):  # reconcile writes is_resolved
            cur.execute(
                "UPDATE project_unknowns SET is_resolved = 1, resolved_by = ?, resolved_timestamp = ? WHERE id = ?",
                (item.get("resolved_by") or "resolved", _resolved_time(item) or _t.time(), new_id),
            )
            db.adapter.conn.commit()
        elif key in ("dead_ends", "mistakes") and item.get("is_invalidated"):
            # Invalidation, not resolution (migration 060): the note carries the stamp `_stamp_invalidation` wrote.
            table = "project_dead_ends" if key == "dead_ends" else "mistakes_made"
            cur.execute(
                f"UPDATE {table} SET is_invalidated = 1, invalidation_reason = ?, invalidated_at = ?, "
                "invalidated_by = ? WHERE id = ?",
                (
                    item.get("invalidation_reason") or "invalidated",
                    item.get("invalidated_at") or _t.time(),
                    item.get("invalidated_by"),
                    new_id,
                ),
            )
            db.adapter.conn.commit()
    except Exception as e:
        logger.debug(f"rebuild resolution re-apply skip ({key} {new_id}): {e}")


def _rebuild_assumptions(db, rebuilt) -> None:
    """Assumptions from their notes, with their status (goal 1e885685). The rebuild had no branch for them, so it lost
    every assumption; their notes now carry the outcome (verified / falsified), when and by which finding it was settled,
    and the due date, stamped by due_note.restamp_assumption after each status change. Best-effort per note."""
    import time

    from empirica.core.canonical.empirica_git.assumption_store import GitAssumptionStore

    rebuilt.setdefault("assumptions", 0)
    for note in GitAssumptionStore().discover_assumptions():
        aid, text = note.get("assumption_id"), note.get("assumption")
        if not aid or not text:
            continue
        from empirica.data.artifact_fields import ASSUMPTION_STATUSES

        status = note.get("status") if note.get("status") in ASSUMPTION_STATUSES else "unverified"
        conf = note.get("confidence")
        conf = conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0.0 <= conf <= 1.0 else None
        try:
            cur = db.adapter.conn.execute(
                "INSERT OR IGNORE INTO assumptions (id, assumption, confidence, status, project_id, session_id, goal_id, "
                "created_by_ai, created_timestamp, resolved_timestamp, resolution_finding_id, visibility, due_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local', ?)",
                (
                    aid,
                    text,
                    conf,
                    status,
                    note.get("project_id"),
                    note.get("session_id"),
                    note.get("goal_id"),
                    note.get("ai_id"),
                    _note_time(note.get("created_at")) or time.time(),
                    note.get("resolved_timestamp"),
                    note.get("resolution_finding_id"),
                    note.get("due_at"),
                ),
            )
            if not cur.rowcount:
                state = {k: note.get(k) for k in ("resolved_timestamp", "resolution_finding_id")}
                _rebuild_close_existing(db, "assumptions", aid, {"status": status} | state)
            db.adapter.conn.commit()
            rebuilt["assumptions"] += cur.rowcount
        except Exception as e:
            logger.debug(f"rebuild assumption skip ({str(aid)[:8]}): {e}")


def _rebuild_decisions(db, rebuilt) -> None:
    """Decisions from their notes, with their assessment (goal 25f4ab9a, the same gap 1e885685 closed for assumptions).
    The rebuild had no branch for them, so it lost every decision; their notes now carry the outcome, when it was assessed
    and the regret, stamped by due_note.restamp_decision after each assessment. Best-effort per note."""
    import time

    from empirica.core.canonical.empirica_git.decision_store import GitDecisionStore

    rebuilt.setdefault("decisions", 0)
    for note in GitDecisionStore().discover_decisions():
        did, choice = note.get("decision_id"), note.get("choice")
        if not did or not choice:
            continue
        outcome = note.get("outcome") if note.get("outcome") in ("upheld", "reversed", "mixed") else None
        regret = note.get("regret_score")
        regret = regret if isinstance(regret, (int, float)) and not isinstance(regret, bool) else None
        conf = note.get("confidence_at_decision")
        conf = conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0.0 <= conf <= 1.0 else None
        try:
            cur = db.adapter.conn.execute(
                "INSERT OR IGNORE INTO decisions (id, choice, alternatives, rationale, confidence_at_decision, "
                "reversibility, project_id, session_id, goal_id, outcome, outcome_assessed_at, regret_score, "
                "created_by_ai, created_timestamp, visibility) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local')",
                (
                    did,
                    choice,
                    note.get("alternatives"),
                    note.get("rationale") or "",
                    conf,
                    note.get("reversibility") or "exploratory",
                    note.get("project_id"),
                    note.get("session_id"),
                    note.get("goal_id"),
                    outcome,
                    note.get("outcome_assessed_at") if outcome else None,
                    regret,
                    note.get("ai_id"),
                    _note_time(note.get("created_at")) or time.time(),
                ),
            )
            if not cur.rowcount:
                state = {"outcome_assessed_at": note.get("outcome_assessed_at"), "regret_score": regret}
                _rebuild_close_existing(db, "decisions", did, {"outcome": outcome} | state)
            db.adapter.conn.commit()
            rebuilt["decisions"] += cur.rowcount
        except Exception as e:
            logger.debug(f"rebuild decision skip ({str(did)[:8]}): {e}")


def _rebuild_sources(db, rebuilt) -> None:
    """Sources from their notes, archived ones as archived (goal 25f4ab9a). Source notes had no reader, so the rebuild
    lost every source; their notes now carry the archive state, stamped by due_note.restamp_source. Best-effort per note."""
    import time

    from empirica.core.canonical.empirica_git.source_store import GitSourceStore, insert_source_from_note

    rebuilt.setdefault("sources", 0)
    for note in GitSourceStore().discover_sources():
        try:
            rebuilt["sources"] += insert_source_from_note(
                db.adapter.conn, note, _note_time(note.get("created_at")) or time.time()
            )
        except Exception as e:
            logger.debug(f"rebuild source skip ({str(note.get('source_id'))[:8]}): {e}")


def _rebuild_edges(db, rebuilt, root: str | None = None) -> None:
    """Links between artifacts from their notes (goal 966808c0): one note per source artifact, written by the POSTFLIGHT
    exporter (graph_note_export). Best-effort per edge; an existing link is kept."""
    import os

    from empirica.core.canonical.empirica_git.graph_note_export import discover_edge_notes

    rebuilt.setdefault("edges", 0)
    for note in discover_edge_notes(root or os.getcwd()):
        from_id = note.get("from_id")
        for edge in note.get("edges") or []:
            if not from_id or not isinstance(edge, dict) or not edge.get("to_id") or not edge.get("relation"):
                continue
            try:
                cur = db.adapter.conn.execute(
                    "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation, created_at, metadata) "
                    "VALUES (?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP), ?)",
                    (from_id, edge["to_id"], edge["relation"], edge.get("created_at"), edge.get("metadata")),
                )
                rebuilt["edges"] += cur.rowcount
            except Exception as e:
                logger.debug(f"rebuild edge skip ({str(from_id)[:8]}): {e}")
    db.adapter.conn.commit()


def _prepare_visibility(conn, root: str) -> set[str] | None:
    """Before a rebuild restores rows: export this checkout's tags, then mark the rebuild under way (goal 38510fdd). Only
    with the opt-in. A marker an earlier opted-in rebuild left is kept even with it unset: an opted-in process later still
    needs it to leave that rebuild's untagged rows out of its export (1.17.18 fourth pass); doctor stays quiet about it
    while notes are off."""
    from empirica.core.canonical.empirica_git.graph_note_export import (
        prepare_visibility_rebuild,
        visibility_notes_enabled,
    )

    return prepare_visibility_rebuild(conn, root) if visibility_notes_enabled() else None


def _entries_noted_whole(rebuilt) -> dict[str, dict[str, Any]]:
    """The entries with no note of their own; none, and said so, when their notes cannot be read."""
    from empirica.core.canonical.empirica_git.detail_notes import noted_whole

    try:
        return noted_whole(_get_workspace_root())
    except Exception as e:
        logger.warning(f"rebuild: the detail notes could not be read: {e}")
        rebuilt["details_error"] = str(e)
        return {}


def _noted_projects() -> set[str]:
    """The project ids entries were moved to after their own notes were written. Unreadable notes are reported by the step before."""
    from empirica.core.canonical.empirica_git.detail_notes import noted_details

    try:
        said = (fields.get("project_id") for _kind, fields in noted_details(_get_workspace_root())[0].values())
        return {str(version[0]) for version in said if version and version[0]}
    except Exception:
        return set()


def _rebuild_whole_entries(db, whole: dict[str, dict[str, Any]], rebuilt) -> None:
    from empirica.core.canonical.empirica_git.detail_notes import restore_whole_entries

    if whole:
        rebuilt["entries_without_a_note"] = restore_whole_entries(db.adapter.conn, whole)


def _rebuild_details(db, rebuilt, here_before: set[str], since: float) -> None:
    """What was said about each entry beyond its text (goal 121b04f9). A failure is reported and does not stop the rebuild: the
    store then remembers no version for the entries, so it overrules nothing noted, and the next rebuild completes them."""
    from empirica.core.canonical.empirica_git.detail_notes import apply_detail_notes

    try:
        rebuilt["details"] = apply_detail_notes(db.adapter.conn, _get_workspace_root(), here_before, since)
    except Exception as e:
        logger.warning(f"rebuild: the detail notes were not applied: {e}")
        rebuilt["details_error"] = str(e)


def _rebuild_visibility(db, rebuilt, root: str | None = None, held_before: set[str] | None = None) -> None:
    """Shared and public tags from the visibility shard notes (goal ecea0fd4), applied after every row is restored; a row
    with no tag in them stays local. Ids are unique across the artifact tables, so each is tried until one row matches."""

    from empirica.core.canonical.empirica_git.graph_note_export import apply_visibility_notes, visibility_notes_enabled

    rebuilt.setdefault("visibility_restored", 0)
    if not visibility_notes_enabled():  # on by default; switched off, rebuilt rows stay local (1.17.18 second pass)
        return
    rebuilt["visibility_restored"] += apply_visibility_notes(
        db.adapter.conn, root or _get_workspace_root(), held_before=held_before
    )


def _rebuild_falsifiers(db, rebuilt, root: str | None = None) -> None:
    """Falsifiers from their notes, with their verdict (goal 966808c0). Only the table's own columns are restored; an
    existing falsifier is kept."""
    import os

    from empirica.core.canonical.empirica_git.graph_note_export import discover_falsifier_notes

    rebuilt.setdefault("falsifiers", 0)
    conn = db.adapter.conn
    columns = {r[1] for r in conn.execute("PRAGMA table_info(falsifiers)")}
    for row in discover_falsifier_notes(root or os.getcwd()):
        record = {k: v for k, v in row.items() if k in columns}
        if not record.get("id"):
            continue
        try:
            names = ", ".join(record)
            cur = conn.execute(
                f"INSERT OR IGNORE INTO falsifiers ({names}) VALUES ({', '.join('?' for _ in record)})",
                tuple(record.values()),
            )
            rebuilt["falsifiers"] += cur.rowcount
        except Exception as e:
            logger.debug(f"rebuild falsifier skip ({str(record.get('id'))[:8]}): {e}")
    conn.commit()


def _rebuild_lessons(db, rebuilt, root: str | None = None, cold_storage_path=None) -> None:
    """Lessons from their notes (goal 966808c0), recreated through the lesson store so every layer is written; the store
    refuses an id it already holds, so an existing lesson is kept. No vector search here: project-embed adds it."""
    import os
    from pathlib import Path

    from empirica.core.canonical.empirica_git.graph_note_export import discover_lesson_notes
    from empirica.core.lessons import Lesson
    from empirica.core.lessons.storage import LessonStorageManager

    rebuilt.setdefault("lessons", 0)
    base = root or os.getcwd()
    notes = discover_lesson_notes(base)
    if not notes:
        return
    store = LessonStorageManager(
        db_conn=db.adapter.conn,
        cold_storage_path=Path(cold_storage_path) if cold_storage_path else Path(base) / ".empirica" / "lessons",
        qdrant_client=None,
    )
    for data in notes:
        try:
            if store.create_lesson(Lesson.from_dict(data)).get("ok"):
                rebuilt["lessons"] += 1
        except Exception as e:
            logger.debug(f"rebuild lesson skip ({str(data.get('id'))[:8]}): {e}")


def _rebuild_from_notes() -> dict[str, Any]:
    """
    Rebuild database from git notes.

    This reconstructs the derived database tables from canonical git notes.
    Handles FK dependencies by ensuring referenced projects and sessions exist
    before inserting breadcrumbs.
    """
    rebuilt = {"projects": 0, "sessions": 0, "findings": 0, "unknowns": 0, "dead_ends": 0, "mistakes": 0, "goals": 0}

    try:
        import time

        from empirica.core.canonical.empirica_git.dead_end_store import GitDeadEndStore
        from empirica.core.canonical.empirica_git.finding_store import GitFindingStore
        from empirica.core.canonical.empirica_git.graph_note_export import _held_ids
        from empirica.core.canonical.empirica_git.mistake_store import GitMistakeStore
        from empirica.core.canonical.empirica_git.unknown_store import GitUnknownStore
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        held_before = _prepare_visibility(db.adapter.conn, _get_workspace_root())
        here_before = _held_ids(db.adapter.conn)

        finding_store = GitFindingStore()
        unknown_store = GitUnknownStore()
        dead_end_store = GitDeadEndStore()
        mistake_store = GitMistakeStore()

        findings = finding_store.discover_findings()
        unknowns = unknown_store.discover_unknowns(include_resolved=True)
        dead_ends = dead_end_store.discover_dead_ends()
        mistakes = mistake_store.discover_mistakes()

        # Entries that are only in this and other checkouts' own parts (goal 121b04f9). Their projects and sessions are needed too.
        whole = _entries_noted_whole(rebuilt)
        all_items_lists = [findings, unknowns, dead_ends, mistakes, list(whole.values())]

        # Phase 0: Collect IDs and create stub records for FK constraints
        project_ids, session_ids, goal_ids_needed = _rebuild_collect_ids(all_items_lists)
        project_ids |= _noted_projects()

        now = time.time()
        _rebuild_ensure_projects(db, project_ids, now, rebuilt)
        _rebuild_ensure_sessions(db, session_ids, all_items_lists, rebuilt)
        _goals, inserted_goal_ids = _rebuild_ensure_goals(db, now, rebuilt, all_items_lists)

        orphan_goal_ids = goal_ids_needed - inserted_goal_ids
        _rebuild_ensure_orphan_goals(db, orphan_goal_ids, all_items_lists, now, rebuilt)

        logger.info(
            f"Rebuild Phase 0: {rebuilt['projects']} projects, {rebuilt['sessions']} sessions, {rebuilt['goals']} goals"
        )

        # Phase 1: Insert breadcrumbs
        inserted_all_goal_ids = inserted_goal_ids | set(orphan_goal_ids)
        _rebuild_insert_breadcrumbs(db, findings, unknowns, dead_ends, mistakes, inserted_all_goal_ids, rebuilt)
        _rebuild_assumptions(db, rebuilt)
        _rebuild_decisions(db, rebuilt)
        _rebuild_whole_entries(db, whole, rebuilt)
        _rebuild_sources(db, rebuilt)
        _rebuild_edges(db, rebuilt)
        _rebuild_falsifiers(db, rebuilt)
        _rebuild_lessons(db, rebuilt)
        _rebuild_details(db, rebuilt, here_before, now)
        _rebuild_visibility(db, rebuilt, held_before=held_before)  # last: every row it tags must already be back

        db.close()

    except Exception as e:
        logger.warning(f"Rebuild failed: {e}")
        rebuilt["error"] = str(e)

    return rebuilt


def _rebuild_reflexes_only(args, output_format: str) -> int:
    """`rebuild --reflexes-only [--apply]`: core/canonical/reflex_import.py against this project's store and repo."""
    from empirica.config.path_resolver import get_git_root
    from empirica.core.canonical.reflex_import import import_reflexes
    from empirica.data.session_database import SessionDatabase

    repo = get_git_root()
    if not repo:
        print(json.dumps({"ok": False, "error": "not inside a git repository: the notes live in git"}))
        return 1
    db = SessionDatabase()
    try:
        result = import_reflexes(db.conn, str(repo), apply=bool(getattr(args, "apply", False)))
        result["db_path"] = str(getattr(db, "db_path", "") or "")
        result["repo"] = str(repo)
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}))
        return 1
    finally:
        db.close()
    payload = {"ok": bool(result.get("ok")), "reflexes": result}
    if output_format == "json":
        print(json.dumps(payload, indent=2))
    else:
        verb = "Imported" if result.get("applied") else "Would import"
        n = result.get("imported") if result.get("applied") else result.get("importable")
        print(
            f"{verb} {n} reflex rows from {result.get('refs_found')} session notes ({result.get('already_present')} already present)"
        )
        if result.get("skipped_no_session"):
            print(
                f"   skipped {result['skipped_no_session']} for sessions with no row: {', '.join(result['sessions_missing'])}"
            )
        if not result.get("applied"):
            print("   preview only: pass --apply to write")
    return 0 if payload["ok"] else 1


REBUILD_VISIBILITY_NOTE = (
    "shared and public tags come back from the visibility notes each machine writes at POSTFLIGHT (on by default; "
    "EMPIRICA_VISIBILITY_NOTES=0 turns them off), and the latest entry wins. A tag set after a machine's last POSTFLIGHT "
    "comes back local, kept off Cortex: re-tag it with update-artifacts (visibility shared). Lessons keep their sharing policy."
)


def _rebuild_visibility_note(rebuild_result: dict) -> dict:
    """{"visibility_note": ...} after a rebuild that ran, else {}."""
    return {} if "error" in rebuild_result else {"visibility_note": REBUILD_VISIBILITY_NOTE}


def _print_rebuild_human(result, rebuild_result, total_rebuilt, qdrant, qdrant_failure) -> None:
    if not result["ok"]:
        print(f"❌ Rebuild failed: {rebuild_result.get('error') or qdrant_failure or 'Unknown error'}")
        return
    print(f"✅ Rebuilt {total_rebuilt} records from git notes")
    for type_name, count in rebuild_result.items():
        if type_name not in _REBUILD_NOT_RECORDS and count > 0:
            print(f"   {type_name}: {count}")
    unknown = rebuild_result.get("goals_status_unknown", 0)
    if unknown:
        print(f"   ⚠ {unknown} goal(s) rebuilt with status unknown (notes do not record completion)")
    if rebuild_result.get("details_error"):
        print(
            f"   ⚠ descriptions, subjects and impact were not restored ({rebuild_result['details_error']}); run: empirica rebuild"
        )
    if rebuild_result.get("visibility_restored"):
        print(f"   visibility: {rebuild_result['visibility_restored']} shared or public tags restored")
    if result.get("visibility_note"):
        print(f"   ⚠ {result['visibility_note']}")
    if qdrant and "qdrant" in result:
        print("   🔍 Qdrant: rebuilt")


def handle_rebuild_command(args):
    """Handle rebuild command - reconstruct SQLite from git notes"""
    try:
        output_format = getattr(args, "output", "json")
        from_notes = getattr(args, "from_notes", True)
        qdrant = getattr(args, "qdrant", False)
        qdrant_only = getattr(args, "qdrant_only", False)

        # --reflexes-only: restore reflex rows from the session-phase notes and nothing else. Like --qdrant-only it
        # skips the default notes->SQLite rebuild, which would rewrite artifacts from notes; this touches `reflexes`
        # only, previews unless --apply, and is idempotent.
        if getattr(args, "reflexes_only", False):
            return _rebuild_reflexes_only(args, output_format)
        if getattr(args, "apply", False):
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "--apply only applies with --reflexes-only; the default rebuild always writes",
                    }
                )
            )
            return 1

        # --qdrant-only: re-embed Qdrant from CURRENT SQLite WITHOUT the notes-import
        # step. The default path (_rebuild_from_notes) reconstructs SQLite from git notes
        # FIRST, which reverts any direct-SQL/bulk change not yet persisted to notes
        # (e.g. an epistemic-garden bulk resolve). This flag is the safe resync path after
        # such changes: it touches Qdrant only, never SQLite.
        if qdrant_only:
            from empirica.core.qdrant.vector_store import rebuild_qdrant_from_db

            qdrant_result = rebuild_qdrant_from_db()
            ok = bool(qdrant_result.get("ok"))
            result = {
                "ok": ok,
                "qdrant": qdrant_result,
                "message": "Rebuilt Qdrant from current SQLite (notes-import skipped)",
            }
            if output_format == "json":
                print(json.dumps(result, indent=2, default=str))
            else:
                print(
                    "✅ Rebuilt Qdrant from current SQLite (notes-import skipped)"
                    if ok
                    else f"❌ Qdrant rebuild failed: {qdrant_result.get('error', 'unknown')}"
                )
            return 0 if ok else 1

        if not from_notes:
            result = {"ok": False, "error": "Only --from-notes rebuild is currently supported"}
            print(json.dumps(result, indent=2))
            return 1

        # Run rebuild
        rebuild_result = _rebuild_from_notes()

        total_rebuilt = sum(
            v for k, v in rebuild_result.items() if k not in _REBUILD_NOT_RECORDS and isinstance(v, int)
        )

        result = {
            "ok": "error" not in rebuild_result,
            "rebuilt": rebuild_result,
            "total": total_rebuilt,
            "message": f"Rebuilt {total_rebuilt} records from git notes",
        }
        if total_rebuilt:
            # Said, not silent: a rebuilt practice stops sending what it had shared until it is re-tagged (goal e6af2ba2).
            result["visibility_note"] = REBUILD_VISIBILITY_NOTE

        # Optionally rebuild Qdrant
        qdrant_failure = None
        if qdrant:
            try:
                from empirica.core.qdrant.vector_store import rebuild_qdrant_from_db

                qdrant_result = rebuild_qdrant_from_db()
                result["qdrant"] = qdrant_result
                if not qdrant_result.get("ok"):
                    result["ok"] = False
                    qdrant_failure = qdrant_result.get("error")
            except Exception as e:
                result["qdrant_error"] = str(e)
                result["ok"] = False
                qdrant_failure = str(e)

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            _print_rebuild_human(result, rebuild_result, total_rebuilt, qdrant, qdrant_failure)

        return 0 if result["ok"] else 1

    except Exception as e:
        handle_cli_error(e, "Rebuild", getattr(args, "verbose", False))
        return 1
