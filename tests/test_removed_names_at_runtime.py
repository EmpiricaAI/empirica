"""Removed names are handled at runtime, not only in docs (1.18.0 sweep).

- Typing a removed command names its replacement instead of argparse's list of every command.
- The in-place plugin sync prunes skills Empirica retired, and keeps any other skill.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from empirica.cli import cli_core
from empirica.cli.command_handlers import setup_claude_code as scc


def test_a_removed_command_names_its_replacement():
    hint = cli_core._removed_command_hint("goal-list")
    assert hint and "removed in 1.18.0" in hint and "empirica goals-list" in hint and "UPGRADE_TO_1.18" in hint


def test_a_short_alias_is_matched_whole():
    assert "finding-log" in cli_core._removed_command_hint("fl")
    assert cli_core._removed_command_hint("finding-log") is None  # a live command is never hinted
    assert cli_core._removed_command_hint("--version") is None


def test_an_older_removal_does_not_point_at_the_1_18_guide():
    hint = cli_core._removed_command_hint("agent-spawn")
    assert hint and "1.12.24" in hint and "UPGRADE_TO_1.18" not in hint


def test_main_exits_with_the_hint(capsys):
    with pytest.raises(SystemExit) as exc:
        cli_core.main(["goal-add-task"])
    assert exc.value.code == 2 and "goals-add-task" in capsys.readouterr().err


def test_the_sync_prunes_retired_skills_only(tmp_path: Path):
    source, installed = tmp_path / "src", tmp_path / "inst"
    (source / "skills" / "source-show").mkdir(parents=True)
    for name in ("source-show", "message-cleanup", "services-audit-cron", "my-own-skill"):
        (installed / "skills" / name).mkdir(parents=True)
    pruned = scc._prune_retired_skills(source, installed)
    left = sorted(d.name for d in (installed / "skills").iterdir())
    assert sorted(pruned) == ["message-cleanup", "services-audit-cron"]
    assert left == ["my-own-skill", "source-show"]


def test_the_hint_reads_right_for_every_kind_of_entry():
    assert cli_core._removed_command_hint("session-close") == "`empirica session-close` does not exist; use POSTFLIGHT."
    assert (
        cli_core._removed_command_hint("refdoc-add") == "`empirica refdoc-add` was removed; use `empirica source-add`."
    )
