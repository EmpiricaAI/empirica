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


def test_the_hint_skips_global_options():
    parser = cli_core.create_argument_parser()
    assert cli_core._first_command_word(parser, ["--verbose", "goal-list"]) == "goal-list"
    assert cli_core._first_command_word(parser, ["-v", "fl", "x"]) == "fl"
    assert cli_core._first_command_word(parser, ["--version"]) == ""


def test_a_skill_empirica_did_not_install_is_never_pruned(tmp_path: Path):
    """Second pass #3: with an ownership manifest, only skills Empirica installed can be pruned, whatever their name."""
    import json

    source, installed = tmp_path / "src", tmp_path / "inst"
    (source / "skills").mkdir(parents=True)
    for name in ("services-audit-cron", "agent-spawn"):
        (installed / "skills" / name).mkdir(parents=True)
    manifest = {"owner": "empirica", "version": "1.17.23", "skills": {"services-audit-cron": {}}}
    (installed / "skills" / ".empirica-skills.json").write_text(json.dumps(manifest))
    pruned = scc._prune_retired_skills(source, installed)
    assert pruned == ["services-audit-cron"]  # agent-spawn is a removed name, but a skill Empirica never installed
    assert (installed / "skills" / "agent-spawn").is_dir()


def test_help_and_version_win_over_the_hint(capsys):
    with pytest.raises(SystemExit) as exc:
        cli_core.main(["--version", "goal-list"])
    out = capsys.readouterr()
    assert exc.value.code == 0 and "was removed" not in out.err


def test_a_combined_short_help_flag_wins_over_the_hint(capsys):
    with pytest.raises(SystemExit) as exc:
        cli_core.main(["-hv", "goal-list"])
    assert exc.value.code == 0 and "was removed" not in capsys.readouterr().err


def test_plugin_sync_keeps_the_skill_manifest_current(tmp_path: Path):
    import json

    source, installed = tmp_path / "src", tmp_path / "inst"
    (source / "skills" / "new-skill").mkdir(parents=True)
    (source / "skills" / "new-skill" / "SKILL.md").write_text("---\nname: new-skill\n---\n")
    (installed / "skills").mkdir(parents=True)
    scc._sync_plugin_files_in_place(source, installed)
    manifest = json.loads((installed / "skills" / ".empirica-skills.json").read_text())
    assert "new-skill" in manifest["skills"]
