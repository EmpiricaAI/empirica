"""Per-target waiting time on the proposal envelope (cortex prop_qyarpvglbrfmtdf67rxqdvtaoy, 2026-12-21): the
envelope is core's contract, so core computes it, and Cortex serves it once its box runs this core. It is what mutual-wait
detection (two practices each waiting on the other) matches on.

Rule: for each pending target, pending_since is the `at` of the newest 'retargeted' audit entry whose new_targets
contains it and whose previous_targets does not; otherwise created_at. A target kept across a retarget keeps its
original wait; one the retarget added starts there. waiting_s is now minus that, in whole seconds."""

from __future__ import annotations

from datetime import datetime, timezone

from empirica.core.orchestration.schemas import Proposal

NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)


def _p(targets, audit=None):
    p = Proposal(title="t", summary="s", source_claude="o.t.src", target_claudes=list(targets))
    p.created_at = "2026-12-21T10:00:00Z"
    p.audit_log = list(audit or [])
    return p


def test_without_a_retarget_every_target_waits_since_creation():
    since, waiting = _p(["o.t.a", "o.t.b"]).pending_waits(now=NOW)
    assert since == {"o.t.a": "2026-12-21T10:00:00Z", "o.t.b": "2026-12-21T10:00:00Z"}
    assert waiting == {"o.t.a": 7200, "o.t.b": 7200}


def test_a_target_added_by_a_retarget_waits_from_the_retarget_and_a_kept_one_keeps_its_wait():
    audit = [
        {"action": "retargeted", "at": "2026-12-21T11:00:00+00:00",
         "details": {"previous_targets": ["o.t.a"], "new_targets": ["o.t.a", "o.t.b"]}},
    ]  # fmt: skip
    since, waiting = _p(["o.t.a", "o.t.b"], audit).pending_waits(now=NOW)
    assert since["o.t.a"] == "2026-12-21T10:00:00Z" and waiting["o.t.a"] == 7200
    assert since["o.t.b"] == "2026-12-21T11:00:00+00:00" and waiting["o.t.b"] == 3600


def test_the_newest_retarget_that_added_a_target_wins():
    audit = [
        {"action": "retargeted", "at": "2026-12-21T10:30:00Z", "details": {"previous_targets": ["o.t.a"], "new_targets": ["o.t.a", "o.t.b"]}},
        {"action": "retargeted", "at": "2026-12-21T10:45:00Z", "details": {"previous_targets": ["o.t.a", "o.t.b"], "new_targets": ["o.t.a"]}},
        {"action": "retargeted", "at": "2026-12-21T11:30:00Z", "details": {"previous_targets": ["o.t.a"], "new_targets": ["o.t.a", "o.t.b"]}},
        {"action": "accepted", "at": "2026-12-21T11:50:00Z", "details": {"new_targets": ["o.t.b"]}},
    ]  # fmt: skip
    since, waiting = _p(["o.t.a", "o.t.b"], audit).pending_waits(now=NOW)
    assert since["o.t.b"] == "2026-12-21T11:30:00Z" and waiting["o.t.b"] == 1800


def test_acked_and_terminal_proposals_have_no_waits():
    p = _p(["o.t.a", "o.t.b"])
    p.target_acks = {"o.t.a": {"at": "2026-12-21T11:00:00Z"}}
    since, waiting = p.pending_waits(now=NOW)
    assert list(since) == ["o.t.b"] and list(waiting) == ["o.t.b"]
    p.completed_at = "2026-12-21T11:59:00Z"
    assert p.pending_waits(now=NOW) == ({}, {})


def test_a_malformed_audit_entry_falls_back_to_creation():
    audit = [{"action": "retargeted", "at": "not a time", "details": {"previous_targets": [], "new_targets": ["o.t.b"]}},
             {"action": "retargeted", "details": None}]  # fmt: skip
    since, waiting = _p(["o.t.a", "o.t.b"], audit).pending_waits(now=NOW)
    assert since["o.t.b"] == "2026-12-21T10:00:00Z" and waiting["o.t.b"] == 7200


def test_the_envelope_carries_both_fields():
    env = _p(["o.t.a", "o.t.b"]).to_wire()
    assert set(env["pending_since"]) == {"o.t.a", "o.t.b"} and set(env["waiting_s"]) == {"o.t.a", "o.t.b"}
    assert all(isinstance(v, int) for v in env["waiting_s"].values())


def test_a_single_target_proposal_waits_too_and_a_retarget_restarts_it():
    p = _p(["o.t.b"], [{"action": "retargeted", "at": "2026-12-21T11:00:00Z",
                       "details": {"previous_targets": ["o.t.a"], "new_targets": ["o.t.b"]}}])  # fmt: skip
    since, waiting = p.pending_waits(now=NOW)
    assert since == {"o.t.b": "2026-12-21T11:00:00Z"} and waiting == {"o.t.b": 3600}


def test_targets_given_as_a_string_are_not_matched_as_substrings():
    audit = [
        {
            "action": "retargeted",
            "at": "2026-12-21T11:00:00Z",
            "details": {"previous_targets": "", "new_targets": "o.t.ab"},
        }
    ]
    since, _ = _p(["o.t.a", "o.t.b"], audit).pending_waits(now=NOW)
    assert since["o.t.a"] == "2026-12-21T10:00:00Z"
