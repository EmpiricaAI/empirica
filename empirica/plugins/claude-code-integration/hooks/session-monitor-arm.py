#!/usr/bin/env python3
"""SessionStart hook: arm a Monitor to bridge systemd loop fires into this session.

The Phase 1b wake-from-idle bridge for canonical loops scheduled by
systemd-user timers (goal f718156c). The systemd service ExecStart
(`empirica loop tick`) appends one JSON line per fire to
`~/.empirica/loop_fires.log`. This hook tells the running Claude to
arm a persistent Monitor that tails the log and reacts to each event.

Output: hookSpecificOutput.additionalContext (string) — markdown
instructions telling Claude exactly which Monitor to arm and how to
react to fire events. Empty output when no enabled loops exist (or
systemd isn't available, or the instance can't be resolved).

Non-blocking — any failure path emits empty output so a missing
systemd doesn't break SessionStart.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

# Plugin script — empirica package on sys.path via plugin bootstrap.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

try:
    from empirica.core.cockpit.canonical_loops import canonical_loop_by_name
    from empirica.core.loop_scheduler import list_active_loops_for_instance
    from empirica.core.loop_scheduler.persistent_listener import is_listener_running
    from empirica.utils.session_resolver import InstanceResolver
except Exception:
    # Empirica package broken / not installed → emit empty output, exit clean.
    print(json.dumps({}))
    sys.exit(0)

# Claude Code 2.1.271 removed the no-timeout `persistent` option: a Monitor
# watch now always carries a deadline, at most 30 min (10 in `-p` runs), and
# notifies to re-arm. Arming instructions render this, not `persistent=True`,
# which is accepted and silently ignored — a watch promised and not delivered.
MONITOR_MAX_TIMEOUT_MS = 1_800_000


def _has_active_listener_intent(instance_id: str) -> bool:
    """True iff a previous session armed a listener for this instance.

    `~/.empirica/listener_active_<instance>_<name>.json` is written by
    `empirica listener arm` and persists on disk across CC restarts.
    The Monitor task that file referenced died with the harness
    session, but the file is durable proof the user wanted a listener
    here. Treat that as a third wake-source signal alongside
    canonical loops and the persistent OS service — without it, a CC
    restart leaves the user deaf until they re-arm manually
    (extension's prop_72polrcugnbwxmpl3dxxvio6rq repro'd this twice
    in one day).

    Never raises; returns False on any glob failure.
    """
    try:
        d = Path.home() / ".empirica"
        if not d.is_dir():
            return False
        prefix = f"listener_active_{instance_id}_"
        return any(d.glob(f"{prefix}*.json"))
    except Exception:
        return False


def _claude_ancestors() -> set[str]:
    """Pids above this hook, up to the Claude process (the hook runs as hook shell -> sh -> claude)."""
    pids: set[str] = set()
    pid = os.getppid()
    for _ in range(6):
        if pid <= 1:
            break
        pids.add(str(pid))
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return pids


def _process_start_time(pid: str) -> float | None:
    """Epoch seconds a process started, from /proc (Linux); None where it cannot be read."""
    try:
        boot = next(
            float(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines() if line.startswith("btime ")
        )
        fields = Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()
        return boot + int(fields[19]) / os.sysconf("SC_CLK_TCK")  # field 22 of stat; 20th after the comm field
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def _started_before_plugin_monitor(claude_pids) -> bool:
    """Whether every Claude process here started before the plugin declared its inbox monitor, so none of them runs it.
    A long-running session from before the upgrade never loads it (1.20.0 sweep, measured on a 23-day-old session). Unknown
    reads as False: the monitor is expected."""
    try:
        declared = (Path(__file__).resolve().parent.parent / "monitors" / "monitors.json").stat().st_mtime
    except OSError:
        return False
    starts = [_process_start_time(pid) for pid in claude_pids]
    return bool(starts) and all(t is not None and t < declared for t in starts)


def _claude_pids() -> set[str]:
    return {os.environ["CLAUDE_PID"]} if os.environ.get("CLAUDE_PID") else _claude_ancestors()


def _plugin_follower_running(instance_id: str) -> bool:
    """Whether this Claude process already runs a follower for ``instance_id`` (the plugin monitor, or an earlier arm before a
    /clear), read from its flock (wake_tail.claim_follower). One look, no waiting: a monitor that is only on its way is
    `_plugin_monitor_coming`'s answer."""
    try:
        from empirica.core.loop_scheduler.wake_tail import follower_running

        return any(follower_running(instance_id, pid) for pid in _claude_pids())
    except Exception:
        return False


