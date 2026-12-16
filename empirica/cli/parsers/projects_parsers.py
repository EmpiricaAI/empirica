"""CLI parsers for the bulk-project verbs (v0.5).

projects-discover  — walk the filesystem looking for .empirica/ directories
projects-list      — list discovered projects (cached or fresh-scanned)
projects-sync     — discover, upsert the registry and register on Cortex in one verb

See docs/specs/PROPOSAL_BULK_PROJECT_LINK.md (not in this repo) (mirrored from
empirica-extension/docs/v0.5-BULK-PROJECT-LINK.md) for the design rationale.
"""

from __future__ import annotations


def add_projects_parsers(subparsers) -> None:
    """Register the bulk-project verbs on the top-level subparsers."""
    _add_history_import_parser(subparsers)

    # ── projects-discover ──────────────────────────────────────────────
    discover = subparsers.add_parser(
        "projects-discover",
        help="Walk filesystem for .empirica/ directories and emit a manifest.",
        description=(
            "Find all local Empirica projects by walking from one or more roots. "
            "Outputs a manifest (yaml/json) describing each discovered project's "
            "path, name, and git remote URL. projects-sync runs this walk and "
            "then registers the projects on Cortex in one shot."
        ),
    )
    discover.add_argument(
        "--root",
        action="append",
        dest="roots",
        help="Root directory to walk (default: $HOME). Repeatable.",
    )
    discover.add_argument(
        "--max-depth",
        type=int,
        default=5,
        help="Maximum walk depth from each root (default: 5).",
    )
    discover.add_argument(
        "--include-hidden",
        action="store_true",
        help="Walk hidden directories (default: skip).",
    )
    discover.add_argument(
        "--output",
        choices=["yaml", "json"],
        default="yaml",
        help="Output format (default: yaml).",
    )
    discover.add_argument(
        "--manifest",
        default=None,
        help=(
            "Write manifest to this path (default: ~/.empirica/discovered_projects.yaml). "
            "Use '-' to write to stdout only."
        ),
    )
    discover.add_argument(
        "--register",
        nargs="?",
        const="*",
        default=None,
        metavar="NAME",
        help=(
            "After scanning, upsert each discovered project into "
            "~/.empirica/registry.yaml (the daemon's served set). Idempotent — "
            "matches on project_id. Pass NAME to register a single project "
            "by directory basename or project.yaml name (e.g. `--register "
            "empirica-mesh-support`); pass no value to register all "
            "discovered projects. (v1.9.6+)"
        ),
    )
    discover.add_argument(
        "--prune",
        action="store_true",
        help=(
            "Only with --register (no NAME): also remove registry entries "
            "whose path no longer exists or no longer contains .empirica/."
        ),
    )

    # ── daemon-list ────────────────────────────────────────────────────
    daemon_list = subparsers.add_parser(
        "daemon-list",
        help="List projects registered with the local daemon (~/.empirica/registry.yaml).",
        description=(
            "Print the contents of ~/.empirica/registry.yaml — the set of "
            "projects the local `empirica serve` daemon is willing to route "
            "?project_id= requests to. Populate via `empirica projects-discover "
            "--register` or hand-edit the YAML. (v1.9.6+)"
        ),
    )
    daemon_list.add_argument(
        "--output",
        choices=["yaml", "json", "table"],
        default="table",
        help="Output format (default: table).",
    )

    # ── daemon-grant / daemon-deny / daemon-grants-list ────────────────
    # UI-prompted-token credential grant flow (goal 167fc8d4). The
    # extension calls /api/v1/credentials/grant/request and shows the
    # user the printed user_code; the user approves out-of-band via
    # these verbs.
    daemon_grant = subparsers.add_parser(
        "daemon-grant",
        help="Approve a pending credential grant requested by the extension.",
        description=(
            "Approve a pending /api/v1/credentials/grant/request by user_code. "
            "The extension's next poll will receive the credentials snapshot "
            "exactly once. Pair with the daemon's stdout — `empirica serve` "
            "prints the user_code when the extension begins the grant flow."
        ),
    )
    daemon_grant.add_argument(
        "user_code",
        help="The short code printed by `empirica serve` (e.g. AB23-CDEF).",
    )
    daemon_grant.add_argument(
        "--output",
        choices=["human", "json"],
        default="human",
        help="Output format (default: human).",
    )

    daemon_deny = subparsers.add_parser(
        "daemon-deny",
        help="Deny a pending credential grant requested by the extension.",
        description=(
            "Deny a pending /api/v1/credentials/grant/request by user_code. "
            "The extension's next poll will see status=denied; the grant "
            "record is then consumed (one-shot)."
        ),
    )
    daemon_deny.add_argument(
        "user_code",
        help="The short code printed by `empirica serve`.",
    )
    daemon_deny.add_argument(
        "--output",
        choices=["human", "json"],
        default="human",
        help="Output format (default: human).",
    )

    daemon_grants_list = subparsers.add_parser(
        "daemon-grants-list",
        help="List current daemon credential grant records on disk.",
        description=(
            "Show pending and recently-decided credential grant records "
            "under ~/.empirica/daemon_grants/. Useful for forensics after "
            "an unfamiliar prompt appeared in the daemon's stdout."
        ),
    )
    daemon_grants_list.add_argument(
        "--output",
        choices=["table", "json"],
        default="table",
        help="Output format (default: table).",
    )

    # ── projects-list ──────────────────────────────────────────────────
    listing = subparsers.add_parser(
        "projects-list",
        help="List discovered local Empirica projects.",
        description=(
            "Read the cached discovery manifest and print it. Falls back to a "
            "fresh discover scan if no cache exists. Same shape as projects-discover "
            "for parity with extension consumers."
        ),
    )
    listing.add_argument(
        "--output",
        choices=["yaml", "json", "table"],
        default="table",
        help="Output format (default: table).",
    )
    listing.add_argument(
        "--manifest",
        default=None,
        help="Read manifest from this path (default: ~/.empirica/discovered_projects.yaml).",
    )
    listing.add_argument(
        "--refresh",
        action="store_true",
        help="Force a fresh discover scan even if cache exists.",
    )

    # ── projects-sync ─────────────────────────────────────────────────
    # Master command collapsing projects-discover → registry.yaml upsert →
    # Cortex POST into one verb. Mirrors the `listener on/off` and
    # `mailbox reply` AI-ergonomic pattern: AI-as-primary-CLI-user, single
    # verb hides the multi-step protocol. The individual verbs stay as
    # power-user surface for fine control.
    sync = subparsers.add_parser(
        "projects-sync",
        aliases=["project-sync"],
        help=(
            "One-shot: walk filesystem → upsert ~/.empirica/registry.yaml → "
            "register on Cortex. Idempotent. Use --no-cortex for offline, "
            "--no-write for pure preview, --dry-run for full preview. "
            "(Alias: project-sync.)"
        ),
        description=(
            "Master command for end-to-end project sync: "
            "`empirica projects-discover --register [--prune]` followed by "
            "registering each project on Cortex, in one verb with one set of "
            "flags. Default: full pipeline "
            "(walk filesystem, write manifest cache, upsert registry.yaml, "
            "POST each to Cortex). Phase-skip flags peel off as needed. "
            "One verb hides the multi-step protocol; `projects-discover` and "
            "`project-register` (one project) remain as the power-user surface "
            "for fine-grained control.\n\n"
            "Exit status is meaningful: 0 only when every phase that ran "
            "succeeded, 1 on any failure or partial failure. Under "
            "`--output json` the failure path emits JSON too, so a caller never "
            "has to parse human text to find out what went wrong."
        ),
    )
    sync.add_argument(
        "--root",
        action="append",
        dest="roots",
        help="Root directory to walk (default: $HOME). Repeatable.",
    )
    sync.add_argument(
        "--max-depth",
        type=int,
        default=5,
        help="Maximum walk depth from each root (default: 5).",
    )
    sync.add_argument(
        "--include-hidden",
        action="store_true",
        help="Walk hidden directories during discovery (default: skip).",
    )
    sync.add_argument(
        "--include",
        action="append",
        dest="includes",
        default=None,
        help=(
            "Regex matched against project name OR path during Cortex POST. "
            "Repeatable — multi --include is OR. Doesn't affect discovery "
            "or registry.yaml — only filters what gets registered on Cortex."
        ),
    )
    sync.add_argument(
        "--exclude",
        action="append",
        dest="excludes",
        default=None,
        help=(
            "Regex matched against project name OR path during Cortex POST. "
            "Repeatable — multi --exclude is OR (project dropped if ANY "
            "pattern matches). Applied after --include."
        ),
    )
    sync.add_argument(
        "--no-cortex",
        action="store_true",
        help=(
            "Stop after registry.yaml write. Use when Cortex is down, "
            "offline-first setup, or when you only need the daemon's served "
            "set populated."
        ),
    )
    sync.add_argument(
        "--no-write",
        action="store_true",
        help=(
            "Pure discover-only preview. Don't write the manifest cache, "
            "don't upsert registry.yaml, don't POST to Cortex. Equivalent "
            "to `--dry-run` for the discover phase only."
        ),
    )
    sync.add_argument(
        "--prune",
        action="store_true",
        help=(
            "Remove stale entries from registry.yaml (projects no longer "
            "present on disk). Off by default — keeps the registry "
            "additive-only unless explicitly asked."
        ),
    )
    sync.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Full pipeline preview: walk, show what would be written/"
            "registered, but make no changes (no manifest write, no "
            "registry upsert, no Cortex POST). Strongest no-op flag."
        ),
    )
    sync.add_argument(
        "--publish",
        action="store_true",
        help=(
            "Phase 4: provision a managed Forgejo remote for each registered "
            "project and push it, via the same machinery as `forgejo-publish`. "
            "OPT-IN — creating repositories on shared infrastructure is never a "
            "side effect of a sync. Honours --dry-run, which previews the "
            "projects by NAME so a scratch directory nobody meant to publish is "
            "visible before it is."
        ),
    )
    sync.add_argument(
        "--cortex-url",
        default=None,
        help="Override Cortex base URL (default: $CORTEX_REMOTE_URL).",
    )
    sync.add_argument(
        "--api-key",
        default=None,
        help="Override the Cortex bearer (default: the OAuth sign-in from `empirica auth login`).",
    )
    sync.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Per-request timeout for Cortex POSTs in seconds (default: 10).",
    )
    sync.add_argument(
        "--force-metadata-update",
        action="store_true",
        help=(
            "Set `force_metadata_update: true` in each Cortex request body, "
            "asking Cortex to backfill UUID-shaped placeholder names + empty "
            "repo_urls on already-existing rows. Useful when Cortex has "
            "stale metadata that should be refreshed from local."
        ),
    )
    sync.add_argument(
        "--output",
        choices=["human", "json"],
        default="human",
        help="Output format for the summary (default: human).",
    )

    # ── projects-unregister ────────────────────────────────────────────
    unreg = subparsers.add_parser(
        "projects-unregister",
        help="Unregister a project from Cortex (soft archive by default; --purge to hard-delete).",
        description=(
            "Soft archive (default): sets is_archived=true + archived_at "
            "on the cortex project row, removes the project_id from the "
            "caller's user.project_ids so it stops surfacing in roster / "
            "threads projections. Proposals, artifacts and historical records stay "
            "readable for audit. Reversible by re-running `project-register` "
            "on the same project.\n\n"
            "Hard purge (--purge --confirm): deletes the project row and "
            "cascade-deletes proposals, artifacts and historical records owned by it. "
            "Irreversible. Requires --confirm to actually execute."
        ),
    )
    unreg.add_argument(
        "--project-id",
        default=None,
        help="Cortex project UUID. Mutually exclusive with --slug; one of them or .empirica/project.yaml required.",
    )
    unreg.add_argument(
        "--slug",
        default=None,
        help="Project slug (resolves on the cortex side against caller's projects).",
    )
    unreg.add_argument(
        "--purge",
        action="store_true",
        help="Hard-delete instead of soft-archive. Cascade-deletes proposals, artifacts and historical records. Requires --confirm.",
    )
    unreg.add_argument(
        "--confirm",
        action="store_true",
        help="Required with --purge — acknowledge the destructive operation.",
    )
    unreg.add_argument(
        "--local",
        action="store_true",
        help="Remove projects from THIS machine: global_projects, the entity_registry mirror and the "
        "~/.empirica/registry.yaml entry (an entry only in registry.yaml is found too), then, when this machine is "
        "signed in to Cortex, soft-archive them there (--no-cortex keeps it local). --project-id takes a comma-separated list. "
        "PREVIEWS unless --apply; refuses the whole batch if any id is unknown or still referenced "
        "(entity_memberships, entity_artifacts, instance_bindings, global_sessions, engagements, or Qdrant "
        "collections; an unreachable Qdrant is unknown, not zero); --apply writes an audit row (registry_audit) "
        "holding each row's snapshot.",
    )
    unreg.add_argument(
        "--apply",
        action="store_true",
        help="With --local: actually remove the rows (default is a preview).",
    )
    unreg.add_argument(
        "--no-cortex",
        action="store_true",
        help="With --local --apply: do not archive on Cortex even when signed in.",
    )
    unreg.add_argument(
        "--cortex-url",
        default=None,
        help="Override Cortex base URL.",
    )
    unreg.add_argument(
        "--api-key",
        default=None,
        help="Override Cortex API key.",
    )
    unreg.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="HTTP timeout in seconds (default: 10).",
    )
    unreg.add_argument(
        "--output",
        choices=["human", "json"],
        default="human",
        help="Output format (default: human).",
    )


