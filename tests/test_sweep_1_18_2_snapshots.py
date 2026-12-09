"""1.18.2 sweep: a sign-in page is not snapshotted; a private host or a token-bearing address is not treated as
public (no snapshot, not forced to shared); delete-on-request updates the store before removing the file, never removes
the folder's .gitignore or a link, and clears every source holding that copy."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from types import SimpleNamespace

import pytest

from empirica.core import web_snapshot as wsn

LOGIN = b"<html><head><title>Sign in - Google Accounts</title></head></html>"
PAGE = b"<html><head><title>Rate limits</title></head><body>60</body></html>"


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "p"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    return r


def test_a_redirect_to_a_sign_in_page_is_not_snapshotted(root, monkeypatch):
    monkeypatch.setattr(
        wsn, "_get", lambda url, t: (200, "text/html", LOGIN, "https://accounts.google.com/v3/signin?x=1")
    )
    assert wsn.snapshot("https://docs.google.com/document/d/abc", root) is None
    monkeypatch.setattr(wsn, "_get", lambda url, t: (200, "text/html", LOGIN, "https://docs.google.com/document/d/abc"))
    assert wsn.snapshot("https://docs.google.com/document/d/abc", root) is None  # same address, a sign-in title


@pytest.mark.parametrize("url", [
    "http://localhost:8080/admin", "http://127.0.0.1/x", "http://10.0.0.5/wiki", "http://192.168.1.2/",
    "http://intranet/page", "https://wiki.corp.local/a", "https://files.example.com/a.pdf?X-Amz-Signature=abc",
    "https://app.example.com/share?token=abc", "https://api.example.com/v1?api_key=abc",
])  # fmt: skip
def test_private_or_token_addresses_are_not_public(url, root, monkeypatch):
    monkeypatch.setattr(wsn, "_get", lambda *a: pytest.fail("must not fetch"))
    assert not wsn.is_public_url(url) and wsn.snapshot(url, root) is None


def test_public_addresses_stay_public():
    for url in ("https://docs.python.org/3/library/hashlib.html", "https://www.langdock.com/pricing?ref=nav"):
        assert wsn.is_public_url(url)


def test_a_private_cite_keeps_the_artifacts_visibility(root, monkeypatch):
    from empirica.cli.command_handlers import artifact_log_commands as alc

    (root / ".empirica" / "sessions").mkdir(parents=True)
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, visibility TEXT)")
    seen = {}

    class Crumbs:
        def create_source(self, **kw):
            seen.update(kw)
            return "new"

    db = SimpleNamespace(conn=conn, breadcrumbs=Crumbs())
    args = SimpleNamespace(cite_title="Wiki", cite_url="http://intranet/page", cite_type=None)
    alc._create_inline_source(args, {"visibility": "local"}, db, {})
    assert seen["visibility"] == "local"


@pytest.fixture
def web_practice(tmp_path, monkeypatch):
    root = tmp_path / "w"
    web = root / ".empirica" / "sources" / "web"
    web.mkdir(parents=True)
    (root / ".empirica" / "sessions").mkdir(parents=True)
    (web / "abcd.html").write_text("page")
    (web / ".gitignore").write_text("*\n")
    db_file = root / ".empirica" / "sessions" / "sessions.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, "
                 "content_hash TEXT, size_bytes INT, mime_type TEXT, lifecycle_audit_log TEXT, cortex_uuid TEXT)")  # fmt: skip
    conn.executemany("INSERT INTO epistemic_sources VALUES (?,?,?,?,?,?,?,?,?)", [
        ("s1", "A", "https://x.example/a", ".empirica/sources/web/abcd.html", "sha256:abcd", 4, "text/html", None, None),
        ("s2", "B", "https://x.example/a", "./.empirica/sources/web/abcd.html", "sha256:abcd", 4, "text/html", None, None),
        ("g", "G", "x", ".empirica/sources/web/.gitignore", None, None, None, None, None),
    ])  # fmt: skip
    conn.commit()
    conn.close()

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(str(db_file))

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    return root, db_file


def _delete(sid):
    from empirica.cli.command_handlers import sources_update_commands as su

    args = SimpleNamespace(source_id=sid, url=None, review=None, output="json", delete_snapshot=True, reason="client")
    return su.handle_source_update_command(args)


def test_every_source_holding_the_copy_is_cleared_whatever_its_spelling(web_practice, capsys):
    root, _db_file = web_practice
    assert _delete("s1") == 0
    assert sorted(json.loads(capsys.readouterr().out)["cleared"]) == ["s1", "s2"]
    assert not (root / ".empirica/sources/web/abcd.html").exists()


def test_the_folders_gitignore_is_never_deleted(web_practice, capsys):
    root, _db = web_practice
    assert _delete("g") == 1 and (root / ".empirica/sources/web/.gitignore").exists()