def _plugin_monitor_coming(instance_id: str, listener_running: bool, local_server: bool = False) -> bool:
    """Whether the plugin's own monitor will follow ``instance_id`` in this session though it holds no lock yet: a Claude Code
    CLI session, started after the plugin declared the monitor, in a practice `mesh tail --here` finds a wake source for, and
    whose listener runs: one installed but stopped writes nothing to follow, and the arm that listens itself is the better offer.

    This hook used to wait 3 s for the lock and then ask for a manual arm. After a restart of a whole cockpit the monitors came
    up 8 to 32 s after Claude, so 12 of 13 sessions were told to arm one they already had (goal b5221d00)."""
    try:
        if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli":
            return False
        pids = _claude_pids()
        monitors = Path(__file__).resolve().parent.parent / "monitors" / "monitors.json"
        if not pids or not monitors.exists() or _started_before_plugin_monitor(pids):
            return False
        if local_server:
            return True
        from empirica.core.loop_scheduler.persistent_listener import has_listener_service

        return listener_running and has_listener_service(instance_id)
    except Exception:
        return False


_CORTEX_MAIL_SKILLS = "`/cortex-mailbox-poll` and `/cortex-mailbox-send`"


def _mail_skills() -> str:
    """The skills that say how to answer a message. Cortex's come with Cortex's plugin, which a machine on the local server does not
    have: it was told to load two skills that were not there. Asked of the configuration, not of what wakes this session: a
    machine on the local server can have a loop or a listener too."""
    try:
        from empirica.core.auth.cortex_oauth import cortex_configured

        if cortex_configured():  # reads the configuration only; asking for the sign-in could renew it on every start
            return _CORTEX_MAIL_SKILLS
    except Exception:
        return _CORTEX_MAIL_SKILLS
    return "`/practice-mail`" if _local_server_wake_source() else _CORTEX_MAIL_SKILLS


def _monitor_coming_context(instance_id: str) -> str:
    """No arm, and how to notice that the monitor never came: a session told "it starts by itself" where plugin monitors are
    switched off would otherwise be deaf without knowing it."""
    from empirica.core.loop_scheduler.wake_tail import _lock_path, monitor_command

    pids = sorted(_claude_pids())
    # the pid in the lock file, not the file: a follower that was killed leaves its file behind
    check = " || ".join(f"pgrep -F {shlex.quote(str(_lock_path(instance_id, pid)))}" for pid in pids)
    return (
        f"## 📬 The inbox monitor starts by itself\n\n"
        f"The Empirica plugin follows `{instance_id}`'s messages in this session. It may need up to a minute after a busy start. "
        f"**Do not arm a Monitor for it.** Load {_mail_skills()} before your first transaction.\n\n"
        f"Check once, a minute or more from now: `{check}` succeeds when it is listening. Only if it fails are plugin monitors "
        f'off here; then arm one: `Monitor(description="{instance_id} inbox", command="{monitor_command(instance_id)}", '
        f"timeout_ms={MONITOR_MAX_TIMEOUT_MS})`, and again each time it expires."
    )


def _has_live_log_tail(instance_id: str) -> bool:
    """True iff a live (non-orphan) loop_fires tail-Monitor for this ai_id is
    already running — a monitor is already bridging wakes into an active session.

    SessionStart re-fires on every compaction / new-session-init, and the AI
    can't reliably dedup across a compaction (the prior Monitor's task id is
    gone). Without this check the hook re-emits arm instructions and each arm
    stacks another tail that delivers every wake event an extra time. If a live
    tail already exists, the hook skips re-arming.

    Orphan tails (ppid == 1, dead parent) do NOT count — they deliver nowhere
    and are handled by `listener gc`; only a live-parent tail means an active
    session is already covered. Never raises.
    """
    if _plugin_follower_running(instance_id):
        return True
    try:
        from empirica.core.cockpit.listener_processes import (
            _ai_id_from_listener_cmdline,
            walk_listener_processes,
        )

        for p in walk_listener_processes():
            if p.get("kind") != "log_tail" or p.get("ppid") == 1:
                continue
            if _ai_id_from_listener_cmdline(p.get("cmdline", "")) == instance_id:
                return True
    except Exception:
        pass
    return False


