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
    monkeypatch.setattr(
        "empirica.core.loop_scheduler.persistent_listener.installed_listener_ids", lambda *a, **k: set()
    )
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda *a, **k: {})
    assert mc.handle_mesh_tail_command(_here_args()) == 0
    assert capsys.readouterr() == ("", "")


def test_here_follows_only_this_practice_and_stops_when_its_parent_goes(tmp_path, monkeypatch, capsys):
    from empirica.cli.command_handlers import mesh_commands as mc

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("ai_id: lab\n")
    monkeypatch.setattr(
        "empirica.core.loop_scheduler.persistent_listener.installed_listener_ids", lambda *a, **k: {"lab", "other"}
    )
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


# ── one follower per practice per Claude process (prop_ku3jtvgldrb6pi233k4ubk46iu) ─────────────────────────────────────


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


def test_the_second_follower_in_one_claude_process_finds_the_lock_held(home):
    from empirica.core.loop_scheduler.wake_tail import claim_follower, follower_running

    env = {"CLAUDE_PID": "4242"}
    first = claim_follower("lab", env)
    assert first and follower_running("lab", "4242")
    assert claim_follower("lab", env) is False  # the plugin monitor holds it; a Monitor-tool arm exits quietly
    assert claim_follower("lab", {"CLAUDE_PID": "5151"})  # another Claude process: its own follower
    assert claim_follower("lab", {}) is None  # a person at a terminal: nothing to lock
    first.close()
    assert not follower_running("lab", "4242") and claim_follower("lab", env)  # flock frees itself when the holder dies


def test_mesh_tail_exits_quietly_when_this_claude_already_follows_the_practice(home, monkeypatch, capsys):
    import types

    from empirica.cli.command_handlers import mesh_commands as mc
    from empirica.core.loop_scheduler.wake_tail import claim_follower

    monkeypatch.setenv("CLAUDE_PID", "4242")
    monkeypatch.setattr(os, "execvp", lambda *a: None)  # the idle hand-over, not run in a test
    held = claim_follower("lab")
    assert held
    called = []
    monkeypatch.setattr(
        "empirica.core.loop_scheduler.wake_tail.follow_from_end", lambda *a, **k: called.append(1) or iter(())
    )
    assert mc.handle_mesh_tail_command(types.SimpleNamespace(instance="lab", here=False)) == 0
    assert called == [] and capsys.readouterr() == ("", "")
    held.close()


def test_the_arm_hook_sees_a_held_follower_and_does_not_wait_outside_the_cli(home, monkeypatch):
    import importlib.util

    from empirica.core.loop_scheduler.wake_tail import claim_follower

    sys.path.insert(0, str(HOOKS.parent / "lib"))
    spec = importlib.util.spec_from_file_location("monitor_arm_lock", HOOKS / "session-monitor-arm.py")
    hook = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(hook)
    except SystemExit:
        pass
    monkeypatch.setenv("CLAUDE_PID", "4242")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "claude-vscode")
    assert hook._plugin_follower_running("lab") is False
    held = claim_follower("lab")
    assert held and hook._plugin_follower_running("lab") is True
    held.close()


def test_the_plugin_declares_the_inbox_monitor_as_the_docs_define_it():
    """A bare array at monitors/monitors.json; entries are strict objects (name, command, description, when)."""
    import json

    entries = json.loads((HOOKS.parent / "monitors" / "monitors.json").read_text())
    assert isinstance(entries, list) and len(entries) == 1
    (entry,) = entries
    assert set(entry) <= {"name", "command", "description", "when"} and {"name", "command", "description"} <= set(entry)
    assert entry["command"] == "empirica mesh tail --here"


# ── idle, never exit, as the plugin monitor; no lock files left behind (prop_fhe54sdkdrfpfos465etaagyfi) ───────────────


def test_here_with_nothing_to_follow_idles_until_claude_exits_instead_of_exiting(tmp_path, monkeypatch):
    """A plugin monitor that exits, even 0 with no output, is reported to the model and costs a turn."""
    from empirica.cli.command_handlers import mesh_commands as mc

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_PID", "4242")
    execs = []
    monkeypatch.setattr(os, "execvp", lambda prog, argv: execs.append(argv))
    assert mc.handle_mesh_tail_command(_here_args()) == 0
    assert [e[:2] + e[3:] for e in execs] == [["sh", "-c", "4242"]]  # outside a practice there is no file to wait for


