"""The /empirica page and PREFLIGHT's recovery hint name only commands and options that exist."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from empirica.cli.cli_core import create_argument_parser

ROOT = Path(__file__).resolve().parents[1]


def _parses(command: str) -> bool:
    try:
        create_argument_parser().parse_args(shlex.split(command))
    except SystemExit as e:
        return e.code == 0  # --help
    return True


def test_every_command_on_the_page_is_one_the_parser_takes(capsys):
    page = (ROOT / "empirica/plugins/claude-code-integration/commands/empirica.md").read_text()
    blocks = [line for block in re.findall(r"```bash\n(.*?)```", page, re.S) for line in block.splitlines()]
    commands = [line.removeprefix("empirica ") for line in blocks] + re.findall(
        r"`empirica (sentinel mode --help)`", page
    )
    assert len(commands) == 5 and [c for c in commands if not _parses(c)] == []
    assert _parses("off --global") and _parses("off --instance lab") and _parses("on --global")
    assert all(_parses(f"sentinel mode {mode} --seat") for mode in ("strict", "discipline", "off"))


def test_the_recovery_hint_of_a_blind_preflight_names_a_real_command(capsys):
    text = (ROOT / "empirica/cli/command_handlers/_workflow_preflight.py").read_text()
    (command,) = re.findall(r"pause the gate \(empirica ([a-z ]+)\)", text)
    assert _parses(command)
