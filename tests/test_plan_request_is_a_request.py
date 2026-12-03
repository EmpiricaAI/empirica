"""A prompt is planned work when it asks for planning, not when it uses Empirica's vocabulary (goal b55139fd).

David, 2026-11-21: "I still don't see the trivial tasks not requiring a transaction, in other practices". In discipline mode
a plan-shaped prompt gets no out-of-loop budget, and the classifier marked a prompt plan-shaped when it contained
transaction, preflight, artifact or epistemic: words every prompt in an Empirica practice uses. Over 14 days of typed prompts
on one machine, 29% were marked, 19% only because of those words. That message itself was marked, for "transaction".
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_HOOK = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/context-shift-tracker.py"
_spec = importlib.util.spec_from_file_location("_t_context_shift_tracker", _HOOK)
tracker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tracker)


@pytest.mark.parametrize(
    "prompt",
    [
        "Sentinel fix is important, I still don't see the trivial tasks not requiring a transaction, in other practices",
        "log the epistemic artifacts from this session",
        "is preflight slow today?",
        "close the transaction and commit",
        "fix the typo in the README",
        "this is a complex one, but just rename the flag",
        # ecodex: file names are excluded; other mentions still fire (the safe side, goal 5d950388)
        "read docs/spec.md",
        "rename plan.md",
    ],
)
def test_framework_vocabulary_is_not_a_plan_request(prompt):
    assert not tracker._PLAN_REQUEST.search(prompt)


@pytest.mark.parametrize(
    "prompt",
    [
        "plan the next three transactions",
        "implement the visibility redesign",
        "write a spec for the listener",
        "break this down into steps",
        "how should I approach the migration?",
        "decompose this into tasks",
        "this is multi-step work",
        "please plan this out",
        "check the inbox and implement the fix",
        "can you write a plan for the release",
    ],
)
def test_requests_for_planned_work_still_are(prompt):
    assert tracker._PLAN_REQUEST.search(prompt)


def test_the_nudge_list_still_suggests_structured_planning_for_framework_words():
    assert tracker._COMPLEX_WORK.search("open a transaction for this")


@pytest.mark.parametrize(
    "prompt",
    [
        "Let's go on the next goals then",  # goal 5d950388: requests to carry out work, measured on real prompts
        "go ahead and ship it",
        "ok, refactor the listener",
        "continue with the work",
        "Now migrate the profiles to the new layout.",
        "work on the cockpit bar next",
        "yes, release it",
    ],
)
def test_requests_to_carry_out_work_are_planned(prompt):
    assert tracker._PLAN_REQUEST.search(prompt)


@pytest.mark.parametrize(
    "prompt",
    [
        "fix the typo in the README",  # small tasks keep the budget: their leading verbs are not in the request list
        "add a comment there",
        "update the date in the header",
        "where are we at?",
        "arm the monitor",
        "the build is green",  # 'build' as a noun, not at the start of a request
    ],
)
def test_small_tasks_and_questions_are_not(prompt):
    assert not tracker._PLAN_REQUEST.search(prompt)


@pytest.mark.parametrize("blank", ["\n", "\n  ", "\r\n", " \n\t"])
def test_a_long_blank_run_is_scanned_in_linear_time(blank):
    """1.17.21 sweep: `[.!?\\n]\\s*` let each newline start a scan across the whole blank run (16,000 newlines took 30 s,
    the hook's timeout). The match must stay fast, and a request after blank lines still fires."""
    import time

    prompt = "notes" + blank * 16000 + "x"
    start = time.perf_counter()
    assert tracker._PLAN_REQUEST.search(prompt) is None
    assert time.perf_counter() - start < 0.5
    assert tracker._PLAN_REQUEST.search("notes" + blank * 50 + "build the importer")


@pytest.mark.parametrize("prompt", ["Done. build it", "please build the importer", "ok. then build it"])
def test_unicode_spaces_after_a_boundary_still_count(prompt):
    """Sweep 2: the linear-time boundary took only space, tab and CR, so NBSP and U+2028 after it were missed."""
    assert tracker._PLAN_REQUEST.search(prompt)
