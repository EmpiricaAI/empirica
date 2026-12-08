"""Web pages fetched in a transaction are ranked as source candidates at POSTFLIGHT (goal 34b9961d, David 2026-12-08):
129 pages fetched across practices in five days, 0 registered. Not every page is a source; measured signals rank them
and the practitioner links or skips. A page that is already a source is not a candidate."""

from __future__ import annotations

import json
import sqlite3

import pytest

from empirica.core import source_prompt as sp
from empirica.core import web_sources as ws

T0 = 1_800_000_000.0


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "_dir", lambda: tmp_path)

    def read(conv, url, ts):
        with (tmp_path / f"{conv}.jsonl").open("a") as f:
            f.write(json.dumps({"ts": ts, "kind": "read", "ref": url}) + "\n")

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT, title TEXT)")
    conn.execute(
        "CREATE TABLE project_findings (id TEXT, finding TEXT, session_id TEXT, created_timestamp REAL, "
        "epistemic_source TEXT, impact REAL)"
    )
    conn.execute(
        "CREATE TABLE decisions (id TEXT, choice TEXT, session_id TEXT, created_timestamp REAL, epistemic_source TEXT)"
    )
    return conn, read


def test_a_page_read_just_before_a_search_finding_ranks_first_with_its_reasons(world):
    conn, read = world
    read("conv", "https://example.com/blog/post", T0 + 10)
    read("conv", "https://docs.vendor.io/api/limits", T0 + 20)
    read("other-conv", "https://docs.vendor.io/api/limits", T0 - 86400)  # read in another conversation too
    conn.execute(
        "INSERT INTO project_findings VALUES ('f-1', 'Rate limit is 60/min', 'sess', ?, 'search', 0.8)", (T0 + 300,)
    )
    out = ws.candidates(conn, "conv", "sess", since=T0, now=T0 + 3600)
    assert [c["url"] for c in out] == ["https://docs.vendor.io/api/limits", "https://example.com/blog/post"]
    top = out[0]
    assert top["near"]["id"] == "f-1"
    assert set(top["reasons"]) >= {
        "just_before_claim",
        "search_tagged",
        "high_impact",
        "read_elsewhere",
        "reference_page",
    }
    cmd = json.loads(top["command"].split("<<'EOF'\n", 1)[1].rsplit("\nEOF", 1)[0])
    assert cmd["edges"] == [{"from": "f-1", "to": "s1", "relation": "sourced_from"}]
    assert cmd["nodes"][0]["data"]["visibility"] == "shared"  # online pages are already public (a7e2f353)


def test_registered_pages_claude_links_searches_and_pages_before_the_window_are_not_candidates(world):
    conn, read = world
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'https://known.org/a', NULL, 'Known')")
    read("conv", "https://known.org/a", T0 + 5)
    read("conv", "https://claude.ai/artifact/abc", T0 + 6)
    read("conv", "search:rate limits", T0 + 7)
    read("conv", "https://old.example/page", T0 - 50)
    assert ws.candidates(conn, "conv", "sess", since=T0, now=T0 + 60) == []


def test_a_page_with_nothing_after_it_still_lists_but_ranks_below(world):
    conn, read = world
    read("conv", "https://a.example/x", T0 + 1)
    read("conv", "https://a.example/x", T0 + 2)  # fetched twice
    read("conv", "https://b.example/y", T0 + 3)
    out = ws.candidates(conn, "conv", "sess", since=T0, now=T0 + 60)
    assert [c["url"] for c in out] == ["https://a.example/x", "https://b.example/y"]
    assert "fetched_again" in out[0]["reasons"] and out[1]["near"] is None
    assert "<artifact id>" in out[1]["command"]  # nothing to link yet: the practitioner names the artifact


def test_a_browser_read_is_recorded_as_one_that_may_need_signing_in():
    assert sp.read_from_tool("mcp__claude-in-chrome__navigate", {"url": "https://mail.example/inbox"}) == (
        "https://mail.example/inbox"
    )
    assert sp.read_from_tool("mcp__cortex__scrape_url", {"url": "https://x.example"}) == "https://x.example"


def test_postflight_attaches_candidates_and_survives_a_failure(monkeypatch, capsys):
    import empirica.core.web_sources as wsm
    from empirica.cli.command_handlers import _workflow_postflight as wp

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(":memory:")
            self.conn.execute("CREATE TABLE reflexes (session_id TEXT, phase TEXT, timestamp REAL)")
            self.conn.execute("INSERT INTO reflexes VALUES ('sess', 'PREFLIGHT', 100.0)")

        def close(self):
            pass

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    monkeypatch.setattr(
        wsm,
        "postflight_candidates",
        lambda conn, sid, since: [{"url": "https://x.example", "reasons": [], "near": None}] if since == 100.0 else [],
    )
    result: dict = {"ok": True}
    wp._attach_web_source_candidates(result, "sess", "human")
    assert result["web_source_candidates"][0]["url"] == "https://x.example"
    assert "https://x.example" in capsys.readouterr().err

    def boom(*a):
        raise RuntimeError("nope")

    monkeypatch.setattr(wsm, "postflight_candidates", boom)
    result = {"ok": True}
    wp._attach_web_source_candidates(result, "sess", "json")  # postflight_candidates never raises; even so, no crash


def test_in_a_browsing_session_the_page_the_claim_names_ranks_first(world):
    conn, read = world
    read("conv", "https://www.scaleway.com/en/gpu-instances/", T0 + 10)
    read("conv", "https://www.othercloud.example/offers", T0 + 20)
    read("conv", "https://www.thirdhost.example/", T0 + 30)
    conn.execute(
        "INSERT INTO decisions VALUES ('d-1', 'Host the pilot on Scaleway L4 instances', 'sess', ?, 'search')",
        (T0 + 600,),
    )
    out = ws.candidates(conn, "conv", "sess", since=T0, now=T0 + 3600)
    assert out[0]["url"] == "https://www.scaleway.com/en/gpu-instances/" and "named_in_claim" in out[0]["reasons"]
    assert all("named_in_claim" not in c["reasons"] for c in out[1:])
