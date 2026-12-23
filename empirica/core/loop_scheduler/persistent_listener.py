"""Persistent listener service — install `empirica loop listen` as an OS-level service.

The existing systemd.py / launchd.py modules install **periodic-timer** services
(oneshot ExecStart=`empirica loop tick`). This module installs a **persistent**
service (Restart=always / KeepAlive=true ExecStart=`empirica loop listen`) so
the ntfy SSE subscription stays alive even when no Claude session is open.

Without this, wake events accumulate in cortex inbox + ntfy 24h cache until a
Claude session opens — pull-when-session-starts, violating the push-primary
substrate claim.

Closes prop_flrtxxn32japbazq5awqydxbdy (cortex AI, 2026-05-18).

Cross-platform via the same OS-detection pattern as get_loop_scheduler():
  - Linux / WSL2 → systemd-user .service (Restart=always)
  - WSL2 whose user manager runs but whose bus WSLg hides → a system unit with User=<person> ('systemd-system',
    1.20): installed once with sudo, then read without it
  - macOS        → launchd LaunchAgent .plist (KeepAlive=true, RunAtLoad=true)
  - Windows      → not supported v1; hint at WSL2

Public API:
  PersistentListenerService(empirica_bin="empirica")
    .install(ai_id)        → install + start the listener service
    .uninstall(ai_id)      → stop + remove
    .status(ai_id)         → ListenerStatus(installed, active, …)
    .is_running(ai_id)     → bool — used by session-monitor-arm to skip Monitor

  install_listener_for(ai_id, empirica_bin=None)   — convenience
  uninstall_listener_for(ai_id)                    — convenience
  listener_status_for(ai_id)                       — convenience
  is_listener_running(ai_id)                       — never raises (safe for hooks)
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


# ─── Helpers (mirror systemd.py conventions) ────────────────────────────


def _safe(s: str) -> str:
    """Sanitize ai_id for filesystem-safe service naming."""
    return "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in s) or "default"


def _unit_name(ai_id: str) -> str:
    """e.g. 'empirica-listener-cortex' for ai_id='cortex'."""
    return f"empirica-listener-{_safe(ai_id)}"


def _systemd_user_dir() -> Path:
    """User-scoped systemd unit directory; created if missing."""
    p = Path.home() / ".config" / "systemd" / "user"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _launchd_agents_dir() -> Path:
    """User-scoped launchd agents directory (macOS); created if missing."""
    p = Path.home() / "Library" / "LaunchAgents"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _logs_dir() -> Path:
    """~/.empirica/logs directory for listener service stdout/stderr."""
    p = Path.home() / ".empirica" / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _systemctl(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    """Run `systemctl --user <args>` with a 5s timeout. Never raises unless `check=True`: a timeout or a missing systemctl
    comes back as returncode ``LAUNCHCTL_TIMEOUT`` (the same not-a-real-exit code), which status() reads as uncertain
    (sweep C2, goal 4c935e3b)."""
    try:
        return subprocess.run(
            ["systemctl", "--user", *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=check,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        if check:
            raise
        return subprocess.CompletedProcess(
            ["systemctl", "--user", *args], LAUNCHCTL_TIMEOUT, "", f"{type(e).__name__}: {e}"
        )


def _systemctl_system(*args: str) -> subprocess.CompletedProcess:
    """Run `systemctl <args>` in the system scope (reads need no root). Never raises; a timeout or a missing systemctl
    comes back as returncode ``LAUNCHCTL_TIMEOUT``."""
    try:
        return subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=5, check=False)
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return subprocess.CompletedProcess(["systemctl", *args], LAUNCHCTL_TIMEOUT, "", f"{type(e).__name__}: {e}")


#: The system scope's unit directory (a module value so a test can point it at tmp_path).
SYSTEMD_SYSTEM_DIR = Path("/etc/systemd/system")


def _is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _username() -> str:
    import getpass

    return getpass.getuser()


def _user_manager_running_without_bus() -> bool:
    """The WSL2 case the system fallback is for: systemd is init and this person's user manager runs
    (``user@<uid>.service`` active in the system scope), but ``systemctl --user`` cannot reach its bus because WSLg's
    runtime directory is mounted over /run/user/<uid> for every session (mesh-support, measured on a WSL2 box,
    2026-12-17). Kept this narrow on purpose: a CI runner or container with systemd but no user manager stays
    'unavailable', so nothing there reaches for /etc."""
    if not sys.platform.startswith("linux") or shutil.which("systemctl") is None or _pid1_name() != "systemd":
        return False
    r = _systemctl_system("is-active", f"user@{os.getuid()}.service")
    return (r.stdout or "").strip() == "active"


#: The return code _launchctl gives a call that timed out or could not run: the answer is unknown, not "not running".
#: Neither an exit status (0-255) nor a signal (negative), so no launchctl run can return it; 124 could (goal 24979a81).
LAUNCHCTL_TIMEOUT = 256


def _launchctl(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    """Run `launchctl <args>` with a 5s timeout. Never raises unless `check=True`: a timeout (it raised TimeoutExpired out of
    stop(), 1.16.0 sweep) or a missing launchctl comes back as returncode ``LAUNCHCTL_TIMEOUT``, which callers read as
    unknown."""
    try:
        return subprocess.run(
            ["launchctl", *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=check,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        if check:
            raise
        return subprocess.CompletedProcess(["launchctl", *args], LAUNCHCTL_TIMEOUT, "", f"{type(e).__name__}: {e}")


# ─── Capability probes ──────────────────────────────────────────────────


def is_systemd_available() -> bool:
    """True if systemctl --user can connect to its session bus on this host."""
    if shutil.which("systemctl") is None:
        return False
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-system-running"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return "Failed to connect to bus" not in (r.stderr or "")
    except Exception:
        return False


def _pid1_name() -> str:
    """The name of PID 1 ('systemd' when systemd is the init), or '' when it cannot be read."""
    try:
        return Path("/proc/1/comm").read_text().strip()
    except OSError:
        return ""


def service_unavailable_reason() -> str:
    """Why no persistent service can be installed on this host, in words that say what to do.

    'Linux/WSL2 needs systemd-user' read as 'turn systemd on' to a WSL2 user whose systemd was already running: there the
    user manager can lack its bus because WSLg holds /run/user/<uid> (mesh-support prop_aej3z5fgu5at5j47bpzmoghrom).
    """
    if sys.platform == "darwin":
        return "macOS needs launchctl on PATH."
    if sys.platform.startswith("win"):
        return "Windows-native is not supported: use WSL2 with systemd on."
    if shutil.which("systemctl") is None:
        return "systemctl was not found: Linux needs systemd (on WSL2, set [boot] systemd=true in /etc/wsl.conf)."
    # An unreadable /proc/1 (hidepid, a sandbox) is not 'systemd is off': that gave wrong advice where systemd runs.
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-system-running"], capture_output=True, text=True, timeout=2, check=False
        )
        err = (r.stderr or "").strip()
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    pid1 = _pid1_name()
    # PID 1 when it can be read; when it cannot (hidepid, a sandbox), systemctl's own words decide (1.19.1 second pass).
    if (pid1 and pid1 != "systemd") or (not pid1 and "has not been booted with systemd" in err):
        return (
            "systemd is not running as init. On WSL2, set [boot] systemd=true in /etc/wsl.conf, then run `wsl --shutdown` "
            "from Windows and reopen the distro."
        )
    if "Failed to connect to bus" in err:
        runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        return (
            f"systemd is running, but `systemctl --user` cannot reach your user manager's bus ({runtime}/bus is not visible). On "
            "WSL2 this happens when WSLg's runtime directory is mounted over that path: the manager still runs, but every "
            "session on the machine sees WSLg's directory instead, the person's own terminal included (measured on a WSL2 box, "
            "2026-12-17). Do not restart user@<uid>: it stops the services the manager runs. When the user manager runs, "
            "`empirica listener on` installs a system service under your account instead (one sudo command); otherwise the "
            "listener runs only while a Claude Code session is open."
        )
    return f"`systemctl --user` did not answer: {err or 'no output'}."


def is_launchd_available() -> bool:
    """True on macOS when launchctl is on PATH."""
    return sys.platform == "darwin" and shutil.which("launchctl") is not None


# ─── Templates ──────────────────────────────────────────────────────────


# StartLimit* is a CIRCUIT BREAKER, and it is deliberately not tuned to this
# service's known failure modes — its job is to bound self-exit guards that do not
# exist yet.
#
# The listener self-exits on version drift and expects this unit to relaunch it. If
# the condition triggering that exit is not actually cleared by a restart,
# `Restart=always` alone loops forever: measured 2026-07-27, the sibling serve
# daemon restarted 1849 times over ~4 days on a false-positive drift check, roughly
# 182 in one hour, degrading quietly the whole time. A limit would have surfaced it
# in minutes.
#
# 5 starts / 60s is loose enough that ordinary crash-restarts and a drift-triggered
# upgrade restart pass untouched, and tight enough that a tight loop trips almost
# immediately.
#
# The tradeoff is explicit: at the limit systemd leaves the unit in `failed` and
# STOPS relaunching, so the listener stays down until someone intervenes. That is
# the intended behaviour — a service stopped loudly is more recoverable than one
# flapping silently, because only the first gets looked at.
_SYSTEMD_LISTENER_TEMPLATE = """\
[Unit]
Description=Empirica persistent listener — {ai_id}
After=network-online.target
Wants=network-online.target
# Rate limiter DISABLED on purpose — see the Restart block below. With capped
# exponential backoff the unit slows itself, and a hard stop on top of that would
# fire during the fast early steps and leave the listener silently dead. For a
# listener people depend on, degrading loudly beats stopping quietly.
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart={empirica_bin} loop listen --instance {ai_id}
Restart=always
# RestartSec is the FLOOR, not the policy. A fixed 5s here is a respawn wrapper by
# another name: a present-but-wrong credential makes the listener refuse and exit,
# and a fixed interval then produces a fresh process every 5 seconds forever.
# Measured on the shell-wrapper form of the same defect: 5,982 requests/day.
#
# `StartLimitBurst` does NOT save this, which is where the first reading of it
# went wrong. The default window is 10s, so at RestartSec=5 that is 2 starts per
# window against a burst of 5 — it never trips. Widening the window does not help
# either once the listener runs for a few seconds before exiting.
#
# RestartSteps + RestartMaxDelaySec (systemd 254+) interpolate 5s → 300s over ten
# restarts, so a crash-loop decays to one attempt per five minutes and recovers
# immediately once the cause is fixed. Older systemd ignores both and degrades to
# the previous fixed-interval behaviour rather than failing to load.
RestartSec=5
RestartSteps=10
RestartMaxDelaySec=300
StandardOutput=append:{log_path}
StandardError=append:{log_path}

