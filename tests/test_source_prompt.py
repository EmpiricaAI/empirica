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
        ("/work/acme/app/templates/index.html", False),  # a code template, not a deliverable (sweep C3)
        ("/work/acme/notes.md.bak", False),  # not the last extension
        ("/work/acme/build.cmd", False),  # ends in "md" without the dot (mutation check, goal bcfa8412)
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
    assert "--url https://claude.ai/code/artifact/9" in sp.register_command("https://claude.ai/code/artifact/9")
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


# --- 1.17.22 sweep C: near misses beside the positive cases ----------------------------------------------------------


def test_registered_matches_a_whole_path_tail_not_a_suffix_or_a_wildcard():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('x', '/other/data/report.md', NULL)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('y', '/p/myXnotes/plan.md', NULL)")
    assert sp.registered(conn, "/w/a/report.md") is False  # 'data/' ends in 'a/' (C1)
    assert sp.registered(conn, "/w/my_notes/plan.md") is False  # '_' is a LIKE wildcard (C1)
    assert sp.registered(conn, "/q/data/report.md") is True  # the same last two parts


def test_record_keeps_produced_entries_when_it_trims(monkeypatch):
    monkeypatch.setattr(sp, "_MAX_ENTRIES", 5)
    sp.record("s9", "produced", "/w/a/deliverable.md")
    for n in range(30):
        sp.record("s9", "read", f"/w/a/r{n}.md")
    assert [e["ref"] for e in sp.entries("s9", 0.0, "produced")] == ["/w/a/deliverable.md"]
    assert len(sp.entries("s9", 0.0, "read")) <= 10


def test_the_register_command_is_valid_shell_for_any_name():
    import shlex

    cmd = sp.register_command("/w/David's notes.md")
    assert shlex.split(cmd)[3] == "/w/David's notes.md"


def test_a_claude_doc_counts_only_when_the_container_creates_one():
    doc = "mcp__claude_ai_Claude_Docs__batch"
    link = "https://claude.ai/artifact/abc"
    assert sp.produced_from_tool(doc, {"container": {"kind": "project", "id": "recreate-q3"}}, {"link": link}) is None
    assert sp.produced_from_tool("mcp__claude_ai_Claude_Docs__create", {"title": "Plan"}, {"link": link}) == link


def test_a_document_at_the_repository_root_counts_as_registered(tmp_path, monkeypatch):
    """Second sweep pass #4: source-add --path README.md stores 'README.md'; the produced ref is absolute."""
    from empirica.core.sources import canonical_path

    monkeypatch.setattr(canonical_path, "project_root", lambda explicit=None: tmp_path)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('r', 'README.md', 'README.md')")
    assert sp.registered(conn, str(tmp_path / "README.md")) is True
    assert sp.registered(conn, str(tmp_path / "docs" / "README.md")) is False


def test_parallel_records_lose_nothing_across_a_trim(monkeypatch, tmp_path):
    """Second sweep pass #5: an append between the trim's read and its swap was lost."""
    import subprocess
    import sys
    import textwrap

    script = textwrap.dedent(
        """
        import sys
        from empirica.core import source_prompt as sp
        sp._MAX_ENTRIES = 20
        for n in range(40):
            sp.record("par", "read", f"/w/{sys.argv[1]}/{n}.md")
        sp.record("par", "produced", f"/w/{sys.argv[1]}/out.md")
        """
    )
    env = {**__import__("os").environ, "HOME": str(tmp_path / "home")}
    procs = [subprocess.Popen([sys.executable, "-c", script, str(k)], env=env) for k in range(6)]
    assert all(p.wait(timeout=60) == 0 for p in procs)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    produced = {e["ref"] for e in sp.entries("par", 0.0, "produced")}
    assert produced == {f"/w/{k}/out.md" for k in range(6)}


def test_the_artifact_link_wins_over_the_gallery_link():
    text = "See your gallery at https://claude.ai/code/artifacts. Published: https://claude.ai/code/artifact/abc123."
    assert sp.claude_link(text) == "https://claude.ai/code/artifact/abc123"


def test_an_artifact_path_inside_a_query_string_is_not_the_link():
    text = "https://claude.ai/login?next=/artifact/abc then https://claude.ai/code/artifact/real"
    assert sp.claude_link(text) == "https://claude.ai/code/artifact/real"


def test_the_repo_relative_root_comes_from_the_database(tmp_path):
    """1.18.1: the root is the practice whose database is being checked, not whatever the instance resolves to."""
    (tmp_path / ".empirica" / "sessions").mkdir(parents=True)
    conn = sqlite3.connect(str(tmp_path / ".empirica" / "sessions" / "sessions.db"))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('r', 'README.md', 'README.md')")
    assert sp._db_practice_root(conn) == tmp_path
    assert sp.registered(conn, str(tmp_path / "README.md")) is True
    assert sp.registered(conn, "/some/other/practice/README.md") is False
