"""Bulk-project verbs (v0.5): projects-discover + projects-list.

The Cortex registration loop that projects-sync runs lives here too; it
consumes the manifest produced by the walk.

Filesystem walk strategy: walk roots ($HOME by default), skip well-known
noise dirs, look for any directory containing a `.empirica/` subdirectory.
For each match, parse `git remote get-url origin` (best-effort, normalize
ssh→https), and emit a manifest entry.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from empirica.cli.cli_utils import handle_cli_error
from empirica.core.cortex_capability import annotate_unavailable
from empirica.core.sources import outgoing

logger = logging.getLogger(__name__)


DEFAULT_MANIFEST_PATH = Path.home() / ".empirica" / "discovered_projects.yaml"

SKIP_DIR_NAMES = frozenset(
    {
        "node_modules",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".tox",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "build",
        "dist",
        "target",
        ".next",
        ".nuxt",
        ".cache",
        ".gradle",
        ".idea",
        ".vscode",
    }
)


# ── Filesystem walk ─────────────────────────────────────────────────────


def _should_skip_dir(dirname: str, include_hidden: bool) -> bool:
    """Skip noise directories. Hidden dirs skipped unless --include-hidden."""
    if dirname in SKIP_DIR_NAMES:
        return True
    return not include_hidden and dirname.startswith(".") and dirname != "."


def _walk_for_empirica(root: Path, max_depth: int, include_hidden: bool) -> list[Path]:
    """Yield directories under `root` that contain `.empirica/project.yaml`.

    A project is identified by the presence of `.empirica/project.yaml`
    (real project metadata) rather than just an empty `.empirica/` directory.
    This handles the common workspace layout where a parent directory has a
    bare `.empirica/` and each sibling subdirectory is a real project.

    Walker keeps descending past matched projects in case there are nested
    sub-projects, but skips into the `.empirica/` directory itself (no
    point looking for projects inside another project's metadata folder).
    Skips SKIP_DIR_NAMES + hidden dirs (unless --include-hidden).
    """
    if not root.exists() or not root.is_dir():
        return []

    found: list[Path] = []
    stack: list[tuple[Path, int]] = [(root, 0)]

    while stack:
        current, depth = stack.pop()

        # Real project: .empirica/project.yaml present
        #
        # GUARDED because `Path.is_file()` is not version-stable on a permission
        # error: up to CPython 3.12 it RAISES on EACCES, and from 3.13 it swallows
        # the OSError and returns False. So one unreadable directory anywhere in the
        # tree aborted the entire walk on 3.12 and was invisible on 3.13+ — the walk
        # below already caught this for `iterdir()`, and this call was left bare.
        #
        # That is why the same command, same version of empirica, aborted on one
        # practitioner's box and could not be reproduced on another. A defect whose
        # trigger is the INTERPRETER version reads as environmental flakiness, and
        # two people correctly concluded the other's environment was at fault.
        try:
            is_project = (current / ".empirica" / "project.yaml").is_file()
        except OSError as e:
            logger.debug(f"projects-discover: unreadable {current} ({e})")
            is_project = False
        if is_project:
            found.append(current)
            # Still recurse — nested projects exist (rare but valid)

        if depth >= max_depth:
            continue

        try:
            children = list(current.iterdir())
        except (PermissionError, OSError) as e:
            logger.debug(f"projects-discover: skip {current} ({e})")
            continue

        for child in children:
            # THIRD stat call in this loop, and the third to need the same guard.
            # `iterdir()` was guarded from the start, `is_file()` above was not, and
            # neither was this — so the hazard was known here and applied to one call
            # out of three.
            #
            # `is_dir()` follows symlinks, and EACCES is NOT in pre-3.13 pathlib's
            # ignored-error set (ENOENT, ENOTDIR, EBADF, ELOOP). So a symlink pointing
            # into a directory the user cannot traverse raises on 3.12 and returns
            # False from 3.13 — and a $HOME walk at depth 5 meets such symlinks on any
            # real machine. Succeeding at `iterdir()` does not make the children safe
            # to stat: the parent's mode grants the listing, the TARGET's mode governs
            # the stat.
            try:
                child_is_dir = child.is_dir()
            except OSError as e:
                logger.debug(f"projects-discover: unstattable child {child} ({e})")
                continue
            if not child_is_dir:
                continue
            if _should_skip_dir(child.name, include_hidden):
                continue
            # Don't descend into .empirica/ itself — internal data, no sub-projects
            if child.name == ".empirica":
                continue
            stack.append((child, depth + 1))

    return found


# ── Git remote parsing ──────────────────────────────────────────────────


_SSH_REMOTE_RE = re.compile(r"^git@([^:]+):(.+?)(\.git)?$")
_HTTPS_REMOTE_RE = re.compile(r"^(https?://[^/]+/.+?)(\.git)?$")


def _normalize_remote_url(raw: str) -> str | None:
    """Convert ssh-form remotes to https-form. Pass through https-form. None on garbage.

    Examples:
      git@github.com:EmpiricaAI/empirica.git → https://github.com/EmpiricaAI/empirica
      https://github.com/EmpiricaAI/empirica.git → https://github.com/EmpiricaAI/empirica
    """
    if not raw:
        return None
    raw = raw.strip()
    m = _SSH_REMOTE_RE.match(raw)
    if m:
        host, path = m.group(1), m.group(2)
        return f"https://{host}/{path}"
    m = _HTTPS_REMOTE_RE.match(raw)
    if m:
        return outgoing.remote(m.group(1))
    return None


def _read_git_remote_raw(project_path: Path) -> str | None:
    """Best-effort raw `git remote get-url origin` from project_path. None on miss/error.

    Returns the unmodified remote URL string. Caller normalizes to https-form
    via _normalize_remote_url so the manifest can carry both shapes.
    """
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=str(project_path),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (subprocess.SubprocessError, FileNotFoundError) as e:
        logger.debug(f"projects-discover: git remote read failed for {project_path}: {e}")
        return None
    if result.returncode != 0:
        return None
    return outgoing.remote(result.stdout.strip()) or None


# ── Manifest building ───────────────────────────────────────────────────


def _build_manifest_entry(project_path: Path) -> dict[str, Any]:
    """Build one manifest entry for a discovered project."""
    raw_remote = _read_git_remote_raw(project_path)
    return {
        "path": str(project_path.resolve()),
        "name": project_path.name,
        "repo_url": _normalize_remote_url(raw_remote) if raw_remote else None,
        "has_empirica_dir": True,
        "git_remote_origin": raw_remote,
    }


def discover_projects(
    roots: list[Path] | None = None,
    *,
    max_depth: int = 5,
    include_hidden: bool = False,
) -> dict[str, Any]:
    """Walk roots and build a manifest of discovered .empirica/ projects.

    Public function — callable from tests and other modules without going
    through the CLI handler.
    """
    if roots is None:
        roots = [Path.home()]

    seen: set[str] = set()
    projects: list[dict[str, Any]] = []
    for root in roots:
        for project_path in _walk_for_empirica(root, max_depth, include_hidden):
            resolved = str(project_path.resolve())
            if resolved in seen:
                continue
            seen.add(resolved)
            projects.append(_build_manifest_entry(project_path))

    projects.sort(key=lambda p: p["path"])

    return {
        "discovered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "roots": [str(r) for r in roots],
        "projects": projects,
    }


def write_manifest(manifest: dict[str, Any], path: Path) -> None:
    """Write the manifest as YAML to `path`. Creates parent dirs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.dump(manifest, default_flow_style=False, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def load_manifest(path: Path) -> dict[str, Any] | None:
    """Load a previously-written manifest. Returns None if missing/unparseable."""
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        logger.debug(f"projects-list: failed to load manifest {path}: {e}")
        return None


# ── Output formatters ──────────────────────────────────────────────────


def _format_table(manifest: dict[str, Any]) -> str:
    projects = manifest.get("projects", [])
    if not projects:
        return "No Empirica projects discovered."

    name_w = max(len("NAME"), max(len(p.get("name") or "") for p in projects))
    path_w = max(len("PATH"), min(60, max(len(p.get("path") or "") for p in projects)))
    repo_w = max(len("REPO"), max(len(p.get("repo_url") or "") for p in projects))

    lines = [f"{'NAME':<{name_w}}  {'PATH':<{path_w}}  {'REPO':<{repo_w}}"]
    lines.append("-" * (name_w + path_w + repo_w + 4))
    for p in projects:
        name = (p.get("name") or "").ljust(name_w)
        path = (p.get("path") or "")[:path_w].ljust(path_w)
        repo = (p.get("repo_url") or "—").ljust(repo_w)
        lines.append(f"{name}  {path}  {repo}")
    lines.append("")
    lines.append(f"{len(projects)} projects discovered (manifest: {manifest.get('discovered_at', '?')}).")
    return "\n".join(lines)


def _format_output(manifest: dict[str, Any], output_format: str) -> str:
    if output_format == "json":
        return json.dumps(manifest, indent=2)
    if output_format == "table":
        return _format_table(manifest)
    return yaml.dump(manifest, default_flow_style=False, sort_keys=False, allow_unicode=True)


# ── Command handlers ───────────────────────────────────────────────────


def handle_projects_discover_command(args) -> None:
    """Handle the projects-discover command."""
    try:
        roots = [Path(r).expanduser() for r in (args.roots or [str(Path.home())])]
        manifest = discover_projects(
            roots=roots,
            max_depth=args.max_depth,
            include_hidden=args.include_hidden,
        )

        # Determine target path
        manifest_arg = getattr(args, "manifest", None)
        if manifest_arg == "-":
            target = None
        elif manifest_arg:
            target = Path(manifest_arg).expanduser()
        else:
            target = DEFAULT_MANIFEST_PATH

        # Always print to stdout in chosen format
        output_format = getattr(args, "output", "yaml")
        if output_format == "yaml":
            sys.stdout.write(_format_output(manifest, "yaml"))
        elif output_format == "json":
            sys.stdout.write(_format_output(manifest, "json") + "\n")

        # Write to manifest file unless stdout-only
        if target is not None:
            try:
                write_manifest(manifest, target)
                if output_format != "yaml":
                    # Already printed JSON to stdout; also confirm cache write on stderr
                    print(
                        f"\n📁 Manifest cached at {target} ({len(manifest['projects'])} projects)",
                        file=sys.stderr,
                    )
                else:
                    print(
                        f"\n# Manifest cached at {target} ({len(manifest['projects'])} projects)",
                        file=sys.stderr,
                    )
            except OSError as e:
                print(f"⚠ Failed to write manifest cache: {e}", file=sys.stderr)

        # v1.9.6+: --register also upserts into ~/.empirica/registry.yaml
        # (the daemon's served set). --prune additionally drops stale entries.
        # v1.11.x+: --register NAME filters the upsert to a single project
        # (matched by directory basename or project.yaml name).
        register_target = getattr(args, "register", None)
        if register_target is not None:
            register_manifest = manifest
            single_target = None
            if register_target != "*":
                single_target = str(register_target)
                register_manifest = _filter_manifest_to_target(manifest, single_target)
                if not register_manifest.get("projects"):
                    print(
                        f"⚠ No discovered project matches --register {single_target!r} "
                        f"(checked directory basename + project.yaml name). "
                        f"Try `empirica projects-discover` without --register to see "
                        f"what was found.",
                        file=sys.stderr,
                    )
                    return
            if single_target and getattr(args, "prune", False):
                print(
                    "⚠ --prune ignored: only meaningful with --register without NAME "
                    "(targeted register doesn't sweep the registry).",
                    file=sys.stderr,
                )
            try:
                summary = _register_discovered_to_registry(
                    register_manifest,
                    prune=getattr(args, "prune", False) and single_target is None,
                )
                target_note = f" ({single_target!r})" if single_target else ""
                print(
                    f"\n📌 Registry updated{target_note}: +{summary['added']} new, "
                    f"~{summary['updated']} updated"
                    + (f", −{summary['pruned']} pruned" if summary["pruned"] else "")
                    + f" → {summary['total']} total",
                    file=sys.stderr,
                )
            except Exception as e:
                print(f"⚠ Failed to update registry: {e}", file=sys.stderr)
    except Exception as e:
        handle_cli_error(e, "projects-discover")


def _filter_manifest_to_target(
    manifest: dict[str, Any],
    target: str,
) -> dict[str, Any]:
    """Filter a discover-manifest down to a single named project.

    Matches against (in order): directory basename (manifest entry.name),
    project.yaml.name, project.yaml.display_name. Case-sensitive exact
    match — no partials or globs (those belong on a separate `--match`
    flag if needed). Returns a manifest with `projects` narrowed to the
    matching entry/entries; preserves all other manifest keys.
    """
    matches: list[dict[str, Any]] = []
    for entry in manifest.get("projects", []):
        candidates: list[str] = []
        if entry.get("name"):
            candidates.append(str(entry["name"]))
        if entry.get("path"):
            candidates.append(Path(entry["path"]).name)
        proj_yaml = _read_project_yaml_for_registry(entry.get("path") or "")
        for key in ("name", "display_name"):
            v = proj_yaml.get(key)
            if v:
                candidates.append(str(v))
        if target in candidates:
            matches.append(entry)
    out = dict(manifest)
    out["projects"] = matches
    return out


def _register_discovered_to_registry(manifest: dict[str, Any], *, prune: bool = False) -> dict[str, int]:
    """Upsert discovered projects into ~/.empirica/registry.yaml.

    Reads each discovered project's `.empirica/project.yaml` to extract the
    canonical project_id (Cortex UUID for registered projects; local slug
    for Empirica-only users). Falls back to directory name slug.

    Returns a summary of {added, updated, pruned, total}.
    """
    from empirica.api.registry import (
        dedupe_registry,
        load_registry,
        prune_stale,
        save_registry,
        upsert_project,
    )

    registry = load_registry()
    existing_ids = {p.get("project_id") for p in registry.get("projects", [])}

    added = 0
    updated = 0
    for entry in manifest.get("projects", []):
        raw_path = entry.get("path") or ""
        proj_yaml = _read_project_yaml_for_registry(raw_path)
        project_id = proj_yaml.get("project_id") or entry.get("project_id") or entry.get("slug") or entry.get("name")
        from empirica.utils.yaml_cache import shared_seat

        applies, own = shared_seat(raw_path) if raw_path else (False, None)
        if applies:
            project_id = own  # a shared practice: this clone's own copy or nothing, never a name (goal c4714d29)
        if not project_id:
            continue
        slug = entry.get("slug") or proj_yaml.get("slug") or entry.get("name") or ""
        name = proj_yaml.get("display_name") or proj_yaml.get("name") or entry.get("name") or ""
        was_existing = project_id in existing_ids
        upsert_project(
            registry,
            project_id=project_id,
            slug=slug,
            name=name,
            path=raw_path,
            repo_url=entry.get("repo_url"),
        )
        if was_existing:
            updated += 1
        else:
            added += 1
            existing_ids.add(project_id)

    pruned_count = 0
    if prune:
        _, removed = prune_stale(registry)
        pruned_count = len(removed)

    # Reconcile same-path duplicates before persisting (a re-key/clone can leave a
    # stale slug-keyed twin) so sync never writes a transient dup.
    registry, _ = dedupe_registry(registry)
    save_registry(registry)
    return {
        "added": added,
        "updated": updated,
        "pruned": pruned_count,
        "total": len(registry.get("projects", [])),
    }


def _read_project_yaml_for_registry(raw_path: str) -> dict[str, Any]:
    """Read .empirica/project.yaml for a discovered project. Returns {} on miss.

    Helper isolated so the registration path doesn't import yaml at module
    level (it's already loaded via the file-top import, but this scopes the
    read for clarity).
    """
    if not raw_path:
        return {}
    try:
        from empirica.utils.yaml_cache import with_person_overlay

        content = (Path(raw_path) / ".empirica" / "project.yaml").read_text(encoding="utf-8")
        data = yaml.safe_load(content)
        # This checkout's own view: in a shared repo, its own copy's project_id (goal c4714d29).
        return with_person_overlay(data, Path(raw_path) / ".empirica") if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def handle_daemon_list_command(args) -> None:
    """Handle the daemon-list command (v1.9.6).

    Prints the contents of ~/.empirica/registry.yaml — the daemon's served set.
    """
    try:
        from empirica.api.registry import DEFAULT_REGISTRY_PATH, load_registry

        registry = load_registry()
        projects = registry.get("projects", [])

        output_format = getattr(args, "output", "table")
        if output_format == "json":
            sys.stdout.write(json.dumps(registry, indent=2) + "\n")
            return
        if output_format == "yaml":
            sys.stdout.write(yaml.dump(registry, default_flow_style=False, sort_keys=False, allow_unicode=True))
            return

        # Table format
        if not projects:
            print(f"# Registry at {DEFAULT_REGISTRY_PATH} is empty or missing.")
            print(
                "# Populate via: empirica projects-discover --register",
                file=sys.stderr,
            )
            return

        name_w = max(len(p.get("name", "")) for p in projects)
        slug_w = max(len(p.get("slug", "")) for p in projects)
        header = f"{'NAME':{name_w}}  {'SLUG':{slug_w}}  PROJECT_ID                              PATH"
        sys.stdout.write(header + "\n")
        sys.stdout.write("-" * len(header) + "\n")
        for p in projects:
            pid = p.get("project_id", "")
            pid_short = pid[:36] if len(pid) > 36 else pid.ljust(36)
            sys.stdout.write(
                f"{p.get('name', ''):{name_w}}  {p.get('slug', ''):{slug_w}}  {pid_short}  {p.get('path', '')}\n"
            )
        sys.stdout.write(f"\n{len(projects)} projects registered.\n")
    except Exception as e:
        handle_cli_error(e, "daemon-list")


def handle_daemon_grant_command(args) -> None:
    """Approve a pending credential grant requested by the extension.

    UI-prompted-token consent flow (goal 167fc8d4 / prop_b4si26t7c5):
      1. Extension POSTs /api/v1/credentials/grant/request → daemon
         prints a user_code to its stdout.
      2. User runs `empirica daemon-grant <user_code>` (THIS verb).
      3. Extension polls /api/v1/credentials/grant/poll → receives
         the credentials snapshot exactly once.

    Approve snapshots the current Cortex credentials from
    credentials.yaml into the grant record. Past-expiry / unknown
    user_code / already-decided grants all surface as errors.
    """
    user_code = getattr(args, "user_code", None)
    output_format = getattr(args, "output", "human")
    if not user_code:
        _emit_grant_error(
            "user_code required (positional)",
            output_format,
        )
        return
    try:
        from empirica.api import daemon_grants
        from empirica.config.credentials_loader import CredentialsLoader

        # Snapshot what the extension will receive on its next poll.
        credentials_snapshot = _grant_credentials_snapshot(CredentialsLoader().get_cortex_config())
        record = daemon_grants.approve_grant(
            user_code=user_code,
            credentials=credentials_snapshot,
        )
        if record is None:
            _emit_grant_error(
                f"No pending grant for user_code={user_code!r} (unknown, expired, or already approved/denied)",
                output_format,
            )
            return
        payload = {
            "ok": True,
            "user_code": record.user_code,
            "device_code_prefix": record.device_code[:8],
            "requesting_app": record.requesting_app,
            "approved_at": record.approved_at,
            "expires_at": record.expires_at,
        }
        if output_format == "json":
            sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        else:
            sys.stdout.write(
                f"✅ Grant approved for {record.requesting_app!r} "
                f"(user_code={record.user_code}).\n"
                f"   The extension's next poll will receive the credentials.\n"
            )
    except Exception as e:
        handle_cli_error(e, "daemon-grant")


def handle_daemon_deny_command(args) -> None:
    """Deny a pending credential grant requested by the extension."""
    user_code = getattr(args, "user_code", None)
    output_format = getattr(args, "output", "human")
    if not user_code:
        _emit_grant_error(
            "user_code required (positional)",
            output_format,
        )
        return
    try:
        from empirica.api import daemon_grants

        record = daemon_grants.deny_grant(user_code=user_code)
        if record is None:
            _emit_grant_error(
                f"No pending grant for user_code={user_code!r}",
                output_format,
            )
            return
        payload = {
            "ok": True,
            "user_code": record.user_code,
            "device_code_prefix": record.device_code[:8],
            "requesting_app": record.requesting_app,
            "denied_at": record.denied_at,
        }
        if output_format == "json":
            sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        else:
            sys.stdout.write(f"🚫 Grant denied for {record.requesting_app!r} (user_code={record.user_code}).\n")
    except Exception as e:
        handle_cli_error(e, "daemon-deny")


def handle_daemon_grants_list_command(args) -> None:
    """List current credential grant records on disk.

    Reaps expired records first so the listing matches what the
    extension's next poll would see.
    """
    output_format = getattr(args, "output", "table")
    try:
        from empirica.api import daemon_grants

        daemon_grants.reap_expired()
        records = daemon_grants.list_records()
        payload = {
            "ok": True,
            "grants": [
                {
                    "user_code": r.user_code,
                    "device_code_prefix": r.device_code[:8],
                    "requesting_app": r.requesting_app,
                    "status": r.status,
                    "created_at": r.created_at,
                    "expires_at": r.expires_at,
                }
                for r in records
            ],
        }
        if output_format == "json":
            sys.stdout.write(json.dumps(payload, indent=2) + "\n")
            return
        if not records:
            sys.stdout.write("# No pending credential grants.\n")
            return
        sys.stdout.write(
            f"{'USER_CODE':<11}  {'STATUS':<10}  {'REQUESTING_APP':<18}  DEVICE_CODE_PREFIX  EXPIRES_IN_SEC\n"
        )
        sys.stdout.write("-" * 80 + "\n")
        import time as _time

        now = _time.time()
        for r in records:
            ttl = max(0, int(r.expires_at - now))
            sys.stdout.write(
                f"{r.user_code:<11}  {r.status:<10}  {r.requesting_app:<18}  {r.device_code[:8]}            {ttl}\n"
            )
    except Exception as e:
        handle_cli_error(e, "daemon-grants-list")


def _emit_grant_error(message: str, output_format: str) -> None:
    """Shared error surface for the daemon-grant family."""
    if output_format == "json":
        sys.stdout.write(json.dumps({"ok": False, "error": message}) + "\n")
    else:
        sys.stderr.write(f"error: {message}\n")


def handle_projects_sync_command(args) -> int | None:
    """Master sync verb: discover → registry → Cortex POST, one shot.

    Closes prop_ncitlxqewrabzheagvdkra5ahi. Collapses the discover →
    registry upsert → bulk-register chain into one verb so users don't
    have to know the two-name sequence. Each phase is independently
    skippable via flags so the same command works for online sync,
    offline registry-only, and pure-preview modes.

    Phase 1 (always): filesystem walk via discover_projects.
    Phase 2 (skipped by --no-write/--dry-run): write manifest cache +
        upsert registry.yaml. --prune drops stale rows.
    Phase 3 (skipped by --no-cortex/--no-write/--dry-run): POST each
        registered project to Cortex via the existing bulk-register loop.

    All composition delegates to existing helpers — no logic duplication.
    """
    # Read OUTSIDE the try. These used to be set after the walk, so a walk that raised
    # left `output_format` unbound and the error handler — the one branch whose whole
    # job is to report the failure — raised UnboundLocalError on top of it. An error
    # path that depends on state the error prevented from being set is not an error
    # path.
    output_format = getattr(args, "output", "human")

    try:
        # ── Phase 1: filesystem walk (always) ─────────────────────
        roots = [Path(r).expanduser() for r in (args.roots or [str(Path.home())])]
        manifest = discover_projects(
            roots=roots,
            max_depth=args.max_depth,
            include_hidden=args.include_hidden,
        )
        n_discovered = len(manifest.get("projects", []))

        dry_run = bool(getattr(args, "dry_run", False))
        no_write = bool(getattr(args, "no_write", False))
        no_cortex = bool(getattr(args, "no_cortex", False))

        # Stash phase-by-phase outcomes for the summary
        outcome: dict[str, Any] = {
            "discovered": n_discovered,
            "manifest_written": False,
            "registry": None,  # filled by phase 2
            "cortex": None,  # filled by phase 3
            "phases_skipped": [],
        }

        if no_write or dry_run:
            outcome["phases_skipped"].append("manifest_write")
            outcome["phases_skipped"].append("registry_upsert")
            outcome["phases_skipped"].append("cortex_post")
            # `--publish --dry-run` must still PREVIEW. This early return is the
            # whole dry-run path, so leaving phase 4 below it would make the
            # flag's own help text — "honours --dry-run, previews by NAME" — an
            # advertised no-op: documented, accepted, and silently discarded,
            # which is worse than a missing feature because it fails quietly.
            # forgejo-publish's own --dry-run returns before its POST, so this
            # provisions nothing.
            if getattr(args, "publish", False):
                outcome["publish"] = _sync_phase4_forgejo_publish(args)
            else:
                outcome["phases_skipped"].append("forgejo_publish")
            _emit_sync_summary(outcome, output_format, dry_run=True)
            return

        # ── Phase 2: manifest cache + registry upsert ──────────────
        try:
            write_manifest(manifest, DEFAULT_MANIFEST_PATH)
            outcome["manifest_written"] = True
        except OSError as e:
            print(f"⚠ Failed to write manifest cache: {e}", file=sys.stderr)

        try:
            outcome["registry"] = _register_discovered_to_registry(
                manifest,
                prune=getattr(args, "prune", False),
            )
        except Exception as e:
            print(f"⚠ Registry upsert failed: {e}", file=sys.stderr)
            outcome["phases_skipped"].append("cortex_post")
            _emit_sync_summary(outcome, output_format, dry_run=False)
            # A phase failed, so the run failed. Emitting a summary is not the same as
            # succeeding: the rollup has to be AND-of-all, or a partial failure is
            # indistinguishable from a clean run to anything reading the status.
            return 1

        # ── Phase 3: Cortex POST (unless --no-cortex) ──────────────
        if no_cortex:
            outcome["phases_skipped"].append("cortex_post")
        else:
            outcome["cortex"] = _sync_phase3_cortex_post(args, output_format)

        # ── Phase 4: Forgejo publish (OPT-IN via --publish) ────────
        if getattr(args, "publish", False):
            outcome["publish"] = _sync_phase4_forgejo_publish(args)
        else:
            outcome["phases_skipped"].append("forgejo_publish")

        _emit_sync_summary(outcome, output_format, dry_run=False)
        if outcome.get("publish", {}).get("failed"):
            # AND-of-all, same rule the registry phase already follows: a
            # provisioning failure inside a rollup that reports OK is a partial
            # success wearing a clean status.
            return 1
    except Exception as e:
        # EXIT NON-ZERO, and honour the output contract while failing.
        #
        # This branch used to call handle_cli_error and fall off the end returning
        # None, which `_handle_command_result` maps to exit 0. So the verb printed an
        # error, discovered nothing, and reported success — and under `--output json`
        # it printed human text, so a caller parsing the output got neither valid JSON
        # nor a failing status.
        #
        # The consumer this matters for is not a human reading the error: it is every
        # cron job, hook and CI step that trusts the exit code. Those recorded a silent
        # no-op as a successful sync, indefinitely, and nothing downstream could ever
        # surface the absence.
        if output_format == "json":
            print(json.dumps({"ok": False, "error": str(e), "command": "projects-sync"}, indent=2))
        else:
            handle_cli_error(e, "projects-sync")
        return 1


def _sync_phase4_forgejo_publish(args) -> dict[str, Any]:
    """Provision a managed Forgejo remote per registered project and push it.

    David's ask: practitioners get their projects onto forgejo via
    `projects-sync`, with the remotes created and push wired — but only where
    the user has a cortex account and the remotes exist.

    **A loop over `forgejo-publish`, not new provisioning code.** That verb
    already mints the remote, wires the push, gates on cortex credentials and
    carries a `--dry-run` that names the target. Reimplementing any of it here
    would be a second source of truth for how a repo gets provisioned, and the
    two would drift in the direction where a fix lands in one.

    OPT-IN, and the reason is not ceremony: creating repositories on shared
    infrastructure is irreversible from the CLI's side, so it must never be a
    side effect of a routine sync. `--dry-run` previews by NAME — a count is
    unreviewable, and the value of the preview is seeing the scratch directory
    nobody meant to publish.
    """
    from empirica.cli.command_handlers.forgejo_commands import handle_forgejo_publish_command

    dry_run = bool(getattr(args, "dry_run", False))
    projects = _load_projects_for_register(None, from_discovered=False) or []

    includes = getattr(args, "includes", None) or []
    excludes = getattr(args, "excludes", None) or []
    if includes or excludes:
        try:
            projects = filter_projects(projects, includes=includes, excludes=excludes)
        except re.error as e:
            print(f"⚠ Invalid filter regex: {e}", file=sys.stderr)
            return {"published": 0, "failed": 0, "results": [], "error": f"invalid filter regex: {e}"}

    results: list[dict[str, Any]] = []
    for proj in projects:
        path = proj.get("path") or proj.get("project_path")
        name = proj.get("name") or proj.get("project_id") or path
        if not path:
            # A registry row with no path cannot be published, and skipping it
            # silently would make the count disagree with the registry.
            results.append({"project": name, "ok": False, "reason": "registry row carries no path"})
            continue

        pub = SimpleNamespace(path=path, output="json", dry_run=dry_run)

        try:
            code = handle_forgejo_publish_command(pub)
            results.append({"project": name, "path": path, "ok": code == 0, "dry_run": dry_run})
        except Exception as e:
            # One project's failure must not abandon the rest, and must not
            # vanish either — the rollup below is AND-of-all.
            results.append({"project": name, "path": path, "ok": False, "reason": str(e)})

    published = sum(1 for r in results if r.get("ok"))
    return {
        "dry_run": dry_run,
        "considered": len(projects),
        "published": published,
        "failed": len(results) - published,
        "results": results,
    }


def _sync_phase3_cortex_post(args, output_format: str) -> dict[str, Any] | None:
    """Run the Cortex POST loop using the registry as source of truth.

    Returns a dict with {cortex_url, results, registered, failed} or None
    when Cortex config is missing (signaled to caller for summary).
    """
    cortex_url, api_key = _resolve_cortex_config(args)
    if not cortex_url or not api_key:
        missing = []
        if not cortex_url:
            missing.append("CORTEX_REMOTE_URL or --cortex-url")
        if not api_key:
            missing.append("a Cortex sign-in (`empirica auth login`) or --api-key")
        print(
            "⚠ Cortex configuration missing: " + ", ".join(missing) + "\n"
            "  Use --no-cortex to skip the POST phase explicitly, or set "
            "the env vars / pass the flags.",
            file=sys.stderr,
        )
        return None

    # Source from registry.yaml (the curated set we just upserted)
    projects = _load_projects_for_register(None, from_discovered=False)
    if not projects:
        return {"cortex_url": cortex_url, "results": [], "registered": 0, "failed": 0}

    # Apply filters
    includes = getattr(args, "includes", None) or []
    excludes = getattr(args, "excludes", None) or []
    if includes or excludes:
        try:
            projects = filter_projects(projects, includes=includes, excludes=excludes)
        except re.error as e:
            print(f"⚠ Invalid filter regex: {e}", file=sys.stderr)
            return {"cortex_url": cortex_url, "results": [], "registered": 0, "failed": 0}
    if not projects:
        return {"cortex_url": cortex_url, "results": [], "registered": 0, "failed": 0}

    timeout = float(getattr(args, "timeout", 10.0))
    force_metadata = bool(getattr(args, "force_metadata_update", False))
    if output_format == "human":
        print(f"📡 Registering {len(projects)} projects on Cortex at {cortex_url}", file=sys.stderr)
    results = [
        _register_one_project(p, cortex_url, api_key, timeout, force_metadata_update=force_metadata) for p in projects
    ]
    registered = sum(1 for r in results if r.get("status") in (0, 200, 201))
    failed = len(results) - registered
    return {
        "cortex_url": cortex_url,
        "results": results,
        "registered": registered,
        "failed": failed,
    }


def _emit_sync_summary(outcome: dict[str, Any], output_format: str, *, dry_run: bool) -> None:
    """Render the projects-sync summary (json or human)."""
    if output_format == "json":
        payload = {
            "ok": True,
            "dry_run": dry_run,
            "discovered": outcome["discovered"],
            "manifest_written": outcome["manifest_written"],
            "registry": outcome["registry"],
            "cortex": outcome["cortex"],
            "phases_skipped": outcome["phases_skipped"],
        }
        # Surfaced, not merely computed. Phase 4 ran, filled `outcome["publish"]`
        # and the summary dropped it on the floor — a result the caller cannot
        # see is a result that did not happen, which is the defect this file's
        # own error branch was already fixed for once.
        if outcome.get("publish") is not None:
            payload["publish"] = outcome["publish"]
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        return

    # Human format
    prefix = "🔎 [DRY RUN] " if dry_run else "📦 "
    print(f"{prefix}Discovered {outcome['discovered']} project(s)", file=sys.stderr)

    if outcome["registry"]:
        r = outcome["registry"]
        line = (
            f"📌 Registry: +{r['added']} added, ~{r['updated']} updated"
            + (f", −{r['pruned']} pruned" if r["pruned"] else "")
            + f" → {r['total']} total"
        )
        print(line, file=sys.stderr)
    elif "registry_upsert" in outcome["phases_skipped"] and not dry_run:
        print("⏭  Registry upsert skipped", file=sys.stderr)

    if outcome["cortex"]:
        c = outcome["cortex"]
        print(f"☁️  Cortex: {c['registered']} registered, {c['failed']} failed ({c['cortex_url']})", file=sys.stderr)
        # Name the failures. `results` carries name + status + reason per project and
        # this line used to print only the counts, so a practitioner was told a fifth
        # of the operation failed and given nothing to act on — while the actionable
        # detail sat in the same dict, one key away.
        #
        # Worth stating precisely because it is the cheap kind of defect to
        # misdiagnose: nothing was lost or unrecorded. `--output json` has always
        # carried it. Only the HUMAN renderer dropped it, which means the people most
        # likely to hit it are the ones least likely to be piping to jq.
        for item in c.get("results") or []:
            if item.get("outcome") == "failed":
                detail = item.get("reason") or "no reason reported"
                status = item.get("status")
                status_part = f" [HTTP {status}]" if status else ""
                print(f"      ✗ {item.get('name', '<unnamed>')}{status_part}: {detail}", file=sys.stderr)
    elif "cortex_post" in outcome["phases_skipped"]:
        reason = "(--no-cortex)" if not dry_run else "(dry-run)"
        print(f"⏭  Cortex POST skipped {reason}", file=sys.stderr)

    pub = outcome.get("publish")
    if pub:
        verb = "would publish" if pub.get("dry_run") else "published"
        print(
            f"🌲 Forgejo: {verb} {pub['published']}/{pub['considered']}, {pub['failed']} failed",
            file=sys.stderr,
        )
        # NAME the projects, both directions. On a dry run the name is the entire
        # value of the preview — a count cannot show you the scratch directory
        # nobody meant to publish. On a real run the failures are what someone
        # acts on, and the cortex block above had to be fixed for exactly this.
        for item in pub.get("results") or []:
            if item.get("ok"):
                if pub.get("dry_run"):
                    print(f"      · {item.get('project', '<unnamed>')}", file=sys.stderr)
            else:
                detail = item.get("reason") or "no reason reported"
                print(f"      ✗ {item.get('project', '<unnamed>')}: {detail}", file=sys.stderr)
    elif "forgejo_publish" in outcome["phases_skipped"]:
        print("⏭  Forgejo publish skipped (opt in with --publish)", file=sys.stderr)


def handle_projects_list_command(args) -> None:
    """Handle the projects-list command."""
    try:
        manifest_arg = getattr(args, "manifest", None)
        target = Path(manifest_arg).expanduser() if manifest_arg else DEFAULT_MANIFEST_PATH

        manifest = None if args.refresh else load_manifest(target)
        if manifest is None:
            # Fall back to fresh scan
            manifest = discover_projects(roots=[Path.home()])
            # Best-effort cache write
            try:
                write_manifest(manifest, target)
            except OSError as e:
                logger.debug(f"projects-list: cache write failed: {e}")

        sys.stdout.write(_format_output(manifest, getattr(args, "output", "table")))
        if getattr(args, "output", "table") == "table":
            sys.stdout.write("\n")
    except Exception as e:
        handle_cli_error(e, "projects-list")


# ── Filter projects ─────────────────────────────────────────────────────


def filter_projects(
    projects: list[dict[str, Any]],
    *,
    includes: list[str] | None = None,
    excludes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Filter manifest projects by include/exclude regex patterns.

    Each pattern is matched (re.search) against project['name'] OR project['path'].
    Multi-include = OR (kept if any pattern matches). If no includes given, all
    projects pass the include stage. Multi-exclude = OR (dropped if any pattern
    matches). Excludes apply after includes.
    """
    inc_patterns = [re.compile(p) for p in (includes or [])]
    exc_patterns = [re.compile(p) for p in (excludes or [])]

    def _matches_any(project: dict[str, Any], patterns: list[re.Pattern[str]]) -> bool:
        name = project.get("name") or ""
        path = project.get("path") or ""
        return any(p.search(name) or p.search(path) for p in patterns)

    out: list[dict[str, Any]] = []
    for project in projects:
        if inc_patterns and not _matches_any(project, inc_patterns):
            continue
        if exc_patterns and _matches_any(project, exc_patterns):
            continue
        out.append(project)
    return out


# ── Cortex bulk-register ────────────────────────────────────────────────


CORTEX_REGISTER_PATH = "/v1/projects/register"
CORTEX_UNREGISTER_PATH = "/v1/projects/unregister"
CORTEX_ADMIN_PATH = "/v1/admin/projects"
CORTEX_USER_PROJECTS_PATH = "/v1/users/me/projects"


def _signed_in_org(cortex_url: str, bearer: str, timeout: float) -> str | None:
    """The org a credential is in, from /v1/users/me (the local server answers "local"); None when it cannot say."""
    try:
        from functools import partial

        from empirica.core.auth.cortex_oauth import _http_json, _whoami

        return _whoami(cortex_url, bearer, http=partial(_http_json, timeout=timeout)).get("org_id") or None
    except Exception:
        return None


def _org_refusal(reason: str) -> dict[str, Any]:
    """A register refused before anything was posted because of which team the sign-in belongs to (goal 898cfceb)."""
    return {"ok": False, "outcome": "org_mismatch", "reason": reason}


def _resolve_cortex_config(args, org_id: str | None = None) -> tuple[str | None, str | None]:
    """Return (cortex_url, bearer) by precedence (the bearer is an OAuth token; core carries no api_key, goal 739e47b2):

    1. CLI flags (`--cortex-url`, `--api-key`) — explicit per-invocation override (any bearer)
    2. Env var `CORTEX_REMOTE_URL` / `CORTEX_URL` for the url
    3. `cortex:` block in `~/.empirica/credentials.yaml` via the
       centralized CredentialsLoader (so users don't have to export
       env vars in every shell — mirrors the extension's chrome.storage
       save on the browser side)
    """
    arg_url = getattr(args, "cortex_url", None)
    arg_key = getattr(args, "api_key", None)
    if arg_url and arg_key:
        return arg_url.rstrip("/"), arg_key

    # Fall through to cortex_bearer (OAuth) so an
    # OAuth-only seat with the api_key retired still authenticates here. It
    # reads the same credentials.yaml/env the loader does, plus the OAuth token.
    try:
        from empirica.core.mesh_endpoint import mesh_bearer

        creds = {}
        if org_id:  # the sign-in for the practice being registered, not the working directory's (goal 898cfceb)
            from empirica.core.auth import cortex_bearer

            creds = dict(cortex_bearer(org_id=org_id))
        if not creds.get("url"):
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


def _post_project(
    cortex_url: str,
    path: str,
    payload: dict[str, Any],
    api_key: str,
    timeout: float,
) -> tuple[int, dict[str, Any] | None]:
    """POST one project payload to Cortex. Returns (status_code, response_body|None).

    Network errors raise. HTTP error responses are caught and returned as
    (status_code, body) so the caller can branch on 409/404/etc.
    """
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{cortex_url}{path}",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, (json.loads(raw) if raw else None)
            except json.JSONDecodeError:
                return resp.status, None
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode("utf-8")
            return e.code, annotate_unavailable(e.code, json.loads(err_body) if err_body else None)
        except (OSError, json.JSONDecodeError):
            return e.code, None


def _link_user_to_project(
    cortex_url: str,
    project_id: str,
    api_key: str,
    timeout: float,
) -> dict[str, Any]:
    """POST /v1/users/me/projects to add project_id to the caller's user.project_ids.

    Cortex's `/v1/projects/register` runs link_user_to_project implicitly on
    every call regardless of new-vs-existing (SHA 51da2d1, 2026-05-18). This
    explicit call is **defensive depth** — eliminates the implicit dependency
    so a future cortex change can't silently break the user-link path. Also
    covers the `--force-metadata-update` case where the user expects the link
    to be refreshed even on idempotent re-registers.

    Returns: {linked: bool, status: int, reason?: str}.
    Status semantics:
      - 200/201/204 → linked (newly or already present)
      - 409          → already-linked (treated as success)
      - else         → failure (non-fatal — register itself already succeeded)

    Closes prop_oqijggci4fctlejurnryhomccm (cortex AI, 2026-05-18).
    """
    payload = {"project_id": project_id}
    try:
        status, body = _post_project(
            cortex_url,
            CORTEX_USER_PROJECTS_PATH,
            payload,
            api_key,
            timeout,
        )
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"linked": False, "status": 0, "reason": f"network: {type(e).__name__}: {e}"}
    if status in (200, 201, 204, 409):
        return {"linked": True, "status": status}
    said = (
        body.get("error") if isinstance(body, dict) else None
    )  # Cortex's reason, e.g. "Project is in a different org"
    return {"linked": False, "status": status, "reason": f"http {status}" + (f": {said}" if said else "")}


def _join_on_owner_conflict(
    cortex_url: str, project_id: str, api_key: str, timeout: float, conflict: dict[str, Any]
) -> dict[str, Any]:
    """After an owner_conflict: explain it, and never join another member's copy (goal c4714d29, David 2026-12-01).

    Until 1.17.20 a member's seat joined the owner's project (goal 0869f94f). The ruling replaced that: every member owns
    their own copy of a team practice, so the clone carried another owner's id. In a repo marked shared, project-register
    mints and registers this clone's own copy; an unmarked repo is told how to become one, or how to fork a stray copy.
    The signature stays so both register paths keep one place to answer a conflict.
    """
    del cortex_url, api_key, timeout  # no call to Cortex: joining is no longer an answer
    return {
        **conflict,
        "hint": (
            f"project_id {project_id} belongs to another member. If this is a team practice, every member owns their "
            "own copy: mark the repo shared from your clone (`empirica setup-claude-code --shared-repo`), commit the "
            "change, then `empirica project-register` registers your copy. If it is a copy of someone else's practice, "
            "`empirica project-init --force --project-id <a new uuid>` gives it its own project_id (this forks it)."
        ),
    }


def _manifest_project_id(path) -> str | None:
    """``project_id`` from ``<path>/.empirica/project.yaml``, or None when there is no readable one."""
    if not path:
        return None
    from empirica.utils.yaml_cache import seat_project_id

    try:
        return seat_project_id(path)  # this clone's own copy in a shared repo (goal c4714d29)
    except (OSError, ValueError):
        return None


def _declared_provides_domains(path) -> list[str] | None:
    """What a practice declares it provides (roster roles, goal b15f79b9), or None when it declares nothing.

    ``provides_domains`` in ``.empirica/project.yaml`` first; else ``provides.domains`` of a ``module.yaml`` at the root or in
    ``.empirica/``. None means "say nothing", so Cortex keeps what it has; core never sends an empty list.
    """
    if not path:
        return None
    root = Path(path)
    try:
        import yaml

        data = yaml.safe_load((root / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
    except Exception:  # missing or unparseable: an unreadable file declares nothing
        data = {}
    declared = data.get("provides_domains") if isinstance(data, dict) else None
    if declared is not None:
        return _domain_list(declared)
    for candidate in (root / "module.yaml", root / ".empirica" / "module.yaml"):
        if not candidate.is_file():
            continue
        # Read the raw key, not the manifest model: the model defaults domains to [], and sending that for every module
        # that declares none wiped Cortex's stored list (1.17.18 sweep).
        try:
            manifest = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
        except Exception:
            return None
        block = manifest.get("empirica_module", manifest) if isinstance(manifest, dict) else {}
        provides = block.get("provides") if isinstance(block, dict) else None
        if isinstance(provides, dict) and "domains" in provides:
            return _domain_list(provides.get("domains"))
        return None
    return None


def _domain_list(value) -> list[str] | None:
    """A declared provides list; a single string is one domain (it was dropped without a word). None for an empty, null
    or malformed value: core never sends [], which would wipe the roles Cortex has stored (1.17.18 second pass)."""
    items = [value] if isinstance(value, str) else (value if isinstance(value, list) else [])
    domains = [str(d).strip() for d in items if str(d).strip()]
    return domains or None


def _provides_ack(body) -> dict[str, Any]:
    """Cortex's answer to a provides_domains declaration, when it gave one."""
    body = body if isinstance(body, dict) else {}
    return {k: body[k] for k in ("provides_domains_stored", "provides_domains_error") if k in body}


def _single_register_payload(
    project_id: str, name: str, repo_url: str | None, force_metadata_update: bool, provides_domains: list[str] | None
) -> dict[str, Any]:
    """The register body for one practice from ``project-register``."""
    payload: dict[str, Any] = {
        "project_id": project_id,  # ask cortex to adopt the local UUID
        "name": name,
        "display_name": name,
    }
    if repo_url:
        payload["repo_url"] = outgoing.remote(repo_url)
    if force_metadata_update:
        payload["force_metadata_update"] = True
    if provides_domains is not None:
        payload["provides_domains"] = provides_domains
    return payload


def _grant_credentials_snapshot(cortex_cfg: dict | None) -> dict[str, Any]:
    """What a daemon grant hands the extension: the Cortex URL only. The extension signs in with its own Cortex OAuth, and
    core carries no api_key (goal 739e47b2, David 2026-11-26)."""
    url = (cortex_cfg or {}).get("url")
    return {"cortex": {"url": url} if url else {}}


def _register_payload(project: dict[str, Any], force_metadata_update: bool) -> dict[str, Any]:
    """The register body for one practice from the bulk manifest."""
    payload: dict[str, Any] = {"name": project["name"]}
    own_id = project.get("project_id") or _manifest_project_id(project.get("path"))
    if own_id:
        # Register under the id the practice already uses, as the single path does: without it the server minted one, and
        # a later single register of the same practice met its own minted id as a 409 slug_taken (1.16.0 sweep).
        payload["project_id"] = own_id
    if project.get("repo_url"):
        payload["repo_url"] = outgoing.remote(project["repo_url"])
    if project.get("name"):
        payload["display_name"] = project["name"]
    if force_metadata_update:
        payload["force_metadata_update"] = True
    provides = _declared_provides_domains(project.get("path"))
    if provides is not None:
        payload["provides_domains"] = provides
    return payload


def _register_one_project(
    project: dict[str, Any],
    cortex_url: str,
    api_key: str,
    timeout: float,
    force_metadata_update: bool = False,
) -> dict[str, Any]:
    """Try to register a single project. Returns a per-project result dict.

    Result shape: {name, outcome: registered|skipped|failed, status, reason?, link?}

    When force_metadata_update=True, the request body carries
    `force_metadata_update: true` so the Cortex side (when supported)
    updates an existing row's name + display_name + repo_url from
    UUID-shaped placeholders to the real values from the local manifest.
    Without this flag, repeat POSTs return 409/already_exists and the
    stale row is preserved.

    Post-register, attempts an explicit POST /v1/users/me/projects to link
    the project to the caller's user.project_ids (defensive depth — see
    `_link_user_to_project` docstring). The link is best-effort; failure
    there does not flip the register outcome.
    """
    payload = _register_payload(project, force_metadata_update)

    # Try the public register path first; fall back to admin on 404/405
    register_result: dict[str, Any] | None = None
    project_id: str | None = None
    for path in (CORTEX_REGISTER_PATH, CORTEX_ADMIN_PATH):
        try:
            status, body = _post_project(cortex_url, path, payload, api_key, timeout)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            return {
                "name": project["name"],
                "outcome": "failed",
                "status": 0,
                "reason": f"network: {type(e).__name__}: {e}",
            }

        if status in (200, 201):
            if isinstance(body, dict):
                project_id = body.get("project_id") or body.get("id")
            register_result = {
                "name": project["name"],
                "outcome": "registered",
                "status": status,
                "project_id": project_id,
                **_provides_ack(body),
            }
            break
        if status == 409 and _is_near_duplicate(body):
            register_result = {
                "name": project["name"],
                "outcome": "failed",
                "status": 409,
                "reason": f"near_duplicate_name: close to {', '.join(_near_names(body)) or 'a name you hold'}; "
                "fix the name, or register it alone with `empirica project-register --confirm-near-name`",
            }
            break
        if status == 409 and "slug_taken" in str(body or ""):
            # Another project holds the slug: a collision, not this project already registered. The single register
            # path learned this (cortex D2); bulk and sync still reported it as skipped/already_exists (1.15.0 sweep, T4).
            register_result = {
                "name": project["name"],
                "outcome": "failed",
                "status": 409,
                "reason": "slug_taken: another project already holds this name on cortex; rename the practice, then register",
                **_slug_taken_details(body),
            }
            break
        if status == 409:
            if isinstance(body, dict):
                project_id = body.get("project_id") or body.get("id")
            register_result = {
                "name": project["name"],
                "outcome": "skipped",
                "status": 409,
                "reason": "already_exists",
                "project_id": project_id,
                **_provides_ack(body),
            }
            break
        if status in (404, 405) and path == CORTEX_REGISTER_PATH:
            continue  # try admin path
        if _is_owner_conflict(status, body):
            # Another owner's project_id: never joined (goal c4714d29); the answer says how to register one's own copy.
            # The defensive user-link below is not run.
            conflict = {
                "name": project["name"],
                "outcome": "owner_conflict",
                "status": status,
                "reason": _owner_conflict_message(body) or "project_id already registered to a different owner",
                "hint": _OWNER_CONFLICT_HINT,
            }
            own_id = payload.get("project_id")
            return _join_on_owner_conflict(cortex_url, own_id, api_key, timeout, conflict) if own_id else conflict
        return {
            "name": project["name"],
            "outcome": "failed",
            "status": status,
            "reason": f"http {status}",
        }

    if register_result is None:
        return {"name": project["name"], "outcome": "failed", "status": 0, "reason": "exhausted endpoints"}

    # Defensive user-link (closes prop_oqijggci4fctlejurnryhomccm). Best-effort —
    # register itself already succeeded; a link failure does NOT flip the
    # outcome. Surfaced under `link` so callers can surface stragglers.
    if project_id:
        register_result["link"] = _link_user_to_project(
            cortex_url,
            project_id,
            api_key,
            timeout,
        )
    else:
        register_result["link"] = {
            "linked": False,
            "status": 0,
            "reason": "no project_id in register response",
        }
    return register_result


def _load_projects_for_register(manifest_arg: str | None, from_discovered: bool) -> list[dict[str, Any]] | None:
    """Source projects for bulk-register.

    Default: read the user's curated `~/.empirica/registry.yaml` (the same
    file the daemon uses to decide which projects to serve). If the user
    has run `empirica projects-discover --register` they have a curated
    set; that IS the answer.

    `--from-discovered` (or explicit `--from <path>`): use the raw scanner
    output `~/.empirica/discovered_projects.yaml` instead — for the "I
    want to register everything I have, no curation" workflow.

    Returns a normalized list of {name, path, repo_url} dicts or None if
    no source was findable.
    """
    if manifest_arg:
        target = Path(manifest_arg).expanduser()
        manifest = load_manifest(target)
        if manifest is None:
            print(f"⚠ Manifest not found at {target}.", file=sys.stderr)
            return None
        return manifest.get("projects", [])

    if from_discovered:
        target = DEFAULT_MANIFEST_PATH
        manifest = load_manifest(target)
        if manifest is None:
            print(
                f"⚠ No manifest at {target} — running projects-discover now.",
                file=sys.stderr,
            )
            manifest = discover_projects(roots=[Path.home()])
        return manifest.get("projects", [])

    # Default: source from the curated registry.yaml
    from empirica.api.registry import DEFAULT_REGISTRY_PATH, load_registry

    registry = load_registry()
    if not registry.get("projects"):
        print(
            f"⚠ No projects in {DEFAULT_REGISTRY_PATH}.\n"
            f"  Either run `empirica projects-discover --register` to populate it,\n"
            f"  or pass --from-discovered to source from the full filesystem scan.",
            file=sys.stderr,
        )
        return None
    # Normalize registry shape → bulk-register payload shape
    return [
        {
            "name": entry.get("slug") or entry.get("name") or "",
            "path": entry.get("path", ""),
            "repo_url": entry.get("repo_url"),
        }
        for entry in registry["projects"]
        if entry.get("slug") or entry.get("name")
    ]


# ── projects-unregister ─────────────────────────────────────────────────


def _resolve_project_id_from_yaml() -> str | None:
    """Walk up from cwd looking for `.empirica/project.yaml` and return its
    `project_id` field, or None if not found / not readable."""
    try:
        from empirica.utils.yaml_cache import _practice_root, seat_project_id

        # Never past a nested repo's root: unregister (and --purge) must not reach the enclosing practice. In a shared
        # repo, this clone's own copy (goal c4714d29).
        root = _practice_root(Path.cwd())
        return seat_project_id(root) if root else None
    except Exception as e:
        logger.debug(f"project.yaml resolution failed: {e}")
    return None


def _classify_unregister_outcome(
    status: int,
    purge: bool,
) -> tuple[bool, str]:
    """Map cortex /v1/projects/unregister status code → (ok, outcome)."""
    if status in (200, 201, 204):
        return True, ("purged" if purge else "archived")
    if status == 404:
        return False, "not_found"
    if status == 409:
        return True, "already_archived"  # idempotent — already in target state
    return False, "error"


def _local_project_ids(raw: str | None) -> list[str]:
    return [i.strip() for i in (raw or "").split(",") if i.strip()]


#: (table, SQL condition on that table, parameters per project id) for every SQL table that carries a project id.
_LOCAL_REFERENCE_TABLES: tuple[tuple[str, str, int], ...] = (
    # entity_memberships counts BOTH directions: a project can be the member or the group.
    (
        "entity_memberships",
        "(entity_type = 'project' AND entity_id = ?) OR (group_type = 'project' AND group_id = ?)",
        2,
    ),
    ("entity_artifacts", "entity_type = 'project' AND entity_id = ?", 1),
    ("instance_bindings", "project_id = ?", 1),
    # An active session only: a closed one is history, not a use (goal 119e2972; workspace deleted two closed rows by hand).
    ("global_sessions", "status = 'active' AND (origin_project_id = ? OR current_project_id = ?)", 2),
    ("engagements", "project_id = ?", 1),
)


def _local_sql_references(conn, project_id: str) -> dict[str, int | None]:
    """Counts per table. A table that does not exist on this schema cannot hold a reference (0); any OTHER failure to ask is
    None, which the caller treats as unknown, never as zero."""
    counts: dict[str, int | None] = {}
    for table, condition, arity in _LOCAL_REFERENCE_TABLES:
        try:
            row = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}", (project_id,) * arity).fetchone()
            counts[table] = row[0] if row else 0
        except Exception as e:
            counts[table] = 0 if "no such table" in str(e) else None
    return counts


def _local_reference_counts(conn, repo, project_id: str) -> dict[str, Any]:
    """Everything that still points at a project: the SQL tables above AND its Qdrant collections.

    Removing a registry row while its collections stay is how orphaned collections are minted
    (WorkspaceDBRepository.project_references says so; the first version of this verb asked only two SQL tables and the first real
    run left 74 collections and 46 session rows behind). Qdrant unreachable is ``None``: unknown is not zero.
    """
    refs: dict[str, Any] = dict(_local_sql_references(conn, project_id))
    refs["qdrant_collections"] = repo.project_references(project_id).get("qdrant_collections")
    return refs


def _is_referenced(refs: dict[str, Any]) -> bool:
    return any((v or 0) > 0 if isinstance(v, int) else bool(v) for v in refs.values() if v is not None)


def _is_unknown(refs: dict[str, Any]) -> bool:
    return any(v is None for v in refs.values())


def _local_unregister_plan(conn, repo, ids: list[str], registry: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every store on this machine that names each id: global_projects, its entity_registry mirror, and registry.yaml.

    An entry only in registry.yaml was ``not_found`` before goal 2cef87f4, so removing one stale test entry took a hand edit.
    """
    rows, referenced, unknown, not_found = [], [], [], []
    for pid in ids:
        project = conn.execute("SELECT * FROM global_projects WHERE id = ?", (pid,)).fetchone()
        mirror = conn.execute(
            "SELECT * FROM entity_registry WHERE entity_type = 'project' AND entity_id = ?", (pid,)
        ).fetchone()
        entries = [
            e for e in (registry or {}).get("projects", []) if isinstance(e, dict) and e.get("project_id") == pid
        ]
        entry = (
            entries[0] if entries else None
        )  # the name and path shown; every entry with the id is removed and kept below
        if project is None and mirror is None and entry is None:
            not_found.append(pid)
            continue
        path = project["trajectory_path"] if project is not None else (entry or {}).get("path")
        refs = _local_reference_counts(conn, repo, pid)
        rows.append(
            {
                "id": pid,
                "name": (
                    project["name"]
                    if project is not None
                    else (mirror["display_name"] if mirror is not None else entry.get("name") or entry.get("slug"))
                ),
                "trajectory_path": path,
                "exists_on_disk": bool(path) and Path(path).exists(),
                "in_global_projects": project is not None,
                "in_entity_registry": mirror is not None,
                "in_registry_yaml": entry is not None,
                "references": refs,
                "snapshot": {
                    "global_projects": dict(project) if project is not None else None,
                    "entity_registry": dict(mirror) if mirror is not None else None,
                    "registry_yaml": [dict(e) for e in entries] or None,
                },
            }
        )
        if _is_unknown(refs):
            unknown.append(
                {
                    "id": pid,
                    **{k: v for k, v in refs.items() if v is None},
                    "reason": "a reference store could not be asked",
                }
            )
        if _is_referenced(refs):
            referenced.append({"id": pid, **refs})
    return {"rows": rows, "referenced": referenced, "unknown": unknown, "not_found": not_found}


def _local_unregister_apply(
    conn, rows: list[dict[str, Any]], actor: str, registry: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Delete every row's global_projects entry, its entity_registry mirror and its registry.yaml entry, with one audit row
    each. The SQL is ONE transaction; registry.yaml is written (atomically) just before the commit and put back if the commit
    fails, so the three stores move together."""
    import shutil as _shutil
    import time as _time

    from empirica.api import registry as _registry_mod
    from empirica.api.registry import save_registry

    drop = {r["id"] for r in rows if r.get("in_registry_yaml")}
    fresh: dict[str, Any] | None = None
    backup: Path | None = None
    wrote_registry = False
    conn.execute("BEGIN IMMEDIATE")
    try:
        # The plan checked references BEFORE this write lock was taken; re-read the SQL ones now so a link added in between
        # aborts the whole batch instead of being deleted under.
        for row in rows:
            late = {k: v for k, v in _local_sql_references(conn, row["id"]).items() if v is None or v > 0}
            if late:
                raise RuntimeError(f"{row['id']} gained references while the plan was being applied: {late}")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS registry_audit ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT, action TEXT NOT NULL, "
            "entity_type TEXT, entity_id TEXT, snapshot TEXT)"
        )
        for row in rows:
            conn.execute(
                "INSERT INTO registry_audit (at, actor, action, entity_type, entity_id, snapshot) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    _time.time(),
                    actor,
                    "projects-unregister --local",
                    "project",
                    row["id"],
                    json.dumps(row["snapshot"], default=str),
                ),
            )
            conn.execute("DELETE FROM global_projects WHERE id = ?", (row["id"],))
            conn.execute("DELETE FROM entity_registry WHERE entity_type = 'project' AND entity_id = ?", (row["id"],))
        if drop:
            # Re-read now, not the copy the plan loaded seconds ago (before the network reference checks): an entry another
            # writer added in between is kept. A copy of the file is kept beside it before the write.
            fresh = _registry_mod.load_registry(auto_dedupe=False)
            if registry and registry.get("projects") and not fresh.get("projects"):
                # load_registry answers an unreadable file with an empty one; writing that back would erase every entry
                raise RuntimeError("registry.yaml could not be re-read just before the write; nothing removed")
            path = Path(_registry_mod.DEFAULT_REGISTRY_PATH)
            if path.exists():
                stamp = f"{_time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"  # two runs in one second keep both copies
                backup = path.with_name(f"{path.name}.bak-unregister-{stamp}")
                _shutil.copy2(path, backup)
            kept = [e for e in fresh.get("projects", []) if not (isinstance(e, dict) and e.get("project_id") in drop)]
            save_registry({**fresh, "projects": kept})
            wrote_registry = True
        conn.commit()
    except Exception as e:
        conn.rollback()
        if wrote_registry and fresh is not None:
            try:
                save_registry(fresh)
            except Exception as restore_error:
                raise RuntimeError(
                    f"{e}; the database was rolled back but registry.yaml could NOT be put back ({restore_error}); "
                    f"its entries before this run are in {backup}"
                ) from e
        raise
    return {"registry_backup": str(backup) if backup else None}


def _emit_local_unregister(result: dict[str, Any], code: int, output_format: str, apply: bool) -> int:
    """Print one --local result (json or human) and return its exit code."""
    if output_format == "json":
        print(json.dumps(result, indent=2, default=str))
    elif result.get("ok") or result.get("applied"):  # applied: the local part is done, whatever Cortex answered
        verb = "Removed" if result.get("applied") else "Would remove"
        print(f"{verb} {len(result['rows'])} local project row(s)" + ("" if apply else " (preview; --apply to remove)"))
        for r in result["rows"]:
            print(
                f"   {r['id']}  {r['name']}  {r['trajectory_path']}  on_disk={r['exists_on_disk']}"
                f"  registry.yaml={r.get('in_registry_yaml', False)}"
            )
        if "cortex" in result:
            print(f"   cortex: {result['cortex']}")
        for note in result.get("notes") or []:
            print(f"⚠️  {note}", file=sys.stderr)
        if result.get("warning"):
            print(f"⚠️  {result['warning']}", file=sys.stderr)
    else:
        print(f"❌ {result.get('error', 'refused')}", file=sys.stderr)
        for r in result.get("referenced", []):
            print(f"   referenced: {r}", file=sys.stderr)
        for r in result.get("unknown", []):
            print(f"   unknown (not treated as zero): {r}", file=sys.stderr)
        for pid in result.get("not_found", []):
            print(f"   not found: {pid}", file=sys.stderr)
    return code


def _local_unregister(args, output_format: str) -> int:
    """`projects-unregister --local`: remove project rows from THIS machine's workspace registry. Preview unless --apply."""
    ids = _local_project_ids(getattr(args, "project_id", None))
    apply = bool(getattr(args, "apply", False))

    def emit(result: dict[str, Any], code: int) -> int:
        return _emit_local_unregister(result, code, output_format, apply)

    if not ids:
        return emit(
            {"ok": False, "error": "--local needs --project-id <uuid>[,<uuid>...]; it never guesses a project"}, 2
        )
    if getattr(args, "purge", False) or getattr(args, "slug", None):
        return emit(
            {"ok": False, "error": "--local removes LOCAL registry rows and does not combine with --purge/--slug"}, 2
        )

    from empirica.api.registry import load_registry
    from empirica.data.repositories.workspace_db import WorkspaceDBRepository

    registry = load_registry(auto_dedupe=False)
    with WorkspaceDBRepository.open() as repo:
        plan = _local_unregister_plan(repo.conn, repo, ids, registry)
        public_rows = [{k: v for k, v in r.items() if k != "snapshot"} for r in plan["rows"]]
        if plan["referenced"] or plan["unknown"] or plan["not_found"]:
            return emit(
                {
                    "ok": False,
                    "error": "refused: the whole batch is held back so nothing half-applies",
                    "referenced": plan["referenced"],
                    "unknown": plan["unknown"],
                    "not_found": plan["not_found"],
                    "rows": public_rows,
                    "applied": False,
                },
                1,
            )
        if not apply:
            return emit({"ok": True, "applied": False, "rows": public_rows, "removed": 0}, 0)
        try:
            actor = os.environ.get("EMPIRICA_AI_ID") or os.environ.get("USER") or "unknown"
            applied = _local_unregister_apply(repo.conn, plan["rows"], actor, registry)
        except Exception as e:
            return emit(
                {"ok": False, "error": f"rolled back, nothing removed: {e}", "rows": public_rows, "applied": False}, 1
            )
    cortex, cortex_failed = _local_unregister_on_cortex(args, plan["rows"])
    result = {
        "ok": not cortex_failed,  # the whole command; applied says the local part is done
        "applied": True,
        "rows": public_rows,
        "removed": len(plan["rows"]),
        "cortex": cortex,
        "registry_backup": applied.get("registry_backup"),
    }
    notes = _cortex_notes(cortex)
    if notes:
        result["notes"] = notes
    if cortex_failed:
        result["warning"] = (
            "removed locally; archiving on Cortex failed for "
            + ", ".join(cortex_failed)
            + ". Re-run `empirica projects-unregister --project-id <id>` (without --local) to archive there."
        )
    return emit(result, 1 if cortex_failed else 0)


def _practice_org_id(trajectory_path: str | None) -> str | None:
    """The org_id in the practice's own .empirica/project.yaml, when its folder still exists (else None: this sign-in)."""
    if not trajectory_path:
        return None
    base = Path(trajectory_path)
    candidates = [base / "project.yaml"] if base.name == ".empirica" else [base / ".empirica" / "project.yaml"]
    for candidate in candidates:
        try:
            data = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        org = data.get("org_id") if isinstance(data, dict) else None
        return str(org) if org else None
    return None


def _local_unregister_on_cortex(args, rows: list[dict[str, Any]]) -> tuple[Any, list[str]]:
    """After a local removal, soft-archive the same projects on Cortex when this machine is signed in (David 2026-11-26).

    Soft only (``purge: False``): reversible on Cortex. A project Cortex never had (404) is reported, not failed. Returns
    (per-id outcomes or a reason it did not run, ids that failed); a failure is loud (exit 1), never silent.
    """
    if getattr(args, "no_cortex", False):
        return "skipped (--no-cortex)", []
    timeout = float(getattr(args, "timeout", 10.0) or 10.0)
    outcomes: dict[str, Any] = {}
    failed: list[str] = []
    signed_in_any = False
    for row in rows:
        pid = row["id"]
        # The practice's own org's sign-in, as project-register uses (1.17.20 sweep): another team's project archived under
        # this folder's sign-in could answer 404 and read as not_on_cortex while it stays live on its own team's Cortex.
        org_id = _practice_org_id(row.get("trajectory_path"))
        url, bearer = _resolve_cortex_config(args, org_id=org_id)
        if not url or not bearer:
            outcomes[pid] = {"outcome": "not signed in", "org_id": org_id}
            continue
        signed_in_any = True
        try:
            status, _body = _post_project(
                url, CORTEX_UNREGISTER_PATH, {"project_id": pid, "purge": False}, bearer, timeout
            )
        except Exception as e:  # network: the local part is done, so say exactly what is left
            outcomes[pid] = {"outcome": "error", "error": str(e)}
            failed.append(pid)
            continue
        ok, outcome = _classify_unregister_outcome(status, False)
        if outcome == "not_found":
            # Only a known org's sign-in can say Cortex never had it; with the folder gone this machine's sign-in was asked,
            # and another team's project answers 404 too (1.17.20 second pass).
            ok, outcome = True, ("not_on_cortex" if org_id else "not_found_for_this_sign_in")
        outcomes[pid] = {"outcome": outcome, "status_code": status, **({"org_id": org_id} if org_id else {})}
        if not ok:
            failed.append(pid)
    if not signed_in_any and not any(o.get("org_id") for o in outcomes.values()):
        return "not signed in: local only", []
    # Some practice named an org this machine is not signed in to: keep the per-id outcomes so the notes name them.
    return outcomes, failed


def _cortex_notes(cortex: Any) -> list[str]:
    """What a person must still do on Cortex after a local removal that did not fail: ids no sign-in could archive, and ids
    only this machine's sign-in was asked about."""
    if not isinstance(cortex, dict):
        return []
    notes = []
    unsigned = [pid for pid, o in cortex.items() if o.get("outcome") == "not signed in"]
    if unsigned:
        notes.append(
            "not archived on Cortex (no sign-in for their org): "
            + ", ".join(unsigned)
            + "; sign in to that org and run "
            "`empirica projects-unregister --project-id <id>`"
        )
    unknown = [pid for pid, o in cortex.items() if o.get("outcome") == "not_found_for_this_sign_in"]
    if unknown:
        notes.append(
            "Cortex knows nothing of " + ", ".join(unknown) + " under this machine's sign-in; their own org is unknown "
            "(no folder, or no org_id in its project.yaml), so it was not asked"
        )
    return notes


def handle_projects_unregister_command(args) -> int | None:
    """Unregister a project from Cortex (soft archive by default, --purge to hard-delete).

    Soft archive (default):
      - Sets `projects.is_archived=true` and `archived_at=now()` on cortex.
      - Removes the project_id from caller's `users.project_ids` (no longer
        surfaces in roster or /threads projections).
      - Preserves rows: proposals, historical records, artifact history — all stay
        readable for audit.

    Hard purge (--purge):
      - DELETEs the project row from `projects`.
      - Cascade-deletes proposals, historical records and artifacts owned by the project.
      - Irreversible. Requires --confirm to actually execute.

    Project resolution (precedence):
      1. --project-id <uuid>
      2. --slug <slug>      (resolves against current user's projects)
      3. .empirica/project.yaml `project_id` (when run from a project tree)
    """
    try:
        if getattr(args, "local", False) or getattr(args, "apply", False) or getattr(args, "no_cortex", False):
            if not getattr(args, "local", False):
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "error": "--apply and --no-cortex belong to --local; the cortex path archives/purges via "
                            "--purge --confirm",
                        }
                    )
                )
                sys.exit(2)
            return _local_unregister(args, getattr(args, "output", "human")) or 0
        project_id = getattr(args, "project_id", None)
        slug = getattr(args, "slug", None)
        purge = bool(getattr(args, "purge", False))
        confirm = bool(getattr(args, "confirm", False))
        output_format = getattr(args, "output", "human")
        timeout = float(getattr(args, "timeout", 10.0))

        # Resolve project_id from .empirica/project.yaml when neither
        # --project-id nor --slug was supplied. Slug → handled by cortex.
        if not project_id and not slug:
            project_id = _resolve_project_id_from_yaml()

        if not project_id and not slug:
            print(
                "Error: project not identified. Pass --project-id <uuid> or "
                "--slug <slug>, or run from inside a project tree with "
                ".empirica/project.yaml.",
                file=sys.stderr,
            )
            sys.exit(2)

        if purge and not confirm:
            print(
                "Error: --purge is irreversible and requires --confirm. "
                "Re-run with --confirm to hard-delete the project row + "
                "cascade artifacts. Without --purge the default is a soft "
                "archive (reversible).",
                file=sys.stderr,
            )
            sys.exit(2)

        cortex_url, api_key = _resolve_cortex_config(args)
        if not cortex_url or not api_key:
            print(
                "Error: no Cortex sign-in on this machine. Run `empirica auth login` (or pass --cortex-url and "
                "--api-key with a bearer).",
                file=sys.stderr,
            )
            sys.exit(2)

        payload: dict[str, Any] = {"purge": purge}
        if project_id:
            payload["project_id"] = project_id
        if slug:
            payload["slug"] = slug

        status, body = _post_project(
            cortex_url,
            CORTEX_UNREGISTER_PATH,
            payload,
            api_key,
            timeout,
        )

        ok, outcome = _classify_unregister_outcome(status, purge)

        result = {
            "ok": ok,
            "outcome": outcome,
            "status_code": status,
            "project_id": project_id,
            "slug": slug,
            "purge": purge,
            "reason": (body or {}).get("reason") if body else None,
        }

        if output_format == "json":
            print(json.dumps(result, indent=2, default=str))
        else:
            verb = "Purged" if purge else "Archived"
            if ok:
                ident = project_id or slug or "?"
                print(f"✅ {verb} project {ident} on cortex (status={status})")
            else:
                print(f"❌ Unregister failed: {outcome} (status={status})", file=sys.stderr)
                if body and body.get("reason"):
                    print(f"   {body['reason']}", file=sys.stderr)

        if not ok:
            sys.exit(1)
    except Exception as e:
        handle_cli_error(e, "projects-unregister")


