"""Citing a web page keeps a snapshot of what it said (goal 34b9961d): pages change and disappear, so a citation to a
live URL rots. One anonymous fetch at citation time gives the title (so --cite-url alone is enough) and the snapshot,
kept in a folder git never sees."""

from __future__ import annotations

import hashlib
import subprocess

import pytest

from empirica.core import web_snapshot as wsn

HTML = b"<html><head><title>Rate limits &amp; quotas | Vendor Docs</title></head><body>60/min</body></html>"


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "practice"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    return r


def test_a_page_is_snapshotted_with_its_title_and_identity(root, monkeypatch):
    monkeypatch.setattr(wsn, "_get", lambda url, timeout: (200, "text/html; charset=utf-8", HTML))
    snap = wsn.snapshot("https://docs.vendor.io/limits", root)
    assert snap["title"] == "Rate limits & quotas | Vendor Docs"
    assert snap["content_hash"] == "sha256:" + hashlib.sha256(HTML).hexdigest() and snap["size_bytes"] == len(HTML)
    path = root / snap["canonical_path"]
    assert path.read_bytes() == HTML and path.suffix == ".html" and snap["fetched_at"]
    # never committed, whatever the practice's own .gitignore says
    ignored = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", str(path)])
    assert ignored.returncode == 0


@pytest.mark.parametrize(
    "response",
    [(404, "text/html", b"nope"), (200, "text/html", b"x" * (wsn.MAX_BYTES + 1)), None],
)
def test_no_snapshot_when_the_page_is_missing_too_large_or_unreachable(root, monkeypatch, response):
    def get(url, timeout):
        if response is None:
            raise OSError("unreachable")
        return response

    monkeypatch.setattr(wsn, "_get", get)
    assert wsn.snapshot("https://x.example/a", root) is None
    assert not list((root / ".empirica" / "sources" / "web").glob("*.html")) if (root / ".empirica").exists() else True


def test_only_web_addresses_are_fetched(root, monkeypatch):
    monkeypatch.setattr(wsn, "_get", lambda *a: pytest.fail("must not fetch"))
    assert wsn.snapshot("file:///etc/passwd", root) is None
    assert wsn.snapshot("/home/me/notes.md", root) is None


def test_cite_fields_takes_the_title_from_the_page_when_none_is_given(root, monkeypatch):
    monkeypatch.setattr(wsn, "_get", lambda url, timeout: (200, "text/html", HTML))
    title, snap = wsn.cite_fields(None, "https://docs.vendor.io/limits", root)
    assert title == "Rate limits & quotas | Vendor Docs" and snap
    title, snap = wsn.cite_fields("My title", "https://docs.vendor.io/limits", root)
    assert title == "My title" and snap
    monkeypatch.setattr(wsn, "_get", lambda url, timeout: (500, "text/html", b""))
    title, snap = wsn.cite_fields(None, "https://docs.vendor.io/limits", root)
    assert title == "https://docs.vendor.io/limits" and snap is None
    assert wsn.cite_fields(None, "docs/plan.md", root) == ("plan.md", None)


def _practice_db(root):
    import sqlite3

    (root / ".empirica" / "sessions").mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, visibility TEXT, content_hash TEXT, "
        "size_bytes INT, mime_type TEXT, canonical_path TEXT, source_metadata TEXT)"
    )

    class Crumbs:
        def create_source(self, **kw):
            conn.execute(
                "INSERT INTO epistemic_sources (id, title, source_url, visibility) VALUES ('new', ?, ?, ?)",
                (kw["title"], kw["url"], kw["visibility"]),
            )
            return "new"

    class DB:
        pass

    db = DB()
    db.conn, db.breadcrumbs = conn, Crumbs()
    return db


def test_cite_url_alone_registers_the_page_shared_with_its_title_and_snapshot(root, monkeypatch):
    import json
    from types import SimpleNamespace

    from empirica.cli.command_handlers import artifact_log_commands as alc

    monkeypatch.setattr(wsn, "_get", lambda url, timeout: (200, "text/html", HTML))
    db = _practice_db(root)
    args = SimpleNamespace(cite_title=None, cite_url="https://docs.vendor.io/limits", cite_type=None)
    sid = alc._create_inline_source(args, {"visibility": "local", "project_id": "p", "session_id": "s"}, db, {})
    title, vis, chash, cpath, meta = db.conn.execute(
        "SELECT title, visibility, content_hash, canonical_path, source_metadata FROM epistemic_sources"
    ).fetchone()
    assert sid == "new" and title == "Rate limits & quotas | Vendor Docs" and vis == "shared"
    assert chash.startswith("sha256:") and (root / cpath).is_file() and json.loads(meta)["snapshot"]["fetched_at"]


def test_a_page_that_cannot_be_fetched_is_still_cited_and_says_so(root, monkeypatch, capsys):
    from types import SimpleNamespace

    from empirica.cli.command_handlers import artifact_log_commands as alc

    monkeypatch.setattr(wsn, "_get", lambda url, timeout: (403, "text/html", b""))
    db = _practice_db(root)
    args = SimpleNamespace(cite_title="Vendor limits", cite_url="https://docs.vendor.io/limits", cite_type=None)
    assert alc._create_inline_source(args, {"visibility": "local"}, db, {}) == "new"
    assert db.conn.execute("SELECT content_hash FROM epistemic_sources").fetchone()[0] is None
    assert "without a snapshot" in capsys.readouterr().err
