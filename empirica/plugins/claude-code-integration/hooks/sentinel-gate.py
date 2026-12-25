#!/usr/bin/env python3
"""
Empirica Sentinel Gate - Noetic Firewall with Epistemic ACLs

Implements least-privilege principle for AI tool access:
- NOETIC tools (read/investigate) → always allowed
- PRAXIC tools (write/execute) → require PREFLIGHT, auto-proceed if confident

This is essentially iptables for cognition - default deny, explicit allow.

Core features (always on):
- Smart project root discovery (env var, known paths, cwd search)
- Noetic tool whitelist (Read, Grep, Glob, etc.)
- Safe Bash command whitelist (ls, cat, git status, etc.)
- PREFLIGHT required for praxic actions (epistemic assessment)
- AUTO-PROCEED: If PREFLIGHT vectors pass dynamic threshold gate, skip CHECK
- LOW-CONFIDENCE: If PREFLIGHT fails gate, explicit CHECK required
- Decision parsing (blocks if CHECK returned "investigate")

Optional features (off by default):
- EMPIRICA_SENTINEL_REQUIRE_BOOTSTRAP=true - Require project-bootstrap before praxic
- EMPIRICA_SENTINEL_COMPACT_INVALIDATION=true - Invalidate CHECK after compact
- EMPIRICA_SENTINEL_CHECK_EXPIRY=true - Enable 30-minute CHECK expiry
- EMPIRICA_SENTINEL_LOOPING=false - Disable sentinel entirely

Related but NOT consumed here:
- EMPIRICA_CALIBRATION_FEEDBACK=false - Suppress calibration feedback in workflow
  output (PREFLIGHT/CHECK enrichment). Does NOT affect gating — the Sentinel always
  uses raw vectors. See workflow_commands.py for where this flag is consumed.
"""

import json
import os
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path

# Add lib folder to path for shared modules
_lib_path = Path(__file__).parent.parent / "lib"
if str(_lib_path) not in sys.path:
    sys.path.insert(0, str(_lib_path))

from project_resolver import detect_environment, get_active_project_path, get_instance_id  # noqa: E402, I001 — after sys.path setup

# Noetic tools - read/investigate/search - always allowed (whitelist)
NOETIC_TOOLS = {
    "Read",
    "Glob",
    "Grep",
    "LSP",  # File inspection
    "WebFetch",
    "WebSearch",  # Web research
    "ToolSearch",  # Deferred tool discovery
    "Task",
    "TaskOutput",  # Agent delegation
    "TodoWrite",  # Planning
    "AskUserQuestion",  # User interaction
    "Skill",  # Skill invocation
    "KillShell",  # Process management (cleanup)
}

# Chrome MCP tools classified by effect (noetic = read-only, praxic = mutating)
NOETIC_MCP_CHROME = {
    "mcp__claude-in-chrome__tabs_context_mcp",  # List open tabs
    "mcp__claude-in-chrome__tabs_create_mcp",  # Open new tab (viewing, not mutation)
    "mcp__claude-in-chrome__navigate",  # Navigate to URL (viewing)
    "mcp__claude-in-chrome__read_page",  # Read page content
    "mcp__claude-in-chrome__get_page_text",  # Get page text
    "mcp__claude-in-chrome__find",  # Find text on page
    "mcp__claude-in-chrome__read_console_messages",  # Read console output
    "mcp__claude-in-chrome__read_network_requests",  # Read network activity
    "mcp__claude-in-chrome__screenshot",  # Capture page screenshot
    "mcp__claude-in-chrome__gif_creator",  # Record page interaction
}
# Praxic Chrome MCP tools (require CHECK): form_input, javascript_tool, computer

# Cortex MCP tools that flow free. NOT all read-only — and the header used to say
# they were, which is the expensive kind of wrong: this set is what someone auditing
# the noetic firewall reads, and a reader who believes the label stops looking.
#
# Three kinds live here, and only the first is inert:
#
#   1. PURE READS — investigate, search_knowledge, get_entity_context, cortex_stats,
#      session_init, the *_poll family, get_proposal. Noetic by effect.
#   2. WRITES ADMITTED BY POLICY — the *_log family, goal_create, log_artifacts,
#      ingest_file/ingest_batch, the bus family, cortex_collab. These DO mutate
#      cortex-side state. They are here because they are the epistemic workflow
#      itself: gating the act of recording what you learned behind a CHECK would
#      make the measurement layer cost more than the work it measures.
#   3. SOFT FLIPS ON YOUR OWN VIEW — archive_proposal (hide-from-my-view),
#      complete_proposal (the closing bracket of a wake→act→ack loop already
#      authorized by the accepted proposal).
#
# Membership here is a DECISION, not an observation about read-onlyness. Anything
# added must say which of the three it is, in its own comment — a bare entry under a
# blanket label is how a praxic tool joins a noetic set without anyone deciding to
# admit it. `cortex_propose` and `cortex_publish` are deliberately absent.
NOETIC_MCP_CORTEX = {
    "mcp__cortex__investigate",  # Query knowledge base
    "mcp__cortex__search_knowledge",  # Semantic search
    "mcp__cortex__get_entity_context",  # Entity lookup
    "mcp__cortex__cortex_stats",  # Stats (read-only)
    "mcp__cortex__cortex_session_init",  # Session init (read context)
    "mcp__cortex__cortex_finding_log",  # Artifact logging (epistemic workflow)
    "mcp__cortex__cortex_decision_log",  # Artifact logging
    "mcp__cortex__cortex_unknown_log",  # Artifact logging
    "mcp__cortex__cortex_goal_create",  # Goal creation
    "mcp__cortex__cortex_log_artifacts",  # Batch artifact logging
    "mcp__cortex__cortex_collab",  # Phase B: noetic collab (forces collab_brief+REFLEX)
    "mcp__cortex__research",  # Web research
    "mcp__cortex__scrape_url",  # URL scraping
    "mcp__cortex__ingest_file",  # Knowledge ingestion
    "mcp__cortex__ingest_batch",  # Batch ingestion
    "mcp__cortex__cortex_bus_register",  # Bus operations
    "mcp__cortex__cortex_bus_poll",  # Bus polling
    "mcp__cortex__cortex_bus_dispatch",  # Bus dispatch
    "mcp__cortex__cortex_bus_complete",  # Bus completion
    # Mailbox READS + ack — cortex-confirmed noetic (thread prop_iefo2tdx). The
    # mailbox-poll family was overlooked when the bus-poll family above was added.
    "mcp__cortex__cortex_inbox_poll",  # Read mailbox (pure read)
    "mcp__cortex__cortex_outbox_poll",  # Read own emissions' state (pure read)
    "mcp__cortex__cortex_get_proposal",  # Fetch proposal by id (pure read)
    "mcp__cortex__cortex_archive_proposal",  # Archiver-scoped soft-flip (hide-from-my-view; ergonomically noetic)
    "mcp__cortex__cortex_complete_proposal",  # Ack: closing bracket of a wake→act→ack loop, authorized by the accepted proposal (noetic by policy)
    # PURE READS that were missing, so the gate treated them as praxic and refused them after POSTFLIGHT (cowork,
    # via ecodex-lab, 2026-10-04: cortex_list_goals "Epistemic loop closed"). Each was classified from the tool's own
    # description, not from its name: all enumerate or fetch, none writes.
    "mcp__cortex__cortex_list_goals",  # Enumerate a project's goals (flat list, newest first)
    "mcp__cortex__cortex_list_artifacts",  # Enumerate artifacts of one type
    "mcp__cortex__cortex_list_sources",  # Sources catalogue, metadata rows only
    "mcp__cortex__cortex_memory_status",  # Counts of what you logged recently + a nudge
    "mcp__cortex__cortex_ai_discover",  # List reachable AI seats
    "mcp__cortex__cortex_get_skill",  # Fetch one skill's body
    "mcp__cortex__cortex_list_scheduled_skills",  # List scheduled skill runs
    "mcp__cortex__cortex_source_chunks",  # Enumerate every chunk of one source
    "mcp__cortex__cortex_source_get_raw",  # Fetch a source's retained raw bytes (cross-tenant fetches are audited server-side)
    "mcp__cortex__cortex_render_skill_board",  # Returns rendered HTML; writes nothing
}

# The CRM MCP server's READ tools (the CRM lane doc: reads are equally good through either door). Every upsert,
# delete, link, scope, supersede, transfer and consent-event tool stays gated; an unclassified tool is praxic.
_CRM_READ_TOOLS = (
    "crm_whoami",
    "crm_schema",
    "crm_get",
    "crm_list_organizations",
    "crm_list_contacts",
    "crm_list_engagements",
    "crm_list_touchpoints",
    "crm_list_revenue_events",
    "crm_scope_changes",  # The disclosure log: read-only
    "crm_consent_state",  # Reads the current consent state; crm_record_consent_event is the write
)
# The connector key decides the prefix a model sees. 'empirica-records' is the alias for the rename to Empirica records
# (David 2026-12-10); both keys are served during the notice period, so the same reads stay noetic under either.
_CRM_CONNECTOR_KEYS = ("empirica-crm", "empirica-records")
NOETIC_MCP_CRM_READS = {f"mcp__{key}__{tool}" for key in _CRM_CONNECTOR_KEYS for tool in _CRM_READ_TOOLS}


def _is_readonly_monitor_call(tool_name: str, tool_input) -> bool:
    """The harness `monitor` tool asked to LIST the active watches, and nothing else.

    ecodex-lab (prop_d24tvfzlhfawzewirnxrtt6jsi) had `{"action": "list"}` refused before CHECK although
    listing only reads. Classified by ACTION because the tool also arms and kills watches, which change
    state and stay gated; a call with no action, an unknown action or a non-string one is not a list.
    Claude Code's own `Monitor` tool carries no `action`, so it is never matched here.
    """
    return (
        tool_name == "monitor"
        and isinstance(tool_input, dict)
        and set(tool_input) == {"action"}
        and tool_input["action"] == "list"
    )


def _normalize_aggregated_cortex_tool(tool_name: str, tool_input) -> str:
    """Resolve a bare `mcp__cortex` namespace to its full `mcp__cortex__<op>`.

    Namespace-aggregating harnesses (e.g. codex/ecodex) may present the bare
    server namespace as ``tool_name`` with the operation carried in
    ``tool_input`` (``op`` / ``operation`` / ``name`` / ``tool``), rather than
    the full ``mcp__cortex__<op>`` that standard MCP PreToolUse hooks receive.
    Normalizing here — once, at the entry — lets every downstream noetic/praxic
    classification (NOETIC_MCP_CORTEX membership etc.) work either way.

    Fail-safe: only resolves to a concrete op; a bare namespace with no
    resolvable op is returned unchanged (so it stays unclassified → gated).
    """
    if tool_name in ("mcp__cortex", "mcp__cortex__") and isinstance(tool_input, dict):
        op = tool_input.get("op") or tool_input.get("operation") or tool_input.get("name") or tool_input.get("tool")
        if op:
            return f"mcp__cortex__{op}"
    return tool_name


# Safe Bash command prefixes - read-only operations (ACL)
SAFE_BASH_PREFIXES = (
    # File inspection
    "cat ",
    "head ",
    "tail ",
    "less ",
    "more ",
    "ls",
    "ls ",
    "dir ",
    "tree ",
    "file ",
    "stat ",
    "wc ",
    # Path resolution — prints a path, has no write mode (ecodex, 2026-10-04: `readlink -f` gated a whole read-only line).
    "readlink ",
    "realpath ",
    # Hashing — read-only, and the gate was actively discouraging the safer move.
    # A bare `sha256sum <path>` was denied as praxic during mesh patch intake: one
    # command, no redirect, no chain, while `rg` and Read on the same file flowed.
    # Hashing is THE integrity check for bytes a peer sent, so gating it pushes the
    # practitioner toward trusting the SENDER instead of the bytes — the gate
    # discouraged the safer behaviour.
    #
    # None of these has a write mode, so unlike find/sort/sed they need no entry in
    # the write-flag inspection below: there is no --output form to guard. They read
    # a file (or stdin) and print a digest.
    "sha256sum ",
    "sha1sum ",
    "sha512sum ",
    "md5sum ",
    "b2sum ",
    "cksum ",
    "shasum ",
    "find ",
    "locate ",
    "which ",
    "type ",
    "whereis ",
    # File comparison (read-only)
    "diff ",
    "diff -",
    "cmp ",
    "comm ",
    # Text/data search/processing (read-only)
    "grep ",
    "rg ",
    "ag ",
    "ack ",
    # `sed ` not `sed -n`: sed writes to STDOUT unless -i is given, and -i is
    # caught by _has_dangerous_tool_flags below. Pinning the prefix to -n gated
    # `sed 's/x/y/'` — a pure stdout filter — which pushed toward the
    # CHECK-to-read anti-pattern the firewall exists to forbid. Reported by
    # empirica-cortex against a three-stage noetic grep pipeline.
    "sed ",
    "awk ",
    "jq ",
    "jq.",  # JSON processing (read-only)
    # Git read operations
    "git status",
    "git log",
    "git diff",
    "git show",
    "git branch",
    "git remote",
    "git tag",
    "git stash list",
    "git blame",
    "git ls-files",
    "git ls-tree",
    "git cat-file",
    "git notes show",
    "git notes list",
    # GitHub CLI read operations
    "gh issue list",
    "gh issue view",
    "gh issue status",
    "gh pr list",
    "gh pr view",
    "gh pr diff",
    "gh pr status",
    "gh pr checks",
    "gh repo view",
    "gh release list",
    "gh release view",
    "gh run list",
    "gh run view",
    "gh run watch",  # CI/workflow run inspection (read-only)
    "gh workflow list",
    "gh workflow view",
    "gh search ",  # Search repos, issues, PRs, code (read-only)
    "gh api ",  # API calls (read-only by default)
    # Environment inspection
    "pwd",
    "echo ",
    "printf ",
    "env",  # handled specially in _matches_safe_prefix: judged by what follows its NAME=value words
    "printenv",
    "set",
    "whoami",
    "id",
    "hostname",
    "uname",
    "date",
    "cal",
    # Empirica CLI: read-only commands only (tiered whitelist - see is_safe_empirica_command)
    # NOTE: State-changing empirica commands (preflight-submit, goals-create, etc.)
    # are handled separately in is_safe_empirica_command() with loop-state checks.
    # Blanket 'empirica ' whitelist removed to prevent prompt injection bypass.
    # Package inspection (not install)
    "pip show",
    "pip list",
    "pip freeze",
    "pip index",
    "npm list",
    "npm ls",
    "npm view",
    "npm info",
    "cargo tree",
    "cargo metadata",
    # Version/help queries (always safe, any tool)
    "--version",
    "--help",
    "python3 --version",
    "python --version",
    "node --version",
    "npm --version",
    "cargo --version",
    "go version",
    # Process inspection
    "ps ",
    "top -b -n 1",
    "pgrep ",
    "jobs",
    # Terminal/tmux inspection (read-only). The list-* and show-* verbs only print; has-session only answers. What runs a command or
    # changes a session (send-keys, run-shell, pipe-pane, new-session/window and split-window with a command, source-file, kill-*) is
    # deliberately absent and gates in every work type. (tmux 3.6 does not run `#(shell)` jobs for display-message -p or list-* -F.)
    "tmux capture-pane",
    "tmux list-",
    "tmux show-",
    "tmux has-session",
    "tmux display-message",
    # Disk inspection
    "df ",
    "du ",
    "mount",
    "lsblk",
    # Hardware and system reads (mesh-support, prop_mxrzdihewrghvo64gdbgiaiyki). None has a write mode, so they are
    # reads in every work_type and inside pipes, chains and substitutions, which INFRA_SAFE_PREFIXES never covered.
    # vmstat, iostat and free print forever when given an interval without a count: _streams_without_end refuses
    # those forms here, and they stay allowed under the infra work types.
    "lsusb",
    "lspci",
    "lscpu",
    "lsmem",
    "free",
    "uptime",
    "vmstat",
    "iostat",
    # Network inspection (not modification)
    "curl ",
    "wget -O-",
    "ping -c",
    "dig ",
    "nslookup ",
    "host ",
    # Tailscale read-only inspection (status/diagnostic verbs only).
    # Mutating subcommands (up/set/down/switch/login/logout) are SEPARATE
    # verbs — they never match these prefixes, so they stay praxic-gated.
    # `tailscale status` also covers `tailscale status --json`.
    "tailscale status",
    "tailscale netcheck",
    "tailscale ip",
    "tailscale version",
    "tailscale whois",
    # Remote inspection (read-only SSH)
    "ssh ",
    # Documentation
    "man ",
    "info ",
    "help ",
    # Testing (read-only check)
    "test ",
    "[ ",
    # Static analysis (read-only)
    "pyright",
    "ruff check",
    "radon ",
    "mypy ",
    "flake8 ",
    "pylint ",
    "vulture ",
    "pip-audit",
    # Hardware inspection (read forms only — _nvidia_smi_is_read_only gates the
    # write side, which includes --gpu-reset, on the same binary)
    "nvidia-smi",
    # Platform and container inspection. A read is a read in any work_type, and the same verb has to survive a pipe, a
    # chain segment and a `$(...)` body, which the infra-only list never did (empirica.philipp.empirica-mesh-support,
    # prop_iivc7beoyjh4rh4fhohff74uim). Read SUBCOMMANDS only, each with a trailing space so `docker psx` and
    # `launchctl listx` are not the verb: `launchctl` also has bootstrap/bootout/kickstart, `plutil` has -convert and
    # -replace, `pmset` and `defaults` have setters, `docker` has exec/run/rm, and `diskutil` has erase/mount.
    # `plutil` and `pmset` are further guarded by flag in _tool_mode_mutates.
    "launchctl list ",
    "launchctl print ",
    "sw_vers ",
    "system_profiler ",
    "scutil --get ",
    "vm_stat ",
    "diskutil list ",
    "diskutil info ",
    "pmset -g ",
    "plutil -p ",
    "plutil -lint ",
    "defaults read ",
    "docker ps ",
    "docker images ",
    "docker inspect ",
    "docker logs ",
    "docker network ls ",
    "docker volume ls ",
    # Text pipeline (read-only, pure stdout — no native write mode)
    "cut ",
    "tr ",
    "nl ",
    "fold ",
    "tac ",
    "rev ",
    "paste ",
    "column ",
    "sort ",  # sort -o/--output is guarded in _has_dangerous_tool_flags
    "uniq ",
    # Structured data (read-only; yq -i is guarded)
    "yq ",
    "yq.",
    "gron ",
    # Binary / encoding inspection (read-only)
    "xxd ",
    "od ",
    "strings ",
    # Fast search / navigation (read-only; fd -x and ast-grep --rewrite guarded).
    # No-ops until installed — harmless to allowlist ahead of the dep landing.
    "fd ",
    "fdfind ",
    "ast-grep ",
    "bat ",
    "tokei ",
    "scc ",
    # Git read operations (additions)
    "git rev-parse",
    "git merge-base ",  # trailing space: a word boundary, so `git merge-basefoo` is not this
    "git rev-list",
    "git for-each-ref",
    "git ls-remote ",  # a network read; trailing space: `git ls-remotes` is not this
    "git describe",
    "git shortlog",
    "git grep",
    "git config --get",
    "git config --list",
    "git config -l",
)

# Dangerous shell operators (command injection prevention)
# Blocks: ls; rm -rf, echo > file, etc.
# NOTE: Pipes handled separately - allowed only to safe targets
DANGEROUS_SHELL_OPERATORS = (
    ";",  # Command chaining
    "&&",  # Conditional AND
    "||",  # Conditional OR
    "`",  # Backtick command substitution
    "$(",  # Modern command substitution
    # NOTE: Redirection (>, >>, <) checked separately to allow safe patterns
)


def _split_outside_quotes(command: str, separator: str) -> list[str]:
    """Split `command` on `separator`, ignoring occurrences inside single
    or double quotes (handles backslash-escaping).

    Solves the false-positive where a quoted regex like grep "A\\|B" gets
    its inner pipe treated as a shell pipe, breaking is_safe_pipe_chain
    classification.

    For multi-char separators (`&&`, `||`), matches the whole sequence.
    """
    if not separator:
        return [command]
    sep_len = len(separator)
    segments: list[str] = []
    current: list[str] = []
    in_single = False
    in_double = False
    escape = False
    i = 0
    while i < len(command):
        c = command[i]
        if escape:
            current.append(c)
            escape = False
            i += 1
            continue
        if c == "\\":
            current.append(c)
            escape = True
            i += 1
            continue
        if c == "'" and not in_double:
            in_single = not in_single
            current.append(c)
            i += 1
            continue
        if c == '"' and not in_single:
            in_double = not in_double
            current.append(c)
            i += 1
            continue
        if not in_single and not in_double and command[i : i + sep_len] == separator:
            segments.append("".join(current))
            current = []
            i += sep_len
            continue
        current.append(c)
        i += 1
    segments.append("".join(current))
    return segments


def _contains_outside_quotes(command: str, needle: str) -> bool:
    """True iff `needle` appears in `command` outside any quoted region."""
    return len(_split_outside_quotes(command, needle)) > 1


# Safe redirection patterns (stderr suppression, etc.)
import re  # noqa: E402 — grouped with related patterns below

SAFE_REDIRECT_PATTERN = re.compile(r"2>/dev/null|2>&1|>/dev/null|2>\s*/dev/null")

# Safe pipe targets - read-only commands that can receive piped input
# Allows: grep ... | head, cat ... | wc -l, etc.
SAFE_PIPE_TARGETS = (
    "head",
    "tail",
    "wc",
    "sort",
    "uniq",
    "grep",
    "rg",
    "awk",
    "sed ",
    "cut",
    "tr",
    "less",
    "more",
    "cat",
    "xargs echo",
    "tee /dev/stderr",
    "python3 -c",
    "python -c",  # For simple JSON parsing
    "jq",
    "jq ",  # JSON processing (read-only)
    "base64",  # Data encoding/decoding (read-only)
)

# Work-type-aware command expansion.
# When PREFLIGHT declares work_type, the Sentinel expands the safe command list.
# The user explicitly chose the work type — this is a scope declaration.
_current_work_type: str | None = None

# Remote-ops auto-detection nudge (fires once per transaction)
_remote_ops_nudge: str = ""
_remote_ops_nudged: bool = False

# Work-type missing nudge (fires once per transaction)
_worktype_nudge: str = ""
_worktype_nudged: bool = False

# Additional safe commands for infra/config/debug work types
INFRA_SAFE_PREFIXES = (
    # System inspection
    "systemctl status",
    "systemctl is-active",
    "systemctl list-units",
    "journalctl --since",
    "journalctl -u",
    "journalctl --no-pager",
    # lsusb, lspci, lscpu, lsmem and uptime moved to SAFE_BASH_PREFIXES: no write mode, a read in every work_type.
    # free, vmstat and iostat are there too for the forms that end; they stay here for the forms that stream.
    "free",
    "htop",
    "vmstat",
    "iostat",
    "dmesg",
    # The macOS counterparts (launchctl list/print, sw_vers, pmset -g, plutil -p, ...) and the docker read verbs
    # (ps, images, inspect, logs, network ls, volume ls) moved to SAFE_BASH_PREFIXES: they are reads in every
    # work_type and must work inside pipes, chains and substitutions, which this list never covered. What stays
    # here is inspection that streams or that a work_type reasonably scopes.
    "docker stats",
    "docker compose ps",
    "docker compose logs",
    # Network inspection
    "ss -",
    "ip addr",
    "ip link",
    "ip route",
    "ip -br",
    "netstat -",
    "traceroute ",
    "mtr ",
    "iptables -L",
    "ufw status",
    # Service inspection
    "ollama list",
    "ollama ps",
    "ollama show",
    "nginx -t",
    "nginx -T",
    # Cloud/infra read operations
    "kubectl get",
    "kubectl describe",
    "kubectl logs",
    "terraform plan",
    "terraform show",
    "cloudflared tunnel list",
    "cloudflared tunnel info",
)

# Thresholds for CHECK validation.
#
# DESIGN: The Sentinel uses RAW (uncorrected) vectors for all gating decisions.
# Calibration corrections (from grounded verification, Bayesian learning trajectory)
# are FEEDBACK for the AI to internalize and self-correct — they are never applied
# silently by the system. What the AI reports is what the Sentinel evaluates.
#
# This is intentional and NOT controlled by EMPIRICA_CALIBRATION_FEEDBACK.
# The flag gates calibration FEEDBACK in workflow output (PREFLIGHT/CHECK enrichment),
# not gating logic. The Sentinel always uses raw vectors regardless of the flag.
# Static fallbacks — used when dynamic thresholds unavailable
KNOW_THRESHOLD = 0.70
UNCERTAINTY_THRESHOLD = 0.35
MAX_CHECK_AGE_MINUTES = 30


# The Claude session id of the hook invocation, set once in main(). Read by
# _get_dynamic_thresholds to find the practitioner's model without threading the
# id through every gate that asks for thresholds.
_hook_claude_session_id: str | None = None

# The per-call decision record (empirica/core/decision_record.py). main() names the stage before each respond();
# respond() writes the line. _tx_meta is filled by _peek_work_type from the transaction file it already reads.
_decision_rule: str = "pipeline"
_record_input: dict | None = None
_tx_meta: dict = {}


def _get_dynamic_thresholds(db) -> tuple:
    """Read Brier-based dynamic thresholds. Returns (know_threshold, unc_threshold).

    Falls back to static constants if dynamic computation fails or has insufficient data.
    Only the noetic phase thresholds are used for the sentinel gate (investigation → action).
    """
    # Calibration override (practice → global) sets the BASE uncertainty gate;
    # Brier still tightens on top. Fail-safe — no override leaves the static
    # UNCERTAINTY_THRESHOLD untouched.
    _cal_unc = None
    try:
        from empirica.core.calibration_config import override_thresholds
        from empirica.utils.session_resolver import InstanceResolver as R

        _cal_unc = override_thresholds(R.project_path(_hook_claude_session_id)).get("ready_uncertainty")
    except Exception:
        _cal_unc = None
    _cal_base = (
        {"ready_know_threshold": KNOW_THRESHOLD, "ready_uncertainty_threshold": _cal_unc}
        if _cal_unc is not None
        else None
    )
    try:
        from empirica.core.post_test.dynamic_thresholds import compute_dynamic_thresholds
        from empirica.utils.session_resolver import InstanceResolver as R

        # Brier thresholds are per-practice — resolve the canonical ai_id so a
        # multi-practice machine doesn't read 'claude-code' calibration for all.
        # Within the practice, the practitioner's own trajectory when it has
        # enough points (David, 2026-09-21); the practice's otherwise.
        _model = None
        try:
            from empirica.utils.practitioner_model import practitioner_model_now

            _model = practitioner_model_now(_hook_claude_session_id)
        except Exception:
            _model = None
        dt_result = compute_dynamic_thresholds(
            ai_id=R.ai_id(_hook_claude_session_id) or "claude-code",
            db=db,
            base_thresholds=_cal_base,
            practitioner_model=_model,
        )
        if dt_result.get("source") == "dynamic":
            noetic = dt_result.get("noetic", {})
            if noetic.get("brier_score") is not None:
                return (noetic["ready_know_threshold"], noetic["ready_uncertainty_threshold"])
    except Exception:
        pass
    return (KNOW_THRESHOLD, _cal_unc if _cal_unc is not None else UNCERTAINTY_THRESHOLD)


def _get_domain_scaled_thresholds(
    base_unc: float,
    domain: str | None,
    criticality: str | None,
    project_path: str | None = None,
    work_type: str | None = None,
) -> float:
    """Scale uncertainty threshold based on domain criticality (B1 Wave 2).

    Higher criticality = stricter threshold (lower uncertainty required).
    Uses coverage_min from the domain checklist as the scaling signal.

    Returns the adjusted uncertainty threshold.
    """
    if not domain and not criticality:
        return base_unc

    try:
        from pathlib import Path

        from empirica.config.domain_registry import DomainKey, DomainRegistry

        reg = DomainRegistry(
            project_path=Path(project_path) if project_path else None,
        )
        key = DomainKey(
            work_type=work_type or "code",
            domain=domain or "default",
            criticality=criticality or "medium",
        )
        checklist = reg.resolve(key)

        if not checklist.has_checks:
            # Empty checklist (e.g., remote-ops) — no scaling
            return base_unc

        # Scale: coverage_min maps to uncertainty threshold
        # Higher coverage_min = higher rigor = lower uncertainty threshold
        # coverage_min 0.3 (low) → uncertainty 0.35 (lenient)
        # coverage_min 0.7 (high) → uncertainty 0.20 (strict)
        # coverage_min 0.85 (critical) → uncertainty 0.15 (very strict)
        coverage_min = checklist.thresholds.get("coverage_min", 0.3)
        scaled = max(0.10, base_unc * (1.0 - coverage_min * 0.6))
        return round(scaled, 2)

    except Exception:
        return base_unc


# Transition commands - allowed after POSTFLIGHT to enable new cycle
# These are the commands needed to properly switch projects or start new sessions
TRANSITION_COMMANDS = (
    "cd ",  # Directory change (project switch)
    "empirica session-create",  # New session
    "empirica project-bootstrap",  # Bootstrap new project context
    "empirica project-init",  # Initialize new project
    "empirica project-switch",  # Switch active project context
    "empirica project-list",  # List available projects
    "empirica preflight-submit",  # Start new epistemic cycle (was missing = chicken-and-egg bug)
    "empirica preflight",  # its kept alias (1.18.0 sweep)
    "git add",  # Stage work from completed transaction
    "git commit",  # Commit work from completed transaction
)


PAUSE_FILE_BASE = Path.home() / ".empirica"
PAUSE_FILE_GLOBAL = PAUSE_FILE_BASE / "sentinel_paused"


def get_pause_file_path() -> Path:
    """Get instance-specific pause file path.

    Returns ~/.empirica/sentinel_paused_{instance_id} for per-instance control.
    Falls back to ~/.empirica/sentinel_paused global file if no instance_id.
    """
    instance_id = get_instance_id()
    if instance_id:
        # Sanitize instance_id for filename (remove special chars)
        safe_id = instance_id.replace("/", "-").replace("%", "")
        return PAUSE_FILE_BASE / f"sentinel_paused_{safe_id}"
    return PAUSE_FILE_GLOBAL


def is_empirica_paused() -> bool:
    """Check if Empirica tracking is paused (off-the-record mode).

    Checks instance-specific pause file first, then global.
    Instance: ~/.empirica/sentinel_paused_{instance_id}
    Global:   ~/.empirica/sentinel_paused

    This is the cheapest check - no DB needed. Called before any other logic.
    """
    # Check instance-specific pause file first
    instance_pause = get_pause_file_path()
    if instance_pause.exists():
        return True
    # Fallback to global pause (backward compat, also allows pausing ALL instances)
    return PAUSE_FILE_GLOBAL.exists()


# Tiered Empirica CLI whitelist (replaces blanket 'empirica ' whitelist)
# Tier 1: Read-only commands - always safe, no state changes
# Also includes administrative commands (project-switch, project-list) that should always be allowed
EMPIRICA_TIER1_PREFIXES = (
    "empirica epistemics-list",
    "empirica epistemics-show",
    "empirica goals-list",
    "empirica gl",  # Goal list + alias
    "empirica goals-progress",
    "empirica goals-get-tasks",
    "empirica goals-discover",
    "empirica goal-analysis",  # Goal queries
    "empirica project-bootstrap",
    "empirica project-search",
    "empirica project-switch",
    "empirica project-list",  # Administrative - always allowed
    "empirica session-snapshot",
    "empirica workspace-overview",
    "empirica workspace-map",
    "empirica entity-list",
    "empirica entity-show",
    "empirica entity-walk",
    "empirica entity-search",
    "empirica efficiency-report",
    "empirica skill-suggest",
    "empirica goals-ready",
    "empirica issue-list",
    "empirica docs-assess",  # Documentation assessment - read-only investigation tool
    "empirica doctor",  # Read-only diagnostic — MUST stay allowed (recovery escape hatch)
    "empirica diagnose",  # Read-only mesh/listener diagnostic — recovery escape hatch
    "empirica calibration-report",  # Calibration analysis - read-only
    "empirica compact-analysis",  # Compact event analysis - read-only
    "empirica commit-context",  # Per-commit artifact aggregator - read-only
    "empirica practice-context",  # Roster lookup (Ambassador addressbook) - read-only
    "empirica mesh status",  # Mesh roster/state display - read-only (prefix excludes mesh on/off/restart)
    "empirica mesh diagnose",  # Mesh diagnostic - read-only
    "empirica status",  # Cockpit instance overview - read-only
    "empirica lesson-list",
    "empirica lesson-search",
    "empirica lesson-recommend",
    "empirica lesson-stats",  # Lesson queries - read-only
    "empirica sentinel-status",
    "empirica sentinel-check",  # Sentinel queries - read-only
    "empirica goals-search",
    "empirica unknown-list",  # Artifact queries - read-only
    "empirica compliance-report",  # Compliance report - read-only
    "empirica workspace-list",
    "empirica ecosystem-check",  # Workspace queries - read-only
    "empirica --help",
    "empirica -h",
    "empirica help",  # subcommand form (`empirica help` and `empirica help <category>`)
    "empirica profile-status",  # Profile status - read-only
    "empirica noetic-batch",  # Batched noetic primitive — IS a noetic operation
    "empirica sentinel ",  # Sentinel subcommand: pause/resume/status
    "empirica loop ",  # Loop registry CRUD — instance-local control plane
    "empirica listener ",  # Event-listener registry CRUD — instance-local control plane
    "empirica instance ",  # Instance lifecycle: kill/forget/label
    "empirica status",  # Multi-instance status overview
    "empirica tui",  # Interactive cockpit (Textual app — destructive ops are modal-confirmed)
    "empirica notify ",  # Notification primitive — loops/hooks call this in any phase
    # Mailbox RECEIVE side (pure reads) — MUST be Tier 1 so a mesh-woken IDLE
    # practitioner can run `empirica mailbox poll` as its FIRST action (no open
    # transaction). Without this, the wake→poll→react last mile the mailbox CLI
    # (#255) exists to close is denied "No open transaction". Cortex classified
    # mailbox reads as noetic (prop_iefo2tdx); the poll/show verbs only GET.
    "empirica mailbox poll",  # Read cortex inbox/outbox (pure read)
    "empirica mailbox show",  # Read one proposal body; records only a local read mark for the cockpit count
    # The rest of the mesh's reads, left gated because only the verbs that existed when the receive
    # side was classified were listed. Each was read in its handler, not judged from its name:
    "empirica mesh tail",  # Spawns `tail` on loop_fires.log and prints it
    # Lists the mirrored agreements from the local registry. `sync` beside it writes and stays gated.
    # Opening the workspace store runs its schema init, which migrates an old database in place (it adds
    # columns and creates missing tables); on a current one it writes nothing.
    "empirica mesh-agreements list",
    # Credential STATE only: derived flags (present / valid / expired), no token printed (ecodex-lab,
    # prop_d24tvfzlhfawzewirnxrtt6jsi). `auth token` can refresh stored credentials and `auth connectors
    # --apply` rewrites ~/.claude.json, so neither is listed, and argparse accepts abbreviated flags
    # (`--app`), so a "no --apply" test on the rest of that command line would not hold either.
    "empirica auth status",
    # Unified breadcrumb query (findings/unknowns/deadends/mistakes/issues/…).
    # Pure read — `query_commands.py` contains no INSERT/UPDATE/commit/write.
    # Resolved from the four verbs left gated when the suffix rule landed; the
    # other three earned their gate: `scan` writes three files (its "read-only"
    # help means it does not mutate the SERVICES it inspects, not the DB),
    # `vision --session-id` logs findings, and `module` is slated to gain
    # fetch/provision. Checked rather than inferred from the help text — `scan`
    # is exactly the verb that reads as safe and is not.
    "empirica query",
)

