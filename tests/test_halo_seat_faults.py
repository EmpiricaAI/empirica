"""Two faults from Francisco's shared-server seat (prop_a4kz3o44x, 1.17.20, pipx):

1. doctor walks every parent of the working directory looking for a source checkout; at /home it asked whether
   /home/empirica/__init__.py is a file, /home/empirica being another account's home, and Path.is_file raised
   PermissionError. An unreadable place is simply not a checkout.
2. project-bootstrap without --project-id, outside a Claude Code context, went from the session context straight to the
   git-remote match; the practice's own .empirica/project.yaml (documented as step 2) was never read.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from empirica.cli.command_handlers import doctor, project_bootstrap


def test_an_unreadable_parent_is_not_a_checkout(tmp_path, monkeypatch):
    real_is_file = Path.is_file

    def is_file(self):
        if self.parent.name == "empirica" and self.parent.parent == tmp_path:
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)
    assert doctor._is_checkout(tmp_path) is False


def test_the_checkout_search_survives_an_unreadable_home(tmp_path, monkeypatch):
    (tmp_path / "work" / "practice").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "work"))
    real_is_file = Path.is_file

    def is_file(self):
        if str(self).startswith(str(tmp_path / "empirica")):
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)
    assert doctor._find_checkout(tmp_path / "work" / "practice") is None


def test_bootstrap_reads_the_practice_project_yaml_outside_a_session_context(tmp_path, monkeypatch):
    practice = tmp_path / "empirica-legal"
    (practice / ".empirica").mkdir(parents=True)
    (practice / ".empirica" / "project.yaml").write_text(
        "project_id: 11111111-2222-3333-4444-555555555555\nai_id: empirica-legal\n"
    )
    sub = practice / "docs"
    sub.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=practice, check=True)
    monkeypatch.chdir(sub)
    monkeypatch.setattr(project_bootstrap, "_resolve_project_via_context", lambda: None)
    monkeypatch.setattr(project_bootstrap, "_resolve_project_via_git", lambda fmt: pytest.fail("git fallback reached"))
    project_id, err = project_bootstrap._auto_detect_project_id(None, "json")
    assert err is None and project_id == "11111111-2222-3333-4444-555555555555"


def test_without_a_project_yaml_the_git_fallback_still_runs(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project_bootstrap, "_resolve_project_via_context", lambda: None)
    monkeypatch.setattr(project_bootstrap, "_resolve_project_via_git", lambda fmt: ("from-git", None))
    assert project_bootstrap._auto_detect_project_id(None, "json") == ("from-git", None)


def test_serve_service_install_refuses_without_the_api_extra(monkeypatch, capsys):
    """prop_qjrjew6sj: the unit was written and could never start; now nothing is written."""
    import types

    from empirica.cli.command_handlers import provision_practice_commands, serve_commands
    from empirica.core.loop_scheduler import persistent_serve

    monkeypatch.setattr(provision_practice_commands, "_api_extra_missing", lambda: "No module named 'uvicorn'")
    monkeypatch.setattr(persistent_serve.PersistentServeService, "install", lambda *a, **k: pytest.fail("unit written"))
    code = serve_commands.handle_serve_service_command(types.SimpleNamespace(action="install", output="json"))
    out = capsys.readouterr().out
    assert code == 1 and "[api] extra" in out and "uvicorn" in out
