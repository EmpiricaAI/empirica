"""sources-check: a part it could not read is named, not shown as "nothing due" (silent-handler pass, goal 61da889f)."""

from __future__ import annotations

from empirica.cli.command_handlers import sources_check_commands as sc


def test_a_failed_helper_is_recorded_with_its_cause(monkeypatch):
    def broken():
        raise RuntimeError("store locked")

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", broken)
    sc._UNREAD.clear()
    assert sc._review_due_safe() == [] and sc._backfill_safe() == 0
    assert set(sc._UNREAD) == {"review_due", "goal_links"} and "store locked" in sc._UNREAD["review_due"]


def test_the_human_report_names_what_was_not_read():
    result = {"checked": 0, "live": 0, "dead": [], "gated": [], "errored": [], "skipped_no_url": 0,
              "unreadable": {"review_due": "RuntimeError: store locked"}}  # fmt: skip
    text = sc._format_human(result)
    assert "Not read this run" in text and "review_due (RuntimeError: store locked)" in text
