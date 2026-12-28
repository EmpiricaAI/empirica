"""What sources commands say and keep, run for real where it was only looked for in the code (goal c4d36b1f, item 2)."""

# ruff: noqa: F811 (a test takes the fixture it imports by name)
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from tests.practice_box import VECTORS, _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]

CLI = (sys.executable, "-m", "empirica.cli.cli_core")


@pytest.fixture
def cortex():
    """(address, state): a Cortex that answers a registration with state["status"] and state["body"]."""
    state: dict[str, Any] = {"status": 501, "body": {"error": "sources.shared is not available here"}, "asked": []}

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            state["asked"].append((self.command, self.path))
            raw = json.dumps(state["body"]).encode()
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = do_PATCH = do_PUT = _answer

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", state
    server.shutdown()
    server.server_close()


def _sign_in(run, url):
    done = run(
        sys.executable,
        "-c",
        "from empirica.config.credentials_loader import get_credentials_loader as g;"
        f"g().save_cortex_config(url={url!r}); g().save_cortex_oauth(access_token='made-up', expires_at={time.time() + 9e4})",
    )
    assert done.returncode == 0, done.stderr[-400:]


def test_a_source_cortex_did_not_take_is_said_in_both_formats(box, cortex):
    practice, run = box
    url, state = cortex
    session = ("--session-id", _preflight(run)["session_id"])
    _sign_in(run, url)
    (practice / "a.md").write_text("text")
    add = (*CLI, "source-add", "--title", "A", "--path", "a.md", "--noetic", "--visibility", "shared", *session)
    said = json.loads(run(*add, "--output", "json").stdout)
    assert state["asked"], "Cortex was not asked"
    assert said["ok"] is True and said["cortex_register"]["registered"] is False and said["cortex_register"]["error"]
    human = run(*add, "--output", "human").stdout  # the same source again: it is offered again
    assert "registered already" in human and "Saved here, but not shared with Cortex" in human


def test_a_local_source_is_not_offered_and_nothing_is_said(box, cortex):
    practice, run = box
    url, state = cortex
    session = ("--session-id", _preflight(run)["session_id"])
    _sign_in(run, url)
    (practice / "a.md").write_text("text")
    done = run(*CLI, "source-add", "--title", "A", "--path", "a.md", "--noetic", "--output", "human", *session)
    assert "Source added" in done.stdout and "not shared" not in done.stdout
    assert not [path for _method, path in state["asked"] if "sources" in path]


def test_a_postflight_keeps_the_exemptions_it_accepted_with_their_reasons(box):
    practice, run = box
    session = _preflight(run)["session_id"]
    given = [{"ref": "248d96af", "reason": "measured by a query"}, {"ref": "no-reason-given"}]
    payload = {"session_id": session, "vectors": VECTORS, "reasoning": "x", "source_exemptions": given}
    done = json.loads(run(*CLI, "postflight-submit", "-", stdin=json.dumps(payload)).stdout)
    assert done["ok"] is True, done
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    (kept,) = store.execute("SELECT reflex_data FROM reflexes WHERE phase = 'POSTFLIGHT'").fetchone()
    store.close()
    assert "measured by a query" in kept and "no-reason-given" not in kept


def test_sources_check_looks_at_rows_under_an_earlier_id_of_the_practice(box):
    """A check for missing files that skips them reports a clean list it never read."""
    practice, run = box
    session = ("--session-id", _preflight(run)["session_id"])
    for name in ("here.md", "gone.md"):
        (practice / name).write_text(name)
        assert run(*CLI, "source-add", "--title", name, "--path", name, "--noetic", *session).returncode == 0
    (practice / "gone.md").unlink()
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("UPDATE epistemic_sources SET project_id = 'an-earlier-id' WHERE title = 'gone.md'")
    store.commit()
    store.close()
    done = run(*CLI, "sources-check", "--output", "json")
    assert "gone.md" in done.stdout, done.stderr[-600:] or done.returncode


