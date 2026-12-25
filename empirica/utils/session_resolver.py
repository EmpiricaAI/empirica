"""
Session ID Resolver - Resolve session aliases to UUIDs

Supports magic aliases for easy session resumption:
- "latest", "last", or "auto" - Most recent session
- "latest:active" - Most recent active session (not ended)
- "latest:<ai_id>" - Most recent session for specific AI
- "latest:active:<ai_id>" - Most recent active session for specific AI

Also provides TTY-based session isolation for multi-instance support:
- get_tty_key() - Get TTY-based key for current terminal
- get_tty_session() - Read Claude session mapping from TTY-keyed file
- write_tty_session() - Write Claude session mapping (called by hooks)

Examples:
    resolve_session_id("latest")
    resolve_session_id("latest:active")
    resolve_session_id("latest:claude-code")
    resolve_session_id("latest:active:claude-code")
    resolve_session_id("88dbf132")  # Partial UUID still works
"""

import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# =============================================================================
# InstanceResolver — Unified API for project/session/transaction resolution
#
# This class groups all resolution functions into a single importable API.
# Hooks, CLI commands, sentinel, and statusline should all use this class.
#
# For backward compatibility, all methods are also available as module-level
# functions (the originals). The class delegates to them — no logic is
# duplicated.
#
# Usage:
#     from empirica.utils.session_resolver import InstanceResolver
#     resolver = InstanceResolver()
#     project_path = resolver.project_path()
#     session_id = resolver.session_id(claude_session_id="...")
#     suffix = resolver.instance_suffix()
# =============================================================================


class InvalidSessionIdError(ValueError):
    """The caller passed a session id that does not resolve.

    A ValueError SUBCLASS on purpose: every existing `except ValueError` around
    session resolution keeps working unchanged.

    It exists so the CLI error handler can tell *bad input* from *a defect*.
    Auto-capture files every CLI failure as a HIGH-severity issue, which is right
    for a crash and wrong for the CLI correctly rejecting a typo — those pile up in
    the tracker and block the release gate. The test suite proved it: a contract
    test deliberately passes `nonexistent-session-id` to check error formatting,
    and every run wrote 8 high-severity issues into the live project.
    """


class InstanceResolver:
    """Unified context resolution for all Empirica components.

    Groups instance, project, session, and transaction resolution into a
    single class. Every method delegates to the canonical module-level
    function — this class is organizational, not a reimplementation.

    Designed to be the single import for hooks and CLI:
        from empirica.utils.session_resolver import InstanceResolver
    """

    # --- Instance Identity ---

    @staticmethod
    def instance_id() -> "str | None":
        """Get current instance ID (TMUX_PANE, WINDOWID, TTY, etc.)."""
        return get_instance_id()

    @staticmethod
    def instance_suffix() -> str:
        """Get sanitized filename suffix for this instance.
        e.g. '_tmux_0', '_x11_78940210', or '' if no instance.
        """
        return _get_instance_suffix()

    # --- Project Resolution ---

    @staticmethod
    def project_path(claude_session_id: str | None = None) -> "str | None":
        """Resolve the active project path.

        Priority: instance_projects > active_work_{uuid} > active_work.json
        Returns None (not CWD) if unresolvable.
        """
        return get_active_project_path(claude_session_id)

    # --- Session Resolution ---

    @staticmethod
    def session_id(claude_session_id: str | None = None) -> "str | None":
        """Resolve the active Empirica session ID.

        Priority: transaction > active_work_{uuid} > instance_projects >
                  tty_session > active_work.json > DB fallback
        """
        return get_active_empirica_session_id(claude_session_id)

    @staticmethod
    def resolve_session(session_id_or_alias: str, ai_id: str | None = None) -> str:
        """Resolve a partial session ID, alias, or 'latest' to full UUID."""
        return resolve_session_id(session_id_or_alias, ai_id)

    @staticmethod
    def latest_session_id(ai_id: str | None = None, active_only: bool = False) -> "str | None":
        """Get the most recent session ID, optionally filtered by ai_id."""
        return get_latest_session_id(ai_id, active_only)

    # --- Context ---

    @staticmethod
    def context(claude_session_id: str | None = None) -> dict:
        """Get the full active context (project_path, session_id, instance_id, etc.)."""
        return get_active_context(claude_session_id)

    @staticmethod
    def engagement(claude_session_id: str | None = None) -> "str | None":
        """Get the active engagement ID."""
        return get_active_engagement(claude_session_id)

    # --- Transaction Lifecycle ---

    @staticmethod
    def transaction_id(claude_session_id: str | None = None) -> "str | None":
        """Read just the active transaction ID."""
        return read_active_transaction(claude_session_id)

    @staticmethod
    def transaction_read(claude_session_id: str | None = None) -> "dict | None":
        """Read the full active transaction state from filesystem."""
        return read_active_transaction_full(claude_session_id)

    @staticmethod
    def transaction_write(
        transaction_id: str,
        session_id: str | None = None,
        preflight_timestamp: float | None = None,
        status: str = "open",
        project_path: str | None = None,
        claude_session_id: str | None = None,
    ) -> None:
        """Write (create or update) the active transaction file."""
        write_active_transaction(
            transaction_id=transaction_id,
            session_id=session_id,
            preflight_timestamp=preflight_timestamp,
            status=status,
            project_path=project_path,
            claude_session_id=claude_session_id,
        )

    @staticmethod
    def transaction_clear(claude_session_id: str | None = None) -> None:
        """Delete the active transaction file."""
        clear_active_transaction(claude_session_id)

    @staticmethod
    def transaction_increment(claude_session_id: str | None = None) -> "dict | None":
        """Increment the tool call counter in the active transaction."""
        return increment_transaction_tool_count(claude_session_id)

    # --- Hook Counters (separate from transaction lifecycle) ---

    @staticmethod
    def counters_read(claude_session_id: str | None = None) -> "dict | None":
        """Read the hook counters file."""
        return read_hook_counters(claude_session_id)

    @staticmethod
    def counters_write(data: dict, claude_session_id: str | None = None) -> bool:
        """Atomically write the hook counters file."""
        return write_hook_counters(data, claude_session_id)

    @staticmethod
    def counters_clear(claude_session_id: str | None = None) -> None:
        """Delete the hook counters file."""
        clear_hook_counters(claude_session_id)

    # --- TTY Session ---

    @staticmethod
    def tty_key() -> "str | None":
        """Get the TTY device key for this terminal."""
        return get_tty_key()

    @staticmethod
    def tty_session(warn_if_stale: bool = True) -> "dict | None":
        """Read the TTY session file for this terminal."""
        return get_tty_session(warn_if_stale=warn_if_stale)

    @staticmethod
    def tty_write(
        claude_session_id: str | None = None, empirica_session_id: str | None = None, project_path: str | None = None
    ) -> bool:
        """Write session mapping to TTY + instance_projects files."""
        return write_tty_session(
            claude_session_id=claude_session_id,
            empirica_session_id=empirica_session_id,
            project_path=project_path,
        )

    # --- Project Helpers ---

    @staticmethod
    def project_id_from_db(project_path) -> "str | None":
        """Get project_id from a project's local sessions.db."""
        return _get_project_id_from_local_db(project_path)

    @staticmethod
    def ai_id(
        claude_session_id: str | None = None,
        project_path: "str | Path | None" = None,
    ) -> "str | None":
        """Resolve the canonical ai_id.

        Strict-canonical convention: the AI is identified by its home
        project's basename — **prefix KEPT**. `empirica-cortex` stays
        `empirica-cortex`, not `cortex`. Short aliases (`cortex`,
        `mesh-support`) are a human-conversational layer that lives in
        skills + system prompt; code paths must use the full basename
        so cortex orchestration + ntfy event filtering stay consistent.

        Source-of-truth is `.empirica/project.yaml`'s `ai_id` field
        (written by setup-claude-code at project init). The basename
        fallback only fires when project.yaml is missing the field.

        ai_id is THE anchor for cross-machine portability. cwd is just
        working-context. See docs/architecture/AI_ID_AS_ANCHOR.md.

        Resolution chain:
          1. explicit project_path argument (skip resolver chain — used
             when caller already has the path, e.g. iterating cockpit
             instances each with their own project_path)
          2. otherwise resolve via get_active_project_path(claude_session_id)
          3. project.yaml `ai_id` field at that path
          4. basename(project_path) — exact, prefix kept
          5. None — caller falls back to tmux pane id or 'claude-code'

        Used by:
          - session-monitor-arm hook (Monitor grep-filter lookup)
          - TUI install path (handle_loop_enable --instance <ai_id>)
          - cortex_propose source_claude / target_claudes routing
          - cockpit per-instance ai_id rendering
          - project_init at provisioning time
        """
        from pathlib import Path

        resolved_path = str(project_path) if project_path is not None else get_active_project_path(claude_session_id)
        if not resolved_path:
            return None
        # Priority: explicit ai_id in project.yaml.
        # Cached on (mtime_ns, size): the cockpit resolves this per instance per
        # refresh, and re-parsing an unchanged file at 2 Hz was 79% of the TUI's
        # CPU. See empirica/utils/yaml_cache.py for the measurement.
        try:
            from empirica.utils.yaml_cache import load_project_yaml

            aid = load_project_yaml(resolved_path).get("ai_id")
            if aid:
                return str(aid)
        except Exception:
            pass
        # Fallback: exact basename, prefix kept.
        basename = Path(resolved_path).name
        return basename or None

    @staticmethod
    def resolve_workspace_project(identifier: str) -> "dict | None":
        """Resolve a project name/path/id via the workspace database."""
        return _resolve_via_workspace_db(identifier)

    # --- Cleanup ---

    @staticmethod
    def cleanup_stale_instances() -> int:
        """Remove orphaned instance_projects files (tmux only)."""
        return cleanup_stale_instance_projects()

    @staticmethod
    def cleanup_stale_files(current_claude_session_id: str | None = None) -> int:
        """Remove stale active_work, instance_projects, and active_session files."""
        return cleanup_stale_active_work_files(current_claude_session_id)

    # --- Mode Detection ---

    @staticmethod
    def is_headless() -> bool:
        """Check if running in headless/containerized mode."""
        return is_headless()


# =============================================================================
# Headless Mode Detection
# =============================================================================


def is_headless() -> bool:
    """Detect headless/containerized mode.

    Returns True when no terminal identity exists (no TMUX_PANE, WINDOWID,
    TTY, etc.). Can be forced via EMPIRICA_HEADLESS=true env var.

    In headless mode:
    - active_work.json is primary (no instance_projects)
    - Statusline is disabled
    - Single-instance assumption (no multi-pane isolation)
    """
    # Explicit override
    explicit = os.environ.get("EMPIRICA_HEADLESS", "").lower()
    if explicit in ("true", "1", "yes"):
        return True
    if explicit in ("false", "0", "no"):
        return False

    # Auto-detect: headless if get_instance_id() returns None
    return get_instance_id() is None


# =============================================================================
# TTY-based Session Isolation (Multi-Instance Support)
# =============================================================================


_PROC_ROOT = Path("/proc")
# parent pid -> (answer, when it was cached). The answer cannot change while the parent is the same, so within one hook run (milliseconds)
# every call after the first is free. It is NOT cached forever: a long-lived child (listener, MCP server) whose parent outlives its terminal
# would otherwise keep serving the old pts-N after the hangup, where a fresh walk returns None (the safe answer), and a reused pts number
# would be another instance's session key. A bounded lifetime keeps the saving and bounds that exposure.
_TTY_CACHE: dict[int, tuple[str | None, float]] = {}
_TTY_CACHE_TTL_S = 60.0
_tty_cache_now = time.monotonic  # module attribute so tests can move the clock


class _Unrecognised:
    """A device whose /proc number cannot be turned into the name ps prints: ask ps instead of guessing."""


_UNRECOGNISED = _Unrecognised()
_TTY_WALK_LEVELS = 5


def reset_tty_key_cache() -> None:
    """Forget every cached answer (tests, and any caller that knows its process tree just changed)."""
    _TTY_CACHE.clear()


def _decode_tty_nr(tty_nr: int) -> str | None | _Unrecognised:
    """The name `ps` prints for a Linux device number: `pts-N`, `ttyN`, `ttySN`; None for no tty; _UNRECOGNISED otherwise."""
    if tty_nr == 0:
        return None
    major = (tty_nr >> 8) & 0xFFF
    minor = (tty_nr & 0xFF) | ((tty_nr >> 12) & 0xFFF00)
    if 136 <= major <= 143:  # devpts: eight majors of 256 minors each
        return f"pts-{(major - 136) * 256 + minor}"
    if major == 4:
        return f"tty{minor}" if minor < 64 else f"ttyS{minor - 64}"
    return _UNRECOGNISED


def _proc_step(pid: int) -> tuple[str | None, int] | None:
    """(tty or None, ppid) from /proc/<pid>/stat, or None when /proc cannot answer for this pid (absent, unreadable, unknown device)."""
    try:
        data = (_PROC_ROOT / str(pid) / "stat").read_text()
        # comm (field 2) may hold spaces and parentheses, so split after the LAST ')': state ppid pgrp session tty_nr ...
        fields = data[data.rindex(")") + 2 :].split()
        ppid, tty = int(fields[1]), _decode_tty_nr(int(fields[4]))
    except (OSError, ValueError, IndexError):
        return None
    return None if isinstance(tty, _Unrecognised) else (tty, ppid)


