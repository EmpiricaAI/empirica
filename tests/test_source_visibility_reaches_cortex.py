"""A source's visibility change reaches Cortex (goal 4e1595b2, pass-2 audit 2026-12-04).

update-artifacts set the tier only in sessions.db, so a source moved from shared to local stayed shared on Cortex: a
disclosure the person had withdrawn. The change is sent as PATCH /v1/sources/{cortex_uuid} (cortex keeps the history),
and the answer says whether Cortex was told.
"""

from __future__ import annotations

import sqlite3

import pytest

from empirica.cli.command_handlers import graph_commands as gc


@pytest.fixture
def cur():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT PRIMARY KEY, cortex_uuid TEXT, visibility TEXT, archived INTEGER DEFAULT 0)"
    )
    conn.execute("INSERT INTO epistemic_sources (id, cortex_uuid, visibility) VALUES ('s-held', 'c-uuid-1', 'local')")
    conn.execute("INSERT INTO epistemic_sources (id, cortex_uuid, visibility) VALUES ('s-never', NULL, 'shared')")
    return conn.cursor()


def test_shared_to_local_withdraws_it_on_cortex(cur, monkeypatch):
    sent = []
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: sent.append((url, body)) or (200, {"ok": True}))
    out = gc._source_visibility_to_cortex(cur, "s-held", "local")
    assert sent == [("https://c/v1/sources/c-uuid-1", {"visibility": "local"})] and out["cortex"] == "updated"


def test_a_failed_patch_is_said_not_hidden(cur, monkeypatch):
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(gc, "_patch_json", lambda *a: (503, {"error": "qdrant unavailable"}))
    out = gc._source_visibility_to_cortex(cur, "s-held", "local")
    assert out["cortex"] == "failed" and "still" in out["hint"]


def test_no_cortex_here_says_cortex_was_not_told(cur, monkeypatch):
    monkeypatch.setattr(gc, "_cortex_creds", lambda: (None, None))
    cur.execute("UPDATE epistemic_sources SET visibility = 'shared' WHERE id = 's-held'")
    out = gc._source_visibility_to_cortex(cur, "s-held", "shared")
    assert out["cortex"] == "not_told"


def test_a_source_cortex_never_got_needs_nothing_withdrawn_and_is_pointed_to_register(cur, monkeypatch):
    monkeypatch.setattr(gc, "_patch_json", lambda *a: pytest.fail("nothing to patch"))
    cur.execute("UPDATE epistemic_sources SET visibility = 'local' WHERE id = 's-never'")  # as after the local commit
    assert gc._source_visibility_to_cortex(cur, "s-never", "local") is None
    cur.execute("UPDATE epistemic_sources SET visibility = 'shared' WHERE id = 's-never'")
    out = gc._source_visibility_to_cortex(cur, "s-never", "shared")
    assert out["cortex"] == "not_registered" and "--register-shared" in out["hint"]


# --- register: Cortex's id is kept when it matched an existing row (pass 1, task 5488360d) --------------------------


@pytest.mark.parametrize(
    "result, expected",
    [
        ({"registered": True, "uuid": "c-existing", "adopted_status": "matched_by_hash"}, "c-existing"),
        ({"registered": True, "uuid": "mine", "adopted_status": "minted"}, "mine"),
        ({"registered": True, "adopted_status": "existing"}, "mine"),
    ],
)
def test_the_stamped_cortex_uuid_is_the_one_cortex_answered(result, expected):
    from empirica.cli.command_handlers.artifact_log_commands import _registered_uuid

    assert _registered_uuid(result, "mine") == expected


# --- POSTFLIGHT source nodes carry the catalogue id and address (task 5488360d) ------------------------------------


def test_postflight_source_nodes_carry_cortex_uuid_url_and_visibility():
    from empirica.cli.command_handlers._workflow_postflight import _cortex_graph_source_nodes

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_type TEXT, description TEXT, source_url TEXT, "
        "visibility TEXT, cortex_uuid TEXT)"
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s1', 'Doc', 'document', NULL, 'https://x.example/a', 'shared', 'c-1')"
    )
    conn.execute("INSERT INTO epistemic_sources VALUES ('s2', 'Notes', 'document', NULL, 'docs/n.md', 'shared', NULL)")
    nodes = _cortex_graph_source_nodes(__import__("types").SimpleNamespace(conn=conn), ["s1", "s2"], set())
    by = {n["ref"]: n["data"] for n in nodes}
    assert by["s1"] == {
        "title": "Doc",
        "source_type": "document",
        "source_url": "https://x.example/a",
        "visibility": "shared",
        "cortex_uuid": "c-1",
    }
    assert "source_url" not in by["s2"] and "cortex_uuid" not in by["s2"]  # a local path never leaves the machine


