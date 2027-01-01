"""Two commands no test ran (coverage round of 2027-01-01): onboard printed commands the parser refuses, and goals-mark-stale made up why."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
import sqlite3
import sys
from argparse import Namespace

from empirica.cli.cli_core import create_argument_parser
from empirica.cli.command_handlers.onboard import handle_onboard_command
from tests.practice_box import _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]


def _printed(text: str) -> list[str]:
    """The commands in the text, with its placeholders filled in and its comments gone."""
    found = re.findall(r"^\s*\$ (empirica .*)|^\d\. .*?: +(empirica .*)", text, re.M)
    plain = [re.sub(r"\s+#.*$", "", a or b).replace("<< 'EOF'", "") for a, b in found]
    return [re.sub(r"<[^>]*>", "x", line).strip() for line in plain if "<command>" not in line]


def test_every_command_onboard_prints_is_accepted(capsys):
    handle_onboard_command(Namespace(ai_id="lab"))
    commands = _printed(capsys.readouterr().out)
    assert len(commands) > 35
    parser, refused = create_argument_parser(), []
    for command in commands:
        said = io.StringIO()
        try:
            with contextlib.redirect_stderr(said), contextlib.redirect_stdout(io.StringIO()):
                parser.parse_args(shlex.split(command)[1:])
        except SystemExit as e:
            if e.code:
                refused.append((command, said.getvalue().strip().splitlines()[-1]))
    assert refused == []


def test_an_abandoned_goal_keeps_the_reason_somebody_gave(box):  # noqa: F811
    practice, run = box
    _preflight(run)

    def cli(*argv: str) -> dict:
        return json.loads(run(sys.executable, "-m", "empirica.cli.cli_core", *argv, "--output", "json").stdout)

    with sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db") as conn:
        session = conn.execute("SELECT session_id FROM sessions ORDER BY rowid DESC LIMIT 1").fetchone()[0]

        def why(goal: str) -> str:
            return conn.execute(
                "SELECT json_extract(goal_data, '$.abandoned_reason') FROM goals WHERE id = ?", (goal,)
            ).fetchone()[0]

        one, two = (cli("goals-create", "--objective", o, "--session-id", session)["goal_id"] for o in ("one", "two"))
        assert cli("goals-mark-stale", "--goal-id", one)["ok"] is True
        assert why(one) == "no reason given"
        cli("goals-mark-stale", "--goal-id", two, "--reason", "the client dropped it")
        assert cli("goals-mark-stale", "--goal-id", two)["ok"] is True
        assert why(two) == "the client dropped it"
        cli("goals-mark-stale", "--goal-id", two, "--reason", "replaced by one")
        assert why(two) == "replaced by one"
