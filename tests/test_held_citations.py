"""Held citations (goal 26056aa1, David 2026-12-06): a per-practice setting, off by default.

When a practice sets `sources: {citations: held}` in .empirica/project.yaml, POSTFLIGHT refuses until each
search-tagged artifact logged in the transaction links a source (a sourced_from edge) or is exempted with a reason.
Measured before: 0 of 17 search-tagged findings cited a source after a prompt alone; 5 of 233 the month before.
"""

from __future__ import annotations

import sqlite3

from empirica.core import source_prompt as sp


def _store():
    c = sqlite3.connect(":memory:")
    c.execute(
        "CREATE TABLE project_findings (id TEXT, finding TEXT, session_id TEXT, created_timestamp REAL, epistemic_source TEXT)"
    )
    c.execute(
        "CREATE TABLE decisions (id TEXT, choice TEXT, session_id TEXT, created_timestamp REAL, epistemic_source TEXT)"
    )
    c.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT)")
    return c


def test_off_by_default(tmp_path):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("project_id: p\n")
    assert sp.citations_held(tmp_path) is False
    (tmp_path / ".empirica" / "project.yaml").write_text("project_id: p\nsources:\n  citations: held\n")
    assert sp.citations_held(tmp_path) is True


def test_uncited_search_artifacts_in_the_window():
    c = _store()
    c.execute("INSERT INTO project_findings VALUES ('f1', 'found by search', 's', 100, 'search')")
    c.execute("INSERT INTO project_findings VALUES ('f2', 'cited one', 's', 100, 'search')")
    c.execute("INSERT INTO project_findings VALUES ('f3', 'intuition', 's', 100, 'intuition')")
    c.execute("INSERT INTO project_findings VALUES ('f4', 'before the window', 's', 10, 'search')")
    c.execute("INSERT INTO project_findings VALUES ('f5', 'another session', 'x', 100, 'search')")
    c.execute("INSERT INTO decisions VALUES ('d1', 'chose by mixed', 's', 100, 'mixed')")
    c.execute("INSERT INTO artifact_edges VALUES ('f2', 'src', 'sourced_from')")
    got = {(t, i) for t, i, _text in sp.uncited_search_artifacts(c, "s", 50)}
    assert got == {("finding", "f1"), ("decision", "d1")}


def test_a_table_missing_the_column_is_skipped_not_fatal():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE project_findings (id TEXT, finding TEXT, session_id TEXT, created_timestamp REAL)")
    c.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT)")
    assert sp.uncited_search_artifacts(c, "s", 0) == []


def test_postflight_refuses_until_cited_or_exempted():
    from empirica.cli.command_handlers._workflow_postflight import uncited_artifacts_refusal

    c = _store()
    c.execute("INSERT INTO project_findings VALUES ('f1aaaaaa-0000', 'found by search', 's', 100, 'search')")
    refusal = uncited_artifacts_refusal(c, "s", 50, None)
    assert refusal and refusal["uncited"] == ["f1aaaaaa-0000"] and "sourced_from" in refusal["message"]
    assert uncited_artifacts_refusal(c, "s", 50, [{"ref": "f1aaaaaa", "reason": "came from a conversation"}]) is None
    assert (
        uncited_artifacts_refusal(c, "s", 50, [{"ref": "f1aaaaaa", "reason": ""}]) is not None
    )  # a reason is required