# --- identity for every file source, however it was added (task b0accb96) ------------------------------------------


def test_an_inline_cite_of_a_local_file_records_its_identity(tmp_path, monkeypatch):
    from empirica.core.sources import canonical_path
    from empirica.data.session_database import SessionDatabase

    monkeypatch.setattr(
        canonical_path, "project_root", lambda explicit=None: tmp_path
    )  # the file is inside the practice

    f = tmp_path / "notes.md"
    f.write_text("# Notes\n")
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sid = db.breadcrumbs.create_source(project_id="p", session_id=None, title="Notes", url=f.as_uri())
        row = db.conn.execute(
            "SELECT content_hash, size_bytes, mime_type FROM epistemic_sources WHERE id = ?", (sid,)
        ).fetchone()
    finally:
        db.close()
    assert str(row[0]).startswith("sha256:") and row[1] == 8 and row[2] == "text/markdown"


def test_a_log_artifacts_source_node_keeps_its_address(tmp_path):
    from empirica.cli.command_handlers.graph_commands import _create_node
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        node = {"ref": "s", "type": "source", "data": {"title": "Spec", "url": "https://x.example/spec"}}
        sid = _create_node(db, node, {"session_id": None, "project_id": "p"})
        row = db.conn.execute("SELECT title, source_url FROM epistemic_sources WHERE id = ?", (sid,)).fetchone()
    finally:
        db.close()
    assert tuple(row) == ("Spec", "https://x.example/spec")


def test_cortex_gets_the_stored_visibility_not_a_rejected_request(cur, monkeypatch):
    """1.17.22 sweep B1: 'Shared' was rejected locally (row stays local) but was still PATCHed to Cortex as shared."""
    sent = []
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: sent.append(body) or (200, {"ok": True}))
    gc._source_visibility_to_cortex(cur, "s-held", "shared")  # the row still holds 'local'
    assert sent == [{"visibility": "local"}]


def test_an_absolute_path_never_travels_in_the_register_payload(monkeypatch):
    """1.17.22 sweep B2: register sent canonical_path as given, so a file outside the repo sent /home/... to Cortex."""
    import io
    import json as _json
    import urllib.request

    from empirica.cli.command_handlers import artifact_log_commands as alc

    seen = {}

    class Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(req, timeout=None):
        seen.update(_json.loads(req.data))
        return Resp(b'{"source": {"id": "x"}, "adopted_status": "minted"}')

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    ident = {
        "content_hash": "sha256:a",
        "size_bytes": 1,
        "canonical_path": "/home/someone/private/x.md",
        "mime_type": "text/markdown",
    }
    alc._register_source_in_cortex("https://c", "k", "x", "p", "T", "document", "shared", ident)
    assert "canonical_path" not in seen and seen["content_hash"] == "sha256:a"


def test_a_citation_of_a_file_outside_any_repo_gets_no_identity(tmp_path, monkeypatch):
    from empirica.data.session_database import SessionDatabase

    outside = tmp_path / "elsewhere" / "n.md"
    outside.parent.mkdir()
    outside.write_text("x")
    from empirica.core.sources import canonical_path

    monkeypatch.setattr(canonical_path, "project_root", lambda explicit=None: tmp_path / "repo")
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        sid = db.breadcrumbs.create_source(project_id="p", session_id=None, title="N", url=str(outside))
        row = db.conn.execute("SELECT content_hash, size_bytes FROM epistemic_sources WHERE id = ?", (sid,)).fetchone()
    finally:
        db.close()
    assert tuple(row) == (None, None)


