"""memory-report --output json carries the Claude Code memory section the human output shows (goal a299944e).

It was attached to the result after the JSON had already been printed, so the JSON never had it.
"""

from __future__ import annotations

import argparse
import json

from empirica.cli.command_handlers import memory_commands as mc


def test_the_json_report_carries_cc_memory(monkeypatch, capsys):
    stats = {"memory_dir": "/m", "file_count": 2, "files": [{"name": "a.md"}, {"name": "promoted_b.md"}]}
    monkeypatch.setattr(mc, "_cc_memory_stats", lambda: stats)
    mc.handle_memory_report_command(argparse.Namespace(session_id="test-memory-report", output="json", verbose=False))
    out = json.loads(capsys.readouterr().out)
    assert out["cc_memory"] == stats


def test_the_human_report_still_shows_it(monkeypatch, capsys):
    stats = {"memory_dir": "/m", "file_count": 2, "files": [{"name": "a.md"}, {"name": "promoted_b.md"}]}
    monkeypatch.setattr(mc, "_cc_memory_stats", lambda: stats)
    mc.handle_memory_report_command(argparse.Namespace(session_id="test-memory-report", output="human", verbose=False))
    text = capsys.readouterr().out
    assert "Claude Code Memory Layer" in text and "Promoted:    1" in text and "Manual files: 1" in text
