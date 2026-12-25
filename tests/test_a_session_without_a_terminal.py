"""PREFLIGHT and POSTFLIGHT with no terminal: headless, a container, CI (goal 82836499).

Claude Code names the conversation in the environment and SessionStart files the practice under that name, but both looked for the
practice through the terminal only. PREFLIGHT wrote no transaction file, so the Sentinel refused all work, and POSTFLIGHT closed none."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

from empirica.cli.command_handlers import _workflow_postflight as post
from empirica.cli.command_handlers import _workflow_preflight as pre
from empirica.utils import session_resolver as sr


@pytest.fixture
def real(monkeypatch):
    """The resolver as shipped: the suite's own setup puts a stand-in where get_claude_session_id is."""
    spec = importlib.util.spec_from_file_location("session_resolver_as_shipped", sr.__file__)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "get_tty_key", lambda: None)
    return module


@pytest.fixture
def practice(tmp_path, monkeypatch, real):
    """A practice SessionStart filed under conversation ``c1``, seen from a process with no terminal, in another folder."""
    for name in (
        "EMPIRICA_INSTANCE_ID",
        "CLAUDE_INSTANCE_ID",
        "TMUX_PANE",
        "TERM_SESSION_ID",
        "WINDOWID",
        "EMPIRICA_CWD_RELIABLE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c1")
    monkeypatch.setenv("CLAUDE_PID", str(os.getpid()))
    monkeypatch.setattr(sr, "get_tty_key", lambda: None)
    monkeypatch.setattr(sr, "get_claude_session_id", real.get_claude_session_id)
    monkeypatch.setattr(
        pre, "_preflight_enrich_transaction_file", lambda *a: None
    )  # needs a parsed payload; not at issue here
    root = tmp_path / "lab"
    (root / ".empirica").mkdir(parents=True)
    (root / ".empirica" / "project.yaml").write_text("ai_id: lab\n")
    filed = tmp_path / "home" / ".empirica" / "active_work_c1.json"
    filed.parent.mkdir(parents=True)
    filed.write_text(json.dumps({"project_path": str(root), "claude_session_id": "c1", "empirica_session_id": "s1"}))
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    assert sr.get_instance_id() is None
    return root


def _status(root) -> str:
    (file,) = (root / ".empirica").glob("active_transaction*.json")
    return json.loads(file.read_text())["status"]


def test_the_sentinel_is_told_of_the_transaction_and_of_its_end(practice):
    assert pre._preflight_write_transaction_file("s1", "t1", {}) == str(practice)
    assert _status(practice) == "open"
    assert post._close_postflight_transaction("s1")["transaction_id"] == "t1"
    assert _status(practice) == "closed"


def test_a_conversation_this_process_is_not_part_of_is_not_taken(practice, monkeypatch, real):
    """The variable reaches later tmux panes too; only a process under that conversation may use it."""
    monkeypatch.delenv("CLAUDE_PID")
    monkeypatch.setattr(real, "_in_pid_namespace", lambda: False)
    with pytest.raises(pre.TransactionFileNotWritten):
        pre._preflight_write_transaction_file("s1", "t1", {})


@pytest.mark.parametrize("running", [True, False])
def test_only_a_running_conversations_transaction_is_left_alone(practice, monkeypatch, running):
    """With no terminal the conversations of a practice share one file; a resumed session can come back under a new id."""
    pre._preflight_write_transaction_file("s1", "t1", {})
    home = practice.parent / "home"
    (home / ".claude" / "sessions").mkdir(parents=True)
    (home / ".claude" / "sessions" / "1.json").write_text(
        json.dumps({"sessionId": "c1" if running else "c0", "pid": os.getppid()})
    )
    comm = Path(f"/proc/{os.getppid()}/comm")
    if running and comm.exists():  # the test's parent is no claude, and /proc says so
        real_read = Path.read_text
        monkeypatch.setattr(
            Path, "read_text", lambda self, *a, **k: "claude" if self == comm else real_read(self, *a, **k)
        )
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c2")
    (home / ".empirica" / "active_work_c2.json").write_text(json.dumps({"project_path": str(practice)}))
    closed = post._close_postflight_transaction("s2")["transaction_id"]
    assert (closed, _status(practice)) == ((None, "open") if running else ("t1", "closed"))


# ── the lookup every other command uses ─────────────────────────────────────────────────────────────────────────────


def _override(root, value):
    (root / ".empirica" / "calibration.yaml").write_text(f"thresholds:\n  ready_uncertainty: {value}\n")


