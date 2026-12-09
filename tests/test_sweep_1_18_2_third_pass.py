"""1.18.2 third pass: the second round's regressions and the credential names it missed."""

from __future__ import annotations

import sqlite3

import pytest

from empirica.core import bibliography as bib
from empirica.core import web_snapshot as wsn


@pytest.mark.parametrize("url", [
    "https://8.8.8.8/?token=abc", "https://8.8.8.8/#access_token=x", "https://[2001:4860:4860::8888]/?key=1",
    "https://x.example.com/a?refresh_token=1", "https://x.example.com/a?client_secret=1", "https://x.example.com/a?X-Api-Key=1",
    "https://x.example.com/a?api-key=1", "https://x.example.com/a?private_token=1", "https://x.example.com/a?q;token=1",
    "http://localhost./", "http://printer.local./", "http://intranet./",
])  # fmt: skip
def test_not_public(url):
    assert not wsn.is_public_url(url)


def test_still_public():
    for url in ("https://8.8.8.8/", "https://docs.python.org/3/?page=2#s", "https://1password.com/pricing"):
        assert wsn.is_public_url(url)
    assert wsn.strip_secrets("https://x.example.com/a?q=1;token=2&refresh_token=3") == "https://x.example.com/a?q=1"


def _store(tmp_path, url):
    root = tmp_path / "p"
    (root / ".empirica" / "sessions").mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, "
                 "content_hash TEXT, discovered_at TEXT, source_metadata TEXT, archived INT DEFAULT 0)")  # fmt: skip
    conn.execute("INSERT INTO epistemic_sources (id, title, source_url) VALUES ('s', 'S', ?)", (url,))
    return root, conn


@pytest.mark.parametrize("source,text,hit", [
    ("https://x.com/a", "see https://x.com/a/b now", False),
    ("https://mistral.ai", "see https://mistral.ai/news/x now", False),
    ("https://x.com/a", "see https://x.com/a/ now", True),
    ("https://x.com/a", "(https://x.com/a), done", True),
    ("docs/x.md", "see docs/x.md/sub now", False),
    ("docs/x.md", "see https://ex.com/docs/x.md now", False),
    ("docs/x.md", "see [x](../docs/x.md) now", True),
])  # fmt: skip
def test_whole_address_near_misses(tmp_path, source, text, hit):
    root, conn = _store(tmp_path, source)
    doc = tmp_path / "d.md"
    doc.write_text(text)
    assert bool(bib.for_document(conn, doc, root)) is hit