# Tier 2: State-changing commands - allowed (these ARE the epistemic workflow)
# These need to pass through to enable PREFLIGHT/CHECK/POSTFLIGHT and breadcrumbs.
# The Sentinel already gates praxic actions via vectors - these commands
# are HOW the AI satisfies those gates.
EMPIRICA_TIER2_PREFIXES = (
    "empirica preflight-submit",
    "empirica check-submit",
    "empirica postflight-submit",
    # The kept short aliases (1.18.0 removed the unused ones; these stay): the gate never knew them (1.18.0 sweep).
    "empirica preflight",
    "empirica postflight",
    "empirica finding-log",
    "empirica unknown-log",
    "empirica deadend-log",
    "empirica mistake-log",
    "empirica note",  # Scratchpad note-to-self (metadata-only, ungated like *-log)
    "empirica log-artifacts",
    "empirica resolve-artifacts",
    "empirica delete-artifacts",  # Batch artifact operations
    # Mailbox SEND/hygiene side — state-changing but part of the mesh workflow
    # (ack + inbox hygiene), so they flow pre-transaction like the *-log verbs.
    # `reply` is the atomic propose+complete ack (mesh ack is noetic per
    # prop_iefo2tdx); `archive` soft-deletes from the inbox view.
    "empirica mailbox reply",  # Atomic propose + complete (mesh ack)
    "empirica mailbox archive",  # Soft-delete a proposal from inbox view
    "empirica goals-create",
    "empirica goal-create",
    "empirica gc",  # Goal create + aliases
    "empirica goals-complete",
    "empirica goal-complete",  # Goal complete + alias
    "empirica goals-add-task",
    "empirica goals-complete-task",
    "empirica goals-add-dependency",
    "empirica goals-resume",  # Goal management
    "empirica goals-claim",
    "empirica session-create",
    "empirica unknown-resolve",
    "empirica finding-resolve",  # Resolve/supersede a finding (#307) — analog of unknown-resolve
    "empirica issue-handoff",
    "empirica project-init",
    "empirica project-embed",
    "empirica memory-compact",
    "empirica investigate",
    "empirica source-add",
    "empirica assumption-log",
    "empirica decision-log",  # Noetic artifacts - assumptions/decisions
    "empirica lesson-create",
    "empirica lesson-load",
    "empirica lesson-embed",  # Lesson lifecycle commands
    "empirica sentinel-orchestrate",
    "empirica sentinel-load-profile",  # Sentinel management
    "empirica artifacts-generate",  # Artifact generation
    "empirica goals-mark-stale",  # Goal staleness management
    "empirica goals-prune",  # Bulk close stale/duplicate/planned goals (dry-run default)
    "empirica goals-archive",  # Archive completed goals (dry-run default; --apply mutates) — goal-lifecycle hygiene
    "empirica goals-reopen",  # Un-archive / reopen a goal — the inverse of archive/complete
    "empirica goals-activate",  # planned → in_progress — goal-lifecycle workflow
    "empirica profile-sync",
    "empirica profile-prune",  # Profile management - state-changing
    "empirica release",  # Release pipeline — mechanical, no PREFLIGHT needed
    # Self-heal / maintenance verbs — must NEVER be rush-blocked, or a box with a
    # stale hook can't run the very command that fixes it (deploy-staleness deadlock).
    "empirica setup",
    "empirica setup-claude-code",  # the self-heal verb: named whole since Tier-2 matches whole words (R5)
    "empirica plugin-sync",
)


_STATEMENT_SEPARATORS = ("\n", ";", "&&", "||", "|", "&")


def _is_single_statement(command: str) -> bool:
    """True when `command` is ONE statement, heredoc body included.

    Needed because a verb-prefix allowlist only ever inspects the leading verb, so
    anything after the first statement is unexamined — the shape that let
    `empirica goals-list\\nrm -rf …` through.

    **A heredoc is one statement spanning many lines, and that is the whole
    difficulty.** Every JSON payload in this system arrives that way —
    `empirica check-submit - <<'EOF' … EOF` — so a guard that treats the body's
    newlines as separators does not tighten anything, it disables PREFLIGHT.
    (It did: the first version of this broke five heredoc tests.)

    So the body is skipped and the text AFTER the terminator is checked instead,
    which is where a second statement would actually hide. Only the delimiter's
    own line closes it — the terminator must be alone on its line, exactly as the
    shell requires — so a `EOF` appearing inside JSON text cannot end the scan
    early and expose the rest of the body to separator matching.
    """
    if "<<" not in command:
        return not any(_contains_outside_quotes(command, sep) for sep in _STATEMENT_SEPARATORS)

    head, _, rest = command.partition("<<")
    if any(_contains_outside_quotes(head, sep) for sep in _STATEMENT_SEPARATORS):
        return False  # a chain BEFORE the heredoc — `foo | empirica x <<EOF`

    # `<<-'EOF'`, `<<"EOF"`, `<<EOF` all name the same delimiter.
    delim_line, _, body = rest.partition("\n")
    delim = delim_line.strip().lstrip("-").strip("'\"")
    if not delim:
        return False  # unparseable heredoc — conservative deny

    lines = body.split("\n")
    for i, line in enumerate(lines):
        if line.strip() == delim:
            trailing = "\n".join(lines[i + 1 :]).strip()
            return not trailing  # anything after the terminator is a 2nd statement
    return True  # unterminated heredoc: the body runs to the end, nothing follows


# empirica's global options, which argparse requires BEFORE the subcommand
# (cli_core.py: usage="empirica [--version] [--verbose] <command> [args]").
# All three are value-less — `--version` is action="version", `--verbose`/`-v`
# are store_true — so removing them can never swallow a following token the way
# stripping a value-taking flag would.
EMPIRICA_GLOBAL_FLAGS = ("--version", "--verbose", "-v")


def _strip_empirica_global_flags(command: str) -> str:
    """Normalize `empirica --verbose <verb> …` to `empirica <verb> …`.

    The tier lists below are literal prefixes (`"empirica preflight-submit"`),
    matched with `str.startswith`. A legal global flag between the binary and the
    verb therefore fails EVERY prefix, and the command is judged unrecognized.

    That is not a cosmetic miss. Measured while the firewall was wedged:

        empirica --verbose preflight-submit -   → DENIED
        empirica preflight-submit -             → ALLOWED   (identical payload)

    The deny that fires in that state *names* `empirica preflight-submit -` as
    the remedy, so the gate was refusing its own escape hatch — and `--verbose`
    is precisely what someone adds when a command is behaving strangely, so the
    failure selected against the person debugging it. Broccoli
    *gate-gates-its-own-escape*: a recovery action must be reachable BEFORE the
    gate, not only in its unadorned spelling.

    Only the three known global flags are removed, and only in the leading run
    before the verb. An unknown `--foo` is left in place, so this cannot be used
    to smuggle an unrecognized option past the tier match.
    """
    parts = command.split()
    if not parts or parts[0] != "empirica":
        return command
    i = 1
    while i < len(parts) and parts[i] in EMPIRICA_GLOBAL_FLAGS:
        i += 1
    if i == 1:
        return command  # nothing stripped — preserve original spacing exactly
    return " ".join(["empirica", *parts[i:]])


# `empirica-workspace` is a SEPARATE binary (the CRM / portfolio CLI), so the `empirica <verb>`
# tiers never matched it and every call was gated, reads included: a list verb that cannot write
# was refused between transactions (empirica-workspace, 2026-09-29, `contact list --limit 1000`).
#
# The read set is an EXACT (group, action) table, never a prefix or a suffix rule. The group's
# action is a positional (`org list|show|create|update`), the writes sit beside the reads in the
# same group, and the table was checked against the parser's own choices rather than against
# how the names read. `contact consent`, `entity link|unlink|remember`, `engagement add-*|set-id|
# remint-ids|rebuild-repair`, `touchpoint add`, `revenue-event add` and `crm-sync push|pull|plan`
# are writes and stay gated. `entity recall` and `engagement materials` were first left gated as
# unverified; the workspace practice then confirmed in its code, and I re-read it, that they only
# SELECT (`get_memory`, `list_materials`). One caveat covers every row of this table that opens the
# local store: opening it runs an idempotent schema init (CREATE TABLE IF NOT EXISTS, a taxonomy
# migration) that only writes on a fresh or unmigrated database.
WORKSPACE_READ_ACTIONS = frozenset(
    {
        ("org", "list"),
        ("org", "show"),
        ("contact", "list"),
        ("contact", "show"),
        ("engagement", "list"),
        ("engagement", "show"),
        ("engagement", "materials"),
        ("touchpoint", "list"),
        ("revenue-event", "list"),
        ("entity", "knowledge"),
        ("entity", "recall"),
        ("crm-sync", "preview"),
    }
)


def _has_help_flag(command: str, binary: str) -> bool:
    """Is `command` an invocation of `binary` that carries a REAL --help / -h / --version argument?

    Those print usage and never run the verb, so they are inert whatever the verb is. "Real" is the
    point: `shlex.split` keeps a trailing `# --help` comment, a heredoc body line and a quoted value
    as tokens, none of which is an argument the program receives, so `org create --name X # --help`
    read as a help call and waved a write through (broccoli, 2026-10-02). So: only the first line,
    only up to a heredoc, comments dropped by the shell's own rule, and quotes KEPT (`posix=False`)
    so a value `"--help"` stays distinct from the flag `--help`.
    """
    import shlex as _shlex

    head = command.lstrip().split("\n", 1)[0].split("<<", 1)[0]
    try:
        toks = _shlex.split(head, comments=True, posix=False)
    except ValueError:
        return False
    return bool(toks) and toks[0] == binary and bool({"--help", "-h", "--version"} & set(toks[1:]))


def is_safe_workspace_read(command: str) -> bool:
    """Is this an `empirica-workspace` command that only reads?

    Token-exact on the binary, the group and the action; whatever follows (`--limit 1000`,
    `--output json`, an id) cannot turn a read into a write because the action was already
    decided. A real `--help` / `-h` argument is inert, as for `empirica` (see `_has_help_flag`).
    """
    import shlex as _shlex

    if _has_help_flag(command, "empirica-workspace"):
        return True
    try:
        toks = _shlex.split(command.lstrip())
    except ValueError:
        return False
    return len(toks) >= 3 and toks[0] == "empirica-workspace" and (toks[1], toks[2]) in WORKSPACE_READ_ACTIONS


def is_safe_empirica_command(command: str) -> bool:
    """Tiered whitelist for empirica CLI commands.

    Tier 1: Read-only (always allowed)
    Tier 2: State-changing (allowed - these are the epistemic workflow itself)

    Toggle operations are NOT whitelisted here - they use self-exemption
    in the main gate logic to prevent prompt injection bypass.
    """
    raw = command.lstrip()
    if raw.startswith("empirica-workspace"):
        return is_safe_workspace_read(raw)  # a different binary: the `empirica <verb>` tiers never apply
    if not raw.startswith("empirica"):
        return False

    # NOTE: this answers "is this VERB safe?", not "is this whole command safe?".
    # It matches on the leading verb, so anything after the first statement is
    # unexamined. Callers holding a whole command must use
    # `is_safe_empirica_statement` — see the note there for what that costs.

    # Help / version queries are inert regardless of verb — they print usage and
    # never execute the verb's action. A non-tiered (or future) verb like
    # `goals-archive --help` should NOT gate just because the verb mutates when
    # actually run. Tokenized quote-aware via shlex so a literal `--help` INSIDE a
    # quoted argument (e.g. `goals-archive --apply --reason "see --help"`) is part
    # of a larger token and does NOT false-match — that would wave a mutating
    # command through. On malformed quoting, skip this shortcut and fall through.
    #
    # ORDER MATTERS: this runs on the RAW command, before global-flag stripping.
    # The first cut of the stripper ran first and ate `--version` out of the bare
    # `empirica --version`, leaving `empirica` with no trailing space — so the
    # version query, inert by definition, was DENIED. The token check must see
    # what the user typed; the stripper exists only for the prefix tiers below.
    # First token must be exactly `empirica` — the loose startswith above admits
    # `empiricafoo`, and running the check on that would bless a different binary's
    # --version. The flag must be a REAL argument: a trailing `# --help` comment or a
    # heredoc line is not one (`_has_help_flag`), and used to bless any verb.
    if _has_help_flag(raw, "empirica"):
        return True

    # Prefix tiers match `empirica <verb> ...` literally, so normalize the legal
    # global flags (`--verbose`, `-v`) out of the way first — see
    # `_strip_empirica_global_flags` for the wedge this prevents.
    cmd = _strip_empirica_global_flags(raw)
    if not cmd.startswith("empirica "):
        return False

    # Tier 1: Read-only - always safe
    for prefix in EMPIRICA_TIER1_PREFIXES:
        if cmd.startswith(prefix):
            return True

    # Tier 1b: Read-only by NAMING CONVENTION.
    #
    # The explicit list above cannot keep up. Measured 2026-07-27: the CLI exposes
    # 279 verbs and 41 read-only ones were absent from both tiers — so they were
    # DENIED pre-CHECK, including the whole `engagement-*` family (a peer practice
    # hit exactly that), `sessions-show`, `sources-map` and `projects-list`. Reading
    # is noetic; denying a read teaches the practitioner to rubber-stamp a CHECK to
    # get at information, which corrupts the gate's meaning far more than it
    # protects anything.
    #
    # Matching the SUFFIX rather than extending the list is what actually fixes the
    # maintenance problem: a new verb named to the existing convention is classified
    # correctly for free. A mutating verb would have to be actively MISNAMED to slip
    # through, and `is_read_shaped_empirica_verb` is pinned by tests asserting the
    # known-mutating verbs stay out.
    #
    # Deliberately NOT inverting to a denylist: defaulting-open on an unknown verb
    # is a posture change to a security-adjacent gate, and this achieves the same
    # ergonomics without it.
    if is_read_shaped_empirica_verb(cmd):
        return True

    # Tier 2: State-changing - allowed (these enable the workflow). Whole words only: `empirica investigate` admitted
    # investigate-create-branch and `empirica release` admitted release-ready (R5 test review, 2026-12-21).
    return any(cmd == prefix or cmd.startswith(prefix + " ") for prefix in EMPIRICA_TIER2_PREFIXES)


def is_safe_empirica_statement(command: str) -> bool:
    """`is_safe_empirica_command` for a caller holding a WHOLE command.

    The verb allowlist above inspects only the leading verb, so on a whole command
    everything after the first statement goes unexamined. Measured, and it is a
    bypass rather than an over-gate:

        empirica goals-list
        rm -rf /some/path

    was ALLOWED between transactions — line 1 is a Tier-1 read, line 2 was never
    looked at, and this predicate sits LAST in that branch, so it rescued exactly
    what the chain-aware classifier had already rejected.

    **Kept as a separate function rather than folded into the predicate, because
    folding it there broke five heredoc tests and the reason is instructive.** The
    segment-level callers do NOT hand over clean single statements: the pipe
    splitter strips `<<` from the segment that carries it, so the RECEIVING
    segment of `cat <<'JSON' | empirica log-artifacts -` arrives as
    `empirica log-artifacts -\\n{}\\nJSON` — verb plus orphaned heredoc body. That
    is a legitimate single statement wearing a multi-statement shape, and a guard
    inside the predicate cannot tell it from the bypass.

    So the distinction is in the NAME: *command* is a verb question, *statement*
    is a whole-input question. A caller that reaches for the wrong one is now
    making a visible choice rather than an invisible omission.
    """
    return _is_single_statement(command) and _substitutions_are_safe(command) and is_safe_empirica_command(command)


# Verb suffixes that denote a pure read in empirica's CLI naming convention.
# Each was verified against the live verb list and the parsers' own help text —
# not assumed from the name alone.
EMPIRICA_READ_SUFFIXES = (
    "-list",
    "-show",
    "-search",
    "-status",
    "-stats",
    "-report",
    "-map",
    "-walk",
    "-diff",
    "-history",
    "-explain",
    "-context",
    "-top",
    "-related",
    "-get",
    "-verify",
    "-signatures",
)

# Verbs that LOOK read-shaped but mutate. Empty today — the convention holds
# across all 279 verbs — but the hook exists so a future misnamed verb has an
# obvious place to go, and the accompanying test asserts these stay gated.
# `sources-check` is the near-miss worth remembering: it writes review stamps,
# and is safe here only because `-check` is deliberately NOT a read suffix.
EMPIRICA_READ_SHAPED_BUT_MUTATING = ()


def is_read_shaped_empirica_verb(cmd: str) -> bool:
    """Is this an empirica subcommand whose NAME marks it a pure read?

    Matches the verb token only — flags cannot make a read verb mutating, and a
    mutating verb cannot be laundered by appending a read-shaped word later in the
    command line.
    """
    parts = cmd.split()
    if len(parts) < 2 or parts[0] != "empirica":
        return False
    verb = parts[1]
    if verb in EMPIRICA_READ_SHAPED_BUT_MUTATING:
        return False
    return verb.endswith(EMPIRICA_READ_SUFFIXES)


# empirica commands that only read although their verb is not read-shaped. Used by the decision record's inference of what a
# command changes AND by discipline mode, which runs them freely outside a transaction (empirica_command_free_in_discipline),
# so a write mode added to one of these verbs must come off this list. Checked 2026-11-07 against the handlers (visibility
# list and show added 2026-11-26: they only read):
# investigate is project-search, which stamps nothing; mailbox poll and show fetch and print (show also records a local
# read mark, ~/.empirica/mailbox_seen, for the cockpit's mail count: a receipt, no shared state). project-bootstrap is NOT
# here: it stamps retrieval telemetry.
EMPIRICA_READS_BY_NAME = (
    "empirica investigate",
    "empirica mailbox poll",
    "empirica mailbox show",
    "empirica visibility list",  # counts and recent items by tier; read-only (gated by mistake until 2026-11-26)
    "empirica visibility show",  # one artifact's tier
    # Ranks open work; --workload also polls the mailbox, read-only. On the tier-1 list for years, missing here, so a compound
    # line holding it was refused outside a transaction (David 2026-12-10: "it should not be gating that").
    "empirica goals-ready",
)


#: Tier-1 entries that discipline mode does NOT run freely outside a transaction: they control a listener, loop, instance
#: or the Sentinel, switch the project, or send. Every other tier-1 entry is a read there too, derived rather than copied:
#: two hand-kept lists had drifted until 35 of 62 tier-1 reads were refused inside a compound line (David 2026-12-10).
DISCIPLINE_NOT_FREE_TIER1 = frozenset(
    {
        "empirica project-switch",
        "empirica sentinel",
        "empirica loop",
        "empirica listener",
        "empirica instance",
        "empirica notify",
        "empirica tui",
        "empirica project-bootstrap",  # records session context: the decision record classes it as changing state
    }
)


def _tier1_reads() -> tuple[str, ...]:
    return tuple(p.strip() for p in EMPIRICA_TIER1_PREFIXES if p.strip() not in DISCIPLINE_NOT_FREE_TIER1)


#: An option that turns a tier-1 read into a write (`doctor --apply` repairs): a tier-1 line carrying one is not a read.
_TIER1_WRITE_OPTIONS = ("apply", "fix", "repair", "frontend")  # frontend: `diagnose --frontend ecodex` runs cargo check


def _names_tier1_write_option(token: str) -> bool:
    """argparse takes any unambiguous prefix, so `--ap` is `--apply` on doctor (1.18.4 third pass); a longer word that only
    starts alike (`--applications`) is not one."""
    if not token.startswith("--") or len(token) < 4:
        return False
    name = token[2:].split("=", 1)[0]
    return any(option.startswith(name) for option in _TIER1_WRITE_OPTIONS)


def empirica_command_only_reads(cmd: str) -> bool:
    """Does this empirica command only read? Its verb's name, one of the reads whose name does not say so, or a tier-1 entry
    (less the control verbs above) without a writing option."""
    if is_read_shaped_empirica_verb(cmd) or any(
        cmd == prefix or cmd.startswith(prefix + " ") for prefix in EMPIRICA_READS_BY_NAME
    ):
        return True
    writes = any(_names_tier1_write_option(t) for t in cmd.split()[2:])
    return not writes and any(cmd == prefix or cmd.startswith(prefix + " ") for prefix in _tier1_reads())


def empirica_command_free_in_discipline(cmd: str) -> bool:
    """Is this empirica command free outside a transaction, in discipline mode's judgement of a whole line? Reads, and the
    artifact and workflow verbs (DISCIPLINE_FREE_VERBS and every *-log verb), unless an option makes the verb do more than
    record (DISCIPLINE_JUDGED_OPTIONS). Matched on whole verb tokens, so `empirica notebook` is not `empirica note`. Before
    goal 329c014e a workflow verb beside any other statement went to the judge as a change it could not read, and the line
    was refused: David, 2026-11-20, "its also gating empirica commands like notes".

    Precondition: ``cmd`` is ONE statement already split from its line (decision_record does the split), so chains,
    substitutions and pipes are judged as their own statements; called on a raw line it would free a rider. Every *-log
    verb is free by suffix on purpose, so a new one is free without a decision: add it to the judged set if it sends."""
    if empirica_command_only_reads(cmd):
        return True
    tokens = cmd.split()
    if len(tokens) < 2 or tokens[0] != "empirica":
        return False
    if any(_names_judged_option(t) for t in tokens[2:]) or _shares_beyond_this_machine(tokens):
        return False
    return (
        tokens[1].endswith("-log") or tuple(tokens[1:3]) in DISCIPLINE_FREE_VERBS or tokens[1] in DISCIPLINE_FREE_VERBS
    )


#: What reads only, for a call made on another host: the decision record's ssh branch asks this, since a workflow verb
#: there changes another machine (1.17.16 sweep).
empirica_command_free_in_discipline.reads_only = empirica_command_only_reads  # type: ignore[attr-defined]

#: Options that make a free workflow verb do more than record: git merges and branch deletes (goals-complete), and an
#: upload to Cortex (source-add --media). A call carrying one is judged as a change (1.17.16 sweep).
DISCIPLINE_JUDGED_OPTIONS = {"--merge-branch", "--delete-branch", "--media"}


def _shares_beyond_this_machine(tokens: list[str]) -> bool:
    """source-add with --visibility shared, public or people registers the source on Cortex at call time (POST
    /v1/sources/register), a network send, so it is judged (ecodex sweep, goal befb499f). A *-log verb records locally and
    sync sends later, so it stays free; local visibility sends nothing."""
    if len(tokens) < 2 or tokens[1] != "source-add":
        return False
    for i, token in enumerate(tokens[2:], start=2):
        name, _, value = token.partition("=")
        if name.startswith("--vis") and "--visibility".startswith(name):
            value = value or (tokens[i + 1] if i + 1 < len(tokens) else "")
            if value.strip("'\"").lower() in ("shared", "public", "people"):
                return True
    return False


def _names_judged_option(token: str) -> bool:
    """Does ``token`` name a judged option? argparse takes any unambiguous prefix (`--m` is `--merge-branch` on
    goals-complete, `--med` is `--media`), so a prefix counts; it may over-judge an unrelated option, which only counts
    the call (1.17.16 sweep, round 2)."""
    if not token.startswith("--") or len(token) < 3:
        return False
    name = token[2:].split("=", 1)[0]
    return any(option[2:].startswith(name) for option in DISCIPLINE_JUDGED_OPTIONS)


#: The artifact and workflow verbs discipline mode lets run on any line outside a transaction (goal 329c014e): they record
#: what the practitioner learned and open or close the measurement. Not every verb the gate allows on its own: setup,
#: release, project-init and the like change the harness or reach the network, and delete-artifacts --apply deletes for
#: good: those are judged as changes. Every *-log verb is in too.
DISCIPLINE_FREE_VERBS = {
    "note", "log-artifacts", "resolve-artifacts", "update-artifacts", "preflight-submit",
    "check-submit", "postflight-submit", "goals-create", "goals-add-task", "goals-complete-task", "goals-complete",
    "unknown-resolve", "finding-resolve", "lesson-create", "source-add", ("mailbox", "reply"), ("mailbox", "archive"),
}  # fmt: skip


def _is_plain_single_command(cmd: str) -> bool:
    """One statement, with nothing riding along: no chain, background, pipe or newline
    outside quotes, no file redirect, and no command substitution anywhere.

    Substitution is refused even inside quotes: `$(...)` and backticks execute inside
    DOUBLE quotes, and refusing inside single quotes too costs only a rare benign
    command (the main classifier makes the same conservative call). Used where a verb
    match alone would admit the rest of the line.
    """
    if "`" in cmd or "$(" in cmd:
        return False
    if not _is_single_statement(cmd):
        return False
    return not _has_dangerous_redirects(cmd)


def is_toggle_command(command: str) -> str | None:
    """Detect if a command is writing or removing the Sentinel pause file.

    Returns 'pause' if writing, 'unpause' if removing, None otherwise.
    This enables Sentinel self-exemption for the toggle without
    whitelisting it as a general safe command.
    """
    cmd = command.lstrip()

    # The exemption is for the toggle ALONE. It runs before every gate, so a verb
    # match on the first two tokens would admit whatever rides along:
    # `empirica off ; rm -rf x`, `empirica off $(cmd)`, `rm -rf x # sentinel_paused`.
    # Found by the 2026-10-05 sweep; the old comment called this "prompt-injection-safe".
    if not _is_plain_single_command(cmd):
        return None

    # Canonical CLI toggle verbs — the user-facing Sentinel pause/resume surface:
    #   empirica off [...]             → pause   (per-instance, or --global)
    #   empirica on  [...]             → unpause
    #   empirica sentinel pause [...]  → pause
    #   empirica sentinel resume [...] → unpause
    # Token-exact (whitespace split) so `empirica onboarding`/`empirica offline-*`
    # do NOT match `on`/`off`. Meta-control: a gate must never block the verb that
    # clears it, and the toggle can ONLY pause/unpause the Sentinel (no arbitrary
    # praxic effect), so this self-exemption is prompt-injection-safe.
    tokens = cmd.split()
    if len(tokens) >= 2 and tokens[0] == "empirica":
        verb = tokens[1]
        if verb == "off":
            return "pause"
        if verb == "on":
            return "unpause"
        if verb == "sentinel" and len(tokens) >= 3:
            sub = tokens[2]
            if sub == "pause":
                return "pause"
            if sub in ("resume", "unpause"):
                return "unpause"

    # Legacy: the pre-delegation slash command wrote the pause file via inline
    # python3 -c "...". Kept for back-compat with un-upgraded command files.
    if "sentinel_paused" in cmd and ("write_text" in cmd or "open(" in cmd):
        return "pause"

    # Detect pause file removal: `rm [flags] <path>...` where EVERY path is a pause file.
    rm_tokens = cmd.split()
    if rm_tokens and rm_tokens[0] == "rm":
        paths = [t for t in rm_tokens[1:] if not t.startswith("-")]
        if paths and all(Path(p).name.startswith("sentinel_paused") for p in paths):
            return "unpause"

    return None


# Consumers a heredoc trailer may pipe into BETWEEN TRANSACTIONS. Deliberately NOT
# SAFE_PIPE_TARGETS: that list serves the noetic-read context and includes
# `python3 -c`, `awk`, `sed` and `xargs echo` — arbitrary execution, `system()`,
# `w file`. A must-stay-denied test caught the first draft of the helper below
# waving `| python3 -c` through on the strength of that list. Nothing here can
# execute or write: no `sort` (-o), no `uniq` (output operand), no interpreters.
_INERT_TRAILER_TARGETS = ("head", "tail", "wc", "grep", "rg", "cut", "tr", "cat", "jq")


def _heredoc_trailer_is_inert(trailer: str) -> bool:
    """Is the text after a heredoc delimiter, on the same line, provably harmless?

    `empirica preflight-submit - << 'EOF' 2>&1 | tail -2` carries a trailer of
    `2>&1 | tail -2`. That is the everyday way to read a JSON response and must be
    allowed; `| python3 -c "..."` and `> /etc/hosts` must not, because a trailer is
    a place a second command can ride in on a transition command's coat-tails.

    Inert means: after removing the known-safe stderr/null redirects, nothing is
    left but pipes into the strict consumers in _INERT_TRAILER_TARGETS. Any other
    redirect, any chain operator, any substitution → not inert. Deliberately an
    allowlist: an unrecognised trailer is refused, not guessed at.
    """
    rest = SAFE_REDIRECT_PATTERN.sub(" ", trailer).strip()
    if not rest:
        return True
    if any(tok in rest for tok in (";", "&&", "||", "`", "$(", ">", "<")) or re.search(r"(?<!\|)&(?!&)", rest):
        return False
    if not rest.startswith("|"):
        return False
    stages = [s.strip() for s in rest.split("|")[1:]]
    if not stages or any(not s for s in stages):
        return False
    return all(any(s == t or s.startswith(t + " ") for t in _INERT_TRAILER_TARGETS) for s in stages)


def is_transition_command(command: str) -> bool:
    """Check if command is a transition command (allowed after POSTFLIGHT).

    Transition commands enable starting a new epistemic cycle:
    - cd to switch projects
    - session-create to start new session
    - project-bootstrap/init for new project context

    These are allowed after POSTFLIGHT to prevent the chicken-and-egg
    problem where you can't switch projects without a new PREFLIGHT,
    but can't create a PREFLIGHT in the new project without switching.

    Also handles piped and chained commands:
    - echo '...' | empirica preflight-submit -
    - cat file | empirica preflight-submit -
    - cd /path && empirica preflight-submit - << 'EOF'
    """
    cmd = command.lstrip()

    # Single statement (heredoc-tolerant): match the leading prefix. This is the
    # common case and the quote-aware one — _is_single_statement already knows a
    # heredoc body is one statement and that separators inside quotes don't split.
    if _is_single_statement(cmd):
        head = cmd.split("<<")[0].strip() if "<<" in cmd else cmd
        # A prefix match is a verb question; a substitution or file redirect on the
        # same statement is a second command (`cd $(rm -rf x)`, `git add . > f`).
        if not _substitutions_are_safe(cmd) or _has_dangerous_redirects(head):
            return False
        return any(head.startswith(prefix) for prefix in TRANSITION_COMMANDS)

    # Multi-statement: EVERY segment must independently be a transition command
    # or a benign pipe producer — not ANY. The previous version matched any
    # segment (and the direct-prefix check above it never looked past the first
    # statement at all), so all of these were ALLOWED after POSTFLIGHT:
    #
    #     empirica preflight-submit payload.json\nrm -rf /tmp/x   (prefix match)
    #     cd /tmp && rm -rf /important                            (any-segment, &&)
    #     rm -rf x | empirica preflight-submit -                  (any-segment, |)
    #
    # — the same chain-blind rescue this file's own history documents at two
    # other sites, found at a third by a negative-control test. The documented
    # legitimate multi-statement shapes all survive the all-segments rule:
    # `echo '…' | empirica preflight-submit -` (producer + transition) and
    # `cd /path && empirica preflight-submit - <<'EOF'` (two transitions).
    if "<<" in cmd:
        # A chain that also carries a heredoc: verify the heredoc CLOSES with
        # nothing after it, then judge the head. An unterminated body or trailing
        # text is where a second command hides.
        head_part, _, rest = cmd.partition("<<")
        delim_line, _, body = rest.partition("\n")
        # The delimiter is the FIRST TOKEN after `<<`, not the rest of the line.
        # This used to take the whole remainder, so `<< 'EOF' 2>&1 | tail -2` parsed
        # its delimiter as `EOF' 2>&1 | tail -2`, never found a terminator, and
        # DENIED — while the single-statement branch above accepted the identical
        # trailer. `cd /x && empirica preflight-submit - << 'EOF'` was allowed and
        # the same command with `| tail -2` was not, and the deny told the operator
        # to run the command they were already running.
        tokens = delim_line.strip().split(None, 1)
        if not tokens:
            return False
        delim = tokens[0].lstrip("-").strip("'\"")
        trailer = tokens[1] if len(tokens) > 1 else ""
        if not delim:
            return False
        body_lines = body.split("\n")
        terminator = next((i for i, ln in enumerate(body_lines) if ln.strip() == delim), None)
        if terminator is None or "\n".join(body_lines[terminator + 1 :]).strip():
            return False
        # What rides the heredoc line after the delimiter must be INERT: safe
        # stderr/null redirects, and pipes into read-only consumers only. A pipe
        # into `python3 -c` or a redirect to a real file is a second command, which
        # is exactly what this branch exists to refuse.
        if trailer and not _heredoc_trailer_is_inert(trailer):
            return False
        cmd = head_part

    _BENIGN_PRODUCERS = ("echo ", "echo", "cat ", "printf ")
    segments = [s.strip() for s in re.split(r"\n|;|&&|\|\||\||&", cmd) if s.strip()]
    if not segments:
        return False
    # An `echo`/`cat`/`printf` producer is benign only when it writes nothing and runs
    # nothing: `cd x && echo y > ~/.bashrc` is a file write wearing a producer's name.
    if not _substitutions_are_safe(cmd) or any(_has_dangerous_redirects(seg) for seg in segments):
        return False
    return all(
        any(seg.startswith(p) for p in TRANSITION_COMMANDS) or any(seg.startswith(p) for p in _BENIGN_PRODUCERS)
        for seg in segments
    )


