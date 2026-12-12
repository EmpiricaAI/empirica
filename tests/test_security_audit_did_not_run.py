"""security-audit never reports PASS for an audit that did not run (silent-handler pass, goal 61da889f)."""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers import security_audit_commands as cmd
from empirica.core.security import audit


@pytest.mark.parametrize("status", ["not_installed", "timeout", "no_output", "parse_error"])
def test_an_audit_that_did_not_run_is_not_passed(monkeypatch, tmp_path, status):
    monkeypatch.setattr(
        audit, "_run_pip_audit", lambda root: ({"dependencies": []}, {"tool": "pip-audit", "status": status})
    )
    report = audit.run_security_audit(tmp_path)
    assert report["passed"] is None
    assert cmd._exit_code(report) == 2


def test_a_clean_audit_still_passes(monkeypatch, tmp_path):
    monkeypatch.setattr(
        audit, "_run_pip_audit", lambda root: ({"dependencies": []}, {"tool": "pip-audit", "status": "ok"})
    )
    report = audit.run_security_audit(tmp_path)
    assert report["passed"] is True and cmd._exit_code(report) == 0
