"""sessions-show --host-session: which sessions ran in a host conversation or thread (goal c923896f, ecodex-lab's option b)."""

from __future__ import annotations

import sqlite3

from empirica.core.host_sessions import sessions_for_host


def _store(with_column=True):
    conn = sqlite3.connect(":memory:")
    cols = "session_id TEXT, ai_id TEXT, project_id TEXT, start_time TEXT, end_time TEXT, parent_session_id TEXT, instance_id TEXT"
    conn.execute(f"CREATE TABLE sessions ({cols}{', practitioner_id TEXT' if with_column else ''})")
    conn.execute("CREATE TABLE reflexes (session_id TEXT, phase TEXT, timestamp REAL)")
    return conn


def _session(conn, sid, start, host, end=None):
    conn.execute("INSERT INTO sessions VALUES (?, 'lab', 'P', ?, ?, NULL, 'i', ?)", (sid, start, end, host))


def test_every_session_of_a_thread_comes_back_oldest_first_with_its_lifecycle():
    conn = _store()
    _session(conn, "second", "2026-12-16T00:08:00+00:00", "thread-1")
    _session(conn, "first", "2026-12-08T00:01:00+00:00", "thread-1", end="2026-12-16T01:08:17")
    _session(conn, "other", "2026-12-10T00:00:00+00:00", "thread-2")
    conn.executemany(
        "INSERT INTO reflexes VALUES (?, ?, ?)",
        [
            ("first", "POSTFLIGHT", 1765000000.0),
            ("first", "POSTFLIGHT", 1765100000.0),
            ("first", "PREFLIGHT", 1765200000.0),
        ],
    )
    r = sessions_for_host(conn, "thread-1")
    assert r["state"] == "found" and [s["session_id"] for s in r["sessions"]] == ["first", "second"]
    first = r["sessions"][0]
    assert first["ended"] is True and first["postflights"] == 2 and first["last_activity_at"].startswith("2025-12-08")
    assert first["zone_unknown"] == ["ended_at"], "a naive end_time is named, not passed off as UTC"
    assert r["sessions"][1]["ended"] is False and r["sessions"][1]["zone_unknown"] == []


def test_absence_is_none_only_where_host_ids_are_recorded():
    conn = _store()
    _session(conn, "a", "2026-12-08T00:00:00+00:00", "thread-1")
    _session(conn, "old", "2026-11-01T00:00:00+00:00", None)
    r = sessions_for_host(conn, "thread-9")
    assert r == {"state": "none", "recorded_since": "2026-12-08T00:00:00+00:00", "sessions": []}
    blank = _store()
    _session(blank, "old", "2026-11-01T00:00:00+00:00", None)
    assert sessions_for_host(blank, "thread-9")["state"] == "unrecorded"
    pre = _store(with_column=False)
    assert sessions_for_host(pre, "thread-9")["state"] == "unrecorded"


def test_a_harness_without_the_claude_variable_names_its_thread_at_create(tmp_path, monkeypatch):
    from empirica.data.repositories import sessions as repo_mod
    from empirica.data.session_database import SessionDatabase

    monkeypatch.setattr(repo_mod, "_current_practitioner", lambda: "claude-conversation")
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        named = db.create_session(ai_id="lab", host_session_id="codex-thread-7")
        detected = db.create_session(ai_id="lab")
        rows = dict(db.conn.execute("SELECT session_id, practitioner_id FROM sessions").fetchall())
    finally:
        db.close()
    assert rows[named] == "codex-thread-7" and rows[detected] == "claude-conversation"


def test_an_unknown_practice_is_an_error_not_an_empty_answer(capsys, monkeypatch):
    import argparse
    import json

    from empirica.cli.command_handlers import session_commands
    from empirica.core import grounding_card

    monkeypatch.setattr(grounding_card, "practice_root_for", lambda name: None)
    args = argparse.Namespace(host_session="t", project_id="no-such-practice", output="json")
    assert session_commands._show_host_session(args) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and "no-such-practice" in out["error"]


def test_a_pane_name_is_not_a_host_session():
    """1.20.0 sweep: the query matched instance_id with no shape check, so a pane's sessions came back as "found"."""
    conn = _store()
    conn.execute(
        "INSERT INTO sessions VALUES ('s1', 'lab', 'P', '2026-12-20T10:00:00+00:00', NULL, NULL, 'tmux_21', NULL)"
    )
    assert sessions_for_host(conn, "tmux_21")["sessions"] == []
    conn.execute(
        "INSERT INTO sessions VALUES ('s2', 'lab', 'P', '2026-12-20T11:00:00+00:00', NULL, NULL,"
        " '019f32e9-042e-7dd3-8938-e8327ee2b2ca', NULL)"
    )
    found = sessions_for_host(conn, "019f32e9-042e-7dd3-8938-e8327ee2b2ca")
    assert [r["session_id"] for r in found["sessions"]] == ["s2"] and found["sessions"][0][
        "matched_on"
    ] == "instance_id"