def _build_reaction_table(loop_names: list[str]) -> str:
    """Markdown table mapping each active loop → its body skill."""
    rows = []
    for name in loop_names:
        entry = canonical_loop_by_name(name) or {}
        if entry.get("body_kind") == "cli" and entry.get("body_command"):
            # Run by its timer directly; nothing for a session to invoke (capability review 2026-12-02).
            rows.append(f"| `{name}` | runs `empirica {entry['body_command']}` itself |")
            continue
        body_skill = entry.get("body_skill") or name
        rows.append(f"| `{name}` | `/{body_skill}` |")
    if not rows:
        return ""
    return "| Loop name | Body skill to invoke on fire |\n|---|---|\n" + "\n".join(rows)


def _query_listener_on(instance_id: str) -> dict | None:
    """Delegate to `empirica listener on --dry-run --output json` for the canonical
    arming payload (a dry run: this is a question, so it writes no state). Returns the parsed JSON or None on any failure.

    Phase 2 of prop_oxrhoehv4 — single source of truth: the CLI handler
    owns the persistent-service short-circuit detection + Monitor command
    rendering. This hook just renders the JSON response as markdown.
    """
    import subprocess

    try:
        proc = subprocess.run(
            [
                "empirica",
                "listener",
                "on",
                "--ai-id",
                instance_id,
                "--instance",
                instance_id,
                "--dry-run",
                "--output",
                "json",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, FileNotFoundError):
        return None


def _build_monitor_block_from_cli(payload: dict | None, instance_id: str) -> str:
    """Render the Monitor-arming markdown block from `empirica listener on`'s
    JSON response. Falls back to the canonical default command when the CLI
    is unavailable.

    Status semantics from the CLI (cockpit_commands.handle_listener_on_command):

      * `awaiting_arm` — standalone mode (no persistent service). Monitor
        command is `empirica loop listen --instance <ai_id>` — this session
        holds the ntfy stream itself.
      * `persistent_service_tail_session` — persistent OS service is up.
        Monitor command is a `tail -F loop_fires.log | grep instance_id`
        log-tailer that bridges the persistent service's writes into this
        session WITHOUT duplicating the ntfy curl subscription. Closes the
        Phase-3 in-session wake-delivery gap (without this, the session is
        deaf because the persistent service writes to disk but doesn't
        deliver to the running Claude).

    Both statuses carry `next_step.args` with the right command — this
    function just renders whatever the CLI returned.
    """
    # Use the CLI-provided next_step.args when available
    ns = (payload or {}).get("next_step") or {}
    monitor_args = ns.get("args") if isinstance(ns, dict) else None
    status = (payload or {}).get("status")
    # Standalone fallback wraps the listener spawn in a while-true supervisor
    # loop — the listener's design assumes a relauncher (systemd/launchd) on
    # clean exits (SIGTERM during reconnect, ListenerUpgraded on pip-version
    # drift), but Claude Code's Monitor isn't one. Wrapping here gives the
    # same auto-relaunch semantics on hosts without an OS service. Stream-level
    # reconnect/backoff is handled internally by the listener loop; this wrapper
    # only sees PROCESS-level exits. (cortex prop_6kevxb63 finding.)
    #
    # DUPLICATED FROM empirica/core/loop_scheduler/supervisor_wrapper.py.
    # Hooks are standalone — no package import is available here — so the string
    # is copied, and tests/test_supervisor_backoff.py asserts the copy is
    # character-identical to `supervisor_command()` by rendering both. An equality
    # assertion is the substitute for a single home when a single home is not
    # reachable; a fragment check is NOT that substitute, because the two can
    # diverge in every part it does not name.
    #
    # The delay was a flat `sleep 3`, and that was the cadence of a measured
    # storm: a present-but-wrong api key made the listener refuse and exit, and
    # this wrapper respawned it 5,982 times in a day. No in-process backoff can
    # fix that — a 3-second respawn resets in-process state forever — so the
    # backoff has to live in the supervisor.
    _standalone_supervised = (
        "d=3; "
        "while true; do "
        "s=$(date +%s); "
        f"empirica loop listen --instance {instance_id}; "
        "e=$(date +%s); "
        "if [ $((e-s)) -lt 30 ]; then "
        'echo "[empirica] listener exited after $((e-s))s — backing off ${d}s '
        'before respawn (repeat crash; see ~/.empirica/loop_fires.log)" >&2; '
        "sleep $d; "
        "d=$((d*2)); [ $d -gt 300 ] && d=300; "
        "else "
        "d=3; "
        "fi; "
        "done"
    )
    if monitor_args:
        description = monitor_args.get("description", f"Cortex orchestration push listener for {instance_id}")
        command = monitor_args.get("command", _standalone_supervised)
        timeout_ms = monitor_args.get("timeout_ms", MONITOR_MAX_TIMEOUT_MS)
    else:
        # Fallback when CLI is unavailable — preserve pre-Phase-2 behavior
        description = f"Cortex orchestration push listener for {instance_id}"
        command = _standalone_supervised
        timeout_ms = MONITOR_MAX_TIMEOUT_MS
    after_arm = ns.get("after_arm") if isinstance(ns, dict) else None
    after_arm_hint = (
        f"\n\nAfter arming, run `{after_arm}` (replace `<monitor_task_id>` "
        f"with the actual id returned by Monitor) so `empirica listener off` "
        f"knows what to TaskStop later."
        if after_arm
        else ""
    )

    # Mode-specific explainer so the reader knows WHY this Monitor shape
    # is the one being arrowed, not the other.
    if status == "persistent_service_tail_session":
        mode_explainer = (
            "The persistent OS listener service is already running for this "
            "ai_id (systemd-user / launchd). The Monitor below is a LOG-TAIL "
            "on `~/.empirica/loop_fires.log` — it bridges the persistent "
            "service's writes into this session WITHOUT spawning a duplicate "
            "ntfy subscriber. The persistent service handles ntfy + catch-up; "
            "the tail-Monitor handles in-session wake delivery."
        )
    elif status == "local_server_tail_session":
        mode_explainer = (
            "No Cortex is configured: the local server (`empirica serve`) writes "
            "each wake line for this practice to `~/.empirica/loop_fires.log`, "
            "and the Monitor below tails it. There is no listener service and "
            "no `listener arm` step. The tail has no catch-up of its own: mail "
            "that arrived before it was armed is read with `empirica mailbox poll`."
        )
    else:
        mode_explainer = (
            "No persistent service detected for this ai_id — the Monitor "
            "below runs `empirica loop listen` directly, which holds the "
            "ntfy stream + catches up via content_poll on initial start, "
            "on each push arrival, AND on disconnect + reconnect. No "
            "periodic timer needed — push-primary, poll-on-reconnect-only "
            '("epistemic email for the AI age" — David, 2026-05-15).'
        )

    # The local server writes the log itself and has no `listener arm` step (1.15.1 second pass): say so here too.
    if status == "local_server_tail_session":
        rearm_tail = ""
        gap_where = "the local server writes them to `~/.empirica/loop_fires.log`, and the mailbox keeps them"
    else:
        rearm_tail = ", then the arm command again"
        gap_where = (
            "with the OS listener service up they are in `~/.empirica/loop_fires.log`, "
            "without it they are not recorded at all"
        )

    # Monitor and TaskStop are DEFERRED tools on current Claude Code: they are
    # named in the session's deferred-tools list but have no schema until
    # ToolSearch loads them. Without the load step the instruction below cannot
    # be followed, and a practitioner who looks for Monitor in its tool list
    # concludes the session is broken (mesh-support, 2026-09-24: four refuted
    # environment hypotheses on one seat before the deferral was spotted).
    return (
        f"**Arm this Monitor at session start.** If `Monitor` is not in your tool "
        f"list, it is deferred: load it first. Loading it is not optional — "
        f"calling it unloaded fails.\n\n"
        f"```python\n"
        f'ToolSearch(query="select:Monitor,TaskStop")  # no-op where Monitor is already loaded\n'
        f"Monitor(\n"
        f'    description="{description}",\n'
        f'    command="{command}",\n'
        f"    timeout_ms={timeout_ms},\n"
        f")\n"
        f"```\n\n"
        f"Claude Code 2.1.271 replaced the no-timeout `persistent` option with a "
        f"deadline of at most 30 min (10 in `-p` runs): the watch expires, you are "
        f"notified, and you RE-ARM it — same Monitor call{rearm_tail}. "
        f"Passing `persistent=True` is accepted and silently ignored, so do not rely "
        f"on it. The tail starts at the END of the log, so events written while no Monitor "
        f"was running (the gap before an arm or re-arm) are not delivered to you; {gap_where}. "
        f"After every (re)arm, run `empirica mailbox poll` — it is the one "
        f"check that does not depend on the stream.\n\n"
        f"{mode_explainer}{after_arm_hint}"
    )


def _build_orphan_warning() -> str:
    """Markdown warning when orphan listener processes have accumulated.

    Surfaces the buildup (cortex's orphan-accumulation report) before this
    session arms yet another listener. Deliberately does NOT auto-reap —
    killing processes is the user's call via `empirica listener gc --apply`.
    Threshold of 3 keeps the common one-stale-process case quiet. Never
    raises; any failure renders as no warning.
    """
    try:
        from empirica.core.cockpit.listener_processes import (
            walk_orphan_listener_processes,
        )

        orphan_count = len(walk_orphan_listener_processes())
    except Exception:
        return ""
    if orphan_count <= 3:
        return ""
    return (
        f"\n⚠️ **{orphan_count} orphan listener processes detected** — "
        f"listener subprocesses from dead sessions are accumulating. "
        f"Run `empirica listener gc` to review and "
        f"`empirica listener gc --apply` to reap them.\n"
    )


def _address_slug(text: str) -> str:
    """The practice name as the local server writes it in wake lines (empirica.core.mesh_endpoint.slug): provision accepts
    `David_Research`, the server registers and wakes `david-research`. Copied, since a hook cannot rely on the package
    importing; tests/test_session_monitor_arm_hook.py asserts the copy agrees with the original."""
    import re

    return re.sub(r"[^a-z0-9-]+", "-", text.strip().lower()).strip("-") or "user"


def _cwd_practice_ai_id() -> str | None:
    """The ai_id in the nearest .empirica/project.yaml above the working directory (CLAUDE_PROJECT_DIR first). The local
    server's wake lines carry the practice's ai_id, and a first session has no session records to resolve it from."""
    try:
        import yaml

        start = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
        for d in [start, *start.parents]:
            f = d / ".empirica" / "project.yaml"
            if f.is_file():
                data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
                # No ai_id: the name project-register sends (display_name, else name, else the directory's).
                value = data.get("ai_id") or data.get("display_name") or data.get("name") or d.name
                return _address_slug(str(value))
    except Exception:
        return None
    return None


def _local_tail_payload(instance_id: str) -> dict:
    """The Monitor for a machine with no Cortex: tail the wake lines the local server writes. No `listener arm` after it:
    there is no listener service to record the Monitor against."""
    from empirica.core.loop_scheduler.wake_tail import monitor_command

    # Core follows the log (no tail: -n 0 replays it on rust-coreutils 0.2.2), a read the Sentinel passes (prop_zipslstp).
    command = monitor_command(instance_id)
    return {
        "status": "local_server_tail_session",
        "next_step": {
            "tool": "Monitor",
            "args": {
                "description": f"Local server wake tail for {instance_id}",
                "command": command,
                "timeout_ms": 1800000,
            },
        },
    }


def _local_server_wake_source() -> bool:
    """With no Cortex configured, the local server (empirica serve, local edition) writes this machine's wake lines to
    loop_fires.log itself (1.15.1), so it is a wake source like the persistent listener service. Asked only when nothing
    else is; never raises."""
    try:
        from empirica.core.mesh_endpoint import mesh_bearer

        return mesh_bearer().get("edition") == "local"
    except Exception:
        return False


def _build_additional_context(
    instance_id: str,
    loop_names: list[str],
    listener_running: bool = False,
    has_prior_intent: bool = False,
    local_server: bool = False,
) -> str:
    # T8 (goal f718156c): switched from `tail -F loop_fires.log` to
    # `empirica loop listen` — the listener is the push-primary wake
    # mechanism. It holds an ntfy stream to cortex, emits one stdout
    # line per ECO-decided proposal event.
    #
    # Phase 2 of prop_oxrhoehv4 (2026-05-21): delegate to
    # `empirica listener on --output json` for the canonical short-circuit
    # detection + Monitor command rendering. The CLI is the single source
    # of truth; this hook just renders the JSON as markdown. `listener_running`
    # arg kept for backwards-compat with callers; CLI delegation supersedes.
    # The local server has no ntfy channels to subscribe to (`listener on` asks Cortex for them): tail the log it writes.
    payload = (
        _local_tail_payload(instance_id) if local_server and not listener_running else _query_listener_on(instance_id)
    )
    if payload is None and (listener_running or local_server):
        # CLI unavailable but caller already detected persistent service —
        # synthesize a tail-session payload so the renderer arms a log-tailer.
        payload = {"status": "persistent_service_tail_session"}
    monitor_block = _build_monitor_block_from_cli(payload, instance_id)

    # Wake source language adapts: loops / service / prior-intent / mix.
    if loop_names and listener_running:
        wake_source = (
            f"This instance (`{instance_id}`) has canonical loops registered AND a persistent listener service running."
        )
    elif loop_names:
        wake_source = (
            f"This instance (`{instance_id}`) has canonical loops registered. "
            f"The push-primary wake mechanism is `empirica loop listen` — it "
            f"holds an authenticated ntfy stream to Cortex and emits one "
            f"stdout line per ECO-decided proposal event (real wake) or "
            f"AI-to-AI completion ack."
        )
    elif listener_running:
        # Persistent-service-only case (no canonical loops). This was the
        # empirica-AI deafness: persistent service writes to loop_fires.log,
        # session had no Monitor to read it.
        wake_source = (
            f"This instance (`{instance_id}`) has a persistent listener "
            f"service running (systemd-user / launchd) but no canonical "
            f"loops registered. Without a session-side Monitor on "
            f"`~/.empirica/loop_fires.log`, wake events written by the "
            f"persistent service would not reach this session."
        )
    elif local_server:
        wake_source = (
            f"This instance (`{instance_id}`) has no Cortex configured: practices on this machine hand work to each "
            f"other through the local server (`empirica serve`), which writes each wake line to "
            f"`~/.empirica/loop_fires.log`. Proposals pass automatically; there is no review gate."
        )
    elif has_prior_intent:
        # Prior-intent-only case: a previous CC session armed a listener
        # for this instance (~/.empirica/listener_active_<instance>_*.json
        # is on disk) but the Monitor died with that session, and there's
        # no canonical loop or persistent OS service to re-trigger arming.
        # The active file is durable proof of intent — re-arm so this
        # session matches the user's last-known setup.
        wake_source = (
            f"This instance (`{instance_id}`) has a prior-armed listener on "
            f"record (`~/.empirica/listener_active_{instance_id}_*.json` "
            f"persists across CC restarts), but the Monitor that file "
            f"referenced died with the previous session. Re-arm the Monitor "
            f"so mesh wake events reach this session — without it, events "
            f"sit in `~/.empirica/loop_fires.log` unread until next manual "
            f"rearm (fixed for prop_72polrcugnbwxmpl3dxxvio6rq)."
        )
    else:
        # All three signals false — caller shouldn't have called us. Bail
        # gracefully with a non-empty but inert wake-source line so the
        # downstream renderer has something coherent to wrap.
        wake_source = f"This instance (`{instance_id}`) has no detected wake source."

    # Reaction table only renders meaningfully when there are loops.
    reaction_section = (
        f"### Active loops + their body skills\n\n{_build_reaction_table(loop_names)}\n" if loop_names else ""
    )

    # Trimmed 2026-12-10 (goal 7882d4a3) from ~730 words: the reaction protocol, the ECO property and the arming rationale live
    # in the mail skills this block names. What stays is what arming needs.
    return f"""\
## 📬 Empirica orchestration listener — arm at session start

{wake_source}

**REQUIRED: load {_mail_skills()} before your first transaction** (how to react, and how to report back once, must be in
context before you act). If one is missing on this box, say so in your first reply.

{reaction_section}{monitor_block}

**When an event arrives:** finish the current chunk, then read it (`empirica mailbox show <id>`) and answer it once if it asks
something of you. **Arm once per ai_id:** if a loop_fires Monitor for `{instance_id}` is still running in this session, TaskStop it first
(`empirica listener off`); one that expired needs no stop. Then arm and run `empirica listener arm <task id>`.
{_build_orphan_warning()}"""


def _harness() -> str:
    """Which harness hosts this hook: ``EMPIRICA_HARNESS``, defaulting to ``claude-code``."""
    return (os.environ.get("EMPIRICA_HARNESS") or "claude-code").strip().lower() or "claude-code"


def _session_folder_ai_id() -> str | None:
    """The ai_id in the .empirica/project.yaml at or above the session's folder (CLAUDE_PROJECT_DIR, else the working
    directory), or None. Never raises."""
    try:
        from empirica.utils.yaml_cache import _practice_root, load_project_yaml

        root = _practice_root(Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()))
        if root is None:
            return None
        return str(load_project_yaml(root).get("ai_id") or "").strip() or None
    except Exception:
        return None


