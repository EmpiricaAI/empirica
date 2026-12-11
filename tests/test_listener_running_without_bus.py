"""systemctl --user answers not-running without the session bus; the process table decides then, so session start does
not tell the AI to arm a second loop listen beside the running service (prop_g35x2c3ydjgzdlomsxx2dhygv4)."""

from __future__ import annotations

import pytest

from empirica.core.cockpit import listener_processes as lp

PS = """\
  1952     1 /usr/lib/systemd/systemd --user --deserialize=34
  2204  1952 /venv/bin/python /home/u/.local/bin/empirica loop listen --instance empirica
  2300  2299 /venv/bin/python /home/u/.local/bin/empirica loop listen --instance empirica-cortex
  2299  2000 bash -c while true; do empirica loop listen --instance empirica-cortex; done
"""


@pytest.fixture(autouse=True)
def _linux(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")


def test_a_listener_under_systemd_user_counts_as_running():
    assert lp.systemd_user_listener_running("empirica", PS) is True


def test_a_session_started_listener_does_not():
    assert lp.systemd_user_listener_running("empirica-cortex", PS) is False


def test_another_practice_name_does_not_match_by_prefix():
    assert lp.systemd_user_listener_running("empiric", PS) is False


def test_not_on_linux_it_never_decides(monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    assert lp.systemd_user_listener_running("empirica", PS) is False


def test_is_listener_running_falls_back_when_systemctl_says_no(monkeypatch):
    from empirica.core.loop_scheduler import persistent_listener as pl

    monkeypatch.setattr(pl.PersistentListenerService, "is_running", lambda self, ai: False)
    monkeypatch.setattr(lp, "systemd_user_listener_running", lambda ai, ps_out=None: ai == "empirica")
    assert pl.is_listener_running("empirica") is True and pl.is_listener_running("other") is False
