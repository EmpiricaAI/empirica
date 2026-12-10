"""tool-router's UserPromptSubmit output reaches the model on the harnesses that run it (goal 5b64f162): Claude Code and ecodex
both read hookSpecificOutput.additionalContext; ecodex's wire has no top-level 'context', so the legacy shape delivered nothing."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_HOOK = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/tool-router.py"


def _router():
    spec = importlib.util.spec_from_file_location("tool_router_shape", _HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("harness", ["claude-code", "codex", "CODEX "])
def test_claude_code_and_codex_get_additional_context(monkeypatch, harness):
    monkeypatch.setenv("EMPIRICA_HARNESS", harness)
    out = _router()._hook_output(["advice"])
    assert out["hookSpecificOutput"] == {"hookEventName": "UserPromptSubmit", "additionalContext": "advice"}
    assert "context" not in out


def test_an_unknown_harness_keeps_the_legacy_shape_and_nothing_to_say_is_just_continue(monkeypatch):
    monkeypatch.setenv("EMPIRICA_HARNESS", "some-other-harness")
    router = _router()
    assert router._hook_output(["advice"]) == {"continue": True, "context": "advice"}
    assert router._hook_output([]) == {"continue": True}