# ── V1.5: single-project register (atomic discover-one + dual-write + cortex POST) ──


def _project_register_error(message: str, hint: str, output_format: str) -> int:
    """Emit an actionable error for project-register. Returns the exit code."""
    if output_format == "json":
        print(json.dumps({"ok": False, "error": message, "hint": hint}, indent=2))
    else:
        print(f"❌ {message}", file=sys.stderr)
        print(f"   {hint}", file=sys.stderr)
    return 1


def _cortex_canonical_project_id(project_path, cortex_outcome):
    """Cortex's AUTHORITATIVE canonical project id for this project.

    Prefer ``GET /v1/projects/by-slug`` (the id roster / practice-context /
    blob-upload all validate against). Fall back to the register-POST response
    only when by-slug can't resolve.

    Why not the register response directly: the register endpoint can report a
    stale ``already_registered`` id that DISAGREES with tenants.db / roster —
    web hit exactly this (register said 258aa934 / diverged:false, while
    roster + blob-upload only know dc6298e2). Trusting the register flag made
    --reconcile decline to rekey while the media upload kept failing. by-slug is
    the surface that matters, so it's the truth the reconcile must target.
    """
    try:
        from pathlib import Path

        import yaml

        from empirica.core.identity_migration import _make_cortex_slug_resolver

        cfg = {}
        pj = Path(project_path) / ".empirica" / "project.yaml"
        if pj.exists():
            cfg = yaml.safe_load(pj.read_text(encoding="utf-8")) or {}
        slug = cfg.get("slug") or cfg.get("name") or Path(project_path).name
        canonical = _make_cortex_slug_resolver()(slug, None)
        if canonical:
            return canonical
    except Exception:
        pass
    return cortex_outcome.get("project_id")