# Recovery + measurement verbs that must be ALWAYS-OPEN, before every gate.
# The release-path invariant: a gate must never block the action that clears it.
# This set = the measurement-cycle gate-releases (preflight/check/postflight),
# the epistemic-logging remedy that gates demand ("investigate and log"), the
# self-heal verbs (a stale-gated box must run its own fix), and the manual
# sentinel/listener controls. Curated subset of the Tier-1/Tier-2 whitelists.
_RECOVERY_MEASUREMENT_PREFIXES = (
    # Measurement-cycle gate releases (+ documented short aliases).
    "empirica preflight-submit",
    "empirica check-submit",
    "empirica postflight-submit",
    "empirica preflight",
    "empirica postflight",
    # Epistemic logging — the "investigate and log learnings first" remedy.
    "empirica finding-log",
    "empirica unknown-log",
    "empirica deadend-log",
    "empirica mistake-log",
    "empirica assumption-log",
    "empirica decision-log",
    "empirica log-artifacts",
    "empirica resolve-artifacts",
    # delete-artifacts mutates the EPISTEMIC record (the set's closest brush with
    # mutation) — kept exempt CONSCIOUSLY: record-triage, dry-run by default, not
    # a world action (autonomy-ratified 2026-06-24).
    "empirica delete-artifacts",
    "empirica source-add",
    "empirica note",
    "empirica unknown-resolve",
    # The batched noetic primitive — investigation is the REMEDY every gate
    # prescribes ("investigate and log first"), so the tool that performs it
    # must be always-open. Belt for the chain-classifier fix: even if a future
    # command shape defeats classification again, the noetic primitive flows.
    "empirica noetic-batch",
    # Goal tracking — MEASUREMENT (recording what work exists + its state), same
    # class as *-log. Exempt so a practitioner can defer-as-goal even while gated
    # (the reaction-protocol "log a goal to process this proposal" path).
    "empirica goals-create",
    "empirica goal-create",
    "empirica goals-add-task",
    "empirica goals-complete",
    "empirica goal-complete",
    "empirica goals-complete-task",
    "empirica goals-list",
    # Recovery / self-heal — must run even from a stale-gated box.
    "empirica doctor",
    "empirica diagnose",
    "empirica setup",
    "empirica plugin-sync",
    # Sentinel / listener / loop control — manual override + liveness. NARROWED
    # to read/control/heartbeat subverbs; loop register/install stays on the
    # normal path (infrastructure setup, not recovery) — autonomy-ratified.
    "empirica sentinel",
    "empirica listener on",
    "empirica listener off",
    "empirica listener status",
    "empirica listener arm",
    "empirica loop status",
    "empirica loop heartbeat",
    "empirica loop schedule-next",
    "empirica loop pause",
    "empirica loop resume",
    "empirica loop record-wake",
)


def _is_recovery_or_measurement_action(tool_name: str, tool_input: dict | None) -> bool:
    """Release-path invariant: recovery + measurement actions are ALWAYS allowed,
    before every gate, so no gate (present or future) can trap a practitioner by
    blocking the very action that clears it.

    Robust to command shape. The failure that motivated this: a ``cd <path>``
    followed by a NEWLINE then an ``empirica <verb> - <<EOF`` heredoc is
    mis-parsed as praxic by is_safe_bash_command (only the ``&&`` form parsed) —
    so the heredoc forms of check-submit / postflight-submit fell through to the
    authorization pipeline and the rush-guard trapped them. We normalize ONLY a
    leading ``cd <path>\\n`` to ``cd <path> && `` (leaving heredoc-body newlines
    intact), then reuse is_safe_bash_command's segment-safety (which correctly
    rejects chained praxic like ``&& rm -rf`` and allows benign ``| tail``),
    and finally require that a recovery/measurement VERB is actually present so
    the universal exemption stays narrow.
    """
    if tool_name != "Bash" or not tool_input:
        return False
    command = tool_input.get("command") or ""
    if not command.strip():
        return False
    # The sentinel pause/unpause toggle is a manual recovery override.
    if is_toggle_command(command.strip()):
        return True
    # Normalize a leading `cd <path>\n` → `cd <path> && ` (the one shape
    # is_safe_bash_command mis-parses); heredoc-body newlines are untouched.
    normalized = re.sub(r"\A(\s*cd\s+[^\n&;|]+)\n", r"\1 && ", command, count=1)
    # Reuse battle-tested segment-safety: rejects chained praxic, allows pipes
    # to read-only filters. A command that isn't fully safe is never exempted.
    if not is_safe_bash_command({"command": normalized}):
        return False
    # Narrow to the recovery/measurement set: strip a leading `cd … &&`, then look
    # for a recovery verb in ANY pipeline segment, not only the first.
    #
    # This used to test the leading token alone, so `cat <<'JSON' | empirica
    # log-artifacts -` saw `cat`, missed the exemption, and fell through to the rush
    # guard. That is the shape an AI naturally reaches for when piping JSON to a
    # verb, and it wedged a seat (philipp/empirica-imagegen): log-artifacts, the
    # *-log verbs and check-submit all failed identically, so every escape hatch the
    # practitioner reached for used the same losing shape. A gate that denies the
    # verb which would clear it is unrecoverable from inside the seat.
    #
    # Safety is unchanged: `is_safe_bash_command` above has already rejected anything
    # with a praxic segment, so by here every segment is read-only or a known-safe
    # filter. Widening the search cannot admit a mutating command; it only stops the
    # exemption from depending on where in the pipeline the verb happens to sit.
    #
    # This is the position-invariance rule the read-only classifier already follows
    # across its three entry points (single command / chain segment / pipe segment),
    # applied to the recovery exemption — each divergence has been an over-gating bug.
    # Order matters here, and getting it wrong was the first attempt at this fix:
    # split the PIPELINE first, then strip a heredoc marker from each segment. The
    # reported shape puts `<<` before `|` (`cat <<'J' | empirica log-artifacts -`),
    # so splitting on `<<` first discards the very segment carrying the verb.
    #
    # Only the first line is examined: a pipeline lives on one line, while the
    # heredoc BODY follows on subsequent lines and may legitimately contain `|`
    # inside JSON. Taking the whole string would split on those.
    after_cd = re.sub(r"\A\s*cd\s+[^\n&;|]+\s*&&\s*", "", normalized, count=1)
    first_line = after_cd.split("\n", 1)[0]
    segments = [seg.split("<<", 1)[0].strip() for seg in first_line.split("|")]
    return any(seg.startswith(prefix) for seg in segments if seg for prefix in _RECOVERY_MEASUREMENT_PREFIXES)


# --- AUTONOMY CALIBRATION LOOP ---
# Tracks tool call count per transaction and nudges at adaptive thresholds.
# The nudge is informational — Claude decides when to POSTFLIGHT based on
# information completeness, not forced thresholds.

_autonomy_nudge = ""  # Module-level: set during increment, read by respond
_goalless_nudge = ""  # Module-level: set when no goals detected, read by respond
# The tool-call count this invocation just wrote (None: not a counted parent
# session, or the increment failed). The goalless check reads THIS, not a
# second lookup of the file: a reader with its own locator resolved a
# different transaction file on some calls and read 0 (mesh-support, 2026-09-18).
_tool_call_count: int | None = None
# The transaction the tracker just counted against: its id, PREFLIGHT time and
# store. The goalless check runs from these, beside the autonomy nudge, BEFORE
# main()'s early exits - it lived inside the authorization pipeline, which the
# noetic fast path skips, so it never ran on read-only calls (the 3-of-6 misses).
_counted_tx: dict | None = None
_file_relevance_nudge = ""  # Module-level: set when artifacts reference an Edit/Write target


def _find_transaction_file(
    empirica_dir: Path,
    suffix: str,
    session_id: str | None = None,
    claude_session_id: str | None = None,
) -> Path | None:
    """Find the active transaction file, with suffix-mismatch fallback.

    Primary: exact file matching the current instance suffix.
    Fallback: when exact file doesn't exist (hook context where TMUX_PANE is not
    inherited, OR the ephemeral tmux_N rotated across compaction), scan for any
    active_transaction_*.json matching — preferring the DURABLE
    claude_session_id, then the (rotating) empirica session_id.

    Safe because the scan is scoped by a durable/session key — no cross-instance
    talk. This is the firewall's transaction-resolution path; it must stay in
    sync with empirica/utils/session_resolver.py:_find_transaction_file.
    See: docs/architecture/instance_isolation/KNOWN_ISSUES.md (11.21)
    """
    # Primary: exact suffix match. An OPEN exact file wins immediately, and the
    # keyless case returns it as-is. But a CLOSED exact file must NOT short-circuit
    # when we hold a key: a stale closed transaction at the current suffix would
    # otherwise mask a newer key-matched OPEN transaction under a rotated suffix,
    # making this firewall deny praxic with "Epistemic loop closed" after a valid
    # CHECK. When closed + keyed, fall through to the ranked scan below. Kept in
    # sync with empirica/utils/session_resolver.py:_find_transaction_file.
    exact = empirica_dir / f"active_transaction{suffix}.json"
    if exact.exists():
        if not (claude_session_id or session_id):
            return exact
        try:
            with open(exact) as exact_f:
                if json.load(exact_f).get("status") == "open":
                    return exact
        except Exception:
            return exact  # unreadable → treat as authoritative, don't scan
        # exact is CLOSED and a key is available → fall through to the scan.

    # Fallback: scan suffix-mismatched files. Rank candidates and return the best
    # rather than the first sorted match — claude_session_id is stable across the
    # whole CC session, so many files (one per past transaction, each
    # POSTFLIGHT-closed) share it; returning the first would resolve a STALE
    # CLOSED transaction and make this firewall block praxic after a valid CHECK.
    # Rank by (cc_match, updated_at, is_open) descending: the most recent wins, open breaks a tie (5fb3398cf). Kept in
    # sync with empirica/utils/session_resolver.py:_find_transaction_file; tests/test_copy_parity.py holds the pair.
    if not claude_session_id and not session_id:
        return None
    best_rank = None
    best_file = None
    try:
        for tx_file in sorted(empirica_dir.glob("active_transaction*.json")):
            try:
                with open(tx_file) as f:
                    tx_data = json.load(f)
            except Exception:
                continue
            cc_match = bool(claude_session_id and tx_data.get("claude_session_id") == claude_session_id)
            sess_match = bool(session_id and tx_data.get("session_id") == session_id)
            if not (cc_match or sess_match):
                continue
            # Most recent first, then open: one Claude Code session runs one transaction at a time, so a newer closed file
            # means an older open one was abandoned (left open across a compaction); open-first returned a 45-day-old
            # transaction whenever the current one was closed (2026-11-13). Open still breaks a tie, as for files with
            # no updated_at.
            rank = (cc_match, tx_data.get("updated_at") or 0.0, tx_data.get("status") == "open")
            if best_rank is None or rank > best_rank:
                best_rank, best_file = rank, tx_file
    except Exception:
        return None

    return best_file


def _resolve_empirica_session_id(claude_session_id: str | None) -> str | None:
    """Resolve empirica session_id from claude_session_id via active_work file."""
    if not claude_session_id:
        return None
    try:
        aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if aw_file.exists():
            with open(aw_file) as f:
                return json.load(f).get("empirica_session_id")
    except Exception:
        pass
    return None


def _locate_transaction_file(
    claude_session_id: str | None, suffix: str, empirica_session_id: str | None
) -> Path | None:
    """Locate the active transaction file using priority chain.

    Try 1: active_work file for project_path
    Try 2: project_resolver canonical path
    Try 3: global fallback
    """
    # Try 1: active_work file
    if claude_session_id:
        aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if aw_file.exists():
            try:
                with open(aw_file) as f:
                    pp = json.load(f).get("project_path")
                if pp:
                    tx = _find_transaction_file(Path(pp) / ".empirica", suffix, empirica_session_id, claude_session_id)
                    if tx:
                        return tx
            except Exception:
                pass

    # Try 2: project_resolver canonical path
    pp = get_active_project_path(claude_session_id)
    if pp:
        tx = _find_transaction_file(Path(pp) / ".empirica", suffix, empirica_session_id, claude_session_id)
        if tx:
            return tx

    # Try 3: global fallback
    return _find_transaction_file(Path.home() / ".empirica", suffix, empirica_session_id, claude_session_id)


def _is_noetic_tool(tool_name: str) -> bool:
    """Is this tool noetic: it reads or investigates and cannot change state, so it flows in any phase?

    The ONE place the noetic sets are consulted. The same four-part predicate was written out at seven sites, and a
    set that grew in one place went stale where nobody could audit it (ten pure-read cortex tools were refused after
    POSTFLIGHT). Add a tool to the right set above, with its decision in a comment; do not re-spell this elsewhere.
    """
    return (
        tool_name in NOETIC_TOOLS
        or tool_name in NOETIC_MCP_CHROME
        or tool_name in NOETIC_MCP_CORTEX
        or tool_name in NOETIC_MCP_CRM_READS
    )


def _classify_tool_phase(tool_name: str, tool_input: dict | None) -> bool:
    """Classify whether a tool call is noetic (True) or praxic (False)."""
    return bool(
        _is_noetic_tool(tool_name)
        or (tool_name == "Bash" and tool_input and is_safe_bash_command(tool_input))
        or (tool_name in ("Write", "Edit") and tool_input and is_plan_file(tool_input))
    )


def _update_phase_counters(counters: dict, tool_name: str, is_noetic: bool) -> None:
    """Update phase-split counters for calibration."""
    if is_noetic:
        counters["noetic_tool_calls"] = counters.get("noetic_tool_calls", 0) + 1
    else:
        counters["praxic_tool_calls"] = counters.get("praxic_tool_calls", 0) + 1


def _track_edited_files(counters: dict, tool_name: str, tool_input: dict | None) -> None:
    """Track edited file paths for non-git file change detection."""
    if tool_name not in ("Edit", "Write") or not tool_input:
        return
    fp = tool_input.get("file_path", "")
    if fp:
        edited = counters.get("edited_files", [])
        if fp not in edited:
            edited.append(fp)
            counters["edited_files"] = edited


# RETIRED 2026-09-18 (David's ruling, goal d6559f6e): the re-read nudge and
# read-file tracking. Both acted only on tool_name == "Read", and Sentinel is
# registered for Bash and Edit|Write only, so neither ever ran. Hooking Read
# would cost ~75 ms on the most frequent call (measured 73-77 ms). Deleted
# rather than left dormant: a dormant nudge is indistinguishable from a working
# one with nothing to say.


def _extract_trace_target(tool_name: str, tool_input: dict | None) -> str:
    """Extract a compact target identifier for workflow trace recording."""
    if tool_name in ("Read", "Edit", "Write") and tool_input:
        target = tool_input.get("file_path", "")
        if target:
            return target.rsplit("/", 1)[-1]  # Just filename
    elif tool_name == "Bash" and tool_input:
        cmd = tool_input.get("command", "")
        return cmd.split()[0] if cmd else ""
    elif tool_name in ("Grep", "Glob") and tool_input:
        return tool_input.get("pattern", "")[:30]
    return ""


def _record_workflow_trace(counters: dict, tool_name: str, tool_input: dict | None, is_noetic: bool) -> None:
    """Record tool sequence entry for pattern mining.

    Compact format: [tool_name, target, phase]. Capped at 200 entries.
    """
    target = _extract_trace_target(tool_name, tool_input)
    phase = "n" if is_noetic else "p"
    trace = counters.get("tool_trace", [])
    trace.append([tool_name, target[:40], phase])
    if len(trace) > 200:
        trace = trace[-200:]
    counters["tool_trace"] = trace


def _atomic_write_counters(counters: dict, counters_path: Path) -> None:
    """Atomic write to counters file (NOT the transaction file)."""
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=str(counters_path.parent))
    try:
        with os.fdopen(fd, "w") as tf:
            json.dump(counters, tf, indent=2)
        os.replace(tmp, str(counters_path))
    except BaseException:
        # Clean up the temp file, then let the failure (or the interrupt) through: swallowing it made
        # a counter that never persisted look like one that did.
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _stamp_blocked_presence(claude_session_id: str | None, tool_input: dict | None) -> None:
    """Mark this practitioner BLOCKED-on-question the moment AskUserQuestion fires.

    A session blocked waiting for a user answer is alive but goes quiet — no
    UserPromptSubmit fires until the user replies, so the per-turn presence
    refresh can't keep it warm. Stamping status=blocked lets the daemon apply the
    longer blocked-grace TTL and lets autonomy's watch-sweep distinguish
    'blocked' from 'idle'/'working'. --session-pid (getppid()=CC, this hook's
    parent) keeps the daemon's liveness anchor set so refresh_live_presence keeps
    re-stamping it. The next user prompt re-stamps status=active, clearing this.
    Detached fire-and-forget — never adds latency to, or fails, the gate.
    """
    if not claude_session_id:
        return
    pending = None
    try:
        questions = (tool_input or {}).get("questions") or []
        if questions and isinstance(questions[0], dict):
            pending = (questions[0].get("question") or questions[0].get("header") or "")[:200] or None
    except Exception:
        pending = None
    try:
        import subprocess

        env_pid = os.environ.get("EMPIRICA_HOOK_PARENT_PID") or ""
        parent_pid = env_pid if env_pid.isascii() and env_pid.isdigit() else str(os.getppid())
        cmd = [
            "empirica",
            "practitioner",
            "write",
            "--session",
            claude_session_id,
            "--status",
            "blocked",
            "--session-pid",
            # ruling-shape runs this gate as a child and names Claude Code here; getppid() would be ruling-shape. The
            # value comes from the environment and lands in a child's argv, so only a pid is accepted: anything else
            # falls back to our own parent rather than becoming an argument.
            parent_pid,
            "--output",
            "json",
        ]
        # A value that begins with '-' is read by argparse as an option and the whole write is refused, so a question
        # such as "- which one?" silently lost the stamp. Strip the leading dashes; nothing left means no flag.
        pending = pending.lstrip("-").strip() if pending else None
        if pending:
            cmd += ["--pending-question", pending]
        # List-form argv, no shell. The pid is digits-only and the question cannot begin with '-' (both enforced above and
        # tested), so nothing in cmd can become an option or a shell word.
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def _hook_counters_path(tx_path: Path, suffix: str) -> Path:
    """Where the hook-owned counters live: beside the transaction file, never in it.

    The transaction file is workflow-owned (PREFLIGHT/POSTFLIGHT write it) and
    the counters were split out to give each file a single writer. Readers that
    looked for tool_call_count in the transaction file got 0 forever - the
    goalless nudge (fixed 2026-09-18) and task-completed's POSTFLIGHT prompt.
    One function for the path so a reader cannot drift from the writer again.
    """
    from empirica.utils.session_resolver import hook_counters_path_for_transaction

    return hook_counters_path_for_transaction(tx_path)


def _try_increment_tool_count(
    claude_session_id: str | None = None, tool_name: str | None = None, tool_input: dict | None = None
) -> tuple:
    """Increment tool_call_count in the hook counters file (separate from transaction).

    Orchestrates: transaction lookup, counter read-modify-write, phase tracking,
    file tracking, workflow trace recording, and atomic persistence.

    Returns (tool_call_count, avg_turns) or (0, 0) if no transaction.
    """

    suffix = _instance_suffix()
    empirica_session_id = _resolve_empirica_session_id(claude_session_id)

    tx_path = _locate_transaction_file(claude_session_id, suffix, empirica_session_id)
    if not tx_path:
        return 0, 0

    try:
        with open(tx_path) as f:
            tx = json.load(f)

        if tx.get("status") != "open":
            return 0, 0

        global _counted_tx
        _counted_tx = {
            "transaction_id": tx.get("transaction_id"),
            "preflight_timestamp": tx.get("preflight_timestamp"),
            "db_path": tx_path.parent / "sessions" / "sessions.db",
            "goal_ids": tx.get("goal_ids"),
        }
        avg = tx.get("avg_turns", 0)

        # Read existing counters
        counters_path = _hook_counters_path(tx_path, suffix)
        counters = {}
        if counters_path.exists():
            try:
                with open(counters_path) as f:
                    counters = json.load(f)
            except Exception:
                counters = {}

        counters["tool_call_count"] = counters.get("tool_call_count", 0) + 1
        count = counters["tool_call_count"]

        # Phase-split counting and tracking
        is_noetic = False
        if tool_name:
            is_noetic = _classify_tool_phase(tool_name, tool_input)
            _update_phase_counters(counters, tool_name, is_noetic)

        if tool_name:
            _track_edited_files(counters, tool_name, tool_input)

        if tool_name == "AskUserQuestion":
            counters["pending_user_response"] = True
            _stamp_blocked_presence(claude_session_id, tool_input)

        if tool_name:
            _record_workflow_trace(counters, tool_name, tool_input, is_noetic)

        _atomic_write_counters(counters, counters_path)
        return count, avg
    except Exception as exc:
        # Still non-fatal to the gate, but not silent: without the counters the autonomy and goalless
        # nudges never fire and nothing says why.
        print(f"sentinel-gate: tool counters not recorded: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 0, 0


def _compute_nudge(count: int, avg: int) -> str:
    """Compute autonomy nudge message based on tool call count vs average.

    Returns empty string if no nudge needed. Nudges are informational —
    Claude decides when to POSTFLIGHT based on coherence, not thresholds.
    """
    if avg <= 0 or count <= 0:
        return ""

    ratio = count / avg

    if ratio >= 2.0:
        return (
            f"AUTONOMY: Transaction extended ({count} tool calls, avg {avg}). "
            f"POSTFLIGHT strongly recommended to capture learning and maintain calibration."
        )
    elif ratio >= 1.5:
        return (
            f"AUTONOMY: Transaction at {count}/{avg} tool calls (1.5x avg). "
            f"Consider POSTFLIGHT soon to preserve measurement fidelity."
        )
    elif ratio >= 1.0:
        return (
            f"AUTONOMY: Transaction at {count}/{avg} tool calls (past avg). "
            f"Natural POSTFLIGHT point when current coherent chunk completes."
        )
    return ""


# Allow reasons the model must see: the gate failed open, could not run, or is unconvinced.
_ALLOW_REASONS_FOR_THE_MODEL = ("WARNING:", "ADVISORY:", "Sentinel error (fail-open)", "sentinel inactive")


def _allow_reason_needs_the_model(reason: str) -> bool:
    return any(marker in reason for marker in _ALLOW_REASONS_FOR_THE_MODEL)


def respond(decision: str, reason: str = "") -> None:
    """Output in Claude Code's expected format. Appends nudges on allow."""
    global _autonomy_nudge, _goalless_nudge, _remote_ops_nudge, _worktype_nudge, _file_relevance_nudge
    full_reason = reason
    show_nudge = False
    nudges = ""
    if decision == "allow":
        # An allow reason that says the gate is blind, failed open or is unconvinced is for the model
        # too: Claude Code drops permissionDecisionReason on allow, so it rides with the nudges.
        # Routine reasons ("Safe Bash ...") fire on every call and stay silent.
        parts = [reason] if _allow_reason_needs_the_model(reason) else []
        parts += [
            n
            for n in (
                _autonomy_nudge,
                _goalless_nudge,
                _remote_ops_nudge,
                _worktype_nudge,
                _file_relevance_nudge,
            )
            if n
        ]
        if parts:
            nudges = " | ".join(parts)
            full_reason = f"{reason} | {nudges}" if reason and reason not in parts else nudges
            show_nudge = True

    output: dict = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": full_reason,
        }
    }
    if show_nudge:
        # The nudges must ride additionalContext. On "allow", Claude Code discards
        # permissionDecisionReason before the model sees it — measured 2026-09-18
        # with a headless run and a positive control (the hook ran, its reason
        # never arrived; additionalContext in the same response did). Every nudge
        # below was written for a channel nobody read until this line.
        output["hookSpecificOutput"]["additionalContext"] = f"Sentinel: {nudges}"
    # Suppress output for "allow" UNLESS there's a nudge to show Claude
    if decision == "allow" and not show_nudge:
        output["suppressOutput"] = True
    print(json.dumps(output))
    _record_decision(decision)


def _decision_record():
    """empirica/core/decision_record.py, loaded from its file. Importing it through the package runs empirica/core's own
    imports (about 22 ms measured), and this runs after every call. None when empirica is not installed. The same function is
    copied into each hook that records an outcome; tests/test_decision_record.py keeps the copies identical."""
    try:
        import importlib.util

        spec = importlib.util.find_spec("empirica")
        if spec is None or not spec.submodule_search_locations:
            return None
        path = Path(next(iter(spec.submodule_search_locations))) / "core" / "decision_record.py"
        module_spec = importlib.util.spec_from_file_location("_empirica_decision_record", path)
        if module_spec is None or module_spec.loader is None:
            return None
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        return module
    except Exception:
        return None


def _record_decision(decision: str) -> None:
    """One line in the practice's decisions.jsonl for this decision. Never raises: the record must not change the decision."""
    if _record_input is None:
        return
    try:
        if (os.environ.get("EMPIRICA_DECISION_RECORD") or "").strip().lower() in ("0", "false", "no", "off"):
            return
        decision_record = _decision_record()
        if decision_record is None or not decision_record.enabled():
            return
        hook_input = _record_input
        tool_name = str(hook_input.get("tool_name") or "unknown")
        tool_input = hook_input.get("tool_input") or {}
        # Exactly the lookup the post hooks make (session's active work, else a practice-root cwd), and nothing else: a call's
        # two lines must land in one file, and its before- and after-snapshots must be of one tree.
        project = decision_record.project_path_for(hook_input.get("session_id"), hook_input.get("cwd"))
        inferred = None
        if tool_name == "Bash" and isinstance(tool_input, dict):
            inferred = decision_record.infer_shell_effects(
                str(tool_input.get("command") or ""),
                cwd=hook_input.get("cwd"),
                project_path=project,
                empirica_is_read=empirica_command_only_reads,
            )
        record = decision_record.build(
            tool_name=tool_name,
            tool_input=tool_input,
            decision=decision,
            rule=_decision_rule,
            tool_use_id=hook_input.get("tool_use_id"),
            claude_session_id=hook_input.get("session_id"),
            transaction_id=_tx_meta.get("transaction_id"),
            tx_status=_tx_meta.get("tx_status"),
            harness=(os.environ.get("EMPIRICA_HARNESS") or "claude-code").strip().lower() or "claude-code",
            permission_mode=hook_input.get("permission_mode"),
            inferred=inferred,
            turn_id=hook_input.get("turn_id"),
            sampled=bool(inferred)
            and decision_record.sampled(
                hook_input.get("tool_use_id"), reliable=inferred["reliable"] if inferred else None
            ),
        )
        if record["sampled"]:
            # Part A: the before half of an observed effect. `sampled` on the line means a before-snapshot exists: a denied
            # call never runs, and a call outside a practice has no git to compare, so neither keeps the flag.
            record["sampled"] = decision_record.store_before(
                hook_input.get("tool_use_id"), project, decision=decision, sampled=True
            )
        decision_record.append(record, decision_record.record_path(project))
    except Exception:
        pass


_UNAVAILABLE_MARKER = Path.home() / ".empirica" / "sentinel_unavailable.json"


def _respond_unavailable(reason: str, claude_session_id: str | None) -> None:
    """Allow, because a broken install must not lock a session out, but SAY so.

    This used to respond allow with suppressOutput, so on a seat whose hook
    interpreter could not import empirica (every pipx or Homebrew install, while
    setup wrote a bare python3 into the hooks) the Sentinel was off and nothing
    anywhere said it. Now the first such call in a Claude session carries the
    reason to the user (systemMessage) and the model (additionalContext), later
    ones stay quiet, and a marker records it for `doctor`. (David, 2026-09-25.)
    """
    first = True
    try:
        first = json.loads(_UNAVAILABLE_MARKER.read_text()).get("claude_session_id") != claude_session_id
    except (OSError, ValueError, AttributeError):
        pass
    try:
        _UNAVAILABLE_MARKER.parent.mkdir(parents=True, exist_ok=True)
        _UNAVAILABLE_MARKER.write_text(
            json.dumps(
                {"claude_session_id": claude_session_id, "reason": reason, "python": sys.executable, "at": time.time()}
            )
        )
    except OSError:
        pass
    harness = (os.environ.get("EMPIRICA_HARNESS") or "claude-code").strip().lower() or "claude-code"
    if harness == "claude-code":
        repair = "Re-run `empirica setup-claude-code` from your empirica install so the hooks use its interpreter."
    else:
        # `setup-claude-code` repairs Claude Code's hook settings, which no other harness reads.
        repair = (
            f"Make sure the empirica CLI is on PATH for {harness} (it runs hooks with the interpreter "
            "that script names)."
        )
        if harness == "codex":
            repair += " Then run `empirica diagnose --frontend ecodex`."
    msg = (
        f"Empirica Sentinel is OFF: this hook's Python ({sys.executable}) cannot import empirica ({reason}). "
        f"Tool calls are not being gated. {repair}"
    )
    output: dict = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": msg,
        }
    }
    if first:
        output["systemMessage"] = msg
        output["hookSpecificOutput"]["additionalContext"] = msg
    else:
        output["suppressOutput"] = True
    print(json.dumps(output))


def _clear_unavailable_marker() -> None:
    """The gate works again, so the marker must not keep reporting it off."""
    try:
        _UNAVAILABLE_MARKER.unlink(missing_ok=True)
    except OSError:
        pass


def resolve_project_root(claude_session_id: str | None = None) -> Path | None:
    """Resolve the correct project root using the shared project_resolver.

    Uses canonical get_active_project_path() from lib/project_resolver.py.
    NO CWD FALLBACK - fails explicitly if instance-aware mechanisms don't work.

    Args:
        claude_session_id: Claude Code conversation UUID from hook input

    Returns:
        Path to project root (parent of .empirica), or None if not found.
    """
    project_path = get_active_project_path(claude_session_id)
    if project_path:
        project_root = Path(project_path)
        if (project_root / ".empirica").exists():
            return project_root
    return None


def find_empirica_package() -> Path | None:
    """Find where empirica package can be imported from.

    This is ONLY for setting up sys.path to enable imports.
    Actual path resolution (DB location, etc.) is delegated to
    empirica.config.path_resolver after import.

    Returns:
        Path to add to sys.path, or None if empirica is already importable.
    """
    # Check if already importable (pip installed)
    try:
        import empirica.config.path_resolver  # noqa: F401  # pyright: ignore[reportUnusedImport,reportMissingImports]

        return None  # Already available, no path needed
    except ImportError:
        pass

    # No guessing. This used to walk up from the cwd for any directory holding an
    # `empirica` package, then try ~/empirical-ai/empirica and ~/empirica — so a
    # session inside any checkout, or a seat with an old clone at those paths,
    # ran that code instead of the installed package, and nothing recorded it.
    # Hooks now run the CLI's own interpreter (setup-claude-code), which imports
    # empirica natively; when it cannot, the caller says so instead.
    return None


def _get_current_project_id(db_conn, session_id: str) -> str | None:
    """Get project_id from session table (authoritative source).

    The session table stores the project_id that was resolved at session
    creation time. This is the SAME project_id that gets stored in reflexes
    table via store_vectors().

    Args:
        db_conn: Database connection
        session_id: Session UUID to look up

    Returns:
        project_id (UUID) from the session, or None
    """
    try:
        cursor = db_conn.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row and row[0]:
            return row[0]
    except Exception:
        pass
    return None


def get_last_compact_timestamp(project_root: Path) -> datetime | None:
    """Get timestamp of most recent compact from pre_summary snapshot."""
    try:
        ref_docs_dir = project_root / ".empirica" / "ref-docs"
        if not ref_docs_dir.exists():
            return None
        snapshots = sorted(ref_docs_dir.glob("pre_summary_*.json"), reverse=True)
        if not snapshots:
            return None
        # Parse: pre_summary_2026-01-21T12-30-45.json
        filename = snapshots[0].name
        ts = filename.replace("pre_summary_", "").replace(".json", "")
        # Convert 2026-01-21T12-30-45 to ISO
        date_part, time_part = ts.split("T")
        time_part = time_part.replace("-", ":")
        return datetime.fromisoformat(f"{date_part}T{time_part}")
    except Exception:
        return None


def is_plan_file(tool_input: dict) -> bool:
    """Check if a Write/Edit targets a plan file (.claude/plans/).

    Plan files are noetic artifacts — planning is investigation, not execution.
    Allow writes to plan files without requiring CHECK authorization.
    """
    file_path = tool_input.get("file_path", "")
    if not file_path:
        return False
    # Normalize path for reliable matching
    try:
        normalized = str(Path(file_path).resolve())
    except Exception:
        normalized = file_path
    return "/.claude/plans/" in normalized


# Per-tool flags that turn a normally-inert, safe-prefixed tool PRAXIC — it
# runs / deletes / writes / rewrites. The tool NAME is inert (find/fd/sort/yq/
# ast-grep all read by default), so a bare prefix match would wave these through;
# this is the membrane-hole class. A prefix match PLUS one of these flags is gated.
_TOOL_DANGEROUS_FLAGS: dict[str, frozenset[str]] = {
    # deletes files / runs arbitrary commands / writes files
    "find": frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}),
    # fd -x/-X run a command per result (find -exec equivalent)
    "fd": frozenset({"-x", "-X", "--exec", "--exec-batch"}),
    "fdfind": frozenset({"-x", "-X", "--exec", "--exec-batch"}),
    # sort -o / --output writes to a file; see the later entry for --compress-program
    # yq -i edits YAML in place; see the later entry for the split forms
    # ast-grep rewrites source in place
    "ast-grep": frozenset({"-U", "--update-all", "--rewrite"}),
    # yq -s / --split-exp writes one file per result
    "yq": frozenset({"-i", "--inplace", "--in-place", "-s", "--split-exp"}),
    # a preprocessor or pager option names a PROGRAM the tool will run
    "rg": frozenset({"--pre", "--hostname-bin"}),
    "ag": frozenset({"--pager"}),
    "ack": frozenset({"--pager"}),
    "bat": frozenset({"--pager"}),
    "man": frozenset({"-P", "--pager", "-H", "--html", "-C", "--config-file"}),
    # opt-in flags that make a read verb run a program: `--ext-diff` the diff.external command, `--textconv` a textconv driver's command.
    # This does NOT make plain `git diff` safe from an external program: with diff.external set (or GIT_EXTERNAL_DIFF in the environment)
    # a bare `git diff` already runs it, and no flag guard can see that. (-C / --config-file on man names a man-db config that can DEFINE
    # the pager, nroff or compressor it executes.)
    "git": frozenset({"--ext-diff", "--textconv"}),
    # linters and analyzers: fix in place, write reports, create stubs, install packages
    "ruff": frozenset({"--fix", "--fix-only", "--unsafe-fixes", "--add-noqa", "--output-file"}),
    "pip-audit": frozenset({"--fix", "-o", "--output"}),
    "pyright": frozenset({"--createstub"}),
    "mypy": frozenset({"--install-types", "--junit-xml"}),
    "flake8": frozenset({"--output-file"}),
    "pylint": frozenset({"--output"}),
    "radon": frozenset({"-O", "--output-file"}),
    # output-to-file options on otherwise read-only listers
    "tree": frozenset({"-o"}),
    "info": frozenset({"-o", "--output"}),
    "scc": frozenset({"-o", "--output"}),
    "sort": frozenset({"-o", "--output", "--compress-program"}),
    # file -C compiles the magic file it is given and writes <name>.mgc
    "file": frozenset({"-C", "--compile"}),
}

# awk family writes via print/printf > "file" INSIDE its program (the
# redirect-outside-quotes guard can't see it) and execs via system(...).
_AWK_WRITE_RE = re.compile(r"(print|printf)[^;\n]*>>?\s*\"")
_AWK_NAMES = frozenset({"awk", "gawk", "mawk", "nawk"})

# sed needs its own branch rather than a flag SET, because in-place is not one
# token. GNU sed takes an optional suffix (`-i.bak`) and allows short-flag
# clustering (`-ni`), so exact-token membership would miss both and wave through
# a genuine in-place edit. Any short cluster containing `i` counts.
_SED_NAMES = frozenset({"sed", "gsed"})


_SED_VALUE_LETTERS = frozenset("efl")  # -e SCRIPT, -f FILE, -l N: the value is attached or the next word
_SED_LONG_VALUES = frozenset({"--expression", "--file", "--line-length"})


