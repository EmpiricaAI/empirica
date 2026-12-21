"""The preset and template catalogue as a published, hash-pinned JSON (goal 989d17b2; onboarding spec, core's row).

Cortex vendors it the way it vendors the workflow-protocol schema and the Team app's 'Your setup' form reads its presets
and templates from it, so the form cannot drift from core. It is GENERATED from practice_templates.yaml: a hand edit of
either side fails here."""

from __future__ import annotations

import hashlib
import json

from empirica.core import practice_templates as pt
from empirica.core import workflow_protocol as wp

PUBLIC_TEMPLATE_KEYS = {"id", "title", "for", "type", "domain"}
INTERNAL_KEYS = {"starter", "skills", "suggested_by", "provides"}


def test_the_published_file_is_what_the_yaml_generates():
    on_disk = json.loads(pt.CATALOGUE_PATH.read_text(encoding="utf-8"))
    assert on_disk == pt.catalogue_document(), (
        "practice_templates.yaml changed without the published catalogue: run "
        "`python -c 'from empirica.core.practice_templates import write_catalogue; write_catalogue()'`, bump "
        "CATALOGUE_REVISION and update CATALOGUE_SHA256"
    )


def test_the_published_hash_and_revision_match_the_file():
    assert hashlib.sha256(pt.CATALOGUE_PATH.read_bytes()).hexdigest() == pt.CATALOGUE_SHA256
    assert json.loads(pt.CATALOGUE_PATH.read_text(encoding="utf-8"))["revision"] == pt.CATALOGUE_REVISION


def test_every_preset_names_templates_that_exist_and_ids_are_unique():
    doc = pt.catalogue_document()
    ids = [t["id"] for t in doc["templates"]]
    assert len(ids) == len(set(ids)) and len(doc["templates"]) == len(pt.templates())
    assert [p["id"] for p in doc["presets"]] == list(pt.presets())
    for preset in doc["presets"]:
        assert preset["templates"] and set(preset["templates"]) <= set(ids), preset


def test_each_template_carries_exactly_the_public_fields_and_nothing_internal():
    for template in pt.catalogue_document()["templates"]:
        assert set(template) == PUBLIC_TEMPLATE_KEYS and all(isinstance(v, str) and v for v in template.values())
    text = pt.CATALOGUE_PATH.read_text(encoding="utf-8")
    for key in INTERNAL_KEYS:
        assert f'"{key}"' not in text, f"{key} is internal to core and must not be published"


def test_every_template_type_is_one_the_protocol_schema_accepts():
    allowed = set(wp.schema()["properties"]["practices"]["items"]["properties"]["type"]["enum"])
    for template in pt.catalogue_document()["templates"]:
        assert template["type"] in allowed, template


def test_the_document_names_what_it_is_so_a_vendored_copy_can_be_recognised():
    doc = pt.catalogue_document()
    assert doc["catalogue"] == "empirica-practice-catalogue" and doc["revision"] == pt.CATALOGUE_REVISION
    assert list(doc)[:3] == ["catalogue", "revision", "presets"]


def test_every_template_id_is_one_the_protocol_schema_accepts_for_practices_template():
    """A new yaml template would publish an id the schema refuses: caught here, not by a person whose form validated."""
    allowed = set(wp.schema()["properties"]["practices"]["items"]["properties"]["template"]["enum"])
    assert {t["id"] for t in pt.catalogue_document()["templates"]} == allowed


def test_the_file_is_written_with_unix_newlines_so_its_hash_holds_on_any_checkout():
    assert b"\r" not in pt.CATALOGUE_PATH.read_bytes()
