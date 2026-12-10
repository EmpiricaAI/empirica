"""source-add --visibility shared says what Cortex answered to sharing it (goal 14f6578b): the result was dropped, so a
refusal such as the local server's 501 for sources.shared printed ok and 'Source added' with no word of it."""

from __future__ import annotations

from pathlib import Path


def test_the_register_result_reaches_both_outputs():
    src = (Path(__file__).resolve().parents[1] / "empirica/cli/command_handlers/artifact_log_commands.py").read_text()
    assert "shared_register = _register_shared_source_if_applicable(" in src
    assert '"cortex_register": shared_register' in src
    assert "Saved here, but not shared with Cortex" in src
