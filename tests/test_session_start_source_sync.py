"""At the start of a session the practice's shared bodies are synced by a detached child, at most every 15 minutes, only when
the practice has a shared source on Cortex, and never on the session's critical path (David 2026-12-21: automatic, never the
old backlog; hot-path rule: no per-call cost, nothing that can block or fail the hook)."""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

HOOKS = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
LIB = HOOKS.parent / "lib"


@pytest.fixture(scope="module")
def session_init():
    sys.path.insert(0, str(LIB))
    sys.path.insert(0, str(HOOKS))
    try:
        spec = importlib.util.spec_from_file_location("session_init_source_sync", HOOKS / "session-init.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except SystemExit:
            pass
        yield mod
    finally:
        sys.path.remove(str(HOOKS))
        sys.path.remove(str(LIB))


def _practice(tmp_path, *, shared=True):
    store = tmp_path / ".empirica" / "sessions"
    store.mkdir(parents=True)
    conn = sqlite3.connect(store / "sessions.db")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER)")
    conn.execute(
        "INSERT INTO epistemic_sources VALUES ('s', ?, ?, 0)",
        ("cu" if shared else None, "shared" if shared else "local"),
    )
    conn.commit()
    conn.close()
    return tmp_path


class _Spawn:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))


def _start(mod, root, spawn, *, now=None, which=lambda p: "/usr/bin/empirica"):
    return mod._start_source_sync(str(root) if root else None, now=now, which=which, popen=spawn)


def test_a_practice_with_a_shared_source_starts_one_detached_sync(session_init, tmp_path):
    spawn = _Spawn()
    assert _start(session_init, _practice(tmp_path), spawn) == "started"
    argv, kw = spawn.calls[0]
    assert argv == ["/usr/bin/empirica", "sources-reconcile", "--sync-bodies", "--output", "json"]
    assert kw["start_new_session"] is True and kw["cwd"] == str(tmp_path)
    assert (
        kw["stdout"] == subprocess_devnull()
        and kw["stderr"] == subprocess_devnull()
        and kw["stdin"] == subprocess_devnull()
    )


def subprocess_devnull():
    import subprocess

    return subprocess.DEVNULL


def test_it_does_not_run_twice_within_the_interval_and_runs_again_after_it(session_init, tmp_path):
    root = _practice(tmp_path)
    spawn = _Spawn()
    assert _start(session_init, root, spawn) == "started"
    assert _start(session_init, root, spawn) == "not due" and len(spawn.calls) == 1
    later = time.time() + session_init._SOURCE_SYNC_MIN_INTERVAL + 5
    assert _start(session_init, root, spawn, now=later) == "started" and len(spawn.calls) == 2


@pytest.mark.parametrize("shared", [False])
def test_a_practice_with_nothing_shared_spawns_nothing_and_leaves_no_stamp(session_init, tmp_path, shared):
    spawn = _Spawn()
    assert _start(session_init, _practice(tmp_path, shared=shared), spawn) == "no shared sources"
    assert not spawn.calls and not (tmp_path / ".empirica" / "source_sync.stamp").exists()


def test_what_cannot_run_says_why_and_never_raises(session_init, tmp_path):
    spawn = _Spawn()
    assert _start(session_init, None, spawn) == "no practice"
    assert _start(session_init, tmp_path, spawn) == "no store"  # no .empirica here
    assert _start(session_init, _practice(tmp_path / "p"), spawn, which=lambda p: None) == "no cli"
    boom = _Spawn()

    def failing(argv, **kw):
        raise OSError("no fork")

    assert _start(session_init, _practice(tmp_path / "q"), failing) == "error"
    assert not spawn.calls and not boom.calls


def test_a_corrupt_store_is_not_a_crash(session_init, tmp_path):
    (tmp_path / ".empirica" / "sessions").mkdir(parents=True)
    (tmp_path / ".empirica" / "sessions" / "sessions.db").write_text("not a database")
    assert _start(session_init, tmp_path, _Spawn()) == "error"


def test_the_stamp_is_written_before_the_spawn_so_two_sessions_do_not_both_start_one(session_init, tmp_path):
    root = _practice(tmp_path)
    seen = {}

    def spy(argv, **kw):
        seen["stamp_existed"] = (root / ".empirica" / "source_sync.stamp").exists()

    assert _start(session_init, root, spy) == "started" and seen["stamp_existed"] is True
    assert os.path.getmtime(root / ".empirica" / "source_sync.stamp") > 0
