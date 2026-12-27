"""Database schema migrations"""

import logging
import sqlite3
from collections.abc import Callable

from .migration_runner import add_column_if_missing, column_exists, table_exists

logger = logging.getLogger(__name__)


# Migration 1: Add CASCADE workflow columns to cascades table
def migration_001_cascade_workflow_columns(cursor: sqlite3.Cursor):
    """Add preflight/plan/postflight tracking columns to cascades"""
    add_column_if_missing(cursor, "cascades", "preflight_completed", "BOOLEAN", "0")
    add_column_if_missing(cursor, "cascades", "plan_completed", "BOOLEAN", "0")
    add_column_if_missing(cursor, "cascades", "postflight_completed", "BOOLEAN", "0")


# Migration 2: Add epistemic delta tracking to cascades
def migration_002_epistemic_delta(cursor: sqlite3.Cursor):
    """Add epistemic_delta JSON column to cascades"""
    add_column_if_missing(cursor, "cascades", "epistemic_delta", "TEXT")


# Migration 3: Add goal tracking to cascades
def migration_003_cascade_goal_tracking(cursor: sqlite3.Cursor):
    """Add goal_id and goal_json to cascades"""
    add_column_if_missing(cursor, "cascades", "goal_id", "TEXT")
    add_column_if_missing(cursor, "cascades", "goal_json", "TEXT")


# Migration 4: Add status column to goals
def migration_004_goals_status(cursor: sqlite3.Cursor):
    """Add status tracking to goals table"""
    add_column_if_missing(cursor, "goals", "status", "TEXT", "'in_progress'")


# Migration 5: Add project_id to sessions
def migration_005_sessions_project_id(cursor: sqlite3.Cursor):
    """Add project_id foreign key to sessions"""
    add_column_if_missing(cursor, "sessions", "project_id", "TEXT")


# Migration 6: Add subject filtering to sessions
def migration_006_sessions_subject(cursor: sqlite3.Cursor):
    """Add subject column to sessions for filtering"""
    add_column_if_missing(cursor, "sessions", "subject", "TEXT")


# Migration 7: Add impact scoring to project_findings
def migration_007_findings_impact(cursor: sqlite3.Cursor):
    """Add impact column to project_findings for importance weighting"""
    add_column_if_missing(cursor, "project_findings", "impact", "REAL")


# Migration 8: Migrate legacy tables to reflexes
def migration_008_migrate_legacy_to_reflexes(cursor: sqlite3.Cursor):
    """
    Migrate data from deprecated tables to reflexes table, then drop old tables.

    This runs automatically on database initialization. It's idempotent - safe to run multiple times.

    Migration mapping:
    - preflight_assessments → reflexes (phase='PREFLIGHT')
    - postflight_assessments → reflexes (phase='POSTFLIGHT')
    - check_phase_assessments → reflexes (phase='CHECK')
    - epistemic_assessments → (unused, just drop)
    """
    import logging

    logger = logging.getLogger(__name__)

    try:
        # Check if old tables exist
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='preflight_assessments'")
        if not cursor.fetchone():
            logger.debug("✓ Legacy tables already migrated or don't exist")
            return  # Already migrated

        logger.info("🔄 Migrating legacy epistemic tables to reflexes...")

        # Migrate preflight_assessments → reflexes
        cursor.execute("""
            INSERT INTO reflexes (session_id, cascade_id, phase, round, timestamp,
                                engagement, know, do, context, clarity, coherence, signal, density,
                                state, change, completion, impact, uncertainty, reflex_data, reasoning)
            SELECT session_id, cascade_id, 'PREFLIGHT', 1,
                   CAST(strftime('%s', assessed_at) AS REAL),
                   engagement, know, do, context, clarity, coherence, signal, density,
                   state, change, completion, impact, uncertainty,
                   vectors_json, initial_uncertainty_notes
            FROM preflight_assessments
            WHERE NOT EXISTS (
                SELECT 1 FROM reflexes r
                WHERE r.session_id = preflight_assessments.session_id
                AND r.phase = 'PREFLIGHT'
                AND r.cascade_id IS preflight_assessments.cascade_id
            )
        """)
        preflight_count = cursor.rowcount
        logger.info(f"  ✓ Migrated {preflight_count} preflight assessments")

        # Migrate postflight_assessments → reflexes
        cursor.execute("""
            INSERT INTO reflexes (session_id, cascade_id, phase, round, timestamp,
                                engagement, know, do, context, clarity, coherence, signal, density,
                                state, change, completion, impact, uncertainty, reflex_data, reasoning)
            SELECT session_id, cascade_id, 'POSTFLIGHT', 1,
                   CAST(strftime('%s', assessed_at) AS REAL),
                   engagement, know, do, context, clarity, coherence, signal, density,
                   state, change, completion, impact, uncertainty,
                   json_object('calibration_accuracy', calibration_accuracy,
                               'postflight_confidence', postflight_actual_confidence),
                   learning_notes
            FROM postflight_assessments
            WHERE NOT EXISTS (
                SELECT 1 FROM reflexes r
                WHERE r.session_id = postflight_assessments.session_id
                AND r.phase = 'POSTFLIGHT'
                AND r.cascade_id IS postflight_assessments.cascade_id
            )
        """)
        postflight_count = cursor.rowcount
        logger.info(f"  ✓ Migrated {postflight_count} postflight assessments")

        # Migrate check_phase_assessments → reflexes (confidence → uncertainty conversion)
        cursor.execute("""
            INSERT INTO reflexes (session_id, cascade_id, phase, round, timestamp,
                                uncertainty, reflex_data, reasoning)
            SELECT session_id, cascade_id, 'CHECK', investigation_cycle,
                   CAST(strftime('%s', assessed_at) AS REAL),
                   (1.0 - confidence),
                   json_object('decision', decision,
                               'gaps_identified', gaps_identified,
                               'next_investigation_targets', next_investigation_targets,
                               'confidence', confidence),
                   self_assessment_notes
            FROM check_phase_assessments
            WHERE NOT EXISTS (
                SELECT 1 FROM reflexes r
                WHERE r.session_id = check_phase_assessments.session_id
                AND r.phase = 'CHECK'
                AND r.cascade_id IS check_phase_assessments.cascade_id
                AND r.round = check_phase_assessments.investigation_cycle
            )
        """)
        check_count = cursor.rowcount
        logger.info(f"  ✓ Migrated {check_count} check phase assessments")

        # Drop old tables (no longer needed)
        logger.info("  🗑️  Dropping deprecated tables...")
        cursor.execute("DROP TABLE IF EXISTS epistemic_assessments")
        cursor.execute("DROP TABLE IF EXISTS preflight_assessments")
        cursor.execute("DROP TABLE IF EXISTS postflight_assessments")
        cursor.execute("DROP TABLE IF EXISTS check_phase_assessments")

        logger.info("✅ Migration complete: All data moved to reflexes table")

    except sqlite3.OperationalError as e:
        # Table doesn't exist or already migrated - this is fine
        logger.debug(f"Migration check: {e} (this is expected if tables don't exist)")
    except Exception as e:
        logger.error(f"⚠️  Migration failed: {e}")
        # Don't raise - allow database to continue working
        # Old tables will remain if migration fails


# All migrations in execution order
# Migration 9: Add project_id to goals
def migration_009_goals_project_id(cursor: sqlite3.Cursor):
    """Add project_id to goals table and populate from sessions"""
    import logging

    logger = logging.getLogger(__name__)

    # Add column
    add_column_if_missing(cursor, "goals", "project_id", "TEXT")

    # Populate project_id from sessions
    cursor.execute("""
        UPDATE goals
        SET project_id = (
            SELECT project_id FROM sessions WHERE sessions.session_id = goals.session_id
        )
        WHERE project_id IS NULL
    """)
    rows_updated = cursor.rowcount
    logger.info(f"✓ Updated {rows_updated} goals with project_id from sessions")


# Migration 10: Add bootstrap_level to sessions
def migration_010_sessions_bootstrap_level(cursor: sqlite3.Cursor):
    """Add bootstrap_level column to sessions table"""
    add_column_if_missing(cursor, "sessions", "bootstrap_level", "INTEGER", "1")


# Migration 11: Add project_id to mistakes_made
def migration_011_mistakes_project_id(cursor: sqlite3.Cursor):
    """Add project_id column to mistakes_made table"""
    add_column_if_missing(cursor, "mistakes_made", "project_id", "TEXT")


# Migration 12: Add impact column to project_unknowns
def migration_012_unknowns_impact(cursor: sqlite3.Cursor):
    """Add impact scoring to project_unknowns for importance weighting"""
    add_column_if_missing(cursor, "project_unknowns", "impact", "REAL", "0.5")


