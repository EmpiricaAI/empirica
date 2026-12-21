"""
CLI Core - Main entry point and argument parsing for Empirica CLI

This module provides the main() function and argument parser setup.
Parser definitions are modularized in the parsers/ subdirectory.
"""

import argparse
import json
import re
import sys
import time

from .cli_utils import handle_cli_error
from .command_handlers import *  # noqa: F403 — re-exports all command handlers by design
from .command_handlers.domain_commands import (
    handle_domain_validate_command,
)
from .command_handlers.edit_verification_command import handle_edit_with_confidence_command
from .command_handlers.issue_capture_commands import (
    handle_issue_export_command,
    handle_issue_handoff_command,
    handle_issue_list_command,
    handle_issue_resolve_command,
    handle_issue_show_command,
    handle_issue_stats_command,
)
from .command_handlers.resolve_command import handle_resolve_command
from .command_handlers.utility_commands import (
    handle_efficiency_report,
    handle_qdrant_cleanup_command,
    handle_qdrant_status_command,
)


class GroupedHelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Argparse formatter that groups Empirica's subcommands by category.

    Empirica has 180+ CLI commands across 26 categories. The default
    argparse subcommand listing renders all of them in a flat,
    impossible-to-scan list. This formatter overrides _format_action
    to render only a curated "Core Commands" view (~25 high-traffic
    commands grouped under Workflow / Epistemic Artifacts / Goals /
    Context / Monitoring), with a footer pointing users to
    `empirica help <category>` for the full enumeration.

    Inherits RawDescriptionHelpFormatter so the multi-line program
    description survives without word-wrap mangling. Used as the
    `formatter_class` of the top-level argparse parser in
    `cli_core.py:create_parser`.
    """

    def _format_action(self, action):
        """Format action with grouped subcommands by category."""
        try:
            if isinstance(action, argparse._SubParsersAction):
                # Compact default help — show core commands only
                # Full list available via 'empirica help <category>'
                parts = [
                    "\nCore Commands:\n",
                    "=" * 60 + "\n",
                    "\n  Workflow:\n",
                    "    preflight-submit           Start measurement transaction\n",
                    "    check-submit (check)      Gate: ready to act?\n",
                    "    postflight-submit          Close transaction, measure learning\n",
                    "\n  Epistemic Artifacts (record what you learn):\n",
                    "    finding-log                What was learned\n",
                    "    unknown-log                What needs investigation\n",
                    "    deadend-log                Approach that didn't work\n",
                    "    mistake-log                Error to avoid in future\n",
                    "    assumption-log             Unverified belief\n",
                    "    decision-log               Choice with rationale\n",
                    "\n  Correction (beliefs have a lifecycle — retract what turns out wrong):\n",
                    "    finding-resolve            Claim now stale, superseded, or FALSE\n",
                    "    unknown-resolve            Question now answered\n",
                    "    resolve-artifacts          Batch: close a connected cluster\n",
                    "    delete-artifacts           Batch: remove true noise (dry-run default)\n",
                    "    update-artifacts           Batch: fix wrong metadata (impact, provenance)\n",
                    "\n  Knowledge Sources (external material + lifecycle):\n",
                    "    source-add                 Register a source (doc/url/paper)\n",
                    "    sources-map                Sources graph (--global for mesh)\n",
                    "    sources-check              Detect stale / broken sources\n",
                    "    source-update              Re-fetch + refresh a stale source\n",
                    "\n  Goals:\n",
                    "    goals-create (gc)          Create a goal\n",
                    "    goals-list (gl)            List goals\n",
                    "    goals-complete             Mark goal done\n",
                    "\n  Context:\n",
                    "    session-create             Start session\n",
                    "    project-bootstrap          Load project context\n",
                    "    project-switch             Switch active project\n",
                    "    project-search             Search knowledge (Qdrant)\n",
                    "\n  Monitoring:\n",
                    "    calibration-report         Calibration accuracy\n",
                    "    compliance-report          Release-readiness checks\n",
                    "    profile-status              Artifact counts + drift\n",
                    "\n" + "=" * 60 + "\n",
                    "\n240+ commands in 26 categories. To explore:\n",
                    "  empirica help                  Show all commands by category\n",
                    "  empirica <command> --help      Detailed help for one command\n",
                ]
                return "".join(parts)
        except Exception:
            pass

        return super()._format_action(action)


# Import all parser modules
from empirica.cli.command_handlers.bus_commands import (
    handle_bus_dispatch_command,
    handle_bus_instances_command,
    handle_bus_register_command,
    handle_bus_status_command,
    handle_bus_subscribe_command,
)

from .command_handlers.architecture_commands import (
    handle_assess_compare_command,
    handle_assess_component_command,
    handle_assess_directory_command,
)
from .command_handlers.auth_commands import handle_auth_group_command
from .command_handlers.bootstrap_context_commands import handle_bootstrap_context_command
from .command_handlers.chat_commands import handle_chat_command
from .command_handlers.cockpit_commands import (
    handle_instance_group_command,
    handle_listener_group_command,
    handle_loop_group_command,
    handle_sentinel_group_command,
    handle_sentinel_pause_command,
    handle_sentinel_resume_command,
    handle_tui_command,
)
from .command_handlers.cockpit_commands import (
    handle_status_command as handle_cockpit_status_command,
)
from .command_handlers.concept_graph_commands import (
    handle_concept_build,
    handle_concept_related,
    handle_concept_stats,
    handle_concept_top,
)
from .command_handlers.docs_commands import handle_docs_assess, handle_docs_explain
from .command_handlers.docs_link_check_commands import handle_docs_link_check_command
from .command_handlers.history_import_commands import handle_history_import_command
from .command_handlers.mailbox_commands import handle_mailbox_group_command
from .command_handlers.memory_commands import (
    handle_memory_prime_command,
    handle_memory_report_command,
    handle_memory_scope_command,
    handle_memory_value_command,
    handle_pattern_check_command,
    handle_session_rollup_command,
)
from .command_handlers.mesh_agreements_commands import handle_mesh_agreements_group_command
from .command_handlers.mesh_commands import handle_mesh_group_command
from .command_handlers.message_commands import (
    handle_message_channels_command,
    handle_message_cleanup_command,
    handle_message_inbox_command,
    handle_message_read_command,
    handle_message_reply_command,
    handle_message_send_command,
    handle_message_thread_command,
)
from .command_handlers.module_commands import handle_module_group_command
from .command_handlers.practice_context_commands import handle_practice_context_command
from .command_handlers.practice_state_commands import handle_practice_group_command
from .command_handlers.query_commands import handle_query_command
from .command_handlers.release_commands import handle_release_command, handle_release_ready_command
from .command_handlers.rust_docs_commands import handle_rust_docs_assess
from .command_handlers.sentinel_commands import (
    handle_sentinel_check_command,
    handle_sentinel_load_profile_command,
    handle_sentinel_orchestrate_command,
    handle_sentinel_status_command,
)
from .command_handlers.trajectory_commands import (
    handle_trajectory_backfill as handle_trajectory_backfill_command,
)
from .command_handlers.trajectory_commands import (
    handle_trajectory_show as handle_trajectory_show_command,
)
from .command_handlers.trajectory_commands import (
    handle_trajectory_stats as handle_trajectory_stats_command,
)
from .parsers import (
    add_architecture_parsers,
    add_auth_parsers,
    add_bus_parsers,
    add_cascade_parsers,
    add_chat_parsers,
    add_checkpoint_parsers,
    add_cockpit_launcher_parsers,
    add_cockpit_parsers,
    add_concept_graph_parsers,
    add_config_parsers,
    add_domain_parsers,
    add_edit_verification_parsers,
    add_epistemics_parsers,
    add_investigation_parsers,
    add_issue_capture_parsers,
    add_lesson_parsers,
    add_mailbox_parsers,
    add_memory_parsers,
    add_mesh_parsers,
    add_message_parsers,
    add_module_parsers,
    add_monitor_parsers,
    add_notify_parsers,
    add_onboarding_parsers,
    add_practice_parsers,
    add_profile_parsers,
    add_projects_parsers,
    add_provision_practice_parsers,
    add_query_parsers,
    add_release_parsers,
    add_resolve_parser,
    add_scan_parsers,
    add_sentinel_parsers,
    add_serve_parsers,
    add_session_parsers,
    add_skill_parsers,
    add_trajectory_parsers,
    add_user_interface_parsers,
    add_utility_parsers,
    add_visibility_parsers,
    add_vision_parsers,
    add_voice_parsers,
)


def _get_version():
    """Get Empirica version with additional info"""
    try:
        import empirica

        version = empirica.__version__

        # Add Python version and install location
        import sys

        python_version = f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        install_path = empirica.__file__.rsplit("/", 2)[0] if "/" in empirica.__file__ else empirica.__file__

        # WHICH copy, said out loud. A pipx snapshot and a working tree report the
        # SAME version number while the code differs by any number of unreleased
        # commits, so the number is not evidence about what is running — and the path
        # alone does not say whether it is a copy or the tree, which is the question
        # someone testing a fix is actually asking.
        mode = "copy (snapshot — unreleased commits in a checkout are NOT here)"
        if "site-packages" not in install_path and "dist-packages" not in install_path:
            mode = "editable/source"

        out = f"{version}\n{python_version}\nInstall: {install_path}\nMode: {mode}"
        divergence = _import_path_divergence(install_path)
        if divergence:
            out += f"\n{divergence}"
        return out
    except Exception:
        return "1.0.5 (version info unavailable)"


def _import_path_divergence(cli_install_path: str) -> str | None:
    """Warn when the ambient `python3` imports a DIFFERENT empirica than this CLI.

    The Mode line above answers "what is this binary?" and cannot answer "what
    does `import empirica` get?", because it runs inside the binary's own
    interpreter. On a box with both a pipx snapshot and an editable checkout
    those are two different codebases under one name, same shell, same PATH:

        empirica --version           -> Mode: copy (pipx snapshot)
        python3 -c "import empirica" -> the checkout on develop

    Every python-level verification — a pytest run, a subprocess probe, an MCP
    server importing empirica — can then silently exercise the OTHER codebase
    from the one the Mode line just described. Two practitioners hit this from
    opposite sides within days: one verified uncommitted fixes through the
    snapshot CLI and read pre-fix behaviour as the fix failing; the other
    diagnosed against the checkout while the CLI ran the release.

    WARN, never fail: editable-import beside snapshot-CLI is a normal dev state.
    Not knowing is the defect. Same posture as doctor's CLI-matches-checkout.

    Fail-soft and bounded — a diagnostic that hangs on a slow interpreter is
    worse than one that stays quiet.
    """
    import shutil
    import subprocess
    import sys

    def _probe_root(interpreter: str, cwd: str | None) -> str | None:
        """Where `import empirica` lands for this interpreter FROM this cwd."""
        try:
            probe = subprocess.run(
                [interpreter, "-c", "import empirica,sys; sys.stdout.write(empirica.__file__)"],
                capture_output=True,
                text=True,
                timeout=5,
                cwd=cwd,
            )
        except Exception:
            return None
        if probe.returncode != 0 or not probe.stdout.strip():
            return None
        other = probe.stdout.strip()
        return other.rsplit("/", 2)[0] if "/" in other else other

    try:
        ambient = shutil.which("python3") or shutil.which("python")
        if not ambient or ambient == sys.executable:
            return None  # nothing else to disagree with

        # TWO probes, because one cannot answer the question. The original
        # single probe ran in the CURRENT cwd, where `''` on sys.path makes a
        # checkout shadow site-packages — so standing in a checkout, the check
        # compared the CLI against the checkout and reported an agreement that
        # holds only from that directory. Found by a practitioner contaminating
        # their own verification of a peer's contamination retraction: the same
        # interpreter imported the checkout from the repo root and a vendored
        # copy from /tmp.
        #
        # NEUTRAL ("/") answers "what does this box's python resolve, anywhere?"
        # — the stable truth the divergence warning should be judged against.
        # LOCAL answers "what does it resolve HERE?" — and when the two differ,
        # THAT is the actionable, currently-silent state: every probe you run
        # from this directory exercises a different codebase than the same probe
        # run from anywhere else.
        neutral_root = _probe_root(ambient, "/")
        local_root = _probe_root(ambient, None)

        if local_root and neutral_root and local_root != neutral_root:
            return (
                f"⚠ import resolution is CWD-DEPENDENT: `{ambient} -c 'import empirica'`\n"
                f"  from here      -> {local_root}\n"
                f"  from elsewhere -> {neutral_root}\n"
                f"  — probes run in this directory exercise a different codebase than the "
                f"same probe anywhere else. Verify from a neutral cwd, or note which one "
                f"you measured."
            )
        if local_root and not neutral_root:
            return (
                f"⚠ import works ONLY from this directory: `{ambient} -c 'import empirica'`\n"
                f"  resolves {local_root} here and nothing from a neutral cwd — the "
                f"checkout is shadowing an uninstalled package. Python-level checks pass "
                f"here and fail everywhere else."
            )

        stable_root = neutral_root or local_root
        if not stable_root or stable_root == cli_install_path:
            return None
        return (
            f"⚠ import path DIVERGES: `{ambient} -c 'import empirica'` resolves\n"
            f"  {stable_root}\n"
            f"  — a different codebase from this CLI. Python-level checks (pytest, "
            f"subprocess probes, MCP servers) exercise THAT one."
        )
    except Exception:
        return None


#: Longer than this and an unrecognised argument's VALUE is elided from the error.
#: Generous enough that ordinary values still print in full — the target is bodies,
#: not identifiers.
_MAX_ECHOED_VALUE_CHARS = 120


def _unrecognized_message(extras: list[str]) -> str:
    """Name the unrecognised FLAGS; elide their values.

    argparse's own message is `unrecognized arguments: <every token, verbatim>`,
    and that degrades with argument length on exactly the verbs whose arguments are
    long. Pass a multi-paragraph body to a flag that does not exist and the message
    becomes a two-line prefix followed by thousands of characters of your own text —
    so the tail, which is where the eye lands and where a truncated tool result
    cuts, is indistinguishable from the command having echoed your input back.

    Reported from a seat that concluded the verb had silently no-oped and created
    nothing. It had errored, on stderr, with exit 2. The diagnosis went to the
    wrong layer because the error was unreadable, not because it was absent.

    Which flag was rejected is the actionable part; the value is the caller's own
    text and they already have it.
    """
    parts = []
    for token in extras:
        if token.startswith("-") or len(token) <= _MAX_ECHOED_VALUE_CHARS:
            parts.append(token)
        else:
            parts.append(f"<value elided, {len(token)} chars>")
    return f"unrecognized arguments: {' '.join(parts)}"


class _LegibleErrorParser(argparse.ArgumentParser):
    """`parse_args` is `parse_known_args` plus an error — so overriding it here is
    the whole behaviour change, and every other parser method is untouched."""

    def parse_args(self, args=None, namespace=None):  # type: ignore[override]
        parsed, extras = self.parse_known_args(args, namespace)
        if extras:
            self.error(_unrecognized_message(extras) + _nearest_flags(self, parsed, extras))
        return parsed


def _nearest_flags(parser, parsed, extras: list[str]) -> str:
    """' (did you mean --status?)' for an unknown flag close to one the called verb takes (cortex prop_ecolrkzc)."""
    import difflib

    # Walk to the deepest parser the command line chose (mailbox -> reply), not the top-level verb (1.18.3 sweep).
    current = parser
    for _ in range(4):
        chosen = None
        for action in current._actions:
            if isinstance(action, argparse._SubParsersAction):
                chosen = action.choices.get(getattr(parsed, action.dest, None) or "")
        if chosen is None:
            break
        current = chosen
    options = [o for a in current._actions for o in a.option_strings if o.startswith("--")]
    hints: list[str] = []
    gone: list[str] = []
    for token in extras:
        flag = token.split("=", 1)[0]
        removed = _removed_flag_hint(getattr(parsed, "command", None), flag) if flag.startswith("--") else None
        if removed:
            gone.append(removed)  # a recorded removal names its replacement; a guess would not (1.18.3 sweep)
        elif flag.startswith("--"):
            near = difflib.get_close_matches(flag, options, n=2, cutoff=0.7)
            if near:
                hints.append(f"{flag} -> {' or '.join(near)}")
    said = f" ({'; '.join(gone)})" if gone else ""
    return said + (f" (did you mean: {'; '.join(hints)}?)" if hints else "")


def create_argument_parser():
    """Create and configure the main argument parser"""
    parser = _LegibleErrorParser(
        prog="empirica",
        usage="empirica [--version] [--verbose] <command> [args]",
        description="Empirica - Measurement and calibration layer for AI",
        formatter_class=GroupedHelpFormatter,
        epilog='Examples:\n  empirica session-create --ai-id empirica\n  empirica preflight-submit -     # JSON on stdin\n  empirica finding-log --finding "Discovered X" --impact 0.7\n  empirica finding-resolve <id> --kind retracted --resolution "X was false"\n  empirica goals-create --objective "Implement Y"\n  empirica project-bootstrap     # Load project context',
    )

    # Global options (must come before subcommand)
    parser.add_argument("--version", action="version", version=f"%(prog)s {_get_version()}")
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose output (shows DB path, execution time, etc.). Must come before command name.",
    )
    parser.add_argument("--config", help="Path to configuration file")

    # Create subcommands
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    # Add all parser groups
    add_session_parsers(subparsers)
    add_cascade_parsers(subparsers)
    add_investigation_parsers(subparsers)
    add_skill_parsers(subparsers)
    add_utility_parsers(subparsers)
    add_config_parsers(subparsers)
    add_domain_parsers(subparsers)
    add_resolve_parser(subparsers)
    add_monitor_parsers(subparsers)
    add_checkpoint_parsers(subparsers)
    add_user_interface_parsers(subparsers)
    add_vision_parsers(subparsers)
    add_epistemics_parsers(subparsers)
    add_edit_verification_parsers(subparsers)
    add_issue_capture_parsers(subparsers)
    add_architecture_parsers(subparsers)
    add_query_parsers(subparsers)
    add_sentinel_parsers(subparsers)
    add_release_parsers(subparsers)
    add_lesson_parsers(subparsers)
    add_onboarding_parsers(subparsers)
    add_module_parsers(subparsers)
    add_trajectory_parsers(subparsers)
    add_concept_graph_parsers(subparsers)
    add_message_parsers(subparsers)
    add_mailbox_parsers(subparsers)
    add_auth_parsers(subparsers)
    add_bus_parsers(subparsers)
    add_mesh_parsers(subparsers)
    add_practice_parsers(subparsers)
    add_cockpit_parsers(subparsers)
    add_cockpit_launcher_parsers(subparsers)
    add_chat_parsers(subparsers)
    add_notify_parsers(subparsers)
    add_voice_parsers(subparsers)
    add_visibility_parsers(subparsers)
    add_scan_parsers(subparsers)

    # Built-in help command (handled in main(), not via handler)
    subparsers.add_parser("help", help="Show all commands by category")
    add_memory_parsers(subparsers)
    add_profile_parsers(subparsers)
    add_projects_parsers(subparsers)
    add_provision_practice_parsers(subparsers)
    add_serve_parsers(subparsers)

    return parser


# Categorized command map used by `empirica help` AND by
# `scripts/generate_cli_docs.py` (which emits the unified-reference doc).
# Adding a new command? Wire its parser in `add_*_parsers()` first; then
# add it here so it appears under a category. Commands not listed here
# still work but surface in the generator's "uncategorized" section as
# drift signal.
_HELP_CATEGORIES = {
    "session": [
        "session-create",
        "sessions-list",
        "sessions-show",
        "sessions-export",
        "sessions-resume",
        "session-snapshot",
        "memory-compact",
        "transaction-adopt",
    ],
    "workflow": ["preflight-submit", "check", "check-submit", "postflight-submit"],
    "goals": [
        "goals-create",
        "goals-list",
        "goals-search",
        "goals-complete",
        "goals-claim",
        "goals-add-task",
        "goals-add-dependency",
        "goals-complete-task",
        "goals-get-tasks",
        "goals-progress",
        "goals-discover",
        "goals-ready",
        "goals-resume",
        "goals-mark-stale",
    ],
    "logging": [
        "finding-log",
        "finding-resolve",
        "unknown-log",
        "unknown-list",
        "falsifier-list",
        "unknown-resolve",
        "deadend-log",
        "assumption-log",
        "decision-log",
        "mistake-log",
        "note",
        "source-add",
        "source-get",
        "source-show",
        "source-list",
        "sources-map",
        "sources-reconcile",
        "sources-check",
        "source-archive",
        "source-update",
        "blindspot-scan",
        "log-artifacts",
        "resolve-artifacts",
        "delete-artifacts",
        "update-artifacts",
        "epistemics-list",
        "epistemics-show",
        "noetic-batch",
    ],
    "project": [
        "project-init",
        "project-update",
        "project-list",
        "project-switch",
        "project-bootstrap",
        "project-handoff",
        "project-search",
        "project-embed",
        "code-embed",
        "doc-check",
        "bootstrap-context",
        "practice-context",
        "projects-sync",
        "projects-discover",
        "projects-list",
        "projects-unregister",
        "provision-practice",
        "history-import",
    ],
    "workspace": [
        "workspace-init",
        "workspace-map",
        "workspace-list",
        "workspace-overview",
        "workspace-search",
        "engagement-focus",
        "ecosystem-check",
        "entity-create",
        "entity-list",
        "entity-show",
        "entity-walk",
        "entity-search",
        "entity-link",
        "entity-delete",
        "entity-reindex",
        "engagement-list",
        "engagement-show",
    ],
    "checkpoint": [
        "checkpoint-create",
        "checkpoint-load",
        "checkpoint-list",
        "checkpoint-diff",
        "checkpoint-sign",
        "checkpoint-verify",
        "checkpoint-signatures",
    ],
    "sync": ["sync-config", "sync-push", "sync-pull", "sync-status", "rebuild", "artifacts-generate"],
    "profile": ["profile-sync", "profile-prune", "profile-status", "profile-import"],
    "identity": ["identity-create", "identity-export", "identity-list"],
    "handoff": ["handoff-create", "handoff-query"],
    "issue": ["issue-list", "issue-show", "issue-handoff", "issue-resolve", "issue-export", "issue-stats"],
    "investigation": [
        "investigate",
        "investigate-create-branch",
        "investigate-checkpoint-branch",
        "investigate-merge-branches",
        "investigate-multi",
    ],
    "monitoring": [
        "assess-state",
        "trajectory-project",
        "efficiency-report",
        "calibration-report",
        "grounding-export",
        "commit-context",
        "compact-analysis",
        "compliance-report",
    ],
    "cockpit": [
        "status",
        "tui",
        "off",
        "on",
        "sentinel",
        "loop",
        "listener",
        "instance",
        "practitioner",
        "mailbox",
        "auth",
        "cockpit",
        "daemon-list",
        "daemon-grant",
        "daemon-deny",
        "daemon-grants-list",
        "notify",
    ],
    "skills": ["skill-suggest", "skill-fetch", "skill-extract"],
    "architecture": ["assess-component", "assess-compare", "assess-directory"],
    "sentinel": ["sentinel-orchestrate", "sentinel-load-profile", "sentinel-status", "sentinel-check"],
    "lessons": [
        "lesson-create",
        "lesson-load",
        "lesson-list",
        "lesson-search",
        "lesson-recommend",
        "lesson-stats",
    ],
    "memory": ["memory-prime", "memory-scope", "memory-value", "pattern-check", "session-rollup", "memory-report"],
    "vision": ["vision"],
    "domains": ["domain-validate"],
    "setup": [
        "onboard",
        "setup",
        "plugin-sync",
        "enp-setup",
        "diagnose",
        "doctor",
        "release",
        "serve",
        "serve-service",
    ],
}


# The short list `empirica help` shows people, in the spirit of `claude --help`:
# a handful of commands with one line each. Descriptions come from each
# command's own parser help, so this list cannot drift from the commands.
_HUMAN_HELP: list[tuple[str, list[str]]] = [
    ("Get started", ["setup", "doctor", "auth", "project-init"]),
    ("Day to day", ["tui", "cockpit", "status", "goals-list", "project-search", "project-bootstrap"]),
    ("Mesh", ["mailbox", "listener", "practice-context"]),
    ("Maintenance", ["plugin-sync", "compliance-report", "sessions-list"]),
]


def _one_line(text: str, width: int = 62) -> str:
    """The first clause of a parser help string, trimmed to fit one line."""
    import re

    first = re.split(r" — |\. |: |\(", (text or "").strip(), maxsplit=1)[0].strip()
    return first if len(first) <= width else first[: width - 1].rstrip() + "…"


def _command_helps() -> dict[str, str]:
    subs = next(a for a in create_argument_parser()._actions if isinstance(a, argparse._SubParsersAction))
    return {a.dest: a.help or "" for a in subs._choices_actions}


def _handle_help_command(parsed_args) -> None:
    """`empirica help` (short list), `help <area>` (with descriptions), `help all` (every area)."""
    cat_arg = getattr(parsed_args, "_help_category", None)
    helps = _command_helps()
    if cat_arg and cat_arg in _HELP_CATEGORIES:
        cmds = _HELP_CATEGORIES[cat_arg]
        print(f"\n{cat_arg.title()} ({len(cmds)} commands):\n")
        for cmd in cmds:
            print(f"  {cmd:24s} {_one_line(helps.get(cmd, ''))}")
        print("\nUse 'empirica <command> --help' for details.")
    elif cat_arg == "all":
        total = sum(len(cmds) for cmds in _HELP_CATEGORIES.values())
        print(f"\nAll Empirica Commands ({total} total):\n")
        for cat, cmds in _HELP_CATEGORIES.items():
            print(f"  {cat:16s} ({len(cmds):2d})  {', '.join(cmds[:4])}{'...' if len(cmds) > 4 else ''}")
        print("\nUse 'empirica help <area>' to see an area's commands with descriptions.")
    else:
        if cat_arg:
            print(f"\nNo help area {cat_arg!r}.")
        print("\nUsage: empirica <command> [options]\n")
        print("Empirica: measurement and calibration layer for AI.")
        for heading, cmds in _HUMAN_HELP:
            print(f"\n{heading}:")
            for cmd in cmds:
                if cmd in helps:
                    print(f"  {cmd:20s} {_one_line(helps[cmd])}")
        print("\nMore:")
        print("  empirica help <area>   an area's commands with descriptions. Areas:")
        import textwrap

        print(textwrap.fill(", ".join(_HELP_CATEGORIES), width=88, initial_indent="    ", subsequent_indent="    "))
        print("  empirica help all      every area, with counts")
        print("  empirica <command> --help")
        print("  empirica --help        the AI session workflow (PREFLIGHT, CHECK, POSTFLIGHT, artifacts)")


def _handle_command_result(result, parsed_args) -> int:
    """Handle command result: print output and return exit code."""
    if isinstance(result, dict):
        from empirica.utils import partial_view

        partial_view.record(str(getattr(parsed_args, "command", "") or ""), result)
        output_format = getattr(parsed_args, "output", "json")
        if output_format == "json":
            print(json.dumps(result, indent=2, default=str))
        else:
            if result.get("ok", True):
                for key, value in result.items():
                    if key != "ok":
                        print(f"{key}: {value}")
            else:
                print(f"❌ {result.get('error', 'Unknown error')}")
        return 0 if result.get("ok", True) else 1
    elif result is not None and result != 0:
        return result

    # FAIL CLOSED on a reported-but-unreturned error.
    #
    # A handler that called `handle_cli_error` and then fell off the end of its
    # except block reaches here as `None`, which used to mean success — so the
    # command printed "❌ ... error: ..." and exited 0. Measured by AST walk:
    # 107 of 152 call sites have exactly that shape, and `goals-create` was
    # observed rejecting an invalid criterion with rc=0.
    #
    # An explicit non-zero return from a handler still wins (handled above); this
    # only catches the silent fall-through. Broccoli:
    # decision-downgraded-across-a-boundary — a deny must degrade to the floor,
    # never to allow.
    from .cli_utils import errors_reported

    if errors_reported():
        return 1
    return 0


# Self-heal verbs that must NOT trigger the plugin auto-sync (they'd re-invoke
# it → infinite loop), plus cheap/help paths.
_PLUGIN_AUTOSYNC_EXEMPT = frozenset({"plugin-sync", "setup", "setup-claude-code", "doctor", "diagnose", "help"})


def _maybe_autosync_plugin(command: str) -> None:
    """GAP 1: self-heal a stale *deployed* Claude Code plugin from the CLI.

    The deployed plugin (``~/.claude/plugins/local/empirica``) is a copy; ``pip
    install -U`` upgrades the package but not the copy, so a box silently runs
    old hooks. The session-init auto-heal lives *inside* that plugin, so a box
    whose plugin predates it never self-heals (chicken-and-egg). The CLI is
    always current after the upgrade, so we check skew here and run
    ``plugin-sync`` once when it drifts — bootstrapping even ancient boxes.

    Fail-safe (never breaks the user's command), debounced (once / 10 min via a
    marker), re-entrancy-guarded (exempt verbs above). Opt out with
    ``EMPIRICA_NO_AUTOSYNC=1``. The rush-guard already whitelists plugin-sync, so
    the sync won't self-deadlock even with a stale sentinel-gate live mid-heal.
    """
    import os
    import subprocess
    import time as _time
    from pathlib import Path

    if command in _PLUGIN_AUTOSYNC_EXEMPT or os.environ.get("EMPIRICA_NO_AUTOSYNC"):
        return
    try:
        marker = Path.home() / ".empirica" / ".plugin_autosync_checked"
        now = _time.time()
        if marker.exists() and now - marker.stat().st_mtime < 600:
            return
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(str(now))  # stamp first so concurrent CLI calls debounce

        plugin_dir = Path.home() / ".claude" / "plugins" / "local" / "empirica"
        if not plugin_dir.exists():
            return  # not a Claude Code box — nothing to heal
        stamp_file = plugin_dir / ".plugin-version"
        stamp = stamp_file.read_text().strip() if stamp_file.exists() else None
        try:
            from empirica import __version__ as cli_ver
        except Exception:
            cli_ver = None
        if cli_ver and stamp != cli_ver:  # None (ancient plugin) also drifts → sync
            failed_marker = marker.parent / ".plugin_autosync_failed"
            proc = subprocess.run(
                ["empirica", "plugin-sync"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=60,
                check=False,
            )
            if proc.returncode != 0:
                # Make a failing self-heal legible. Without this the box silently
                # keeps running stale hooks while the debounce marker reads
                # "checked" — doctor/diagnose (and a human) surface this breadcrumb.
                err = (proc.stderr or b"").decode("utf-8", "replace").strip()[-500:]
                failed_marker.write_text(f"{now}\trc={proc.returncode}\t{err}\n")
                sys.stderr.write(
                    f"[empirica] plugin auto-sync failed (rc={proc.returncode}); "
                    "run 'empirica plugin-sync' or 'empirica doctor' to retry.\n"
                )
            else:
                failed_marker.unlink(missing_ok=True)  # recovered → clear breadcrumb
    except Exception:
        return  # self-heal must never break the user's command


def _life_support_handlers() -> dict:
    """The minimal dispatch that must survive a feature-verb registration failure.

    If the full command table (built in ``main``) raises ``NameError`` because a
    feature verb's handler failed to import, the loop-opening verbs must still
    resolve — otherwise the praxic firewall fail-closes on a broken
    ``preflight-submit`` into an *unrecoverable* deadlock: you can't preflight to
    fix the thing that broke preflight (incident prop_m2orjtozsvco5ansfqdxi2g5fu).

    Resolved defensively from module globals so a genuinely-missing handler is
    simply absent here, never a second crash. These verbs open transactions,
    switch context, and provide the recovery escape (doctor/diagnose/sentinel).
    """
    g = globals()
    wanted = {
        "preflight-submit": "handle_preflight_submit_command",
        "check-submit": "handle_check_submit_command",
        "postflight-submit": "handle_postflight_submit_command",
        "session-create": "handle_session_create_command",
        "project-bootstrap": "handle_project_bootstrap_command",
        "doctor": "handle_doctor_command",
        "diagnose": "handle_diagnose_command",
        "sentinel": "handle_sentinel_group_command",
    }
    return {verb: g[name] for verb, name in wanted.items() if callable(g.get(name))}


def _install_default_qdrant_resolver() -> None:
    """Install the standalone per-project URL resolver (prop_ure7rqfuon,
    2026-07-24) so ``empirica finding-log``, ``decision-log``, etc. write
    to the correct per-org Qdrant when running outside cortex-mcp.

    Best-effort: any failure is swallowed silently — this is a hook for
    per-org routing when tenant DB + CORTEX_QDRANT_URLS_BY_ORG env are
    both configured. Without them the resolver returns None for every
    project → callers fall through to EMPIRICA_QDRANT_URL env → same
    pre-fix behavior. Never breaks a write.

    Skipped when a resolver is already installed (e.g. cortex-mcp
    process that already installed its own via
    ``cortex.qdrant_routing.resolve_qdrant_url``).
    """
    try:
        from empirica.core.qdrant.connection import (
            get_url_resolver,
            set_url_resolver,
        )

        if get_url_resolver() is not None:
            return  # Someone else installed one — respect it.
        from empirica.core.qdrant.url_resolver_default import (
            make_default_resolver,
        )

        set_url_resolver(make_default_resolver())
    except Exception:
        pass  # Never let this crash the CLI.


def _reconfigure_win32_streams() -> None:
    """win32: force UTF-8 on stdout/stderr regardless of the console codepage.

    Without it the HUMAN RENDERER dies on cp1252 (every ✅/❌/— in our output)
    AFTER the DB write has committed — so successful operations look failed,
    which is the worst polarity of failure this codebase knows. The documented
    workaround was `setx PYTHONIOENCODING utf-8`, but an env var the install
    forgets is a landmine (and setx is invisible to already-running processes,
    which cost the reporting win32 user three sessions of a "broken" install).
    Fixing it at the entry point makes the env var unnecessary.
    """
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # a console we cannot reconfigure still gets ASCII-safe JSON
            pass


def _canonical_command(parser, command) -> tuple[str | None, set[str] | None]:
    """The command an alias names (argparse records the alias typed) and its option strings, or (command, None)."""
    try:
        sub = next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")
        chosen = sub.choices[command]
        return chosen.prog.split()[-1], {o for a in chosen._actions for o in a.option_strings}
    except Exception:
        return command, None


def _hint_other_practice(project_id: str | None) -> None:
    """One stderr line when --project-id names a practice other than the one this command runs in: the moment
    /practice-model is for, delivered rather than left to be noticed (capability review, David 2026-12-02)."""
    try:
        from pathlib import Path

        from empirica.utils.yaml_cache import _practice_root, seat_project_id

        root = _practice_root(Path.cwd())
        here = seat_project_id(root) if root else None
        if project_id and here and project_id != here:
            print(
                "note: --project-id names another practice; /practice-model covers which practice work belongs to",
                file=sys.stderr,
            )
    except Exception:
        pass


def _print_deprecation_notice(command, argv: list[str] | None = None, parser=None) -> None:
    """A deprecated command or flag still runs, after one line on stderr naming its replacement and removal release
    (goals cfc94d52, 95c3ee16)."""
    try:
        from empirica.core.deprecations import flag_notices, notice

        line = notice(command)
        if line:
            print(line, file=sys.stderr)
        canonical, options = _canonical_command(parser, command) if parser is not None else (command, None)
        for flag_line in flag_notices(canonical, list(argv or []), options):
            print(flag_line, file=sys.stderr)
    except Exception:  # a notice is never a reason for a command to fail
        pass


def _first_command_word(parser, raw_args: list[str]) -> str:
    """The command word after any global options (--verbose, -v, --config VALUE)."""
    takes_value = {
        opt
        for act in getattr(parser, "_actions", [])
        if act.option_strings and act.nargs != 0
        for opt in act.option_strings
    }
    i = 0
    while i < len(raw_args) and raw_args[i].startswith("-"):
        i += 2 if raw_args[i] in takes_value else 1
    return raw_args[i] if i < len(raw_args) else ""


def _subcommand_names(parser) -> set[str]:
    """Every command name the parser accepts (the subparsers' choices)."""
    import argparse

    for action in getattr(parser, "_actions", []):
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def _nearest_command_hint(parser, word: str) -> str:
    """An unknown verb's nearest valid names, not the whole list of every verb (cortex prop_ecolrkzc, 2026-12-10:
    agents act on plausible but wrong names; the answer should be the nearest right one)."""
    import difflib

    if word.startswith("-"):
        return ""
    near = difflib.get_close_matches(word, sorted(_subcommand_names(parser)), n=3, cutoff=0.6)
    # argparse's own wording is kept (scripts and tests match "invalid choice: '<verb>'"); only the dump of every verb goes
    head = f"empirica: error: argument <command>: invalid choice: '{word}'."
    if near:
        return f"{head} Did you mean: {', '.join(near)}?"
    return f"{head} `empirica --help` lists every command."


def _removed_flag_hint(command: str | None, flag: str) -> str | None:
    """'--changes was removed in 1.18.0; use postflight-submit --reasoning' for a flag removed_names.yaml records."""
    if not command:
        return None
    try:
        from pathlib import Path

        import yaml

        data = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "removed_names.yaml").read_text()) or {}
    except Exception:
        return None
    for row in data.get("removed") or []:
        if str((row or {}).get("name") or "") == f"{command} {flag}":
            use = row.get("replaced_by")
            return f"{flag} was removed in {row.get('removed_in')}" + (f"; use {use}" if use else "")
    return None