def _add_history_import_parser(subparsers) -> None:
    hist = subparsers.add_parser(
        "history-import",
        help="Copy your local history (artifacts, goals, calibration) from an old practice into this one",
        description=(
            "Copies, never moves. Artifacts go by the old project, whoever wrote them; sessions and calibration only "
            "for the old practitioner's own sessions, so other practitioners who wrote into the same store keep "
            "theirs. project_id and ai_id are rewritten to this practice's. Ids are kept; a row already here is kept, "
            "not overwritten; a re-run adds nothing. The old store is opened read-only. Previews unless --apply, which "
            "backs up this practice's store first. Derived models (code, concept graph) and git notes are not copied. "
            "Import into a practice that starts on a fresh store: one re-keyed in place over its old store keeps those rows "
            "under the old project_id, which the result reports (under_old_project_id)."
        ),
    )
    hist.add_argument("--from", dest="from_path", required=True, help="The old practice's directory")
    hist.add_argument("--into", default=None, help="The practice to copy into (default: the current directory's)")
    hist.add_argument("--apply", action="store_true", help="Copy (default: preview only)")
    hist.add_argument(
        "--types",
        default=None,
        help="Comma-separated artifact types to copy: finding, unknown, dead_end, mistake, assumption, decision, source, "
        "goal (default: all, plus the practice's lessons, falsifiers and handoffs)",
    )
    hist.add_argument(
        "--no-calibration",
        action="store_true",
        help="Copy artifacts only: leave sessions, transactions and calibration behind",
    )
    hist.add_argument("--output", choices=["human", "json"], default="human")
