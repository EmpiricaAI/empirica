"""Readers of session times when a value is unreadable or a clock was wrong (1.20.2 sweep).

A session time that cannot be read is 'unknown', never 'now': reading it as now made a duration of a few nanoseconds and a
learning velocity of 1.0. A duration is never negative: an old auto-closed row stored as local time can read hours before its
zoned start on a machine west of UTC."""

from __future__ import annotations

import sqlite3
import types
from typing import Any, cast

import pytest

from empirica.metrics.flow_state import FlowStateMetrics


def _metrics(know_pre=0.2, know_post=0.8):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE reflexes (session_id TEXT, phase TEXT, know REAL, timestamp REAL)")
    conn.execute("INSERT INTO reflexes VALUES ('s', 'PREFLIGHT', ?, 1.0)", (know_pre,))
    conn.execute("INSERT INTO reflexes VALUES ('s', 'POSTFLIGHT', ?, 2.0)", (know_post,))
    return FlowStateMetrics(types.SimpleNamespace(conn=conn))


@pytest.mark.parametrize(
    "start, end",
    [
        ("garbage", None),  # unreadable start, open session
        ("garbage", "2026-12-21T10:00:00+00:00"),
        ("2026-12-21T09:00:00+00:00", "garbage"),  # a closed session whose end cannot be read is not 'still open'
        ("2026-12-21T10:00:00+00:00", "2026-12-21T08:00:00+00:00"),  # ends before it starts
        ("2026-12-21T10:00:00+00:00", "2026-12-21T10:00:00+00:00"),  # zero length
    ],
)
def test_learning_velocity_is_neutral_when_the_duration_cannot_be_trusted(start, end):
    assert _metrics()._check_learning_velocity("s", {"start_time": start, "end_time": end}) == 0.5


def test_learning_velocity_still_scores_a_real_session():
    got = _metrics(0.2, 0.8)._check_learning_velocity(
        "s", {"start_time": "2026-12-21T09:00:00+00:00", "end_time": "2026-12-21T10:00:00+00:00"}
    )
    assert got == 1.0  # 0.6 know per hour is above the 0.3/hr ceiling
    slow = _metrics(0.2, 0.25)._check_learning_velocity(
        "s", {"start_time": "2026-12-21T09:00:00+00:00", "end_time": "2026-12-21T10:00:00+00:00"}
    )
    assert 0.0 < slow < 0.5


def test_the_last_session_time_reads_every_stored_form():
    """MAX(start_time) can be zoned text, naive text or an epoch: all three give a timestamp, none gives a crash."""
    from empirica.cli.command_handlers import _workflow_preflight as wp

    def last(value):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE sessions (session_id TEXT, project_id TEXT, start_time)")
        conn.execute("INSERT INTO sessions VALUES ('old', 'p', ?)", (value,))
        return wp._preflight_get_last_session_ts(types.SimpleNamespace(conn=conn), "p", "now")

    from datetime import datetime, timezone

    zoned = last("2026-12-21T10:00:00+00:00")
    assert zoned == datetime(2026, 12, 21, 10, tzinfo=timezone.utc).timestamp()
    assert last("2026-12-21T10:00:00") == zoned  # naive is read as UTC, the rule everywhere else
    assert last(zoned) == zoned  # an epoch
    assert last("2026-12-21T10:00:00Z") == zoned
    assert last("garbage") is None


@pytest.mark.parametrize("end", ["2026-12-21T08:00:00+00:00"])
def test_a_duration_is_never_negative(end):
    from empirica.core.handoff.report_generator import EpistemicHandoffReportGenerator

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE sessions (session_id TEXT, start_time TEXT, end_time TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('s', '2026-12-21T10:00:00+00:00', ?)", (end,))
    stand_in = cast("Any", types.SimpleNamespace(db=types.SimpleNamespace(conn=conn)))  # the method reads only self.db
    assert EpistemicHandoffReportGenerator._calculate_duration(stand_in, "s") == 0.0


def test_a_rebuilt_stub_session_stores_zoned_utc_like_every_other_writer():
    """sync rebuild creates stub sessions to satisfy foreign keys; it wrote datetime.utcnow().isoformat() (no zone) while
    the changelog says every writer stores zoned UTC."""
    from empirica.cli.command_handlers.sync_commands import _rebuild_ensure_sessions
    from empirica.utils.session_times import zone_known

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE sessions (session_id TEXT PRIMARY KEY, ai_id TEXT, start_time TEXT, components_loaded INTEGER, project_id TEXT)"
    )
    adapter = types.SimpleNamespace(
        execute=lambda sql, params=(): conn.execute(sql, params), commit=conn.commit, conn=conn
    )
    db = types.SimpleNamespace(adapter=adapter)
    rebuilt = {"sessions": 0}
    _rebuild_ensure_sessions(db, ["s1"], [[{"session_id": "s1", "project_id": "p1"}]], rebuilt)
    assert rebuilt["sessions"] == 1  # the stub was written (the function swallows errors, so say it)
    stored = conn.execute("SELECT start_time, project_id FROM sessions WHERE session_id = 's1'").fetchone()
    assert stored[1] == "p1" and zone_known(stored[0]) is True
