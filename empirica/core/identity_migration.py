"""Project identity migration — slug→UUID (the 1.12 single-UUID model).

``.empirica/project.yaml`` is the git-intrinsic source of truth for
``project_id`` (a UUID). Legacy projects init'd before the UUID switch carry
``project_id: <slug>`` (e.g. ``empirica``, ``empirica-outreach``). From 1.12 we
kill slug-as-id entirely: a project's identity is a single UUID, and the
practice/``ai_id`` identity stays the project *name*.

This module is the migration engine. It is deliberately self-contained and
dependency-injected (cortex resolution + minting are passed in) so it can be
unit-tested with zero network and wired into ``setup-claude-code --force`` (the
named migration path) and the session-init heal.

Resolution order for a slug/absent yaml id (project.yaml-authoritative):

1. ``project.yaml`` already holds a UUID → it wins, nothing to resolve.
2. ``workspace.db`` ``global_projects.trajectory_path`` → local, fast.
3. Cortex by slug+tenant → the public-release / no-workspace.db case.
4. Mint → never-registered, local-only.
5. Unresolved → a structured, actionable message (no guessing). A remote
   Claude — or the user running ``project-register`` once Cortex is reachable —
   finishes the job.

The re-key is **schema-introspection based**: every table carrying a
``project_id`` column, in every ``.db`` under ``<project>/.empirica/``, gets
``UPDATE … SET project_id = <new> WHERE project_id = <old>``. Complete by
construction — it does not drift as the schema grows new tables. ``workspace.db``
is keyed by ``trajectory_path`` (its ``global_projects.id`` is the UUID), so it
is handled by its own session-init heal, not re-keyed here.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

# Same shape the session-init healer uses (session-init.py:_PROJECT_ID_UUID_RE).
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

# Type alias: (slug, tenant) -> canonical UUID or None.
CortexResolver = Callable[[str | None, str | None], str | None]


def is_uuid(value: object) -> bool:
    """True iff value is a canonical UUID string (the 1.12 project_id shape)."""
    return bool(value) and bool(_UUID_RE.match(str(value)))


def _read_yaml_project_id(project_root: str | Path) -> str | None:
    import yaml

    yaml_path = Path(project_root) / ".empirica" / "project.yaml"
    if not yaml_path.exists():
        return None
    try:
        from empirica.utils.yaml_cache import with_person_overlay

        cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        # This clone's own copy in a shared repo (goal c4714d29); the tracked top-level id may be another member's.
        return with_person_overlay(cfg, yaml_path.parent).get("project_id") or None
    except Exception:
        return None


def _check_yaml_project_id_writable(project_root: str | Path, new_id: str) -> None:
    """Raise ValueError now if project.yaml cannot record ``new_id`` as this clone's id, so a caller that re-keys
    stores first never leaves them on an id the yaml refused."""
    import yaml

    from empirica.utils.yaml_cache import with_seat_project_id

    yaml_path = Path(project_root) / ".empirica" / "project.yaml"
    if yaml_path.exists():
        with_seat_project_id(yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}, yaml_path.parent, new_id)


def _write_yaml_project_id(project_root: str | Path, new_id: str) -> bool:
    """Rewrite THIS clone's project_id in project.yaml, preserving key order (goal c4714d29: in a shared repo that is
    its ``owners`` entry, never the top-level id another member may own).

    Returns True if a write happened, False if it was already the new value. Raises ValueError where
    ``with_seat_project_id`` cannot tell whose entry to write.
    """
    import yaml

    from empirica.utils.yaml_cache import (
        clear_cache,
        is_shared_repo,
        set_owner_entry_text,
        with_person_overlay,
        with_seat_project_id,
        write_text_atomic,
    )

    yaml_path = Path(project_root) / ".empirica" / "project.yaml"
    if not yaml_path.exists():
        return False
    text = yaml_path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text) or {}
    updated = with_seat_project_id(cfg, yaml_path.parent, new_id)
    if updated == cfg:
        return False
    edited = None
    if is_shared_repo(cfg):  # one owners line, as text: comments and formatting survive, entries merge line by line
        edited = set_owner_entry_text(text, str(with_person_overlay(cfg, yaml_path.parent).get("tenant_slug")), new_id)
    if edited is None and not is_shared_repo(cfg):
        yaml_path.write_text(yaml.safe_dump(updated, sort_keys=False), encoding="utf-8")  # unmarked: as before
        clear_cache()
        return True
    write_text_atomic(yaml_path, edited or yaml.safe_dump(updated, sort_keys=False, allow_unicode=True))
    return True


def _lookup_workspace_uuid(project_root: str | Path, workspace_db: str | Path | None = None) -> str | None:
    """Canonical UUID for a project from workspace.db global_projects, by path."""
    ws = Path(workspace_db) if workspace_db else Path.home() / ".empirica" / "workspace" / "workspace.db"
    if not ws.exists():
        return None
    trajectory = str(Path(project_root) / ".empirica")
    try:
        conn = sqlite3.connect(str(ws))
        try:
            row = conn.execute(
                "SELECT id FROM global_projects WHERE trajectory_path = ?",
                (trajectory,),
            ).fetchone()
        finally:
            conn.close()
        return row[0] if row else None
    except Exception:
        return None


def resolve_canonical_uuid(
    project_root: str | Path,
    *,
    workspace_db: str | Path | None = None,
    cortex_resolver: CortexResolver | None = None,
    tenant: str | None = None,
    slug: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve a project's canonical UUID. Returns ``(uuid, source)`` or
    ``(None, None)``.

    ``source`` is one of ``yaml`` | ``workspace`` | ``cortex`` — the store that
    supplied the id. project.yaml wins when it already holds a UUID.
    """
    yaml_id = _read_yaml_project_id(project_root)
    if is_uuid(yaml_id):
        return yaml_id, "yaml"

    ws_uuid = _lookup_workspace_uuid(project_root, workspace_db)
    if is_uuid(ws_uuid):
        return ws_uuid, "workspace"

    if cortex_resolver is not None:
        lookup_slug = slug or yaml_id or Path(project_root).name
        try:
            cortex_uuid = cortex_resolver(lookup_slug, tenant)
            if is_uuid(cortex_uuid):
                return cortex_uuid, "cortex"
        except Exception:
            return None, None  # cortex unreachable / errored — unresolved, never guess

    return None, None