def test_a_source_under_an_earlier_id_is_renamed_with_everything_that_names_it(tmp_path, monkeypatch):
    """The write is given rows read across the practice's ids; keyed on one id it renamed the references and not the row."""
    from types import SimpleNamespace

    from empirica.cli.command_handlers import sources_reconcile_commands as m

    monkeypatch.setattr(m, "_swap_workspace_entity_links", lambda *a: 0)
    conn = sqlite3.connect(tmp_path / "s.db")
    conn.executescript("""
        CREATE TABLE epistemic_sources (id TEXT PRIMARY KEY, project_id TEXT, archive_target_id TEXT, cortex_uuid TEXT);
        CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT);
        CREATE TABLE project_findings (id TEXT PRIMARY KEY, project_id TEXT, source_refs TEXT);
        INSERT INTO epistemic_sources VALUES ('old', 'an-earlier-id', NULL, NULL), ('older', 'now', 'old', NULL);
        INSERT INTO artifact_edges VALUES ('finding', 'old', 'sourced_from');
        INSERT INTO project_findings VALUES ('finding', 'an-earlier-id', '["old", "other"]');
    """)
    done = m._swap_source_id(SimpleNamespace(conn=conn), "now", "old", "new")
    assert done["swapped"] is True, done
    assert {r[0] for r in conn.execute("SELECT id FROM epistemic_sources")} == {"new", "older"}
    assert conn.execute("SELECT archive_target_id FROM epistemic_sources WHERE id = 'older'").fetchone() == ("new",)
    assert conn.execute("SELECT to_id FROM artifact_edges").fetchone() == ("new",)
    assert json.loads(conn.execute("SELECT source_refs FROM project_findings").fetchone()[0]) == ["new", "other"]


@pytest.fixture
def two_practices(tmp_path, monkeypatch):
    """(a, b, say): two practices; say(store=, session=, here=) sets whose store opens, whom the session names, where one stands."""
    from empirica.config import path_resolver
    from empirica.utils import session_resolver as sr

    roots = {}
    for name in ("a", "b"):
        root = roots[name] = tmp_path / name
        (root / ".empirica" / "sessions").mkdir(parents=True)
        (root / ".empirica" / "project.yaml").write_text(f"ai_id: {name}\n")
        (root / "src").mkdir()

    def say(store, session, here):
        monkeypatch.setattr(
            path_resolver, "get_session_db_path", lambda: roots[store] / ".empirica" / "sessions" / "sessions.db"
        )
        monkeypatch.setattr(
            sr.InstanceResolver, "project_path", staticmethod(lambda *a: session and str(roots[session]))
        )
        monkeypatch.chdir(roots[here] / "src")

    return roots["a"], roots["b"], say


@pytest.mark.parametrize(
    ("store", "session", "here", "root"),
    [
        ("a", "a", "a", "a"),
        ("a", "a", "b", "a"),  # a session of a, looking around in b
        ("b", None, "b", "b"),  # a plain shell in b
        ("b", "a", "b", "b"),  # a scheduled job in b, and a machine-wide record that still names a
        ("a", None, "b", None),  # an old terminal record names a's store, and the person stands in b
        ("a", "b", "b", None),
    ],
)
def test_the_files_checked_are_those_of_the_store_that_opens(two_practices, store, session, here, root):
    from empirica.cli.command_handlers.sources_check_commands import _practice_root

    a, b, say = two_practices
    say(store, session, here)
    assert _practice_root() == {"a": a, "b": b, None: None}[root]


def test_an_old_terminal_record_does_not_let_apply_change_another_practice(two_practices, capsys):
    from types import SimpleNamespace

    from empirica.cli.command_handlers import sources_check_commands as m

    _a, _b, say = two_practices
    say("a", None, "b")
    done = m.handle_sources_check_command(
        SimpleNamespace(apply=True, output="json"), _list_sources=lambda _p: pytest.fail("read a store")
    )
    assert done == 1 and "which practice's sources" in capsys.readouterr().err


def test_a_file_nobody_could_look_for_is_not_called_missing():
    from pathlib import Path

    from empirica.cli.command_handlers.sources_check_commands import _classify_local_source

    assert _classify_local_source("docs/a.md", None)[0] == "out_of_scope"
    assert _classify_local_source("docs/a.md", Path("/nowhere"))[0] == "missing"


