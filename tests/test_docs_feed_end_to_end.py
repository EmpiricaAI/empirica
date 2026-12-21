"""The hook, the detached child and cockpit-doc, end to end with a fake cockpit-doc and tmux on PATH (goal d7e52f5f).

Nothing here touches a real tmux, a real cockpit or this machine's home folder."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks" / "source-prompt.py"


def _fake(bindir: Path, name: str, body: str) -> None:
    f = bindir / name
    f.write_text("#!/bin/sh\n" + body + "\n")
    f.chmod(0o755)


@pytest.fixture
def box(tmp_path):
    home = tmp_path / "home"
    (home / "docs").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "cockpit-doc.log"
    _fake(bindir, "cockpit-doc", f'echo "$@" >> "{log}"')
    _fake(bindir, "tmux", 'echo "empirica core"')  # the pane's @empirica_instance_id, with a character to clean
    env = {
        "HOME": str(home),
        "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "TMUX": "x,1,0",
        "TMUX_PANE": "%3",
        "EMPIRICA_COCKPIT_DOCS": str(tmp_path / "pointers"),
    }
    return home, env, log


def _run_hook(env, tool, path, home):
    payload = {
        "tool_name": tool,
        "tool_input": {"file_path": str(path)},
        "tool_response": {"type": "create"},
        "session_id": "s",
        "cwd": str(home),
    }
    return subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=60
    )


def _wait_for(log: Path, seconds: float = 15.0) -> str:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if log.exists() and log.read_text().strip():
            return log.read_text().strip()
        time.sleep(0.2)
    return ""


def test_a_written_markdown_file_reaches_cockpit_doc_with_the_writers_practice(box):
    home, env, log = box
    doc = home / "docs" / "plan.md"
    doc.write_text("# plan")
    done = _run_hook(env, "Write", doc, home)
    assert done.returncode == 0
    assert _wait_for(log) == f"{doc.resolve()} --practice empirica-core"


def test_a_non_markdown_write_and_a_pointerless_edit_start_nothing(box):
    home, env, log = box
    txt = home / "docs" / "plan.txt"
    txt.write_text("x")
    md = home / "docs" / "plan.md"
    md.write_text("# plan")
    _run_hook(env, "Write", txt, home)
    _run_hook(env, "Edit", md, home)  # never pointed at
    time.sleep(2)
    assert not log.exists()


def test_the_hook_returns_before_a_slow_cockpit_doc_finishes(box):
    home, env, log = box
    bindir = Path(env["PATH"].split(os.pathsep)[0])
    _fake(bindir, "cockpit-doc", f'sleep 8; echo done >> "{log}"')
    doc = home / "docs" / "slow.md"
    doc.write_text("# slow")
    start = time.time()
    done = _run_hook(env, "Write", doc, home)
    assert done.returncode == 0 and time.time() - start < 5, "the hook waited on cockpit-doc"


# ── 1.20.2 sweep: the hook returns 0 for every payload shape, whatever the docs feed does ─────────────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "Write", "tool_input": ["a"]},
        {"tool_name": "Write", "tool_input": "x.md"},
        {"tool_name": "Write", "tool_input": 5},
        {"tool_name": "Write", "tool_input": None},
        {"tool_name": "Write", "tool_input": {"file_path": 5}},
        {"tool_name": "Write", "tool_input": {"file_path": ["x.md"]}},
        {"tool_name": ["Write"], "tool_input": {"file_path": "x.md"}},
        {"tool_input": {"file_path": "x.md"}},
        {},
        [1],
        "text",
        None,
    ],
)
def test_the_hook_exits_zero_for_any_payload_shape(box, payload):
    """v1.20.1 returned 0 for a non-dict tool_input; the feed's own test sat outside the try and made it exit 1."""
    _home, env, log = box
    done = subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=60
    )
    assert done.returncode == 0, done.stderr[-300:]
    assert not log.exists()  # nothing was fed


def test_a_write_that_failed_feeds_nothing(box):
    """PostToolUse fires for a failed Write too: a path that does not exist is not worth a child."""
    home, env, log = box
    done = _run_hook(env, "Write", home / "docs" / "never-written.md", home)
    time.sleep(1.5)
    assert done.returncode == 0 and not log.exists()


def test_an_uppercase_extension_is_fed(box):
    home, env, log = box
    doc = home / "docs" / "PLAN.MD"
    doc.write_text("# plan")
    assert _run_hook(env, "Write", doc, home).returncode == 0
    assert _wait_for(log).endswith("--practice empirica-core")