def _reconcile_identity_if_diverged(args, project_path, local_id, cortex_outcome, output_format):
    """After register, detect local ≠ cortex-canonical project UUID.

    Cortex is authority (David's directive): the canonical id comes from
    ``GET /v1/projects/by-slug`` (roster/practice-context), NOT the register
    response — the register endpoint can report a stale id that disagrees with
    the surface blob-upload validates against (web's 258aa934 vs dc6298e2). If
    the canonical differs from the local id, the identity has diverged (the root
    cause of web's media blocker). Warn ALWAYS (closes the silent gap); with
    --reconcile, rekey every local store to the canonical id.

    Returns a divergence dict for the result payload, or None when aligned.
    """
    cortex_id = _cortex_canonical_project_id(project_path, cortex_outcome)
    if not cortex_id or cortex_id == local_id or cortex_outcome.get("outcome") == "owner_conflict":
        return None
    info: dict[str, Any] = {"local_id": local_id, "cortex_id": cortex_id, "reconciled": False}
    from empirica.utils.yaml_cache import is_shared_repo, load_yaml_cached

    if getattr(args, "reconcile", False) and is_shared_repo(
        load_yaml_cached(Path(project_path) / ".empirica" / "project.yaml")
    ):
        # In a shared practice every copy shares the slug, so a by-slug answer can be another member's; project-register's
        # claim settles this clone's copy with Cortex instead (goal c4714d29).
        info["blocked"] = "shared_practice"
        if output_format != "json":
            print("   ⛔ --reconcile is not used in a shared practice: `empirica project-register` settles your copy.")
        return info
    if getattr(args, "reconcile", False):
        # Guard: reconcile rekeys the live session's OWN rows (sessions.db) while
        # the running process still holds the old project_id in memory — running
        # it mid-transaction strands the session against its own rekeyed data.
        # Refuse when a transaction is open unless --force.
        if not getattr(args, "force", False):
            try:
                from empirica.utils.session_resolver import InstanceResolver as _R

                tx = _R.transaction_read()
            except Exception:
                tx = None
            if tx and tx.get("status") == "open":
                info["blocked"] = "open_transaction"
                if output_format != "json":
                    print(
                        "   ⛔ --reconcile blocked: an open transaction is active. Reconcile "
                        "rekeys the live session's own rows — POSTFLIGHT/close the session first, "
                        "or re-run with --force."
                    )
                return info

        from empirica.core.identity_migration import reconcile_project_identity

        try:
            rep = reconcile_project_identity(project_path, local_id, cortex_id)
        except ValueError as e:  # project.yaml cannot record this clone's own id; nothing was re-keyed
            info["blocked"] = "seat_unrecorded"
            info["reason"] = str(e)
            if output_format != "json":
                print(f"   ⛔ --reconcile blocked: {e}")
            return info
        info["reconciled"] = bool(rep.get("reconciled"))
        info["report"] = rep
        if output_format != "json":
            print(
                f"   🔧 Identity reconciled: local {local_id[:8]}… → cortex {cortex_id[:8]}… (all local stores rekeyed)"
            )
            # NOT `rebuild --qdrant`, which this said until 2026-09-06. That
            # walks every project in workspace.db and, before the drop-set fix,
            # emptied seven collections nothing refills. It also force-imports
            # git notes into SQLite first, reverting the rekey that just ran.
            #
            # `project-embed` re-embeds THIS project under the new id. Say what
            # it does not cover, because the old-id collections do not move and
            # nothing else is going to mention them.
            print("   ⚠ Run 'empirica project-embed' to populate Qdrant under the new id.")
            print("     It re-embeds docs, memory, eidetic facts, decisions and assumptions under the new id;")
            print("     'empirica goals-search --sync' re-embeds goals. Collections under the OLD id are NOT moved,")
            print(
                "     and episodic, epistemics and calibration have no re-embed path — list them before deleting anything:"
            )
            print(f"       empirica qdrant-status | grep {local_id[:8]}")
    else:
        if output_format != "json":
            print(f"   ⚠ IDENTITY DIVERGENCE: local {local_id[:8]}… ≠ cortex-canonical {cortex_id[:8]}…")
            print("   → Run 'empirica project-register --reconcile' to converge local stores to the cortex id.")
    return info


