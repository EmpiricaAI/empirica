"""The one active CVE waiver is documented, and it holds only while its premise does (1.20.3 gates, 2026-12-22).

CVE-2026-137940 (Pillow 13.0.0, ImageMath integer divide) has no fixed release. A waiver is allowed only for an advisory that is
non-exploitable in Empirica's usage AND has no fix (empirica/core/security/waivers.py); this guard fails the day Empirica starts
calling ImageMath, so the premise cannot rot unnoticed."""

from __future__ import annotations

import re
from pathlib import Path

from empirica.core.security import waivers

ROOT = Path(__file__).parent.parent


def test_every_waiver_carries_what_the_policy_requires():
    assert waivers.CVE_WAIVERS, "the pillow waiver is active"
    for w in waivers.CVE_WAIVERS:
        for key in ("id", "package", "rationale", "retire_when"):
            assert isinstance(w.get(key), str) and w[key].strip(), (w.get("id"), key)
        assert re.fullmatch(r"(CVE|GHSA|PYSEC)-[0-9A-Za-z-]+", w["id"]), w["id"]


def test_ci_honors_the_same_waiver_list_as_the_release_gate():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "empirica.core.security.waivers import waived_ids" in workflow and "--ignore-vuln" in workflow
    assert "CVE-2026-137940" in waivers.waived_ids()


def test_nothing_in_empirica_calls_imagemath_so_the_pillow_waiver_holds():
    own_text = ROOT / "empirica" / "core" / "security" / "waivers.py"  # the waiver names ImageMath in its own rationale
    offenders = [
        str(p.relative_to(ROOT))
        for p in (ROOT / "empirica").rglob("*.py")
        if p != own_text and "ImageMath" in p.read_text(errors="replace")
    ]
    assert offenders == [], (
        f"ImageMath is used in {offenders}: the pillow waiver's premise is gone, so retire it or remove the use"
    )
