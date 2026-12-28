"""onnxruntime, loaded through the vector library, collects usage data unless ORT_DISABLE_TELEMETRY is set (found 2026-12-28)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(code: str, home: Path, **env) -> str:
    told = {"HOME": str(home), "PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), **env}
    done = subprocess.run([sys.executable, "-c", code], env=told, cwd=home, capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stderr[-400:]
    return done.stdout.strip()


def test_importing_empirica_switches_it_off_and_a_choice_stays(tmp_path):
    say = "import empirica, os; print(os.environ['ORT_DISABLE_TELEMETRY'])"
    assert _run(say, tmp_path) == "1"
    assert _run(say, tmp_path, ORT_DISABLE_TELEMETRY="0") == "0"


@pytest.mark.skipif(importlib.util.find_spec("onnxruntime") is None, reason="onnxruntime is not installed")
def test_nothing_is_written_for_it(tmp_path):
    _run("import empirica, onnxruntime", tmp_path)
    assert [p for p in tmp_path.rglob("*") if "Microsoft" in p.parts] == []
