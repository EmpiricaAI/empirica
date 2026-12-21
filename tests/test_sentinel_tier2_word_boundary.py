"""Tier-2 empirica prefixes match whole words (R5 test review, 2026-12-21): a longer verb that only starts with an
allowed one is not that verb."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"


@pytest.fixture(scope="module")
def gate():
    sys.path.insert(0, str(HOOKS.parent / "lib"))
    spec = importlib.util.spec_from_file_location("sentinel_gate_tier2", HOOKS / "sentinel-gate.py")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    return mod


@pytest.mark.parametrize(
    "cmd", ["empirica investigate-create-branch x", "empirica release-ready", "empirica investigate-multi"]
)
def test_a_longer_verb_is_not_admitted_by_a_shorter_prefix(gate, cmd):
    # through the production function: a copy of its predicate here would still pass with the production fix reverted
    assert gate.is_safe_empirica_command(cmd) is False


@pytest.mark.parametrize(
    "cmd", ["empirica investigate --session-id s", "empirica finding-log --finding x", "empirica preflight-submit -"]
)
def test_the_prefixed_verbs_themselves_still_pass(gate, cmd):
    assert gate.is_safe_empirica_command(cmd) is True
