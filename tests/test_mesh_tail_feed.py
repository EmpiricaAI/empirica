"""`empirica mesh tail --feed <slug>` follows ~/.empirica/feeds/<slug>.log (goal a6a8be21; agreed with autonomy and
cortex 2026-12-21): the fleet-board monitor of Cortex's plugin, under the same allowlisted verb as the inbox."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import mesh_commands as mc
from empirica.core import cortex_plugin


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("CLAUDE_PID", raising=False)
    return tmp_path


def test_every_line_of_the_feed_is_passed_through(home, monkeypatch, capsys):
    seen = {}

    def follow(path, stop=None, **k):
        seen["path"] = path
        yield '{"event": "question_waiting"}\n'
        yield '{"event": "floor_item"}\n'

    monkeypatch.setattr("empirica.core.loop_scheduler.wake_tail.follow_from_end", follow)
    assert mc.handle_mesh_tail_command(SimpleNamespace(instance=None, here=False, feed="fleet-board")) == 0
    assert seen["path"] == home / ".empirica" / "feeds" / "fleet-board.log"
    assert capsys.readouterr().out.count("\n") == 2


@pytest.mark.parametrize("slug", ["../x", "a/b", "/etc/passwd", "Fleet", "", "x" * 41, "fleet board", "-x"])
def test_a_feed_name_is_a_plain_slug_never_a_path(home, monkeypatch, slug, capsys):
    monkeypatch.setattr("empirica.core.loop_scheduler.wake_tail.follow_from_end", lambda *a, **k: iter(()))
    assert mc.handle_mesh_tail_command(SimpleNamespace(instance=None, here=False, feed=slug)) == 1
    assert capsys.readouterr().out == ""


def test_feed_cannot_be_combined_with_an_instance_or_here(home, monkeypatch):
    monkeypatch.setattr("empirica.core.loop_scheduler.wake_tail.follow_from_end", lambda *a, **k: iter(()))
    assert mc.handle_mesh_tail_command(SimpleNamespace(instance="empirica", here=False, feed="fleet-board")) == 1
    assert mc.handle_mesh_tail_command(SimpleNamespace(instance=None, here=True, feed="fleet-board")) == 1


def test_the_plugin_allowlist_accepts_the_feed_form():
    assert cortex_plugin.monitor_command_allowed("empirica mesh tail --feed fleet-board")
    assert not cortex_plugin.monitor_command_allowed("empirica mesh tail --feed ../x")


def test_an_instance_follower_never_delivers_a_longer_named_practices_wakes(home, monkeypatch, capsys):
    """R5 test review: the only near miss was 'other'; without the closing quote in the filter, `lab` matched lab-2."""

    def follow(path, stop=None, **k):
        yield '{"instance_id": "lab-2", "event_type": "proposal_event"}\n'
        yield '{"instance_id": "lab", "event_type": "proposal_event"}\n'
        yield '{"instance_id": "xlab", "event_type": "proposal_event"}\n'

    monkeypatch.setattr("empirica.core.loop_scheduler.wake_tail.follow_from_end", follow)
    assert mc.handle_mesh_tail_command(SimpleNamespace(instance="lab", here=False, feed=None)) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ['{"instance_id": "lab", "event_type": "proposal_event"}']