def handle_project_register_command(args) -> None:
    """V1.5 single-project register — atomic discover-one + register-one.

    Replaces the brittle chain of ``projects-discover --register NAME &&
    projects-bulk-register --include NAME`` with one verb optimised for the
    AI-as-CLI-user / copy-prompt UX (extension's prop_apevka5iwj Discover/Register
    surface design depends on this).

    Sequence (local-first atomic):
      1. Resolve PATH (default: cwd). Require ``.empirica/project.yaml``.
      2. Read project.yaml. project_id must be present; if absent, point the
         user at ``empirica project-init`` (V1.5 doesn't mint — separation of
         concerns).
      3. Dual-write workspace.db via ``_register_in_workspace_db`` (T1 pattern:
         both global_projects AND entity_registry get the same UUID).
      4. Upsert ``~/.empirica/registry.yaml`` via ``api/registry.upsert_project``.
      5. POST to cortex /v1/projects/register with the local project_id in the
         payload so the (planned) adopt-local-UUID slice reconciles back to
         the canonical UUID. On cortex 5xx the local writes stay; the user
         can re-run safely.

    Exit codes:
      0 — local + cortex both shipped
      1 — local writes failed (nothing got written) OR config error
      2 — local writes shipped, cortex POST failed (re-runnable)
    """
    output_format = getattr(args, "output", "human")
    no_cortex = getattr(args, "no_cortex", False)
    skip_link = getattr(args, "skip_user_link", False)
    timeout = float(getattr(args, "timeout", 10.0))
    force_metadata_update = getattr(args, "force_metadata_update", False)

    try:
        # 1. Resolve path
        raw_path = getattr(args, "path", None) or "."
        project_path = Path(raw_path).resolve()
        project_yaml_path = project_path / ".empirica" / "project.yaml"

        if not project_path.exists():
            sys.exit(
                _project_register_error(
                    f"Path does not exist: {project_path}",
                    "Pass a path to a directory containing .empirica/project.yaml",
                    output_format,
                )
            )
        if not project_yaml_path.exists():
            sys.exit(
                _project_register_error(
                    f"No .empirica/project.yaml at {project_path}",
                    f"Run 'empirica project-init' in {project_path} first.",
                    output_format,
                )
            )

        # 2. Read project.yaml
        try:
            project_yaml = yaml.safe_load(project_yaml_path.read_text(encoding="utf-8")) or {}
            if isinstance(project_yaml, dict):
                from empirica.utils.yaml_cache import with_person_overlay

                # This clone's own copy in a shared repo (goal c4714d29).
                project_yaml = with_person_overlay(project_yaml, project_yaml_path.parent)
        except (OSError, yaml.YAMLError) as e:
            sys.exit(
                _project_register_error(
                    f"Could not read {project_yaml_path}: {e}",
                    "Check file permissions and YAML syntax.",
                    output_format,
                )
            )

        project_id, own_copy = _register_project_id(args, project_yaml, project_yaml_path, project_path, output_format)

        name = project_yaml.get("display_name") or project_yaml.get("name") or project_path.name
        description = project_yaml.get("description") or ""
        project_type = project_yaml.get("type") or None  # unclassified stays unclassified
        repo_url = project_yaml.get("repository") or _git_remote_for_path(project_path)

        # 3. Dual-write workspace.db (global_projects + entity_registry)
        from .workspace_init import _register_in_workspace_db

        ws_ok = _register_in_workspace_db(
            project_id=project_id,
            name=name,
            trajectory_path=str(project_path / ".empirica"),
            description=description,
            git_remote_url=repo_url,
            project_type=project_type,
        )
        if not ws_ok:
            from .workspace_init import _is_ephemeral_registration

            # `_register_in_workspace_db` answers False both for a failed write and for a throwaway path it declines on
            # purpose. Telling them apart here keeps the second from being reported as a permissions problem.
            if _is_ephemeral_registration(str(project_path / ".empirica"), Path.home()):
                sys.exit(
                    _project_register_error(
                        f"Refused on purpose: {project_path} is inside a temporary directory",
                        "Registering it would add a throwaway project to the real registry. "
                        "Set EMPIRICA_REGISTER_EPHEMERAL=1 to register it deliberately.",
                        output_format,
                    )
                )
            sys.exit(
                _project_register_error(
                    "Failed to write workspace.db",
                    "Check ~/.empirica/workspace/workspace.db permissions and disk space.",
                    output_format,
                )
            )

        # 4. Upsert registry.yaml
        from empirica.api.registry import (
            dedupe_registry,
            load_registry,
            save_registry,
            upsert_project,
        )

        registry = load_registry()
        upsert_project(
            registry,
            project_id=project_id,
            slug=project_yaml.get("slug") or name,
            name=name,
            path=str(project_path),
            repo_url=repo_url,
        )
        # Reconcile a same-path slug/clone twin before persisting (path-unique).
        registry, _ = dedupe_registry(registry)
        save_registry(registry)

        local_summary = {
            "project_id": project_id,
            "name": name,
            "path": str(project_path),
            "workspace_db": True,
            "registry_yaml": True,
        }

        # 5. Cortex POST (unless --no-cortex)
        cortex_outcome = _project_register_cortex_step(
            args,
            project_id=project_id,
            name=name,
            repo_url=repo_url,
            no_cortex=no_cortex,
            skip_link=skip_link,
            force_metadata_update=force_metadata_update,
            timeout=timeout,
            org_id=project_yaml.get("org_id") or None,
            provides_domains=_declared_provides_domains(project_path),
        )

        # 5a. In a shared clone, move its own earlier work to its copy, only once Cortex has just named that copy under
        # this sign-in (finishes a claim that stopped midway; a no-op otherwise) (goal c4714d29).
        if cortex_outcome.get("status") in (200, 201) and cortex_outcome.get("named_id") == project_id:
            _settle_own_work(project_path)

        # 5b. Identity reconcile — converge local stores to the cortex-canonical
        # UUID when they've diverged (airtight local↔cortex identity).
        divergence = _reconcile_identity_if_diverged(args, project_path, project_id, cortex_outcome, output_format)

        # 6. Report + exit
        result = {
            "ok": True,
            "local": local_summary,
            "cortex": cortex_outcome,
        }
        if divergence:
            result["identity_divergence"] = divergence
        if own_copy:
            result["own_copy"] = {k: own_copy[k] for k in ("project_id", "rekeyed_from")}
            if output_format != "json":
                print(f"   🪪 Your copy of this shared practice: {project_id}")
                print(
                    "      Commit .empirica/project.yaml (its owners entry) so your other clones and the team see it."
                )

        cortex_failed = not no_cortex and not cortex_outcome.get("skipped") and not cortex_outcome.get("ok")

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            _format_project_register_human(result)

        if cortex_failed:
            sys.exit(2)
        return

    except SystemExit:
        raise
    except Exception as e:
        handle_cli_error(e, "project-register")
        sys.exit(1)


