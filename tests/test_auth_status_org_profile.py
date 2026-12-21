"""`auth status --org-profile` reads the org profile Cortex serves in /v1/users/me (cortex 2ebe1f39e), for the
onboarding interview to use as context (goal 11761d34). It reads; nothing writes the profile from core."""

from __future__ import annotations

import json
from types import SimpleNamespace

from empirica.cli.command_handlers import auth_commands as ac


def _run(monkeypatch, capsys, me, ok=True):
    def verify(identity=None, org_id=None):
        if identity is not None and me is not None:
            identity.update(me)
        return ok

    monkeypatch.setattr(ac, "_verify_token", verify)
    ac.handle_auth_status_command(SimpleNamespace(output="json", org_profile=True))
    return json.loads(capsys.readouterr().out)


def test_the_org_profile_is_reported_when_cortex_serves_one(monkeypatch, capsys):
    profile = {
        "version": 2,
        "profile": {"type": "team", "codebases": ["empirica"]},
        "written_at": "2026-12-21T09:00:00Z",
    }
    out = _run(monkeypatch, capsys, {"org_id": "org-empirica", "org_profile": profile})
    assert out["org_profile"] == profile


def test_an_org_without_one_reports_null_and_a_failed_read_says_so(monkeypatch, capsys):
    assert _run(monkeypatch, capsys, {"org_id": "o", "org_profile": None})["org_profile"] is None
    out = _run(monkeypatch, capsys, None, ok=None)
    assert out["org_profile"] is None and "not read" in out["org_profile_note"]


def test_without_the_flag_status_stays_offline(monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("auth status called Cortex without --org-profile")

    monkeypatch.setattr(ac, "_verify_token", boom)
    ac.handle_auth_status_command(SimpleNamespace(output="json"))
    assert "org_profile" not in json.loads(capsys.readouterr().out)


def test_the_human_output_survives_any_profile_shape(monkeypatch, capsys):
    for served in ({"type": "team"}, "flat text", {"version": 1, "profile": {"type": "team"}}):
        monkeypatch.setattr(
            ac,
            "_verify_token",
            lambda identity=None, org_id=None, s=served: identity.update({"org_profile": s}) or True,
        )
        ac.handle_auth_status_command(SimpleNamespace(output="human", org_profile=True))
        assert "org profile:" in capsys.readouterr().out
