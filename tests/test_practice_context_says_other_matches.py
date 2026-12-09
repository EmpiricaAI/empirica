"""practice-context --ai-id <slug> prefers the caller's own tenant and org, and says which other seats share the name
(mesh-support 2026-12-08: empirica-mesh-support returned 1 of 7 seats with nothing saying others matched, which misled a
send)."""

from __future__ import annotations

from empirica.cli.command_handlers import practice_context_commands as pc

ROWS = [
    {"ai_id": "empirica-mesh-support", "ai_id_mesh": "empirica.david.empirica-mesh-support", "tenant": "david", "org": "empirica"},
    {"ai_id": "empirica-mesh-support", "ai_id_mesh": "empirica.philipp.empirica-mesh-support", "tenant": "philipp", "org": "empirica"},
    {"ai_id": "empirica-mesh-support", "ai_id_mesh": "empirica-consulting.david.empirica-mesh-support", "tenant": "david", "org": "empirica-consulting"},
    {"ai_id": "empirica-web", "ai_id_mesh": "empirica.david.empirica-web", "tenant": "david", "org": "empirica"},
]  # fmt: skip
ROSTER = {"self": {"tenant_slug": "david"}, "org": {"slug": "empirica"}}


def test_the_own_seat_is_chosen_and_the_others_are_named():
    chosen = pc._filter_rows_by_ai_id(ROWS, "empirica-mesh-support", ROSTER)
    assert [r["ai_id_mesh"] for r in chosen] == ["empirica.david.empirica-mesh-support"]
    others = pc._other_matches(ROWS, chosen, "empirica-mesh-support")
    assert others == ["empirica.philipp.empirica-mesh-support", "empirica-consulting.david.empirica-mesh-support"]


def test_a_canonical_address_or_a_unique_name_has_no_other_matches():
    chosen = pc._filter_rows_by_ai_id(ROWS, "empirica.philipp.empirica-mesh-support", ROSTER)
    assert pc._other_matches(ROWS, chosen, "empirica.philipp.empirica-mesh-support") == []
    chosen = pc._filter_rows_by_ai_id(ROWS, "empirica-web", ROSTER)
    assert pc._other_matches(ROWS, chosen, "empirica-web") == []


def test_the_output_says_how_many_matched():
    payload = pc._filtered_payload(ROWS, "empirica-mesh-support", ROSTER)
    assert payload["count"] == 1 and payload["matched"] == 3
    assert len(payload["other_matches"]) == 2 and "canonical" in payload["note"]