[Install]
WantedBy=default.target
"""


_LAUNCHD_LISTENER_TEMPLATE = """\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.empirica.listener.{ai_id_safe}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{empirica_bin}</string>
    <string>loop</string>
    <string>listen</string>
    <string>--instance</string>
    <string>{ai_id}</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <!-- launchd has no exponential backoff, so the floor is the whole policy.
       The default ThrottleInterval is 10s: a listener refusing a wrong
       credential would respawn 8,640 times a day. 60s is the most this shape
       can offer — the systemd side gets real backoff via RestartSteps. -->
  <key>ThrottleInterval</key>
  <integer>60</integer>
  <key>StandardOutPath</key>
  <string>{log_path}</string>
  <key>StandardErrorPath</key>
  <string>{log_path}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
</dict>
</plist>
"""


def _merged_path(existing: str, template: str) -> str:
    """The existing PATH entries first, in their order, then the template's that are missing."""
    parts = [p for p in existing.split(":") if p]
    return ":".join(parts + [p for p in template.split(":") if p and p not in parts])


def _keep_launchd_environment(plist_file: Path, rendered: str) -> str:
    """``rendered`` with the existing plist's EnvironmentVariables kept: its keys stay, the template's fill gaps, and PATH
    keeps its own entries first (goal 47cf77a2: a reinstall dropped a seat's wake keys and its ~/.local/bin, and the wake
    service stopped after every ecosystem update). The template itself when there is nothing to keep or it cannot be read."""
    import plistlib

    try:
        raw = plist_file.read_bytes()
    except OSError:
        return rendered  # no file: a fresh install is the template
    try:
        old_env = plistlib.loads(raw).get("EnvironmentVariables") or {}
    except Exception as e:
        # A file that exists but does not parse (a hand edit gone wrong) would be overwritten by the template and its keys
        # lost without a trace (goal c9d41758): keep a copy beside it and say so.
        backup = plist_file.with_name(plist_file.name + ".unreadable.bak")
        try:
            backup.write_bytes(raw)
        except OSError:
            backup = None
        logger.warning(
            "listener plist %s does not parse (%s); its environment cannot be kept: %s",
            plist_file,
            e,
            f"the old file is kept as {backup}" if backup else "and no copy could be written",
        )
        return rendered
    if not isinstance(old_env, dict):
        return rendered  # not the shape launchd reads: nothing to keep (1.18.5 sweep)
    old_env = {k: v for k, v in old_env.items() if isinstance(k, str) and isinstance(v, str)}
    new = plistlib.loads(rendered.encode("utf-8"))
    env = dict(new.get("EnvironmentVariables") or {})
    merged = {**env, **{k: v for k, v in old_env.items() if k != "PATH"}}
    if old_env.get("PATH"):
        merged["PATH"] = _merged_path(str(old_env["PATH"]), str(env.get("PATH") or ""))
    if merged == env:
        return rendered
    new["EnvironmentVariables"] = merged
    return plistlib.dumps(new).decode("utf-8")


