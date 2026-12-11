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


def test_untriaged_transcripts_since_the_transaction_started():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_type TEXT, last_reviewed_at REAL, archived INTEGER, discovered_at REAL)"
    )
    conn.executemany("INSERT INTO epistemic_sources VALUES (?,?,?,?,?,?)", [
        ("s-new-untriaged", "t1", "subagent_transcript", None, 0, 200.0),
        ("s-new-reviewed", "t2", "subagent_transcript", 250.0, 0, 200.0),
        ("s-old", "t3", "subagent_transcript", None, 0, 50.0),
        ("s-doc", "t4", "document", None, 0, 200.0),
    ])  # fmt: skip
    assert [i for i, _ in sp.untriaged_subagent_transcripts(conn, 100.0)] == ["s-new-untriaged"]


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
