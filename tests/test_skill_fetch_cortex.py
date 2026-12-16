"""skill-fetch --cortex: a read-only pull of the catalogue Cortex serves a seat, for a harness's session-start hook
(ecodex, prop_w2kqkzeijnak7njnby5ugcm2sa, goal bd96f2a0). Cortex is faked; nothing here reads this machine's sign-in."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import skill_commands as sc

LAYER = "# Mesh layer\n\nbody\n"
SKILL = "---\nname: demo\n---\n# Demo\n"
CATALOGUE = {
    "ok": True,
    "skills": [{"name": "demo", "fetch": "/v1/skills/demo?format=md"}],
    "prompts": [
        {
            "name": "cortex",
            "layer": "cortex",
            "version": 3,
            "sha256": hashlib.sha256(LAYER.encode()).hexdigest(),
            "fetch": "/v1/prompts/cortex",
        }
    ],
}


@pytest.fixture
def cortex(monkeypatch):
    """A fake Cortex: routes map a path to (status, body, headers); a value that is an exception is raised."""
    routes = {
        "/v1/catalogue?harness=ecodex": (200, json.dumps(CATALOGUE), {}),
        "/v1/prompts/cortex": (200, LAYER, {"x-prompt-version": "3"}),
        "/v1/skills/demo?format=md": (200, SKILL, {}),
    }
    seen = []

    def fake_get(base_url, path, token, timeout=15.0):
        seen.append(path)
        hit = routes.get(path, (404, "", {}))
        if isinstance(hit, Exception):
            raise hit
        return hit

    monkeypatch.setattr(sc, "_cortex_get", fake_get)
    monkeypatch.setattr(sc, "_cortex_seat_token", lambda loader: ("tok", None))
    monkeypatch.setattr("empirica.config.credentials_loader.get_credentials_loader", lambda: object())
    monkeypatch.setattr(
        "empirica.core.auth.cortex_oauth.resolve_cortex_url", lambda loader, url=None: ("https://c.test", "config")
    )
    return SimpleNamespace(routes=routes, seen=seen, monkeypatch=monkeypatch)


def _run(capsys, **kw):
    args = SimpleNamespace(cortex=True, harness="ecodex", name=None, output="json", verbose=False)
    for k, v in kw.items():
        setattr(args, k, v)
    rc = sc.handle_skill_fetch_command(args)
    out = capsys.readouterr().out
    return rc, json.loads(out) if out.strip() else None


def test_the_catalogue_lists_skills_and_prompt_layers(cortex, capsys):
    rc, out = _run(capsys)
    assert rc == 0 and out["ok"] is True
    assert out["skills"] == [{"name": "demo", "fetch": "/v1/skills/demo?format=md"}]
    assert out["prompts"][0]["name"] == "cortex" and out["prompts"][0]["version"] == 3


def test_a_prompt_layer_comes_with_its_version_and_a_sha256_that_matches_the_catalogue(cortex, capsys):
    rc, out = _run(capsys, name="cortex")
    assert rc == 0 and out["kind"] == "prompt" and out["content"] == LAYER
    assert out["version"] == 3 and out["sha256"] == out["catalogue_sha256"]


def test_a_skill_comes_as_its_markdown(cortex, capsys):
    rc, out = _run(capsys, name="demo")
    assert rc == 0 and out["kind"] == "skill" and out["content"] == SKILL
    assert out["sha256"] == hashlib.sha256(SKILL.encode()).hexdigest()


def test_signed_out_exits_1_with_a_reason_and_asks_cortex_nothing(cortex, capsys):
    cortex.monkeypatch.setattr(sc, "_cortex_seat_token", lambda loader: (None, "not signed in to Cortex"))
    rc, out = _run(capsys)
    assert rc == 1 and out == {"ok": False, "error": "not signed in to Cortex"}
    assert cortex.seen == []


def test_cortex_unreachable_exits_1_with_a_reason(cortex, capsys):
    cortex.routes["/v1/catalogue?harness=ecodex"] = OSError("connection refused")
    rc, out = _run(capsys)
    assert rc == 1 and out["ok"] is False and "could not be reached" in out["error"]


def test_a_cortex_that_does_not_serve_the_catalogue_exits_1_naming_the_status(cortex, capsys):
    cortex.routes["/v1/catalogue?harness=ecodex"] = (501, "", {})
    rc, out = _run(capsys)
    assert rc == 1 and "501" in out["error"] and "/v1/catalogue" in out["error"]


def test_a_name_not_in_the_catalogue_exits_1(cortex, capsys):
    rc, out = _run(capsys, name="nope")
    assert rc == 1 and out["ok"] is False and "nope" in out["error"]


def test_a_catalogue_of_the_wrong_shape_is_a_json_failure(cortex, capsys):
    """A 200 whose body is a list made the reader raise into the generic error handler, which prints a line that is not
    JSON: a hook that parses before it checks the exit code broke (1.19 pre-publish sweep)."""
    cortex.routes["/v1/catalogue?harness=ecodex"] = (200, json.dumps(["not", "a", "catalogue"]), {})
    rc, out = _run(capsys)
    assert rc == 1 and out["ok"] is False and out["error"]


def test_a_sign_in_store_that_raises_is_a_json_failure(cortex, capsys):
    def broken():
        raise RuntimeError("credentials unreadable")

    cortex.monkeypatch.setattr("empirica.config.credentials_loader.get_credentials_loader", broken)
    rc, out = _run(capsys)
    assert rc == 1 and out["ok"] is False and "credentials unreadable" in out["error"]


def test_an_empty_body_is_a_failure_not_an_empty_skill(cortex, capsys):
    """An ok:true with empty content would let a hook overwrite its cache with nothing."""
    cortex.routes["/v1/skills/demo?format=md"] = (200, "", {})
    rc, out = _run(capsys, name="demo")
    assert rc == 1 and out["ok"] is False and "empty" in out["error"]


def test_a_name_that_is_both_a_skill_and_a_layer_must_be_told_which(cortex, capsys):
    """The prompt layer silently won, so the skill of the same name could not be fetched (1.19.0 sweep leftover)."""
    cat = json.loads(cortex.routes["/v1/catalogue?harness=ecodex"][1])
    cat["skills"].append({"name": "cortex", "fetch": "/v1/skills/cortex?format=md"})
    cortex.routes["/v1/catalogue?harness=ecodex"] = (200, json.dumps(cat), {})
    cortex.routes["/v1/skills/cortex?format=md"] = (200, SKILL, {})
    rc, out = _run(capsys, name="cortex")
    assert rc == 1 and "--kind" in out["error"]
    rc, out = _run(capsys, name="cortex", kind="skill")
    assert rc == 0 and out["kind"] == "skill" and out["content"] == SKILL
    rc, out = _run(capsys, name="cortex", kind="prompt")
    assert rc == 0 and out["kind"] == "prompt"


def test_flags_that_do_not_apply_to_cortex_are_refused_not_ignored(cortex, capsys):
    rc, out = _run(capsys, url="https://example.invalid/x.md")
    assert rc == 1 and "--url" in out["error"]
    assert cortex.seen == []


def test_kind_without_cortex_is_refused(capsys):
    args = SimpleNamespace(
        cortex=False, name="x", url="https://example.invalid/x.md", kind="skill", output="json", verbose=False
    )
    sc.handle_skill_fetch_command(args)
    assert "--kind applies only with --cortex" in capsys.readouterr().out


def test_kind_with_the_catalogue_listing_is_refused(cortex, capsys):
    rc, out = _run(capsys, kind="skill")
    assert rc == 1 and "--kind" in out["error"]
