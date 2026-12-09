"""Relevance bands and importance groups (goal 17ef026d): relevance is measured over 90 days (active, dormant, unused)
from citations, reads and opens; sources are grouped by folder so a person confirms importance per group, and at most
four groups are asked per gardening pass, starting where predicted importance and measured use disagree."""

from __future__ import annotations

import json
import sqlite3
import time

import pytest

from empirica.core import source_importance as si
from empirica.core import source_prompt as sp
from empirica.core import web_sources as ws

DAY = 86400.0


@pytest.fixture
def practice(tmp_path, monkeypatch):
    reads = tmp_path / "reads"
    reads.mkdir()
    monkeypatch.setattr(sp, "_dir", lambda: reads)
    monkeypatch.setattr(ws, "_empirica_home", lambda: tmp_path)
    root = tmp_path / "p"
    for folder in ("brand", "leads/acme", "leads/beta", "briefs"):
        (root / folder).mkdir(parents=True)
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, archived INT DEFAULT 0, "
        "importance TEXT, importance_confirmed INT DEFAULT 0)"
    )
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT, created_at TEXT)")
    rows = [
        ("b1", "brand/tokens.css", "core", 0), ("b2", "brand/index.md", "core", 0),
        ("l1", "leads/acme/proposal.md", "peripheral", 0), ("l2", "leads/beta/email.md", "peripheral", 0),
        ("r1", "briefs/a.md", None, 0), ("r2", "briefs/b.md", "supporting", 1),
        ("w1", "https://docs.vendor.io/x", "supporting", 0),
    ]  # fmt: skip
    for sid, loc, imp, conf in rows:
        conn.execute(
            "INSERT INTO epistemic_sources (id, title, source_url, importance, importance_confirmed) VALUES (?,?,?,?,?)",
            (sid, sid, loc, imp, conf),
        )
        if not loc.startswith("http"):
            (root / loc).write_text("x")
    now = time.time()

    def read(ref, ago_days):
        with (reads / "conv.jsonl").open("a") as f:
            f.write(json.dumps({"ts": now - ago_days * DAY, "kind": "read", "ref": ref, "cwd": str(root)}) + "\n")

    def cite(sid, ago_days):
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now - ago_days * DAY))
        conn.execute("INSERT INTO artifact_edges VALUES ('f', ?, 'sourced_from', ?)", (sid, stamp))

    return root, conn, read, cite, now


def test_bands_come_from_citations_and_reads_over_ninety_days(practice):
    root, conn, read, cite, now = practice
    cite("b1", 10)  # cited recently: active
    cite("b2", 200)  # cited long ago, nothing since: dormant
    read(str(root / "leads/acme/proposal.md"), 5)  # opened recently: active
    read("https://docs.vendor.io/x", 120)  # read only long ago: dormant
    bands = si.relevance_bands(conn, root, now=now)
    assert bands == {"b1": "active", "b2": "dormant", "l1": "active", "l2": "unused", "r1": "unused",
                     "r2": "unused", "w1": "dormant"}  # fmt: skip


def test_groups_are_folders_and_web_pages_with_levels_and_bands(practice):
    root, conn, _read, cite, now = practice
    cite("b1", 10)
    groups = {g["group"]: g for g in si.importance_groups(conn, root, now=now)}
    assert set(groups) == {"brand", "leads", "briefs", "web pages"}
    brand = groups["brand"]
    assert brand["count"] == 2 and brand["predicted"] == "core" and brand["unconfirmed"] == 2
    assert brand["bands"] == {"active": 1, "dormant": 0, "unused": 1} and sorted(brand["ids"]) == ["b1", "b2"]
    assert groups["briefs"]["unconfirmed_ids"] == ["r1"]  # r2 is confirmed already


def test_at_most_four_groups_are_asked_disagreement_first(practice):
    root, conn, read, _cite, now = practice
    read(str(root / "leads/acme/proposal.md"), 5)  # a predicted-peripheral group in use: disagreement
    ask = si.groups_to_ask(si.importance_groups(conn, root, now=now), limit=4)
    assert ask[0]["group"] in ("leads", "brand")  # both disagree: core unused, peripheral used
    assert {a["group"] for a in ask[:2]} == {"leads", "brand"} and len(ask) <= 4
    assert all(a["unconfirmed"] for a in ask) and "why" in ask[0]


def test_confirmed_groups_are_not_asked_again(practice):
    root, conn, _read, _cite, now = practice
    conn.execute("UPDATE epistemic_sources SET importance_confirmed = 1")
    assert si.groups_to_ask(si.importance_groups(conn, root, now=now)) == []
