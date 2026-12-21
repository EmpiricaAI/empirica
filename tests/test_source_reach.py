"""Do this practice's shared sources actually reach Cortex, with their text, at the scope they were shared at?

David 2026-12-21: 'the most important thing is that we know sources are actually making their way from practices to
cortex'. The local view said 'registered' for every stamped row; Cortex's catalogue lacked 8 of 58 and held text for 13.
reach_report compares the two and says what the local stamp cannot."""

from __future__ import annotations

import sqlite3

import pytest

import empirica.cli.command_handlers.sources_reconcile_commands as rc


def _store(*rows):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER, title TEXT, "
        "canonical_path TEXT)"
    )
    conn.executemany(
        "INSERT INTO epistemic_sources (id, cortex_uuid, visibility, archived, title) VALUES (?,?,?,?,?)", rows
    )
    return conn


def _remote(sid, visibility="shared", **kw):
    return {"source_id": sid, "visibility": visibility, **kw}


def test_every_state_is_counted_once():
    conn = _store(
        ("a", "a", "shared", 0, "has a body"),
        ("b", "b", "shared", 0, "title only"),
        ("c", "c", "shared", 0, "stamped, Cortex lacks it"),
        ("d", None, "shared", 0, "never registered"),
        ("e", "e", "shared", 0, "scope differs"),
        ("f", "f", "shared", 1, "archived: not checked"),
        ("g", None, "local", 0, "local: never expected"),
        ("h", "h", "people", 0, "people tier, text via chunks"),
    )
    remote = [
        _remote("a", body_hash="x", retained_at="2026-12-01"),
        _remote("b"),
        _remote("e", visibility="local", body_hash="y"),
        _remote("h", visibility="people", chunk_count=3),
    ]
    r = rc.reach_report(conn, remote)
    assert r["checked"] == 6  # a b c d e h
    assert (r["with_text"], r["title_only"], r["registered_absent"], r["unregistered"], r["scope_mismatch"]) == (
        3,
        1,
        1,
        1,
        1,
    )  # e has a body AND a wrong scope
    assert r["chunks_only"] == 1
    assert r["absent_ids"] == ["c"] and r["mismatches"] == [{"id": "e", "local": "shared", "cortex": "local"}]
    # every checked source falls in exactly one of the four reach states
    assert r["with_text"] + r["title_only"] + r["registered_absent"] + r["unregistered"] == r["checked"]


def test_nothing_is_claimed_when_cortex_could_not_be_read():
    assert rc.reach_report(_store(("a", "a", "shared", 0, "t")), None) is None


@pytest.mark.parametrize("vis", ["shared", "public", "people"])
def test_all_three_tiers_that_reach_cortex_are_checked(vis):
    r = rc.reach_report(_store(("a", "a", vis, 0, "t")), [])
    assert r["checked"] == 1 and r["registered_absent"] == 1


def test_a_local_or_archived_source_is_never_expected_on_cortex():
    r = rc.reach_report(_store(("a", None, "local", 0, "t"), ("b", "b", "shared", 1, "t")), [])
    assert r["checked"] == 0 and r["registered_absent"] == 0 and r["unregistered"] == 0


def test_the_report_is_read_only(tmp_path):
    conn = _store(("a", "a", "shared", 0, "t"))
    before = conn.execute("SELECT * FROM epistemic_sources").fetchall()
    rc.reach_report(conn, [])
    assert conn.execute("SELECT * FROM epistemic_sources").fetchall() == before


def test_the_human_report_names_what_did_not_arrive():
    text = "\n".join(
        rc._render_reach(rc.reach_report(_store(("c", "c", "shared", 0, "t"), ("d", None, "shared", 0, "t")), []))
    )
    assert "1 stamped but absent" in text and "1 never registered" in text and "c" in text.split("missing")[1]
    assert "not measured" in rc._render_reach(None)[0]
    clean = rc._render_reach(rc.reach_report(_store(("a", "a", "shared", 0, "t")), [_remote("a", body_hash="x")]))
    assert len(clean) == 1 and "1 with text" in clean[0]  # no warning lines when everything arrived


# ── a body that arrived can still be behind its file (workspace asked; core measured 3 of 13 on 2026-12-21) ──────────────


def _store_files(*rows):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER, canonical_path TEXT)"
    )
    conn.executemany("INSERT INTO epistemic_sources VALUES (?,?,?,?,?)", rows)
    return conn


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def test_a_body_older_than_its_file_is_reported_stale(tmp_path):
    fresh, edited, gone = tmp_path / "fresh.md", tmp_path / "edited.md", tmp_path / "gone.md"
    fresh.write_text("same")
    edited.write_text("edited after upload")
    conn = _store_files(
        ("a", "a", "shared", 0, str(fresh)),
        ("b", "b", "shared", 0, str(edited)),
        ("c", "c", "shared", 0, str(gone)),  # held on Cortex, local file deleted
        ("d", "d", "shared", 0, None),  # held on Cortex, never had a file here
    )
    remote = [
        _remote("a", body_hash=_sha("same")),
        _remote("b", body_hash=_sha("the text that was uploaded")),
        _remote("c", body_hash=_sha("x")),
        _remote("d", body_hash=_sha("y")),
    ]
    r = rc.reach_report(conn, remote)
    assert r["body_stale"] == 1 and r["stale_ids"] == ["b"]
    assert r["body_unchecked"] == 2  # no readable file to compare: said, not guessed fresh
    assert r["with_text"] == 4  # stale text still counts as arrived


def test_the_hash_is_compared_without_cortexs_sha256_prefix(tmp_path):
    f = tmp_path / "x.md"
    f.write_text("same")
    r = rc.reach_report(
        _store_files(("a", "a", "shared", 0, str(f))), [_remote("a", body_hash="sha256:" + _sha("same"))]
    )
    assert r["body_stale"] == 0 and r["body_unchecked"] == 0


def test_title_only_and_chunk_only_rows_are_never_called_stale(tmp_path):
    f = tmp_path / "x.md"
    f.write_text("anything")
    conn = _store_files(("a", "a", "shared", 0, str(f)), ("b", "b", "shared", 0, str(f)))
    r = rc.reach_report(conn, [_remote("a"), _remote("b", chunk_count=2)])
    assert r["body_stale"] == 0 and r["body_unchecked"] == 0  # there is no body_hash to compare against
