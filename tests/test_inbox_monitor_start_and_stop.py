"""The session's inbox monitor over its life (goal b5221d00, measured 2026-12-22): it idled for ever where a listener was installed after
the session started, sessions were told to arm one that was only slow to start, and `listener off` removed it without a word."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from empirica.core.loop_scheduler import persistent_listener as pl
from empirica.core.loop_scheduler import wake_tail as wt

HOOKS = Path(__file__).resolve().parents[1] / "empirica" / "plugins" / "claude-code-integration" / "hooks"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(pl, "SYSTEMD_SYSTEM_DIR", tmp_path / "no-system-units")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PID", "4242")
    return tmp_path


def _practice(home: Path, ai_id: str = "lab") -> Path:
    folder = home / ai_id
    (folder / ".empirica").mkdir(parents=True)
    (folder / ".empirica" / "project.yaml").write_text(f"ai_id: {ai_id}\n")
    return folder


def _install_listener(home: Path, ai_id: str = "lab") -> Path:
    unit = pl.listener_service_files(ai_id, home)[0]
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("[Service]\n")
    return unit


# ── an idle monitor notices a listener installed later ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("which", [0, 1])
def test_either_service_file_alone_is_a_wake_source(home, which):
    """The idle loop starts the monitor again when one exists; if --here then found nothing it would do so for ever."""
    path = pl.listener_service_files("lab", home)[which]
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert pl.installed_listener_ids(home) == {"lab"}


def test_a_monitor_with_nothing_to_follow_waits_for_this_practices_listener(home, monkeypatch):
    from empirica.cli.command_handlers import mesh_commands as mc

    monkeypatch.chdir(_practice(home))
    execs: list[list[str]] = []
    monkeypatch.setattr(os, "execvp", lambda prog, argv: execs.append(argv))
    assert mc.handle_mesh_tail_command(SimpleNamespace(instance=None, here=True, feed=None)) == 0
    assert execs[0][3:] == ["4242", *map(str, pl.listener_service_files("lab", home))]
    assert "empirica inbox monitor" in execs[0][2]  # a process list says whose loop this is


def test_a_second_follower_waits_for_nothing_but_the_end(home, monkeypatch):
    from empirica.cli.command_handlers import mesh_commands as mc

    held = wt.claim_follower("lab")
    assert held
    execs: list[list[str]] = []
    monkeypatch.setattr(os, "execvp", lambda prog, argv: execs.append(argv))
    mc.handle_mesh_tail_command(SimpleNamespace(instance="lab", here=False, feed=None))
    assert execs[0][3:] == ["4242"]  # with files it would start, find the lock held and idle again every 30 s
    held.close()


def test_the_real_loop_becomes_the_monitor_when_the_file_appears(tmp_path):
    fake = tmp_path / "bin" / "empirica"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\necho "started: $*"\n')
    fake.chmod(0o755)
    unit = tmp_path / "a folder" / "unit.service"
    unit.parent.mkdir()
    loop = subprocess.Popen(
        [
            "sh",
            "-c",
            wt._IDLE_LOOP.replace("sleep 30", "sleep 0.1"),
            str(os.getpid()),
            str(tmp_path / "never"),
            str(unit),
        ],
        env={"PATH": f"{fake.parent}:/usr/bin:/bin"},
        stdout=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.4)
    assert loop.poll() is None
    unit.write_text("")
    out, _ = loop.communicate(timeout=5)
    assert out == "started: mesh tail --here\n" and loop.returncode == 0


# ── session start ───────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def hook(home, monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS.parent / "lib"))
    spec = importlib.util.spec_from_file_location("monitor_arm_coming", HOOKS / "session-monitor-arm.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    monkeypatch.setattr(
        mod, "_process_start_time", lambda pid: time.time() + 60
    )  # Claude started after the plugin was installed
    monkeypatch.setattr(mod, "_harness", lambda: "claude-code")
    monkeypatch.setattr(mod, "is_listener_running", lambda instance_id: True)
    monkeypatch.setattr(mod, "list_active_loops_for_instance", lambda instance_id: [])
    monkeypatch.setattr(mod, "_query_listener_on", lambda instance_id: {"status": "persistent_service_tail_session"})
    monkeypatch.setattr("empirica.core.cockpit.listener_processes.walk_listener_processes", list)
    monkeypatch.chdir(_practice(home))
    return mod


def _start(hook, capsys) -> str:
    assert hook.main() == 0
    return json.loads(capsys.readouterr().out).get("hookSpecificOutput", {}).get("additionalContext", "")


def test_a_monitor_that_is_only_slow_is_not_armed_by_hand_and_the_hook_does_not_wait(hook, home, monkeypatch, capsys):
    _install_listener(home)
    monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("the hook waited"))
    text = _start(hook, capsys)
    assert "starts by itself" in text and "Do not arm a Monitor" in text


def test_the_check_it_gives_tells_a_listening_session_from_a_deaf_one(hook, home, capsys):
    _install_listener(home)
    check = _start(hook, capsys).split("from now: `")[1].split("`")[0]
    assert subprocess.run(["sh", "-c", check], check=False).returncode == 1
    held = wt.claim_follower("lab")
    assert held and subprocess.run(["sh", "-c", check], check=False).returncode == 0
    wt.release_follower(held)
    assert subprocess.run(["sh", "-c", check], check=False).returncode == 1


def test_once_it_follows_the_session_is_told_so(hook, home, capsys):
    _install_listener(home)
    held = wt.claim_follower("lab")
    assert held and "already armed" in _start(hook, capsys)
    held.close()


@pytest.mark.parametrize("why", ["another entrypoint", "older than the plugin", "no listener service"])
def test_where_the_plugin_monitor_will_not_follow_the_arm_is_still_asked_for(hook, home, monkeypatch, capsys, why):
    if why != "no listener service":
        _install_listener(home)
    if why == "another entrypoint":
        monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "claude-vscode")
    if why == "older than the plugin":
        monkeypatch.setattr(hook, "_process_start_time", lambda pid: 0.0)
    text = _start(hook, capsys)
    assert "starts by itself" not in text and "Monitor(" in text


def test_the_local_server_is_a_wake_source_too(hook):
    assert hook._plugin_monitor_coming("lab", local_server=True) is True
    assert hook._plugin_monitor_coming("lab") is False


# ── listener off ────────────────────────────────────────────────────────────────────────────────────────────────────


def _off(monkeypatch, capsys, tmp_path, *, armed: bool, follower: int | None):
    from empirica.cli.command_handlers import cockpit_commands as cc

    record = tmp_path / "listener_active.json"
    if armed:
        record.write_text(json.dumps({"monitor_task_id": "task1", "monitor_description": "d"}))
    stopped: list[str] = []
    monkeypatch.setattr(cc, "_require_instance_id", lambda args: "tmux_1")
    monkeypatch.setattr(cc, "_resolve_canonical_ai_id", lambda args: "org.me.lab")
    monkeypatch.setattr(cc, "listener_active_path", lambda instance, name: record)
    monkeypatch.setattr("empirica.core.cockpit.listener_processes.walk_orphan_listener_processes", lambda ai_id: [])
    monkeypatch.setattr(wt, "stop_follower", lambda ai_id: stopped.append(ai_id) or follower)
    cc.handle_listener_off_command(SimpleNamespace(name=None, output="json"))
    return json.loads(capsys.readouterr().out), stopped


def test_off_with_a_hand_armed_monitor_leaves_the_plugins_own(monkeypatch, capsys, tmp_path):
    out, stopped = _off(monkeypatch, capsys, tmp_path, armed=True, follower=77)
    assert stopped == [] and out["next_step"]["args"] == {"task_id": "task1"} and "warning" not in out


def test_off_without_one_stops_the_plugins_monitor_and_says_what_that_means(monkeypatch, capsys, tmp_path):
    out, stopped = _off(monkeypatch, capsys, tmp_path, armed=False, follower=77)
    assert stopped == ["lab"] and out["status"] == "plugin_monitor_stopped"
    assert "no more wake events for lab" in out["warning"] and "empirica mesh tail lab" in out["warning"]


def test_off_with_nothing_running_says_nothing_was_armed(monkeypatch, capsys, tmp_path):
    out, _stopped = _off(monkeypatch, capsys, tmp_path, armed=False, follower=None)
    assert out["status"] == "not_armed" and "warning" not in out