def _sed_edits_in_place(stripped: str) -> bool:
    """True if this sed invocation writes files rather than stdout.

    Every word is scanned up to ``--``, not only those before the script: GNU getopt permutes, so ``sed 's/a/b/' -i f``
    and ``sed -e 's/a/b/' -i f`` edit in place too. A value-taking flag's value is skipped, so ``-e 's/-i/x/'`` is not
    read as ``-i``.
    """
    toks = _tool_tokens(stripped)[1:]
    i = 0
    while i < len(toks):
        tok = toks[i]
        i += 1
        if tok == "--":
            break
        if tok.startswith("--"):
            name, eq, _ = tok.partition("=")
            if name in ("--in-place", "--inplace"):
                return True
            if name in _SED_LONG_VALUES and not eq:
                i += 1
            continue
        if not tok.startswith("-") or tok == "-":
            continue  # the script or a file operand
        for j, letter in enumerate(tok[1:], start=1):
            if letter == "i":  # -i, -i.bak, -ni, -ni.bak: the rest of the word is the suffix
                return True
            if letter in _SED_VALUE_LETTERS:
                if j == len(tok) - 1:
                    i += 1  # the value is the next word
                break
    return False


# nvidia-smi is dual-mode on ONE binary, and the write side resets hardware.
#
# Requested by mesh-support after the gate stopped a live GPU diagnosis: the
# query form prints CSV and mutates nothing, and there is no /proc or /sys path
# that cheaply gives memory + utilisation + temperature together, so the
# workaround genuinely lost information mid-incident.
#
# ALLOWLIST, NOT DENYLIST — deliberately the inverse of _TOOL_DANGEROUS_FLAGS.
# For find/fd/yq the mutating flags are few and the cost of missing one is a
# written file. Here the mutating set is large (-pm -pl -ac -rac -lgc -rgc -lmc
# -rmc -r -e -p -c -dm -fdm -am -caa --gom, plus subcommands like `drain`) and
# the cost of missing one is `--gpu-reset` on a live box. An unfinished denylist
# fails OPEN; an allowlist of recognised read forms fails CLOSED, and anything
# this does not recognise stays praxic.
#
# Two traps worth naming, because both LOOK inert:
#   -i / --id  is a device SELECTOR here, not yq's in-place. It must be allowed.
#   -f / --filename  WRITES the output to a file. It must not.
_NVIDIA_SMI_NAMES = frozenset({"nvidia-smi"})

#: Flags whose presence keeps an nvidia-smi call noetic. Bare `nvidia-smi` and
#: any combination of these is a read; anything else is not.
_NVIDIA_SMI_READ_FLAGS = frozenset(
    {
        "-L",
        "--list-gpus",
        "-B",
        "--list-excluded-gpus",
        "-q",
        "--query",
        "-i",
        "--id",  # device selector, NOT in-place
        "-l",
        "--loop",
        "-lms",
        "--loop-ms",
        "-d",
        "--display",
        "-u",
        "--unit",
        "-x",
        "--xml-format",
        "--help",
        "-h",
        "--version",
        "-v",
    }
)

#: Read flags that take a separate argument (`-i 0`, `-d MEMORY`).
_NVIDIA_SMI_VALUED_READ_FLAGS = frozenset(
    {"-i", "--id", "-d", "--display", "-l", "--loop", "-lms", "--loop-ms", "-u", "--unit"}
)

#: Long options that take a value and are still reads (`--query-gpu=...`).
_NVIDIA_SMI_READ_PREFIXES = ("--query", "--format=", "--id=", "--display=", "--loop=", "--loop-ms=")


def _nvidia_smi_is_read_only(stripped: str) -> bool:
    """True only when EVERY token is a recognised read form. Unknown → False.

    Fails closed by construction: a flag nobody has enumerated is treated as a
    write, so the day nvidia adds an option this list has never heard of, the
    gate asks rather than assumes.
    """
    expect_value = False
    for tok in stripped.split()[1:]:
        if expect_value and not tok.startswith("-"):
            # The argument to a recognised read flag: `-i 0`, `-d MEMORY`.
            # POSITIONAL rather than shape-based — an earlier version accepted
            # only digits and GPU- ids, which gated the legitimate
            # `-q -d MEMORY`. Safe because an unrecognised flag returns False
            # BEFORE its value is ever reached: `-f out.txt` dies on `-f`.
            expect_value = False
            continue
        expect_value = False
        if tok in _NVIDIA_SMI_VALUED_READ_FLAGS:
            expect_value = True
            continue
        if tok in _NVIDIA_SMI_READ_FLAGS:
            continue
        if tok.startswith(_NVIDIA_SMI_READ_PREFIXES):
            continue
        return False
    return True


# git branch / tag / remote are on the safe-prefix list for their LIST forms, but the
# same verbs create, move and delete refs and remotes (`git branch -D x`, `git tag v1`,
# `git remote add o u`). The list forms are the allowlist; anything else is a mutation.
_GIT_BRANCH_READ_FLAGS = frozenset(
    {"-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--list", "-l", "--show-current"}
    | {"--no-color", "--color", "--column", "--no-column", "-i", "--ignore-case"}
)
_GIT_TAG_READ_FLAGS = frozenset(
    {"-l", "--list", "-v", "--verify", "--no-color", "--color", "--column", "--no-column", "-i", "--ignore-case"}
)
_GIT_REF_VALUE_FLAGS = frozenset(
    {"--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--sort", "--format"}
)
#: The value flags that put branch and tag into list mode wherever they stand, so a remaining word is a pattern (git creates
#: nothing for `git branch --merged main newname`; checked 2026-11-18). --sort and --format do not.
_GIT_LIST_MODE_FLAGS = frozenset({"--contains", "--no-contains", "--merged", "--no-merged", "--points-at"})


def _git_ref_command_mutates(cmd: str) -> bool:
    """True for `git branch|tag|remote` invocations that are not a pure listing."""
    parts = _normalize_git_globals(cmd.strip()).split()
    if len(parts) < 2 or parts[0] != "git" or parts[1] not in ("branch", "tag", "remote"):
        return False
    sub, rest = parts[1], parts[2:]
    if sub == "remote":
        if rest[:1] in (["-v"], ["--verbose"]):
            rest = rest[1:]
        return bool(rest) and rest[0] not in ("show", "get-url")
    read_flags = _GIT_BRANCH_READ_FLAGS if sub == "branch" else _GIT_TAG_READ_FLAGS
    # list mode is decided by the whole command, not left to right: git applies the flag wherever it stands. A word a
    # value flag consumes (`git branch --format --contains newb`) is not a flag (second review pass, 2026-11-18).
    own: list[str] = []
    _skip = False
    for t in rest:  # left to right: a consumed word consumes nothing
        if _skip:
            _skip = False
            continue
        own.append(t)
        _skip = t in _GIT_REF_VALUE_FLAGS
    listing = any(t in ("--list", "-l") or t.split("=", 1)[0] in _GIT_LIST_MODE_FLAGS for t in own)
    expect_value = False
    for tok in rest:
        if expect_value:
            expect_value = False
            continue
        if tok in _GIT_REF_VALUE_FLAGS:
            expect_value = True
        elif (
            (tok.startswith("--") and "=" in tok and tok.split("=", 1)[0] in _GIT_REF_VALUE_FLAGS)
            or tok in read_flags
            or (sub == "tag" and re.fullmatch(r"-n\d*", tok))
        ):
            continue
        elif tok.startswith("-"):
            return True
        elif not listing:
            return True  # a bare name creates a branch or tag
    return False


_AWK_PIPE_OR_WRITE_RE = re.compile(r"(?:print|printf)[^;\n{}]*(?:\||>>?)|\|&|\|\s*getline")


def _awk_runs_or_writes(stripped: str) -> bool:
    """awk programs can pipe to a command, read from one (`"cmd" | getline`), redirect to a computed
    target, load a program file, or (gawk) edit in place. A `|` inside a regex is not one of these:
    the pipe forms are recognised by what stands around them."""
    if re.search(r"system\s*\(", stripped) or _AWK_WRITE_RE.search(stripped):
        return True
    # A `|` or `>` inside a string literal or a parenthesised comparison is data, not a pipe or a redirect.
    bare = re.sub(r"\([^()]*\)", "()", re.sub(r'"(?:\\.|[^"\\])*"', '""', stripped))
    if _AWK_PIPE_OR_WRITE_RE.search(bare):
        return True
    for tok in _tool_tokens(stripped)[1:]:
        if tok in ("-f", "--file", "-i", "--include", "inplace") or tok.startswith(("--file=", "--include=")):
            return True
    return False


def _tool_tokens(stripped: str) -> list[str]:
    try:
        return shlex.split(stripped)
    except ValueError:
        return stripped.split()


def _skip_delimited(script: str, i: int, delim: str) -> int:
    """Index just after the closing `delim` (backslash escapes the next character)."""
    n = len(script)
    while i < n:
        if script[i] == "\\":
            i += 2
            continue
        if script[i] == delim:
            return i + 1
        i += 1
    return n


def _sed_skip_address(script: str, i: int) -> int:
    """Skip a sed address: numbers, $, ranges, steps, negation, /re/ and \\cREc, with I/M flags."""
    n = len(script)
    while i < n:
        c = script[i]
        if c.isdigit() or c in "$,~+! \t":
            i += 1
        elif c == "/" or (c == "\\" and i + 1 < n):
            delim = "/" if c == "/" else script[i + 1]
            i = _skip_delimited(script, i + (1 if c == "/" else 2), delim)
            while i < n and script[i] in "IM":
                i += 1
        else:
            break
    return i


def _sed_script_writes_or_execs(script: str) -> bool:
    """True if a sed script has a w/W/e command or an s///w or s///e flag (GNU sed). A small parser,
    not a regex: `s/we/ew/` is a substitution, not a write."""
    i, n = 0, len(script)
    while i < n:
        if script[i] in " \t\n;{}":
            i += 1
            continue
        i = _sed_skip_address(script, i)
        if i >= n:
            break
        cmd = script[i]
        i += 1
        if cmd in "wWe":
            return True
        if cmd == "s":
            if i >= n:
                return True
            delim = script[i]
            i = _skip_delimited(script, _skip_delimited(script, i + 1, delim), delim)
            while i < n and script[i] not in ";}\n ":
                if script[i] in "we":
                    return True
                i += 1
        elif cmd == "y":
            if i >= n:
                return True
            delim = script[i]
            i = _skip_delimited(script, _skip_delimited(script, i + 1, delim), delim)
        elif cmd in "aicrR:#":
            nl = script.find("\n", i)
            i = n if nl < 0 else nl
        elif cmd in "bBtT":
            while i < n and script[i] not in ";\n":
                i += 1
    return False


def _sed_runs_or_writes(stripped: str) -> bool:
    """Collect the script(s) the way sed reads its command line: `-e X`, `-eX`, a cluster ending in `e`, `--expression=X`,
    or the first operand when there is no -e; `-f`/`--file` is a script file this check cannot read. Options that take
    a value (`-l N`, `--line-length N`) must not have the value mistaken for the script."""
    toks = _tool_tokens(stripped)[1:]
    scripts: list[str] = []
    have_script = False
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok in ("--file",) or tok.startswith("--file="):
            return True
        if tok == "--expression":
            have_script = True
            if i + 1 < len(toks):
                scripts.append(toks[i + 1])
            i += 2
            continue
        if tok.startswith("--expression="):
            have_script = True
            scripts.append(tok.split("=", 1)[1])
        elif tok == "--line-length":
            i += 2
            continue
        elif tok.startswith("--"):
            pass
        elif tok.startswith("-") and len(tok) > 1:
            consumed = 1
            for pos, ch in enumerate(tok[1:], 1):
                if ch == "f":
                    return True
                if ch in "el":
                    attached = tok[pos + 1 :]
                    if attached:
                        value = attached
                    else:
                        value = toks[i + 1] if i + 1 < len(toks) else ""
                        consumed = 2
                    if ch == "e":
                        have_script = True
                        scripts.append(value)
                    break
            i += consumed
            continue
        elif not have_script and not scripts:
            scripts.append(tok)
            have_script = True
        i += 1
    return any(_sed_script_writes_or_execs(s) for s in scripts)


_CURL_WRITE_OR_SEND_LONG = frozenset(
    {
        "--output",
        "--remote-name",
        "--remote-name-all",
        "--output-dir",
        "--upload-file",
        "--data",
        "--data-raw",
        "--data-binary",
        "--data-urlencode",
        "--data-ascii",
        "--form",
        "--form-string",
        "--json",
        "--config",
        "--dump-header",
        "--cookie-jar",
        "--trace",
        "--trace-ascii",
        "--stderr",
        "--create-dirs",
        "--ftp-create-dirs",
        "--libcurl",
    }
)
_CURL_WRITE_OR_SEND_SHORT = frozenset("oOTdFKDc")


def _curl_method(tok: str, nxt: str) -> tuple[str, int] | None:
    """(method, tokens consumed) when `tok` sets the request method, else None."""
    if tok in ("--request", "-X"):
        return nxt, 2
    if tok.startswith("--request="):
        return tok.split("=", 1)[1], 1
    if tok.startswith("-X") and len(tok) > 2:
        return tok[2:], 1
    return None


def _curl_writes_or_sends(stripped: str) -> bool:
    """curl writes a file (-o/-O/-D/-c/--trace), sends a body (-d/-F/-T/--json) or uses a non-GET
    method, or loads a config file that can do any of it. `-o /dev/null` is a status probe."""
    toks = _tool_tokens(stripped)[1:]
    i = 0
    while i < len(toks):
        tok = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        method = _curl_method(tok, nxt)
        if method is not None:
            if method[0].upper() not in ("GET", "HEAD"):
                return True
            i += method[1]
            continue
        if tok == "--output=/dev/null":
            i += 1
            continue
        if tok in ("-o", "--output") and nxt == "/dev/null":
            i += 2
            continue
        if tok.startswith("--"):
            if tok.split("=", 1)[0] in _CURL_WRITE_OR_SEND_LONG:
                return True
        elif tok.startswith("-") and len(tok) > 1:
            if tok.endswith("o") and nxt == "/dev/null" and not any(c in "OTdFKDc" for c in tok[1:]):
                i += 2
                continue
            if any(c in _CURL_WRITE_OR_SEND_SHORT for c in tok[1:]):
                return True
            if tok.endswith("X") and nxt.upper() not in ("GET", "HEAD"):  # a cluster ending in X takes the method
                return True
        i += 1
    return False


_WGET_WRITE_OR_SEND = frozenset(
    {
        "-o",
        "--output-file",
        "-a",
        "--append-output",
        "-P",
        "--directory-prefix",
        "--post-data",
        "--post-file",
        "--method",
        "--body-data",
        "--body-file",
        "-m",
        "--mirror",
        "-r",
        "--recursive",
        "-b",
        "--background",
        "-e",
        "--execute",
        "--output-document",
        "--save-cookies",
        "--warc-file",
    }
)


def _wget_writes_or_sends(stripped: str) -> bool:
    for tok in _tool_tokens(stripped)[1:]:
        if tok.startswith("-O") and tok != "-O-":
            return True
        if tok.split("=", 1)[0] in _WGET_WRITE_OR_SEND:
            return True
    return False


def _gh_api_mutates(stripped: str) -> bool:
    """`gh api` is a GET unless a field, an input file or a method says otherwise. GraphQL always POSTs a query;
    it mutates when the text says `mutation` or the query comes from a file.

    Short flags may be attached (`-XDELETE`, `-ftitle=x`, `-Fquery=@m.gql`). An explicit `-X GET` makes `-f`/`-F`
    query parameters, not a body.
    """
    toks = _tool_tokens(stripped)
    if len(toks) < 3 or toks[1] != "api":
        return False
    rest = toks[2:]
    method = "GET"
    explicit_method = False
    has_field = False
    from_file = False
    i = 0
    while i < len(rest):
        tok = rest[i]
        value = None
        if tok in ("-X", "--method"):
            value = rest[i + 1] if i + 1 < len(rest) else ""
            i += 1
        elif tok.startswith("--method="):
            value = tok.split("=", 1)[1]
        elif tok.startswith("-X") and len(tok) > 2:
            value = tok[2:]
        if value is not None:
            method, explicit_method = value.upper(), True
        elif tok in ("--input",) or tok.startswith("--input="):
            return True
        elif tok in ("-f", "-F", "--field", "--raw-field") or tok.startswith(("--field=", "--raw-field=")):
            has_field = True
            val = rest[i + 1] if i + 1 < len(rest) and "=" not in tok else tok
            from_file = from_file or "@" in val
        elif tok[:2] in ("-f", "-F") and len(tok) > 2:
            has_field = True
            from_file = from_file or "@" in tok
        i += 1
    if "graphql" in rest:
        return "mutation" in stripped.lower() or from_file
    if method != "GET":
        return True
    return has_field and not explicit_method


_GIT_OUTPUT_VERBS = frozenset({"diff", "log", "show", "shortlog", "grep", "blame", "range-diff"})


def _git_read_verb_writes(stripped: str) -> bool:
    """`git diff|log|show --output=FILE` writes a file; `git grep -O<cmd>` runs a pager program."""
    toks = _normalize_git_globals(stripped).split()
    if len(toks) < 2 or toks[0] != "git" or toks[1] not in _GIT_OUTPUT_VERBS:
        return False
    for tok in toks[2:]:
        if tok == "--output" or tok.startswith("--output="):
            return True
        if toks[1] == "grep" and (tok.startswith("-O") or tok.startswith("--open-files-in-pager")):
            return True
    return False


def _positional_output_file(stripped: str, valued: frozenset[str]) -> bool:
    """`xxd IN OUT` and `uniq IN OUT` write OUT. Two or more positionals means an output file."""
    toks = _tool_tokens(stripped)[1:]
    positional = 0
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok in valued:
            i += 2
            continue
        if not tok.startswith("-") or tok == "-":
            positional += 1
        i += 1
    return positional >= 2


_XXD_VALUED = frozenset({"-c", "-g", "-l", "-o", "-s", "-n", "-cols", "-groupsize", "-len", "-seek"})
_UNIQ_VALUED = frozenset({"-f", "-s", "-w"})
_HOSTNAME_READS = frozenset(
    {"-f", "--fqdn", "-s", "--short", "-i", "--ip-address", "-I", "--all-ip-addresses", "-a", "--alias"}
    | {"-d", "--domain", "-A", "--all-fqdns", "-y", "--yp", "--nis", "-V", "--version", "-h", "--help"}
)


def _mount_changes_state(stripped: str) -> bool:
    """Bare `mount` and `mount -l|-t TYPE` list; anything else mounts, remounts or binds."""
    toks = _tool_tokens(stripped)[1:]
    i = 0
    while i < len(toks):
        if toks[i] in ("-t", "--types"):
            i += 2
            continue
        if toks[i] not in ("-l", "--show-labels", "-h", "--help", "-V", "--version"):
            return True
        i += 1
    return False


def _date_sets_the_clock(stripped: str) -> bool:
    """`date -s`, `--set` and a bare MMDDhhmm positional set the system clock; `+FORMAT` and -d/-r read."""
    toks = _tool_tokens(stripped)[1:]
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok in ("-d", "--date", "-r", "--reference", "-f", "--file"):
            i += 2
            continue
        if tok == "-s" or tok.startswith("--set"):
            return True
        if tok.startswith("-"):
            i += 1
            continue
        if not tok.startswith("+"):
            return True
        i += 1
    return False


#: `plutil -p` and `-lint` read; every other mode edits or converts a plist, and `-o` names an output file for any of them.
_PLUTIL_WRITE_FLAGS = frozenset({"-o", "-replace", "-insert", "-remove", "-convert", "-extract", "-create"})
#: What `pmset -g` is documented to report. An ALLOWLIST: a setting name (`sleep`, `womp`), a case variant or a stray
#: selector after `-g` is not a query and gates, rather than being guessed harmless.
_PMSET_QUERIES = frozenset(
    {"-g", "live", "custom", "cap", "sched", "ups", "batt", "ps", "log", "rawlog", "therm", "thermlog", "assertions"}
    | {"powerstate", "stats", "systemstate", "adapter", "history", "historydetailed", "trace", "everything"}
    | {"accessories", "sleepstates", "measurements", "userclients", "uuid", "ac"}
)
#: Spellings only the SHELL expands: `$'...'` / `$"..."`, brace expansion and a backslash. The guards below read the command with
#: shlex, which does none of that, so `plutil -p x $'-convert'` shows them a harmless word while bash runs `-convert`.
_SHELL_SPELLED = re.compile(r"""\$['"]|\{[^}]*[,]|\{[^}]*\.\.[^}]*\}|\\""")


def _pmset_sets_state(stripped: str) -> bool:
    """`pmset -g [query words]` reports; anything else, or a word that is not a query, changes or may change power state."""
    toks = _tool_tokens(stripped)[1:]
    if not toks or toks[0] != "-g":
        return True
    return any(tok not in _PMSET_QUERIES for tok in toks[1:])


def _plist_or_power_tool_mutates(stripped: str, head: str) -> bool:
    """`plutil` outside its read modes, `pmset` outside a `-g` query, or either spelled so only the shell sees the flag."""
    if _SHELL_SPELLED.search(stripped):
        return True
    if head == "plutil":
        return any(tok in _PLUTIL_WRITE_FLAGS for tok in _tool_tokens(stripped)[1:])
    return _pmset_sets_state(stripped)


def _tool_mode_mutates(stripped: str, head: str) -> bool:
    """Tool-specific write/exec modes that a flag set cannot express (programs, positionals, methods)."""
    if head in _AWK_NAMES:
        return _awk_runs_or_writes(stripped)
    if head in _SED_NAMES:
        return _sed_runs_or_writes(stripped) or _sed_edits_in_place(stripped)
    if head == "curl":
        return _curl_writes_or_sends(stripped)
    if head == "wget":
        return _wget_writes_or_sends(stripped)
    if head == "gh":
        return _gh_api_mutates(stripped)
    if head == "git":
        return _git_read_verb_writes(stripped)
    if head == "xxd":
        return _positional_output_file(stripped, _XXD_VALUED)
    if head == "uniq":
        return _positional_output_file(stripped, _UNIQ_VALUED)
    if head == "mount":
        return _mount_changes_state(stripped)
    if head == "hostname":
        return any(tok not in _HOSTNAME_READS for tok in _tool_tokens(stripped)[1:])
    if head == "date":
        return _date_sets_the_clock(stripped)
    if head in ("plutil", "pmset"):
        return _plist_or_power_tool_mutates(stripped, head)
    if head == "mypy":  # --html-report, --xml-report, --any-exprs-report, ...: each writes a directory
        return any(tok.split("=", 1)[0].endswith("-report") for tok in _tool_tokens(stripped)[1:])
    return False


def _sort_short_output(stripped: str) -> bool:
    """`sort -ofile` and clusters like `-ro` name an output file through the short form; GNU sort also accepts any
    unambiguous prefix of a long option (`--out`, `--compress-prog`)."""
    for tok in _tool_tokens(stripped)[1:]:
        name = tok.split("=", 1)[0]
        if (
            name.startswith("--")
            and len(name) >= 5
            and ("--output".startswith(name) or "--compress-program".startswith(name))
        ):
            return True
        if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1 and "o" in tok[1:]:
            return True
    return False


def _has_dangerous_tool_flags(cmd: str) -> bool:
    """True if ``cmd`` is a safe-prefixed tool invoked with a mutating/exec flag
    its prefix would otherwise wave through (the membrane-hole class).

    Closes the holes where the tool NAME is inert but a flag makes it praxic:
    find -delete/-exec, fd -x, sort -o, yq -i, ast-grep --rewrite, and awk
    system()/print-to-file. Known residuals (rare, low-severity): ``uniq IN OUT``
    positional output, and combined short flags like ``-iX`` — both degrade to
    "needs CHECK" at worst if ever extended, never a silent allow elsewhere.
    """
    # `2>/dev/null` and `2>&1` are not arguments: left in, `date +%s 2>/dev/null` read as a clock set and `uniq -c f 2>&1`
    # as an output file.
    stripped = SAFE_REDIRECT_PATTERN.sub("", cmd.lstrip()).strip()
    head = stripped.split(" ", 1)[0]
    if head == "git" and _git_ref_command_mutates(stripped):
        return True
    if _tool_mode_mutates(stripped, head):
        return True
    if head == "sort" and _sort_short_output(stripped):
        return True
    if head in _NVIDIA_SMI_NAMES:
        # Inverted sense: dangerous unless recognised as a read. See the
        # allowlist-not-denylist note above — the mutating set is large and one
        # of its members resets the GPU.
        return not _nvidia_smi_is_read_only(stripped)
    flags = _TOOL_DANGEROUS_FLAGS.get(head)
    if flags:
        for tok in _tool_tokens(stripped)[1:]:  # shlex, so a quoted flag ("-P", '--pager=cat') is the flag it names
            if tok in flags:
                return True
            name = tok.split("=", 1)[0]
            if tok.startswith("--") and "=" in tok and name in flags:
                return True
            if (
                head in _GETOPT_ABBREVIATING
                and name not in _REAL_LONG_FLAGS.get(head, ())
                and _abbreviates_a_flag(name, flags)
            ):
                return True
            if head == "man" and _man_short_cluster_runs_a_program(tok):
                return True
    return False


# Tools whose option parser is getopt_long: it accepts any UNAMBIGUOUS PREFIX of a long option (`man --conf cfg` is `--config-file cfg`,
# `git blame --textco` is `--textconv`), so an exact-token denylist leaks. A prefix of a dangerous long flag gates, ambiguous or not: a
# gate costs a CHECK, a leak runs a program. Two letters after the dashes are required so a one-letter stub does not gate everything.
_GETOPT_ABBREVIATING = frozenset({"man", "git"})
_MIN_ABBREVIATION = (
    4  # "--" plus two letters: `man --co` (config-file) and `man --ht` (html) are unique prefixes getopt accepts
)
# Real long options of these tools that are ALSO a prefix of a dangerous one: an exact option beats a prefix match in getopt, so they are
# what they say (git's `--text` is `-a`; it is also the start of `--textconv`).
_REAL_LONG_FLAGS: dict[str, frozenset[str]] = {"git": frozenset({"--text"})}


def _abbreviates_a_flag(name: str, flags: frozenset[str]) -> bool:
    """True when `name` (a `--long` token without its `=value`) is a prefix of one of the dangerous long flags."""
    return (
        name.startswith("--")
        and len(name) >= _MIN_ABBREVIATION
        and any(f.startswith(name) for f in flags if f.startswith("--"))
    )


def _man_short_cluster_runs_a_program(tok: str) -> bool:
    """man's -P (pager), -H (html browser) and -C (config file that can define the programs it runs) also arrive attached to their value
    (`-Pcat`, `-C/tmp/m.conf`) or inside a cluster (`-aC file`). Any single-dash token carrying one of them gates."""
    return len(tok) > 1 and tok[0] == "-" and tok[1] != "-" and any(c in tok[1:] for c in "PHC")


# git accepts GLOBAL options between the binary and the subcommand, so the
# read verbs in SAFE_BASH_PREFIXES ("git status", "git log", …) miss every
# invocation that uses one. `git -C <path> status` is the common case — it is
# how you read a SIBLING repo without cd — and it was denied while the identical
# `git status` flowed.
#
# Only INERT globals are stripped. `-c <key>=<val>` and `--config-env` are
# deliberately NOT here: `git -c alias.x='!rm -rf /' x` executes a shell command,
# so a config-setting invocation must keep failing the prefix match.
_GIT_INERT_GLOBAL_FLAGS = ("--no-pager", "--paginate", "--literal-pathspecs", "--no-replace-objects")
_GIT_INERT_GLOBAL_VALUED = ("--git-dir", "--work-tree", "--namespace")


def _normalize_git_globals(cmd: str) -> str:
    """Rewrite `git <inert globals> <subcmd> …` as `git <subcmd> …`.

    Verb-preserving by construction: the subcommand is whatever survives, so
    `git -C /repo push` normalizes to `git push` and is still rejected. This
    widens WHICH INVOCATIONS reach the check, never what the check permits.
    """
    parts = cmd.split()
    if not parts or parts[0] != "git":
        return cmd
    i = 1
    while i < len(parts):
        tok = parts[i]
        if tok == "-C" and i + 1 < len(parts):
            i += 2
        elif tok in _GIT_INERT_GLOBAL_FLAGS or (tok.startswith(_GIT_INERT_GLOBAL_VALUED) and "=" in tok):
            i += 1
        else:
            break
    if i == 1:
        return cmd
    return "git " + " ".join(parts[i:])


_ENV_PREFIX_RE = re.compile(r"env(?:\s+|$)")
_ENV_ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|\S*)\s*")

#: Variables that change WHAT RUNS rather than what a program reads: the search path, the dynamic loader, shell and
#: interpreter start-up files, and the editors, pagers and helper commands that git and friends exec. `env PATH=/tmp/evil ls`
#: ran /tmp/evil/ls and `PATH=/tmp/evil; ls` did the same across a chain, both classified safe (goal 59854adc). HOME and
#: XDG_CONFIG_HOME are here because git reads `core.pager`, aliases and hooks from the config they point at.
_EXEC_ENV_NAMES = frozenset(
    {"PATH", "IFS", "ENV", "BASH_ENV", "SHELLOPTS", "BASHOPTS", "PS4", "PROMPT_COMMAND", "CDPATH", "GLOBIGNORE"}
    | {"PAGER", "MANPAGER", "EDITOR", "VISUAL", "LESSOPEN", "LESSCLOSE", "BROWSER", "SSH_ASKPASS", "HOME", "SHELL"}
    | {"TERMINFO", "TERMINFO_DIRS", "ZDOTDIR", "INPUTRC", "MAKEFLAGS", "CC", "CXX", "CFLAGS", "LDFLAGS", "GCONV_PATH"}
    | {"LOCPATH", "NLSPATH", "HOSTALIASES", "RESOLV_HOST_CONF", "GLIBC_TUNABLES"}
)
#: Families, not enumerations: `GIT_TRACE*` APPENDS to any path it is given, `GIT_DIR` points git at a repository whose config
#: can name a pager or fsmonitor to exec, `RIPGREP_CONFIG_PATH` can carry `--pre=<program>`. A denylist is never complete; a
#: variable no one has listed yet is the residual risk of letting any assignment through at all.
_EXEC_ENV_PREFIXES = (
    "LD_",
    "DYLD_",
    "PYTHON",
    "NODE_",
    "NPM_",
    "PERL",
    "RUBY",
    "GIT_",
    "CARGO_",
    "RUST",
    "PIP_",
    "BASH_",
    "JAVA",
    "_JAVA",
    "XDG_",
    "RIPGREP_",
    "BAT_",
    "GH_",
    "LESS",
    # Cloud and infrastructure CLIs read a config or credential helper from the path these name, and the config can name a
    # program to run (a kubeconfig exec plugin, a docker credential helper, a pager). The infra work types allow these CLIs.
    "KUBE",
    "AWS_",
    "AZURE_",
    "GOOGLE_",
    "CLOUDSDK_",
    "GCLOUD",
    "DOCKER_",
    "SYSTEMD_",
    "PSQL",
    "PG",
    "TF_",
    "TERRAFORM_",
    "ANSIBLE_",
    "HELM_",
    "VAULT_",
)


def _env_name_changes_execution(name: str) -> bool:
    return name in _EXEC_ENV_NAMES or name.startswith(_EXEC_ENV_PREFIXES)


#: Commands that are safe ONLY as written, with nothing after them. A prefix entry cannot say that: `claude --version`
#: as a prefix also matched `claude --version -p 'rm -rf x'` and `claude --version-evil`.
_EXACT_SAFE_COMMANDS = frozenset({"claude --version"})


def _streams_without_end(cmd: str) -> bool:
    """True for `vmstat 1`, `iostat -x 2`, `free -s 1`: an interval with no count, which prints until killed.

    These tools change nothing, so this is not a write guard. A stream is kept out of the every-work-type list
    because it never returns; the infra work types still allow it (INFRA_SAFE_PREFIXES).
    """
    words = cmd.split()
    if not words:
        return False
    if words[0] in ("vmstat", "iostat"):
        # `[interval [count]]`: one bare number is an interval alone.
        return sum(1 for word in words[1:] if word.isdigit()) == 1
    if words[0] == "free":
        interval = any(
            w == "-s" or w.startswith("--seconds") or (w.startswith("-s") and w[2:].isdigit()) for w in words[1:]
        )
        count = any(w == "-c" or w.startswith("--count") or (w.startswith("-c") and w[2:].isdigit()) for w in words[1:])
        return interval and not count
    return False


def _matches_safe_prefix(cmd: str) -> bool:
    """Check if a command matches any SAFE_BASH_PREFIXES entry.

    A prefix match is necessary but NOT sufficient: a normally-inert tool made
    mutating/exec by a flag (find -delete, awk system(), fd -x, sort -o, yq -i,
    ast-grep --rewrite) is rejected even when its prefix matches. See
    _has_dangerous_tool_flags — the centralized chokepoint guard.
    """
    if _has_dangerous_tool_flags(cmd):
        return False
    if _streams_without_end(cmd):
        return False
    # Strip git's inert global options so `git -C <path> status` reaches the
    # same check as `git status`. The dangerous-flag guard above runs on the
    # ORIGINAL text, so nothing is smuggled past it by normalization.
    cmd = _normalize_git_globals(cmd)
    # `env` runs whatever follows its NAME=value words, so it is safe exactly when that is: bare
    # `env` prints the environment, `env EMPIRICA_INSTANCE_ID=x empirica mailbox poll` is judged as
    # `empirica mailbox poll`, and `env rm -rf x` as `rm -rf x`. As a blanket prefix it blessed all
    # three (broccoli, 2026-10-02).
    env_match = _ENV_PREFIX_RE.match(cmd)
    if env_match:
        rest = cmd[env_match.end() :]
        while True:
            assign = _ENV_ASSIGN_RE.match(rest)
            if not assign:
                break
            if _env_name_changes_execution(assign.group(0).split("=", 1)[0]):
                return False
            rest = rest[assign.end() :]
        rest = rest.strip()
        return True if not rest else is_safe_bash_command({"command": rest})
    if cmd.strip() in _EXACT_SAFE_COMMANDS:
        return True
    for prefix in SAFE_BASH_PREFIXES:
        if cmd.startswith(prefix):
            # A bare-word prefix names a COMMAND, so it must end at a word boundary: `id` is not
            # `idle`, `set` is not `setfacl -R`, `cal` is not `calibre`. A prefix that carries a
            # space or other punctuation (`git status`, `gh api `) is already specific.
            if prefix.isalnum() and len(cmd) > len(prefix) and not cmd[len(prefix)].isspace():
                continue
            return True
        if prefix.endswith(" ") and cmd == prefix.rstrip():
            return True
    return False


# Shell control-flow keywords that are inert on their own (no commands run).
# A segment that's just one of these (or starts with one followed by an
# already-validated body) is safe — the substitutions/commands embedded
# inside the larger construct get validated separately via the chain split.
_SHELL_KEYWORDS_INERT = frozenset(
    {
        "then",
        "else",
        "fi",
        "elif",
        "do",
        "done",
        "esac",
        "true",
        "false",  # bash builtins, no exec
    }
)

