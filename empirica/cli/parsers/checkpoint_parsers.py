"""Git checkpoint and project management command parsers."""

import argparse

from empirica.core.project_types import accepted_types, type_list_text, validate_input
from empirica.core.work_kinds import KINDS as _WORK_KINDS
from empirica.data.epistemic_source import EPISTEMIC_SOURCES
from empirica.data.id_guard import is_blank_id
from empirica.data.resolution_kind import RESOLUTION_KIND_HELP, RESOLUTION_KINDS

from . import format_help_text

_PROJECT_TYPES_EPILOG = (
    "project types (--type): one per project, what it is\n"
    + type_list_text()
    + "\n\nReference: docs/reference/TAXONOMY.md section 4.6 (project type, domain, work type, criticality)."
)


def _project_type_arg(value: str) -> str | None:
    """`--type`: a listed project type. An unknown or legacy value is refused with the types and their meanings."""
    try:
        return validate_input(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def nonblank_id(value: str) -> str:
    """argparse ``type=`` for id flags — refuse an empty or whitespace-only id.

    ``required=True`` only checks that the flag was *given*, so ``--goal-id ""``
    sails through: the shell lookup that was meant to produce an id returned
    nothing, and argparse sees a present-but-empty value. Downstream that blank
    becomes ``LIKE '%'`` and addresses an arbitrary row (see
    :mod:`empirica.data.id_guard`).

    The repository guards make that harmless; this makes it *legible*. A caller
    whose lookup came up empty should be told exactly that, at the boundary,
    rather than reading "Goal  not found" and wondering which goal.
    """
    if is_blank_id(value):
        raise argparse.ArgumentTypeError(
            "id is empty — a lookup that produced no id is never a valid target. Check the command that generated it."
        )
    return value.strip()


def _add_edge_flags(parser, include_evidence_from: bool = False):
    """Add --edge / --related-to (and optional --evidence-from) to a *-log parser.

    Flags are repeatable. They declare outgoing edges on the artifact's note
    JSON (<type>_data.edges) so the commit-context walker can traverse them.

    --edge ID:RELATION  canonical form, e.g. --edge a1008873:supports
    --related-to ID     convenience, defaults relation to "related"
    --evidence-from ID  decision-log only, defaults relation to "evidence"
    """
    parser.add_argument(
        "--edge",
        action="append",
        dest="edges_raw",
        default=[],
        help="Declare a graph edge as ID:RELATION (e.g. abc12345:supports). Repeatable.",
    )
    parser.add_argument(
        "--related-to",
        action="append",
        dest="related_to_ids",
        default=[],
        help="Anchor this artifact to another (relation=related). Repeatable.",
    )
    if include_evidence_from:
        parser.add_argument(
            "--evidence-from",
            action="append",
            dest="evidence_from_ids",
            default=[],
            help="Finding/source IDs that ground this decision (relation=evidence). Repeatable.",
        )


def _add_entity_flags(parser):
    """Add --entity-type, --entity-id, --via flags to artifact parsers.

    These flags enable cross-entity provenance tracking via entity_artifacts
    in workspace.db. When provided, the artifact is linked to the specified
    entity (organization, contact, engagement) in addition to the project.
    """
    parser.add_argument(
        "--entity-type",
        choices=["project", "organization", "contact", "engagement"],
        help="Entity type this artifact relates to (default: project)",
    )
    parser.add_argument("--entity-id", help="Entity UUID (organization, contact, or engagement ID)")
    parser.add_argument("--via", help="Discovery channel (cli, email, linkedin, calendar, agent, web)")


def _add_cite_flags(parser) -> None:
    """`--cite` / `--cite-url` / `--cite-type` — inline source creation.

    Kills the source-add -> --source two-step. `_resolve_source_ids` in the
    artifact-log handlers already reads `cite_title` / `cite_url` / `cite_type`
    for EVERY artifact type; only finding-log exposed the flags, so on the other
    five the handler support existed and was unreachable from the CLI.
    """
    parser.add_argument(
        "--cite",
        dest="cite_title",
        help="Inline source: create + link a source in one call (kills the source-add→--source two-step). "
        "Value is the source title; pair with --cite-url / --cite-type.",
    )
    parser.add_argument(
        "--cite-url",
        dest="cite_url",
        help=(
            "URL/path for the inline source; enough on its own. A web page is fetched once for its title and a "
            "snapshot of what it said (kept under .empirica/sources/web/, never committed) and registers as shared."
        ),
    )
    parser.add_argument(
        "--cite-type",
        dest="cite_type",
        default="reference",
        help="Source type for --cite (reference, doc, paper, url, design, …). Default: reference.",
    )


def add_checkpoint_parsers(subparsers):
    """Add git checkpoint management command parsers (Phase 2)"""
    # Checkpoint create command
    checkpoint_create_parser = subparsers.add_parser(
        "checkpoint-create", help="Create git checkpoint for session (Phase 1.5/2.0)"
    )
    checkpoint_create_parser.add_argument(
        "--session-id", required=True, help=format_help_text("Session ID", required=True)
    )
    checkpoint_create_parser.add_argument(
        "--phase",
        choices=["PREFLIGHT", "CHECK", "ACT", "POSTFLIGHT"],
        required=True,
        help=format_help_text("Workflow phase", required=True),
    )
    checkpoint_create_parser.add_argument(
        "--round", type=int, default=1, help=format_help_text("Round number", default=1)
    )
    checkpoint_create_parser.add_argument("--metadata", help=format_help_text("JSON metadata"))
    checkpoint_create_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    checkpoint_create_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Checkpoint load command
    checkpoint_load_parser = subparsers.add_parser("checkpoint-load", help="Load latest checkpoint for session")
    checkpoint_load_parser.add_argument("--session-id", required=True, help="Session ID")
    checkpoint_load_parser.add_argument("--max-age", type=int, default=24, help="Max age in hours (default: 24)")
    checkpoint_load_parser.add_argument("--phase", help="Filter by specific phase (optional)")
    checkpoint_load_parser.add_argument("--output", choices=["table", "json"], default="table", help="Output format")
    checkpoint_load_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Checkpoint list command
    checkpoint_list_parser = subparsers.add_parser("checkpoint-list", help="List checkpoints for session")
    checkpoint_list_parser.add_argument("--session-id", help="Session ID (optional, lists all if omitted)")
    checkpoint_list_parser.add_argument("--limit", type=int, default=10, help="Maximum checkpoints to show")
    checkpoint_list_parser.add_argument("--phase", help="Filter by phase (optional)")
    checkpoint_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    checkpoint_list_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Checkpoint diff command
    checkpoint_diff_parser = subparsers.add_parser(
        "checkpoint-diff", help="Show vector differences from last checkpoint"
    )
    checkpoint_diff_parser.add_argument("--session-id", required=True, help="Session ID")
    checkpoint_diff_parser.add_argument("--threshold", type=float, default=0.15, help="Significance threshold")
    checkpoint_diff_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    checkpoint_diff_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Efficiency report command
    checkpoint_sign_parser = subparsers.add_parser(
        "checkpoint-sign", help="Sign checkpoint with AI identity (Phase 2 - Crypto)"
    )
    checkpoint_sign_parser.add_argument("--session-id", required=True, help="Session ID")
    checkpoint_sign_parser.add_argument(
        "--phase", choices=["PREFLIGHT", "CHECK", "ACT", "POSTFLIGHT"], required=True, help="Workflow phase"
    )
    checkpoint_sign_parser.add_argument("--round", type=int, required=True, help="Round number")
    checkpoint_sign_parser.add_argument("--ai-id", required=True, help="AI identity to sign with")
    checkpoint_sign_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    checkpoint_sign_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Checkpoint verify command
    checkpoint_verify_parser = subparsers.add_parser(
        "checkpoint-verify", help="Verify signed checkpoint (Phase 2 - Crypto)"
    )
    checkpoint_verify_parser.add_argument("--session-id", required=True, help="Session ID")
    checkpoint_verify_parser.add_argument(
        "--phase", choices=["PREFLIGHT", "CHECK", "ACT", "POSTFLIGHT"], required=True, help="Workflow phase"
    )
    checkpoint_verify_parser.add_argument("--round", type=int, required=True, help="Round number")
    checkpoint_verify_parser.add_argument("--ai-id", help="AI identity (uses embedded public key if omitted)")
    checkpoint_verify_parser.add_argument("--public-key", help="Public key hex (overrides AI ID)")
    checkpoint_verify_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    checkpoint_verify_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Checkpoint signatures command
    checkpoint_signatures_parser = subparsers.add_parser(
        "checkpoint-signatures", help="List all signed checkpoints (Phase 2 - Crypto)"
    )
    checkpoint_signatures_parser.add_argument("--session-id", help="Filter by session ID (optional)")
    checkpoint_signatures_parser.add_argument("--ai-id", help="AI identity (only needed if no local identities exist)")
    checkpoint_signatures_parser.add_argument(
        "--output", choices=["human", "json"], default="human", help="Output format"
    )
    checkpoint_signatures_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Handoff Reports Commands (Phase 1.6)

    # Handoff create command
    handoff_create_parser = subparsers.add_parser(
        "handoff-create", help="Create handoff report: epistemic (with CASCADE deltas) or planning (documentation-only)"
    )

    # AI-FIRST: Positional config file argument
    handoff_create_parser.add_argument(
        "config", nargs="?", help='JSON config file path or "-" for stdin (AI-first mode)'
    )

    # LEGACY: Flag-based arguments (backward compatible)
    handoff_create_parser.add_argument("--session-id", help="Session UUID (auto-derived from active transaction)")
    handoff_create_parser.add_argument(
        "--task-summary", help=format_help_text("What was accomplished (2-3 sentences)", required=True)
    )
    handoff_create_parser.add_argument("--summary", dest="task_summary", help="Alias for --task-summary")
    handoff_create_parser.add_argument("--key-findings", help=format_help_text("JSON array of findings", required=True))
    handoff_create_parser.add_argument("--findings", dest="key_findings", help="Alias for --key-findings")
    handoff_create_parser.add_argument("--remaining-unknowns", help=format_help_text("JSON array of unknowns"))
    handoff_create_parser.add_argument("--unknowns", dest="remaining_unknowns", help="Alias for --remaining-unknowns")
    handoff_create_parser.add_argument(
        "--next-session-context", help=format_help_text("Critical context for next session", required=True)
    )
    handoff_create_parser.add_argument("--artifacts", help=format_help_text("JSON array of files created"))
    handoff_create_parser.add_argument(
        "--planning-only",
        action="store_true",
        help="Create planning handoff (no CASCADE workflow required) instead of epistemic handoff",
    )
    handoff_create_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    handoff_create_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Handoff query command
    handoff_query_parser = subparsers.add_parser("handoff-query", help="Query handoff reports")
    handoff_query_parser.add_argument("--session-id", help="Specific session UUID")
    handoff_query_parser.add_argument("--ai-id", help="Filter by AI ID")
    handoff_query_parser.add_argument("--limit", type=int, default=5, help="Number of results (default: 5)")
    handoff_query_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    handoff_query_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Mistake Logging Commands (Learning from Failures)

    # Mistake log command
    mistake_log_parser = subparsers.add_parser(
        "mistake-log",
        help=(
            "Log an error YOU made + how to prevent it. Use when you "
            "introduced a bug, mis-applied a pattern, broke an assumption, "
            "or otherwise produced output that needed correction. Differs "
            "from deadend-log (an approach that didn't work) — mistakes "
            "are about your decision-making, dead-ends about the approach. "
            "The --prevention flag is the load-bearing field for future-you."
        ),
    )
    mistake_log_parser.add_argument("--project-id", help="Project UUID")
    mistake_log_parser.add_argument(
        "--session-id", required=False, help="Session UUID (auto-derived from active transaction)"
    )
    mistake_log_parser.add_argument(
        "--mistake", required=True, help="Short title — what was done wrong. Rendered as markdown."
    )
    mistake_log_parser.add_argument(
        "--why-wrong", required=True, help="Short explanation of why it was wrong. Rendered as markdown."
    )
    mistake_log_parser.add_argument("--cost-estimate", help='Estimated time/effort wasted (e.g., "2 hours")')
    mistake_log_parser.add_argument(
        "--root-cause-vector", help='Epistemic vector that caused the mistake (e.g., "KNOW", "CONTEXT")'
    )
    mistake_log_parser.add_argument(
        "--prevention", help="Short — how to prevent this mistake in the future. Rendered as markdown."
    )
    mistake_log_parser.add_argument(
        "--description",
        help="Optional rich markdown body — full account: trigger, signals you missed, recovery path, related findings/dead-ends. Rendered in extension and skill surfaces.",
    )
    mistake_log_parser.add_argument("--goal-id", help="Optional goal identifier this mistake relates to")
    mistake_log_parser.add_argument(
        "--scope",
        choices=["session", "project", "both"],
        help="Scope: session (ephemeral), project (persistent), or both (dual-log). Auto-inferred if omitted.",
    )
    _add_entity_flags(mistake_log_parser)
    _add_edge_flags(mistake_log_parser)
    mistake_log_parser.add_argument(
        "--source",
        action="append",
        dest="source_ids",
        help="Source ID (from source-add). Repeatable for multiple sources.",
    )
    _add_cite_flags(mistake_log_parser)
    mistake_log_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, local=kept off Cortex; the other practices on this machine can read it.",
    )
    mistake_log_parser.add_argument(
        "--epistemic-source",
        choices=list(EPISTEMIC_SOURCES),
        help="How this artifact was arrived at: intuition (training data + loaded context, no external retrieval since goal opened), search (external retrieval this session), mixed, or harvested (back-filled by /graph-harvest from existing material; never counted in calibration).",
    )
    mistake_log_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    mistake_log_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Project Tracking Commands (Multi-repo/multi-session)

    # Project init command (NEW: initialize Empirica in a new repo)
    project_init_parser = subparsers.add_parser(
        "project-init",
        help="Initialize Empirica in a new git repository (creates config files)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_PROJECT_TYPES_EPILOG,
    )
    project_init_parser.add_argument("--project-name", help="Project name (defaults to repo name)")
    project_init_parser.add_argument("--project-description", help="Project description")
    project_init_parser.add_argument(
        "--project-id", help="Link to existing workspace project ID (skip DB creation, reuse existing)"
    )
    project_init_parser.add_argument("--enable-beads", action="store_true", help="Enable BEADS by default")
    project_init_parser.add_argument(
        "--create-semantic-index", action="store_true", help="Create SEMANTIC_INDEX.yaml template"
    )
    project_init_parser.add_argument(
        "--type",
        type=_project_type_arg,
        metavar="TYPE",
        help="What the project is: one of the types listed below. Left unset, the project is stored as "
        "unclassified (set it later with project-update --type)",
    )
    project_init_parser.add_argument(
        "--domain",
        help="The project's domain: the name of a domain file (default, research, operations, consulting, marketing, "
        "docs, cybersec, remote-ops, or one of your own). A transaction that declares no domain starts from it. "
        "Text that describes the project goes in a tag",
    )
    project_init_parser.add_argument(
        "--classification", choices=["open", "internal", "restricted"], default="internal", help="Access classification"
    )
    project_init_parser.add_argument(
        "--evidence-profile",
        choices=["code", "prose", "web", "hybrid", "auto"],
        default="auto",
        help="Evidence profile for grounded calibration",
    )
    project_init_parser.add_argument("--languages", nargs="+", help="Programming languages")
    project_init_parser.add_argument("--tags", nargs="+", help="Project tags")
    project_init_parser.add_argument("--non-interactive", action="store_true", help="Skip interactive prompts")
    project_init_parser.add_argument("--force", action="store_true", help="Reinitialize if already initialized")
    project_init_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_init_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Project update command (update project.yaml fields after init)
    project_update_parser = subparsers.add_parser(
        "project-update",
        help="Update project.yaml fields (type, domain, contacts, edges, etc.)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_PROJECT_TYPES_EPILOG,
    )
    project_update_parser.add_argument(
        "--type",
        type=_project_type_arg,
        metavar="TYPE",
        help="What the project is: one of the types listed below. A second shape goes in a tag (--add-tag)",
    )
    project_update_parser.add_argument(
        "--domain",
        help="The project's domain: the name of a domain file (default, research, operations, consulting, marketing, "
        "docs, cybersec, remote-ops, or one of your own). A transaction that declares no domain starts from it. "
        "Text that describes the project goes in a tag",
    )
    project_update_parser.add_argument(
        "--classification", choices=["open", "internal", "restricted"], help="Access classification"
    )
    project_update_parser.add_argument("--status", choices=["active", "dormant", "archived"], help="Project status")
    project_update_parser.add_argument(
        "--evidence-profile",
        choices=["code", "prose", "web", "hybrid", "auto"],
        help="Evidence profile for grounded calibration",
    )
    project_update_parser.add_argument("--languages", nargs="+", help="Set programming languages")
    project_update_parser.add_argument("--tags", nargs="+", help="Set project tags (replaces all)")
    project_update_parser.add_argument("--add-tag", action="append", help="Add a tag (repeat the flag for several)")
    project_update_parser.add_argument(
        "--remove-tag", action="append", help="Remove a tag (repeat the flag for several)"
    )
    project_update_parser.add_argument("--add-contact", help="Add contact by ID")
    project_update_parser.add_argument("--roles", nargs="+", help="Roles for --add-contact (e.g., owner architect)")
    project_update_parser.add_argument("--remove-contact", help="Remove contact by ID")
    project_update_parser.add_argument("--add-edge", help="Add edge to entity (e.g., project/empirica-iris)")
    project_update_parser.add_argument("--relation", help="Relation type for --add-edge (default: related)")
    project_update_parser.add_argument("--remove-edge", help="Remove edge to entity")
    project_update_parser.add_argument(
        "--migrate", action="store_true", help="Upgrade v1.0 to v2.0 with auto-detected values"
    )
    project_update_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_update_parser.add_argument("--verbose", action="store_true", help="Show detailed info")

    # Project handoff command
    project_handoff_parser = subparsers.add_parser("project-handoff", help="Create project-level handoff report")
    project_handoff_parser.add_argument("--project-id", required=True, help="Project UUID")
    project_handoff_parser.add_argument("--summary", required=True, help="Project summary")
    project_handoff_parser.add_argument("--key-decisions", help="JSON array of key decisions")
    project_handoff_parser.add_argument("--patterns", help="JSON array of patterns discovered")
    project_handoff_parser.add_argument("--remaining-work", help="JSON array of remaining work")
    project_handoff_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_handoff_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Project list command
    project_list_parser = subparsers.add_parser("project-list", help="List all projects")
    project_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_list_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Project switch command
    project_switch_parser = subparsers.add_parser(
        "project-switch", help="Switch to a different project with clear context banner"
    )
    project_switch_parser.add_argument("project_identifier", help="Project name or UUID")
    project_switch_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_switch_parser.add_argument(
        "--claude-session-id", help="Claude Code conversation UUID (for instance isolation)"
    )

    # Project bootstrap command
    project_bootstrap_parser = subparsers.add_parser("project-bootstrap", help="Show epistemic breadcrumbs for project")
    project_bootstrap_parser.add_argument(
        "--project-id", required=False, help="Project UUID or name (auto-detected from git remote if omitted)"
    )
    project_bootstrap_parser.add_argument(
        "--session-id", required=False, help="Session UUID (auto-resolved from project if omitted)"
    )
    project_bootstrap_parser.add_argument(
        "--ai-id",
        required=False,
        help="AI identifier to load epistemic handoff for (e.g., empirica, cortex; derives from project basename if omitted)",
    )
    project_bootstrap_parser.add_argument(
        "--subject", help="Subject/workstream to filter by (auto-detected from directory if omitted)"
    )
    project_bootstrap_parser.add_argument(
        "--context-to-inject", action="store_true", help="Generate markdown context for AI prompt injection"
    )
    project_bootstrap_parser.add_argument("--task-description", help="Task description for context load balancing")
    project_bootstrap_parser.add_argument(
        "--epistemic-state",
        help='Epistemic vectors from PREFLIGHT as JSON string (e.g., \'{"uncertainty":0.8,"know":0.3}\')',
    )
    project_bootstrap_parser.add_argument(
        "--include-live-state", action="store_true", help="Include current epistemic vectors + git state"
    )
    # DEPRECATED: --fresh-assess removed (legacy). Use 'empirica assess-state' instead for canonical vector capture
    project_bootstrap_parser.add_argument(
        "--trigger",
        choices=["pre_compact", "post_compact", "manual"],
        help="Compact boundary trigger for session auto-resolution",
    )
    project_bootstrap_parser.add_argument(
        "--depth",
        choices=["minimal", "moderate", "full", "auto"],
        default="auto",
        help="Context depth. minimal: a few of each artifact type, without ids (about 9 KB as text on a large practice). moderate: up to 10 of each, without ids; the post-compact re-ground (about 13 KB). auto (default): up to 10 of each with ids and edges, what the session hooks read; after a compaction, depth follows drift. full: no caps, every open finding, unknown, dead end, mistake, assumption, decision and edge, plus the module dependency graph (megabytes on a large practice).",
    )
    project_bootstrap_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_bootstrap_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")
    project_bootstrap_parser.add_argument(
        "--global",
        dest="include_global",
        action="store_true",
        help="Include global cross-project learnings (requires --task-description)",
    )

    # V1.5 — Single-project register (atomic discover-one + cortex POST)
    project_register_parser = subparsers.add_parser(
        "project-register",
        help=(
            "Atomic single-project register: read .empirica/project.yaml at PATH, "
            "dual-write workspace.db (global_projects + entity_registry), upsert "
            "~/.empirica/registry.yaml, POST to cortex with the local project_id. "
            "One verb for the AI-as-CLI-user / copy-prompt UX "
            "(extension's Discover/Register surface)."
        ),
    )
    project_register_parser.add_argument(
        "path", nargs="?", default=".", help="Project root path (default: current directory)"
    )
    project_register_parser.add_argument(
        "--no-cortex",
        action="store_true",
        help="Stop after local writes (workspace.db + registry.yaml). Use offline-first or when cortex is down.",
    )
    project_register_parser.add_argument(
        "--skip-user-link", action="store_true", help="Skip the defensive user-project link after register."
    )
    project_register_parser.add_argument(
        "--force-metadata-update",
        action="store_true",
        help="Carry force_metadata_update:true so cortex refreshes name/repo_url on an existing row.",
    )
    project_register_parser.add_argument(
        "--confirm-near-name",
        action="store_true",
        help="Register a name Cortex refused as within two edits of one you hold (409 near_duplicate_name), on purpose.",
    )
    project_register_parser.add_argument(
        "--cortex-url", help="Override cortex URL (default: ~/.empirica/credentials.yaml)"
    )
    project_register_parser.add_argument(
        "--api-key", help="Override cortex API key (default: ~/.empirica/credentials.yaml)"
    )
    project_register_parser.add_argument(
        "--timeout", type=float, default=10.0, help="Cortex POST timeout in seconds (default: 10)"
    )
    project_register_parser.add_argument(
        "--reconcile",
        action="store_true",
        help=(
            "If the local project_id has diverged from cortex's canonical id, "
            "rekey EVERY local store (sessions/artifacts DBs, workspace.db, "
            "registry.yaml, project.yaml) to the cortex id. Without this, a "
            "divergence is only warned about. Run 'empirica project-embed' "
            "afterwards to re-embed this project under the new id (not 'rebuild "
            "--qdrant', which imports git notes and reverts the rekey)."
        ),
    )
    project_register_parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass the open-transaction guard on --reconcile (only if you know no live session depends on the old id).",
    )
    project_register_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Forgejo provisioning (operator / self-hosting power-user PUSH mode)
    forgejo_publish_parser = subparsers.add_parser(
        "forgejo-publish",
        help=(
            "Provision a managed Forgejo remote for a project (operator / "
            "self-hosting power-user tool, not an end-user default): POST "
            "cortex's forgejo-publish endpoint, write the access token 0600, add "
            "the 'forgejo' git remote, and push the cortex-supplied refspecs. "
            "This is the PUSH mode for projects with no existing remote — "
            "distinct from the managed pull-mirror path. Leaves 'origin' "
            "(repo_url) untouched."
        ),
    )
    forgejo_publish_parser.add_argument(
        "path", nargs="?", default=".", help="Project root path (default: current directory)"
    )
    forgejo_publish_parser.add_argument(
        "--rotate",
        action="store_true",
        help="Mint a fresh access token (revokes the prior) — also the way to re-push an already-published project.",
    )
    forgejo_publish_parser.add_argument("--description", help="Optional Forgejo repo description.")
    forgejo_publish_parser.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help=(
            "PREVIEW: resolve the project and credentials, name what would be provisioned, and stop "
            "before the mint. Creates nothing. Repo creation is irreversible, so this is how you review "
            "a run — and the only way to inspect this path without provisioning to find out."
        ),
    )
    forgejo_publish_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Workspace overview command
    workspace_overview_parser = subparsers.add_parser(
        "workspace-overview", help="Show epistemic health overview of all projects in workspace"
    )
    workspace_overview_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    workspace_overview_parser.add_argument(
        "--sort-by",
        choices=["activity", "knowledge", "uncertainty", "name"],
        default="activity",
        help="Sort projects by",
    )
    workspace_overview_parser.add_argument(
        "--filter", choices=["active", "inactive", "complete"], help="Filter projects by status"
    )
    workspace_overview_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Entity registry CLI surface (backs the Practice Model — see the
    # /practice-model skill).
    # Reads from ~/.empirica/workspace/workspace.db (entity_registry + entity_memberships).
    entity_list_parser = subparsers.add_parser(
        "entity-list",
        help=(
            "List entities from the workspace registry. Currently populated "
            "types: project, contact, organization, engagement, user. "
            "Default scope is active entities; use --status all to include "
            "inactive/archived."
        ),
    )
    entity_list_parser.add_argument(
        "--type", help="Filter by entity_type (project|contact|organization|engagement|user)"
    )
    entity_list_parser.add_argument(
        "--status",
        choices=["active", "inactive", "archived", "all"],
        default="active",
        help="Filter by status (default: active)",
    )
    entity_list_parser.add_argument("--limit", type=int, default=100, help="Max rows (default: 100)")
    entity_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    entity_create_parser = subparsers.add_parser(
        "entity-create",
        help=(
            "Idempotent mint of a contact, engagement, or organization into "
            "the workspace entity registry. Contacts dedupe by email first "
            "(strongest key) then deterministic slug ('c-<name>[-<company>]'); "
            "engagements/organizations dedupe by slug id ('e-'/'o-' prefix, or "
            "pass --id explicitly). Re-minting the same identity returns the "
            "existing entity_id with created=false — a verified no-op. Other "
            "entity types (project, user) are written by their owning pipelines."
        ),
    )
    entity_create_parser.add_argument(
        "--type",
        default="contact",
        choices=["contact", "engagement", "organization"],
        help="Entity type to mint (default: contact)",
    )
    entity_create_parser.add_argument("--name", required=True, help="Entity display name")
    entity_create_parser.add_argument(
        "--id",
        dest="id",
        help="Explicit entity_id (engagement/organization only; defaults to a '<prefix>-<name>' slug)",
    )
    entity_create_parser.add_argument("--email", help="Email (contact primary identity key for dedupe)")
    entity_create_parser.add_argument("--phone", help="Phone number (contact)")
    entity_create_parser.add_argument("--role", help="Role/title at their organization (contact)")
    entity_create_parser.add_argument("--company", help="Company/organization name (contact — folded into the slug)")
    entity_create_parser.add_argument("--description", help="Free-text context for the entity")
    entity_create_parser.add_argument("--metadata", help="Extra metadata as a JSON object string")
    entity_create_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    entity_create_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    entity_show_parser = subparsers.add_parser(
        "entity-show",
        help=(
            "Show one entity's full record plus membership edges (incoming "
            "and outgoing). Pass entity as 'type:id' or split via --type "
            "+ --id. The id can be a full value or unambiguous prefix "
            "(≥4 chars)."
        ),
    )
    entity_show_parser.add_argument("entity", nargs="?", help='Entity reference as "type:id" (or use --type + --id)')
    entity_show_parser.add_argument("--type", dest="entity_type", help="Entity type (alternative to positional)")
    entity_show_parser.add_argument("--id", dest="entity_id", help="Entity id (alternative to positional)")
    entity_show_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    entity_walk_parser = subparsers.add_parser(
        "entity-walk",
        help=(
            "BFS the membership graph from a starting entity, following "
            "edges in both directions (member_of + members). Pass the "
            "start node as 'type:id'. Default depth is 2; increase with "
            "--depth. Cycles are detected and skipped."
        ),
    )
    entity_walk_parser.add_argument("entity", nargs="?", help='Start entity as "type:id" (or use --type + --id)')
    entity_walk_parser.add_argument("--type", dest="entity_type", help="Entity type (alternative to positional)")
    entity_walk_parser.add_argument("--id", dest="entity_id", help="Entity id (alternative to positional)")
    entity_walk_parser.add_argument("--depth", type=int, default=2, help="Max traversal depth (default: 2)")
    entity_walk_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    entity_delete_parser = subparsers.add_parser(
        "entity-delete",
        help=(
            "Delete an entity. Default is a reversible soft-archive "
            "(status='archived' + close memberships); --hard does an irreversible "
            "dependent-order cascade and requires --confirm. Pass as 'type:id'."
        ),
    )
    entity_delete_parser.add_argument("entity", nargs="?", help='Entity as "type:id" (or use --type + --id)')
    entity_delete_parser.add_argument("--type", dest="entity_type", help="Entity type (alternative to positional)")
    entity_delete_parser.add_argument("--id", dest="entity_id", help="Entity id (alternative to positional)")
    entity_delete_parser.add_argument(
        "--hard", action="store_true", help="Irreversible dependent-order cascade delete (requires --confirm)"
    )
    entity_delete_parser.add_argument("--confirm", action="store_true", help="Confirm an irreversible --hard delete")
    # The project-delete refusal names `force` as the way through, and the
    # handler reads `args.force` — but nothing put it on the parser, so
    # `getattr(args, "force", False)` was permanently False and the escape the
    # error message advertised could not be taken from the CLI at all. A deny
    # whose stated remedy is unreachable is worse than one with no remedy: it
    # reads as operator error rather than a missing flag.
    entity_delete_parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Project deletes only: proceed despite remaining references or an unreachable "
            "backend. The residue (orphaned Qdrant collections, dangling rows) becomes yours; "
            "the refusal names exactly what you are overriding."
        ),
    )
    entity_delete_parser.add_argument("--dry-run", action="store_true", help="Preview the effect without mutating")
    entity_delete_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # --- engagement substrate CLI (rides the entities-mint path; operational) ---

    engagement_list_parser = subparsers.add_parser(
        "engagement-list",
        help="List engagements (active-by-default) filtered by --domain / --lifecycle / --org; "
        "--include-closed for terminal ones.",
    )
    engagement_list_parser.add_argument("--domain", help="Filter by domain")
    engagement_list_parser.add_argument(
        "--lifecycle",
        help="Filter by lifecycle_state (planned|open|in_progress|blocked|closed), or 'all' for the full set",
    )
    engagement_list_parser.add_argument("--org", help="Scope to an organization's tickets (role='ticket_of')")
    engagement_list_parser.add_argument(
        "--include-closed",
        action="store_true",
        help="Legacy sugar — add terminal (closed) engagements back. Default: active-only "
        "(open|in_progress|blocked); pre-active 'planned' stays out unless requested or --lifecycle all. "
        "Ignored when --lifecycle is given.",
    )
    engagement_list_parser.add_argument("--limit", type=int, default=100, help="Max rows (default: 100)")
    engagement_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    engagement_list_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    engagement_show_parser = subparsers.add_parser(
        "engagement-show",
        help="Show one engagement's record + its membership edges.",
    )
    engagement_show_parser.add_argument("engagement_id", help="Engagement id (full value or unambiguous prefix)")
    engagement_show_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    engagement_show_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    entity_search_parser = subparsers.add_parser(
        "entity-search",
        help=(
            "Text-search entities by display_name + description (case-"
            "insensitive LIKE). For semantic search across artifacts, use "
            "project-search or workspace-search instead."
        ),
    )
    entity_search_parser.add_argument("query", help='Search query (e.g. "MastersOfDirt")')
    entity_search_parser.add_argument("--type", help="Optional entity_type filter")
    entity_search_parser.add_argument(
        "--semantic",
        action="store_true",
        help="Semantic vector search over entity-row points (§6.2) instead of SQL LIKE",
    )
    entity_search_parser.add_argument(
        "--status",
        choices=["active", "inactive", "archived", "all"],
        default="active",
        help="Filter by status (default: active)",
    )
    entity_search_parser.add_argument("--limit", type=int, default=50, help="Max results (default: 50)")
    entity_search_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    entity_reindex_parser = subparsers.add_parser(
        "entity-reindex",
        help=(
            "Backfill: embed every entity_registry row as a searchable "
            "workspace_index point (ERM §6.2 point_kind='entity'). Idempotent "
            "(stable ids → upsert). Run once after upgrading, or to reindex."
        ),
    )
    entity_reindex_parser.add_argument("--type", help="Optional entity_type filter (contact, organization, engagement)")
    entity_reindex_parser.add_argument("--dry-run", action="store_true", help="Count rows without embedding")
    entity_reindex_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    entity_link_parser = subparsers.add_parser(
        "entity-link",
        help=(
            "Write (or soft-close) a typed membership edge between two "
            "entities: '<member> is <role> of <group>'. The write peer to "
            "entity-show/-walk's read path. Both refs are 'type:id'. "
            "Idempotent on the edge — re-linking updates role/notes and "
            "re-activates a soft-closed edge. Edges are never deleted; "
            "--close soft-closes (stamps left_at) so history stays auditable. "
            "Example: entity-link engagement:e-cowork-recovery "
            "organization:o-nle --role ticket_of"
        ),
    )
    entity_link_parser.add_argument("member", help="Member entity as 'type:id' (e.g. engagement:e-x)")
    entity_link_parser.add_argument("group", help="Group entity as 'type:id' (e.g. organization:o-y)")
    entity_link_parser.add_argument("--role", help="Relation verb for the edge (e.g. ticket_of, member, serves)")
    entity_link_parser.add_argument("--notes", help="Optional free-text note on the edge")
    entity_link_parser.add_argument(
        "--close", action="store_true", help="Soft-close the edge (stamp left_at) instead of writing it"
    )
    entity_link_parser.add_argument(
        "--primary",
        action="store_true",
        help="Mark this edge as the member's primary membership for group_type, clearing is_primary on "
        "its other active same-group_type memberships. Not applicable to contact->organization edges "
        "(those allow at most one active membership by construction — use --move instead).",
    )
    entity_link_parser.add_argument(
        "--move",
        action="store_true",
        help="For contact->organization edges only: a contact belongs to exactly one org, so linking to "
        "a new org while one is already active is rejected UNLESS --move is passed, which soft-closes "
        "the prior org edge first (the contact moves to the new org). Use for real org changes, not to "
        "record a second affiliation — record that as metadata instead.",
    )
    entity_link_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    entity_link_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # Workspace map command
    workspace_map_parser = subparsers.add_parser(
        "workspace-map", help="Discover git repositories in parent directory and show epistemic health"
    )
    workspace_map_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    workspace_map_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Workspace init command - EPISTEMIC INITIALIZATION
    workspace_init_parser = subparsers.add_parser(
        "workspace-init", help="Initialize workspace with epistemic self-awareness (uses CASCADE workflow)"
    )
    workspace_init_parser.add_argument("--path", type=str, help="Workspace path (defaults to current directory)")
    workspace_init_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    workspace_init_parser.add_argument(
        "--non-interactive", action="store_true", help="Skip user questions, use defaults"
    )
    workspace_init_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Workspace list command - show projects with types and tags
    workspace_list_parser = subparsers.add_parser(
        "workspace-list", help="List projects with types, tags, and hierarchical relationships"
    )
    workspace_list_parser.add_argument(
        "--type",
        choices=list(accepted_types()),
        help="Filter by project type",
    )
    workspace_list_parser.add_argument("--tags", help="Filter by tags (comma-separated, matches any)")
    workspace_list_parser.add_argument("--parent", help="Show only children of this project ID")
    workspace_list_parser.add_argument("--tree", action="store_true", help="Show hierarchical tree view")
    workspace_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    workspace_list_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Workspace backfill entities — populate entity_registry for existing global_projects
    workspace_backfill_entities_parser = subparsers.add_parser(
        "workspace-backfill-entities",
        help=(
            "Backfill workspace.db.entity_registry with entity_type=project rows "
            "for every existing global_projects row. Closes the gap where projects "
            "registered before the dual-write path don't appear in the Practice "
            "Model surface (extension dashboard, entity-list/-show/-walk). "
            "Idempotent."
        ),
    )
    workspace_backfill_entities_parser.add_argument(
        "--dry-run", action="store_true", help="Preview what would change without writing"
    )
    workspace_backfill_entities_parser.add_argument(
        "--output", choices=["human", "json"], default="human", help="Output format"
    )
    workspace_backfill_entities_parser.add_argument(
        "--verbose", action="store_true", help="Show detailed operation info"
    )

    # Ecosystem check command - analyze cross-project dependencies and impact
    ecosystem_check_parser = subparsers.add_parser(
        "ecosystem-check", help="Analyze ecosystem dependencies, impact, and health from ecosystem.yaml"
    )
    ecosystem_check_parser.add_argument("--file", help="File or module path to check impact for")
    ecosystem_check_parser.add_argument("--project", help="Project name to check downstream/upstream")
    ecosystem_check_parser.add_argument(
        "--role", help="Filter projects by role (core, extension, ecosystem-tool, etc.)"
    )
    ecosystem_check_parser.add_argument("--tag", help="Filter projects by tag")
    ecosystem_check_parser.add_argument("--validate", action="store_true", help="Validate manifest integrity")
    ecosystem_check_parser.add_argument("--manifest", help="Path to ecosystem.yaml (auto-detected if not specified)")
    ecosystem_check_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    ecosystem_check_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Engagement focus command — set active engagement for auto-linking
    engagement_focus_parser = subparsers.add_parser(
        "engagement-focus", help="Set active engagement for current transaction (auto-links all artifacts)"
    )
    engagement_focus_parser.add_argument("engagement_id", nargs="?", help="Engagement UUID or name")
    engagement_focus_parser.add_argument("--clear", action="store_true", help="Clear active engagement")
    engagement_focus_parser.add_argument("--output", choices=["json", "default"], default="json", help="Output format")

    # Workspace search command — cross-project entity-navigable semantic search
    workspace_search_parser = subparsers.add_parser(
        "workspace-search", help="Search across all projects by entity or semantic query"
    )
    workspace_search_parser.add_argument("--entity", help="Entity filter: TYPE/ID (e.g., contact/david, org/acme)")
    workspace_search_parser.add_argument("--task", help="Semantic search query")
    workspace_search_parser.add_argument("--project-id", help="Restrict to specific project")
    workspace_search_parser.add_argument("--limit", type=int, default=20, help="Maximum results")
    workspace_search_parser.add_argument("--output", choices=["json", "human"], default="json", help="Output format")

    # Project semantic search command (Qdrant-backed)
    project_search_parser = subparsers.add_parser(
        "project-search", help="Semantic search for relevant docs/memory by task description"
    )
    project_search_parser.add_argument(
        "--project-id",
        help=(
            "Project UUID or name (default: resolved from the active project, "
            "like every other verb). It was required=True, which made the "
            "`project-search --task ... --global` line printed in the "
            "dispatch-agent skill unrunnable as written."
        ),
    )
    project_search_parser.add_argument("--task", required=True, help="Task description to search for")
    project_search_parser.add_argument(
        "--include-resolved",
        action="store_true",
        help=(
            "Also return findings and unknowns that were resolved, superseded or "
            "retracted. They are left out by default: a retracted finding used to "
            "rank above its own correction. Use this to read history."
        ),
    )
    project_search_parser.add_argument(
        "--type",
        choices=[
            "focused",
            "all",
            "intelligence",
            "docs",
            "memory",
            "eidetic",
            "episodic",
            "assumptions",
            "decisions",
            "goals",
            "code",
        ],
        default="focused",
        help="Result type: focused (docs+memory+eidetic+episodic — this project's own knowledge), "
        "all (alias of focused, backward compat), intelligence (goals+decisions+assumptions), "
        "code (module signatures, which the other types leave out), or a single collection",
    )
    project_search_parser.add_argument("--limit", type=int, default=5, help="Number of results to return (default: 5)")
    project_search_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_search_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")
    project_search_parser.add_argument(
        "--global",
        dest="global_search",
        action="store_true",
        help="Also search the global-learnings pool + other LOCAL projects (semantic, this machine). "
        "Cross-practice/mesh search is the Cortex MCP tool `investigate`.",
    )

    # Project embed (build vectors) command
    project_embed_parser = subparsers.add_parser(
        "project-embed", help="Embed project docs & memory into Qdrant for semantic search"
    )
    project_embed_parser.add_argument(
        "--project-id",
        help=(
            "Project UUID (default: resolved from the active project, like every "
            "other verb). It was required=True, which made the command that "
            "generate_semantic_index.py prints as its final line impossible to run "
            "as printed — a second step left to operator memory AND unrunnable."
        ),
    )
    project_embed_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    project_embed_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")
    project_embed_parser.add_argument(
        "--global",
        dest="global_sync",
        action="store_true",
        help="Sync high-impact items to global learnings collection",
    )
    project_embed_parser.add_argument(
        "--min-impact", type=float, default=0.7, help="Minimum impact for global sync (default: 0.7)"
    )
    project_embed_parser.add_argument(
        "--purge-global",
        dest="purge_global",
        action="store_true",
        help=(
            "With --global: delete from global_learnings the points this project's local-tier, resolved or retracted "
            "artifacts left there. Without it the leftover is only counted."
        ),
    )

    # Code embed (AST-based API surface extraction)
    code_embed_parser = subparsers.add_parser(
        "code-embed", help="Extract and embed Python API surfaces into Qdrant for semantic search"
    )
    code_embed_parser.add_argument("--project-id", required=True, help="Project UUID")
    code_embed_parser.add_argument(
        "--path", default=None, help="Root directory to scan (default: project root from DB, or cwd)"
    )
    code_embed_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Documentation completeness check
    doc_check_parser = subparsers.add_parser("doc-check", help="Compute documentation completeness and suggest updates")
    doc_check_parser.add_argument("--project-id", required=True, help="Project UUID")
    doc_check_parser.add_argument("--session-id", help="Optional session UUID for context")
    doc_check_parser.add_argument("--goal-id", help="Optional goal UUID for context")
    doc_check_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    doc_check_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # NOTE: skill-suggest and skill-fetch are implemented in skill_commands.py

    # Finding log command
    finding_log_parser = subparsers.add_parser(
        "finding-log",
        help=(
            "Log a discovery — something concrete you NOW know that wasn't "
            "obvious before. Use for: facts surfaced from a read/grep, "
            "patterns observed in the codebase, verified assumptions, "
            "resolved unknowns, behaviors confirmed by experiment. The "
            "core building block of the project knowledge graph. "
            "--impact 0.0-1.0 weights how much it matters. Pair with "
            "--source <id> when the finding came from external material."
        ),
    )
    finding_log_parser.add_argument("config", nargs="?", help="JSON config file or - for stdin (AI-first mode)")
    finding_log_parser.add_argument("--project-id", required=False, help="Project UUID")
    finding_log_parser.add_argument("--session-id", required=False, help="Session UUID")
    finding_log_parser.add_argument(
        "--finding",
        required=False,
        help="Short title — what was learned/discovered. Rendered as markdown; use --description for rich body if the title alone is too dense.",
    )
    finding_log_parser.add_argument(
        "--description",
        help="Optional rich markdown body — rendered in the extension and skill surfaces. Use sections, lists, code blocks, tables, links for nuance that doesn't fit the short --finding title.",
    )
    finding_log_parser.add_argument("--goal-id", help="Optional goal UUID")
    finding_log_parser.add_argument("--task-id", help="Optional task UUID")
    finding_log_parser.add_argument(
        "--subject", help="Subject/workstream identifier (auto-detected from directory if omitted)"
    )
    finding_log_parser.add_argument(
        "--impact",
        type=float,
        help="Impact score 0.0-1.0 (importance of this finding, auto-derived from CASCADE if omitted)",
    )
    finding_log_parser.add_argument(
        "--scope",
        choices=["session", "project", "both"],
        help="Scope: session (ephemeral), project (persistent), or both (dual-log). Auto-inferred if omitted.",
    )
    finding_log_parser.add_argument(
        "--source",
        action="append",
        dest="source_ids",
        help="Source ID (from source-add). Repeatable for multiple sources.",
    )
    _add_cite_flags(finding_log_parser)
    _add_entity_flags(finding_log_parser)
    _add_edge_flags(finding_log_parser)
    finding_log_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, local=kept off Cortex; the other practices on this machine can read it.",
    )
    finding_log_parser.add_argument(
        "--epistemic-source",
        choices=list(EPISTEMIC_SOURCES),
        help="How this artifact was arrived at: intuition (training data + loaded context, no external retrieval since goal opened), search (external retrieval this session), mixed, or harvested (back-filled by /graph-harvest from existing material; never counted in calibration).",
    )
    finding_log_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    finding_log_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Note command — fast scratchpad / note-to-self
    note_parser = subparsers.add_parser(
        "note",
        help=(
            "Jot a quick note-to-self while in flow — a scratchpad for things "
            "to check on after the current work. Faster + lower-friction than a "
            "full finding/decision: pure metadata, NOT shared, NOT embedded. "
            "Notes are transaction-scoped and surface at POSTFLIGHT for triage "
            "(promote to an artifact/goal, or discard). They survive context "
            "compaction. Use --list to review, --clear to mark triaged."
        ),
    )
    note_parser.add_argument("text", nargs="?", help="The note text (positional, the common case)")
    note_parser.add_argument("--text", dest="text_flag", help="The note text (flag form, for MCP/scripts)")
    note_parser.add_argument("--tag", help="Optional free-form tag (suggested: followup | doubt | idea)")
    note_parser.add_argument(
        "--list", action="store_true", help="List untriaged notes for the current transaction/session"
    )
    note_parser.add_argument(
        "--clear", action="store_true", help="Mark the current transaction/session notes as triaged"
    )
    note_parser.add_argument("--session-id", required=False, help="Session UUID")
    note_parser.add_argument("--project-id", required=False, help="Project UUID")
    note_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Unknown log command
    unknown_log_parser = subparsers.add_parser(
        "unknown-log",
        help=(
            "Log an open question — something you'd need to know before "
            "acting confidently, but don't yet. Use when investigation "
            "surfaces a gap (file not read yet, behavior unclear, decision "
            "pending input). The Sentinel CHECK gate reads open unknowns "
            "as a signal you may still be noetic. Close with "
            "`unknown-resolve` once answered (ideally with a finding link)."
        ),
    )
    unknown_log_parser.add_argument("config", nargs="?", help="JSON config file or - for stdin (AI-first mode)")
    unknown_log_parser.add_argument("--project-id", required=False, help="Project UUID")
    unknown_log_parser.add_argument("--session-id", required=False, help="Session UUID")
    unknown_log_parser.add_argument(
        "--unknown",
        required=False,
        help="Short title — what is unclear/unknown. Rendered as markdown; use --description for rich body when the question has context.",
    )
    unknown_log_parser.add_argument(
        "--description",
        help="Optional rich markdown body — context behind the question, what you tried, what would resolve it. Rendered in extension and skill surfaces.",
    )
    unknown_log_parser.add_argument("--goal-id", help="Optional goal UUID")
    unknown_log_parser.add_argument(
        "--due",
        help="When this should come back up: a date YYYY-MM-DD, an offset +7d / +2w, or after:<release tag>. Listed under Due at bootstrap and session start once the date has come or the tag exists, until it is done, snoozed (update-artifacts due_at) or dropped",
    )
    unknown_log_parser.add_argument("--task-id", help="Optional task UUID")
    unknown_log_parser.add_argument(
        "--subject", help="Subject/workstream identifier (auto-detected from directory if omitted)"
    )
    unknown_log_parser.add_argument(
        "--impact",
        type=float,
        help="Impact score 0.0-1.0 (importance of this unknown, auto-derived from CASCADE if omitted)",
    )
    unknown_log_parser.add_argument(
        "--scope",
        choices=["session", "project", "both"],
        help="Scope: session (ephemeral), project (persistent), or both (dual-log). Auto-inferred if omitted.",
    )
    unknown_log_parser.add_argument(
        "--source",
        action="append",
        dest="source_ids",
        help="Source ID (from source-add). Repeatable for multiple sources.",
    )
    _add_cite_flags(unknown_log_parser)
    _add_entity_flags(unknown_log_parser)
    _add_edge_flags(unknown_log_parser)
    unknown_log_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, local=kept off Cortex; the other practices on this machine can read it.",
    )
    unknown_log_parser.add_argument(
        "--epistemic-source",
        choices=list(EPISTEMIC_SOURCES),
        help="How this artifact was arrived at: intuition (training data + loaded context, no external retrieval since goal opened), search (external retrieval this session), mixed, or harvested (back-filled by /graph-harvest from existing material; never counted in calibration).",
    )
    unknown_log_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    unknown_log_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Unknown resolve command
    unknown_resolve_parser = subparsers.add_parser(
        "unknown-resolve",
        help=(
            "Close an open unknown — pass the answer as --resolved-by and "
            "optionally link the finding that answered it via --finding. "
            "Run before POSTFLIGHT to drop the CHECK-gate weight of stale "
            "questions and surface the resolution as evidence for the "
            "next transaction's grounded calibration."
        ),
    )
    unknown_resolve_parser.add_argument("--unknown-id", required=True, help="Unknown UUID")
    # `--resolution` accepted as an alias: every sibling resolve verb calls this
    # field "resolution" (finding-resolve --resolution, resolve-artifacts'
    # `resolution` key), so guessing it here is the NATURAL first attempt — and
    # the failure mode was a bare usage dump. Measured cost on a win32 install:
    # a corrupted artifact, because the retry under time pressure hand-quoted
    # prose containing backticks and bash executed them (issues.md #3). The
    # ergonomic gap and the corruption are one incident: friction at the right
    # spelling is what pushes people into fragile quoting.
    unknown_resolve_parser.add_argument(
        "--resolved-by", "--resolution", dest="resolved_by", required=True, help="How was this unknown resolved?"
    )
    unknown_resolve_parser.add_argument(
        "--finding", dest="resolution_finding_id", help="Finding ID that answered this unknown (provenance link)"
    )
    unknown_resolve_parser.add_argument(
        "--output", choices=["human", "json"], default="json", help="Output format (default: json)"
    )
    unknown_resolve_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Finding resolve command (#307 — the prune primitive)
    finding_resolve_parser = subparsers.add_parser(
        "finding-resolve",
        help=(
            "Resolve/supersede a finding — kept for history, dropped from live "
            "retrieval (PREFLIGHT/CHECK relevant_findings). Findings are the fruit "
            "that must be pluckable: recency-decay only knows 'old', never "
            "'superseded'. Run to stop a stale/superseded finding resurfacing."
        ),
    )
    finding_resolve_parser.add_argument("finding_id", help="Finding UUID (full or 8+ char prefix)")
    finding_resolve_parser.add_argument(
        "--resolution", required=True, help="Why resolved, in your own words (the account)"
    )
    finding_resolve_parser.add_argument(
        "--kind",
        dest="resolution_kind",
        choices=list(RESOLUTION_KINDS),
        help=(
            "WHY, in the closed vocabulary — the queryable half of --resolution. "
            + "; ".join(f"{k}: {v}" for k, v in RESOLUTION_KIND_HELP.items())
            + ". Reach for 'retracted' when the claim was wrong rather than merely "
            "old: a practice that only ever records 'stale' cannot tell its own "
            "ageing from its own errors."
        ),
    )
    finding_resolve_parser.add_argument(
        "--superseded-by",
        dest="superseded_by",
        help="Finding ID that replaced it (superseded finding → its replacement)",
    )
    finding_resolve_parser.add_argument(
        "--output", choices=["human", "json"], default="json", help="Output format (default: json)"
    )
    finding_resolve_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Falsifier list command (FALSIFIER_SPEC Phase 1). Registration and
    # adjudication ride PREFLIGHT/CHECK/POSTFLIGHT under `falsifiers`; this is
    # the only verb, and it only reads.
    falsifier_list_parser = subparsers.add_parser(
        "falsifier-list",
        help=(
            "List the practice's falsifiers: observations registered at PREFLIGHT or "
            "CHECK that would refute a belief. Open ones by default; --state tripped|"
            "survived|expired|all. Always prints counts by state."
        ),
    )
    falsifier_list_parser.add_argument("--project-id", required=False, help="Project UUID (default: active)")
    falsifier_list_parser.add_argument(
        "--state",
        choices=["registered", "tripped", "survived", "expired", "all"],
        default="registered",
        help="Which falsifiers to list (default: registered, i.e. open)",
    )
    falsifier_list_parser.add_argument("--limit", type=int, default=50, help="Max rows (default 50)")
    falsifier_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Unknown list command
    unknown_list_parser = subparsers.add_parser(
        "unknown-list",
        help=(
            "List open project unknowns (default) or resolved ones with "
            "--resolved. Useful at PREFLIGHT to surface stale questions "
            "that should be cleaned up, or between transactions to triage "
            "what still needs investigation. For cross-project unknowns, "
            'use `project-search --task "..." --global`.'
        ),
    )
    unknown_list_parser.add_argument("--project-id", required=False, help="Project UUID")
    unknown_list_parser.add_argument("--session-id", required=False, help="Session UUID (to derive project)")
    unknown_list_parser.add_argument("--resolved", action="store_true", help="Show resolved unknowns instead of open")
    unknown_list_parser.add_argument("--all", action="store_true", dest="show_all", help="Show both open and resolved")
    unknown_list_parser.add_argument(
        "--all-projects",
        action="store_true",
        help="Cross-project view (gardening): list unknowns across ALL project_ids, not just the "
        "active project. Adds a project column. Surfaces unknowns stranded under divergent project_ids.",
    )
    unknown_list_parser.add_argument("--subject", help="Filter by subject/workstream")
    unknown_list_parser.add_argument("--limit", type=int, default=30, help="Max unknowns to show (default: 30)")
    unknown_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    unknown_list_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Dead end log command
    deadend_log_parser = subparsers.add_parser(
        "deadend-log",
        help=(
            "Log an approach that didn't work. Use when you tried "
            "something and the result rules out a path (lib X doesn't "
            "support Y, refactor strategy hit a wall, fix attempt made "
            "things worse). Differs from mistake-log (an error you made) "
            "— dead-ends are about the approach. CHECK reads dead-ends "
            "as evidence of search effort. --why-failed is load-bearing."
        ),
    )
    deadend_log_parser.add_argument("config", nargs="?", help="JSON config file or - for stdin (AI-first mode)")
    deadend_log_parser.add_argument("--project-id", required=False, help="Project UUID")
    deadend_log_parser.add_argument("--session-id", required=False, help="Session UUID")
    deadend_log_parser.add_argument(
        "--approach",
        required=False,
        help="Short title — what approach was tried. Rendered as markdown; use --description for the full story.",
    )
    deadend_log_parser.add_argument(
        "--why-failed", required=False, help="Short title — why it failed. Rendered as markdown."
    )
    deadend_log_parser.add_argument(
        "--description",
        help="Optional rich markdown body — full account: what you expected, what happened, signals you noticed, what alternative might work. Rendered in extension and skill surfaces.",
    )
    deadend_log_parser.add_argument("--goal-id", help="Optional goal UUID")
    deadend_log_parser.add_argument("--task-id", help="Optional task UUID")
    deadend_log_parser.add_argument(
        "--subject", help="Subject/workstream identifier (auto-detected from directory if omitted)"
    )
    deadend_log_parser.add_argument(
        "--impact",
        type=float,
        help="Impact score 0.0-1.0 (importance of this dead end, auto-derived from CASCADE if omitted)",
    )
    deadend_log_parser.add_argument(
        "--scope",
        choices=["session", "project", "both"],
        help="Scope: session (ephemeral), project (persistent), or both (dual-log). Auto-inferred if omitted.",
    )
    deadend_log_parser.add_argument(
        "--source",
        action="append",
        dest="source_ids",
        help="Source ID (from source-add). Repeatable for multiple sources.",
    )
    _add_cite_flags(deadend_log_parser)
    _add_entity_flags(deadend_log_parser)
    _add_edge_flags(deadend_log_parser)
    deadend_log_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, local=kept off Cortex; the other practices on this machine can read it.",
    )
    deadend_log_parser.add_argument(
        "--epistemic-source",
        choices=list(EPISTEMIC_SOURCES),
        help="How this artifact was arrived at: intuition (training data + loaded context, no external retrieval since goal opened), search (external retrieval this session), mixed, or harvested (back-filled by /graph-harvest from existing material; never counted in calibration).",
    )
    deadend_log_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    deadend_log_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Assumption log command
    assumption_log_parser = subparsers.add_parser(
        "assumption-log",
        help=(
            "Log a belief you're acting on without verification. Use when "
            'proceeding requires taking something for granted (e.g. "Redis '
            'is available", "the spec is current"). Differs from '
            "finding-log (verified fact) — assumptions are explicitly "
            "unverified, with a --confidence 0.0-1.0 stating how much you "
            "trust them. Convert to finding-log once verified, or "
            "decision-log if you decide to act despite the uncertainty."
        ),
    )
    assumption_log_parser.add_argument("config", nargs="?", help="JSON config file or - for stdin (AI-first mode)")
    assumption_log_parser.add_argument("--project-id", required=False, help="Project UUID")
    assumption_log_parser.add_argument("--session-id", required=False, help="Session UUID")
    assumption_log_parser.add_argument(
        "--assumption",
        required=False,
        help="Short title — the assumption being made. Rendered as markdown; use --description to record the basis for the confidence.",
    )
    assumption_log_parser.add_argument(
        "--description",
        help="Optional rich markdown body — what would verify or falsify the assumption, why you're leaning toward the stated confidence, how brittle it is. Rendered in extension and skill surfaces.",
    )
    assumption_log_parser.add_argument(
        "--confidence", type=float, default=0.5, help="Confidence in this assumption (0.0-1.0)"
    )
    assumption_log_parser.add_argument("--domain", help="Domain scope (e.g., security, architecture)")
    assumption_log_parser.add_argument(
        "--due",
        help="When this should come back up: a date YYYY-MM-DD, an offset +7d / +2w, or after:<release tag>. Listed under Due at bootstrap and session start once the date has come or the tag exists, until it is done, snoozed (update-artifacts due_at) or dropped",
    )
    assumption_log_parser.add_argument("--goal-id", help="Optional goal UUID")
    _add_entity_flags(assumption_log_parser)
    _add_edge_flags(assumption_log_parser)
    assumption_log_parser.add_argument(
        "--source",
        action="append",
        dest="source_ids",
        help="Source ID (from source-add). Repeatable for multiple sources.",
    )
    _add_cite_flags(assumption_log_parser)
    assumption_log_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, local=kept off Cortex; the other practices on this machine can read it.",
    )
    assumption_log_parser.add_argument(
        "--epistemic-source",
        choices=list(EPISTEMIC_SOURCES),
        help="How this artifact was arrived at: intuition (training data + loaded context, no external retrieval since goal opened), search (external retrieval this session), mixed, or harvested (back-filled by /graph-harvest from existing material; never counted in calibration).",
    )
    assumption_log_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Decision log command
    decision_log_parser = subparsers.add_parser(
        "decision-log",
        help=(
            "Log a deliberate choice between alternatives. Use at every "
            "fork: which library, which approach, which trade-off, even "
            '"keep the current behavior" when it was reconsidered. '
            "--rationale explains the WHY, --alternatives lists what was "
            "rejected, --reversibility flags how easily it can be undone "
            "(exploratory / committal / forced). Link supporting findings "
            'via --evidence <id>. The audit trail for "why is the code '
            'this way?" questions.'
        ),
    )
    decision_log_parser.add_argument("config", nargs="?", help="JSON config file or - for stdin (AI-first mode)")
    decision_log_parser.add_argument("--project-id", required=False, help="Project UUID")
    decision_log_parser.add_argument("--session-id", required=False, help="Session UUID")
    decision_log_parser.add_argument(
        "--choice",
        required=False,
        help="Short title — the choice made. Rendered as markdown; use --description for the full deliberation.",
    )
    decision_log_parser.add_argument(
        "--alternatives", required=False, help="Alternatives considered (comma-separated or JSON array)"
    )
    decision_log_parser.add_argument(
        "--rationale",
        required=False,
        help="Short rationale — why this choice was made. Rendered as markdown; use --description for extended reasoning.",
    )
    decision_log_parser.add_argument(
        "--description",
        help="Optional rich markdown body — extended reasoning, trade-offs table, what would change this decision, related findings. Rendered in extension and skill surfaces.",
    )
    decision_log_parser.add_argument(
        "--confidence", type=float, default=0.7, help="Confidence in this decision (0.0-1.0)"
    )
    decision_log_parser.add_argument(
        "--reversibility",
        choices=["exploratory", "committal", "forced"],
        default="exploratory",
        help="How reversible is this decision?",
    )
    decision_log_parser.add_argument("--domain", help="Domain scope (e.g., security, architecture)")
    decision_log_parser.add_argument("--goal-id", help="Optional goal UUID")
    decision_log_parser.add_argument(
        "--evidence",
        action="append",
        dest="evidence_refs",
        help="Finding ID as evidence for this decision. Repeatable for multiple findings.",
    )
    decision_log_parser.add_argument(
        "--source",
        action="append",
        dest="source_ids",
        help="Source ID (from source-add) for external citations. Repeatable.",
    )
    _add_cite_flags(decision_log_parser)
    _add_entity_flags(decision_log_parser)
    _add_edge_flags(decision_log_parser, include_evidence_from=True)
    decision_log_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, local=kept off Cortex; the other practices on this machine can read it.",
    )
    decision_log_parser.add_argument(
        "--epistemic-source",
        choices=list(EPISTEMIC_SOURCES),
        help="How this artifact was arrived at: intuition (training data + loaded context, no external retrieval since goal opened), search (external retrieval this session), mixed, or harvested (back-filled by /graph-harvest from existing material; never counted in calibration).",
    )
    decision_log_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # refdoc-add CLI removed in goal 3d6aeb08 Phase 2. The Python API
    # (BreadcrumbRepository.add_reference_doc / SessionDatabase.add_reference_doc)
    # remains in place for internal callers; it routes to epistemic_sources
    # WHERE source_type='pointer' since migration 046. Use source-add at
    # the CLI surface.

    # Source add command — entity-agnostic source logging with direction
    source_add_parser = subparsers.add_parser(
        "source-add",
        help=(
            "Register external material as a citable source. Use for any "
            "evidence outside the current code (RFC, paper, blog, customer "
            "call, design doc, screenshot, vendor contract). Pass --noetic "
            "when it informed your knowledge, --praxic when you produced "
            "it as output. Returns a source UUID — link it from findings / "
            "decisions / dead-ends via `--source <uuid>` on those *-log "
            "commands so the audit trail traces back to origin."
        ),
    )
    source_add_parser.add_argument("--title", required=True, help="Source title")
    source_add_parser.add_argument("--description", help="Source description")
    source_add_parser.add_argument(
        "--source-type",
        default="document",
        help=(
            "Source type, from a closed list (doc becomes document, url becomes web; an unknown value is refused with the list): "
            "document, pointer, reference, subagent_transcript, design, article, tool, paper, web, code, email, meeting, "
            "calendar, api, media, contact, organization, profile, publication, github_issue, internal_report, data, log, "
            "peer_report, blog, engagement_brief"
        ),
    )
    source_add_parser.add_argument("--path", help="File path (for local documents)")
    source_add_parser.add_argument(
        "--media",
        help=(
            "Local media/binary file (image, etc.) to register AND upload to "
            "cortex as a blob, so peers can fetch it cross-tenant via "
            "`source-get`. Implies --path. Needs --visibility shared, public or people: "
            "at local the source is recorded and the file stays on this machine "
            "(producer half of media-bearing sources)."
        ),
    )
    source_add_parser.add_argument("--url", help="URL (for web sources)")
    source_add_parser.add_argument("--cortex-url", help="Cortex URL override (default: credentials.yaml)")
    source_add_parser.add_argument(
        "--api-key", help="Cortex bearer override (default: the OAuth sign-in from `empirica auth login`)"
    )
    direction_group = source_add_parser.add_mutually_exclusive_group(required=True)
    direction_group.add_argument(
        "--noetic", action="store_true", help="Source used — evidence that informed knowledge (source IN)"
    )
    direction_group.add_argument(
        "--praxic", action="store_true", help="Source created — output produced by action (source OUT)"
    )
    source_add_parser.add_argument(
        "--confidence", type=float, default=0.7, help="Confidence in source quality (0.0-1.0, default: 0.7)"
    )
    source_add_parser.add_argument(
        "--importance",
        choices=["core", "supporting", "peripheral"],
        help=(
            "Your prediction of how much this source matters: core (kept fresh, reviewed first), supporting (used) or "
            "peripheral (can be archived when unused). Stored unconfirmed; a person confirms it per folder group in "
            "the gardening pass (sources-check lists the groups to ask)."
        ),
    )
    source_add_parser.add_argument(
        "--visibility",
        choices=["public", "shared", "people", "local"],
        help="Visibility tier (default: local — sharing is opt-in). public=world-shareable, shared=org-visible, people=the people of the org you name in Cortex, local=kept off Cortex; the other practices on this machine can read it. Required for cross-mesh source-map participation.",
    )
    source_add_parser.add_argument("--session-id", help="Session ID (auto-derived from transaction)")
    source_add_parser.add_argument("--project-id", help="Project ID (auto-derived from context)")
    _add_entity_flags(source_add_parser)
    source_add_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    source_add_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # Source list command
    source_list_parser = subparsers.add_parser(
        "source-list",
        help=(
            "List registered sources for a project. Filter by --type "
            "(document/code/web/api/…) or --direction (noetic/praxic/all). "
            "Useful for finding the source UUID to cite in a new artifact, "
            "or for auditing what external material has informed the "
            "project. Archived sources are hidden by default — pass "
            "--include-archived for forensics."
        ),
    )
    source_list_parser.add_argument("--project-id", help="Project UUID or name (auto-derived from context)")
    source_list_parser.add_argument(
        "--type", dest="source_type", help="Filter by source type (document, code, web, api, etc.)"
    )
    source_list_parser.add_argument(
        "--direction",
        choices=["noetic", "praxic", "all"],
        default="all",
        help="Filter by direction (noetic=evidence IN, praxic=output OUT)",
    )
    source_list_parser.add_argument(
        "--include-archived",
        action="store_true",
        help="Include soft-deleted/archived sources (forensics view; archived rows hidden by default)",
    )
    source_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    source_list_parser.add_argument("--verbose", action="store_true", help="Show detailed info")

    # Source get command — download a media-bearing source's retained bytes
    # (consumer half of cross-tenant media transfer, SER ser_a92b3a05).
    source_get_parser = subparsers.add_parser(
        "source-get",
        help=(
            "Download a media-bearing source's retained bytes from cortex to a "
            "local file. Fetches via the source uuid, verifies the SHA-256 "
            "content hash, and writes to --out. Cross-tenant fetch is permitted "
            "when the source's visibility (shared/public) allows the caller; "
            "cortex writes a per-fetch access-log entry. The consumer half of "
            "media-bearing sources — pairs with `source-add --media`."
        ),
    )
    source_get_parser.add_argument("--id", required=True, help="Source UUID to fetch")
    source_get_parser.add_argument("--out", required=True, help="Local path to write the fetched bytes to")
    source_get_parser.add_argument("--cortex-url", help="Cortex URL override (default: credentials.yaml)")
    source_get_parser.add_argument(
        "--api-key", help="Cortex bearer override (default: the OAuth sign-in from `empirica auth login`)"
    )
    source_get_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    source_get_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # Source show command — show one source or artifact where the person is (goal 30306836, David 2026-12-03)
    source_show_parser = subparsers.add_parser(
        "source-show",
        help=(
            "Show one source or artifact where you are: in the cockpit's artifacts pane, in your browser, or on your "
            "phone (through Cortex: one notification whose link opens a read-only view for 24 h). --to auto (default) "
            "uses the pane when you are at the machine, the browser when no pane runs, the phone when you are away. "
            "The pane and the browser read this machine only, so local items show there; the phone needs Cortex and "
            "a shared item."
        ),
    )
    source_show_parser.add_argument(
        "ref",
        nargs="*",
        help="Source or artifact id (or a unique prefix, 8+ chars). Several (up to 20) go to the phone or --share-with as "
        "one message with a list, all or nothing",
    )
    source_show_parser.add_argument("--id", help="The same id, as a flag")
    source_show_parser.add_argument(
        "--query",
        help=(
            "Find it by words instead of an id: the best match is shown when it is clear; otherwise the ranked "
            "candidates come back (error ambiguous, the most likely first) for one question to the person"
        ),
    )
    source_show_parser.add_argument(
        "--to",
        choices=["auto", "pane", "browser", "phone"],
        default="auto",
        help="Where to show it (default auto: pane when at the machine, browser without a pane, phone when away)",
    )
    source_show_parser.add_argument(
        "--create-pane",
        action="store_true",
        help="Open the artifacts pane when none runs (a split beside this pane, or a window in your tmux session)",
    )
    source_show_parser.add_argument(
        "--watch", action="store_true", help="Run as the artifacts pane: render each show request as it arrives"
    )
    source_show_parser.add_argument(
        "--practice", help="Narrow Cortex's search to one practice (canonical org.tenant.project), for --to phone"
    )
    source_show_parser.add_argument(
        "--cited",
        action="store_true",
        help="Given an artifact, show the source it cites instead (one, or the candidates when it cites several)",
    )
    source_show_parser.add_argument(
        "--upload-once",
        action="store_true",
        help=(
            "Send a LOCAL item to your phone as a copy for you alone, deleted after 24 h (without it a local item is "
            "refused for the phone: it never leaves the machine unasked)"
        ),
    )
    source_show_parser.add_argument(
        "--share-with",
        help=(
            "Send it to another person instead: the owner of this seat (canonical org.tenant.practice, in your org or "
            "an org whose agreement admits yours) gets a one-item link for 24 h, resting on your access. A shared item "
            "only; lasting access is a visibility change, not a share"
        ),
    )
    source_show_parser.add_argument("--cortex-url", help="Cortex URL override (default: credentials.yaml)")
    source_show_parser.add_argument(
        "--api-key", help="Cortex bearer override (default: the OAuth sign-in from `empirica auth login`)"
    )
    source_show_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Source map command — cross-mesh discoverability view (goal 74d35435)
    sources_map_parser = subparsers.add_parser(
        "sources-map",
        help=(
            "Show the cross-mesh source map for the current project. Locally "
            "owned sources (from epistemic_sources) plus, with --global, "
            "sources discoverable across other practices via project-scoped "
            "Qdrant collections. The Maven-POM-for-knowledge view: who owns "
            "what canonical reference material across the mesh."
        ),
    )
    sources_map_parser.add_argument("--project-id", help="Project UUID or name (auto-derived from context)")
    sources_map_parser.add_argument(
        "--global",
        dest="include_global",
        action="store_true",
        help="Include sources discoverable in other projects' Qdrant collections (cross-mesh)",
    )
    sources_map_parser.add_argument(
        "--query",
        help="Optional semantic search query for cross-mesh discovery (default: empty → recent sources by upload order)",
    )
    sources_map_parser.add_argument(
        "--type", dest="source_type", help="Filter by source type (document, code, web, api, etc.)"
    )
    sources_map_parser.add_argument(
        "--limit", type=int, default=20, help="Max cross-mesh results to surface (default: 20)"
    )
    sources_map_parser.add_argument(
        "--bibliography",
        action="store_true",
        help=(
            "A numbered bibliography instead of the map: title, URL or path, date read, snapshot hash. With --goal-id, "
            "the sources the goal's artifacts cite (first cited first); with --document, the registered sources its "
            "text names (in order). Markdown to paste into a deliverable; --output json for the fields."
        ),
    )
    sources_map_parser.add_argument("--goal-id", dest="goal_id", help="With --bibliography: the goal (id or prefix)")
    sources_map_parser.add_argument("--document", help="With --bibliography: the document whose sources to list")
    sources_map_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    sources_map_parser.add_argument("--verbose", action="store_true", help="Show detailed info")

    # Source archive command (SOURCES_LIFECYCLE_SPEC Phase 1 — soft-delete)
    source_archive_parser = subparsers.add_parser(
        "source-archive",
        help=(
            "Soft-delete a source. Use when the source is no longer valid "
            "(file deleted, URL dead, superseded by newer material). Edges "
            "from citing artifacts are preserved so the audit trail stays "
            "intact — the source just disappears from default listings. "
            "Pass --reason superseded + --target-id <newer-uuid> to chain "
            "forward to the replacement."
        ),
    )
    source_archive_parser.add_argument("--source-id", required=True, help="Source UUID (or unique prefix) to archive")
    source_archive_parser.add_argument(
        "--reason",
        required=True,
        choices=["user_deleted", "file_missing", "url_unreachable", "superseded"],
        help="Why this source is being archived",
    )
    source_archive_parser.add_argument(
        "--target-id", help="Replacement source UUID (REQUIRED when --reason superseded — the chain forward)"
    )
    source_archive_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    source_archive_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # Source update (the ACT half of the lifecycle — re-fetch + recompute identity)
    source_update_parser = subparsers.add_parser(
        "source-update",
        help=(
            "Re-fetch a source and recompute its content identity "
            "(content_hash / size / mime). The ACT half of the source "
            "lifecycle: run it after sources-check flags a source stale or "
            "broken. Prefers a local canonical_path, else the http(s) "
            "source_url. A failed re-fetch updates nothing — an existing "
            "content_hash is never wiped by an unreachable source."
        ),
    )
    source_update_parser.add_argument("--source-id", required=True, help="Source UUID (or unique prefix) to re-fetch")
    source_update_parser.add_argument(
        "--url",
        help=(
            "Re-point the source at a new path/URL (gardening 'replant'). A source whose file MOVED "
            "is mislocated, not dead — without this it had to be archived and re-added, losing its id "
            "and every sourced_from edge pointing at it. The move is recorded in lifecycle_audit_log."
        ),
    )
    source_update_parser.add_argument(
        "--delete-snapshot",
        dest="delete_snapshot",
        action="store_true",
        help=(
            "Delete the source's web snapshot on request (a client engagement may require it): the copy under "
            ".empirica/sources/web/ goes, for every source sharing it; the citation stays, with an audit entry giving "
            "--reason and the deleted copy's hash. Never deletes a practice's own documents. Needs --reason."
        ),
    )
    source_update_parser.add_argument("--reason", help="With --delete-snapshot: who asked, and why")
    source_update_parser.add_argument(
        "--review",
        choices=["valid", "stale", "superseded", "irrelevant"],
        help=(
            "Record your review of the source after reading it: valid (it holds), stale (aged), superseded (another "
            "source replaced it) or irrelevant. A review is the reader's verdict; sources-check only checks that "
            "the file is there or the URL answers. sources-check lists the most-cited sources nobody has reviewed."
        ),
    )
    source_update_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    source_update_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # Blindspot scan (dry-run unknown-unknown detection — intent-gap signal)
    blindspot_scan_parser = subparsers.add_parser(
        "blindspot-scan",
        help=(
            "Dry-run blindspot detection: predicted unknown-unknowns for a session — "
            "stated goals/tasks with no covering artifact and no acknowledging unknown "
            "(the intent-gap signal). Reports only; wired to nobody yet."
        ),
    )
    blindspot_scan_parser.add_argument("--session-id", help="Session to scan (default: current session)")
    blindspot_scan_parser.add_argument(
        "--include-planned",
        action="store_true",
        help="Include dormant 'planned' goals (backlog view); default scans active goals only",
    )
    blindspot_scan_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Sources reconcile (unified source identity — adopt catalogue uuids)
    sources_reconcile_parser = subparsers.add_parser(
        "sources-reconcile",
        help=(
            "Match local sources against the central catalogue by content "
            "identity and adopt the catalogue uuid. Default adopt is "
            "NON-DESTRUCTIVE: the local row keeps its PK and stores the "
            "catalogue uuid as an alias (the daemon resolves id OR cortex_uuid). "
            "Pass --converge for the destructive one-uuid PK-swap + cascade "
            "(edges, supersession pointers, finding source_refs), then run "
            "`empirica rebuild` to re-point Qdrant. Also lazy-backfills "
            "content_hash/size/canonical_path on file-backed rows predating "
            "migration 050. Dry-run by default; pass --apply to mutate. The JSON also carries `reach`: for each shared source, "
            "whether Cortex lists it, holds its text (and whether that text is older than the file), and shows it at the "
            "scope it was shared at; a source Cortex holds archived is reported, never stamped as registered."
        ),
    )
    sources_reconcile_parser.add_argument(
        "--apply", action="store_true", help="Perform the confirmed adopts (default: dry-run report)"
    )
    sources_reconcile_parser.add_argument(
        "--converge",
        action="store_true",
        help=(
            "With --apply: PK-swap local ids to the catalogue uuid (destructive "
            "one-uuid convergence + edge cascade). Default is a non-destructive "
            "alias adopt. Run `empirica rebuild` after --converge to re-point Qdrant."
        ),
    )
    sources_reconcile_parser.add_argument(
        "--push-bodies",
        action="store_true",
        help=(
            "With --apply: also upload the BODY of each adopted source "
            "(<= EMPIRICA_SMALL_BODY_THRESHOLD, default 50 MB, cortex's own cap; a 413 lowers it for the run; "
            "only video stays a pointer) to cortex via "
            "POST /v1/sources/{id}/body, so a remote peer can fetch it — "
            "sync-when-small (P2). Best-effort + idempotent (cortex dedupes on body_hash). Without --apply it LISTS the bodies "
            "a real run would send (bodies_would_push), those it cannot (bodies_not_sendable, by reason) and how many "
            "catalogue matches it would adopt and push (bodies_pending_adoption). A body Cortex holds that is older than "
            "the file is REPLACED (owner only, X-Replace-Body), and the file's current hash is sent beside it."
        ),
    )
    sources_reconcile_parser.add_argument(
        "--project-id", help="Project UUID (auto-derived from active session when omitted)"
    )
    sources_reconcile_parser.add_argument(
        "--cortex-url", help="Cortex base URL (default: credentials.yaml / CORTEX_URL env)"
    )
    sources_reconcile_parser.add_argument(
        "--api-key", help="Cortex bearer (default: the OAuth sign-in from `empirica auth login`)"
    )
    sources_reconcile_parser.add_argument(
        "--sync-bodies",
        action="store_true",
        help=(
            "The automatic path, on its own: send what is behind its file (a replacement), what Cortex says someone asked for "
            "(body_wanted_at), and what a share-time upload left without a body (marked at share time), at most --limit per run, "
            "then the files' current hashes. Never the old default-shared backlog (that stays the reviewed --apply "
            "--push-bodies run), never a local or archived source. Runs standalone."
        ),
    )
    sources_reconcile_parser.add_argument(
        "--limit", type=int, default=5, help="With --sync-bodies: at most this many bodies per run (default 5)"
    )
    sources_reconcile_parser.add_argument(
        "--register-shared",
        action="store_true",
        help=(
            "One-time convergence: push existing local-only shared/public sources up to "
            "cortex's catalogue (POST /v1/sources/register) so they materialize on the shared "
            "surface. Skips already-registered rows. Runs standalone (ignores the reconcile flow)."
        ),
    )
    sources_reconcile_parser.add_argument(
        "--backfill-citations",
        action="store_true",
        help=(
            "Promote legacy `source_refs` COLUMN citations into real `sourced_from` EDGES, "
            "and report citation health (how many sources nothing references). `--source` "
            "historically wrote only the column, so those citations are invisible to the "
            "artifact graph, sources-map, the daemon's related_from projection and sanctify's "
            "zombie check. Purely local (no cortex) — any practice can run it with --project-id. "
            "Dry-run unless --apply. Idempotent."
        ),
    )
    sources_reconcile_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    sources_reconcile_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # sources-check — link-rot detection (artifact-hygiene WS1)
    sources_check_parser = subparsers.add_parser(
        "sources-check",
        help=(
            "Probe the http(s) URLs in this project's epistemic sources and "
            "surface link-rot (dead / auth-walled / errored). SURFACE-ONLY — "
            "reports rot, never deletes (retire a dead source via "
            "delete-artifacts or source-archive). Exit 1 if any URL is dead. "
            "The smallest mechanical slice of artifact-hygiene "
            "(docs/architecture/ARTIFACT_HYGIENE.md)."
        ),
    )
    sources_check_parser.add_argument(
        "--project-id", help="Project UUID (auto-derived from active session when omitted)"
    )
    sources_check_parser.add_argument(
        "--timeout", type=float, default=6.0, help="Per-URL probe timeout in seconds (default: 6.0)"
    )
    sources_check_parser.add_argument(
        "--staleness-days",
        type=int,
        default=None,
        dest="staleness_days",
        help=(
            "Only re-probe sources older than N days (fresh ones presumed live); "
            "0 probes everything. Default: the practice's hygiene_policy "
            "source_staleness_days (30)."
        ),
    )
    sources_check_parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Fix what can be fixed safely, through source-update: re-point each missing local source whose file moved "
            "(a rename git recorded, or the same name with the same content), keeping its id and links; and refresh "
            "the recorded content of each source whose file changed (a shared source whose body Cortex holds gets the "
            "new body). Without it both are only listed. A file matched by name alone is never re-pointed "
            "automatically."
        ),
    )
    sources_check_parser.add_argument(
        "--merge",
        action="store_true",
        help=(
            "List the sources that are registered more than once (the same web page, the same file of a repository). With --apply "
            "their citations move to the oldest and the others are archived, on Cortex too; nothing is deleted, and copies that are shared differently are left alone."
        ),
    )
    sources_check_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Graph artifact commands — batch logging and resolution
    log_artifacts_parser = subparsers.add_parser(
        "log-artifacts",
        help=(
            "Log ≥3 connected artifacts in one call instead of N individual "
            "*-log invocations. Accepts a JSON graph (nodes = typed "
            "artifacts, edges = relationships). Use when artifacts have "
            "declared edges between them (sourced_from, evidence_for, "
            "supersedes, etc.) — the batch keeps the graph atomic. For a "
            "single artifact, prefer the per-type *-log command."
        ),
        description="""
Log a connected set of epistemic artifacts in one call.

Accepts JSON on stdin (or from file) with nodes (typed artifacts)
and edges (relationships between them). Creates in dependency order,
resolves local refs to UUIDs, wires edges.

Example:
  echo '{"nodes": [{"ref": "f1", "type": "finding", "data": {"finding": "X", "impact": 0.7}}]}' | empirica log-artifacts -
        """,
    )
    log_artifacts_parser.add_argument(
        "config", nargs="?", default="-", help="JSON file or - for stdin (default: stdin)"
    )
    log_artifacts_parser.add_argument(
        "--schema", action="store_true", help="Print the input JSON schema and exit (use this to learn the shape)"
    )
    log_artifacts_parser.add_argument("--session-id", help="Session UUID (auto-derived)")
    log_artifacts_parser.add_argument("--project-id", help="Project UUID (auto-derived)")
    log_artifacts_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    log_artifacts_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    resolve_artifacts_parser = subparsers.add_parser(
        "resolve-artifacts",
        help=(
            "Close multiple open artifacts (unknowns, assumptions, goals) "
            "in one call. Typically used pre-POSTFLIGHT to clean up the "
            "ledger when investigation answered several questions at once. "
            "For a single artifact, prefer the per-type resolve verb "
            "(unknown-resolve, goals-complete)."
        ),
        description="""
Batch resolve multiple open artifacts in one call.

Accepts JSON with resolutions array. Each item specifies type, id, and resolution.

Example:
  echo '{"resolutions": [{"type": "unknown", "id": "abc123", "resolution": "Answered by X"}]}' | empirica resolve-artifacts -
        """,
    )
    resolve_artifacts_parser.add_argument(
        "config", nargs="?", default="-", help="JSON file or - for stdin (default: stdin)"
    )
    resolve_artifacts_parser.add_argument("--schema", action="store_true", help="Print the input JSON schema and exit")
    resolve_artifacts_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    resolve_artifacts_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    delete_artifacts_parser = subparsers.add_parser(
        "delete-artifacts",
        help=(
            "Remove stale, duplicate, or test-noise artifacts from the "
            "ledger. Unlike resolve-artifacts (closes WITH a resolution "
            "reason), this hard-deletes from SQLite + Qdrant. The deletion "
            "itself is logged as a decision for audit. PREVIEWS by default — "
            'pass --apply to actually delete. For "still valid but answered", '
            'use resolve. For "never should have been logged", use this. '
            "Runs against the instance's active project, not the cwd; the "
            "output's `target` names the database and warns when it is not the cwd's."
        ),
        description="""
Delete stale or non-pertinent artifacts from the epistemic chain.

Accepts JSON with deletions array. Each item specifies type and id.
Deletes from SQLite + Qdrant. Logs deletion as a decision for audit trail.

PREVIEWS by default. Pass --apply to actually delete.

Example:
  echo '{"deletions": [{"type": "finding", "id": "abc123"}], "reason": "Stale test data"}' | empirica delete-artifacts -

Phantom CHECK rows (written by the auto-checkpoint before 46aec0d66: phase CHECK, no reasoning, auto_checkpoint
true) are removed per practice, from the practice you run it in:
  echo '{"reflexes": {"phantom_checks": true}}' | empirica delete-artifacts -          # preview, names each row
  echo '{"reflexes": {"phantom_checks": true}}' | empirica delete-artifacts - --apply  # remove them
        """,
    )
    delete_artifacts_parser.add_argument(
        "config", nargs="?", default="-", help="JSON file or - for stdin (default: stdin)"
    )
    delete_artifacts_parser.add_argument("--schema", action="store_true", help="Print the input JSON schema and exit")
    # Preview is the DEFAULT. The gardening skill, ARTIFACT_HYGIENE.md and the
    # system prompt all documented dry-run-by-default plus an --apply flag that
    # never existed, while the code deleted immediately — so a practitioner
    # following the docs ran a "preview" and destroyed artifacts. Deletion is the
    # one lever with no history to recover from, so the docs described the right
    # design and the code was the bug (David's call, 2026-08-01).
    delete_artifacts_parser.add_argument(
        "--apply", action="store_true", help="Actually delete (default is preview only)"
    )
    delete_artifacts_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    delete_artifacts_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    # The fourth member of the gardening family. log creates, resolve closes,
    # delete removes — and until 2026-07-31 nothing could CORRECT A FIELD, so an
    # artifact that was real and correctly typed but carried a wrong impact score
    # or a contaminated provenance tag had no path at all from the CLI.
    update_artifacts_parser = subparsers.add_parser(
        "update-artifacts",
        help=(
            "Correct FIELDS on existing artifacts — impact, subject, visibility, "
            "and above all epistemic_source. The gardening verb for an artifact "
            "that is real and correctly typed but carries WRONG METADATA. Use "
            "resolve-artifacts for a row that is done, delete-artifacts for one "
            "that was never knowledge, and this for one that is simply mis-tagged."
        ),
        description="""
Correct metadata on artifacts that already exist.

The claim TEXT is deliberately immutable. Rewriting what an artifact said would
make the record unfalsifiable — a reader could not tell "this was always the
claim" from "someone edited it after it was contradicted". A claim that turns out
wrong takes `finding-resolve --kind retracted`, which keeps the original wording
and records that it failed. Correct the METADATA; retract the CLAIM.

Rejected field names are reported, not silently dropped.

Example:
  echo '{"updates": [{"type": "finding", "id": "abc12345", "epistemic_source": "mixed"}]}' | empirica update-artifacts -
        """,
    )
    update_artifacts_parser.add_argument(
        "config", nargs="?", default="-", help="JSON file or - for stdin (default: stdin)"
    )
    update_artifacts_parser.add_argument(
        "--project-id",
        default=None,
        help="Correct artifacts in another practice (its name or UUID), e.g. snooze a goal created there with "
        "goals-create --project-id. Lessons are refused with it: they live outside a practice's database",
    )
    update_artifacts_parser.add_argument("--schema", action="store_true", help="Print the input JSON schema and exit")
    update_artifacts_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    update_artifacts_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    # EPP activation telemetry
    # Self-reported: Claude logs when it invoked EPP protocol during a turn.
    # Writes to ~/.empirica/hook_counters{suffix}.json (counter + log).
    # See: docs/superpowers/specs/2026-04-07-epp-strengthening-design.md (not in this repo)
    epp_activate_parser = subparsers.add_parser(
        "epp-activate", help="Log EPP (Epistemic Persistence Protocol) activation — self-reported telemetry"
    )
    epp_activate_parser.add_argument(
        "--category",
        required=True,
        choices=["emotional", "rhetorical", "evidential", "logical", "contextual"],
        help="Pushback category classified",
    )
    epp_activate_parser.add_argument(
        "--action",
        required=True,
        choices=["hold", "soften", "update", "reframe"],
        help="Action decided: HOLD / SOFTEN / UPDATE / REFRAME",
    )
    epp_activate_parser.add_argument("--session-id", help="Session ID (auto-derived if omitted)")
    epp_activate_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    epp_activate_parser.add_argument("--verbose", action="store_true", help="Verbose output")

    # Training data export
    training_export_parser = subparsers.add_parser(
        "training-export", help="Export epistemic transaction data as JSONL for model fine-tuning"
    )
    training_export_parser.add_argument("--output-path", help="Output JSONL file path (default: stdout)")
    training_export_parser.add_argument(
        "--workspace", action="store_true", help="Export from ALL project databases in workspace (not just current)"
    )
    training_export_parser.add_argument("--project-id", help="Filter by project (prefix match)")
    training_export_parser.add_argument("--ai-id", help="Filter by AI ID (e.g., empirica, cortex, autonomy)")
    training_export_parser.add_argument(
        "--min-vectors", type=int, default=3, help="Minimum vector count to include a transaction (default: 3)"
    )
    training_export_parser.add_argument(
        "--no-artifacts", action="store_true", help="Exclude noetic artifacts (findings, unknowns, dead-ends)"
    )
    training_export_parser.add_argument("--no-grounded", action="store_true", help="Exclude grounded calibration data")
    training_export_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    training_export_parser.add_argument("--verbose", action="store_true", help="Show detailed info")

    # NEW: Goal Management Commands (MCP v2 Integration)
    # Aliases: goals-X → goal-X (singular), short aliases (gc, gl, etc.)

    # Goals create command (AI-first with config file support)
    goals_create_parser = subparsers.add_parser(
        "goals-create",
        aliases=["goal-create", "gc"],
        help=(
            "Create a new goal — the unit of tracked work. One per coherent "
            "deliverable: a feature, a fix, a doc sweep. Set --status planned "
            "when scoped-but-not-started (collaborative planning); "
            "in_progress when actively working. For multi-step work, follow "
            "with goals-add-task per distinct unit. AI-first: pass JSON "
            "via stdin/file; legacy: --objective + flags."
        ),
    )

    # AI-FIRST: Positional config file argument (optional, takes precedence)
    goals_create_parser.add_argument("config", nargs="?", help='JSON config file path or "-" for stdin (AI-first mode)')

    # LEGACY: Flag-based arguments (backward compatible)
    goals_create_parser.add_argument("--session-id", help="Session ID (auto-derived from active transaction)")
    goals_create_parser.add_argument(
        "--project-id", help="Target project UUID or name (for cross-project goal creation)"
    )
    goals_create_parser.add_argument("--ai-id", default="empirica_cli", help="AI identifier (legacy)")
    goals_create_parser.add_argument("--objective", help="Goal title — short, actionable (~256 char cap)")
    goals_create_parser.add_argument(
        "--description", help="Optional rich body — context, motivation, success-criteria detail (8000 char cap)"
    )
    goals_create_parser.add_argument(
        "--scope-breadth", type=float, default=0.3, help="Goal breadth (0.0-1.0, how wide the goal spans)"
    )
    goals_create_parser.add_argument(
        "--scope-duration", type=float, default=0.2, help="Goal duration (0.0-1.0, expected lifetime)"
    )
    goals_create_parser.add_argument(
        "--scope-coordination",
        type=float,
        default=0.1,
        help="Goal coordination (0.0-1.0, multi-agent coordination needed)",
    )
    goals_create_parser.add_argument(
        "--success-criteria", help='Success criteria as JSON array (or "-" to read from stdin)'
    )
    goals_create_parser.add_argument(
        "--success-criteria-file", help="Read success criteria from file (avoids shell quoting issues)"
    )
    goals_create_parser.add_argument("--estimated-complexity", type=float, help="Complexity estimate (0.0-1.0)")
    goals_create_parser.add_argument("--constraints", help="Constraints as JSON object")
    goals_create_parser.add_argument("--metadata", help="Metadata as JSON object")
    goals_create_parser.add_argument(
        "--kind",
        choices=list(_WORK_KINDS),
        help="What the change is for: fix, refine, simplify, expand (product change), investigate or sustain (the work "
        "around it). Stored in the goal's metadata; the forecast reads the mix from it",
    )
    goals_create_parser.add_argument("--use-beads", action="store_true", help="Create BEADS issue and link to goal")
    goals_create_parser.add_argument(
        "--due",
        help="When this should come back up: a date YYYY-MM-DD, an offset +7d / +2w, or after:<release tag>. Listed under Due at bootstrap and session start once the date has come or the tag exists, until it is done, snoozed (update-artifacts due_at) or dropped",
    )
    goals_create_parser.add_argument(
        "--status",
        choices=["planned", "in_progress", "blocked"],
        default=None,  # unset, so an explicit choice is told apart from none (and wins over a config's status)
        help="Initial status: 'planned' (logged, not started), 'in_progress' (active, default), or 'blocked' (waiting on external dependency). Wins over a status in a config file or stdin JSON.",
    )
    goals_create_parser.add_argument(
        "--engagement-id",
        help="Optional engagement id to scope this goal to (stamps goals.engagement_id — the goal↔engagement glue)",
    )
    goals_create_parser.add_argument("--force", action="store_true", help="Create goal even if similar goal exists")
    goals_create_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_create_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals add-task command
    goals_add_task_parser = subparsers.add_parser(
        "goals-add-task",
        help=(
            "Decompose a goal into trackable units. One task per distinct "
            "piece of work you'll execute (read this, edit that, write "
            "these tests). Decompose at PREFLIGHT, not retroactively — "
            "tasks added after the work is done are self-graded checkboxes, "
            "not tracked units. Close each with goals-complete-task + "
            "--evidence as you finish."
        ),
    )
    goals_add_task_parser.add_argument("--goal-id", required=True, type=nonblank_id, help="Goal UUID")
    goals_add_task_parser.add_argument("--description", required=True, help="Task description")
    goals_add_task_parser.add_argument(
        "--importance", choices=["critical", "high", "medium", "low"], default="medium", help="Epistemic importance"
    )
    goals_add_task_parser.add_argument("--dependencies", help="Dependencies as JSON array")
    goals_add_task_parser.add_argument(
        "--kind", choices=list(_WORK_KINDS), help="What this task's change is for (the same six kinds as goals-create)"
    )
    goals_add_task_parser.add_argument("--estimated-tokens", type=int, help="Estimated token usage")
    goals_add_task_parser.add_argument("--use-beads", action="store_true", help="Create BEADS task and link to goal")
    goals_add_task_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Goals add-dependency command (NEW: Goal-to-goal dependencies)
    goals_add_dep_parser = subparsers.add_parser(
        "goals-add-dependency", help="Add dependency between goals (Goal A depends on Goal B)"
    )
    goals_add_dep_parser.add_argument("--goal-id", required=True, type=nonblank_id, help="Goal that has the dependency")
    goals_add_dep_parser.add_argument("--depends-on", required=True, help="Goal that must complete first")
    goals_add_dep_parser.add_argument(
        "--type",
        choices=["blocks", "informs", "extends"],
        default="blocks",
        help="Dependency type: blocks (must complete first), informs (provides context), extends (builds upon)",
    )
    goals_add_dep_parser.add_argument("--description", help="Description of dependency relationship")
    goals_add_dep_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Goals complete-task command
    goals_complete_task_parser = subparsers.add_parser(
        "goals-complete-task",
        help=(
            "Close a task with evidence of completion. Always pass "
            "--evidence: commit SHA, test result, file path, link — "
            "whatever proves the work landed. Empty completions inflate "
            "the goal-completion vector without grounding it. Close "
            "as-you-go, not batched at the end."
        ),
    )
    goals_complete_task_parser.add_argument(
        "--task-id", required=True, type=nonblank_id, help="Task UUID (full or unambiguous prefix)"
    )
    goals_complete_task_parser.add_argument("--evidence", help="Completion evidence (commit hash, file path, etc.)")
    goals_complete_task_parser.add_argument(
        "--output", choices=["human", "json"], default="human", help="Output format"
    )

    # Goals progress command
    goals_progress_parser = subparsers.add_parser(
        "goals-progress",
        help=(
            "Show task-level progress for a single goal: how many "
            "tasks total, how many completed, with their evidence. "
            "Useful before deciding whether to close the goal "
            "(goals-complete) or whether more tasks are needed."
        ),
    )
    goals_progress_parser.add_argument("--goal-id", required=True, type=nonblank_id, help="Goal UUID")
    goals_progress_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_progress_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals get-tasks command
    goals_get_tasks_parser = subparsers.add_parser(
        "goals-get-tasks",
        help=(
            "Dump the full task list for a goal (id, description, "
            "status, evidence, importance). Useful for picking the next "
            "task to work on, or for grepping task ids when "
            "completing several at once."
        ),
    )
    goals_get_tasks_parser.add_argument("--goal-id", required=True, type=nonblank_id, help="Goal UUID")
    goals_get_tasks_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Goals list command
    goals_list_parser = subparsers.add_parser(
        "goals-list",
        aliases=["gl"],
        help=(
            "List goals in the current project. Default: active "
            "(in_progress). Use --status {planned,in_progress,completed,all,drift} "
            'for finer filtering; "drift" surfaces goals where the status '
            "text disagrees with is_completed (data-integrity check). "
            "Scope-* flags filter on goal-shape vectors (breadth, "
            "duration, coordination). For semantic queries, use "
            "goals-search."
        ),
    )
    goals_list_parser.add_argument("--ai-id", help="Filter by AI identifier")
    goals_list_parser.add_argument(
        "--engagement-id", help="Filter by CRM engagement (goals created or attached with it)"
    )
    goals_list_parser.add_argument("--session-id", help="Derive project_id from session (convenience)")
    goals_list_parser.add_argument("--transaction-id", help="Filter by transaction ID (measurement scope)")
    goals_list_parser.add_argument("--project-id", help="Filter by project ID (structural scope)")
    goals_list_parser.add_argument(
        "--all-projects",
        action="store_true",
        help="Cross-project view (gardening): list goals across ALL project_ids, not just the "
        "active project. Adds a project column and raises the cap to 2000. Surfaces goals "
        "stranded under other/divergent project_ids that the active-project scope hides. "
        "For the full backlog of THIS project only, use --uncapped.",
    )
    goals_list_parser.add_argument(
        "--scope",
        choices=["project", "practice", "fleet"],
        default=None,
        help="project (default): active project_id. practice: this db, ALL project_ids — "
        "same as --all-projects. fleet: a per-practice SUMMARY of open goals across every "
        "registered practice (read-only; a peer's graph is never gardened from here). "
        "`shared` is deliberately absent until its membership source is settled.",
    )
    goals_list_parser.add_argument(
        "--uncapped",
        action="store_true",
        help="Show this project's FULL backlog — no 20-goal cap, project scope unchanged. "
        "The header's truncation notice used to point at --all-projects, which also widens "
        "the project scope: the advertised remedy did something other than what was wanted.",
    )
    goals_list_parser.add_argument(
        "--completed",
        action="store_true",
        help="Show completed goals (default: active). Use --status for finer filtering.",
    )
    goals_list_parser.add_argument(
        "--status",
        choices=["planned", "in_progress", "blocked", "completed", "abandoned", "all", "drift"],
        help='Filter by lifecycle status. Takes precedence over --completed. "drift" surfaces rows where status text disagrees with is_completed (canonical).',
    )
    goals_list_parser.add_argument("--limit", type=int, default=20, help="Max results (default: 20)")
    goals_list_parser.add_argument(
        "--include-archived",
        action="store_true",
        help="Include archived goals (hidden by default; archive via goals-archive)",
    )
    goals_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_list_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals semantic search command (Qdrant-powered)
    goals_search_parser = subparsers.add_parser(
        "goals-search",
        help=(
            "Semantic search across goals + tasks (Qdrant embeddings). "
            'Finds matches by meaning, not just keyword — "authentication '
            'system" surfaces "user login flow", "JWT validation". Pass '
            "a positional query string. Use to find prior work on a topic "
            "before duplicating effort, or to resurface relevant goals "
            "across sessions. For status-only listing, use goals-list."
        ),
    )
    goals_search_parser.add_argument("query", help='Search query (e.g., "authentication system")')
    goals_search_parser.add_argument("--project-id", help="Project ID (auto-detects if not provided)")
    goals_search_parser.add_argument("--type", choices=["goal", "task"], help="Filter by type (default: both)")
    goals_search_parser.add_argument(
        "--status", choices=["in_progress", "pending", "completed"], help="Filter by status"
    )
    goals_search_parser.add_argument("--ai-id", help="Filter by AI identifier")
    goals_search_parser.add_argument("--limit", type=int, default=10, help="Maximum results (default: 10)")
    goals_search_parser.add_argument("--sync", action="store_true", help="Sync SQLite goals to Qdrant before searching")
    goals_search_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_search_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # goals-ready: the ranked workload by default (David 2026-12-13, goal 275ab726); the beads view behind --beads
    goals_ready_parser = subparsers.add_parser(
        "goals-ready",
        help=(
            "What asks this practice for an action, ranked: goals, tasks, messages awaiting a reply, due items, blocking "
            "unknowns and assumptions, open falsifiers, notes, decisions to grade, sources to review; each with a suggested "
            'action (do_now, ask, close, later). Use when asking "what can I tackle next?". --beads shows the optional '
            "beads ready-work view instead."
        ),
    )
    goals_ready_parser.add_argument(
        "--session-id", required=False, help="Session UUID (auto-detects active session if not provided)"
    )
    goals_ready_parser.add_argument(
        "--min-confidence", type=float, default=None, help="Beads view: minimum confidence (0.0-1.0, default 0.7)"
    )
    goals_ready_parser.add_argument(
        "--max-uncertainty", type=float, default=None, help="Beads view: maximum uncertainty (0.0-1.0, default 0.3)"
    )
    goals_ready_parser.add_argument("--min-priority", type=int, help="Beads view: minimum BEADS priority (1, 2, or 3)")
    goals_ready_parser.add_argument(
        "--beads",
        action="store_true",
        help="The beads ready-work view (needs the optional bd CLI), filtered by --min-confidence, --max-uncertainty and "
        "--min-priority, instead of the ranked workload",
    )
    goals_ready_parser.add_argument(
        "--workload",
        action="store_true",
        help="The ranked workload (the default since 1.18.10; kept so existing commands keep working). Nothing is closed "
        "for you.",
    )
    goals_ready_parser.add_argument("--no-mail", action="store_true", help="Skip the mailbox poll (no network)")
    goals_ready_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_ready_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals-discover command (NEW: Phase 1 - Cross-AI Goal Discovery)
    goals_discover_parser = subparsers.add_parser(
        "goals-discover",
        help=(
            "Surface goals created by OTHER AIs in this project (via git "
            'notes sync). Use for cross-AI coordination — "what is the '
            'cortex AI working on right now?" — before duplicating or '
            "colliding. Filter by --from-ai-id or --session-id. Pair with "
            "goals-resume to pick one up."
        ),
    )
    goals_discover_parser.add_argument("--from-ai-id", help="Filter by AI creator")
    goals_discover_parser.add_argument("--session-id", help="Filter by session")
    goals_discover_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_discover_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals-resume command (NEW: Phase 1 - Cross-AI Goal Handoff)
    goals_resume_parser = subparsers.add_parser(
        "goals-resume",
        help=(
            "Take over a goal another AI started. Reassigns the goal's "
            "ai_id to you, imports its tasks + history into your "
            "session's context. Use after goals-discover surfaces work "
            "a peer left mid-flight, or during planned handoff."
        ),
    )
    goals_resume_parser.add_argument("goal_id", help="Goal ID to resume")
    goals_resume_parser.add_argument("--ai-id", default="empirica_cli", help="Your AI identifier")
    goals_resume_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_resume_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals-claim command (NEW: Phase 3a - Git Bridge)
    goals_claim_parser = subparsers.add_parser(
        "goals-claim",
        help=(
            "Start working on a goal: link it to the BEADS issue, optionally "
            "run PREFLIGHT, and with --create-branch check out a git branch "
            "named after it. Differs from goals-resume (takeover of a peer's "
            "goal) — claim is for goals already yours that you're committing "
            "to start. HEAD moves only when you pass --create-branch."
        ),
    )
    goals_claim_parser.add_argument("--goal-id", required=True, type=nonblank_id, help="Goal UUID to claim")
    # Off by default since 2026-09-28: a verb that reads as metadata silently
    # moved HEAD, and a peer's next 7 commits landed on the wrong branch
    # (ecodex, prop_2gmong6onbdenarycy2xobktby).
    goals_claim_parser.add_argument(
        "--create-branch",
        action="store_true",
        default=False,
        help="Create and check out epistemic/reasoning/goal-<id> (moves HEAD; default: off)",
    )
    goals_claim_parser.add_argument(
        "--no-branch",
        dest="create_branch",
        action="store_false",
        help="Do not touch git (the default; kept for scripts)",
    )
    goals_claim_parser.add_argument("--run-preflight", action="store_true", help="Run PREFLIGHT after claiming")
    goals_claim_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_claim_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals-complete command (NEW: Phase 3a - Git Bridge)
    goals_complete_parser = subparsers.add_parser(
        "goals-complete",
        aliases=["goal-complete"],
        help=(
            "Close a goal as done. Pass --reason explaining what shipped "
            "(commit SHAs, what got verified). Optional: --merge-branch + "
            "--delete-branch to wrap the git side, --run-postflight to "
            "auto-close the active transaction. Run BEFORE postflight-submit "
            "so the closure shows up in the transaction's grounded evidence."
        ),
    )
    goals_complete_parser.add_argument("--goal-id", required=True, type=nonblank_id, help="Goal UUID to complete")
    goals_complete_parser.add_argument("--run-postflight", action="store_true", help="Run POSTFLIGHT before completing")
    goals_complete_parser.add_argument("--merge-branch", action="store_true", help="Merge git branch to main")
    goals_complete_parser.add_argument("--delete-branch", action="store_true", help="Delete branch after merge")
    goals_complete_parser.add_argument("--create-handoff", action="store_true", help="Create handoff report")
    goals_complete_parser.add_argument("--reason", default="completed", help="Completion reason (for BEADS)")
    goals_complete_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    goals_complete_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Goals prune — bulk close stale/duplicate/planned goals
    goals_prune_parser = subparsers.add_parser(
        "goals-prune",
        help="Bulk close stale, duplicate, or planned-never-activated goals (dry-run by default)",
        description="""
Bulk cleanup verb for the long tail of stale open goals that accumulate
on long-running projects (the 996→18 noise gap). Three modes, combinable:

  --by-status-planned       Close all planned goals (collaboratively-defined
                            futures the team chose not to pursue)
  --auto-stale [N]          Close in_progress goals with no activity in N days
                            (default 30)
  --duplicates [thresh]     Close goals whose objective text overlaps another's
                            by ≥ thresh (Jaccard token overlap, default 0.7).
                            Keeps the OLDEST; closes the duplicates.

Dry-run is the DEFAULT — pass --apply to actually mutate. Receipt
written to git notes (breadcrumbs ref) for audit trail.
        """,
    )
    goals_prune_parser.add_argument(
        "--test-pollution",
        action="store_true",
        help="Close goals matching test-runner patterns (objective starts with 'Test '/'E2E test', ai_id starts with 'test-')",
    )
    goals_prune_parser.add_argument(
        "--by-status-planned", action="store_true", help="Close all goals with status=planned"
    )
    goals_prune_parser.add_argument(
        "--auto-stale",
        type=int,
        nargs="?",
        const=30,
        metavar="DAYS",
        help="Close in_progress goals older than N days with no activity (default: 30)",
    )
    goals_prune_parser.add_argument(
        "--duplicates",
        type=float,
        nargs="?",
        const=0.7,
        metavar="THRESH",
        help="Close goals whose objective text is ≥ thresh similar to another (default: 0.7)",
    )
    goals_prune_parser.add_argument("--apply", action="store_true", help="Actually mutate (omit for dry-run)")
    goals_prune_parser.add_argument("--project-id", help="Override project_id (auto-resolved if omitted)")
    goals_prune_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    goals_prune_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    # Goals mark-stale command (manual; no hook calls it - goals survive compaction)
    goals_mark_stale_parser = subparsers.add_parser(
        "goals-mark-stale",
        help=(
            "With --goal-id: ABANDON that goal (status='abandoned', not delivered; "
            "there is no 'stale' status since migration 038). Without --goal-id: "
            "annotate the session's open goals with stale_since metadata only, "
            "status untouched. No hook calls this. "
            "Not for cleanup — use goals-prune for that."
        ),
    )
    goals_mark_stale_parser.add_argument(
        "--goal-id",
        help=(
            "Abandon ONE goal: record that it is dead but was NOT delivered. "
            "Sets status='abandoned' with is_completed=0, so no completion metric "
            "counts it. Without this flag the verb keeps its original session-wide "
            "behaviour (annotate compaction metadata, status untouched)."
        ),
    )
    goals_mark_stale_parser.add_argument("--session-id", help="Session UUID (default: the active session)")
    goals_mark_stale_parser.add_argument(
        "--reason", default="memory_compact", help="Reason for marking stale (default: memory_compact)"
    )
    goals_mark_stale_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Goals activate command (transition planned → in_progress, link to transaction)
    goals_activate_parser = subparsers.add_parser(
        "goals-activate",
        help=(
            "Flip a planned goal to in_progress and link it to the OPEN "
            "transaction (run PREFLIGHT first; with no open transaction it "
            "still activates but says it did not link). Use when you're ready to start work on a goal "
            "created earlier as planned (collaborative pre-scoping). Differs "
            "from goals-claim — activate is the same-AI status transition; "
            "claim is the lifecycle hook (branch, BEADS)."
        ),
    )
    goals_activate_parser.add_argument(
        "--goal-id", required=True, type=nonblank_id, help="Goal UUID to activate (prefix match)"
    )
    goals_activate_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")

    # Goals reopen command (reverse a completed goal back to in_progress)
    goals_reopen_parser = subparsers.add_parser(
        "goals-reopen",
        help=(
            "REPAIR verb — undo an accidental or premature completion. Reopening "
            "is not the normal way to resume related work: when live work touches "
            "a closed goal's territory, create a new goal framed on the current "
            "work instead. Completed goals are similarity references, and "
            "reactivating one competes with the live problem for attention."
        ),
    )
    goals_reopen_parser.add_argument(
        "--goal-id", required=True, type=nonblank_id, help="Goal UUID to reopen (prefix match)"
    )
    goals_reopen_parser.add_argument("--reason", help="Optional note recorded in the goal's reopen history")
    goals_reopen_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")

    # Goals archive command (archive completed goals older than N days — hygiene)
    goals_archive_parser = subparsers.add_parser(
        "goals-archive",
        help=(
            "Archive completed and abandoned goals that ended more than N days ago so "
            "the lists don't grow unbounded (mirrors source-archive). Archived goals drop "
            "out of goals-list unless --include-archived; goals-reopen un-archives. "
            "Dry-run by default; pass --apply to archive."
        ),
    )
    goals_archive_parser.add_argument(
        "--older-than",
        type=int,
        default=30,
        dest="older_than",
        help="Age threshold in days on when the goal ended: completion, or abandonment (default: 30)",
    )
    goals_archive_parser.add_argument(
        "--goal-id",
        type=nonblank_id,
        help="Archive one completed or abandoned goal by id/prefix (ignores --older-than)",
    )
    goals_archive_parser.add_argument("--apply", action="store_true", help="Actually archive (default: dry-run report)")
    goals_archive_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")

    # Identity commands (NEW: Phase 2 - Cryptographic Trust / EEP-1)
    identity_create_parser = subparsers.add_parser(
        "identity-create", help="Create new AI identity with Ed25519 keypair"
    )
    identity_create_parser.add_argument("--ai-id", required=True, help="AI identifier")
    identity_create_parser.add_argument("--overwrite", action="store_true", help="Overwrite existing identity")
    identity_create_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    identity_create_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    identity_list_parser = subparsers.add_parser("identity-list", help="List all AI identities")
    identity_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    identity_export_parser = subparsers.add_parser("identity-export", help="Export public key for sharing")
    identity_export_parser.add_argument("--ai-id", required=True, help="AI identifier")
    identity_export_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Sessions resume command
    sessions_resume_parser = subparsers.add_parser("sessions-resume", help="Resume previous sessions")
    sessions_resume_parser.add_argument("--ai-id", help="Filter by AI ID")
    sessions_resume_parser.add_argument("--count", type=int, default=1, help="Number of sessions to retrieve")
    sessions_resume_parser.add_argument(
        "--detail-level", choices=["summary", "detailed", "full"], default="summary", help="Detail level"
    )
    sessions_resume_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    sessions_resume_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Session create command (AI-first with config file support)
    session_create_parser = subparsers.add_parser(
        "session-create", help="Create new session (AI-first: use config file, Legacy: use flags)"
    )

    # AI-FIRST: Positional config file argument
    session_create_parser.add_argument(
        "config", nargs="?", help='JSON config file path or "-" for stdin (AI-first mode)'
    )

    # LEGACY: Flag-based arguments (backward compatible)
    session_create_parser.add_argument("--ai-id", help="AI agent identifier (legacy)")
    session_create_parser.add_argument("--user-id", help="User identifier (legacy)")
    session_create_parser.add_argument(
        "--project-id", help="Project UUID to link session to (optional, auto-detected from git remote if omitted)"
    )
    session_create_parser.add_argument(
        "--subject", help="Subject/workstream identifier (auto-detected from directory if omitted)"
    )
    session_create_parser.add_argument("--parent-session-id", help="Parent session UUID for sub-agent lineage tracking")
    session_create_parser.add_argument(
        "--host-session-id",
        help="The host conversation or thread this session runs in (a codex thread id). Claude Code's is recorded on its "
        "own; a harness without CLAUDE_CODE_SESSION_ID passes it here so `sessions-show --host-session` can find it.",
    )
    session_create_parser.add_argument(
        "--output", choices=["human", "json"], default="json", help="Output format (default: json for AI)"
    )
    session_create_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Auto-init: Initialize .empirica/ if not present (issue #25)
    session_create_parser.add_argument(
        "--auto-init",
        action="store_true",
        help="Auto-initialize .empirica/ if not present in git repo (prevents orphaned sessions)",
    )

    # ===== SYNC COMMANDS =====
    # Git notes synchronization for multi-device/multi-AI coordination

    # sync config command
    sync_config_parser = subparsers.add_parser(
        "sync-config", help="Configure sync settings (remote, visibility, provider)"
    )
    sync_config_parser.add_argument(
        "key", nargs="?", help="Config key to get/set (enabled, remote, visibility, provider)"
    )
    sync_config_parser.add_argument("value", nargs="?", help="Value to set")
    sync_config_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    sync_config_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # sync push command
    sync_push_parser = subparsers.add_parser("sync-push", help="Push all epistemic notes to remote")
    sync_push_parser.add_argument("--remote", help="Git remote name (uses config default if not specified)")
    sync_push_parser.add_argument("--dry-run", action="store_true", help="Show what would be pushed without pushing")
    sync_push_parser.add_argument("--force", action="store_true", help="Push even if sync is disabled in config")
    sync_push_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    sync_push_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # sync pull command
    sync_pull_parser = subparsers.add_parser("sync-pull", help="Pull all epistemic notes from remote")
    sync_pull_parser.add_argument("--remote", help="Git remote name (uses config default if not specified)")
    sync_pull_parser.add_argument("--rebuild", action="store_true", help="Also rebuild SQLite from notes after pull")
    sync_pull_parser.add_argument("--force", action="store_true", help="Pull even if sync is disabled in config")
    sync_pull_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    sync_pull_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # sync status command
    sync_status_parser = subparsers.add_parser(
        "sync-status", help="Show sync status (local note counts, remote availability)"
    )
    sync_status_parser.add_argument("--remote", help="Git remote name (uses the configured notes remote if omitted)")
    sync_status_parser.add_argument(
        "--local",
        action="store_true",
        help="Skip the remote ref count (no network). Faster, but cannot tell you whether notes actually replicate.",
    )
    sync_status_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    sync_status_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # rebuild command
    rebuild_parser = subparsers.add_parser("rebuild", help="Reconstruct SQLite from git notes")
    rebuild_parser.add_argument(
        "--from-notes", action="store_true", default=True, help="Rebuild from git notes (default)"
    )
    rebuild_parser.add_argument(
        "--qdrant", action="store_true", help="Rebuild SQLite from notes FIRST, then also rebuild Qdrant"
    )
    rebuild_parser.add_argument(
        "--qdrant-only",
        action="store_true",
        help="Re-embed Qdrant from CURRENT SQLite only, SKIPPING the notes->SQLite rebuild "
        "(safe resync after direct-SQL/bulk changes not yet persisted to git notes)",
    )
    rebuild_parser.add_argument(
        "--reflexes-only",
        action="store_true",
        help="Restore ONLY the reflex rows (PREFLIGHT/CHECK/POSTFLIGHT vectors) from the session-phase git notes, "
        "touching nothing else and skipping the notes->SQLite rebuild. Original timestamps; only the vectors a note "
        "carries (the rest stay NULL, never 0.5); skips a (session, phase, round) that already has a row; names "
        "sessions that have no row. PREVIEWS unless --apply",
    )
    rebuild_parser.add_argument(
        "--apply", action="store_true", help="With --reflexes-only: actually insert (default is a preview)"
    )
    rebuild_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    rebuild_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # artifacts-generate command
    artifacts_parser = subparsers.add_parser(
        "artifacts-generate", help="Generate browsable .empirica/ markdown files from git notes"
    )
    artifacts_parser.add_argument(
        "--output-dir", help="Output directory (default: .empirica/, or .empirica/okf/ for OKF)"
    )
    artifacts_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    artifacts_parser.add_argument(
        "--format",
        choices=["audit", "okf"],
        default="audit",
        help="Bundle format: 'audit' = browsable per-type markdown (default); "
        "'okf' = Open Knowledge Format bundle (one concept per artifact, portable/AI-friendly)",
    )
    artifacts_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")
