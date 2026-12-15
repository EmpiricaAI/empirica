"""goals-ready shows the ranked workload by default; the beads view only with --beads (David 2026-12-13, goal 275ab726)."""

from __future__ import annotations

from types import SimpleNamespace

from empirica.cli.cli_core import create_argument_parser
from empirica.cli.command_handlers import goal_commands as gc


def _args(*argv):
    return create_argument_parser().parse_args(["goals-ready", *argv])


def test_the_default_is_the_workload(monkeypatch):
    seen = []
    monkeypatch.setattr(gc, "_handle_workload", lambda args: seen.append("workload") or 0)
    assert gc.handle_goals_ready_command(_args()) == 0 and seen == ["workload"]
    assert gc.handle_goals_ready_command(_args("--workload")) == 0 and seen == ["workload", "workload"]


def test_beads_is_asked_for_and_never_reached_by_default(monkeypatch):
    calls = []

    class _Beads:
        def __init__(self):
            calls.append("beads")

        def is_available(self):
            return False

    monkeypatch.setattr("empirica.integrations.beads.BeadsAdapter", _Beads)
    monkeypatch.setattr(gc, "_handle_workload", lambda args: 0)
    gc.handle_goals_ready_command(_args())
    assert calls == [], "the default never touches beads"
    gc.handle_goals_ready_command(SimpleNamespace(**{**vars(_args("--beads")), "session_id": "S", "output": "json"}))
    assert calls == ["beads"]
