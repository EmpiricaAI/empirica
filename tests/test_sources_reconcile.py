"""Tests for `empirica sources-reconcile` — catalogue uuid adoption.

Covers the four phases against a fixture SQLite DB with mocked HTTP:
  1. Backfill: file-backed pre-050 rows get identity computed + persisted
  2. Discovery: degrades honestly when cortex is unreachable / unconfigured
  3. Matching: pairs by content_hash, skips already-reconciled rows
  4. Swap: PK + artifact_edges + archive_target_id + finding source_refs
     cascade in one transaction; dry-run never swaps; rejected pairs
     pass through untouched
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from empirica.cli.command_handlers.sources_reconcile_commands import (
    _backfill_identity,
    _discover_candidates,
    _propose_matches,
    _swap_source_id,
    handle_sources_reconcile_command,
)

PROJECT = str(uuid.uuid4())


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE epistemic_sources (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            session_id TEXT,
            source_type TEXT NOT NULL DEFAULT 'document',
            source_url TEXT,
            title TEXT NOT NULL,
            description TEXT,
            confidence REAL DEFAULT 0.5,
            epistemic_layer TEXT,
            discovered_by_ai TEXT,
            discovered_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            source_metadata TEXT,
            archived BOOLEAN DEFAULT 0,
            archive_target_id TEXT,
            visibility TEXT DEFAULT 'shared',
            content_hash TEXT,
            size_bytes INTEGER,
            canonical_path TEXT,
            mime_type TEXT,
            cortex_uuid TEXT
        );
        CREATE TABLE artifact_edges (
            from_id TEXT NOT NULL,
            to_id TEXT NOT NULL,
            relation TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            metadata TEXT
        );
        CREATE TABLE project_findings (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            source_refs TEXT
        );
    """)


class _FakeDB:
    def __init__(self, path):
        self.conn = sqlite3.connect(str(path))

    def close(self):
        self.conn.close()


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "sessions.db"
    conn = sqlite3.connect(str(path))
    _schema(conn)
    conn.commit()
    conn.close()
    fake = _FakeDB(path)
    yield fake
    fake.close()


def _insert_source(
    db,
    source_id,
    title="src",
    content_hash=None,
    canonical_path=None,
    source_url=None,
    archived=0,
    archive_target_id=None,
    metadata=None,
):
    db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, "
        "source_url, content_hash, canonical_path, archived, "
        "archive_target_id, source_metadata) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            source_id,
            PROJECT,
            "document",
            title,
            source_url,
            content_hash,
            canonical_path,
            archived,
            archive_target_id,
            json.dumps(metadata or {}),
        ),
    )
    db.conn.commit()


# ── Backfill ───────────────────────────────────────────────────────────


def test_backfill_computes_identity_for_file_backed_row(db, tmp_path):
    f = tmp_path / "doc.md"
    f.write_bytes(b"backfill me")
    sid = str(uuid.uuid4())
    _insert_source(db, sid, source_url=str(f))

    rows = [
        {
            "id": sid,
            "title": "src",
            "source_url": str(f),
            "content_hash": None,
            "size_bytes": None,
            "canonical_path": None,
            "mime_type": None,
            "source_metadata": "{}",
        }
    ]
    n = _backfill_identity(db, rows)
    assert n == 1
    assert rows[0]["content_hash"].startswith("sha256:")
    cur = db.conn.execute("SELECT content_hash, size_bytes FROM epistemic_sources WHERE id=?", (sid,))
    row = cur.fetchone()
    assert row[0].startswith("sha256:")
    assert row[1] == len(b"backfill me")


def test_backfill_skips_url_and_already_hashed(db):
    rows = [
        {
            "id": "a",
            "title": "url-row",
            "source_url": "https://x.example/d",
            "content_hash": None,
            "size_bytes": None,
            "canonical_path": None,
            "mime_type": None,
            "source_metadata": "{}",
        },
        {
            "id": "b",
            "title": "hashed",
            "source_url": None,
            "content_hash": "sha256:deadbeef",
            "size_bytes": 4,
            "canonical_path": "/x",
            "mime_type": None,
            "source_metadata": "{}",
        },
    ]
    assert _backfill_identity(db, rows) == 0


# ── Discovery degradation ──────────────────────────────────────────────


def test_discovery_skips_without_config():
    candidates, status = _discover_candidates(None, None, [])
    assert candidates == {}
    assert status == "skipped_no_cortex_config"