def _keep_systemd_environment(unit_file: Path, rendered: str) -> str:
    """``rendered`` with the existing unit's Environment= and EnvironmentFile= lines kept, placed after Type= (goal 47cf77a2).
    Drop-ins (``<unit>.service.d/``) survive a reinstall on their own and are the better place for them."""
    try:
        old = unit_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return rendered
    keep = [line for line in old if line.startswith(("Environment=", "EnvironmentFile=")) and line not in rendered]
    if not keep:
        return rendered
    lines = rendered.splitlines()
    at = next((i + 1 for i, line in enumerate(lines) if line.startswith("Type=")), None)
    if at is None:
        at = next((i + 1 for i, line in enumerate(lines) if line.strip() == "[Service]"), len(lines))
    return "\n".join([*lines[:at], *keep, *lines[at:]]) + "\n"


# ─── Dataclasses ────────────────────────────────────────────────────────


@dataclass
class ListenerStatus:
    """Snapshot of a persistent listener service for a given ai_id."""

    ai_id: str
    backend: str  # 'systemd' | 'systemd-system' | 'launchd' | 'unavailable'
    installed: bool
    active: bool
    unit_path: str | None = None
    log_path: str | None = None
    #: The service manager did not answer (a launchctl timeout): ``active`` is a guess, not a reading.
    uncertain: bool = False


