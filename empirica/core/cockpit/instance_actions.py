"""Instance lifecycle actions — kill, forget, label.

These are the *destructive* control plane: they end an instance's life
or scrub its state. The non-destructive controls (sentinel pause/resume,
loop pause/resume) live in the sibling modules.

Design notes:

- `kill`: tmux instances get `tmux kill-pane -t %{N}`. Non-tmux instances
  fall back to SIGTERM via tracked PID (read from
  ~/.empirica/tty_sessions/{tty_key}.json which session-init populates),
  with `--force` upgrading to SIGKILL. If we have neither tmux pane nor
  PID, we cannot reach the instance — return a clear error.

- `forget`: removes every per-instance state file under ~/.empirica/.
  Idempotent. Safe to run on already-dead instances. Does NOT touch the
  project's `.empirica/active_transaction*.json` — that lives in the
  project tree and is the project's record, not the instance's.

- `label`: writes ~/.empirica/instance_label_{id}. Empty string clears.

All operations are file-level + signal-level only — no DB writes. They
are inspectable via `ls ~/.empirica/`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from empirica.core.cockpit.tmux_socket import tmux_argv

EMPIRICA_DIR = Path.home() / ".empirica"
TTY_SESSIONS_DIR = EMPIRICA_DIR / "tty_sessions"

# What a wake types. A blank Space+Enter starts no turn (live trial 2026-10-24, Claude Code 2.1.309: tmux reported success, no turn, no
# hook), so the wake submits a short visible prompt that tool-router recognises and answers with the pending inbox. The hook keeps its
# own copy of this literal; test_wake_prompt_polls_the_inbox pins the two together.
WAKE_MARKER = "[wake]"

TMUX_INSTANCE_PATTERN = re.compile(r"^tmux_(.+)$")


def _safe_suffix(text: str) -> str:
    return text.replace("/", "-").replace("%", "")


def label_file_path(instance_id: str) -> Path:
    return EMPIRICA_DIR / f"instance_label_{_safe_suffix(instance_id)}"


def set_label(instance_id: str, label: str | None) -> str | None:
    """Write or clear the instance label. Returns the new label, or None if cleared."""
    EMPIRICA_DIR.mkdir(parents=True, exist_ok=True)
    path = label_file_path(instance_id)
    if not label:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return None
    path.write_text(label.strip() + "\n", encoding="utf-8")
    return label.strip()


def get_label(instance_id: str) -> str | None:
    path = label_file_path(instance_id)
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8").strip()
        return text.splitlines()[0].strip() if text else None
    except OSError:
        return None


def _get_pid_from_tty(instance_id: str) -> tuple[int | None, float | None]:
    """Find a PID we can signal to terminate the instance, and the start time recorded for it.

    Returns (pid, recorded_start_time). The start time is `ppid_create_time` and exists only when the chosen pid is the recorded
    ppid and session-init captured it; it is how a recycled pid is told from the process we meant (see `_verify_pid_identity`).

    session-init records both pid (the hook process — short-lived, usually
    dead by query time) and ppid (the Claude Code parent — the long-lived
    process we actually want to signal). We prefer ppid, falling back to pid
    if ppid is missing or already dead.

    Resolution order:
      1. instance_projects/{id}.json ppid → pid
      2. tty_sessions/{tty_key}.json   ppid → pid
    """

    def _start_of(data: dict, pid: int) -> float | None:
        recorded = data.get("ppid_create_time")
        if data.get("ppid") == pid and isinstance(recorded, (int, float)) and not isinstance(recorded, bool):
            return float(recorded)
        return None

    def _pick(data: dict, *, alive_only: bool) -> tuple[int | None, float | None]:
        for key in ("ppid", "pid"):
            value = data.get(key)
            if isinstance(value, int) and value > 1 and (not alive_only or _process_alive(value)):
                return value, _start_of(data, value)
        return None, None

    def _load(path: Path) -> dict | None:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    records: list[dict] = []
    inst = _load(EMPIRICA_DIR / "instance_projects" / f"{instance_id}.json")
    if inst is not None:
        records.append(inst)
        tty_key = inst.get("tty_key")
        if tty_key:
            tty = _load(TTY_SESSIONS_DIR / f"{tty_key}.json")
            if tty is not None:
                records.append(tty)

    # A live pid from EITHER record beats a dead one: an instance record whose pids have all exited used to answer first with
    # its dead ppid "as a hint", and the tty record that still named the live process was never read. A dead pid is returned
    # only when nothing is alive, so the caller can say "already dead".
    for alive_only in (True, False):
        for data in records:
            pid, start = _pick(data, alive_only=alive_only)
            if pid:
                return pid, start
    return None, None


def _psutil_create_time(pid: int) -> float | None:
    """The live process's start time (epoch secs), or None when psutil is missing or the process cannot be read."""
    try:
        import psutil

        return psutil.Process(pid).create_time()
    except Exception:
        return None


