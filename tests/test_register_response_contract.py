"""Cortex's /v1/projects/register answers, as Cortex sends them, read the way core needs (goals cd6a742d, c4714d29).

The bodies are Cortex's, not invented: the member-copy answer is the shape pinned in cortex 65ebf36b
(test_a_member_registering_the_same_name_gets_their_own_copy), and the refusal text is the cross-owner guard's
ValueError in cortex src/cortex/tenant.py. Core reads `project_id` or `id` and computes divergence itself, so these
tests pin that a member's own copy is neither diverged nor a conflict, and that posting another owner's id is.
"""

from __future__ import annotations

from empirica.cli.command_handlers.projects_commands import _interpret_cortex_register_response

MEMBER_ID = "f0000000-0000-4000-8000-00000000000f"
OWNER_ID = "e0000000-0000-4000-8000-00000000000e"


def test_a_members_fresh_id_for_the_same_name_is_their_own_registered_copy():
    body = {"id": MEMBER_ID, "already_existed": False, "diverged": False, "swap_happened": False}
    out = _interpret_cortex_register_response(200, body, MEMBER_ID)
    assert out["outcome"] == "registered"
    assert out["project_id"] == MEMBER_ID
    assert out["diverged"] is False


def test_an_id_cortex_answers_with_another_value_is_flagged_diverged():
    body = {"id": OWNER_ID, "already_existed": True, "diverged": True, "posted_id": MEMBER_ID}
    out = _interpret_cortex_register_response(200, body, MEMBER_ID)
    assert out["diverged"] is True
    assert out["local_project_id"] == MEMBER_ID


def test_posting_another_owners_id_is_an_owner_conflict_never_a_registration():
    refusal = (
        f"project_id {OWNER_ID!r} is already registered to a different owner (existing project: "
        "name='empirica-consult', slug='empirica-consult', owner_user_id='u-david'). Refusing to adopt — caller likely "
        "cloned a repo carrying another tenant's .empirica/project.yaml. Regenerate the local project_id or unregister "
        "the existing row first."
    )
    out = _interpret_cortex_register_response(400, {"error": refusal}, OWNER_ID)
    assert out["ok"] is False
    assert out["outcome"] == "owner_conflict"
