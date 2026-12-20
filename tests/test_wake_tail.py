"""The wake-log Monitor follows from the end without replaying the log (prop_zipslstpsbhbxmtt7o6fh7l62i).

`tail -F -n 0` printed the whole file at the first appended line on rust-coreutils 0.2.2 (Ubuntu 25.10). Core renders
`tail -c +<size+1> -F` instead, from one helper."""

from __future__ import annotations

from empirica.cli.command_handlers import doctor
from empirica.core.cockpit import listener_processes as lp
from empirica.core.loop_scheduler.wake_tail import tail_from_end_argv, tail_from_end_shell


def test_the_shell_form_starts_after_the_current_size_and_survives_a_missing_log():
    cmd = tail_from_end_shell("~/.empirica/loop_fires.log")
    assert (
        cmd
        == "tail -c +$(( $(wc -c < ~/.empirica/loop_fires.log 2>/dev/null || echo 0) + 1 )) -F ~/.empirica/loop_fires.log"
    )
    assert "-n 0" not in cmd
    assert "'/tmp/a b/log'" in tail_from_end_shell("/tmp/a b/log")  # a path with a space is quoted


def test_the_argv_form_measures_the_file_here(tmp_path):
    log = tmp_path / "log"
    log.write_text("x" * 41)
    assert tail_from_end_argv(log) == ["tail", "-c", "+42", "-F", str(log)]
    assert tail_from_end_argv(tmp_path / "missing")[2] == "+1"


def test_a_monitor_running_the_new_form_is_still_recognised_with_its_ai_id(monkeypatch):
    cmd = (
        tail_from_end_shell("~/.empirica/loop_fires.log")
        + ' 2>/dev/null | grep -E --line-buffered \'"instance_id": "lab"\''
    )
    monkeypatch.setattr(lp, "own_ps_output", lambda *a, **k: f"  4242     777 /bin/bash -c {cmd}\n")
    procs = lp.walk_listener_processes()
    assert [p["kind"] for p in procs] == ["log_tail"] and lp._ai_id_from_listener_cmdline(procs[0]["cmdline"]) == "lab"


def test_doctor_warns_when_the_monitors_tail_does_not_give_one_line_per_event(monkeypatch):
    monkeypatch.setattr(
        doctor.shutil if hasattr(doctor, "shutil") else __import__("shutil"), "which", lambda n: "/usr/bin/tail"
    )
    answers = iter([1, 2001])  # ours, then plain -n 0 on a replaying tail
    monkeypatch.setattr(doctor, "_tail_lines_after_one_append", lambda argv_for: next(answers))
    c = doctor.check_wake_tail()
    assert c.status == doctor.PASS and "replays (2001 lines for 1)" in c.detail
    answers = iter([2001, 2001])
    monkeypatch.setattr(doctor, "_tail_lines_after_one_append", lambda argv_for: next(answers))
    assert doctor.check_wake_tail().status == doctor.WARN