def _verify_pid_identity(pid: int, recorded_start: float | None) -> tuple[str, str]:
    """('match' | 'mismatch' | 'unverifiable', why): is the live process at `pid` the one session-init recorded?

    A pid is only a number: once the instance's process exited the kernel may hand it to an unrelated one of the user's, and
    signalling that is irreversible. 'mismatch' is KNOWN to be a different process; 'unverifiable' means the record carries no start
    time (it predates the field) or it cannot be read now (psutil missing).
    """
    if recorded_start is None:
        return "unverifiable", "no start time was recorded for it"
    live = _psutil_create_time(pid)
    if live is None:
        return "unverifiable", "its start time cannot be read (psutil missing or the process is not readable)"
    if abs(live - recorded_start) < 1.0:
        return "match", ""
    return "mismatch", f"it started at {live:.0f}, the instance's process at {recorded_start:.0f}"


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True  # it exists, owned by another user: alive, as liveness._process_alive reads it (1.18.9 sweep)
    except ProcessLookupError:
        return False
    except OSError:
        return False


@dataclass
class KillResult:
    instance_id: str
    method: str  # 'tmux' | 'sigterm' | 'sigkill' | 'unreachable'
    success: bool
    detail: str
    pid: int | None = None


@dataclass
class StopResult:
    """Result of a `stop` action — soft interrupt, recoverable."""

    instance_id: str
    success: bool
    detail: str
    method: str  # 'tmux-send-keys' | 'unreachable' | 'refused'


@dataclass
class WakeResult:
    """Result of a `wake` action — nudge an idle AI to submit a turn so
    UserPromptSubmit-stage hooks fire and surface queued pending state
    (install requests, listener arms, etc.)."""

    instance_id: str
    success: bool
    detail: str
    method: str  # 'tmux-send-keys' | 'unreachable'


# The input box's rule. A named session draws its name into it ("──── empirica-mesh-support ─"), so the rule may carry
# one run of text between single spaces and a closing run of rule characters (prop_l7desotn, Philipp's seat: named
# panes were never woken). Plain text, a short rule, or text without a closing rule is still not a rule.
_PANE_RULE = re.compile(r"^[─━]{8,}(?: \S(?:.*\S)? [─━]+)?$")
_PANE_SPINNER = re.compile(r"…\s*\(\d+[ms]")  # "Zesting… (12s", "Cogitating… (1m 5s"
_PANE_BUSY_HINTS = ("esc to interrupt", "Running…")
_PANE_CHOICE = re.compile(r"^\s*❯\s*\d+\.\s")  # "❯ 1. Yes": a dialog's selected option
_PANE_TAIL_LINES = 14
_SGR = re.compile(r"\x1b\[([0-9;]*)m")