def _register_project_id(args, project_yaml: dict, project_yaml_path: Path, project_path: Path, output_format: str):
    """(project_id, own_copy) for project-register: this clone's id; in a clone of a shared practice whose own copy is
    not recorded yet, the one ``_claim_own_copy`` settles with Cortex (goal c4714d29). Exits with the register error when
    there is none."""
    from empirica.utils.yaml_cache import shared_seat_unrecorded

    own_copy = None
    if shared_seat_unrecorded(project_path):
        try:
            own_copy = _claim_own_copy(args, project_path, project_yaml)
        except ValueError as e:
            sys.exit(_project_register_error(str(e), "", output_format))
        project_id = own_copy["project_id"]
    else:
        project_id = project_yaml.get("project_id")
    if not project_id:
        sys.exit(
            _project_register_error(
                f"{project_yaml_path} has no project_id",
                "Run 'empirica project-init --force' to mint and persist a project_id.",
                output_format,
            )
        )
    return project_id, own_copy


def _claim_own_copy(args, project_path: Path, project_yaml: dict) -> dict[str, Any]:
    """Settle which copy of a shared practice is THIS clone's, by asking Cortex, and record it (goal c4714d29).

    Ownership is never assumed. The sign-in must be a team Cortex (not the local edition, which registers any id to its
    one user) in the practice's org, as the tenant the owners entry is filed under. Then each candidate is posted under
    it, this clone's recorded copy first (a lost entry), the tracked top-level id next: Cortex registers an id only for
    its owner and refuses it for anyone else (cortex 65ebf36b), so a 200/201 that names the posted id is proof it is
    ours. A refusal means another member's: a new id is minted and recorded, with the re-key of this clone's local work
    under the tracked id kept as a pending claim limited to the rows that exist now. workspace.db and registry.yaml are
    updated by register's path-keyed steps, never re-keyed by id. Raises ValueError, with nothing recorded, in every
    other case."""
    import uuid

    from empirica.utils.yaml_cache import (
        OWN_COPY_KEY,
        load_yaml_cached,
        local_data,
        with_person_overlay,
        with_seat_project_id,
    )

    yaml_path = Path(project_path) / ".empirica" / "project.yaml"
    tracked = load_yaml_cached(yaml_path)
    with_seat_project_id(tracked, yaml_path.parent, str(uuid.uuid4()))  # raises now if this clone has no tenant
    tenant = str(with_person_overlay(tracked, yaml_path.parent).get("tenant_slug"))
    if getattr(args, "no_cortex", False):
        raise ValueError(
            "recording your copy of a shared practice needs Cortex to say whose an id is; drop --no-cortex"
        )
    _refuse_inside_a_transaction(args)
    _require_signed_in_tenant(args, project_yaml, tenant)
    local = local_data(yaml_path.parent)
    recorded = local.get(OWN_COPY_KEY) if isinstance(local, dict) else None
    tracked_id = tracked.get("project_id")
    tracked_id = str(tracked_id) if isinstance(tracked_id, str) and tracked_id else None
    for candidate in dict.fromkeys(c for c in (recorded, tracked_id) if isinstance(c, str) and c):
        answer = _post_candidate(args, project_path, project_yaml, candidate)
        own = answer.get("named_id")
        if answer.get("status") in (200, 201) and isinstance(own, str) and own:
            # Registered under this sign-in: the id Cortex names is this member's copy, the candidate itself or, when
            # this member already holds a copy of this name, that one (one per org, name and owner).
            _set_local_keys(project_path, {OWN_COPY_KEY: own})
            _record_owner_entry(project_path, tenant, own, verified_owner=True)
            report = _settle_own_work(project_path)
            return {"project_id": own, "verified": True, "rekeyed_from": None, "report": report}
        if answer.get("outcome") != "owner_conflict":
            raise ValueError(
                f"could not confirm with Cortex whose {candidate} is "
                f"({answer.get('reason') or answer.get('outcome') or 'no answer'}); nothing was recorded, try again"
            )
        if candidate == recorded:
            _set_local_keys(project_path, {OWN_COPY_KEY: None})  # the record named someone else's copy: dropped
    # A new copy. Registered before it is recorded: Cortex keeps one copy per (org, name, owner), so if this member
    # already has one (a second clone that registered before pulling the first's owners entry), Cortex answers with
    # that copy's id under this sign-in, and that copy is recorded instead of a second one.
    minted = str(uuid.uuid4())
    answer = _post_candidate(args, project_path, project_yaml, minted)
    own = answer.get("named_id")
    if answer.get("status") not in (200, 201) or not isinstance(own, str) or not own:
        raise ValueError(
            f"Cortex did not register a copy for you ({answer.get('reason') or answer.get('outcome') or 'no answer'}); "
            "nothing was recorded, try again"
        )
    _set_local_keys(project_path, {OWN_COPY_KEY: own})
    _record_owner_entry(project_path, tenant, own, verified_owner=own == tracked_id)
    report = _settle_own_work(project_path)
    return {"project_id": own, "verified": own != minted, "rekeyed_from": tracked_id, "report": report}


