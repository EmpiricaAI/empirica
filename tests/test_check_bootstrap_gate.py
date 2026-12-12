"""CHECK's bootstrap gate re-grounds exactly when it should (goal c69effce: 14 of 14 sampled mutants survived)."""

from __future__ import annotations

import json

import pytest

from empirica.cli.command_handlers import _workflow_check as wc


@pytest.fixture
def gate(monkeypatch):
    calls: list[str] = []
    state = {"has_bootstrap": True}
    monkeypatch.setattr(wc, "_check_bootstrap_status", lambda sid: dict(state))
    monkeypatch.setattr(wc, "_auto_bootstrap", lambda sid: calls.append(sid) or {"ok": True, "project_id": "p"})

    def run(vectors, has_bootstrap=True):
        state["has_bootstrap"] = has_bootstrap
        calls.clear()
        status, result = wc._check_bootstrap_gate("S", vectors)
        return bool(calls), status, result

    return run


@pytest.mark.parametrize(
    "context, uncertainty, regrounds",
    [
        (0.7, 0.3, False),
        (0.5, 0.3, False),  # the boundary: below 0.5 only
        (0.49, 0.3, True),
        (0.7, 0.6, False),  # the boundary: above 0.6 only
        (0.7, 0.61, True),
    ],
)
def test_it_regrounds_on_low_context_or_high_uncertainty(gate, context, uncertainty, regrounds):
    ran, _status, result = gate({"context": context, "uncertainty": uncertainty})
    assert ran is regrounds and (result is not None) is regrounds


def test_it_always_regrounds_without_a_bootstrap(gate):
    ran, status, result = gate({"context": 0.9, "uncertainty": 0.1}, has_bootstrap=False)
    assert ran and result == {"ok": True, "project_id": "p"} and status == {"has_bootstrap": False}


def test_vectors_as_json_text_and_wrapped_are_read(gate):
    assert gate(json.dumps({"context": 0.4, "uncertainty": 0.2}))[0] is True
    assert gate({"vectors": {"context": 0.4, "uncertainty": 0.2}})[0] is True
    assert gate({"vectors": {"context": 0.8, "uncertainty": 0.2}})[0] is False


def test_missing_vectors_use_the_safe_defaults(gate):
    assert gate({})[0] is False  # context 0.7 and uncertainty 0.3 by default: no re-ground


def test_a_failed_bootstrap_says_check_proceeds_hollow(monkeypatch, capsys):
    monkeypatch.setattr(wc, "_check_bootstrap_status", lambda sid: {"has_bootstrap": False})
    monkeypatch.setattr(wc, "_auto_bootstrap", lambda sid: {"ok": False, "error": "no project"})
    _status, result = wc._check_bootstrap_gate("S", {})
    err = capsys.readouterr().err
    assert result == {"ok": False, "error": "no project"} and "Bootstrap failed: no project" in err and "hollow" in err