def _all_visible_text_is_dim(raw_lines: list[str]) -> bool:
    """Whether every visible character in these lines is drawn dim (SGR 2). The first line is read from after its `❯`.

    This is what separates Claude Code's greyed prompt suggestion from text the user typed: `tmux capture-pane -e` keeps the
    styling, and a suggestion is wrapped in dim while typed text is not. Extended-colour parameters (`38;5;n`, `38;2;r;g;b`) are
    skipped as units, because the `2` inside a truecolour sequence is not the dim attribute.
    """
    seen = False
    for n, line in enumerate(raw_lines):
        dim, pos, started = False, 0, n > 0
        for m in [*_SGR.finditer(line), None]:
            chunk = line[pos : m.start() if m else len(line)]
            if not started:
                cut = chunk.find("❯")
                if cut >= 0:
                    chunk, started = chunk[cut + 1 :], True
                else:
                    chunk = ""
            if chunk.strip():
                if not dim:
                    return False
                seen = True
            if m is None:
                break
            pos = m.end()
            params = [p for p in m.group(1).split(";") if p != ""] or ["0"]
            i = 0
            while i < len(params):
                code = params[i]
                if code in ("38", "48", "58"):
                    i += (
                        3
                        if i + 1 < len(params) and params[i + 1] == "5"
                        else 5
                        if i + 1 < len(params) and params[i + 1] == "2"
                        else 1
                    )
                    continue
                if code == "0":
                    dim = False
                elif code == "2":
                    dim = True
                elif code == "22":
                    dim = False
                i += 1
    return seen


def pane_is_idle(screen: str, *, allow_suggestion: bool = False) -> tuple[bool, str]:
    """Whether a Claude Code pane is waiting for input, from the text of `tmux capture-pane -e`; (False, why) otherwise.

    Fails closed. A pane is idle only when it positively shows an EMPTY prompt inside the input box (the last `❯` line between
    two rules), with no spinner or running-tool line above it. Three things look alike to a keystroke and none may be written to:
    a running turn (its prompt box is empty too, so the spinner is what tells them apart), a half-typed draft (a Space and an
    Enter would submit it), and a permission dialog (Enter accepts the default option; its selected `❯ 1.` option is refused by
    name, and it has no empty prompt box, which the idle test requires). Only the bottom of the screen is read: the spinner and
    the box are always there, and older scrollback must not be able to hold a pane busy.

    Text at the prompt is told apart by its styling when the capture carries it: dim text is Claude Code's greyed suggestion,
    anything else is a draft. A suggestion is refused unless `allow_suggestion` (what Space+Enter does to one is being measured, not
    assumed); a draft is always refused.
    """
    raw = screen.splitlines()
    lines = [_SGR.sub("", line).rstrip() for line in raw]
    while lines and not lines[-1].strip():
        lines.pop()
        raw.pop()
    start = max(len(lines) - _PANE_TAIL_LINES, 0)
    tail, raw_tail = lines[start:], raw[start : len(lines)]
    if not tail:
        return False, "the pane is empty"
    for line in tail:
        if _PANE_SPINNER.search(line) or any(hint in line for hint in _PANE_BUSY_HINTS):
            return False, "a turn is running"
        if _PANE_CHOICE.match(line):
            return False, "a numbered choice is on screen (a permission dialog?)"
    prompts = [i for i, line in enumerate(tail) if line.lstrip().startswith("❯")]
    if not prompts:
        return False, "no input prompt is on screen"
    i = prompts[-1]
    if i == 0 or not _PANE_RULE.match(tail[i - 1].strip()):
        return False, "the prompt is not inside the input box"
    # The box runs from the prompt to the next rule: a long draft wraps onto continuation lines, which are content too.
    box = [tail[i].lstrip()[1:], *tail[i + 1 :]]
    for n, line in enumerate(box[1:], start=1):
        if _PANE_RULE.match(line.strip()):
            box = box[:n]
            break
    else:
        return False, "the prompt is not inside the input box"
    if any(line.strip() for line in box):
        if _all_visible_text_is_dim(raw_tail[i : i + len(box)]):
            if allow_suggestion:
                return True, ""
            return False, "a suggestion is shown at the prompt"
        return False, "a draft is typed at the prompt"
    return True, ""