def _ps_step(pid: int) -> tuple[str | None, int | None] | None:
    """(tty or None, ppid or None) from one `ps`, or None when ps could not answer. Timeouts and OS errors propagate."""
    result = subprocess.run(["ps", "-p", str(pid), "-o", "tty=,ppid="], capture_output=True, text=True, timeout=2)
    if result.returncode != 0:
        return None
    parts = result.stdout.strip().split()
    if not parts:
        return None
    tty = parts[0]
    # macOS ps returns '??' for no-TTY processes (not '?' like Linux)
    if tty and not tty.startswith("?"):
        return tty.replace("/", "-"), None
    try:
        return None, int(parts[1]) if len(parts) > 1 else None
    except ValueError:
        return None, None


def _walk_for_tty(pid: int) -> tuple[str | None, bool]:
    """Walk up from `pid`; returns (tty or None, whether the answer is definitive and may be cached).

    Definitive: a tty was found, or the chain really ends without one (pid 1 reached, or the level limit). Not definitive: a process
    could not be read or ps failed, which can be transient.
    """
    use_proc = _PROC_ROOT.is_dir()
    for _ in range(_TTY_WALK_LEVELS):
        if pid <= 1:
            return None, True
        step = _proc_step(pid) if use_proc else None
        if step is None:  # no /proc (macOS), or it cannot answer for this pid: ps is the source of truth
            step = _ps_step(pid)
            if step is None:
                return None, False
        tty, ppid = step
        if tty:
            return tty, True
        if ppid is None:
            return None, False
        pid = ppid
    return None, True


def get_tty_key() -> str | None:
    """Get a TTY-based key for session isolation. Returns None if no TTY.

    Walks up the process tree to find the controlling TTY. This handles
    cases where CLI commands run via bash (which may not have a TTY) but
    the grandparent Claude process does.

    Returns sanitized string like 'pts-2' or None if no TTY found.

    CRITICAL: No PPID fallback. If TTY detection fails, return None to signal
    that instance isolation cannot be guaranteed. Callers must handle None
    by failing safely rather than risking cross-instance bleed.

    The answer is cached per process for 60 s, keyed on the parent pid: it cannot change while the parent is the same, a reparented
    long-lived process (listener, MCP server) has a new key and walks again, and a transient failure is never cached. Before
    this, one session-init called it 74 times and each call spawned a `ps` per ancestor (measured: 74 calls = 3,077 ms). On
    Linux the walk reads /proc/<pid>/stat; anything it cannot name is asked of `ps`.
    """
    try:
        parent = os.getppid()
        now = _tty_cache_now()
        hit = _TTY_CACHE.get(parent)
        if hit is not None and now - hit[1] < _TTY_CACHE_TTL_S:
            return hit[0]
        tty, definitive = _walk_for_tty(parent)
        if definitive:
            _TTY_CACHE[parent] = (tty, now)
        else:
            _TTY_CACHE.pop(parent, None)
        return tty
    except Exception:
        return None  # No fallback - fail safely


def get_tty_session(warn_if_stale: bool = True) -> dict[str, Any] | None:
    """Read session mapping from TTY-keyed file.

    Returns dict with:
        - claude_session_id: Claude Code conversation UUID
        - empirica_session_id: Empirica session UUID
        - project_path: Project directory path
        - tty_key: The TTY key used
        - instance_id: TMUX pane instance identifier (e.g. 'tmux_3')
        - timestamp: When the mapping was written
        - pid: Process ID that wrote the session
        - ppid: Parent process ID

    Args:
        warn_if_stale: If True, logs warnings for potentially stale sessions

    Returns None if no TTY key available, no session file exists, or on read error.
    """
    tty_key = get_tty_key()
    if not tty_key:
        return None  # No TTY - cannot determine instance

    tty_sessions_dir = Path.home() / ".empirica" / "tty_sessions"
    session_file = tty_sessions_dir / f"{tty_key}.json"

    if not session_file.exists():
        return None

    try:
        with open(session_file) as f:
            session = json.load(f)

        # Validate and warn if stale
        if warn_if_stale:
            validation = validate_tty_session(session)
            for warning in validation.get("warnings", []):
                logger.warning(f"TTY session warning: {warning}")

            # If TTY device is gone, return None (session is invalid)
            if not validation.get("valid", True):
                logger.warning("TTY session is invalid, ignoring")
                return None

        return session
    except Exception as e:
        logger.debug(f"Failed to read TTY session file: {e}")
        return None


def write_tty_session(
    claude_session_id: str | None = None, empirica_session_id: str | None = None, project_path: str | None = None
) -> bool:
    """Write session mapping to TTY-keyed file for CLI commands to read.

    This bridges the gap between hooks (which receive claude_session_id) and
    CLI commands (which don't). Both run in the same TTY context.

    Can be called from:
    - Claude Code hooks (have claude_session_id, may have empirica_session_id)
    - CLI session-create (no claude_session_id, has empirica_session_id)

    CRITICAL: Returns False if no TTY available - does not use PPID fallback
    to avoid cross-instance bleed risk.

    Also writes an instance mapping file keyed by instance_id (if available).
    This enables hook context lookups where `tty` command fails but instance_id
    is available (via TMUX_PANE, WINDOWID, etc.).

    Args:
        claude_session_id: Claude Code conversation UUID (optional for CLI)
        empirica_session_id: Empirica session UUID (optional)
        project_path: Project directory path (optional)

    Returns:
        True if at least one session file was written (TTY or instance_projects),
        False if neither TTY nor instance_id is available.
    """
    from datetime import datetime

    tty_key = get_tty_key()
    # Use canonical get_instance_id() which supports tmux, X11, macOS Terminal, TTY
    instance_id = get_instance_id()

    wrote_something = False

    try:
        # Write instance_projects FIRST - works via Bash tool where tty fails
        # This is the PRIMARY mechanism for multi-instance isolation
        if instance_id and project_path:
            instance_dir = Path.home() / ".empirica" / "instance_projects"
            instance_dir.mkdir(parents=True, exist_ok=True)
            instance_file = instance_dir / f"{instance_id}.json"
            instance_data = {
                "project_path": project_path,
                "tty_key": tty_key,  # May be None if via Bash tool
                "claude_session_id": claude_session_id,  # Key for active_work lookup
                "empirica_session_id": empirica_session_id,
                "timestamp": datetime.now().isoformat(),
            }
            with open(instance_file, "w") as f:
                json.dump(instance_data, f, indent=2)
            logger.debug(f"Wrote instance mapping: {instance_file}")
            wrote_something = True

        # Write TTY session file if TTY is available (direct terminal context)
        if tty_key:
            tty_sessions_dir = Path.home() / ".empirica" / "tty_sessions"
            tty_sessions_dir.mkdir(parents=True, exist_ok=True)
            session_file = tty_sessions_dir / f"{tty_key}.json"

            data = {
                "claude_session_id": claude_session_id,
                "empirica_session_id": empirica_session_id,
                "project_path": project_path,
                "tty_key": tty_key,
                "instance_id": instance_id,  # Store for cross-reference
                "timestamp": datetime.now().isoformat(),
                "pid": os.getpid(),
                "ppid": os.getppid(),
            }

            with open(session_file, "w") as f:
                json.dump(data, f, indent=2)
            wrote_something = True

        if not wrote_something:
            logger.debug("No TTY or instance_id available - cannot write session files")
            return False

        return True
    except Exception as e:
        logger.debug(f"Failed to write session file: {e}")
        return False


def _in_pid_namespace() -> bool:
    """True inside Claude Code's Linux sandbox: bubblewrap with its own PID namespace, where pid 1 is bwrap. Only that
    sandbox, by name: a container or a host whose init is not systemd (tini, runit, s6) is not a reason to trust an
    inherited variable (1.17.23 second pass, round two)."""
    try:
        return Path("/proc/1/comm").read_text().strip() == "bwrap"
    except OSError:
        return False  # no /proc (macOS sandbox-exec keeps one PID space; descent works there)


def _descends_from(pid: str | None, max_depth: int = 40) -> bool:
    """True when this process is ``pid`` or one of its descendants (walking parents)."""
    try:
        target = int(pid or "")
    except ValueError:
        return False
    try:
        import psutil

        proc = psutil.Process(os.getpid())
        for _ in range(max_depth):
            if proc is None:
                return False
            if proc.pid == target:
                return True
            proc = proc.parent()
    except Exception:
        return False
    return False


def get_claude_session_id() -> str | None:
    """Get the Claude Code session ID for the current terminal.

    Convenience function that reads the TTY session file and returns
    just the claude_session_id.

    Returns:
        Claude Code conversation UUID or None if not available.
    """
    # Claude Code sets CLAUDE_CODE_SESSION_ID for every process in a conversation, and it is the same id hooks receive
    # as session_id. The TTY file is a fallback for shells outside that tree: it can be stale or hold a null id (0 of
    # 868 sessions on one seat recorded a practitioner, goal c492895d).
    env_id = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    # Only inside that conversation's process tree: a tmux server started from Claude Code's Bash tool passes the
    # variable to every later pane, which would then be attributed to the conversation forever (1.17.23 sweep).
    if env_id and (_descends_from(os.environ.get("CLAUDE_PID")) or _in_pid_namespace()):
        # Inside a PID-namespace sandbox (Claude Code's bwrap) the conversation's process is not visible, so descent
        # cannot be shown; the variable came from the sandbox's own launch (1.17.23 second pass).
        return env_id
    if env_id:
        logger.debug(
            "CLAUDE_CODE_SESSION_ID ignored: this process does not descend from CLAUDE_PID (an inherited value)"
        )
    session = get_tty_session()
    return session.get("claude_session_id") if session else None