def test_discovery_skips_without_hashed_rows():
    rows = [{"content_hash": None}]
    _candidates, status = _discover_candidates("https://c.test", "k", rows)
    assert status == "skipped_no_hashed_rows"


def test_discovery_degrades_on_http_error():
    rows = [{"content_hash": "sha256:ab"}]
    err = urllib.error.HTTPError("u", 404, "nf", None, None)
    with patch(
        "empirica.cli.command_handlers.sources_reconcile_commands._http_json",
        side_effect=err,
    ):
        candidates, status = _discover_candidates("https://c.test", "k", rows)
    assert candidates == {}
    assert status == "unavailable_http_404"


def test_discovery_chunks_to_server_cap():
    """>500 hashed rows → multiple catalogue calls, results merged."""
    rows = [{"content_hash": f"sha256:{i:04d}"} for i in range(750)]
    calls = []

    def fake_http(url, key, method="GET", payload=None, timeout=15.0):
        calls.append(len(payload["content_hashes"]))
        return {"sources": [{"id": f"cat-{h}", "content_hash": h} for h in payload["content_hashes"][:2]]}

    with patch(
        "empirica.cli.command_handlers.sources_reconcile_commands._http_json",
        side_effect=fake_http,
    ):
        candidates, status = _discover_candidates("https://c.test", "k", rows)
    assert status == "ok"
    assert calls == [500, 250]
    assert len(candidates) == 4  # 2 merged from each chunk


def test_discovery_returns_candidates_by_hash():
    rows = [{"content_hash": "sha256:ab"}]
    with patch(
        "empirica.cli.command_handlers.sources_reconcile_commands._http_json",
        return_value={
            "sources": [
                {"id": "cat-1", "content_hash": "sha256:ab"},
                {"id": "cat-2", "content_hash": None},
            ]
        },
    ):
        candidates, status = _discover_candidates("https://c.test", "k", rows)
    assert status == "ok"
    assert candidates == {"sha256:ab": {"id": "cat-1", "content_hash": "sha256:ab"}}


# ── Matching ───────────────────────────────────────────────────────────


def test_propose_pairs_by_hash_and_skips_reconciled():
    rows = [
        {"id": "local-1", "content_hash": "sha256:aa", "canonical_path": "/a"},
        {"id": "cat-2", "content_hash": "sha256:bb", "canonical_path": "/b"},
        {"id": "local-3", "content_hash": None, "canonical_path": None},
    ]
    candidates = {
        "sha256:aa": {"id": "cat-1"},
        "sha256:bb": {"id": "cat-2"},  # already reconciled (same id)
    }
    proposed = _propose_matches(rows, candidates)
    assert len(proposed) == 1
    assert proposed[0]["local_uuid"] == "local-1"
    assert proposed[0]["cortex_uuid"] == "cat-1"
    assert proposed[0]["content_hash"] == "sha256:aa"


# ── Swap cascade ───────────────────────────────────────────────────────


def _seed_swap_graph(db, local_id):
    """Source cited by a finding, edged from a finding, superseding another."""
    finding_id = str(uuid.uuid4())
    db.conn.execute(
        "INSERT INTO project_findings (id, project_id, source_refs) VALUES (?,?,?)",
        (finding_id, PROJECT, json.dumps([local_id, "other-src"])),
    )
    db.conn.execute(
        "INSERT INTO artifact_edges (from_id, to_id, relation) VALUES (?,?,?)",
        (finding_id, local_id, "sourced_from"),
    )
    db.conn.execute(
        "INSERT INTO artifact_edges (from_id, to_id, relation) VALUES (?,?,?)",
        (local_id, "some-goal", "attached_to"),
    )
    old = str(uuid.uuid4())
    _insert_source(db, old, title="superseded", archived=1, archive_target_id=local_id)
    db.conn.commit()
    return finding_id, old


