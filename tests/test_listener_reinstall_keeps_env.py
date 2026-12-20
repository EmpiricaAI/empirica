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


# ── the legacy-named file's environment (goal c9d41758, mesh-support prop_sd6obd3tenffpp7fhntegrjdwa) ─────────────────
# The tests above stub the legacy purge out. With it running, installing `empirica-mesh-support` unloads and deletes
# com.empirica.listener.mesh-support.plist (the pre-canonical short name) and wrote the canonical file from the template:
# a seat whose keys lived in the short-named file lost them at every setup-claude-code --force.


def test_launchd_carries_the_legacy_files_environment_into_the_canonical_one(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_launchd_agents_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_launchctl", _ok)
    svc = _service("launchd")
    legacy = svc._install_launchd("mesh-support", tmp_path / "l.log")  # what a short-name `mesh on` wrote
    data = plistlib.loads(legacy.read_bytes())
    data["EnvironmentVariables"].update(
        {"EMPIRICA_LISTENER_WAKE": "1", "EMPIRICA_WAKE_OVER_SUGGESTION": "1", "PATH": "/Users/p/.local/bin:/usr/bin"}
    )
    legacy.write_bytes(plistlib.dumps(data))
    canonical = svc._install_launchd("empirica-mesh-support", tmp_path / "l.log")
    assert not legacy.exists() and canonical.name == "com.empirica.listener.empirica-mesh-support.plist"
    env = plistlib.loads(canonical.read_bytes())["EnvironmentVariables"]
    assert env["EMPIRICA_LISTENER_WAKE"] == "1" and env["EMPIRICA_WAKE_OVER_SUGGESTION"] == "1"
    assert env["PATH"].split(":")[0] == "/Users/p/.local/bin"


def test_launchd_canonical_keys_win_over_the_legacy_files(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_launchd_agents_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_launchctl", _ok)
    svc = _service("launchd")
    legacy = svc._install_launchd("mesh-support", tmp_path / "l.log")
    canonical = tmp_path / "com.empirica.listener.empirica-mesh-support.plist"
    canonical.write_bytes(legacy.read_bytes())  # two installs left both files
    for path, extra in (
        (legacy, {"EMPIRICA_LISTENER_WAKE": "old", "ONLY_IN_LEGACY": "kept"}),
        (canonical, {"EMPIRICA_LISTENER_WAKE": "new"}),
    ):
        d = plistlib.loads(path.read_bytes())
        d["EnvironmentVariables"].update(extra)
        path.write_bytes(plistlib.dumps(d))
    env = plistlib.loads(svc._install_launchd("empirica-mesh-support", tmp_path / "l.log").read_bytes())[
        "EnvironmentVariables"
    ]
    assert env["EMPIRICA_LISTENER_WAKE"] == "new" and env["ONLY_IN_LEGACY"] == "kept"


def test_systemd_carries_the_legacy_units_environment_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_systemd_user_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_systemctl", _ok)
    svc = _service("systemd")
    legacy = svc._install_systemd("mesh-support", tmp_path / "l.log")
    legacy.write_text(
        legacy.read_text().replace("Type=simple\n", "Type=simple\nEnvironment=EMPIRICA_LISTENER_WAKE=1\n")
    )
    canonical = svc._install_systemd("empirica-mesh-support", tmp_path / "l.log")
    assert not legacy.exists() and "Environment=EMPIRICA_LISTENER_WAKE=1" in canonical.read_text()


def test_an_unparseable_plist_is_kept_as_a_backup_not_lost_silently(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(pl, "_launchd_agents_dir", lambda: tmp_path)
    monkeypatch.setattr(pl, "_launchctl", _ok)
    plist = tmp_path / "com.empirica.listener.empirica.plist"
    plist.write_text(
        "<plist><dict><key>EnvironmentVariables</key><dict><key>EMPIRICA_LISTENER_WAKE</key>"
    )  # truncated edit
    with caplog.at_level("WARNING", logger=pl.logger.name):
        _service("launchd")._install_launchd("empirica", tmp_path / "l.log")
    backup = tmp_path / "com.empirica.listener.empirica.plist.unreadable.bak"
    assert backup.read_text().endswith("EMPIRICA_LISTENER_WAKE</key>")
    assert any("does not parse" in r.message for r in caplog.records)