def test_a_follower_finding_the_lock_held_idles_too(home, monkeypatch):
    import types

    from empirica.cli.command_handlers import mesh_commands as mc
    from empirica.core.loop_scheduler.wake_tail import claim_follower

    monkeypatch.setenv("CLAUDE_PID", "4242")
    held = claim_follower("lab")
    assert held
    execs = []
    monkeypatch.setattr(os, "execvp", lambda prog, argv: execs.append(argv))
    assert mc.handle_mesh_tail_command(types.SimpleNamespace(instance="lab", here=False)) == 0
    assert execs and execs[0][3] == "4242" and execs[0][5:] == ["empirica", "mesh", "tail", "lab"]
    held.close()


def test_lock_files_of_dead_claude_processes_are_cleared_and_a_follower_removes_its_own(home, monkeypatch):
    from empirica.core.loop_scheduler import wake_tail as wt

    locks = home / ".empirica" / "locks"
    locks.mkdir(parents=True)
    dead, alive = locks / "mesh-tail.lab.999999.lock", locks / f"mesh-tail.lab.{os.getpid()}.lock"
    dead.write_text("")
    alive.write_text("")
    monkeypatch.setattr(wt, "process_alive", lambda pid: str(pid) == str(os.getpid()))
    handle = wt.claim_follower("other", {"CLAUDE_PID": str(os.getpid())})
    assert not dead.exists() and alive.exists()
    own = locks / f"mesh-tail.other.{os.getpid()}.lock"
    assert own.exists()
    wt.release_follower(handle)
    assert not own.exists()


def test_the_idle_loop_ends_when_its_process_does(tmp_path):
    import subprocess
    import time

    target = subprocess.Popen(["sleep", "1"])
    from empirica.core.loop_scheduler.wake_tail import _IDLE_LOOP

    loop = subprocess.Popen(["sh", "-c", _IDLE_LOOP.replace("sleep 30", "sleep 0.2"), str(target.pid)])
    target.wait()
    deadline = time.time() + 5
    while loop.poll() is None and time.time() < deadline:
        time.sleep(0.1)
    assert loop.poll() == 0


def test_the_arm_hook_names_the_session_folders_practice_first(tmp_path, monkeypatch):
    """Without EMPIRICA_INSTANCE_ID the resolver returned nothing, and with another practice's transaction open it named
    that practice; the folder's project.yaml is what --here reads too (goal aa84397d)."""
    import importlib.util

    sys.path.insert(0, str(HOOKS.parent / "lib"))
    spec = importlib.util.spec_from_file_location("monitor_arm_folder", HOOKS / "session-monitor-arm.py")
    hook = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(hook)
    except SystemExit:
        pass
    (tmp_path / "web" / ".empirica").mkdir(parents=True)
    (tmp_path / "web" / ".empirica" / "project.yaml").write_text("ai_id: empirica-web\n")
    (tmp_path / "web" / "src").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "web" / "src"))
    assert hook._session_folder_ai_id() == "empirica-web"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert hook._session_folder_ai_id() is None  # no practice here: the resolver is the fallback


def test_listener_off_can_stop_a_plugin_monitors_follower(tmp_path, monkeypatch):
    """A plugin monitor has no Monitor task id; its follower records its pid in the lock file and stop_follower signals it."""
    import subprocess
    import time

    from empirica.core.loop_scheduler import wake_tail as wt

    code = (
        "import time; from empirica.core.loop_scheduler.wake_tail import claim_follower; "
        "h = claim_follower('lab', {'CLAUDE_PID': '777'}); print('held', flush=True); time.sleep(30)"
    )
    env = {**os.environ, "HOME": str(tmp_path)}
    child = subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True)
    assert child.stdout.readline().strip() == "held"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert wt.stop_follower("lab", "777") == child.pid
    child.wait(timeout=10)
    assert child.returncode == -15  # ended by SIGTERM (the child sets no handler)
    time.sleep(0.1)
    assert not wt.follower_running("lab", "777")
    assert wt.stop_follower("lab", "777") is None  # nothing left to stop