def test_every_command_finds_the_practice_of_its_conversation(practice):
    """About 45 callers ask without naming a conversation, and got nothing or the folder they ran in."""
    assert sr.get_active_project_path() == str(practice)
    context = sr.get_active_context()
    assert (context["project_path"], context["claude_session_id"], context["empirica_session_id"]) == (
        str(practice),
        "c1",
        "s1",
    )
    assert sr.InstanceResolver.ai_id() == "lab"


def test_the_session_is_the_one_filed_for_the_conversation(practice):
    """With no transaction open; with one, its own session decides."""
    import sqlite3

    (practice / ".empirica" / "sessions").mkdir()
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("CREATE TABLE sessions (session_id TEXT)")
    store.execute("INSERT INTO sessions VALUES ('s1')")
    store.commit()
    store.close()
    assert sr.get_active_empirica_session_id() == "s1"


def test_a_persons_own_threshold_is_found_where_check_looks_for_it(practice):
    from empirica.core.calibration_config import override_thresholds

    _override(practice, 0.61)
    assert override_thresholds(sr.InstanceResolver.project_path()) == {"ready_uncertainty": 0.61}


def test_the_gate_asks_by_the_conversation_the_hook_was_called_for(practice, monkeypatch):
    """A hook is given the conversation on stdin; its environment need not name one."""
    import sys
    from pathlib import Path

    hooks = Path(sr.__file__).parents[1] / "plugins" / "claude-code-integration" / "hooks"
    monkeypatch.syspath_prepend(str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("sentinel_gate_no_terminal", hooks / "sentinel-gate.py")
    assert spec and spec.loader
    gate = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "sentinel_gate_no_terminal", gate)
    spec.loader.exec_module(gate)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    asked = []
    from empirica.core.post_test import dynamic_thresholds as dt

    monkeypatch.setattr(dt, "compute_dynamic_thresholds", lambda **kw: asked.append(kw["ai_id"]) or {})
    _override(practice, 0.61)
    monkeypatch.setattr(gate, "_hook_claude_session_id", "c1")
    assert gate._get_dynamic_thresholds(None) == (gate.KNOW_THRESHOLD, 0.61) and asked == ["lab"]
    monkeypatch.setattr(gate, "_hook_claude_session_id", None)
    assert gate._get_dynamic_thresholds(None) == (gate.KNOW_THRESHOLD, gate.UNCERTAINTY_THRESHOLD)


def test_standing_in_another_practice_means_that_one(practice, monkeypatch):
    """The same rule as with a terminal: the folder wins, unless this conversation has work open in its own practice."""
    other = practice.parent / "other"
    (other / ".empirica").mkdir(parents=True)
    (other / ".empirica" / "project.yaml").write_text("ai_id: other\n")
    monkeypatch.chdir(other)
    assert sr.get_active_project_path() == str(other)
    (practice / ".empirica" / "active_transaction.json").write_text(
        json.dumps({"status": "open", "project_path": str(practice)})
    )
    assert sr.get_active_project_path() == str(practice)


def test_a_terminals_own_record_still_decides_when_there_is_one(practice, monkeypatch):
    terminal = practice.parent / "terminal"
    (terminal / ".empirica").mkdir(parents=True)
    monkeypatch.setenv("EMPIRICA_INSTANCE_ID", "seat")
    record = practice.parent / "home" / ".empirica" / "instance_projects" / "seat.json"
    record.parent.mkdir()
    record.write_text(json.dumps({"project_path": str(terminal)}))
    assert sr.get_active_project_path() == str(terminal)


def test_in_a_terminal_an_earlier_conversations_record_is_not_taken(practice, monkeypatch):
    """A plain shell on a terminal number used before: nothing names a practice, and an old record must not."""
    monkeypatch.setenv("EMPIRICA_INSTANCE_ID", "term_pts-9")
    assert sr.get_active_project_path() is None and sr.get_active_context()["project_path"] is None


def test_the_evaluator_reads_the_practices_own_calibration(practice, monkeypatch):
    from types import SimpleNamespace

    from empirica.core.canonical.empirica_git import sentinel_hooks as sh
    from empirica.core.post_test import dynamic_thresholds as dt
    from empirica.data import session_database

    asked = []
    monkeypatch.setattr(session_database, "SessionDatabase", lambda *a, **k: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(dt, "compute_dynamic_thresholds", lambda **kw: asked.append(kw["ai_id"]) or {})
    sh._load_evaluator_thresholds()
    assert asked == ["lab"]
