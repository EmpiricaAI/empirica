"""The vendored org map schema is the one Cortex published (goal cd6a742d). Re-vendor: the file, schemas/VENDOR.md, this test."""

import hashlib
import json
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / "empirica" / "schemas" / "org_map.schema.json"
SHA256 = "73fd5425a8ed159df6625fd9bcfd728618bb1b8b906d8dc0d0e75a24e352809d"


def test_the_vendored_org_map_schema_is_pinned():
    assert hashlib.sha256(SCHEMA.read_bytes()).hexdigest() == SHA256


def test_it_is_version_0_2_0_and_a_valid_json_schema():
    import jsonschema

    schema = json.loads(SCHEMA.read_text())
    assert schema["properties"]["schema_version"]["enum"] == ["0.2.0"]
    jsonschema.Draft202012Validator.check_schema(schema)
