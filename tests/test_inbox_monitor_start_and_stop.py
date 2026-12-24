"""The session's inbox monitor over its life (goal b5221d00, measured 2026-12-22): it idled for ever where a listener was installed after
the session started, sessions were told to arm one that was only slow to start, and `listener off` removed it without a word."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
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


@pytest.mark.parametrize(
    ("args", "again"),
    [
        ({"instance": "lab", "here": False, "feed": None}, ["lab"]),
        ({"instance": None, "here": False, "feed": "board"}, ["--feed", "board"]),
    ],
)
def test_a_second_follower_is_told_which_lock_to_watch_and_what_to_run(home, monkeypatch, args, again):
    from empirica.cli.command_handlers import mesh_commands as mc

    lock = "feed-board" if args["feed"] else "lab"
    held = wt.claim_follower(lock)
    assert held
    execs: list[list[str]] = []
    monkeypatch.setattr(os, "execvp", lambda prog, argv: execs.append(argv))
    mc.handle_mesh_tail_command(SimpleNamespace(**args))
    assert execs[0][3:] == ["4242", str(wt._lock_path(lock, "4242")), "empirica", "mesh", "tail", *again]
    held.close()


@pytest.mark.parametrize("how", ["released", "killed"])
def test_the_second_follower_takes_over_when_the_first_is_gone(tmp_path, how):
    """A Monitor armed by hand that took the lock first, then stopped, left the plugin's own idling beside nothing."""
    lock = tmp_path / "a lock"
    first = subprocess.Popen(["sleep", "30"])
    lock.write_text(str(first.pid))
    second = subprocess.Popen(
        [
            "sh",
            "-c",
            wt._SECOND_LOOP.replace("sleep 30", "sleep 0.1"),
            str(os.getpid()),
            str(lock),
            "echo",
            "took over",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.5)
    assert second.poll() is None
    first.kill()
    first.wait()
    if how == "released":
        lock.unlink()
    assert second.communicate(timeout=5)[0] == "took over\n"


def test_off_is_not_undone_by_a_second_follower(home):
    """`listener off` stops the one that follows; another idling beside it must not take that for an accident."""
    held = subprocess.Popen(["sleep", "30"])
    lock = wt._lock_path("lab", "4242")
    lock.parent.mkdir(parents=True)
    lock.write_text(str(held.pid))
    loop = [wt._SECOND_LOOP.replace("sleep 30", "sleep 0.1"), str(os.getpid()), str(lock), "echo", "took over"]
    second = subprocess.Popen(["sh", "-c", *loop], stdout=subprocess.PIPE, text=True)
    wt._off_mark(lock).touch()  # what stop_follower leaves before it signals
    held.kill()
    held.wait()
    time.sleep(0.6)
    assert second.poll() is None
    claimed = wt.claim_follower("lab")  # a monitor started on purpose clears the mark
    assert claimed and not wt._off_mark(lock).exists()
    second.kill()
    second.wait()
    wt.release_follower(claimed)


def test_stopping_a_follower_leaves_the_mark_before_the_signal(home, monkeypatch):
    held = wt.claim_follower("lab")
    order = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: order.append(wt._off_mark(wt._lock_path("lab", "4242")).exists()))
    assert held and wt.stop_follower("lab", "4242") and order[-1] is True
    held.close()


def test_neither_loop_can_spin():
    """Each starts a command that may idle again at once: the pause comes before the look, on every round."""
    for loop in (wt._IDLE_LOOP, wt._SECOND_LOOP):
        assert loop.index("sleep 30") < loop.index("exec ")


def test_a_practice_with_a_dot_in_its_name_finds_its_service(home):
    unit = pl.listener_service_files("my.app", home)[0]
    assert unit.name == "empirica-listener-my-app.service" and not pl.has_listener_service("my.app", home)
    unit.parent.mkdir(parents=True)
    unit.write_text("")
    assert pl.has_listener_service("my.app", home) and not pl.has_listener_service("other", home)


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
    listening = lambda: subprocess.run(["sh", "-c", check], capture_output=True, check=False).returncode == 0  # noqa: E731
    assert not listening()
    held = wt.claim_follower("lab")
    assert held and listening()
    wt.release_follower(held)
    assert not listening()
    dead = subprocess.Popen(["true"])
    dead.wait()
    wt._lock_path("lab", "4242").write_text(str(dead.pid))  # a follower that was killed leaves its file
    assert not listening()


