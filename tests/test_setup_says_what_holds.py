"""setup asked questions, saved two addresses when somebody pressed Enter to skip them, and ended with a text that did not depend on the
machine (goal c4d36b1f, 2026-12-30)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from empirica.cli.command_handlers import setup_claude_code as setup
from tests.practice_box import box  # noqa: F401  # pyright: ignore[reportUnusedImport]


class _Loader:
    def __init__(self, cortex: dict, ntfy: dict):
        self._cortex, self._ntfy = cortex, ntfy

    def reload(self): ...

    def get_cortex_config(self):
        return self._cortex

    def get_ntfy_config(self):
        return self._ntfy


def _state(monkeypatch, *, url=None, signed_in=False, ntfy=None) -> dict:
    loader = _Loader({"url": url}, ntfy or {})
    monkeypatch.setattr("empirica.config.credentials_loader.get_credentials_loader", lambda: loader)
    monkeypatch.setattr("empirica.core.auth.cortex_oauth.cortex_configured", lambda _loader=None: signed_in)
    return setup._check_credentials_state()


def test_setup_asks_nothing():
    calls = [
        n.func.id
        for n in ast.walk(ast.parse(Path(setup.__file__).read_text()))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    ]
    assert "input" not in calls


def test_no_cortex_is_not_a_fault(monkeypatch, capsys):
    state = _state(monkeypatch)
    assert state["issues"] == [] and state["cortex_ok"] is False
    setup._print_credentials_summary(state)
    said = capsys.readouterr().out
    assert "not connected" in said and "empirica auth login" in said and "⚠" not in said


def test_an_address_without_a_sign_in_is_said_with_the_way_out(monkeypatch, capsys):
    setup._print_credentials_summary(_state(monkeypatch, url="https://c.example"))
    said = capsys.readouterr().out
    assert "⚠" in said and "local server" in said and "credentials.yaml" in said and "not connected" not in said


@pytest.mark.parametrize(
    ("ntfy", "issues"), [({}, 1), ({"url": "u", "token": "t"}, 0), ({"url": "u", "user": "a", "password": "b"}, 0)]
)
def test_signed_in(monkeypatch, capsys, ntfy, issues):
    monkeypatch.setattr("empirica.core.auth.cortex_oauth.cortex_bearer", lambda: {"bearer": "x"})
    state = _state(monkeypatch, url="https://c.example", signed_in=True, ntfy=ntfy)
    assert len(state["issues"]) == issues
    setup._print_credentials_summary(state)
    assert "✓ signed in (https://c.example)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("status", "said", "unsaid"),
    [
        (
            {"semantic": True, "embeddings": "x/y", "qdrant_url": "http://q"},
            "✓ ready (x/y, vectors at http://q)",
            "pip install",
        ),
        ({"semantic": False, "reason": "no store answers"}, "no store answers", "✓"),
    ],
)
def test_search_is_reported_as_it_is(monkeypatch, capsys, status, said, unsaid):
    monkeypatch.setattr("empirica.core.qdrant.connection.semantic_layer_status", lambda: status)
    monkeypatch.setattr("empirica.core.qdrant.connection.local_server_service", lambda _s: None)
    setup._print_search_summary()
    out = capsys.readouterr().out
    assert said in out and unsaid not in out


def test_the_command_in_an_empty_home(box):  # noqa: F811
    practice, run = box
    done = run(
        sys.executable,
        "-m",
        "empirica.cli.cli_core",
        "setup",
        *("--skip-claude-md", "--skip-listener-service", "--skip-credentials"),
    )
    assert done.returncode == 0, done.stderr[-400:]
    assert "--skip-credentials has no effect any more" in done.stderr
    home = practice.parent
    assert "not installed (--skip-claude-md)" in done.stdout and not (home / ".claude" / "CLAUDE.md").exists()
    assert str(home / ".claude" / "settings.json") in done.stdout and "Restart Claude Code" in done.stdout
    assert not (home / ".empirica" / "credentials.yaml").exists()


def test_an_expired_sign_in_is_not_ticked(monkeypatch, capsys):
    monkeypatch.setattr(
        "empirica.core.auth.cortex_oauth.cortex_bearer", lambda: {"bearer": None, "reason": "it expired"}
    )
    setup._print_credentials_summary(
        _state(monkeypatch, url="https://c.example", signed_in=True, ntfy={"url": "u", "token": "t"})
    )
    said = capsys.readouterr().out
    assert "it expired" in said and "✓" not in said


def test_a_running_local_server_is_not_installed_again(monkeypatch, capsys):
    loading = {"semantic": False, "reason": "the model is still loading"}
    monkeypatch.setattr("empirica.core.qdrant.connection.semantic_layer_status", lambda: loading)
    monkeypatch.setattr("empirica.core.qdrant.connection.local_server_service", lambda _s: "http://x")
    setup._print_search_summary()
    said = capsys.readouterr().out
    assert "still loading" in said and "install" not in said


@pytest.mark.parametrize(
    ("prefix", "how"),
    [
        ("/home/a/.local/share/pipx/venvs/empirica", "pipx install"),
        ("/opt/homebrew/Cellar/empirica/1/libexec", "brew uninstall"),
        ("/opt/homebrew/opt/python@3.13", " -m pip install 'empirica[api]'"),
        ("/home/a/.local/share/uv/tools/empirica", "uv tool install"),
        ("/venv", " -m pip install"),
    ],
)
def test_the_local_server_is_added_to_this_installation(monkeypatch, prefix, how):
    monkeypatch.setattr("importlib.util.find_spec", lambda _name: None)
    monkeypatch.setattr(setup.sys, "prefix", prefix)
    monkeypatch.setattr(setup, "_checkout_of_this_install", lambda: None)
    assert how in (setup._install_api_extra() or "")


def test_a_checkout_is_installed_from_where_it_lies(monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda _name: None)
    monkeypatch.setattr(setup.sys, "prefix", "/home/a/.local/share/pipx/venvs/empirica")
    monkeypatch.setattr(setup, "_checkout_of_this_install", lambda: "/home/a/my code/empirica")
    assert setup._install_api_extra() == "pipx install --force --editable '/home/a/my code/empirica[api]'"