def test_postflight_source_nodes_work_on_plain_tuple_rows():
    """Second sweep B8: dict(row) raised on a plain tuple and the bare except returned no nodes."""
    from empirica.cli.command_handlers._workflow_postflight import _cortex_graph_source_nodes

    conn = sqlite3.connect(":memory:")  # no row_factory: plain tuples
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_type TEXT, description TEXT, source_url TEXT, visibility TEXT, cortex_uuid TEXT)"
    )
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s1', 'Doc', 'document', NULL, 'https://x.example/a', 'shared', 'c-1')"
    )
    nodes = _cortex_graph_source_nodes(__import__("types").SimpleNamespace(conn=conn), ["s1"], set())
    assert [n["ref"] for n in nodes] == ["s1"] and nodes[0]["data"]["cortex_uuid"] == "c-1"


def test_nudge_reads_json_config_input(monkeypatch, capsys):
    """Second sweep B6: with stdin config, a search-tagged artifact was never nudged and a cited one was."""
    import argparse

    from empirica.cli.command_handlers import artifact_log_commands as alc

    monkeypatch.delenv("EMPIRICA_SUPPRESS_PROVENANCE_NUDGE", raising=False)
    args = argparse.Namespace(source_ids=None, cite_title=None, evidence_refs=None, epistemic_source=None)
    alc._warn_unsourced_citations_if_needed(args, "a plain finding", config={"epistemic_source": "search"})
    assert "source-provenance" in capsys.readouterr().err
    alc._warn_unsourced_citations_if_needed(
        args, "a plain finding", config={"epistemic_source": "search", "cite_title": "X"}
    )
    assert "source-provenance" not in capsys.readouterr().err


def test_a_sibling_still_shared_keeps_the_cortex_row_shared(cur, monkeypatch):
    """B3 (cortex 8e8a260b, rule (a)): two local rows on one Cortex row; one moving to local must not hide the other."""
    sent = []
    cur.execute("INSERT INTO epistemic_sources (id, cortex_uuid, visibility) VALUES ('s-sib', 'c-uuid-1', 'shared')")
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: sent.append(body) or (200, {"ok": True}))
    out = gc._source_visibility_to_cortex(cur, "s-held", "local")
    assert sent == [{"visibility": "shared"}] and out["sent"] == "shared" and "still shared" in out["hint"]


def test_no_sibling_hint_when_there_is_no_sibling(cur, monkeypatch):
    """Round three: a rejected request ('Shared') on a lone row produced a hint naming a sibling that does not exist."""
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(gc, "_patch_json", lambda *a: (200, {"ok": True}))
    out = gc._source_visibility_to_cortex(cur, "s-held", "shared")  # the row still holds 'local'; no sibling
    assert out["sent"] == "local" and "hint" not in out


# --- archive on Cortex (1.18.1: by cortex_uuid; kept while a live sibling uses the row) ---------------------------


def test_archiving_with_a_live_sibling_keeps_the_cortex_row(cur, monkeypatch):
    from empirica.cli.command_handlers import artifact_log_commands as alc

    cur.execute("INSERT INTO epistemic_sources (id, cortex_uuid, visibility) VALUES ('s-sib', 'c-uuid-1', 'shared')")
    sent = []
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: sent.append((url, body)) or (200, {"ok": True}))
    monkeypatch.setattr(alc, "_push_source_archive_to_cortex", lambda *a: pytest.fail("the row is still used"))
    out = alc._archive_on_cortex(cur, "s-held", "superseded", None)
    assert out["kept"] is True and sent == [("https://c/v1/sources/c-uuid-1", {"visibility": "shared"})]


def test_archiving_the_last_user_deletes_by_the_cortex_id(cur, monkeypatch):
    from empirica.cli.command_handlers import artifact_log_commands as alc
    from empirica.cli.command_handlers import sources_reconcile_commands as sr

    cur.execute("UPDATE epistemic_sources SET cortex_uuid = 'c-other' WHERE id = 's-held'")
    deleted, listed = [], [{"source_id": "c-other"}]
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(sr, "_catalogue_answer", lambda url, key, root=None: listed)
    monkeypatch.setattr(
        alc, "_push_source_archive_to_cortex", lambda cid, r, t: deleted.append(cid) or {"synced": True}
    )
    alc._archive_on_cortex(cur, "s-held", "user_deleted", None)
    assert deleted == ["c-other"]  # Cortex's id, not the local one
    listed[:] = [{"source_id": "s-held"}]  # an old copy of a store carries Cortex's ids of another practice too
    assert alc._archive_on_cortex(cur, "s-held", "user_deleted", None)["kept"] is True and deleted == ["c-other"]


