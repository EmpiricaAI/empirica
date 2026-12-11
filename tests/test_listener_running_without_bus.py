"""systemctl --user answers not-running without the session bus; the service's own cgroup decides then, so session
start does not tell the AI to arm a second loop listen beside the running service (prop_g35x2c3ydjgzdlomsxx2dhygv4).
An orphan adopted by systemd --user is not the service (1.18.7 sweep)."""

from __future__ import annotations

import subprocess

import pytest

from empirica.core.cockpit import listener_processes as lp

PROCS = [
    {"pid": 2204, "ppid": 1952, "kind": "loop_listen", "cmdline": "python empirica loop listen --instance empirica"},
    {"pid": 2300, "ppid": 1952, "kind": "loop_listen", "cmdline": "python empirica loop listen --instance orphaned"},
]
CGROUPS = {
    2204: "0::/user.slice/user-1001.slice/user@1001.service/app.slice/empirica-listener-empirica.service\n",
    2300: "0::/user.slice/user-1001.slice/user@1001.service/app.slice/empirica-tmux.service\n",
}


@pytest.fixture(autouse=True)
def _linux(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr(lp, "walk_listener_processes", lambda: PROCS)


def _running(ai_id):
    return lp.systemd_user_listener_running(ai_id, cgroup_of=lambda pid: CGROUPS.get(pid, ""))


def test_a_listener_in_its_service_unit_counts_as_running():
    assert _running("empirica") is True


def test_an_orphan_adopted_by_systemd_user_does_not():
    assert _running("orphaned") is False


def test_another_practice_name_does_not_match_by_prefix():
    assert _running("empiric") is False


def test_not_on_linux_it_never_decides(monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    assert _running("empirica") is False


def test_is_listener_running_falls_back_when_systemctl_says_no(monkeypatch):
    from empirica.core.loop_scheduler import persistent_listener as pl

    monkeypatch.setattr(pl.PersistentListenerService, "is_running", lambda self, ai: False)
    monkeypatch.setattr(lp, "systemd_user_listener_running", lambda ai, cgroup_of=None: ai == "empirica")
    assert pl.is_listener_running("empirica") is True and pl.is_listener_running("other") is False


def test_ps_that_refuses_u_falls_back_to_e(monkeypatch):
    """busybox ps (the alpine image) rejects -u and prints nothing: that read as 'no listeners' with no error."""
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1 if "-u" in argv else 0, "" if "-u" in argv else "1 0 init\n", "")

    monkeypatch.setattr(lp.subprocess, "run", run)
    assert lp.own_ps_output("pid=,ppid=,args=") == "1 0 init\n" and calls[-1][:2] == ["ps", "-eo"]


def test_an_ai_id_with_a_dot_matches_the_installers_unit_name(monkeypatch):
    """The installer turns '.' into '-' in the unit name (persistent_listener._safe); the match must use that name."""
    procs = [{"pid": 7, "ppid": 1952, "kind": "loop_listen", "cmdline": "empirica loop listen --instance my.site"}]
    monkeypatch.setattr(lp, "walk_listener_processes", lambda: procs)
    cgroup = "0::/user.slice/user@1001.service/app.slice/empirica-listener-my-site.service\n"
    assert lp.systemd_user_listener_running("my.site", cgroup_of=lambda pid: cgroup) is True
