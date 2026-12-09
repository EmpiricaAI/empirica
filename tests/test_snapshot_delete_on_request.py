"""Deleting a web snapshot on request (goal e48f3a0f, research 2026-12-09: a client engagement may require it). The
copy goes; the citation stays, with an audit entry saying when, why and which copy, so provenance remains visible."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import sources_update_commands as su


@pytest.fixture
def practice(tmp_path, monkeypatch):
    root = tmp_path / "p"
    web = root / ".empirica" / "sources" / "web"
    web.mkdir(parents=True)
    (root / ".empirica" / "sessions").mkdir(parents=True)
    snap = web / "abcd.html"
    snap.write_text("<html>page</html>")
    (root / "docs").mkdir()
    (root / "docs" / "own.md").write_text("# ours")
    db_file = root / ".empirica" / "sessions" / "sessions.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, content_hash TEXT, "
        "size_bytes INT, mime_type TEXT, lifecycle_audit_log TEXT, cortex_uuid TEXT, visibility TEXT)"
    )
    rows = [
        ("s1", "Page", "https://x.example/a", ".empirica/sources/web/abcd.html", "sha256:abcd", 17, "text/html", None, None, "shared"),
        ("s2", "Page again", "https://x.example/a", ".empirica/sources/web/abcd.html", "sha256:abcd", 17, "text/html", None, "c-2", "shared"),
        ("s3", "Our doc", "docs/own.md", "docs/own.md", "sha256:ef", 6, "text/markdown", None, None, "local"),
    ]  # fmt: skip
    conn.executemany("INSERT INTO epistemic_sources VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(str(db_file))

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    return root, db_file, snap


def _args(sid, **kw):
    return SimpleNamespace(source_id=sid, url=None, review=None, output="json", delete_snapshot=True, **kw)


def test_the_copy_goes_the_citations_stay_with_an_audit_entry(practice, capsys):
    _root, db_file, snap = practice
    assert su.handle_source_update_command(_args("s1", reason="client request, engagement X")) == 0
    out = json.loads(capsys.readouterr().out)
    assert not snap.exists() and sorted(out["cleared"]) == ["s1", "s2"]
    assert out["cortex_copies"] == ["c-2"]  # Cortex holds its own copy: named, for cortex to delete
    rows = (
        sqlite3.connect(str(db_file))
        .execute(
            "SELECT id, source_url, canonical_path, content_hash, lifecycle_audit_log FROM epistemic_sources WHERE id IN ('s1','s2')"
        )
        .fetchall()
    )
    for _sid, url, cpath, chash, log in rows:
        assert url == "https://x.example/a" and cpath is None and chash is None
        event = json.loads(log)[-1]
        assert event["event"] == "snapshot_deleted_on_request" and event["reason"].startswith("client request")
        assert event["content_hash"] == "sha256:abcd"


def test_a_reason_is_required(practice, capsys):
    _root, _db, snap = practice
    assert su.handle_source_update_command(_args("s1", reason="")) == 1 and snap.exists()


def test_a_practice_document_is_never_deleted(practice, capsys):
    root, _db, _snap = practice
    assert su.handle_source_update_command(_args("s3", reason="please")) == 1
    assert (root / "docs" / "own.md").exists()
    assert "not a web snapshot" in capsys.readouterr().out