# `for VAR in ...` — the loop header binds a name over a word list and executes
# nothing. Anchored and deliberately narrow: a NAME, then the `in` keyword. The
# C-style `for ((...))` form does not match and keeps its existing treatment.
_FOR_HEADER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s+in(\s|$)")

# Compound keywords: `<keyword> <body>` — strip the keyword and recurse on body.
# Covers `if cond`, `then cmd`, `else cmd`, `elif cond`, `while cond`, etc.
_SHELL_COMPOUND_PREFIXES = (
    "if ",
    "elif ",
    "then ",
    "else ",
    "while ",
    "until ",
    "for ",
    "case ",
    "do ",
    "! ",  # negation: `! cmd` — strip and check rest
)


def _span_arithmetic_expansion(segment: str, i: int) -> int | None:
    """If ``segment[i:]`` starts an arithmetic expansion (the ``$((`` form),
    return the index just past its closing ``))``; else None.

    Bash parses ``$((`` as arithmetic before command substitution, so matching
    that rule here mirrors the shell. Walks plain paren depth (arithmetic can
    contain grouping parens like ``$(( (a+b)*2 ))``).
    """
    if segment[i : i + 3] != "$((":
        return None
    depth = 2
    j = i + 3
    while j < len(segment) and depth > 0:
        if segment[j] == "(":
            depth += 1
        elif segment[j] == ")":
            depth -= 1
        j += 1
    return j if depth == 0 else len(segment)


def _extract_command_substitutions(segment: str) -> list[str]:
    """Pull inner commands out of $(...) and `...` substitutions.

    Returns the list of inner commands (one per substitution found).
    Caller validates each inner command independently via the normal
    pipe/chain rules. Substitutions can nest; the top-level extractor
    walks parens with a depth counter to handle that.

    Arithmetic expansion (``$((expr))``) is NOT a command substitution — it
    executes no command — so it is skipped as a unit, with the extractor
    RECURSING over its interior so a nested ``$(cmd)`` inside the arithmetic
    is still validated. Before this branch existed (shape-3 over-gate,
    2026-08-16), ``$((`` matched the ``$(`` prefix and the arithmetic body was
    "validated" as a command — gating pure reads like a ``sed -n`` loop with
    ``$((ln-25))``, and even an ``empirica note`` whose TEXT mentioned the form.
    """
    extracted: list[str] = []
    i = 0
    while i < len(segment):
        arith_end = _span_arithmetic_expansion(segment, i)
        if arith_end is not None:
            # Interior may nest a real substitution: $(( $(cmd) + 1 ))
            extracted.extend(_extract_command_substitutions(segment[i + 3 : max(i + 3, arith_end - 2)]))
            i = arith_end
        elif segment[i : i + 2] == "$(":
            depth = 1
            j = i + 2
            while j < len(segment) and depth > 0:
                if segment[j : j + 2] == "$(":
                    depth += 1
                    j += 2
                elif segment[j] == ")":
                    depth -= 1
                    j += 1
                else:
                    j += 1
            if depth == 0:
                extracted.append(segment[i + 2 : j - 1])
            i = j
        else:
            i += 1
    # Backticks (non-nested — bash doesn't allow nested backticks anyway)
    for match in re.finditer(r"`([^`]*)`", segment):
        extracted.append(match.group(1))
    return extracted


def _strip_command_substitutions(segment: str) -> str:
    """Replace $(...) and `...` substitutions with a placeholder string.

    After substitutions are extracted-and-validated separately, the
    residue is what classifies the SHAPE of the segment (control flow,
    test, assignment, etc.). The placeholder is a literal "X" so test
    forms like `[ "$VAR" = "X" ]` stay parseable.
    """
    out: list[str] = []
    i = 0
    while i < len(segment):
        arith_end = _span_arithmetic_expansion(segment, i)
        if arith_end is not None:
            # Arithmetic expansion strips to the same placeholder — its residue
            # (digits, parens, operators) would otherwise confuse shape parsing.
            out.append("X")
            i = arith_end
        elif segment[i : i + 2] == "$(":
            depth = 1
            j = i + 2
            while j < len(segment) and depth > 0:
                if segment[j : j + 2] == "$(":
                    depth += 1
                    j += 2
                elif segment[j] == ")":
                    depth -= 1
                    j += 1
                else:
                    j += 1
            out.append("X")
            i = j
        else:
            out.append(segment[i])
            i += 1
    residue = "".join(out)
    return re.sub(r"`[^`]*`", "X", residue)


def _is_inert_shape(stripped: str) -> bool:
    """Is the residue (substitutions stripped) a known-safe shell shape?

    Recognizes:
      • Bare control-flow keywords: then, else, fi, elif, do, done, esac
      • exit / return (with optional integer arg)
      • Test commands: [ ... ] and [[ ... ]] (no exec, just comparison)
      • Plain VAR=value assignment (no command sub — that was already stripped)

    Compound forms like `if X; then Y; fi` get split by `;` upstream;
    each segment then matches one of the above shapes individually.
    """
    if stripped in _SHELL_KEYWORDS_INERT:
        return True
    # exit / return with optional integer
    if re.match(r"^(exit|return)(\s+\d+)?$", stripped):
        return True
    # [ ... ] and [[ ... ]] — pure tests, no exec
    if (stripped.startswith("[ ") and stripped.endswith(" ]")) or (
        stripped.startswith("[[ ") and stripped.endswith(" ]]")
    ):
        return True
    # VAR=value assignment. The RHS is a bare space-free value, OR a quoted
    # literal that may contain spaces (`PAT="a b c"`, `MSG='hello world'`) — the
    # latter false-gated before because `\S*` forbade whitespace. Any command
    # substitution in the RHS was already extracted+validated upstream (chain path
    # strips subs to a placeholder before this call; single-command path validates
    # them in is_safe_bash_command), so a quoted RHS here carries only inert data.
    assignment = re.match(r"""^([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|'[^']*'|\S*)$""", stripped)
    return bool(assignment) and not _env_name_changes_execution(assignment.group(1))


# Benign command wrappers that prefix a real command without altering its
# safety character (they exec the inner command, possibly with their own
# flags/args). remote-ops recon routinely wraps ssh in `timeout` to bound SSH
# hangs — e.g. `timeout 160 ssh -o ConnectTimeout=12 host '...'` — so the
# ssh/scp/rsync classifier must see THROUGH the wrapper, not match only the
# leading token, or the wrapped form falls through to the rush-guard.
_WRAPPER_PREFIX_RE = re.compile(
    r"^\s*(?:(?:timeout|env|time|nice|nohup|stdbuf|ionice|setsid)"
    r"(?:\s+(?:-\S+|\d\S*|[A-Za-z_]\w*=\S*))*\s+)+"
)


def _unwrap_command(command: str) -> str:
    """Peel leading benign wrapper tokens (timeout/env/nice/...) + their option
    args, returning the inner command verbatim. Conservative: only the known
    wrappers above are stripped, with their unambiguous args (a flag, a numeric
    duration like timeout's 160/160s, or a VAR=val env assignment). Never
    raises; on any oddity returns the command unchanged.

    Safety: a mis-peel can only make classification MORE restrictive — the only
    path it reaches grants the remote relaxation iff the peeled result starts
    with ssh/scp/rsync, and is_safe_remote_command still classifies the inner
    ssh subcommand. Dangerous-operator/redirect checks run on the ORIGINAL
    command, so a wrapper can never smuggle a local write past them.
    """
    try:
        return _WRAPPER_PREFIX_RE.sub("", command, count=1) or command
    except Exception:
        return command


def _remote_prefix(command: str) -> str | None:
    """Return the unwrapped command if it starts with ssh/rsync/scp (seeing
    through benign wrappers like `timeout`), else None. The returned string is
    what should be passed to is_safe_remote_command for classification."""
    unwrapped = _unwrap_command(command).lstrip()
    if unwrapped.startswith(("ssh ", "rsync ", "scp ", "ssh-")):
        return unwrapped
    return None


def _is_segment_safe(segment: str) -> bool:
    """Check if a single command segment (from && / || / ; chain) is safe.

    Covers BOTH Tier 1 and Tier 2 empirica commands via
    is_safe_empirica_command — chain handling is not narrower than
    single-command handling for empirica verbs.

    Also recognizes common shell constructs that cron bodies use:
      • $(...) and backtick command substitutions — inner command is
        validated against the full safe-command rules (pipes, chains,
        empirica tier classification).
      • Control-flow keywords (`if`, `then`, `else`, `fi`, etc.) and
        compound forms (`if X`, `then Y`) — keyword is stripped and
        the body is recursively classified.
      • Test commands (`[ ... ]`, `[[ ... ]]`) — pure comparison, no exec.
      • Variable assignment (`VAR=value`, `VAR=$(safe)`) — assignment is
        inert; any embedded substitution must independently classify safe.
      • `exit N` and `return N` — terminators with no exec.

    The shape classifier never gates on shell text alone — every
    embedded command (whether in $(...), in a pipe, or as the body of
    a control-flow construct) is independently validated. Shape
    recognition only excuses inert *structure*, never grants safety to
    the commands inside it.
    """
    clean = segment.split("<<")[0].strip() if "<<" in segment else segment
    clean = SAFE_REDIRECT_PATTERN.sub("", clean).strip()
    if not clean:
        return True

    # 0. A dangerous file redirect (`> f`, `>> f`, `< f`) is a praxic side effect
    # even when the command word is a safe prefix — `grep x > out` WRITES a file.
    # A single command is caught by is_safe_bash_command's top-level redirect
    # check, but a CHAIN segment reaches here via _classify_chain BEFORE that
    # check runs — so without this, `cd /x && grep foo > /tmp/out` launders a
    # redirect past the gate. (Safe redirects like `2>/dev/null` were already
    # stripped from `clean` above, so anything left is a real one.)
    # A lone `&` (background operator) likewise starts a second command in the segment.
    if _has_dangerous_redirects(clean) or _has_lone_ampersand(clean):
        return False

    # 1. Validate every embedded $() and backtick substitution. The inner
    # command must independently be safe — we treat substitutions as
    # opaque-but-validated; their text doesn't hide unsafe commands.
    for inner in _extract_command_substitutions(clean):
        inner_clean = inner.strip()
        if not inner_clean:
            continue
        # Inner may have pipes/chains itself — validate via the same
        # safe-command machinery the top level uses.
        if not _is_command_text_safe(inner_clean):
            return False

    # 2. Strip substitutions for shape classification.
    stripped = _strip_command_substitutions(clean).strip()
    if not stripped:
        return True

    # 3. Compound keyword: `<keyword> <body>` — strip and recurse on body.
    for prefix in _SHELL_COMPOUND_PREFIXES:
        if stripped.startswith(prefix):
            rest = stripped[len(prefix) :].strip()
            if not rest:
                return True
            # `for VAR in <words>` is a HEADER, not a command — it binds a name
            # over a word list and runs nothing. Recursing on it asked whether
            # `f in *.py` is a safe command, which it obviously is not, so a
            # loop whose body was pure `wc` gated on its first line.
            #
            # Safe because the two things that CAN execute here are handled
            # before we arrive: command substitutions in the word list were
            # validated individually in step 1 and stripped in step 2, and the
            # loop BODY is a separate chain segment (`do wc -l "$f"`) that still
            # goes through the full classifier. Excusing the header does not
            # excuse the body — `for f in a b; do rm "$f"; done` stays gated on
            # the `rm`.
            #
            # C-style `for ((i=0; i<10; i++))` does not match the VAR-in shape
            # and keeps its existing treatment.
            if prefix == "for " and _FOR_HEADER_RE.match(rest):
                return True
            return _is_segment_safe(rest)

    # 4. Original safe forms. `cd x | rm y` is a pipe, not a directory change: the
    # shortcut ran before the pipe check and waved the whole segment through.
    if stripped.startswith("cd ") and not _contains_outside_quotes(stripped, "|"):
        return True
    # A piped segment (`empirica goals-list | tail`) must be validated
    # stage-by-stage — the trailing pipe can otherwise smuggle an executor
    # (`empirica goals-list | sh`) past the bare empirica-prefix match.
    if _contains_outside_quotes(stripped, "|"):
        return is_safe_pipe_chain(stripped)
    if is_safe_empirica_command(stripped):
        return True
    # 5. Read-only single-command forms (remote read / sqlite read / python -c /
    # safe-prefixed tool) — shared with is_safe_bash_command's single-command path
    # so a segment classifies identically whether it stands alone or sits in a
    # chain (the parity that stops `echo x && sqlite3 db "SELECT …"` false-gating).
    if _is_readonly_command_form(stripped):
        return True

    # 6. Inert shell shapes (control-flow keywords, tests, assignments,
    # exit/return). All embedded commands have already been validated
    # in step 1; this only excuses the structural shell text.
    return _is_inert_shape(stripped)


def _is_readonly_command_form(cmd: str) -> bool:
    """Read-only single-command forms shared by the standalone and chain-segment
    classifiers, so a command is judged identically regardless of syntactic
    position: a remote read (ssh/scp/rsync), a sqlite read, a `python3 -c`
    inspection, or a safe-prefixed tool (`_matches_safe_prefix`, which applies the
    mutation-flag guard). The pipe-segment path mirrors this via `_matches_safe_prefix`.
    Callers layer their own extras (empirica tiers, inert shapes) around this core."""
    rcmd = _remote_prefix(cmd)
    if rcmd is not None:
        _maybe_nudge_remote_ops(rcmd)
        return is_safe_remote_command(rcmd)
    if cmd.startswith("sqlite3 ") and is_safe_sqlite_command(cmd):
        return True
    if cmd.startswith(("python3 -c ", "python -c ")) and is_safe_python_command(cmd):
        return True
    return _matches_safe_prefix(cmd)


def _is_command_text_safe(cmd: str) -> bool:
    """Validate a command text (used for substitution inner commands).

    Independently checks pipes (via is_safe_pipe_chain) and chains
    (via _is_segment_safe per segment). Mirrors the classification
    is_safe_bash_command applies at the top level.
    """
    if _contains_outside_quotes(cmd, "|"):
        return is_safe_pipe_chain(cmd)
    for chain_op in ("&&", "||", ";"):
        if _contains_outside_quotes(cmd, chain_op):
            segments = [s.strip() for s in _split_outside_quotes(cmd, chain_op)]
            return all(_is_segment_safe(s) for s in segments)
    return _is_segment_safe(cmd)


def _mask_arithmetic_expansions(command: str) -> str:
    """Replace every ``$((expr))`` span with a placeholder so downstream
    operator scans don't read the arithmetic's ``$(`` prefix as a command
    substitution. Interiors were already handled by the extractor (which
    recurses into them), so masking here loses nothing.
    """
    out: list[str] = []
    i = 0
    while i < len(command):
        arith_end = _span_arithmetic_expansion(command, i)
        if arith_end is not None:
            out.append("ARITH")
            i = arith_end
        else:
            out.append(command[i])
            i += 1
    return "".join(out)


def _substitutions_are_safe(command: str) -> bool:
    """Is every `$(...)` / backtick substitution in `command` itself a safe command?

    Quote-agnostic on purpose: substitutions execute inside double quotes, so a
    single-quoted literal is conservatively judged too. A heredoc body is excluded
    (its delimiter governs expansion). Shared by the main classifier and the
    empirica-statement rescue, which had its own blind spot here (2026-10-05).
    """
    body = command.split("<<")[0] if "<<" in command else command
    for inner in _extract_command_substitutions(body):
        inner_clean = inner.strip()
        if inner_clean and not _is_command_text_safe(inner_clean):
            return False
    return True


def _has_lone_ampersand(command: str) -> bool:
    """True if `command` has a background operator: a single `&` outside quotes.

    `ls & rm -rf x` runs both; the chain splitter only knew `&&`, `||`, `;` and
    newline, so the lone form classified as one safe-prefixed read. Not flagged:
    `&&`, the redirect forms (`2>&1`, `>&2`, `&>file`, `<&3`) and the `|&` pipe.
    """
    in_single = in_double = escape = False
    i = 0
    n = len(command)
    while i < n:
        c = command[i]
        if escape:
            escape = False
        elif c == "\\":
            escape = True
        elif c == "'" and not in_double:
            in_single = not in_single
        elif c == '"' and not in_single:
            in_double = not in_double
        elif c == "&" and not in_single and not in_double:
            prev = command[i - 1] if i else ""
            nxt = command[i + 1] if i + 1 < n else ""
            if nxt == "&":
                i += 2
                continue
            if prev in ("<", ">", "|") or nxt == ">":
                i += 1
                continue
            return True
        i += 1
    return False


def _has_dangerous_operators(command: str) -> bool:
    """Check for dangerous shell operators (excluding &&, ||, ; handled in chain check).

    Quoted occurrences are ignored — a backtick or `$(` inside a string
    literal is just text, not command substitution. Arithmetic expansions are
    masked first: ``$((1+2))`` starts with the ``$(`` operator prefix but
    executes no command (shape-3 over-gate, 2026-08-16).
    """
    scan = _mask_arithmetic_expansions(command) if "$((" in command else command
    if _has_lone_ampersand(scan):
        return True
    for operator in DANGEROUS_SHELL_OPERATORS:
        if operator in ("&&", "||", ";"):
            continue
        if _contains_outside_quotes(scan, operator):
            return True
    return False


def _has_dangerous_redirects(command: str) -> bool:
    """Check for file redirection (dangerous) vs stderr suppression (safe).

    Quote-aware: a `>` or `<` inside a quoted argument (e.g. python3 -c
    "if len(body) > 3000:" or jq '.x > 5') is data, not a redirect. Only
    redirects appearing OUTSIDE quoted regions are flagged.
    """
    cmd_clean = SAFE_REDIRECT_PATTERN.sub("", command)
    if _contains_outside_quotes(cmd_clean, ">>") or _contains_outside_quotes(cmd_clean, ">"):
        return True
    return _contains_outside_quotes(cmd_clean, "<") and "<<" not in command


def _maybe_nudge_remote_ops(cmd: str) -> None:
    """Set remote-ops nudge if work_type isn't already remote-ops or infra."""
    global _remote_ops_nudge, _remote_ops_nudged
    if _remote_ops_nudged or _current_work_type in ("remote-ops", "infra", "config"):
        return
    _remote_ops_nudged = True
    _remote_ops_nudge = (
        "REMOTE-OPS: SSH/rsync/scp detected but work_type is "
        f"'{_current_work_type or 'not set'}'. Consider setting "
        "work_type=remote-ops in PREFLIGHT if this is remote work — "
        "local sensors can't observe it, so calibration will use "
        "ungrounded_remote_ops status and self-assessment stands."
    )


def _classify_chain(command: str) -> bool | None:
    """Classify a multi-segment shell chain.

    Returns True/False if `command` is a chain joined by &&/||/;/newline
    (outside quotes) — True iff EVERY segment is safe. Returns None when it
    isn't a chain (caller continues with single-command classification).

    Newline counts as a separator (a multi-line payload of planning verbs is a
    chain), EXCEPT when a heredoc (`<<`) is present — its body legitimately
    spans lines, and splitting on those newlines would shred it.

    Two over-gates fixed here (both live repros, 2026-08-16):

    - Heredoc detection is QUOTE-AWARE: a ``<<`` inside a quoted argument
      (e.g. ``grep "a\\|<<\\|b"``) is data, not a heredoc. The naive substring
      test suppressed newline-splitting for a whole multi-line command of pure
      reads, which then fell to single-command classification and gated.
    - A leading ``cd <path>\\n`` before a REAL heredoc command is normalized to
      ``cd <path> && `` (the same regex the recovery exemption uses), so the
      chain classifier can split on ``&&`` and judge the heredoc command by its
      own verb. Without it, ``cd x\\nempirica noetic-batch - <<'EOF'…`` was not
      a chain (heredoc suppresses ``\\n``, no other op present) and the single-
      command path saw only the ``cd`` — the dedicated noetic primitive gated.
    """
    if _contains_outside_quotes(command, "<<"):
        # Real heredoc: fold ONLY a leading `cd <path>\n` into `&&` form; the
        # heredoc body's newlines stay untouched.
        command = re.sub(r"\A(\s*cd\s+[^\n&;|]+)\n", r"\1 && ", command, count=1)
        chain_ops: tuple[str, ...] = ("&&", "||", ";")
    else:
        chain_ops = ("&&", "||", ";", "\n")
    # Split PROGRESSIVELY on every operator, not just the first that appears.
    # The old form returned after one split, so `for … ; do\n sed …\n done`
    # split on `;` alone and left a multi-line `do…done` blob that no
    # single-segment rule could classify — a pure-read loop gated (shape-3
    # companion, 2026-08-16). Finer splitting is gating-safe by construction:
    # EVERY piece must still classify safe, so a mutating fragment can only
    # become MORE visible, never less.
    segments = [command]
    for chain_op in chain_ops:
        if any(_contains_outside_quotes(s, chain_op) for s in segments):
            split_out: list[str] = []
            for s in segments:
                split_out.extend(_split_outside_quotes(s, chain_op))
            segments = split_out
    if len(segments) > 1:
        return all(_is_segment_safe(s.strip()) for s in segments)
    return None


def _strip_sql_literals(sql: str) -> str:
    """`sql` with quoted literals and comments blanked, so a keyword scan sees only code.

    Scanned in order, one pass, because the three are not independent: a quote inside a comment is not a literal
    (`-- it's` must not open one) and a comment marker inside a literal is data (`'-- x'`). A doubled quote inside a
    literal is an escaped quote and does not end it. A literal or block comment that never terminates is NOT blanked:
    it is an SQL error, not a place to hide a statement, so its text stays visible to the scan.
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and sql[i : i + 2] == "--":  # line comment: to the end of the line
            j = sql.find("\n", i)
            if j == -1:
                j = n
            out.append(" ")
            i = j
            continue
        if ch == "/" and sql[i : i + 2] == "/*":  # block comment
            j = sql.find("*/", i + 2)
            if j == -1:  # unterminated: keep it as code
                out.append(sql[i:])
                break
            out.append(" ")
            i = j + 2
            continue
        if ch not in ("'", '"'):
            out.append(ch)
            i += 1
            continue
        j = i + 1
        while j < n:
            if sql[j] == ch:
                if j + 1 < n and sql[j + 1] == ch:
                    j += 2
                    continue
                break
            j += 1
        if j >= n:  # unterminated literal: keep it as code
            out.append(sql[i:])
            break
        out.append(ch + " " + ch)
        i = j + 1
    return "".join(out)


_HEREDOC_OPERATOR = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([A-Za-z_][A-Za-z0-9_]*))""")


def _skip_heredoc_bodies(command: str, i: int, pending: list[tuple[str, bool]]) -> tuple[int, list[str]]:
    """Consume each pending heredoc's body starting at ``i``. Returns the new index and any fail-closed markers.

    Fail closed: if this scan disagreed with bash about where a body ends, the difference is a hidden command, so an
    unterminated body leaves a marker word no allowlist knows and the whole command gates.
    """
    n, markers = len(command), []
    for word, dash in pending:
        terminated = False
        while i < n:
            end = command.find("\n", i)
            line = command[i : end if end != -1 else n]
            i = end + 1 if end != -1 else n
            if (line.lstrip("\t") if dash else line) == word:
                terminated = True
                break
        if not terminated:
            markers.append("\n__unterminated_heredoc__")
    return i, markers


def _arithmetic_end(command: str, i: int) -> int:
    """Index just past the ``$((...))`` that starts at ``i``; ``<<`` inside it is a shift, not a heredoc."""
    depth, j, n = 0, i, len(command)
    while j < n:
        if command.startswith("((", j):
            depth += 1
            j += 2
        elif command.startswith("))", j) and depth:
            depth -= 1
            j += 2
            if not depth:
                break
        else:
            j += 1
    return j


#: What a surviving `<<` becomes in the text handed to the classifier. Its blind cuts at `<<` hid every line after a double
#: angle that was not a heredoc: a comment, `${x//<</y}`, a here-string, arithmetic, a quoted pattern.
_DOUBLE_ANGLE_WORD = "__double_angle__"


def _balanced_end(command: str, i: int, opener: str, closer: str, skip: int) -> int:
    """Index just past the span that opens at ``i`` (``skip`` characters of introducer), or -1 when it never closes."""
    depth, j, n = 1, i + skip, len(command)
    while j < n:
        if command[j] == opener:
            depth += 1
        elif command[j] == closer:
            depth -= 1
            if not depth:
                return j + 1
        j += 1
    return -1


#: Spans whose contents are NOT shell syntax of the surrounding line, so a `<<WORD` inside is a shift or a pattern, not a
#: heredoc: `${x//<<E/y}`, `$[1<<n]`, `((n = 1<<n))`. `$((`..`))` has its own scanner.
_VERBATIM_SPANS = (("${", "{", "}", 2), ("$[", "[", "]", 2))


def _verbatim_span_end(command: str, i: int) -> int:
    """0 when no verbatim span starts at ``i``; the index past it when it does; minus the index of its end-of-text when it
    never closes (the caller then fails closed)."""
    if command.startswith("((", i):
        end = _balanced_end(command, i, "(", ")", 1)  # `((` closes at the matching `))`
        return end if end != -1 else -len(command)
    for introducer, opener, closer, skip in _VERBATIM_SPANS:
        if command.startswith(introducer, i):
            end = _balanced_end(command, i, opener, closer, skip)
            return end if end != -1 else -len(command)
    return 0


def _starts_a_comment(command: str, i: int) -> bool:
    """`#` begins a comment only at the start of a word, as in bash (`a#b` and `$#` do not)."""
    return command[i] == "#" and (i == 0 or command[i - 1] in " \t\n;&|()<>")


def _strip_heredocs(command: str) -> str:
    """What the shell would actually run, with heredoc operators, bodies and here-string operators taken out and no `<<` left.

    ``cat <<E <(touch x)`` keeps its ``<(touch x)`` and ``cat <<E\\nx\\nE\\ntouch y`` keeps its ``touch y``. The classifier
    used to cut the segment at ``<<`` (to keep a body out of its operator scans), which also hid every argument after the
    operator, every command after the terminator line, and everything after any `<<` that was not a heredoc. Quote-,
    escape- and comment-aware; ``<<<`` and ``$((1 << 3))`` are not heredocs. An unterminated body gates the whole command.
    """
    out: list[str] = []
    pending: list[tuple[str, bool]] = []
    i, n = 0, len(command)
    in_single = in_double = False
    while i < n:
        c = command[i]
        if c == "\n" and pending and not in_single and not in_double:
            out.append("\n")
            i, markers = _skip_heredoc_bodies(command, i + 1, pending)
            out.extend(markers)
            pending = []
            continue
        if c == "\\" and not in_single and i + 1 < n:
            out.append(command[i : i + 2])
            i += 2
            continue
        if c == "'" and not in_double:
            in_single = not in_single
        elif c == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if _starts_a_comment(command, i):
                # A comment is inert and ends at the newline (a backslash does not continue it). It is DROPPED, not copied:
                # the classifier's own quote tracking does not know about comments, so an apostrophe in one swallowed every
                # later line.
                end = command.find("\n", i)
                i = n if end == -1 else end
                continue
            if command.startswith("$((", i):
                end = _arithmetic_end(command, i)
                out.append(command[i:end])
                i = end
                continue
            span_end = _verbatim_span_end(command, i)
            if span_end:
                out.append(command[i:span_end] if span_end > 0 else "\n__unterminated_expansion__")
                i = abs(span_end)
                continue
            if command.startswith("<<<", i):
                i += 3
                continue
            match = _HEREDOC_OPERATOR.match(command, i)
            if match:
                word = next(g for g in (match.group(2), match.group(3), match.group(4)) if g is not None)
                pending.append((word, match.group(1) == "-"))
                i = match.end()
                continue
        out.append(c)
        i += 1
    if pending:  # the operator line is the last line: there is no body at all
        out.append("\n__unterminated_heredoc__")
    return "".join(out).replace("<<", _DOUBLE_ANGLE_WORD)


def is_safe_bash_command(tool_input: dict) -> bool:
    """Safe (noetic) means the old classifier says so AND the same command with its heredocs removed says so.

    The second half only ever tightens: it closes the hole where a heredoc operator hid the arguments after it and the
    commands after its terminator line from every check (goal 59854adc). A heredoc that FEEDS an executor stays gated by
    the first half, because the body is then the program.
    """
    command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    if ("<<" in command or "#" in command) and not _is_safe_bash_text(
        {**tool_input, "command": _strip_heredocs(command)}
    ):
        return False
    return _is_safe_bash_text(tool_input)


def _is_safe_bash_text(tool_input: dict) -> bool:
    """Check if a Bash command is in the safe (noetic) whitelist.

    When work_type is infra/config/debug, expands the whitelist with
    system inspection commands (docker, systemctl, ss, tmux, etc.).
    """
    global _current_work_type
    command = tool_input.get("command", "")
    if not command:
        return False

    # Chain commands (&&, ||, ;, newline) — safe ONLY if ALL segments are
    # safe. MUST run before the single-command shortcuts, otherwise
    # `empirica goals-list && rm -rf /` slips through on the leading safe
    # prefix. See _classify_chain (handles the heredoc + newline nuances).
    chain_result = _classify_chain(command)
    if chain_result is not None:
        return chain_result

    # SECURITY: command substitutions ($(...) / backticks) execute even INSIDE
    # double quotes — only single quotes suppress them — so `_has_dangerous_operators`
    # (which only scans OUTSIDE quotes) misses `echo "$(rm -rf /)"`. The chain path
    # already extracts+validates subs per segment; the single-command / pipe paths
    # did not. Validate every substitution's inner command here (quote-agnostic,
    # so a single-quoted `'$(rm)'` literal is conservatively gated too) — this runs
    # before the pipe check, so it also covers `echo "$(rm)" | cat`. Heredoc bodies
    # are excluded (their delimiter governs expansion), matching _is_segment_safe.
    if not _substitutions_are_safe(command):
        return False

    # Single command. A trailing pipe can smuggle an executor
    # (`empirica goals-list | sh`), so a piped command is NOT safe on the bare
    # empirica-prefix match — it goes through the pipe-chain check below.
    # A read followed by a redirect or process substitution is not a read: `empirica goals-list >
    # file` writes, `empirica goals-list <(rm -rf x)` runs. The redirect check looks at the head only,
    # before any heredoc, so a `>` inside a JSON payload body cannot gate a legitimate submission.
    if (
        not _contains_outside_quotes(command, "|")
        and not _has_dangerous_redirects(command.split("<<", 1)[0])
        and is_safe_empirica_statement(command)
    ):
        return True

    # Work-type expansion: infra/config/debug/remote-ops get broader safe
    # commands. remote-ops added here so system inspection (docker, systemctl,
    # ss, tmux) flows for a remote-ops AI that's inspecting locally before/
    # after SSH-recon. The SSH branch below is the load-bearing relaxation.
    if _current_work_type in ("infra", "config", "debug", "remote-ops"):
        cmd = command.lstrip()
        # The prefix match is a claim about the COMMAND WORD, not about the
        # whole line. `systemctl status nginx | sh` and `systemctl status nginx
        # > /etc/hosts` both start with a safe prefix and both do something this
        # allowlist exists to forbid — the first executes arbitrary output, the
        # second writes a file. Before this guard they returned True from here
        # and were reported to the caller as "Safe Bash (read-only)".
        #
        # The `&&` case was already caught, by _classify_chain above, which is
        # exactly why this was easy to miss: two of the four hazards were
        # handled, so the branch looked guarded.
        #
        # Both checks already exist and are already used — the pipe guard on the
        # empirica-prefix branch ten lines up (same reasoning, same comment
        # about smuggling an executor), and the redirect guard on the
        # chain-segment path. This branch is the one that had neither.
        if (
            any(cmd.startswith(prefix) for prefix in INFRA_SAFE_PREFIXES)
            and not _contains_outside_quotes(command, "|")
            and not _has_dangerous_redirects(command)
        ):
            return True

    # Under work_type=remote-ops, SSH/rsync/scp pass wholesale — the AI's
    # PREFLIGHT declaration IS the gate, since local sensors can't observe
    # the remote box (calibration is already ungrounded_remote_ops). This
    # MUST run before the dangerous_operators/redirects checks below: real
    # recon often uses stdin redirects (ssh host 'cmd' < script.sh) which
    # the per-command classifier rejects. Local writes (cat > /tmp/foo)
    # stay subject to normal gating — those ARE observable.
    if _current_work_type == "remote-ops":
        rcmd = _remote_prefix(command)
        if rcmd is not None:
            _maybe_nudge_remote_ops(rcmd)
            return True

    if _has_dangerous_operators(command):
        return False

    if _has_dangerous_redirects(command):
        return False

    if _contains_outside_quotes(command, "|"):
        return is_safe_pipe_chain(command)

    cmd = command.lstrip()

    # Read-only single-command forms (remote / sqlite / python -c / safe-prefix),
    # shared with _is_segment_safe so standalone and in-chain classify identically.
    # Plus inert shell shapes (bare `VAR=value`, `[ test ]`, `exit N`) — parity
    # with the chain-segment path, which already excuses those.
    return _is_readonly_command_form(cmd) or _is_inert_shape(cmd)


def is_safe_sqlite_command(command: str) -> bool:
    """
    Check if a sqlite3 command is read-only (noetic).

    Allows:
    - sqlite3 db ".schema", ".tables", ".dump" (meta commands)
    - sqlite3 db "SELECT ..." (read queries)
    - sqlite3 db "PRAGMA ..." (read pragmas)

    Blocks:
    - sqlite3 db "INSERT/UPDATE/DELETE/DROP/CREATE/ALTER ..."
    """
    import shlex

    # Tokenize the way the shell would, so flags BEFORE the db path
    # (-header, -separator ' | ', -json, -line, -box, -readonly …) don't fool
    # us. The old regex assumed the db path was the first arg after `sqlite3`,
    # so `sqlite3 -header db "SELECT…"` failed to match and got gated as praxic
    # — a false positive on pure reads. shlex handles quotes; on malformed
    # input (unbalanced quotes) we fall back to the conservative deny.
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if not tokens or tokens[0] != "sqlite3":
        return False

    # Walk the flags. Value-taking flags consume the next token too.
    #
    # `-column` is NOT one of them and listing it here was a measured over-gate.
    # It is a bare output-mode flag, exactly like `-header`, `-box` and `-json` —
    # it is `-mode column` that takes a value, not `-column`. Listed as
    # value-taking it swallowed the token after it, which is the DB PATH, leaving
    # a single positional; the shape check reads one positional as an interactive
    # REPL and denies. So `sqlite3 -header -column db "SELECT …"` — a pure read —
    # was refused, while `sqlite3 -header db "SELECT …"` passed.
    #
    # The failure direction is safe (a mis-listed flag always denies, never
    # allows) which is why it survived: it costs a read, and a denied read teaches
    # the practitioner to rubber-stamp a CHECK to get at information, which
    # corrupts the gate's meaning far more than it protects anything.
    value_flags = {"-separator", "-nullvalue", "-newline", "-cmd", "-init", "-mode", "-lookaside", "-vfs"}
    positionals: list[str] = []
    startup_commands: list[str] = []
    args = tokens[1:]
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "-init":
            return False  # runs a script file we cannot read
        if tok == "-cmd":
            # sqlite3 executes the value before the database is opened: classify it like any other statement.
            if i + 1 >= len(args):
                return False
            startup_commands.append(args[i + 1])
            i += 2
            continue
        if tok in value_flags:
            i += 2  # skip the flag AND its value
            continue
        if tok.startswith("-"):
            i += 1  # bare flag (-header/-json/-line/-box/-csv/-readonly/…)
            continue
        if re.match(r"^(\d*|&)>>?", tok):
            # A redirect (`2>/dev/null`, `2>&1`, `>f`) is not a statement. Whether a file redirect is allowed at all is
            # decided by the caller's redirect gate; here it only must not be mistaken for SQL to classify.
            i += 1
            continue
        positionals.append(tok)
        i += 1

    # Shape is `sqlite3 [flags] <db_path> <query>... [redirects…]`. sqlite3 runs EVERY positional after the db path
    # as its own statement, plus every -cmd value before them, so each one is classified: checking only the first let
    # `sqlite3 db "SELECT 1" "DROP TABLE t"` through. No query means an interactive REPL (which can write) → block.
    if len(positionals) < 2:
        return False
    return all(_is_safe_sqlite_statement(q) for q in [*startup_commands, *positionals[1:]])


