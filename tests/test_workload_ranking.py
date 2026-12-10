"""The workload ranking against its shared fixture (goal 6d62b917). Cortex runs the same cases against its vendored copy."""

from __future__ import annotations

import ast
import json
from datetime import datetime
from pathlib import Path

import pytest

from empirica.core import workload

_CASES = json.loads((Path(__file__).parent / "fixtures" / "workload_cases.json").read_text())


@pytest.mark.parametrize("case", _CASES["cases"], ids=lambda c: c["name"])
def test_each_case_ranks_and_acts_as_agreed(case):
    ranked = workload.rank(case["items"], now=datetime.fromisoformat(case["now"]))
    assert [r["id"] for r in ranked] == case["expected_order"]
    assert {r["id"]: r["action"] for r in ranked} == case["expected_actions"]
    assert all(r["reasons"] and r["ranking_version"] == _CASES["ranking_version"] for r in ranked)


def test_the_fixture_and_the_module_agree_on_the_version():
    assert _CASES["ranking_version"] == workload.RANKING_VERSION


def test_the_module_is_vendorable_stdlib_only_and_does_no_io():
    tree = ast.parse(Path(workload.__file__).read_text())
    imported = {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    assert imported <= {"__future__", "datetime"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
    }
    assert not names & {"open", "connect", "execute", "run", "urlopen"}


def test_input_is_not_mutated_and_bad_values_do_not_raise():
    items = [{"kind": "goal", "id": "x", "due_at": "not a date", "impact": "high", "created_at": None}]
    ranked = workload.rank(items, now=datetime.fromisoformat("2026-12-10T12:00:00+00:00"))
    assert "score" not in items[0] and ranked[0]["action"] == "later"


def test_top_actionable_puts_active_goals_before_old_questions():
    ranked = [
        {"id": "d", "action": "do_now", "kind": "goal"},
        {"id": "a1", "action": "ask", "kind": "unknown"},
        {"id": "a2", "action": "ask", "kind": "unknown"},
        {"id": "a3", "action": "ask", "kind": "unknown"},
        {"id": "g", "action": "later", "kind": "goal", "status": "in_progress"},
        {"id": "p", "action": "later", "kind": "goal", "status": "planned"},
    ]
    assert [r["id"] for r in workload.top_actionable(ranked)] == ["d", "g", "a1", "a2"]
