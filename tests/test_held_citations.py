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


def test_a_link_to_nothing_does_not_count_and_a_short_exemption_is_ignored():
    from empirica.cli.command_handlers._workflow_postflight import uncited_artifacts_refusal

    c = _store()
    c.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT)")
    c.execute("INSERT INTO epistemic_sources VALUES ('real-src', NULL)")
    c.execute("INSERT INTO project_findings VALUES ('f-dangling-01', 'x', 's', 100, 'search')")
    c.execute("INSERT INTO project_findings VALUES ('f-linked-0001', 'y', 's', 100, 'search')")
    c.execute("INSERT INTO artifact_edges VALUES ('f-dangling-01', 'bogus', 'sourced_from')")
    c.execute("INSERT INTO artifact_edges VALUES ('f-linked-0001', 'real-src', 'sourced_from')")
    assert [i for _k, i, _t in sp.uncited_search_artifacts(c, "s", 50)] == ["f-dangling-01"]
    refusal = uncited_artifacts_refusal(c, "s", 50, [{"ref": "f", "reason": "too short to count"}])
    assert refusal and "f-dangling-01" in refusal["message"]  # the full id, usable in the edge command


def test_a_source_cited_by_prefix_counts_and_short_exemptions_are_named():
    from empirica.cli.command_handlers._workflow_postflight import uncited_artifacts_refusal

    c = _store()
    c.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT)")
    c.execute("INSERT INTO epistemic_sources VALUES ('abcd1234-full-source-id', NULL)")
    c.execute("INSERT INTO project_findings VALUES ('f-prefix-0001', 'x', 's', 100, 'search')")
    c.execute("INSERT INTO artifact_edges VALUES ('f-prefix-0001', 'abcd1234', 'sourced_from')")
    assert sp.uncited_search_artifacts(c, "s", 50) == []
    c.execute("INSERT INTO project_findings VALUES ('f-other-00001', 'y', 's', 100, 'search')")
    refusal = uncited_artifacts_refusal(c, "s", 50, [{"ref": "f-oth", "reason": "short"}])
    assert "at least 8 characters" in refusal["message"] and "f-oth" in refusal["message"]


def test_a_source_given_by_prefix_is_stored_as_its_full_id(tmp_path):
    """Final look: --source abcd1234 was stored as typed, which source-show and graph prune read as dangling."""
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sid = db.breadcrumbs.create_source(project_id="p", session_id=None, title="Spec", url="https://x.example/spec")
        db.breadcrumbs._attach_sources("artifact-1", [sid[:8]])
        row = db.conn.execute("SELECT to_id FROM artifact_edges WHERE from_id = 'artifact-1'").fetchone()
    finally:
        db.close()
    assert row[0] == sid
