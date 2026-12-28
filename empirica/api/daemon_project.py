"""Daemon active-project resolver.

Resolves which Empirica project the `empirica serve` daemon is bound to. Held
for the daemon's process lifetime — user restarts the daemon to switch projects
(matches existing project-switch CLI semantics for transient commands; daemon's
long-running nature makes per-call re-resolution unnecessary).

Resolution chain (high-to-low precedence):
  1. **`InstanceResolver.project_path()`** — the canonical resolver. Picks up
     instance_projects/{instance_id}.json (P0), active_work_{uuid}.json (P1),
     headless active_work.json (P2). This handles the case where the daemon
     is launched in a tmux pane sibling to an active CC instance, or in a
     terminal where project-switch has set context.
  2. **CWD walk-up** for `.empirica/project.yaml` — daemon-specific tail for
     the case "user launches `empirica serve` in a project tree without any
     active CC context" (e.g., fresh terminal, headless launch). The canonical
     resolver intentionally fails-fast on this case because guessing CWD for
     transient CLI commands risks polluting other instances; for a daemon
     bound to one project, walking up from CWD is correct.
  3. **None** — daemon starts but per-project endpoints return 503.

Per docs/architecture/instance_isolation/: *NOT* adding a competing resolver
chain. Step 1 IS the canonical chain; step 2 is the daemon-specific tail
that canonical fails-fast on by design.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)


def _walk_up_for_empirica(start: Path, max_depth: int = 20) -> Path | None:
    """The nearest directory at or above `start` holding `.empirica/project.yaml`, stopping at a repo root or another
    practice's store (``yaml_cache._practice_root``)."""
    # Bounded like every other path lookup: never past a repo root or another practice's store, so a nested repo
    # inside a clone is not answered with the enclosing clone's practice (goal e3fc5e6a, pass 9 #3).
    from empirica.utils.yaml_cache import _practice_root

    try:
        start = start.resolve()
        root = _practice_root(start)
    except Exception:
        return None
    if root is None:
        return None
    try:
        depth = len(start.relative_to(root).parts)
    except ValueError:
        return None
    return root if depth < max_depth else None  # still capped, against symlink loops and pathological trees


def _read_project_yaml(project_path: Path) -> dict:
    """Read and parse .empirica/project.yaml. Returns {} on any error."""
    try:
        from empirica.utils.yaml_cache import with_person_overlay

        content = (project_path / ".empirica" / "project.yaml").read_text(encoding="utf-8")
        data = yaml.safe_load(content)
        # This clone's view: in a shared repo, its own copy's project_id (goal c4714d29).
        return with_person_overlay(data, project_path / ".empirica") if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError) as e:
        logger.debug(f"daemon_project: failed to read project.yaml: {e}")
        return {}


def _read_git_remote(project_path: Path) -> str | None:
    """Best-effort `git remote get-url origin`. Returns None on any miss."""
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
        logger.debug(f"daemon_project: git remote read failed: {e}")
        return None
    if result.returncode != 0:
        return None
    from empirica.core.sources import outgoing

    raw = outgoing.remote(result.stdout.strip())
    if not raw:
        return None
    # Normalize ssh-form to https-form (mirrors projects_commands._normalize_remote_url)
    if raw.startswith("git@"):
        # git@host:owner/repo(.git)? → https://host/owner/repo
        try:
            host_part, path_part = raw[4:].split(":", 1)
            if path_part.endswith(".git"):
                path_part = path_part[:-4]
            return f"https://{host_part}/{path_part}"
        except ValueError:
            return raw
    if raw.endswith(".git"):
        raw = raw[:-4]
    return raw


def _slugify_project_name(name: str) -> str:
    """Normalize a project name into a wire slug.

    Lowercase, alphanumerics + hyphens, runs of non-allowed → single hyphen,
    trim leading/trailing hyphens. Stable across machines for the same name.
    """
    import re

    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug or name.lower()


