"""The Verified API surface in docs/reference/api matches the source it claims to be generated from (goal 208c6d8e).

Generated once by hand (4354f80c5) and never rerun, its signatures drifted: save_goal was documented without the
project_id and status it gained in 1.19. scripts/gen_api_surface.py rebuilds it; this fails until it is rerun."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def gen():
    spec = importlib.util.spec_from_file_location("gen_api_surface", ROOT / "scripts" / "gen_api_surface.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_verified_surface_matches_source(gen):
    stale = [
        doc.name for doc in sorted(gen.API_DOCS.glob("*.md")) if gen.render_doc(doc.read_text()) != doc.read_text()
    ]
    assert not stale, f"regenerate with `python scripts/gen_api_surface.py`: {stale}"


def test_a_changed_signature_is_caught(gen):
    doc = (ROOT / "docs/reference/api/goals_tasks.md").read_text()
    entry = re.search(r"^- `[a-z_]+\([^`]*\)[^`]*`", doc[doc.index(gen.HEADING) :], re.M)
    assert entry, "the surface lists no entries"
    drifted = doc.replace(entry.group(0), "- `drifted()`", 1)
    assert drifted != doc and gen.render_doc(drifted) == doc


def test_only_the_whole_line_heading_starts_the_section_and_prose_survives(gen):
    doc = (
        "# T\n\nProse naming `## Verified API surface` stays.\n\n## Verified API surface\n\n"
        "### `empirica/data/goal_status_events.py`\n\n```\n## inside a fence\n```\n\n## After\nkept\n"
    )
    out = gen.render_doc(doc)
    assert "Prose naming `## Verified API surface` stays." in out
    assert out.rstrip().endswith("## After\nkept")


def test_a_missing_module_or_class_is_named_not_a_traceback(gen):
    with pytest.raises(gen.SurfaceError, match="does not exist"):
        gen.render_doc("## Verified API surface\n\n### `empirica/no_such_module.py`\n\n#### class `X`\n")
    with pytest.raises(gen.SurfaceError, match="not found"):
        gen.render_doc("## Verified API surface\n\n### `empirica/data/goal_status_events.py`\n\n#### class `Nope`\n")


def test_a_default_with_a_backtick_keeps_the_code_span_whole(gen):
    assert gen._code("f(x='`t`')") == "`` f(x='`t`') ``"


def test_a_heading_inside_a_fence_does_not_start_the_section(gen):
    doc = "# T\n\n```\n## Verified API surface\n```\n\nprose after the fence\n"
    assert gen.render_doc(doc) == doc


def test_a_crlf_doc_is_still_found(gen):
    doc = "# T\r\n\r\n## Verified API surface\r\n\r\n### `empirica/data/goal_status_events.py`\r\n"
    assert gen._section_bounds(doc) is not None
