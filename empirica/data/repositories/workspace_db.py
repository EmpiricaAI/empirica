"""
Workspace Database Repository — centralized access to ~/.empirica/workspace/workspace.db

Tables managed:
- global_projects: Cross-project registry (trajectory_path is the stable key)
- instance_bindings: TMUX pane → project mapping for multi-instance support
- global_sessions: Cross-project session tracking
- entity_artifacts: CRM entity-artifact cross-references

Usage:
    with WorkspaceDBRepository.open() as repo:
        project = repo.get_project_by_path('/path/to/myrepo')
        repo.upsert_project(project_id, name, trajectory_path, ...)
"""

import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from .base import BaseRepository

logger = logging.getLogger(__name__)


def _get_workspace_db_path() -> Path:
    """Get path to workspace database.

    `EMPIRICA_WORKSPACE_DB` overrides the default HOME-derived location —
    used by per-org daemon deployments where one box runs N isolated
    `empirica serve` instances, each rooted in its own workspace.db.
    """
    override = os.getenv("EMPIRICA_WORKSPACE_DB")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".empirica" / "workspace" / "workspace.db"


#: The columns of `global_projects`, in order: (name, type and default, constraint a CREATE can carry).
#:
#: The one list both the CREATE and the healing loop below are built from. `CREATE TABLE IF NOT EXISTS`
#: does nothing to a table that is already there, so a workspace.db made by an older release kept its old
#: columns and `project-register` failed on `metadata`. A column added here reaches existing tables too.
#: `ALTER TABLE ADD COLUMN` cannot carry PRIMARY KEY, UNIQUE or a NOT NULL without a default, so an added
#: column takes the type and default only; the constraint column holds what only a fresh table gets.
GLOBAL_PROJECTS_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("id", "TEXT", "PRIMARY KEY"),
    ("name", "TEXT", "NOT NULL"),
    ("description", "TEXT", ""),
    ("trajectory_path", "TEXT", "NOT NULL UNIQUE"),
    ("git_remote_url", "TEXT", ""),
    ("git_branch", "TEXT DEFAULT 'main'", ""),
    ("total_transactions", "INTEGER DEFAULT 0", ""),
    ("total_findings", "INTEGER DEFAULT 0", ""),
    ("total_unknowns", "INTEGER DEFAULT 0", ""),
    ("total_dead_ends", "INTEGER DEFAULT 0", ""),
    ("total_goals", "INTEGER DEFAULT 0", ""),
    ("last_transaction_id", "TEXT", ""),
    ("last_transaction_timestamp", "REAL", ""),
    ("last_sync_timestamp", "REAL", ""),
    ("status", "TEXT DEFAULT 'active'", ""),
    ("project_type", "TEXT", ""),
    ("project_tags", "TEXT", ""),
    ("created_timestamp", "REAL", "NOT NULL"),
    ("updated_timestamp", "REAL", "NOT NULL"),
    ("metadata", "TEXT", ""),
)


def ensure_global_sessions_closed_at(cursor) -> None:
    """Give an existing ``global_sessions`` the ``closed_at`` column a close writes (goal 119e2972). The CREATE above had no such
    column, so a table made by it could not record when a session closed; tables from older releases had it."""
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(global_sessions)").fetchall()}
    if cols and "closed_at" not in cols:
        cursor.execute("ALTER TABLE global_sessions ADD COLUMN closed_at REAL")


def _ensure_global_projects(cursor: sqlite3.Cursor) -> None:
    """Create `global_projects`, or add the columns an older table lacks. Runs before its indexes."""
    columns = ",\n            ".join(" ".join(part for part in col if part) for col in GLOBAL_PROJECTS_COLUMNS)
    cursor.execute(f"CREATE TABLE IF NOT EXISTS global_projects (\n            {columns}\n        )")
    existing = {row[1] for row in cursor.execute("PRAGMA table_info(global_projects)").fetchall()}
    for name, type_and_default, _create_only in GLOBAL_PROJECTS_COLUMNS:
        if name not in existing:
            cursor.execute(f"ALTER TABLE global_projects ADD COLUMN {name} {type_and_default}")
    _drop_project_type_default(cursor)
    _retire_legacy_project_types(cursor)


def _retire_legacy_project_types(cursor: sqlite3.Cursor) -> None:
    """The machine-wide registry's legacy types, retired by the same rule as a practice's own rows (migration 086,
    goal 050341d2). Idempotent: a retired row no longer holds a legacy value."""
    from empirica.core.project_types import LEGACY_SUCCESSOR, retire_legacy_type

    marks = ",".join("?" * len(LEGACY_SUCCESSOR))
    rows = cursor.execute(
        f"SELECT id, project_type, project_tags FROM global_projects WHERE project_type IN ({marks})",
        tuple(LEGACY_SUCCESSOR),
    ).fetchall()
    for project_id, project_type, tags in rows:
        retired = retire_legacy_type(project_type, tags)
        if retired is not None:
            cursor.execute(
                "UPDATE global_projects SET project_type = ?, project_tags = ? WHERE id = ?",
                (retired[0], retired[1], project_id),
            )


def _drop_project_type_default(cursor: sqlite3.Cursor) -> None:
    """Rebuild ``global_projects`` once when its ``project_type`` carries a default (goal f09ee70a).

    empirica-workspace also created this table, with ``project_type TEXT DEFAULT 'product'``; where its definition ran first,
    a row inserted without a type got that legacy value. Workspace no longer defines the table (2026-11-13), but SQLite cannot
    change a column default in place, so the table is rebuilt from its own CREATE with that one default removed: every column
    and row is kept, and ``_ensure_workspace_schema`` recreates the indexes. A table without the default is left alone, so
    after the first run this costs one PRAGMA.
    """
    import re

    defaults = {row[1]: row[4] for row in cursor.execute("PRAGMA table_info(global_projects)").fetchall()}
    if defaults.get("project_type") is None:
        return
    create_sql = cursor.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'global_projects'"
    ).fetchone()[0]
    # A default is a quoted string, a parenthesised expression, or one bare token (never the comma that ends the column).
    new_sql, n_default = re.subn(
        r"(\bproject_type\s+TEXT)\s+DEFAULT\s+('[^']*'|\([^)]*\)|[^\s,)]+)", r"\1", create_sql, count=1, flags=re.I
    )
    # SQLite may store the name quoted ("global_projects", `global_projects`, [global_projects]) after a rename.
    new_sql, n_name = re.subn(
        r"^\s*CREATE TABLE\s+(IF NOT EXISTS\s+)?[\"`\[]?global_projects[\"`\]]?",
        "CREATE TABLE global_projects_rebuild",
        new_sql,
        count=1,
        flags=re.I,
    )
    if n_default != 1 or n_name != 1:
        logger.warning("global_projects: project_type default not removed; table definition not recognised")
        return  # an unexpected definition: leave it, rather than guess at its shape
    columns = ", ".join(f'"{row[1]}"' for row in cursor.execute("PRAGMA table_info(global_projects)").fetchall())
    cursor.execute("SAVEPOINT drop_project_type_default")
    try:
        cursor.execute(new_sql)
        cursor.execute(f"INSERT INTO global_projects_rebuild ({columns}) SELECT {columns} FROM global_projects")
        cursor.execute("DROP TABLE global_projects")
        cursor.execute("ALTER TABLE global_projects_rebuild RENAME TO global_projects")
        cursor.execute("RELEASE SAVEPOINT drop_project_type_default")
    except sqlite3.Error as exc:
        # Never break every connection over a one-time cleanup: undo, say so, and keep the old table.
        cursor.execute("ROLLBACK TO SAVEPOINT drop_project_type_default")
        cursor.execute("RELEASE SAVEPOINT drop_project_type_default")
        logger.warning(f"global_projects: project_type default not removed ({exc}); table kept as it was")


