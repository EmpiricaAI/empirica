"""A POSTFLIGHT payload that leaves a vector null does not drop the other deltas (pre-publish sweep, second pass).

The delta loop computed `post_val - pre_val` for every vector in the payload; an explicit null (or text) raised TypeError, and the outer handler
swallowed it, so every delta after that vector was silently lost and the trajectory-issue checks never ran. The PREFLIGHT-side NULL was fixed
earlier (the a7 reader tests); this is the POSTFLIGHT side of the same loop. `impact` comes FIRST on purpose: an early null is the case that
drops everything after it, while a late one would leave the earlier deltas and pass by accident.
"""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers import _workflow_postflight as wp


class _Logger:
    def __init__(self, pre):
        self._pre = pre

    def get_last_checkpoint(self, phase=None):
        return {"vectors": self._pre}


PRE = {"impact": 0.5, "know": 0.5, "clarity": 0.4, "completion": 0.0, "uncertainty": 0.3}


def _deltas(post):
    return wp._calculate_postflight_deltas(_Logger(PRE), post, "sid")


@pytest.mark.parametrize("unassessed", [None, "0.9", True])
def test_an_unassessed_vector_in_the_payload_is_skipped_and_the_rest_still_get_their_deltas(unassessed):
    _pre, deltas, _issues = _deltas({"impact": unassessed, "know": 0.9, "clarity": 0.7})
    assert deltas == {"know": 0.4, "clarity": 0.3}, deltas
    assert "impact" not in deltas, "no assessed value, so no delta against an invented one"


def test_completion_high_with_an_unassessed_uncertainty_raises_nothing_and_flags_nothing():
    # completion first: its uncertainty read is where the exception was swallowed, and `know` after it is what would be lost
    _pre, deltas, issues = _deltas({"completion": 0.95, "uncertainty": None, "know": 0.6})
    assert deltas == {"completion": 0.95, "know": 0.1}, deltas
    assert not [i for i in issues if i["pattern"] == "completion_high_uncertainty_high"]


def test_completion_high_with_an_assessed_high_uncertainty_is_still_flagged():
    """Control: the check itself is unchanged for an assessed value."""
    _pre, _deltas_out, issues = _deltas({"completion": 0.95, "uncertainty": 0.6})
    assert [i["pattern"] for i in issues] == ["completion_high_uncertainty_high"]


def test_assessed_payloads_compute_exactly_the_deltas_they_did_before():
    _pre, deltas, _issues = _deltas({"impact": 0.8, "know": 0.9, "clarity": 0.7})
    assert deltas == {"impact": 0.3, "know": 0.4, "clarity": 0.3}


@pytest.mark.parametrize("order", [("know", "do"), ("do", "know")])
def test_knowing_more_and_being_able_to_do_less_is_flagged_in_either_order(order):
    """It looked for the change in ``do`` while reaching ``know``, which comes first in nearly every payload, and found none."""
    after = {"know": 0.8, "do": 0.4}
    _pre, _deltas_out, issues = wp._calculate_postflight_deltas(
        _Logger({"know": 0.5, "do": 0.7}), {name: after[name] for name in order}, "sid"
    )
    assert [i["pattern"] for i in issues] == ["know_up_do_down"]


class _NoNotes:
    """Git notes are off, or their write failed: there is no checkpoint to read."""

    def get_last_checkpoint(self, phase=None):
        return None


def test_without_notes_the_last_preflight_in_the_store_is_used(tmp_path, monkeypatch):
    """One session, two transactions, and another session's PREFLIGHT after both: the vectors of this session's last one, and a
    vector nobody assessed there gets no delta."""
    import sqlite3
    from types import SimpleNamespace

    names = [
        "engagement",
        "know",
        "do",
        "context",
        "clarity",
        "coherence",
        "signal",
        "density",
        "state",
        "change",
        "completion",
        "impact",
        "uncertainty",
    ]
    file = tmp_path / "s.db"
    store = sqlite3.connect(file)
    store.execute(f"CREATE TABLE reflexes (session_id TEXT, phase TEXT, timestamp REAL, {' REAL, '.join(names)} REAL)")
    for session, phase, when, know, do in (
        ("sid", "PREFLIGHT", 1, 0.1, 0.1),
        ("sid", "PREFLIGHT", 2, 0.5, None),
        ("sid", "CHECK", 3, 0.7, 0.7),
        ("another", "PREFLIGHT", 4, 0.9, 0.9),
    ):
        store.execute(
            "INSERT INTO reflexes (session_id, phase, timestamp, know, do) VALUES (?, ?, ?, ?, ?)",
            (session, phase, when, know, do),
        )
    store.commit()
    store.close()

    def open_store(_session_id):
        conn = sqlite3.connect(file)
        return SimpleNamespace(conn=conn, close=conn.close)

    monkeypatch.setattr(wp, "_get_db_for_session", open_store)
    before, deltas, _issues = wp._calculate_postflight_deltas(_NoNotes(), {"know": 0.8, "do": 0.8}, "sid")
    assert before == {"know": 0.5} and deltas == {"know": 0.3}
    assert wp._calculate_postflight_deltas(_NoNotes(), {"know": 0.8}, "nobody")[:2] == (None, {})
