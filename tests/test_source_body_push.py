"""Tests for P2 sync-when-small body upload (_maybe_push_small_body gate).

The gate decides whether a source's body is uploaded to cortex on a
`sources-reconcile --apply --push-bodies` pass: small (<= threshold) +
readable local content + cortex configured. Best-effort, never raises.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.request
from unittest.mock import patch

import pytest

import empirica.cli.command_handlers.sources_reconcile_commands as rc


def _row(size, path, mime="text/plain"):
    return {"id": "l1", "size_bytes": size, "canonical_path": path, "mime_type": mime}


def test_skips_when_too_large(tmp_path):
    f = tmp_path / "big.txt"
    f.write_text("x")
    row = _row(rc._SMALL_BODY_THRESHOLD + 1, str(f))
    assert rc._maybe_push_small_body("http://c", "k", "cx1", row) is None


def test_skips_when_no_local_path():
    assert rc._maybe_push_small_body("http://c", "k", "cx1", _row(10, None)) is None


def test_skips_when_no_cortex_config(tmp_path):
    f = tmp_path / "s.txt"
    f.write_text("hi")
    assert rc._maybe_push_small_body(None, None, "cx1", _row(2, str(f))) is None


def test_skips_when_file_missing(tmp_path):
    assert rc._maybe_push_small_body("http://c", "k", "cx1", _row(2, str(tmp_path / "nope.txt"))) is None


def test_skips_when_row_none():
    assert rc._maybe_push_small_body("http://c", "k", "cx1", None) is None


def test_uploads_small_body(tmp_path):
    f = tmp_path / "s.txt"
    f.write_bytes(b"hello")
    row = _row(5, str(f))
    with patch.object(
        rc,
        "_push_source_body_to_cortex",
        return_value={"pushed": True, "status": 200, "size_bytes": 5},
    ) as mock:
        res = rc._maybe_push_small_body("http://c", "k", "cx1", row)

    mock.assert_called_once()
    args = mock.call_args.args
    assert args[2] == "cx1"  # cortex_uuid
    assert args[3] == b"hello"  # file bytes read from canonical_path
    assert args[4] == "text/plain"  # mime_type
    assert res["pushed"] is True
    assert res["cortex_uuid"] == "cx1"  # stamped on the result


def _raises(exc):
    def fake(req, timeout=None):
        raise exc

    return fake


def _http_error(code, body):
    import io
    import urllib.error

    return urllib.error.HTTPError("http://c/v1/sources/cx1/body", code, "x", {}, io.BytesIO(json.dumps(body).encode()))


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError("connection refused"),
        TimeoutError("timed out"),
        ConnectionResetError("reset"),
        OSError("network unreachable"),
    ],
)
def test_push_helper_never_raises_and_says_why_on_a_network_error(monkeypatch, exc):
    """_push_source_body_to_cortex must never raise: it returns a status dict (injected failures: no socket is opened, so the
    answer does not depend on what listens on this machine)."""
    monkeypatch.setattr(urllib.request, "urlopen", _raises(exc))
    res = rc._push_source_body_to_cortex("http://c", "k", "cx1", b"data", "text/plain")
    assert res["pushed"] is False and type(exc).__name__ in res["error"]


def test_a_409_hash_mismatch_is_named_not_swallowed(monkeypatch):
    """Cortex checks an upload against the hash registered on the row; a changed file's body is refused with
    hash_mismatch (2026-12-21). The answer used to be 'HTTP 409', which hid the cause."""
    body = {"error": "hash_mismatch", "expected_body_hash": "b8b7", "uploaded_body_hash": "fd1f"}
    monkeypatch.setattr(urllib.request, "urlopen", _raises(_http_error(409, body)))
    res = rc._push_source_body_to_cortex("http://c", "k", "cx1", b"data", "text/plain")
    assert res["pushed"] is False and res["status"] == 409 and res["error"] == "hash_mismatch"


def test_an_error_without_a_readable_body_still_reports_the_status(monkeypatch):
    import io

    err = urllib.error.HTTPError("http://c", 502, "bad gateway", {}, io.BytesIO(b"<html>not json</html>"))
    monkeypatch.setattr(urllib.request, "urlopen", _raises(err))
    res = rc._push_source_body_to_cortex("http://c", "k", "cx1", b"data", "text/plain")
    assert res["pushed"] is False and res["status"] == 502 and "502" in res["error"]


# --- cortex keeps bodies up to 50 MB except audio and video (prop_xoa7dczy, cortex 2cd39c22) --------------------------


def test_the_default_cap_matches_cortexs_50_mb(monkeypatch):
    monkeypatch.delenv("EMPIRICA_SMALL_BODY_THRESHOLD", raising=False)
    assert rc._default_threshold() == 50 * 1024 * 1024


def test_a_two_mb_body_is_now_pushed(tmp_path):
    f = tmp_path / "s.pdf"
    f.write_bytes(b"x" * (2 * 1024 * 1024))
    with patch.object(rc, "_push_source_body_to_cortex", return_value={"pushed": True, "status": 200}) as mock:
        res = rc._maybe_push_small_body("http://c", "k", "cx1", _row(2 * 1024 * 1024, str(f), "application/pdf"))
    mock.assert_called_once() and None
    assert res["pushed"] is True


def test_audio_and_video_are_never_pushed_as_bodies(tmp_path):
    f = tmp_path / "talk.mp4"
    f.write_bytes(b"x")
    with patch.object(rc, "_push_source_body_to_cortex") as mock:
        res = rc._maybe_push_small_body("http://c", "k", "cx1", _row(1, str(f), "video/mp4"))
    mock.assert_not_called()
    assert res == {"pushed": False, "skipped": "pointer_only", "cortex_uuid": "cx1"}


def test_a_413_teaches_the_limit_for_the_rest_of_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "_learned_limit", None)
    big, small = tmp_path / "big.txt", tmp_path / "small.txt"
    big.write_bytes(b"x" * 300)
    small.write_bytes(b"x" * 100)
    with patch.object(
        rc,
        "_push_source_body_to_cortex",
        return_value={"pushed": False, "status": 413, "error": "too_large", "limit_bytes": 200},
    ):
        res = rc._maybe_push_small_body("http://c", "k", "cx1", _row(300, str(big)))
    assert res["error"] == "too_large" and rc._learned_limit == 200
    with patch.object(rc, "_push_source_body_to_cortex") as mock:
        assert rc._maybe_push_small_body("http://c", "k", "cx2", _row(300, str(big))) is None  # over the learned limit
        mock.assert_not_called()
    with patch.object(rc, "_push_source_body_to_cortex", return_value={"pushed": True, "status": 200}):
        assert rc._maybe_push_small_body("http://c", "k", "cx3", _row(100, str(small)))["pushed"] is True


def test_the_upload_timeout_grows_with_the_body():
    """Sweep 3: urlopen's timeout bounds the whole send; 30 s made a 50 MB body need ~14 Mbit/s of upload."""
    assert rc._upload_timeout(1024) == 30.0
    assert rc._upload_timeout(50 * 1024 * 1024) >= 50 * 1024 * 1024 / (256 * 1024)


