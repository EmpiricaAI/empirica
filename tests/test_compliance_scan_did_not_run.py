"""A security or secret scan that did not run reads as unavailable, never as pass (silent-handler pass, goal 61da889f)."""

from __future__ import annotations

import json

from empirica.cli.command_handlers import compliance_report_commands as c


def _raw(stdout, rc, stderr=""):
    return {"check": "x", "stdout": stdout, "stderr": stderr, "returncode": rc, "duration_seconds": 1.0}


def test_semgrep_with_no_report_is_unavailable():
    out = c._parse_semgrep_result(_raw("", 2, "Failed to download config p/owasp-top-ten"))
    assert out["status"] == "unavailable" and out["passed"] is None and "download config" in out["error"]
    assert c._parse_semgrep_result(_raw("not json", 0))["status"] == "unavailable"
    assert c._parse_semgrep_result(_raw(json.dumps({"errors": []}), 0))["status"] == "unavailable"


def test_semgrep_clean_and_dirty_still_read_as_before():
    assert c._parse_semgrep_result(_raw(json.dumps({"results": []}), 0))["status"] == "pass"
    dirty = json.dumps({"results": [{"check_id": "python.lang.security.eval"}]})
    assert c._parse_semgrep_result(_raw(dirty, 1))["status"] == "fail"


def test_trufflehog_that_crashed_is_unavailable_and_a_clean_run_passes():
    assert c._parse_trufflehog_result(_raw("", 1, "panic: boom"))["status"] == "unavailable"
    assert c._parse_trufflehog_result(_raw("", 0))["status"] == "pass"
    hit = json.dumps({"DetectorName": "AWS", "Verified": True})
    assert c._parse_trufflehog_result(_raw(hit, 0))["status"] == "fail"
