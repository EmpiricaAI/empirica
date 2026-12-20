"""The session Monitor follows the wake log from its end, as a read the Sentinel passes (prop_zipslstpsbhbxmtt7o6fh7l62i).

`tail -F -n 0` printed the whole log at the first appended line on rust-coreutils 0.2.2. The shell fix needed a command
substitution, which the Sentinel refuses before CHECK (55db5e936, repaired the same day). Core now follows the file itself
and the Monitor runs `empirica mesh tail <ai_id>`."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

from empirica.cli.command_handlers import doctor
from empirica.core.cockpit import listener_processes as lp
from empirica.core.loop_scheduler.wake_tail import follow_from_end, monitor_command

HOOKS = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"


def _drive(path, actions):
    """Run follow_from_end with a fake sleep that performs one action per poll; return what it yielded."""
    steps = iter(actions)
    out: list[str] = []
    finished = {"done": False}

    def sleep(_):
        try:
            next(steps)()
        except StopIteration:
            finished["done"] = True

    for line in follow_from_end(path, poll=0, stop=lambda: finished["done"], sleep=sleep):
        out.append(line)
    return out


def _append(path, text):
    return lambda: path.open("a").write(text)


def test_nothing_already_there_is_printed_and_each_append_is_once(tmp_path):
    log = tmp_path / "log"
    log.write_text("".join(f"old {i}\n" for i in range(2000)))
    assert _drive(log, [_append(log, "a\n"), _append(log, "b\nc"), _append(log, "\n")]) == ["a\n", "b\n", "c\n"]


def test_a_rotation_by_rename_and_a_truncation_are_followed_from_the_new_start(tmp_path):
    log = tmp_path / "log"
    log.write_text("old\n")

    def rotate():
        os.rename(log, tmp_path / "log.1")
        log.write_text("fresh\n")

    def truncate():
        log.write_text("")

    assert _drive(log, [rotate, lambda: None, truncate, lambda: None, _append(log, "after\n")]) == [
        "fresh\n",
        "after\n",
    ]


def test_a_log_that_does_not_exist_yet_is_waited_for_and_read_from_its_start(tmp_path):
    log = tmp_path / "log"
    assert _drive(log, [lambda: None, _append(log, "first\nsecond\n")]) == ["first\n", "second\n"]


def test_the_monitor_command_is_a_read_the_sentinel_passes_and_the_substitution_form_is_not():
    sys.path.insert(0, str(HOOKS.parent / "lib"))
    spec = importlib.util.spec_from_file_location("sentinel_gate_wake_tail", HOOKS / "sentinel-gate.py")
    gate = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(gate)
    except SystemExit:
        pass
    assert gate.is_safe_bash_command({"command": monitor_command("empirica")})
    assert gate.is_safe_bash_command({"command": monitor_command("empirica.david.empirica-cortex")})
    shell_fix = "tail -c +$(( $(wc -c < ~/.empirica/loop_fires.log) + 1 )) -F ~/.empirica/loop_fires.log"
    assert not gate.is_safe_bash_command({"command": shell_fix}), "why core follows the log itself"


def test_a_monitor_running_mesh_tail_is_recognised_with_its_ai_id(monkeypatch):
    out = "  4242   777 /bin/bash -c empirica mesh tail lab\n  4243  4242 /usr/bin/python3 /home/u/.local/bin/empirica mesh tail lab\n"
    monkeypatch.setattr(lp, "own_ps_output", lambda *a, **k: out)
    procs = lp.walk_listener_processes()
    assert {p["kind"] for p in procs} == {"log_tail"}
    assert {lp._ai_id_from_listener_cmdline(p["cmdline"]) for p in procs} == {"lab"}


@pytest.mark.parametrize("lines, status", [(1, "PASS"), (2001, "WARN"), (0, "WARN")])
def test_doctor_reports_the_followers_count(monkeypatch, lines, status):
    monkeypatch.setattr(doctor, "_follower_lines_after_one_append", lambda: lines)
    assert doctor.check_wake_tail().status == status


def test_mesh_tail_writes_nothing_to_stderr_when_not_at_a_terminal(tmp_path, monkeypatch, capsys):
    """As the session Monitor, any stderr line makes Claude Code report the watch as possibly failed at expiry."""
    import types

    from empirica.cli.command_handlers import mesh_commands as mc

    monkeypatch.setattr(mc, "LOOP_FIRES_LOG", tmp_path / "log")
    monkeypatch.setattr("empirica.core.loop_scheduler.wake_tail.follow_from_end", lambda *a, **k: iter(()))
    assert mc.handle_mesh_tail_command(types.SimpleNamespace(instance="lab")) == 0
    assert capsys.readouterr().err == ""


def _here_args():
    import types

    return types.SimpleNamespace(instance=None, here=True)


def test_here_is_quiet_outside_a_practice_or_without_a_wake_source(tmp_path, monkeypatch, capsys):
    """The plugin monitor runs in every folder a session opens: nothing to follow is exit 0 and no output (prop_dl3nbhrk)."""
    from empirica.cli.command_handlers import mesh_commands as mc

    monkeypatch.chdir(tmp_path)
    assert mc.handle_mesh_tail_command(_here_args()) == 0
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("ai_id: lab\n")
    monkeypatch.setattr(mc, "installed_listener_ids", lambda *a, **k: set())
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda *a, **k: {})
    assert mc.handle_mesh_tail_command(_here_args()) == 0
    assert capsys.readouterr() == ("", "")


def test_here_follows_only_this_practice_and_stops_when_its_parent_goes(tmp_path, monkeypatch, capsys):
    from empirica.cli.command_handlers import mesh_commands as mc

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("ai_id: lab\n")
    monkeypatch.setattr(mc, "installed_listener_ids", lambda *a, **k: {"lab", "other"})
    seen = {}

    def fake_follow(path, stop=None, **k):
        seen["stop"] = stop
        yield '{"instance_id": "other"}\n'
        yield '{"instance_id": "lab"}\n'

    monkeypatch.setattr("empirica.core.loop_scheduler.wake_tail.follow_from_end", fake_follow)
    assert mc.handle_mesh_tail_command(_here_args()) == 0
    assert capsys.readouterr().out == '{"instance_id": "lab"}\n'
    assert seen["stop"]() is False
    monkeypatch.setattr(os, "getppid", lambda: 1)
    assert seen["stop"]() is True  # the Monitor that started it is gone
