"""An empty home with one practice in it, for tests that run the real command line (goal c4d36b1f)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

VECTORS = dict.fromkeys(
    (
        "know",
        "do",
        "context",
        "clarity",
        "coherence",
        "signal",
        "density",
        "state",
        "change",
        "completion",
        "impact",
        "engagement",
        "uncertainty",
    ),
    0.7,
)


@pytest.fixture
def box(tmp_path):
    """An empty home with one practice in it, and what a command run there sees: nothing of this machine but the interpreter."""
    home = tmp_path / "home"
    practice = home / "lab"
    practice.mkdir(parents=True)
    env = {
        "HOME": str(home),
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}/usr/bin:/bin",
        "PYTHONPATH": str(ROOT),
    }
    # Both, as Claude Code sets them: without the process id the session id is ignored and the answer hangs on the terminal
    env |= {
        "EMPIRICA_QDRANT_URL": "http://127.0.0.1:9",
        "GIT_CONFIG_NOSYSTEM": "1",
        "CLAUDE_CODE_SESSION_ID": "s1",
        "CLAUDE_PID": str(os.getpid()),
    }

    def run(*argv: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(argv, cwd=practice, env=env, input=stdin, capture_output=True, text=True, timeout=90)

    for command in (
        ("init", "-q"),
        ("config", "user.email", "t@example.invalid"),
        ("config", "user.name", "t"),
        ("commit", "-q", "--allow-empty", "-m", "c"),
    ):
        run("git", *command)
    made = run(
        sys.executable, "-m", "empirica.cli.cli_core", "project-init", "--non-interactive", "--project-name", "lab"
    )
    assert made.returncode == 0, made.stderr[-400:]
    return practice, run


def _preflight(run) -> dict:
    session = json.loads(
        run(
            sys.executable, "-m", "empirica.cli.cli_core", "session-create", "--ai-id", "lab", "--output", "json"
        ).stdout
    )["session_id"]
    done = run(
        sys.executable,
        "-m",
        "empirica.cli.cli_core",
        "preflight-submit",
        "-",
        stdin=json.dumps({"session_id": session, "vectors": VECTORS, "reasoning": "x"}),
    )
    return json.loads(done.stdout)
