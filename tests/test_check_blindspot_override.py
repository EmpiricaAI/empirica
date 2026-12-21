"""CHECK's critical-blindspot override (R5 test review: no test reached it, because empirica_prediction is not
installed here, so its ImportError branch always ran, and the handler tests stub the function)."""

from __future__ import annotations

import sys
import types

import pytest

from empirica.cli.command_handlers import _workflow_check as wc


def _install_predictor(monkeypatch, critical: int, predictions: int = 1):
    report = types.SimpleNamespace(
        predictions=[types.SimpleNamespace(severity="critical", description="d", suggested_action="a", confidence=0.9)]
        * predictions,
        critical_count=critical,
        high_count=0,
        uncertainty_adjustment=0.1,
        missing_layers=[],
    )

    class Predictor:
        def __init__(self, project_id):
            self.project_id = project_id

        def predict(self, **k):
            return report

        def close(self):
            pass

    names = ("empirica_prediction", "empirica_prediction.blindspots", "empirica_prediction.blindspots.predictor")
    for name in names:
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    setattr(sys.modules["empirica_prediction.blindspots.predictor"], "BlindspotPredictor", Predictor)  # noqa: B010


@pytest.mark.parametrize("critical, expected", [(1, "investigate"), (0, "proceed")])
def test_a_critical_blindspot_turns_proceed_into_investigate(monkeypatch, critical, expected):
    _install_predictor(monkeypatch, critical)
    result: dict = {}
    decision = wc._check_run_blindspot_scan(result, "proceed", "s", {"project_id": "P"}, {})
    assert decision == expected
    assert ("override" in result["blindspots"]) is (critical > 0)


def test_investigate_stays_investigate(monkeypatch):
    _install_predictor(monkeypatch, 2)
    assert wc._check_run_blindspot_scan({}, "investigate", "s", {"project_id": "P"}, {}) == "investigate"
