"""Gardening web sources (goal 34b9961d): sources-check lists pages this practice keeps reading that are not sources,
and reports how many POSTFLIGHT candidates were later linked, by score band, so the ranking weights can be fitted on
evidence instead of guessed."""

from __future__ import annotations

import json
import sqlite3
import time

import pytest

from empirica.core import source_prompt as sp
from empirica.core import web_sources as ws


@pytest.fixture
def home(tmp_path, monkeypatch):
    reads = tmp_path / "source_prompt"
    reads.mkdir()
    monkeypatch.setattr(sp, "_dir", lambda: reads)
    monkeypatch.setattr(ws, "_empirica_home", lambda: tmp_path)
    root = tmp_path / "practice"
    root.mkdir()
    (tmp_path / "active_work_conv-old.json").write_text(json.dumps({"project_path": str(root)}))
    (tmp_path / "active_work_conv-elsewhere.json").write_text(json.dumps({"project_path": str(tmp_path / "other")}))
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, source_url TEXT, canonical_path TEXT, title TEXT)")

    def read(conv, url, cwd=None):
        e = {"ts": time.time(), "kind": "read", "ref": url}
        if cwd:
            e["cwd"] = cwd
        with (reads / f"{conv}.jsonl").open("a") as f:
            f.write(json.dumps(e) + "\n")

    return root, conn, read


def test_pages_this_practice_keeps_reading_are_listed_unless_registered(home):
    root, conn, read = home
    read("conv-old", "https://docs.a.io/x")  # mapped to the practice by its active_work file
    read("conv-new", "https://docs.a.io/x", cwd=str(root / "sub"))  # mapped by the recorded working folder
    for _ in range(3):
        read("conv-new", "https://b.example/p", cwd=str(root))  # three reads in one conversation
    read("conv-new", "https://once.example/", cwd=str(root))
    read("conv-elsewhere", "https://docs.a.io/x")  # another practice's conversation: not counted
    read("conv-elsewhere", "https://c.example/z")
    read("conv-elsewhere", "https://c.example/z")
    read("conv-elsewhere", "https://c.example/z")
    out = ws.recurring_unregistered(conn, root)
    assert [(r["url"], r["conversations"], r["reads"]) for r in out] == [
        ("https://docs.a.io/x", 2, 2),
        ("https://b.example/p", 1, 3),
    ]
    assert "source-add --url" in out[0]["command"] and "--visibility shared" in out[0]["command"]
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'https://docs.a.io/x', NULL, 'A')")
    assert [r["url"] for r in ws.recurring_unregistered(conn, root)] == ["https://b.example/p"]


def test_shown_candidates_are_recorded_and_their_later_linking_is_measured_by_band(home):
    root, conn, _read = home
    shown = [
        {"url": "https://hi.example/a", "score": 0.9, "reasons": ["named_in_claim"]},
        {"url": "https://hi.example/b", "score": 0.7, "reasons": ["named_in_claim"]},
        {"url": "https://lo.example/c", "score": 0.15, "reasons": ["before_claim"]},
    ]
    ws.record_shown(shown, "conv-new", root)
    ws.record_shown(shown[:1], "conv-new", root)  # shown again later: counted once
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'https://hi.example/a', NULL, 'A')")
    out = ws.candidate_outcomes(conn, root)
    assert out["shown"] == 3 and out["linked"] == 1
    assert out["by_band"] == {"0.6+": {"shown": 2, "linked": 1}, "<0.6": {"shown": 1, "linked": 0}}


def test_the_hook_records_the_working_folder_with_each_read():
    from pathlib import Path

    hook = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/source-prompt.py"
    assert 'cwd=payload.get("cwd")' in hook.read_text()


def test_the_candidate_count_is_a_practice_setting(tmp_path):
    (tmp_path / ".empirica").mkdir()
    assert ws.candidate_count(tmp_path) == 3
    (tmp_path / ".empirica" / "project.yaml").write_text("sources:\n  web_candidates: 10\n")
    assert ws.candidate_count(tmp_path) == 10
    (tmp_path / ".empirica" / "project.yaml").write_text("sources:\n  web_candidates: 900\n")
    assert ws.candidate_count(tmp_path) == 50
    (tmp_path / ".empirica" / "project.yaml").write_text("sources: [broken\n")
    assert ws.candidate_count(tmp_path) == 3 and ws.candidate_count(None) == 3