_SQLITE_WRITE_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "CREATE",
    "ALTER",
    r"REPLACE\s+INTO",  # the statement; replace(a, b, c) is a read-only function
    "ATTACH",
    "DETACH",
    "VACUUM",
    "REINDEX",
    "TRUNCATE",
)
#: Functions that write or load code from inside a SELECT.
_SQLITE_UNSAFE_FUNCTIONS = ("WRITEFILE", "LOAD_EXTENSION", "EDIT", "FTS3_TOKENIZER")
_SQLITE_UNSAFE_META = (
    ".OUTPUT",
    ".ONCE",
    ".IMPORT",
    ".BACKUP",
    ".CLONE",
    ".RESTORE",
    ".SHELL",
    ".SYSTEM",
    ".EXCEL",
    ".READ",
    ".LOAD",
    ".OPEN",
)
_SQLITE_SAFE_META = (
    ".SCHEMA",
    ".TABLES",
    ".DUMP",
    ".INDICES",
    ".INDEXES",
    ".MODE",
    ".HEADERS",
    ".WIDTH",
    ".HELP",
    ".DATABASES",
    ".FULLSCHEMA",
    # Display and session settings that write nothing (goal 1131e094: '.timer on' before a SELECT gated a read). The unsafe
    # list is checked first, so none of these can admit .shell, .output, .read or the rest.
    ".TIMER",
    ".HEADER",
    ".NULLVALUE",
    ".SEPARATOR",
    ".ECHO",
    ".SHOW",
    ".EQP",
    ".STATS",
    ".CHANGES",
    ".PRINT",
    ".BAIL",
)
#: ANALYZE writes sqlite_stat tables and PRAGMA has setters, so neither is a read as a bare word.
_SQLITE_SAFE_SQL = ("SELECT", "WITH", "EXPLAIN")
#: PRAGMAs that only report. Anything else (journal_mode=, user_version=, optimize, wal_checkpoint,
#: incremental_vacuum, writable_schema, ...) is refused, as is any PRAGMA written with `=`.
_SQLITE_READ_PRAGMAS = frozenset(
    {
        "TABLE_INFO",
        "TABLE_XINFO",
        "TABLE_LIST",
        "INDEX_LIST",
        "INDEX_INFO",
        "INDEX_XINFO",
        "FOREIGN_KEY_LIST",
        "FOREIGN_KEY_CHECK",
        "DATABASE_LIST",
        "COLLATION_LIST",
        "FUNCTION_LIST",
        "MODULE_LIST",
        "PRAGMA_LIST",
        "COMPILE_OPTIONS",
        "INTEGRITY_CHECK",
        "QUICK_CHECK",
        "SCHEMA_VERSION",
        "USER_VERSION",
        "PAGE_COUNT",
        "PAGE_SIZE",
        "FREELIST_COUNT",
        "JOURNAL_MODE",
        "ENCODING",
        "APPLICATION_ID",
        "DATA_VERSION",
        "FOREIGN_KEYS",
        "SYNCHRONOUS",
        "CACHE_SIZE",
        "BUSY_TIMEOUT",
        "LOCKING_MODE",
        "TEMP_STORE",
    }
)
#: Pragmas that read bare and SET when given a value, in `=` or parenthesised form.
_SQLITE_PRAGMAS_THAT_SET_WITH_PARENS = frozenset(
    {"SCHEMA_VERSION", "USER_VERSION", "PAGE_SIZE", "JOURNAL_MODE", "ENCODING", "APPLICATION_ID"}
    | {"FOREIGN_KEYS", "SYNCHRONOUS", "CACHE_SIZE", "BUSY_TIMEOUT", "LOCKING_MODE", "TEMP_STORE"}
)


def _sqlite_pragma_is_read(piece: str) -> bool:
    match = re.fullmatch(r"PRAGMA\s+(?:\w+\.)?(\w+)\s*(\(.*\))?\s*", piece, re.DOTALL)
    if not match:
        return False  # `=`, a trailing clause, anything this does not recognise
    name, args = match.group(1), match.group(2)
    if name not in _SQLITE_READ_PRAGMAS:
        return False
    return not (args and name in _SQLITE_PRAGMAS_THAT_SET_WITH_PARENS)


def _sqlite_piece_is_read(piece: str) -> bool:
    if piece.startswith("PRAGMA"):
        return _sqlite_pragma_is_read(piece)
    return any(piece.startswith(sql) for sql in _SQLITE_SAFE_SQL)


def _is_safe_sqlite_statement(statement: str) -> bool:
    """One sqlite3 argument: a read query or a display-only dot-command, with no write hiding anywhere in it."""
    import re

    code = _strip_sql_literals(statement).upper()

    # Write-keyword backstop (defense in depth): any DML/DDL anywhere in the code, including inside a writable CTE
    # (`WITH … DELETE`). Quoted literals and comments are not code, so a LIKE pattern or a remark may say 'update'.
    if any(re.search(r"\b" + kw + r"\b", code) for kw in _SQLITE_WRITE_KEYWORDS):
        return False
    if any(re.search(r"\b" + fn + r"\s*\(", code) for fn in _SQLITE_UNSAFE_FUNCTIONS):
        return False

    # A dot-command is recognised at the start of any LINE of the argument, not only the first: `SELECT 1\n.shell …`
    # runs the shell. Each must be a display-only one, and no file-writing or shell-escaping meta command may appear.
    for line in code.splitlines():
        stripped = line.strip()
        if stripped.startswith(".") and (
            any(stripped.startswith(m) for m in _SQLITE_UNSAFE_META)
            or not any(stripped.startswith(m) for m in _SQLITE_SAFE_META)
        ):
            return False

    # Every `;`-separated statement is judged, not just the first: `SELECT 1; PRAGMA user_version=5` is a write.
    head = code.strip()
    sql_only = "\n".join(line for line in code.splitlines() if not line.strip().startswith("."))
    pieces = [p.strip() for p in sql_only.split(";") if p.strip()]
    if not all(_sqlite_piece_is_read(p) for p in pieces):
        return False
    return bool(pieces) or any(head.startswith(m) for m in _SQLITE_SAFE_META)


def is_safe_python_command(command: str) -> bool:
    """
    Check if a python3 -c command is read-only (noetic).

    Allows:
    - Read-only DB queries (import, SELECT, fetchall, print)
    - Data analysis, JSON parsing, aggregation
    - Imports from empirica for read-only operations

    Blocks:
    - File writes (open(..., 'w'), Path.write_text, shutil)
    - Subprocess calls (subprocess.run, os.system, os.popen)
    - File deletion (os.remove, os.unlink, shutil.rmtree)
    - Network writes (requests.post, requests.put, requests.delete)
    """
    # Extract the Python code from the command
    # Handles: python3 -c "code" and python3 -c 'code'
    code = command
    for prefix in ("python3 -c ", "python -c "):
        if command.startswith(prefix):
            code = command[len(prefix) :]
            break

    # Strip outer quotes
    code_stripped = code.strip()
    if (code_stripped.startswith('"') and code_stripped.endswith('"')) or (
        code_stripped.startswith("'") and code_stripped.endswith("'")
    ):
        code_stripped = code_stripped[1:-1]

    code_upper = code_stripped.upper()

    # Block patterns: file writes, subprocess, deletion, network mutation
    write_patterns = (
        # File write operations
        "OPEN(",
        ".WRITE(",
        ".WRITE_TEXT(",
        ".WRITE_BYTES(",
        "SHUTIL.",
        "OS.REMOVE(",
        "OS.UNLINK(",
        "OS.RMDIR(",
        "OS.MAKEDIRS(",
        "OS.MKDIR(",
        # Subprocess / shell execution: the module itself, however it is imported or called
        "SUBPROCESS",
        "OS.SYSTEM",
        "OS.POPEN",
        "OS.EXEC",
        "OS.SPAWN",
        "OS.POSIX_SPAWN",
        "OS.FORK",
        "OS.KILL",
        "PTY.SPAWN",
        # More file mutation: rename/replace/link/chmod/truncate, pathlib mutators, from-imports that
        # hide the module name from the attribute checks above
        "OS.RENAME",
        "OS.REPLACE(",
        "OS.REMOVEDIRS(",
        "OS.SYMLINK(",
        "OS.LINK(",
        "OS.CHMOD(",
        "OS.CHOWN(",
        "OS.TRUNCATE(",
        "OS.UTIME(",
        "OS.WRITE(",
        ".TOUCH(",
        ".MKDIR(",
        ".UNLINK(",
        ".RMDIR(",
        ".RENAME(",
        ".SYMLINK_TO(",
        ".HARDLINK_TO(",
        ".CHMOD(",
        ".TRUNCATE(",
        ".WRITELINES(",
        "FROM SHUTIL",
        "FROM OS IMPORT",
        "IMPORT OS AS",
        "IMPORT SHUTIL AS",
        "TEMPFILE.",
        # Reaching the above indirectly, or the network and native code
        "IMPORTLIB",
        "CTYPES",
        "IMPORT SOCKET",
        "FROM SOCKET",
        "URLLIB.REQUEST",
        "HTTP.CLIENT",
        "__BUILTINS__",
        "GLOBALS(",
        # Network mutation
        "REQUESTS.POST(",
        "REQUESTS.PUT(",
        "REQUESTS.DELETE(",
        "REQUESTS.PATCH(",
        ".POST(",
        ".PUT(",
        ".DELETE(",
        ".PATCH(",
        # Database writes
        "INSERT ",
        "UPDATE ",
        "DELETE ",
        "DROP ",
        "CREATE ",
        "ALTER ",
        # Dangerous builtins
        "EXEC(",
        "EVAL(",
        "__IMPORT__(",
    )

    # Allow: anything that's not writing is investigation
    return all(pattern not in code_upper for pattern in write_patterns)


def is_safe_remote_command(command: str) -> bool:
    """
    Classify remote commands (ssh, rsync, scp) as noetic or praxic.

    Remote commands need their own classification logic because:
    - ssh wraps an arbitrary remote command that may be read-only or destructive
    - rsync/scp direction determines whether it's reading or writing
    - A blanket allow/deny for SSH is too coarse

    Returns True if the remote command is noetic (safe/read-only).

    Classification:
    - ssh user@host "ls /path"        → noetic (reading remotely)
    - ssh user@host "docker ps"       → noetic (inspecting)
    - ssh user@host "git push ..."    → praxic (writing remotely)
    - ssh user@host (no command)      → noetic (interactive session / investigation)
    - rsync --dry-run ...             → noetic
    - rsync src/ server:/path         → praxic (uploading)
    - rsync server:/path local/       → noetic (downloading)
    - scp file server:/path           → praxic (uploading)
    - scp server:/path file           → noetic (downloading)
    - ssh-copy-id                     → praxic (modifying remote authorized_keys)
    - ssh-add, ssh-keygen             → local operations, allowed
    """
    command_stripped = command.lstrip()

    # --- ssh-add, ssh-keygen, ssh-agent: only their LISTING forms are reads. The old
    # blanket True admitted `ssh-agent bash -c ...`, `ssh-keygen -f k` (writes a key)
    # and `ssh -T host 'rm -rf x'` (the remote command was never inspected).
    local_key_tool = _classify_local_ssh_tool(command_stripped)
    if local_key_tool is not None:
        return local_key_tool

    # --- ssh-copy-id: modifies remote, always praxic ---
    if command_stripped.startswith("ssh-copy-id"):
        return False

    # --- scp: check transfer direction ---
    if command_stripped.startswith("scp "):
        return _classify_scp(command_stripped)

    # --- rsync: check direction and flags ---
    if command_stripped.startswith("rsync "):
        return _classify_rsync(command_stripped)

    # --- ssh: extract and classify the inner command ---
    if command_stripped.startswith("ssh "):
        return _classify_ssh(command_stripped)

    return False  # Unknown remote command type


def _classify_local_ssh_tool(command: str) -> bool | None:
    """Classify ssh-add / ssh-keygen / ssh-agent. None when `command` is none of them.

    Read-only forms only: `ssh-add -l|-L`, and `ssh-keygen` that lists a fingerprint
    (`-l`) or finds a host (`-F`) with nothing that generates, removes or rehashes.
    """
    parts = command.split()
    if not parts:
        return None
    tool, args = parts[0], parts[1:]
    if tool == "ssh-agent":
        return False
    if tool == "ssh-add":
        return bool(args) and all(a in ("-l", "-L") for a in args)
    if tool != "ssh-keygen":
        return None
    listing = False
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-l", "-F"):
            listing = True
        if a in ("-f", "-F", "-E"):
            i += 1  # consume the value
        elif a not in ("-l", "-v"):
            return False
        i += 1
    return listing


def _ssh_option_runs_local_program(parts: list[str]) -> bool:
    """True if an ssh option BEFORE the host makes ssh run a local program: `-F <file>`
    (a config can set ProxyCommand) or `-o ProxyCommand|LocalCommand|...`."""
    with_arg = set("BbcDEeFIiJLlmOopRSWw")
    local_opts = ("proxycommand", "localcommand", "permitlocalcommand", "knownhostscommand")
    i = 1
    while i < len(parts):
        tok = parts[i]
        if not tok.startswith("-") or len(tok) < 2:
            return False  # reached the host
        letter = tok[1]
        if letter == "F":
            return True
        if letter == "o":
            value = tok[2:] if len(tok) > 2 else (parts[i + 1] if i + 1 < len(parts) else "")
            if any(opt in value.lower() for opt in local_opts):
                return True
        i += 2 if (letter in with_arg and len(tok) == 2) else 1
    return False


def _classify_ssh(command: str) -> bool:
    """
    Extract the remote command from an SSH invocation and classify it.

    SSH format: ssh [options] [user@]host [command...]
    Options that take arguments: -B -b -c -D -E -e -F -I -i -J -L -l -m -O -o -p -R -S -W -w
    """
    # Handle heredoc-style SSH: ssh user@host << 'EOF' ... EOF
    # These are complex multi-command blocks — treat as praxic
    if "<<" in command:
        # Extract the heredoc content and classify each line
        return _classify_ssh_heredoc(command)

    parts = command.split()
    if len(parts) < 2:
        return True  # Just 'ssh' alone, harmless
    if _ssh_option_runs_local_program(parts):
        return False

    # SSH options that consume the NEXT argument
    ssh_opts_with_arg = set("BbcDEeFIiJLlmOopRSWw")

    i = 1  # Skip 'ssh'
    skip_next = False
    host_found = False
    remote_cmd_parts = []

    for i in range(1, len(parts)):
        part = parts[i]

        if skip_next:
            skip_next = False
            continue

        # ConnectTimeout and similar -o options
        if part.startswith("-o"):
            if part == "-o":
                skip_next = True  # -o Option=Value
            # else: -oOption=Value (combined)
            continue

        # Options with arguments: -p 22, -i ~/.ssh/key, etc.
        if part.startswith("-") and len(part) >= 2:
            opt_char = part[1]
            if opt_char in ssh_opts_with_arg:
                if len(part) == 2:
                    skip_next = True  # Arg is next word
                # else: -p22 (combined), no skip
            # Flags without args: -A, -v, -N, -T, etc.
            continue

        if not host_found:
            host_found = True
            continue  # This is the hostname

        # Everything after hostname is the remote command
        remote_cmd_parts = parts[i:]
        break

    if not remote_cmd_parts:
        return True  # No remote command = interactive session (noetic investigation)

    # Reconstruct the remote command
    # Handle quoted strings: ssh host "ls -la && echo done"
    # The shell already split on spaces, so we rejoin
    remote_cmd = " ".join(remote_cmd_parts)

    # Strip surrounding quotes if present
    if (remote_cmd.startswith('"') and remote_cmd.endswith('"')) or (
        remote_cmd.startswith("'") and remote_cmd.endswith("'")
    ):
        remote_cmd = remote_cmd[1:-1]

    # Now classify the remote command using the same logic as local commands
    return _is_remote_cmd_safe(remote_cmd)


def _classify_ssh_heredoc(command: str) -> bool:
    """
    Classify an SSH command that uses a heredoc for its remote commands.

    Format: ssh user@host 'cmd1 && cmd2 && ...'
    Or:     ssh user@host << 'EOF'
            cmd1
            cmd2
            EOF

    Strategy: Extract each command line and check all are safe.
    If we can't parse it reliably, default to praxic (conservative).
    """
    # For heredoc-in-command (the heredoc content is in the command string),
    # try to extract the content between the delimiters
    heredoc_match = re.search(r"<<\s*'?(\w+)'?\s*\n(.*?)\n\1", command, re.DOTALL)
    if heredoc_match:
        heredoc_content = heredoc_match.group(2)
        lines = [l.strip() for l in heredoc_content.strip().split("\n") if l.strip()]
        return all(_is_remote_cmd_safe(line) for line in lines)

    # Can't parse heredoc content (probably not in the command string yet)
    # Conservative: treat as praxic
    return False


def _is_remote_cmd_safe(remote_cmd: str) -> bool:
    """
    Classify a remote command string as noetic or praxic.
    Uses the same SAFE_BASH_PREFIXES logic as local commands,
    plus handles chains (&&, ||) within the remote command.
    """
    remote_cmd = remote_cmd.strip()
    if not remote_cmd:
        return True

    # The outer classifier looks for redirects, background operators and substitutions OUTSIDE
    # quotes, and the remote command usually arrives INSIDE them, so none of those checks has seen
    # this text. Run them here, on the remote command itself: `ssh h "cat f > /etc/x"` and
    # `ssh h "ls & rm -rf x"` were reads.
    if _has_lone_ampersand(remote_cmd) or _has_dangerous_redirects(remote_cmd):
        return False
    if not _substitutions_are_safe(remote_cmd):
        return False

    # Handle chains within the remote command: cmd1 && cmd2 ; cmd3 || cmd4
    # (split outside quotes — `;` etc. inside a quoted string is not a chain op). Split on EVERY operator and
    # judge every segment: the first operator found used to decide, so `ls ; rm x && echo` was judged by its
    # `&&` halves and the `rm` rode in the first one.
    chain_segments = [remote_cmd]
    for chain_op in ("&&", "||", ";"):
        chain_segments = [part for seg in chain_segments for part in _split_outside_quotes(seg, chain_op)]
    chain_segments = [s.strip() for s in chain_segments if s.strip()]
    if len(chain_segments) > 1:
        return all(_is_remote_cmd_safe(seg) for seg in chain_segments)

    # Handle pipes within the remote command
    if _contains_outside_quotes(remote_cmd, "|"):
        segments = [s.strip() for s in _split_outside_quotes(remote_cmd, "|")]
        if not segments:
            return False
        # First segment must be safe, rest must be safe pipe targets
        if not _is_single_remote_cmd_safe(segments[0]):
            return False
        # Receivers are judged as the local pipe path judges them: whole-word targets and the
        # tool-flag guard (a bare startswith let `| truncate` ride on `tr`, `| tee /dev/stderr
        # /tmp/out` on `tee /dev/stderr`).
        for seg in segments[1:]:
            seg = seg.strip()
            if not (_is_safe_pipe_segment(seg, is_first=False) or _is_single_remote_cmd_safe(seg)):
                return False
        return True

    return _is_single_remote_cmd_safe(remote_cmd)


def _is_single_remote_cmd_safe(cmd: str) -> bool:
    """Check a single remote command against SAFE_BASH_PREFIXES."""
    cmd = cmd.strip()
    if not cmd:
        return True

    # Strip safe redirects
    cmd_clean = SAFE_REDIRECT_PATTERN.sub("", cmd).strip()

    # cd is always safe
    if cmd_clean.startswith("cd "):
        return True

    # Every prefix below names a COMMAND WORD; a write or exec flag on it (`find -delete`,
    # `sed -i`, `sort -o`, `journalctl --vacuum-size`) makes it something else, as locally.
    if _has_dangerous_tool_flags(cmd_clean) or _journalctl_mutates(cmd_clean):
        return False

    # Docker inspection commands (common in remote infra work)
    docker_safe = (
        "docker ps",
        "docker images",
        "docker logs",
        "docker inspect",
        "docker stats",
        "docker top",
        "docker port",
        "docker diff",
        "docker info",
        "docker version",
        "docker network ls",
        "docker network inspect",
        "docker volume ls",
        "docker volume inspect",
        "docker compose ps",
        "docker compose logs",
        "docker-compose ps",
        "docker-compose logs",
    )
    for prefix in docker_safe:
        if cmd_clean.startswith(prefix):
            return True

    # systemctl status/is-active (read-only)
    if cmd_clean.startswith(("systemctl status", "systemctl is-active", "systemctl list-")):
        return True

    # journalctl (log reading)
    if cmd_clean.startswith("journalctl"):
        return True

    # Standard safe prefixes, through the same matcher the local path uses (word boundary, git
    # globals, env unwrapping) rather than a bare startswith.
    return _matches_safe_prefix(cmd_clean)


_JOURNALCTL_MUTATING = (
    "--vacuum",
    "--rotate",
    "--flush",
    "--sync",
    "--relinquish-var",
    "--smart-relinquish-var",
    "--setup-keys",
    "--update-catalog",
)


def _journalctl_mutates(cmd: str) -> bool:
    """`journalctl --vacuum-size=…` / `--rotate` / `--flush` change the journal; plain reads do not."""
    if not cmd.startswith("journalctl"):
        return False
    return any(flag in cmd for flag in _JOURNALCTL_MUTATING)


def _rsync_runs_a_program(parts: list[str]) -> bool:
    """`-e/--rsh CMD` runs CMD locally (only ssh is trusted, judged as ssh is); `--rsync-path` runs one remotely."""
    i = 1
    while i < len(parts):
        tok = parts[i]
        value: str | None = None
        if tok in ("-e", "--rsh"):
            value = parts[i + 1] if i + 1 < len(parts) else ""
            i += 1
        elif tok.startswith("--rsh="):
            value = tok.split("=", 1)[1]
        elif tok.startswith("-") and not tok.startswith("--") and "e" in tok[1:]:
            tail = tok[tok.index("e") + 1 :]  # -e in a cluster (-avze): its value is the rest, or the next token
            if tail:
                value = tail
            else:
                value = parts[i + 1] if i + 1 < len(parts) else ""
                i += 1
        elif tok == "--rsync-path" or tok.startswith("--rsync-path="):
            return True
        if value is not None:
            shell = _tool_tokens(value)
            if not shell or shell[0] != "ssh" or _ssh_option_runs_local_program(shell):
                return True
        i += 1
    return False


def _classify_rsync(command: str) -> bool:
    """
    Classify rsync as noetic or praxic based on direction and flags.

    Noetic: --dry-run/-n, downloading (remote→local)
    Praxic: uploading (local→remote), --delete
    """
    parts = _tool_tokens(command)

    # The remote shell and the remote-side program are PROGRAMS, run even under --dry-run.
    if _rsync_runs_a_program(parts):
        return False

    # --dry-run or -n (also inside a cluster such as -avn) → noetic: just showing what would happen
    if "--dry-run" in parts or any(p.startswith("-") and not p.startswith("--") and "n" in p[1:] for p in parts):
        return True

    # Anything that deletes or writes beyond the transfer is praxic: --delete and its -before/-after/
    # -during/-delay/-excluded forms, --del, the sources removed after sending, and batch files.
    if any(
        p == "--del" or p.split("=", 1)[0].startswith(("--delete", "--remove-", "--write-batch", "--only-write-batch"))
        for p in parts
    ):
        return False

    # Determine direction by finding src and dest arguments
    # rsync [options] source... dest
    # Remote paths contain ':' (user@host:/path or host:/path)
    # Skip option arguments
    rsync_opts_with_arg = set("efi")  # Common opts that take next arg
    non_option_args = []
    skip_next = False

    for _i, part in enumerate(parts[1:], 1):
        if skip_next:
            skip_next = False
            continue
        if part.startswith("--"):
            if "=" not in part and part in (
                "--rsh",
                "--filter",
                "--exclude",
                "--include",
                "--exclude-from",
                "--include-from",
                "--files-from",
                "--log-file",
                "--out-format",
                "--backup-dir",
                "--suffix",
                "--compare-dest",
                "--copy-dest",
                "--link-dest",
                "--compress-level",
                "--skip-compress",
                "--max-size",
                "--min-size",
                "--timeout",
                "--contimeout",
                "--address",
                "--port",
                "--sockopts",
                "--outbuf",
                "--remote-option",
                "--info",
                "--debug",
                "--chmod",
                "--chown",
                "--groupmap",
                "--usermap",
            ):
                skip_next = True
            continue
        if part.startswith("-") and not part.startswith("--"):
            # Short options, check if any consume next arg
            opt_chars = part[1:]
            if opt_chars and opt_chars[-1] in rsync_opts_with_arg:
                skip_next = True
            continue
        non_option_args.append(part)

    if len(non_option_args) < 2:
        return False  # Can't determine direction, conservative

    # Last non-option arg is destination
    dest = non_option_args[-1]
    sources = non_option_args[:-1]

    # If destination has ':' → uploading → praxic
    if ":" in dest and not dest.startswith("/"):
        return False

    # If any source has ':' and dest is local → downloading → noetic
    # Both local (or can't tell) → praxic (conservative)
    return any(":" in src and not src.startswith("/") for src in sources)


def _classify_scp(command: str) -> bool:
    """
    Classify scp as noetic or praxic based on transfer direction.

    Noetic: downloading (remote→local)
    Praxic: uploading (local→remote)
    """
    parts = command.split()
    if _scp_runs_a_program(parts):
        return False

    # SCP options that consume next argument
    scp_opts_with_arg = set("cFiloPSs")
    non_option_args = []
    skip_next = False

    for part in parts[1:]:
        if skip_next:
            skip_next = False
            continue
        if part.startswith("-") and len(part) >= 2:
            opt_char = part[1]
            if opt_char in scp_opts_with_arg and len(part) == 2:
                skip_next = True
            continue
        non_option_args.append(part)

    if len(non_option_args) < 2:
        return False  # Can't determine direction

    # Last arg is destination
    dest = non_option_args[-1]

    # Only a DOWNLOAD is a read: a remote source, a local destination. An upload writes the remote;
    # a copy between two local paths writes here, and rsync already judged that praxic.
    def is_remote(arg: str) -> bool:
        return ":" in arg and not arg.startswith(("/", "."))

    return not is_remote(dest) and any(is_remote(src) for src in non_option_args[:-1])


def _scp_runs_a_program(parts: list[str]) -> bool:
    """scp `-S program` replaces ssh; `-F config` and `-o ProxyCommand=` make ssh run a local program.

    Scanned with scp's own option letters: -P is a PORT here (ssh's scan treated `-P` as a flag, took `22` for the host
    and stopped, so a ProxyCommand after it was never seen)."""
    with_value = set("cFiJloPS")
    i = 1
    while i < len(parts):
        tok = parts[i]
        if not tok.startswith("-") or len(tok) < 2:
            i += 1
            continue
        letter = tok[1]
        if letter in ("S", "F"):
            return True
        if letter == "o":
            value = tok[2:] if len(tok) > 2 else (parts[i + 1] if i + 1 < len(parts) else "")
            if any(
                opt in value.lower()
                for opt in ("proxycommand", "localcommand", "permitlocalcommand", "knownhostscommand")
            ):
                return True
        i += 2 if (letter in with_value and len(tok) == 2) else 1
    return False


def _is_safe_pipe_segment(segment_clean: str, *, is_first: bool) -> bool:
    """Classify one segment of a pipe chain as read-only/noetic.

    A segment is safe if it's a read-only empirica command, a sqlite READ
    (first segment only — a mid-pipe `sqlite3` receiving stdin is unusual and
    the read-classifier keys off the query arg), a legacy SAFE_PIPE_TARGET
    (keeps executor-ish receivers the chain rules already trusted: python3 -c,
    xargs echo, tee /dev/stderr, base64), OR any standalone read-only tool the
    Sentinel already trusts as a first-class command (`_matches_safe_prefix`).

    Reusing `_matches_safe_prefix` is the key move: it applies
    `_has_dangerous_tool_flags`, so a mutating/exec flag on an otherwise-inert
    tool (`| sort -o out`, `| yq -i`, `| awk 'system()'`, `| fd -x`) is REJECTED
    even here — closing the mid-pipe mutation hole the old raw prefix/target
    matching left open — while bringing pipe-receiver trust to parity with the
    ~95 read-only tools trusted standalone (the `| column`, `| nl`, `| bat`,
    `| gron`, `| tac` over-gating this fixes).
    """
    # A file redirect on any segment is a praxic side effect (`| column > out`),
    # even though the top-level classifier also guards it before we're called.
    if _has_dangerous_redirects(segment_clean):
        return False
    # A mutating/exec flag on any segment is praxic regardless of position.
    if _has_dangerous_tool_flags(segment_clean):
        return False
    if is_first and segment_clean.startswith("sqlite3 ") and is_safe_sqlite_command(segment_clean):
        return True
    if is_safe_empirica_command(segment_clean):
        return True
    if _matches_safe_prefix(segment_clean):
        return True
    # Legacy explicit pipe-receivers (executor-ish but historically trusted for
    # JSON parsing / fan-out: python3 -c, xargs echo, tee /dev/stderr, base64).
    # RECEIVER-ONLY — never granted to the first segment, where they'd be an
    # arbitrary-exec SOURCE (`python3 -c '…' | cat` must stay praxic).
    if is_first:
        return False
    # Whole-word match: a bare `startswith("tr")` also matched `truncate`, `trash`.
    for target in SAFE_PIPE_TARGETS:
        word = target.strip()
        if segment_clean != word and not segment_clean.startswith(word + " "):
            continue
        if word in ("python3 -c", "python -c"):
            # The standalone path vets `python3 -c`; the receiver slot did not, so
            # `| python3 -c 'os.remove(...)'` was a read.
            return is_safe_python_command(segment_clean)
        if word == "tee /dev/stderr":
            return segment_clean == word  # any further argument is a file it WRITES
        return True
    return False


def is_safe_pipe_chain(command: str) -> bool:
    """
    Check if a piped command chain is safe (all segments are read-only).

    Allows: grep pattern file | head -20 | wc -l
    Allows: echo '...' | empirica preflight-submit -  (empirica CLI)
    Allows: grep "A\\|B\\|C" file | head      (quoted | inside regex)
    Allows: sqlite3 db 'SELECT…' | column -t   (read-only receiver at parity)
    Blocks: grep pattern | xargs rm, cat file | bash, anything | sort -o out

    Splits on `|` *outside* quoted regions — a `|` inside a quoted regex
    alternation is data, not a shell pipe. EVERY segment is validated by the
    same read-only classifier used for standalone commands, so a read-only tool
    trusted alone is trusted as a pipe receiver too (parity), and a mutating
    flag is rejected in any position.
    """
    segments = [s.strip() for s in _split_outside_quotes(command, "|")]
    if not segments:
        return False

    for idx, segment in enumerate(segments):
        # Strip heredoc suffix for matching (e.g., "… << 'EOF'") — the body is
        # validated separately by the chain/heredoc handling upstream.
        segment_clean = segment.split("<<")[0].strip() if "<<" in segment else segment.strip()
        if not segment_clean:
            return False
        if not _is_safe_pipe_segment(segment_clean, is_first=(idx == 0)):
            return False

    return True


# --- Confidence Gate for Remote Commands ---
# Lightweight threshold check for praxic remote work (SSH writes, scp uploads).
# Replaces full PREFLIGHT/POSTFLIGHT for remote infra where grounded verification
# can't see the evidence. Thresholds match confidence_gate.py in empirica-autonomy.

_CONFIDENCE_GATE_THRESHOLDS = {
    "remote_infra": {"know_min": 0.70, "uncertainty_max": 0.25},
}


def _is_praxic_remote_command(command: str) -> bool:
    """Check if a command is a praxic (write) remote command.

    Returns True for SSH commands that modify remote state.
    Read-only remote commands are already handled by is_safe_remote_command().
    """
    cmd = command.lstrip()
    if not cmd.startswith(("ssh ", "scp ", "rsync ")):
        return False
    # If is_safe_remote_command says it's noetic, it's not praxic
    # It's a remote command that's NOT read-only → praxic remote
    return not is_safe_remote_command(cmd)


def _confidence_gate_remote(claude_session_id: str | None = None) -> str:
    """Apply ConfidenceGate threshold check using latest vectors.

    Reads the most recent PREFLIGHT or CHECK vectors from the session DB.
    Returns a description string if gate passes, or empty string if fails.
    """
    thresholds = _CONFIDENCE_GATE_THRESHOLDS["remote_infra"]

    # Find vectors from the most recent assessment in this session
    try:
        empirica_session_id = _resolve_empirica_session_id(claude_session_id)
        if not empirica_session_id:
            return ""

        pp = get_active_project_path(claude_session_id)
        if not pp:
            return ""

        db_path = Path(pp) / ".empirica" / "sessions.db"
        if not db_path.exists():
            # Try home fallback
            db_path = Path.home() / ".empirica" / "sessions.db"
        if not db_path.exists():
            return ""

        import sqlite3

        db = sqlite3.connect(str(db_path))
        cursor = db.cursor()

        # Get latest vectors from PREFLIGHT or CHECK
        cursor.execute(
            """
            SELECT phase,
                   json_extract(reflex_data, '$.vectors.know') as know,
                   json_extract(reflex_data, '$.vectors.uncertainty') as uncertainty
            FROM reflexes
            WHERE session_id = ? AND phase IN ('PREFLIGHT', 'CHECK')
            ORDER BY timestamp DESC LIMIT 1
        """,
            (empirica_session_id,),
        )
        row = cursor.fetchone()
        db.close()

        if not row:
            return ""

        phase, _know, uncertainty = row
        # A reading of exactly 0.0 is the most certain one there is, not a missing value (`if uncertainty` read it as missing)
        uncertainty = float(uncertainty) if uncertainty is not None else 1.0

        # Gate uses META UNCERTAINTY ONLY (2026-04-07).
        # Uncertainty is the unified confidence summary across all 12 other
        # vectors. The 'know' threshold is no longer evaluated as a gating
        # condition — it remains in the thresholds dict for back-compat with
        # consumers that read it for display.
        if uncertainty <= thresholds["uncertainty_max"]:
            return f"unc={uncertainty:.2f}<={thresholds['uncertainty_max']}, from {phase}"
        return ""

    except Exception:
        return ""  # Fail-closed: if we can't read vectors, require normal gating