def wake_instance(instance_id: str, *, require_idle: bool = True, allow_suggestion: bool = False) -> WakeResult:
    """Nudge an idle Claude Code session to start a turn — the remote-Enter.

    Types the short visible `WAKE_MARKER` and Enter into the target pane via `tmux send-keys`. A prompt with content starts a turn,
    which fires the UserPromptSubmit hooks (loop-install-pickup, listener-install-pickup, tool-router, ...), so any queued pending
    state, or the pending inbox, is surfaced as a system-reminder on that turn — no waiting for the user to type something. (A blank
    Space+Enter does NOT start a turn: tmux reports success and Claude Code ignores it. Measured live, 2026-10-24.)

    Used by the TUI Events button so pressing Events ON for a fresh
    instance actively triggers loop/listener install on the target AI
    rather than just writing a pending file and hoping the user prompts
    next. Closes the gap between "I clicked it" and "the AI is doing it."

    For non-tmux instances we have no shell-agnostic way to inject a
    keystroke — return unreachable. The pending file is still written
    and will fire on the user's next manual prompt (graceful degrade).

    The pane is read first and keys are sent only to one that is waiting for input (`pane_is_idle`): Typing into a
    permission dialog answers it, and into a half-typed draft it appends to and submits the draft. A pane that is busy,
    mid-draft, on a dialog, or cannot be read is refused (`method="refused"`), never written to. A refused wake is cheap: the
    queued state surfaces on that session's next prompt anyway. `require_idle=False` keeps the old unconditional send; `allow_suggestion` lets a pane showing only
    Claude Code's dim prompt suggestion be woken (see `pane_is_idle`).
    """
    if not instance_id:
        raise ValueError("instance_id required")

    m = TMUX_INSTANCE_PATTERN.match(instance_id)
    if not m:
        return WakeResult(
            instance_id=instance_id,
            success=False,
            method="unreachable",
            detail="non-tmux instance — pending request will fire on next user prompt",
        )

    pane_n = m.group(1)
    if shutil.which("tmux") is None:
        return WakeResult(
            instance_id=instance_id,
            success=False,
            method="unreachable",
            detail="tmux binary not found in PATH",
        )

    if require_idle:
        try:
            shot = subprocess.run(
                tmux_argv("capture-pane", "-e", "-p", "-t", f"%{pane_n}"),
                capture_output=True,
                text=True,
                timeout=3,
            )
        except subprocess.TimeoutExpired:
            return WakeResult(
                instance_id, False, "not woken: the pane cannot be read (capture-pane timed out)", "refused"
            )
        if shot.returncode != 0:
            why = (shot.stderr or "").strip() or "<no stderr>"
            return WakeResult(instance_id, False, f"not woken: the pane cannot be read ({why})", "refused")
        idle, reason = pane_is_idle(shot.stdout or "", allow_suggestion=allow_suggestion)
        if not idle:
            return WakeResult(instance_id, False, f"not woken: {reason}", "refused")

    try:
        result = subprocess.run(
            tmux_argv("send-keys", "-t", f"%{pane_n}", WAKE_MARKER, "Enter"),
            capture_output=True,
            text=True,
            timeout=3,
        )
    except subprocess.TimeoutExpired:
        return WakeResult(
            instance_id=instance_id,
            success=False,
            method="tmux-send-keys",
            detail="tmux send-keys timed out",
        )

    if result.returncode == 0:
        return WakeResult(
            instance_id=instance_id,
            success=True,
            method="tmux-send-keys",
            detail=f"sent the wake marker to pane %{pane_n}",
        )
    stderr = (result.stderr or "").strip() or "<no stderr>"
    return WakeResult(
        instance_id=instance_id,
        success=False,
        method="tmux-send-keys",
        detail=f"tmux send-keys returned {result.returncode}: {stderr}",
    )


def stop_instance(instance_id: str, key: str = "Escape") -> StopResult:
    """Send a soft interrupt to a running Claude — the remote-spacebar.

    For tmux instances: `tmux send-keys -t %N <key>`. The default Escape
    matches Claude Code's interrupt key (stops generation without killing
    the process). The Claude instance survives — only the current turn is
    interrupted.

    For non-tmux instances we have no shell-agnostic way to inject a
    keystroke into the TTY; return unreachable. This is recoverable: the
    user can interrupt manually in that terminal.
    """
    if not instance_id:
        raise ValueError("instance_id required")

    m = TMUX_INSTANCE_PATTERN.match(instance_id)
    if not m:
        return StopResult(
            instance_id=instance_id,
            success=False,
            method="unreachable",
            detail="non-tmux instance — interrupt manually in that terminal",
        )

    pane_n = m.group(1)
    if shutil.which("tmux") is None:
        return StopResult(
            instance_id=instance_id,
            success=False,
            method="unreachable",
            detail="tmux binary not found in PATH",
        )

    try:
        result = subprocess.run(
            tmux_argv("send-keys", "-t", f"%{pane_n}", key),
            capture_output=True,
            text=True,
            timeout=3,
        )
    except subprocess.TimeoutExpired:
        return StopResult(
            instance_id=instance_id,
            success=False,
            method="tmux-send-keys",
            detail="tmux send-keys timed out",
        )

    if result.returncode == 0:
        return StopResult(
            instance_id=instance_id,
            success=True,
            method="tmux-send-keys",
            detail=f"sent {key} to pane %{pane_n}",
        )
    stderr = (result.stderr or "").strip() or "<no stderr>"
    return StopResult(
        instance_id=instance_id,
        success=False,
        method="tmux-send-keys",
        detail=f"tmux send-keys returned {result.returncode}: {stderr}",
    )


