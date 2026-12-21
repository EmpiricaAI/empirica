"""One reader for the three stored session-time conventions (goal 86f5d1ae)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from empirica.utils.session_times import parse_session_time, stored_now, zone_known


@pytest.mark.parametrize(
    "value, utc",
    [
        ("2026-12-21T13:00:00+00:00", datetime(2026, 12, 21, 13, tzinfo=timezone.utc)),
        ("2026-12-21T13:00:00Z", datetime(2026, 12, 21, 13, tzinfo=timezone.utc)),
        (1797858000.0, datetime(2026, 12, 21, 13, tzinfo=timezone.utc)),
        ("1797858000.0", datetime(2026, 12, 21, 13, tzinfo=timezone.utc)),
    ],
)
def test_zoned_and_epoch_values_read_exactly(value, utc):
    assert parse_session_time(value) == utc


def test_a_naive_value_reads_as_local_and_is_aware():
    t = parse_session_time("2026-12-21T13:00:00.123")
    assert t is not None and t.tzinfo is not None and t.replace(tzinfo=None) == datetime(2026, 12, 21, 13, 0, 0, 123000)
    assert not zone_known("2026-12-21T13:00:00.123") and zone_known("2026-12-21T13:00:00+00:00") and zone_known(1.0)


@pytest.mark.parametrize("value", [None, "", "garbage", 1e30])
def test_unreadable_is_none(value):
    assert parse_session_time(value) is None


def test_values_of_every_kind_subtract_without_raising():
    kinds = ["2026-12-21T13:00:00+00:00", "2026-12-21T12:00:00", 1797858000.0]
    for a in kinds:
        for b in kinds:
            first, second = parse_session_time(a), parse_session_time(b)
            assert first is not None and second is not None
            _ = first - second


def test_writers_store_zoned_utc():
    assert stored_now().endswith("+00:00")


def test_ending_a_session_stores_zoned_utc(tmp_path):
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sid = db.create_session(ai_id="lab")
        db.end_session(sid) if hasattr(db, "end_session") else db.sessions.end_session(sid)
        stored = db.conn.execute("SELECT end_time FROM sessions WHERE session_id = ?", (sid,)).fetchone()[0]
        assert str(stored).endswith("+00:00")
    finally:
        db.close()
