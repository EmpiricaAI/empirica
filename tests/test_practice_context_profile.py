"""practice-context carries the profile a practice declares (goal 7274bd25; Cortex serves it on own-org roster rows
since 944a26ee): description, domain, tags, expertise, so an AI can read a peer's specialisation before addressing it.
Cross-org rows never carry it (Cortex's rule: a practice's self-description is its own org's to read)."""

from __future__ import annotations

from empirica.cli.command_handlers import practice_context_commands as pc

PROFILE = {"description": "Cortex: serving layer", "domain": "infrastructure", "tags": ["mesh"], "expertise": ["auth"]}
ROSTER = {
    "self": {"tenant_slug": "david"},
    "org": {
        "slug": "empirica",
        "tenants": [
            {
                "tenant_slug": "david",
                "projects": [
                    {"ai_id_short": "empirica-cortex", "ai_id_mesh": "empirica.david.empirica-cortex", "id": "c",
                     "profile": PROFILE, "footprint": {"artifact_count": 1200}},
                    {"ai_id_short": "empirica-web", "ai_id_mesh": "empirica.david.empirica-web", "id": "w", "profile": None},
                ],
            }
        ],
    },
    "cross_org_visible": [
        {"state": "active", "scope": "org_org", "other_party": {"tenant_slug": "x"},
         "practices": [{"slug": "far", "canonical_ai_id_mesh": "other.x.far", "profile": PROFILE}]},
    ],
}  # fmt: skip


def _rows():
    return {r["ai_id_mesh"]: r for r in pc._project_roster_to_addressbook(ROSTER, "empirica")}


def test_own_org_rows_carry_the_declared_profile_and_footprint():
    rows = _rows()
    assert rows["empirica.david.empirica-cortex"]["profile"] == PROFILE
    assert rows["empirica.david.empirica-cortex"]["footprint"] == {"artifact_count": 1200}
    assert rows["empirica.david.empirica-web"]["profile"] is None


def test_cross_org_rows_never_carry_a_profile():
    assert _rows()["other.x.far"].get("profile") is None


def test_the_table_shows_the_domain(capsys):
    pc._render_human(list(_rows().values()))
    out = capsys.readouterr().out
    assert "domain" in out.splitlines()[0] and "infrastructure" in out
