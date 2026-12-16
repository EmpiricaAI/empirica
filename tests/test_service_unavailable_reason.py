"""Why no persistent listener can be installed, in words that say what to do (mesh-support prop_aej3z5fgu5at5j47bpzmoghrom).

On WSL2 with systemd on, the user manager can lack its bus (WSLg holds /run/user/<uid>); core said 'Linux/WSL2 needs
systemd-user', which reads as 'turn systemd on' to someone who already has."""

from __future__ import annotations

import subprocess

import pytest

from empirica.core.loop_scheduler import persistent_listener as pl


@pytest.fixture
def host(monkeypatch):
    state = {"platform": "linux", "systemctl": "/usr/bin/systemctl", "pid1": "systemd", "stderr": ""}
    monkeypatch.setattr(pl.sys, "platform", "linux")
    monkeypatch.setattr(pl.shutil, "which", lambda name: state["systemctl"] if name == "systemctl" else None)
    monkeypatch.setattr(pl, "_pid1_name", lambda: state["pid1"])
    monkeypatch.setattr(pl.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", state["stderr"]))
    return state


def test_systemd_running_without_a_user_bus_is_named(host):
    host["stderr"] = "Failed to connect to bus: No such file or directory"
    reason = pl.service_unavailable_reason()
    assert "systemd is running" in reason and "user manager" in reason and "WSLg" in reason


def test_systemd_not_pid1_says_turn_it_on(host):
    host["pid1"] = "init"
    host["stderr"] = "System has not been booted with systemd as init system (PID 1)."
    reason = pl.service_unavailable_reason()
    assert "systemd=true" in reason and "/etc/wsl.conf" in reason


def test_no_systemctl_at_all(host):
    host["systemctl"] = None
    assert "systemctl" in pl.service_unavailable_reason()


def test_the_install_error_carries_the_reason(host, monkeypatch):
    host["stderr"] = "Failed to connect to bus: No such file or directory"
    svc = pl.PersistentListenerService(empirica_bin="/bin/true")
    assert svc.backend == "unavailable"
    with pytest.raises(pl.ListenerServiceUnavailable, match="user manager"):
        svc.install("x")


def test_an_unreadable_pid1_is_not_read_as_systemd_off(host):
    """hidepid or a sandbox hides /proc/1; that must not turn a missing user bus into 'turn systemd on' (1.19.1 sweep)."""
    host["pid1"] = ""
    host["stderr"] = "Failed to connect to bus: No such file or directory"
    assert "user manager" in pl.service_unavailable_reason()


def test_an_unreadable_pid1_on_a_host_without_systemd_says_turn_it_on(host):
    host["pid1"] = ""
    host["stderr"] = (
        "System has not been booted with systemd as init system (PID 1). Can't operate.\nFailed to connect to bus: Host is down"
    )
    assert "systemd=true" in pl.service_unavailable_reason()