class ListenerServiceUnavailable(RuntimeError):
    """No supported persistent-service backend on this host."""


class ListenerNeedsPrivilege(ListenerServiceUnavailable):
    """The step needs root and this process is not root: ``command`` is the exact line for the person to run once.

    Core never runs sudo itself: a setup run writing /etc on its own is not something anyone asked for."""

    def __init__(self, message: str, command: str):
        super().__init__(message)
        self.command = command


def privileged_command(backend: str, verb: str, ai_id: str) -> str:
    """The manual command for ``verb`` (stop, restart, logs) on ``ai_id``'s listener under ``backend``."""
    unit = f"{_unit_name(ai_id)}.service"
    if backend == "launchd":
        target = f"gui/$(id -u)/com.empirica.listener.{_safe(ai_id)}"
        return {
            "stop": f"launchctl bootout {target} && launchctl disable {target}",
            "restart": f"launchctl kickstart -k {target}",
            "logs": f"launchctl print {target}",
        }[verb]
    if backend == "systemd-system":
        return {
            "stop": f"sudo systemctl disable --now {unit}",
            "restart": f"sudo systemctl restart {unit}",
            "logs": f"journalctl -u {unit}",
        }[verb]
    return {
        "stop": f"systemctl --user disable --now {unit}",
        "restart": f"systemctl --user restart {unit}",
        "logs": f"journalctl --user -u {unit}",
    }[verb]


# ─── Main class ─────────────────────────────────────────────────────────


