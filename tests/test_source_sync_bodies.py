"""The automatic body sync (goal a6bdeaa1; David 2026-12-21: replace stale, retry failures, answer Cortex's demand, never the old
default-shared backlog; Cortex's condition, prop_r7kidhzu: shared AND (body_wanted_at OR no body OR body_behind) AND core holds the file).

The old backlog is exactly 'shared, no body, no marker': it is left to the reviewed sources-reconcile run."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from unittest.mock import patch

import pytest

import empirica.cli.command_handlers.sources_reconcile_commands as rc


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _store(tmp_path, rows):
    """rows: (id, visibility, archived, text or None for no file, metadata dict or None)"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER, size_bytes INTEGER, "
        "canonical_path TEXT, mime_type TEXT, source_type TEXT, source_url TEXT, source_metadata TEXT)"
    )
    for sid, vis, archived, text, meta in rows:
        path = None
        if text is not None:
            f = tmp_path / f"{sid}.md"
            f.write_text(text)
            path = str(f)
        conn.execute(
            "INSERT INTO epistemic_sources VALUES (?, ?, ?, ?, ?, ?, 'text/markdown', 'document', NULL, ?)",
            (sid, sid, vis, archived, len(text or ""), path, json.dumps(meta) if meta is not None else None),
        )
    return conn


def _remote(sid, **kw):
    return {"source_id": sid, "visibility": "shared", **kw}


def _ids(picked):
    return {(p["cortex_uuid"], p["replace"]) for p in picked}


def test_each_condition_picks_its_source_and_the_backlog_is_left_alone(tmp_path):
    conn = _store(
        tmp_path,
        [
            ("behind", "shared", 0, "new text", None),  # Cortex holds an older body
            ("wanted", "shared", 0, "text", None),  # someone opened a row with no body
            ("retry", "shared", 0, "text", {"auto_body": True}),  # a share-time upload that left no body
            ("backlog", "shared", 0, "text", None),  # shared by the old default, no body: NOT touched
            ("current", "shared", 0, "same", None),
        ],
    )
    remote = [
        _remote("behind", body_hash=_sha("old text"), body_behind=True),
        _remote("wanted", body_wanted_at="2026-12-21T10:00:00Z"),
        _remote("retry"),
        _remote("backlog"),
        _remote("current", body_hash=_sha("same")),
    ]
    assert _ids(rc.sync_candidates(conn, remote)) == {("behind", True), ("wanted", False), ("retry", False)}


def test_staleness_is_judged_from_the_file_even_when_cortex_has_not_flagged_it(tmp_path):
    conn = _store(tmp_path, [("a", "shared", 0, "edited after upload", None)])
    assert _ids(rc.sync_candidates(conn, [_remote("a", body_hash=_sha("what was uploaded"))])) == {("a", True)}


@pytest.mark.parametrize(
    "vis, archived, text, remote",
    [
        ("local", 0, "t", {"body_wanted_at": "x"}),  # never a local source
        ("shared", 1, "t", {"body_wanted_at": "x"}),  # never an archived one
        ("shared", 0, None, {"body_wanted_at": "x"}),  # core holds no file: nothing to send
    ],
)
def test_what_is_never_sent(tmp_path, vis, archived, text, remote):
    conn = _store(tmp_path, [("a", vis, archived, text, {"auto_body": True})])
    assert rc.sync_candidates(conn, [_remote("a", **remote)]) == []


def test_a_row_cortex_does_not_list_is_not_this_paths_business(tmp_path):
    """Registering is another path (and an archived row must never be re-registered): only listed rows are considered."""
    conn = _store(tmp_path, [("a", "shared", 0, "t", {"auto_body": True})])
    assert rc.sync_candidates(conn, []) == []
    assert rc.sync_candidates(conn, None) == []


def test_video_stays_a_pointer(tmp_path):
    conn = _store(tmp_path, [("clip", "shared", 0, "t", {"auto_body": True})])
    conn.execute("UPDATE epistemic_sources SET mime_type = 'video/mp4', source_type = 'media'")
    assert rc.sync_candidates(conn, [_remote("clip")]) == []


def test_the_marker_is_merged_not_clobbered_and_tolerates_bad_metadata(tmp_path):
    conn = _store(
        tmp_path,
        [("a", "shared", 0, "t", {"keep": 1}), ("b", "shared", 0, "t", None), ("c", "shared", 0, "t", None)],
    )
    conn.execute("UPDATE epistemic_sources SET source_metadata = 'not json' WHERE id = 'c'")
    for sid in ("a", "b", "c", "a"):  # twice for a: idempotent
        rc.mark_auto_body(conn, sid)
    meta = {
        r["id"]: json.loads(r["source_metadata"])
        for r in conn.execute("SELECT id, source_metadata FROM epistemic_sources")
    }
    assert (
        meta["a"] == {"keep": 1, "auto_body": True}
        and meta["b"] == {"auto_body": True}
        and meta["c"] == {"auto_body": True}
    )
    rc.mark_auto_body(conn, "no-such-row")  # no error