def _post_candidate(args, project_path: Path, project_yaml: dict, candidate: str) -> dict[str, Any]:
    """Post ``candidate`` to Cortex under this clone's sign-in, as the register step does."""
    return _project_register_cortex_step(
        args,
        project_id=candidate,
        name=project_yaml.get("display_name") or project_yaml.get("name") or project_path.name,
        repo_url=project_yaml.get("repository") or _git_remote_for_path(project_path),
        no_cortex=False,
        skip_link=True,
        force_metadata_update=False,
        timeout=float(getattr(args, "timeout", 10.0)),
        org_id=project_yaml.get("org_id") or None,
    )


def _refuse_inside_a_transaction(args) -> None:
    """A claim re-keys this practice's rows; a live session holds the old id in memory (the --reconcile guard)."""
    if getattr(args, "force", False):
        return
    try:
        from empirica.utils.session_resolver import InstanceResolver as _R

        tx = _R.transaction_read()
    except Exception:
        tx = None
    if tx and tx.get("status") == "open":
        raise ValueError("an open transaction holds this practice's id in memory: POSTFLIGHT first, or pass --force")


def _require_signed_in_tenant(args, project_yaml: dict, tenant: str) -> None:
    """Refuse unless the sign-in that will register the copy can prove ownership for this entry: a team Cortex (the
    local edition registers any id to its single user), in the practice's org, as the tenant the owners entry is filed
    under (project.local.yaml's tenant_slug, which can differ from the sign-in)."""
    from .setup_claude_code import _fetch_tenant_metadata

    org_id = project_yaml.get("org_id") or None
    if not org_id:
        raise ValueError(
            "this shared practice names no org_id in .empirica/project.yaml, so no sign-in can be checked against its team; "
            "nothing was recorded. Add the team's org_id (commit it) and register again"
        )
    cortex_url, api_key = _resolve_cortex_config(args, org_id=org_id)
    if not (cortex_url and api_key):
        raise ValueError("no Cortex sign-in for this practice: `empirica auth login`, then register again")
    try:
        me = _fetch_tenant_metadata(cortex_url, api_key, float(getattr(args, "timeout", 10.0)))
    except Exception:
        me = None
    me = me if isinstance(me, dict) else {}
    signed_org = me.get("org_id")
    if not signed_org or signed_org == "local":
        raise ValueError(
            "recording your copy of a shared practice needs your team's Cortex (this sign-in is "
            f"{'the local edition' if signed_org == 'local' else 'not answering'}); nothing was recorded"
        )
    if signed_org != org_id:
        raise ValueError(
            f"the Cortex sign-in is for {signed_org}, the practice belongs to {org_id}; nothing was recorded"
        )
    if me.get("tenant_slug") != tenant:
        raise ValueError(
            f"this clone's tenant_slug is {tenant!r} (.empirica/project.local.yaml) but the Cortex sign-in is "
            f"{me.get('tenant_slug') or 'unknown'!r}; nothing was recorded. Fix the one that is wrong and register again"
        )


