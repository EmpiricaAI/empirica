"""1.18.2 second pass: the first round's fixes held to what the second reviewer found."""

from __future__ import annotations

import sqlite3

import pytest

from empirica.core import bibliography as bib
from empirica.core import source_prompt as sp
from empirica.core import web_snapshot as wsn


@pytest.mark.parametrize("url", [
    "https://user:pass@example.com/x", "https://app.example.com/cb#access_token=abc", "http://100.64.1.2/x",
    "http://0x7f.1/", "http://2130706433/", "http://[::1]/x", "https://a.example.com/p#token=1",
])  # fmt: skip
def test_credentials_anywhere_and_non_public_addresses(url):
    assert not wsn.is_public_url(url)


def test_a_public_page_with_a_harmless_fragment_stays_public():
    assert wsn.is_public_url("https://docs.python.org/3/library/re.html#module-re")


def test_a_sign_in_title_alone_is_not_a_wall_and_a_trailing_slash_is_not_a_move():
    apple = "Sign in with Apple - Apple Developer"
    assert not wsn._signed_in_wall(
        "https://developer.apple.com/sign-in-with-apple/", "https://developer.apple.com/sign-in-with-apple/", apple
    )
    assert not wsn._signed_in_wall(
        "https://x.example.com/guide/auth", "https://x.example.com/guide/auth/", "Auth guide"
    )
    assert wsn._signed_in_wall(
        "https://docs.google.com/d/1", "https://accounts.google.com/signin/v2", "Sign in - Google"
    )


def test_reads_drop_only_credential_keys(monkeypatch):
    assert sp.read_from_tool("mcp__claude-in-chrome__navigate", {"url": "https://youtube.com/watch?v=abc&token=x"}) == (
        "https://youtube.com/watch?v=abc"
    )
    assert sp.read_from_tool(
        "WebFetch", {"url": "https://api.example.com/v1?q=rates&api_key=SECRET#access_token=1"}
    ) == ("https://api.example.com/v1?q=rates")


def test_a_relative_address_is_found_after_a_slash(tmp_path):
    root = tmp_path / "p"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, "
                 "content_hash TEXT, discovered_at TEXT, source_metadata TEXT, archived INT DEFAULT 0)")  # fmt: skip
    conn.executemany("INSERT INTO epistemic_sources (id, title, source_url) VALUES (?, ?, ?)",
                     [("rel", "X", "docs/x.md"), ("web", "A", "https://x.com/a")])  # fmt: skip
    doc = tmp_path / "d.md"
    for text in ("[x](../docs/x.md)", "./docs/x.md", "/home/u/r/docs/x.md", "https://x.com/a/"):
        doc.write_text(f"See {text} here")
        got = {e["id"] for e in bib.for_document(conn, doc, root)}
        assert got, text
    doc.write_text("See olddocs/x.md and https://x.com/abc")
    assert bib.for_document(conn, doc, root) == []


def test_a_note_cannot_confirm_importance_with_a_string():
    from empirica.core.canonical.empirica_git import source_store as ss

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT PRIMARY KEY, project_id TEXT, session_id TEXT, source_type TEXT, "
                 "source_url TEXT, title TEXT, description TEXT, confidence REAL, epistemic_layer TEXT, discovered_by_ai TEXT, "
                 "discovered_at REAL, archived INT, archive_reason TEXT, archive_target_id TEXT, archived_at REAL, "
                 "visibility TEXT, importance TEXT, importance_confirmed INT, importance_at REAL, last_reviewed_at REAL, "
                 "review_verdict TEXT)")  # fmt: skip
    ss.insert_source_from_note(conn, {"source_id": "s", "title": "T", "project_id": "p", "importance": "core",
                                      "importance_confirmed": "false", "importance_at": "yesterday"}, 1.0)  # fmt: skip
    assert conn.execute("SELECT importance_confirmed, importance_at FROM epistemic_sources").fetchone() == (0, None)
