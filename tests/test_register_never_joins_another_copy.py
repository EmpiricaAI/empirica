"""An owner_conflict never joins another member's copy (goal c4714d29, David 2026-12-01; replaces goal 0869f94f).

Until 1.17.20 a member's seat joined the owner's project with POST /v1/users/me/projects. David ruled that every member
owns their own copy of a team practice, so neither register path calls the join; both explain how to register one's own.
"""

from __future__ import annotations

from empirica.cli.command_handlers import projects_commands as pc

CONFLICT = (400, {"error": "project_id abc is already registered to a different owner"})


def _cortex(monkeypatch):
    calls = []

    def post(url, path, payload, key, timeout):
        calls.append(path)
        return CONFLICT

    monkeypatch.setattr(pc, "_post_project", post)
    return calls


def test_the_bulk_path_does_not_join(monkeypatch):
    calls = _cortex(monkeypatch)
    out = pc._register_one_project({"name": "consult", "project_id": "abc"}, "https://c", "k", 5.0)
    assert out["outcome"] == "owner_conflict"
    assert pc.CORTEX_USER_PROJECTS_PATH not in calls


def test_the_conflict_explains_how_to_get_ones_own_copy_or_fork():
    base = pc._interpret_cortex_register_response(*CONFLICT, "abc")
    out = pc._join_on_owner_conflict("https://c", "abc", "k", 5.0, base)
    assert out["outcome"] == "owner_conflict" and out["ok"] is False
    assert "--shared-repo" in out["hint"]
    assert "project-init --force" in out["hint"]
