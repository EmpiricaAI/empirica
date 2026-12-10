"""Cortex's lookalike-name guard (prop_45jft3ua, 2026-12-10): a practice slug within two edits of one its owner holds gets
409 near_duplicate_name with near: [...]. Read as the generic 409 it reported "already registered" (ok) while nothing was
registered: the refusal must be a refusal, name the near names, and offer the deliberate retry."""

from __future__ import annotations

from types import SimpleNamespace

from empirica.cli.command_handlers import projects_commands as pc

_BODY = {"detail": {"error": "near_duplicate_name", "near": ["empirica-cortex"], "message": "close to empirica-cortex"}}


def test_a_near_duplicate_refusal_is_not_read_as_already_registered():
    out = pc._interpret_cortex_register_response(409, _BODY, "pid-1")
    assert out["ok"] is False and out["outcome"] == "near_duplicate_name"
    assert out["near"] == ["empirica-cortex"] and "--confirm-near-name" in out["hint"]


def test_the_top_level_body_shape_is_read_too():
    body = {"error": "near_duplicate_name", "near": ["outreach"]}
    out = pc._interpret_cortex_register_response(409, body, "pid-1")
    assert out["outcome"] == "near_duplicate_name" and out["near"] == ["outreach"]


def test_a_plain_409_is_still_already_registered():
    out = pc._interpret_cortex_register_response(409, {"project_id": "pid-1"}, "pid-1")
    assert out["ok"] is True and out["outcome"] == "already_registered"


def test_the_flag_carries_confirm_near_name_in_the_request(monkeypatch):
    sent = {}

    def fake_post(url, path, payload, api_key, timeout):
        sent.update(payload)
        return 201, {"project_id": "pid-1"}

    monkeypatch.setattr(pc, "_post_project", fake_post)
    monkeypatch.setattr(pc, "_signed_in_org", lambda *a, **k: "local")
    monkeypatch.setattr(pc, "_link_user_to_project", lambda *a, **k: {"linked": True})
    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda *a, **k: ("http://cortex.invalid", "key"))
    args = SimpleNamespace(confirm_near_name=True, cortex_url="http://cortex.invalid", api_key="key")
    pc._project_register_cortex_step(
        args, project_id="pid-1", name="empirica-cortx", repo_url=None, no_cortex=False, skip_link=True,
        force_metadata_update=False, timeout=1.0,
    )  # fmt: skip
    assert sent.get("confirm_near_name") is True


def test_the_parser_takes_the_flag():
    from empirica.cli.cli_core import create_argument_parser

    args = create_argument_parser().parse_args(["project-register", "--confirm-near-name"])
    assert args.confirm_near_name is True
