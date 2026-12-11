"""Reinstalling the listener service keeps the environment a seat added to its unit (goal 47cf77a2, mesh-support
prop_cezg3pji): every `setup-claude-code --force` wrote the template over it, and the wake service stopped."""

from __future__ import annotations

import plistlib
import subprocess

from empirica.core.loop_scheduler import persistent_listener as pl


def _service(backend):
    svc = pl.PersistentListenerService.__new__(pl.PersistentListenerService)
    svc.backend = backend
    svc.empirica_bin = "/usr/local/bin/empirica"
    return svc


def _ok(*args, **_kw):
    return subprocess.CompletedProcess(args, 0, "", "")


def test_launchd_keeps_added_keys_and_path_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_launchd_agents_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_launchctl", _ok)
    monkeypatch.setattr(pl.PersistentListenerService, "_purge_legacy_launchd_plist", lambda self, a: None)
    svc = _service("launchd")
    plist = svc._install_launchd("empirica", tmp_path / "l.log")
    data = plistlib.loads(plist.read_bytes())
    data["EnvironmentVariables"].update({"EMPIRICA_LISTENER_WAKE": "1", "PATH": "/Users/me/.local/bin:/usr/bin"})
    plist.write_bytes(plistlib.dumps(data))
    svc._install_launchd("empirica", tmp_path / "l.log")
    env = plistlib.loads(plist.read_bytes())["EnvironmentVariables"]
    assert env["EMPIRICA_LISTENER_WAKE"] == "1"
    parts = env["PATH"].split(":")
    assert parts[0] == "/Users/me/.local/bin" and "/opt/homebrew/bin" in parts and parts.count("/usr/bin") == 1


def test_systemd_keeps_environment_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_systemd_user_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_systemctl", _ok)
    monkeypatch.setattr(pl.PersistentListenerService, "_purge_legacy_systemd_unit", lambda self, a: None)
    svc = _service("systemd")
    unit = svc._install_systemd("empirica", tmp_path / "l.log")
    text = unit.read_text().replace(
        "Type=simple\n", "Type=simple\nEnvironment=EMPIRICA_LISTENER_WAKE=1\nEnvironmentFile=-%h/.empirica/env\n"
    )
    unit.write_text(text)
    svc._install_systemd("empirica", tmp_path / "l.log")
    again = unit.read_text()
    assert "Environment=EMPIRICA_LISTENER_WAKE=1" in again and "EnvironmentFile=-%h/.empirica/env" in again
    assert again.count("Environment=EMPIRICA_LISTENER_WAKE=1") == 1


def test_a_fresh_install_is_the_template(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_systemd_user_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_systemctl", _ok)
    monkeypatch.setattr(pl.PersistentListenerService, "_purge_legacy_systemd_unit", lambda self, a: None)
    unit = _service("systemd")._install_systemd("empirica", tmp_path / "l.log")
    assert "Environment=" not in unit.read_text()


def test_an_environment_that_is_not_a_dict_falls_back_to_the_template(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_launchd_agents_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_launchctl", _ok)
    monkeypatch.setattr(pl.PersistentListenerService, "_purge_legacy_launchd_plist", lambda self, a: None)
    svc = _service("launchd")
    plist = svc._install_launchd("empirica", tmp_path / "l.log")
    data = plistlib.loads(plist.read_bytes())
    data["EnvironmentVariables"] = ["not", "a", "dict"]
    plist.write_bytes(plistlib.dumps(data))
    svc._install_launchd("empirica", tmp_path / "l.log")
    assert isinstance(plistlib.loads(plist.read_bytes())["EnvironmentVariables"], dict)
