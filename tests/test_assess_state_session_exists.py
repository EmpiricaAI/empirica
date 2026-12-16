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


def test_a_short_id_and_an_alias_resolve_as_sessions_show_resolves_them(capsys):
    """The not-found check compared the raw argument to sessions.session_id, so an 8-character prefix or 'latest' was
    refused while sessions-show accepted it (1.19 pre-publish sweep, f88852d2)."""
    db = SessionDatabase()
    try:
        sid = db.create_session(ai_id="assess-probe-short")
    finally:
        db.close()
    assert mc.handle_assess_state_command(_args(sid[:8])) in (None, 0)
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["session_id"] == sid


def test_pre_compact_keeps_the_reason_assess_state_printed(monkeypatch):
    """The not-found reason goes to stdout as JSON; pre-compact kept only stderr, so the cause was invisible."""
    import importlib.util
    import subprocess
    from pathlib import Path

    hook = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/pre-compact.py"
    spec = importlib.util.spec_from_file_location("pre_compact_probe", hook)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def fake_run(*a, **k):
        return subprocess.CompletedProcess(a, 1, stdout='{"ok": false, "error": "session abc not found"}', stderr="")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    vectors, error = mod._assess_fresh_vectors("abc")
    assert vectors == {} and "not found" in error


def test_pre_compact_prefers_the_json_reason_over_a_stderr_warning(monkeypatch):
    """The session resolver warns on stderr for a well-formed unknown id; that warning hid the not-found reason."""
    import importlib.util
    import subprocess
    from pathlib import Path

    hook = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/pre-compact.py"
    spec = importlib.util.spec_from_file_location("pre_compact_probe2", hook)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def fake_run(*a, **k):
        return subprocess.CompletedProcess(
            a, 1, stdout='{"ok": false, "error": "session abc not found"}', stderr="session_id abc passing through"
        )

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    _, error = mod._assess_fresh_vectors("abc")
    assert error == "session abc not found"
