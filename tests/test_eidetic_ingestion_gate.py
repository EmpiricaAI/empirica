"""A finding becomes a new eidetic fact at logging only at impact 0.5 or more; it may still confirm an existing fact
(David 2026-12-10, decision bcd7fe73). The rest are ingested by project-embed's rehydrate at gardening."""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers import artifact_log_commands as alc


@pytest.fixture
def calls(monkeypatch):
    seen = {"embed": 0}
    import empirica.core.qdrant.vector_store as vs

    monkeypatch.setattr(vs, "confirm_eidetic_fact", lambda pid, h, sid: seen.get("confirm", False))

    def embed(**_kw):
        seen["embed"] += 1
        return True

    monkeypatch.setattr(vs, "embed_eidetic", embed)
    monkeypatch.setattr(alc, "_stored_impact", lambda fid: seen.get("stored"))
    return seen


@pytest.mark.parametrize("impact, created", [(0.3, False), (0.49, False), (0.5, True), (0.9, True), (None, True)])
def test_new_facts_need_impact_half_or_more(calls, impact, created):
    out = alc._ingest_finding_eidetic("p", "f1", "a finding", "s", impact, "sess")
    assert (out == "created") is created and calls["embed"] == (1 if created else 0)


def test_a_low_impact_finding_still_confirms_an_existing_fact(calls):
    calls["confirm"] = True
    assert alc._ingest_finding_eidetic("p", "f1", "a finding", "s", 0.2, "sess") == "confirmed"


def test_with_no_impact_given_the_stored_impact_decides(calls):
    """finding-log without --impact stores the CASCADE impact; the gate reads that (1.18.5 sweep)."""
    calls["stored"] = 0.3
    assert alc._ingest_finding_eidetic("p", "f1", "a finding", "s", None, "sess") is None
    assert alc._ingest_finding_eidetic("p", "f2", "another", "s", "0.3", "sess") is None  # a string impact reads too