class PersistentListenerService:
    """Install / uninstall / inspect the persistent listener service for an ai_id.

    Reuses the OS-detection pattern from get_loop_scheduler() but renders
    persistent (Restart=always) service units instead of periodic timers.

    Args:
        empirica_bin: Absolute path to the `empirica` CLI. Defaults to the
            result of `shutil.which('empirica')` — systemd-user / launchd
            run with minimal PATH and a bare command often fails to resolve.
    """

    def __init__(self, empirica_bin: str | None = None):
        if empirica_bin:
            self.empirica_bin = empirica_bin
        else:
            resolved = shutil.which("empirica")
            self.empirica_bin = resolved or "empirica"
        self.backend = self._detect_backend()

    @staticmethod
    def _detect_backend() -> str:
        """Pick the persistent-service backend for this host: 'launchd' on macOS, 'systemd' on Linux/WSL2, 'unavailable' otherwise."""
        if sys.platform == "darwin" and is_launchd_available():
            return "launchd"
        if is_systemd_available():
            return "systemd"
        if _user_manager_running_without_bus():
            return "systemd-system"
        return "unavailable"

    # ── Path resolution ─────────────────────────────────────────────────

    def unit_path(self, ai_id: str) -> Path | None:
        """Resolve the unit/plist file path for `ai_id` under the active backend; None on unsupported."""
        if self.backend == "systemd":
            return _systemd_user_dir() / f"{_unit_name(ai_id)}.service"
        if self.backend == "systemd-system":
            return SYSTEMD_SYSTEM_DIR / f"{_unit_name(ai_id)}.service"
        if self.backend == "launchd":
            return _launchd_agents_dir() / f"com.empirica.listener.{_safe(ai_id)}.plist"
        return None

    def log_path(self, ai_id: str) -> Path:
        """Path to the listener's stdout/stderr append log for `ai_id`."""
        return _logs_dir() / f"listener-{_safe(ai_id)}.log"

    # ── Install ─────────────────────────────────────────────────────────

    def install(self, ai_id: str) -> Path:
        """Install + start the persistent listener service for `ai_id`.

        Returns the path of the installed unit file. Idempotent — running
        again overwrites the unit and restarts the service.
        """
        if self.backend == "unavailable":
            raise ListenerServiceUnavailable(
                f"No persistent listener can be installed here: {service_unavailable_reason()}"
            )
        log_path = self.log_path(ai_id)

        if self.backend == "systemd":
            return self._install_systemd(ai_id, log_path)
        if self.backend == "systemd-system":
            return self._install_systemd_system(ai_id, log_path)
        return self._install_launchd(ai_id, log_path)

    def _install_systemd(self, ai_id: str, log_path: Path) -> Path:
        """Write the systemd-user unit file for `ai_id` + daemon-reload + enable --now.

        Self-heals from the pre-strict-canonical naming convention: if a
        legacy stripped-form unit exists (e.g. `empirica-listener-autonomy.service`
        when installing `empirica-listener-empirica-autonomy.service`), uninstall
        it first to prevent duplicate-listener double-delivery.
        """
        unit_name = _unit_name(ai_id)
        unit_file = _systemd_user_dir() / f"{unit_name}.service"
        rendered = _SYSTEMD_LISTENER_TEMPLATE.format(
            ai_id=ai_id,
            empirica_bin=self.empirica_bin,
            log_path=log_path,
        )
        # The legacy short-named unit's Environment= lines too, read before the purge deletes it (goal c9d41758).
        legacy = self._legacy_short_form(ai_id)
        if legacy:
            rendered = _keep_systemd_environment(_systemd_user_dir() / f"{_unit_name(legacy)}.service", rendered)
        merged = _keep_systemd_environment(unit_file, rendered)
        self._purge_legacy_systemd_unit(ai_id)
        unit_file.write_text(merged, encoding="utf-8")
        _systemctl("daemon-reload", check=True)
        _systemctl("enable", "--now", f"{unit_name}.service", check=True)
        logger.info("Installed systemd listener service: %s", unit_file)
        return unit_file

    def render_system_unit(self, ai_id: str, log_path: Path) -> str:
        """The user unit, run by the system manager as this person: same restart policy, ``User=`` added (systemd then
        sets HOME, USER and LOGNAME, so ~/.empirica resolves), started with the machine instead of a login."""
        rendered = _SYSTEMD_LISTENER_TEMPLATE.format(ai_id=ai_id, empirica_bin=self.empirica_bin, log_path=log_path)
        rendered = rendered.replace("[Service]\nType=simple\n", f"[Service]\nType=simple\nUser={_username()}\n", 1)
        return rendered.replace("WantedBy=default.target", "WantedBy=multi-user.target", 1)

    def _install_systemd_system(self, ai_id: str, log_path: Path) -> Path:
        """Install the system unit (the WSLg fallback). As root: write, reload, enable --now. Otherwise the unit is staged
        under ~/.empirica/listener-units and ListenerNeedsPrivilege carries the one command that installs it. An
        identical unit already installed and active is a no-op, so a repeated setup run asks for nothing."""
        unit = f"{_unit_name(ai_id)}.service"
        target = SYSTEMD_SYSTEM_DIR / unit
        rendered = self.render_system_unit(ai_id, log_path)
        try:  # the system manager opens the log as root: create it first so it stays the person's file
            log_path.touch(exist_ok=True)
        except OSError:
            pass
        try:
            current = target.read_text(encoding="utf-8")
        except OSError:
            current = None
        if current == rendered and (_systemctl_system("is-active", unit).stdout or "").strip() == "active":
            return target
        if _is_root():
            target.write_text(rendered, encoding="utf-8")
            for step in (("daemon-reload",), ("enable", "--now", unit)):
                r = _systemctl_system(*step)
                if r.returncode != 0:
                    raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)
            logger.info("Installed system listener service: %s", target)
            return target
        staged = Path.home() / ".empirica" / "listener-units" / unit
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_text(rendered, encoding="utf-8")
        command = f"sudo install -m 0644 {staged} {target} && sudo systemctl daemon-reload && sudo systemctl enable --now {unit}"
        raise ListenerNeedsPrivilege(
            "This machine's user services cannot be reached (WSLg hides the user manager's bus), so the listener runs as "
            f"a system service under your account. Installing it needs root once; run:\n  {command}",
            command,
        )

    def _install_launchd(self, ai_id: str, log_path: Path) -> Path:
        """Write the launchd plist for `ai_id` + bootout-then-load via launchctl.

        Self-heals from the pre-strict-canonical naming convention: if a
        legacy stripped-form plist exists, unload + remove it first to
        prevent duplicate-listener double-delivery.
        """
        plist_file = _launchd_agents_dir() / f"com.empirica.listener.{_safe(ai_id)}.plist"
        rendered = _LAUNCHD_LISTENER_TEMPLATE.format(
            ai_id=ai_id,
            ai_id_safe=_safe(ai_id),
            empirica_bin=self.empirica_bin,
            log_path=log_path,
        )
        # Read before anything touches the old files. The legacy short-named plist is read too, before the purge deletes
        # it: a seat whose keys lived there lost them at every --force (goal c9d41758). Its keys fill gaps; the canonical
        # file's win.
        legacy = self._legacy_short_form(ai_id)
        if legacy:
            rendered = _keep_launchd_environment(
                _launchd_agents_dir() / f"com.empirica.listener.{_safe(legacy)}.plist", rendered
            )
        merged = _keep_launchd_environment(plist_file, rendered)
        self._purge_legacy_launchd_plist(ai_id)
        # If a previous version is loaded, unload first so launchctl picks up the new file
        if plist_file.exists():
            _launchctl("unload", str(plist_file), check=False)
        plist_file.write_text(merged, encoding="utf-8")
        _launchctl("load", "-w", str(plist_file), check=True)
        logger.info("Installed launchd listener service: %s", plist_file)
        return plist_file

    # ── Legacy self-heal ────────────────────────────────────────────────

    @staticmethod
    def _legacy_short_form(ai_id: str) -> str | None:
        """If `ai_id` is the strict-canonical `empirica-<rest>` form, return
        the pre-canonical stripped form (`<rest>`). Otherwise None.

        Pre-canonical convention (deprecated): `InstanceResolver.ai_id()`
        stripped the `empirica-` prefix, so `empirica-autonomy` ai_id
        resolved to `autonomy` and the systemd unit was
        `empirica-listener-autonomy.service`. After f7cd0433a the
        prefix is always kept, and new installs create
        `empirica-listener-empirica-autonomy.service`. Existing units on
        disk from the legacy run need cleanup so the host doesn't carry
        two listeners after the convention swap.
        """
        if ai_id.startswith("empirica-") and ai_id != "empirica-":
            stripped = ai_id.removeprefix("empirica-")
            if stripped and stripped != ai_id:
                return stripped
        return None

    def _purge_legacy_systemd_unit(self, ai_id: str) -> None:
        """Best-effort remove the pre-canonical stripped-form unit.

        Never raises — if the legacy unit doesn't exist or systemctl is
        unavailable, this is a no-op. Logs the action so post-install
        audits can see what was healed.
        """
        legacy = self._legacy_short_form(ai_id)
        if not legacy:
            return
        legacy_unit_name = _unit_name(legacy)
        legacy_unit_file = _systemd_user_dir() / f"{legacy_unit_name}.service"
        if not legacy_unit_file.exists():
            return
        logger.info(
            "Purging legacy stripped-form systemd unit %s before installing canonical %s",
            legacy_unit_file,
            _unit_name(ai_id),
        )
        _systemctl("disable", "--now", f"{legacy_unit_name}.service", check=False)
        try:
            legacy_unit_file.unlink()
        except OSError as e:
            logger.warning("Failed to remove legacy unit file %s: %s", legacy_unit_file, e)
        _systemctl("daemon-reload", check=False)

    def _purge_legacy_launchd_plist(self, ai_id: str) -> None:
        """Best-effort remove the pre-canonical stripped-form launchd plist."""
        legacy = self._legacy_short_form(ai_id)
        if not legacy:
            return
        legacy_plist = _launchd_agents_dir() / f"com.empirica.listener.{_safe(legacy)}.plist"
        if not legacy_plist.exists():
            return
        logger.info(
            "Purging legacy stripped-form launchd plist %s before installing canonical",
            legacy_plist,
        )
        _launchctl("unload", str(legacy_plist), check=False)
        try:
            legacy_plist.unlink()
        except OSError as e:
            logger.warning("Failed to remove legacy plist %s: %s", legacy_plist, e)

    # ── Uninstall ───────────────────────────────────────────────────────

    def uninstall(self, ai_id: str) -> bool:
        """Stop + remove the persistent listener service.

        Returns True if anything was removed, False if not installed.
        Idempotent — never raises on missing service.
        """
        path = self.unit_path(ai_id)
        if not path or not path.exists():
            return False

        if self.backend == "systemd":
            _systemctl("disable", "--now", f"{_unit_name(ai_id)}.service", check=False)
            path.unlink()
            _systemctl("daemon-reload", check=False)
        elif self.backend == "systemd-system":
            unit = f"{_unit_name(ai_id)}.service"
            if not _is_root():
                command = f"sudo systemctl disable --now {unit} && sudo rm {path} && sudo systemctl daemon-reload"
                raise ListenerNeedsPrivilege(
                    f"Removing the system listener service needs root; run:\n  {command}", command
                )
            _systemctl_system("disable", "--now", unit)
            path.unlink()
            _systemctl_system("daemon-reload")
        elif self.backend == "launchd":
            self.stop(ai_id)  # by label: an unload by path misses a label loaded from another domain or directory
            path.unlink()
        else:
            return False
        logger.info("Uninstalled listener service: %s", path)
        return True

    # ── Stop / start (mesh off / mesh on) ─────────────────────────────────

    def _launchd_target(self, ai_id: str) -> str:
        import os

        return f"gui/{os.getuid()}/com.empirica.listener.{_safe(ai_id)}"

    def stop(self, ai_id: str) -> None:
        """Stop the service and keep it from starting at the next boot. The caller re-reads status() for the outcome.

        launchd had no branch at all: ``mesh off`` printed "listener stopped" while launchd kept the listener running and
        its label enabled, so it came back at boot (mesh-support, edit1, 2026-11-10). bootout plus disable on the label is
        what stopped it there; ``unload -w`` on the plist is the fallback for an older launchctl.
        """
        if self.backend == "systemd":
            _systemctl("disable", "--now", f"{_unit_name(ai_id)}.service", check=False)
        elif self.backend == "systemd-system":
            if _is_root():  # otherwise the caller reads the state back and prints privileged_command(..., "stop")
                _systemctl_system("disable", "--now", f"{_unit_name(ai_id)}.service")
        elif self.backend == "launchd":
            target = self._launchd_target(ai_id)
            booted = _launchctl("bootout", target, check=False).returncode == 0
            _launchctl("disable", target, check=False)
            path = self.unit_path(ai_id)
            if not booted and path is not None and path.exists():
                _launchctl("unload", "-w", str(path), check=False)

    def start(self, ai_id: str) -> None:
        """Enable the service and start it now. The caller re-reads status() for the outcome."""
        if self.backend == "systemd":
            _systemctl("enable", "--now", f"{_unit_name(ai_id)}.service", check=False)
        elif self.backend == "systemd-system":
            if _is_root():
                _systemctl_system("enable", "--now", f"{_unit_name(ai_id)}.service")
        elif self.backend == "launchd":
            import os

            _launchctl("enable", self._launchd_target(ai_id), check=False)
            path = self.unit_path(ai_id)
            if path is not None and path.exists():
                if _launchctl("bootstrap", f"gui/{os.getuid()}", str(path), check=False).returncode != 0:
                    _launchctl("load", "-w", str(path), check=False)

    def restart_if_running(self, ai_id: str) -> bool:
        """Restart the service only if it is running, so it re-reads its credentials; a stopped one stays stopped.
        True only when a running service was restarted (the 1.17.18 sweep: every unit on disk was reported)."""
        if self.backend == "systemd":
            unit = f"{_unit_name(ai_id)}.service"
            # The state, not the exit code: a listener refusing on an expired sign-in sits in "activating" (auto-restart
            # backoff), exits non-zero for is-active, and is the one that most needs the restart (1.17.18 second pass).
            state = (_systemctl("is-active", unit, check=False).stdout or "").strip()
            if state not in ("active", "activating", "reloading"):
                return False
            return _systemctl("try-restart", unit, check=False).returncode == 0
        if self.backend == "systemd-system":
            unit = f"{_unit_name(ai_id)}.service"
            if (_systemctl_system("is-active", unit).stdout or "").strip() not in ("active", "activating", "reloading"):
                return False
            if not _is_root():
                logger.warning(
                    "listener %s keeps its old sign-in until restarted: %s", ai_id, f"sudo systemctl restart {unit}"
                )
                return False
            return _systemctl_system("try-restart", unit).returncode == 0
        if self.backend == "launchd":
            return _launchctl("kickstart", "-k", self._launchd_target(ai_id), check=False).returncode == 0
        return False

    # ── Status ──────────────────────────────────────────────────────────

    def status(self, ai_id: str) -> ListenerStatus:
        """Return current service status for `ai_id`.

        Always returns a ListenerStatus — never raises. On platforms without
        a supported backend, returns backend='unavailable', installed=False.
        """
        path = self.unit_path(ai_id)
        log_path = self.log_path(ai_id)
        if self.backend == "unavailable" or path is None:
            return ListenerStatus(
                ai_id=ai_id,
                backend="unavailable",
                installed=False,
                active=False,
                log_path=str(log_path),
            )
        installed = path.exists()
        active = False
        uncertain = False
        if self.backend in ("systemd", "systemd-system"):
            if installed:
                read = _systemctl if self.backend == "systemd" else _systemctl_system
                r = read("is-active", f"{_unit_name(ai_id)}.service")
                active = (r.stdout or "").strip() == "active"
                uncertain = r.returncode == LAUNCHCTL_TIMEOUT
        else:  # launchd
            # The RUNNING label is authoritative independent of where the plist
            # file lives. launchd can load a service from a domain/dir other than
            # ~/Library/LaunchAgents (e.g. bootstrapped into gui/<uid>, showing
            # PPID 1). Gating the liveness check on path.exists() then
            # false-negatives, and the caller (session-monitor-arm) arms a
            # DUPLICATE listener. Check the label regardless of plist location;
            # stay defensive against a launchctl timeout so status() never raises.
            try:
                r = _launchctl("list", f"com.empirica.listener.{_safe(ai_id)}")
                active = r.returncode == 0
                uncertain = r.returncode == LAUNCHCTL_TIMEOUT
            except Exception:
                active, uncertain = False, True
            # A loaded-but-plist-elsewhere service still counts as installed.
            installed = installed or active
        return ListenerStatus(
            ai_id=ai_id,
            backend=self.backend,
            installed=installed,
            active=active,
            unit_path=str(path),
            log_path=str(log_path),
            uncertain=uncertain,
        )

    def is_running(self, ai_id: str) -> bool:
        """Quick boolean — is the listener service active for this ai_id?

        Used by session-monitor-arm to decide whether to emit a Monitor
        command (would duplicate the persistent listener) or skip.
        """
        return self.status(ai_id).active