def resolve_daemon_project() -> dict | None:
    """Resolve the daemon's active project.

    Returns a dict with keys: project_id, project_path, project_name,
    project_slug, repo_url. Returns None if neither canonical resolver
    nor CWD walk-up finds a project.

    project_id may be None even when the project resolves (local-only project
    not registered on Cortex). project_name and project_slug are always set
    when resolution succeeds. repo_url is None if no git remote.
    """
    project_path: Path | None = None

    # 1. Canonical resolver (instance_projects → active_work_{uuid} → headless)
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        canonical = R.project_path()
        if canonical:
            candidate = Path(canonical)
            if (candidate / ".empirica" / "project.yaml").is_file():
                project_path = candidate
                logger.debug(f"daemon_project: resolved via InstanceResolver: {project_path}")
    except Exception as e:
        logger.debug(f"daemon_project: InstanceResolver failed: {e}")

    # 2. CWD walk-up tail (for "no CC context" daemon launches)
    if project_path is None:
        # $PWD is tried first because a shell keeps it as the *symlinked* path the
        # user actually cd'd through, which os.getcwd() resolves away — walking up
        # from it matches the user's mental model.
        #
        # But $PWD is a SHELL convention, not a guarantee: a daemon launched by
        # systemd inherits the manager's value regardless of the unit's
        # WorkingDirectory (observed: PWD=/home/yogapad while WorkingDirectory was
        # the repo), so trusting it alone made the daemon resolve NO project even
        # though its cwd was correct. Fall through to os.getcwd(), which is always
        # the real working directory.
        seen: set[str] = set()
        for candidate in (os.environ.get("PWD"), os.getcwd()):
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            walked = _walk_up_for_empirica(Path(candidate))
            if walked:
                project_path = walked
                logger.debug(f"daemon_project: resolved via CWD walk-up ({candidate}): {project_path}")
                break

    if project_path is None:
        return None

    # Read project.yaml — provides display name + slug-like project_id field.
    # In long-lived projects, yaml's `project_id` is typically a human-readable
    # slug (e.g. "empirica") that matches `projects.name`, NOT the canonical
    # `projects.id` UUID used as the foreign key in artifact tables.
    project_yaml = _read_project_yaml(project_path)
    project_name = project_yaml.get("display_name") or project_yaml.get("name") or project_path.name
    yaml_id = project_yaml.get("project_id")  # slug for old projects, UUID for new

    # Canonical UUID resolution. Two-step lookup:
    #   1. If yaml_id looks UUID-shaped → trust it.
    #   2. Otherwise treat yaml_id as a slug and look up projects.id WHERE name=?
    project_uuid = _resolve_project_uuid(project_path, yaml_id)

    project_id = project_uuid or yaml_id  # UUID preferred; fall back to whatever yaml had
    project_slug = (
        _slugify_project_name(yaml_id)
        if (yaml_id and not _looks_uuid(yaml_id))
        else _slugify_project_name(project_name)
    )
    repo_url = _read_git_remote(project_path)

    return {
        "project_id": project_id,
        "project_path": str(project_path),
        "project_name": project_name,
        "project_slug": project_slug,
        "repo_url": repo_url,
    }


def _looks_uuid(value: str | None) -> bool:
    """Cheap UUID-shape check (8-4-4-4-12 hex). Doesn't validate, just shape."""
    if not value or not isinstance(value, str):
        return False
    parts = value.split("-")
    return (
        len(parts) == 5
        and len(parts[0]) == 8
        and len(parts[1]) == 4
        and len(parts[2]) == 4
        and len(parts[3]) == 4
        and len(parts[4]) == 12
    )


def _resolve_project_uuid(project_path: Path, yaml_id: str | None) -> str | None:
    """Get the canonical UUID for the project.

    If yaml_id is UUID-shaped, return it as-is. Otherwise treat it as a slug
    and look up `projects.id WHERE name = ?` in the local sqlite. Falls back
    to None if no match — caller treats that as a local-only project.
    """
    if yaml_id and _looks_uuid(yaml_id):
        return yaml_id

    db_path = project_path / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        return None

    try:
        import sqlite3

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        # Try by name (yaml_id as slug)
        if yaml_id:
            cursor.execute("SELECT id FROM projects WHERE name = ? LIMIT 1", (yaml_id,))
            row = cursor.fetchone()
            if row:
                conn.close()
                return row[0]
        # Try by folder name as a last resort; in a shared practice only this clone's own copy (goal c4714d29)
        from empirica.utils.yaml_cache import shared_seat

        applies, own = shared_seat(project_path)
        if applies:
            conn.close()
            return own
        folder_name = project_path.name
        cursor.execute("SELECT id FROM projects WHERE name = ? LIMIT 1", (folder_name,))
        row = cursor.fetchone()
        conn.close()
        return row[0] if row else None
    except Exception as e:
        logger.debug(f"_resolve_project_uuid: lookup failed: {e}")
        return None


# Process-lifetime cache. The daemon holds one project for its lifetime;
# user restarts to switch.
_cached_project: dict | None = None
_cached: bool = False


def get_cached_daemon_project(refresh: bool = False) -> dict | None:
    """Return the daemon's active project, resolving once and caching.

    Pass refresh=True to force re-resolution (used in tests).
    """
    global _cached_project, _cached, _cached_signature
    if refresh or not _cached or _project_signature(_cached_project) != _cached_signature:
        # Re-resolved when the practice's identity files change on disk: in a shared practice the seat's own copy can
        # appear (a claim, a pulled owners map) while the daemon runs, and the write routes stamp this id (goal 55d493e5).
        _cached_project = resolve_daemon_project()
        _cached_signature = _project_signature(_cached_project)
        _cached = True
    return _cached_project