def test_a_worktree_that_links_to_the_main_checkouts_store_is_its_own_place(two_practices):
    """session-create links a worktree's .empirica to the main checkout's: one store, and the files of the worktree."""
    from empirica.cli.command_handlers.sources_check_commands import _practice_root

    a, _b, say = two_practices
    tree = a.parent / "tree"
    tree.mkdir()
    (tree / ".empirica").symlink_to(a / ".empirica")
    say("a", None, "a")
    import os

    os.chdir(tree)
    assert _practice_root() == tree


@pytest.mark.parametrize(
    ("session", "folder", "allowed"),
    [("b", "b/src", True), (None, "b", True), (None, "b/src", False), ("a", "b", False)],
    ids=["a session of b", "the root of b", "below it", "a machine-wide record names a"],
)
def test_apply_runs_only_where_the_files_are_that_practices(
    two_practices, monkeypatch, capsys, session, folder, allowed
):
    """source-update finds relative files through the session, else in the folder it runs in."""
    from types import SimpleNamespace

    from empirica.cli.command_handlers import sources_check_commands as m

    a, _b, say = two_practices
    say("b", session, "b")
    monkeypatch.chdir(a.parent / folder)
    monkeypatch.setattr(m, "_resolve_project_id", lambda _args: "p")
    listed = []
    args = SimpleNamespace(apply=True, output="json", staleness_days=0, timeout=1)
    m.handle_sources_check_command(args, _list_sources=lambda _p: listed.append(1) or [])
    assert bool(listed) is allowed and ("--apply changes sources" in capsys.readouterr().err) is not allowed
    args.apply = False
    listed.clear()
    m.handle_sources_check_command(args, _list_sources=lambda _p: listed.append(1) or [])
    assert listed  # reporting is always possible


@pytest.mark.parametrize(("variable", "value"), [("EMPIRICA_SESSION_DB", "kept/s.db"), ("EMPIRICA_DATA_DIR", "kept")])
def test_a_store_a_person_put_elsewhere_belongs_to_the_practice_at_hand(two_practices, monkeypatch, variable, value):
    from empirica.cli.command_handlers.sources_check_commands import _practice_root
    from empirica.config import path_resolver

    a, _b, say = two_practices
    say("a", "a", "a")
    monkeypatch.setattr(path_resolver, "get_session_db_path", lambda: a.parent / "kept" / "s.db")
    assert _practice_root() is None  # nobody said it should be there
    monkeypatch.setenv(variable, str(a.parent / value))
    assert _practice_root() == a


@pytest.mark.parametrize("variable", ["EMPIRICA_SESSION_DB", "EMPIRICA_DATA_DIR", "EMPIRICA_WORKSPACE_ROOT"])
def test_a_variable_that_names_another_practices_store_does_not_make_it_ones_own(two_practices, monkeypatch, variable):
    from empirica.cli.command_handlers.sources_check_commands import _practice_root

    a, _b, say = two_practices
    say("a", "b", "b")
    named = {
        "EMPIRICA_SESSION_DB": ".empirica/sessions/sessions.db",
        "EMPIRICA_DATA_DIR": ".empirica",
        "EMPIRICA_WORKSPACE_ROOT": ".",
    }
    monkeypatch.setenv(variable, str(a / named[variable]))
    assert _practice_root() is None


def test_apply_is_not_given_another_project_or_an_outer_repository(two_practices, monkeypatch):
    import subprocess

    from empirica.cli.command_handlers.sources_check_commands import _may_apply
    from empirica.utils import session_resolver as sr

    a, b, say = two_practices
    say("b", "b", "b")
    monkeypatch.setattr(
        sr.InstanceResolver, "project_id_from_db", staticmethod(lambda path: {str(a): "id-a", str(b): "id-b"}[path])
    )
    assert _may_apply(b) and _may_apply(b, "id-b") and not _may_apply(b, "id-a")
    say("b", None, "b")
    monkeypatch.chdir(b)
    assert _may_apply(b)
    subprocess.run(["git", "init", "-q", str(b.parent)], check=True)  # b lies inside another repository
    assert not _may_apply(b)
    subprocess.run(["git", "init", "-q", str(b)], check=True)
    assert _may_apply(b)