def _noetic_firewall_check(tool_name: str, tool_input: dict, hook_input: dict) -> tuple | None:
    """Check if a tool invocation is noetic (read/investigate) and should be allowed.

    Returns (True, message) if the tool is noetic and should be allowed,
    or None if the tool is not noetic (caller continues with praxic gating).
    """
    # Rule 1: Noetic tools always allowed (read/investigate)
    if _is_noetic_tool(tool_name) or _is_readonly_monitor_call(tool_name, tool_input):
        return (True, f"Noetic tool: {tool_name}")

    # Rule 2: Safe Bash commands always allowed (read-only shell)
    if tool_name == "Bash" and is_safe_bash_command(tool_input):
        return (True, "Safe Bash (read-only)")

    # Rule 2b: Plan file writes are noetic (planning is investigation, not execution)
    # Claude Code writes plan files to ~/.claude/plans/ during plan mode.
    # These should be allowed without CHECK since planning is inherently noetic work.
    if tool_name in ("Write", "Edit") and is_plan_file(tool_input):
        return (True, f"Plan file write (noetic): {tool_name}")

    # Rule 2c: CONFIDENCE GATE for praxic remote commands (SSH writes, scp uploads, etc.)
    # Remote infra work doesn't produce local evidence for grounded verification,
    # so full PREFLIGHT/POSTFLIGHT is meaningless. Instead, apply lightweight
    # threshold check against latest vectors. No transaction overhead.
    if tool_name == "Bash" and tool_input:
        command = tool_input.get("command", "")
        if command and _is_praxic_remote_command(command):
            gate_result = _confidence_gate_remote(hook_input.get("session_id"))
            if gate_result:
                return (True, f"ConfidenceGate: remote infra ({gate_result})")
            # If gate fails, fall through to normal praxic gating
            # (user needs PREFLIGHT or higher confidence)

    return None


def _in_linked_git_worktree() -> bool:
    """True if CWD is inside a LINKED git worktree (vs the main checkout).

    A linked worktree (`git worktree add`) marks its root with a `.git` *file*
    (`gitdir: …/worktrees/…`), whereas the main checkout has a `.git` *directory*.
    Pure filesystem stat — no subprocess — so it's cheap enough for the per-tool
    PreToolUse path. Used as a worktree-aware subagent signal: isolation:worktree
    subagents run here; the real practitioner runs in the main checkout.
    """
    try:
        cwd = Path.cwd()
        for d in [cwd, *cwd.parents]:
            g = d / ".git"
            if g.exists():
                return g.is_file()  # file → linked worktree; dir → main checkout
    except Exception:
        pass
    return False


def _detect_subagent(claude_session_id: str) -> bool:
    """Detect if the current invocation is from a subagent.

    Subagents don't need their own CASCADE — the parent's CHECK already
    authorized the spawn. Subagents have a different Claude session_id
    than the parent (who owns the active_work file).

    Detection priority (post-fix for #95 Issue 1):
      1. active_work_{claude_session_id}.json exists with `is_subagent: true`
         → confirmed subagent (flag-based, written by SubagentStart hook).
      2. active_work missing → fallback to absence-detection via active_session
         match (back-compat for in-flight subagents pre-dating the fix, and
         for the broken-session-init failure mode).

    Why the flag exists: subagent-start.py now writes active_work for the
    subagent so its empirica CLI calls resolve to child_session_id (not
    parent's via TTY fallback). That means active_work is no longer
    reliably absent for subagents. The flag carries the signal explicitly.

    Returns True if this is a confirmed subagent invocation.
    """
    try:
        _aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if _aw_file.exists():
            # Path 1: flag-based detection (post-fix subagents)
            try:
                with open(_aw_file) as _awf:
                    _aw_data = json.load(_awf)
                if _aw_data.get("is_subagent") is True:
                    return True
            except Exception:
                pass  # corrupt file → fall through to absence path
            # File exists but no is_subagent flag → parent session
            return False

        # Path 2: absence-based fallback (pre-fix subagents, broken session-init).
        # No active_work file for this claude_session_id — likely a subagent
        # (or session-init failed / project initialized mid-session).
        #
        # Worktree-aware signal (David architectural flag):
        # isolation:worktree subagents run in a LINKED git worktree where the
        # active_work lookup above fails — without this they fall through and risk
        # mis-detection as the PARENT (then get measured, polluting parent state).
        # Safe: the real practitioner runs in the main checkout and has its
        # active_work (Path 1), so only genuine subagents reach this Path-2 branch.
        if _in_linked_git_worktree():
            return True

        # TIGHTENED CHECK (fixes #68): Don't just check if active_session exists —
        # verify its session matches the current transaction. Stale active_session
        # files from other projects/sessions cause false positive subagent detection.

        _as_suffix = _instance_suffix()
        _as_file = Path.home() / ".empirica" / f"active_session{_as_suffix}"
        if _as_file.exists():
            # Read the active_session to get its empirica_session_id
            try:
                with open(_as_file) as _asf:
                    _as_data = json.load(_asf)
                _as_session_id = _as_data.get("empirica_session_id")

                # Find the current transaction to compare session IDs
                _tx_session_match = False
                if _as_session_id:
                    # Check if any active_work file has this session
                    for _aw_candidate in Path.home().glob(".empirica/active_work_*.json"):
                        try:
                            with open(_aw_candidate) as _awf:
                                _aw_data = json.load(_awf)
                            if _aw_data.get("empirica_session_id") == _as_session_id:
                                _tx_session_match = True
                                break
                        except Exception:
                            continue

                if _tx_session_match:
                    # Parent session is active AND has a matching active_work file
                    # This session doesn't → confirmed subagent
                    return True
            except Exception:
                pass  # Can't read active_session → not confident it's a subagent
        # Not a confirmed subagent → fall through to normal gating
        # (covers: broken session-init, mid-session project init, stale files)
    except Exception:
        pass  # Detection failure → continue with normal sentinel logic
    return False


_LOOP_CLOSED_MESSAGE = (
    "Epistemic loop closed (POSTFLIGHT completed). Run new PREFLIGHT to start next goal. "
    "Command: empirica preflight-submit - (JSON with vectors on stdin)"
)


def _closed_loop_message(tool_name: str, tool_input: dict) -> str:
    """The deny text for a praxic call after POSTFLIGHT, naming the real cause when it is not the loop.

    A command substitution in the text (`...` or $(...), also inside single quotes because the scan is
    quote-agnostic) whose inner command is not a recognised read fails the whole call, and "Run new PREFLIGHT" names a
    remedy that cannot clear that: the operator reads it as "goals are not allowed outside a transaction" and reports it
    as a rule (cortex, 2026-10-04). Say what refused it first. Every other praxic call keeps the ordinary message.
    """
    if tool_name == "Bash":
        command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
        try:
            # Read what is_safe_bash_command reads (a heredoc body is not command text), and accuse a substitution only
            # when it is the whole reason: with each one replaced by a placeholder the call must classify safe, or the
            # real cause is something else (`rm -rf build $(touch x)` is praxic with or without the substitution).
            head = command.split("<<", 1)[0]
            would_pass_without = is_safe_bash_command({"command": _strip_command_substitutions(head)})
            for inner in _extract_command_substitutions(head) if would_pass_without else []:
                if inner.strip() and not _is_command_text_safe(inner):
                    shown = " ".join(inner.split())
                    shown = shown if len(shown) <= 70 else shown[:69] + "…"
                    return (
                        "Epistemic loop closed (POSTFLIGHT completed), but that is not why THIS call was refused: its text "
                        f"contains a command substitution (`...` or $(...), also inside single quotes) whose inner command "
                        f"`{shown}` is not a recognised read, so the whole call failed. Running PREFLIGHT will not clear "
                        "this refusal. Remove the substitution (write markdown code spans without backticks, or keep the "
                        "text in a file) and re-run."
                    )
        except Exception:  # advisory text only: never let it cost the deny itself
            pass
    return _LOOP_CLOSED_MESSAGE


def _check_postflight_loop_closed(
    cursor, session_id: str, current_transaction_id: str | None, preflight_timestamp, tool_name: str, tool_input: dict
) -> tuple | None:
    """Check if the epistemic loop is closed (POSTFLIGHT exists after PREFLIGHT).

    Returns (status, message) if the loop is closed and a decision was made,
    or None if no POSTFLIGHT found or timestamps can't be compared (caller continues).
    """
    # Scope by transaction_id to prevent cross-instance bleed (multiple Claudes sharing session)
    if current_transaction_id:
        cursor.execute(
            """
            SELECT timestamp FROM reflexes
            WHERE session_id = ? AND phase = 'POSTFLIGHT' AND transaction_id = ?
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id, current_transaction_id),
        )
    else:
        cursor.execute(
            """
            SELECT timestamp FROM reflexes
            WHERE session_id = ? AND phase = 'POSTFLIGHT'
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id,),
        )
    postflight_row = cursor.fetchone()

    if not postflight_row:
        return None

    postflight_timestamp = postflight_row[0]
    try:
        preflight_ts = float(preflight_timestamp)
        postflight_ts = float(postflight_timestamp)

        if postflight_ts > preflight_ts:
            # Loop closed. Only block truly praxic operations (file modification).
            # Allow read-only, empirica workflow, toggles, and transitions.
            # This enables artifact lifecycle between transactions:
            # goals-list, goals-complete, unknown-resolve, finding-log, etc.
            if tool_name == "Bash":
                command = tool_input.get("command", "")

                # Safe Bash (read-only + empirica workflow) — always allowed
                # This is a safety net: Rule 2 should catch most of these,
                # but edge cases (|| chains, complex pipes) may reach here.
                if is_safe_bash_command(tool_input):
                    return ("allow", "Safe Bash between transactions (artifact lifecycle)")

                # Toggle commands (pause/unpause)
                toggle_action = is_toggle_command(command)
                if toggle_action == "pause":
                    return ("allow", "Sentinel self-exemption: pause toggle (loop closed)")
                elif toggle_action == "unpause":
                    return ("allow", "Sentinel self-exemption: unpause toggle")

                # Transition commands (cd, session-create, project-bootstrap)
                if is_transition_command(command):
                    return ("allow", "Transition command (starting new cycle)")

                # Empirica CLI commands (Tier 1 read-only + Tier 2 artifact lifecycle).
                # The doc comment above says this should be allowed —
                # "goals-list, goals-complete, unknown-resolve, finding-log, etc." —
                # but the prior code only checked is_safe_bash_command, which doesn't
                # cover `empirica help`, `empirica goals-list`, etc. Honor the intent.
                if is_safe_empirica_statement(command):
                    return ("allow", "Empirica command between transactions (artifact lifecycle / read-only)")

                # The refused command CONTAINS a transition command. Telling this
                # operator to "run preflight-submit" prescribes the command they
                # just ran — there is no path out, and a verbatim retry fails
                # identically. A peer hit exactly that three times and then tried a
                # fresh session. Say what is actually wrong instead: the preflight
                # shares its call with something the gate will not wave through.
                if any(p in command for p in TRANSITION_COMMANDS if p.startswith("empirica ")):
                    return (
                        "deny",
                        "Epistemic loop closed, and this call was refused even though it contains a "
                        "transition command — because it ALSO contains something else. Between "
                        "transactions a PREFLIGHT must be the only thing in its Bash call: nothing "
                        "after the heredoc terminator, no chained command, and only an inert "
                        "trailer on the heredoc line (2>&1, then pipes into head/tail/wc/grep/jq "
                        "only). Re-run `empirica preflight-submit -` ALONE, then run the rest.",
                    )

            return _discipline_answer(tool_name, tool_input) or ("deny", _closed_loop_message(tool_name, tool_input))
    except (ValueError, TypeError):
        pass  # If timestamps can't be compared, continue with other checks

    return None


# work_type=remote-ops is ungrounded_remote_ops by design: the Sentinel's local
# sensors can't observe the remote box, so a CHECK window with 0 LOCAL artifacts
# in <30s is EXPECTED, not rushed — "investigate and log locally first" is a
# category error there. Exempt it from the rush deny entirely. Also the
# work_type-level safety net: even if a future command shape slips the noetic
# classifier (as timeout-wrapped ssh did), a remote-ops session can never
# deadlock on this guard.
RUSH_GUARD_EXEMPT_WORK_TYPES = frozenset({"remote-ops"})


#: Why the last grounded-claims lookup could not answer, or None. Read by the
#: deny that follows a False, so "lookup failed" never renders as "declared nothing".
_claims_lookup_error: str | None = None


def _has_grounded_claims(cursor, session_id, current_transaction_id) -> bool:
    """True when PREFLIGHT declared at least one claim grounded by `read` or `ran`.

    The GROUNDED-AT-OPEN path. Hooks are standalone (no package import), so this
    queries `transaction_claims` directly on the cursor already in hand — the same
    way the rush guard reads project_findings/project_unknowns.

    Only `read`, and `ran` with a scope AND a count, certify - the same rule as
    empirica.core.claims.certifies (hooks cannot import it; a test pins both). `retrieved` and `assumed` deliberately do not:
    our own prior artifacts are testimony rather than observation, and `assumed`
    is by definition the absence of grounding. That asymmetry is what stops this
    from becoming a new rubber stamp — you cannot certify by declaring confidence,
    only by naming something you actually read or ran.

    Fail-CLOSED: any error returns False, so a missing table or a query problem
    means "not certified" and the normal CHECK path applies. A gate that fails
    open is worse than one that occasionally asks for a CHECK you did not need.

    But a failure must not READ as "you declared nothing": the deny that
    follows told the practitioner to re-run PREFLIGHT with claims, which is the
    one remedy that cannot work when the lookup itself is broken (a pre-071
    database, a missing column). The cause is kept in `_claims_lookup_error`
    for the deny message to name. Return type stays bool — this is a seam.
    """
    global _claims_lookup_error
    _claims_lookup_error = None
    # TRIM strips spaces only by default; tab, LF, CR and NBSP are stripped too, so this agrees with claims.certifies()
    # (str.strip) on a whitespace-only scope (empirica-research's differential test, 2026-12-21).
    try:
        if current_transaction_id:
            cursor.execute(
                "SELECT COUNT(*) FROM transaction_claims "
                "WHERE session_id = ? AND transaction_id = ? AND (grounding = 'read' OR (grounding = 'ran' AND TRIM(COALESCE(scope,''), ' ' || char(9, 10, 13, 160)) <> '' AND measured_count IS NOT NULL))",
                (session_id, current_transaction_id),
            )
        else:
            cursor.execute(
                "SELECT COUNT(*) FROM transaction_claims WHERE session_id = ? AND (grounding = 'read' OR (grounding = 'ran' AND TRIM(COALESCE(scope,''), ' ' || char(9, 10, 13, 160)) <> '' AND measured_count IS NOT NULL))",
                (session_id,),
            )
        row = cursor.fetchone()
        return bool(row and row[0])
    except Exception as e:
        _claims_lookup_error = f"{type(e).__name__}: {str(e)[:160]}"
        return False


def _deny_no_check_no_claims() -> tuple[str, str]:
    """The deny for a praxic tool with no CHECK and no certifying claim.

    Two different facts end here and they need different remedies: the lookup
    found nothing (declare claims or CHECK), or the lookup could not run
    (re-declaring cannot help; the store needs attention). The old message
    only ever said the first.
    """
    if _claims_lookup_error:
        return (
            "deny",
            "No CHECK, and the grounded-claims lookup FAILED so declared claims cannot be seen "
            f"({_claims_lookup_error}).\n"
            "  → This is not 'you declared nothing'. Run `empirica doctor` (schema / migrations), "
            "or submit CHECK to proceed the normal way.",
        )
    # Praxic tools: deny — but name BOTH legitimate paths. The old message
    # said only "Run CHECK", which is why skipping read as omission: the one
    # moment the practitioner is definitely reading, we told them the
    # ceremony was the only way through.
    return (
        "deny",
        "No CHECK, and no grounded claims declared at PREFLIGHT — nothing yet records "
        "what this work rests on.\n"
        "  → If you still need to investigate: do that, then submit CHECK.\n"
        "  → If you were ALREADY grounded before opening (you read the files first — "
        "the normal order), re-run PREFLIGHT with `claims`: 2-3 load-bearing claims, "
        "each with grounding read|ran|retrieved|assumed. One grounded by read, or by ran "
        "WITH a scope and a count (what you measured over, what it returned), "
        "certifies the transaction and praxic proceeds — no CHECK needed.\n"
        "  Skipping CHECK when genuinely grounded is the CORRECT path, not a shortcut.\n"
        "  → If you DID declare claims and still see this, look at the PREFLIGHT output's `claims.skipped`: items are "
        "recorded only as {claim, grounding, scope, count, ref} (`statement`/`text` also work for the claim text), and "
        "an item with none of those keys is listed there and not stored.",
    )


def _validate_check_record(
    cursor,
    session_id: str,
    current_transaction_id,
    preflight_timestamp,
    tool_input: dict | None = None,
    tool_name: str = "",
):
    """Lookup CHECK record, verify sequence, detect rushed assessments.

    Returns (know, uncertainty, decision, check_timestamp) on success,
    or ("deny", message) tuple on failure.
    """
    # ── RECOVERY ESCAPE HATCH (David-flagged) ──────────
    # A firewall must NEVER gate its own escape hatch. Empirica's discipline /
    # recovery verbs (check/postflight-submit, *-log, note, doctor) + noetic
    # tools must ALWAYS pass — regardless of CHECK / rush / stuck state. The
    # safe-command escapes below live only in the no-CHECK-row branch; without
    # this hoist, a rushed assessment (short noetic + 0 artifacts) makes EVERY
    # praxic call — INCLUDING the postflight that would clear it — deny "Rushed
    # assessment", an unrecoverable deadlock. Covers both the no-CHECK-row and
    # the has-CHECK-row (rush) paths.
    if _is_noetic_tool(tool_name) or (
        tool_name == "Bash"
        and tool_input
        and (is_safe_bash_command(tool_input) or is_safe_empirica_statement(tool_input.get("command", "")))
    ):
        return None

    if current_transaction_id:
        cursor.execute(
            """
            SELECT know, uncertainty, reflex_data, timestamp
            FROM reflexes WHERE session_id = ? AND phase = 'CHECK' AND transaction_id = ?
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id, current_transaction_id),
        )
    else:
        cursor.execute(
            """
            SELECT know, uncertainty, reflex_data, timestamp
            FROM reflexes WHERE session_id = ? AND phase = 'CHECK'
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id,),
        )
    check_row = cursor.fetchone()

    if not check_row:
        # PRE-CHECK PHASE: PREFLIGHT submitted, no CHECK yet.
        # This IS the noetic investigation phase. All noetic tools pass
        # silently — no ask, no prompts, no friction. Only genuinely
        # praxic tools (Edit, Write, destructive Bash) get denied.

        # Always allow check-submit (creates the CHECK record)
        if tool_input and "check-submit" in tool_input.get("command", ""):
            return None

        # Noetic tools: silent pass (no message, no logging)
        if _is_noetic_tool(tool_name):
            return None
        if tool_name == "Bash" and is_safe_bash_command(tool_input):
            return None
        if tool_name == "Bash" and is_safe_empirica_statement(tool_input.get("command", "")):
            return None

        # GROUNDED AT OPEN — claims declared at PREFLIGHT certify the transaction.
        #
        # Noetic work is ungated, so grounding routinely happens BEFORE the window
        # opens: read the files, then PREFLIGHT. That order is correct and common,
        # and until now it had no way to be stated — the practitioner either
        # submitted an empty CHECK (ceremony) or skipped it and got denied here.
        # 47% of one practice's 728 CHECKs arrived within 30s of their PREFLIGHT,
        # which is what that pressure looks like in the data.
        #
        # A claim grounded by `read` or `ran` is a specific, checkable statement
        # that cannot be produced by asserting confidence — so this accepts real
        # certification while still refusing an all-`assumed` declaration.
        if _has_grounded_claims(cursor, session_id, current_transaction_id):
            return None
        return _deny_no_check_no_claims()

    know, uncertainty, reflex_data, check_timestamp = check_row

    try:
        preflight_ts = float(preflight_timestamp)
        check_ts = float(check_timestamp)

        if check_ts < preflight_ts:
            return (
                "deny",
                "CHECK is from previous transaction (before current PREFLIGHT). Run CHECK to validate readiness.",
            )

        noetic_duration = check_ts - preflight_ts
        min_duration = float(os.getenv("EMPIRICA_MIN_NOETIC_DURATION", "30"))

        # Fix 3: remote-ops is exempt (ungrounded by design — see
        # RUSH_GUARD_EXEMPT_WORK_TYPES). The work_type-level safety net so a
        # remote-ops session can never deadlock on this guard regardless of how
        # the command was shaped.
        if noetic_duration < min_duration and _current_work_type not in RUSH_GUARD_EXEMPT_WORK_TYPES:
            # Fix 2: count artifacts up to NOW, not the frozen check_ts. The
            # pre-fix window (preflight_ts, check_ts) closes the instant CHECK is
            # recorded, so a finding logged AFTER a rushed CHECK could never
            # count — making "log learnings first" unsatisfiable and the deny
            # unrecoverable (the constant-Ns deadlock). Counting
            # to now makes the guard recoverable exactly as its message promises,
            # while still denying a genuine zero-artifact rubber-stamp CHECK.
            now = time.time()
            cursor.execute(
                """
                SELECT COUNT(*) FROM project_findings
                WHERE session_id = ? AND created_timestamp > ? AND created_timestamp < ?
            """,
                (session_id, preflight_ts, now),
            )
            findings = cursor.fetchone()[0]
            cursor.execute(
                """
                SELECT COUNT(*) FROM project_unknowns
                WHERE session_id = ? AND created_timestamp > ? AND created_timestamp < ?
            """,
                (session_id, preflight_ts, now),
            )
            unknowns = cursor.fetchone()[0]
            if findings == 0 and unknowns == 0:
                # The message must report the WHOLE predicate. It used to read
                # "Rushed assessment (11s). Investigate and log learnings first."
                # — naming only the elapsed time while the deny actually requires
                # BOTH a short gap AND zero artifacts. A practitioner reading it
                # learns "wait longer", which is the one remedy that does not
                # work: waiting 30s with nothing logged still denies, and logging
                # one finding at 5s already passes.
                #
                # Same family as the artifact-breadth nudge whose predicate could
                # not be satisfied: a signal whose stated remedy is not the one it
                # wants. Here the remedy exists and was simply not named.
                return (
                    "deny",
                    f"CHECK submitted {noetic_duration:.0f}s after PREFLIGHT with no findings or unknowns "
                    "logged in between — nothing records what the investigation found.\n"
                    "  → Log what you learned (finding-log / unknown-log), then re-submit CHECK. "
                    "ONE artifact satisfies this; more time alone does not.\n"
                    "  → Or, if you were already grounded before PREFLIGHT, skip CHECK entirely and "
                    "go straight to praxic — that is a legitimate path, not a shortcut.",
                )
    except (TypeError, ValueError):
        pass

    decision = None
    if reflex_data:
        try:
            decision = json.loads(reflex_data).get("decision")
        except Exception:
            pass

    return (know, uncertainty, decision, check_timestamp)


def _check_prior_investigate(
    cursor, session_id: str, current_transaction_id, preflight_timestamp, tool_name: str, tool_input: dict
) -> "tuple | None":
    """Advisory nudge if previous transaction ended with INVESTIGATE and no evidence gathered.

    INVESTIGATE is a suggestion to gather more evidence, not a hard gate.
    The user starting a new PREFLIGHT overrides it. All noetic tools always
    pass through. Praxic tools get a one-time ask (per transaction).
    """
    cursor.execute(
        """
        SELECT json_extract(reflex_data, '$.decision') as decision, transaction_id
        FROM reflexes WHERE session_id = ? AND phase = 'CHECK'
        ORDER BY timestamp DESC LIMIT 1
    """,
        (session_id,),
    )
    prev_check = cursor.fetchone()
    if not prev_check:
        return None

    prev_decision, prev_tx_id = prev_check
    if prev_decision != "investigate" or prev_tx_id == current_transaction_id:
        return None
    # A transaction that ended in POSTFLIGHT closed its own investigation: what it found is recorded there. Without this the
    # ask carried into every later transaction until a finding was logged, and asked on every praxic call (David,
    # 2026-11-10: "Why am I being asked to confirm every run").
    if (
        prev_tx_id
        and cursor.execute(
            "SELECT 1 FROM reflexes WHERE transaction_id = ? AND phase = 'POSTFLIGHT' LIMIT 1", (prev_tx_id,)
        ).fetchone()
    ):
        return None

    # If findings have been logged, INVESTIGATE is satisfied — allow everything
    cursor.execute(
        """
        SELECT COUNT(*) FROM project_findings
        WHERE session_id = ? AND created_timestamp > ?
    """,
        (session_id, preflight_timestamp),
    )
    if (cursor.fetchone()[0] or 0) > 0:
        return None

    # All noetic tools always allowed — INVESTIGATE means "investigate more",
    # not "stop using tools". Read, Grep, Glob, Bash grep/ls/cat, etc.
    if _is_noetic_tool(tool_name):
        return None  # Silent allow — don't even log it as a decision
    if tool_name == "Bash" and is_safe_bash_command(tool_input):
        return None  # Safe Bash is noetic

    # Only genuinely praxic tools (Edit, Write, destructive Bash) get ask, and once per transaction, as the docstring says:
    # an "ask" is a permission prompt the person answers, so asking on every call made them confirm every run.
    # With no transaction id there is nothing to key the answer to: "None" would let one answer cover every later
    # transaction without an id (1.16.0 sweep), so those are asked each time, as before.
    marker = Path.home() / ".empirica" / f"investigate_asked{_instance_suffix()}"
    if current_transaction_id:
        try:
            if marker.read_text(encoding="utf-8").strip() == str(current_transaction_id):
                return None
        except OSError:
            pass
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(str(current_transaction_id), encoding="utf-8")
        except OSError:
            pass
    return ("ask", "Previous CHECK returned INVESTIGATE. Consider running CHECK with proceed before praxic actions.")


def _goalless_from_counted_tx() -> str:
    """Run the goalless check for the transaction the tracker just counted.

    Cheap on the hot path: nothing below 5 calls, and a read-only sqlite3
    connection rather than SessionDatabase (whose init is heavy).
    """
    tx = _counted_tx
    if not tx or (_tool_call_count or 0) < 5 or not tx.get("transaction_id"):
        return ""
    import sqlite3

    try:
        conn = sqlite3.connect(f"file:{tx['db_path']}?mode=ro", uri=True, timeout=2)
    except Exception as e:
        return (
            f"goalless check could not run ({type(e).__name__}: {e}) - whether this transaction has a goal is UNKNOWN"
        )
    try:
        return _check_goalless_work(
            conn.cursor(), "", tx["transaction_id"], tx.get("preflight_timestamp"), goal_ids=tx.get("goal_ids")
        )
    finally:
        conn.close()


def _check_goalless_work(cursor, session_id: str, transaction_id, preflight_timestamp, goal_ids=None) -> str:
    """Nudge when THIS transaction has done >=5 gated tool calls with no goal in play.

    "Gated" means the calls Sentinel sees: Bash and Edit|Write. Read, Grep and
    Glob are not counted (ruled 2026-09-18, goal d6559f6e), so the effective
    threshold is later for a practice that reads with those tools than for one
    that reads through Bash - the same number means different volumes of work.

    "A goal in play" means any of: a goal PREFLIGHT named in ``goal_ids`` (a goal
    carried across transactions; checked open when PREFLIGHT accepted it), a goal
    created in this transaction (goals.transaction_id), a task created or
    completed since PREFLIGHT, or a finding logged in this transaction against a
    goal.

    It used to ask whether the whole PROJECT had zero in_progress goals. Any
    practice with live multi-week work always has one, so the nudge was off
    everywhere that mattered - measured 2026-09-18: autonomy 18, core 3,
    cortex 3, outreach 1 open goals, extension 0; every suppressing goal was
    live work, so tidying goals could not have fixed it.
    """
    try:
        count = _tool_call_count or 0
        if count < 5 or not transaction_id or goal_ids:
            return ""

        cursor.execute("SELECT 1 FROM goals WHERE transaction_id = ? LIMIT 1", (transaction_id,))
        if cursor.fetchone():
            return ""
        if preflight_timestamp:
            # typeof guard: legacy rows hold TEXT timestamps ('2025-12-31 18:24:03'),
            # and SQLite ranks any TEXT above any number, so a bare >= was true
            # for them forever and silenced this nudge on every transaction in
            # any store that has one (5 such rows in core's, 2026-09-18).
            cursor.execute(
                "SELECT 1 FROM subtasks WHERE "
                "(typeof(created_timestamp) IN ('real','integer') AND created_timestamp >= ?) OR "
                "(typeof(completed_timestamp) IN ('real','integer') AND completed_timestamp >= ?) LIMIT 1",
                (preflight_timestamp, preflight_timestamp),
            )
            if cursor.fetchone():
                return ""
        cursor.execute(
            "SELECT 1 FROM project_findings WHERE transaction_id = ? AND goal_id IS NOT NULL LIMIT 1",
            (transaction_id,),
        )
        if cursor.fetchone():
            return ""

        if count >= 10:
            return (
                f"DISCIPLINE: {count} gated tool calls in this transaction and NO GOAL in play. "
                f"Create or claim one now: empirica goals-create --objective '...' "
                f"(or add/complete a task on the goal you are working). "
                f"Tell the user: 'We should goal this before continuing — "
                f"work without a goal produces unmeasurable transactions.'"
            )
        return (
            f"DISCIPLINE: {count} gated tool calls in this transaction and no goal in play. "
            f"Consider: empirica goals-create --objective '...' or goals-add-task on the goal you are working "
            f"(next time, name a carried goal in PREFLIGHT's goal_ids)."
        )
    except Exception as e:
        # Advisory only, so never fatal - but a failing check must not read as
        # "no nudge needed". Hook stderr reaches no file anyone reads (mesh-support
        # searched, 2026-09-18), so per the standing sentinel-gate decision the
        # cause rides the text the practitioner reads: this nudge channel, which
        # reaches the model since 593acacfc.
        return (
            f"goalless check could not run ({type(e).__name__}: {e}) - whether this transaction has a goal is UNKNOWN"
        )


def _check_project_context(cursor, db, session_id: str, preflight_project_id) -> "tuple | None":
    """Check if project context changed since PREFLIGHT. Returns (status, msg) or None."""
    current_project_id = _get_current_project_id(db, session_id)
    if not (current_project_id and preflight_project_id and current_project_id != preflight_project_id):
        return None
    cursor.execute(
        """
        SELECT timestamp FROM reflexes
        WHERE session_id = ? AND phase = 'POSTFLIGHT' AND project_id = ?
        ORDER BY timestamp DESC LIMIT 1
    """,
        (session_id, preflight_project_id),
    )
    prev_postflight = cursor.fetchone()
    if prev_postflight:
        return ("deny", "Project context changed. Run PREFLIGHT for new project.")
    return (
        "deny",
        "Project context changed (previous loop unclosed - consider POSTFLIGHT). Run PREFLIGHT for new project.",
    )


