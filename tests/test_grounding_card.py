"""A practice's state card for the cockpit (goal 098d7472): counts and vectors only, pushed with the practice's own team.

Cortex and the store are faked; nothing here contacts Cortex or reads this machine's practices."""

from __future__ import annotations

import json
import time

import pytest

from empirica.core import grounding_card as gc
from empirica.data.session_database import SessionDatabase

CANON = "empirica.ann.lab"


@pytest.fixture
def practice(tmp_path, monkeypatch):
    root = tmp_path / "lab"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    (root / ".empirica" / "project.yaml").write_text("ai_id: lab\nproject_id: P\norg_id: org-a\n")
    db = SessionDatabase(db_path=str(root / ".empirica" / "sessions" / "sessions.db"))
    db.conn.execute(
        "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded, project_id) VALUES ('s', 'lab', ?, 0, 'P')",
        (time.time(),),
    )
    db.conn.execute(
        "INSERT INTO reflexes (session_id, phase, timestamp, know, completion, project_id, reflex_data)"
        " VALUES ('s', 'POSTFLIGHT', ?, 0.7, 0.9, 'P', '{\"reasoning\": \"SECRET PROSE\"}')",
        (time.time(),),
    )
    db.conn.execute(
        "INSERT INTO project_findings (id, project_id, session_id, finding, created_timestamp, finding_data)"
        " VALUES ('f', 'P', 's', 'SECRET FINDING', ?, '{}')",
        (time.time(),),
    )
    db.conn.commit()
    db.close()
    monkeypatch.setattr(gc, "MARKER_DIR", tmp_path / "markers")
    return root


def _push(root, puts, **kw):
    def put(url, body, bearer):
        puts.append((url, json.loads(body), bearer))
        return 200

    seen_org = {}

    def bearer(org):
        seen_org["org"] = org
        return {"url": "https://cortex.test", "bearer": f"tok-{org}"}

    result = gc.push_card(root, resolve_bearer=bearer, resolve_canonical=lambda u, b, a: CANON, http_put=put, **kw)
    return result, seen_org


def test_the_card_is_a_v2_state_card_signed_for_the_practices_own_team(practice):
    puts = []
    result, seen = _push(practice, puts)
    assert result["pushed"] and seen["org"] == "org-a"
    url, card, bearer = puts[0]
    assert url == f"https://cortex.test/v1/practices/{CANON}/grounding" and bearer == "tok-org-a"
    assert card["topic"] == "practice_state_card" and card["version"] == 2 and card["practice"] == CANON
    assert card["epistemic"]["findings_open"] == 1
    assert card["calibration"]["window"]["self_assessed_13"]["know"] == 0.7


def test_no_artifact_text_leaves_the_practice(practice):
    puts = []
    _push(practice, puts)
    assert "SECRET" not in json.dumps(puts[0][1])


def test_it_is_sent_again_only_after_a_new_postflight(practice):
    puts = []
    _push(practice, puts)
    result, _ = _push(practice, puts)
    assert not result["pushed"] and "no transaction closed" in result["reason"] and len(puts) == 1
    result, _ = _push(practice, puts, force=True)
    assert result["pushed"] and len(puts) == 2


def test_without_a_sign_in_for_the_team_it_says_so(practice):
    result = gc.push_card(practice, resolve_bearer=lambda org: {}, resolve_canonical=lambda u, b, a: CANON)
    assert not result["pushed"] and "org-a" in result["reason"]


def test_a_refusal_from_cortex_is_reported_and_not_marked_sent(practice):
    result = gc.push_card(
        practice,
        resolve_bearer=lambda org: {"url": "https://c", "bearer": "t"},
        resolve_canonical=lambda u, b, a: CANON,
        http_put=lambda url, body, bearer: 403,
    )
    assert not result["pushed"] and "403" in result["reason"]
    assert not (gc.MARKER_DIR / "org-a.lab.last").exists()
    assert gc.last_status("org-a", "lab")["reason"] == "Cortex answered 403"  # the outcome is kept, readable


def test_an_oversized_card_is_refused_before_sending(practice, monkeypatch):
    monkeypatch.setattr(gc, "MAX_BYTES", 10)
    puts = []
    result, _ = _push(practice, puts)
    assert not result["pushed"] and "over Cortex" in result["reason"] and puts == []


def test_a_quiet_cycle_asks_nothing_of_the_network(practice):
    """Nothing new since the last push: the local check answers before any sign-in or roster call."""
    puts = []
    _push(practice, puts)

    def no_network(*a, **k):
        raise AssertionError("contacted Cortex with nothing new to send")

    result = gc.push_card(practice, resolve_bearer=no_network, resolve_canonical=no_network, http_put=no_network)
    assert result.get("unchanged") is True and len(puts) == 1


