"""Compaction resumes from what the AI needs (goal 7882d4a3): a readable last task, and the workload's top items in place of
the low-weight focus list when the workload can be read."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_HOOK = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/post-compact.py"


def _hook():
    spec = importlib.util.spec_from_file_location("post_compact_resume", _HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_task_notification_reads_as_its_summary_and_title():
    raw = (
        '<task-notification><task-id>bdbn19nn5</task-id><summary>Monitor event: "Cortex orchestration log tail"</summary>'
        '<event>{"ts": "x", "proposal_title": "A pattern class for eat-the-broccoli", "status": "accepted"'
    )
    out = _hook()._readable_last_task(raw)
    assert "<task" not in out and "Cortex orchestration log tail" in out and "A pattern class" in out


def test_an_ordinary_last_task_is_unchanged():
    assert _hook()._readable_last_task("Fix the parser") == "Fix the parser"


def test_without_a_project_the_focus_list_stays():
    assert _hook()._focus_or_workload({"session_context": {}}, "FOCUS") == "FOCUS"


def test_the_workload_is_added_to_the_focus_never_in_place_of_it(monkeypatch):
    """2e066f36a replaced the focus (and the bootstrap breadcrumbs appended to it) with the workload; David caught it."""
    import sys
    import types

    hook = _hook()
    fake_workload = types.SimpleNamespace(
        rank=lambda items: items,
        top_actionable=lambda ranked, **_: [
            {"action": "do_now", "kind": "goal", "id": "g1234567", "title": "t", "reasons": ["due"]}
        ],
    )
    fake_items = types.SimpleNamespace(collect=lambda *a, **k: [])

    class _DB:
        conn = None

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, "empirica.core.workload", fake_workload)
    monkeypatch.setitem(sys.modules, "empirica.data.workload_items", fake_items)
    monkeypatch.setitem(sys.modules, "empirica.data.session_database", types.SimpleNamespace(SessionDatabase=_DB))
    out = hook._focus_or_workload({"session_context": {"project_id": "p"}}, "FOCUS AND BREADCRUMBS")
    assert out.index("WORKLOAD") < out.index("FOCUS AND BREADCRUMBS")


def test_a_cut_off_notification_still_reads_and_escaped_titles_survive():
    raw = "<task-notification><task-id>x</task-id><summary>Monitor event: a long summary cut by the cap"
    assert _hook()._readable_last_task(raw) == "Monitor event: a long summary cut by the cap"
    raw2 = '<task-notification><summary>S</summary><event>{"proposal_title": "Fix the \\"x\\" bug", "status": 1}'
    assert 'Fix the "x" bug' in _hook()._readable_last_task(raw2)
