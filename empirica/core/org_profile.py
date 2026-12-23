"""The organisation profile's schema: what an organisation declares about itself, for the onboarding interviews to read.

`empirica/schemas/org_profile.schema.json` is the contract (fields confirmed by David, 2026-12-22). Core owns the file; Cortex
vendors it, stores the profile and validates every write against it (``GET|PUT /v1/orgs/me/profile``). Core only reads a profile
(``empirica auth status --org-profile``). Every rule is in the schema itself, so a consumer needs nothing from this module.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "org_profile.schema.json"
SCHEMA_VERSION = "0.1.0"
SCHEMA_ID = f"https://getempirica.com/schemas/org-profile/{SCHEMA_VERSION}.json"
#: The schema file's revision and its SHA-256: every change to the file bumps the revision in its `$comment` and updates both
#: here (a test fails otherwise), so a consumer that vendors the file can tell a stale copy from the hash alone.
SCHEMA_REVISION = 2
SCHEMA_SHA256 = "933e7107433e7660cd1398ce65eca2a670127433d4bb5919dfabb056c607be23"


@lru_cache(maxsize=1)
def schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def validate(profile: Any) -> list[str]:
    """Every way ``profile`` breaks the schema, as ``path: message`` lines; empty when it is valid."""
    from jsonschema import Draft202012Validator

    errors = sorted(
        Draft202012Validator(schema()).iter_errors(profile), key=lambda e: [str(p) for p in e.absolute_path]
    )
    return [f"{'.'.join(str(p) for p in e.absolute_path) or '(top)'}: {e.message}" for e in errors]