def test_the_catalogue_asked_is_the_one_of_the_store_not_of_the_folder(tmp_path, monkeypatch):
    """With a transaction open in one practice and the shell in another, the other practice's catalogue was asked."""
    import sqlite3

    from empirica.cli.command_handlers import artifact_log_commands as alc

    store = tmp_path / "a" / ".empirica" / "sessions" / "sessions.db"
    store.parent.mkdir(parents=True)
    conn = sqlite3.connect(store)
    assert alc._store_root(conn.cursor()) == tmp_path / "a"
    assert alc._store_root(sqlite3.connect(":memory:").cursor()) is None
    conn.close()


def test_a_source_never_on_cortex_is_not_sent(cur, monkeypatch):
    from empirica.cli.command_handlers import artifact_log_commands as alc

    cur.execute("UPDATE epistemic_sources SET visibility = 'local' WHERE id = 's-never'")  # a local source never synced
    monkeypatch.setattr(alc, "_push_source_archive_to_cortex", lambda *a: pytest.fail("never on Cortex"))
    assert alc._archive_on_cortex(cur, "s-never", "user_deleted", None) is None


def test_a_visibility_edit_on_an_archived_source_stays_local(cur, monkeypatch):
    cur.execute("UPDATE epistemic_sources SET archived = 1 WHERE id = 's-held'")
    monkeypatch.setattr(gc, "_patch_json", lambda *a: pytest.fail("archived: nothing to tell Cortex"))
    assert gc._source_visibility_to_cortex(cur, "s-held", "shared") is None


def _older_source(cur, monkeypatch, listed, answer=None):
    """Archive 's-never' (shared, no cortex_uuid) with this practice's catalogue holding ``listed``: (result, ids archived)."""
    from empirica.cli.command_handlers import artifact_log_commands as alc
    from empirica.cli.command_handlers import sources_reconcile_commands as sr

    deleted = []
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "tok"))
    monkeypatch.setattr(sr, "_catalogue_answer", lambda url, key, root=None: listed)
    monkeypatch.setattr(
        alc, "_push_source_archive_to_cortex", lambda cid, r, t: deleted.append(cid) or answer or {"synced": True}
    )
    return alc._archive_on_cortex(cur, "s-never", "user_deleted", None), deleted


def test_an_older_shared_source_of_this_practice_is_archived_by_its_local_id(cur, monkeypatch):
    assert _older_source(cur, monkeypatch, [{"source_id": "s-never"}]) == ({"synced": True}, ["s-never"])


def test_another_practices_source_is_left_alone_on_cortex(cur, monkeypatch):
    """Two stores can hold one id. Archiving it in one took eight of the other practice's sources off Cortex (2026-12-08)."""
    out, deleted = _older_source(cur, monkeypatch, [{"source_id": "something-else"}])
    assert deleted == [] and out["synced"] is True and "does not list the source" in out["hint"]


def test_a_catalogue_that_cannot_be_read_archives_nothing_and_says_so(cur, monkeypatch):
    out, deleted = _older_source(cur, monkeypatch, None)
    assert deleted == [] and out["synced"] is False and "not archived on Cortex" in out["error"]


def test_one_gone_meanwhile_is_not_a_failure(cur, monkeypatch):
    assert _older_source(cur, monkeypatch, [{"id": "s-never"}], {"synced": False, "status": 404}) == (None, ["s-never"])


def test_in_a_list_longer_than_one_answer_being_listed_is_proof_and_not_being_listed_is_not(cur, monkeypatch):
    page = {"sources": [{"source_id": "s-never"}], "has_more": True}
    assert _older_source(cur, monkeypatch, page) == ({"synced": True}, ["s-never"])
    out, deleted = _older_source(cur, monkeypatch, {"sources": [{"source_id": "x"}], "has_more": True})
    assert deleted == [] and out["synced"] is False and "more sources there than one answer lists" in out["error"]


def test_a_kept_row_whose_tier_could_not_be_set_is_printed_as_a_failure(capsys):
    from empirica.cli.command_handlers import artifact_log_commands as alc

    alc._print_cortex_outcome({"synced": False, "kept": True, "error": "HTTP 500", "hint": "it shows local"})
    out = capsys.readouterr().out
    assert "HTTP 500" in out and "it shows local" not in out
    alc._print_cortex_outcome({"synced": True, "kept": True, "hint": "it shows local"})
    assert "it shows local" in capsys.readouterr().out
