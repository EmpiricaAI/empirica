"""Subagent hooks receive the PARENT's session_id from Claude Code: they must not overwrite or delete the parent's
active_work record (goal 4fd56606)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks"


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HOOKS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_parents_record_survives_a_subagents_start_and_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / ".empirica").mkdir()
    record = tmp_path / ".empirica" / "active_work_PARENT.json"
    record.write_text(json.dumps({"claude_session_id": "PARENT", "empirica_session_id": "S1"}))
    start, stop = _load("subagent-start"), _load("subagent-stop")
    assert start._write_subagent_active_work("PARENT", "child", "S1", "PARENT", "agent") is False
    stop._cleanup_subagent_active_work("PARENT")
    assert json.loads(record.read_text())["empirica_session_id"] == "S1"


def test_a_subagents_own_record_is_written_and_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    start, stop = _load("subagent-start"), _load("subagent-stop")
    assert start._write_subagent_active_work("CHILD", "child", "S1", "PARENT", "agent") is True
    assert (tmp_path / ".empirica" / "active_work_CHILD.json").exists()
    stop._cleanup_subagent_active_work("CHILD")
    assert not (tmp_path / ".empirica" / "active_work_CHILD.json").exists()
