"""The CLI reference marks a positional with nargs "?" or "*" as optional (1.20.0 sweep: `mesh tail [instance]` read
as required, because every positional was)."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "generate_cli_docs.py"


@pytest.fixture(scope="module")
def gen():
    spec = importlib.util.spec_from_file_location("generate_cli_docs_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("nargs, required", [(None, True), ("?", False), ("*", False), ("+", True)])
def test_positional_required_follows_nargs(gen, nargs, required):
    p = argparse.ArgumentParser()
    action = p.add_argument("instance", nargs=nargs)
    assert gen._format_arg(action)["required"] is required