def _kill_via_tmux(instance_id: str, pane_n: str) -> KillResult:
    if shutil.which("tmux") is None:
        return KillResult(instance_id, "tmux", False, "tmux binary not found in PATH")
    try:
        result = subprocess.run(
            tmux_argv("kill-pane", "-t", f"%{pane_n}"),
            capture_output=True,
            text=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        return KillResult(instance_id, "tmux", False, "tmux kill-pane timed out after 5s")

    if result.returncode == 0:
        return KillResult(instance_id, "tmux", True, f"tmux pane %{pane_n} killed")
    stderr = (result.stderr or "").strip() or "<no stderr>"
    return KillResult(instance_id, "tmux", False, f"tmux kill-pane returned {result.returncode}: {stderr}")


def _kill_via_signal(instance_id: str, force: bool) -> KillResult:
    pid, recorded_start = _get_pid_from_tty(instance_id)
    if pid is None:
        return KillResult(
            instance_id,
            "unreachable",
            False,
            "no tracked PID for this instance — kill the terminal manually, then `empirica instance forget`",
            pid=None,
        )

    if not _process_alive(pid):
        return KillResult(instance_id, "sigterm", True, f"process {pid} already dead", pid=pid)

    identity, why = _verify_pid_identity(pid, recorded_start)
    if identity == "mismatch":
        # Known to be somebody else's process: --force does not override this.
        return KillResult(
            instance_id,
            "unreachable",
            False,
            f"pid {pid} is no longer this instance's process ({why}) — not signalling",
            pid=pid,
        )
    if identity == "unverifiable" and not force:
        return KillResult(
            instance_id,
            "unreachable",
            False,
            f"cannot confirm pid {pid} is this instance's process ({why}) — not signalling. Pass --force to signal it anyway, or kill the terminal manually",
            pid=pid,
        )

    sig = signal.SIGKILL if force else signal.SIGTERM
    method = "sigkill" if force else "sigterm"
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return KillResult(instance_id, method, True, f"process {pid} disappeared", pid=pid)
    except PermissionError as e:
        return KillResult(instance_id, method, False, f"permission denied killing pid {pid}: {e}", pid=pid)

    # SIGTERM is not always immediate — give the process a moment.
    if not force:
        for _ in range(10):
            time.sleep(0.1)
            if not _process_alive(pid):
                return KillResult(instance_id, "sigterm", True, f"pid {pid} terminated", pid=pid)
        return KillResult(
            instance_id,
            "sigterm",
            True,
            f"sent SIGTERM to {pid} (still alive after 1s — use --force for SIGKILL)",
            pid=pid,
        )

    return KillResult(instance_id, "sigkill", True, f"sent SIGKILL to {pid}", pid=pid)


def kill_instance(instance_id: str, force: bool = False) -> KillResult:
    """Terminate an instance. tmux pane for tmux_*, signal for others."""
    if not instance_id:
        raise ValueError("instance_id required")

    m = TMUX_INSTANCE_PATTERN.match(instance_id)
    if m:
        return _kill_via_tmux(instance_id, m.group(1))

    return _kill_via_signal(instance_id, force=force)


# ─── forget ────────────────────────────────────────────────────────────────

# File patterns that hold per-instance state. The braces are filled with
# instance_id (sanitized). Both .json and bare-flag forms.
_FORGET_PATTERNS = (
    "instance_projects/{id}.json",
    "sentinel_paused_{id}",
    # NB: loops_{id}.json is intentionally NOT forgotten with a seat — loops are
    # PRACTICE-keyed now (loops_{ai_id}.json). Forgetting an ephemeral seat must
    # not delete the practice's loop registry (it'd be a foot-gun if `instance
    # forget` were ever called with an ai_id). Loops are removed via
    # `loop unregister`, not seat teardown.
    "active_session_{id}",
    "hook_counters_{id}.json",
    "context_usage_{id}.json",
    "cortex_remote_cache_{id}.json",
    "pre_tx_calls_{id}.json",
    "instance_label_{id}",
)

_LOOP_PAUSE_PATTERN = "loop_paused_{id}_*"


@dataclass
class ForgetResult:
    instance_id: str
    removed: list[str]
    skipped: list[str]


def forget_instance(instance_id: str) -> ForgetResult:
    """Remove every per-instance state file from ~/.empirica/.

    Idempotent. Project-tree state (.empirica/active_transaction_*.json) is
    NOT touched — that's the project's record, not the instance's.
    """
    if not instance_id:
        raise ValueError("instance_id required")
    safe_id = _safe_suffix(instance_id)
    removed: list[str] = []
    skipped: list[str] = []

    for pattern in _FORGET_PATTERNS:
        path = EMPIRICA_DIR / pattern.format(id=safe_id)
        if path.exists():
            try:
                path.unlink()
                removed.append(str(path.relative_to(EMPIRICA_DIR)))
            except OSError as e:
                skipped.append(f"{path.relative_to(EMPIRICA_DIR)}: {e}")

    # Loop pause sidecars carry an extra _{loop_name} suffix — glob them.
    for path in EMPIRICA_DIR.glob(_LOOP_PAUSE_PATTERN.format(id=safe_id)):
        try:
            path.unlink()
            removed.append(str(path.relative_to(EMPIRICA_DIR)))
        except OSError as e:
            skipped.append(f"{path.relative_to(EMPIRICA_DIR)}: {e}")

    return ForgetResult(instance_id=instance_id, removed=removed, skipped=skipped)


@dataclass
class RebindResult:
    instance_id: str
    success: bool
    pid: int | None
    detail: str


def rebind_instance(instance_id: str) -> RebindResult:
    """Re-stamp an instance's captured pid/ppid + start time from its live
    process, matched by ``EMPIRICA_INSTANCE_ID``.

    Lets a resumed or manually-restarted instance refresh its record without
    running a transaction (the only other refresh path) — and unlike
    ``forget``/``prune`` it re-registers rather than deletes. No-op failure
    when there is no record to update or no live claude process declares this
    instance_id.
    """
    if not instance_id:
        raise ValueError("instance_id required")
    from empirica.core.cockpit.liveness import live_claude_pids_by_instance

    inst_file = EMPIRICA_DIR / "instance_projects" / f"{_safe_suffix(instance_id)}.json"
    if not inst_file.exists():
        return RebindResult(instance_id, False, None, "no instance record found")

    scan = live_claude_pids_by_instance()
    if scan is None:
        return RebindResult(instance_id, False, None, "process scan unavailable (psutil missing)")
    match = scan.get(instance_id)
    if not match:
        return RebindResult(instance_id, False, None, "no live claude process declares this instance_id")

    pid, ct = match
    try:
        with open(inst_file, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        return RebindResult(instance_id, False, None, f"could not read record: {e}")

    # The live claude process IS the durable parent for the liveness signal:
    # store it as both pid and ppid (target_pid = ppid) with its start time so
    # the create_time guard matches.
    data["pid"] = pid
    data["ppid"] = pid
    data["ppid_create_time"] = ct
    data["rebound_at"] = time.time()
    try:
        with open(inst_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.chmod(inst_file, 0o600)
    except OSError as e:
        return RebindResult(instance_id, False, pid, f"could not write record: {e}")

    return RebindResult(instance_id, True, pid, f"rebound to live pid {pid}")


__all__ = [
    "ForgetResult",
    "KillResult",
    "RebindResult",
    "StopResult",
    "forget_instance",
    "get_label",
    "kill_instance",
    "rebind_instance",
    "set_label",
    "stop_instance",
]
