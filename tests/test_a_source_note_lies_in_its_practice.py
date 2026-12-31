"""source-add wrote the note into the repository of the folder it ran in, and a rebuild of the practice lost the source (1.20.10 review)."""

from __future__ import annotations

import json
import sqlite3
import sys

from tests.practice_box import _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]


def test_a_store_outside_a_practice_still_gets_its_note(box, tmp_path):  # noqa: F811
    practice, run = box
    _preflight(run)
    db = practice / ".empirica" / "sessions" / "sessions.db"
    with sqlite3.connect(db) as conn, sqlite3.connect(tmp_path / "store.db") as copy:
        conn.backup(copy)
        session = conn.execute("SELECT session_id FROM sessions ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    added = run(
        *(
            "env",
            f"EMPIRICA_SESSION_DB={tmp_path / 'store.db'}",
            sys.executable,
            "-m",
            "empirica.cli.cli_core",
            "source-add",
        ),
        *(
            "--title",
            "Doc",
            "--url",
            "https://127.0.0.1:9/doc",
            "--session-id",
            session,
            "--noetic",
            "--output",
            "json",
        ),
    )
    assert json.loads(added.stdout)["git_stored"] is True, (added.stdout + added.stderr)[-600:]


def test_source_add_from_another_repository(box):  # noqa: F811
    practice, run = box
    _preflight(run)
    other = practice.parent / "other"
    run("git", "init", "-q", str(other))
    run(
        "git",
        "-C",
        str(other),
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "c",
    )
    db = practice / ".empirica" / "sessions" / "sessions.db"
    with sqlite3.connect(db) as conn:
        session = conn.execute("SELECT session_id FROM sessions ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    added = run(
        "sh",
        "-c",
        'cd "$1" && export EMPIRICA_SESSION_DB="$2" && shift 2 && exec "$@"',
        "sh",
        str(other),
        str(db),
        *(
            sys.executable,
            "-m",
            "empirica.cli.cli_core",
            "source-add",
            "--title",
            "Doc",
            "--url",
            "https://127.0.0.1:9/doc",
        ),
        *("--session-id", session, "--noetic", "--output", "json"),
    )
    assert added.returncode == 0, (added.stdout + added.stderr)[-900:]
    said = json.loads(added.stdout)
    with sqlite3.connect(db) as conn:
        assert (
            conn.execute("SELECT count(*) FROM epistemic_sources WHERE id = ?", (said["source_id"],)).fetchone()[0] == 1
        )
    ref = f"refs/notes/empirica/sources/{said['source_id']}"
    assert run("git", "for-each-ref", "--format=%(refname)", ref).stdout.strip() == ref
    assert run("git", "-C", str(other), "for-each-ref", "refs/notes").stdout == ""