def _tables_with_project_id(conn: sqlite3.Connection) -> list[str]:
    tables = [
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
    ]
    out = []
    for table in tables:
        cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
        if "project_id" in cols:
            out.append(table)
    return out


def rekey_project_id_in_db(db_path: str | Path, old_id: str, new_id: str) -> dict[str, int]:
    """Re-key ``project_id`` from ``old_id`` to ``new_id`` across every table in
    one SQLite db that carries a ``project_id`` column.

    Returns ``{table: rows_updated}`` for tables actually touched. A no-op (and
    empty dict) when the db is missing or ``old_id == new_id``.
    """
    result: dict[str, int] = {}
    if old_id == new_id or not Path(db_path).exists():
        return result
    conn = sqlite3.connect(str(db_path))
    try:
        for table in _tables_with_project_id(conn):
            cur = conn.execute(f'UPDATE "{table}" SET project_id = ? WHERE project_id = ?', (new_id, old_id))
            if cur.rowcount:
                result[table] = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    return result


def rekey_project_local_dbs(project_root: str | Path, old_id: str, new_id: str) -> dict[str, dict[str, int]]:
    """Re-key every ``.db`` under ``<project_root>/.empirica/`` (sessions +
    artifacts). Returns ``{db_relpath: {table: rows}}`` for dbs touched."""
    empirica_dir = Path(project_root) / ".empirica"
    out: dict[str, dict[str, int]] = {}
    if not empirica_dir.exists():
        return out
    for db_file in sorted(empirica_dir.rglob("*.db")):
        touched = rekey_project_id_in_db(db_file, old_id, new_id)
        if touched:
            out[str(db_file.relative_to(empirica_dir))] = touched
    return out


def rekey_own_work(project_root: str | Path, old_id: str, new_id: str) -> dict[str, dict[str, int]]:
    """Move THIS clone's own work from ``old_id`` to ``new_id`` in its local stores, leaving rows that came from others
    (goal c4714d29).

    Provenance, not timing, decides: git-notes sync imports other members' artifacts with their own project_id and their
    own session_id, and never imports sessions, so a row is this clone's when its session is in this store's
    ``sessions`` table. A table without a session_id cannot say whose its rows are (a rebuild imports other members'
    lessons that way), so its rows stay where they are. The practice's own ``projects``
    row and the link columns naming it move too, unless the new id has a row. Idempotent: a second run finds nothing, so
    a claim interrupted midway is finished by the next register, from any checkout, without ever taking a synced row.
    One transaction per store."""
    empirica_dir = Path(project_root) / ".empirica"
    out: dict[str, dict[str, int]] = {}
    if old_id == new_id or not empirica_dir.exists():
        return out
    for db_file in sorted(empirica_dir.rglob("*.db")):
        conn = sqlite3.connect(str(db_file), timeout=30)
        try:
            touched = _rekey_own_rows(conn, old_id, new_id)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        if touched:
            out[str(db_file.relative_to(empirica_dir))] = touched
    return out