def _record_owner_entry(project_path: Path, tenant: str, new_id: str, *, verified_owner: bool = False) -> None:
    """Write ``owners[tenant] = new_id`` into the tracked project.yaml as read NOW (a pull or another register may have
    added entries meanwhile), as a text edit that keeps comments and formatting, atomically."""
    import yaml as _yaml

    from empirica.utils.yaml_cache import set_owner_entry_text, with_seat_project_id, write_text_atomic

    yaml_path = Path(project_path) / ".empirica" / "project.yaml"
    text = yaml_path.read_text(encoding="utf-8")
    fresh = _yaml.safe_load(text) or {}
    from empirica.utils.yaml_cache import is_shared_repo

    if not is_shared_repo(fresh):  # the checkout changed under the claim: never write a top-level id from here
        raise ValueError("this practice is no longer marked shared (seats: per-clone); nothing was recorded")
    with_seat_project_id(fresh, yaml_path.parent, new_id, verified_owner=verified_owner)  # same refusals, fresh state
    edited = set_owner_entry_text(text, tenant, new_id)
    if edited is None:
        updated = with_seat_project_id(fresh, yaml_path.parent, new_id, verified_owner=verified_owner)
        edited = _yaml.safe_dump(updated, sort_keys=False, allow_unicode=True)
    write_text_atomic(yaml_path, edited)