# ─── Module-level convenience ───────────────────────────────────────────


def install_listener_for(ai_id: str, empirica_bin: str | None = None) -> Path:
    """Convenience: instantiate + install in one call. Returns the unit file path."""
    return PersistentListenerService(empirica_bin).install(ai_id)


def uninstall_listener_for(ai_id: str) -> bool:
    """Convenience: stop + remove the persistent listener for `ai_id`. Returns True if anything was removed."""
    return PersistentListenerService().uninstall(ai_id)


def stop_listener_for(ai_id: str) -> None:
    PersistentListenerService().stop(ai_id)


def start_listener_for(ai_id: str) -> None:
    PersistentListenerService().start(ai_id)


def listener_status_for(ai_id: str) -> ListenerStatus:
    """Convenience: snapshot the persistent listener status for `ai_id`."""
    return PersistentListenerService().status(ai_id)


def is_listener_running(ai_id: str) -> bool:
    """Cheap availability check — used by session-monitor-arm + doctor.

    Returns False on any error (missing binary, unsupported platform,
    permission issue) — caller treats False as "no persistent listener,
    fall back to Monitor".
    """
    try:
        running = PersistentListenerService().is_running(ai_id)
    except Exception:
        running = False  # undecided here: the process table below answers
    if running:
        return True
    try:  # systemctl --user says not-running without the session bus; the process table does not need it
        from empirica.core.cockpit.listener_processes import systemd_user_listener_running

        return systemd_user_listener_running(ai_id)
    except Exception:
        return False