def _ensure_workspace_schema(conn: sqlite3.Connection) -> None:
    """Create workspace tables if they don't exist, and add the columns an older `global_projects` lacks."""
    cursor = conn.cursor()
    _ensure_global_projects(cursor)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_global_projects_status
        ON global_projects(status)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_global_projects_type
        ON global_projects(project_type)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_global_projects_last_tx
        ON global_projects(last_transaction_timestamp)
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS instance_bindings (
            instance_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            project_path TEXT,
            bound_timestamp REAL NOT NULL,
            FOREIGN KEY (project_id) REFERENCES global_projects(id)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS global_sessions (
            session_id TEXT PRIMARY KEY,
            ai_id TEXT,
            origin_project_id TEXT,
            current_project_id TEXT,
            instance_id TEXT,
            status TEXT DEFAULT 'active',
            parent_session_id TEXT,
            created_at REAL,
            last_activity REAL,
            closed_at REAL,
            FOREIGN KEY (origin_project_id) REFERENCES global_projects(id),
            FOREIGN KEY (current_project_id) REFERENCES global_projects(id)
        )
    """)
    ensure_global_sessions_closed_at(cursor)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_global_sessions_instance
        ON global_sessions(instance_id, status)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_global_sessions_project
        ON global_sessions(current_project_id)
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entity_artifacts (
            id TEXT PRIMARY KEY,
            artifact_type TEXT NOT NULL,
            artifact_id TEXT NOT NULL,
            artifact_source TEXT,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            relationship TEXT DEFAULT 'about',
            relevance REAL DEFAULT 1.0,
            discovered_via TEXT,
            engagement_id TEXT,
            transaction_id TEXT,
            created_at REAL,
            created_by_ai TEXT,
            UNIQUE(artifact_type, artifact_id, entity_type, entity_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_entity_artifacts_entity
        ON entity_artifacts(entity_type, entity_id)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_entity_artifacts_transaction
        ON entity_artifacts(transaction_id)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_entity_artifacts_engagement
        ON entity_artifacts(engagement_id)
    """)
    # entity_registry: the global directory of first-class entities
    # (project, contact, organization, engagement, user, …). Backs the
    # Practice Model surface (entity-list / entity-show / entity-walk /
    # entity-search).
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entity_registry (
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            display_name TEXT NOT NULL,
            description TEXT,
            source_db TEXT NOT NULL,
            source_table TEXT NOT NULL,
            emoji_state TEXT,
            status TEXT DEFAULT 'active',
            created_at REAL NOT NULL,
            updated_at REAL,
            metadata TEXT,
            PRIMARY KEY (entity_type, entity_id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_entity_registry_type ON entity_registry(entity_type)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_entity_registry_status ON entity_registry(status)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_entity_registry_emoji ON entity_registry(emoji_state)")
    # entity_memberships: M:N typed relationships between entities
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entity_memberships (
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            group_type TEXT NOT NULL,
            group_id TEXT NOT NULL,
            role TEXT,
            joined_at REAL NOT NULL,
            left_at REAL,
            created_at REAL NOT NULL,
            notes TEXT,
            PRIMARY KEY (entity_type, entity_id, group_type, group_id)
        )
    """)
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_entity_memberships_member ON entity_memberships(entity_type, entity_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_entity_memberships_group ON entity_memberships(group_type, group_id)"
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_entity_memberships_active ON entity_memberships(left_at)")

    # is_primary: disambiguates which membership is canonical when an entity
    # has multiple active memberships of the same group_type (e.g. a contact
    # who seat-holds at two sibling orgs). NULL (default) = undisambiguated —
    # readers fall back to "latest joined_at wins" (get_contact_org_map).
    # Additive ALTER (no migration runner) — CREATE TABLE above won't have it
    # on an existing DB.
    existing_membership_cols = {row[1] for row in cursor.execute("PRAGMA table_info(entity_memberships)").fetchall()}
    if "is_primary" not in existing_membership_cols:
        cursor.execute("ALTER TABLE entity_memberships ADD COLUMN is_primary INTEGER")

    # Engagement substrate — vendored so a fresh install without
    # empirica-workspace still gets the tables the engagement CLI + daemon read.
    _apply_engagement_substrate(cursor)
    conn.commit()


# ── Engagement substrate ─────────────────────────────────────────────────────
# Vendored from empirica-workspace's canonical schema so empirica core can stand
# the engagement substrate up on a fresh, workspace-less install (empirica core
# does not depend on the empirica-workspace package). Canonical source of truth:
#   - empirica_workspace/data/workspace_schema.py   (the 3 definition tables)
#   - empirica_workspace/data/workspace_database.py  (_seed_engagement_domains)
# Parity is asserted by tests/test_engagement_substrate_schema.py (drift-guard).

_DEFAULT_ENGAGEMENT_DOMAINS = [
    # Canonical-4 (David 2026-07-13): the most-generic business functions.
    # sales/security/infra/onboarding are TYPES/stages UNDER these, not domains.
    # Mirrors empirica-workspace canonical seed (parity drift-guard).
    (
        "outreach",
        "Outreach",
        "Outbound prospecting, audience cultivation, sales pipeline (sales is a type under outreach)",
    ),
    ("communication", "Communication", "Communications, PR, messaging (content is a type under comms/outreach)"),
    ("support", "Support", "After-sales service, ticket triage; onboarding/security/infra are types under support"),
    ("financial", "Financial", "Billing, payments, finance operations"),
]

_DEFAULT_ENGAGEMENT_STAGES = [
    # outreach funnel (covers the sales pipeline: lead -> qualified -> proposing -> negotiating)
    ("outreach.lead", "outreach", "Lead", 10),
    ("outreach.qualified", "outreach", "Qualified", 20),
    ("outreach.engaged", "outreach", "Engaged", 30),
    ("outreach.proposing", "outreach", "Proposing", 40),
    ("outreach.negotiating", "outreach", "Negotiating", 50),
    # support ticket funnel
    ("support.new", "support", "New", 10),
    ("support.triaged", "support", "Triaged", 20),
    ("support.in_progress", "support", "In progress", 30),
    ("support.waiting_customer", "support", "Waiting customer", 40),
    # Terminal stage (5-tuple: trailing is_terminal=1). Lockstep with
    # empirica-workspace canonical seed (parity drift-guard).
    ("support.resolved", "support", "Resolved", 50, 1),
    # onboarding re-homed from its own domain -> stages under support
    # (David 2026-07-13: onboarding is after-sales service = support; prime org-scoped case)
    ("support.onboarding_kickoff", "support", "Onboarding kickoff", 15),
    ("support.onboarding_provisioning", "support", "Onboarding provisioning", 25),
    ("support.onboarding_live", "support", "Onboarding live", 45, 1),  # terminal: provisioning complete
]

# Engagement enums — enforced app-side. The engagement is an OPERATIONAL row
# (sqlite ALTER can't add CHECK), so lifecycle/outcome validity lives at the repo
# layer; domain/stage validity is checked against the definition tables.
ENGAGEMENT_LIFECYCLE_STATES = frozenset({"planned", "open", "in_progress", "blocked", "closed"})
# States off the default-active feed, for two distinct reasons (SER#183 part-2:
# the org/contact drill is a "who are we working with now" view). PRE-ACTIVE:
# planned — queued but not started. TERMINAL: closed — done. The active feed is
# the complement, {open, in_progress, blocked}; the full set (incl. planned +
# closed) is reached via an explicit lifecycle_state or the ``all`` sentinel.
ENGAGEMENT_PREACTIVE_STATES = frozenset({"planned"})
ENGAGEMENT_TERMINAL_STATES = frozenset({"closed"})
ENGAGEMENT_DEFAULT_EXCLUDED_STATES = ENGAGEMENT_PREACTIVE_STATES | ENGAGEMENT_TERMINAL_STATES
# The legacy `status` column mirrors the lifecycle (the CRM vocabulary is planned, active, blocked, completed, lost, deferred).
_ENGAGEMENT_CLOSED_STATUS = {"lost": "lost", "defer": "deferred"}  # any other outcome closes as "completed"
_ENGAGEMENT_OPEN_STATUS = {"planned": "planned", "blocked": "blocked"}  # open and in_progress are "active"
ENGAGEMENT_OUTCOMES = frozenset({"won", "lost", "resolved", "wont_fix", "defer", "superseded"})


def _seed_engagement_domains(cursor: sqlite3.Cursor) -> None:
    """Seed the 6 default engagement domains + 24 stages (idempotent INSERT OR
    IGNORE). Mirrors empirica-workspace WorkspaceDatabase._seed_engagement_domains."""
    now = time.time()
    for did, dn, desc in _DEFAULT_ENGAGEMENT_DOMAINS:
        cursor.execute(
            "INSERT OR IGNORE INTO domain_definitions "
            "(domain_id, display_name, description, visibility, created_at) VALUES (?, ?, ?, ?, ?)",
            (did, dn, desc, "public", now),
        )
    for stage in _DEFAULT_ENGAGEMENT_STAGES:
        sid, dom, dn, ordi = stage[0], stage[1], stage[2], stage[3]
        is_terminal = stage[4] if len(stage) > 4 else 0  # optional 5th elem
        cursor.execute(
            "INSERT OR IGNORE INTO stage_definitions "
            "(stage_id, domain, display_name, ordinal, is_terminal, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (sid, dom, dn, ordi, is_terminal, now),
        )


def _apply_engagement_substrate(cursor: sqlite3.Cursor) -> None:
    """Create the engagement-substrate tables + seed default domains/stages.

    Idempotent: CREATE TABLE IF NOT EXISTS (first-wins → converges with
    empirica-workspace's ALTER-based evolution if both run) + INSERT OR IGNORE
    seeds. The minimal engagements CREATE inlines the sidecar cols
    (lifecycle_state/stage/domain/updated_at) and omits the contacts FK; the
    lifecycle_state / outcome / domain enums are enforced at the API layer
    (sqlite ALTER can't add CHECK)."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS domain_definitions (
            domain_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            description TEXT,
            visibility TEXT DEFAULT 'local' CHECK (visibility IN ('local', 'shared', 'public')),
            created_at REAL NOT NULL,
            created_by_ai_id TEXT
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS stage_definitions (
            stage_id TEXT PRIMARY KEY,
            domain TEXT NOT NULL,
            display_name TEXT NOT NULL,
            ordinal INTEGER NOT NULL,
            is_terminal INTEGER DEFAULT 0,
            expected_outcomes TEXT,
            created_at REAL NOT NULL,
            UNIQUE(domain, ordinal),
            UNIQUE(domain, display_name)
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS practice_domains (
            practice_id TEXT NOT NULL,
            domain_id TEXT NOT NULL,
            joined_at REAL NOT NULL,
            left_at REAL,
            PRIMARY KEY (practice_id, domain_id),
            FOREIGN KEY (domain_id) REFERENCES domain_definitions(domain_id)
        )
        """
    )
    # Minimal engagements (sidecar cols inline, no contacts FK).
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS engagements (
            engagement_id TEXT PRIMARY KEY,
            contact_id TEXT,
            project_id TEXT,
            title TEXT NOT NULL,
            description TEXT,
            engagement_type TEXT DEFAULT 'outreach',
            started_at REAL,
            ended_at REAL,
            status TEXT DEFAULT 'active',
            outcome TEXT,
            lifecycle_state TEXT DEFAULT 'open',
            stage TEXT,
            domain TEXT,
            created_at REAL,
            created_by_ai_id TEXT,
            updated_at REAL
        )
        """
    )
    # Additive migration (self-heal on open). CREATE TABLE IF NOT EXISTS is a
    # no-op when an OLD engagements table exists — one created before the E1
    # sidecar columns (lifecycle_state/stage/domain/updated_at, commit 3af4815) —
    # so those columns are never added, and the idx_engagements_lifecycle index
    # below then HARD-CRASHES with `no such column: lifecycle_state` on every
    # workspace-DB open (session-create / project-switch / auto-init all fail).
    # PRAGMA the actual columns and ALTER-ADD any missing sidecar column BEFORE
    # the index block. sqlite ALTER ADD COLUMN can't carry a CHECK; the enums are
    # enforced at the API layer, matching the CREATE above.
    _existing_engagement_cols = {row[1] for row in cursor.execute("PRAGMA table_info(engagements)").fetchall()}
    for _col, _ddl in (
        ("lifecycle_state", "lifecycle_state TEXT DEFAULT 'open'"),
        ("stage", "stage TEXT"),
        ("domain", "domain TEXT"),
        ("updated_at", "updated_at REAL"),
        ("outcome", "outcome TEXT"),
        ("engagement_type", "engagement_type TEXT DEFAULT 'outreach'"),
    ):
        if _col not in _existing_engagement_cols:
            cursor.execute(f"ALTER TABLE engagements ADD COLUMN {_ddl}")
    for idx in (
        "CREATE INDEX IF NOT EXISTS idx_stage_def_domain ON stage_definitions(domain, ordinal)",
        "CREATE INDEX IF NOT EXISTS idx_practice_domains_practice ON practice_domains(practice_id)",
        "CREATE INDEX IF NOT EXISTS idx_practice_domains_active ON practice_domains(left_at)",
        "CREATE INDEX IF NOT EXISTS idx_engagements_lifecycle ON engagements(lifecycle_state)",
        "CREATE INDEX IF NOT EXISTS idx_engagements_domain ON engagements(domain)",
        "CREATE INDEX IF NOT EXISTS idx_engagements_stage ON engagements(stage)",
    ):
        cursor.execute(idx)
    _seed_engagement_domains(cursor)


#: What core writes into `entity_registry.source_table`, always.
#:
#: **Core does not know workspace's tables.** David's ruling 2026-08-21, taken as a
#: clean break rather than a shared map: core owns the registry SPINE, workspace
#: authors CRM detail, and whoever writes the detail row is the one that repoints
#: the entity at it. An interim fix here carried a `contact -> contacts.contact_id`
#: map so core could name the right table — that fixed the defect and made core
#: hardcode another practice's schema, which is the coupling the boundary exists to
#: prevent: a column rename over there would silently degrade a pointer over here
#: with nothing to announce it.
#:
#: `entity_registry` is self-referential and TRUE — for a core-minted entity the
#: registry row IS the record so far. It is not a placeholder: a consumer that
#: dereferences it finds the row it already has, rather than a table that does not
#: exist.
#:
#: What the old behaviour cost, measured on the live registry 2026-08-21:
#:
#:     source_db=workspace  source_table=practitioner_presence   57 rows   never created, anywhere
#:     source_db=workspace  source_table=engagement              34 rows   real table is `engagements`
#:     source_db=workspace  source_table=organization            24 rows   real table is `organizations`
#:
#: 115 rows naming a table absent from the database they name, from
#: `source_table=entity_type` in the mint. The type is not the table — and under
#: this ruling core names neither.
SPINE_SOURCE_TABLE = "entity_registry"


class WorkspaceDBRepository(BaseRepository):
    """Repository for workspace.db — the global project registry."""

    def __init__(self, conn: sqlite3.Connection):
        super().__init__(conn)

    @classmethod
    def open(cls, ensure_schema: bool = True) -> "WorkspaceDBRepository":
        """Open workspace.db and return a repository instance.

        Creates the database directory and schema if needed.
        The caller should close the connection when done (or use as context manager).

        Args:
            ensure_schema: If True, create tables if they don't exist.

        Returns:
            WorkspaceDBRepository instance
        """
        db_path = _get_workspace_db_path()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        if ensure_schema:
            _ensure_workspace_schema(conn)
        return cls(conn)

    def close(self):
        """Close the database connection."""
        if self.conn:
            self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc_val, _exc_tb):
        self.close()
        return False

    # --- global_projects ---

    def get_project_by_path(self, trajectory_path: str) -> dict[str, Any] | None:
        """Look up a project by its filesystem path (the stable key)."""
        cursor = self._execute(
            "SELECT * FROM global_projects WHERE trajectory_path = ? AND status = 'active'", (str(trajectory_path),)
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_project_by_id(self, project_id: str) -> dict[str, Any] | None:
        """Look up a project by UUID."""
        cursor = self._execute("SELECT * FROM global_projects WHERE id = ?", (project_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_project_by_name(self, name: str) -> dict[str, Any] | None:
        """Look up a project by name (case-insensitive)."""
        cursor = self._execute(
            "SELECT * FROM global_projects WHERE LOWER(name) = LOWER(?) AND status = 'active'", (name,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    def list_projects(self, status: str = "active") -> list[dict[str, Any]]:
        """List all projects with given status."""
        cursor = self._execute(
            "SELECT * FROM global_projects WHERE status = ? ORDER BY updated_timestamp DESC", (status,)
        )
        return [dict(row) for row in cursor.fetchall()]

    def upsert_project(
        self,
        project_id: str,
        name: str,
        trajectory_path: str,
        description: str = "",
        git_remote_url: str = "",
        git_branch: str = "main",
        status: str = "active",
        project_type: str | None = None,
        metadata: str | None = None,
    ) -> None:
        """Insert or update a project in the global registry."""
        from empirica.config.path_resolver import canonical_trajectory_path

        # SECOND writer of this table. `ON CONFLICT(id)` dedupes on the UUID, so this
        # path cannot duplicate a row for one project — but it can store a
        # non-canonical spelling, which makes the row a landmine for the OTHER writer
        # (whose lookup is a string equality on this column) and for any future dedup.
        # One spelling, enforced at both write sites.
        trajectory_path = canonical_trajectory_path(trajectory_path)
        now = time.time()
        self._execute(
            """INSERT INTO global_projects
               (id, name, description, trajectory_path, git_remote_url, git_branch,
                status, project_type, metadata, created_timestamp, updated_timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   name = excluded.name,
                   description = excluded.description,
                   trajectory_path = excluded.trajectory_path,
                   git_remote_url = excluded.git_remote_url,
                   git_branch = excluded.git_branch,
                   status = excluded.status,
                   project_type = COALESCE(excluded.project_type, global_projects.project_type),  -- NULL never erases a classification
                   metadata = excluded.metadata,
                   updated_timestamp = excluded.updated_timestamp
            """,
            (
                project_id,
                name,
                description,
                str(trajectory_path),
                git_remote_url,
                git_branch,
                status,
                project_type,
                metadata,
                now,
                now,
            ),
        )
        self.commit()

    def project_references(self, project_id: str) -> dict[str, Any]:
        """What still points at this project — SQL rows AND Qdrant collections.

        The Qdrant half is not thoroughness for its own sake. Deleting a project
        row while leaving its collections is precisely how orphaned collections
        are minted: 13 of them, holding 264 points, were removed from this box on
        2026-09-05, every one created by a registry row disappearing out from
        under its vectors. A reference check that asks SQL and ignores Qdrant
        would manufacture that residue deliberately, and report success.

        Returns counts only — the caller decides what refusing means.
        """
        refs: dict[str, Any] = {"entity_registry": 0, "entity_memberships": 0, "qdrant_collections": []}

        # The project's OWN registry row (entity_type 'project') is not a reference to it: it is the
        # same practice, indexed. Counting it made every hard delete refuse, because `entity-delete`
        # needs that row to exist before it will even start, so the refusal could never be cleared
        # except with --force, which leaves that very row behind (ecodex, 2026-10-03). Anything ELSE
        # that carries the id still blocks.
        for table, column, extra in (
            ("entity_registry", "entity_id", " AND entity_type != 'project'"),
            ("entity_memberships", "group_id", ""),
        ):
            try:
                row = self._execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?{extra}", (project_id,)).fetchone()
                refs[table] = row[0] if row else 0
            except Exception as e:  # table may not exist on an older schema
                refs[table] = f"unavailable: {type(e).__name__}"

        # Qdrant is optional infrastructure — an unreachable backend must report
        # UNKNOWN rather than zero, or "no collections found" becomes a licence
        # to delete issued by a service that was never asked.
        try:
            import json as _json
            import urllib.request as _url

            from empirica.core.qdrant import connection as _qc

            base = _qc.store_url(project_id)  # the store this project's vectors are written to (goal 6f1e9bb6)
            with _url.urlopen(f"{base}/collections", timeout=5) as resp:
                names = [c["name"] for c in _json.loads(resp.read())["result"]["collections"]]
            held = [n for n in names if n.startswith(f"project_{project_id}_")]
            if not held and _qc.is_local_fallback(base, project_id):
                # The local server's store answered because nothing else did. Its "none" may mean a Qdrant at 6333 that holds
                # this project's collections is down, so it is unknown, not zero (1.16.0 sweep, a34eef6d).
                refs["qdrant_collections"] = None
                refs["qdrant_error"] = (
                    "only the local server's fallback store answered, and it holds none of this project's collections; a "
                    "Qdrant that holds them may be down"
                )
            else:
                refs["qdrant_collections"] = held
        except Exception as e:
            refs["qdrant_collections"] = None
            refs["qdrant_error"] = f"{type(e).__name__}: {e}"

        return refs

    def delete_project(self, project_id: str, *, force: bool = False) -> dict[str, Any]:
        """Remove a project from the global registry. REFUSES on live references.

        This is the DELETE half of `upsert_project`, and it lives here for that
        reason: whoever owns the write owns the delete. `entity-delete` routes to
        this rather than reaching into `global_projects` itself — an index verb
        that mutates a detail table has made itself an owner, which is the
        boundary violation rather than the fix (ecodex, 2026-09-05).

        Refusing NAMES what was found. `force=True` proceeds anyway but still
        reports, because an operator who overrides a refusal should see exactly
        what they overrode. An unreachable Qdrant always refuses without force:
        unknown is not zero.
        """
        refs = self.project_references(project_id)

        # Two things block, and they are DIFFERENT questions: a reference that
        # exists, and a reference we could not ask about. Both must refuse.
        #
        # The first cut asked only the first question. It filtered on
        # `v if isinstance(v, (int, list)) else 0`, so a SQL table that could not
        # be read came back as the string "unavailable: OperationalError", failed
        # the isinstance test, and was scored 0 — indistinguishable from "no rows
        # point here". The Qdrant half of the very same function got this right
        # and refused on None. So a box on an older schema, where
        # `entity_registry` does not exist, would have deleted the project row
        # with its references never checked, and reported a clean success.
        #
        # `unknown is not zero` has to hold for EVERY backend the check consults,
        # not the one whose failure mode was in mind when it was written.
        unknown = [k for k, v in refs.items() if k != "qdrant_error" and (v is None or isinstance(v, str))]
        blocking = {k: v for k, v in refs.items() if isinstance(v, (int, list)) and v}

        if (blocking or unknown) and not force:
            # Name BOTH causes when both apply. The first cut used if/else, so a
            # refusal that was partly "references exist" and partly "could not
            # check" reported only the first — and an operator resolving the
            # named references would hit the same refusal again with no new
            # information about why.
            reasons = []
            if blocking:
                reasons.append(f"references remain ({blocking})")
            if unknown:
                reasons.append(
                    f"could not check {', '.join(unknown)} "
                    f"({refs.get('qdrant_error') or 'see the references block'}) — unknown is not zero, "
                    "and deleting on an unchecked reference is how orphans are made"
                )
            return {
                "ok": False,
                "deleted": False,
                "project_id": project_id,
                "references": refs,
                "unchecked": unknown,
                "error": (
                    f"REFUSING to delete project {project_id}: "
                    + "; ".join(reasons)
                    + ". Resolve them, or pass force to proceed and accept the residue."
                ),
            }

        row = self._execute("SELECT COUNT(*) FROM global_projects WHERE id = ?", (project_id,)).fetchone()
        if not row or not row[0]:
            # Absent is not deleted. Reporting a no-op as a cleanup is the class
            # this repo has removed repeatedly.
            return {"ok": True, "deleted": False, "project_id": project_id, "reason": "no such project row"}

        self._execute("DELETE FROM global_projects WHERE id = ?", (project_id,))
        self.commit()
        return {"ok": True, "deleted": True, "project_id": project_id, "references": refs, "forced": force}

    def update_project_stats(
        self,
        project_id: str,
        total_transactions: int | None = None,
        total_findings: int | None = None,
        total_unknowns: int | None = None,
        total_dead_ends: int | None = None,
        total_goals: int | None = None,
        last_transaction_id: str | None = None,
        last_transaction_timestamp: float | None = None,
    ) -> None:
        """Update project statistics (transaction counts, last activity).

        Only non-None parameters are updated. Also sets updated_timestamp.

        Args:
            project_id: UUID of the project to update.
            total_transactions: Cumulative transaction count.
            total_findings: Cumulative finding count.
            total_unknowns: Cumulative unknown count.
            total_dead_ends: Cumulative dead-end count.
            total_goals: Cumulative goal count.
            last_transaction_id: UUID of the most recent transaction.
            last_transaction_timestamp: Epoch timestamp of the most recent transaction.
        """
        updates = []
        params = []
        if total_transactions is not None:
            updates.append("total_transactions = ?")
            params.append(total_transactions)
        if total_findings is not None:
            updates.append("total_findings = ?")
            params.append(total_findings)
        if total_unknowns is not None:
            updates.append("total_unknowns = ?")
            params.append(total_unknowns)
        if total_dead_ends is not None:
            updates.append("total_dead_ends = ?")
            params.append(total_dead_ends)
        if total_goals is not None:
            updates.append("total_goals = ?")
            params.append(total_goals)
        if last_transaction_id is not None:
            updates.append("last_transaction_id = ?")
            params.append(last_transaction_id)
        if last_transaction_timestamp is not None:
            updates.append("last_transaction_timestamp = ?")
            params.append(last_transaction_timestamp)

        if not updates:
            return

        updates.append("updated_timestamp = ?")
        params.append(time.time())
        params.append(project_id)

        self._execute(f"UPDATE global_projects SET {', '.join(updates)} WHERE id = ?", tuple(params))
        self.commit()

    # --- instance_bindings ---

    def get_instance_binding(self, instance_id: str) -> dict[str, Any] | None:
        """Get the project binding for a TMUX pane instance."""
        cursor = self._execute("SELECT * FROM instance_bindings WHERE instance_id = ?", (instance_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def set_instance_binding(self, instance_id: str, project_id: str, project_path: str) -> None:
        """Bind a TMUX pane instance to a project."""
        self._execute(
            """INSERT INTO instance_bindings (instance_id, project_id, project_path, bound_timestamp)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(instance_id) DO UPDATE SET
                   project_id = excluded.project_id,
                   project_path = excluded.project_path,
                   bound_timestamp = excluded.bound_timestamp
            """,
            (instance_id, project_id, str(project_path), time.time()),
        )
        self.commit()

    # --- global_sessions ---

    def register_session(
        self,
        session_id: str,
        ai_id: str,
        project_id: str,
        instance_id: str | None = None,
        parent_session_id: str | None = None,
    ) -> None:
        """Register a session in the global session registry."""
        now = time.time()
        self._execute(
            """INSERT INTO global_sessions
               (session_id, ai_id, origin_project_id, current_project_id,
                instance_id, status, parent_session_id, created_at, last_activity)
               VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)
               ON CONFLICT(session_id) DO UPDATE SET
                   last_activity = excluded.last_activity,
                   current_project_id = excluded.current_project_id,
                   instance_id = excluded.instance_id
            """,
            (session_id, ai_id, project_id, project_id, instance_id, parent_session_id, now, now),
        )
        self.commit()

    # --- entity_artifacts ---

    def add_entity_artifact(
        self,
        artifact_id: str,
        artifact_type: str,
        artifact_source: str,
        entity_type: str,
        entity_id: str,
        relationship: str = "about",
        relevance: float = 1.0,
        discovered_via: str | None = None,
        engagement_id: str | None = None,
        transaction_id: str | None = None,
        created_by_ai: str | None = None,
    ) -> str | None:
        """Link an artifact to a CRM entity. Returns the link ID or None on conflict."""
        import uuid

        link_id = str(uuid.uuid4())
        try:
            self._execute(
                """INSERT INTO entity_artifacts
                   (id, artifact_type, artifact_id, artifact_source, entity_type, entity_id,
                    relationship, relevance, discovered_via, engagement_id, transaction_id,
                    created_at, created_by_ai)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    link_id,
                    artifact_type,
                    artifact_id,
                    artifact_source,
                    entity_type,
                    entity_id,
                    relationship,
                    relevance,
                    discovered_via,
                    engagement_id,
                    transaction_id,
                    time.time(),
                    created_by_ai,
                ),
            )
            self.commit()
            return link_id
        except sqlite3.IntegrityError:
            return None

    def get_entity_artifacts_by_transaction(self, transaction_id: str) -> list[dict[str, Any]]:
        """Get all entity-artifact links for a given transaction."""
        cursor = self._execute("SELECT * FROM entity_artifacts WHERE transaction_id = ?", (transaction_id,))
        return [dict(row) for row in cursor.fetchall()]

    def get_entity_artifacts_by_entity(
        self,
        entity_type: str,
        entity_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Get all artifact links for a specific entity."""
        cursor = self._execute(
            """SELECT * FROM entity_artifacts
               WHERE entity_type = ? AND entity_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (entity_type, entity_id, limit),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_entity_artifacts_by_engagement(
        self,
        engagement_id: str,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Get all artifact links for a specific engagement."""
        cursor = self._execute(
            """SELECT * FROM entity_artifacts
               WHERE engagement_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (engagement_id, limit),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_artifacts_for_entity(
        self,
        entity_id: str,
        *,
        entity_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Scoped artifacts for an entity (canonical-model Gap B) — the DIRECT
        entity_artifacts pointers WHERE entity_id=?, newest first. Each row carries
        ``artifact_type`` + ``artifact_source`` (the §5 fields the extension needs
        to resolve + render the artifact). ``entity_type`` is optional: entity_ids
        are prefix-unique (eng-/c-/o-) so the id alone usually suffices — pass it to
        disambiguate. Empty list when the entity has none.

        Membership-transitive scoping (an entity's members' artifacts) is a
        deferred v2 — its exact relation/direction lives in canonical-model §5,
        which this method intentionally does not guess at.
        """
        where = ["entity_id = ?"]
        params: list[Any] = [entity_id]
        if entity_type:
            where.append("entity_type = ?")
            params.append(entity_type)
        params.append(limit)
        cursor = self._execute(
            f"""SELECT artifact_type, artifact_id, artifact_source, relationship,
                       relevance, engagement_id, discovered_via, created_at, created_by_ai
                FROM entity_artifacts
                WHERE {" AND ".join(where)}
                ORDER BY created_at DESC LIMIT ?""",
            tuple(params),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_entity_types(self, entity_id: str) -> list[str]:
        """EVERY type registered for this id, sorted. Empty list when absent.

        The plural is the point. This replaced `get_entity_type`, which ran the
        same query with `LIMIT 1` and no `ORDER BY`, documented itself as
        returning the "first match", and had exactly one caller that echoed the
        result back to the client as the entity's type.

        Under a colliding id that asserted a guess as fact, and it did so
        undetectably: the artifacts returned alongside ARE correctly scoped to
        whichever type got picked, so the response is internally consistent. A
        consumer has nothing to compare against. "Arbitrary but coherent" is the
        hardest kind of wrong answer to notice.

        Returning the set moves the decision to the caller, who is the only one
        who knows whether ambiguity is tolerable — and makes it possible to SAY
        the id is ambiguous instead of silently picking.
        """
        rows = self._execute(
            "SELECT DISTINCT entity_type FROM entity_registry WHERE entity_id = ? ORDER BY entity_type",
            (entity_id,),
        ).fetchall()
        return [row["entity_type"] for row in rows]

    def get_entity_type(self, entity_id: str) -> str | None:
        """Single type for an id, or None when absent OR AMBIGUOUS.

        Kept for callers that genuinely want "the type, if there is exactly one".
        The change from the old behaviour: a collision now yields None rather than
        an arbitrary pick, so the caller cannot mistake a guess for a fact. Use
        `get_entity_types` when you need to tell absent from ambiguous.
        """
        types = self.get_entity_types(entity_id)
        return types[0] if len(types) == 1 else None

    def get_scoped_artifacts(
        self,
        entity_id: str,
        entity_type: str | None,
        *,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Scoped artifacts for an entity (Gap B, §5b) = its DIRECT entity_artifacts
        UNION its one-hop MEMBERS' direct artifacts — container→members, fan DOWN
        only, exactly one hop.

        The member junction differs by the container's type (§5b):
          - ``engagement`` → its contacts, via ``engagement_contacts`` (left_at IS NULL)
          - ``organization`` → its contacts + engagements, via ``entity_memberships``
            (group_type='organization', left_at IS NULL)
          - ``contact`` / other / unknown → leaf: direct only, no transitive

        Deduped by (artifact_type, artifact_id), DIRECT winning; each transitive row
        carries ``via`` = the member entity_id it came from (``None`` for direct).
        Deeper walks (a member's other containers) belong to the workspace
        graph-walker, not this endpoint.
        """
        out: list[dict[str, Any]] = []
        seen: set[tuple[Any, Any]] = set()

        def _add(rows: list[dict[str, Any]], via: str | None) -> None:
            for a in rows:
                key = (a.get("artifact_type"), a.get("artifact_id"))
                if key in seen:
                    continue
                seen.add(key)
                row = dict(a)
                row["via"] = via
                out.append(row)

        # Direct first — wins on dedupe.
        _add(self.get_artifacts_for_entity(entity_id, entity_type=entity_type, limit=limit), None)

        # One-hop members (fan DOWN by the container's type).
        members: list[tuple[str, str]] = []
        if entity_type == "engagement" and self._table_exists("engagement_contacts"):
            cur = self._execute(
                "SELECT contact_id FROM engagement_contacts WHERE engagement_id = ? AND left_at IS NULL",
                (entity_id,),
            )
            members = [("contact", r["contact_id"]) for r in cur.fetchall()]
        elif entity_type == "organization":
            cur = self._execute(
                "SELECT entity_type, entity_id FROM entity_memberships "
                "WHERE group_type = 'organization' AND group_id = ? AND left_at IS NULL",
                (entity_id,),
            )
            members = [(r["entity_type"], r["entity_id"]) for r in cur.fetchall()]

        for m_type, m_id in members:
            _add(self.get_artifacts_for_entity(m_id, entity_type=m_type, limit=limit), m_id)

        return out

    def count_entity_artifacts(self, entity_type: str, entity_id: str) -> int:
        """Count artifact links for an entity (list projection linked_artifact_count).

        Uses idx_entity_artifacts_entity.
        """
        cursor = self._execute(
            "SELECT COUNT(*) AS n FROM entity_artifacts WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        )
        row = cursor.fetchone()
        return int(row["n"]) if row else 0

    # --- entity_registry / entity_memberships (CLI surface backing) ---

    def list_entities(
        self,
        entity_type: str | None = None,
        status: str = "active",
        parent_org: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List entities from the registry.

        Args:
            entity_type: Optional filter by entity_type (project, contact, ...).
                         None = all types.
            status: 'active' (default), 'inactive', 'archived', or 'all'.
            parent_org: Optional org_id — scope to CONTACTS affiliated with that
                        organization. Backed by entity_memberships (the populated,
                        vendored contact→org linkage: group_type='organization',
                        left_at IS NULL = active affiliation). NOTE: the
                        workspace `contact_organizations` junction is unpopulated;
                        entity_memberships is the canonical live source and is
                        consistent with the org→engagement ticket_of scoping. An
                        unknown org matches nothing → honest-empty (no leak).
                        Implies a contact scope; pairing it with a non-contact
                        entity_type returns []. `is_primary` is not expressible
                        via entity_memberships, so scope = any active affiliation.
            limit: Max rows to return.
        """
        params: list[Any] = []
        where: list[str] = []
        join = ""
        if parent_org is not None:
            if entity_type not in (None, "contact"):
                return []  # parent_org is a contact filter; other types can't match
            join = " JOIN entity_memberships m ON m.entity_type = e.entity_type AND m.entity_id = e.entity_id"
            where.append("e.entity_type = 'contact'")
            where.append("m.group_type = 'organization' AND m.group_id = ? AND m.left_at IS NULL")
            params.append(parent_org)
        elif entity_type:
            where.append("e.entity_type = ?")
            params.append(entity_type)
        if status != "all":
            where.append("e.status = ?")
            params.append(status)
        where_clause = ("WHERE " + " AND ".join(where)) if where else ""
        params.append(limit)
        cursor = self._execute(
            f"SELECT e.* FROM entity_registry e{join} {where_clause} "
            "ORDER BY e.updated_at DESC, e.created_at DESC LIMIT ?",
            tuple(params),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_entity(self, entity_type: str, entity_id: str) -> dict[str, Any] | None:
        """Get a single entity by (type, id). Returns None if not found.

        Supports prefix-match on entity_id (8+ chars) when no exact match —
        same convention as subtask UUID resolution.
        """
        cursor = self._execute(
            "SELECT * FROM entity_registry WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        )
        row = cursor.fetchone()
        if row:
            return dict(row)
        if len(entity_id) >= 4:
            cursor = self._execute(
                "SELECT * FROM entity_registry WHERE entity_type = ? AND entity_id LIKE ? "
                "ORDER BY created_at DESC LIMIT 2",
                (entity_type, f"{entity_id}%"),
            )
            rows = cursor.fetchall()
            if len(rows) == 1:
                return dict(rows[0])
        return None

    def upsert_entity(
        self,
        entity_type: str,
        entity_id: str,
        display_name: str,
        source_db: str,
        source_table: str,
        description: str | None = None,
        emoji_state: str | None = None,
        status: str = "active",
        metadata: str | None = None,
        preserve_existing: bool = False,
    ) -> None:
        """Insert or update an entity_registry row by (entity_type, entity_id).

        Used by sync paths that mirror authoritative data from external
        systems (e.g. cortex's mesh_sharing_agreements → entity_registry).
        Idempotent: calling twice with the same values is a no-op on the
        second call other than the updated_at timestamp.

        ``preserve_existing`` (default False — today's overwrite semantics, so
        every existing caller is unchanged) makes the descriptive columns
        CARRY FORWARD: a None argument keeps whatever is stored instead of
        nulling it. Required by any path that registers an entity which may
        ALREADY be registered — otherwise the conflict clause blind-writes NULL
        over fields the caller never intended to touch.

        Measured 2026-08-17: repairing a registry-only engagement orphan (create
        the missing sidecar, which registers) destroyed the registry row's
        description AND its metadata — severity and assignee — because
        create_engagement passes no metadata at all. Flagged by
        empirica-autonomy as a constraint on the coming repair verb; it was
        already live in the create path.
        """
        now = time.time()
        if preserve_existing:
            conflict_clause = """
                display_name = COALESCE(excluded.display_name, entity_registry.display_name),
                description = COALESCE(excluded.description, entity_registry.description),
                source_db = excluded.source_db,
                source_table = excluded.source_table,
                emoji_state = COALESCE(excluded.emoji_state, entity_registry.emoji_state),
                status = excluded.status,
                updated_at = excluded.updated_at,
                metadata = COALESCE(excluded.metadata, entity_registry.metadata)
            """
        else:
            conflict_clause = """
                display_name = excluded.display_name,
                description = excluded.description,
                source_db = excluded.source_db,
                source_table = excluded.source_table,
                emoji_state = excluded.emoji_state,
                status = excluded.status,
                updated_at = excluded.updated_at,
                metadata = excluded.metadata
            """
        self._execute(
            f"""
            INSERT INTO entity_registry
                (entity_type, entity_id, display_name, description, source_db,
                 source_table, emoji_state, status, created_at, updated_at, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_type, entity_id) DO UPDATE SET
                {conflict_clause}
            """,
            (
                entity_type,
                entity_id,
                display_name,
                description,
                source_db,
                source_table,
                emoji_state,
                status,
                now,
                now,
                metadata,
            ),
        )
        self.commit()

    def update_entity_metadata(self, entity_type: str, entity_id: str, patch: dict[str, Any]) -> bool:
        """Merge ``patch`` into an entity's metadata JSON (read-merge-write).

        Keys with a None value are removed; others overwrite. Returns False if
        the entity doesn't exist. Used by the engagements PATCH triage path
        (severity / assignee writes on an existing engagement). Does NOT touch
        org_display — that stays read-synthesized from the ticket_of edge.
        """
        cur = self._execute(
            "SELECT metadata FROM entity_registry WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        )
        row = cur.fetchone()
        if row is None:
            return False
        meta: dict[str, Any] = {}
        if row["metadata"]:
            try:
                parsed = json.loads(row["metadata"])
                if isinstance(parsed, dict):
                    meta = parsed
            except (ValueError, TypeError):
                meta = {}
        for key, val in patch.items():
            if val is None:
                meta.pop(key, None)
            else:
                meta[key] = val
        self._execute(
            "UPDATE entity_registry SET metadata = ?, updated_at = ? WHERE entity_type = ? AND entity_id = ?",
            (json.dumps(meta), time.time(), entity_type, entity_id),
        )
        self.commit()
        return True

    def mark_entity_status(
        self,
        entity_type: str,
        entity_id: str,
        status: str,
    ) -> bool:
        """Set the status field on an entity_registry row. Returns True if a
        row was updated, False if no matching row existed.

        Used for soft-state transitions like 'agreement no longer in cortex
        response → mark revoked locally' without rewriting the metadata.
        """
        cursor = self._execute(
            "UPDATE entity_registry SET status = ?, updated_at = ? WHERE entity_type = ? AND entity_id = ?",
            (status, time.time(), entity_type, entity_id),
        )
        self.commit()
        return cursor.rowcount > 0

    def search_entities(
        self,
        query: str,
        entity_type: str | None = None,
        status: str = "active",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Text-search entities by display_name + description.

        Uses LIKE %query% — case-insensitive. For semantic search across
        artifacts, use project-search / workspace-search instead.
        """
        like = f"%{query}%"
        params: list[Any] = [like, like]
        where = ["(display_name LIKE ? COLLATE NOCASE OR description LIKE ? COLLATE NOCASE)"]
        if entity_type:
            where.append("entity_type = ?")
            params.append(entity_type)
        if status != "all":
            where.append("status = ?")
            params.append(status)
        params.append(limit)
        cursor = self._execute(
            f"SELECT * FROM entity_registry WHERE {' AND '.join(where)} "
            f"ORDER BY updated_at DESC, created_at DESC LIMIT ?",
            tuple(params),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_entity_memberships(self, entity_type: str, entity_id: str) -> dict[str, list[dict[str, Any]]]:
        """Get incoming + outgoing membership edges for an entity.

        Returns:
            {"member_of": [...], "members": [...]}
            - member_of: groups this entity belongs to
            - members: entities that belong to this entity (when it's a group)

            Only active edges (left_at IS NULL) are returned.
        """
        out_cursor = self._execute(
            """SELECT * FROM entity_memberships
               WHERE entity_type = ? AND entity_id = ? AND left_at IS NULL
               ORDER BY joined_at DESC""",
            (entity_type, entity_id),
        )
        member_of = [dict(row) for row in out_cursor.fetchall()]
        in_cursor = self._execute(
            """SELECT * FROM entity_memberships
               WHERE group_type = ? AND group_id = ? AND left_at IS NULL
               ORDER BY joined_at DESC""",
            (entity_type, entity_id),
        )
        members = [dict(row) for row in in_cursor.fetchall()]
        return {"member_of": member_of, "members": members}

    def get_org_parent_map(self) -> dict[str, str]:
        """Map child_org_id → parent_org_id from org metadata.

        **David 2026-07-19 correction:** orgs are flat and unique — a
        brand/umbrella relationship (e.g. a sub-brand of a parent company) is
        metadata (``entity_registry.metadata.parent_org``), NOT a structural
        ``entity_memberships`` org→org edge. The prior implementation read an
        org→org membership edge, which let orgs "belong to" other orgs the
        same way contacts belong to orgs — that's the wrong shape; it
        conflated a descriptive relationship with the one-org-per-contact
        membership graph. Reads ``entity_registry.metadata`` for all active
        organizations and pulls ``parent_org`` where present.
        """
        cursor = self._execute(
            """SELECT entity_id, metadata FROM entity_registry
               WHERE entity_type = 'organization' AND status = 'active' AND metadata IS NOT NULL"""
        )
        out: dict[str, str] = {}
        for row in cursor.fetchall():
            try:
                meta = json.loads(row["metadata"])
            except (ValueError, TypeError):
                continue
            parent = meta.get("parent_org") if isinstance(meta, dict) else None
            if parent:
                out[row["entity_id"]] = parent
        return out

    def get_contact_org_map(self) -> dict[str, str]:
        """Map contact_id → affiliated org_id from active contact→org edges.

        The populated, canonical contact→org linkage is an active
        ``entity_membership`` (entity is the contact, group is an organization,
        ``left_at IS NULL``). Mirrors ``get_org_parent_map`` so the ``parent_org``
        FILTER (in ``list_entities``) and the per-contact ``parent_org_id``
        ENRICHMENT resolve via the SAME source — keeping filter and enrichment in
        agreement (the consistency requirement). A contact in several orgs
        prefers the ``is_primary=1`` edge if one is set (``set_primary_membership``);
        otherwise collapses to the most recent active edge (ASC + dict overwrite,
        "any active affiliation, latest wins").
        """
        cursor = self._execute(
            """SELECT entity_id, group_id, is_primary FROM entity_memberships
               WHERE entity_type = 'contact' AND group_type = 'organization'
                 AND left_at IS NULL
               ORDER BY joined_at ASC"""
        )
        out: dict[str, str] = {}
        primaries: set[str] = set()
        for row in cursor.fetchall():
            eid = row["entity_id"]
            if eid in primaries:
                continue  # a primary already won this contact; later non-primary rows don't override
            if row["is_primary"]:
                out[eid] = row["group_id"]
                primaries.add(eid)
            else:
                out[eid] = row["group_id"]
        return out

    def get_contact_org_details_map(self) -> dict[str, dict[str, Any]]:
        """Map contact_id → {org_id, org_name, role} from active contact→org edges.

        Extends ``get_contact_org_map`` with the org's ``display_name`` (joined
        from entity_registry) and the free-text membership ``role``, so the
        contact projection can surface parent_org_name + role in one query.
        Latest active edge wins (ASC + dict overwrite).
        """
        cursor = self._execute(
            """SELECT m.entity_id, m.group_id, m.role,
                      r.display_name AS org_name
               FROM entity_memberships m
               LEFT JOIN entity_registry r
                 ON r.entity_id = m.group_id AND r.entity_type = 'organization'
               WHERE m.entity_type = 'contact' AND m.group_type = 'organization'
                 AND m.left_at IS NULL
               ORDER BY m.joined_at ASC"""
        )
        return {
            row["entity_id"]: {"org_id": row["group_id"], "org_name": row["org_name"], "role": row["role"]}
            for row in cursor.fetchall()
        }

    def get_contact_reports_to_map(self) -> dict[str, str]:
        """Map contact_id → their manager's display_name via active ``reports_to``
        edges.

        Same entity_memberships source as ``get_contact_org_details_map`` but
        filtered to ``role = 'reports_to'`` (a contact→contact edge: member is the
        report, group is the manager), joined to entity_registry for the manager's
        ``display_name``. Latest active edge wins (ASC + dict overwrite). Managers
        with no registry row (or edges with no manager name) are omitted.
        """
        cursor = self._execute(
            """SELECT m.entity_id, r.display_name AS manager_name
               FROM entity_memberships m
               JOIN entity_registry r
                 ON r.entity_id = m.group_id AND r.entity_type = 'contact'
               WHERE m.entity_type = 'contact' AND m.group_type = 'contact'
                 AND m.role = 'reports_to' AND m.left_at IS NULL
               ORDER BY m.joined_at ASC"""
        )
        return {row["entity_id"]: row["manager_name"] for row in cursor.fetchall() if row["manager_name"]}

    def _table_exists(self, name: str) -> bool:
        """True iff a table named ``name`` exists in the connected DB.

        Lets the CRM projection queries degrade to empty on older/minimal
        workspace DBs — a schema predating the ``contacts`` / ``engagement_tasks``
        tables (or a test fixture that only seeds the entity tables) returns []/{}
        instead of raising ``OperationalError: no such table``.
        """
        cursor = self._execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
            (name,),
        )
        return cursor.fetchone() is not None

    # get_contact_detail_map / get_org_detail_map REMOVED 2026-09-17.
    #
    # They read CRM identity columns (email/phone/title/notes/contact_type/
    # lifecycle_stage; industry/domain/org_type/tags) out of core's LOCAL mirror
    # of the contacts and organizations tables, to be projected onto
    # /api/v1/entities. David's 2026-09-17 ruling puts CRM and ERM outside core:
    # empirica-workspace owns our implementation, empirica-nle the client one.
    #
    # The canonical rows live in crm-mcp, so this mirror could serve silently
    # stale identity data — and extension confirmed by call graph that it reads
    # none of it (crm-mcp direct since v0.10.84). Removing dead code that could
    # only be wrong.
    #
    # get_contact_org_details_map SURVIVES: it resolves entity_memberships, which
    # is core's spine, and the ?parent_org= filter keys off the same source.

    def get_engagement_tasks(self, engagement_id: str) -> list[dict[str, Any]]:
        """List an engagement's tasks from workspace ``engagement_tasks`` (task_id,
        title, status, assigned_to, due_at, completed_at, blocked_by, …), oldest
        first. Empty list when the engagement has none, or when the
        ``engagement_tasks`` table is absent (older/minimal workspace DBs).
        """
        if not self._table_exists("engagement_tasks"):
            return []

        cursor = self._execute(
            """SELECT task_id, engagement_id, title, description, status,
                      assigned_to, due_at, completed_at, blocked_by, created_at
               FROM engagement_tasks WHERE engagement_id = ?
               ORDER BY created_at ASC""",
            (engagement_id,),
        )
        return [dict(row) for row in cursor.fetchall()]

    def upsert_entity_membership(
        self,
        entity_type: str,
        entity_id: str,
        group_type: str,
        group_id: str,
        role: str | None = None,
        notes: str | None = None,
        is_primary: bool | None = None,
        move: bool = False,
    ) -> None:
        """Insert (or re-activate) a typed membership edge between two entities.

        The write peer to ``get_entity_memberships`` — mirrors
        ``upsert_entity``: idempotent on the membership PK
        (entity_type, entity_id, group_type, group_id). Re-writing the same
        edge clears ``left_at`` (re-activating a soft-closed edge) rather than
        duplicating; the original ``joined_at`` / ``created_at`` are preserved
        on conflict. ``role``/``notes``/``is_primary`` update ONLY when passed
        non-None — passing None (the default) preserves the existing value
        instead of clearing it, so a caller that only wants to flip
        ``is_primary`` doesn't have to re-specify the role. Used by the ERM
        graduation path, e.g. ``engagement`` member_of ``organization`` with
        ``role='ticket_of'``.

        **One-org-per-contact invariant (David 2026-07-19):** organizations
        are flat and unique — a contact belongs to exactly ONE org. Multi-org
        affiliation (e.g. a brand-vs-umbrella relationship) is metadata, not a
        second membership row. Writing ``entity_type='contact'``,
        ``group_type='organization'`` when the contact already has a DIFFERENT
        active org membership raises ``ValueError`` unless ``move=True``, in
        which case the prior org edge is soft-closed first (the contact
        "moves" to the new org — the correct shape for a job change, not a
        dual affiliation). This reverses the earlier framing where multi-org
        membership was treated as valid-needing-disambiguation
        (``is_primary``/``set_primary_membership``) — those remain usable for
        other ``group_type``s but no longer apply to contact→organization,
        which now has at most one active row by construction.

        ``is_primary=True`` does NOT clear other active memberships' flags —
        callers wanting "exactly one primary" must clear the prior primary
        themselves (e.g. via ``set_primary_membership``, the enforced path).
        This method stays a dumb upsert; the invariant enforcement lives one
        layer up.

        Edges are never deleted — closing a membership is a soft-close via
        ``close_entity_membership`` (sets ``left_at``), so the history stays
        auditable.
        """
        if entity_type == "contact" and group_type == "organization":
            cur = self._execute(
                """SELECT group_id FROM entity_memberships
                   WHERE entity_type = 'contact' AND entity_id = ? AND group_type = 'organization'
                     AND left_at IS NULL AND group_id != ?""",
                (entity_id, group_id),
            )
            other = cur.fetchone()
            if other is not None:
                if not move:
                    raise ValueError(
                        f"contact {entity_id!r} already has an active org membership "
                        f"({other['group_id']!r}) — a contact belongs to exactly one org. "
                        f"Pass move=True to move them to {group_id!r} (closes the prior edge), "
                        f"or record the other affiliation as metadata instead of a membership."
                    )
                self._execute(
                    """UPDATE entity_memberships SET left_at = ?
                       WHERE entity_type = 'contact' AND entity_id = ? AND group_type = 'organization'
                         AND left_at IS NULL AND group_id != ?""",
                    (time.time(), entity_id, group_id),
                )
        now = time.time()
        self._execute(
            """
            INSERT INTO entity_memberships
                (entity_type, entity_id, group_type, group_id,
                 role, joined_at, left_at, created_at, notes, is_primary)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            ON CONFLICT(entity_type, entity_id, group_type, group_id) DO UPDATE SET
                role = COALESCE(excluded.role, entity_memberships.role),
                left_at = NULL,
                notes = COALESCE(excluded.notes, entity_memberships.notes),
                is_primary = COALESCE(excluded.is_primary, entity_memberships.is_primary)
            """,
            (
                entity_type,
                entity_id,
                group_type,
                group_id,
                role,
                now,
                now,
                notes,
                (1 if is_primary else 0) if is_primary is not None else None,
            ),
        )
        self.commit()

    def set_primary_membership(self, entity_type: str, entity_id: str, group_type: str, group_id: str) -> bool:
        """Mark one membership as primary, clearing is_primary on the entity's
        other active memberships of the SAME group_type. Enforces "at most one
        primary per (entity, group_type)" — the invariant goal 2 asked for,
        expressed as a disambiguation flag rather than a hard one-membership
        constraint (multiple active memberships remain valid; only the primary
        designation is exclusive). Returns False if the target edge doesn't
        exist or isn't active.
        """
        cur = self._execute(
            """SELECT 1 FROM entity_memberships
               WHERE entity_type = ? AND entity_id = ? AND group_type = ? AND group_id = ?
                 AND left_at IS NULL""",
            (entity_type, entity_id, group_type, group_id),
        )
        if cur.fetchone() is None:
            return False
        self._execute(
            """UPDATE entity_memberships SET is_primary = 0
               WHERE entity_type = ? AND entity_id = ? AND group_type = ? AND left_at IS NULL""",
            (entity_type, entity_id, group_type),
        )
        self._execute(
            """UPDATE entity_memberships SET is_primary = 1
               WHERE entity_type = ? AND entity_id = ? AND group_type = ? AND group_id = ?""",
            (entity_type, entity_id, group_type, group_id),
        )
        self.commit()
        return True

    def upsert_practitioner_entity(
        self,
        claude_session_id: str,
        practice_ai_id: str,
        *,
        display_name: str | None = None,
        summary: str | None = None,
        trajectory_pointer: str | None = None,
    ) -> None:
        """Persist a practitioner as a first-class ERM entity (B4 foundation).

        A *practitioner* is a Claude conversation occupying a *practice*; its
        DURABLE identity is the ``claude_session_id`` (survives compaction,
        respawnable). This upserts the durable half into ``entity_registry``
        (entity_type='practitioner', entity_id=claude_session_id) + the
        ``occupies → practice`` membership edge (the practice keyed by its
        canonical ``ai_id``). Idempotent.

        The LIVE half — status / location / active transaction — is NOT stored
        here: it stays in the presence file (ephemeral, high-churn) and is
        synthesized on read. ``summary`` / ``trajectory_pointer`` are the durable
        per-practitioner attrs (conversation tl;dr; a pointer to its trajectory
        points), nullable at the foundation — B5 surfaces the reliability view.
        """
        meta: dict[str, Any] = {"practice_ai_id": practice_ai_id}
        if summary is not None:
            meta["summary"] = summary
        if trajectory_pointer is not None:
            meta["trajectory_pointer"] = trajectory_pointer
        self.upsert_entity(
            "practitioner",
            claude_session_id,
            display_name=display_name or f"{practice_ai_id} · {claude_session_id[:8]}",
            source_db="workspace",
            # `practitioner_presence` was a table never created anywhere in this
            # codebase; 57 rows named it. There is no detail record for a
            # practitioner at all, so the registry row points at itself.
            source_table=SPINE_SOURCE_TABLE,
            metadata=json.dumps(meta),
        )
        self.upsert_entity_membership("practitioner", claude_session_id, "practice", practice_ai_id, role="occupies")

    def list_practitioner_entities(self, practice_ai_id: str | None = None) -> list[dict[str, Any]]:
        """The durable practitioner entities — "which practitioners, in which
        practice" (B4 foundation query).

        Returns the entity_registry practitioner rows, optionally scoped to a
        practice via the active ``occupies`` edge. This is the DURABLE record — a
        practitioner persists after its session ends (respawnable); merge with the
        presence store for live status/location.
        """
        if practice_ai_id is None:
            cursor = self._execute(
                "SELECT * FROM entity_registry WHERE entity_type = 'practitioner' ORDER BY updated_at DESC"
            )
        else:
            cursor = self._execute(
                """SELECT r.* FROM entity_registry r
                   JOIN entity_memberships m
                     ON m.entity_type = 'practitioner' AND m.entity_id = r.entity_id
                   WHERE r.entity_type = 'practitioner'
                     AND m.group_type = 'practice' AND m.group_id = ?
                     AND m.role = 'occupies' AND m.left_at IS NULL
                   ORDER BY r.updated_at DESC""",
                (practice_ai_id,),
            )
        return [dict(row) for row in cursor.fetchall()]

    def record_deliberation_read(
        self,
        claude_session_id: str,
        engagement_id: str,
        *,
        read_summary: str | None = None,
        role: str = "contributes_to",
    ) -> None:
        """Record a practitioner's attributed read on an engagement (B6).

        A *deliberation* is the set of practitioner reads on one engagement
        (PRACTITIONER_DELIBERATION_MODEL §4). Each read is a ``contributes_to``
        edge (practitioner → engagement) in ``entity_memberships`` — exactly
        parallel to B4's ``occupies`` (practitioner → practice), so it inherits
        the same idempotency + soft-close semantics: re-recording the same
        practitioner's read on the same engagement UPDATES the summary (latest
        position wins) rather than duplicating, and the edge is soft-closed
        (``left_at``) not deleted, keeping the deliberation history auditable.

        ``read_summary`` is the practitioner's contribution/position, stored in
        the edge ``notes``. The read's RELIABILITY vector is NOT stored here — it
        is computed at query/arbitration time from the practitioner's
        session-keyed calibration track (B5 ``compute_practitioner_divergence``),
        which lives in the project DB, not the workspace ERM. Core records WHO
        contributed WHAT; the reliability-weighting is layered on where both DBs
        are reachable (autonomy's arbitration lane, B7).
        """
        self.upsert_entity_membership(
            "practitioner",
            claude_session_id,
            "engagement",
            engagement_id,
            role=role,
            notes=read_summary,
        )

    def get_deliberation(self, engagement_id: str) -> list[dict[str, Any]]:
        """The deliberation record for an engagement — its attributed
        practitioner reads (B6).

        Returns one row per live ``contributes_to`` edge on the engagement, each
        a read attributed to its contributing practitioner: the
        ``practitioner_session_id``, the ``practice_ai_id`` + conversation
        ``summary`` from the practitioner's durable registry row (B4), the
        ``read_summary`` (position), and ``joined_at``. Ordered oldest-first
        (deliberation chronology).

        LEFT JOIN to the registry — an attributed read is real even if the
        practitioner's durable entity hasn't been persisted yet; attribution
        fields are ``None`` in that case (honest-empty) rather than silently
        dropping the read.

        This is the RAW record. The per-read reliability vector (B5) and the
        arbitrated direction (B7) are layered on by the consumer — core surfaces
        the reads, autonomy weights + arbitrates.
        """
        cursor = self._execute(
            """SELECT m.entity_id AS practitioner_session_id,
                      m.role, m.notes AS read_summary, m.joined_at,
                      r.display_name, r.metadata
               FROM entity_memberships m
               LEFT JOIN entity_registry r
                 ON r.entity_type = 'practitioner' AND r.entity_id = m.entity_id
               WHERE m.entity_type = 'practitioner'
                 AND m.group_type = 'engagement' AND m.group_id = ?
                 AND m.role = 'contributes_to' AND m.left_at IS NULL
               ORDER BY m.joined_at""",
            (engagement_id,),
        )
        out: list[dict[str, Any]] = []
        for row in cursor.fetchall():
            d = dict(row)
            meta: dict[str, Any] = {}
            raw = d.get("metadata")
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        meta = parsed
                except (ValueError, TypeError):
                    meta = {}
            out.append(
                {
                    "practitioner_session_id": d["practitioner_session_id"],
                    "practice_ai_id": meta.get("practice_ai_id"),
                    "summary": meta.get("summary"),
                    "read_summary": d["read_summary"],
                    "joined_at": d["joined_at"],
                    "display_name": d["display_name"],
                }
            )
        return out

    def close_entity_membership(
        self,
        entity_type: str,
        entity_id: str,
        group_type: str,
        group_id: str,
    ) -> bool:
        """Soft-close an active membership edge by stamping ``left_at``.

        Returns True if an active edge was closed, False if no matching
        active edge existed. Never deletes the row — a closed edge stays in
        the table (excluded from ``get_entity_memberships``, which filters on
        ``left_at IS NULL``) so the relationship history remains auditable.
        Idempotent: closing an already-closed edge is a no-op returning False.
        """
        cursor = self._execute(
            """UPDATE entity_memberships SET left_at = ?
               WHERE entity_type = ? AND entity_id = ?
                 AND group_type = ? AND group_id = ? AND left_at IS NULL""",
            (time.time(), entity_type, entity_id, group_type, group_id),
        )
        self.commit()
        return cursor.rowcount > 0

    def archive_entity(self, entity_type: str, entity_id: str) -> bool:
        """Soft-archive an entity: set entity_registry.status='archived' and
        close all its active memberships (as member or group) via ``left_at``.

        Reversible + auditable — the registry row and its (now-closed) edges
        stay in the tables. Returns True if the entity was active (status
        flipped), False if it was missing or already archived. Idempotent.
        """
        cursor = self._execute(
            "UPDATE entity_registry SET status = 'archived', updated_at = ? "
            "WHERE entity_type = ? AND entity_id = ? AND status != 'archived'",
            (time.time(), entity_type, entity_id),
        )
        changed = cursor.rowcount > 0
        self._execute(
            "UPDATE entity_memberships SET left_at = ? "
            "WHERE ((entity_type = ? AND entity_id = ?) "
            "OR (group_type = ? AND group_id = ?)) AND left_at IS NULL",
            (time.time(), entity_type, entity_id, entity_type, entity_id),
        )
        self.commit()
        return changed

    def delete_entity_hard(self, entity_type: str, entity_id: str) -> dict[str, int]:
        """Hard-delete an entity in dependent order. IRREVERSIBLE.

        Order: entity_artifacts links → entity_memberships edges (member or
        group) → the engagements sidecar row (engagement type only — same db,
        same id by the mint convention) → the entity_registry row. Returns a
        per-table delete count. Other types' CRM sidecars (e.g. clients) are
        intentionally untouched — their id↔entity_id mapping isn't guaranteed;
        the canonical entity layer is this verb's scope.
        """
        counts: dict[str, int] = {}
        counts["entity_artifacts"] = self._execute(
            "DELETE FROM entity_artifacts WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        ).rowcount
        counts["entity_memberships"] = self._execute(
            "DELETE FROM entity_memberships "
            "WHERE (entity_type = ? AND entity_id = ?) OR (group_type = ? AND group_id = ?)",
            (entity_type, entity_id, entity_type, entity_id),
        ).rowcount
        if entity_type == "engagement":
            try:
                counts["engagements"] = self._execute(
                    "DELETE FROM engagements WHERE engagement_id = ?", (entity_id,)
                ).rowcount
            except Exception:
                counts["engagements"] = 0  # sidecar table absent in this db
        counts["entity_registry"] = self._execute(
            "DELETE FROM entity_registry WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        ).rowcount
        self.commit()
        return counts

    # --- engagement substrate (operational SQL CRUD) ------------------------
    # The engagement is the OPERATIONAL projection — a plain SQL row with no
    # confidence/epistemic fields. Diagnostic findings stay EPISTEMIC and link
    # in via entity_artifacts (artifact → goal → engagement); the two
    # projections must not collapse. Enums are enforced here (app-side), and
    # domain/stage are validated against the definition tables.

    def create_engagement(
        self,
        engagement_id: str,
        title: str,
        *,
        domain: str | None = None,
        stage: str | None = None,
        engagement_type: str = "outreach",
        description: str | None = None,
        contact_id: str | None = None,
        project_id: str | None = None,
        created_by_ai_id: str | None = None,
    ) -> dict[str, Any]:
        """Create an engagement sidecar row (lifecycle_state='open') AND register it.

        Validates ``domain`` against domain_definitions and ``stage`` against
        stage_definitions (for that domain) when provided — raises ValueError on
        an unknown domain/stage. Returns the created row.

        Registration is part of the SAME call (prop_rif7asmh, measured on a
        fleet box: 12 sidecar rows with no registry row rendered on no surface).
        An engagement needs two rows — the sidecar (dates/warmth/stage live
        here) and the entity_registry row (what every surface renders) — and
        nothing linked the writes, so a caller of this method alone created an
        invisible engagement. Callers that upsert afterwards with richer
        metadata (the API route) still work: upsert_entity is idempotent and
        their later call refreshes metadata in place.
        """
        if domain is not None:
            self._require_domain(domain)
        if stage is not None:
            self._require_stage(stage, domain)
        now = time.time()
        self._execute(
            """
            INSERT INTO engagements
                (engagement_id, contact_id, project_id, title, description,
                 engagement_type, status, lifecycle_state, stage, domain,
                 started_at, created_at, created_by_ai_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'active', 'open', ?, ?, ?, ?, ?, ?)
            """,
            (
                engagement_id,
                contact_id,
                project_id,
                title,
                description,
                engagement_type,
                stage,
                domain,
                now,
                now,
                created_by_ai_id,
                now,
            ),
        )
        # Register before commit — upsert_entity's own commit flushes BOTH
        # writes together, so the record cannot exist unregistered.
        self.upsert_entity(
            "engagement",
            engagement_id,
            display_name=title,
            source_db="workspace",
            source_table="engagements",
            description=description,
            # CARRY FORWARD: this id may already be registered (that is exactly
            # the registry-only orphan we are repairing), and we pass no
            # metadata — without this, repairing an orphan wipes its severity
            # and assignee.
            preserve_existing=True,
        )
        self.commit()
        created = self.get_engagement(engagement_id)
        if created is None:  # pragma: no cover — row was just inserted
            raise RuntimeError(f"engagement {engagement_id!r} not found immediately after insert")
        return created

    def validate_engagement_taxonomy(self, domain: str | None = None, stage: str | None = None) -> None:
        """Raise ValueError on an unknown domain/stage — same checks
        create_engagement applies, exposed so CALLERS can validate BEFORE any
        write. The CLI mints the registry entity first and used to hit the
        taxonomy ValueError only inside create_engagement, exiting mid-sequence
        with a registered-but-recordless engagement (prop_rif7asmh: 82 such
        orphans on one fleet box, visible everywhere with nowhere to store a
        date). Pre-validation makes the failure land before anything is written.
        """
        if domain is not None:
            self._require_domain(domain)
        if stage is not None:
            self._require_stage(stage, domain)

    def engagement_registry_drift(self) -> dict[str, list[str]]:
        """Both engagement orphan classes, for doctor/guard surfaces.

        Returns ``{"registry_only": [...], "sidecar_only": [...]}`` —
        registry_only rows render on every surface but have no sidecar (no
        next_action/warmth/dates can be stored); sidecar_only rows are real
        records that render nowhere. Read-only.
        """
        cur = self._execute(
            "SELECT r.entity_id FROM entity_registry r "
            "LEFT JOIN engagements e ON e.engagement_id = r.entity_id "
            "WHERE r.entity_type = 'engagement' AND e.engagement_id IS NULL "
            "ORDER BY r.entity_id"
        )
        registry_only = [row["entity_id"] for row in cur.fetchall()]
        cur = self._execute(
            "SELECT e.engagement_id FROM engagements e "
            "LEFT JOIN entity_registry r ON r.entity_id = e.engagement_id AND r.entity_type = 'engagement' "
            "WHERE r.entity_id IS NULL ORDER BY e.engagement_id"
        )
        sidecar_only = [row["engagement_id"] for row in cur.fetchall()]
        return {"registry_only": registry_only, "sidecar_only": sidecar_only}

    #: Columns the current engagements writer supplies. A NOT NULL column with no
    #: default OUTSIDE this set can never be satisfied by any code path we ship.
    CANONICAL_ENGAGEMENT_COLUMNS: frozenset[str] = frozenset(
        {
            "engagement_id",
            "contact_id",
            "project_id",
            "title",
            "description",
            "engagement_type",
            "started_at",
            "ended_at",
            "status",
            "outcome",
            "lifecycle_state",
            "stage",
            "domain",
            "created_at",
            "created_by_ai_id",
            "updated_at",
        }
    )

    def engagement_schema_blockers(self) -> list[dict[str, Any]]:
        """Legacy columns that make every engagement INSERT impossible. Read-only.

        The additive self-heal at open() handles columns the old shape was
        MISSING (ALTER ADD). It cannot handle the opposite: a column the old
        shape had that ours does not write, declared ``NOT NULL`` with no
        default — sqlite then rejects every insert this codebase can construct,
        permanently, on that box only.

        Detected by PRAGMA rather than by provenance, deliberately. autonomy
        established (2026-08-18) that ``~/.empirica/crm/crm.db`` exists on boxes
        whose workspace.db is perfectly clean — the discriminator is whether the
        workspace db was SEEDED from the old CRM tables or created fresh by newer
        code, and nothing anywhere records which happened. So "did this box run
        the old CRM" cannot answer it and the table's own shape is the only
        honest source.

        Returns one entry per blocking column; empty list means writable.
        """
        blockers: list[dict[str, Any]] = []
        try:
            cur = self._execute("PRAGMA table_info(engagements)")
            rows = cur.fetchall()
        except Exception:
            # No engagements table at all is a different (and louder) condition
            # than a mis-shaped one; report nothing rather than guess.
            return blockers
        for row in rows:
            name, notnull, default, is_pk = row[1], row[3], row[4], row[5]
            if name in self.CANONICAL_ENGAGEMENT_COLUMNS:
                continue
            if notnull and default is None and not is_pk:
                blockers.append({"column": name, "type": row[2]})
        return blockers

    def get_engagement(self, engagement_id: str) -> dict[str, Any] | None:
        """Fetch a single engagement by id. Returns None if not found."""
        cursor = self._execute("SELECT * FROM engagements WHERE engagement_id = ?", (engagement_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def count_entities(self, entity_type: str | None = None) -> int:
        """Registry rows of a type, unfiltered by status — the scoped list's denominator.

        Same purpose as `count_engagements`, one table over. Returns -1 rather
        than 0 on failure: unknown is not zero, and a consumer comparing a count
        against a 0 total would conclude everything had been filtered out.
        """
        try:
            if entity_type:
                row = self._execute(
                    "SELECT COUNT(*) FROM entity_registry WHERE entity_type = ?", (entity_type,)
                ).fetchone()
            else:
                row = self._execute("SELECT COUNT(*) FROM entity_registry").fetchone()
            return int(row[0]) if row else 0
        except Exception:
            return -1

    def count_engagements(self) -> int:
        """Every engagement row, unfiltered — the denominator a scoped list needs.

        Exists so a filtered response can state what it filtered FROM. Without a
        source-side total, a consumer cannot tell a designed scope from a
        dropped row, which is precisely how 52/44/41 across three surfaces read
        as possible data loss on 2026-09-06.
        """
        try:
            row = self._execute("SELECT COUNT(*) FROM engagements").fetchone()
            return int(row[0]) if row else 0
        except Exception:
            # Unknown is not zero: a caller comparing count to a 0 total would
            # conclude everything was filtered out. -1 is not a count.
            return -1

    def list_engagements(
        self,
        *,
        domain: str | None = None,
        lifecycle_state: str | None = None,
        org_id: str | None = None,
        contact_id: str | None = None,
        include_closed: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List engagements, optionally filtered.

        ``org_id`` scopes to engagements that are members of that organization
        with role='ticket_of' (the canonical org→ticket linkage), joining
        entity_memberships. ``contact_id`` scopes to engagements the contact is
        an active participant in (``engagement_contacts`` edge, ``left_at IS
        NULL``); the two org/contact filters compose (AND) when both are given.
        ``lifecycle_state`` must be a valid state.

        Active-by-default (SER#183 part-2): when no explicit ``lifecycle_state``
        is given, the feed is the active set {open, in_progress, blocked} —
        pre-active (``planned``) and terminal (``closed``) are excluded, since
        the org/contact drill is a "who are we working with now" view. Opt back
        in by requesting a specific ``lifecycle_state`` (an explicit state always
        wins — ``'planned'`` / ``'closed'`` return those), by
        ``lifecycle_state='all'`` (the Engagements-area fetch-everything), or —
        legacy sugar — ``include_closed=True`` (adds closed back; planned still
        needs an explicit request).
        """
        # ``all`` is the explicit fetch-everything sentinel (Engagements area) —
        # not a stored state, so it bypasses both membership validation and the
        # default-active exclusion below.
        fetch_all = lifecycle_state == "all"
        if lifecycle_state is not None and not fetch_all and lifecycle_state not in ENGAGEMENT_LIFECYCLE_STATES:
            raise ValueError(
                f"invalid lifecycle_state '{lifecycle_state}' — must be one of "
                f"{sorted(ENGAGEMENT_LIFECYCLE_STATES)} or 'all'"
            )
        params: list[Any] = []
        where: list[str] = []
        join = ""
        if org_id is not None:
            join = " JOIN entity_memberships m ON m.entity_type = 'engagement' AND m.entity_id = e.engagement_id"
            where.append(
                "m.group_type = 'organization' AND m.group_id = ? AND m.role = 'ticket_of' AND m.left_at IS NULL"
            )
            params.append(org_id)
        if contact_id is not None:
            # engagement_contacts is workspace-managed and NOT vendored into the
            # core substrate — absent on a core-only install. No linkage table →
            # no contact-scoped engagements (honest-empty), never a 500.
            if not self._table_exists("engagement_contacts"):
                return []
            # Active participation edge — engagement_contacts.PK(engagement_id,
            # contact_id) guarantees ≤1 match per engagement, so no row dupes.
            join += " JOIN engagement_contacts ec ON ec.engagement_id = e.engagement_id"
            where.append("ec.contact_id = ? AND ec.left_at IS NULL")
            params.append(contact_id)
        if domain is not None:
            where.append("e.domain = ?")
            params.append(domain)
        if fetch_all:
            pass  # ``all`` — no lifecycle filter; the Engagements-area full set.
        elif lifecycle_state is not None:
            # Explicit state wins — including an explicit request for planned/closed.
            where.append("e.lifecycle_state = ?")
            params.append(lifecycle_state)
        else:
            # Default-active feed: exclude pre-active + terminal. ``include_closed``
            # is legacy sugar that opts the TERMINAL (closed) states back in;
            # pre-active (planned) stays out of a plain feed request either way
            # (use ?lifecycle=planned / all to see it).
            excluded = ENGAGEMENT_PREACTIVE_STATES if include_closed else ENGAGEMENT_DEFAULT_EXCLUDED_STATES
            if excluded:
                placeholders = ", ".join("?" for _ in excluded)
                where.append(f"e.lifecycle_state NOT IN ({placeholders})")
                params.extend(sorted(excluded))
        where_clause = ("WHERE " + " AND ".join(where)) if where else ""
        params.append(limit)
        cursor = self._execute(
            f"SELECT e.* FROM engagements e{join} {where_clause} ORDER BY e.updated_at DESC, e.created_at DESC LIMIT ?",
            tuple(params),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_engagement_projection(self, engagement_id: str) -> dict[str, Any]:
        """Daemon-side EngagementMin enrichment: counts + synthesized metadata.

        ``member_count`` (entity_memberships where the engagement is the group),
        ``linked_artifact_count`` (entity_artifacts by engagement) and
        ``goal_count`` are all read from workspace.db; ``org_display`` resolves
        the ``ticket_of`` edge → organization ``display_name``; severity/assignee
        pass through from the engagement's ``entity_registry.metadata`` JSON.

        NOTE: ``goal_count`` here is the daemon-LOCAL artifact→goal→engagement
        linkage (entity_artifacts with artifact_type='goal'). The OPERATIONAL
        ``goals.engagement_id`` count (migration 051) lives in the per-project
        empirica.db — cross-db from the daemon's workspace.db — and is deferred.
        """

        def _count(sql: str, params: tuple) -> int:
            row = self._execute(sql, params).fetchone()
            return int(row["n"]) if row else 0

        member_count = _count(
            "SELECT COUNT(*) AS n FROM entity_memberships "
            "WHERE group_type = 'engagement' AND group_id = ? AND left_at IS NULL",
            (engagement_id,),
        )
        linked_artifact_count = _count(
            "SELECT COUNT(*) AS n FROM entity_artifacts WHERE engagement_id = ?",
            (engagement_id,),
        )
        goal_count = _count(
            "SELECT COUNT(*) AS n FROM entity_artifacts WHERE engagement_id = ? AND artifact_type = 'goal'",
            (engagement_id,),
        )

        org_row = self._execute(
            "SELECT r.display_name AS org_display FROM entity_memberships m "
            "JOIN entity_registry r ON r.entity_type = 'organization' AND r.entity_id = m.group_id "
            "WHERE m.entity_type = 'engagement' AND m.entity_id = ? "
            "AND m.group_type = 'organization' AND m.role = 'ticket_of' AND m.left_at IS NULL "
            "LIMIT 1",
            (engagement_id,),
        ).fetchone()
        org_display = org_row["org_display"] if org_row else None

        reg = self._execute(
            "SELECT metadata FROM entity_registry WHERE entity_type = 'engagement' AND entity_id = ?",
            (engagement_id,),
        ).fetchone()
        meta: dict[str, Any] = {}
        if reg and reg["metadata"]:
            try:
                parsed = json.loads(reg["metadata"])
                if isinstance(parsed, dict):
                    meta = parsed
            except (ValueError, TypeError):
                meta = {}

        return {
            "member_count": member_count,
            "goal_count": goal_count,
            "linked_artifact_count": linked_artifact_count,
            "org_display": org_display,
            # The WHOLE entity_registry.metadata bag — severity / assignee /
            # tickets[] / identifier / tenant / machine_state / … — NOT a per-key
            # allowlist, so every key workspace writes reaches the extension with
            # zero per-key core changes. (The old allowlist regressed on the
            # ticket→tickets[] migration: it projected the dropped singular
            # `ticket` as null.) `org_display` is synthesized from the ticket_of
            # edge (not stored in metadata) and layered on at the route.
            "metadata": meta,
        }

    def update_engagement(
        self,
        engagement_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        stage: str | None = None,
        domain: str | None = None,
        lifecycle_state: str | None = None,
        outcome: str | None = None,
        next_action: str | None = None,
        next_action_due: float | None = None,
        last_contact_at: float | None = None,
        priority: str | None = None,
        contact_method: str | None = None,
        warmth: str | None = None,
        engagement_scope: str | None = None,
    ) -> dict[str, Any] | None:
        """Update mutable engagement fields. Enforces the lifecycle + outcome
        enums and validates domain/stage against the definition tables. Returns
        the updated row, or None if the engagement doesn't exist. Bumps
        updated_at. Passing no fields is a no-op read.
        """
        if lifecycle_state is not None and lifecycle_state not in ENGAGEMENT_LIFECYCLE_STATES:
            raise ValueError(
                f"invalid lifecycle_state '{lifecycle_state}' — must be one of {sorted(ENGAGEMENT_LIFECYCLE_STATES)}"
            )
        if outcome is not None and outcome not in ENGAGEMENT_OUTCOMES:
            raise ValueError(f"invalid outcome '{outcome}' — must be one of {sorted(ENGAGEMENT_OUTCOMES)}")
        if domain is not None:
            self._require_domain(domain)
        if stage is not None:
            self._require_stage(stage, domain)
        sets: list[str] = []
        params: list[Any] = []
        for col, val in (
            ("title", title),
            ("description", description),
            ("stage", stage),
            ("domain", domain),
            ("lifecycle_state", lifecycle_state),
            ("outcome", outcome),
            ("next_action", next_action),
            ("next_action_due", next_action_due),
            ("last_contact_at", last_contact_at),
            ("priority", priority),
            ("contact_method", contact_method),
            ("warmth", warmth),
            ("engagement_scope", engagement_scope),
        ):
            if val is not None:
                sets.append(f"{col} = ?")
                params.append(val)
        if not sets:
            return self.get_engagement(engagement_id)
        now = time.time()
        # The API reports `status` and `ended_at`; nothing wrote them after creation, so a closed engagement still read active
        # with no end time. A lifecycle OR outcome change keeps them in step, judged on the state and outcome the row will HOLD
        # afterwards (an argument left out means the stored value stays): closing stamps the end and a terminal status that
        # follows the outcome, anything else clears the end and maps the state. An outcome set on an open engagement moves nothing.
        stored = self.get_engagement(engagement_id) or {}
        state = lifecycle_state if lifecycle_state is not None else stored.get("lifecycle_state")
        held_outcome = outcome if outcome is not None else stored.get("outcome")
        if state in ENGAGEMENT_TERMINAL_STATES and (lifecycle_state is not None or outcome is not None):
            sets.append("ended_at = COALESCE(ended_at, ?)")
            params.append(now)
            sets.append("status = ?")
            params.append(_ENGAGEMENT_CLOSED_STATUS.get(held_outcome or "", "completed"))
        elif lifecycle_state is not None:
            sets.append("ended_at = NULL")
            sets.append("status = ?")
            params.append(_ENGAGEMENT_OPEN_STATUS.get(lifecycle_state, "active"))
        sets.append("updated_at = ?")
        params.append(now)
        params.append(engagement_id)
        cursor = self._execute(f"UPDATE engagements SET {', '.join(sets)} WHERE engagement_id = ?", tuple(params))
        self.commit()
        if cursor.rowcount == 0:
            return None
        return self.get_engagement(engagement_id)

    # --- engagement domain/stage definitions + practice membership ----------

    def list_domains(self) -> list[dict[str, Any]]:
        """List the engagement domain definitions."""
        cursor = self._execute("SELECT * FROM domain_definitions ORDER BY domain_id")
        return [dict(row) for row in cursor.fetchall()]

    def list_stages(self, domain: str | None = None) -> list[dict[str, Any]]:
        """List stage definitions, optionally for one domain, ordered by ordinal."""
        if domain is not None:
            cursor = self._execute("SELECT * FROM stage_definitions WHERE domain = ? ORDER BY ordinal", (domain,))
        else:
            cursor = self._execute("SELECT * FROM stage_definitions ORDER BY domain, ordinal")
        return [dict(row) for row in cursor.fetchall()]

    def join_practice_domain(self, practice_id: str, domain_id: str) -> None:
        """Register a practice as active in a domain (practice_domains).

        Idempotent: re-joining an already-active (practice, domain) is a no-op;
        re-joining one that was previously left clears left_at. Validates the
        domain exists.
        """
        self._require_domain(domain_id)
        now = time.time()
        self._execute(
            """
            INSERT INTO practice_domains (practice_id, domain_id, joined_at, left_at)
            VALUES (?, ?, ?, NULL)
            ON CONFLICT(practice_id, domain_id) DO UPDATE SET left_at = NULL
            """,
            (practice_id, domain_id, now),
        )
        self.commit()

    def get_practice_domains(self, practice_id: str) -> list[dict[str, Any]]:
        """List the domains a practice is currently active in (left_at IS NULL)."""
        cursor = self._execute(
            "SELECT * FROM practice_domains WHERE practice_id = ? AND left_at IS NULL ORDER BY domain_id",
            (practice_id,),
        )
        return [dict(row) for row in cursor.fetchall()]

    def _require_domain(self, domain_id: str) -> None:
        cursor = self._execute("SELECT 1 FROM domain_definitions WHERE domain_id = ?", (domain_id,))
        if cursor.fetchone() is None:
            raise ValueError(f"unknown engagement domain '{domain_id}'")

    def _require_stage(self, stage_id: str, domain: str | None) -> None:
        cursor = self._execute("SELECT domain FROM stage_definitions WHERE stage_id = ?", (stage_id,))
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"unknown engagement stage '{stage_id}'")
        if domain is not None and row[0] != domain:
            raise ValueError(f"stage '{stage_id}' belongs to domain '{row[0]}', not '{domain}'")

    def walk_entity_graph(
        self,
        start_type: str,
        start_id: str,
        max_depth: int = 2,
    ) -> dict[str, Any]:
        """BFS the entity membership graph from a starting node.

        Walks edges in both directions (member_of + members) with cycle
        protection. Returns a tree-shaped result for human/JSON rendering.

        Args:
            start_type: Starting entity_type.
            start_id: Starting entity_id (full or unambiguous prefix).
            max_depth: How many edges to traverse before stopping. 0 = just
                       the starting node + its 1-hop edges in the response
                       (depth=0 returns the node alone, no traversal).

        Returns:
            {
                "root": {entity dict + "depth": 0},
                "nodes": [list of all visited entities with their depth],
                "edges": [list of membership rows traversed],
                "truncated": bool,  # True if max_depth limited the walk
            }
            Returns {"root": None} if the start entity doesn't exist.
        """
        start = self.get_entity(start_type, start_id)
        if not start:
            return {"root": None, "nodes": [], "edges": [], "truncated": False}
        resolved_id = start["entity_id"]
        seen: set[tuple[str, str]] = {(start_type, resolved_id)}
        nodes = [{**start, "depth": 0}]
        edges: list[dict[str, Any]] = []
        frontier: list[tuple[str, str, int]] = [(start_type, resolved_id, 0)]
        truncated = False
        while frontier:
            ntype, nid, depth = frontier.pop(0)
            if depth >= max_depth:
                if (
                    depth == max_depth
                    and self.get_entity_memberships(ntype, nid)["member_of"]
                    + self.get_entity_memberships(ntype, nid)["members"]
                ):
                    truncated = True
                continue
            memberships = self.get_entity_memberships(ntype, nid)
            for edge in memberships["member_of"]:
                edges.append({**edge, "direction": "outgoing"})
                neighbor = (edge["group_type"], edge["group_id"])
                if neighbor not in seen:
                    seen.add(neighbor)
                    n_ent = self.get_entity(*neighbor)
                    if n_ent:
                        nodes.append({**n_ent, "depth": depth + 1})
                        frontier.append((*neighbor, depth + 1))
            for edge in memberships["members"]:
                edges.append({**edge, "direction": "incoming"})
                neighbor = (edge["entity_type"], edge["entity_id"])
                if neighbor not in seen:
                    seen.add(neighbor)
                    n_ent = self.get_entity(*neighbor)
                    if n_ent:
                        nodes.append({**n_ent, "depth": depth + 1})
                        frontier.append((*neighbor, depth + 1))
        return {
            "root": {**start, "depth": 0},
            "nodes": nodes,
            "edges": edges,
            "truncated": truncated,
        }
