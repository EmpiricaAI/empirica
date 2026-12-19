"""The WSLg fallback: a system unit with User=<person> when the user manager runs but its bus is hidden (1.20, goal 28da8515).

Measured on a WSL2 box (mesh-support, 2026-12-17): WSLg's tmpfs over /run/user/<uid> hides the user manager's bus from every
session, so `systemctl --user` fails while user@<uid> runs. Core never runs sudo: as non-root, install stages the unit and
hands back one command.
"""

from __future__ import annotations

import subprocess

import pytest

from empirica.core.loop_scheduler import persistent_listener as pl


def _cp(stdout="", rc=0):
    return subprocess.CompletedProcess(["systemctl"], rc, stdout, "")


@pytest.fixture
def system(tmp_path, monkeypatch):
    """A host where the user bus is unreachable, the user manager runs, and /etc/systemd/system is tmp_path."""
    etc = tmp_path / "etc"
    etc.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(pl.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(pl, "SYSTEMD_SYSTEM_DIR", etc)
    monkeypatch.setattr(pl, "is_launchd_available", lambda: False)
    monkeypatch.setattr(pl, "is_systemd_available", lambda: False)
    monkeypatch.setattr(pl, "_username", lambda: "facundo")
    calls = []
    state = {"active": set()}

    def fake_system(*args):
        calls.append(args)
        if args[0] == "is-active":
            unit = args[1]
            if unit.startswith("user@"):
                return _cp("active\n")
            return _cp("active\n" if unit in state["active"] else "inactive\n", 0 if unit in state["active"] else 3)
        if args[0] == "enable":
            state["active"].add(args[-1])
        return _cp()

    monkeypatch.setattr(pl, "_systemctl_system", fake_system)
    monkeypatch.setattr(pl, "_pid1_name", lambda: "systemd")
    monkeypatch.setattr(pl.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(pl.sys, "platform", "linux")
    return {"etc": etc, "home": home, "calls": calls, "state": state}


def test_the_fallback_is_chosen_only_when_the_user_manager_runs(system, monkeypatch):
    assert pl.PersistentListenerService("/usr/bin/empirica").backend == "systemd-system"
    # a CI runner or container: systemd is init, but no user manager runs for this account
    monkeypatch.setattr(pl, "_systemctl_system", lambda *a: _cp("inactive\n", 3))
    assert pl.PersistentListenerService("/usr/bin/empirica").backend == "unavailable"


def test_without_root_install_stages_the_unit_and_returns_one_command(system, monkeypatch):
    monkeypatch.setattr(pl, "_is_root", lambda: False)
    svc = pl.PersistentListenerService("/usr/bin/empirica")
    with pytest.raises(pl.ListenerNeedsPrivilege) as e:
        svc.install("lab")
    staged = system["home"] / ".empirica" / "listener-units" / "empirica-listener-lab.service"
    unit = staged.read_text()
    assert "User=facundo" in unit.splitlines() and "WantedBy=multi-user.target" in unit
    assert "ExecStart=/usr/bin/empirica loop listen --instance lab" in unit
    assert e.value.command.startswith(f"sudo install -m 0644 {staged} {system['etc']}/empirica-listener-lab.service")
    assert "sudo systemctl enable --now empirica-listener-lab.service" in e.value.command
    assert isinstance(e.value, pl.ListenerServiceUnavailable)  # every install caller already prints this
    assert not (system["etc"] / "empirica-listener-lab.service").exists()  # nothing written to /etc without root


def test_as_root_it_installs_and_a_repeat_asks_for_nothing(system, monkeypatch):
    monkeypatch.setattr(pl, "_is_root", lambda: True)
    svc = pl.PersistentListenerService("/usr/bin/empirica")
    path = svc.install("lab")
    assert path == system["etc"] / "empirica-listener-lab.service" and path.is_file()
    assert ("enable", "--now", "empirica-listener-lab.service") in system["calls"]
    status = svc.status("lab")
    assert status.backend == "systemd-system" and status.installed and status.active
    # the same unit, installed and active: a later setup run as a normal user needs no sudo
    monkeypatch.setattr(pl, "_is_root", lambda: False)
    assert svc.install("lab") == path
    assert pl.installed_listener_ids(system["home"]) == {"lab"}


def test_another_accounts_system_unit_is_not_ours(system):
    (system["etc"] / "empirica-listener-theirs.service").write_text("[Service]\nUser=luis\n")
    assert pl.installed_listener_ids(system["home"]) == set()


def test_uninstall_without_root_says_what_to_run(system, monkeypatch):
    (system["etc"] / "empirica-listener-lab.service").write_text("[Service]\nUser=facundo\n")
    monkeypatch.setattr(pl, "_is_root", lambda: False)
    with pytest.raises(pl.ListenerNeedsPrivilege) as e:
        pl.PersistentListenerService("/usr/bin/empirica").uninstall("lab")
    assert e.value.command.startswith("sudo systemctl disable --now empirica-listener-lab.service")


def test_the_manual_commands_name_the_right_scope():
    assert (
        pl.privileged_command("systemd-system", "restart", "lab")
        == "sudo systemctl restart empirica-listener-lab.service"
    )
    assert pl.privileged_command("systemd", "logs", "lab") == "journalctl --user -u empirica-listener-lab.service"
    assert pl.privileged_command("systemd-system", "logs", "lab") == "journalctl -u empirica-listener-lab.service"
