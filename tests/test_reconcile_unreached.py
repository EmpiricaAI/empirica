"""sources-reconcile fails when it could not ask Cortex, instead of ok and exit 0 (goal 4103d1b1)."""

from __future__ import annotations

from empirica.cli.command_handlers.sources_reconcile_commands import _reconcile_unreached


def test_unavailable_is_a_failure_and_a_skip_is_not():
    assert _reconcile_unreached("ok", "ok") is None
    assert _reconcile_unreached("skipped_no_cortex_config", "skipped_no_matches") is None
    assert _reconcile_unreached("unavailable: [Errno 111] refused", "skipped_no_matches").startswith("unavailable")
    assert _reconcile_unreached("ok", "unavailable_http_501") == "unavailable_http_501"
    assert _reconcile_unreached(None, None) is None