# --- registered shared sources get their bodies (audit 2026-12-04, goal 4e1595b2) -----------------------------------------


def _store_with_registered(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER, size_bytes INTEGER, "
        "canonical_path TEXT, mime_type TEXT, source_type TEXT, source_url TEXT)"
    )
    for sid, vis, cu in (
        ("held", "shared", "held"),
        ("missing", "shared", "missing"),
        ("loc", "local", None),
        ("unreg", "shared", None),
    ):
        f = tmp_path / f"{sid}.md"
        f.write_text(sid)
        conn.execute(
            "INSERT INTO epistemic_sources VALUES (?, ?, ?, 0, 4, ?, 'text/markdown', 'document', NULL)",
            (sid, cu, vis, str(f)),
        )
    return conn


def test_registered_shared_sources_without_a_body_on_cortex_are_pushed(tmp_path):
    conn = _store_with_registered(tmp_path)
    pushed = []
    with patch.object(
        rc,
        "_push_source_body_to_cortex",
        side_effect=lambda u, k, cu, content, mime: pushed.append(cu) or {"pushed": True},
    ):
        out = rc._push_registered_bodies(conn, "http://c", "k", already=set(), held={"held"})
    assert pushed == ["missing"] and len(out) == 1  # held skipped; local and unregistered never pushed