def validate_tty_session(session: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate a TTY session for staleness and warn if issues detected.

    Checks:
    1. Process still exists (PID that wrote the session)
    2. TTY device still exists (if real TTY, not ppid-based)
    3. Timestamp not too old (default: 4 hours)

    Args:
        session: TTY session dict (if None, reads current TTY session)

    Returns:
        Dict with:
            - valid: bool - True if session appears valid
            - warnings: list[str] - Warning messages if any
            - session: dict - The session data (if valid)
    """
    result: dict[str, Any] = {"valid": True, "warnings": [], "session": None}

    if session is None:
        session = get_tty_session()

    if not session:
        result["valid"] = False
        result["warnings"].append("No TTY session file found")
        return result

    result["session"] = session

    # Note: We don't check if the original PID exists because the hook that writes
    # the TTY session file always exits immediately after writing. The PID check
    # would always warn for valid sessions. TTY device check is the meaningful validation.

    # Check 1: TTY device exists (for real TTYs)
    tty_key = session.get("tty_key", "")
    if tty_key.startswith("pts-"):
        tty_device = f"/dev/{tty_key.replace('-', '/')}"
        if not Path(tty_device).exists():
            result["valid"] = False
            result["warnings"].append(f"TTY device {tty_device} no longer exists - terminal closed?")

    # Note: No timestamp staleness check. The timestamp in the TTY session file
    # is the WRITE time (from session-init), not a last-active time — it's never
    # refreshed during a session's lifetime. A long-running active session
    # would falsely flag stale. TTY device presence (check 1 above) is the
    # authoritative signal: if /dev/pts/X exists, the terminal is alive.

    # Only mark invalid if TTY device is gone (terminal closed)
    # PID being gone is just a warning - project_path can still be valid
    # (e.g., project-switch updates the file after original process exits)
    if any("TTY device" in w and "no longer exists" in w for w in result["warnings"]):
        result["valid"] = False

    return result


# =============================================================================
# Session ID Resolution
# =============================================================================


def resolve_session_id(session_id_or_alias: str, ai_id: str | None = None) -> str:
    """
    Resolve session ID from alias or return original UUID.

    Args:
        session_id_or_alias: UUID (full or partial), "latest", "last", "auto", or compound alias
        ai_id: Optional AI identifier for scoped resolution (used as fallback filter)

    Returns:
        Resolved full UUID

    Raises:
        ValueError: If alias doesn't match any session

    Examples:
        >>> resolve_session_id("88dbf132-cc7c-4a4b-9b59-77df3b13dbd2")
        '88dbf132-cc7c-4a4b-9b59-77df3b13dbd2'

        >>> resolve_session_id("88dbf132")  # Partial UUID
        '88dbf132-cc7c-4a4b-9b59-77df3b13dbd2'

        >>> resolve_session_id("latest")
        '88dbf132-cc7c-4a4b-9b59-77df3b13dbd2'  # Most recent session

        >>> resolve_session_id("latest:active")
        'fc87adfc-...'  # Most recent active session

        >>> resolve_session_id("latest:claude-code")
        '20586d3b-...'  # Most recent claude-code session

        >>> resolve_session_id("latest:active:claude-code")
        '88dbf132-...'  # Most recent active claude-code session
    """
    # Guard against None input
    if not session_id_or_alias:
        raise ValueError("session_id is required (got None or empty)")

    # Check if it's an alias
    if not session_id_or_alias.startswith("latest") and session_id_or_alias not in ("last", "auto"):
        # Regular UUID (partial or full) - resolve via database
        return _resolve_partial_uuid(session_id_or_alias)

    # Parse alias
    alias = session_id_or_alias
    if alias in ("last", "auto"):
        alias = "latest"  # Normalize to "latest"

    parts = alias.split(":")

    # Extract filters from alias parts
    filters = {"active_only": False, "ai_id": None}

    for part in parts[1:]:  # Skip first part ("latest")
        if part == "active":
            filters["active_only"] = True
        else:
            # Assume it's an AI identifier
            filters["ai_id"] = part

    # Use provided ai_id as fallback if no AI specified in alias
    if not filters["ai_id"] and ai_id:
        filters["ai_id"] = ai_id
        logger.debug(f"Using provided ai_id as fallback filter: {ai_id}")

    # Query database
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()

        # Build query
        query = "SELECT session_id FROM sessions WHERE 1=1"
        params = []

        if filters["active_only"]:
            query += " AND end_time IS NULL"
            logger.debug("Filtering for active sessions only")

        if filters["ai_id"]:
            query += " AND ai_id = ?"
            params.append(filters["ai_id"])
            logger.debug(f"Filtering for ai_id: {filters['ai_id']}")

        # Multi-instance isolation: filter by instance_id
        current_instance_id = get_instance_id()
        if current_instance_id:
            # Match exact instance_id OR sessions without instance_id (legacy)
            query += " AND (instance_id = ? OR instance_id IS NULL)"
            params.append(current_instance_id)
            logger.debug(f"Filtering for instance_id: {current_instance_id}")

        query += " ORDER BY start_time DESC LIMIT 1"

        logger.debug(f"Executing query: {query} with params: {params}")

        cursor = db.conn.cursor()
        cursor.execute(query, params)
        result = cursor.fetchone()

        db.close()

        if result:
            resolved_id = result[0]
            logger.info(f"Resolved alias '{session_id_or_alias}' to session: {resolved_id[:8]}")
            return resolved_id
        else:
            error_msg = f"No session found for alias: {session_id_or_alias}"
            if filters["ai_id"]:
                error_msg += f" (ai_id: {filters['ai_id']})"
            if filters["active_only"]:
                error_msg += " (active only)"
            if current_instance_id:
                error_msg += f" (instance: {current_instance_id})"
            logger.warning(error_msg)
            raise ValueError(error_msg)

    except ImportError as e:
        logger.error(f"Failed to import SessionDatabase: {e}")
        raise ValueError(f"Cannot resolve session alias - database unavailable: {e}") from e


def within_one_edit(a: str, b: str) -> bool:
    """True when the two differ by exactly one insertion, deletion, or substitution.

    An exact edit check, deliberately, not a prefix/suffix heuristic. The first
    version of this compared an 8-char head against a 6-char tail. It passed on a
    SYNTHETIC example where the dropped character fell outside the tail window and
    FAILED on the real reported id, where the missing digit fell inside it.

    A near-miss detector tuned to a case other than the reported one reproduces the
    very defect it exists to fix: it inspects part of an identifier and is blind to
    differences in the rest.
    """
    if a == b:
        return False
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False

    if la == lb:  # substitution
        return sum(1 for x, y in zip(a, b) if x != y) == 1

    longer, shorter = (a, b) if la > lb else (b, a)
    i = j = skipped = 0
    while i < len(longer) and j < len(shorter):
        if longer[i] != shorter[j]:
            if skipped:
                return False
            skipped = 1
            i += 1
            continue
        i += 1
        j += 1
    return True


def _is_uuid_shaped(value: str) -> bool:
    """Parseable as a UUID.

    Used only to distinguish "typo" from "id this DB has not seen" — NEVER as a
    validity test on its own. Three live session_ids here are legitimately not
    UUIDs (`latest`, `investigation-cli-mapping`, a bare 8-char prefix), so
    rejecting on shape alone would refuse real sessions.
    """
    import uuid as _uuid

    try:
        _uuid.UUID(str(value))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def _lookup_session(session_id: str) -> tuple[bool, str | None]:
    """(exists, near_miss). Never raises — a diagnostic must not become the fault."""
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            cur = db.conn.cursor()
            cur.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
            if cur.fetchone():
                return True, None
            if len(session_id) < 12:
                return False, None
            rows = [
                r[0]
                for r in cur.execute("SELECT session_id FROM sessions WHERE session_id LIKE ?", (session_id[:8] + "%",))
            ]
            return False, next((c for c in rows if c and within_one_edit(str(c), session_id)), None)
        finally:
            db.close()
    except Exception as e:
        # Cannot verify -> do not block. An unreachable DB must not stop a
        # transaction the way a typo should.
        logger.debug(f"session existence check unavailable: {e}")
        return True, None


def _resolve_partial_uuid(partial_or_full_uuid: str) -> str:
    """
    Resolve partial UUID (8 chars) to full UUID, or validate full UUID.

    Args:
        partial_or_full_uuid: Partial (8+ chars) or full UUID string

    Returns:
        Full UUID

    Raises:
        ValueError: If UUID not found or ambiguous
    """
    # A hyphen used to be the ENTIRE test, and the safety was inverted: an 8-char
    # partial fell through to a real `LIKE` query that raises on a miss, while a
    # full-looking id was returned unchecked. Typing LESS of the id was the safe
    # move. The docstring above has always promised "or validate full UUID"; that
    # half was never implemented.
    #
    # Found by cortex after a hand-typed PREFLIGHT payload dropped one hex digit
    # mid-string. The bad id was returned ok, written to the transaction pointer
    # file BEFORE any DB touch, and every later POSTFLIGHT / log-artifacts in that
    # session resolved from the poisoned pointer. There is no upstream producer to
    # repair — practitioners re-type 36-char UUIDs and some fraction will be
    # wrong — so this check is the whole defense, not defense-in-depth.
    #
    # Raising here is CONSISTENCY, not a new restriction: the partial branch below
    # already raises ValueError on a miss, and every caller already handles it
    # (_resolve_and_validate_session turns it into `{"ok": false, ...}` + exit 1).
    if "-" in partial_or_full_uuid:
        existing, near = _lookup_session(partial_or_full_uuid)
        if existing:
            logger.debug(f"Full UUID provided: {partial_or_full_uuid}")
            return partial_or_full_uuid

        # Absent from THIS project's DB. Two very different cases, and collapsing
        # them would trade one bug for a worse one:
        #
        #   malformed, or one edit from a real row  -> a typo. Raise.
        #   well-formed and unlike anything stored  -> possibly a legitimate id
        #                                              from another project's DB.
        #                                              Warn, pass through.
        #
        # The reported corruption (`…3030ce39f1bb` -> `…3030ce9f1bb`) is caught by
        # BOTH tests: 35 chars is unparseable AND one edit from the stored row. A
        # valid 36-char id for a session this DB has never seen is not obviously
        # wrong, and refusing it would break cross-project resolution to fix a
        # typo — a hot-path regression is worse than the silent bug it prevents.
        malformed = not _is_uuid_shaped(partial_or_full_uuid)
        if near or malformed:
            msg = f"No session found matching: {partial_or_full_uuid!r} ({len(partial_or_full_uuid)} chars)"
            if near:
                msg += (
                    f" — but {near!r} ({len(near)} chars) differs by one character. "
                    "The session row is fine; the id you passed is not."
                )
            elif malformed:
                msg += " — not a well-formed UUID. Check for a dropped or extra character."
            raise InvalidSessionIdError(msg)

        logger.warning(
            f"session_id {partial_or_full_uuid!r} is well-formed but has no row in this project's DB — "
            "passing through. POSTFLIGHT will fail its precondition check if this is wrong."
        )
        return partial_or_full_uuid

    # Partial UUID - query database
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        cursor = db.conn.cursor()

        # Match beginning of session_id
        cursor.execute(
            "SELECT session_id FROM sessions WHERE session_id LIKE ? ORDER BY start_time DESC",
            (f"{partial_or_full_uuid}%",),
        )

        results = cursor.fetchall()
        db.close()

        if not results:
            raise InvalidSessionIdError(f"No session found matching: {partial_or_full_uuid}")

        if len(results) > 1:
            logger.warning(f"Multiple sessions match '{partial_or_full_uuid}' - using most recent")

        resolved = results[0][0]
        logger.debug(f"Resolved partial UUID '{partial_or_full_uuid}' to {resolved}")
        return resolved

    except ImportError as e:
        logger.error(f"Failed to import SessionDatabase: {e}")
        # Fallback: assume it's a full UUID if it's 36 chars
        if len(partial_or_full_uuid) == 36:
            logger.debug("Database unavailable, assuming full UUID")
            return partial_or_full_uuid
        raise ValueError(f"Cannot resolve partial UUID - database unavailable: {e}") from e


def get_latest_session_id(ai_id: str | None = None, active_only: bool = False) -> str:
    """
    Get the most recent session ID.

    Convenience function equivalent to resolve_session_id("latest:...").

    Args:
        ai_id: Optional AI identifier to filter by
        active_only: If True, only return active (not ended) sessions

    Returns:
        Most recent session UUID

    Raises:
        ValueError: If no session found

    Examples:
        >>> get_latest_session_id()
        '88dbf132-cc7c-4a4b-9b59-77df3b13dbd2'

        >>> get_latest_session_id(ai_id="claude-code")
        '20586d3b-...'

        >>> get_latest_session_id(ai_id="claude-code", active_only=True)
        '88dbf132-...'
    """
    # Build alias string
    alias_parts = ["latest"]

    if active_only:
        alias_parts.append("active")

    if ai_id:
        alias_parts.append(ai_id)

    alias = ":".join(alias_parts)

    return resolve_session_id(alias)


def is_session_alias(session_id_or_alias: str) -> bool:
    """
    Check if string is a session alias (not a UUID).

    Args:
        session_id_or_alias: String to check

    Returns:
        True if it's an alias, False if it's a UUID

    Examples:
        >>> is_session_alias("latest")
        True

        >>> is_session_alias("latest:active:claude-code")
        True

        >>> is_session_alias("88dbf132-cc7c-4a4b-9b59-77df3b13dbd2")
        False
    """
    return session_id_or_alias.startswith("latest") or session_id_or_alias in ("last", "auto")


def get_instance_id() -> str | None:
    """
    Get a unique instance identifier for multi-instance isolation.

    This allows multiple Claude instances to run simultaneously without
    session cross-talk. Each instance gets its own session namespace.

    Priority order:
    1. EMPIRICA_INSTANCE_ID env var (explicit override)
    2. TMUX_PANE (tmux terminal pane ID, e.g., "%0", "%1")
    3. TERM_SESSION_ID (macOS Terminal.app session ID)
    4. WINDOWID (X11 window ID)
    5. TTY device (e.g., pts-6 → term_pts_6) - persists across CLI calls
    6. None (fallback to legacy behavior - first match wins)

    Returns:
        Instance identifier string, or None for legacy behavior

    Examples:
        # In tmux pane %0
        >>> get_instance_id()
        'tmux_0'

        # With explicit env var
        >>> os.environ['EMPIRICA_INSTANCE_ID'] = 'my-instance'
        >>> get_instance_id()
        'my-instance'

        # Outside tmux, no special env
        >>> get_instance_id()
        None
    """
    import os

    # Priority 1: Explicit override (EMPIRICA or CLAUDE)
    # WARNING: This overrides TMUX_PANE. Only use in non-tmux environments (CI, containers).
    # Setting this globally (e.g. in .bashrc) while using tmux will collapse all panes
    # to one instance, breaking pane isolation.
    explicit_id = os.environ.get("EMPIRICA_INSTANCE_ID") or os.environ.get("CLAUDE_INSTANCE_ID")
    if explicit_id:
        tmux_pane = os.environ.get("TMUX_PANE")
        if tmux_pane:
            # Slot-shaped OR UUID-shaped IDs are both intentional, stable
            # override patterns → log at debug, not warning.
            #   - cockpit slot: `[a-z][a-z0-9_-]*` (lowercase alnum + dashes)
            #   - UUID (incl. UUIDv7): 8-4-4-4-12 hex. A codex/ecodex fork wires
            #     its thread_id (a UUIDv7, which STARTS WITH A DIGIT) into
            #     EMPIRICA_INSTANCE_ID so it becomes the practitioner_id keying
            #     per-practitioner calibration. That's deliberate, not a mistake.
            # Other shapes (set globally in .bashrc, contains %, ':', etc.) still
            # warn — they genuinely break per-pane isolation. The old guard only
            # accepted cockpit slots, so a UUIDv7 fell through to a misleading
            # "unset EMPIRICA_INSTANCE_ID" warning that, if followed, would sever
            # the ecodex practitioner_id → calibration mapping.
            import re as _re

            looks_intentional = bool(_re.fullmatch(r"[a-z][a-z0-9_-]*", explicit_id)) or _is_uuid_format(explicit_id)
            if looks_intentional:
                logger.debug(
                    f"EMPIRICA_INSTANCE_ID='{explicit_id}' overrides TMUX_PANE='{tmux_pane}' "
                    f"(cockpit-slot or UUID override — intentional)"
                )
            else:
                logger.warning(
                    f"EMPIRICA_INSTANCE_ID='{explicit_id}' overrides TMUX_PANE='{tmux_pane}'. "
                    f"This breaks per-pane isolation. Unset EMPIRICA_INSTANCE_ID if using tmux."
                )
        logger.debug(f"Using explicit instance_id: {explicit_id}")
        return explicit_id

    # Priorities 2-6: physical location (tmux / Terminal / X11 / TTY / none).
    # Shared with detect_current_location() so the two never drift — the only
    # difference is that get_instance_id honors the Priority-1 identity override
    # above, whereas detect_current_location resolves the LOCATION alone.
    return _resolve_physical_location()


def _resolve_physical_location() -> str | None:
    """Resolve the EPHEMERAL physical location of the current process — the
    terminal/pane it runs in — independent of any practitioner IDENTITY override.

    Priority: tmux pane → macOS Terminal session → X11 window → TTY device →
    None. This is the location half of instance resolution; the identity half
    (the ``EMPIRICA_INSTANCE_ID`` / ``CLAUDE_INSTANCE_ID`` override) is handled
    by :func:`get_instance_id`'s Priority 1. Kept as one shared helper so the
    two callers can't drift.
    """
    import os

    # tmux pane — tmux_{N} format (not tmux:%N) to match the file naming
    # convention (instance_projects/tmux_4.json, active_transaction_tmux_4.json).
    tmux_pane = os.environ.get("TMUX_PANE")
    if tmux_pane:
        return f"tmux_{tmux_pane.lstrip('%')}"
    # macOS Terminal.app session (truncate — the full id is very long).
    term_session = os.environ.get("TERM_SESSION_ID")
    if term_session:
        return f"term:{term_session[:16]}"
    # X11 window id.
    window_id = os.environ.get("WINDOWID")
    if window_id:
        return f"x11:{window_id}"
    # TTY device (persists across CLI invocations in the same terminal).
    tty_key = get_tty_key()
    if tty_key:
        return f"term_{tty_key}"
    # win32: nothing above exists — no TMUX_PANE, no TERM_SESSION_ID, no
    # WINDOWID, no TTY device — so every Windows install resolved to None,
    # PREFLIGHT could not resolve project_path, and the Sentinel firewall was
    # silently blind (reported from a 1.13.41 win32 install; the workaround was
    # a global EMPIRICA_INSTANCE_ID, which the override branch still honours
    # first). Windows Terminal exports a per-window GUID; use it when present.
    # Otherwise a CONSTANT fallback: one shared instance is a real trade — two
    # concurrent Windows terminals collapse into one namespace — but resolution
    # beating isolation is the right default on a platform where the
    # alternative is nothing working at all. Multi-instance win32 users set
    # EMPIRICA_INSTANCE_ID per terminal, exactly as before.
    import sys as _sys

    if _sys.platform == "win32":
        wt_session = os.environ.get("WT_SESSION")
        if wt_session:
            return f"wt_{wt_session[:16]}"
        return "win32_default"
    return None


def detect_current_location() -> str | None:
    """The practitioner's CURRENT physical location (tmux pane / TTY / …),
    re-resolved LIVE — a controller SEPARATE from durable identity.

    A practitioner's identity is its ``claude_session_id`` (durable — it survives
    compaction AND pane moves); its LOCATION is ephemeral and can change
    mid-session (moved tmux pane, new TTY). Presence tracking wants the live
    location, so callers re-resolve this on each per-turn presence write rather
    than caching it once at session-init.

    Unlike :func:`get_instance_id`, this deliberately IGNORES the
    ``EMPIRICA_INSTANCE_ID`` override: that env var carries a durable
    practitioner IDENTITY (e.g. a codex/ecodex thread_id wired in to key
    per-practitioner calibration), NOT a physical location. Using it as a
    location would pin a moved practitioner to a stale 'location' that is really
    its identity — the exact identity/location conflation this split resolves.
    Returns ``None`` when no physical location is detectable (e.g. a
    non-terminal harness) — honest, rather than leaking the identity into the
    location field.
    """
    return _resolve_physical_location()


def _get_instance_suffix() -> str:
    """Get the instance-specific filename suffix for file-based tracking."""
    instance_id = get_instance_id()
    if instance_id:
        safe = instance_id.replace(":", "_").replace("%", "")
        return f"_{safe}"
    return ""


def _headless_generic_active_work() -> "str | None":
    """Priority-2 fallback: the generic ``active_work.json`` project_path, but
    only in headless mode (no terminal identity). Returns None otherwise."""
    from pathlib import Path

    if not is_headless():
        return None
    try:
        f = Path.home() / ".empirica" / "active_work.json"
        if f.exists():
            with open(f) as fh:
                return json.load(fh).get("project_path")
    except Exception:
        pass
    return None


def _cwd_project_override(instance_path: str) -> "str | None":
    """Stale-mapping guard: if the cwd is a registered project ROOT that differs
    from ``instance_path``, return cwd — the instance_projects mapping has gone
    stale and we're really in the cwd project.

    This is the cross-harness misbind (codex/ecodex): those harnesses don't set
    EMPIRICA_CWD_RELIABLE, so ``get_active_project_path`` fell to a stale
    instance_projects entry and mis-bound the practice (a session in ecodex-lab
    resolving to empirica-extension with a frozen snapshot). cwd-is-a-registered-
    project-root is a harness-agnostic ground truth, which is why this guard
    needs no environment cooperation.

    Claude Code is NOT exempt, despite setting EMPIRICA_CWD_RELIABLE. The hook
    that exports it runs at SessionStart and the variable lives in that process
    tree; Claude Code's Bash tool spawns a fresh subprocess per call, which is
    not in it. Every empirica CLI invocation made that way therefore arrives
    here with the variable unset — Claude Code is the harness reaching this
    guard MOST, and the permanent warning spam reported from those sessions is
    this docstring's former claim being wrong, printed once per call.

    That mattered beyond noise: the matching db-path guard in
    ``path_resolver._try_context_project_db`` WAS gated on the variable, so for
    a long time this function healed identity while the database path stayed on
    the stale project — the warning came from the half that recovered, the data
    from the half that did not. Both now key on the same ground truth.

    Including its one exception: an OPEN transaction on ``instance_path`` keeps
    this run there, because the db-path guard refuses to split a measurement
    window across two databases. Without the same exception here, identity went
    to cwd while every read and write stayed on the transaction's project, and
    the warning announced the half that did not happen (measured 2026-09-28:
    lessons read from core's store under a "trusting cwd" warning for cortex).
    """
    from pathlib import Path

    try:
        cwd = str(Path.cwd())
        if (Path(cwd) / ".empirica" / "project.yaml").exists() and os.path.realpath(cwd) != os.path.realpath(
            instance_path
        ):
            from empirica.config.path_resolver import _has_open_transaction

            if _has_open_transaction(instance_path):
                logger.warning(
                    "get_active_project_path: cwd is a registered project (%s), but the open transaction "
                    "in %s keeps this run there. Pass --project-id, or close that transaction, to act on %s.",
                    cwd,
                    instance_path,
                    cwd,
                )
                return None
            logger.warning(
                "get_active_project_path: cwd is a registered project (%s) but "
                "instance_projects points elsewhere (%s) — trusting cwd (stale-mapping guard).",
                cwd,
                instance_path,
            )
            return cwd
    except Exception:
        pass
    return None


def _practice_of_conversation(claude_session_id: str | None) -> "str | None":
    """The project path SessionStart filed for a conversation (active_work_<id>.json), or None."""
    if not claude_session_id:
        return None
    data = _read_json_file_safe(Path.home() / ".empirica" / f"active_work_{claude_session_id}.json")
    path = data.get("project_path") if isinstance(data, dict) else None
    return path if isinstance(path, str) and path else None


def get_active_project_path(claude_session_id: str | None = None) -> "str | None":
    """Get the active project path for the current instance.

    CANONICAL function for project resolution. All components should use this
    instead of implementing their own priority chain.

    Priority chain:
    -1. CWD when EMPIRICA_CWD_RELIABLE=true (caller verified CWD is the project root)
    0. instance_projects/{instance_id}.json - AUTHORITATIVE (updated by hooks AND project-switch CLI)
    1. active_work_{claude_session_id}.json - fallback (only hooks can update, not CLI); without the argument, the one of
       the conversation this process runs in
    2. active_work.json - generic fallback (written by project-switch and session-init)

    Rationale: instance_projects is updated by BOTH hooks (session-init, post-compact)
    AND the project-switch CLI command. active_work is ONLY updated by hooks (which
    have claude_session_id from stdin). project-switch CLI can't update active_work
    because it doesn't know claude_session_id. Therefore instance_projects is more current.

    The CWD override (priority -1) exists because session-init.py chdir's to the
    resolved project root BEFORE spawning session-create. Without it, session-create
    reads stale instance_projects data from the previous session.

    Args:
        claude_session_id: Optional Claude Code conversation UUID (from hook input)

    Returns:
        Absolute path to the project, or None if cannot be resolved.
        Returns None rather than falling back to CWD to fail explicitly.

    Usage:
        # In hooks (have claude_session_id from stdin):
        project_path = get_active_project_path(claude_session_id=hook_input.get('session_id'))

        # In CLI commands (no claude_session_id):
        project_path = get_active_project_path()
    """
    from pathlib import Path

    # Priority -1: CWD when caller has verified it (session-init sets this after chdir)
    if os.environ.get("EMPIRICA_CWD_RELIABLE", "").lower() == "true":
        cwd = str(Path.cwd())
        if (Path(cwd) / ".empirica" / "project.yaml").exists():
            logger.debug(f"get_active_project_path: from CWD (EMPIRICA_CWD_RELIABLE): {cwd}")
            return cwd

    active_work_path = None
    instance_path = None

    # Read active_work file (if claude_session_id provided)
    if claude_session_id:
        active_work_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if active_work_file.exists():
            try:
                with open(active_work_file) as f:
                    data = json.load(f)
                    active_work_path = data.get("project_path")
            except Exception:
                pass

    # Read instance_projects (instance_id-based) - AUTHORITATIVE source
    instance_id = get_instance_id()
    if instance_id:
        instance_file = Path.home() / ".empirica" / "instance_projects" / f"{instance_id}.json"
        if instance_file.exists():
            try:
                with open(instance_file) as f:
                    data = json.load(f)
                    instance_path = data.get("project_path")
            except Exception:
                pass

    # PRIORITY 0: instance_projects wins (updated by BOTH hooks AND project-switch CLI)
    # active_work is only updated by hooks (which have claude_session_id).
    # project-switch CLI updates instance_projects but CAN'T update active_work
    # (doesn't know claude_session_id). So instance_projects is more current.
    if instance_path:
        override = _cwd_project_override(instance_path)
        if override:
            return override
        logger.debug(f"get_active_project_path: from instance_projects: {instance_path}")
        return instance_path

    # Fallback: active_work_{claude_session_id} (for non-TMUX environments where instance_id is None)
    if active_work_path:
        logger.debug(f"get_active_project_path: from active_work_{claude_session_id}: {active_work_path}")
        return active_work_path

    # Not asked for a conversation, and in no terminal: the conversation this process runs in, as
    # read_active_transaction_full does. Without it every command in such a session acted on the folder it ran in, or on nothing.
    if claude_session_id is None and not instance_id:
        own_path = _practice_of_conversation(get_claude_session_id())
        if own_path:
            logger.debug(f"get_active_project_path: from this conversation's active_work: {own_path}")
            return _cwd_project_override(own_path) or own_path

    # Priority 2: Generic active_work.json — HEADLESS MODE ONLY. In interactive
    # mode, instance_projects + active_work_{uuid} handle everything; the generic
    # file would only pollute with a stale project from another terminal. In
    # headless mode (containers, CI) there's no terminal identity, so it's primary.
    generic_path = _headless_generic_active_work()
    if generic_path:
        logger.debug(f"get_active_project_path: from active_work.json (headless): {generic_path}")
        return generic_path

    # NO CWD FALLBACK - fail explicitly
    logger.debug(
        "get_active_project_path: could not resolve (no instance_projects, no active_work_{id}%s)"
        % (", headless=no active_work.json" if is_headless() else "")
    )
    return None


def write_active_transaction(
    transaction_id: str,
    session_id: str | None = None,
    preflight_timestamp: float | None = None,
    status: str = "open",
    project_path: str | None = None,
    claude_session_id: str | None = None,
) -> None:
    """Atomically write the active transaction state to JSON file.

    This file is read by Sentinel to track transaction state across sessions.
    Transactions survive compaction - the session_id here is the one that
    opened the transaction, which may differ from the current session.

    IMPORTANT: Uses instance suffix for multi-instance isolation. Each Claude
    instance writes to its own transaction file (e.g., active_transaction_pts-6.json).

    Dual-key (B3): the file also carries ``claude_session_id`` — the DURABLE
    practitioner key. The empirica ``session_id`` rotates per compact window, so
    resolving a transaction by it breaks across compaction; ``claude_session_id``
    survives. ``_find_transaction_file`` prefers the claude_session_id match.
    When ``claude_session_id`` is None on a status-update write (e.g. POSTFLIGHT),
    the existing field is preserved so the durable key isn't dropped mid-cutover.

    Args:
        transaction_id: UUID of the epistemic transaction
        session_id: Session that opened this transaction (for PREFLIGHT lookup)
        preflight_timestamp: When PREFLIGHT was submitted
        status: "open" or "closed"
        project_path: Absolute path to the project (git root) this transaction belongs to
        claude_session_id: Durable practitioner key (survives compaction)
    """
    import os
    import tempfile
    import time

    # Use instance-aware filename for multi-instance isolation
    suffix = _get_instance_suffix()
    from pathlib import Path

    # Determine project_path if not provided (use CWD's git root or CWD itself)
    if not project_path:
        local_empirica = Path.cwd() / ".empirica"
        if local_empirica.exists():
            project_path = str(Path.cwd())

    # Write transaction file to the project's .empirica directory
    if project_path:
        path = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"
    else:
        path = Path.home() / ".empirica" / f"active_transaction{suffix}.json"

    path.parent.mkdir(parents=True, exist_ok=True)

    # Preserve an existing claude_session_id when this write doesn't supply one
    # (status-update writes like POSTFLIGHT mustn't drop the durable key).
    if claude_session_id is None and path.exists():
        try:
            with open(path) as existing_f:
                claude_session_id = json.load(existing_f).get("claude_session_id")
        except Exception:
            pass

    tx_data = {
        "transaction_id": transaction_id,
        "session_id": session_id,
        "claude_session_id": claude_session_id,  # durable key (B3 dual-key)
        "preflight_timestamp": preflight_timestamp or time.time(),
        "status": status,
        "project_path": project_path,  # Essential for cross-CWD operations
        "updated_at": time.time(),
    }

    tmp_fd, tmp_path = tempfile.mkstemp(dir=str(path.parent))
    try:
        with os.fdopen(tmp_fd, "w") as tmp_f:
            json.dump(tx_data, tmp_f, indent=2)
        os.replace(tmp_path, str(path))
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def increment_transaction_tool_count(claude_session_id: str | None = None) -> dict | None:
    """Atomically increment tool_call_count in the active transaction file.

    Called by Sentinel on every PreToolUse (both noetic and praxic) to track
    how much work has been done in this transaction. Returns the updated
    transaction data including current count and avg_turns for nudge calculation.

    Returns None if no active transaction exists.
    """
    import tempfile
    from pathlib import Path

    suffix = _get_instance_suffix()

    # Resolve the empirica session_id for the suffix-mismatch fallback scan.
    session_id = None
    if claude_session_id:
        try:
            aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
            if aw_file.exists():
                with open(aw_file) as f:
                    session_id = json.load(f).get("empirica_session_id")
        except Exception:
            pass

    # Find the transaction file with dual-key resilience (durable
    # claude_session_id preferred, so the counter survives suffix rotation).
    project_path = get_active_project_path(claude_session_id)
    tx_path = None
    if project_path:
        tx_path = _find_transaction_file(Path(project_path) / ".empirica", suffix, session_id, claude_session_id)
    if tx_path is None:
        tx_path = _find_transaction_file(Path.home() / ".empirica", suffix, session_id, claude_session_id)

    if tx_path is None or not tx_path.exists():
        return None

    try:
        with open(tx_path) as f:
            tx_data = json.load(f)

        if tx_data.get("status") != "open":
            return None

        # Increment count
        tx_data["tool_call_count"] = tx_data.get("tool_call_count", 0) + 1
        tx_data["updated_at"] = __import__("time").time()

        # Atomic write
        tmp_fd, tmp_path = tempfile.mkstemp(dir=str(tx_path.parent))
        try:
            with __import__("os").fdopen(tmp_fd, "w") as tmp_f:
                json.dump(tx_data, tmp_f, indent=2)
            __import__("os").replace(tmp_path, str(tx_path))
        except BaseException:
            try:
                __import__("os").unlink(tmp_path)
            except OSError:
                pass
            raise

        return tx_data
    except Exception:
        return None


def _find_transaction_file(
    empirica_dir: "Path",
    suffix: str,
    session_id: str | None = None,
    claude_session_id: str | None = None,
) -> "Path | None":
    """Find the active transaction file, with suffix-mismatch fallback.

    Primary: Look for the exact file matching the current instance suffix.
    Fallback: When the exact file doesn't exist (e.g., hook context where
    TMUX_PANE is not inherited, OR the ephemeral tmux_N rotated across
    compaction), scan for any active_transaction_*.json matching — preferring
    the DURABLE claude_session_id, then the (rotating) empirica session_id.

    This handles the environment-mismatch scenario where:
    - CLI writes active_transaction_tmux_5.json (TMUX_PANE available)
    - Hook looks for active_transaction.json (no TMUX_PANE in hook context)

    And the compaction scenario (B3) where:
    - The empirica session_id rotated, so a session_id scan no longer matches,
      but claude_session_id (the practitioner key) is stable across the rotation.

    The scan is safe because it's scoped by a durable/session key — it won't
    cross-talk between instances. With neither key, only the exact suffix match
    is attempted (no scan).

    See: docs/architecture/instance_isolation/KNOWN_ISSUES.md (11.21)

    Args:
        empirica_dir: The .empirica directory to search in
        suffix: The instance suffix from _get_instance_suffix()
        session_id: Optional empirica session_id to match (rotates on compaction)
        claude_session_id: Optional durable practitioner key (preferred match)

    Returns:
        Path to the transaction file, or None
    """
    # Primary: exact suffix match. An OPEN exact file wins immediately (the
    # common, no-rotation case), and the keyless case returns it as-is. But a
    # CLOSED exact file must NOT short-circuit when we hold a key: a stale closed
    # transaction at the current suffix would otherwise mask a newer key-matched
    # OPEN transaction under a rotated suffix, making the firewall deny praxic
    # with "Epistemic loop closed" after a valid CHECK. When closed + keyed, fall
    # through to the ranked scan below (it prefers a key-matched OPEN, still
    # returns this closed file when it's our only match, and returns None for a
    # foreign file per the no-crosstalk rule).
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

    # Fallback: scan for suffix-mismatched files. Rank candidates and return the
    # best rather than the first sorted match — claude_session_id is stable
    # across the whole CC session, so many files (one per past transaction, each
    # POSTFLIGHT-closed) share it; returning the first would resolve a STALE
    # CLOSED transaction and make the firewall block praxic after a valid CHECK.
    # Rank by (cc_match, updated_at, is_open) descending (5fb3398cf; tests/test_copy_parity.py): prefer the durable
    # claude_session_id over the (rotating) empirica session_id, then the most
    # recent over the old, and an OPEN transaction over a closed one on a tie.
    # Either key scopes the scan to prevent cross-instance cross-talk.
    if not claude_session_id and not session_id:
        return None
    best_rank: tuple | None = None
    best_file: Path | None = None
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
    if best_file is not None:
        logger.debug(
            f"Transaction resolved by scan: expected suffix '{suffix}', "
            f"found '{best_file.name}' (rank cc/recent/open={best_rank})"
        )
    return best_file


def read_active_transaction_full(claude_session_id: str | None = None) -> dict | None:
    """Read the full active transaction data from the tracking file.

    Returns the complete transaction dict including:
    - transaction_id: The transaction UUID
    - session_id: The session where PREFLIGHT was run (CRITICAL for cross-compact continuity)
    - preflight_timestamp: When PREFLIGHT was submitted
    - status: "open" or "closed"
    - project_path: Project this transaction belongs to

    Uses get_active_project_path() to find the correct project, then reads transaction from there.
    Uses _find_transaction_file() for suffix-mismatch resilience (see KNOWN_ISSUES 11.21).
    """
    from pathlib import Path

    suffix = _get_instance_suffix()

    # Self-source the durable practitioner key when the caller didn't pass one.
    # CLI verbs (check-submit, postflight, status) call R.transaction_id() /
    # transaction_read() with no args, leaving claude_session_id=None — which
    # skips the suffix-mismatch fallback below, so the active transaction is lost
    # across a compaction that rotated the instance suffix (CHECK then stores
    # UNBOUND → firewall blocks praxic despite an OPEN transaction). The
    # tty-anchored session file is stable across compaction (same terminal), so
    # get_claude_session_id() recovers the key. Exact-suffix primary is unchanged
    # (it runs first in _find_transaction_file), so the common case never regresses.
    if claude_session_id is None:
        claude_session_id = get_claude_session_id()

    # Resolve session_id for fallback scanning
    session_id = None
    if claude_session_id:
        try:
            aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
            if aw_file.exists():
                with open(aw_file) as f:
                    session_id = json.load(f).get("empirica_session_id")
        except Exception:
            pass

    # Use canonical project resolution
    project_path = get_active_project_path(claude_session_id)
    if project_path:
        empirica_dir = Path(project_path) / ".empirica"
        tx_file = _find_transaction_file(empirica_dir, suffix, session_id, claude_session_id)
        if tx_file:
            try:
                with open(tx_file) as f:
                    return json.load(f)
            except Exception:
                pass

    # Fallback: Global ~/.empirica/
    global_dir = Path.home() / ".empirica"
    tx_file = _find_transaction_file(global_dir, suffix, session_id, claude_session_id)
    if tx_file:
        try:
            with open(tx_file) as f:
                return json.load(f)
        except Exception:
            pass

    return None


def transaction_open_in_db(transaction_id: str | None, db_path: str | None = None) -> bool | None:
    """The one answer to "is this transaction open": the reflexes table.

    True  — a PREFLIGHT row exists and no POSTFLIGHT row follows it.
    False — a POSTFLIGHT row at or after its PREFLIGHT exists (closed), or no
            PREFLIGHT row exists at all (never opened here).
    None  — the question could not be asked (no id, DB unreadable): the caller
            must not read that as either answer.

    The pointer file (``active_transaction<suffix>.json``) is a cache of this,
    and caches lie: a pre-compact snapshot from 2026-08-01 was restored into the
    pointer on every compaction for 48 days, so SessionStart said ACTIVE, the
    preflight warning said unclosed-for-47-days, and the Sentinel said closed —
    about a transaction whose POSTFLIGHT row had been in this table since July.
    Every reader that acts on "open" checks here before trusting the pointer.
    """
    if not transaction_id:
        return None
    try:
        from empirica.data.session_database import SessionDatabase

        if db_path is None:
            from empirica.config.path_resolver import get_session_db_path

            db_path = str(get_session_db_path())
        # Opening a path that does not exist CREATES an empty database, which
        # then answers "never opened" — a wrong path would read as closed. A
        # missing store is an unanswerable question, not a closed transaction.
        if not Path(db_path).is_file():
            return None
        db = SessionDatabase(db_path=db_path)
        try:
            cur = db.conn.cursor()
            cur.execute(
                "SELECT phase, timestamp FROM reflexes WHERE transaction_id = ? "
                "AND phase IN ('PREFLIGHT', 'POSTFLIGHT') ORDER BY timestamp",
                (transaction_id,),
            )
            rows = cur.fetchall()
        finally:
            db.close()
    except Exception:
        return None
    preflight_at = None
    for phase, ts in rows:
        if phase == "PREFLIGHT" and preflight_at is None:
            preflight_at = ts or 0
        elif phase == "POSTFLIGHT" and preflight_at is not None and (ts or 0) >= preflight_at:
            return False
    return preflight_at is not None


def read_active_transaction(claude_session_id: str | None = None) -> str | None:
    """Read the active transaction ID from the tracking file. Returns None if no active transaction.

    For full transaction data including session_id, use read_active_transaction_full().
    """
    data = read_active_transaction_full(claude_session_id)
    if data:
        return data.get("transaction_id")
    return None


def set_active_engagement(engagement_id: str, claude_session_id: str | None = None) -> bool:
    """Set the active engagement on the current transaction file.

    When set, artifact logging (finding-log, decision-log, etc.) auto-inherits
    this engagement as entity context. Cleared on transaction close.

    Returns True if set, False if no active transaction.
    """
    import os
    import tempfile
    from pathlib import Path

    suffix = _get_instance_suffix()

    project_path = get_active_project_path(claude_session_id)
    if project_path:
        tx_path = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"
    else:
        tx_path = Path.home() / ".empirica" / f"active_transaction{suffix}.json"

    if not tx_path.exists():
        return False

    try:
        with open(tx_path) as f:
            tx_data = json.load(f)

        if tx_data.get("status") != "open":
            return False

        tx_data["active_engagement"] = engagement_id
        tx_data["updated_at"] = __import__("time").time()

        # Atomic write
        tmp_fd, tmp_path = tempfile.mkstemp(dir=str(tx_path.parent))
        try:
            with os.fdopen(tmp_fd, "w") as tmp_f:
                json.dump(tx_data, tmp_f, indent=2)
            os.replace(tmp_path, str(tx_path))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        return True
    except Exception:
        return False


def get_active_engagement(claude_session_id: str | None = None) -> str | None:
    """Read active_engagement from the current transaction file.

    Returns engagement ID or None if no engagement is focused.
    """
    data = read_active_transaction_full(claude_session_id)
    if data:
        return data.get("active_engagement")
    return None


def _validate_session_in_db(session_id: str, project_path: str | None = None) -> bool:
    """Check if a session_id exists in the sessions table.

    Prevents stale session IDs (surviving compaction) from propagating
    through the resolution chain. Without this, post-compact hooks can
    write a pre-compact session_id that doesn't exist in the current DB.

    Args:
        session_id: Empirica session UUID to validate
        project_path: Project path to locate the correct sessions.db.
            If provided, uses the project-local DB directly instead of
            SessionDatabase() default resolution (which may point to
            a different project's DB in multi-project setups).

    Returns:
        True if session exists in sessions table, False otherwise.
    """
    if not session_id:
        return False
    try:
        import sqlite3
        from pathlib import Path

        # Use project-local DB when project_path is known
        if project_path:
            db_path = Path(project_path) / ".empirica" / "sessions" / "sessions.db"
            if db_path.exists():
                conn = sqlite3.connect(str(db_path))
                cursor = conn.cursor()
                cursor.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
                row = cursor.fetchone()
                conn.close()
                found = row is not None
                if not found:
                    logger.warning(
                        f"_validate_session_in_db: session {session_id[:8]}... NOT FOUND in project-local DB: {db_path}"
                    )
                    # Diagnostic: list recent sessions in this DB
                    try:
                        conn2 = sqlite3.connect(str(db_path))
                        c2 = conn2.cursor()
                        c2.execute("SELECT session_id, ai_id FROM sessions ORDER BY start_time DESC LIMIT 5")
                        recent = c2.fetchall()
                        conn2.close()
                        logger.warning(f"  Recent sessions in DB: {[(r[0][:8], r[1]) for r in recent]}")
                    except Exception:
                        pass
                return found
            else:
                logger.warning(f"_validate_session_in_db: DB does not exist at {db_path}")
            # DB doesn't exist at project path — fall through to default

        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        logger.debug(
            f"_validate_session_in_db: fallback to SessionDatabase default, db_path={getattr(db, 'db_path', '?')}"
        )
        cursor = db.conn.cursor()
        cursor.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        db.close()
        return row is not None
    except Exception as e:
        # Fail OPEN — a resolver that blocks every command when the DB is
        # unreadable is worse than one that trusts the pointer file. But the
        # trust must be visible: at debug level a persistent DB failure made
        # every stale pointer read as a validated session, silently, from the
        # outside indistinguishable from a healthy resolution. WARNING is the
        # level this function already uses for "stale session"; a failed check
        # is at least as important as a failed match.
        logger.warning(
            f"_validate_session_in_db: DB check FAILED ({type(e).__name__}: {e}) — "
            f"accepting session {session_id[:8]}... UNVALIDATED"
        )
        return True


def _find_session_for_project(project_path: str) -> str | None:
    """Find the latest valid session_id for a project path.

    Fallback when the resolved session_id is stale (not in sessions table).
    Queries for the most recent active session matching the project.

    Uses the project-local sessions.db directly when available, avoiding
    SessionDatabase() default resolution which may point to a different DB.

    Args:
        project_path: Filesystem path to the project

    Returns:
        Valid session_id, or None if no matching session found.
    """
    if not project_path:
        return None
    try:
        import sqlite3
        from pathlib import Path

        folder_name = Path(project_path).name

        # Use project-local DB directly
        db_path = Path(project_path) / ".empirica" / "sessions" / "sessions.db"
        if db_path.exists():
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
        else:
            # Fallback to SessionDatabase default resolution
            from empirica.data.session_database import SessionDatabase

            db = SessionDatabase()
            conn = db.conn
            cursor = conn.cursor()

        # Look up project_id from projects table (columns: id, name)
        from empirica.utils.yaml_cache import shared_seat

        applies, own = shared_seat(project_path)
        if applies:
            # A shared practice (goal c4714d29): the store's folder-name row and the workspace.db row may be another
            # member's id; only this clone's own copy is looked up.
            row = (own,) if own else None
        else:
            cursor.execute("SELECT id FROM projects WHERE name = ?", (folder_name,))
            row = cursor.fetchone()

        if not row and not applies:
            # Fallback: check workspace.db for trajectory_path mapping
            import sqlite3

            workspace_db = Path.home() / ".empirica" / "workspace" / "workspace.db"
            if workspace_db.exists():
                wconn = sqlite3.connect(str(workspace_db))
                wcursor = wconn.cursor()
                wcursor.execute(
                    "SELECT id FROM global_projects WHERE trajectory_path LIKE ? AND status = 'active'",
                    (f"%/{folder_name}%",),
                )
                wrow = wcursor.fetchone()
                wconn.close()
                if wrow:
                    row = wrow

        if not row:
            conn.close()
            return None

        project_id = row[0]

        # Find latest session for this project
        cursor.execute(
            "SELECT session_id FROM sessions WHERE project_id = ? ORDER BY start_time DESC LIMIT 1", (project_id,)
        )
        session_row = cursor.fetchone()
        conn.close()

        if session_row:
            logger.info(
                f"_find_session_for_project: resolved stale session to {session_row[0][:8]}... via project {folder_name}"
            )
            return session_row[0]
        return None
    except Exception as e:
        logger.debug(f"_find_session_for_project: failed ({e})")
        return None


def _try_session_source(data: dict, source_name: str, project_path_hint: str | None = None) -> tuple:
    """Try to validate a session_id from a data source. Returns (session_id_or_None, project_path_or_None)."""
    session_id = data.get("empirica_session_id")
    project_path = data.get("project_path") or project_path_hint
    if session_id:
        if _validate_session_in_db(session_id, project_path=project_path):
            logger.debug(f"get_active_empirica_session_id: from {source_name}: {session_id[:8]}...")
            return session_id, project_path
        else:
            logger.warning(f"get_active_empirica_session_id: stale session in {source_name}: {session_id[:8]}...")
    return None, project_path


def _collect_session_sources(claude_session_id: str | None) -> list[tuple]:
    """Build ordered list of (data_dict, source_name) for session resolution."""
    from pathlib import Path

    sources = []
    if claude_session_id:
        aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if aw_file.exists():
            data = _read_json_file_safe(aw_file)
            if data:
                sources.append((data, "active_work"))
    instance_id = get_instance_id()
    if instance_id:
        inst_file = Path.home() / ".empirica" / "instance_projects" / f"{instance_id}.json"
        if inst_file.exists():
            data = _read_json_file_safe(inst_file)
            if data:
                sources.append((data, "instance_projects"))
    tty_session = get_tty_session()
    if tty_session:
        sources.append((tty_session, "tty_session"))
    if is_headless():
        own = get_claude_session_id() if claude_session_id is None else None  # the conversation this process runs in
        data = _read_json_file_safe(Path.home() / ".empirica" / f"active_work_{own}.json") if own else None
        if isinstance(data, dict):
            sources.append((data, "active_work of this conversation (headless)"))
        generic_work = Path.home() / ".empirica" / "active_work.json"
        if generic_work.exists():
            data = _read_json_file_safe(generic_work)
            if data:
                sources.append((data, "active_work.json (headless)"))
    return sources


def get_active_empirica_session_id(claude_session_id: str | None = None) -> str | None:
    """Get the active Empirica session ID for CLI commands.

    CANONICAL function for session_id resolution. CLI commands should use this
    instead of implementing their own transaction-first logic.

    Priority chain:
    1. Active transaction (TRANSACTION-FIRST - transaction survives compaction)
    2. active_work_{claude_session_id}.json (session-init writes this)
    3. instance_projects file (TMUX-based fallback)
    4. TTY session (written by session-create, project-switch)
    5. Generic active_work.json (written by project-switch, session-init)

    Each resolved session_id is validated against the sessions table.
    If stale (post-compaction mismatch), falls back to finding the latest
    session for the same project.

    Args:
        claude_session_id: Optional Claude Code conversation UUID (from hook input)

    Returns:
        Empirica session UUID, or None if no active session found.

    Usage:
        session_id = get_active_empirica_session_id()
        if not session_id:
            print("No active transaction - run PREFLIGHT first")
            return
    """
    project_path_for_fallback = None

    # Priority 1: Active transaction (AUTHORITATIVE during transaction)
    tx_data = read_active_transaction_full(claude_session_id)
    if tx_data and tx_data.get("status") == "open":
        session_id = tx_data.get("session_id")
        tx_project_path = tx_data.get("project_path")
        if tx_project_path:
            project_path_for_fallback = tx_project_path
        if session_id:
            if _validate_session_in_db(session_id, project_path=tx_project_path):
                logger.debug(f"get_active_empirica_session_id: from transaction: {session_id[:8]}...")
                return session_id
            else:
                logger.warning(f"get_active_empirica_session_id: stale session in transaction: {session_id[:8]}...")

    # Priorities 2-5: file-based sources
    for data, source_name in _collect_session_sources(claude_session_id):
        sid, pp = _try_session_source(data, source_name, project_path_for_fallback)
        if pp and not project_path_for_fallback:
            project_path_for_fallback = pp
        if sid:
            return sid

    # Fallback: all sources returned stale session_ids — try to find valid session for project
    if project_path_for_fallback:
        fallback_session = _find_session_for_project(project_path_for_fallback)
        if fallback_session:
            logger.info(f"get_active_empirica_session_id: recovered via project fallback: {fallback_session[:8]}...")
            return fallback_session

    logger.debug("get_active_empirica_session_id: no active session found")
    return None


def clear_active_transaction(claude_session_id: str | None = None) -> None:
    """Remove the active transaction tracking file (called on POSTFLIGHT).

    Uses get_active_project_path() to find correct project, NOT CWD.
    """
    from pathlib import Path

    suffix = _get_instance_suffix()

    # Use canonical project resolution
    project_path = get_active_project_path(claude_session_id)
    if project_path:
        candidate = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"
        if candidate.exists():
            try:
                candidate.unlink()
                return  # Found and cleared
            except Exception:
                pass

    # Priority 2: Global fallback
    global_candidate = Path.home() / ".empirica" / f"active_transaction{suffix}.json"
    if global_candidate.exists():
        try:
            global_candidate.unlink()
        except Exception:
            pass


def _hook_counters_path(project_path: str | None = None, suffix: str | None = None) -> "Path":
    """Compute the path to the hook counters file.

    Co-located with the transaction file — same directory, same suffix.
    Hooks write counters here; POSTFLIGHT reads then deletes.
    """
    from pathlib import Path

    if suffix is None:
        suffix = _get_instance_suffix()
    if project_path:
        return Path(project_path) / ".empirica" / f"hook_counters{suffix}.json"
    return Path.home() / ".empirica" / f"hook_counters{suffix}.json"


def hook_counters_path_for_transaction(tx_path) -> "Path":
    """The counters file that belongs to a LOCATED transaction file.

    Same directory, and the suffix read off the transaction file's own name —
    not the calling process's instance suffix. Transaction lookup falls back to
    suffix-mismatched files (a hook whose WINDOWID differs from the shell that
    ran PREFLIGHT, a tmux pane number rotated across compaction), and every
    caller then built the counters path from ITS suffix. Measured on an X11
    seat: active_transaction_x11_68431093.json beside
    hook_counters_x11_67108867.json, so readers of the pair saw the wrong file
    or none. Keying on the file found makes the pair unsplittable.
    """
    from pathlib import Path

    p = Path(tx_path)
    name, prefix, ext = p.name, "active_transaction", ".json"
    suffix = name[len(prefix) : -len(ext)] if name.startswith(prefix) and name.endswith(ext) else ""
    return p.parent / f"hook_counters{suffix}.json"


def read_hook_counters(claude_session_id: str | None = None) -> dict | None:
    """Read the hook counters file. Returns None if it doesn't exist."""
    project_path = get_active_project_path(claude_session_id)
    path = _hook_counters_path(project_path)
    if not path.exists():
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def write_hook_counters(data: dict, claude_session_id: str | None = None) -> bool:
    """Atomically write the hook counters file.

    Called by hooks (sentinel, context-shift-tracker, subagent-stop).
    """
    import os
    import tempfile

    project_path = get_active_project_path(claude_session_id)
    path = _hook_counters_path(project_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    tmp_fd, tmp_path = tempfile.mkstemp(dir=str(path.parent))
    try:
        with os.fdopen(tmp_fd, "w") as tmp_f:
            json.dump(data, tmp_f, indent=2)
        os.rename(tmp_path, str(path))
        return True
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return False


def clear_hook_counters(claude_session_id: str | None = None) -> None:
    """Delete the hook counters file (called by POSTFLIGHT after reading)."""
    project_path = get_active_project_path(claude_session_id)
    path = _hook_counters_path(project_path)
    if path.exists():
        try:
            path.unlink()
        except Exception:
            pass


def cleanup_stale_instance_projects() -> int:
    """Remove instance_projects entries for tmux panes that no longer exist.

    Tmux pane IDs are monotonic — once a pane is destroyed, its ID is never
    reused. This detects dead panes and removes their stale mapping files.

    Returns number of files removed.
    """
    import subprocess
    from pathlib import Path

    instance_dir = Path.home() / ".empirica" / "instance_projects"
    if not instance_dir.exists():
        return 0

    # Get current tmux pane IDs
    live_panes = set()
    try:
        result = subprocess.run(
            ["tmux", "list-panes", "-a", "-F", "#{pane_id}"], capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                pane_id = line.strip().lstrip("%")
                if pane_id:
                    live_panes.add(f"tmux_{pane_id}")
    except Exception:
        return 0  # Can't verify — don't remove anything

    if not live_panes:
        return 0  # No tmux running or no panes found — bail

    removed = 0
    for instance_file in instance_dir.glob("tmux_*.json"):
        instance_id = instance_file.stem  # e.g., "tmux_25"
        if instance_id not in live_panes:
            try:
                instance_file.unlink()
                removed += 1
                logger.debug(f"Removed stale instance_projects: {instance_file.name}")
            except Exception:
                pass

    # Also clean up stale compact_handoff files for dead panes
    for handoff_file in (Path.home() / ".empirica").glob("compact_handoff_tmux_*.json"):
        handoff_instance = handoff_file.stem.replace("compact_handoff_", "")
        if handoff_instance not in live_panes:
            try:
                handoff_file.unlink()
                removed += 1
                logger.debug(f"Removed stale compact_handoff: {handoff_file.name}")
            except Exception:
                pass

    return removed


def _collect_open_transaction_sessions(marker_dir: "Path") -> set:
    """Scan marker_dir and project directories for open transaction session_ids.

    These sessions are load-bearing even if the session itself has ended
    (compaction carry-forward scenario).
    """
    from pathlib import Path

    open_tx_sessions: set[str] = set()

    def _extract_open_sid(tx_file: Path) -> None:
        try:
            with open(tx_file) as f:
                tx_data = json.load(f)
            if tx_data.get("status") == "open":
                sid = tx_data.get("session_id")
                if sid:
                    open_tx_sessions.add(sid)
        except Exception:
            pass

    for tx_file in marker_dir.glob("**/active_transaction_*.json"):
        _extract_open_sid(tx_file)

    instance_dir = marker_dir / "instance_projects"
    if instance_dir.exists():
        for ip_file in instance_dir.glob("*.json"):
            try:
                with open(ip_file) as f:
                    pp = json.load(f).get("project_path")
                if pp:
                    for tx_file in Path(pp).glob(".empirica/active_transaction_*.json"):
                        _extract_open_sid(tx_file)
            except Exception:
                continue

    return open_tx_sessions


def _is_session_ended_in_db(
    session_id: str,
    project_path: "str | None",
    open_tx_sessions: set,
    marker_dir: "Path",
) -> bool:
    """Check if a session has end_time set in the DB.

    Returns False (keep the file) when the session can't be verified.
    """
    import sqlite3
    from pathlib import Path

    if not session_id:
        return False
    if session_id in open_tx_sessions:
        return False  # Open transaction keeps it alive

    db_candidates = []
    if project_path:
        db_candidates.append(Path(project_path) / ".empirica" / "sessions" / "sessions.db")
    db_candidates.append(marker_dir / "sessions" / "sessions.db")

    for db_path in db_candidates:
        if not db_path.exists():
            continue
        try:
            conn = sqlite3.connect(str(db_path))
            cursor = conn.execute("SELECT end_time FROM sessions WHERE session_id = ?", (session_id,))
            row = cursor.fetchone()
            conn.close()
            if row is None:
                return True  # Session not in DB at all — orphan
            return row[0] is not None  # end_time IS NOT NULL means ended
        except Exception:
            continue
    return False  # Can't check — keep it safe


def _clean_active_work_files(
    marker_dir: "Path",
    current_claude_session_id: "str | None",
    open_tx_sessions: set,
) -> int:
    """Remove active_work_{uuid}.json files for ended sessions."""
    removed = 0
    for aw_file in marker_dir.glob("active_work_*.json"):
        claude_sid = aw_file.stem.replace("active_work_", "")
        if claude_sid == current_claude_session_id:
            continue  # Never delete current conversation

        try:
            with open(aw_file) as f:
                data = json.load(f)
            session_id = data.get("empirica_session_id")
            project_path = data.get("project_path")

            if _is_session_ended_in_db(session_id, project_path, open_tx_sessions, marker_dir):
                aw_file.unlink()
                removed += 1
                logger.debug(
                    f"Removed stale active_work: {aw_file.name} (session {session_id[:8] if session_id else '?'} ended)"
                )
        except Exception:
            continue
    return removed


def _clean_non_tmux_instance_files(
    instance_dir: "Path",
    open_tx_sessions: set,
    marker_dir: "Path",
) -> int:
    """Remove non-tmux instance_projects files for ended sessions."""
    if not instance_dir.exists():
        return 0

    removed = 0
    for ip_file in instance_dir.glob("*.json"):
        if ip_file.stem.startswith("tmux_"):
            continue  # Tmux cleanup handled by cleanup_stale_instance_projects()

        try:
            with open(ip_file) as f:
                data = json.load(f)
            session_id = data.get("empirica_session_id")
            project_path = data.get("project_path")

            inst_id = get_instance_id()
            if inst_id and ip_file.stem == inst_id:
                continue

            if _is_session_ended_in_db(session_id, project_path, open_tx_sessions, marker_dir):
                ip_file.unlink()
                removed += 1
                logger.debug(
                    f"Removed stale instance_projects: {ip_file.name} (session {session_id[:8] if session_id else '?'} ended)"
                )
        except Exception:
            continue
    return removed


def _clean_active_session_files(
    marker_dir: "Path",
    open_tx_sessions: set,
) -> int:
    """Remove stale active_session files for ended sessions."""
    removed = 0
    for as_file in marker_dir.glob("active_session_*"):
        try:
            with open(as_file) as f:
                data = json.load(f)
            session_id = data.get("session_id")
            project_path = data.get("project_path")

            suffix = _get_instance_suffix()
            if suffix and as_file.name == f"active_session{suffix}":
                continue

            if _is_session_ended_in_db(session_id, project_path, open_tx_sessions, marker_dir):
                as_file.unlink()
                removed += 1
                logger.debug(f"Removed stale active_session: {as_file.name}")
        except Exception:
            continue
    return removed


def cleanup_stale_active_work_files(current_claude_session_id: str | None = None) -> int:
    """Remove active_work_{uuid}.json files for ended sessions.

    Runs at session-init startup. Checks the DB for each file's session:
    - Session has end_time (ended) → candidate for removal
    - BUT if an open transaction references that session → keep it (compaction carry-forward)
    - Never delete the current conversation's file (current_claude_session_id)

    Also cleans up non-tmux instance_projects files (x11:*, term_*) using the
    same DB-based check. Tmux cleanup is handled separately by
    cleanup_stale_instance_projects() which uses tmux list-panes.

    Returns number of files removed.
    """
    from pathlib import Path

    marker_dir = Path.home() / ".empirica"
    instance_dir = marker_dir / "instance_projects"

    open_tx_sessions = _collect_open_transaction_sessions(marker_dir)

    removed = _clean_active_work_files(marker_dir, current_claude_session_id, open_tx_sessions)
    removed += _clean_non_tmux_instance_files(instance_dir, open_tx_sessions, marker_dir)
    removed += _clean_active_session_files(marker_dir, open_tx_sessions)

    return removed


# ============================================================================
# Unified Context Resolver
# ============================================================================


def _read_json_file_safe(path) -> dict | None:
    """Read a JSON file, returning None on any error."""
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def _supplement_context(context: dict, data: dict, include_claude_session: bool = False) -> None:
    """Fill missing context fields from a data source dict (non-destructive)."""
    if not context["project_path"]:
        context["project_path"] = data.get("project_path")
    if not context["empirica_session_id"]:
        context["empirica_session_id"] = data.get("empirica_session_id")
    if include_claude_session and not context["claude_session_id"]:
        context["claude_session_id"] = data.get("claude_session_id")


def get_active_context(claude_session_id: str | None = None) -> dict:
    """Get the complete active epistemic context.

    CANONICAL function for getting the full context. All components should
    use this instead of reading individual files.

    Returns a dict with:
        - claude_session_id: Claude Code conversation UUID (if available)
        - empirica_session_id: Empirica session UUID
        - transaction_id: Active transaction UUID (if in a transaction)
        - project_path: Project directory path
        - instance_id: Instance identifier (TMUX_PANE, etc.)

    Priority chain for resolution (matches ARCHITECTURE.md):
    0. Active transaction file (survives compaction — authoritative during transaction)
    1. instance_projects/{instance_id}.json (updated by hooks AND project-switch)
    2. active_work_{claude_session_id}.json (updated by hooks only)
    3. TTY session file (fallback)

    Args:
        claude_session_id: Optional Claude Code conversation UUID (from hook input)

    Returns:
        Dict with context fields. Missing fields are None, not absent.
    """
    from pathlib import Path

    context = {
        "claude_session_id": claude_session_id,
        "empirica_session_id": None,
        "transaction_id": None,
        "project_path": None,
        "instance_id": get_instance_id(),
    }

    # Priority 0: Active transaction file (AUTHORITATIVE during transaction)
    # Transaction files survive compaction and contain the correct project_path,
    # session_id, and transaction_id. This MUST be checked first because after
    # compact, active_work and instance_projects may reference stale data or
    # a new claude_session_id that doesn't match the pre-compact files.
    tx_data = read_active_transaction_full(claude_session_id)
    if tx_data and tx_data.get("status") == "open":
        tx_project = tx_data.get("project_path")
        tx_session = tx_data.get("session_id")
        tx_id = tx_data.get("transaction_id")
        if tx_project:
            context["project_path"] = tx_project
        if tx_session:
            context["empirica_session_id"] = tx_session
        if tx_id:
            context["transaction_id"] = tx_id
        logger.debug("get_active_context: from transaction file (P0)")

    # Priority 1: Instance projects (updated by hooks AND project-switch CLI)
    if context["instance_id"] and (not context["empirica_session_id"] or not context["project_path"]):
        instance_file = Path.home() / ".empirica" / "instance_projects" / f"{context['instance_id']}.json"
        if instance_file.exists():
            data = _read_json_file_safe(instance_file)
            if data:
                _supplement_context(context, data, include_claude_session=True)
                logger.debug("get_active_context: supplemented from instance_projects (P1)")

    # Priority 2: Active work file by Claude session_id; without the argument, of the conversation this process runs in
    if claude_session_id is None and not context["instance_id"] and not context["project_path"]:
        claude_session_id = get_claude_session_id()
        if _practice_of_conversation(claude_session_id):
            context["claude_session_id"] = claude_session_id
    if claude_session_id and (not context["empirica_session_id"] or not context["project_path"]):
        active_work_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if active_work_file.exists():
            data = _read_json_file_safe(active_work_file)
            if data:
                _supplement_context(context, data)
                logger.debug("get_active_context: supplemented from active_work (P2)")

    # Priority 3: TTY session (fallback - may be stale after project-switch)
    if not context["empirica_session_id"] or not context["project_path"]:
        tty_session = get_tty_session(warn_if_stale=False)
        if tty_session:
            _supplement_context(context, tty_session, include_claude_session=True)

    return context


def update_active_context(
    claude_session_id: str, empirica_session_id: str | None = None, project_path: str | None = None, **extra_fields
) -> bool:
    """Update the active_work file with new context values.

    CANONICAL function for updating context. PREFLIGHT, project-switch,
    and other state-changing operations should use this.

    Only updates fields that are provided (non-None). Existing values
    are preserved for fields not specified.

    Args:
        claude_session_id: Claude Code conversation UUID (required)
        empirica_session_id: New Empirica session UUID
        project_path: New project directory path
        **extra_fields: Additional fields to store

    Returns:
        True if successfully updated, False otherwise.
    """
    import time
    from pathlib import Path

    if not claude_session_id:
        logger.warning("update_active_context: claude_session_id required")
        return False

    active_work_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
    active_work_file.parent.mkdir(parents=True, exist_ok=True)

    try:
        # Load existing data
        data = {}
        if active_work_file.exists():
            try:
                with open(active_work_file) as f:
                    data = json.load(f)
            except Exception:
                pass

        # Update with new values (only if provided)
        if empirica_session_id is not None:
            data["empirica_session_id"] = empirica_session_id
        if project_path is not None:
            data["project_path"] = project_path

        # Add extra fields
        for key, value in extra_fields.items():
            if value is not None:
                data[key] = value

        # Always update timestamp
        data["updated_at"] = time.time()

        # Atomic write
        with open(active_work_file, "w") as f:
            json.dump(data, f, indent=2)
        os.chmod(active_work_file, 0o600)

        logger.debug(f"update_active_context: updated {active_work_file.name}")
        return True

    except Exception as e:
        logger.warning(f"update_active_context failed: {e}")
        return False


# ============================================================================
# Project Identifier Resolution
# ============================================================================


def _is_uuid_format(value: str) -> bool:
    """Check if a string looks like a UUID (8-4-4-4-12 hex format)."""
    import re

    if not value or not isinstance(value, str):
        return False
    uuid_pattern = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    return bool(re.match(uuid_pattern, value.lower()))


def resolve_project_identifier(identifier: str) -> dict | None:
    """Resolve project identifier to canonical project info.

    CANONICAL function for project resolution. All CLI commands that accept
    --project-id should use this to normalize the input.

    Accepts:
        - UUID: e.g., "748a81a2-ac14-45b8-a185-994997b76828"
        - Folder name: e.g., "empirica", "my-project"
        - Path: e.g., "/path/to/projects/empirica"

    Resolution priority:
        1. If UUID format: validate in workspace.db or local sessions.db
        2. If path: extract folder_name and resolve
        3. If folder_name: lookup in workspace.db

    Args:
        identifier: Project UUID, folder name, or path

    Returns:
        Dict with:
            - project_id: Canonical UUID
            - folder_name: Project folder name (ground truth)
            - project_path: Absolute path to project directory
            - source: Where the resolution came from ('workspace', 'local', 'path')
        Or None if project cannot be resolved.

    Example:
        >>> resolve_project_identifier("empirica")
        {'project_id': '748a81a2-...', 'folder_name': 'empirica',
         'project_path': '/path/to/empirica', 'source': 'workspace'}

        >>> resolve_project_identifier("748a81a2-ac14-45b8-a185-994997b76828")
        {'project_id': '748a81a2-...', 'folder_name': 'empirica',
         'project_path': '/path/to/empirica', 'source': 'workspace'}
    """
    from pathlib import Path as P

    if not identifier:
        return None

    identifier = identifier.strip()

    # Normalize path input to folder_name
    if identifier.startswith("/") or identifier.startswith("~") or "/" in identifier:
        # It's a path - extract folder name and resolve
        path = P(identifier).expanduser().resolve()
        if path.exists() and path.is_dir():
            folder_name = path.name
            # Require a project marker, not just bare .empirica/ — stray
            # cache-only .empirica/ dirs in subdirs would otherwise match.
            if is_project_root(path):
                # Try to get UUID from local sessions.db
                project_id = _get_project_id_from_local_db(path)
                return {
                    "project_id": project_id,
                    "folder_name": folder_name,
                    "project_path": str(path),
                    "source": "path",
                }
        # Path doesn't exist or isn't a valid project
        identifier = path.name  # Fall through to folder_name resolution

    # Try workspace.db lookup first (enhanced resolution)
    workspace_result = _resolve_via_workspace_db(identifier)
    if workspace_result:
        return workspace_result

    # Fallback: local .empirica lookup (basic resolution)
    # This handles projects not yet registered in workspace
    local_result = _resolve_via_local_empirica(identifier)
    if local_result:
        return local_result

    return None


def _get_project_id_from_local_db(project_path: "Path") -> str | None:
    """Extract project_id from a project's local config or sessions.db.

    Priority: project.yaml (authoritative) > sessions.db (can be corrupted
    by phantom project_ids from historical sessions).
    """
    from pathlib import Path as P

    project_path = P(project_path)

    # Priority 1: project.yaml is the authoritative source, as THIS clone sees it (goal c4714d29): in a shared repo
    # listing owners, the seat's own entry or nothing. No sessions.db fallback there: a member's store may still carry the
    # owner's id from before it registered its own copy.
    project_yaml = project_path / ".empirica" / "project.yaml"
    if project_yaml.exists():
        try:
            from empirica.utils.yaml_cache import OWNERS_KEY, is_shared_repo, load_yaml_cached, seat_project_id

            tracked = load_yaml_cached(project_yaml)
            from empirica.utils.yaml_cache import unreadable_shared

            if unreadable_shared(project_yaml.parent):
                return None  # a shared practice's yaml that does not parse: no fallback to the store (goal c4714d29)
            seat = seat_project_id(project_path)
            if seat or (is_shared_repo(tracked) and isinstance(tracked.get(OWNERS_KEY), dict) and tracked[OWNERS_KEY]):
                return seat
        except Exception:
            pass

    # Priority 2: Fall back to sessions.db most recent session
    import sqlite3

    db_path = project_path / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        return None

    try:
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT project_id FROM sessions
            WHERE project_id IS NOT NULL AND project_id != ''
            ORDER BY created_at DESC LIMIT 1
        """)
        row = cursor.fetchone()
        conn.close()
        if row:
            return row[0]
    except Exception:
        pass
    return None


def _resolve_via_workspace_db(identifier: str) -> dict | None:
    """Resolve project via workspace.db (global registry).

    Workspace.db stores all registered projects with:
    - id: UUID
    - name: Project name (may differ from folder)
    - trajectory_path: Absolute path to project folder

    Args:
        identifier: UUID, folder_name, or project name

    Returns:
        Project info dict or None
    """
    import sqlite3
    from pathlib import Path as P

    workspace_db = P.home() / ".empirica" / "workspace" / "workspace.db"
    if not workspace_db.exists():
        return None

    try:
        conn = sqlite3.connect(str(workspace_db))
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Strategy 1: Check if it's a UUID - look up by id
        if _is_uuid_format(identifier):
            cursor.execute(
                """
                SELECT id, name, trajectory_path FROM global_projects
                WHERE id = ? AND status = 'active'
            """,
                (identifier,),
            )
        else:
            # Strategy 2: Look up by folder name (from trajectory_path)
            # or by project name
            cursor.execute(
                """
                SELECT id, name, trajectory_path FROM global_projects
                WHERE (
                    trajectory_path LIKE ? OR
                    name = ?
                ) AND status = 'active'
            """,
                (f"%/{identifier}", identifier),
            )

        row = cursor.fetchone()
        conn.close()

        if row:
            trajectory_path = row["trajectory_path"]
            # Normalize: strip /.empirica suffix if present (legacy data format)
            if trajectory_path and trajectory_path.endswith("/.empirica"):
                trajectory_path = trajectory_path[:-10]  # Remove /.empirica
            folder_name = P(trajectory_path).name if trajectory_path else None
            project_id = row["id"]
            if trajectory_path:
                from empirica.utils.yaml_cache import shared_seat

                applies, own = shared_seat(trajectory_path)
                if applies:  # a shared practice: this clone's own copy, never the row's (goal c4714d29)
                    if not own:
                        return None
                    project_id = own
            return {
                "project_id": project_id,
                "folder_name": folder_name,
                "project_path": trajectory_path,
                "source": "workspace",
            }
    except Exception as e:
        logger.debug(f"workspace.db lookup failed: {e}")

    return None


def _resolve_via_local_empirica(identifier: str) -> dict | None:
    """Resolve project via local .empirica discovery.

    Fallback when workspace.db is not available or doesn't have the project.
    Searches common project locations.

    Args:
        identifier: folder_name (UUID lookup not supported in fallback)

    Returns:
        Project info dict or None
    """
    from pathlib import Path as P

    # If it's a UUID, we can't resolve without workspace.db
    if _is_uuid_format(identifier):
        return None

    # Search common locations for the folder
    search_paths = [
        P.home() / identifier,
        P.home() / "projects" / identifier,
        P.home() / "code" / identifier,
        P.home() / "empirical-ai" / identifier,
        P.cwd().parent / identifier,  # Sibling directory
    ]

    for path in search_paths:
        if path.exists() and path.is_dir() and is_project_root(path):
            project_id = _get_project_id_from_local_db(path)
            return {
                "project_id": project_id,  # May be None if no sessions yet
                "folder_name": path.name,
                "project_path": str(path),
                "source": "local",
            }

    return None


# =============================================================================
# Project Root Resolution (canonical — moved from plugin lib/project_resolver.py)
# =============================================================================
# These were previously duplicated in the hook-side mirror. Consolidated here
# as the single source of truth (goal 7ca0877c, v1.8.14).


def has_valid_db(project_path: Path) -> bool:
    """Check if a project path has a valid .empirica/sessions/sessions.db."""
    import sqlite3 as _sqlite3

    db_path = project_path / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        return False
    try:
        conn = _sqlite3.connect(str(db_path))
        conn.execute("SELECT 1 FROM sessions LIMIT 1")
        conn.close()
        return True
    except Exception:
        return False


def is_project_root(path: Path | str) -> bool:
    """True iff `path` looks like a real Empirica project root.

    Requires a marker file (`.empirica/project.yaml` OR `.empirica/sessions/sessions.db`).
    Bare existence of `.empirica/` is not enough — stray cache-only `.empirica/`
    directories get created in subdirs when CLI commands run from a non-canonical
    CWD. Resolvers that accept any `.empirica/` mis-identify those strays as
    projects and then try to open a non-existent sessions.db.
    """
    p = Path(path)
    return (p / ".empirica" / "project.yaml").exists() or (p / ".empirica" / "sessions" / "sessions.db").exists()


def _find_git_root() -> Path | None:
    """Find the git repo root from CWD."""
    import subprocess

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    except Exception:
        pass
    return None


def _read_json_file(path: Path) -> dict | None:
    """Read a JSON file, returning None on any error."""
    try:
        if path.exists():
            import json as _json

            with open(path) as f:
                return _json.load(f)
    except Exception:
        pass
    return None


def _check_tx_file_for_project(tx_file: Path, proj_path: Path, best_mtime: float) -> tuple:
    """Check a transaction file. Returns (project_path, mtime) or (None, best_mtime)."""
    try:
        mtime = tx_file.stat().st_mtime
        if mtime <= best_mtime:
            return None, best_mtime
        tx_data = _read_json_file(tx_file)
        if tx_data and tx_data.get("status") == "open":
            tx_project = tx_data.get("project_path", str(proj_path))
            if has_valid_db(Path(tx_project)):
                return Path(tx_project), mtime
    except Exception:
        pass
    return None, best_mtime


def _scan_workspace_for_project(instance_id: str | None) -> Path | None:
    """Scan registered projects in workspace.db for one with an open transaction."""
    import sqlite3 as _sqlite3

    workspace_db = Path.home() / ".empirica" / "workspace" / "workspace.db"
    if not workspace_db.exists():
        return None
    try:
        conn = _sqlite3.connect(str(workspace_db))
        cursor = conn.execute("SELECT trajectory_path FROM global_projects")
        rows = cursor.fetchall()
        conn.close()
    except Exception:
        return None

    suffix = _get_instance_suffix()
    best_match = None
    best_mtime = 0

    for (traj_path,) in rows:
        if not traj_path:
            continue
        proj_path = Path(traj_path)
        empirica_dir = proj_path / ".empirica"
        if not empirica_dir.exists():
            continue

        tx_file = empirica_dir / f"active_transaction{suffix}.json"
        if tx_file.exists():
            result, best_mtime = _check_tx_file_for_project(tx_file, proj_path, best_mtime)
            if result:
                best_match = result

        try:
            for tx_candidate in empirica_dir.glob("active_transaction*.json"):
                if tx_candidate == tx_file:
                    continue
                result, best_mtime = _check_tx_file_for_project(tx_candidate, proj_path, best_mtime)
                if result:
                    best_match = result
        except Exception:
            pass

    return best_match


def _ssh_env_is_stale() -> bool:
    """True when SSH_* env vars are present but reflect a DEAD session.

    SSH_CONNECTION/SSH_CLIENT/SSH_TTY are inherited by tmux/screen servers, so a
    pane whose multiplexer server was started over an SSH login that has since
    logged out carries those vars forever — falsely reading as "remote" on a
    now-local machine (reported: a local Mac tripping REMOTE:SSH:UNTRUSTED). A
    LIVE interactive SSH session's SSH_TTY device exists; an inherited/stale one
    points at a pty that was torn down when the login ended. Device-existence is
    the discriminator that works in the hook subprocess (which has no controlling
    tty of its own to compare SSH_TTY against). SSH_CONNECTION/SSH_CLIENT without
    any SSH_TTY is left as-is (non-interactive remote, e.g. scp/forced command).
    """
    ssh_tty = os.environ.get("SSH_TTY")
    if ssh_tty:
        try:
            return not os.path.exists(ssh_tty)
        except OSError:
            return True
    return False


def detect_environment() -> dict:
    """Detect execution environment for Sentinel context awareness.

    Returns dict with hostname, is_remote, is_container, is_ci,
    is_trusted, trust_source.
    """
    import fnmatch
    import socket

    hostname = socket.gethostname()
    _ssh_env = os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_CLIENT") or os.environ.get("SSH_TTY")
    # Stale, multiplexer-inherited SSH_* env on a local machine is NOT a remote
    # session — don't emit REMOTE:UNTRUSTED for it (advisory annotation only).
    is_remote = bool(_ssh_env) and not _ssh_env_is_stale()
    is_container = os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
    is_ci = bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS") or os.environ.get("GITLAB_CI"))

    is_trusted = None
    trust_source = None

    if is_remote or is_container or is_ci:
        trusted_file = Path.home() / ".empirica" / "trusted_hosts"
        if trusted_file.exists():
            try:
                lines = trusted_file.read_text().splitlines()
                patterns = [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]
                for pattern in patterns:
                    if fnmatch.fnmatch(hostname, pattern):
                        is_trusted = True
                        trust_source = f"matched '{pattern}' in trusted_hosts"
                        break
                if is_trusted is None:
                    is_trusted = False
                    trust_source = f"hostname '{hostname}' not in trusted_hosts"
            except Exception:
                is_trusted = False
                trust_source = "trusted_hosts unreadable"
        else:
            is_trusted = False
            trust_source = "no trusted_hosts file"

    return {
        "hostname": hostname,
        "is_remote": is_remote,
        "is_container": is_container,
        "is_ci": is_ci,
        "is_trusted": is_trusted,
        "trust_source": trust_source,
    }


def _find_project_from_open_transaction(claude_session_id, instance_id, suffix):
    """Check candidate paths for an open transaction file."""
    candidate_paths = set()
    if claude_session_id:
        data = _read_json_file(Path.home() / ".empirica" / f"active_work_{claude_session_id}.json")
        if data and data.get("project_path"):
            candidate_paths.add(data["project_path"])
    if instance_id:
        data = _read_json_file(Path.home() / ".empirica" / "instance_projects" / f"{instance_id}.json")
        if data and data.get("project_path"):
            candidate_paths.add(data["project_path"])
    for cpath in candidate_paths:
        tx_data = _read_json_file(Path(cpath) / ".empirica" / f"active_transaction{suffix}.json")
        if tx_data and tx_data.get("status") == "open":
            tx_project = tx_data.get("project_path", cpath)
            if has_valid_db(Path(tx_project)):
                return Path(tx_project)
    return None


def _find_project_from_state_files(claude_session_id, instance_id):
    """Check instance_projects and active_work files for a valid project root."""
    if instance_id:
        data = _read_json_file(Path.home() / ".empirica" / "instance_projects" / f"{instance_id}.json")
        if data and data.get("project_path"):
            p = Path(data["project_path"])
            if has_valid_db(p):
                return p
    if claude_session_id:
        data = _read_json_file(Path.home() / ".empirica" / f"active_work_{claude_session_id}.json")
        if data and data.get("project_path"):
            p = Path(data["project_path"])
            if has_valid_db(p):
                return p
    return None


def find_project_root(
    claude_session_id: str | None = None,
    *,
    check_compact_handoff: bool = False,
    allow_workspace_scan: bool = True,
    allow_cwd_fallback: bool = False,
    allow_git_root: bool = False,
) -> Path | None:
    """Comprehensive project root resolution.

    Unified priority chain (highest to lowest):
    1. Compact handoff file (only if check_compact_handoff=True)
    2. Open transaction file (AUTHORITATIVE during transaction)
    3. active_work_{claude_session_id}.json
    4. instance_projects/{instance_id}.json
    5. Workspace scan (if allow_workspace_scan=True)
    6. EMPIRICA_WORKSPACE_ROOT env var
    7. Git repo root (if allow_git_root=True)
    8. CWD (if allow_cwd_fallback=True)
    """
    instance_id = get_instance_id()
    suffix = _get_instance_suffix()

    # Priority 1: Compact handoff
    if check_compact_handoff and instance_id:
        handoff_file = Path.home() / ".empirica" / f"compact_handoff{suffix}.json"
        data = _read_json_file(handoff_file)
        if data:
            project_path = data.get("project_path")
            if project_path and has_valid_db(Path(project_path)):
                return Path(project_path)

    # Priority 2: Open transaction file
    tx_result = _find_project_from_open_transaction(claude_session_id, instance_id, suffix)
    if tx_result:
        return tx_result

    # Priority 3-4: instance_projects then active_work
    state_result = _find_project_from_state_files(claude_session_id, instance_id)
    if state_result:
        return state_result

    # Priority 5: Workspace scan
    if allow_workspace_scan:
        ws_result = _scan_workspace_for_project(instance_id)
        if ws_result:
            return ws_result

    # Priority 6: EMPIRICA_WORKSPACE_ROOT
    ws_root = os.environ.get("EMPIRICA_WORKSPACE_ROOT")
    if ws_root and has_valid_db(Path(ws_root)):
        return Path(ws_root)

    # Priority 7: Git root
    if allow_git_root:
        git_root = _find_git_root()
        if git_root and has_valid_db(git_root):
            return git_root

    # Priority 8: CWD
    if allow_cwd_fallback:
        cwd = Path.cwd()
        if has_valid_db(cwd):
            return cwd
        git_root = _find_git_root()
        if git_root and has_valid_db(git_root):
            return git_root
        return cwd

    return None