def test_the_heartbeat_cycle_pushes_its_practices_card_and_survives_a_failure():
    from empirica.core.loop_scheduler.practitioner_heartbeat import PractitionerHeartbeatEmitter

    calls = []

    def grounding(ai_id):
        calls.append(ai_id)
        raise RuntimeError("cortex down")

    synced = []
    hb = PractitionerHeartbeatEmitter(
        ai_id="lab",
        _list_fn=lambda: [],
        _refresh_fn=lambda: {},
        _grounding_fn=grounding,
        _post_fn=lambda *a: 200,
        _agreements_fn=lambda: synced.append(1),
    )
    assert hb.emit_once() == {} and calls == ["lab"]  # called once, and its failure did not break the cycle
    assert synced == [1]  # and the mesh-agreement sync still ran in the same cycle
    unscoped = PractitionerHeartbeatEmitter(
        ai_id=None, _list_fn=lambda: [], _refresh_fn=lambda: {}, _grounding_fn=grounding, _agreements_fn=lambda: None
    )
    unscoped.emit_once()
    assert calls == ["lab"]  # a box-wide emitter pushes no card


def test_the_card_carries_the_practices_declared_profile_and_nothing_else_of_project_yaml():
    """goal 7274bd25: peers read what a practice does before addressing it."""
    cfg = {"description": "Core of Empirica", "domain": "software", "tags": ["cli", "mesh"], "expertise": "transactions, hooks",
           "org_id": "org-a", "project_id": "p1", "owners": ["x"]}  # fmt: skip
    assert gc.declared_profile(cfg) == {
        "description": "Core of Empirica", "domain": "software", "expertise": "transactions, hooks", "tags": ["cli", "mesh"]
    }  # fmt: skip
    assert gc.declared_profile({"ai_id": "lab"}) == {}


def _no_network(*a, **k):
    raise AssertionError("contacted Cortex with nothing new to send")


def test_a_practice_with_no_postflight_yet_is_pushed_once_not_every_cycle(practice):
    """1.20.0 sweep: with no POSTFLIGHT the marker check never matched, so the heartbeat signed in and PUT every 60 s."""
    db = SessionDatabase(db_path=str(practice / ".empirica" / "sessions" / "sessions.db"))
    db.conn.execute("DELETE FROM reflexes")
    db.conn.commit()
    db.close()
    puts = []
    first, _ = _push(practice, puts)
    assert first["pushed"] and len(puts) == 1
    again = gc.push_card(practice, resolve_bearer=_no_network, resolve_canonical=_no_network, http_put=_no_network)
    assert again.get("unchanged") is True


def test_a_refused_push_waits_before_asking_cortex_again(practice, monkeypatch):
    now = {"t": 1_000_000.0}
    monkeypatch.setattr(gc.time, "time", lambda: now["t"])
    refused = gc.push_card(
        practice,
        resolve_bearer=lambda org: {"url": "https://c", "bearer": "t"},
        resolve_canonical=lambda u, b, a: CANON,
        http_put=lambda url, body, bearer: 503,
    )
    assert not refused["pushed"]
    now["t"] += 60  # the next heartbeat
    waiting = gc.push_card(practice, resolve_bearer=_no_network, resolve_canonical=_no_network, http_put=_no_network)
    assert not waiting["pushed"] and waiting.get("unchanged") is True and "retry" in waiting["reason"]
    now["t"] += gc.RETRY_AFTER  # long enough: it tries again
    puts = []
    result, _ = _push(practice, puts)
    assert result["pushed"] and len(puts) == 1


def test_open_falsifiers_are_counted_with_the_oldest_ones_age_and_no_text():
    """For David's phone brief (agreed with workspace and cortex 2026-12-21): a count and the oldest open falsifier's
    registration time, ISO-8601 UTC; never the statement or query."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE falsifiers (id TEXT, project_id TEXT, statement TEXT, query TEXT, state TEXT, registered_at REAL)"
    )
    conn.executemany(
        "INSERT INTO falsifiers VALUES (?, 'P', 'SECRET STATEMENT naming Ann', 'SELECT 1', ?, ?)",
        [("a", "registered", 1_790_000_000.0), ("b", "registered", 1_791_000_000.0), ("c", "survived", 1_780_000_000.0),
         ("d", "tripped", 1_770_000_000.0)],
    )  # fmt: skip
    counts = gc.epistemic_counts(conn, "P")
    assert counts["falsifiers_open"] == 2
    assert counts["falsifier_oldest_open_at"] == "2026-09-21T14:13:20+00:00"
    assert "SECRET" not in json.dumps(counts) and "Ann" not in json.dumps(counts)


def test_a_store_without_falsifiers_reports_unknown_not_zero():
    import sqlite3

    counts = gc.epistemic_counts(sqlite3.connect(":memory:"), "P")
    assert counts["falsifiers_open"] is None and counts["falsifier_oldest_open_at"] is None


def test_no_open_falsifier_has_no_oldest():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE falsifiers (id TEXT, project_id TEXT, state TEXT, registered_at REAL)")
    conn.execute("INSERT INTO falsifiers VALUES ('c', 'P', 'survived', 1780000000.0)")
    counts = gc.epistemic_counts(conn, "P")
    assert counts["falsifiers_open"] == 0 and counts["falsifier_oldest_open_at"] is None


def test_expertise_may_be_a_list_like_tags():
    """Cortex keeps lists of up to 20 items of 80 characters; a list of expertise was dropped without a word."""
    out = gc.declared_profile({"expertise": ["hooks", " ", "x" * 200] + [f"e{i}" for i in range(30)], "domain": "d"})
    assert (
        out["expertise"][0] == "hooks" and len(out["expertise"]) == 20 and all(len(e) <= 80 for e in out["expertise"])
    )
    assert gc.declared_profile({"expertise": "auth and identity"})["expertise"] == "auth and identity"
