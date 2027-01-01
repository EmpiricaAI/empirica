"""The guide's first transaction, run as it is written by a person at a terminal. Only its first command worked (2027-01-01)."""

from __future__ import annotations

import re
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from empirica.cli.command_handlers import session_create

pytest.importorskip("pty")
ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "human" / "end-users" / "FIRST_TIME_SETUP.md"


def _guide() -> str:
    return re.search(r"## Your First Transaction.*?```bash\n(.*?)```", GUIDE.read_text(), re.S).group(1)  # pyright: ignore[reportOptionalMemberAccess]


class _Home:
    def __init__(self, home: Path):
        self.home = home
        (home / "bin").mkdir(parents=True)
        shim = home / "bin" / "empirica"
        shim.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -W ignore -m empirica.cli.cli_core "$@"\n')
        shim.chmod(0o755)
        self.env = {
            "HOME": str(home),
            "PATH": f"{home / 'bin'}:/usr/bin:/bin",
            "PYTHONPATH": str(ROOT),
            "TERM": "xterm",
        }
        self.env |= {
            "EMPIRICA_QDRANT_URL": "http://127.0.0.1:9",
            "EMPIRICA_SERVE_PORT": "9",
            "GIT_CONFIG_NOSYSTEM": "1",
        }

    def practice(self, name: str) -> Path:
        folder = self.home / name
        folder.mkdir()
        script = (
            "git init -q && git -c user.email=t@example.invalid -c user.name=t commit -q --allow-empty -m c"
            f" && empirica project-init --non-interactive --project-name {name}"
        )
        made = subprocess.run(
            ["sh", "-c", script], cwd=folder, env=self.env, capture_output=True, text=True, timeout=90
        )
        assert made.returncode == 0, made.stderr[-400:]
        return folder

    def terminal(self, script: str) -> str:
        """``script`` typed in one terminal of its own, opened by a helper process: forking the test runner itself can hang."""
        spawn = "import pty, sys; pty.spawn(['/bin/sh', '-c', sys.argv[1]])"
        done = subprocess.run(
            [sys.executable, "-c", spawn, script],
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
        )
        return done.stdout.decode(errors="replace")


def _rows(practice: Path, sql: str) -> list[tuple]:
    with sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db") as conn:
        return conn.execute(sql).fetchall()


def test_the_guide_runs_as_written(tmp_path):
    here = _Home(tmp_path / "home")
    lab = here.practice("lab")
    said = here.terminal(f"cd {lab} && {_guide()}")
    phases = [
        p for (p,) in _rows(lab, "SELECT phase FROM reflexes WHERE transaction_id IS NOT NULL ORDER BY timestamp")
    ]
    assert [p for p in phases if p in ("PREFLIGHT", "CHECK", "POSTFLIGHT")] == ["PREFLIGHT", "CHECK", "POSTFLIGHT"], (
        said[-900:]
    )
    window = _rows(lab, "SELECT DISTINCT transaction_id FROM reflexes WHERE phase = 'PREFLIGHT'")
    assert _rows(lab, "SELECT transaction_id FROM project_findings") == window
    assert _rows(lab, "SELECT transaction_id FROM project_unknowns") == window


def test_two_practices_in_turn_keep_their_own(tmp_path):
    here = _Home(tmp_path / "home")
    one, two = here.practice("one"), here.practice("two")
    log = 'empirica session-create --ai-id {0} --output json && empirica finding-log --finding "made in {0}" --output json'
    for script in (
        f"cd {one} && {log.format('one')}; cd {two} && {log.format('two')}",  # one terminal, then the other folder
        f"cd {one} && {log.format('one')}",  # and a terminal of its own
    ):
        here.terminal(script)
    assert {f for (f,) in _rows(one, "SELECT finding FROM project_findings")} == {"made in one"}
    assert {f for (f,) in _rows(two, "SELECT finding FROM project_findings")} == {"made in two"}


@pytest.mark.parametrize(
    ("conversation", "known", "stored", "written"),
    [
        ("c1", "/a", "/b", "/a"),  # a Claude session: what the hooks registered, as before
        ("c1", None, "/b", "/b"),
        (None, "/a", "/b", "/b"),  # a person: where the session went
        (None, "/a", None, "/a"),
        (None, None, None, None),
    ],
)
def test_which_practice_a_terminal_is_given(monkeypatch, conversation, known, stored, written):
    wrote: list = []
    monkeypatch.setattr("empirica.utils.session_resolver.get_claude_session_id", lambda: conversation)
    monkeypatch.setattr(session_create, "_practice_of_the_store", lambda: stored)
    monkeypatch.setattr(session_create.R, "project_path", lambda *_a: known)
    monkeypatch.setattr(session_create.R, "tty_write", lambda **k: wrote.append(k["project_path"]))
    session_create._write_tty_session("s")
    assert wrote == ([written] if written else [])
