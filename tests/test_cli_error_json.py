"""Under --output json, a command that fails through handle_cli_error prints {"ok": false, "error": ...} on stdout, not the
human '❌ <command> error:' line (1.18.3 pre-publish, 2026-12-10: CI showed five list verbs printing it when no sessions.db
resolved, once the contract test stopped skipping non-JSON stdout)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=work, check=True, capture_output=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHONPATH": str(_ROOT), "EMPIRICA_NO_TELEMETRY": "1"}
    return subprocess.run(
        [sys.executable, "-m", "empirica.cli", *args], cwd=work, env=env, capture_output=True, text=True, timeout=120
    )


def test_a_failing_list_verb_answers_json_on_stdout(tmp_path):
    result = _run(tmp_path, "goals-list", "--output", "json")
    data = json.loads(result.stdout)
    assert data["ok"] is False and "sessions.db" in data["error"]


def test_the_human_form_is_unchanged(tmp_path):
    result = _run(tmp_path, "goals-list")
    assert "❌" in result.stdout
