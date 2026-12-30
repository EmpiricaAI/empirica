"""Which practice of a colleague to address: the one they chose (David 2026-12-30). An older Cortex names none."""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers.practice_context_commands import _project_roster_to_addressbook, _render_human


def _roster(default) -> dict:
    projects = [{"id": s, "slug": s, "ai_id_short": s, "ai_id_mesh": f"o.ann.{s}"} for s in ("cowork", "web")]
    bob = [{"id": "x", "slug": "cowork", "ai_id_short": "cowork", "ai_id_mesh": "o.bob.cowork"}]
    ann = {"tenant_slug": "ann", "projects": projects, **default}
    return {
        "self": {"tenant_slug": "bob"},
        "org": {"slug": "o", "tenants": [ann, {"tenant_slug": "bob", "projects": bob}]},
    }


def test_the_default_is_marked_on_that_persons_practice_only(capsys):
    rows = _project_roster_to_addressbook(_roster({"default_practice": {"ai_id_mesh": "o.ann.cowork"}}), "cowork")
    assert [r["ai_id_mesh"] for r in rows if r.get("default_for_person")] == ["o.ann.cowork"]
    _render_human(rows)
    shown = capsys.readouterr().out
    assert shown.count("cowork *") == 1 and "* the default practice of that person" in shown


@pytest.mark.parametrize(
    "default", [{}, {"default_practice": None}, {"default_practice": "x"}, {"default_practice": {}}]
)
def test_a_roster_that_names_none_says_nothing(default, capsys):
    rows = _project_roster_to_addressbook(_roster(default), "cowork")
    assert len(rows) == 3 and not any("default_for_person" in r for r in rows)
    _render_human(rows)
    assert "*" not in capsys.readouterr().out


def test_a_practice_of_another_organisation_is_marked_when_its_agreement_shows_it():
    shown = [{"slug": s, "canonical_ai_id_mesh": f"p.eve.{s}", "is_default": s == "desk"} for s in ("desk", "lab")]
    agreement = {"scope": "org_org", "state": "active", "other_party": {"org_slug": "p"}, "practices": shown}
    rows = _project_roster_to_addressbook({**_roster({}), "cross_org_visible": [agreement]}, "cowork")
    assert [r["ai_id_mesh"] for r in rows if r.get("default_for_person")] == ["p.eve.desk"]
