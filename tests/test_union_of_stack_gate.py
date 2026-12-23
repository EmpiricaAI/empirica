"""UNION-OF-STACK GATE — the check that per-file review structurally cannot do.

Audit amendment 2, earned from a near-miss: two locally-correct trims can each
defer to the other's file and empty the union. Cortex cut its MESH DISCIPLINE
section because the system prompt carried the steer; the audit's single-home table
simultaneously licensed core to cut that steer as a duplicate. Both cuts were
correct in isolation. Together they would have left three of five mesh obligations
with no always-loaded presence at all — and every per-file review still passed.

So the gate runs over the UNION, not over files: for every obligation whose single
home is LAZY (a skill, loaded on trigger), at least one always-loaded surface must
still carry a steer.

Two rules learned the hard way and applied here:

  * Grep the CONCEPT, not the deleted section's prose. Prose greps cannot
    distinguish "concept removed" from "restatement removed" and will both over-
    and under-count.
  * Use markers distinctive enough to fail. An earlier version of a sibling guard
    matched bare words appearing 7-20 times across the prompt; it PASSED after
    simulating the very cut it guarded. A check that cannot fail is not weak, it is
    false.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_TEMPLATE = _ROOT / "empirica" / "plugins" / "claude-code-integration" / "templates" / "empirica-system-prompt-lean.md"

# obligation -> (where it is single-homed, concept markers that must survive
#                in the ALWAYS-LOADED layer)
OBLIGATIONS: dict[str, tuple[str, list[str]]] = {
    "artifact typing": ("/artifact-graph", ["finding", "unknown", "assumption", "mistake"]),
    "graph / edges": ("/artifact-graph", ["edge", "log-artifacts"]),
    "retraction vs staleness": ("/artifact-graph", ["retract"]),
    "transaction lifecycle": ("/epistemic-transaction", ["preflight", "check", "postflight"]),
    "claims + grounding": ("/epistemic-transaction", ["claims", "grounding"]),
    "mesh: pull when uncertain": ("prompt PROACTIVE BEHAVIORS + cortex skills", ["collab", "uncertain"]),
    "mesh: ack completions": ("/cortex-mailbox-send", ["ack"]),
    "mesh: never drop a question": ("/cortex-mailbox-send", ["drop"]),
    "mesh: share sources": ("prompt PROACTIVE BEHAVIORS + /artifact-graph", ["visibility", "shared"]),
    "gardening / resolution": ("/epistemic-gardening", ["resolve", "stale"]),
    "delegation: verify subagents": ("/dispatch-agent", ["subagent", "self-report"]),
    "effort / ceremony scaling": ("§EFFORT AND DELEGATION", ["ceremony"]),
}


def _always_loaded(cortex: bool = True) -> str:
    """Render via the PRODUCTION renderer, not jinja2.

    These tests used `jinja2.Template`. Production does not: `_render_versioned_template`
    substitutes placeholders and strips `{% if cortex %}` blocks with its own string
    handling. So the tests were validating the template against a DIFFERENT ENGINE
    than the one that ships — a passing test proved the template renders under jinja2,
    which nothing in production ever does.

    It also broke CI, because jinja2 is not a declared dependency. The import error
    was the visible symptom; the wrong-engine problem was the real one, and it would
    have survived simply adding jinja2 to the test extras.
    """
    import tempfile
    from pathlib import Path as _P

    from empirica.cli.command_handlers.setup_claude_code import _render_versioned_template

    with tempfile.TemporaryDirectory() as td:
        dst = _P(td) / "out.md"
        _render_versioned_template(_TEMPLATE, dst, cortex_enabled=cortex)
        return dst.read_text().lower()


def test_the_template_renders_so_the_gate_is_not_vacuous():
    """Guards the gate. A render failure would make every check below unreachable
    rather than false — which is how a green suite proves nothing."""
    assert len(_always_loaded().split()) > 1000


@pytest.mark.parametrize("obligation", sorted(OBLIGATIONS))
def test_lazily_homed_obligation_keeps_an_always_loaded_steer(obligation):
    home, markers = OBLIGATIONS[obligation]
    text = _always_loaded()

    missing = [m for m in markers if m not in text]
    assert not missing, (
        f"'{obligation}' is single-homed in {home} (LAZY) and the always-loaded layer "
        f"no longer carries {missing}. A reader who never triggers {home} now never "
        "meets this obligation at all."
    )


def test_the_protected_mesh_bullet_survives():
    """PROACTIVE BEHAVIORS is the designated always-loaded steer for the mesh
    obligations, and cortex's trim already deferred to it. Cutting it as a
    'duplicate of constitution §V' empties the union — the exact mutual-deference
    gap this gate exists for, which is why the marker comment is in the file."""
    text = _TEMPLATE.read_text()

    # Asserts the BULLET, not a marker comment about it. The comment this used to
    # check shipped into every seat's rendered prompt and was removed by a prompt
    # audit (2026-09-15); the reasoning lives in
    # tests/test_always_loaded_mesh_steers.py, which is what a trimmer is reading
    # when this goes red. Checking the thing rather than the note about the thing
    # also means a reworded bullet still passes and a deleted one still fails.
    assert "Your own work comes first; the mesh serves it" in text, (
        "the always-loaded mesh steer is gone — cortex-prompt already deferred to it, "
        "so cutting it here empties the union (see test_always_loaded_mesh_steers.py)"
    )
    assert "pull when uncertain" in text and "never drop a question" in text.lower(), (
        "the bullet survives but its obligations do not — a trim that kept the heading"
    )