def _removed_command_hint(word: str) -> str | None:
    """'X was removed in V; use Y' for a command name config/removed_names.yaml records, instead of argparse's list of
    every command (1.18.0 sweep: the replacement was recorded but nothing read it)."""
    if not word or word.startswith("-"):
        return None
    try:
        from pathlib import Path

        import yaml

        data = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "removed_names.yaml").read_text()) or {}
    except Exception:
        return None
    for row in data.get("removed") or []:
        name = str((row or {}).get("name") or "")
        if name in (word, f"empirica {word}"):
            use = row.get("replaced_by")
            is_command = bool(use) and re.fullmatch(r"[a-z][a-z0-9-]*", str(use)) is not None
            tail = f"; use `empirica {use}`" if is_command else (f"; use {use}" if use else "")
            when = str(row.get("removed_in") or "")
            guide = " See docs/guides/UPGRADE_TO_1.18.md." if when == "1.18.0" else ""
            if when == "never existed":
                return f"`empirica {word}` does not exist{tail}."
            release = f" in {when}" if re.match(r"^\d+\.\d+", when) else ""
            return f"`empirica {word}` was removed{release}{tail}.{guide}"
    return None


def main(args=None):
    """Main CLI entry point"""
    start_time = time.time()

    _reconfigure_win32_streams()

    # The reported-errors record scopes to ONE dispatch, so reset it here. It is
    # process-global, and in-process callers (the test suite runs main() many
    # times per worker; a future API/MCP host could too) otherwise accumulate
    # residue: an error reported by an EARLIER command made a later, clean
    # command exit 1 — green locally where each test forked, red in CI where
    # the suite shares a process. The fail-closed guard in
    # _handle_command_result must judge this command, not the process history.
    from .cli_utils import reset_reported_errors

    reset_reported_errors()

    _install_default_qdrant_resolver()

    parser = create_argument_parser()

    # Intercept 'help <category>' before argparse rejects the category as unknown
    raw_args = args if args is not None else sys.argv[1:]
    if raw_args and raw_args[0] == "help":
        # Handled below after parse — but argparse needs to accept it
        # Strip category arg so argparse only sees 'help'
        help_category = raw_args[1] if len(raw_args) > 1 else None
        parsed_args = parser.parse_args(["help"])
        # Stash the category for the handler below
        parsed_args._help_category = help_category
    else:
        first = _first_command_word(parser, raw_args)
        # The removed-names file is read only for a word the parser does not know (about 11 ms; never on a live command)
        before = raw_args[: raw_args.index(first)] if first in raw_args else raw_args
        # -h, --help, --version, or -h inside a combined short flag (-hv) ask for help, never for the hint
        asks_help = any(
            a in ("-h", "--help", "--version") or (a.startswith("-") and not a.startswith("--") and "h" in a[1:])
            for a in before
        )
        unknown = first and first not in _subcommand_names(parser) and not asks_help
        hint = (_removed_command_hint(first) or _nearest_command_hint(parser, first)) if unknown else None
        if hint:
            print(hint, file=sys.stderr)
            sys.exit(2)
        parsed_args = parser.parse_args(args)

    if not parsed_args.command:
        parser.print_help()
        sys.exit(1)

    from empirica.cli.cli_utils import set_output_format

    set_output_format(getattr(parsed_args, "output", None))

    # Built-in 'help' command — show full categorised command list
    if parsed_args.command == "help":
        _handle_help_command(parsed_args)
        sys.exit(0)

    # GAP 1: self-heal a stale deployed plugin from the CLI (always current after
    # `pip -U`), bootstrapping boxes whose plugin predates the session-init
    # auto-heal. Fail-safe + debounced + re-entrancy-guarded (see helper).
    _maybe_autosync_plugin(parsed_args.command)
    _print_deprecation_notice(parsed_args.command, raw_args, parser)

    # Normalize --project-id: resolve names to UUIDs via workspace.db
    if hasattr(parsed_args, "project_id") and parsed_args.project_id:
        try:
            from empirica.cli.utils.project_resolver import resolve_project_id

            parsed_args.project_id = resolve_project_id(parsed_args.project_id)
            _hint_other_practice(parsed_args.project_id)
        except (SystemExit, Exception):
            pass  # Let downstream handlers deal with invalid project IDs

    # Enable verbose output if requested
    verbose = getattr(parsed_args, "verbose", False)
    if verbose:
        print(f"[VERBOSE] Empirica v{_get_version().split()[0]}", file=sys.stderr)
        print(f"[VERBOSE] Command: {parsed_args.command}", file=sys.stderr)
        try:
            from empirica.data.session_database import SessionDatabase

            db = SessionDatabase()
            print(f"[VERBOSE] Database: {db.db_path}", file=sys.stderr)
            db.close()
        except Exception as e:
            print(f"[VERBOSE] Database: (unavailable: {e})", file=sys.stderr)

    # Command handler mapping. Pre-seed with the life-support set FIRST: if the
    # full table below raises NameError (a feature verb's handler failed to
    # import), the failed dict-literal assignment leaves THIS value in place, so
    # the loop-opening verbs never share fate with a feature verb (prop_m2orjtoz).
    command_handlers = _life_support_handlers()
    _dispatch_reached = False  # distinguishes a table-build NameError from one raised inside a handler
    try:
        command_handlers = {
            # Session commands
            "session-create": handle_session_create_command,
            "sessions-list": handle_sessions_list_command,
            "sessions-show": handle_sessions_show_command,
            "sessions-export": handle_sessions_export_command,
            "sessions-resume": handle_sessions_resume_command,
            "session-snapshot": handle_session_snapshot_command,
            "memory-compact": handle_memory_compact_command,
            "transaction-adopt": handle_transaction_adopt_command,
            # CASCADE commands (working -submit variants only)
            "preflight-submit": handle_preflight_submit_command,
            "check": handle_check_command,
            "check-submit": handle_check_submit_command,
            "postflight-submit": handle_postflight_submit_command,
            # Investigation commands
            "investigate": handle_investigate_command,
            "investigate-create-branch": handle_investigate_create_branch_command,
            "investigate-checkpoint-branch": handle_investigate_checkpoint_branch_command,
            "investigate-merge-branches": handle_investigate_merge_branches_command,
            "investigate-multi": handle_investigate_multi_command,
            # Skill commands
            "skill-suggest": handle_skill_suggest_command,
            "skill-fetch": handle_skill_fetch_command,
            "skill-extract": handle_skill_extract_command,
            # Utility commands
            "efficiency-report": handle_efficiency_report,
            # Qdrant maintenance commands
            "qdrant-cleanup": handle_qdrant_cleanup_command,
            "qdrant-status": handle_qdrant_status_command,
            # Config commands
            "config": handle_config_command,
            # Domain registry commands (A1 — Sentinel reframe). Inspection verbs
            # (list/show/resolve) pruned in the CLI-surface cut; the registry
            # itself stays load-bearing (calibration tuple resolution). validate
            # kept as the YAML guard-rail for that config.
            "domain-validate": handle_domain_validate_command,
            # Unified resolve command
            "resolve": handle_resolve_command,
            # Monitor commands
            "system-status": handle_system_status_command,
            "assess-state": handle_assess_state_command,
            "trajectory-project": handle_trajectory_project_command,
            "compact-analysis": handle_compact_analysis,
            "commit-context": handle_commit_context_command,
            "calibration-report": handle_calibration_report_command,
            "grounding-export": handle_grounding_export_command,
            "calibration-dispute": handle_calibration_dispute_command,
            "compliance-report": handle_compliance_report_command,
            "security-audit": handle_security_audit_command,
            "noetic-batch": handle_noetic_batch_command,
            # Cockpit (proposal: PROPOSAL_SENTINEL_LOOP_TUI.md)
            "sentinel": handle_sentinel_group_command,
            "loop": handle_loop_group_command,
            "module": handle_module_group_command,
            "listener": handle_listener_group_command,
            "mailbox": handle_mailbox_group_command,
            "auth": handle_auth_group_command,
            "instance": handle_instance_group_command,
            "practitioner": handle_practitioner_group_command,
            "status": handle_cockpit_status_command,
            "tui": handle_tui_command,
            # User-facing Sentinel toggle (friendly aliases for sentinel pause/resume).
            # Per-instance by default; --global widens to all instances.
            "off": handle_sentinel_pause_command,
            "on": handle_sentinel_resume_command,
            # Chat (single-instance collaborative epistemic workspace)
            # See docs/architecture/CHAT.md
            "chat": handle_chat_command,
            # Notify dispatcher (proposal: PROPOSAL_NOTIFY_DISPATCHER.md)
            "notify": handle_notify_group_command,
            # Voice profiles (prosodic patterns for outreach drafting)
            "voice": handle_voice_group_command,
            # Visibility tiers (proposal: PROPOSAL_VISIBILITY_TIERS.md, Phase 0)
            "visibility": handle_visibility_group_command,
            # Cockpit launcher (proposal: PROPOSAL_COCKPIT_LAUNCHER.md, v1)
            "cockpit": handle_cockpit_group_command,
            # Unified mesh diagnostic + control surface
            "mesh": handle_mesh_group_command,
            # A practice's declared state (practice-states spec v1.0)
            "practice": handle_practice_group_command,
            # AI service scanner (proposal: PROPOSAL_AI_SERVICE_SCANNER.md)
            # Phase 1: scan (one-shot). Phase 3: scan-history/show/diff verbs.
            "scan": handle_scan_command,
            "scan-history": handle_scan_history_command,
            "scan-show": handle_scan_show_command,
            "scan-diff": handle_scan_diff_command,
            "services-audit": handle_services_audit_command,
            # Checkpoint commands
            "checkpoint-create": handle_checkpoint_create_command,
            "checkpoint-load": handle_checkpoint_load_command,
            "checkpoint-list": handle_checkpoint_list_command,
            "checkpoint-diff": handle_checkpoint_diff_command,
            "checkpoint-sign": handle_checkpoint_sign_command,
            "checkpoint-verify": handle_checkpoint_verify_command,
            "checkpoint-signatures": handle_checkpoint_signatures_command,
            # Identity commands
            "identity-create": handle_identity_create_command,
            "identity-export": handle_identity_export_command,
            "identity-list": handle_identity_list_command,
            # Handoff commands
            "handoff-create": handle_handoff_create_command,
            "handoff-query": handle_handoff_query_command,
            # Mistake logging
            "mistake-log": handle_mistake_log_command,
            # Project commands
            "project-init": handle_project_init_command,
            "project-update": handle_project_update_command,
            "project-handoff": handle_project_handoff_command,
            "project-list": handle_project_list_command,
            "project-switch": handle_project_switch_command,
            "project-bootstrap": handle_project_bootstrap_command,
            "workspace-overview": handle_workspace_overview_command,
            "workspace-map": handle_workspace_map_command,
            "workspace-list": handle_workspace_list_command,
            "workspace-backfill-entities": handle_workspace_backfill_entities_command,
            "workspace-init": handle_workspace_init_command,
            "ecosystem-check": handle_ecosystem_check_command,
            "workspace-search": handle_workspace_search_command,
            "entity-create": handle_entity_create_command,
            "entity-list": handle_entity_list_command,
            "entity-show": handle_entity_show_command,
            "entity-walk": handle_entity_walk_command,
            "entity-search": handle_entity_search_command,
            "entity-link": handle_entity_link_command,
            "entity-delete": handle_entity_delete_command,
            "entity-reindex": handle_entity_reindex_command,
            "engagement-list": handle_engagement_list_command,
            "engagement-show": handle_engagement_show_command,
            "engagement-focus": handle_engagement_focus_command,
            "project-search": handle_project_search_command,
            "project-embed": handle_project_embed_command,
            "code-embed": handle_code_embed_command,
            "doc-check": handle_doc_check_command,
            "projects-discover": handle_projects_discover_command,
            "projects-list": handle_projects_list_command,
            "projects-sync": handle_projects_sync_command,
            # Alias: argparse `aliases=` only covers parsing/--help; args.command
            # carries the invoked alias string, so dispatch needs its own entry.
            "project-sync": handle_projects_sync_command,
            "projects-unregister": handle_projects_unregister_command,
            "history-import": handle_history_import_command,
            "project-register": handle_project_register_command,
            "forgejo-publish": handle_forgejo_publish_command,
            "provision-practice": handle_provision_practice_command,
            "daemon-list": handle_daemon_list_command,
            "daemon-grant": handle_daemon_grant_command,
            "daemon-deny": handle_daemon_deny_command,
            "daemon-grants-list": handle_daemon_grants_list_command,
            # Finding/unknown/deadend/assumption/decision logging
            "note": handle_note_command,
            "finding-log": handle_finding_log_command,
            "finding-resolve": handle_finding_resolve_command,
            "unknown-log": handle_unknown_log_command,
            "unknown-resolve": handle_unknown_resolve_command,
            "unknown-list": handle_unknown_list_command,
            "falsifier-list": handle_falsifier_list_command,
            "deadend-log": handle_deadend_log_command,
            "assumption-log": handle_assumption_log_command,
            "decision-log": handle_decision_log_command,
            "log-artifacts": handle_log_artifacts_command,
            "resolve-artifacts": handle_resolve_artifacts_command,
            "delete-artifacts": handle_delete_artifacts_command,
            "update-artifacts": handle_update_artifacts_command,
            "source-add": handle_source_add_command,
            "source-get": handle_source_get_command,
            "source-show": handle_source_show_command,
            "source-list": handle_source_list_command,
            "sources-map": handle_sources_map_command,
            "sources-reconcile": handle_sources_reconcile_command,
            "sources-check": handle_sources_check_command,
            "source-archive": handle_source_archive_command,
            "source-update": handle_source_update_command,
            "blindspot-scan": handle_blindspot_scan_command,
            "epp-activate": handle_epp_activate_command,
            # Training data export
            "training-export": handle_training_export_command,
            # Sync commands (git notes synchronization)
            "sync-config": handle_sync_config_command,
            "sync-push": handle_sync_push_command,
            "sync-pull": handle_sync_pull_command,
            "sync-status": handle_sync_status_command,
            "rebuild": handle_rebuild_command,
            "artifacts-generate": handle_artifacts_generate_command,
            # Goals commands
            "goals-create": handle_goals_create_command,
            "goals-list": handle_goals_list_command,
            "goals-search": handle_goals_search_command,
            "goals-complete": handle_goals_complete_command,
            "goals-prune": handle_goals_prune_command,
            "goals-claim": handle_goals_claim_command,
            "goals-add-task": handle_goals_add_task_command,
            "goals-add-dependency": handle_goals_add_dependency_command,
            "goals-complete-task": handle_goals_complete_task_command,
            "goals-get-tasks": handle_goals_get_tasks_command,
            "goals-progress": handle_goals_progress_command,
            "goals-discover": handle_goals_discover_command,
            "goals-ready": handle_goals_ready_command,
            "goals-resume": handle_goals_resume_command,
            "goals-mark-stale": handle_goals_mark_stale_command,
            "goals-activate": handle_goals_activate_command,
            "goals-reopen": handle_goals_reopen_command,
            "goals-archive": handle_goals_archive_command,
            # Vision commands
            "vision": handle_vision_analyze,
            # Epistemics commands
            "epistemics-list": handle_epistemics_list_command,
            "epistemics-show": handle_epistemics_stats_command,
            # Edit verification commands
            "edit-with-confidence": handle_edit_with_confidence_command,
            # Issue capture commands
            "issue-list": handle_issue_list_command,
            "issue-show": handle_issue_show_command,
            "issue-handoff": handle_issue_handoff_command,
            "issue-resolve": handle_issue_resolve_command,
            "issue-export": handle_issue_export_command,
            "issue-stats": handle_issue_stats_command,
            # Architecture assessment commands
            "assess-component": handle_assess_component_command,
            "assess-compare": handle_assess_compare_command,
            "assess-directory": handle_assess_directory_command,
            # Unified query command
            "query": handle_query_command,
            # Sentinel orchestration commands
            "sentinel-orchestrate": handle_sentinel_orchestrate_command,
            "sentinel-load-profile": handle_sentinel_load_profile_command,
            "sentinel-status": handle_sentinel_status_command,
            "sentinel-check": handle_sentinel_check_command,
            # Release commands
            "release-ready": handle_release_ready_command,
            "docs-assess": handle_docs_assess,
            "docs-explain": handle_docs_explain,
            "rust-docs-assess": handle_rust_docs_assess,
            "docs-link-check": handle_docs_link_check_command,
            "bootstrap-context": handle_bootstrap_context_command,
            "practice-context": handle_practice_context_command,
            "mesh-agreements": handle_mesh_agreements_group_command,
            # Lesson commands (Epistemic Procedural Knowledge)
            "lesson-create": handle_lesson_create_command,
            "lesson-load": handle_lesson_load_command,
            "lesson-list": handle_lesson_list_command,
            "lesson-search": handle_lesson_search_command,
            "lesson-recommend": handle_lesson_recommend_command,
            "lesson-stats": handle_lesson_stats_command,
            "lesson-embed": handle_lesson_embed_command,
            # Onboarding commands
            "onboard": handle_onboard_command,
            "setup": handle_setup_claude_code_command,
            "setup-claude-code": handle_setup_claude_code_command,  # back-compat alias
            "plugin-sync": handle_plugin_sync_command,
            "enp-setup": handle_enp_setup_command,
            "diagnose": handle_diagnose_command,
            "doctor": handle_doctor_command,
            "release": handle_release_command,
            # Trajectory commands (experimental epistemic prediction)
            "trajectory-show": handle_trajectory_show_command,
            "trajectory-stats": handle_trajectory_stats_command,
            "trajectory-backfill": handle_trajectory_backfill_command,
            # Concept graph commands (experimental epistemic prediction)
            "concept-build": handle_concept_build,
            "concept-stats": handle_concept_stats,
            "concept-top": handle_concept_top,
            "concept-related": handle_concept_related,
            # Inter-agent messaging commands
            "message-send": handle_message_send_command,
            "message-inbox": handle_message_inbox_command,
            "message-read": handle_message_read_command,
            "message-reply": handle_message_reply_command,
            "message-thread": handle_message_thread_command,
            "message-channels": handle_message_channels_command,
            "message-cleanup": handle_message_cleanup_command,
            # Dispatch bus commands (typed cross-instance dispatch)
            "bus-register": handle_bus_register_command,
            "bus-dispatch": handle_bus_dispatch_command,
            "bus-subscribe": handle_bus_subscribe_command,
            "bus-instances": handle_bus_instances_command,
            "bus-status": handle_bus_status_command,
            # Profile management commands
            "profile-sync": handle_profile_sync_command,
            "profile-prune": handle_profile_prune_command,
            "profile-status": handle_profile_status_command,
            "profile-import": handle_profile_import_command,
            # Server commands
            "serve": handle_serve_command,
            "serve-service": handle_serve_service_command,
            # Memory management commands
            "memory-prime": handle_memory_prime_command,
            "memory-scope": handle_memory_scope_command,
            "memory-value": handle_memory_value_command,
            "pattern-check": handle_pattern_check_command,
            "session-rollup": handle_session_rollup_command,
            "memory-report": handle_memory_report_command,
            # === ALIASES ===
            # Argparse registers aliases for --help, but handler lookup needs them too
            # CASCADE aliases
            "preflight": handle_preflight_submit_command,
            "postflight": handle_postflight_submit_command,
            # Session aliases
            "session-list": handle_sessions_list_command,
            # Goal aliases
            "gc": handle_goals_create_command,
            "gl": handle_goals_list_command,
            "goal-create": handle_goals_create_command,
            "goal-complete": handle_goals_complete_command,
        }

        if parsed_args.command in command_handlers:
            handler = command_handlers[parsed_args.command]
            _dispatch_reached = True  # past table build — a NameError now is the handler's, not registration
            result = handler(parsed_args)

            # Handle result output and exit code
            exit_code = _handle_command_result(result, parsed_args)

            # Log execution time
            elapsed_ms = int((time.time() - start_time) * 1000)
            if verbose:
                print(f"[VERBOSE] Execution time: {elapsed_ms}ms", file=sys.stderr)

            sys.exit(exit_code)
        else:
            print(f"❌ Unknown command: {parsed_args.command}")
            sys.exit(1)

    except NameError as _reg_err:
        # A feature verb's handler failed to import while BUILDING the dispatch
        # table (not while running a handler — that's gated by _dispatch_reached).
        # Do NOT let it brick the loop: dispatch from the pre-seeded life-support
        # set so preflight/check/postflight + recovery verbs still work and the
        # firewall never fail-closes into a deadlock (incident prop_m2orjtoz).
        if _dispatch_reached:
            handle_cli_error(_reg_err, getattr(parsed_args, "command", None))
            sys.exit(1)
        import logging as _logging

        _logging.getLogger(__name__).error(
            "empirica CLI: a command handler failed to register (%s); feature verbs "
            "degraded, life-support verbs remain available. Reinstall/repair the package.",
            _reg_err,
        )
        cmd = getattr(parsed_args, "command", None)
        if cmd in command_handlers:  # life-support set (pre-seeded above)
            sys.exit(_handle_command_result(command_handlers[cmd](parsed_args), parsed_args))
        print(
            f"⚠ empirica: '{cmd}' is unavailable due to a command-registration error "
            f"({_reg_err}); core verbs (preflight/check/postflight/session-create/"
            f"doctor/diagnose/sentinel) still work. Reinstall/repair the package.",
            file=sys.stderr,
        )
        sys.exit(1)
    except Exception as e:
        handle_cli_error(e, parsed_args.command)
        sys.exit(1)


if __name__ == "__main__":
    main()
