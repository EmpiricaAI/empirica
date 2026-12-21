"""Races the 1.20.0 sweep found in the session-inbox follower (wake_tail) and a hand-edited practice state."""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

import pytest

import empirica.core.loop_scheduler.wake_tail as wake_tail
import empirica.core.practice_state as practice_state


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


def test_a_line_appended_to_the_old_file_while_it_rotates_is_not_lost(tmp_path, monkeypatch):
    log = tmp_path / "log"
    log.write_text("old\n")
    real_stat = os.stat
    late = {"pending": False}

    def stat(path, *a, **kw):
        # another listener appends to the file it still holds open, between our empty read and this stat
        if late["pending"]:
            late["pending"] = False
            with open(tmp_path / "log.1", "a") as f:
                f.write("late\n")
        return real_stat(path, *a, **kw)

    monkeypatch.setattr(wake_tail.os, "stat", stat)
    steps = iter(
        [lambda: (os.rename(log, tmp_path / "log.1"), log.write_text(""), late.update(pending=True)), lambda: None]
    )
    done = {"v": False}

    def sleep(_):
        try:
            next(steps)()
        except StopIteration:
            done["v"] = True

    out = list(wake_tail.follow_from_end(log, poll=0, stop=lambda: done["v"], sleep=sleep))
    assert out == ["late\n"]


def test_a_follower_never_holds_a_lock_on_a_file_that_was_unlinked_under_it(home, monkeypatch):
    import fcntl

    real_flock = fcntl.flock
    path = wake_tail._lock_path("lab", "4242")
    raced = {"done": False}

    def flock(fd, op):
        if not raced["done"] and op & fcntl.LOCK_EX:
            raced["done"] = True
            path.unlink()  # the previous follower releasing: unlink, then close
        return real_flock(fd, op)

    monkeypatch.setattr(fcntl, "flock", flock)
    handle = wake_tail.claim_follower("lab", {"CLAUDE_PID": "4242"})
    assert handle
    assert path.exists() and os.stat(path).st_ino == os.fstat(handle.fileno()).st_ino
    monkeypatch.setattr(fcntl, "flock", real_flock)
    assert wake_tail.follower_running("lab", "4242")
    handle.close()


def test_a_claim_colliding_with_a_probe_still_takes_the_lock(home, monkeypatch):
    import fcntl

    real_flock = fcntl.flock
    calls = {"n": 0}

    def flock(fd, op):
        calls["n"] += 1
        if calls["n"] == 1:
            raise BlockingIOError("the arm hook's probe holds it for a moment")
        return real_flock(fd, op)

    monkeypatch.setattr(fcntl, "flock", flock)
    monkeypatch.setattr(wake_tail.time, "sleep", lambda _: None)
    assert wake_tail.claim_follower("lab", {"CLAUDE_PID": "4242"})


def test_a_held_lock_still_refuses_the_second_follower(home, monkeypatch):
    monkeypatch.setattr(wake_tail.time, "sleep", lambda _: None)
    first = wake_tail.claim_follower("lab", {"CLAUDE_PID": "4242"})
    assert first and wake_tail.claim_follower("lab", {"CLAUDE_PID": "4242"}) is False
    first.close()


@pytest.mark.parametrize(
    "until, dormant",
    [
        (datetime(2999, 1, 1, 10, 0), True),
        (datetime(2000, 1, 1, 10, 0), False),
        (date(2999, 1, 1), True),
        ("not a date", True),
    ],
)
def test_a_hand_written_until_with_a_time_does_not_crash(tmp_path, until, dormant):
    import yaml

    f = tmp_path / "practice-state.yaml"
    f.write_text(yaml.safe_dump({"lab": {"state": "dormant", "until": until}}))
    assert practice_state.is_dormant("lab", path=f) is dormant


@pytest.mark.parametrize(
    "cmdline, ai_id",
    [
        ("empirica mesh tail lab", "lab"),
        ("empirica mesh tail 'lab'", "lab"),
        ("empirica mesh tail --here", None),  # the plugin monitor names no practice
        ("empirica mesh tail -h", None),
        ("python -m empirica mesh tailor lab", None),
    ],
)
def test_the_mesh_tail_matcher_never_reads_a_flag_as_a_practice(cmdline, ai_id):
    from empirica.core.cockpit.listener_processes import _MESH_TAIL_HERE, _ai_id_from_listener_cmdline

    assert _ai_id_from_listener_cmdline(cmdline) == ai_id
    assert bool(_MESH_TAIL_HERE.search(cmdline)) is cmdline.endswith("--here")


def test_the_cli_arm_hook_waits_long_enough_for_a_slow_starting_plugin_monitor(home, monkeypatch):
    import importlib.util
    import sys
    import time

    hooks = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    sys.path.insert(0, str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("monitor_arm_wait", hooks / "session-monitor-arm.py")
    hook = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(hook)
    except SystemExit:
        pass
    calls = {"n": 0}

    def running(ai_id, pid):
        calls["n"] += 1
        return calls["n"] >= 18  # the lock appears about 1.7 s in, as measured on a loaded box

    monkeypatch.setattr(wake_tail, "follower_running", running)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    monkeypatch.setenv("CLAUDE_PID", "4242")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    assert hook._plugin_follower_running("lab") is True


def test_a_claude_process_older_than_the_plugin_monitor_is_not_waited_for(home, monkeypatch):
    import importlib.util
    import sys
    import time

    hooks = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    sys.path.insert(0, str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("monitor_arm_old", hooks / "session-monitor-arm.py")
    hook = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(hook)
    except SystemExit:
        pass
    calls = {"n": 0}

    def running(ai_id, pid):
        calls["n"] += 1
        return False

    monkeypatch.setattr(wake_tail, "follower_running", running)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    monkeypatch.setenv("CLAUDE_PID", "4242")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    monkeypatch.setattr(hook, "_process_start_time", lambda pid: 0.0)  # started long before monitors.json
    assert hook._plugin_follower_running("lab") is False and calls["n"] == 1
    calls["n"] = 0
    monkeypatch.setattr(hook, "_process_start_time", lambda pid: None)  # unknown: keep waiting
    assert hook._plugin_follower_running("lab") is False and calls["n"] == 31


def test_this_process_start_time_is_read_from_proc():
    import importlib.util
    import os
    import sys
    import time

    if not Path("/proc/self/stat").exists():
        pytest.skip("no /proc")
    hooks = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    sys.path.insert(0, str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("monitor_arm_start", hooks / "session-monitor-arm.py")
    hook = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(hook)
    except SystemExit:
        pass
    started = hook._process_start_time(str(os.getpid()))
    assert started is not None and started <= time.time() + 1 and started > time.time() - 7 * 86400
