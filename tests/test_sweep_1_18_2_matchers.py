"""1.18.2 sweep: every matcher the source work added, held against its near miss."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from empirica.core import bibliography as bib
from empirica.core import practice_pointer as pp
from empirica.core import source_importance as si
from empirica.core import web_sources as ws


def test_two_generic_address_words_do_not_suggest_a_page(monkeypatch):
    reads = {"https://stripe.com/docs/api": {"conversations": {"c"}, "reads": 1}}
    monkeypatch.setattr(ws, "practice_reads", lambda root, days=90: reads)
    assert ws.suggest_urls(["Anthropic API docs"], "/p")["Anthropic API docs"] == []


def test_platform_hosts_and_generic_path_words_do_not_name_a_page():
    assert "github" not in ws._names("https://someone.github.io/project/")
    assert "google" not in ws._names("https://docs.google.com/document/d/x")
    for word in ("library", "latest", "reference", "install", "document"):
        assert word not in ws._names(f"https://docs.example.org/{word}/thing")


def test_the_reference_pattern_does_not_fire_inside_other_hosts():
    assert ws._REFERENCE.search("https://www.iso.org/standard/1.html")
    assert not ws._REFERENCE.search("https://www.miso.org.au/about")
    assert ws._is_google_doc("https://docs.google.com/document/d/abc")  # docs.google.com is a file, not a reference


def test_claude_links_are_not_web_pages_in_any_spelling():
    for url in ("https://claude.ai/artifact/x", "https://claude.ai", "https://www.claude.ai/chat/1"):
        assert not ws._is_web(url)
    assert ws._is_web("https://claude.ai.example.com/x")


def _store(tmp_path):
    root = tmp_path / "p"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, "
                 "content_hash TEXT, discovered_at TEXT, source_metadata TEXT, archived INT DEFAULT 0)")  # fmt: skip
    return root, conn


def test_a_document_cites_an_address_only_where_it_ends(tmp_path):
    root, conn = _store(tmp_path)
    conn.executemany("INSERT INTO epistemic_sources (id, title, source_url) VALUES (?, ?, ?)", [
        ("home", "Mistral", "https://mistral.ai/"), ("rel", "X", "docs/x.md"), ("spaced", "Report", "/home/u/My Docs/report.pdf"),
    ])  # fmt: skip
    doc = tmp_path / "d.md"
    doc.write_text("See https://mistral.ai/news/other-page and olddocs/x.md and /home/u/My Docs/report.pdf.")
    assert [e["id"] for e in bib.for_document(conn, doc, root)] == ["spaced"]
    doc.write_text("See https://mistral.ai/ and docs/x.md")
    assert {e["id"] for e in bib.for_document(conn, doc, root)} == {"home", "rel"}
    entry = bib._entry(1, {"id": "spaced", "title": "Report", "source_url": "/home/u/My Docs/report.pdf"})
    assert entry["address"] == "/home/u/My Docs/report.pdf"


def _owner(tmp_path):
    owner = tmp_path / "owner"
    (owner / ".empirica" / "sessions").mkdir(parents=True)
    (owner / "docs").mkdir()
    (owner / "docs" / "abs.md").write_text("# absolute\n")
    (tmp_path / "holder" / ".empirica" / "sessions").mkdir(parents=True)
    sqlite3.connect(str(tmp_path / "holder" / ".empirica" / "sessions" / "sessions.db")).close()
    c = sqlite3.connect(str(owner / ".empirica" / "sessions" / "sessions.db"))
    c.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, visibility TEXT, "
              "archived INT DEFAULT 0)")  # fmt: skip
    c.executemany("INSERT INTO epistemic_sources VALUES (?, ?, ?, NULL, 'shared', ?)", [
        ("abs-source-1", "Abs", str(owner / "docs" / "abs.md"), 0),
        ("gone-source-1", "Gone", "docs/abs.md", 1),
    ])  # fmt: skip
    c.commit()
    return tmp_path / "holder"


def test_a_pointer_takes_no_wildcards_no_archived_rows_and_reads_absolute_paths(tmp_path):
    holder = _owner(tmp_path)
    assert pp.load("practice://owner/%", holder) is None and pp.load("practice://owner/abs_", holder) is None
    assert pp.load("practice://owner/gone-source-1", holder) is None
    shown = pp.load("practice://owner/abs-source-1", holder)
    assert shown and shown.get("path") and Path(shown["path"]).name == "abs.md"


def test_pointers_and_cortex_links_are_not_folders_nor_archive_candidates(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, archived INT, "
                 "importance TEXT, importance_confirmed INT, discovered_at TEXT)")  # fmt: skip
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT, created_at TEXT)")
    conn.executemany("INSERT INTO epistemic_sources VALUES (?, ?, ?, NULL, 0, 'peripheral', 1, '2026-01-01 00:00:00')",
                     [("ptr", "P", "practice://owner/abc12345"), ("cx", "C", "cortex://prop_x")])  # fmt: skip
    groups = {g["group"] for g in si.importance_groups(conn, tmp_path, now=1796810400.0)}
    assert groups == {"pointers to other practices", "cortex links"}
    assert si.archive_candidates(conn, tmp_path, now=1796810400.0) == []
