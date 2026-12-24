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