def test_without_the_catalogue_every_registered_shared_body_is_pushed(tmp_path):
    conn = _store_with_registered(tmp_path)
    pushed = []
    with patch.object(
        rc,
        "_push_source_body_to_cortex",
        side_effect=lambda u, k, cu, content, mime: pushed.append(cu) or {"pushed": True},
    ):
        rc._push_registered_bodies(conn, "http://c", "k", already=set(), held=None)
    assert sorted(pushed) == ["held", "missing"]  # cortex dedupes by body hash


def test_a_registered_source_moved_to_local_never_has_its_text_pushed(tmp_path):
    """Near miss for the visibility filter (R5 test review): the old 'loc' row had no cortex_uuid, so the uuid test
    excluded it by itself and dropping the visibility filter passed. A withdrawn row keeps its cortex_uuid."""
    conn = _store_with_registered(tmp_path)
    f = tmp_path / "withdrawn.md"
    f.write_text("withdrawn")
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('withdrawn', 'wd', 'local', 0, 9, ?, 'text/markdown', 'document', NULL)",
        (str(f),),
    )
    pushed = []
    with patch.object(
        rc,
        "_push_source_body_to_cortex",
        side_effect=lambda u, k, cu, content, mime: pushed.append(cu) or {"pushed": True},
    ):
        rc._push_registered_bodies(conn, "http://c", "k", already=set(), held=None)
    assert "wd" not in pushed


# --- the dry run says which bodies it would send (goal a6bdeaa1; David 2026-12-21: the backlog is a REVIEWED run) --------


def test_the_dry_run_lists_exactly_what_a_real_run_would_send(tmp_path):
    conn = _store_with_registered(tmp_path)
    would, _skipped = rc._bodies_to_push(conn, held={"held"})
    assert [w["cortex_uuid"] for w in would] == ["missing"]  # held, local and unregistered: not listed
    assert (
        would[0]["size_bytes"] == 4
        and would[0]["mime_type"] == "text/markdown"
        and would[0]["path"].endswith("missing.md")
    )
    # the listing and the real push agree: the same rows go
    pushed = []
    with patch.object(
        rc, "_push_source_body_to_cortex", side_effect=lambda u, k, cu, c, m: pushed.append(cu) or {"pushed": True}
    ):
        rc._push_registered_bodies(conn, "http://c", "k", already=set(), held={"held"})
    assert pushed == [w["cortex_uuid"] for w in would]


def test_a_dry_run_sends_nothing(tmp_path):
    conn = _store_with_registered(tmp_path)
    with patch.object(rc, "_push_source_body_to_cortex", side_effect=AssertionError("a dry run sent a body")):
        rc._bodies_to_push(conn, held=None)


def test_what_cannot_be_sent_is_counted_by_reason(tmp_path):
    conn = _store_with_registered(tmp_path)
    big = tmp_path / "big.md"
    big.write_text("x")
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('big', 'big', 'shared', 0, ?, ?, 'text/markdown', 'document', NULL)",
        (rc._SMALL_BODY_THRESHOLD + 1, str(big)),
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('nofile', 'nofile', 'shared', 0, 4, NULL, 'text/markdown', 'pointer', NULL)"
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('gone', 'gone', 'shared', 0, 4, ?, 'text/markdown', 'document', NULL)",
        (str(tmp_path / "deleted.md"),),
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('clip', 'clip', 'shared', 0, 4, ?, 'video/mp4', 'media', NULL)",
        (str(big),),
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('talk', 'talk', 'shared', 0, 4, ?, 'audio/mpeg', 'media', NULL)",
        (str(big),),
    )
    would, skipped = rc._bodies_to_push(conn, held=None)
    assert skipped == {"too_large": 1, "no_file": 1, "file_missing": 1, "pointer_only": 1}  # only video stays a pointer
    assert "talk" in {w["cortex_uuid"] for w in would}  # audio is sent (cortex 54319afa5)


# ── 1.20.2 sweep: the row is read from the database the caller is working in ─────────────────────────────────────────────