def adopt_unbound_own_rows(project_root: str | Path, new_id: str) -> dict[str, dict[str, int]]:
    """Give this clone's own rows that carry no project (written while it had no copy of a shared practice: mistakes,
    goals) its copy's id, by the same provenance as rekey_own_work: only rows whose session is one of this store's own,
    non-rebuild sessions (goal 566041be)."""
    empirica_dir = Path(project_root) / ".empirica"
    out: dict[str, dict[str, int]] = {}
    if not empirica_dir.exists():
        return out
    for db_file in sorted(empirica_dir.rglob("*.db")):
        conn = sqlite3.connect(str(db_file), timeout=30)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "sessions" not in tables:
                continue
            session_cols = {r[1] for r in conn.execute('PRAGMA table_info("sessions")')}
            stub = f" WHERE ai_id IS NOT '{REBUILT_SESSION_AI_ID}'" if "ai_id" in session_cols else ""
            touched: dict[str, int] = {}
            for table in _tables_with_project_id(conn):
                cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
                if table == "sessions" or "session_id" not in cols:
                    continue
                n = conn.execute(
                    f"UPDATE \"{table}\" SET project_id = ? WHERE (project_id IS NULL OR project_id = '') "
                    f"AND session_id IN (SELECT session_id FROM sessions{stub})",
                    (new_id,),
                ).rowcount
                if n:
                    touched[table] = n
            conn.commit()
            if touched:
                out[str(db_file.relative_to(empirica_dir))] = touched
        finally:
            conn.close()
    return out


def adopt_unbound_own_sessions(project_root: str | Path, new_id: str) -> int:
    """Bind this clone's own sessions that carry no project (created while it had no copy of a shared practice, goal
    c4714d29) to its copy. Rebuild stubs are never adopted. Returns the number of sessions bound."""
    empirica_dir = Path(project_root) / ".empirica"
    total = 0
    if not empirica_dir.exists():
        return 0
    for db_file in sorted(empirica_dir.rglob("*.db")):
        conn = sqlite3.connect(str(db_file), timeout=30)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "sessions" not in tables:
                continue
            cols = {r[1] for r in conn.execute('PRAGMA table_info("sessions")')}
            if "project_id" not in cols:
                continue
            stub = f" AND ai_id IS NOT '{REBUILT_SESSION_AI_ID}'" if "ai_id" in cols else ""
            total += conn.execute(
                f"UPDATE sessions SET project_id = ? WHERE (project_id IS NULL OR project_id = ''){stub}", (new_id,)
            ).rowcount
            conn.commit()
        finally:
            conn.close()
    return total


#: The ai_id `sync-pull --rebuild` gives the stub sessions it creates for every session id in the notes, other members'
#: included: such a session is no proof a row is this clone's work.
REBUILT_SESSION_AI_ID = "rebuilt"


