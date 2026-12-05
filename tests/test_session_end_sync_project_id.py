"""session-end's /v1/sync project id survives an older core (ecodex prop_hhkyqwwe, 2026-12-05).

A vendored hook running on a core without seat_project_id swallowed the ImportError and posted project_id ''.
"""

from __future__ import annotations

import builtins
import importlib.util
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/session-end-postflight.py"


def _hook():
    spec = importlib.util.spec_from_file_location("session_end_postflight_under_test", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_an_older_core_without_seat_project_id_still_sends_the_id(tmp_path, monkeypatch):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("name: x\nproject_id: 'abc-123'\n")
    hook = _hook()
    real_import = builtins.__import__

    def no_seat(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "empirica.utils.yaml_cache" and "seat_project_id" in (fromlist or ()):
            raise ImportError("cannot import name 'seat_project_id'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", no_seat)
    assert hook._push_project_id(tmp_path) == "abc-123"


def test_a_current_core_uses_seat_project_id(tmp_path):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("project_id: abc-123\n")
    assert _hook()._push_project_id(tmp_path) == "abc-123"