def _discipline_answer(tool_name: str, tool_input) -> tuple | None:
    """Discipline mode's answer for a praxic call outside a transaction (empirica/core/sentinel_discipline.py), or None.

    None keeps the refusal the caller was about to give: strict mode (chosen by setting; discipline is the default since 1.15.0), a
    module that cannot be loaded, or any error. Settings are read only here, on the out-of-transaction branch, so a call inside
    a transaction pays nothing for them.
    """
    global _decision_rule
    try:
        import importlib.util

        decision_record = _decision_record()
        if decision_record is None:
            return None
        path = Path(decision_record.__file__).with_name("sentinel_discipline.py")
        spec = importlib.util.spec_from_file_location("_empirica_sentinel_discipline", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        hook_input = _record_input or {}
        cwd = hook_input.get("cwd") or os.getcwd()
        project = decision_record.project_path_for(hook_input.get("session_id"), cwd)
        answer = module.decide(
            tool_name,
            tool_input,
            cwd=cwd,
            project_root=project,
            suffix=_instance_suffix(),
            empirica_is_read=empirica_command_free_in_discipline,
            transcript_path=hook_input.get("transcript_path"),
        )
        if answer is not None:
            _decision_rule = "discipline-budget"
            # This branch runs only when the gate found no open transaction. The record's transaction fields came from
            # _peek_work_type's lookup, which can fall back to another pane's stale file: on this practice every such row
            # named a transaction left open 45 days earlier, tx_status "open" (2026-11-13, unknown 63877174).
            _tx_meta.update(transaction_id=None, tx_status="none")
        return answer
    except Exception:
        return None


def _handle_no_preflight(tool_name: str, tool_input: dict, session_id: str, env_annotation: str) -> tuple:
    """Handle tool calls when no PREFLIGHT exists yet.

    Allows read-only commands and transitions. Tracks pre-transaction tool call count
    and nudges AI to open a transaction. Returns (status, message) tuple.
    """
    pre_tx_nudge = ""
    counter_file = None
    try:
        suffix = _instance_suffix()
        counter_file = Path.home() / ".empirica" / f"pre_tx_calls{suffix}.json"
        count = 0
        if counter_file.exists():
            with open(counter_file) as f:
                count = json.load(f).get("count", 0)
        count += 1
        with open(counter_file, "w") as f:
            json.dump({"count": count, "session_id": session_id}, f)
        if count >= 10:
            pre_tx_nudge = f" STRONGLY RECOMMENDED: {count} tool calls without a transaction. Submit PREFLIGHT now — this work is unmeasured."
        elif count >= 5:
            pre_tx_nudge = f" NOTE: {count} tool calls without a transaction. Consider submitting PREFLIGHT to begin measured work."
    except Exception:
        pass

    if tool_name == "Bash":
        command = tool_input.get("command", "")
        if is_safe_bash_command(tool_input):
            return ("allow", f"Safe Bash before PREFLIGHT (artifact review).{pre_tx_nudge}")
        if is_transition_command(command):
            if "preflight" in command.lower() and counter_file is not None:
                try:
                    counter_file.unlink(missing_ok=True)
                except Exception:
                    pass
            return ("allow", f"Transition command (no PREFLIGHT yet - starting new cycle).{pre_tx_nudge}")

    answer = _discipline_answer(tool_name, tool_input)
    if answer is not None:
        return answer
    return (
        "deny",
        f"No open transaction. Submit PREFLIGHT with your self-assessed vectors to begin measured work.{pre_tx_nudge}{env_annotation}",
    )


def _handle_investigate_continuation(
    decision: str, tool_name: str, tool_input: dict, suffix: str, tx_file: Path | None, db
) -> tuple | None:
    """Handle the case where CHECK returned 'investigate'.

    Noetic tools and safe Bash (read-only) are still allowed —
    investigation work needs to investigate (read DBs, run queries, analyze).

    Tracks noetic tool calls since investigate. When AI resubmits CHECK after
    investigate, requires evidence of actual investigation (N noetic tool calls)
    before allowing it. Prevents gaming by resubmitting CHECK with inflated vectors
    without doing real investigation work.

    Returns (status, message) if a decision was made, or None if not in investigate state.
    """
    if decision != "investigate":
        return None

    # INVESTIGATE COOL-DOWN: Track noetic tool calls since investigate.
    # NOTE: noetic_since_investigate is tracked in hook_counters file
    # (hook-owned), not the transaction file (workflow-owned).
    MIN_NOETIC_AFTER_INVESTIGATE = 3

    # Resolve counters file path (co-located with transaction file)
    _inv_counters_path = None
    if tx_file:
        _inv_counters_path = _hook_counters_path(tx_file, suffix)

    def _read_inv_counters():
        if not _inv_counters_path or not _inv_counters_path.exists():
            return {}
        try:
            with open(_inv_counters_path) as _f:
                return json.load(_f)
        except Exception:
            return {}

    def _write_inv_counters(data):
        if not _inv_counters_path:
            return
        try:
            import tempfile

            _fd, _tmp = tempfile.mkstemp(dir=str(_inv_counters_path.parent))
            with os.fdopen(_fd, "w") as _tf:
                json.dump(data, _tf, indent=2)
            os.rename(_tmp, str(_inv_counters_path))
        except Exception:
            pass

    if _is_noetic_tool(tool_name):
        # Increment noetic counter in hook counters file
        _inv_c = _read_inv_counters()
        _inv_c["noetic_since_investigate"] = _inv_c.get("noetic_since_investigate", 0) + 1
        _write_inv_counters(_inv_c)
        return ("allow", f"Noetic tool during investigation phase: {tool_name}")
    if tool_name == "Bash" and is_safe_bash_command(tool_input):
        command = tool_input.get("command", "")
        # Block check-submit if insufficient noetic work since investigate
        if "check-submit" in command or "check " in command:
            _inv_c = _read_inv_counters()
            _inv_noetic = _inv_c.get("noetic_since_investigate", 0)
            if _inv_noetic < MIN_NOETIC_AFTER_INVESTIGATE:
                return (
                    "deny",
                    "Previous transaction ended with INVESTIGATE. "
                    "Show evidence of investigation (findings) or submit CHECK with proceed decision.",
                )
        # Increment noetic counter for safe bash (read-only investigation)
        _inv_c = _read_inv_counters()
        _inv_c["noetic_since_investigate"] = _inv_c.get("noetic_since_investigate", 0) + 1
        _write_inv_counters(_inv_c)
        return ("allow", "Safe Bash during investigation phase (read-only)")
    # ADVISORY MODE: Sentinel surfaces the investigate recommendation but lets the AI decide.
    # The AI sees the message and can choose to investigate more or proceed with awareness.
    # This is a measurement system, not a rules-based gate — the holistic judgment is the AI's.
    return (
        "allow",
        "ADVISORY: CHECK returned 'investigate'. Predictions in this domain may be ungrounded. Sentinel recommends noetic (read-only) work to gather grounding evidence before acting.",
    )


def _track_tool_usage(hook_input: dict, tool_name: str, tool_input: dict) -> None:
    """Track tool call counts and re-read advisory nudges.

    Counts PARENT tool calls only (subagent work counted via SubagentStop delegation).
    Nudge thresholds are informational — Claude decides when to POSTFLIGHT.
    Also sets re-read advisory when Read tool targets already-read file.
    """
    global _autonomy_nudge, _tool_call_count, _goalless_nudge
    try:
        _claude_sid = hook_input.get("session_id")
        # Only increment for sessions with active_work (parent sessions).
        # Subagent tool calls are counted from transcript by SubagentStop and
        # added to parent's delegated_tool_calls — no double-counting.
        _aw_check = Path.home() / ".empirica" / f"active_work_{_claude_sid}.json"
        if _claude_sid and _aw_check.exists():
            _count, _avg = _try_increment_tool_count(_claude_sid, tool_name, tool_input)
            _tool_call_count = _count
            _autonomy_nudge = _compute_nudge(_count, _avg)
            _goalless_nudge = _goalless_from_counted_tx()
    except Exception:
        pass  # Counter failure is non-fatal


def _set_file_relevance_nudge(tool_name: str, tool_input: dict | None, claude_session_id: str | None) -> None:
    """For Edit/Write/MultiEdit: surface artifacts that already mention the
    target file so the AI sees prior knowledge before overwriting.

    Advisory only. Never raises. Caps at ~50ms via per-table query limits.
    """
    global _file_relevance_nudge
    if tool_name not in ("Edit", "Write", "MultiEdit") or not tool_input:
        return
    fp = tool_input.get("file_path") or ""
    if not fp:
        return

    project_root = resolve_project_root(claude_session_id=claude_session_id)
    if not project_root:
        return

    # Ensure empirica package is importable (the main pipeline does this
    # later, but the file-relevance setter runs early in main()).
    try:
        package_path = find_empirica_package()
        if package_path and str(package_path) not in sys.path:
            sys.path.insert(0, str(package_path))
    except Exception:
        return

    try:
        from empirica.core.file_relevance import (  # type: ignore[import-not-found]
            format_relevance_nudge,
            get_file_relevant_artifacts,
        )
    except ImportError:
        return

    try:
        artifacts = get_file_relevant_artifacts(project_root, fp, limit=5)
        _file_relevance_nudge = format_relevance_nudge(artifacts)
    except Exception:
        # Never let an advisory nudge break the hook
        _file_relevance_nudge = ""


def _check_exemptions(hook_input: dict, tool_name: str) -> tuple | None:
    """Check for praxic tool exemptions: subagent, paused, sentinel disabled.

    Returns (decision, reason) if an exemption applies, or None to continue gating.
    """
    # Rule 3a: SUBAGENT EXEMPTION - subagents bypass gating (parent CHECK authorized spawn)
    claude_session_id = hook_input.get("session_id")
    if claude_session_id and _detect_subagent(claude_session_id):
        return ("allow", f"Subagent exemption: {tool_name} (no active_work for {claude_session_id[:8]})")

    # OFF-RECORD CHECK: If Empirica is paused, allow everything (cheapest check first)
    if is_empirica_paused():
        return ("allow", "Empirica paused (off-record)")

    # Check if sentinel looping is disabled (escape hatch)
    # Priority: file flag > env var (file is dynamically settable, env var requires restart)
    sentinel_flag = Path.home() / ".empirica" / "sentinel_enabled"
    if sentinel_flag.exists():
        flag_val = sentinel_flag.read_text().strip().lower()
        if flag_val == "false":
            return ("allow", "Sentinel disabled (file flag)")
    elif os.getenv("EMPIRICA_SENTINEL_LOOPING", "true").lower() == "false":
        return ("allow", "Sentinel disabled (env var)")

    return None


def _build_env_annotation() -> str:
    """Detect remote/container/CI environments and build annotation string."""
    env_context = detect_environment()
    if not (env_context["is_remote"] or env_context["is_container"] or env_context["is_ci"]):
        return ""
    env_type = "SSH" if env_context["is_remote"] else "container" if env_context["is_container"] else "CI"
    if env_context["is_trusted"]:
        return f" [REMOTE:{env_type}:trusted ({env_context['trust_source']})]"
    return (
        f" [REMOTE:{env_type}:UNTRUSTED — {env_context['trust_source']}. "
        f"Add '{env_context['hostname']}' to ~/.empirica/trusted_hosts to trust this host]"
    )


def _inside_an_empirica_project() -> bool:
    """Does the working directory sit inside a directory holding ``.empirica/project.yaml``?

    The home directory is never a project: it carries ``~/.empirica`` (the global store), so every
    directory beneath it would otherwise count as "in" one. The walk stops there.
    """
    try:
        home = Path.home().resolve()
        here = Path.cwd().resolve()
    except (OSError, RuntimeError):
        return False
    for d in (here, *here.parents):
        if d == home:
            return False
        if (d / ".empirica" / "project.yaml").is_file():
            return True
    return False


def _resolve_empirica_root(claude_session_id: str | None) -> Path | None:
    """Resolve .empirica root directory, setting up imports and CWD.

    Returns the empirica_root Path, or None (after responding allow + exit)
    if imports cannot be resolved.
    """
    # Setup imports - find empirica package if not already installed
    package_path = find_empirica_package()
    if package_path:
        sys.path.insert(0, str(package_path))

    # Prove empirica imports BEFORE anything else: the project root can resolve
    # through the plugin's own lib without it, and the failure then surfaced
    # later, somewhere else, or not at all.
    try:
        import empirica.config.path_resolver  # noqa: F401  # pyright: ignore[reportUnusedImport,reportMissingImports]
    except ImportError as e:
        _respond_unavailable(str(e), claude_session_id)
        sys.exit(0)
    _clear_unavailable_marker()

    # Resolve project root using priority chain (claude_session → transaction → instance → TTY → CWD)
    # This is critical for multi-project scenarios where CWD may be reset
    #
    # NOTE: Do NOT use CWD cross-check here. CWD is unreliable in hooks — Claude Code
    # may reset it after compaction or context shifts (see instance_isolation/KNOWN_ISSUES.md
    # Issue 11.10). The path_resolver's get_session_db_path() has its own CWD cross-check
    # gated behind EMPIRICA_CWD_RELIABLE for CLI commands where CWD IS reliable.
    project_root = resolve_project_root(claude_session_id=claude_session_id)
    if project_root:
        empirica_root = project_root / ".empirica"
        os.chdir(project_root)  # Set CWD to the correct project
        return empirica_root

    # Fallback to path_resolver if priority chain fails
    try:
        from empirica.config.path_resolver import get_empirica_root  # type: ignore[import-not-found]

        empirica_root = get_empirica_root()
        if empirica_root.exists():
            os.chdir(empirica_root.parent)
        return empirica_root
    except ImportError as e:
        _respond_unavailable(str(e), claude_session_id)
        sys.exit(0)
    except ValueError:
        # Outside a git repo, with no env root and no config: there is no project and
        # nothing to measure, so not gating is by design (David, 2026-10-03). Say so as
        # a decision. This used to reach the outer crash handler, where it read as
        # SENTINEL_CRASH and, under EMPIRICA_SENTINEL_FAIL_CLOSED, became a deny.
        #
        # Only when there really is no project. A directory that holds .empirica/project.yaml but
        # no git repo is a project whose root could not be resolved, and that stays a crash to report
        # (and a deny under fail-closed): the reviewer found it being waved through as "nothing to measure".
        if _inside_an_empirica_project():
            raise
        respond("allow", "Sentinel not applicable: no git repo and no empirica project here, nothing to measure")
        sys.exit(0)


_INSTANCE_SUFFIX: str | None = None


def _instance_suffix() -> str:
    """The instance suffix, resolved once per hook process.

    The environment it is derived from cannot change during one hook call, and resolving it costs ~60 ms on a
    seat without tmux (a tty/process walk), which five call sites each paid in turn.
    """
    global _INSTANCE_SUFFIX
    if _INSTANCE_SUFFIX is None:
        from empirica.utils.session_resolver import InstanceResolver as R

        _INSTANCE_SUFFIX = R.instance_suffix()
    return _INSTANCE_SUFFIX


def _peek_work_type(claude_session_id: str | None) -> None:
    """Load the open transaction's work_type into the module global BEFORE anything classifies a command.

    The global was assigned only inside _read_transaction_state, which the authorization pipeline reaches after
    the noetic firewall has run, so the firewall judged every Bash command with work_type None (the infra, config,
    debug and remote-ops expansions never applied there, and the 'set work_type=remote-ops' nudge fired on
    transactions that had set it). A read of one small file; any failure leaves the global as it was.
    """
    global _current_work_type
    try:
        tx = _locate_transaction_file(
            claude_session_id, _instance_suffix(), _resolve_empirica_session_id(claude_session_id)
        )
        if tx:
            with open(tx) as f:
                data = json.load(f)
            if data.get("status") == "open":
                _current_work_type = data.get("work_type") or None
            _tx_meta.update(transaction_id=data.get("transaction_id"), tx_status=data.get("status"))
    except Exception:
        pass


def _read_transaction_state(
    empirica_root: Path | None, claude_session_id: str | None, tool_name: str, tool_input: dict
) -> dict:
    """Read active transaction file and handle closed transactions.

    Returns dict with keys: current_transaction_id, tx_session_id, tx_file,
    suffix, _current_work_type, _current_domain, _current_criticality.

    If the transaction is closed, responds and exits directly (closed-tx short-circuit).
    """
    result = {
        "current_transaction_id": None,
        "tx_session_id": None,
        "tx_file": None,
        "suffix": "",
        "_current_work_type": None,
        "_current_domain": None,
        "_current_criticality": None,
    }

    if not empirica_root:
        return result

    suffix = _instance_suffix()
    result["suffix"] = suffix
    empirica_session_id = _resolve_empirica_session_id(claude_session_id)
    tx_file = _find_transaction_file(empirica_root, suffix, empirica_session_id)
    result["tx_file"] = str(tx_file) if tx_file else None

    if not tx_file:
        return result

    try:
        with open(tx_file) as f:
            tx_data = json.load(f)

        # CLOSED TRANSACTION CHECK: Closed transactions persist as project anchors.
        # POSTFLIGHT sets status="closed" but does NOT delete the file.
        # This allows post-compact to resolve the correct project even after
        # the loop closes. The file is overwritten by the next PREFLIGHT.
        # See: docs/architecture/instance_isolation/KNOWN_ISSUES.md
        tx_candidate_session = tx_data.get("session_id")
        _tx_closed = tx_data.get("status") != "open"

        # Only use open transactions for gating; closed ones are just project anchors
        if not _tx_closed:
            result["current_transaction_id"] = tx_data.get("transaction_id")
            result["tx_session_id"] = tx_candidate_session
            # Extract work_type, domain, criticality for domain-aware gating
            result["_current_work_type"] = tx_data.get("work_type")
            result["_current_domain"] = tx_data.get("domain")
            result["_current_criticality"] = tx_data.get("criticality")
            # Set module-level work_type for is_safe_bash_command() expansion
            global _current_work_type, _worktype_nudge, _worktype_nudged
            _current_work_type = result["_current_work_type"]
            # Nudge once if PREFLIGHT omitted work_type
            if not result["_current_work_type"] and not _worktype_nudged:
                _worktype_nudged = True
                _worktype_nudge = (
                    "WORK-TYPE: No work_type set in PREFLIGHT. Consider setting "
                    "work_type (code|infra|research|docs|debug|config|release|remote-ops) "
                    "for better calibration — evidence weights scale by work type."
                )
        else:
            # CLOSED TRANSACTION SHORT-CIRCUIT: Don't fall through to
            # stale session fallback which produces confusing errors
            # like "No valid CHECK found" when the real issue is
            # "loop closed, run new PREFLIGHT".
            _handle_closed_transaction(tool_name, tool_input)
    except Exception:
        pass

    return result


def _handle_closed_transaction(tool_name: str, tool_input: dict) -> None:
    """Handle tool calls against a closed transaction. Responds and exits.

    Allow noetic tools (Read, Grep, Glob, etc.) and safe Bash
    to pass — only block praxic actions.
    """
    if tool_name == "Bash":
        if is_safe_bash_command(tool_input):
            respond("allow", "Safe Bash (transaction closed, artifact lifecycle)")
            sys.exit(0)
        command = tool_input.get("command", "")
        if is_transition_command(command):
            respond("allow", "Transition command (starting new cycle)")
            sys.exit(0)
        # Empirica workflow commands — the SAME rescue the sibling loop-closed
        # branch has had all along. This handler is a second implementation of
        # one policy and it drifted: the other branch rescues via
        # is_safe_empirica_statement, this one did not, so in the states routed
        # HERE `empirica preflight-submit payload.json` — the exact form the
        # CLI's own error hint recommends — was denied with "Run new PREFLIGHT",
        # a gate refusing the only command that could satisfy it. Reported from
        # a win32 install (issues.md #2): bare stdin form accepted, file-arg
        # form rejected, three failed attempts to open a loop.
        if is_safe_empirica_statement(command):
            respond("allow", "Empirica command (transaction closed, artifact lifecycle / loop-opening)")
            sys.exit(0)
    elif _is_noetic_tool(tool_name):
        respond("allow", "Noetic tool (transaction closed)")
        sys.exit(0)
    # Praxic tool with closed transaction → discipline mode's answer, else the correct error message
    answer = _discipline_answer(tool_name, tool_input)
    if answer is not None:
        respond(*answer)
        sys.exit(0)
    respond("deny", _closed_loop_message(tool_name, tool_input))
    sys.exit(0)


def _resolve_session(tx_session_id: str | None, claude_session_id: str | None, env_annotation: str) -> str | None:
    """Resolve empirica session_id from transaction, active_work, or TTY fallback.

    Returns session_id, or None after responding with a warning and exiting.
    """
    # Priority 0: transaction file (authoritative during transaction)
    session_id = tx_session_id

    if not session_id and claude_session_id:
        # Priority 1: active_work file (updated by PREFLIGHT, project-switch)
        try:
            active_work_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
            if active_work_file.exists():
                with open(active_work_file) as f:
                    work_data = json.load(f)
                session_id = work_data.get("empirica_session_id")
        except Exception:
            pass

    if not session_id:
        # Priority 2+: TTY session, generic active_work.json, project fallback
        # Uses canonical resolver which has the full fallback chain
        try:
            from empirica.utils.session_resolver import InstanceResolver as R

            session_id = R.session_id(claude_session_id)
        except Exception:
            pass

    if not session_id:
        # Name the canonical practice in the suggested command, not a generic
        # 'claude-code' the user would then have to correct by hand.
        try:
            from empirica.utils.session_resolver import InstanceResolver as R

            hint_ai_id = R.ai_id() or "claude-code"
        except Exception:
            hint_ai_id = "claude-code"
        respond(
            "allow",
            f"WARNING: No session found. Run: empirica session-create --ai-id {hint_ai_id} && empirica preflight-submit -{env_annotation}",
        )
        sys.exit(0)

    return session_id


def _lookup_preflight(cursor, session_id: str, current_transaction_id: str | None):
    """Query DB for the latest PREFLIGHT record.

    Returns the preflight row (know, uncertainty, timestamp, project_id)
    or None if no PREFLIGHT found.
    """
    if current_transaction_id:
        cursor.execute(
            """
            SELECT know, uncertainty, timestamp, project_id FROM reflexes
            WHERE session_id = ? AND phase = 'PREFLIGHT' AND transaction_id = ?
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id, current_transaction_id),
        )
    else:
        cursor.execute(
            """
            SELECT know, uncertainty, timestamp, project_id FROM reflexes
            WHERE session_id = ? AND phase = 'PREFLIGHT'
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id,),
        )
    return cursor.fetchone()


def _check_auto_proceed(
    raw_know: float,
    raw_unc: float,
    db,
    tx_file,
    _current_domain: str | None,
    _current_criticality: str | None,
    env_annotation: str,
) -> tuple | None:
    """Check if PREFLIGHT vectors pass the auto-proceed threshold.

    Returns (decision, reason) if auto-proceed applies, or None to continue.
    Also returns the computed thresholds for use by CHECK evaluation.
    """
    _dyn_know, _dyn_unc = _get_dynamic_thresholds(db)
    _domain_unc = _get_domain_scaled_thresholds(
        _dyn_unc,
        _current_domain,
        _current_criticality,
        project_path=str(Path(tx_file).parent.parent) if tx_file else None,
        work_type=_current_work_type or None,
    )
    if raw_know >= _dyn_know and raw_unc <= _domain_unc:
        _domain_info = ""
        if _current_domain or _current_criticality:
            _domain_info = f" [{_current_domain or 'default'}/{_current_criticality or 'medium'}]"
        return (
            "allow",
            f"PREFLIGHT confidence sufficient - proceeding (threshold: U<={_domain_unc:.0%}{_domain_info}){env_annotation}",
        )
    return None


def _parse_check_time(check_timestamp) -> datetime | None:
    """The CHECK's time as a naive LOCAL datetime, or None when it cannot be read.

    The store writes an epoch float. An ISO string is accepted too; an offset (including Z) is honoured and converted to
    local time, where this used to strip it and read UTC as local, misplacing the CHECK by the machine's UTC offset.
    """
    try:
        if isinstance(check_timestamp, bool):
            return None
        if isinstance(check_timestamp, (int, float)) or (
            isinstance(check_timestamp, str) and check_timestamp.strip().replace(".", "", 1).isdigit()
        ):
            return datetime.fromtimestamp(float(check_timestamp))
        if isinstance(check_timestamp, str) and check_timestamp.strip():
            parsed = datetime.fromisoformat(check_timestamp.strip().replace("Z", "+00:00"))
            return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _check_expiry_and_compact(check_timestamp, empirica_root: Path | None) -> tuple | None:
    """Check optional CHECK expiry and compact invalidation.

    Returns (decision, reason) if CHECK is expired/invalidated, or None to continue.
    """
    # Each switch is independent. check_time used to be parsed only inside the expiry
    # branch, so COMPACT_INVALIDATION alone never saw it and never denied.
    expiry_on = os.getenv("EMPIRICA_SENTINEL_CHECK_EXPIRY", "false").lower() == "true"
    compact_on = os.getenv("EMPIRICA_SENTINEL_COMPACT_INVALIDATION", "false").lower() == "true"
    if not (expiry_on or compact_on):
        return None

    check_time = _parse_check_time(check_timestamp)
    if check_time is None:
        # An opted-in check that cannot read the CHECK's time must not quietly switch itself off:
        # that read as 'no expiry, no compaction' to anyone who turned the switches on. A fresh CHECK
        # rewrites the timestamp, so the denial heals itself.
        return ("deny", "CHECK timestamp unreadable. Run CHECK again to refresh it.")

    if expiry_on:
        age_minutes = (datetime.now() - check_time).total_seconds() / 60
        if age_minutes > MAX_CHECK_AGE_MINUTES:
            return ("deny", f"CHECK expired ({age_minutes:.0f}min). Refresh epistemic state.")

    if compact_on:
        if empirica_root:
            last_compact = get_last_compact_timestamp(empirica_root.parent)
            if last_compact and last_compact > check_time:
                return ("deny", "Context compacted. Recalibrate with fresh CHECK.")

    return None


def _assessed(value, default):
    """`default` only when the vector is missing (None). `value or default` also replaced a real 0.0, which is falsy."""
    return default if value is None else value


def _is_assessed(value) -> bool:
    """A number the practitioner reported. None (NULL in the store), text and booleans are not an assessment."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _evaluate_check_threshold(know, uncertainty, db, env_annotation: str) -> tuple:
    """Evaluate CHECK vectors against dynamic thresholds.

    Returns (decision, reason) — always produces a final decision.
    """
    # A CHECK supplies 7 of the 13 vectors and the store keeps the rest NULL (1.14.16). `know or 0` / `uncertainty or 1` turned a
    # NULL into a reported number ("U=100%") and, because 0.0 is falsy, a real 0.0 uncertainty into 1.0. Say what was not assessed.
    # A below-threshold CHECK stays advisory below; one that assessed nothing to be advisory about is not certified: check-submit computes
    # `investigate` for it, and a gate's floor for what was not assessed is deny, not allow (ecodex, prop_h2ofrznefjcjpj3b3b44rgrizm).
    if not _is_assessed(know) or not _is_assessed(uncertainty):
        missing = " and ".join(
            name for name, value in (("know", know), ("uncertainty", uncertainty)) if not _is_assessed(value)
        )
        return (
            "deny",
            f"CHECK did not assess {missing}, so it certifies nothing and the threshold was not evaluated. "
            f"Resubmit with `empirica check-submit` supplying know and uncertainty.{env_annotation}",
        )
    raw_check_know = know
    raw_check_unc = uncertainty
    _dyn_know, _dyn_unc = _get_dynamic_thresholds(db)

    if raw_check_know >= _dyn_know and raw_check_unc <= _dyn_unc:
        return ("allow", f"CHECK passed - proceeding (threshold: K>={_dyn_know:.0%} U<={_dyn_unc:.0%}){env_annotation}")
    # ADVISORY MODE: Surface the gap but let the AI proceed with awareness.
    return (
        "allow",
        f"ADVISORY: Prediction groundedness below threshold (K={raw_check_know:.0%} vs {_dyn_know:.0%}, U={raw_check_unc:.0%} vs {_dyn_unc:.0%}). Consider gathering more grounding evidence.{env_annotation}",
    )


def _run_authorization_pipeline(hook_input: dict, tool_name: str, tool_input: dict) -> tuple[str, str]:
    """Run the full authorization pipeline: session resolution, DB lookup,
    PREFLIGHT/CHECK validation, auto-proceed, investigate handling, expiry.

    Returns (decision, message) tuple for respond(). db is closed internally.
    """
    env_annotation = _build_env_annotation()
    claude_session_id = hook_input.get("session_id")

    empirica_root = _resolve_empirica_root(claude_session_id)
    tx_state = _read_transaction_state(empirica_root, claude_session_id, tool_name, tool_input)
    current_transaction_id = tx_state["current_transaction_id"]
    suffix = tx_state["suffix"]
    tx_file = tx_state["tx_file"]

    session_id = _resolve_session(tx_state["tx_session_id"], claude_session_id, env_annotation)
    if not session_id:
        return ("allow", "No session resolved — sentinel inactive")

    from empirica.data.session_database import SessionDatabase  # type: ignore[import-not-found]

    db = SessionDatabase()
    if db.conn is None:
        return ("allow", "No database connection — sentinel inactive")
    cursor = db.conn.cursor()

    try:
        # Optional: Bootstrap requirement
        if os.getenv("EMPIRICA_SENTINEL_REQUIRE_BOOTSTRAP", "false").lower() == "true":
            cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
            row = cursor.fetchone()
            if not row or not row[0]:
                return ("deny", f"No bootstrap for {session_id[:8]}. Run: empirica project-bootstrap")

        # PREFLIGHT check (authentication gate)
        preflight_row = _lookup_preflight(cursor, session_id, current_transaction_id)
        if not preflight_row:
            return _handle_no_preflight(tool_name, tool_input, session_id, env_annotation)

        preflight_know, preflight_uncertainty, preflight_timestamp, preflight_project_id = preflight_row

        # Sequential pre-CHECK validations
        for check in (
            _check_project_context(cursor, db, session_id, preflight_project_id),
            _check_postflight_loop_closed(
                cursor, session_id, current_transaction_id, preflight_timestamp, tool_name, tool_input
            ),
            _check_prior_investigate(
                cursor, session_id, current_transaction_id, preflight_timestamp, tool_name, tool_input
            ),
            _check_auto_proceed(
                _assessed(preflight_know, 0.0),
                _assessed(preflight_uncertainty, 1.0),
                db,
                tx_file,
                tx_state["_current_domain"],
                tx_state["_current_criticality"],
                env_annotation,
            ),
        ):
            if check:
                return check

        # CHECK validation: returns None (silent pass), len-2 tuple (deny), or len-4 tuple (success)
        check_result = _validate_check_record(
            cursor, session_id, current_transaction_id, preflight_timestamp, tool_input, tool_name
        )
        if check_result is None:
            return ("allow", "")
        if len(check_result) == 2:
            return (check_result[0], check_result[1])
        know, uncertainty, decision, check_timestamp = check_result

        investigate_result = _handle_investigate_continuation(decision, tool_name, tool_input, suffix, tx_file, db)
        if investigate_result:
            return investigate_result

        expiry_result = _check_expiry_and_compact(check_timestamp, empirica_root)
        if expiry_result:
            return expiry_result

        return _evaluate_check_threshold(know, uncertainty, db, env_annotation)
    finally:
        db.close()


def _proportionality_state_path(session_id: str) -> Path:
    """Mirror tool-router.py's path computation. The pair must agree on
    the same key per session for the budget to function."""
    safe_sid = "".join(c if c.isalnum() or c in "-_" else "_" for c in (session_id or "no-sid"))
    return Path.home() / ".empirica" / "state" / f"proportionality_{safe_sid}.json"


def _check_proportionality_budget(hook_input: dict, tool_name: str) -> str | None:
    """Tx-AG: enforce investigation-proportionality budget.

    tool-router.py arms the budget when the proportionality block fires
    on a hypothesis-bearing prompt. This function increments a counter
    on each Read/Grep/Glob and returns a deny reason once the limit is
    exceeded — turning a soft context-injection block into a runtime
    constraint the model can't ignore.

    Returns None to allow (default), a string reason to deny.

    Fail-quiet: any IO/JSON/path error returns None — we never block on
    our own state plumbing.
    """
    if tool_name not in ("Read", "Grep", "Glob"):
        return None
    session_id = hook_input.get("session_id", "")
    if not session_id:
        return None
    path = _proportionality_state_path(session_id)
    try:
        if not path.exists():
            return None
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None

    # A state file that is not a dict of numbers is not a budget: clear it and allow, so one
    # corrupt file does not raise (and fail the hook open) on every Read/Grep/Glob.
    try:
        armed_at = float(data.get("armed_at", 0))
        count = int(data.get("tool_count", 0)) + 1
        limit = int(data.get("limit", 5))
    except (AttributeError, TypeError, ValueError):
        try:
            path.unlink()
        except OSError:
            pass
        return None

    # Stale armings shouldn't block forever. 1h timeout matches the
    # implicit "this turn" framing — if the model hasn't acted on the
    # block within an hour, the conversational context is gone.
    if time.time() - armed_at > 3600:
        try:
            path.unlink()
        except OSError:
            pass
        return None

    data["tool_count"] = count
    try:
        path.write_text(json.dumps(data))
    except OSError:
        pass

    if count > limit:
        return (
            f"Investigation-proportionality budget exceeded "
            f"({count} read/grep/glob calls since the hypothesis-bearing prompt; "
            f"limit={limit}). The user gave you a hypothesis to test. "
            f"Your next action MUST be: (1) state the hypothesis explicitly "
            f'in your reply ("Hypothesis: ..."), (2) run a single '
            f"bash/grep/read that confirms or disconfirms it. "
            f"Survey-mode is blocked until the next user prompt resets "
            f"the budget. If you genuinely need to map this subsystem first, "
            f"answer the user with the hypothesis-test result and ask them "
            f"whether to expand."
        )
    return None


def main():
    try:
        hook_input = json.loads(sys.stdin.read() or "{}")
    except Exception:
        hook_input = {}

    tool_name = hook_input.get("tool_name", "unknown")
    tool_input = hook_input.get("tool_input", {})
    global _record_input, _decision_rule
    _record_input = hook_input

    # Option 2 — namespace-aggregation defense (codex/ecodex): normalize a bare
    # `mcp__cortex` namespace (op carried in tool_input) to the full
    # `mcp__cortex__<op>` at this single entry point, so every downstream
    # classification works regardless of how the harness dispatches.
    tool_name = _normalize_aggregated_cortex_tool(tool_name, tool_input)

    global _hook_claude_session_id
    _hook_claude_session_id = hook_input.get("session_id")

    # The transaction's work_type before ANY classification: the recovery exemption below, the firewall and the
    # remote-ops nudge all classify Bash commands, and each depends on it.
    _peek_work_type(hook_input.get("session_id"))

    _track_tool_usage(hook_input, tool_name, tool_input)
    _set_file_relevance_nudge(tool_name, tool_input, hook_input.get("session_id"))

    # Release-path invariant (universal pre-gate): recovery + measurement actions
    # are ALWAYS-OPEN, evaluated BEFORE every other gate. No gate — rush-guard,
    # proportionality, stale-detection, transaction-enforcer, or any future one —
    # may block the action that clears it (check/postflight to release the
    # measurement gates, *-log/note to satisfy "investigate and log first",
    # doctor/setup-claude-code to self-heal a stale box, sentinel pause/resume to
    # override). One chokepoint → parity-by-construction, not per-gate discipline.
    if _is_recovery_or_measurement_action(tool_name, tool_input):
        _decision_rule = "release-path"
        respond("allow", "Release-path exemption: recovery/measurement action (always-open)")
        sys.exit(0)

    # Tx-AG: investigation-proportionality budget enforcement. When
    # tool-router.py armed the budget on a hypothesis-bearing prompt,
    # deny Read/Grep/Glob once the limit is exceeded. Soft text blocks
    # were empirically insufficient (model ignored them); this is the
    # runtime constraint that makes the discipline real.
    proportionality_deny = _check_proportionality_budget(hook_input, tool_name)
    if proportionality_deny:
        _decision_rule = "proportionality"
        respond("deny", proportionality_deny)
        sys.exit(0)

    # Noetic firewall: whitelist-based access control
    noetic_result = _noetic_firewall_check(tool_name, tool_input, hook_input)
    if noetic_result:
        _decision_rule = "noetic-firewall"
        respond("allow", noetic_result[1])
        sys.exit(0)

    # Exemptions: subagent, paused, sentinel disabled
    exemption = _check_exemptions(hook_input, tool_name)
    if exemption:
        _decision_rule = "exemption"
        respond(exemption[0], exemption[1])
        sys.exit(0)

    # Everything else requires CHECK authorization via the pipeline
    _decision_rule = "pipeline"
    decision, message = _run_authorization_pipeline(hook_input, tool_name, tool_input)
    respond(decision, message)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Crash recovery: the outermost catch handles transient errors (DB
        # lock, import race, path resolution bug) so a sentinel crash doesn't
        # strand every tool invocation. Default behavior is fail-OPEN — allow
        # the action but emit SENTINEL_CRASH on stderr so failures are
        # visible without blocking work.
        #
        # Tx-AJ: opt-in fail-CLOSED mode for hardened deployments.
        # Set EMPIRICA_SENTINEL_FAIL_CLOSED=1 (or "true"/"yes") to flip the
        # default — sentinel crashes will then DENY the action with a reason,
        # producing a hard error the user can investigate. Suitable for
        # production agentic frameworks where a silent fail-open is a worse
        # failure mode than a noisy block. Default unchanged for dev.
        import os as _os
        import sys as _sys

        _sys.stderr.write(f"SENTINEL_CRASH: {type(e).__name__}: {e}\n")
        _decision_rule = "crash"
        fail_closed = _os.environ.get("EMPIRICA_SENTINEL_FAIL_CLOSED", "").strip().lower() in {"1", "true", "yes"}
        if fail_closed:
            respond(
                "deny",
                f"Sentinel internal error (fail-closed mode): {type(e).__name__}: {e}. "
                "Investigate via SENTINEL_CRASH stderr; unset "
                "EMPIRICA_SENTINEL_FAIL_CLOSED to revert to fail-open default.",
            )
            _sys.exit(2)
        respond("allow", f"Sentinel error (fail-open): {type(e).__name__}: {e}")
        _sys.exit(0)
