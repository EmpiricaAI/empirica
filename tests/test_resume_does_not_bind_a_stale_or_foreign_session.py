"""A resumed conversation is not bound to a session that no store holds, or to another conversation's (goal 62d369b7).

Measured 2026-12-19 on ecodex-lab: codex thread 01a21cb8 resumed into 650d4a9a, a July session of thread 019f32e9 that no
store held, because the fallback took the first ~/.empirica/active_session_* file whose project path matched, and then wrote
it into the thread's own active_work file, so the next resume would follow it again."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
LIB = HOOKS.parent / "lib"
ME = "01a21cb8-d670-7143-8898-b897173b0575"
OTHER = "019f32e9-042e-7dd3-8938-e8327ee2b2ca"


@pytest.fixture(scope="module")
def si():
    sys.path.insert(0, str(LIB))
    sys.path.insert(0, str(HOOKS))
    spec = importlib.util.spec_from_file_location("session_init_resume_binding", HOOKS / "session-init.py")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    return mod


@pytest.fixture
def box(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".empirica").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    practice = tmp_path / "lab"
    (practice / ".empirica" / "sessions").mkdir(parents=True)
    conn = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, end_time TEXT)")
    conn.executemany("INSERT INTO sessions VALUES (?, ?)", [("open-one", None), ("ended-one", "2026-12-19T00:00:00")])
    conn.commit()
    conn.close()

    def pointer(name, data):
        (home / ".empirica" / name).write_text(json.dumps(data))

    return home, practice, pointer


def test_another_conversations_file_is_never_taken(si, box):
    _home, practice, pointer = box
    pointer(f"active_session_{OTHER}", {"session_id": "open-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME) == {}


def test_a_session_no_store_holds_is_not_resumed_even_from_this_threads_own_files(si, box):
    _home, practice, pointer = box
    pointer(f"active_work_{ME}.json", {"empirica_session_id": "650d4a9a-gone", "project_path": str(practice)})
    pointer("active_session_lab-pane", {"session_id": "650d4a9a-gone", "project_path": str(practice)})
    assert si._check_active_work_file(ME, practice) == {}
    assert si._check_active_session_files(practice, ME) == {}


def test_an_ended_session_in_a_shared_file_is_skipped_and_an_open_one_is_taken(si, box, monkeypatch):
    _home, practice, pointer = box
    monkeypatch.setattr(si, "get_instance_id", lambda: "lab-pane")
    pointer("active_session_lab-pane", {"session_id": "ended-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME) == {}
    pointer("active_session_lab-pane", {"session_id": "open-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME) == {"session_id": "open-one", "source": "active_session"}


def test_this_conversations_own_files_still_resume(si, box):
    _home, practice, pointer = box
    pointer(f"active_work_{ME}.json", {"empirica_session_id": "open-one"})
    assert si._check_active_work_file(ME, practice) == {"session_id": "open-one", "source": "active_work"}
    pointer(f"active_session_{ME}", {"session_id": "open-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME)["session_id"] == "open-one"


def test_an_unreadable_store_keeps_the_old_behaviour(si, box, tmp_path, monkeypatch):
    _home, _practice, pointer = box
    monkeypatch.setattr(si, "get_instance_id", lambda: "pane")
    nowhere = tmp_path / "no-store"
    pointer("active_session_pane", {"session_id": "x", "project_path": str(nowhere)})
    assert si._check_active_session_files(nowhere, ME) == {"session_id": "x", "source": "active_session"}


def test_another_panes_file_is_never_taken(si, box, monkeypatch):
    """1.20.0 sweep: Claude Code's files are keyed by tmux pane, not by conversation, so another pane's open session in
    the same practice was taken ahead of this pane's own file, in directory order."""
    _home, practice, pointer = box
    monkeypatch.setattr(si, "get_instance_id", lambda: "tmux_22")
    pointer("active_session_tmux_21", {"session_id": "open-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME) == {}
    pointer("active_session_tmux_22", {"session_id": "open-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME) == {"session_id": "open-one", "source": "active_session"}


def test_no_known_instance_takes_no_shared_file(si, box, monkeypatch):
    _home, practice, pointer = box
    monkeypatch.setattr(si, "get_instance_id", lambda: None)
    pointer("active_session_tmux_21", {"session_id": "open-one", "project_path": str(practice)})
    assert si._check_active_session_files(practice, ME) == {}


def test_a_new_conversation_with_nothing_to_resume_starts_no_cli_process(si, box, monkeypatch):
    """1.20.0 sweep: the last fallback ran `empirica session-list` on every fresh start and could never match."""
    _home, practice, _pointer = box

    started = []

    def record(argv, *a, **k):  # the hook catches every exception, so record rather than raise
        started.append(argv)
        raise FileNotFoundError(argv)

    monkeypatch.setattr(si.subprocess, "run", record)
    monkeypatch.setattr(si, "get_instance_id", lambda: "tmux_22")
    assert si._detect_existing_session(ME, practice) == {}
    assert [a for a in started if a and a[0] == "empirica"] == []