def listener_service_files(ai_id: str, home: Path | None = None) -> tuple[Path, ...]:
    """The two per-person files whose existence alone puts ``ai_id`` in `installed_listener_ids`. The WSLg fallback's system
    unit is left out: it counts only when it runs as this person, which takes reading it."""
    home = home or Path.home()
    return (
        home / ".config" / "systemd" / "user" / f"empirica-listener-{_safe(ai_id)}.service",
        home / "Library" / "LaunchAgents" / f"com.empirica.listener.{_safe(ai_id)}.plist",
    )


def has_listener_service(ai_id: str, home: Path | None = None) -> bool:
    """Whether ``ai_id`` has a listener service on disk. The service carries the file-safe form of the name (``my.app`` is
    ``my-app``), so a plain look into `installed_listener_ids` missed such a practice."""
    return _safe(ai_id) in installed_listener_ids(home)


def installed_listener_ids(home: Path | None = None) -> set[str]:
    """The ai_ids with a listener service on disk: systemd-user units, launchd plists, and system units (the WSLg fallback)
    that run as this person."""
    home = home or Path.home()
    ids: set[str] = set()
    for pattern, prefix, where in (
        ("empirica-listener-*.service", "empirica-listener-", home / ".config" / "systemd" / "user"),
        ("com.empirica.listener.*.plist", "com.empirica.listener.", home / "Library" / "LaunchAgents"),
    ):
        try:
            ids.update(path.stem.removeprefix(prefix) for path in where.glob(pattern))
        except OSError:
            pass
    try:  # the WSLg fallback's system units that run as this person (another account's are not ours to list)
        me = f"User={_username()}"
        for path in SYSTEMD_SYSTEM_DIR.glob("empirica-listener-*.service"):
            try:
                if me in path.read_text(encoding="utf-8").splitlines():
                    ids.add(path.stem.removeprefix("empirica-listener-"))
            except OSError:
                pass
    except OSError:
        pass
    return ids


def restart_after_signin(service=None, home: Path | None = None) -> dict:
    """After ``auth login`` or ``mesh connect``: restart the running listeners so they pick up the new sign-in.

    A listener reads its ntfy url, token and topic once at start, so a healthy one kept the old ones for good (prop_z2qcr27
    #1, goal 489c7fa0). Never raises. Returns {restarted, note}.
    """
    ids = sorted(installed_listener_ids(home))
    if not ids:
        return {
            "restarted": [],
            "note": "no listener service is installed; run `empirica listener on` in a practice to receive mesh messages",
        }
    restarted = []
    try:
        service = service or PersistentListenerService()
        for ai_id in ids:
            try:
                if service.restart_if_running(ai_id):
                    restarted.append(ai_id)
            except Exception as e:
                logger.warning("listener %s not restarted after sign-in: %s", ai_id, e)
    except Exception as e:
        return {"restarted": restarted, "note": f"listeners not restarted ({type(e).__name__}: {e})"}
    return {"restarted": restarted, "note": None}
