"""The org profile schema 0.1.0 (goal f439e1f4): the fields David confirmed on 2026-12-22, closed at every level. Core owns
the file and Cortex vendors it by hash; these tests pin the contract."""

from __future__ import annotations

import hashlib

import pytest
from jsonschema import Draft202012Validator

from empirica.core import org_profile as op

FULL = {
    "schema_version": "0.1.0",
    "type": "company",
    "size": "11-50",
    "data_location": {"where": "eu_eea"},
    "roles": ["support", "bookkeeping"],
    "codebases": ["web app", "mobile app"],
    "live_systems": ["billing"],
    "systems_of_record": ["accounting package"],
}
LISTS = {"roles": 60, "codebases": 200, "live_systems": 200, "systems_of_record": 200}


def _with(**changes):
    return {**FULL, **changes}


def test_the_schema_is_valid_and_its_revision_and_hash_are_published():
    """Change the file, bump the revision in its $comment, and update SCHEMA_REVISION and SCHEMA_SHA256 together."""
    Draft202012Validator.check_schema(op.schema())
    assert op.schema()["$id"] == op.SCHEMA_ID
    assert op.schema()["properties"]["schema_version"]["enum"] == [op.SCHEMA_VERSION]
    assert hashlib.sha256(op.SCHEMA_PATH.read_bytes()).hexdigest() == op.SCHEMA_SHA256
    assert op.schema()["$comment"].startswith(f"revision {op.SCHEMA_REVISION}.")


def test_a_full_profile_and_an_empty_one_are_valid():
    assert op.validate(FULL) == []
    assert op.validate({"schema_version": "0.1.0"}) == []


@pytest.mark.parametrize("field", ["goals", "team_shape", "engagements", "clients", "people", "notes"])
def test_the_fields_left_out_on_purpose_are_refused(field):
    assert op.validate(_with(**{field: ["x"]}))


def test_the_version_is_required_and_known():
    assert op.validate({k: v for k, v in FULL.items() if k != "schema_version"})
    assert op.validate(_with(schema_version="9.9.9"))


@pytest.mark.parametrize("change", [{"type": "charity"}, {"size": "12"}, {"size": 1}, {"data_location": "EU only"}])
def test_a_value_outside_a_closed_field_is_refused(change):
    assert op.validate(_with(**change))


def test_data_location_other_needs_its_text_and_only_other_takes_one():
    assert op.validate(_with(data_location={"where": "other", "other": "Canada"})) == []
    assert op.validate(_with(data_location={"where": "other"}))
    assert op.validate(_with(data_location={"where": "uk", "other": "Canada"}))
    assert op.validate(_with(data_location={"other": "Canada"}))
    assert op.validate(_with(data_location={}))
    assert op.validate(_with(data_location={"where": "uk", "city": "Leeds"}))
    assert op.validate(_with(data_location={"where": "other", "other": "x" * 200})) == []
    assert op.validate(_with(data_location={"where": "other", "other": "x" * 201}))


@pytest.mark.parametrize(("field", "longest"), LISTS.items())
def test_each_list_is_bounded_in_length_and_in_text(field, longest):
    assert op.validate(_with(**{field: [f"n{i}" for i in range(30)]})) == []
    assert op.validate(_with(**{field: [f"n{i}" for i in range(31)]}))
    assert op.validate(_with(**{field: ["x" * longest]})) == []
    assert op.validate(_with(**{field: ["x" * (longest + 1)]}))
    assert op.validate(_with(**{field: ["same", "same"]}))
    assert op.validate(_with(**{field: "one text"}))
    assert op.validate(_with(**{field: [{"name": "x"}]}))


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "\u00a0",
        "\u200d",
        "\u200b",
        "\u2060",
        "\ufeff",
        "billing\n",
        "a\tb",
        "a\x00b",
        "a\x7f",
        "a\x85b",
        "a\x9bb",
        "a\u202eb",
    ],
)
def test_blank_text_and_control_characters_are_refused_by_the_schema_alone(bad):
    """No rule lives outside the file, so a consumer that only runs the schema refuses the same profiles."""
    assert list(Draft202012Validator(op.schema()).iter_errors(_with(live_systems=[bad])))
    assert list(Draft202012Validator(op.schema()).iter_errors(_with(data_location={"where": "other", "other": bad})))


@pytest.mark.parametrize("good", ["Büro", "会計", "می\u200cخواهم", "R&D 👩\u200d💻", "a b"])
def test_names_in_any_script_are_accepted(good):
    """The two joiners stay allowed inside a text: Persian and joined emoji are written with them."""
    assert op.validate(_with(roles=[good])) == []


def test_a_problem_names_the_field_and_a_non_object_is_a_problem():
    assert op.validate(_with(size="12"))[0].startswith("size: ")
    for not_a_profile in (None, [], "text"):
        assert op.validate(not_a_profile)
