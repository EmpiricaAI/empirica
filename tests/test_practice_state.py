"""A practice's declared state (practice-states spec v1.0, goal 512d7727)."""

from __future__ import annotations

from datetime import date

import pytest

from empirica.core import practice_state as ps


def test_nothing_declared_is_active_and_a_declaration_round_trips(tmp_path):
    f = tmp_path / "practice-state.yaml"
    assert ps.state_of("lab", path=f) == {
        "state": "active",
        "until": None,
        "reason": None,
        "pinned": False,
        "declared": False,
    }
    ps.set_state("lab", "dormant", until="2027-01-31", reason="parked", pinned=True, path=f)
    got = ps.state_of("lab", path=f, today=date(2027, 1, 1))
    assert got["state"] == "dormant" and got["until"] == "2027-01-31" and got["reason"] == "parked" and got["pinned"]
    assert ps.state_of("lab", path=f, today=date(2027, 2, 1))["state"] == "active"  # until has passed
    ps.set_state("lab", "standby", path=f)
    assert ps.state_of("lab", path=f)["pinned"] is True  # pinned is kept unless changed


def test_bad_input_is_refused_and_a_broken_file_reads_as_active(tmp_path):
    f = tmp_path / "practice-state.yaml"
    with pytest.raises(ValueError):
        ps.set_state("lab", "asleep", path=f)
    with pytest.raises(ValueError):
        ps.set_state("lab", "dormant", until="next week", path=f)
    f.write_text(":: not yaml [")
    assert ps.state_of("lab", path=f)["state"] == "active"


def _load_session_init():
    import importlib.util
    import sys
    from pathlib import Path

    hooks = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    sys.path.insert(0, str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("session_init_practice_state", hooks / "session-init.py")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    return mod


def test_session_start_in_a_dormant_practice(tmp_path, monkeypatch):
    """Headless: no bootstrap context. Interactive: a pane opened by hand, which makes the practice active."""
    from pathlib import Path

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    si = _load_session_init()
    assert si._dormant_headless_run("lab") is False  # nothing declared
    ps.set_state("lab", "dormant", reason="parked")
    monkeypatch.setattr(si, "_headless_run", lambda: True)
    assert si._dormant_headless_run("lab") is True
    assert ps.state_of("lab")["state"] == "dormant"  # a headless run does not wake it
    monkeypatch.setattr(si, "_headless_run", lambda: False)
    assert si._dormant_headless_run("lab") is False
    st = ps.state_of("lab")
    assert st["state"] == "active" and "opened here" in st["reason"]


def test_a_lone_state_word_sets_this_practices_state_and_flags_without_a_state_are_refused(
    tmp_path, monkeypatch, capsys
):
    """1.20.0 sweep: `practice state dormant` parsed as a practice named "dormant" and printed it active, exit 0."""
    import argparse

    from empirica.cli.command_handlers import practice_state_commands as cmd
    from empirica.cli.parsers.practice_parsers import add_practice_parsers
    from empirica.core import practice_state as ps

    monkeypatch.setattr(ps, "state_file", lambda: tmp_path / "practice-state.yaml")
    monkeypatch.setattr(cmd, "_this_practice", lambda: "lab")
    parser = argparse.ArgumentParser()
    add_practice_parsers(parser.add_subparsers(dest="command"))

    assert (
        cmd.handle_practice_state_command(parser.parse_args(["practice", "state", "dormant", "--until", "2999-01-01"]))
        == 0
    )
    assert ps.state_of("lab")["state"] == "dormant" and "dormant" not in ps.read_all()
    assert cmd.handle_practice_state_command(parser.parse_args(["practice", "state", "--reason", "x"])) == 1
    assert "need a state" in capsys.readouterr().err
