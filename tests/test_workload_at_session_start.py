"""The workload's top actionable items show at session start, after Due and without repeating it (goal 6d62b917)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_HOOK = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/session-init.py"


def _hook():
    spec = importlib.util.spec_from_file_location("session_init_workload", _HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_workload_lines_skip_what_due_lists_and_stop_at_five():
    ctx = {
        "due": [{"type": "goal", "id": "g-due-1234", "due_at": "2026-12-01", "text": "x"}],
        "workload": [{"kind": "goal", "id": "g-due-1234", "title": "dup", "action": "do_now", "reason": "due"}]
        + [
            {"kind": "unknown", "id": f"u{n}-abcdefg", "title": f"q{n}", "action": "ask", "reason": "old"}
            for n in range(7)
        ],
    }
    lines = _hook()._workload_lines(ctx)
    body = [line for line in lines if line.startswith("  - ")]
    assert len(body) == 5 and all("g-due-12" not in line for line in body)
    assert lines[0].startswith("**Workload**")


def test_no_workload_no_section():
    assert _hook()._workload_lines({"due": [], "workload": []}) == []


def test_with_a_workload_the_artifact_block_keeps_its_goal_section():
    ctx = {
        "due": [],
        "workload": [{"kind": "goal", "id": "g1234567", "title": "work", "action": "do_now", "reason": "due"}],
        "breadcrumbs": {"goals": [{"id": "g1234567", "objective": "work", "status": "in_progress"}],
                        "findings": [{"id": "f1234567", "finding": "a fact", "impact": 0.5}]},
    }  # fmt: skip
    text = _hook().format_context(ctx)
    assert (
        "**Workload**" in text and "**Goals:**" in text and "**Findings:**" in text
    )  # Goals carries what the workload does not
