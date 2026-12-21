"""Claim scope enforcement (David-directed 2026-09-18, via empirica-autonomy).

The failure class: a TRUE claim applied past the population it was measured
over. It adjudicates `held`, so no confidence gate can see it. Scope and count
existed since 071 but were advisory, and a count written the way people say it
("4 sites") was silently stored as NULL - after which the summary asked "how
many did it return?" of a claim that had said.
"""

from __future__ import annotations

import sqlite3

from empirica.core import claims


def test_counts_written_as_phrases_keep_their_number():
    assert claims._normalize_count("4 sites") == 4
    assert claims._normalize_count("46 of 46") == 46
    assert claims._normalize_count("0 readers; 3 comment mentions") == 0
    assert claims._normalize_count(12) == 12
    assert claims._normalize_count("several") is None
    assert claims._normalize_count(None) is None


def test_certifies_read_always_ran_only_with_scope_and_count():
    assert claims.certifies({"grounding": "read"})
    assert claims.certifies({"grounding": "ran", "scope": "tx claims since 071", "measured_count": 48})
    assert claims.certifies({"grounding": "ran", "scope": "a glob over 21 practices", "measured_count": 0})
    assert not claims.certifies({"grounding": "ran"})
    assert not claims.certifies({"grounding": "ran", "scope": "x"})
    assert not claims.certifies({"grounding": "ran", "scope": "  ", "measured_count": 3})
    assert not claims.certifies({"grounding": "retrieved", "scope": "x", "measured_count": 1})
    assert not claims.certifies({"grounding": "assumed"})


class _DB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(
            "CREATE TABLE transaction_claims (id TEXT, session_id TEXT, transaction_id TEXT, "
            "claim_index INT, claim TEXT, grounding TEXT, ref TEXT, verdict TEXT, verdict_evidence TEXT, "
            "declared_timestamp REAL, adjudicated_timestamp REAL, scope TEXT, measured_count INTEGER)"
        )


def test_an_unparseable_count_is_reported_not_dropped():
    stored = claims.declare(
        _DB(),
        session_id="s",
        transaction_id="t",
        claims=[{"claim": "the sweep found them all", "grounding": "ran", "scope": "all hooks", "count": "several"}],
    )
    assert stored[0]["measured_count"] is None
    assert stored[0]["count_ignored"] == "several"
    summary = claims.summarize_for_check(stored)
    assert summary["count_ignored"] == [{"index": stored[0]["index"], "given": "several"}]
    assert summary["uncertified_ran"] == [stored[0]["index"]]


def test_a_phrase_count_is_stored_and_certifies():
    stored = claims.declare(
        _DB(),
        session_id="s",
        transaction_id="t",
        claims=[
            {
                "claim": "46 of 46 recent goals carry a tx id",
                "grounding": "ran",
                "scope": "goals, 7d",
                "count": "46 of 46",
            }
        ],
    )
    assert stored[0]["measured_count"] == 46
    assert "count_ignored" not in stored[0]
    assert claims.certifies(stored[0])
    assert "uncertified_ran" not in claims.summarize_for_check(stored)


def _gate():
    import importlib.util
    import sys
    from pathlib import Path

    hooks = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    sys.path.insert(0, str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("sentinel_gate_claims_scope", hooks / "sentinel-gate.py")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    return mod


import pytest  # noqa: E402


@pytest.mark.parametrize(
    "scope, certifies",
    [("\t", False), ("\n", False), ("\r\n", False), (" ", False), (" \t  ", False), ("x", True), (" x\t", True)],
)
def test_the_gates_sql_agrees_with_certifies_on_whitespace_only_scopes(scope, certifies):
    """empirica-research's differential test (2026-12-21): SQLite TRIM strips spaces only, so a `ran` claim whose scope
    was a tab, a newline or a non-breaking space certified in the hook and not in claims.certifies(). Latent (the writers
    normalise scope), pinned here so the two copies cannot drift apart."""
    gate = _gate()
    db = _DB()
    db.conn.execute(
        "INSERT INTO transaction_claims (id, session_id, transaction_id, claim_index, claim, grounding, scope, measured_count)"
        " VALUES ('c', 's', 't', 0, 'x', 'ran', ?, 3)",
        (scope,),
    )
    assert claims.certifies({"grounding": "ran", "scope": scope, "measured_count": 3}) is certifies
    assert gate._has_grounded_claims(db.conn.cursor(), "s", "t") is certifies
    assert gate._has_grounded_claims(db.conn.cursor(), "s", None) is certifies
