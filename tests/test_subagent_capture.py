"""Subagent threads: the practitioner manages the graph (goal 3e1112c0, David 2026-12-11). The SubagentStop hook registers
the transcript as a source instead of writing findings; `subagents: {capture: off | listed | held}` sets the rigour."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from empirica.cli.command_handlers import _workflow_postflight as wp
from empirica.core import source_prompt as sp


@pytest.mark.parametrize("text, mode", [("", "listed"), ("subagents: {capture: held}", "held"),
                                        ("subagents: {capture: OFF}", "off"), ("subagents: {capture: off}", "off"),
                                        ("subagents: {capture: maybe}", "listed")])  # fmt: skip
def test_the_setting_reads_with_listed_as_default(tmp_path, text, mode):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text(text)
    assert sp.subagent_capture(tmp_path) == mode


def test_untriaged_transcripts_are_this_sessions_whenever_registered():
    """Scoped to the session (1.18.6 sweep): another session's never blocks this one; an older untriaged one stays."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_type TEXT, last_reviewed_at REAL, archived INTEGER,"
        " discovered_at REAL, session_id TEXT)"
    )
    rows = [
        ("s-mine", "t1", "subagent_transcript", None, 0, 200.0, "S1"),
        ("s-mine-old", "t3", "subagent_transcript", None, 0, 50.0, "S1"),
        ("s-mine-reviewed", "t2", "subagent_transcript", 250.0, 0, 200.0, "S1"),
        ("s-other-session", "t5", "subagent_transcript", None, 0, 200.0, "S2"),
        ("s-doc", "t4", "document", None, 0, 200.0, "S1"),
    ]
    conn.executemany("INSERT INTO epistemic_sources VALUES (?,?,?,?,?,?,?)", rows)
    assert [i for i, _ in sp.untriaged_subagent_transcripts(conn, "S1")] == ["s-mine-old", "s-mine"]


def test_postflight_reads_the_setting_through_the_connection(tmp_path, monkeypatch):
    """The composition the helper tests missed: passing the database object made held and off fall back to listed."""
    root = tmp_path / "p"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    (root / ".empirica" / "project.yaml").write_text("subagents: {capture: held}")
    db_path = root / ".empirica" / "sessions" / "sessions.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_type TEXT, last_reviewed_at REAL, archived INTEGER,"
        " discovered_at REAL, session_id TEXT)"
    )
    conn.execute("INSERT INTO epistemic_sources VALUES ('s1abcdefgh','t','subagent_transcript',NULL,0,1.0,'S1')")
    conn.commit()

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(db_path)

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    mode, found = wp._subagent_transcripts("S1")
    assert mode == "held" and [i for i, _ in found] == ["s1abcdefgh"]


def test_held_refuses_until_triaged_or_exempted():
    found = [("abcdef1234", "Subagent transcript: reviewer")]
    assert wp.subagent_triage_refusal(found, None)
    assert wp.subagent_triage_refusal(found, [{"ref": "abcdef12", "reason": "read; nothing new"}]) is None
    assert wp.subagent_triage_refusal(found, [{"ref": "abcdef12", "reason": " "}])  # a reason is required
    assert wp.subagent_triage_refusal([], None) is None


def test_the_hook_no_longer_writes_findings():
    src = (
        Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/subagent-stop.py"
    ).read_text()
    main = src[src.index("def main():") :]
    assert "rollup_to_parent(" not in main and "_register_transcript(" in main


def test_held_refuses_through_postflight_without_crashing(monkeypatch, capsys):
    """1.18.6 second pass: the refusal path read refusal['uncited'], which the triage refusal lacks; held crashed."""
    import json
    from types import SimpleNamespace

    monkeypatch.setattr(wp, "_produced_documents_check", lambda sid, args: None)
    monkeypatch.setattr(wp, "_held_citations_check", lambda sid, args: None)
    monkeypatch.setattr(wp, "_subagent_transcripts", lambda sid: ("held", [("abcdef1234", "Subagent transcript: r")]))
    assert wp._refuse_on_sources("S1", SimpleNamespace(source_exemptions=None), "json") == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["untriaged_subagent_transcripts"][0]["id"] == "abcdef1234"