def test_swap_cascades_all_local_references(db):
    local_id, cortex_id = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_source(db, local_id, content_hash="sha256:aa")
    finding_id, superseded_id = _seed_swap_graph(db, local_id)

    with patch(
        "empirica.cli.command_handlers.sources_reconcile_commands._swap_workspace_entity_links",
        return_value="updated_0",
    ):
        result = _swap_source_id(db, PROJECT, local_id, cortex_id)

    assert result["swapped"] is True
    assert result["edges"] == 2
    assert result["archive_targets"] == 1
    assert result["finding_refs"] == 1

    cur = db.conn.execute("SELECT id FROM epistemic_sources WHERE id = ?", (cortex_id,))
    assert cur.fetchone() is not None
    cur = db.conn.execute("SELECT to_id FROM artifact_edges WHERE from_id = ?", (finding_id,))
    assert cur.fetchone()[0] == cortex_id
    cur = db.conn.execute("SELECT archive_target_id FROM epistemic_sources WHERE id = ?", (superseded_id,))
    assert cur.fetchone()[0] == cortex_id
    cur = db.conn.execute("SELECT source_refs FROM project_findings WHERE id = ?", (finding_id,))
    refs = json.loads(cur.fetchone()[0])
    assert cortex_id in refs and local_id not in refs and "other-src" in refs


def test_swap_missing_row_reports_error_without_partial_writes(db):
    result = _swap_source_id(db, PROJECT, "ghost", "cat-x")
    assert result["swapped"] is False
    assert "not found" in result["error"]


# ── Handler end-to-end (mocked HTTP) ───────────────────────────────────


