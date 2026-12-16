"""The Verified API surface in docs/reference/api matches the source it claims to be generated from (goal 208c6d8e).

Generated once by hand (4354f80c5) and never rerun, its signatures drifted: save_goal was documented without the
project_id and status it gained in 1.19. scripts/gen_api_surface.py rebuilds it; this fails until it is rerun."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _gen():
    spec = importlib.util.spec_from_file_location("gen_api_surface", ROOT / "scripts" / "gen_api_surface.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_verified_surface_matches_source():
    gen = _gen()
    stale = [
        doc.name
        for doc in sorted(gen.API_DOCS.glob("*.md"))
        if gen.HEADING in doc.read_text() and gen.render_doc(doc.read_text()) != doc.read_text()
    ]
    assert not stale, f"regenerate with `python scripts/gen_api_surface.py`: {stale}"


def test_a_changed_signature_is_caught(tmp_path):
    gen = _gen()
    doc = (ROOT / "docs/reference/api/goals_tasks.md").read_text()
    drifted = doc.replace("project_id: str | None=None, status: str='in_progress'", "", 1)
    assert drifted != doc and gen.render_doc(drifted) == doc