def _set_local_keys(project_path: Path, updates: dict[str, Any]) -> None:
    """Merge ``updates`` into this clone's untracked project.local.yaml (a None value removes the key)."""
    import yaml as _yaml

    from empirica.utils.yaml_cache import _main_worktree_local, local_file, write_text_atomic

    emp = Path(project_path) / ".empirica"
    # In a worktree, the main clone's file: the copy is the person's, and reads let the main file's own_copy_id win, so
    # a record written only to the worktree's own older file would be shadowed (goal e3fc5e6a).
    local = _main_worktree_local(emp) or local_file(emp)
    try:
        data = (_yaml.safe_load(local.read_text(encoding="utf-8")) or {}) if local.exists() else {}
    except (OSError, _yaml.YAMLError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for key, value in updates.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    write_text_atomic(local, _yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def _settle_own_work(project_path: Path) -> dict:
    """In a clone of a shared practice acting as its own copy, move its own earlier work from the tracked id to that
    copy (``identity_migration.rekey_own_work``: by provenance, so rows synced in from other members stay theirs).
    Idempotent, so it runs on every register and finishes a claim that stopped midway (goal c4714d29)."""
    from empirica.core.identity_migration import rekey_own_work
    from empirica.utils.yaml_cache import is_shared_repo, load_yaml_cached, seat_project_id

    tracked = load_yaml_cached(Path(project_path) / ".empirica" / "project.yaml")
    top = tracked.get("project_id")
    seat = seat_project_id(project_path)
    # The tracked id's own owner (seat == top) has nothing to re-key, but may still have an unclaimed window to adopt: a
    # teammate's claim committed without its entry left it bound to nothing for a while (1.17.21 sweep).
    if not (is_shared_repo(tracked) and isinstance(top, str) and top and seat):
        return {}
    owners = tracked.get("owners")
    holders = [k for k, v in owners.items() if v == seat] if isinstance(owners, dict) else []
    if len(holders) > 1:
        return {}  # two members' entries name one copy: whose it is cannot be told here, so nothing moves
    from empirica.cli.command_handlers.artifact_log_commands import UNRESOLVED_PROJECT_ID
    from empirica.core.identity_migration import adopt_unbound_own_rows, adopt_unbound_own_sessions

    report = rekey_own_work(project_path, top, seat) if seat != top else {}
    # Work done while this clone had no copy: its sessions were bound to nothing and its artifacts filed as
    # unresolved; both are this clone's own (by session), so they come along (goal c4714d29).
    bound = adopt_unbound_own_sessions(project_path, seat)
    for store, moved in rekey_own_work(project_path, UNRESOLVED_PROJECT_ID, seat).items():
        report.setdefault(store, {}).update({f"{t} (unresolved)": n for t, n in moved.items()})
    for store, moved in adopt_unbound_own_rows(project_path, seat).items():
        report.setdefault(store, {}).update({f"{t} (no project)": n for t, n in moved.items()})
    if bound:
        report["sessions bound"] = {"sessions": bound}
    return report


def _project_register_cortex_step(
    args,
    *,
    project_id: str,
    name: str,
    repo_url: str | None,
    no_cortex: bool,
    skip_link: bool,
    force_metadata_update: bool,
    timeout: float,
    org_id: str | None = None,
    provides_domains: list[str] | None = None,
) -> dict[str, Any]:
    """The cortex POST step of handle_project_register_command.

    Cortex registers a project in the org of the calling credential; the request names none. So the step uses the sign-in
    for the practice's own org (its project.yaml org_id), asks Cortex which org that sign-in is in, and refuses a
    mismatch before posting (goal 898cfceb: a person with two seats registered a practice in the wrong org).

    Extracted to keep the outer handler under the complexity threshold.
    Returns the cortex_outcome dict the handler emits in `result['cortex']`.
    """
    if no_cortex:
        return {"skipped": True, "reason": "--no-cortex"}

    cortex_url, api_key = _resolve_cortex_config(args, org_id=org_id)
    if cortex_url and not api_key and org_id and org_id != "local":
        # A Cortex is configured but there is no sign-in for the practice's team: say so, do not count it as skipped.
        return _org_refusal(
            f"no sign-in for {org_id} (project.yaml org_id) on this machine; nothing was registered. "
            f"Sign in to that team first: empirica auth login --org {org_id}"
        )
    if not (cortex_url and api_key):
        return {
            "skipped": True,
            "reason": "no Cortex url or sign-in resolved (run `empirica auth login`)",
        }
    signed_in = _signed_in_org(cortex_url, api_key, timeout)
    if org_id and signed_in != "local":  # the local server is no team: nothing to compare
        if signed_in is None:
            return _org_refusal(
                "could not confirm which team this machine's sign-in belongs to (Cortex's /v1/users/me did not "
                "answer), and Cortex would register the practice in that team; nothing was registered. Try again "
                "in a moment"
            )
        if signed_in != org_id:
            return _org_refusal(
                f"this machine's sign-in is for {signed_in}, but the practice belongs to {org_id} "
                f"(project.yaml org_id); nothing was registered. Sign in to that team first: "
                f"empirica auth login --org {org_id}"
            )

    payload = _single_register_payload(project_id, name, repo_url, force_metadata_update, provides_domains)
    if getattr(args, "confirm_near_name", False):
        payload["confirm_near_name"] = True  # a deliberate lookalike name, after Cortex's near_duplicate_name refusal

    try:
        status, body = _post_project(
            cortex_url,
            CORTEX_REGISTER_PATH,
            payload,
            api_key,
            timeout,
        )
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {
            "ok": False,
            "reason": f"network: {type(e).__name__}: {e}",
        }

    cortex_outcome = _interpret_cortex_register_response(status, body, project_id)
    if cortex_outcome.get("outcome") == "owner_conflict" and not skip_link:
        cortex_outcome = _join_on_owner_conflict(cortex_url, project_id, api_key, timeout, cortex_outcome)
    if signed_in:
        cortex_outcome["org"] = signed_in  # where it went, said every time
    if cortex_outcome.get("ok") and not skip_link and cortex_outcome.get("project_id"):
        cortex_outcome["link"] = _link_user_to_project(
            cortex_url,
            cortex_outcome["project_id"],
            api_key,
            timeout,
        )
    return cortex_outcome


def _git_remote_for_path(project_path: Path) -> str | None:
    """git remote get-url origin in the given path. None on miss."""
    import subprocess

    try:
        result = subprocess.run(
            ["git", "-C", str(project_path), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        url = result.stdout.strip()
        return outgoing.remote(url) if (result.returncode == 0 and url) else None
    except Exception:
        return None


# Actionable guidance when cortex rejects a register because the project_id is
# owned by someone else — the clone-and-register-with-foreign-yaml case. Cortex
# closes it server-side (register-time 400); this is the box-side prompt so a
# human's clone/retry self-corrects instead of just hitting the 400.
_OWNER_CONFLICT_HINT = (
    "This project_id belongs to another owner — likely a cloned repo carrying a foreign "
    ".empirica/project.yaml. Give it its own with `empirica project-init --force --project-id <new uuid>`, then "
    "re-register; if it is a team practice, mark it shared instead (`empirica setup-claude-code --shared-repo`) and "
    "`empirica project-register` registers your own copy."
)


def _owner_conflict_message(body: dict[str, Any] | None) -> str:
    """Extract cortex's human message from a register-reject body."""
    if not isinstance(body, dict):
        return ""
    return str(body.get("error") or body.get("message") or body.get("detail") or "")


def _is_owner_conflict(status: int, body: dict[str, Any] | None) -> bool:
    """True when cortex rejected register because project_id is owned by another user.

    Cortex's register raises a 400 whose message says the id is "already registered
    to a different owner" (cortex 31d041b7). Matched leniently on that phrase so a
    wording tweak doesn't silently downgrade it to a generic failure.
    """
    if status != 400:
        return False
    msg = _owner_conflict_message(body).lower()
    return "different owner" in msg or "already registered to a different" in msg


def _is_near_duplicate(body) -> bool:
    """Cortex's 409 near_duplicate_name, read from its code field (top level or under ``detail``), never from a substring
    of the whole body: a slug_taken whose message mentions the phrase is not one (1.18.3 sweep)."""
    for holder in (body, (body or {}).get("detail") if isinstance(body, dict) else None):
        if holder == "near_duplicate_name":
            return True
        if isinstance(holder, dict) and "near_duplicate_name" in (holder.get("error"), holder.get("code")):
            return True
    return False


def _near_names(body) -> list[str]:
    """The ``near`` names of Cortex's 409 near_duplicate_name, top-level or under ``detail`` (prop_45jft3ua, 2026-12-10)."""
    for holder in (body, (body or {}).get("detail") if isinstance(body, dict) else None):
        if isinstance(holder, dict) and isinstance(holder.get("near"), list):
            return [str(n) for n in holder["near"]]
    return []


def _slug_taken_details(body) -> dict:
    """``existing_id`` (the project holding the name) and ``suggested`` (a free name) from a 409 slug_taken, when the
    server sent them (Cortex does; so does the local server since 4ba64b83). Dropping them left the user guessing (7683668e)."""
    if not isinstance(body, dict):
        return {}
    return {k: body[k] for k in ("existing_id", "suggested") if body.get(k)}


def _interpret_cortex_register_response(
    status: int,
    body: dict[str, Any] | None,
    local_project_id: str,
) -> dict[str, Any]:
    """Map cortex's /v1/projects/register response to a result dict.

    Reads the project_id field from the body and flags any divergence from
    the local UUID. Divergence is NOT a hard error — extension's prop_twit75
    confirmed the V1 stance is zone-2 diagnostic (no merge button); we report
    the mismatch so callers can surface it.
    """
    if status in (200, 201):
        returned_id = (body or {}).get("project_id") or (body or {}).get("id")
        diverged = bool(returned_id and returned_id != local_project_id)
        return {
            "ok": True,
            "status": status,
            "outcome": "registered",
            "project_id": returned_id or local_project_id,
            "named_id": returned_id or None,  # what the body itself said; None when it named no id (goal c4714d29)
            "diverged": diverged,
            "local_project_id": local_project_id if diverged else None,
            # Cortex's answer to a provides_domains declaration (goal b15f79b9); absent when none was sent.
            **{k: (body or {})[k] for k in ("provides_domains_stored", "provides_domains_error") if k in (body or {})},
        }
    if status == 409 and _is_near_duplicate(body):
        near = _near_names(body)
        return {
            "ok": False,
            "status": 409,
            "outcome": "near_duplicate_name",
            "near": near,
            "reason": f"Cortex refused a name within two edits of one you already hold: {', '.join(near) or 'unnamed'}",
            "hint": "if that is a typo, fix the name; if the lookalike is deliberate, run "
            "`empirica project-register --confirm-near-name`",
        }
    if status == 409 and "slug_taken" in str(body or ""):
        # A DIFFERENT project holds this slug: a collision, not this project already registered (cortex D2,
        # prop_ezqtrzl7hvag5j25rrh6wwxdhq). Reading it as success left the practice unregistered without a word.
        details = _slug_taken_details(body)
        rename = f" (the server suggests `{details['suggested']}`)" if details.get("suggested") else ""
        return {
            "ok": False,
            "status": 409,
            "outcome": "slug_taken",
            "reason": _owner_conflict_message(body) or "another project already holds this name on cortex",
            "hint": f"rename the practice (its directory or `name` in .empirica/project.yaml){rename}, then register again",
            **details,
        }
    if status == 409:
        returned_id = (body or {}).get("project_id") or (body or {}).get("id")
        diverged = bool(returned_id and returned_id != local_project_id)
        return {
            "ok": True,
            "status": 409,
            "outcome": "already_registered",
            "project_id": returned_id or local_project_id,
            "named_id": returned_id or None,  # what the body itself said; None when it named no id (goal c4714d29)
            "diverged": diverged,
            "local_project_id": local_project_id if diverged else None,
            **_provides_ack(body),
        }
    if _is_owner_conflict(status, body):
        return {
            "ok": False,
            "status": status,
            "outcome": "owner_conflict",
            "reason": _owner_conflict_message(body) or "project_id already registered to a different owner",
            "hint": _OWNER_CONFLICT_HINT,
        }
    return {
        "ok": False,
        "status": status,
        "outcome": "failed",
        "reason": f"http {status}",
    }


def _format_project_register_human(result: dict[str, Any]) -> None:
    """Render the project-register result for human stdout."""
    local = result["local"]
    cortex = result["cortex"]

    print("✅ Local: dual-write + registry.yaml")
    print(f"   project_id:  {local['project_id']}")
    print(f"   name:        {local['name']}")
    print(f"   path:        {local['path']}")

    if cortex.get("skipped"):
        reason = cortex.get("reason") or "skipped"
        print(f"\n⊙ Cortex: skipped ({reason})")
    elif cortex.get("ok"):
        verb = {
            "registered": "registered",
        }.get(cortex.get("outcome"), "already registered")
        where = f" in org {cortex['org']}" if cortex.get("org") else ""
        print(f"\n✅ Cortex: {verb}{where} (status={cortex.get('status')})")
        if cortex.get("diverged"):
            print(
                f"   ⚠ project_id divergence: cortex returned "
                f"{cortex.get('project_id')} (local: {cortex.get('local_project_id')})",
                file=sys.stderr,
            )
            print(
                "   This is the SER ser_542199e3 Break 1 path — the adopt-local-UUID slice "
                "in cortex closes it. Today's local stores still use the local UUID; "
                "extension renders the divergence diagnostically.",
                file=sys.stderr,
            )
        link = cortex.get("link") or {}
        if link.get("linked") is False and link.get("reason"):
            print(f"   ⚠ user-link best-effort: {link.get('reason')}", file=sys.stderr)
    else:
        print(
            f"\n❌ Cortex: {cortex.get('outcome', 'failed')} (status={cortex.get('status', 0)})",
            file=sys.stderr,
        )
        if cortex.get("reason"):
            print(f"   {cortex['reason']}", file=sys.stderr)
        if cortex.get("outcome") == "owner_conflict":
            # Re-running won't help an owner-conflict — surface the re-key path instead.
            print(f"\n   → {cortex.get('hint') or _OWNER_CONFLICT_HINT}", file=sys.stderr)
        elif cortex.get("outcome") == "org_mismatch":
            pass  # the reason above names what to do; re-running as it is would be refused again
        elif cortex.get("outcome") == "near_duplicate_name":
            print(f"\n   → {cortex.get('hint')}", file=sys.stderr)  # a plain re-run is refused again
        else:
            print(
                "\n   Local writes succeeded — re-run 'empirica project register' to retry cortex.",
                file=sys.stderr,
            )