def test_once_it_follows_the_session_is_told_so(hook, home, capsys):
    _install_listener(home)
    held = wt.claim_follower("lab")
    assert held and "already armed" in _start(hook, capsys)
    held.close()


@pytest.mark.parametrize(
    "why", ["another entrypoint", "older than the plugin", "no listener service", "its listener is stopped"]
)
def test_where_the_plugin_monitor_will_not_follow_the_arm_is_still_asked_for(hook, home, monkeypatch, capsys, why):
    if why != "no listener service":
        _install_listener(home)
    if why == "another entrypoint":
        monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "claude-vscode")
    if why == "its listener is stopped":
        monkeypatch.setattr(hook, "is_listener_running", lambda instance_id: False)
        monkeypatch.setattr(hook, "_has_active_listener_intent", lambda instance_id: True)
    if why == "older than the plugin":
        monkeypatch.setattr(hook, "_process_start_time", lambda pid: 0.0)
    text = _start(hook, capsys)
    assert "starts by itself" not in text and "Monitor(" in text


def test_the_local_server_is_a_wake_source_too(hook):
    assert hook._plugin_monitor_coming("lab", False, local_server=True) is True
    assert hook._plugin_monitor_coming("lab", True) is False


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
    assert "keeps listening" in out["note"] and "listener off` again" in out["note"]


def test_off_without_one_stops_the_plugins_monitor_and_says_what_that_means(monkeypatch, capsys, tmp_path):
    out, stopped = _off(monkeypatch, capsys, tmp_path, armed=False, follower=77)
    assert stopped == ["lab"] and out["status"] == "plugin_monitor_stopped"
    assert "no more wake events for lab" in out["warning"] and "empirica mesh tail lab" in out["warning"]


def test_off_with_nothing_running_says_nothing_was_armed(monkeypatch, capsys, tmp_path):
    out, _stopped = _off(monkeypatch, capsys, tmp_path, armed=False, follower=None)
    assert out["status"] == "not_armed" and "warning" not in out


# ── which skills a session is told to load ──────────────────────────────────────────────────────────────────────────

SKILLS = HOOKS.parent / "skills"


@pytest.mark.parametrize("entrypoint", ["cli", "claude-vscode"])
def test_without_cortex_a_session_is_pointed_at_the_skill_core_ships(hook, monkeypatch, capsys, entrypoint):
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", entrypoint)
    monkeypatch.setattr(hook, "is_listener_running", lambda instance_id: False)
    monkeypatch.setattr(hook, "_local_server_wake_source", lambda: True)
    text = _start(hook, capsys)
    assert "`/practice-mail`" in text and "/cortex-mailbox" not in text
    assert (SKILLS / "practice-mail" / "SKILL.md").exists()


@pytest.mark.parametrize("entrypoint", ["cli", "claude-vscode"])
def test_with_cortex_it_is_pointed_at_cortexs(hook, home, monkeypatch, capsys, entrypoint):
    _install_listener(home)
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", entrypoint)
    text = _start(hook, capsys)
    assert "/cortex-mailbox-poll" in text and "/cortex-mailbox-send" in text and "/practice-mail" not in text


def test_choosing_the_mail_skill_does_not_ask_for_the_sign_in(hook, monkeypatch):
    """Asking could renew it, at every start of a session with a listener."""
    import empirica.core.auth.cortex_oauth as oauth

    monkeypatch.setattr(oauth, "cortex_configured", lambda loader=None: True)
    monkeypatch.setattr(hook, "_local_server_wake_source", lambda: pytest.fail("asked for the sign-in"))
    assert "/cortex-mailbox-send" in hook._mail_skills()


def test_the_mail_skill_names_only_commands_and_flags_that_exist():
    import re

    text = (SKILLS / "practice-mail" / "SKILL.md").read_text()
    commands = re.findall(r"empirica ((?:mailbox|serve-service) [a-z]+)((?: [^`\n|]*)?)", text)
    assert {c for c, _rest in commands} >= {
        "mailbox send",
        "mailbox poll",
        "mailbox show",
        "mailbox reply",
        "mailbox archive",
        "serve-service status",
    }
    for command, rest in commands:
        out = subprocess.run(
            [sys.executable, "-m", "empirica.cli.cli_core", *command.split(), "--help"], capture_output=True, text=True
        ).stdout
        assert out, command
        for flag in re.findall(r"--[a-z-]+", rest):
            assert flag in out, f"{command} {flag}"