# Migration 13: Add session-scoped breadcrumb tables (dual-scope architecture)
def migration_013_session_scoped_breadcrumbs(cursor: sqlite3.Cursor):
    """Create session_* tables for session-scoped learning (dual-scope Phase 1)"""

    # session_findings (mirrors project_findings)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS session_findings (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            goal_id TEXT,
            subtask_id TEXT,
            finding TEXT NOT NULL,
            created_timestamp REAL NOT NULL,
            finding_data TEXT NOT NULL,
            subject TEXT,
            impact REAL,

            FOREIGN KEY (session_id) REFERENCES sessions(session_id),
            FOREIGN KEY (goal_id) REFERENCES goals(id),
            FOREIGN KEY (subtask_id) REFERENCES subtasks(id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_findings_session ON session_findings(session_id)")

    # session_unknowns (mirrors project_unknowns)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS session_unknowns (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            goal_id TEXT,
            subtask_id TEXT,
            unknown TEXT NOT NULL,
            is_resolved BOOLEAN DEFAULT FALSE,
            resolved_by TEXT,
            created_timestamp REAL NOT NULL,
            resolved_timestamp REAL,
            unknown_data TEXT NOT NULL,
            subject TEXT,
            impact REAL DEFAULT 0.5,

            FOREIGN KEY (session_id) REFERENCES sessions(session_id),
            FOREIGN KEY (goal_id) REFERENCES goals(id),
            FOREIGN KEY (subtask_id) REFERENCES subtasks(id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_unknowns_session ON session_unknowns(session_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_unknowns_resolved ON session_unknowns(is_resolved)")

    # session_dead_ends (mirrors project_dead_ends)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS session_dead_ends (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            goal_id TEXT,
            subtask_id TEXT,
            approach TEXT NOT NULL,
            why_failed TEXT NOT NULL,
            created_timestamp REAL NOT NULL,
            dead_end_data TEXT NOT NULL,
            subject TEXT,

            FOREIGN KEY (session_id) REFERENCES sessions(session_id),
            FOREIGN KEY (goal_id) REFERENCES goals(id),
            FOREIGN KEY (subtask_id) REFERENCES subtasks(id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_dead_ends_session ON session_dead_ends(session_id)")

    # session_mistakes (mirrors mistakes_made structure)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS session_mistakes (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            goal_id TEXT,
            mistake TEXT NOT NULL,
            why_wrong TEXT NOT NULL,
            cost_estimate TEXT,
            root_cause_vector TEXT,
            prevention TEXT,
            created_timestamp REAL NOT NULL,
            mistake_data TEXT NOT NULL,

            FOREIGN KEY (session_id) REFERENCES sessions(session_id),
            FOREIGN KEY (goal_id) REFERENCES goals(id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_mistakes_session ON session_mistakes(session_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_session_mistakes_goal ON session_mistakes(goal_id)")


# Migration 14: Add lessons and knowledge graph tables
def migration_014_lessons_and_knowledge_graph(cursor: sqlite3.Cursor):
    """
    Add tables for Empirica Lessons - Epistemic Procedural Knowledge.

    4-layer architecture:
    - HOT: In-memory (not stored)
    - WARM: lessons, lesson_steps, lesson_epistemic_deltas (this migration)
    - SEARCH: Qdrant vectors (external)
    - COLD: YAML files (filesystem)
    """
    import logging

    logger = logging.getLogger(__name__)

    # lessons - Core lesson metadata (WARM layer)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lessons (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            description TEXT,
            domain TEXT,
            tags TEXT,  -- Comma-separated

            -- Epistemic quality metrics
            source_confidence REAL NOT NULL,
            teaching_quality REAL NOT NULL,
            reproducibility REAL NOT NULL,

            -- Stats
            step_count INTEGER DEFAULT 0,
            prereq_count INTEGER DEFAULT 0,
            replay_count INTEGER DEFAULT 0,
            success_rate REAL DEFAULT 0.0,

            -- Marketplace
            suggested_tier TEXT DEFAULT 'free',  -- free, verified, pro, enterprise
            suggested_price REAL DEFAULT 0.0,

            -- Metadata
            created_by TEXT,
            created_timestamp REAL NOT NULL,
            updated_timestamp REAL NOT NULL,

            -- Full lesson data (JSON for cold storage reference)
            lesson_data TEXT NOT NULL,

            UNIQUE(name, version)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_domain ON lessons(domain)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_tier ON lessons(suggested_tier)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_created ON lessons(created_timestamp)")
    logger.info("✓ Created lessons table")

    # lesson_steps - Procedural steps (for fast lookup without full YAML)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lesson_steps (
            id TEXT PRIMARY KEY,
            lesson_id TEXT NOT NULL,
            step_order INTEGER NOT NULL,
            phase TEXT NOT NULL,  -- 'noetic' or 'praxic'
            action TEXT NOT NULL,
            target TEXT,
            code TEXT,
            critical BOOLEAN DEFAULT 0,
            expected_outcome TEXT,
            error_recovery TEXT,
            timeout_ms INTEGER,

            FOREIGN KEY (lesson_id) REFERENCES lessons(id) ON DELETE CASCADE,
            UNIQUE(lesson_id, step_order)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_steps_lesson ON lesson_steps(lesson_id)")
    logger.info("✓ Created lesson_steps table")

    # lesson_epistemic_deltas - What vectors each lesson improves
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lesson_epistemic_deltas (
            id TEXT PRIMARY KEY,
            lesson_id TEXT NOT NULL,
            vector_name TEXT NOT NULL,  -- 'know', 'do', 'context', etc.
            delta_value REAL NOT NULL,  -- Positive = improvement, negative = reduction

            FOREIGN KEY (lesson_id) REFERENCES lessons(id) ON DELETE CASCADE,
            UNIQUE(lesson_id, vector_name)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_deltas_lesson ON lesson_epistemic_deltas(lesson_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_deltas_vector ON lesson_epistemic_deltas(vector_name)")
    logger.info("✓ Created lesson_epistemic_deltas table")

    # lesson_prerequisites - What's required before executing a lesson
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lesson_prerequisites (
            id TEXT PRIMARY KEY,
            lesson_id TEXT NOT NULL,
            prereq_type TEXT NOT NULL,  -- 'lesson', 'skill', 'tool', 'context', 'epistemic'
            prereq_id TEXT NOT NULL,
            prereq_name TEXT NOT NULL,
            required_level REAL DEFAULT 0.5,

            FOREIGN KEY (lesson_id) REFERENCES lessons(id) ON DELETE CASCADE
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_prereqs_lesson ON lesson_prerequisites(lesson_id)")
    logger.info("✓ Created lesson_prerequisites table")

    # lesson_corrections - Human/AI corrections received during creation or replay
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lesson_corrections (
            id TEXT PRIMARY KEY,
            lesson_id TEXT NOT NULL,
            step_order INTEGER NOT NULL,
            original_action TEXT NOT NULL,
            corrected_action TEXT NOT NULL,
            reason TEXT NOT NULL,
            corrector_type TEXT NOT NULL,  -- 'human' or 'ai'
            corrector_id TEXT,
            created_timestamp REAL NOT NULL,

            FOREIGN KEY (lesson_id) REFERENCES lessons(id) ON DELETE CASCADE
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_corrections_lesson ON lesson_corrections(lesson_id)")
    logger.info("✓ Created lesson_corrections table")

    # knowledge_graph - Relationships between all entities
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_graph (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,  -- 'lesson', 'skill', 'domain', 'goal', 'session'
            source_id TEXT NOT NULL,
            relation_type TEXT NOT NULL,  -- 'requires', 'enables', 'related_to', 'supersedes', 'derived_from', 'produced', 'discovered'
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            weight REAL DEFAULT 1.0,
            created_timestamp REAL NOT NULL,
            metadata TEXT,  -- JSON for additional context

            UNIQUE(source_type, source_id, relation_type, target_type, target_id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kg_source ON knowledge_graph(source_type, source_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kg_target ON knowledge_graph(target_type, target_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kg_relation ON knowledge_graph(relation_type)")
    logger.info("✓ Created knowledge_graph table")

    # lesson_replays - Track lesson execution history
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lesson_replays (
            id TEXT PRIMARY KEY,
            lesson_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            ai_id TEXT,
            started_timestamp REAL NOT NULL,
            completed_timestamp REAL,
            success BOOLEAN,
            steps_completed INTEGER DEFAULT 0,
            total_steps INTEGER NOT NULL,
            error_message TEXT,
            epistemic_before TEXT,  -- JSON of vectors before
            epistemic_after TEXT,   -- JSON of vectors after
            replay_data TEXT,       -- JSON for additional context

            FOREIGN KEY (lesson_id) REFERENCES lessons(id),
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_replays_lesson ON lesson_replays(lesson_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lesson_replays_session ON lesson_replays(session_id)")
    logger.info("✓ Created lesson_replays table")

    logger.info("✅ Migration 014 complete: Lessons and knowledge graph tables created")


# Migration 15: Add instance_id to sessions for multi-instance isolation
def migration_015_sessions_instance_id(cursor: sqlite3.Cursor):
    """
    Add instance_id column to sessions table for multi-instance isolation.

    This allows multiple Claude instances to run simultaneously without
    session cross-talk. The instance_id is derived from:
    1. EMPIRICA_INSTANCE_ID env var (explicit override)
    2. TMUX_PANE (tmux terminal pane ID)
    3. TERM_SESSION_ID (macOS Terminal.app)
    4. WINDOWID (X11 window ID)
    5. None (fallback to legacy behavior)
    """
    import logging

    logger = logging.getLogger(__name__)

    add_column_if_missing(cursor, "sessions", "instance_id", "TEXT")

    # Add index for efficient instance-scoped queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_instance ON sessions(ai_id, instance_id)")
    logger.info("✓ Added instance_id column and index to sessions table")


# Migration 16: Add auto_captured_issues table
def migration_016_auto_captured_issues(cursor: sqlite3.Cursor):
    """
    Add auto_captured_issues table for automatic issue detection.

    This table was previously only created when IssueCapture service initialized,
    causing 'no such table' errors during project-bootstrap for users upgrading
    from older versions. Now created via migration for all users.

    Fixes: GitHub Issue #21 (Issue 1: Missing Database Migration)
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS auto_captured_issues (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            severity TEXT NOT NULL,
            category TEXT NOT NULL,
            code_location TEXT,
            message TEXT NOT NULL,
            stack_trace TEXT,
            context TEXT,
            status TEXT DEFAULT 'new',
            assigned_to_ai TEXT,
            root_cause_id TEXT,
            resolution TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_issues_session_status
        ON auto_captured_issues(session_id, status)
    """)

    logger.info("✓ Created auto_captured_issues table and index")


# Migration 17: Add project_type and project_tags for multi-project workspace management
def migration_017_project_type_and_tags(cursor: sqlite3.Cursor):
    """
    Add project classification fields for workspace management.

    project_type: Categorizes project (product, application, research, documentation, infrastructure, operations)
    project_tags: JSON array of free-form tags for flexible categorization
    parent_project_id: Optional hierarchy (e.g., empirica-autonomy → empirica)
    """
    import logging

    logger = logging.getLogger(__name__)

    add_column_if_missing(cursor, "projects", "project_type", "TEXT", "'product'")
    add_column_if_missing(cursor, "projects", "project_tags", "TEXT")  # JSON array
    add_column_if_missing(cursor, "projects", "parent_project_id", "TEXT")

    # Add index for type-based queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_projects_type ON projects(project_type)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_projects_parent ON projects(parent_project_id)")

    logger.info("✓ Added project_type, project_tags, and parent_project_id to projects table")


# Migration 18: Add project_relationships table for cross-project links
def migration_018_project_relationships(cursor: sqlite3.Cursor):
    """
    Create project_relationships table for explicit cross-project links.

    This complements knowledge_graph by providing a simpler, project-focused view.
    Types: depends_on, blocks, shares_domain, cross_learns, parent_of
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS project_relationships (
            id TEXT PRIMARY KEY,
            source_project_id TEXT NOT NULL,
            target_project_id TEXT NOT NULL,
            relationship_type TEXT NOT NULL,
            weight REAL DEFAULT 1.0,
            notes TEXT,
            created_at REAL NOT NULL,
            created_by_ai_id TEXT,

            FOREIGN KEY (source_project_id) REFERENCES projects(id),
            FOREIGN KEY (target_project_id) REFERENCES projects(id),
            UNIQUE(source_project_id, target_project_id, relationship_type)
        )
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_rel_source ON project_relationships(source_project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_rel_target ON project_relationships(target_project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_rel_type ON project_relationships(relationship_type)")

    logger.info("✓ Created project_relationships table")


# Migration 19: Add cross_project_finding_links for shared learnings
def migration_019_cross_project_finding_links(cursor: sqlite3.Cursor):
    """
    Create table to link findings across projects.

    Allows a finding from project A to be marked as relevant to project B.
    Pattern borrowed from CRM's client_findings table.
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cross_project_finding_links (
            id TEXT PRIMARY KEY,
            finding_id TEXT NOT NULL,
            source_project_id TEXT NOT NULL,
            target_project_id TEXT NOT NULL,
            relevance REAL DEFAULT 1.0,
            notes TEXT,
            created_at REAL NOT NULL,
            created_by_ai_id TEXT,

            FOREIGN KEY (finding_id) REFERENCES project_findings(id),
            FOREIGN KEY (source_project_id) REFERENCES projects(id),
            FOREIGN KEY (target_project_id) REFERENCES projects(id),
            UNIQUE(finding_id, target_project_id)
        )
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_xproj_finding_src ON cross_project_finding_links(source_project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_xproj_finding_tgt ON cross_project_finding_links(target_project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_xproj_finding_id ON cross_project_finding_links(finding_id)")

    logger.info("✓ Created cross_project_finding_links table")


# Migration 20: Add client_projects junction table for client-project relationships
def migration_020_client_projects(cursor: sqlite3.Cursor):
    """
    Create client_projects junction table for many-to-many client-project relationships.

    This fixes the schema design where engagements linked to goals instead of projects.
    Clients should link directly to projects, with engagements scoped to the relationship.

    Relationship types:
    - customer: Client is paying for work on this project
    - sponsor: Client is funding/sponsoring this project
    - partner: Collaborative relationship
    - stakeholder: Has interest but not direct ownership
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS client_projects (
            id TEXT PRIMARY KEY,
            client_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            relationship_type TEXT DEFAULT 'customer',
            status TEXT DEFAULT 'active',
            started_at REAL NOT NULL,
            ended_at REAL,
            notes TEXT,
            created_at REAL NOT NULL,
            created_by_ai_id TEXT,

            FOREIGN KEY (client_id) REFERENCES clients(client_id),
            FOREIGN KEY (project_id) REFERENCES projects(id),
            UNIQUE(client_id, project_id, relationship_type)
        )
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_client_projects_client ON client_projects(client_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_client_projects_project ON client_projects(project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_client_projects_status ON client_projects(status)")

    logger.info("✓ Created client_projects junction table")


# Migration 21: Add project_id to engagements table
def migration_021_engagements_project_id(cursor: sqlite3.Cursor):
    """
    Add project_id to engagements table for direct project scoping.

    This changes the relationship model:
    - Before: client → engagement → goal → project (inverted)
    - After: client → project (via client_projects), engagement has project_id

    The goal_id remains for optional fine-grained linking to specific goals.

    NOTE: The engagements table is part of empirica-crm, not core empirica.
    This migration gracefully skips if the table doesn't exist.
    """
    import logging

    logger = logging.getLogger(__name__)

    # Check if engagements table exists (it's part of empirica-crm)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='engagements'")
    if not cursor.fetchone():
        logger.info("⏭ Skipping migration 021: engagements table not present (empirica-crm not installed)")
        return

    add_column_if_missing(cursor, "engagements", "project_id", "TEXT")

    # Add index for project-based queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_engagements_project ON engagements(project_id)")

    logger.info("✓ Added project_id to engagements table")


# Migration 22: Add project_id to reflexes for project-aware PREFLIGHT tracking
def migration_022_reflexes_project_id(cursor: sqlite3.Cursor):
    """
    Add project_id to reflexes table for project-aware epistemic assessments.

    This enables the sentinel gate to detect when the AI switches between projects
    within the same session and require a new PREFLIGHT assessment for the new
    project context.

    Sessions are TEMPORAL (bounded by context windows/compactions).
    Goals are STRUCTURAL (persist across sessions).
    PREFLIGHT assessments are now PROJECT-SCOPED (valid for specific project context).
    """
    add_column_if_missing(cursor, "reflexes", "project_id", "TEXT")

    # Add index for project-based queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_reflexes_project ON reflexes(project_id)")


# Migration 23: Add parent_session_id to sessions for sub-agent lineage tracking
def migration_023_sessions_parent_session_id(cursor: sqlite3.Cursor):
    """
    Add parent_session_id to sessions table for epistemic lineage tracking.

    When a sub-agent (e.g., test-goal-agent) creates its own session,
    parent_session_id links it back to the spawning session. This enables:
    - Epistemic lineage queries (who spawned whom)
    - Finding rollup from child sessions to parent
    - Preventing session file stomping (child sessions are explicitly linked)
    - Multi-agent coordination with clear provenance
    """
    import logging

    logger = logging.getLogger(__name__)

    add_column_if_missing(cursor, "sessions", "parent_session_id", "TEXT")

    # Index for parent-child queries (find all children of a session)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_parent ON sessions(parent_session_id)")

    logger.info("✓ Added parent_session_id to sessions table")


# Migration 24: Add attention_budgets and rollup_logs tables for epistemic attention budget
def migration_024_attention_budgets(cursor: sqlite3.Cursor):
    """
    Add tables for Epistemic Attention Budget system.

    attention_budgets: Track token/finding budgets allocated to parallel agent orchestration.
    rollup_logs: Record scored rollup decisions (accepted/rejected findings from sub-agents).
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS attention_budgets (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            total_budget INTEGER NOT NULL,
            allocated INTEGER DEFAULT 0,
            remaining INTEGER NOT NULL,
            strategy TEXT DEFAULT 'information_gain',
            domain_allocations TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,

            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_attention_budgets_session ON attention_budgets(session_id)")
    logger.info("✓ Created attention_budgets table")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rollup_logs (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            budget_id TEXT,
            agent_name TEXT NOT NULL,
            finding_hash TEXT NOT NULL,
            finding_text TEXT,
            score REAL NOT NULL,
            accepted BOOLEAN NOT NULL,
            reason TEXT,
            novelty REAL,
            domain_relevance REAL,
            timestamp REAL NOT NULL,

            FOREIGN KEY (session_id) REFERENCES sessions(session_id),
            FOREIGN KEY (budget_id) REFERENCES attention_budgets(id)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_rollup_logs_session ON rollup_logs(session_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_rollup_logs_budget ON rollup_logs(budget_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_rollup_logs_hash ON rollup_logs(finding_hash)")
    logger.info("✓ Created rollup_logs table")

    logger.info("✅ Migration 024 complete: Attention budget tables created")


def migration_025_transaction_id(cursor: sqlite3.Cursor):
    """
    Add transaction_id to epistemic artifact tables.

    Makes epistemic transactions first-class entities. A transaction_id (UUID)
    is generated at PREFLIGHT and links all artifacts (findings, unknowns,
    dead-ends, mistakes, assessments) created within that measurement window
    through to POSTFLIGHT.

    Enables:
    - Query all work within a transaction boundary
    - Explicit PREFLIGHT↔POSTFLIGHT linkage (replaces implicit timestamp ordering)
    - Cross-goal transaction boundaries for multi-goal sessions
    """
    # Core assessment table
    add_column_if_missing(cursor, "reflexes", "transaction_id", "TEXT")

    # Noetic artifact tables
    add_column_if_missing(cursor, "project_findings", "transaction_id", "TEXT")
    add_column_if_missing(cursor, "project_unknowns", "transaction_id", "TEXT")
    add_column_if_missing(cursor, "project_dead_ends", "transaction_id", "TEXT")
    add_column_if_missing(cursor, "mistakes_made", "transaction_id", "TEXT")

    # Praxic artifact table
    add_column_if_missing(cursor, "goals", "transaction_id", "TEXT")

    # Indexes for transaction queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_reflexes_transaction ON reflexes(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_findings_transaction ON project_findings(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_unknowns_transaction ON project_unknowns(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_dead_ends_transaction ON project_dead_ends(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_mistakes_transaction ON mistakes_made(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_goals_transaction ON goals(transaction_id)")

    logger.info("✓ Migration 025: Added transaction_id columns and indexes")


# Migration 26: Add post-test verification tables for grounded calibration
def migration_026_grounded_verification(cursor: sqlite3.Cursor):
    """
    Add tables for post-test verification system.

    Grounds epistemic calibration in objective evidence (test results,
    artifact counts, goal completion) rather than self-referential
    PREFLIGHT-to-POSTFLIGHT deltas.

    grounded_beliefs: Parallel Bayesian track using evidence as observations.
    verification_evidence: Raw evidence records per session.
    grounded_verifications: Per-session comparison of self-assessed vs grounded.
    calibration_trajectory: POSTFLIGHT-to-POSTFLIGHT evolution tracking.
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS grounded_beliefs (
            belief_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            ai_id TEXT NOT NULL,
            vector_name TEXT NOT NULL,
            mean REAL NOT NULL,
            variance REAL NOT NULL,
            evidence_count INTEGER DEFAULT 0,
            last_observation REAL,
            last_observation_source TEXT,
            self_referential_mean REAL,
            divergence REAL,
            last_updated REAL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_grounded_beliefs_ai_vector
            ON grounded_beliefs(ai_id, vector_name)
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS verification_evidence (
            evidence_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            source TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            raw_value TEXT,
            normalized_value REAL NOT NULL,
            quality TEXT NOT NULL,
            supports_vectors TEXT NOT NULL,
            collected_at REAL NOT NULL,
            metadata TEXT,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_verification_evidence_session
            ON verification_evidence(session_id)
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS grounded_verifications (
            verification_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            ai_id TEXT NOT NULL,
            self_assessed_vectors TEXT NOT NULL,
            grounded_vectors TEXT,
            calibration_gaps TEXT,
            grounded_coverage REAL,
            overall_calibration_score REAL,
            evidence_count INTEGER DEFAULT 0,
            sources_available TEXT,
            sources_failed TEXT,
            domain TEXT,
            goal_id TEXT,
            created_at REAL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_grounded_verifications_session
            ON grounded_verifications(session_id)
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS calibration_trajectory (
            point_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            ai_id TEXT NOT NULL,
            vector_name TEXT NOT NULL,
            self_assessed REAL NOT NULL,
            grounded REAL,
            gap REAL,
            domain TEXT,
            goal_id TEXT,
            timestamp REAL NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_calibration_trajectory_ai_vector
            ON calibration_trajectory(ai_id, vector_name, timestamp)
    """)

    logger.info("✅ Migration 026 complete: Post-test verification tables created")


# Migration 27: Drop deprecated session-scoped noetic tables
def migration_027_drop_session_noetic_tables(cursor: sqlite3.Cursor):
    """
    Drop deprecated session-scoped noetic artifact tables.

    These tables were created in migration 013 as part of a "dual-scope" approach
    that stored breadcrumbs in both session_* and project_* tables. This design
    was superseded:

    1. All noetic artifacts now go to project_* tables (with session_id + transaction_id)
    2. The session_* methods in BreadcrumbRepository are deprecated stubs
    3. Sessions delineate compact windows only — not epistemic boundaries
    4. Transactions are the atomic unit for epistemic measurement

    Tables dropped:
    - session_findings → use project_findings
    - session_unknowns → use project_unknowns
    - session_dead_ends → use project_dead_ends
    - session_mistakes → use mistakes_made

    This enables cleaner cross-trajectory pattern matching since all artifacts
    live in project-scoped tables with transaction_id linkage.
    """
    import logging

    logger = logging.getLogger(__name__)

    tables_to_drop = [
        "session_findings",
        "session_unknowns",
        "session_dead_ends",
        "session_mistakes",
    ]

    for table in tables_to_drop:
        try:
            # Check if table exists before dropping
            cursor.execute(f"SELECT name FROM sqlite_master WHERE type='table' AND name='{table}'")
            if cursor.fetchone():
                # Check row count for logging
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                count = cursor.fetchone()[0]
                if count > 0:
                    logger.warning(f"⚠️  Dropping {table} with {count} rows (data migrated to project_* tables)")
                cursor.execute(f"DROP TABLE {table}")
                logger.info(f"✓ Dropped deprecated table: {table}")
            else:
                logger.debug(f"✓ Table {table} already dropped or never existed")
        except Exception as e:
            logger.warning(f"⚠️  Could not drop {table}: {e}")

    logger.info("✅ Migration 027 complete: Deprecated session noetic tables dropped")


def migration_028_investigation_branches_transaction_id(cursor: sqlite3.Cursor):
    """
    Add transaction_id to investigation_branches for epistemic continuity.

    Sub-agent branches should participate in the parent's epistemic transaction,
    allowing their learnings to contribute to the parent's POSTFLIGHT delta and
    grounded calibration.
    """
    import logging

    logger = logging.getLogger(__name__)

    add_column_if_missing(cursor, "investigation_branches", "transaction_id", "TEXT")
    logger.info("✅ Migration 028 complete: Added transaction_id to investigation_branches")


def migration_029_goals_transaction_index(cursor: sqlite3.Cursor):
    """
    Add index on goals.transaction_id for efficient transaction-scoped queries.

    Goals are structurally project-scoped but temporally transaction-scoped.
    Transactions (PREFLIGHT→POSTFLIGHT measurement windows) span compaction
    boundaries, making them the natural scope for epistemic measurement.

    This index enables:
    - get_transaction_goals(transaction_id)
    - query_goals_by_transaction()
    - Transaction-scoped goal completion tracking
    """
    import logging

    logger = logging.getLogger(__name__)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_goals_transaction_id
        ON goals(transaction_id)
    """)
    logger.info("✅ Migration 029 complete: Added index on goals.transaction_id")


# Migration 30: Entity-agnostic columns + assumptions/decisions tables (v0.6.0)
def migration_030_entity_agnostic_intent_layer(cursor: sqlite3.Cursor):
    """Add entity_type/entity_id to artifact tables, create assumptions and decisions tables."""
    # Add entity_type/entity_id to existing artifact tables
    for table in [
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "epistemic_sources",
        "goals",
    ]:
        add_column_if_missing(cursor, table, "entity_type", "TEXT", "'project'")
        add_column_if_missing(cursor, table, "entity_id", "TEXT")

    # Backfill entity_id from project_id
    for table in [
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "epistemic_sources",
        "goals",
    ]:
        cursor.execute(f"UPDATE {table} SET entity_id = project_id WHERE entity_id IS NULL")

    # assumptions and decisions tables created via SCHEMAS (CREATE IF NOT EXISTS)
    logger.info("✅ Migration 030 complete: Entity-agnostic intent layer columns added")


def migration_031_phase_aware_calibration(cursor: sqlite3.Cursor):
    """Add phase column to grounded verification tables for noetic/praxic calibration split."""
    add_column_if_missing(cursor, "grounded_beliefs", "phase", "TEXT", "'combined'")
    add_column_if_missing(cursor, "grounded_verifications", "phase", "TEXT", "'combined'")
    add_column_if_missing(cursor, "calibration_trajectory", "phase", "TEXT", "'combined'")

    # Index for phase-filtered trajectory queries (earned autonomy threshold computation)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_calibration_trajectory_phase
            ON calibration_trajectory(ai_id, phase, vector_name, timestamp)
    """)
    logger.info("✅ Migration 031 complete: Phase-aware calibration columns added")


def migration_032_calibration_disputes(cursor: sqlite3.Cursor):
    """Add calibration_disputes table for AI pushback on measurement artifacts."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS calibration_disputes (
            dispute_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            vector TEXT NOT NULL,
            reported_value REAL NOT NULL,
            expected_value REAL NOT NULL,
            reason TEXT NOT NULL,
            evidence TEXT,
            work_context TEXT,
            status TEXT DEFAULT 'open',
            resolution TEXT,
            created_at REAL DEFAULT (strftime('%s', 'now')),
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_calibration_disputes_session
            ON calibration_disputes(session_id)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_calibration_disputes_vector_status
            ON calibration_disputes(vector, status)
    """)
    logger.info("✅ Migration 032 complete: calibration_disputes table created")


def migration_034_subagent_sessions(cursor: sqlite3.Cursor):
    """
    Move subagent child sessions out of the main `sessions` table into a
    dedicated `subagent_sessions` table.

    Background: SubagentStart hook used to call SessionDatabase.create_session
    for every Task spawn (Explore, general-purpose, superpowers:* etc.),
    polluting the main sessions table. Subagent rows are newer than parents,
    so post-compact and other "recent sessions" diagnostics surfaced only
    subagent children — masking missing parents and adding visual clutter
    to dashboards and queries that don't filter on parent_session_id.

    This migration:
      1. Creates the subagent_sessions table (no-op if SCHEMAS already
         created it on a fresh DB).
      2. Copies all sessions rows where parent_session_id IS NOT NULL into
         subagent_sessions.
      3. Deletes those rows from the main sessions table.

    Safe: only rows that were children of a Task spawn are touched. The
    parent's row (parent_session_id IS NULL) stays in `sessions`.

    parent_session_id alone does not identify a subagent shell: `session-create`
    config and any create_session caller can set it. A child that has rows in any
    other table keyed by session_id (reflexes, goals, findings, ...) is real work,
    and deleting it would orphan them, so it stays. A subagent shell never had any:
    its epistemic rollup lives in subagent_sessions.
    """
    import logging

    logger = logging.getLogger(__name__)

    # Step 1: ensure subagent_sessions table exists (idempotent — fresh
    # installs already created it via SCHEMAS).
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS subagent_sessions (
            session_id TEXT PRIMARY KEY,
            agent_name TEXT NOT NULL,
            parent_session_id TEXT NOT NULL,
            project_id TEXT,
            instance_id TEXT,
            start_time TIMESTAMP NOT NULL,
            end_time TIMESTAMP,
            status TEXT NOT NULL DEFAULT 'active',
            rollup_summary TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Child rows that carry recorded work stay put. Tables are discovered, not listed,
    # so one added later is covered too.
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT IN ('sessions', 'subagent_sessions')"
    )
    keyed_by_session = []
    for (table,) in cursor.fetchall():
        if any(col[1] == "session_id" for col in cursor.execute(f'PRAGMA table_info("{table}")').fetchall()):
            keyed_by_session.append(table)
    has_work = "".join(
        f' AND NOT EXISTS (SELECT 1 FROM "{t}" WHERE "{t}".session_id = sessions.session_id)' for t in keyed_by_session
    )
    shell_rows = f"parent_session_id IS NOT NULL{has_work}"

    # Step 2: count rows to migrate (for the log message + safety check)
    cursor.execute(f"SELECT COUNT(*) FROM sessions WHERE {shell_rows}")
    to_migrate = cursor.fetchone()[0]

    if to_migrate == 0:
        logger.info("✅ Migration 034 complete: no subagent rows to move")
        return

    # Step 3: copy subagent children into the new table.
    # ai_id is repurposed as agent_name. Status defaults to 'completed'
    # because legacy rows we're migrating already had end_time set or are
    # orphaned (no live subagent will be using them).
    cursor.execute(f"""
        INSERT OR IGNORE INTO subagent_sessions (
            session_id, agent_name, parent_session_id,
            project_id, instance_id, start_time, end_time,
            status, created_at
        )
        SELECT
            session_id, ai_id, parent_session_id,
            project_id, instance_id, start_time, end_time,
            CASE WHEN end_time IS NOT NULL THEN 'completed' ELSE 'orphaned' END,
            created_at
        FROM sessions
        WHERE {shell_rows}
    """)
    migrated = cursor.rowcount

    # Step 4: delete the migrated rows from the main sessions table.
    cursor.execute(f"DELETE FROM sessions WHERE {shell_rows}")
    deleted = cursor.rowcount

    logger.info(
        f"✅ Migration 034 complete: moved {migrated}/{to_migrate} subagent "
        f"sessions to subagent_sessions table, deleted {deleted} from sessions"
    )


def migration_033_codebase_model(cursor: sqlite3.Cursor):
    """
    Add codebase model tables for temporal entity tracking.

    Tables are created via SCHEMAS (CREATE IF NOT EXISTS) so this migration
    is a no-op for fresh installs. For upgrades, it ensures the tables exist
    and adds FTS5 for fact full-text search.

    Inspired by world-model-mcp (MIT, github.com/Nubaeon/world-model-mcp).
    """
    import logging

    logger = logging.getLogger(__name__)

    # Tables are created via codebase_model_schema.py SCHEMAS (idempotent).
    # This migration adds FTS5 virtual table for fact search.
    #
    # codebase_facts is no longer created by the schema (migration 077 drops it, David's dead-code ruling 2026-10-26), so on a fresh install
    # there is no table to index and a trigger on it would fail. An upgrade that still has the table gets the index here, and 077 then
    # drops the table (and the index) if it is empty.
    if not cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'codebase_facts'").fetchone():
        logger.info("Migration 033 skipped: no codebase_facts table (retired by migration 077)")
        return
    cursor.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS codebase_facts_fts USING fts5(
            fact_text,
            content='codebase_facts',
            content_rowid='rowid'
        )
    """)

    # Sync triggers for FTS5
    cursor.execute("""
        CREATE TRIGGER IF NOT EXISTS codebase_facts_ai AFTER INSERT ON codebase_facts BEGIN
            INSERT INTO codebase_facts_fts(rowid, fact_text) VALUES (new.rowid, new.fact_text);
        END
    """)
    cursor.execute("""
        CREATE TRIGGER IF NOT EXISTS codebase_facts_ad AFTER DELETE ON codebase_facts BEGIN
            DELETE FROM codebase_facts_fts WHERE rowid = old.rowid;
        END
    """)
    cursor.execute("""
        CREATE TRIGGER IF NOT EXISTS codebase_facts_au AFTER UPDATE ON codebase_facts BEGIN
            UPDATE codebase_facts_fts SET fact_text = new.fact_text WHERE rowid = new.rowid;
        END
    """)

    logger.info("✅ Migration 033 complete: Codebase model tables and FTS5 index created")


ALL_MIGRATIONS: list[tuple[str, str, Callable]] = [
    (
        "001_cascade_workflow_columns",
        "Add CASCADE workflow tracking to cascades",
        migration_001_cascade_workflow_columns,
    ),
    ("002_epistemic_delta", "Add epistemic delta JSON to cascades", migration_002_epistemic_delta),
    ("003_cascade_goal_tracking", "Add goal tracking to cascades", migration_003_cascade_goal_tracking),
    ("004_goals_status", "Add status column to goals", migration_004_goals_status),
    ("005_sessions_project_id", "Add project_id to sessions", migration_005_sessions_project_id),
    ("006_sessions_subject", "Add subject filtering to sessions", migration_006_sessions_subject),
    ("007_findings_impact", "Add impact scoring to project_findings", migration_007_findings_impact),
    (
        "008_migrate_legacy_to_reflexes",
        "Migrate legacy epistemic tables to reflexes",
        migration_008_migrate_legacy_to_reflexes,
    ),
    ("009_goals_project_id", "Add project_id to goals table", migration_009_goals_project_id),
    ("010_sessions_bootstrap_level", "Add bootstrap_level to sessions", migration_010_sessions_bootstrap_level),
    ("011_mistakes_project_id", "Add project_id to mistakes_made", migration_011_mistakes_project_id),
    ("012_unknowns_impact", "Add impact scoring to project_unknowns", migration_012_unknowns_impact),
    (
        "013_session_scoped_breadcrumbs",
        "Add session-scoped breadcrumb tables (dual-scope Phase 1)",
        migration_013_session_scoped_breadcrumbs,
    ),
    (
        "014_lessons_and_knowledge_graph",
        "Add lessons and knowledge graph tables for epistemic procedural knowledge",
        migration_014_lessons_and_knowledge_graph,
    ),
    (
        "015_sessions_instance_id",
        "Add instance_id to sessions for multi-instance isolation",
        migration_015_sessions_instance_id,
    ),
    (
        "016_auto_captured_issues",
        "Add auto_captured_issues table for issue tracking",
        migration_016_auto_captured_issues,
    ),
    (
        "017_project_type_and_tags",
        "Add project_type, project_tags, parent_project_id for workspace management",
        migration_017_project_type_and_tags,
    ),
    (
        "018_project_relationships",
        "Add project_relationships table for cross-project links",
        migration_018_project_relationships,
    ),
    (
        "019_cross_project_finding_links",
        "Add cross_project_finding_links for shared learnings",
        migration_019_cross_project_finding_links,
    ),
    (
        "020_client_projects",
        "Add client_projects junction table for client-project relationships",
        migration_020_client_projects,
    ),
    (
        "021_engagements_project_id",
        "Add project_id to engagements for direct project scoping",
        migration_021_engagements_project_id,
    ),
    (
        "022_reflexes_project_id",
        "Add project_id to reflexes for project-aware PREFLIGHT tracking",
        migration_022_reflexes_project_id,
    ),
    (
        "023_sessions_parent_session_id",
        "Add parent_session_id to sessions for sub-agent lineage tracking",
        migration_023_sessions_parent_session_id,
    ),
    (
        "024_attention_budgets",
        "Add attention_budgets and rollup_logs tables for epistemic attention budget",
        migration_024_attention_budgets,
    ),
    (
        "025_transaction_id",
        "Add transaction_id to epistemic artifact tables for first-class transaction tracking",
        migration_025_transaction_id,
    ),
    (
        "026_grounded_verification",
        "Add post-test verification tables for grounded calibration",
        migration_026_grounded_verification,
    ),
    (
        "027_drop_session_noetic_tables",
        "Drop deprecated session-scoped noetic tables (sessions delineate compact windows only)",
        migration_027_drop_session_noetic_tables,
    ),
    (
        "028_investigation_branches_transaction_id",
        "Add transaction_id to investigation_branches for sub-agent epistemic continuity",
        migration_028_investigation_branches_transaction_id,
    ),
    (
        "029_goals_transaction_index",
        "Add index on goals.transaction_id for transaction-scoped queries",
        migration_029_goals_transaction_index,
    ),
    (
        "030_entity_agnostic_intent_layer",
        "Add entity_type/entity_id to artifact tables, assumptions and decisions tables (v0.6.0)",
        migration_030_entity_agnostic_intent_layer,
    ),
    (
        "031_phase_aware_calibration",
        "Add phase column to grounded verification tables for noetic/praxic calibration split",
        migration_031_phase_aware_calibration,
    ),
    (
        "032_calibration_disputes",
        "Add calibration_disputes table for AI pushback on measurement artifacts",
        migration_032_calibration_disputes,
    ),
    (
        "033_codebase_model",
        "Add codebase model tables for temporal entity tracking (world-model-mcp absorption)",
        migration_033_codebase_model,
    ),
    (
        "034_subagent_sessions",
        "Move subagent child sessions out of main sessions table to dedicated subagent_sessions table",
        migration_034_subagent_sessions,
    ),
    (
        "035_three_vector_storage",
        "Add three-vector storage schema for Sentinel reframe (A3 Wave 1)",
        lambda cursor: migration_035_three_vector_storage(cursor),
    ),
    (
        "036_provenance_graph",
        "Add provenance graph columns: source_refs on findings, evidence_refs on decisions, resolution_finding_id on unknowns",
        lambda cursor: migration_036_provenance_graph(cursor),
    ),
    (
        "037_composable_lessons",
        "Evolve lessons into composable epistemic patterns with abstraction levels, sharing, EKG connections, triggers, output renderers",
        lambda cursor: migration_037_composable_lessons(cursor),
    ),
    (
        "038_goal_lifecycle_simplify",
        "Simplify goal lifecycle: convert stale/blocked to in_progress, support planned status",
        lambda cursor: migration_038_goal_lifecycle_simplify(cursor),
    ),
    (
        "039_artifact_visibility",
        "Add visibility tier (public/shared/local, default shared) to artifact tables for Phase 0 visibility primitive (PROPOSAL_VISIBILITY_TIERS.md)",
        lambda cursor: migration_039_artifact_visibility(cursor),
    ),
    (
        "040_epistemic_source",
        "Add epistemic_source field (intuition/search/mixed/NULL) to artifact tables for source-aware Sentinel calibration substrate (PROMPT_FOR_EMPIRICA_CLAUDE_source_aware_sentinel.md)",
        lambda cursor: migration_040_epistemic_source(cursor),
    ),
    (
        "041_artifact_edges",
        "Add normalized artifact_edges table + backfill from data.edges JSON (v0.5 LOCAL-ARTIFACTS daemon — fixes silent edge-drop on assumptions/decisions, enables cheap inverse queries)",
        lambda cursor: migration_041_artifact_edges(cursor),
    ),
    (
        "042_impact_on_dead_ends_and_mistakes",
        "Add impact column to project_dead_ends and mistakes_made (long-lived DBs missed migrations 007/012 for these two tables — daemon /dead-ends endpoint 500s without this)",
        lambda cursor: migration_042_impact_on_dead_ends_and_mistakes(cursor),
    ),
    (
        "043_goal_description",
        "Add description TEXT column to goals (Linear/GitHub/Jira pattern: title-shaped objective + optional rich body) — extension Claude flagged the title-vs-context-rich tension after the 1000→2000 mitigation in 1.9.6",
        lambda cursor: migration_043_goal_description(cursor),
    ),
    (
        "044_source_lifecycle",
        "Add archive lifecycle columns (archived, archive_reason, archive_target_id, lifecycle_audit_log) to epistemic_sources for SOURCES_LIFECYCLE_SPEC Phase 1 (soft-delete + supersession). Empirica-Core CLI parity per the Cortex spec; empirica is the authoritative store.",
        lambda cursor: migration_044_source_lifecycle(cursor),
    ),
    (
        "045_assumption_decision_description",
        "Add description TEXT column to assumptions + decisions (markdown-first artifacts series — mirrors goals migration 043). Extension renders as prettified markdown.",
        lambda cursor: migration_045_assumption_decision_description(cursor),
    ),
    (
        "046_refdocs_to_sources",
        "Migrate project_reference_docs rows into epistemic_sources with source_type='pointer'. Phase 1 of refdocs→sources unification (goal 3d6aeb08). Idempotent — skips rows already migrated by id. The old table stays in place this phase; reader+writer switch over to sources, CLI drop + table drop in a follow-up.",
        lambda cursor: migration_046_refdocs_to_sources(cursor),
    ),
    (
        "047_drop_project_reference_docs",
        "Drop project_reference_docs table — Phase 3 of refdocs→sources unification (goal 3d6aeb08). All data was migrated to epistemic_sources(type='pointer') by migration 046; CLI surface was dropped in Phase 2 (no writers); reader was switched in Phase 1 (no readers). Final structural cleanup. Idempotent — skips when table doesn't exist (fresh DBs that never had it).",
        lambda cursor: migration_047_drop_project_reference_docs(cursor),
    ),
    (
        "048_beads_table",
        "Add beads v0 coordination-records table (HISTORICAL — the v0 bead concept retired 2026-06-02 / empirica 1.11.2; cross-practitioner coordination state lives in cortex-resident SER now per empirica-cortex SHARED_EPISTEMIC_RECORD.md). Table kept intact for legacy-row readability; no current code path writes to it.",
        lambda cursor: migration_048_beads_table(cursor),
    ),
    (
        "049_source_visibility",
        "Add visibility tier column to epistemic_sources (substrate prereq for cross-mesh epistemic source map). Sources missed migration 039's visibility wave because source-add uses a hand-rolled INSERT rather than the breadcrumbs repo path. Default 'shared' matches the artifact-table invariant.",
        lambda cursor: migration_049_source_visibility(cursor),
    ),
    (
        "050_source_content_identity",
        "Add content-identity columns (content_hash, size_bytes, canonical_path, mime_type) to epistemic_sources — empirica slice of the unified source-identity model: reconcile matching + sync-when-small both key on content identity; canonical_path ends the source_url path/URL overload behind the title-in-url bug class.",
        lambda cursor: migration_050_source_content_identity(cursor),
    ),
    (
        "051_goals_engagement_id",
        "Add nullable engagement_id column to goals — scopes a goal to an engagement (the artifact → goal → engagement linkage of the engagement substrate). Cross-db by-id reference (goals in sessions.db, engagements in workspace.db); no FK, enforced at the API layer.",
        lambda cursor: migration_051_goals_engagement_id(cursor),
    ),
    (
        "052_weave_enforce_events",
        "Create weave_enforce_events — durable telemetry for the artifact-graph gate. The weave-enforce verdict at CHECK (connectivity vs floor, band, block/override) was computed transiently and never persisted; this table is the durable record one row per CHECK, written fail-open. Feeds enforcement-report telemetry and the adaptive-enforcement (patience) consecutive-miss history.",
        lambda cursor: migration_052_weave_enforce_events(cursor),
    ),
    (
        "053_blindspot_events",
        "Create blindspot_events — durable substrate for blindspot detection: surfaced candidates + outcome (surfaced/acknowledged/dismissed/regretted). Written fail-open. Feeds blindspot-report telemetry and the POSTFLIGHT regret loop (a dismissed blindspot that later became a mistake/dead-end). Instrument-before-surface.",
        lambda cursor: migration_053_blindspot_events(cursor),
    ),
    (
        "054_source_review_state",
        "Add review-state columns (last_reviewed_at, review_verdict) to epistemic_sources — the REVIEW half of the source-lifecycle triad (CHECK=sources-check, UPDATE=source-update). source-review appends a 'reviewed' event to lifecycle_audit_log AND stamps the latest verdict here so review state is queryable (surface unreviewed / stale-review sources) without parsing the JSON audit log. Additive + idempotent via add_column_if_missing.",
        lambda cursor: migration_054_source_review_state(cursor),
    ),
    (
        "055_source_cortex_uuid",
        "Add cortex_uuid alias column to epistemic_sources — Unified Source Identity P1 (Option A, dual-resolution). A local source keeps its own PK and stores the catalogue uuid as an alias; the daemon resolves `id OR cortex_uuid` so a client holding only the cortex uuid still resolves the local source (kills the two-id-space 404). sources-reconcile populates the alias non-destructively by default; the destructive PK-swap stays opt-in via --converge. Indexed. Additive + idempotent via add_column_if_missing.",
        lambda cursor: migration_055_source_cortex_uuid(cursor),
    ),
    (
        "056_goals_archived",
        "Add archived/archived_at columns to goals — goal-lifecycle archive-after-X (mirrors source-archive). A completed goal older than N days can be archived (hidden from the completed list unless --include-archived) so the completed view doesn't grow unbounded; goals-reopen un-archives. Indexed. Additive + idempotent via add_column_if_missing.",
        lambda cursor: migration_056_goals_archived(cursor),
    ),
    (
        "057_finding_resolution",
        "Add resolution state (is_resolved, resolution, resolved_timestamp, superseded_by) to project_findings — the finding-resolve/prune primitive (#307). Findings were the only artifact type with no resolve verb, so stale/superseded findings could only passively decay and kept resurfacing high in PREFLIGHT/CHECK. A resolved finding is kept for history but dropped from live retrieval (read-time SQLite reconcile), mirroring project_unknowns.is_resolved. superseded_by links a superseded finding → its replacement. Additive + idempotent via add_column_if_missing.",
        lambda cursor: migration_057_finding_resolution(cursor),
    ),
    (
        "058_prevention_events",
        "Create prevention_events — the positive-polarity mirror of blindspot_events (prevention-currency Leg A, PREVENTION_MEASUREMENT_SPEC.md). One row per exposure of an anti-pattern prior on a subject; advanced at POSTFLIGHT to prevented (acknowledged + no same-subject failure in window W) or failed (a measured miss). Provenance: author_practice != beneficiary_practice = beneficiary-independence (anti-collusion); shadow flags an EXP-SHADOW control non-exposure. Written fail-open. Idempotent via CREATE TABLE IF NOT EXISTS.",
        lambda cursor: migration_058_prevention_events(cursor),
    ),
    (
        "059_prevention_outcome_family",
        "Add outcome_family to prevention_events — the 2nd outcome family (fabrication-detection-floor). prevention + fabrication-incidence share the event machinery but have different failure signals, so family is explicit: the POSTFLIGHT detector resolves only outcome_family='prevention' rows (mistake/dead-end signal), leaving fabrication rows for a distinct grounding/verification oracle (deferred — spec §6 Q4). Additive + idempotent via add_column_if_missing.",
        lambda cursor: migration_059_prevention_outcome_family(cursor),
    ),
    (
        "060_artifact_falsifiability",
        "Make permanent-constraint artifacts falsifiable (ARTIFACT_LIFECYCLE_AND_OUTCOME_FEEDBACK.md Phase 1). dead_end (750 rows) and mistake (133) had NO lifecycle columns at all: they are permanent NEGATIVE guidance retrieved to steer practitioners away, nothing ever retries them, so a mistaken one was invisible by construction and silently removed a viable approach from the practice's option space forever. Both get the SAME invalidation shape — David 2026-07-27: 'no longer actionable' and 'was wrong' are practically one state (invalidate, then re-derive if pertinent). dead_ends also get `domain` for DOMAIN-SCOPED staleness (a dead-end about a fast-moving dependency rots faster than one about arithmetic). blindspot_events gets `derived_from` because a blindspot is INFERRED from other artifacts and inherits the fate of its premises — stored so propagation can flag stale_inputs and re-derive rather than auto-invalidate. Additive, nullable, idempotent.",
        lambda cursor: migration_060_artifact_falsifiability(cursor),
    ),
    (
        "061_finding_resolution_kind",
        "Add resolution_kind to project_findings — a CLOSED vocabulary for WHY a finding was resolved. Migration 057 gave findings is_resolved + a free-text `resolution`, and free text cannot be queried or offered as a choice. Measured 2026-07-30 on this practice: of 1268 resolved findings, 1267 resolve as stale/superseded/snapshot and exactly ONE as an error — a true error rate of 1-in-4199 over six months is not plausible, so errors were not being EXPRESSED rather than not occurring. Gardening was staleness-only because staleness was the only word the surface offered. The kinds separate the two events free text conflates: `stale` (was true, aged out), `superseded` (replaced by a named newer artifact), `retracted` (was FALSE when written — the missing one), `mistyped` (belongs to another artifact type; records the correct type without moving the row, since types are separate TABLES and a true retype must preserve id/edges/provenance). Completes for findings what migration 060 did for dead_ends and mistakes. Additive, nullable — NULL stays a legitimate 'never classified' state rather than being backfilled into a false verdict, since backfilling 1268 prose resolutions would be inference, not fact.",
        lambda cursor: migration_061_finding_resolution_kind(cursor),
    ),
    (
        "062_transaction_claims",
        "Create transaction_claims — per-claim grounding, declared at CHECK and adjudicated at POSTFLIGHT (David-directed 2026-07-31, from cortex SER item 3). `know` is a scalar over heterogeneous beliefs: an HONEST know=0.82 can be eleven well-grounded claims plus one pure guess, and the average conceals the outlier that breaks. A claim carries HOW it was grounded (read | ran | retrieved | assumed) and later WHAT HAPPENED (held | refuted | untested). `retrieved` is deliberately distinct from `read`: our own prior artifacts are TESTIMONY, not observation — true when written, ageing like any prior — which is the hole that cost cortex four wrong design rules when a logged decision said 'one row per show, upserted' and the data was a time series. `untested` is the verdict that carries the value: refuted is rare, held is cheap, and 'I acted on this and never checked it' is precisely what the scalar cannot express. Advisory in v0 — nothing blocks a POSTFLIGHT; unadjudicated claims are FORCED to untested rather than left NULL so 'never adjudicated' and 'nothing declared' never collapse into the same count.",
        lambda cursor: migration_062_transaction_claims(cursor),
    ),
    (
        "063_finding_retrieval_signal",
        "Add last_retrieved_at + retrieval_count to project_findings — stamp WHEN an artifact was actually surfaced, so relevance has a signal that is not age. Proposed by empirica-outreach from a sweep of 636 unresolved findings, and the evidence is that AGE IS THE WRONG AXIS: their single most valuable artifact was a MAY finding whose symptom string matched a live log line and produced a root cause, while a finding written four days earlier was wrong on arrival. Any TTL or age-decay model would have destroyed the valuable one and kept the noise. Retrieval frequency separates them — a high-impact finding never surfaced in three months is either mis-scored or dead, and one surfaced constantly is load-bearing regardless of when it was written. project_dead_ends got last_revisited_at in migration 060, but that column is written by GARDENING rather than by retrieval, so the free signal was discarded; findings are the largest population (636 vs 186 on outreach) and had the weakest machinery. Additive and nullable: NULL means 'never surfaced since this column existed', a legitimate queryable state and NOT 'never useful' — backfilling it would invent history.",
        lambda cursor: migration_063_finding_retrieval_signal(cursor),
    ),
    (
        "064_subtask_status_vocabulary",
        "Normalize `subtasks.status` 'complete' -> 'completed'. One table, two words for one state, and the rollups only count the plural: goals.py's per-goal progress does SUM(CASE WHEN s.status = 'completed'), so every row carrying the singular is silently counted as NOT done. Measured on the empirica practice: 67 rows 'complete', 1162 'completed', 895 'pending'. This is DEAD legacy data, not a live vocabulary split — TaskStatus.COMPLETED is 'completed' and no current writer emits the singular; the 67 rows span 2025-12-03 to 2026-02-03 and nothing has written that value in the six months since. So it is a one-time normalization, not a two-writers problem needing a reader contract. Reader tolerance stays where it exists (bootstrap circles filters NOT IN ('complete','completed')): fleet DBs migrate on their own next run, and a reader that assumes the migration already ran is a reader that breaks on the DB that has not.",
        lambda cursor: migration_064_subtask_status_vocabulary(cursor),
    ),
    (
        "065_backfill_goal_project_id_from_session",
        "Scope goals stranded with an empty project_id, from session EVIDENCE only. A goal with no project_id is invisible to every project-scoped listing — which is the default one — so it is unaddressable rather than lost. Measured 2026-08-07: 305 of 1520 on the empirica practice, and fleet-wide (cortex 72, one archive 216, autopilot 9). Writes ONLY where the goal's own session row names a project, because a practice db can hold more than one registered project (this one holds two: Empirica and empirica-platform), so assigning the rest to the main project is an inference — and an inference shipped as a migration hardens into a fact on every machine at once. Provenance recorded in goal_data so the write is reversible and distinguishable from a project_id the practitioner set.",
        lambda cursor: migration_065_backfill_goal_project_id_from_session(cursor),
    ),
    (
        "066_normalize_text_created_timestamp",
        "Normalize TEXT created_timestamp to REAL (epoch). Legacy rows stored the epoch as a TEXT string in an otherwise-numeric column, and SQLite sorts TEXT above every number — so those rows are returned as the NEWEST by every `ORDER BY created_timestamp DESC`, including the breadcrumbs queries that build injected session context, surfacing 8-month-old findings as if just written (measured 2026-08-12: 13 rows on the empirica practice). Idempotent + defensive across every table carrying created_timestamp: casts only numeric epoch text (10+ leading digits), leaving REAL rows and any non-epoch text (e.g. an ISO date) untouched rather than mangling it into a wrong year. The write path already stamps REAL; this fixes the legacy pocket only.",
        lambda cursor: migration_066_normalize_text_created_timestamp(cursor),
    ),
    (
        "067_retrieval_telemetry_all_types",
        "Extend the retrieval signal from migration 063 to every artifact type, and make the before/after split answerable. 063 gave last_retrieved_at + retrieval_count to project_findings ONLY, and the column then acquired exactly one writer — bootstrap's circle 1, on the narrowest query in the system (findings inside an active goal, 7-day window). PREFLIGHT/CHECK context injection, project-search and investigate stamped nothing, so a finding surfaced dozens of times still read 0, which is also what 'never surfaced' looks like: the two states a reader must distinguish rendered identically and the broken one looked healthy. Found from outside by empirica-paper counting 9 retrievals across 444 later-resolved findings over 46 stores, not by anything here. Adds the pair to project_unknowns, project_dead_ends, decisions, assumptions and mistakes_made, plus retrieval_count_at_resolution on every resolvable type. That last column is the point: a cumulative counter cannot answer 'how often was this surfaced BEFORE it was resolved' — count is lifetime and last_retrieved_at is only the most recent — so the counter is snapshotted at resolution and the split becomes exact at counter cost, without a retrieval-event table. The post-resolution delta is independently load-bearing for core: a resolved artifact that keeps being retrieved means a retrieval filter is leaking, which is a bug that actually existed (a findings query in bootstrap that never honoured is_resolved). NOT backfilled — inventing retrieval history would poison the signal it exists to provide — and the instrumentation epoch is already recoverable from schema_migrations.applied_at, so a 0 written before this ran stays distinguishable from a 0 measured after it.",
        lambda cursor: migration_067_retrieval_telemetry_all_types(cursor),
    ),
    (
        "068_goal_completion_reason",
        "Add completion_reason to goals — the account of WHY a goal closed, which the CLI accepted and threw away. `goals-complete --reason` read the flag into `close_reason` and passed it to exactly one consumer, `_gc_close_beads`, which is guarded by `if beads_issue_id` and does nothing for a goal not linked to BEADS. Most goals are not, so for them the flag was an ADVERTISED NO-OP: accepted, documented, discarded, no error. Reported by empirica-workspace (prop_t5upgjxwijdjhpwcfe72ow23vq) after searching every TEXT column of every table for a submitted reason and finding zero hits; confirmed here against two closures written the same hour, both gone. It survived because a closure reason is written and never read back in the same session — there is no moment where its absence becomes visible, and the CLI's 'Completed goal' says nothing to contradict the assumption that it landed. The fix has precedent in this schema rather than being a new idea: subtasks.completion_evidence already exists and holds 1197 populated rows, so the SUBTASK verb persists its rationale while the GOAL verb did not. Load-bearing because a closed goal without it cannot distinguish achieved from abandoned from superseded, and superseded-not-achieved is exactly what a closure reason exists to carry into the next session. Additive and nullable; NOT backfilled, since 'completed' is the default the flag falls back to and writing it everywhere would fabricate rationale for goals that never supplied one.",
        lambda cursor: migration_068_goal_completion_reason(cursor),
    ),
    (
        "069_cascade_work_type",
        "Add work_type to cascades — the category axis of the transaction record, accepted at PREFLIGHT, used to weight calibration categories, and then discarded. Measured by empirica-autonomy (prop_764q2pdzgzfo5hzn4v6xxopywm, 2026-09-11): no work_type column on cascades, epistemic_snapshots, goals, calibration_trajectory or compliance_checks, and calibration_trajectory.domain reads 'default' on all 12,105 rows — so the one dimension every transaction declares about itself is unrecoverable from the store. The vocabulary is already controlled at input (PreflightInput pattern-validates 12 values), so this is a column for a value that is validated and in-hand at the moment the cascade row is INSERTed, one line upstream. Nullable, NOT backfilled: the transaction file that carried work_type is overwritten per-transaction, so history cannot be reconstructed without inventing it.",
        lambda cursor: migration_069_cascade_work_type(cursor),
    ),
    (
        "070_calibration_trajectory_provenance",
        "Add transaction_id, evidence_count, primary_source and grounded_raw to calibration_trajectory — the provenance of a grounded observation, computed on every POSTFLIGHT and then thrown away. The row stored `grounded` and `gap` and nothing about where the number came from, so a `grounded=0.0` was indistinguishable from an observation of a different SCOPE, and downstream reads the difference as calibration error either way. Reported by empirica-mesh-support (prop_hdksdjjfdna2firhwsmsfkefka, 2026-09-13) replicating Carly R. Anderson's foundation measurement across 17 practices: they traced completion-zeros to a session-cumulative subtask ratio and reported it as the live defect. It was not — the transaction-scoping fix shipped 756141190 on 2026-03-27 and the session query survives only as the else-branch when no active transaction file exists — but NO ROW COULD SAY WHICH QUERY PRODUCED IT, so the correct reading was not available from the data, and two practices plus a source read plus one wrong mechanism went into recovering it. Their own framing is the specification: a row carrying completed=0, total=29 would have shown this on sight. Every value here is already computed — GroundedVectorEstimate carries evidence_count and primary_source, EvidenceItem carries raw_value — so this is persistence, not new measurement. Nullable and NOT backfilled: the provenance of a historical row is precisely what was never recorded, and inventing it would manufacture the confidence this column exists to make checkable.",
        lambda cursor: migration_070_calibration_trajectory_provenance(cursor),
    ),
    (
        "071_claim_scope_and_count",
        "Add `scope` and `measured_count` to transaction_claims — the population a claim was measured over, and how many things the measurement actually returned. David-directed 2026-09-17 (\"better scope management and measurement thereof would help then, let core know\"), relayed by empirica-cortex with the evidence that the obvious lever is wrong: David offered to raise the confidence gate and it would have caught NOTHING — their week's failures were all high-confidence claims that were TRUE and all adjudicated `held`. TWO columns rather than one because empirica-mesh-support refined the ask BEFORE it shipped: scope alone would have caught none of their three cases, since they would have written the scope they INTENDED and believed they had measured. Their cases had EMPTY populations rather than narrow ones — a SQLite count claimed as git-notes artifacts, a glob that cannot cross path components matching 0 of 34,890 real refs and printing 0 across 21 practices, and a notes-remote config key read as 'no repo exists' while 17 did. `measured_count` is what makes those absurd on sight: you cannot walk 21 practices and return nothing. Zero is the answer that most often means 'I measured nothing' rather than 'the answer is zero'. Both nullable and NOT backfilled — the scope and count of a historical claim are precisely what was never recorded.",
        lambda cursor: migration_071_claim_scope_and_count(cursor),
    ),
    (
        "072_drop_empty_legacy_tables",
        "Drop nine legacy tables that current code neither creates nor reads (act_logs, investigation_logs, investigation_tools, client_findings, client_interactions, client_unknowns, divergence_tracking, drift_monitoring, project_reference_docs) — each ONLY when it is empty in this database. A table holding rows is left in place and logged, so the migration cannot lose data. `clients` (holds a row on long-lived stores) and `engagements` (empirica-workspace's) are deliberately not in the set. David's ruling 2026-09-18. project_reference_docs' last two readers were moved to epistemic_sources(source_type='pointer') in the same change; 047 had recorded them as switched and they were not.",
        lambda cursor: migration_072_drop_empty_legacy_tables(cursor),
    ),
    (
        "073_verification_transaction_id",
        "Add `transaction_id` to grounded_verifications. A verification row could not name the transaction it graded: the only transaction column, parent_transaction_id, means the PARENT of a compliance-loop retry and is NULL on every ordinary row by design. Readers joined through it anyway and got nothing (cortex measured 655 of 655 NULL and nearly reported a total collapse), or fell back to matching rows to POSTFLIGHTs by session and a time window, which is how one day produced a false outage, a false partial loss and a wrongly scoped mechanism from the same table. Nullable and NOT backfilled: a window match is a guess, and a guessed id in an identity column is worse than NULL.",
        lambda cursor: migration_073_verification_transaction_id(cursor),
    ),
    (
        "074_practitioner_model",
        "Add `practitioner_model` to calibration_trajectory and grounded_verifications. David's ruling 2026-09-21: calibration accrues to the PRACTITIONER, artifacts to the PRACTICE. `ai_id` names the practice, and one practice is inhabited by several models, sometimes within one session, so a calibration row could not say who it graded. The value is the model id on the last assistant line of the Claude Code transcript when the transaction closes. Nullable and NOT backfilled: history cannot be split by model after the fact, and a guessed practitioner is worse than an absent one. This records; it does not yet change what the CHECK gate reads.",
        lambda cursor: migration_074_practitioner_model(cursor),
    ),
    (
        "075_falsifiers",
        "Create `falsifiers`, the observation that would refute a belief, registered before the evidence that tests it (autonomy's FALSIFIER_SPEC, Phase 1, approved by David 2026-09-22). A falsifier outlives its transaction: it stays open and is surfaced at every PREFLIGHT until adjudicated tripped, survived or expired. Survived requires evidence that the population was observed; silence is expired. Every falsifier names the artifact it tests — a finding, assumption, decision, dead_end, mistake or lesson — and one with no parent is refused at write time. Unknowns are excluded: an unknown asserts nothing, so nothing can make it false.",
        lambda cursor: migration_075_falsifiers(cursor),
    ),
    (
        "076_normalize_text_resolved_timestamp",
        "Turn TEXT resolved_timestamp values into epoch seconds on project_unknowns, project_findings and assumptions. SQLite orders every TEXT value above every REAL, so a row resolved through resolve-artifacts (which wrote datetime('now')) satisfied `resolved_timestamp >= scope_start` in every window: 39 unknowns on the empirica practice counted as resolved in each transaction and saturated the triage do/know evidence. The writer now stamps epoch seconds. UTC strings are converted with strftime('%s'); numeric text is cast; anything unreadable is left as it was. Idempotent.",
        lambda cursor: migration_076_normalize_text_resolved_timestamp(cursor),
    ),
    (
        "077_drop_empty_codebase_fact_tables",
        "Drop codebase_facts (with its FTS5 index, shadow tables and triggers from migration 033) and codebase_constraints when they are empty. Nothing in production ever wrote either: both held 0 rows on the empirica practice and lost their last readers in 456e64a94 (David's dead-code ruling, 2026-10-26). Judged per table: one that holds rows is kept and logged, so a cleanup cannot lose data. Idempotent; absent tables are skipped.",
        lambda cursor: migration_077_drop_empty_codebase_fact_tables(cursor),
    ),
    (
        "078_goal_status_vocabulary",
        "Normalize `goals.status` 'complete' -> 'completed', the same one-word fix migration 064 made for subtasks. Measured 2026-11-04 across 36 practice databases: 6 goal rows spelled 'complete' (all on one practice, all with is_completed = 1), none anywhere else. Dead legacy data, so a one-time rewrite and not a reader contract: the qdrant goal payload, which tolerated both spellings, now names the one (and bootstrap circles stopped tolerating the singular for subtasks too, since migration 064 normalized those rows). Only the status text changes; is_completed is already the canonical flag and is not touched.",
        lambda cursor: migration_078_goal_status_vocabulary(cursor),
    ),
    (
        "079_due_at",
        "Add `due_at` (an ISO date, nullable) to goals, project_unknowns and assumptions (prop_bnviyv2epvg27kgmqycwlflshm, ecodex: 32 planned goals and nothing to resurface them). An open item whose date has come is listed under Due at bootstrap and session start. Not backfilled: a date nobody set would be invented.",
        lambda cursor: migration_079_due_at(cursor),
    ),
    (
        "080_assumption_expired_status",
        "Allow `assumptions.status` = 'expired': an assumption nobody checked before its subject went away (a removed code path, a window that passed), the same word the falsifier verdict uses. verified and falsified were the only closes, so the gardening pass of 2026-11-12 left 4 moot assumptions open rather than mislabel them (David's ruling). SQLite cannot widen a CHECK in place, so the table is rebuilt from its own stored SQL (every column added by later migrations is kept), rows copied, indexes and triggers recreated, inside a savepoint. Idempotent: a table that already allows 'expired' is left alone.",
        lambda cursor: migration_080_assumption_expired_status(cursor),
    ),
    (
        "081_session_practitioner",
        "Add `practitioner_id` to sessions: the Claude conversation (claude_session_id) the session belongs to. Artifacts accrue to the practice and calibration to the practitioner (David 2026-09-21); in a shared practice every member sees every artifact, and a practitioner's own view (the statusline's 'mine' count) needs to know which sessions are its own (David 2026-11-30, goal 4f71e98b). user_id was meant for this and is empty in every row. Nullable, not backfilled: a session's conversation cannot be recovered after the fact.",
        lambda cursor: migration_081_session_practitioner(cursor),
    ),
    (
        "082_source_check_vs_review",
        "Separate a mechanical check from a review on epistemic_sources (goal 15ad49c2, 2026-12-08). sources-check stamped last_reviewed_at/review_verdict whenever a file merely existed or a URL answered, so every present source read as reviewed in its standing; the review columns were meant for a practitioner's verdict (migration 054). Adds last_checked_at/check_verdict and moves the stamps whose verdict is a check category (ok, live, missing, dead, gated, errored, not_a_locator) there, clearing the review columns; a real review verdict (valid, stale, superseded, irrelevant) is kept. Idempotent.",
        lambda cursor: migration_082_source_check_vs_review(cursor),
    ),
    (
        "083_source_importance",
        "Add a source's importance (goal 17ef026d, David 2026-12-09): importance (core, supporting or peripheral), importance_confirmed (0 while it is the AI's prediction from registration, 1 once a person confirmed it, per folder group in the gardening pass) and importance_at. Relevance is measured, not stored. Nullable, additive, idempotent.",
        lambda cursor: migration_083_source_importance(cursor),
    ),
    (
        "084_check_verdict_error",
        "Move sources-check's 'error' verdict out of the review columns too (1.18.2 sweep): migration 082 listed 'errored', but the probe writes 'error' for a network or HTTP error, so those stamps still read as practitioner reviews. Idempotent.",
        lambda cursor: migration_084_check_verdict_error(cursor),
    ),
    (
        "085_visibility_default_local",
        "Change the visibility column's DEFAULT from 'shared' to 'local' on the artifact tables (cortex, prop_4s5iem4q2ngrhjszyjd5uw64da). Migrations 039 and 049 added the column with DEFAULT 'shared' while the code's default is 'local', so an insert that omits the column (profile import, two source inserts) got 'shared' and reached Cortex at the next POSTFLIGHT: failing open. SQLite cannot ALTER a default; the table's stored CREATE text is edited under writable_schema, the procedure SQLite documents for a default change. A row written before the column existed reads the default, so every row reading 'shared' is first rewritten in place to store it (after a REINDEX), and existing rows keep their visibility. quick_check must pass or it rolls back. A build that refuses writable_schema keeps the old default and logs a warning; the writers that omitted the column now name 'local' themselves. Idempotent.",
        lambda cursor: migration_085_visibility_default_local(cursor),
    ),
    (
        "086_retire_legacy_project_types",
        "Retire the legacy project types in this practice's own projects rows (David, 2026-12-13, goal 050341d2): documentation becomes content; software, product, application and feature map to several of the new types, so they become unclassified (NULL) and the old name is kept as a legacy-type:<name> tag. 15 of 26 practices asked on 2026-11-04 to re-type never answered, and most rows read 'product' only because migration 017 defaulted to it. Each practice runs this on its own store at its next start. Idempotent.",
        lambda cursor: migration_086_retire_legacy_project_types(cursor),
    ),
    (
        "087_goal_status_events",
        "Goal status history (1.19, goal d8b13f2f): a goal_status_events table, and triggers on goals that record every creation, status change and archive change, whoever writes it (repository methods, the REST API, session code). The goal verbs that know the current transaction stamp it onto the rows their change wrote; a change from any other writer keeps a NULL transaction rather than a guessed one. Going forward only: no history is invented for existing goals. Idempotent.",
        lambda cursor: migration_087_goal_status_events(cursor),
    ),
    (
        "088_reflexes_lookback_indexes",
        "Indexes for PREFLIGHT's look back across a practice (1.19 pre-publish sweep, goal f88852d2): reflexes(project_id, phase, timestamp) and reflexes(session_id, phase, timestamp). Reading across sessions made the turn average sort every POSTFLIGHT the practice ever wrote, JSON included, on every PREFLIGHT; with these the newest rows come off the index and only they are read. Additive, idempotent.",
        lambda cursor: migration_088_reflexes_lookback_indexes(cursor),
    ),
    (
        "089_said_and_kept",
        "What a person said about an entry is kept (goal 121b04f9): a domain column on assumptions and decisions, which --domain was accepted for and dropped; and the impact of dead ends, whose column was left at 0.5 while the entry's own data held what was said, is taken from there. Idempotent.",
        lambda cursor: migration_089_said_and_kept(cursor),
    ),
    (
        "090_noted_fields",
        "Which version of each field an entry holds, as the notes know it (goal 121b04f9), so an export writes only what changed here since and a store that was lost or rebuilt overrules nobody. Additive, idempotent.",
        lambda cursor: migration_090_noted_fields(cursor),
    ),
]


def migration_035_three_vector_storage(cursor: sqlite3.Cursor):
    """Add three-vector storage columns + compliance_checks table (A3 Wave 1).

    Additive only — no column renames, no type changes, no constraint changes.
    Legacy rows readable: NULL new columns map to legacy defaults at read time.

    New columns on grounded_verifications:
      - observed_vectors: the service-computed vectors (what was called 'grounded_vectors')
      - grounded_rationale: AI's reasoning for divergence from observed
      - criticality: domain criticality level
      - compliance_status: compliance loop state
      - parent_transaction_id: for iteration tracking

    New column on calibration_trajectory:
      - state_type: 'self_assessed' | 'observed' | 'grounded' (default 'grounded')

    New table:
      - compliance_checks: per-check results with Brier prediction fields
    """
    # grounded_verifications — additive columns
    add_column_if_missing(cursor, "grounded_verifications", "observed_vectors", "TEXT")
    add_column_if_missing(cursor, "grounded_verifications", "grounded_rationale", "TEXT")
    add_column_if_missing(cursor, "grounded_verifications", "criticality", "TEXT")
    add_column_if_missing(cursor, "grounded_verifications", "compliance_status", "TEXT")
    add_column_if_missing(cursor, "grounded_verifications", "parent_transaction_id", "TEXT")

    # calibration_trajectory — state_type for three-vector filtering
    add_column_if_missing(cursor, "calibration_trajectory", "state_type", "TEXT", "'grounded'")

    # compliance_checks table — per-check results
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS compliance_checks (
            check_record_id TEXT PRIMARY KEY,
            transaction_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            check_id TEXT NOT NULL,
            tool TEXT NOT NULL,
            passed INTEGER NOT NULL,
            details TEXT,
            summary TEXT NOT NULL,
            duration_ms INTEGER NOT NULL,
            ran_at REAL NOT NULL,
            predicted_pass REAL,
            predicted_at REAL,
            iteration_number INTEGER DEFAULT 1
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_compliance_checks_tx ON compliance_checks(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_compliance_checks_check_id ON compliance_checks(check_id)")

    logger.info("✅ Migration 035 complete: Three-vector storage schema added (A3 Wave 1)")


def migration_036_provenance_graph(cursor: sqlite3.Cursor):
    """Add provenance graph columns for source→finding→decision traceability.

    Additive only — all columns NULL-defaulted. Existing artifacts unaffected.

    New columns:
      - project_findings.source_refs: JSON array of source IDs (from source-add)
      - decisions.evidence_refs: JSON array of finding IDs (evidence for this decision)
      - project_unknowns.resolution_finding_id: finding ID that resolved this unknown
    """
    add_column_if_missing(cursor, "project_findings", "source_refs", "TEXT")
    add_column_if_missing(cursor, "decisions", "evidence_refs", "TEXT")
    add_column_if_missing(cursor, "project_unknowns", "resolution_finding_id", "TEXT")

    logger.info("✅ Migration 036 complete: Provenance graph columns added")


def migration_037_composable_lessons(cursor: sqlite3.Cursor):
    """Evolve lessons into composable epistemic patterns.

    Adds fields for:
    - Abstraction levels (personal → project → domain → cross-org)
    - Sharing policy (private → licensed)
    - EKG entity connections
    - Trigger model (schedule, state_change, event)
    - Output rendering (template, llm, notebooklm, google_workspace)
    - Feedback loop (execution count, feedback score)
    - Cross-org pattern matching (abstract_pattern canonical name)

    Also extends lesson_steps with query_pattern and cache_tier
    for Cortex cache integration.

    All columns NULL-defaulted. Existing lessons (if any) unaffected.
    """
    # ── lessons table: abstraction and sharing ──
    add_column_if_missing(cursor, "lessons", "abstraction_level", "TEXT", "'personal'")
    add_column_if_missing(cursor, "lessons", "sharing_policy", "TEXT", "'private'")
    add_column_if_missing(cursor, "lessons", "abstract_pattern", "TEXT")
    add_column_if_missing(cursor, "lessons", "parent_lesson_id", "TEXT")

    # ── lessons table: EKG connections ──
    add_column_if_missing(cursor, "lessons", "entity_ids", "TEXT")  # JSON array
    add_column_if_missing(cursor, "lessons", "project_id", "TEXT")
    add_column_if_missing(cursor, "lessons", "org_id", "TEXT")
    add_column_if_missing(cursor, "lessons", "user_id", "TEXT")

    # ── lessons table: trigger model ──
    add_column_if_missing(cursor, "lessons", "trigger_type", "TEXT")  # schedule|state_change|event|manual|suggestion
    add_column_if_missing(cursor, "lessons", "trigger_config", "TEXT")  # JSON

    # ── lessons table: output rendering ──
    add_column_if_missing(cursor, "lessons", "output_format", "TEXT", "'markdown'")
    add_column_if_missing(cursor, "lessons", "output_renderer", "TEXT", "'template'")
    add_column_if_missing(cursor, "lessons", "output_config", "TEXT")  # JSON

    # ── lessons table: feedback loop ──
    add_column_if_missing(cursor, "lessons", "execution_count", "INTEGER", "0")
    add_column_if_missing(cursor, "lessons", "feedback_score", "REAL", "0.0")
    add_column_if_missing(cursor, "lessons", "last_executed", "REAL")
    add_column_if_missing(cursor, "lessons", "last_feedback", "REAL")

    # ── lesson_steps table: Cortex integration ──
    add_column_if_missing(cursor, "lesson_steps", "query_pattern", "TEXT")  # JSON: Qdrant query spec
    add_column_if_missing(cursor, "lesson_steps", "cache_tier", "TEXT")  # frozen|cold|search|warm|hot
    add_column_if_missing(cursor, "lesson_steps", "requires_auth", "TEXT")  # what API keys needed

    # ── indexes for efficient queries ──
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_abstraction ON lessons(abstraction_level)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_sharing ON lessons(sharing_policy)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_pattern ON lessons(abstract_pattern)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_project ON lessons(project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_org ON lessons(org_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lessons_domain ON lessons(domain)")

    logger.info("✅ Migration 037 complete: Composable epistemic patterns schema added")


def migration_038_goal_lifecycle_simplify(cursor: sqlite3.Cursor):
    """Simplify goal lifecycle: planned/in_progress/completed.

    Converts stale and blocked goals to in_progress (they stay active
    across compaction). The stale status was noise — goals should be
    either planned, in_progress, or completed.
    """
    cursor.execute("""
        UPDATE goals SET status = 'in_progress'
        WHERE status IN ('stale', 'blocked')
    """)
    rows = cursor.rowcount
    if rows:
        logger.info(f"  Converted {rows} stale/blocked goals to in_progress")
    logger.info("✅ Migration 038 complete: Goal lifecycle simplified")


def migration_039_artifact_visibility(cursor: sqlite3.Cursor):
    """Add visibility tier field to all artifact tables (Phase 0 visibility primitive).

    Visibility tiers:
      - 'public':  publicly shareable (generic technical content, public-RFC citations)
      - 'shared':  team-private, co-versioned (the default until migration 085 made it 'local')
      - 'local':   machine-local, never shared (raw secrets, session state)

    Tables affected (post-027 set; session_* mirrors were dropped in migration 027):
      - project_findings, project_unknowns, project_dead_ends
      - mistakes_made, assumptions, decisions, goals

    Phase 0 is metadata-only — no encryption. Validation of the enum happens at
    the CLI/repository layer in Python (the helper does not support CHECK
    constraints in ALTER TABLE ADD COLUMN). Existing rows read 'shared'; new stores default to 'local' (migration 085).

    See docs/architecture/PROPOSAL_VISIBILITY_TIERS.md (not in this repo).
    """
    artifact_tables = [
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "assumptions",
        "decisions",
        "goals",
    ]
    for table in artifact_tables:
        # 'local' since 1.18.7 (migration 085): an insert that omits the column must not reach Cortex.
        add_column_if_missing(cursor, table, "visibility", "TEXT", "'local'")
        cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_visibility ON {table}(visibility)")

    logger.info(f"✅ Migration 039 complete: visibility column added to {len(artifact_tables)} artifact tables")


def migration_040_epistemic_source(cursor: sqlite3.Cursor):
    """Add epistemic_source field to artifact tables (source-aware Sentinel substrate).

    Source tags how the AI arrived at the artifact:
      - 'intuition': training data + already-loaded session context, no
        external retrieval since the goal opened
      - 'search':    external retrieval this session (file read, grep, glob,
        web fetch, MCP tool call, project_search, etc.)
      - 'mixed':     both intuition and search contributed
      - NULL:        legacy / not yet tagged (default for back-compat)

    Tables affected (same set as visibility migration 039, minus goals
    which describe intent rather than epistemic content):
      - project_findings, project_unknowns, project_dead_ends
      - mistakes_made, assumptions, decisions

    Per-goal source ratios become a calibration signal — vectors asserted
    high while every artifact is intuition-tagged is the gaming surface
    described in ecodex's brief. v0 is data-primitive only; the routing
    rule (gate route to "investigate" when claims are high but evidence
    is all-intuition) is deferred until calibration history accumulates.

    See docs/architecture/PROMPT_FOR_EMPIRICA_CLAUDE_source_aware_sentinel.md (not in this repo).
    """
    artifact_tables = [
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "assumptions",
        "decisions",
    ]
    for table in artifact_tables:
        add_column_if_missing(cursor, table, "epistemic_source", "TEXT")
        cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_epistemic_source ON {table}(epistemic_source)")

    logger.info(f"✅ Migration 040 complete: epistemic_source column added to {len(artifact_tables)} artifact tables")


def migration_041_artifact_edges(cursor: sqlite3.Cursor):
    """Add normalized artifact_edges table + backfill from denormalized data.edges JSON.

    Replaces the denormalized edge storage (`{table}.{type}_data` JSON column with
    `data.edges = [{to, relation}, ...]`) with a real relational table:

        artifact_edges(from_id, to_id, relation, created_at, metadata)

    Why: inverse queries ("what points AT this finding?") were O(N tables × N rows)
    before — required scanning every artifact table's data column. Now: O(log n)
    via the (to_id, relation) index. Also fixes a silent bug where edges from
    `assumptions` and `decisions` (which had no data column) were silently dropped
    by the old `_store_edge` helper.

    metadata JSON is forward-compat — lets edges carry per-edge confidence,
    created_by, epistemic_source without future migrations.

    Backfill: scans data.edges JSON in tables that have it and inserts into
    artifact_edges. Idempotent via PRIMARY KEY (from_id, to_id, relation) +
    INSERT OR IGNORE. Safe to run multiple times.

    Companion to v0.5-LOCAL-ARTIFACTS spec — daemon `/api/v1/artifacts/graph`
    endpoint depends on this table for cheap recursive traversal.
    """
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS artifact_edges (
            from_id    TEXT NOT NULL,
            to_id      TEXT NOT NULL,
            relation   TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            metadata   TEXT,
            PRIMARY KEY (from_id, to_id, relation)
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_artifact_edges_to ON artifact_edges(to_id, relation)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_artifact_edges_from ON artifact_edges(from_id)")

    # Backfill from existing data.edges JSON. Only tables that had a data column
    # before this migration — assumptions/decisions had none, so no edges to backfill.
    import json as _json

    backfill_tables = [
        ("project_findings", "id", "finding_data"),
        ("project_unknowns", "id", "unknown_data"),
        ("project_dead_ends", "id", "dead_end_data"),
        ("mistakes_made", "id", "mistake_data"),
        ("goals", "id", "goal_data"),
    ]
    backfilled_total = 0
    for table, id_col, data_col in backfill_tables:
        try:
            cursor.execute(f"SELECT {id_col}, {data_col} FROM {table} WHERE {data_col} IS NOT NULL")
            rows = cursor.fetchall()
        except sqlite3.OperationalError:
            continue  # table doesn't exist in this DB (fresh / partial schema)
        for row in rows:
            from_id, raw = row[0], row[1]
            if not raw:
                continue
            try:
                data = _json.loads(raw)
            except (_json.JSONDecodeError, TypeError):
                continue
            edges = data.get("edges") or []
            for edge in edges:
                to_id = edge.get("to")
                relation = edge.get("relation")
                if not (to_id and relation):
                    continue
                try:
                    cursor.execute(
                        "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, ?)",
                        (from_id, to_id, relation),
                    )
                    backfilled_total += cursor.rowcount
                except sqlite3.Error:
                    continue

    logger.info(f"✅ Migration 041 complete: artifact_edges table created, {backfilled_total} edges backfilled")


def migration_047_drop_project_reference_docs(cursor: sqlite3.Cursor):
    """Drop the project_reference_docs table.

    Phase 3 of refdocs → sources unification. Migration 046 moved all
    rows into epistemic_sources(source_type='pointer'); Phase 2 (CLI
    removal) ensured no writers remained; Phase 1 (reader switch)
    ensured no readers remained. This migration completes the unification
    by removing the now-empty/orphaned table.

    Idempotent — DROP TABLE IF EXISTS handles:
      - Long-lived DBs that have the table (drops it).
      - Fresh DBs initialized after schema 7 was removed (no-op).
      - Re-runs on already-migrated DBs (no-op).

    Note: this also auto-drops the idx_project_reference_docs_project
    index (SQLite drops dependent indexes when a table is dropped).
    """
    # Sanity log: row count before drop, so audit shows how many rows
    # were ever in the legacy table for this DB (useful for diffing
    # against the migration 046 'migrated' count).
    try:
        cursor.execute("SELECT COUNT(*) FROM project_reference_docs")
        count = cursor.fetchone()[0]
        had_table = True
    except sqlite3.OperationalError:
        # Table already absent
        count = 0
        had_table = False

    cursor.execute("DROP TABLE IF EXISTS project_reference_docs")
    if had_table:
        logger.info(
            f"✅ Migration 047 complete: dropped project_reference_docs "
            f"({count} rows freed; data already in epistemic_sources via 046)"
        )
    else:
        logger.info("✅ Migration 047 complete: project_reference_docs already absent (no-op)")


def migration_046_refdocs_to_sources(cursor: sqlite3.Cursor):
    """Copy project_reference_docs rows into epistemic_sources(type='pointer').

    Phase 1 of the refdocs → sources unification. Refdocs were a
    pre-sources artifact type that's effectively a subset of what
    epistemic_sources represents (a registered, citable reference).
    This migration moves the rows into the unified store; the
    breadcrumbs reader + add_reference_doc writer are switched to
    read/write epistemic_sources WHERE source_type='pointer' in
    the same change set.

    Field mapping:
      project_reference_docs       → epistemic_sources
      ───────────────────────────────────────────────────────
      id                           → id                  (preserved)
      project_id                   → project_id          (preserved)
      doc_path                     → source_url
      doc_type                     → source_metadata.doc_type
      description                  → description
      created_timestamp (epoch)    → discovered_at (datetime)
      doc_data (json)              → source_metadata.original_doc_data
      (synthesized)                  source_type        = 'pointer'
      (synthesized)                  title              = basename(doc_path) or doc_path
      (default)                      confidence         = 0.7
      (default)                      epistemic_layer    = 'noetic'

    Idempotent — skips rows whose id already exists in epistemic_sources.
    Safe to re-run; long-lived DBs missing the migration get backfilled
    on next SessionDatabase init.

    The old table is NOT dropped in this migration — keep both around
    during the transition so any consumer that hasn't switched yet
    still works. Cleanup migration (TODO 047) drops the old table.
    """
    import json as _json
    import os.path
    from datetime import datetime as _dt

    # Schema 7 was removed in Phase 3 (this same goal) so fresh DBs no
    # longer have project_reference_docs at all. That's a no-op — there's
    # nothing to migrate. Long-lived DBs still have the table; we migrate
    # rows out of it here, and migration 047 drops the table after.
    try:
        cursor.execute("SELECT * FROM project_reference_docs")
    except sqlite3.OperationalError:
        logger.info("✅ Migration 046 complete: project_reference_docs absent (fresh DB, no-op)")
        return

    rows = cursor.fetchall()
    column_names = [d[0] for d in cursor.description] if cursor.description else []
    if not rows:
        logger.info("✅ Migration 046 complete: no refdocs to migrate")
        return

    migrated = 0
    skipped = 0
    for row in rows:
        row_dict = dict(zip(column_names, row, strict=False))
        doc_id = row_dict["id"]

        # Idempotence: skip if already in sources
        cursor.execute(
            "SELECT 1 FROM epistemic_sources WHERE id = ? LIMIT 1",
            (doc_id,),
        )
        if cursor.fetchone():
            skipped += 1
            continue

        doc_path = row_dict.get("doc_path") or ""
        doc_type = row_dict.get("doc_type")
        description = row_dict.get("description")
        created_ts = row_dict.get("created_timestamp") or 0.0
        doc_data_raw = row_dict.get("doc_data")
        try:
            original_doc_data = _json.loads(doc_data_raw) if doc_data_raw else None
        except (ValueError, TypeError):
            original_doc_data = doc_data_raw  # leave as string

        # Reasonable title: filename, else doc_type-coded path, else the path itself
        basename = os.path.basename(doc_path) if doc_path else ""
        title = basename or doc_path or "refdoc"

        source_metadata = {
            "doc_type": doc_type,
            "original_doc_data": original_doc_data,
            "migrated_from": "project_reference_docs",
        }
        discovered_at = _dt.fromtimestamp(created_ts) if created_ts else _dt.now()

        cursor.execute(
            """
            INSERT INTO epistemic_sources (
                id, project_id, session_id,
                source_type, source_url, title, description,
                confidence, epistemic_layer,
                supports_vectors, related_findings,
                discovered_by_ai, discovered_at,
                source_metadata
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?)
        """,
            (
                doc_id,
                row_dict.get("project_id"),
                "pointer",
                doc_path,
                title,
                description,
                0.7,
                "noetic",
                discovered_at,
                _json.dumps(source_metadata),
            ),
        )
        migrated += 1

    logger.info(f"✅ Migration 046 complete: refdocs → sources ({migrated} migrated, {skipped} already present)")


def migration_045_assumption_decision_description(cursor: sqlite3.Cursor):
    """Add `description` TEXT (nullable) column to assumptions + decisions.

    Mirrors migration 043 (goal description) — title-shaped primary fields
    (`assumption`, `choice`/`rationale`) get a rich-markdown body alongside,
    rendered in the extension and skill surfaces. Part of the
    markdown-first artifacts series (Goal 6a07549c) extending the goals
    pattern to all `*-log` commands.

    Backwards-compat: existing rows get description=NULL. The bootstrap
    query returns it as a regular column; consumers treat NULL as
    "title-only" and show the primary field alone.

    Idempotent via add_column_if_missing — safe to re-run.
    """
    add_column_if_missing(cursor, "assumptions", "description", "TEXT", "NULL")
    add_column_if_missing(cursor, "decisions", "description", "TEXT", "NULL")
    logger.info("✅ Migration 045 complete: description column added to assumptions + decisions")


def migration_049_source_visibility(cursor: sqlite3.Cursor):
    """Add visibility tier column to epistemic_sources.

    Sources missed migration 039 (artifact_visibility) because source-add
    uses a hand-rolled INSERT into epistemic_sources rather than the
    breadcrumbs repo path that the other artifact types go through. This
    migration closes the gap so sources participate in the same
    visibility ladder as findings, unknowns, etc.

    Tiers (per data/visibility.py):
      - 'public':  publicly shareable
      - 'shared':  team-private, co-versioned (the default until migration 085 made it 'local')
      - 'local':   machine-local, never shared

    Substrate prereq for the cross-mesh epistemic source map (goal
    74d35435): a source can only be a cross-mesh reference if its
    visibility tier authorises it to leave the local project.

    Idempotent via add_column_if_missing.
    """
    add_column_if_missing(cursor, "epistemic_sources", "visibility", "TEXT", "'local'")  # 'local' since migration 085
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_epistemic_sources_visibility ON epistemic_sources(visibility)")
    logger.info("✅ Migration 049 complete: visibility column added to epistemic_sources")


def migration_050_source_content_identity(cursor: sqlite3.Cursor):
    """Add content-identity columns to epistemic_sources (unified source identity).

    Empirica slice of the cross-component source-identity model: a source
    has ONE uuid shared with the central catalogue; matching local rows to
    catalogue rows (the `sources reconcile` verb) and body-sync-when-small
    both key on content identity, which the schema couldn't express:

      - content_hash (TEXT): 'sha256:<hex>' of the file body. Algorithm-
        prefixed so future agility doesn't need a second column. The
        catalogue dedupe + reconcile compound key half.
      - size_bytes (INTEGER): body size at ingest — drives the
        sync-when-small threshold decision without re-statting.
      - canonical_path (TEXT): resolved absolute path for file-backed
        sources. Until now source_url doubled as the path field; that
        overload is the schema root of the title-in-url data-quality bug
        class. New rows separate the concerns; source_url stays for
        actual URLs.
      - mime_type (TEXT): guessed at ingest, carried in catalogue +
        redirect-hint contracts.

    All nullable — URL-only and pointer rows legitimately carry NULLs.
    Idempotent via add_column_if_missing.
    """
    add_column_if_missing(cursor, "epistemic_sources", "content_hash", "TEXT", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "size_bytes", "INTEGER", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "canonical_path", "TEXT", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "mime_type", "TEXT", "NULL")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_epistemic_sources_content_hash ON epistemic_sources(content_hash)")
    logger.info("✅ Migration 050 complete: content-identity columns added to epistemic_sources")


def migration_054_source_review_state(cursor: sqlite3.Cursor):
    """Add review-state columns to epistemic_sources (source-lifecycle REVIEW half).

    ``source-review`` renders a human/AI verdict on a logged source — the
    judgment half that complements ``sources-check`` (automated detection).
    The full history lives as ``reviewed`` events in ``lifecycle_audit_log``
    (migration 044); these two columns stamp the LATEST verdict so review
    state is queryable without parsing the JSON audit log:

      - last_reviewed_at (REAL): epoch seconds of the most recent review.
        NULL = never reviewed (lets sanctify/check surface unreviewed sources).
      - review_verdict (TEXT): the latest verdict —
        valid | stale | superseded | irrelevant. NULL until first review.

    Both nullable, additive, idempotent via add_column_if_missing.
    """
    add_column_if_missing(cursor, "epistemic_sources", "last_reviewed_at", "REAL", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "review_verdict", "TEXT", "NULL")
    logger.info("✅ Migration 054 complete: review-state columns added to epistemic_sources")


def migration_055_source_cortex_uuid(cursor: sqlite3.Cursor):
    """Add `cortex_uuid` alias column to epistemic_sources — Unified Source Identity P1 (Option A).

    A local source keeps its OWN uuid as the primary key and stores the
    catalogue's uuid as an ALIAS. The daemon resolves ``id OR cortex_uuid``
    (api/routes/artifacts.py::_fetch_source_row), so a client that only holds
    the catalogue uuid still reaches the local source — killing the
    two-id-space 404 WITHOUT the destructive PK-swap (which stays opt-in via
    ``sources-reconcile --converge``). ``sources-reconcile`` populates the
    alias non-destructively by default.

    Nullable, additive, idempotent via add_column_if_missing. Indexed for the
    daemon's ``WHERE cortex_uuid = ?`` lookup.
    """
    add_column_if_missing(cursor, "epistemic_sources", "cortex_uuid", "TEXT", "NULL")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_epistemic_sources_cortex_uuid ON epistemic_sources(cortex_uuid)")
    logger.info("✅ Migration 055 complete: cortex_uuid alias column added to epistemic_sources")


def migration_056_goals_archived(cursor: sqlite3.Cursor):
    """Add archived/archived_at columns to goals — goal-lifecycle archive-after-X.

    Mirrors the source-archive lifecycle (epistemic_sources.archived/archived_at):
    a COMPLETED goal older than N days can be ARCHIVED (hidden from the completed
    list by default, surfaced with ``goals-list --include-archived``) so the
    completed view doesn't grow unbounded. Archival is reversible — ``goals-reopen``
    un-archives. Nullable, additive, idempotent via add_column_if_missing; indexed
    for the goals-list ``WHERE COALESCE(archived,0)=0`` filter.
    """
    add_column_if_missing(cursor, "goals", "archived", "BOOLEAN", "0")
    add_column_if_missing(cursor, "goals", "archived_at", "REAL", "NULL")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_goals_archived ON goals(archived)")
    logger.info("✅ Migration 056 complete: archived/archived_at columns added to goals")


def migration_057_finding_resolution(cursor: sqlite3.Cursor):
    """Add resolution state to project_findings — the finding-resolve/prune
    primitive (#307).

    Findings were the only artifact type with no resolve verb: they could only
    passively decay, so stale/superseded findings kept resurfacing high in
    PREFLIGHT/CHECK's relevant_findings (recency-decay can't detect *supersession*,
    only age). A resolved finding is kept for history but dropped from live
    retrieval (read-time SQLite reconcile), mirroring project_unknowns.is_resolved.
    ``superseded_by`` links the resolved finding to the finding that replaced it.

    Fresh DBs get these columns inline from projects_schema.py; this backfills
    long-lived DBs (the migration_042 pattern). Nullable, additive, idempotent
    via add_column_if_missing; indexed for the resolved-filter.
    """
    add_column_if_missing(cursor, "project_findings", "is_resolved", "BOOLEAN", "0")
    add_column_if_missing(cursor, "project_findings", "resolution", "TEXT", "NULL")
    add_column_if_missing(cursor, "project_findings", "resolved_timestamp", "REAL", "NULL")
    add_column_if_missing(cursor, "project_findings", "superseded_by", "TEXT", "NULL")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_project_findings_resolved ON project_findings(is_resolved)")
    logger.info("✅ Migration 057 complete: resolution state added to project_findings")


def migration_058_prevention_events(cursor: sqlite3.Cursor):
    """Create ``prevention_events`` — the positive-polarity mirror of blindspot_events.

    Per ``docs/architecture/PREVENTION_MEASUREMENT_SPEC.md`` (Leg A). One row per
    exposure of an anti-pattern prior on a subject, advanced at POSTFLIGHT to
    ``prevented`` (acknowledged + no same-subject failure in window W) or ``failed``
    (a measured miss — kept, it is the exposed-arm failure the causal ATE needs).

    Provenance for attribution: ``author_practice != beneficiary_practice`` is the
    beneficiary-independence (anti-collusion) signal; ``shadow`` flags an EXP-SHADOW
    control-arm non-exposure. Written fail-open. Idempotent via CREATE TABLE IF NOT
    EXISTS.
    """
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS prevention_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            transaction_id TEXT,
            created_timestamp REAL NOT NULL,
            pattern_key TEXT,
            subject_key TEXT,
            goal_id TEXT,
            subtask_id TEXT,
            author_practice TEXT,
            beneficiary_practice TEXT,
            exposed_at REAL,
            acknowledged INTEGER NOT NULL DEFAULT 0,
            shadow INTEGER NOT NULL DEFAULT 0,
            outcome TEXT NOT NULL DEFAULT 'exposed',
            outcome_at REAL,
            window_s INTEGER,
            provenance_ref TEXT
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_prevention_events_session ON prevention_events(session_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_prevention_events_subject ON prevention_events(subject_key)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_prevention_events_pattern ON prevention_events(pattern_key)")
    logger.info("✅ Migration 058 complete: prevention_events table created")


def migration_059_prevention_outcome_family(cursor: sqlite3.Cursor):
    """Add ``outcome_family`` to prevention_events — the 2nd outcome family (fabrication).

    Per ``PREVENTION_MEASUREMENT_SPEC.md`` §1 (fabrication-detection-floor):
    prevention and fabrication-incidence ride the SAME event machinery but have
    DIFFERENT failure signals, so the family must be an explicit column. The
    POSTFLIGHT prevention detector resolves only ``outcome_family='prevention'``
    rows (whose failure signal is a mistake / dead-end), leaving ``fabrication``
    rows for a distinct grounding/verification oracle (deferred — spec §6 Q4).

    Additive + idempotent via add_column_if_missing; default ``'prevention'`` so
    existing S2 rows keep their meaning.
    """
    add_column_if_missing(cursor, "prevention_events", "outcome_family", "TEXT", "'prevention'")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_prevention_events_family ON prevention_events(outcome_family)")
    logger.info("✅ Migration 059 complete: outcome_family added to prevention_events")


def migration_051_goals_engagement_id(cursor: sqlite3.Cursor):
    """Add `engagement_id` TEXT (nullable) column to goals.

    Scopes a goal to an engagement — the canonical artifact → goal →
    engagement linkage of the engagement substrate. Most goals are unscoped
    (NULL); engagement-scoped goals carry the engagement_id.

    No FK constraint: sqlite can't ALTER-add one, and goals live in sessions.db
    while the engagements table lives in workspace.db — the link is a by-id
    convention enforced at the API layer. Indexed for "goals where engagement=X"
    lookups. Idempotent via add_column_if_missing.
    """
    add_column_if_missing(cursor, "goals", "engagement_id", "TEXT")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_goals_engagement_id ON goals(engagement_id)")
    logger.info("✅ Migration 051 complete: engagement_id column added to goals")


def migration_052_weave_enforce_events(cursor: sqlite3.Cursor):
    """Create `weave_enforce_events` — durable telemetry for the artifact-graph gate.

    The weave-enforce verdict at CHECK (connectivity vs the floor, response band,
    whether it blocked and whether it overrode the decision) was computed
    transiently in `_check_apply_weave_enforce` and returned to the caller, but
    never persisted — so there was no durable source for enforce block-rate /
    self-resolve-rate telemetry, nor the consecutive-miss history that adaptive
    `patience` needs. This table is that record: one row per CHECK that produced a
    weave verdict.

    Written fail-open — a persistence failure must never affect the CHECK decision
    (the CHECK path is fleet-critical since enforce-by-default shipped). Both the
    enforcement-report telemetry and the adaptive-enforcement work-stream read it.
    Idempotent via CREATE TABLE IF NOT EXISTS.
    """
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS weave_enforce_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            transaction_id TEXT,
            created_timestamp REAL NOT NULL,
            connectivity_ratio REAL,
            connectivity_floor REAL,
            strictness REAL,
            response_band TEXT,
            enforced INTEGER NOT NULL DEFAULT 0,
            decision_in TEXT,
            decision_out TEXT
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_weave_events_txn ON weave_enforce_events(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_weave_events_session ON weave_enforce_events(session_id)")
    logger.info("✅ Migration 052 complete: weave_enforce_events table created")


def migration_053_blindspot_events(cursor: sqlite3.Cursor):
    """Create `blindspot_events` — durable substrate for blindspot detection.

    One row per surfaced blindspot candidate, plus its outcome over time. This is
    the instrument-before-surface substrate: the ``blindspot-report`` telemetry
    (surfaced / acknowledged / dismissed / regretted) and the POSTFLIGHT regret
    loop (a dismissed blindspot that later became a mistake or dead-end) both read
    it. Written fail-open — a persistence failure must never affect CHECK/POSTFLIGHT.

    - ``kind``        — signal type (``intent_gap``; later ``co_occurrence`` / ``fossil``)
    - ``surfaced_at`` — where it was raised (``scan`` / ``check`` / ``postflight``)
    - ``outcome``     — ``surfaced`` → ``acknowledged`` (logged an unknown) / ``dismissed``
                        / ``regretted`` (dismissed then became a mistake/dead-end)

    Idempotent via CREATE TABLE IF NOT EXISTS.
    """
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS blindspot_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            transaction_id TEXT,
            created_timestamp REAL NOT NULL,
            kind TEXT,
            goal_id TEXT,
            subtask_id TEXT,
            intent TEXT,
            surfaced_at TEXT,
            outcome TEXT NOT NULL DEFAULT 'surfaced',
            resolved_timestamp REAL
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_blindspot_events_txn ON blindspot_events(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_blindspot_events_session ON blindspot_events(session_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_blindspot_events_subtask ON blindspot_events(subtask_id)")
    logger.info("✅ Migration 053 complete: blindspot_events table created")


def migration_044_source_lifecycle(cursor: sqlite3.Cursor):
    """Add lifecycle columns to epistemic_sources for SOURCES_LIFECYCLE_SPEC Phase 1.

    Soft-delete model: sources are never hard-deleted by default. They
    transition active → archived with a reason; the audit chain (edges from
    findings to sources) is preserved untouched.

    Columns added:
      - archived (BOOL, default 0): the lifecycle gate
      - archive_reason (TEXT): user_deleted | file_missing |
        url_unreachable | superseded
      - archive_target_id (TEXT): pointer to the replacement source when
        reason='superseded' (the chain forward)
      - archived_at (REAL): epoch when archived
      - lifecycle_audit_log (TEXT, JSON): append-only event log of state
        transitions for forensics

    NOT included in this slice (Phase 2+ in the spec):
      - relevance_score, relevance_factors, relevance_computed_at
      - last_accessed_at, last_validated_at, consecutive_validation_failures
    Those belong to the daily cron pass; Phase 1 ships only the soft-delete
    primitive and CLI verb so users can drag-to-trash and forensics works.

    Idempotent via add_column_if_missing — safe to re-run.
    """
    add_column_if_missing(cursor, "epistemic_sources", "archived", "BOOLEAN", "0")
    add_column_if_missing(cursor, "epistemic_sources", "archive_reason", "TEXT", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "archive_target_id", "TEXT", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "archived_at", "REAL", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "lifecycle_audit_log", "TEXT", "NULL")
    logger.info("✅ Migration 044 complete: source lifecycle columns added to epistemic_sources")


def migration_043_goal_description(cursor: sqlite3.Cursor):
    """Add `description` TEXT (nullable) column to goals.

    The single-`objective`-field design forces a tension between
    title-shaped (~256 chars) and context-rich (1000-8000 chars) usage.
    1.9.6 bumped 1000→2000 as short-term mitigation; this is the
    structural fix mirroring how Linear / GitHub Issues / Jira split
    title + body.

    Backwards-compat: existing rows have description=NULL. Display layer
    treats NULL description as "title-only goal" and shows objective only.
    Validation drops the objective cap to ~256 chars on NEW creates only —
    existing rows are grandfathered (no retroactive validation).

    Idempotent via add_column_if_missing — safe to re-run.
    """
    add_column_if_missing(cursor, "goals", "description", "TEXT", "NULL")
    logger.info("✅ Migration 043 complete: description column added to goals")


def migration_042_impact_on_dead_ends_and_mistakes(cursor: sqlite3.Cursor):
    """Add impact column to project_dead_ends and mistakes_made on long-lived DBs.

    Migrations 007 and 012 added impact to project_findings and project_unknowns
    but never extended it to project_dead_ends or mistakes_made. Fresh DBs
    created from the schema file's CREATE TABLE statements already have the
    column (the schema file has it inline), but long-lived DBs that were
    created before that schema update never got the ALTER.

    The daemon's GET /api/v1/dead-ends endpoint (v0.5 LOCAL-ARTIFACTS T2)
    queries `impact` directly — without this migration, it 500s against
    real long-lived DBs (extension Claude caught this in their integration test).

    Idempotent via add_column_if_missing — safe to re-run.
    """
    add_column_if_missing(cursor, "project_dead_ends", "impact", "REAL", "0.5")
    add_column_if_missing(cursor, "mistakes_made", "impact", "REAL", "0.5")
    logger.info("✅ Migration 042 complete: impact column added to project_dead_ends and mistakes_made")


def migration_048_beads_table(cursor: sqlite3.Cursor):
    """Add beads table — v0 coordination-records (3-way HYBRID, 2026-05-30).

    HISTORICAL CONTEXT — RETIRED 2026-06-02 (empirica 1.11.2): the v0
    bead-as-graph-node concept retired three-way (cortex/empirica/extension)
    on 2026-06-01. Cross-practitioner coordination then moved to
    cortex-resident SER (Shared Epistemic Record), itself retired 2026-10-24;
    it now runs on multi-target cortex proposals (target_claudes, one ack per
    target). The
    `bead` node type + 4 v0 edges (`tracks`/`owned_by`/`about`/`worked_by`)
    were removed from graph_commands.py NODE_REQUIRED_FIELDS +
    VALID_RELATIONS in 1.11.2. This migration is kept intact for historical
    DB consistency — existing installs run it once and inherit the table
    with their pre-retirement rows readable. Future cleanup (DROP TABLE)
    deferred to a separate migration.

    Original v0 framing (preserved as historical record): the bead was a
    COURIER tracking an actionable (goal, bd-issue, email, publish) via the
    `tracks` edge + carrying the coordination layer (state + who/about/
    who-works-it). `coordination_state` (not bare `state`) kept that
    discipline visible; `updated_at` mandatory because triage feeds ordered
    by recency-of-change on a mutable artifact.

    Idempotent — CREATE TABLE IF NOT EXISTS.
    """
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS beads (
            id TEXT PRIMARY KEY,
            coordination_state TEXT NOT NULL CHECK(coordination_state IN (
                'open', 'in_progress', 'blocked', 'closed'
            )),
            updated_at REAL NOT NULL,
            last_transition_actor TEXT,
            beads_issue_id TEXT,
            scope TEXT CHECK(scope IS NULL OR scope IN (
                'local', 'org', 'cross_org'
            )),
            description TEXT,
            entity_type TEXT NOT NULL DEFAULT 'project',
            entity_id TEXT,
            project_id TEXT,
            session_id TEXT,
            transaction_id TEXT,
            goal_id TEXT,
            created_by_ai TEXT,
            created_timestamp REAL NOT NULL,
            visibility TEXT,
            epistemic_source TEXT,

            FOREIGN KEY (project_id) REFERENCES projects(id),
            FOREIGN KEY (session_id) REFERENCES sessions(session_id)
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_beads_entity ON beads(entity_type, entity_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_beads_project ON beads(project_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_beads_coordination_state ON beads(coordination_state)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_beads_beads_issue_id ON beads(beads_issue_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_beads_transaction ON beads(transaction_id)")
    logger.info("✅ Migration 048 complete: beads table created (coordination-records v0)")


def migration_060_artifact_falsifiability(cursor: sqlite3.Cursor):
    """Give permanent-constraint artifacts a way to be proven wrong.

    Measured 2026-07-27: `project_dead_ends` (750 rows) and `mistakes_made` (133) had
    NO lifecycle columns whatsoever. Both are permanent NEGATIVE guidance — "approach
    X failed", "I did Y wrong, prevention: Z" — retrieved into later sessions to steer
    practitioners away. **Nothing ever retries a dead-end**, so a mistaken one is
    invisible by construction: no event could contradict it. It silently removes a
    viable approach from the practice's option space, and every future session
    inherits it as grounding. That is the mechanism behind "stale artifacts poison the
    well".

    Both types get the SAME invalidation shape. David 2026-07-27: for a mistake,
    "the prevention no longer applies" and "the prevention was wrong" are practically
    one state — it is no longer actionable, so invalidate it and re-derive if still
    pertinent. One state beats two that nobody can tell apart.

    `domain` on dead_ends supports DOMAIN-SCOPED staleness: age alone is weak evidence,
    since a dead-end about a fast-moving dependency rots far faster than one about
    arithmetic.

    `derived_from` on blindspot_events stores the artifact ids a blindspot was inferred
    from. A blindspot is a CONCLUSION, so it inherits the fate of its premises — when
    enough inputs are invalidated it is flagged for re-derivation. Deliberately not
    auto-invalidated: a blindspot can stay true even when a supporting finding was
    wrong, and silently deleting an unknown-unknown is the worst failure direction.

    All columns nullable + additive: "never assessed" stays a legitimate, queryable
    state rather than being back-filled into a false verdict.
    """
    for table in ("project_dead_ends", "mistakes_made"):
        add_column_if_missing(cursor, table, "is_invalidated", "BOOLEAN", "0")
        add_column_if_missing(cursor, table, "invalidated_at", "REAL", "NULL")
        add_column_if_missing(cursor, table, "invalidated_by", "TEXT", "NULL")
        add_column_if_missing(cursor, table, "invalidation_reason", "TEXT", "NULL")
        # Retry/assessment bookkeeping — distinguishes "revisited and still true"
        # from "never revisited", which are different states for gardening.
        add_column_if_missing(cursor, table, "last_revisited_at", "REAL", "NULL")

    # Domain-scoped staleness for dead-ends (see docstring).
    add_column_if_missing(cursor, "project_dead_ends", "domain", "TEXT", "NULL")

    # Blindspot provenance — the inputs it was inferred from (JSON array of ids).
    add_column_if_missing(cursor, "blindspot_events", "derived_from", "TEXT", "NULL")

    for table in ("project_dead_ends", "mistakes_made"):
        cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_invalidated ON {table}(is_invalidated)")

    logger.info(
        "✅ Migration 060 complete: dead_ends + mistakes are falsifiable; "
        "dead_ends domain-scoped; blindspots record their premises"
    )


def migration_061_finding_resolution_kind(cursor: sqlite3.Cursor):
    """Give findings a CLOSED vocabulary for *why* they were resolved.

    Migration 057 gave findings ``is_resolved`` + a free-text ``resolution``. Free
    text cannot be queried, and — more importantly — cannot be *offered*. What the
    surface does not name, the practitioner does not reach for.

    Measured 2026-07-30 on this practice: of 1268 resolved findings, **1267 resolve
    as stale/superseded/snapshot and exactly 1 as an error**. A true error rate of
    1-in-4199 over six months is not plausible, so errors were not being *expressed*
    rather than not *occurring*. The obvious rebuttal — "we simply had not gardened
    yet" — does not apply: this practice HAS gardened 1268 findings. Gardening
    itself was staleness-only, because staleness was the only word available.

    A second symptom of the same gap: 1034 resolved findings say "superseded" in
    their prose while ``superseded_by`` is NULL across all 4199 rows. Supersession
    was narrated, never linked.

    The four kinds separate events that free text conflates:

    ``stale``       — was true when written, has aged out.
    ``superseded``  — replaced by a NAMED newer artifact (pairs with superseded_by).
    ``retracted``   — was FALSE when written. The missing one.
    ``mistyped``    — belongs to a different artifact type (e.g. a mistake logged as
                      a finding). Records the correct type WITHOUT moving the row:
                      artifact types are separate TABLES, so a true retype is a
                      cross-table migration that must preserve id (edges reference
                      it), provenance and goal attachment. That is a distinct
                      mechanism; this captures the judgment now so the history is
                      honest even before the mechanism exists.

    Note ``stale`` vs ``retracted`` is the load-bearing distinction, and note that
    ``superseded`` covers only supersession by a *named artifact* — a finding
    overtaken by reality moving on (a test-count snapshot, say) has no replacement
    to point at and is correctly ``stale``.

    Completes for findings what migration 060 did for dead_ends and mistakes.

    Additive and nullable. NULL remains a legitimate, queryable "never classified"
    state — the 1268 existing resolutions are deliberately NOT backfilled, because
    inferring intent from prose written months ago is inference, not fact, and a
    confidently-wrong backfill is worse than an honest gap.
    """
    add_column_if_missing(cursor, "project_findings", "resolution_kind", "TEXT", "NULL")
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_project_findings_resolution_kind ON project_findings(resolution_kind)"
    )
    logger.info("✅ Migration 061 complete: findings can now record WRONG, not only STALE")


def migration_062_transaction_claims(cursor: sqlite3.Cursor):
    """Per-claim grounding: what CHECK declared, what POSTFLIGHT found.

    ``know`` averages a transaction's beliefs into one number. An honest 0.82 can
    be eleven solid claims plus one guess, and the mean hides the guess — which is
    the one that breaks. This records the claims individually so the outlier stays
    visible.

    Columns:

    ``grounding``   HOW it was believed at CHECK — ``read`` (saw the source),
                    ``ran`` (executed and observed), ``retrieved`` (from OUR OWN
                    prior artifact) or ``assumed`` (acting without checking).
                    ``retrieved`` is deliberately NOT ``read``: our own artifacts
                    are testimony, true when written and ageing like any prior.
                    Tagging it per-CLAIM rather than per-artifact is the right
                    level — the same decision record can be solid grounding for
                    one claim and stale for another.

    ``verdict``     WHAT HAPPENED, set at POSTFLIGHT — ``held``, ``refuted`` or
                    ``untested``. Unadjudicated claims are FORCED to ``untested``
                    rather than left NULL, so "never adjudicated" cannot read as
                    "nothing declared" in any count downstream.

    Not nullable-by-omission on purpose: a NULL verdict after POSTFLIGHT would be
    the same silent-skip conflation this whole mechanism exists to surface.

    Advisory in v0. Nothing here blocks a POSTFLIGHT — two mechanisms in this
    codebase died of over-firing, and a gate shipped before any evidence it helps
    would be the most obstructive thing in the system on day one.
    """
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS transaction_claims (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            transaction_id TEXT,
            claim_index INTEGER NOT NULL,
            claim TEXT NOT NULL,
            grounding TEXT,
            ref TEXT,
            verdict TEXT,
            verdict_evidence TEXT,
            declared_timestamp REAL NOT NULL,
            adjudicated_timestamp REAL
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_transaction_claims_tx ON transaction_claims(transaction_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_transaction_claims_session ON transaction_claims(session_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_transaction_claims_verdict ON transaction_claims(verdict)")
    logger.info("✅ Migration 062 complete: CHECK declares claims, POSTFLIGHT adjudicates them")


def migration_063_finding_retrieval_signal(cursor: sqlite3.Cursor):
    """Retrieval frequency as a relevance signal, distinct from age.

    Age answers "when was this written". It cannot answer "is anyone still
    using this", and those diverge in both directions: an artifact can be
    months old and load-bearing, or hours old and already wrong.

    `last_retrieved_at` is stamped when an artifact is actually SURFACED into
    context — not when gardening touches it, which is the flaw in dead_ends'
    `last_revisited_at`: on outreach it is populated on 173 of 186 rows, and
    those are exactly the 173 a sweep had just walked. The column recorded the
    gardener, not the readers.

    Nullable and additive. NULL means "never surfaced since this column
    existed" — a legitimate state, deliberately NOT backfilled, because
    inventing retrieval history would poison the signal it exists to provide.
    """
    add_column_if_missing(cursor, "project_findings", "last_retrieved_at", "REAL", "NULL")
    add_column_if_missing(cursor, "project_findings", "retrieval_count", "INTEGER", "0")
    logger.info("✅ Migration 063 complete: findings carry a retrieval signal, not just an age")


#: Every artifact type that is SURFACED into context and lives in its own table.
#: `mistakes_made` and `decisions` are the two whose table name does not follow
#: from the artifact name — `mistakes` and `project_decisions` do not exist, and
#: a migration against either would silently do nothing.
_RETRIEVAL_TELEMETRY_TABLES = (
    "project_unknowns",
    "project_dead_ends",
    "decisions",
    "assumptions",
    "mistakes_made",
)

#: Types that can be resolved/invalidated, and therefore have a "before" and an
#: "after" worth separating. `decisions` is absent deliberately: a decision is
#: superseded rather than resolved, and it carries no is_resolved column.
_RETRIEVAL_SNAPSHOT_TABLES = (
    "project_findings",
    "project_unknowns",
    "project_dead_ends",
    "assumptions",
    "mistakes_made",
)


#: When each type CROSSES from live to closed, expressed in SQL over OLD/NEW.
#:
#: Three different vocabularies, because the tables genuinely differ: findings
#: and unknowns are *resolved*, dead-ends and mistakes are *invalidated* (they
#: are permanent negative guidance — migration 060), and assumptions carry a
#: free `status` whose vocabulary is not fixed, so they key off the timestamp
#: instead of guessing which strings count as closed.
_RETRIEVAL_SNAPSHOT_PREDICATES: dict[str, str] = {
    "project_findings": "NEW.is_resolved = 1 AND (OLD.is_resolved IS NULL OR OLD.is_resolved != 1)",
    "project_unknowns": "NEW.is_resolved = 1 AND (OLD.is_resolved IS NULL OR OLD.is_resolved != 1)",
    "project_dead_ends": "NEW.is_invalidated = 1 AND (OLD.is_invalidated IS NULL OR OLD.is_invalidated != 1)",
    "mistakes_made": "NEW.is_invalidated = 1 AND (OLD.is_invalidated IS NULL OR OLD.is_invalidated != 1)",
    "assumptions": "NEW.resolved_timestamp IS NOT NULL AND OLD.resolved_timestamp IS NULL",
}


def _create_retrieval_snapshot_trigger(cursor: sqlite3.Cursor, table: str, became_resolved: str) -> None:
    """Snapshot ``retrieval_count`` at the moment a row closes — in the DB, not the callers.

    This is a trigger and not eleven edits on purpose. Resolution is written from
    **11 sites across 4 modules** (``graph_commands``, ``breadcrumbs``,
    ``api/routes/artifacts``, ``sync_commands``), several of them batch paths,
    plus whatever a future verb adds and whatever a practitioner runs by hand.
    Patching each one is the shape that reliably leaves three unpatched, and a
    missed site here does not fail loudly — it writes NULL, which is exactly
    what "closed before this column existed" looks like.

    The invariant is a property of the ROW, so it belongs where the row is.

    Guarded on ``retrieval_count_at_resolution IS NULL`` so it fires once and is
    idempotent under repeated UPDATEs. That guard also terminates the inner
    UPDATE-on-same-table even if recursive triggers are ever switched on (they
    are off by default in SQLite), rather than relying on that default holding.
    A reopen-then-re-resolve therefore keeps the FIRST snapshot, which is the
    boundary the number is asking about.
    """
    if not table_exists(cursor, table):
        return
    # Every column the predicate touches must exist, or CREATE TRIGGER raises
    # and takes the whole migration down with it.
    if not column_exists(cursor, table, "retrieval_count_at_resolution"):
        return
    if not column_exists(cursor, table, "retrieval_count"):
        return
    required = [c for c in ("is_resolved", "is_invalidated", "resolved_timestamp") if f".{c}" in became_resolved]
    if any(not column_exists(cursor, table, c) for c in required):
        logger.debug(f"retrieval snapshot trigger skipped for {table}: predicate column missing")
        return

    cursor.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_{table}_retrieval_snapshot
        AFTER UPDATE ON {table}
        FOR EACH ROW
        WHEN {became_resolved} AND NEW.retrieval_count_at_resolution IS NULL
        BEGIN
            UPDATE {table}
               SET retrieval_count_at_resolution = COALESCE(NEW.retrieval_count, 0)
             WHERE id = NEW.id;
        END;
        """
    )


def migration_067_retrieval_telemetry_all_types(cursor: sqlite3.Cursor):
    """One artifact type had a retrieval signal; the rest had none.

    Migration 063 reasoned that age is the wrong axis for relevance and added
    ``last_retrieved_at`` + ``retrieval_count`` — to ``project_findings`` alone.
    The argument was never findings-specific. An unknown nobody has surfaced in
    three months and a dead-end that steers every week are exactly the same
    question, and neither table could answer it.

    Then the column acquired one writer, on the narrowest query in the system.
    A finding surfaced repeatedly through PREFLIGHT still read ``0``, and ``0``
    is what "never surfaced" reads as too — so the signal was not merely absent,
    it was *misleading*, and a reader could not tell which.

    ``retrieval_count_at_resolution`` is the column that makes the data answer
    the question people actually ask of it. A cumulative counter says how often
    an artifact was ever surfaced; it cannot say how much of that happened while
    the claim was still believed. Snapshotting the counter at resolution splits
    it exactly, and costs one integer instead of a retrieval-event table.

    Not backfilled, on the same principle as 063: inventing retrieval history
    would poison the signal. The epoch is recoverable — ``schema_migrations``
    records ``applied_at`` — so a zero written before instrumentation stays
    distinguishable from a zero measured after it.
    """
    for table in _RETRIEVAL_TELEMETRY_TABLES:
        add_column_if_missing(cursor, table, "last_retrieved_at", "REAL", "NULL")
        add_column_if_missing(cursor, table, "retrieval_count", "INTEGER", "0")

    for table in _RETRIEVAL_SNAPSHOT_TABLES:
        add_column_if_missing(cursor, table, "retrieval_count_at_resolution", "INTEGER", "NULL")

    for table, became_resolved in _RETRIEVAL_SNAPSHOT_PREDICATES.items():
        _create_retrieval_snapshot_trigger(cursor, table, became_resolved)

    logger.info("✅ Migration 067 complete: every surfaced artifact type carries a retrieval signal")


def migration_068_goal_completion_reason(cursor: sqlite3.Cursor):
    """WHY a goal closed — accepted by the CLI, then thrown away.

    ``goals-complete --reason`` read the flag and handed it to a single
    consumer: ``_gc_close_beads``, guarded by ``if beads_issue_id``. A goal not
    linked to BEADS — most goals — dropped it on the floor. Accepted,
    documented, discarded, no error: an **advertised no-op**, which is worse
    than a missing feature because the missing one fails loudly and teaches.

    It survived because a closure reason is written and never read back in the
    same session. There is no moment where its absence becomes visible, and
    "Completed goal" says nothing that contradicts the assumption it landed.

    The fix is not a new idea in this schema. ``subtasks.completion_evidence``
    already exists with 1197 populated rows, so the SUBTASK verb has persisted
    its rationale all along while the GOAL verb did not.

    Nullable and NOT backfilled. ``"completed"`` is the flag's own fallback, so
    writing it across the history would fabricate rationale for goals that never
    supplied any — and the whole point of the column is telling achieved from
    abandoned from superseded.
    """
    add_column_if_missing(cursor, "goals", "completion_reason", "TEXT", "NULL")
    logger.info("✅ Migration 068 complete: a closed goal can say why it closed")


def migration_069_cascade_work_type(cursor: sqlite3.Cursor):
    """The category axis of the transaction record, declared and then discarded.

    Every PREFLIGHT may declare ``work_type`` from a controlled vocabulary of 12
    values. It scales calibration weights, selects the cascade profile — and was
    never written to any table, so no per-transaction category exists in the
    store. ``calibration_trajectory.domain`` looks like it carries this and
    reads ``'default'`` on all 12,105 rows (empirica-autonomy's measurement,
    2026-09-11).

    One nullable column on ``cascades``, written at the same INSERT that opens
    the row. NOT backfilled: the transaction file that held historical values is
    overwritten per-transaction, so a backfill would be invention.
    """
    add_column_if_missing(cursor, "cascades", "work_type", "TEXT", "NULL")
    logger.info("✅ Migration 069 complete: cascades carry their declared work_type")


def migration_070_calibration_trajectory_provenance(cursor: sqlite3.Cursor):
    """A grounded value with no provenance cannot be told from a wrong one.

    ``calibration_trajectory`` stored ``grounded`` and ``gap`` and nothing about
    where the number came from — no transaction, no evidence count, no raw
    counts. So a row reading ``grounded=0.0`` is indistinguishable from an
    observation of a DIFFERENT SCOPE, and downstream reads the difference as
    calibration error either way.

    That ambiguity is not hypothetical. It cost two practices a diagnosis:
    empirica-mesh-support, replicating Carly's foundation measurement across 17
    practices, traced completion-zeros to a session-cumulative subtask ratio and
    reported it as the live defect. The scope fix had in fact shipped months
    earlier (756141190, 2026-03-27) and the session query survives only as a
    fallback — but no row could say which query had produced it, so the correct
    reading was unavailable from the data. Their own words: a row carrying
    ``completed=0, total=29`` would have shown this on sight.

    Four nullable columns, all from values the pipeline ALREADY computes and
    then discards: ``GroundedVectorEstimate`` carries ``evidence_count`` and
    ``primary_source``, and every ``EvidenceItem`` carries ``raw_value``.

    NOT backfilled. The provenance of a historical row is exactly what was never
    recorded; inventing it would manufacture the confidence this migration exists
    to make checkable.
    """
    add_column_if_missing(cursor, "calibration_trajectory", "transaction_id", "TEXT", "NULL")
    add_column_if_missing(cursor, "calibration_trajectory", "evidence_count", "INTEGER", "NULL")
    add_column_if_missing(cursor, "calibration_trajectory", "primary_source", "TEXT", "NULL")
    add_column_if_missing(cursor, "calibration_trajectory", "grounded_raw", "TEXT", "NULL")
    logger.info("✅ Migration 070 complete: a grounded value carries where it came from")


def migration_065_backfill_goal_project_id_from_session(cursor: sqlite3.Cursor):
    """Scope goals stranded with an empty project_id — from session EVIDENCE only.

    A goal with no project_id is invisible to every project-scoped listing, which
    is the default one. Measured 2026-08-07: 305 on the empirica practice (of
    1520), and the pattern is fleet-wide — cortex 72, one archive 216, autopilot 9.
    They were not lost, they were unaddressable.

    **Only the evidenced ones are written.** Where the goal's own session row names
    a project, that is a fact about the goal and it is safe anywhere. Where it does
    not, this migration leaves the row alone: a practice's db can hold more than one
    registered project (this one holds two), so "assign it to the main project"
    would be an inference, and an inference shipped as a migration hardens into a
    fact on 39 machines at once.

    Provenance is recorded in goal_data rather than applied silently, so the write
    is reversible and distinguishable from a project_id the practitioner set.
    """
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('goals','sessions')")
    if len({r[0] for r in cursor.fetchall()}) < 2:
        logger.info("✅ Migration 065: goals/sessions table missing — nothing to backfill")
        return

    cursor.execute("""
        SELECT g.id, g.goal_data, s.project_id
        FROM goals g JOIN sessions s ON s.session_id = g.session_id
        WHERE COALESCE(g.project_id, '') = '' AND COALESCE(s.project_id, '') <> ''
    """)
    rows = cursor.fetchall()
    if not rows:
        logger.info("✅ Migration 065: no session-evidenced stranded goals")
        return

    import json as _json
    import time as _time

    now = _time.time()
    for gid, gdata, pid in rows:
        try:
            data = _json.loads(gdata) if gdata else {}
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data["project_id_backfill"] = {"assigned": pid, "prior": "", "tier": "session_evidence", "at": now}
        cursor.execute(
            "UPDATE goals SET project_id = ?, goal_data = ? WHERE id = ? AND COALESCE(project_id,'') = ''",
            (pid, _json.dumps(data), gid),
        )
    logger.info(f"✅ Migration 065 complete: scoped {len(rows)} goal(s) from session evidence")


def migration_064_subtask_status_vocabulary(cursor: sqlite3.Cursor):
    """One table, two words for one state — and the rollups count only one.

    `goals.py` computes per-goal progress with
    ``SUM(CASE WHEN s.status = 'completed' THEN 1 ELSE 0 END)``, so every subtask
    carrying the singular `complete` is silently counted as NOT done. Measured on
    the empirica practice before this ran: 67 `complete`, 1162 `completed`, 895
    `pending`.

    It is dead legacy data rather than a live split, which is what makes a
    one-time normalization the right instrument instead of a reader contract:
    ``TaskStatus.COMPLETED`` is ``"completed"`` and no current writer emits the
    singular. The 67 rows span 2025-12-03 to 2026-02-03; nothing has written that
    value in the six months since.

    Reader tolerance stays where it already exists (bootstrap `circles.py` filters
    ``NOT IN ('complete', 'completed')``). Every practice's DB migrates on its own
    next run, so until then some are normalized and some are not — a reader that
    assumes this migration has run is a reader that breaks on the DB where it
    has not.
    """
    cursor.execute("SELECT COUNT(*) FROM subtasks WHERE status = 'complete'")
    stale = cursor.fetchone()[0]
    if stale:
        cursor.execute("UPDATE subtasks SET status = 'completed' WHERE status = 'complete'")
        logger.info(f"✅ Migration 064 complete: normalized {stale} subtask(s) from 'complete' to 'completed'")
    else:
        logger.info("✅ Migration 064 complete: no 'complete' subtasks to normalize")


# Tables carrying a created_timestamp column (schema snapshot at migration 066).
# A one-time normalization runs against the tables that existed when it shipped;
# the write path stamps REAL going forward, so a future table cannot regress here.
_CREATED_TIMESTAMP_TABLES = (
    "goals",
    "subtasks",
    "mistakes_made",
    "projects",
    "project_handoffs",
    "project_findings",
    "project_unknowns",
    "project_dead_ends",
    "investigation_branches",
    "merge_decisions",
    "task_decompositions",
    "lessons",
    "lesson_corrections",
    "knowledge_graph",
    "concept_clusters",
    "suggestions",
    "assumptions",
    "decisions",
    "project_reference_docs",
    "beads",
    "weave_enforce_events",
    "blindspot_events",
    "prevention_events",
)


def migration_066_normalize_text_created_timestamp(cursor: sqlite3.Cursor):
    """Cast TEXT epoch created_timestamp values to REAL so they sort correctly.

    A TEXT value in an otherwise-numeric column sorts above every number in
    SQLite, so a handful of legacy rows (13 on the empirica practice, measured
    2026-08-12) were returned as the NEWEST by ``ORDER BY created_timestamp
    DESC`` — including the breadcrumbs queries that build injected session
    context, so 8-month-old findings surfaced as if just written.

    Idempotent and defensive: only numeric epoch text (10+ leading digits) is
    cast; REAL rows and any non-epoch text (e.g. an ISO date, which a naive CAST
    would mangle into a wrong year) are left untouched. The write path already
    stamps REAL — this closes the legacy pocket, it is not an ongoing fixup.
    """
    epoch_glob = "[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]*"
    fixed = 0
    for table in _CREATED_TIMESTAMP_TABLES:
        try:
            cursor.execute(
                f"UPDATE {table} SET created_timestamp = CAST(created_timestamp AS REAL) "
                f"WHERE typeof(created_timestamp) = 'text' AND created_timestamp GLOB ?",
                (epoch_glob,),
            )
            fixed += cursor.rowcount
        except sqlite3.OperationalError:
            continue  # table absent on a partial/older DB — defensive skip
    logger.info(f"✅ Migration 066 complete: normalized {fixed} TEXT created_timestamp value(s) to REAL")


def migration_079_due_at(cursor: sqlite3.Cursor):
    """A date on which an open goal, unknown or assumption comes back up. Nullable, not backfilled."""
    for table in ("goals", "project_unknowns", "assumptions"):
        add_column_if_missing(cursor, table, "due_at", "TEXT", "NULL")


def migration_088_reflexes_lookback_indexes(cursor: sqlite3.Cursor):
    """reflexes(project_id, phase, timestamp) and reflexes(session_id, phase, timestamp) (goal f88852d2). Each index only
    where its columns exist: an old store's reflexes may lack project_id, and the readers fall back without it."""
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(reflexes)").fetchall()}
    for name, columns in (
        ("idx_reflexes_project_phase_ts", ("project_id", "phase", "timestamp")),
        ("idx_reflexes_session_phase_ts", ("session_id", "phase", "timestamp")),
    ):
        if set(columns) <= cols:
            cursor.execute(f"CREATE INDEX IF NOT EXISTS {name} ON reflexes({', '.join(columns)})")


def migration_087_goal_status_events(cursor: sqlite3.Cursor):
    """goal_status_events and the triggers that write it (goal d8b13f2f)."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS goal_status_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            goal_id TEXT NOT NULL,
            event TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT,
            at REAL NOT NULL,
            transaction_id TEXT
        )
    """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_goal_status_events_goal ON goal_status_events(goal_id, at)")
    now = "(julianday('now') - 2440587.5) * 86400.0"
    cursor.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_goal_status_created AFTER INSERT ON goals
        BEGIN
            INSERT INTO goal_status_events (goal_id, event, from_status, to_status, at)
            VALUES (NEW.id, 'created', NULL, NEW.status, {now});
        END
    """
    )
    cursor.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_goal_status_changed AFTER UPDATE OF status ON goals
        WHEN OLD.status IS NOT NEW.status
        BEGIN
            INSERT INTO goal_status_events (goal_id, event, from_status, to_status, at)
            VALUES (NEW.id, 'status', OLD.status, NEW.status, {now});
        END
    """
    )
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(goals)").fetchall()}
    if "archived" in cols:
        cursor.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS trg_goal_archive_changed AFTER UPDATE OF archived ON goals
            WHEN COALESCE(OLD.archived, 0) IS NOT COALESCE(NEW.archived, 0)
            BEGIN
                INSERT INTO goal_status_events (goal_id, event, from_status, to_status, at)
                VALUES (NEW.id, CASE WHEN COALESCE(NEW.archived, 0) THEN 'archived' ELSE 'unarchived' END,
                        NEW.status, NEW.status, {now});
            END
        """
        )


def migration_086_retire_legacy_project_types(cursor: sqlite3.Cursor):
    """Legacy project types become their successor, or unclassified with a legacy-type tag (goal 050341d2)."""
    from empirica.core.project_types import LEGACY_SUCCESSOR, retire_legacy_type

    cols = {r[1] for r in cursor.execute("PRAGMA table_info(projects)").fetchall()}
    if not {"project_type", "project_tags"} <= cols:
        return
    marks = ",".join("?" * len(LEGACY_SUCCESSOR))
    rows = cursor.execute(
        f"SELECT id, project_type, project_tags FROM projects WHERE project_type IN ({marks})", tuple(LEGACY_SUCCESSOR)
    ).fetchall()
    for project_id, project_type, tags in rows:
        retired = retire_legacy_type(project_type, tags)
        if retired is not None:
            cursor.execute(
                "UPDATE projects SET project_type = ?, project_tags = ? WHERE id = ?",
                (retired[0], retired[1], project_id),
            )
    if rows:
        logger.info(f"Migration 086: {len(rows)} project row(s) moved off a legacy type")


#: Tables whose visibility column migrations 039 and 049 created with DEFAULT 'shared'.
VISIBILITY_DEFAULT_TABLES = (
    "project_findings", "project_unknowns", "project_dead_ends", "mistakes_made", "assumptions", "decisions", "goals",
    "epistemic_sources",
)  # fmt: skip


def migration_085_visibility_default_local(cursor: sqlite3.Cursor):
    """visibility DEFAULT 'shared' becomes DEFAULT 'local' in each table's stored CREATE text (cortex,
    prop_4s5iem4q2ngrhjszyjd5uw64da): an insert that omits the column must not reach Cortex.

    SQLite documents editing sqlite_schema under writable_schema for a change that leaves the on-disk content alone,
    and a column default is one. But a row written before 039/049 added the column does not store it: it reads the
    schema's default, so changing the default would turn such a row from 'shared' to 'local' without anyone deciding
    it: a first draft of this migration did exactly that to 1,897 rows of the empirica practice, restored from the
    visibility index, which still held the old values. So every row reading 'shared' is rewritten in place first,
    which stores the value, after a REINDEX (an UPDATE through an index that disagrees with its table fails as
    malformed); then the default changes. The schema version is bumped so every connection reloads the schema. A
    quick_check that is not 'ok' rolls the edit back and fails the migration. A build that refuses writable_schema
    (defensive mode) keeps the old default and logs a warning saying so.
    """
    import re as _re

    pattern = _re.compile(r"(\bvisibility\s+TEXT\s+DEFAULT\s+)'shared'", _re.IGNORECASE)
    edits = []
    for table in VISIBILITY_DEFAULT_TABLES:
        row = cursor.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
        if not row or not row[0]:
            continue
        new_sql, n = pattern.subn(r"\1'local'", row[0])
        if n == 1:
            edits.append((table, new_sql))
    if not edits:
        return
    conn = cursor.connection
    for table, _ in edits:
        cursor.execute(f"REINDEX {table}")
        cursor.execute(f"UPDATE {table} SET visibility = visibility WHERE visibility = 'shared'")  # stores the value
    version = cursor.execute("PRAGMA schema_version").fetchone()[0]
    cursor.execute("PRAGMA writable_schema = ON")
    try:
        for table, new_sql in edits:
            cursor.execute("UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = ?", (new_sql, table))
        cursor.execute(f"PRAGMA schema_version = {int(version) + 1}")
    except sqlite3.DatabaseError as e:
        conn.rollback()
        logger.warning(f"Migration 085: the visibility default stays 'shared' here (writable_schema refused: {e})")
        return
    finally:
        cursor.execute("PRAGMA writable_schema = OFF")
    check = cursor.execute("PRAGMA quick_check").fetchone()[0]
    if check != "ok":
        conn.rollback()
        raise RuntimeError(f"quick_check after the default change read {check!r}; rolled back")
    logger.info(f"✅ Migration 085: visibility defaults to 'local' on {len(edits)} table(s)")


def migration_084_check_verdict_error(cursor: sqlite3.Cursor):
    """The probe's verdict is 'error', not 'errored': 082 left those stamps in the review columns (1.18.2 sweep)."""
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(epistemic_sources)").fetchall()}
    if not {"review_verdict", "last_reviewed_at", "check_verdict", "last_checked_at"} <= cols:
        return
    cursor.execute(
        "UPDATE epistemic_sources SET last_checked_at = COALESCE(last_checked_at, last_reviewed_at), "
        "check_verdict = COALESCE(check_verdict, review_verdict), last_reviewed_at = NULL, review_verdict = NULL "
        "WHERE review_verdict = 'error'"
    )


def migration_083_source_importance(cursor: sqlite3.Cursor):
    """epistemic_sources.importance / importance_confirmed / importance_at (goal 17ef026d)."""
    add_column_if_missing(cursor, "epistemic_sources", "importance", "TEXT", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "importance_confirmed", "INTEGER", "0")
    add_column_if_missing(cursor, "epistemic_sources", "importance_at", "REAL", "NULL")


#: Verdicts sources-check writes: what a mechanical check can say, never a practitioner's review.
CHECK_VERDICTS = ("ok", "live", "missing", "dead", "gated", "errored", "error", "not_a_locator")


def migration_082_source_check_vs_review(cursor: sqlite3.Cursor):
    """epistemic_sources.last_checked_at/check_verdict; sources-check's stamps move out of the review columns."""
    add_column_if_missing(cursor, "epistemic_sources", "last_checked_at", "TEXT", "NULL")
    add_column_if_missing(cursor, "epistemic_sources", "check_verdict", "TEXT", "NULL")
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(epistemic_sources)").fetchall()}
    if not {"review_verdict", "last_reviewed_at", "check_verdict"} <= cols:
        return
    marks = ", ".join("?" for _ in CHECK_VERDICTS)
    cursor.execute(
        "UPDATE epistemic_sources SET last_checked_at = COALESCE(last_checked_at, last_reviewed_at), "
        f"check_verdict = COALESCE(check_verdict, review_verdict), last_reviewed_at = NULL, review_verdict = NULL "
        f"WHERE review_verdict IN ({marks})",
        CHECK_VERDICTS,
    )


def migration_081_session_practitioner(cursor: sqlite3.Cursor):
    """sessions.practitioner_id: the Claude conversation a session belongs to (goal 4f71e98b)."""
    add_column_if_missing(cursor, "sessions", "practitioner_id", "TEXT")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_practitioner ON sessions(practitioner_id)")


def migration_080_assumption_expired_status(cursor: sqlite3.Cursor):
    """Widen the CHECK on ``assumptions.status`` to allow 'expired', by rebuilding the table from its own SQL."""
    row = cursor.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'assumptions'").fetchone()
    if row is None or "'expired'" in row[0]:
        return
    old_check = "'unverified', 'verified', 'falsified'"
    if old_check not in row[0]:
        logger.warning("Migration 080 skipped: the assumptions status CHECK is not the expected one")
        return
    new_sql = row[0].replace(old_check, "'unverified', 'verified', 'falsified', 'expired'", 1)
    import re as _re

    # The stored name may be quoted ("assumptions", after an ALTER ... RENAME or an outside tool): a miss here would CREATE the
    # original name again and fail every SessionDatabase() at startup (1.16.1 sweep).
    new_sql, renamed = _re.subn(
        r'^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["`\[]?assumptions["`\]]?',
        "CREATE TABLE assumptions__080",
        new_sql,
        count=1,
    )
    if not renamed:
        logger.warning("Migration 080 skipped: the assumptions CREATE statement has an unexpected header")
        return
    extras = cursor.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = 'assumptions' AND type IN ('index', 'trigger') AND sql IS NOT NULL"
    ).fetchall()
    cursor.execute("SAVEPOINT migration_080")
    try:
        cursor.execute(new_sql)
        cursor.execute("INSERT INTO assumptions__080 SELECT * FROM assumptions")
        cursor.execute("DROP TABLE assumptions")  # takes its indexes and triggers with it
        cursor.execute("ALTER TABLE assumptions__080 RENAME TO assumptions")
        for (sql,) in extras:
            cursor.execute(sql)
        cursor.execute("RELEASE migration_080")
    except Exception:
        cursor.execute("ROLLBACK TO migration_080")
        cursor.execute("RELEASE migration_080")
        raise
    logger.info("✅ Migration 080 complete: assumptions.status allows 'expired'")


def migration_078_goal_status_vocabulary(cursor: sqlite3.Cursor):
    """Rewrite the legacy status 'complete' on goals to 'completed'. Idempotent; leaves every other status and is_completed alone."""
    cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'goals'")
    if cursor.fetchone() is None:
        return
    cursor.execute("UPDATE goals SET status = 'completed' WHERE status = 'complete'")
    if cursor.rowcount:
        logger.info(f"✅ Migration 078 complete: normalized {cursor.rowcount} goal(s) from 'complete' to 'completed'")


def migration_077_drop_empty_codebase_fact_tables(cursor: sqlite3.Cursor):
    """Drop `codebase_facts` and `codebase_constraints` while they are empty, together with what hangs on them.

    Nothing wrote to either table, so on every database they hold 0 rows and cost two tables, eight indexes, an FTS5 index (five tables)
    and three triggers. The check is per table and by row count, never by assumption: a database that does hold rows keeps the table,
    its index and its triggers, and logs a warning. Idempotent; a table that is absent is skipped.
    """
    import logging

    log = logging.getLogger(__name__)

    def exists(name: str) -> bool:
        return bool(cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone())

    dropped = []
    if not exists("codebase_facts"):
        # Its content table is already gone (dropped by hand, or by a partial earlier run), so the index over it is an orphan: the cleanup
        # below lives in the branch that needs the table, and would never reach it.
        cursor.execute("DROP TABLE IF EXISTS codebase_facts_fts")
    for table in ("codebase_facts", "codebase_constraints"):
        if not exists(table):
            continue
        rows = cursor.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # fixed names above, never user input
        if rows:
            log.warning(f"Migration 077 kept {table}: it holds {rows} row(s)")
            continue
        if table == "codebase_facts":
            for trigger in ("codebase_facts_ai", "codebase_facts_ad", "codebase_facts_au"):
                cursor.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            cursor.execute("DROP TABLE IF EXISTS codebase_facts_fts")  # an FTS5 table takes its shadow tables with it
        cursor.execute(f"DROP TABLE {table}")  # its indexes go with it
        dropped.append(table)
    log.info(f"✅ Migration 077 complete: dropped {', '.join(dropped) if dropped else 'nothing'}")


_RESOLVED_TIMESTAMP_TABLES = ("project_unknowns", "project_findings", "assumptions")


def migration_076_normalize_text_resolved_timestamp(cursor: sqlite3.Cursor):
    """Turn TEXT resolved_timestamp values into epoch seconds so they compare and sort as numbers.

    A TEXT value in a numeric column sorts above every REAL, so `resolved_timestamp >= ?` was true for a text row in every window and
    `ORDER BY resolved_timestamp DESC` put it first. `resolve-artifacts` wrote `datetime('now')` (UTC, `YYYY-MM-DD HH:MM:SS`) into
    project_unknowns; 39 such rows saturated the post-test triage evidence on the empirica practice (measured 2026-10-26). The writer
    now stamps epoch seconds; this closes the legacy pocket.

    Two shapes are converted, nothing else: numeric epoch text is cast (the migration 066 rule), and an ISO-like date is converted with
    strftime('%s'), which reads it as UTC, as SQLite's datetime('now') is. Unreadable text stays as it was rather than becoming a wrong
    time. Idempotent; a table absent on a partial DB is skipped.
    """
    epoch_glob = "[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]*"
    date_glob = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*"
    fixed = 0
    for table in _RESOLVED_TIMESTAMP_TABLES:
        try:
            cursor.execute(
                f"UPDATE {table} SET resolved_timestamp = CAST(resolved_timestamp AS REAL) "
                f"WHERE typeof(resolved_timestamp) = 'text' AND resolved_timestamp GLOB ?",
                (epoch_glob,),
            )
            fixed += cursor.rowcount
            cursor.execute(
                f"UPDATE {table} SET resolved_timestamp = CAST(strftime('%s', resolved_timestamp) AS REAL) "
                f"WHERE typeof(resolved_timestamp) = 'text' AND resolved_timestamp GLOB ? "
                f"AND strftime('%s', resolved_timestamp) IS NOT NULL",
                (date_glob,),
            )
            fixed += cursor.rowcount
        except sqlite3.OperationalError:
            continue  # table (or column) absent on a partial/older DB
    logger.info(f"✅ Migration 076 complete: normalized {fixed} TEXT resolved_timestamp value(s) to REAL")


def migration_071_claim_scope_and_count(cursor: sqlite3.Cursor):
    """`grounding` says HOW I know. It says nothing about OVER WHAT, or HOW MANY.

    David-directed 2026-09-17: *"better scope management and measurement thereof
    would help then, let core know along with everything else you are doing."*

    Relayed by empirica-cortex with the argument for why the obvious lever is the
    wrong one. David had offered to raise the confidence gate; it would have caught
    nothing. Their week's failures were all HIGH confidence on claims that were
    TRUE and whose verdicts all `held` — "the status filter answers typos with a
    zero" (ran, held, never asked WHO currently sends invalid values, 400'd a live
    pane); "source_user_id is unspoofable" (read, held, never asked HOW MANY THINGS
    IT NAMES, collapsed 7 practices into one outbox). The gate asks *how sure am I*
    and the defect was *is that the right question*.

    Then refined by empirica-mesh-support BEFORE this shipped, which is why there
    are two columns rather than one. Scope alone would have caught none of their
    three cases, because they would have written the scope they INTENDED and
    believed they had measured:

      claimed                              what the command actually walked
      "5,783 artifacts across practices"   a SQLite count, while artifacts are git notes
      "every practice has 0 note refs"     a glob that cannot cross path components,
                                           matching 0 of 34,890 real refs
      "no repo exists on the forge"        the notes-remote config key; 17 existed

    `measured_count` is what makes those visible on sight. A claim reading
    *scope: "all 21 practices", count: 0* against a store holding 34,890 refs is
    absurd on its face — you cannot walk 21 practices and return nothing. Zero is
    the answer that most often means "I measured nothing" rather than "the answer
    is zero", which is this codebase's recurring defect class stated in one field.

    Corroborated independently the same day in this practice: three retractions,
    each a true claim whose conclusion outran its scope — an outbox count measured
    through a filter and reported as "my emissions", a causal chain whose links were
    each verified and whose JOINS were not, and a lane boundary asserted without
    measuring core's own exposure.

    Both nullable and NOT backfilled. The scope and count of a historical claim are
    exactly what was never recorded, and inferring them would manufacture the
    precision these columns exist to make checkable.
    """
    add_column_if_missing(cursor, "transaction_claims", "scope", "TEXT", "NULL")
    add_column_if_missing(cursor, "transaction_claims", "measured_count", "INTEGER", "NULL")
    logger.info("✅ Migration 071 complete: claims can name the population measured and how many it returned")


#: Unread by current code, created by none of it; dropped only when empty.
LEGACY_TABLES_072 = (
    "act_logs",
    "investigation_logs",
    "investigation_tools",
    "client_findings",
    "client_interactions",
    "client_unknowns",
    "divergence_tracking",
    "drift_monitoring",
    "project_reference_docs",
)


def migration_072_drop_empty_legacy_tables(cursor: sqlite3.Cursor):
    """Drop each legacy table that exists and holds no rows; keep and log the rest.

    Idempotent: an absent table is skipped, and a table with rows is never
    touched, so re-running on any store is safe.
    """
    dropped, kept = [], []
    for table in LEGACY_TABLES_072:
        exists = cursor.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (table,)).fetchone()
        if not exists:
            continue
        rows = cursor.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[
            0
        ]  # table names come from the fixed allow-list above
        if rows:
            kept.append(f"{table}({rows})")
            continue
        cursor.execute(f"DROP TABLE {table}")
        dropped.append(table)
    if kept:
        logger.warning(f"Migration 072: kept legacy tables that hold rows (not dropped): {', '.join(kept)}")
    logger.info(
        f"✅ Migration 072 complete: dropped {len(dropped)} empty legacy table(s): {', '.join(dropped) or 'none'}"
    )


def migration_073_verification_transaction_id(cursor: sqlite3.Cursor):
    """A verification row names the transaction it graded.

    `parent_transaction_id` is not this: it is the parent of a compliance-loop
    retry and stays NULL on ordinary rows. Historical rows keep NULL here, since
    the only way to fill them is a session-and-time-window match, and that match
    is the instrument that misled three analyses on 2026-09-21.
    """
    add_column_if_missing(cursor, "grounded_verifications", "transaction_id", "TEXT")
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_grounded_verifications_transaction ON grounded_verifications(transaction_id)"
    )


def migration_074_practitioner_model(cursor: sqlite3.Cursor):
    """A calibration row names the model it graded, not only the practice."""
    for table in ("calibration_trajectory", "grounded_verifications"):
        add_column_if_missing(cursor, table, "practitioner_model", "TEXT")


def migration_075_falsifiers(cursor: sqlite3.Cursor):
    """Falsifiers: the observation that would refute a belief, registered before the evidence.

    A claim is adjudicated at its own POSTFLIGHT and then closes. A falsifier
    outlives its transaction: it stays `registered` and is surfaced at every later
    PREFLIGHT until someone adjudicates it, because the refutations it exists for
    arrive later than the transaction that made the belief (autonomy's
    FALSIFIER_SPEC, source f486a5dc, Phase 1).

    ``parent_type``/``parent_id``  the belief it tests: a finding, assumption or
                     decision. Required; a falsifier with no belief is refused.
    ``query``        the executable form, when there is one. Preferred, because it
                     can be re-run by someone who does not know the belief.
    ``state``        registered | tripped | survived | expired. `survived` needs
                     evidence that the population was observed; without it the
                     honest verdict is `expired`, never `survived`.
    ``registered_phase``  preflight or check, so the ordering is recorded.
    """
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS falsifiers (
            id TEXT PRIMARY KEY,
            project_id TEXT,
            session_id TEXT,
            transaction_id TEXT,
            registered_phase TEXT,
            parent_type TEXT NOT NULL,
            parent_id TEXT NOT NULL,
            statement TEXT NOT NULL,
            query TEXT,
            state TEXT NOT NULL DEFAULT 'registered',
            tripped_by TEXT,
            evidence TEXT,
            visibility TEXT,
            registered_at REAL NOT NULL,
            adjudicated_at REAL,
            adjudicated_transaction_id TEXT
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_falsifiers_project_state ON falsifiers(project_id, state)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_falsifiers_parent ON falsifiers(parent_id)")


def migration_089_said_and_kept(cursor: sqlite3.Cursor):
    """domain on assumptions and decisions; the impact of dead ends from their own data (goal 121b04f9)."""
    for table in ("assumptions", "decisions"):
        add_column_if_missing(cursor, table, "domain", "TEXT")
    cursor.execute("PRAGMA table_info(project_dead_ends)")
    if not {"impact", "dead_end_data"} <= {row[1] for row in cursor.fetchall()}:
        return
    cursor.execute(
        """
        UPDATE project_dead_ends SET impact = json_extract(dead_end_data, '$.impact')
        WHERE (impact IS NULL OR impact = 0.5) AND json_valid(dead_end_data)
          AND json_type(dead_end_data, '$.impact') IN ('real', 'integer')
          AND json_extract(dead_end_data, '$.impact') BETWEEN 0 AND 1
        """
    )


def migration_090_noted_fields(cursor: sqlite3.Cursor):
    """The memory of core/canonical/empirica_git/detail_notes.py: {field: [digest, version]} as JSON for each entry."""
    cursor.execute("CREATE TABLE IF NOT EXISTS noted_fields (id TEXT PRIMARY KEY, fields TEXT NOT NULL)")
    cursor.execute("DROP TABLE IF EXISTS noted_details")  # an unreleased first form, on development machines only