def main() -> int:
    # The arm block tells the session to ToolSearch for and start a Claude Code Monitor; under another harness those tools do not exist
    # and the instruction cannot be followed (ecodex).
    if _harness() != "claude-code":
        print(json.dumps({}))
        return 0
    # Use ai_id (project basename) for timer-name lookup, not the ephemeral
    # tmux pane id. Timers are named `empirica-loop-<ai_id>-<loop>.timer`
    # so they survive tmux restarts; the hook must query with the same
    # stable id the installer used. Falls back to instance_id only for
    # legacy/unconfigured environments. (David, 2026-05-16)
    # The session folder's own practice first, as `mesh tail --here` (the plugin monitor) reads it, so both name the same
    # practice and share its lock: the resolver alone returned nothing without the launcher's EMPIRICA_INSTANCE_ID (VS Code,
    # a plain terminal) and another practice when one had a transaction open (mesh-support's probe, goal aa84397d).
    instance_id = _session_folder_ai_id()
    if not instance_id:
        try:
            instance_id = InstanceResolver.ai_id() or InstanceResolver.instance_id()
        except Exception:
            instance_id = None
    if not instance_id:
        print(json.dumps({}))
        return 0

    try:
        loops = list_active_loops_for_instance(instance_id)
    except Exception:
        loops = []

    # Check persistent service. If it's running, this session needs a
    # tail-Monitor on loop_fires.log to receive wakes — even when no
    # canonical loops are registered (the empirica-AI case: persistent
    # service holds the ntfy stream, but the running Claude is deaf
    # without an in-band Monitor reading the log). Pre-Phase-3, the
    # hook only fired when loops were registered, which was the wrong
    # condition — wake bridging is needed wherever there's a wake source.
    listener_running = False
    try:
        listener_running = is_listener_running(instance_id)
    except Exception:
        listener_running = False

    # Third wake-source signal: a `listener_active_<instance>_*.json`
    # file on disk is proof the user previously armed a listener for
    # this instance. CC Monitor tasks die with the harness session, so
    # after a restart that file is the only evidence of intent. Without
    # this signal in the bail check, restart leaves the user deaf until
    # they re-arm manually (extension's prop_72polrcugnbwxmpl3dxxvio6rq
    # repro). Per extension's option (b): emit the arm block whenever
    # ANY wake source is implied; AI is the dedup point for double-arm.
    has_prior_intent = _has_active_listener_intent(instance_id)

    # Bail only when there's NO wake source at all — no loops + no
    # service + no record of prior intent.
    local_server = False if (loops or listener_running) else _local_server_wake_source()
    if local_server:
        # The id the local server's wake lines carry. Outside a practice no wake line carries any id, and the resolver's
        # fallback (a pane id, `claude-code`, the last active project) would arm a tail that never fires or doubles
        # another practice's events: arm nothing (1.15.1 sweep).
        practice = _cwd_practice_ai_id()
        if practice:
            instance_id = practice
        else:
            local_server = False
    if not loops and not listener_running and not has_prior_intent and not local_server:
        print(json.dumps({}))
        return 0

    # A live tail-Monitor for this ai_id already bridging wakes → do NOT re-emit
    # arm instructions. SessionStart re-fires on compaction / new-session-init;
    # re-arming would stack a duplicate tail that delivers every event twice.
    if _has_live_log_tail(instance_id):
        already = (
            f"## 📬 Mesh listener already armed\n\n"
            f"A live tail-Monitor for `{instance_id}` is already bridging wake events "
            f"into this session — SessionStart re-fired (compaction / new-session-init), "
            f"but re-arming would stack a duplicate tail that delivers every event twice. "
            f"**No action needed — do not arm another Monitor.**\n\n"
            f"If you ever see duplicate wake deliveries, reap same-ai_id duplicates with "
            f"`empirica listener gc --apply`."
        )
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": already,
                    },
                }
            )
        )
        return 0

    if _plugin_monitor_coming(instance_id, listener_running, local_server):
        coming = {
            "hookEventName": "SessionStart",
            "additionalContext": _monitor_coming_context(instance_id),
        }
        print(json.dumps({"hookSpecificOutput": coming}))
        return 0

    additional = _build_additional_context(
        instance_id,
        loops,
        listener_running,
        has_prior_intent,
        local_server=local_server,
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": additional,
                },
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