_cached_signature: tuple | None = None


def _project_signature(project: dict | None) -> tuple | None:
    """(mtime_ns, size) of the project's project.yaml and the per-person files the read merges (this clone's, and the main
    clone's for a worktree): what decides which copy it is."""
    if not project or not project.get("project_path"):
        return None
    try:
        from empirica.utils.yaml_cache import _main_worktree_local

        emp = Path(project["project_path"]) / ".empirica"
        sig = []
        # Every file the read merges: a worktree with an older file of its own still takes the main clone's own_copy_id,
        # so a claim recorded there must change the signature too (1.17.21 sweep A2).
        main_local = _main_worktree_local(emp)
        for f in (emp / "project.yaml", emp / "project.local.yaml", *([main_local] if main_local else [])):
            try:
                st = f.stat()
                sig.append((str(f), st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((str(f), None, None))
        return tuple(sig)
    except Exception:
        return None


# ── v1.9.6 multi-project resolution ───────────────────────────────────


def resolve_for_request(
    project_id: str | None = None,
    project_path_override: str | None = None,
) -> dict | None:
    """Resolve the project for a single request.

    Precedence (high → low):
      1. `project_path_override` (`?path=Y`) — power-user bypass. Walks up
         from Y looking for `.empirica/project.yaml`. No registry lookup.
         Returns None if Y has no `.empirica/` subdirectory.
      2. `project_id` (`?project_id=X`) — registry lookup. Returns None if
         X is not registered; caller maps None → 404.
      3. Neither — falls back to `get_cached_daemon_project()` (current
         CWD-bound behavior; backward-compat).

    Symlinks are followed (Path.resolve in both walk-up and path-override).
    """
    if project_path_override:
        candidate = Path(project_path_override).resolve(strict=False)
        if not (candidate / ".empirica" / "project.yaml").is_file():
            walked = _walk_up_for_empirica(candidate)
            if walked is None:
                return None
            candidate = walked
        return _synthesize_project_entry(candidate)

    if project_id:
        from empirica.api.registry import find_by_project_id, load_registry

        entry = find_by_project_id(load_registry(), project_id)
        if not entry:
            return None
        candidate = Path(entry["path"]).resolve(strict=False)
        if not (candidate / ".empirica").is_dir():
            # Registry entry points at a path that no longer has .empirica/.
            # Don't synthesize — caller maps None → 404 so the user knows
            # the registry is stale and can run `projects-discover
            # --register --prune`.
            return None
        # Delegate to _synthesize_project_entry so the registry branch returns
        # the canonical UUID project_id (consistent with the path-override
        # branch above + resolve_daemon_project() at lines 159-161). Pre-fix,
        # this branch returned the slug from registry.yaml — when artifact
        # tables key on UUID (the projects.id column, set in .empirica/
        # project.yaml for new projects), the SQL filter WHERE project_id=?
        # matched zero rows and endpoints returned 200 OK with empty payloads.
        # Reproduced 2026-05-13 against extension v0.7.11 dispatch.
        project = _synthesize_project_entry(candidate)
        # Preserve registry-side metadata overrides (name + slug + repo_url
        # are user-curated in registry.yaml; respect them over project.yaml's
        # auto-derived shapes).
        if entry.get("name"):
            project["project_name"] = entry["name"]
        if entry.get("slug"):
            project["project_slug"] = entry["slug"]
        if entry.get("repo_url") and not project.get("repo_url"):
            project["repo_url"] = entry["repo_url"]
        return project

    return get_cached_daemon_project()


def _synthesize_project_entry(project_path: Path) -> dict:
    """Build a project dict for a path that may not be in the registry.

    Mirrors `resolve_daemon_project()` shape so callers can use the result
    interchangeably with the cached CWD-bound resolver.
    """
    project_yaml = _read_project_yaml(project_path)
    project_name = project_yaml.get("display_name") or project_yaml.get("name") or project_path.name
    yaml_id = project_yaml.get("project_id")
    project_uuid = _resolve_project_uuid(project_path, yaml_id)
    project_id = project_uuid or yaml_id
    project_slug = (
        _slugify_project_name(yaml_id)
        if (yaml_id and not _looks_uuid(yaml_id))
        else _slugify_project_name(project_name)
    )
    return {
        "project_id": project_id,
        "project_path": str(project_path),
        "project_name": project_name,
        "project_slug": project_slug,
        "repo_url": _read_git_remote(project_path),
    }