def test_a_sync_is_bounded_and_reports_what_it_did(tmp_path):
    conn = _store(tmp_path, [(f"s{i}", "shared", 0, f"text {i}", {"auto_body": True}) for i in range(8)])
    remote = [_remote(f"s{i}") for i in range(8)]
    sent = []
    with (
        patch.object(
            rc,
            "_push_source_body_to_cortex",
            side_effect=lambda u, k, cu, c, m, replace=False: sent.append(cu) or {"pushed": True},
        ),
        patch.object(rc, "_patch_file_body_hash", return_value={"sent": True}),
    ):
        out = rc.sync_bodies(conn, "http://c", "k", remote, limit=3)
    assert len(sent) == 3 and out["pushed"] == 3 and out["remaining"] == 5 and out["failed"] == []


def test_a_failed_push_is_reported_and_does_not_stop_the_rest(tmp_path):
    conn = _store(
        tmp_path, [("a", "shared", 0, "t", {"auto_body": True}), ("b", "shared", 0, "t", {"auto_body": True})]
    )
    results = iter([{"pushed": False, "status": 503, "error": "old_chunks_not_removed"}, {"pushed": True}])
    with (
        patch.object(rc, "_push_source_body_to_cortex", side_effect=lambda *a, **k: next(results)),
        patch.object(rc, "_patch_file_body_hash", return_value={"sent": True}),
    ):
        out = rc.sync_bodies(conn, "http://c", "k", [_remote("a"), _remote("b")], limit=5)
    assert out["pushed"] == 1 and [f["id"] for f in out["failed"]] == ["a"]


def test_the_flag_exists_and_nothing_runs_without_a_sign_in(monkeypatch, capsys):
    from empirica.cli.cli_core import create_argument_parser

    args = create_argument_parser().parse_args(["sources-reconcile", "--sync-bodies", "--output", "json"])
    assert args.sync_bodies is True
    monkeypatch.setattr(
        "empirica.cli.command_handlers.projects_commands._resolve_cortex_config", lambda a: (None, None)
    )
    assert rc.handle_sources_reconcile_command(args) == 1
    assert "sign-in" in capsys.readouterr().out


# ── the marker is set when a source is shared, so a share-time upload that fails is retried and the backlog is not ──────────


def _marker_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER, source_metadata TEXT)"
    )
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'cu', 'shared', 0, NULL)")
    return conn


def _marked(conn, sid="s") -> bool:
    raw = conn.execute("SELECT source_metadata FROM epistemic_sources WHERE id = ?", (sid,)).fetchone()[0]
    return bool(raw) and json.loads(raw).get("auto_body") is True


def test_moving_a_source_to_shared_marks_it_even_when_the_upload_fails(monkeypatch):
    from empirica.cli.command_handlers import graph_commands as gc

    conn = _marker_db()
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: (200, {}))
    monkeypatch.setattr(rc, "push_body_now", lambda *a, **k: {"pushed": False, "error": "HTTP 503"})
    told = gc._source_visibility_to_cortex(conn.cursor(), "s", "shared")
    assert told["cortex"] == "updated" and _marked(
        conn
    )  # the failure leaves a marked, body-less row: the sync retries it


def test_moving_a_source_to_local_marks_nothing(monkeypatch):
    from empirica.cli.command_handlers import graph_commands as gc

    conn = _marker_db()
    conn.execute("UPDATE epistemic_sources SET visibility = 'local'")
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: (200, {}))
    gc._source_visibility_to_cortex(conn.cursor(), "s", "local")
    assert not _marked(conn)


def test_sharing_a_new_source_marks_it(monkeypatch):
    import types

    from empirica.cli.command_handlers import artifact_log_commands as alc

    conn = _marker_db()
    monkeypatch.setattr(
        "empirica.cli.command_handlers.projects_commands._resolve_cortex_config", lambda args: ("https://c", "k")
    )
    monkeypatch.setattr(alc, "_register_source_in_cortex", lambda *a, **k: {"registered": True, "uuid": "cu"})
    monkeypatch.setattr(rc, "push_body_now", lambda *a, **k: {"pushed": False, "error": "HTTP 503"})

    class DB:
        def __init__(self):
            self.conn = conn

        def close(self):
            pass

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", DB)
    res = alc._register_shared_source_if_applicable(
        types.SimpleNamespace(praxic=False), "s", "p", "t", "document", "shared", {}, None
    )
    assert res["registered"] is True and _marked(conn)
