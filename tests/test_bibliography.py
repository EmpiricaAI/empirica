"""A bibliography for a goal or a document (goal e48f3a0f, research 2026-12-09): research's client deliverables need
every claim traceable to what was read, so each entry carries its number, title, address, the date it was read and the
snapshot's hash."""

from __future__ import annotations

import json
import sqlite3

import pytest

from empirica.core import bibliography as bib


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "practice"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, content_hash TEXT, "
        "discovered_at TEXT, source_metadata TEXT, archived INT DEFAULT 0)"
    )
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE project_findings (id TEXT, finding TEXT, goal_id TEXT)")
    conn.execute("CREATE TABLE decisions (id TEXT, choice TEXT, goal_id TEXT)")
    snap = json.dumps({"snapshot": {"fetched_at": 1796810400.0, "title": "Langdock pricing"}})
    rows = [
        ("s-lang", "Langdock pricing", "https://www.langdock.com/pricing", ".empirica/sources/web/ab.html",
         "sha256:" + "ab" * 32, "2026-12-09 10:00:00", snap),
        ("s-het", "Hetzner GPU servers", "https://www.hetzner.com/dedicated-rootserver/matrix-gpu/", None, None,
         "2026-12-03 09:00:00", None),
        ("s-study", "EC study", "deliverables/ec/study.md", "deliverables/ec/study.md", "sha256:" + "cd" * 32,
         "2026-12-05 12:00:00", None),
        ("s-unused", "Unused", "https://unused.example/", None, None, "2026-12-01 00:00:00", None),
    ]  # fmt: skip
    conn.executemany("INSERT INTO epistemic_sources VALUES (?, ?, ?, ?, ?, ?, ?, 0)", rows)
    conn.executemany(
        "INSERT INTO project_findings VALUES (?, ?, ?)", [("f1", "a", "G"), ("f2", "b", "G"), ("f3", "c", "OTHER")]
    )
    conn.execute("INSERT INTO decisions VALUES ('d1', 'x', NULL)")
    edges = [("f2", "s-het", "sourced_from", "2026-12-03 10:00:00"), ("f1", "s-lang", "sourced_from", "2026-12-09 11:00:00"),
             ("d1", "s-study", "sourced_from", "2026-12-06 00:00:00"), ("d1", "G", "attached_to", "2026-12-06 00:00:00"),
             ("f3", "s-unused", "sourced_from", "2026-12-07 00:00:00")]  # fmt: skip
    conn.executemany("INSERT INTO artifact_edges VALUES (?, ?, ?, ?)", edges)
    conn.commit()
    return root, conn


def test_a_goal_lists_what_its_artifacts_cite_in_order_of_first_citation(store):
    _root, conn = store
    entries = bib.for_goal(conn, "G")
    assert [e["id"] for e in entries] == ["s-het", "s-study", "s-lang"]  # attached_to counts as the goal's too
    lang = entries[2]
    assert lang["number"] == 3 and lang["read"] == "2026-12-09" and lang["snapshot"] == "sha256:abababab"
    assert entries[0]["read"] == "2026-12-03" and entries[0]["snapshot"] is None  # no snapshot: discovered date


def test_a_document_lists_the_registered_sources_it_mentions_in_order(store, tmp_path):
    root, conn = store
    doc = tmp_path / "report.md"
    doc.write_text(
        "Prices from https://www.langdock.com/pricing and see deliverables/ec/study.md; also https://x.example/"
    )
    assert [e["id"] for e in bib.for_document(conn, doc, root)] == ["s-lang", "s-study"]


def test_markdown_carries_every_field(store):
    _root, conn = store
    text = bib.render(bib.for_goal(conn, "G"), "markdown")
    assert text.splitlines()[2].startswith("3. Langdock pricing. https://www.langdock.com/pricing. Read 2026-12-09.")
    assert "Snapshot sha256:abababab." in text


def test_a_title_in_the_address_field_is_said_not_repeated(store):
    _root, conn = store
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s-t', 'Kaseya survey', 'Kaseya MSP pricing survey page', NULL, NULL, "
        "'2026-12-03 09:00:00', NULL, 0)"
    )
    conn.execute("INSERT INTO artifact_edges VALUES ('f1', 's-t', 'sourced_from', '2026-12-10 00:00:00')")
    entry = bib.for_goal(conn, "G")[-1]
    assert entry["address"] is None and "No address recorded." in bib.render([entry])