def _rekey_own_rows(conn: sqlite3.Connection, old_id: str, new_id: str) -> dict[str, int]:
    """Move the rows this clone wrote: those whose session is one of this store's own (not a rebuild stub). A table with
    no session_id cannot say whose its rows are (a rebuild imports other members' lessons that way), so it is left
    alone; so is a row whose session is NULL or written from another practice. Missing one's own row is recoverable;
    taking another member's is not."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "sessions" not in tables:
        return {}
    session_cols = {r[1] for r in conn.execute('PRAGMA table_info("sessions")')}
    own_sessions = (
        f"SELECT session_id FROM sessions WHERE ai_id IS NOT '{REBUILT_SESSION_AI_ID}'"
        if "ai_id" in session_cols
        else "SELECT session_id FROM sessions"
    )
    touched: dict[str, int] = {}
    for table in _tables_with_project_id(conn):
        cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
        if "session_id" not in cols:
            continue
        n = conn.execute(
            f'UPDATE "{table}" SET project_id = ? WHERE project_id = ? AND session_id IN ({own_sessions})',
            (new_id, old_id),
        ).rowcount
        if n:
            touched[table] = n
    if (
        touched
        and "projects" in tables
        and not conn.execute("SELECT 1 FROM projects WHERE id = ?", (new_id,)).fetchone()
    ):
        # Only a row this clone made: a rebuild's stub says so in project_data.
        pcols = {r[1] for r in conn.execute('PRAGMA table_info("projects")')}
        data = "project_data" if "project_data" in pcols else "NULL"
        row = conn.execute(f"SELECT {data} FROM projects WHERE id = ?", (old_id,)).fetchone()
        if row is not None and '"rebuilt": true' not in str(row[0] or "").lower():
            conn.execute("UPDATE projects SET id = ? WHERE id = ?", (new_id, old_id))
            touched["projects.id"] = 1
            for table in sorted(tables):
                cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
                for col in ("source_project_id", "target_project_id"):
                    if col in cols:
                        moved = conn.execute(
                            f'UPDATE "{table}" SET {col} = ? WHERE {col} = ?', (new_id, old_id)
                        ).rowcount
                        if moved:
                            touched[f"{table}.{col}"] = moved
    return touched


def _rekey_workspace_db(old_id: str, new_id: str, workspace_db: str | Path | None = None) -> dict[str, int]:
    """Re-key a project UUID in the user-level workspace.db: ``global_projects.id``
    and ``entity_registry.entity_id`` (project rows). Part of the completeness
    guard — the workspace stores are where the documented stranding bug
    (prop_xa6djztv5) left data behind when only some stores were corrected."""
    ws = Path(workspace_db) if workspace_db else Path.home() / ".empirica" / "workspace" / "workspace.db"
    out: dict[str, int] = {}
    if old_id == new_id or not ws.exists():
        return out
    conn = sqlite3.connect(str(ws))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "global_projects" in tables:
            cur = conn.execute("UPDATE global_projects SET id = ? WHERE id = ?", (new_id, old_id))
            if cur.rowcount:
                out["global_projects"] = cur.rowcount
        if "entity_registry" in tables:
            cur = conn.execute(
                "UPDATE entity_registry SET entity_id = ? WHERE entity_type = 'project' AND entity_id = ?",
                (new_id, old_id),
            )
            if cur.rowcount:
                out["entity_registry"] = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    return out


def _rekey_registry_yaml(old_id: str, new_id: str) -> bool:
    """Re-key a project UUID in ``~/.empirica/registry.yaml`` (the daemon's served
    set). Returns True iff a row was rewritten."""
    if old_id == new_id:
        return False
    try:
        from empirica.api.registry import load_registry, save_registry
    except Exception:
        return False
    reg = load_registry()
    changed = False
    for p in reg.get("projects", []):
        if p.get("project_id") == old_id:
            p["project_id"] = new_id
            changed = True
    if changed:
        save_registry(reg)
    return changed


def reconcile_project_identity(
    project_root: str | Path,
    old_id: str,
    new_id: str,
    *,
    workspace_db: str | Path | None = None,
) -> dict:
    """Converge a project's local identity to ``new_id`` (the cortex-canonical
    UUID) across EVERY id-of-record store, in one pass.

    Cortex-is-authority reconcile (David's directive). The completeness is the
    load-bearing part: the documented stranding bug (prop_xa6djztv5) was an
    *incomplete* correction — one store moved while live sessions/artifacts
    stayed under the old id elsewhere. This rekeys them together:

      - local ``.empirica/*.db`` (sessions.db = local source of truth, artifacts…)
      - workspace.db ``global_projects.id`` + ``entity_registry.entity_id``
      - ``~/.empirica/registry.yaml``
      - ``.empirica/project.yaml``

    Qdrant collections are keyed by project_id but can't be renamed in place: the caller runs ``empirica project-embed``
    after (flagged in the return via ``qdrant_rebuild_needed``), which re-embeds this project's docs, memory and eidetic
    facts under the new id. NOT ``rebuild --qdrant``: it force-imports git notes into SQLite first, which reverts this
    rekey, and walks every project in workspace.db. Collections under the old id are not moved; project-embed rebuilds
    docs, memory, eidetic facts, decisions and assumptions under the new one (``goals-search --sync`` re-embeds goals),
    while episodic, epistemics and calibration have no re-embed path. Git notes keep the old id; a later notes import
    (``rebuild``, ``sync-pull --rebuild``) brings old-id rows back.

    Idempotent + a no-op when ``old_id == new_id``.
    """
    if old_id == new_id:
        return {"reconciled": False, "reason": "already_aligned", "old_id": old_id, "new_id": new_id}
    _check_yaml_project_id_writable(project_root, new_id)  # refuse before any store is re-keyed (goal c4714d29)
    local_dbs = rekey_project_local_dbs(project_root, old_id, new_id)
    workspace = _rekey_workspace_db(old_id, new_id, workspace_db)
    registry = _rekey_registry_yaml(old_id, new_id)
    yaml_written = _write_yaml_project_id(project_root, new_id)
    return {
        "reconciled": True,
        "old_id": old_id,
        "new_id": new_id,
        "local_dbs": local_dbs,
        "workspace_db": workspace,
        "registry_yaml": registry,
        "project_yaml": yaml_written,
        "qdrant_rebuild_needed": True,
    }


def migrate_project_to_uuid(
    project_root: str | Path,
    *,
    workspace_db: str | Path | None = None,
    cortex_resolver: CortexResolver | None = None,
    mint: Callable[[], str] | None = None,
    tenant: str | None = None,
) -> dict:
    """Migrate one project's identity to a single canonical UUID (1.12 model).

    Idempotent. Returns a structured result with a ``status``:

    - ``no_project`` — no ``.empirica/project.yaml``.
    - ``already_uuid`` — project_id is already a UUID; nothing to do.
    - ``migrated`` — slug→UUID resolved + re-keyed; carries ``rekeyed`` counts.
    - ``unresolved`` — could not find/mint a UUID; carries an actionable
      ``message`` instead of guessing (a remote Claude / the user finishes it).
    """
    yaml_id = _read_yaml_project_id(project_root)
    if yaml_id is None:
        return {
            "status": "no_project",
            "message": (f"No .empirica/project.yaml at {project_root}. Run 'empirica project-init' to create it."),
        }
    if is_uuid(yaml_id):
        return {"status": "already_uuid", "project_id": yaml_id}
    from empirica.utils.yaml_cache import is_shared_repo, load_yaml_cached

    if is_shared_repo(load_yaml_cached(Path(project_root) / ".empirica" / "project.yaml")):
        # A shared practice's clone settles its own copy with Cortex through project-register; a workspace.db row or a
        # by-slug answer may be another member's (goal c4714d29).
        return {"status": "shared_practice", "message": "a shared practice: run `empirica project-register`"}

    slug = yaml_id
    new_id, source = resolve_canonical_uuid(
        project_root,
        workspace_db=workspace_db,
        cortex_resolver=cortex_resolver,
        tenant=tenant,
        slug=slug,
    )
    if new_id is None and mint is not None:
        try:
            minted = mint()
            if is_uuid(minted):
                new_id, source = minted, "minted"
        except Exception:
            new_id = None

    if new_id is None:
        return {
            "status": "unresolved",
            "slug": slug,
            "message": (
                f"Could not resolve a canonical UUID for legacy project_id "
                f"'{slug}'. It is not in workspace.db, not registered in Cortex "
                "(or Cortex is unreachable), and minting was unavailable. "
                "Fix: run 'empirica project-register .' once Cortex is reachable "
                "(it adopts or mints the UUID), then re-run the migration."
            ),
        }

    _check_yaml_project_id_writable(project_root, new_id)  # refuse before any store is re-keyed (goal c4714d29)
    rekeyed = rekey_project_local_dbs(project_root, slug, new_id)
    yaml_updated = _write_yaml_project_id(project_root, new_id)
    return {
        "status": "migrated",
        "slug": slug,
        "project_id": new_id,
        "source": source,
        "yaml_updated": yaml_updated,
        "rekeyed": rekeyed,
    }


def _cortex_installed() -> bool:
    """True when Cortex is configured locally, by EITHER credential.

    The signal matters for the migration's mint policy: a seat registered in
    Cortex may already have a canonical Cortex UUID, so minting a fresh one would
    *fork* the identity. Only genuine absence (public-facing / no-mesh) makes
    minting safe.

    It used to test `cortex.api_key` alone, reading credentials.yaml by hand —
    the docstring said it "mirrors the codebase convention (liveness_probe /
    loop_scheduler read the same shape)", and that shape has no OAuth path. So a
    seat authenticated by `empirica auth login` answered False here and the
    migration minted, forking a practice from its own artifacts and roster row.
    The convention was the bug, and copying it propagated the blast radius to the
    one place where the consequence is a split identity rather than a quiet skip.

    Delegates to `cortex_configured`, which is presence-only and makes no network
    call: whether the credential still WORKS is irrelevant here. A revoked key
    still means this seat was registered, and the safe answer to "might this
    project already have a UUID" is yes.
    """
    try:
        from empirica.core.auth.cortex_oauth import cortex_configured

        return cortex_configured()
    except Exception as e:
        # The question this answers is "might this project already have a
        # Cortex UUID". When the check itself cannot run, the safe answer is
        # YES: True routes the migration to the resolver / project-register
        # path, where the worst case is an actionable "unresolved"; False
        # routes it to MINT, where the worst case is the identity fork this
        # docstring describes, reached through a different door (a broken
        # auth import). A refusal to answer must not read as "not installed".
        logger.warning(
            f"_cortex_installed: check failed ({type(e).__name__}: {e}); assuming INSTALLED so no UUID is minted"
        )
        return True


def _make_cortex_slug_resolver(timeout: float = 8.0) -> CortexResolver:
    """Build a (slug, tenant) -> canonical UUID resolver hitting cortex
    ``GET /v1/projects/by-slug/{slug}`` (caller-scope; the caller's org+user is
    derived from the bearer, so it returns *this* owner's project). Reads cortex
    ``url`` + ``api_key`` from ~/.empirica/credentials.yaml. Returns None on
    miss/unconfigured/error — never raises, so the migration degrades to the
    route-to-``project-register`` path rather than guessing.

    Endpoint contract (cortex a61587c): 200 ``{ok, project: {id, ...}}`` |
    404 ``{ok: false, error: "not_found"}``. Archived projects are excluded.
    """

    def resolver(slug: str | None, tenant: str | None) -> str | None:
        if not slug:
            return None
        try:
            import json
            import urllib.parse
            import urllib.request

            # Through the SHARED credential contract. Hand-parsing
            # ~/.empirica/credentials.yaml is blind twice over: to OAuth-only
            # seats (no api_key exists to find) and to the loader's own
            # precedence, so a repo-local credentials file the loader honours is
            # invisible to a reader that only opens HOME. Every private resolver
            # is its own 401 contract.
            from empirica.core.auth import cortex_bearer

            creds = cortex_bearer()
            url, key = creds.get("url"), creds.get("bearer")
            if not url or not key:
                return None
            endpoint = url.rstrip("/") + "/v1/projects/by-slug/" + urllib.parse.quote(str(slug), safe="")
            req = urllib.request.Request(endpoint, headers={"Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if body.get("ok") and isinstance(body.get("project"), dict):
                return body["project"].get("id")
        except Exception:
            return None
        return None

    return resolver


def run_force_migration(
    project_root: str | Path,
    *,
    cortex_installed_fn: Callable[[], bool] = _cortex_installed,
    cortex_resolver: CortexResolver | None = None,
    mint: Callable[[], str] | None = None,
    tenant: str | None = None,
) -> dict:
    """Migrate one project to a single canonical UUID, choosing the resolution
    policy by whether Cortex is installed (David's 1.12 rule).

    - **Cortex installed** → the project may be Cortex-registered, so resolve
      the canonical UUID (workspace.db, then the injected Cortex resolver) and
      **never mint** — an unresolvable case routes the user to
      ``project-register`` (the one correct adopt-or-mint path).
    - **Cortex not installed** (public-facing / no-mesh) → no remote identity
      exists, so **minting locally is safe**.

    The Cortex slug→UUID ``cortex_resolver`` is dependency-injected: a
    ``GET project by slug+tenant`` endpoint is the forward-looking follow-on
    (existing Cortex users on a CLI harness expanding to multi-project). Until
    it lands the resolver is ``None`` and that case routes to ``project-register``.
    """
    import uuid

    installed = cortex_installed_fn()
    if installed:
        # Default to the live cortex slug→UUID resolver; an explicit injected
        # resolver (incl. a stub) overrides it (tests / custom flows).
        resolver = cortex_resolver if cortex_resolver is not None else _make_cortex_slug_resolver()
        mint_fn = None  # never fork a possibly-registered identity
    else:
        resolver = None
        mint_fn = mint or (lambda: str(uuid.uuid4()))  # safe: purely local

    result = migrate_project_to_uuid(
        project_root,
        cortex_resolver=resolver,
        mint=mint_fn,
        tenant=tenant,
    )
    result["cortex_installed"] = installed
    return result
