"""GH #406: retrieval must say which corpus it came from.

#388 was the loud scope failure — retrieval returned empty, so once you looked,
you saw it. This is the quiet one: a full, well-formed block from the WRONG
project is indistinguishable from a correct one. `retrieved_from` makes the
scope a comparable fact instead of an assumption.
"""

from __future__ import annotations

from unittest.mock import patch

from empirica.core.qdrant import pattern_retrieval as pr


def _patterns(project_id="proj-123"):
    with (
        patch.object(pr, "_retrieval_available", return_value=True, create=True),
        patch.object(pr, "search_lessons_for_task", return_value=[], create=True),
        patch.object(pr, "search_dead_ends", return_value=[], create=True),
        patch.object(pr, "search_mistakes", return_value=[], create=True),
        patch.object(pr, "search_findings", return_value=[], create=True),
    ):
        return pr.retrieve_task_patterns(project_id, "some task", apply_budget=False)


def test_result_carries_the_project_it_was_scoped_to():
    result = _patterns("proj-123")  # it used to skip when this was None, and with it the only check of the label
    assert result["retrieved_from"]["project_id"] == "proj-123"
