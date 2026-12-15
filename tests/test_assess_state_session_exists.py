"""assess-state answers not found for a session id with no row, instead of has_session true (ecodex,
prop_v27nhldr7jhgfad4mmrol4vbqe, goal 92190d7a)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from empirica.cli.command_handlers import monitor_commands as mc
from empirica.data.session_database import SessionDatabase


def _args(sid):
    return SimpleNamespace(session_id=sid, prompt=None, output="json", verbose=False, turtle=False)


def test_a_made_up_session_id_is_not_found(capsys):
    assert mc.handle_assess_state_command(_args("00000000-0000-0000-0000-000000000000")) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and "not found" in out["error"]


def test_a_real_session_reads_as_a_session(capsys):
    db = SessionDatabase()
    try:
        sid = db.create_session(ai_id="assess-probe")
    finally:
        db.close()
    mc.handle_assess_state_command(_args(sid))
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["state"]["has_session"] is True
