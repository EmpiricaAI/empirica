"""Mutual waits (roadmap 'mesh-mutual-waits', horizon 1.20.1; goal 39eda7df): two practices each waiting on the
other for a reply showed only as two separate 'awaiting your reply' items, and a 26-hour standoff went unnoticed
(unknown ee85bbae). The workload now names it: a peer whose message awaits my reply while my own open request to that
peer has had no reply from it."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from empirica.core.workload import rank
from empirica.data.session_database import SessionDatabase
from empirica.data.workload_items import collect

ME = "o.t.core"
PEER = "o.t.cortex"
OTHER = "o.t.web"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "sessions.db"))
    yield db.conn
    db.close()


def _in(mid, source, created="2026-12-20T09:00:00Z", parent=None):
    return {"id": mid, "status": "accepted", "type": "code_change_request", "source_claude": source,
            "target_claudes": [ME], "title": f"ask {mid}", "created_at": created, "parent_id": parent}  # fmt: skip


def _out(pid, targets, created="2026-12-20T08:00:00Z", completed=None, **extra):
    return {"id": pid, "status": "completed" if completed else "accepted", "type": "investigation_request",
            "source_claude": ME, "target_claudes": targets, "title": f"my ask {pid}", "created_at": created,
            "completed_at": completed, **extra}  # fmt: skip


def _mutual(conn, messages, outbox, answered=frozenset()):
    items = collect(conn, "P", messages=messages, outbox=outbox, answered=set(answered), is_self=lambda t: t == ME)
    return [i for i in items if i["kind"] == "mutual_wait"]


def test_each_waiting_on_the_other_is_one_item_naming_both_asks(conn):
    found = _mutual(conn, [_in("p_in", PEER)], [_out("p_out", [PEER])])
    assert len(found) == 1
    item = found[0]
    assert PEER in item["title"] and "ask p_in" in item["title"] and "my ask p_out" in item["title"]
    assert item["awaiting_reply_since"] == "2026-12-20T08:00:00Z"  # the older of the two
    assert rank(found, now=NOW)[0]["action"] == "do_now"


@pytest.mark.parametrize(
    "messages, outbox, answered",
    [
        ([_in("p_in", PEER)], [_out("p_out", [OTHER])], ()),  # my open ask is to someone else
        (
            [_in("p_in", PEER), _in("p_reply", PEER, parent="p_out")],
            [_out("p_out", [PEER])],
            (),
        ),  # the peer answered mine
        ([_in("p_in", PEER)], [_out("p_out", [PEER])], ("p_in",)),  # I answered theirs
        ([_in("p_in", PEER)], [_out("p_out", [PEER], completed="2026-12-20T10:00:00Z")], ()),  # mine is closed
        (
            [_in("p_in", PEER)],
            [_out("p_out", [PEER, OTHER], target_acks={PEER: {"at": "x"}})],
            (),
        ),  # peer acked its part
        ([], [_out("p_out", [PEER])], ()),  # nothing of theirs waits on me
        ([_in("p_in", PEER)], [_out("p_out", [PEER], type="collab_brief")], ()),  # my FYI expects no completion
    ],
)
def test_near_misses_are_not_mutual(conn, messages, outbox, answered):
    assert _mutual(conn, messages, outbox, answered) == []


def test_a_multi_target_wait_uses_the_envelopes_pending_since_for_that_peer(conn):
    out = _out("p_out", [PEER, OTHER], pending_since={PEER: "2026-12-20T11:00:00Z", OTHER: "2026-12-20T08:00:00Z"})
    found = _mutual(conn, [_in("p_in", PEER, created="2026-12-20T12:00:00Z")], [out])
    assert found[0]["awaiting_reply_since"] == "2026-12-20T11:00:00Z"


def test_the_ranker_puts_a_mutual_wait_first_and_says_why(conn):
    items = collect(conn, "P", messages=[_in("p_in", PEER)], outbox=[_out("p_out", [PEER])], is_self=lambda t: t == ME)
    ranked = rank(items, now=NOW)
    assert ranked[0]["kind"] == "mutual_wait"
    assert any("each" in r and "other" in r for r in ranked[0]["reasons"])


# ── 1.20.1 sweep ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_multi_target_message_i_already_acked_is_not_waiting_on_me(conn):
    theirs = {**_in("p_in", PEER), "target_claudes": [ME, OTHER], "pending_targets": [OTHER]}
    assert _mutual(conn, [theirs], [_out("p_out", [PEER])]) == []


def test_an_fyi_from_the_peer_waits_on_nobody(conn):
    fyi = {**_in("p_in", PEER), "type": "collab_brief"}
    assert _mutual(conn, [fyi], [_out("p_out", [PEER])]) == []


def test_the_older_wait_is_chosen_by_time_not_by_text(conn):
    theirs = _in("p_in", PEER, created="2026-12-20T09:00:00+05:00")  # 04:00 UTC: older
    found = _mutual(conn, [theirs], [_out("p_out", [PEER], created="2026-12-20T06:00:00Z")])
    assert found[0]["awaiting_reply_since"] == "2026-12-20T09:00:00+05:00"


def test_a_reply_from_another_peer_does_not_answer_my_request_to_this_one(conn):
    """1.20.x test review: any reply to my two-peer request counted as answered, so OTHER's reply hid PEER's standoff."""
    other_reply = {**_in("p_reply", OTHER, parent="p_out"), "type": "code_change_request"}
    found = _mutual(conn, [_in("p_in", PEER), other_reply], [_out("p_out", [PEER, OTHER])])
    assert [f["peer"] for f in found] == [PEER]