def test_push_body_now_reads_the_given_connection_not_the_default_practice(tmp_path):
    """update-artifacts --project-id X shares a source of ANOTHER practice: its row is in that practice's database, and the
    default SessionDatabase() never held it, so no body was sent and Cortex was told 'updated'."""
    conn = _store_with_registered(tmp_path)
    seen = []
    with patch.object(
        rc,
        "_maybe_push_small_body",
        side_effect=lambda u, k, cu, row: seen.append((cu, row["canonical_path"])) or {"pushed": True},
    ):
        res = rc.push_body_now("http://c", "k", "missing", "missing", conn=conn)
    assert res == {"pushed": True} and seen == [("missing", str(tmp_path / "missing.md"))]


def test_the_visibility_sync_hands_its_own_connection_to_the_body_push(monkeypatch):
    import sqlite3

    from empirica.cli.command_handlers import graph_commands as gc

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'cu', 'shared', 0)")
    got = {}
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: (200, {}))
    monkeypatch.setattr(rc, "push_body_now", lambda u, k, sid, cu, conn=None: got.update(conn=conn) or {"pushed": True})
    told = gc._source_visibility_to_cortex(conn.cursor(), "s", "shared")
    assert told["cortex"] == "updated" and got["conn"] is conn


# ── a held body follows its file (cortex 1d1aad426: X-Replace-Body and file_body_hash; David 2026-12-21: shared means it
#    reaches Cortex by itself, text and file, audio included up to the cap) ─────────────────────────────────────────────


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _capture_request(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["headers"] = {k.lower(): v for k, v in req.header_items()}
        seen["method"] = req.get_method()
        seen["url"] = req.full_url

        class R:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return seen


def test_a_replacement_body_carries_the_replace_header_and_a_first_one_does_not(monkeypatch):
    seen = _capture_request(monkeypatch)
    rc._push_source_body_to_cortex("http://c", "k", "cx1", b"new", "text/markdown", replace=True)
    assert (
        seen["headers"]["x-replace-body"] == "true"
        and seen["method"] == "POST"
        and seen["url"].endswith("/v1/sources/cx1/body")
    )
    seen.clear()
    rc._push_source_body_to_cortex("http://c", "k", "cx1", b"new", "text/markdown")
    assert "x-replace-body" not in seen["headers"]


def test_replace_is_passed_through_the_small_body_push(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("body")
    row = {"canonical_path": str(f), "size_bytes": 4, "mime_type": "text/markdown", "source_type": "document"}
    with patch.object(rc, "_push_source_body_to_cortex", return_value={"pushed": True}) as push:
        rc._maybe_push_small_body("http://c", "k", "cx1", row, replace=True)
        rc._maybe_push_small_body("http://c", "k", "cx1", row)
    assert push.call_args_list[0].kwargs["replace"] is True
    assert "replace" not in push.call_args_list[1].kwargs  # a first upload keeps the older call shape


@pytest.mark.parametrize(
    "name, mime, expected",
    [
        ("talk.mp3", "audio/mpeg", None),
        ("voice.wav", "audio/wav", None),
        ("clip.mp4", "video/mp4", "pointer_only"),
        ("a.md", "text/markdown", None),
    ],
)
def test_audio_is_kept_within_the_cap_and_only_video_stays_a_pointer(tmp_path, name, mime, expected):
    f = tmp_path / name
    f.write_bytes(b"x" * 10)
    row = {"canonical_path": str(f), "size_bytes": 10, "mime_type": mime, "source_type": "media"}
    assert rc._body_skip_reason(row) == expected


def test_a_held_body_behind_its_file_is_listed_for_replacement_and_a_current_one_is_not(tmp_path):
    conn = _store_with_registered(tmp_path)  # 'held' (file text 'held') and 'missing' are registered and shared
    would, _skipped = rc._bodies_to_push(conn, held={"held": _sha("an older upload")})
    by_id = {w["cortex_uuid"]: w for w in would}
    assert by_id["held"]["replace"] is True and by_id["missing"]["replace"] is False
    current, _skipped = rc._bodies_to_push(conn, held={"held": _sha("held")})
    assert [w["cortex_uuid"] for w in current] == ["missing"]  # held and current: nothing to send
    assert [w["cortex_uuid"] for w in rc._bodies_to_push(conn, held={"held": None})[0]] == [
        "missing"
    ]  # no hash: not guessed stale
    assert [w["cortex_uuid"] for w in rc._bodies_to_push(conn, held={"held"})[0]] == [
        "missing"
    ]  # a plain set of ids still works


def test_the_real_push_replaces_what_the_listing_says_it_replaces(tmp_path):
    conn = _store_with_registered(tmp_path)
    sent = []
    with patch.object(
        rc,
        "_push_source_body_to_cortex",
        side_effect=lambda u, k, cu, c, m, replace=False: sent.append((cu, replace)) or {"pushed": True},
    ):
        rc._push_registered_bodies(conn, "http://c", "k", already=set(), held={"held": _sha("older")})
    assert sorted(sent) == [("held", True), ("missing", False)]


def test_the_catalogue_held_map_carries_each_bodys_hash(monkeypatch):
    rows = [{"source_id": "a", "body_hash": "h1"}, {"source_id": "b", "retained_at": "t"}, {"source_id": "c"}]
    monkeypatch.setattr(rc, "_catalogue_rows", lambda u, k, root=None: rows)
    assert rc._catalogue_held("u", "k") == {"a": "h1", "b": None}


def test_the_files_current_hash_is_sent_for_a_held_body_whose_stored_hash_differs(tmp_path):
    conn = _store_with_registered(tmp_path)
    remote = [
        {"source_id": "held", "body_hash": _sha("held"), "file_body_hash": _sha("held")},  # already told
        {"source_id": "missing", "body_hash": _sha("older"), "file_body_hash": None},  # never told, and behind
    ]
    updates = rc.file_hash_updates(conn, remote)
    assert updates == [{"id": "missing", "cortex_uuid": "missing", "file_body_hash": _sha("missing")}]
    assert (
        rc.file_hash_updates(conn, [{"source_id": "loc", "body_hash": "x"}]) == []
    )  # local rows are never told to Cortex


def test_sending_a_file_hash_is_a_patch_of_that_one_field(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen.update(method=req.get_method(), url=req.full_url, body=json.loads(req.data.decode()))

        class R:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert rc._patch_file_body_hash("http://c", "k", "cx1", "a" * 64)["sent"] is True
    assert (
        seen["method"] == "PATCH"
        and seen["url"].endswith("/v1/sources/cx1")
        and seen["body"] == {"file_body_hash": "a" * 64}
    )


# ── 1.20.3 sweep: sources-check --apply refreshes a held body that is behind its file (it hit 409 before) ──────────────────


def _check_world(tmp_path, monkeypatch, *, held, text="current text"):
    import types

    from empirica.cli.command_handlers import sources_check_commands as sc

    f = tmp_path / "doc.md"
    f.write_text(text)
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, size_bytes INTEGER, canonical_path TEXT, mime_type TEXT, "
        "source_type TEXT, visibility TEXT)"
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s', 'cu', ?, ?, 'text/markdown', 'document', 'shared')",
        (len(text), str(f)),
    )

    class DB:
        def __init__(self):
            self.conn = conn

        def close(self):
            pass

    calls = []
    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", DB)
    monkeypatch.setattr(
        "empirica.cli.command_handlers.projects_commands._resolve_cortex_config", lambda a: ("https://c", "k")
    )
    monkeypatch.setattr(rc, "_catalogue_held", lambda u, k: held)
    monkeypatch.setattr(
        rc, "_maybe_push_small_body", lambda u, k, cu, row, replace=False: calls.append(replace) or {"pushed": True}
    )
    return sc, calls, types


def test_a_held_body_behind_its_file_is_replaced_by_the_refresh(tmp_path, monkeypatch):
    sc, calls, _ = _check_world(tmp_path, monkeypatch, held={"cu": _sha("an older upload")})
    assert sc._push_body_if_held("s", {}) is True and calls == [True]


def test_a_current_body_and_an_unheld_one_are_left_alone(tmp_path, monkeypatch):
    sc, calls, _ = _check_world(tmp_path, monkeypatch, held={"cu": _sha("current text")})
    assert sc._push_body_if_held("s", {}) is None and calls == []  # already holds this text
    sc, calls, _ = _check_world(tmp_path, monkeypatch, held={})
    assert sc._push_body_if_held("s", {}) is None and calls == []  # not held: not this path's business
