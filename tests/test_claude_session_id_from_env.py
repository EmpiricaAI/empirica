"""The Claude conversation id comes from CLAUDE_CODE_SESSION_ID first (goal c492895d, 2026-12-06).

On David's seat the TTY session file held a null id, so 0 of 868 sessions recorded their practitioner and the
practitioner statusline view counted nothing. Claude Code sets CLAUDE_CODE_SESSION_ID for every process in a
conversation; the TTY file stays the fallback for shells outside it.
"""

from __future__ import annotations

import importlib.util

from empirica.utils import session_resolver as _pinned


def _real():
    """A fresh copy of session_resolver: conftest pins get_claude_session_id for the whole suite."""
    spec = importlib.util.spec_from_file_location("_session_resolver_real", _pinned.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_environment_id_wins(monkeypatch):
    sr = _real()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "conv-123")
    monkeypatch.setattr(sr, "_descends_from", lambda pid: True)
    monkeypatch.setattr(sr, "get_tty_session", lambda: {"claude_session_id": None})
    assert sr.get_claude_session_id() == "conv-123"


def test_without_it_the_tty_file_answers(monkeypatch):
    sr = _real()
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setattr(sr, "get_tty_session", lambda: {"claude_session_id": "from-tty"})
    assert sr.get_claude_session_id() == "from-tty"


def test_a_new_session_records_its_practitioner(monkeypatch, tmp_path):
    from empirica.data.session_database import SessionDatabase

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "conv-xyz")
    real = _real()
    monkeypatch.setattr(real, "_descends_from", lambda pid: True)
    monkeypatch.setattr(_pinned, "get_claude_session_id", real.get_claude_session_id)
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sid = db.create_session(ai_id="t")
        row = db.conn.execute("SELECT practitioner_id FROM sessions WHERE session_id = ?", (sid,)).fetchone()
    finally:
        db.close()
    assert row[0] == "conv-xyz"


def test_an_inherited_id_outside_the_conversation_is_ignored(monkeypatch):
    """1.17.23 sweep: a pane of a tmux server started from Claude Code inherits the variable; it is not that conversation."""
    sr = _real()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "conv-old")
    monkeypatch.setenv("CLAUDE_PID", "999999")
    monkeypatch.setattr(sr, "get_tty_session", lambda: {"claude_session_id": "tty-own"})
    assert sr.get_claude_session_id() == "tty-own"


def test_this_process_descends_from_itself():
    import os

    assert _real()._descends_from(str(os.getpid())) is True
    assert _real()._descends_from("not-a-pid") is False


def test_inside_a_pid_namespace_the_environment_id_is_trusted(monkeypatch):
    """Second pass: a bwrap sandbox hides CLAUDE_PID, so descent cannot be shown; the id came from the sandbox's launch."""
    sr = _real()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "conv-sbx")
    monkeypatch.setattr(sr, "_descends_from", lambda pid: False)
    monkeypatch.setattr(sr, "_in_pid_namespace", lambda: True)
    assert sr.get_claude_session_id() == "conv-sbx"


def test_a_container_init_is_not_a_sandbox(monkeypatch, tmp_path):
    """Round two: tini, runit or bash as pid 1 is not Claude Code's sandbox; only bwrap is."""
    sr = _real()
    for comm, expected in (("bwrap\n", True), ("tini\n", False), ("runit\n", False), ("systemd\n", False)):
        f = tmp_path / "comm"
        f.write_text(comm)
        real_path = sr.Path
        monkeypatch.setattr(sr, "Path", lambda p, _f=f, _r=real_path: _f if p == "/proc/1/comm" else _r(p))
        assert sr._in_pid_namespace() is expected, comm
