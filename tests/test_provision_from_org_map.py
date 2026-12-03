"""provision-practice --from-org-map: a member's practices from their org map on Cortex (goal cd6a742d).

GET /v1/orgs/me/map gives a member their own functions and the org's shared practices (schema 0.2.0, vendored). Each
practice's template sets type, domain and suggested skills; its harness comes from the practice, else its function, else
the org. Predicted practices and functions whose seat for this member is cloud are skipped and reported.
"""

from __future__ import annotations

import argparse
import json

import pytest

from empirica.cli.command_handlers import provision_practice_commands as pp

ME = "user_francisco"
ORG_MAP = {
    "schema_version": "0.2.0",
    "org": {"kind": "team", "default_harness": "claude-code"},
    "functions": [
        {
            "name": "consulting",
            "harness": "both",
            "members": [{"user_id": ME}],
            "practices": [
                {"name": "empirica-consult", "template": "engagement", "status": "created"},
                {"name": "acme-research", "template": "research", "harness": "ecodex"},
                {"name": "maybe-later", "template": "writer", "status": "predicted"},
            ],
        },
        {
            "name": "ops",
            "members": [{"user_id": ME, "seat_mode": "cloud"}],
            "practices": [{"name": "ops-desk", "template": "operations"}],
        },
    ],
    "shared_practices": [
        {"name": "empirica-portal", "template": "builder", "repository": "https://git.example/portal.git"},
        {"name": "empirica-consult", "template": "engagement"},
    ],
}


def test_the_vendored_schema_accepts_the_sample_map():
    assert pp._org_map_problems(ORG_MAP) == []


def test_practices_are_translated_with_template_harness_and_skips():
    chosen, skipped = pp._org_map_practices(ORG_MAP, ME)
    by_name = {p["name"]: p for p in chosen}
    assert list(by_name) == ["empirica-consult", "acme-research", "empirica-portal"]  # once each, functions first
    assert by_name["empirica-consult"]["harness"] == "both"  # from its function
    assert by_name["acme-research"]["harness"] == "ecodex"  # the practice's own wins
    assert by_name["empirica-portal"]["harness"] == "claude-code"  # the org default
    assert by_name["empirica-portal"]["repository"] == "https://git.example/portal.git"
    research = by_name["acme-research"]
    assert research["type"] and research["domain"]  # from the template catalog
    assert {s["name"] for s in skipped} == {"maybe-later", "ops-desk"}


def _args(**extra):
    base = {
        "name": None,
        "from_protocol": None,
        "from_org_map": True,
        "only": None,
        "output": "json",
        "dry_run": True,
        "base_path": None,
        "cockpit_profile": None,
    }
    return argparse.Namespace(**{**base, **extra})


def test_provisioning_runs_each_chosen_practice_and_reports_the_skipped(capsys, monkeypatch):
    monkeypatch.setattr(pp, "_registered_practice_dir", lambda name: None)
    monkeypatch.setattr(pp, "_clone_step", lambda practice, path, dry_run: None)
    seen = []

    def provision(practice_args):
        seen.append((practice_args.name, practice_args.type, practice_args.launch))
        print(json.dumps({"ok": True}))
        return 0

    code = pp._provision_from_org_map(_args(), provision=provision, fetch=lambda args: (ORG_MAP, ME, None))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] is True
    assert [n for n, _, _ in seen] == ["empirica-consult", "acme-research", "empirica-portal"]
    assert {s["name"] for s in out["skipped"]} == {"maybe-later", "ops-desk"}


@pytest.mark.parametrize(
    "fetched, message",
    [
        ((None, None, "your org has no map on Cortex yet; nothing to provision"), "no map"),
        ((None, None, "no Cortex sign-in on this machine: `empirica auth login` first"), "sign-in"),
    ],
)
def test_a_missing_map_or_sign_in_provisions_nothing(capsys, fetched, message):
    called = []
    code = pp._provision_from_org_map(_args(), provision=called.append, fetch=lambda args: fetched)
    assert code == 1 and not called and message in capsys.readouterr().out


def test_only_names_must_be_in_the_map(capsys):
    code = pp._provision_from_org_map(
        _args(only=["nope"]), provision=lambda a: 0, fetch=lambda args: (ORG_MAP, ME, None)
    )
    assert code == 1 and "does not give you: nope" in capsys.readouterr().out


def test_fetch_refuses_a_map_that_does_not_match_the_schema(monkeypatch):
    from empirica.cli.command_handlers import projects_commands

    monkeypatch.setattr(projects_commands, "_resolve_cortex_config", lambda args, org_id=None: ("https://c", "tok"))

    def http(method, url, bearer):
        if url.endswith("/v1/users/me"):
            return 200, {"user_id": ME}
        return 200, {"schema_version": "0.2.0", "org": {"kind": "galaxy"}}

    org_map, _user_id, error = pp._fetch_org_map(argparse.Namespace(org=None), http=http)
    assert org_map is None and "does not match the schema" in (error or "")


def test_fetch_returns_the_map_and_the_members_id(monkeypatch):
    from empirica.cli.command_handlers import projects_commands

    monkeypatch.setattr(projects_commands, "_resolve_cortex_config", lambda args, org_id=None: ("https://c/", "tok"))
    calls = []

    def http(method, url, bearer):
        calls.append(url)
        return (200, {"user_id": ME}) if url.endswith("/v1/users/me") else (200, ORG_MAP)

    assert pp._fetch_org_map(argparse.Namespace(org=None), http=http) == (ORG_MAP, ME, None)
    assert calls == ["https://c/v1/users/me", "https://c/v1/orgs/me/map"]


def test_a_function_the_member_is_not_in_is_not_provisioned():
    """An admin's map holds every function (1.17.21 sweep): only the member's own functions provision, the rest is skipped
    with the reason, and a practice that is also shared still provisions from the shared list."""
    admin_map = {
        **ORG_MAP,
        "functions": [
            *ORG_MAP["functions"],
            {
                "name": "finance",
                "members": [{"user_id": "user_other"}],
                "practices": [{"name": "ledger", "template": "operations"}, {"name": "empirica-portal"}],
            },
        ],
    }
    chosen, skipped = pp._org_map_practices(admin_map, ME)
    names = [p["name"] for p in chosen]
    assert "ledger" not in names and "empirica-portal" in names
    assert any(s["name"] == "ledger" and "finance" in s["reason"] for s in skipped)


def test_nothing_to_provision_still_lists_what_was_skipped(capsys):
    only_predicted = {
        "schema_version": "0.2.0",
        "org": {"kind": "team"},
        "functions": [
            {"name": "f", "members": [{"user_id": ME}], "practices": [{"name": "later", "status": "predicted"}]}
        ],
    }
    code = pp._provision_from_org_map(
        _args(output="human"), provision=lambda a: 0, fetch=lambda args: (only_predicted, ME, None)
    )
    out = capsys.readouterr().out
    assert code == 0 and "later" in out and "predicted" in out


def test_from_protocol_and_from_org_map_together_are_refused(capsys):
    code = pp.handle_provision_practice_command(_args(from_protocol="p.yaml"))
    assert code == 1 and "one of NAME, --from-protocol or --from-org-map" in capsys.readouterr().out