def _make_args(**overrides):
    defaults = {
        "apply": False,
        "converge": False,
        "project_id": PROJECT,
        "cortex_url": "https://c.test",
        "api_key": "k",
        "output": "json",
        "verbose": False,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _run(db_fixture, args, capsys, catalogue, confirm):
    with (
        patch(
            "empirica.data.session_database.SessionDatabase",
            lambda *a, **kw: db_fixture,
        ),
        patch(
            "empirica.cli.command_handlers.sources_reconcile_commands._http_json",
            side_effect=[catalogue, confirm],
        ),
        patch(
            "empirica.cli.command_handlers.sources_reconcile_commands._swap_workspace_entity_links",
            return_value="updated_0",
        ),
    ):
        rc = handle_sources_reconcile_command(args)
    assert rc == 0
    return json.loads(capsys.readouterr().out)


def test_dry_run_confirms_but_never_swaps(db, capsys):
    local_id, cortex_id = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_source(db, local_id, content_hash="sha256:aa")
    db.close_real = db.close
    db.close = lambda: None  # handler closes; fixture needs it after

    out = _run(
        db,
        _make_args(apply=False),
        capsys,
        catalogue={"sources": [{"id": cortex_id, "content_hash": "sha256:aa"}]},
        confirm={"confirmed": [{"local_uuid": local_id, "cortex_uuid": cortex_id}], "rejected": []},
    )
    assert out["dry_run"] is True
    assert len(out["confirmed"]) == 1
    assert out["swapped"] == []
    cur = db.conn.execute("SELECT id FROM epistemic_sources WHERE id = ?", (local_id,))
    assert cur.fetchone() is not None  # untouched


def test_converge_swaps_confirmed_and_passes_rejected_through(db, capsys):
    """--apply --converge does the destructive PK-swap (opt-in one-uuid)."""
    l1, c1 = str(uuid.uuid4()), str(uuid.uuid4())
    l2, c2 = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_source(db, l1, content_hash="sha256:aa")
    _insert_source(db, l2, content_hash="sha256:bb")
    db.close = lambda: None

    out = _run(
        db,
        _make_args(apply=True, converge=True),
        capsys,
        catalogue={
            "sources": [
                {"id": c1, "content_hash": "sha256:aa"},
                {"id": c2, "content_hash": "sha256:bb"},
            ]
        },
        confirm={
            "confirmed": [{"local_uuid": l1, "cortex_uuid": c1}],
            "rejected": [{"local_uuid": l2, "cortex_uuid": c2, "reason": "hash_mismatch"}],
        },
    )
    assert out["dry_run"] is False
    assert out["mode"] == "converge"
    assert out["swapped"][0]["swapped"] is True
    assert out["aliased"] == []
    assert out["rejected"][0]["reason"] == "hash_mismatch"
    cur = db.conn.execute("SELECT id FROM epistemic_sources WHERE id IN (?,?)", (c1, l2))
    ids = {r[0] for r in cur.fetchall()}
    assert ids == {c1, l2}  # l1 swapped to c1; rejected l2 untouched


def test_apply_default_aliases_non_destructively(db, capsys):
    """Default --apply (no --converge) records the catalogue uuid as an ALIAS:
    the local PK is unchanged and cortex_uuid is set, so the daemon can resolve
    either id. No edge cascade, no Qdrant re-key (Unified Source Identity, A)."""
    l1, c1 = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_source(db, l1, content_hash="sha256:aa")
    db.close = lambda: None

    out = _run(
        db,
        _make_args(apply=True),  # no converge → alias mode
        capsys,
        catalogue={"sources": [{"id": c1, "content_hash": "sha256:aa"}]},
        confirm={"confirmed": [{"local_uuid": l1, "cortex_uuid": c1}], "rejected": []},
    )
    assert out["dry_run"] is False
    assert out["mode"] == "alias"
    assert out["swapped"] == []
    assert out["aliased"][0]["aliased"] is True
    row = db.conn.execute("SELECT id, cortex_uuid FROM epistemic_sources WHERE id = ?", (l1,)).fetchone()
    assert row[0] == l1  # local PK preserved (non-destructive)
    assert row[1] == c1  # cortex_uuid alias recorded


def test_the_reconcile_output_says_what_reached_cortex(db, capsys):
    """Through the handler (David 2026-12-21: we must KNOW shared sources reach Cortex): a stamped source Cortex does not
    list is reported absent, one it holds with a body is reported with text, in the JSON a person or a check reads."""
    held, lost = str(uuid.uuid4()), str(uuid.uuid4())
    for sid in (held, lost):
        _insert_source(db, sid, title=sid[:4])
        db.conn.execute("UPDATE epistemic_sources SET visibility='shared', cortex_uuid=? WHERE id=?", (sid, sid))
    db.conn.commit()
    db.close = lambda: None
    with patch(
        "empirica.cli.command_handlers.sources_reconcile_commands._catalogue_rows",
        return_value=[{"source_id": held, "visibility": "shared", "body_hash": "h"}],
    ):
        out = _run(db, _make_args(), capsys, catalogue={"sources": []}, confirm={"confirmed": [], "rejected": []})
    reach = out["reach"]
    assert reach["with_text"] == 1 and reach["registered_absent"] == 1 and reach["absent_ids"] == [lost]
    assert reach["scope_mismatch"] == 0
    # and when the catalogue cannot be read the output says so instead of reporting zeros
    with patch("empirica.cli.command_handlers.sources_reconcile_commands._catalogue_rows", return_value=None):
        out = _run(db, _make_args(), capsys, catalogue={"sources": []}, confirm={"confirmed": [], "rejected": []})
    assert out["reach"] is None


def test_the_register_backfill_sends_people_sources_and_marks_praxic_ones_and_never_local(db, capsys):
    """Behaviour, not a count of SQL text (R5 test review; the old test pinned how often a literal appeared): on a real store
    a 'people' source is registered with Cortex, a praxic one goes up flagged ai_generated, a local one never leaves."""
    from empirica.cli.command_handlers.sources_reconcile_commands import _run_register_shared_backfill

    ids = {k: str(uuid.uuid4()) for k in ("people", "praxic", "local")}
    for k, sid in ids.items():
        _insert_source(db, sid, title=k)
    db.conn.execute("UPDATE epistemic_sources SET visibility='people' WHERE id=?", (ids["people"],))
    db.conn.execute(
        "UPDATE epistemic_sources SET visibility='shared', epistemic_layer='praxic' WHERE id=?", (ids["praxic"],)
    )
    db.conn.execute("UPDATE epistemic_sources SET visibility='local' WHERE id=?", (ids["local"],))
    db.conn.commit()
    db.close = lambda: None
    sent = {}

    def fake_register(cortex_url, api_key, source_id, project_id, title, source_type, visibility, identity, **kw):
        sent[source_id] = {"visibility": visibility, "ai_generated": kw.get("ai_generated")}
        return {"registered": True, "uuid": source_id}

    with (
        patch("empirica.data.session_database.SessionDatabase", lambda *a, **kw: db),
        patch(
            "empirica.cli.command_handlers.projects_commands._resolve_cortex_config",
            return_value=("https://c.test", "k"),
        ),
        patch(
            "empirica.cli.command_handlers.artifact_log_commands._register_source_in_cortex", side_effect=fake_register
        ),
    ):
        assert _run_register_shared_backfill(_make_args(), PROJECT, "json") == 0
    assert sent[ids["people"]] == {"visibility": "people", "ai_generated": False}
    assert sent[ids["praxic"]] == {"visibility": "shared", "ai_generated": True}
    assert ids["local"] not in sent
    stamped = dict(db.conn.execute("SELECT id, cortex_uuid FROM epistemic_sources").fetchall())
    assert stamped[ids["people"]] == ids["people"] and stamped[ids["local"]] is None
