"""POSTFLIGHT keeps the source exemptions it accepted, with their reasons (goal 8f534de8): 8 of 12 search-tagged
artifacts passed held citations through an exemption on 2026-12-10, and none of the reasons was stored anywhere."""

from __future__ import annotations

from pathlib import Path

from empirica.cli.command_handlers import _workflow_postflight as wp


def test_only_exemptions_with_a_ref_and_a_reason_are_kept():
    given = [{"ref": "abc12345", "reason": "measured by a query"}, {"ref": "x", "reason": " "}, {"reason": "no ref"},
             "not a dict", {"ref": "/w/a.md", "reason": "scratch file", "extra": 1}]  # fmt: skip
    assert wp._accepted_exemptions(given) == [
        {"ref": "abc12345", "reason": "measured by a query"},
        {"ref": "/w/a.md", "reason": "scratch file"},
    ]
    assert wp._accepted_exemptions(None) == []


def test_the_postflight_checkpoint_carries_them():
    src = Path(wp.__file__).read_text()
    assert '"source_exemptions": _accepted_exemptions(getattr(args, "source_exemptions", None))' in src


def test_only_exemptions_the_gate_accepts_are_recorded_and_reasons_are_capped():
    from empirica.cli.command_handlers._workflow_postflight import _accepted_exemptions

    out = _accepted_exemptions(
        [
            {"ref": "abc", "reason": "too short a ref"},
            {"ref": "248d96af", "reason": "x" * 2000},
            "junk",
            {"ref": 12345678},
        ]
    )
    assert [e["ref"] for e in out] == ["248d96af"] and len(out[0]["reason"]) == 500
