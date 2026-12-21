"""Readers of sessions.start_time/end_time that broke on the conventions actually stored (goal 86f5d1ae; reader
audit 2026-12-21): text ISO, zoned or naive, and epoch REAL."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from empirica.cli.command_handlers import commit_context_commands as cc


@pytest.mark.parametrize(
    "start, end",
    [("2026-12-21T10:00:00+00:00", "2026-12-21T11:00:00"), (1797850800.0, None), ("2026-12-21T10:00:00", 1797858000.0)],
)
def test_commit_context_session_window_reads_every_stored_convention(monkeypatch, start, end):
    """It called datetime.fromtimestamp on ISO text, so `commit-context --session` raised TypeError on every
    session whose start_time is text (all current writers)."""
    seen = {}

    class _DB:
        def get_session(self, sid):
            return {"start_time": start, "end_time": end}

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", lambda *a, **k: _DB())
    monkeypatch.setattr(
        cc, "_commits_in_range", lambda ws, since=None, until=None: seen.update(since=since, until=until) or []
    )
    cc._resolve_targets(Path("."), Namespace(session="s", range=None))
    assert seen["since"] and "+" in seen["since"]
    assert (seen["until"] is None) == (end is None)


def test_an_open_session_duration_is_not_zero_in_the_handoff_report():
    """Naive datetime.now() minus a zoned start raised, was caught, and every open session read 0 seconds."""
    import sqlite3
    from types import SimpleNamespace

    from empirica.core.handoff.report_generator import EpistemicHandoffReportGenerator as G

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE sessions (session_id TEXT, start_time TEXT, end_time TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('s', '2026-12-21T10:00:00+00:00', NULL)")
    gen = G.__new__(G)
    setattr(gen, "db", SimpleNamespace(conn=conn))  # noqa: B010 - the class types db; a stand-in is enough here
    assert gen._calculate_duration("s") > 0


def test_global_sessions_reads_an_epoch_end_time():
    from empirica.data.global_sessions import _ended_at

    ended = _ended_at(1797858000.0)
    assert ended is not None and abs(ended - 1797858000.0) < 1


def test_the_session_list_shows_every_convention_in_local_time():
    from datetime import datetime, timezone

    from empirica.cli.command_handlers.session_commands import _format_timestamp

    local = datetime(2026, 12, 21, 13, tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    assert _format_timestamp("2026-12-21T13:00:00+00:00") == local
    assert _format_timestamp(1797858000.0) == local
