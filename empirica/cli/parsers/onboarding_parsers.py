"""Onboarding command parsers."""


def add_onboarding_parsers(subparsers):
    """Add onboarding command parsers"""
    # Onboard command - interactive introduction to Empirica
    onboard_parser = subparsers.add_parser(
        "onboard", help="Interactive introduction to Empirica (recommended for first-time users)"
    )
    onboard_parser.add_argument(
        "--ai-id",
        default=None,
        help="AI identifier (optional, derives from project basename or .empirica/project.yaml)",
    )

    # Plugin sync - re-sync the installed CC plugin when it drifts behind the
    # running empirica version (closes the deploy-staleness gap that strands
    # hook fixes in the package until a manual setup-claude-code --force).
    plugin_sync_parser = subparsers.add_parser(
        "plugin-sync",
        help="Re-sync the installed Claude Code plugin if it has drifted behind the running empirica version",
        description="Lightweight in-place re-copy of the bundled plugin files into "
        "~/.claude/plugins/local/empirica/ when the installed copy's version stamp "
        "differs from the running empirica version. Run automatically by session-init "
        "at SessionStart so a pip upgrade's hook fixes reach running CC sessions without "
        "a full setup-claude-code. Use --force to sync unconditionally.",
    )
    plugin_sync_parser.add_argument("--force", action="store_true", help="Sync even if the version stamp matches")
    plugin_sync_parser.add_argument(
        "--ai-id",
        help="The practice this sync is performed FOR, when the caller knows it. See `setup --help`.",
    )
    plugin_sync_parser.add_argument(
        "--quiet", action="store_true", help="Suppress the human status line (still exits non-zero on error)"
    )
    plugin_sync_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Harness setup. `setup` is the canonical, harness-NEUTRAL name; the original
    # `setup-claude-code` stays as an alias so nothing breaks.
    #
    # The rename is not cosmetic: the verb name leaks "claude-code" into MODEL-FACING
    # prose — hook error strings and skill docs that other harnesses vendor verbatim —
    # so every non-Claude harness inherited our harness name. Fixing it once here
    # de-Claudes it everywhere with no local drift (ecodex prop_vree44a2).
    #
    # `setup`, not `init`: `project-init` already exists and means something else
    # (create a project), whereas this configures the surrounding harness.
    setup_cc_parser = subparsers.add_parser(
        "setup",
        aliases=["setup-claude-code"],
        help="Configure harness integration (hooks, system prompt)",
        description="""
Configure this machine's AI harness to run Empirica.

Scope: machine-wide by default (--scope user: every Claude Code session, set up under
~/.claude). --scope project sets Empirica up in the current git repository only:
hooks in its .claude/settings.local.json, the prompt imported from its CLAUDE.md,
nothing under ~/.claude. --uninstall plans the removal for the same scope; --apply runs it.

Which harness: --harness, else $EMPIRICA_HARNESS (the same signal the hooks
read), else claude-code. A harness with no writer is REFUSED by name and
nothing is written — it used to install Claude Code's surface regardless and
report success, which on any other harness configured a path that harness
never loads.

Supported today: claude-code. For Claude Code, this command:

1. Installs the empirica plugin to ~/.claude/plugins/local/
2. Configures CLAUDE.md system prompt in ~/.claude/
3. Sets up hooks in settings.json:
   - Sentinel gate (blocks praxic tools until CHECK passes)
   - Pre/post compact (epistemic state persistence)
   - Session lifecycle (init, end, subagent tracking)

Run this after 'brew install empirica' or 'pip install empirica'.
        """,
    )
    setup_cc_parser.add_argument(
        "--harness",
        help=(
            "Which harness to configure (default: $EMPIRICA_HARNESS, else claude-code). "
            "Supported: claude-code. Others are refused by name rather than silently "
            "handed Claude Code's files."
        ),
    )
    setup_cc_parser.add_argument("--force", action="store_true", help="Reinstall plugin even if it already exists")
    setup_cc_parser.add_argument(
        "--scope",
        choices=["user", "project"],
        default="user",
        help="user (default): Empirica in every Claude Code session on this machine, set up under ~/.claude. "
        "project: only in this git repository; hooks go into its .claude/settings.local.json, the prompt is imported "
        "from its CLAUDE.md, and nothing under ~/.claude changes",
    )
    setup_cc_parser.add_argument(
        "--ai-id",
        help=(
            "The practice this deploy is performed FOR, when the caller knows it "
            "(a single-practice box, or a script that was told). Recorded in the "
            "plugin's writer stamp. Left off on a multi-practice box: a fleet deploy "
            "is run by an operator, not by a practice, and a guessed name there is "
            "worse than none — the stamp records user@host either way."
        ),
    )
    setup_cc_parser.add_argument(
        "--skip-credentials",
        action="store_true",
        help="No effect any more: setup asks no questions since 1.20.11. Sign in to Cortex with `empirica auth login`",
    )
    setup_cc_parser.add_argument(
        "--skip-listener-service",
        action="store_true",
        help="Skip installing the persistent listener service "
        "(systemd-user / launchd). Use when you want session-only Monitor.",
    )
    # Tenant metadata escape hatches — override the cortex tenant-metadata fetch
    # field-by-field. Useful when running setup-claude-code without cortex
    # creds, or pre-baking tenant identity into a fleet image.
    setup_cc_parser.add_argument(
        "--org-id", default=None, help="Override tenant org_id (skip cortex tenant-metadata fetch for this field)"
    )
    setup_cc_parser.add_argument(
        "--tenant-slug", default=None, help="Override tenant_slug (skip cortex tenant-metadata fetch for this field)"
    )
    setup_cc_parser.add_argument(
        "--mesh-id-prefix",
        default=None,
        help="Override mesh_id_prefix (skip cortex tenant-metadata fetch for this field)",
    )
    setup_cc_parser.add_argument(
        "--shared-repo",
        action="store_true",
        help="Mark this practice repo as shared by several people (seats: per-clone): each person's seat lives in their "
        "clone's untracked .empirica/project.local.yaml (optional)",
    )
    setup_cc_parser.add_argument(
        "--skip-claude-md", action="store_true", help="Skip CLAUDE.md installation (keep existing system prompt)"
    )
    setup_cc_parser.add_argument(
        "--output", choices=["human", "json"], default="human", help="Output format (default: human)"
    )
    setup_cc_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    # ENP Setup command - initialize ENP watcher infrastructure
    enp_parser = subparsers.add_parser(
        "enp-setup",
        help="Initialize the Epistemic Network Protocol (ENP) watcher",
        description="""
Initialize the ENP watcher — monitors shared git repos for changes
and notifies AI sessions when relevant files update.

This command:
1. Creates ~/.empirica/enp/ directory
2. Copies config template (edit to add your repos and ntfy topics)
3. Initializes watcher state from current repo HEADs
4. Shows cron setup instructions
5. Shows hook registration instructions

The watcher runs via cron (every 5 min) and writes pending notifications.
SessionStart and PostToolUse hooks surface these to Claude at natural points.
        """,
    )
    enp_parser.add_argument(
        "--output", choices=["human", "json"], default="human", help="Output format (default: human)"
    )

    # Release command - thin wrapper around scripts/release.py
    release_parser = subparsers.add_parser(
        "release",
        help="Run the release pipeline (wraps scripts/release.py)",
        description="""
Thin wrapper around scripts/release.py for the Empirica release pipeline.
Does NOT require PREFLIGHT/POSTFLIGHT (mechanical pipeline, work_type=release).

Recommended flow:
  empirica release --prepare          # merge, build, test
  (review artifacts, smoke test)
  empirica release --publish          # push to all channels

One-shot:
  empirica release                    # prepare + publish
  empirica release --dry-run          # preview without executing
        """,
    )
    release_parser.add_argument("--dry-run", action="store_true", help="Preview changes without executing")
    release_parser.add_argument(
        "--prepare", action="store_true", help="Merge to main, build, and test — but do NOT publish"
    )
    release_parser.add_argument(
        "--publish", action="store_true", help="Publish a prepared release (requires --prepare to have been run first)"
    )
    release_parser.add_argument(
        "--version-only",
        action="store_true",
        help="Update version strings only (no build/publish). Requires --old-version.",
    )
    release_parser.add_argument("--old-version", help="Previous version for broad sweep replacement (e.g. 1.5.6)")

    # Diagnose command - check Empirica + Claude Code integration health
    diagnose_parser = subparsers.add_parser(
        "diagnose",
        help="Check Empirica + Claude Code integration health (run this when statusline isn't showing)",
        description="""
Walks through the Empirica + Claude Code integration step-by-step and
reports PASS / FAIL / WARN with an actionable hint per check. Designed
for the recurring "I installed it but the statusline isn't showing"
class of question.

Checks:
  - Python version
  - empirica CLI on PATH
  - Claude Code config dir (~/.claude/ or $CLAUDE_CONFIG_DIR)
  - Plugin files installed in ~/.claude/plugins/local/empirica/
  - settings.json present and valid JSON
  - statusLine block configured
  - Hooks registered (PreToolUse, PreCompact, PostCompact, SessionStart)
  - Local marketplace registered
  - Statusline script runnable + produces output
  - Active session in current project

Exit codes:
  0  - all checks passed
  1  - one or more FAIL checks
  2  - one or more WARN checks (no FAIL)
        """,
    )
    diagnose_parser.add_argument(
        "--output", choices=["human", "json"], default="human", help="Output format (default: human)"
    )
    diagnose_parser.add_argument(
        "--frontend",
        choices=["claude-code", "ecodex"],
        default="claude-code",
        help=(
            "Which frontend to diagnose (default: claude-code). "
            "'ecodex' runs the ecodex-specific check set: codex-empirica-plugin "
            "install, statusline runtime stdin wiring, codex-empirica-translator "
            "on 127.0.0.1:18080, curated provider env_keys, Rust cargo fmt+check."
        ),
    )
    diagnose_parser.add_argument(
        "--fast",
        action="store_true",
        help=(
            "Skip slow checks (cargo check). Useful for the /diagnose skill's "
            "interactive walk-through; CI can leave this off."
        ),
    )

    # Doctor command - Desktop + general install health (sibling of diagnose)
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Check Empirica install health (Desktop + general — .empirica/, git remote, Cortex reachability)",
        description="""
Frontend-agnostic health check for Empirica installs. Sibling of `diagnose`
(which is Claude Code-centric).

Checks:
  - Python version
  - empirica CLI on PATH
  - .empirica/ folder presence + structure
  - git repo + remote configured (sync_push prereq)
  - sync state (are epistemic notes replicated to the notes remote)
  - Cortex reachability (CORTEX_URL env or default)

Exit codes:
  0  - all checks passed
  1  - one or more FAIL checks
  2  - one or more WARN checks (no FAIL)
        """,
    )
    doctor_parser.add_argument(
        "--output",
        choices=["human", "json"],
        default=None,
        help=(
            "Output format. Default: human on a terminal, json when piped (AI "
            "sessions call it through a pipe, so they keep getting json)."
        ),
    )
    setup_cc_parser.add_argument(
        "--uninstall",
        action="store_true",
        help=(
            "Undo what setup wrote: remove the plugin dir and our own files, strip our keys from "
            "the configs Claude Code owns. PLAN ONLY unless --apply. The @include line in your own "
            "~/.claude/CLAUDE.md is reported, never removed."
        ),
    )
    setup_cc_parser.add_argument(
        "--apply",
        action="store_true",
        help="REQUIRES --uninstall: actually remove (without --apply, --uninstall only prints the plan). Refused on its own — install has no dry-run.",
    )

    doctor_parser.add_argument(
        "--deploy-gaps",
        action="store_true",
        help=(
            "Only the deploy-gap checks: unreleased commits, CLI-vs-checkout, plugin "
            "freshness - one readable answer to 'what is committed but not "
            "live on this box'"
        ),
    )
    doctor_parser.add_argument(
        "--strict-warn",
        action="store_true",
        help="Exit code 2 when any WARN check fires (default: only FAIL fires non-zero exit)",
    )
    # The reconciliation lands as a doctor FLAG rather than a new verb: doctor
    # already owns "is this practice healthy", and pairing the check with its
    # remedy in one place is what stops an operator finding the diagnosis and
    # having to hunt the cure. (Standing steer: the default answer to a new verb
    # is no.)
    doctor_parser.add_argument(
        "--reconcile-notes",
        action="store_true",
        help=(
            "Repair historical notes/sqlite divergence: archive notes for artifacts sqlite no "
            "longer has, stamp resolutions notes never received. DRY-RUN unless --apply."
        ),
    )
    doctor_parser.add_argument(
        "--scrub-secrets",
        action="store_true",
        help=(
            "Remove credentials already stored in this project's artifacts: SQLite rows, git notes and Qdrant payloads "
            "(write-time redaction only stops new ones). DRY-RUN unless --apply. Never touches another practice."
        ),
    )
    doctor_parser.add_argument(
        "--reconcile-sessions",
        action="store_true",
        help=(
            "Close the workspace registry's session rows that ended without being closed: the session ended in its "
            "practice, is absent from it, or the practice is gone from disk. A database that cannot be read is left "
            "as it is. DRY-RUN unless --apply."
        ),
    )
    doctor_parser.add_argument(
        "--include-global",
        action="store_true",
        help="WITH --scrub-secrets: also scrub the shared Qdrant collections (global_learnings, epistemic_events).",
    )
    doctor_parser.add_argument(
        "--apply",
        action="store_true",
        help="REQUIRES --reconcile-notes, --reconcile-sessions or --scrub-secrets: actually write (without --apply you get the plan). Refused on its own — the health report never writes.",
    )
