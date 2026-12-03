"""What a transaction read and produced, for source prompts and the POSTFLIGHT check (goal 26056aa1, David 2026-12-03)."""

from __future__ import annotations

import sqlite3

import pytest

from empirica.core import source_prompt as sp


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/work/acme/report.md", True),
        ("/work/acme/deliverables/brief.pdf", True),
        ("/work/acme/site/index.html", True),
        ("/work/acme/tests/fixtures/sample.md", False),  # a test fixture
        ("/work/acme/.empirica/notes.md", False),  # tooling
        ("/tmp/claude-1001/x/scratchpad/draft.md", False),  # scratch
        ("/work/acme/main.py", False),  # code
        ("/work/acme/notes.md.bak", False),  # not the last extension
    ],
)
def test_what_counts_as_a_produced_document(path, expected):
    assert sp.is_deliverable_document(path) is expected


def test_only_a_write_that_creates_counts():
    assert sp.produced_from_tool("Write", {"file_path": "/w/a/report.md"}, {"type": "create"}) == "/w/a/report.md"
    assert sp.produced_from_tool("Write", {"file_path": "/w/a/report.md"}, {"type": "update"}) is None


def test_an_artifact_publish_and_a_claude_doc_create_count_by_their_link():
    link = "https://claude.ai/code/artifact/0b3c-11"
    assert sp.produced_from_tool("Artifact", {"file_path": "/x/p.html"}, f"Published: {link}.") == link
    assert sp.produced_from_tool("Artifact", {"action": "read", "url": link}, link) is None
    assert sp.produced_from_tool("Artifact", {"action": "publish", "asset": True}, link) is None
    doc = "mcp__claude_ai_Claude_Docs__batch"
    assert (
        sp.produced_from_tool(doc, {"container": {"kind": "project", "create": {"name": "Plan"}}}, {"link": link})
        == link
    )
    assert sp.produced_from_tool(doc, {"container": {"kind": "project", "id": "p1"}}, {"link": link}) is None


def test_reads_are_recorded_newest_first_without_queries(tmp_path):
    sp.record("s1", "read", "/w/a/spec.md")
    sp.record("s1", "read", "search:pricing")
    sp.record("s1", "read", "https://example.com/post")
    sp.record("s1", "read", "/w/a/spec.md")
    assert sp.recent_reads("s1", 0.0) == ["/w/a/spec.md", "https://example.com/post"]


def test_unregistered_produced_documents_are_listed_until_a_source_names_them():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT)")
    sp.record("s2", "produced", "/w/a/report.md")
    sp.record("s2", "produced", "https://claude.ai/code/artifact/9")
    assert sp.unregistered_produced(conn, "s2", 0.0) == ["/w/a/report.md", "https://claude.ai/code/artifact/9"]
    conn.execute("INSERT INTO epistemic_sources VALUES ('x', 'a/report.md', NULL)")
    assert sp.unregistered_produced(conn, "s2", 0.0) == ["https://claude.ai/code/artifact/9"]
    assert "--url 'https://claude.ai/code/artifact/9'" in sp.register_command("https://claude.ai/code/artifact/9")
    assert "--praxic" in sp.register_command("/w/a/report.md")


# --- POSTFLIGHT: produced documents are registered or exempted with a reason (David 2026-12-03) -----------------------


def _store():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT)")
    return conn


def test_postflight_refuses_while_a_produced_document_is_unregistered():
    from empirica.cli.command_handlers import _workflow_postflight as wp

    sp.record("s3", "produced", "/w/a/brief.pdf")
    refusal = wp.unregistered_sources_refusal(_store(), "s3", 0.0, exemptions=None)
    assert refusal and "/w/a/brief.pdf" in refusal["unregistered"] and "source-add" in refusal["message"]


def test_postflight_accepts_a_reason_for_each_document_it_did_not_register():
    from empirica.cli.command_handlers import _workflow_postflight as wp

    sp.record("s4", "produced", "/w/a/brief.pdf")
    ok = wp.unregistered_sources_refusal(
        _store(), "s4", 0.0, exemptions=[{"ref": "/w/a/brief.pdf", "reason": "a draft"}]
    )
    assert ok is None
    reasonless = wp.unregistered_sources_refusal(_store(), "s4", 0.0, exemptions=[{"ref": "/w/a/brief.pdf"}])
    assert reasonless is not None  # an exemption needs its one-line reason


def test_postflight_accepts_the_source_exemptions_key():
    from empirica.cli.command_handlers import _workflow_postflight as wp

    assert "source_exemptions" in wp.POSTFLIGHT_TOP_LEVEL_KEYS


def test_setup_registers_the_source_prompt_hook():
    """Hooks are registered by setup_claude_code's own code, not read from the template: the hook must be wired there
    or it never runs (found when deploying 1.17.21)."""
    from empirica.cli.command_handlers import setup_claude_code as scc

    settings: dict = {}
    from pathlib import Path

    scc._register_all_hooks(settings, Path("/plugin"), "python3", "json")
    commands = [h["command"] for e in settings["hooks"]["PostToolUse"] for h in e["hooks"]]
    entry = next(
        e for e in settings["hooks"]["PostToolUse"] if any("source-prompt.py" in h["command"] for h in e["hooks"])
    )
    assert any("source-prompt.py" in c for c in commands) and "Artifact" in entry["matcher"]
