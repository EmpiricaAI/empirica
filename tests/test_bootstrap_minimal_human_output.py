"""`project-bootstrap --depth minimal` printed "Project bootstrap error: 'incomplete_work'" and exited 1: the minimal
filter drops keys the human formatter read by subscript (found in the 1.20.0 release prep; present since 1.19.2)."""

from __future__ import annotations

from unittest.mock import MagicMock

from empirica.cli.command_handlers import project_bootstrap_formatter as fmt

# What the minimal filter keeps (session_database: depth == "minimal"); everything it pops is absent.
MINIMAL = {
    "project": {"name": "lab", "description": "", "repos": [], "total_sessions": 0},
    "last_activity": {"summary": "", "next_focus": ""},
    "findings": [],
    "unknowns": [],
    "dead_ends": [],
    "decisions": [],
    "mistakes_to_avoid": [],
    "assumptions": [],
    "goals": [],
    "active_goals": [],
    "reference_docs": [],
}


def test_minimal_depth_renders_without_the_keys_it_drops(capsys):
    fmt._format_human_output("P", dict(MINIMAL), MagicMock(), None, None)
    assert "lab" in capsys.readouterr().out
