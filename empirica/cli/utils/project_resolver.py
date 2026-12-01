#!/usr/bin/env python3
"""
Project ID Resolver - CLI Utility for resolving project names to UUIDs

Allows users to use project names instead of UUIDs across all CLI commands.
Now also supports git-repo-based resolution for single-project-per-repo.
"""

import re
import subprocess


class ProjectNotFoundError(Exception):
    """Raised by resolve_project_id when a project name/UUID can't be resolved.

    Replaces the previous `sys.exit(1)` pattern (#95): library functions
    that call sys.exit emit SystemExit (BaseException), which walks
    through every `except Exception` wrapper above and kills the calling
    process. Callers like POSTFLIGHT pipeline stages couldn't recover.

    Top-level CLI handlers should catch this and exit with the same
    error message they used to print. Library callers should let it
    propagate (or catch and treat as a soft warning).

    Attributes:
        project_id_or_name: The unresolvable input (for error messages).
    """

    def __init__(self, project_id_or_name: str):
        self.project_id_or_name = project_id_or_name
        super().__init__(f"Project '{project_id_or_name}' not found")


def normalize_git_url(url: str) -> str:
    """
    Normalize git URL to canonical form: host/owner/repo

    Examples:
        git@github.com:owner/repo.git -> github.com/owner/repo
        https://github.com/owner/repo.git -> github.com/owner/repo
        /path/to/repos/myrepo -> local/myrepo
    """
    if not url:
        return ""

    url = url.strip()

    # SSH format: git@host:owner/repo.git
    ssh_match = re.match(r"^git@([^:]+):(.+?)(?:\.git)?$", url)
    if ssh_match:
        host, path = ssh_match.groups()
        return f"{host}/{path}"

    # HTTPS format: https://host/owner/repo.git
    https_match = re.match(r"^https?://([^/]+)/(.+?)(?:\.git)?$", url)
    if https_match:
        host, path = https_match.groups()
        return f"{host}/{path}"

    # Local path: /path/to/repo
    if url.startswith("/") or url.startswith("~"):
        # Use just the final directory name
        import os

        return f"local/{os.path.basename(url.rstrip('/'))}"

    return url


def get_current_git_repo() -> str | None:
    """Get normalized git repo URL for current directory."""
    try:
        result = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return normalize_git_url(result.stdout.strip())
    except Exception:  # noqa: S110 — git remote URL lookup is best-effort
        pass
    return None


def resolve_project_by_git_repo(git_repo: str, db) -> str | None:
    """Resolve project by normalized git repo URL.

    Searches the projects table for a project whose repos JSON array contains
    the given URL (after normalization). Returns the most recently active match.

    Args:
        git_repo: Normalized git remote URL to search for.
        db: SessionDatabase instance with an adapter.conn connection.

    Returns:
        Project UUID if found, None otherwise.
    """
    if not git_repo:
        return None

    cursor = db.adapter.conn.cursor()

    # Search for project with matching repo in the repos JSON array
    # The normalized URL should be contained in at least one repo entry
    cursor.execute("""
        SELECT id, name, repos FROM projects
        WHERE repos IS NOT NULL AND repos != '[]'
        ORDER BY last_activity_timestamp DESC
    """)

    for row in cursor.fetchall():
        project_id = row["id"]
        repos_json = row["repos"]

        try:
            import json

            repos = json.loads(repos_json) if repos_json else []
            for repo_url in repos:
                if normalize_git_url(repo_url) == git_repo:
                    return project_id
        except (json.JSONDecodeError, TypeError):
            continue

    return None


def _own_copy_for_name(name: str, db=None) -> str | None:
    """When ``name`` names the shared practice this command runs in, this clone's own copy (goal c4714d29): its store
    and the machine's registry may still map the name to another member's id. Raises ProjectNotFoundError when this
    clone has no copy yet; None when the name is not this shared practice."""
    from pathlib import Path

    from empirica.utils.yaml_cache import _practice_root, load_project_yaml, shared_seat

    # The practice whose store is being asked: the store is chosen by the instance's context, not the cwd, so the
    # guard follows the store (`<root>/.empirica/sessions/sessions.db`), and the cwd only when the store says nothing.
    root = None
    db_path = Path(str(getattr(db, "db_path", "") or ""))
    if db_path.name == "sessions.db" and db_path.parent.name == "sessions":
        root = _practice_root(db_path.parent.parent.parent)
    if root is None:
        root = _practice_root(Path.cwd())
    if root is None:
        return None
    from empirica.utils.yaml_cache import unreadable_shared

    if unreadable_shared(root / ".empirica"):
        raise ProjectNotFoundError(name)  # its yaml does not parse: no name can be checked against it (goal c4714d29)
    applies, own = shared_seat(root)
    if not applies:
        return None
    data = load_project_yaml(root)
    names = {str(v).lower() for v in (data.get("name"), data.get("ai_id"), data.get("display_name"), root.name) if v}
    if name.lower() not in names:
        return None
    if not own:
        raise ProjectNotFoundError(name)
    return own


def resolve_project_id(project_id_or_name: str, db=None) -> str:
    """
    Resolve project name or UUID to UUID.

    Args:
        project_id_or_name: Either a project UUID or project name
        db: Optional SessionDatabase instance (creates one if not provided)

    Returns:
        Project UUID string

    Raises:
        ProjectNotFoundError: If the input can't be resolved in the local DB
            or the workspace.db cross-project registry. Top-level CLI
            handlers should catch and exit cleanly; library callers should
            let it propagate or treat as a soft failure.

    Examples:
        >>> resolve_project_id("empirica-web")  # Resolves name to UUID
        "258aa934-a34b-4773-b1bb-96f429de6761"

        >>> resolve_project_id("258aa934-a34b-4773-b1bb-96f429de6761")  # Pass-through UUID
        "258aa934-a34b-4773-b1bb-96f429de6761"
    """
    from empirica.data.session_database import SessionDatabase

    # Create DB if not provided
    if db is None:
        db = SessionDatabase()
        close_db = True
    else:
        close_db = False

    try:
        own = _own_copy_for_name(project_id_or_name, db)
        if own is not None:
            return own
        # Use SessionDatabase's resolve_project_id method (local DB)
        resolved_id = db.resolve_project_id(project_id_or_name)

        # Fallback: check workspace.db for cross-project resolution
        if not resolved_id:
            try:
                from empirica.utils.session_resolver import InstanceResolver as R

                project_info = R.resolve_workspace_project(project_id_or_name)
                if project_info:
                    resolved_id = project_info.get("project_id") or project_info.get("id")
            except Exception:  # noqa: S110 — workspace resolver fallback; ProjectNotFoundError raised below
                pass

        if not resolved_id:
            raise ProjectNotFoundError(project_id_or_name)

        return resolved_id

    finally:
        if close_db:
            db.close()
