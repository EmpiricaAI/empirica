"""1.18.2 sweep fixes: browser and Cortex-scrape reads reach the hook, without their query strings; the 'error' check
verdict leaves the review columns too (migration 084)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from empirica.core import source_prompt as sp
from empirica.data.migrations import migrations as m

ROOT = Path(__file__).resolve().parents[1]


def test_the_hook_matcher_covers_every_tool_read_from_tool_reads():
    templ = json.loads((ROOT / "empirica/plugins/claude-code-integration/templates/settings-hooks.json").read_text())
    matchers = [h.get("matcher", "") for hooks in templ.get("hooks", {}).values() for h in hooks]
    source_prompt = [mt for mt in matchers if "WebFetch" in mt and "Artifact" in mt]
    assert source_prompt, "source-prompt matcher not found"
    for tool in ("mcp__claude-in-chrome__navigate", "mcp__cortex__scrape_url"):
        assert tool in source_prompt[0].split("|")
    setup = (ROOT / "empirica/cli/command_handlers/setup_claude_code.py").read_text()
    assert "mcp__claude-in-chrome__navigate|mcp__cortex__scrape_url" in setup


def test_browser_and_scrape_reads_drop_query_and_fragment():
    url = "https://app.example/callback?code=SECRET&state=x#token=abc"
    # credential parameters and a credential fragment go; other parameters stay, so pages stay distinct (second pass)
    assert sp.read_from_tool("mcp__claude-in-chrome__navigate", {"url": url}) == "https://app.example/callback?state=x"
    assert sp.read_from_tool("mcp__cortex__scrape_url", {"url": url}) == "https://app.example/callback?state=x"
    assert sp.read_from_tool("mcp__claude-in-chrome__navigate", {"url": "chrome://settings"}) is None


def test_migration_084_moves_the_error_verdict_out_of_review():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, last_reviewed_at, review_verdict TEXT, last_checked_at TEXT, "
                 "check_verdict TEXT)")  # fmt: skip
    conn.executemany("INSERT INTO epistemic_sources VALUES (?, ?, ?, NULL, NULL)",
                     [("e", "2026-12-01T00:00:00+00:00", "error"), ("v", 1.0, "valid")])  # fmt: skip
    m.migration_084_check_verdict_error(conn.cursor())
    rows = {r[0]: r[1:] for r in conn.execute("SELECT id, review_verdict, check_verdict FROM epistemic_sources")}
    assert rows["e"] == (None, "error") and rows["v"] == ("valid", None)
    assert any(name == "084_check_verdict_error" for name, *_ in m.ALL_MIGRATIONS)
    assert "error" in m.CHECK_VERDICTS
