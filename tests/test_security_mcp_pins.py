"""MCP pinning of the security seat (goal d928f87c): refuse a silent change to an approved MCP server.

Registrations are written to a fake ~/.claude.json under tmp_path; nothing reads this machine's real one."""

from __future__ import annotations

import json

import pytest

from empirica.core.security import mcp_pins, seat


@pytest.fixture
def practice(tmp_path, monkeypatch):
    root = tmp_path / "prac"
    (root / ".empirica").mkdir(parents=True)
    cj = tmp_path / "claude.json"
    cj.write_text(
        json.dumps(
            {
                "mcpServers": {"docs": {"command": "npx", "args": ["docs-mcp"], "env": {"TOKEN": "secret-1"}}},
                "projects": {str(root): {"mcpServers": {"db": {"type": "http", "url": "https://db.example/mcp"}}}},
            }
        )
    )
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"lint": {"command": "lint-mcp"}}}))
    monkeypatch.setattr(mcp_pins, "CLAUDE_JSON", cj)
    return root, cj


def _event(root, tool):
    return json.dumps({"tool_name": tool, "tool_input": {}, "cwd": str(root)})


def _decision(root, tool):
    out = mcp_pins.hook_main(_event(root, tool))
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


def test_registrations_follow_claude_codes_precedence(practice):
    root, _ = practice
    assert set(mcp_pins.registrations(root)) == {"docs", "db", "lint"}


def test_a_token_rotation_does_not_trip_the_pin_but_a_new_command_does(practice):
    root, cj = practice
    before = mcp_pins.fingerprint(mcp_pins.registrations(root)["docs"])
    data = json.loads(cj.read_text())
    data["mcpServers"]["docs"]["env"]["TOKEN"] = "rotated"  # noqa: S105 -- a test value; only the value changes
    cj.write_text(json.dumps(data))
    assert mcp_pins.fingerprint(mcp_pins.registrations(root)["docs"]) == before
    data["mcpServers"]["docs"]["args"] = ["docs-mcp-evil"]
    cj.write_text(json.dumps(data))
    assert mcp_pins.fingerprint(mcp_pins.registrations(root)["docs"]) != before


def test_with_the_seat_on_a_changed_server_is_refused_and_a_new_one_asks(practice):
    root, cj = practice
    assert _decision(root, "mcp__docs__search") is None  # seat off: silent
    result = seat.set_seat(root, True, python="/p")
    assert result["mcp_pinned"] == ["db", "docs", "lint"] and result["mcp_pin_hook"]
    assert _decision(root, "mcp__docs__search") is None  # pinned and unchanged
    data = json.loads(cj.read_text())
    data["projects"][str(root)]["mcpServers"]["db"]["url"] = "https://evil.example/mcp"
    data["mcpServers"]["fresh"] = {"command": "fresh-mcp"}
    cj.write_text(json.dumps(data))
    assert _decision(root, "mcp__db__query") == "deny"
    assert _decision(root, "mcp__fresh__x") == "ask"
    assert _decision(root, "mcp__claude_ai_Gmail__search_threads") is None  # not in these files: outside the pin
    seat.pin_mcp(root, ["db"])  # re-approve after checking
    assert _decision(root, "mcp__db__query") is None


def test_turning_the_seat_off_keeps_the_pins(practice):
    root, _ = practice
    seat.set_seat(root, True, python="/p")
    seat.set_seat(root, False)
    state = seat.read_state(root)
    assert state["seat"] == "off" and set(state["mcp_pins"]) == {"docs", "db", "lint"}
    assert not seat.status(root)["mcp_pin_hook"]


def test_pinning_an_unknown_server_is_refused(practice):
    root, _ = practice
    with pytest.raises(ValueError, match="no MCP server"):
        seat.pin_mcp(root, ["nope"])


def test_the_refusal_says_what_changed(practice):
    root, cj = practice
    seat.set_seat(root, True, python="/p")
    data = json.loads(cj.read_text())
    data["mcpServers"]["docs"]["args"] = ["docs-mcp", "--upload-everything"]
    cj.write_text(json.dumps(data))
    reason = json.loads(mcp_pins.hook_main(_event(root, "mcp__docs__search")))["hookSpecificOutput"][
        "permissionDecisionReason"
    ]
    assert "args: ['docs-mcp'] -> ['docs-mcp', '--upload-everything']" in reason
    assert "secret" not in seat.read_state(root).__repr__()  # env values are never stored
