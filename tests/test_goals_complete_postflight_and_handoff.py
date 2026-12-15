"""goals-complete --run-postflight says what to run; --create-handoff works and uses the current session
(1.19, goal b7b089cf, task 91b8fd99)."""

from __future__ import annotations

from empirica.cli.command_handlers import goal_commands as gc


def test_run_postflight_points_at_postflight_submit():
    result: dict = {}
    gc._gc_run_postflight({"session_id": "S0", "objective": "o"}, result)
    assert result["postflight_started"] is False and "postflight-submit" in result["postflight_hint"]


def test_the_handoff_is_written_for_the_current_session(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "empirica.cli.command_handlers.handoff_commands.handle_handoff_create_command",
        lambda args: seen.update(session_id=args.session_id, summary=args.task_summary),
    )
    monkeypatch.setattr(
        "empirica.utils.session_resolver.InstanceResolver.session_id", staticmethod(lambda *a, **k: "S-now")
    )
    result: dict = {}
    gc._gc_create_handoff({"session_id": "S-created", "objective": "ship it"}, result)
    assert result["handoff_created"] is True and seen == {"session_id": "S-now", "summary": "Completed goal: ship it"}
