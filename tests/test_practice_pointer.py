"""One owner per document (goal 5523eef5, David 2026-12-08/09): a source whose file lives in another practice's
repository points at that practice's own source (practice://<owner>/<source id>) instead of holding a copy; when the
owner keeps it local, the pointer shows title, owner and path only, never the content."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from empirica.core import practice_pointer as pp
from empirica.core import source_view as sv

COLS = ("id TEXT, title TEXT, source_url TEXT, canonical_path TEXT, visibility TEXT, source_type TEXT, mime_type TEXT, "
        "description TEXT, session_id TEXT, cortex_uuid TEXT, content_hash TEXT, lifecycle_audit_log TEXT, archived INT DEFAULT 0")  # fmt: skip


def _practice(base, name):
    root = base / name
    (root / ".empirica" / "sessions").mkdir(parents=True)
    (root / "docs").mkdir()
    conn = sqlite3.connect(str(root / ".empirica" / "sessions" / "sessions.db"))
    conn.execute(f"CREATE TABLE epistemic_sources ({COLS})")
    return root, conn


@pytest.fixture
def two(tmp_path):
    holder, hc = _practice(tmp_path, "holder")
    owner, oc = _practice(tmp_path, "owner")
    (owner / "docs" / "plan.md").write_text("# Owner's plan\n")
    (owner / "docs" / "open.md").write_text("# Shared doc\n")
    oc.execute("INSERT INTO epistemic_sources (id, title, source_url, canonical_path, visibility) VALUES "
               "('o-plan', 'Plan', 'docs/plan.md', 'docs/plan.md', 'local'), "
               "('o-open', 'Open', 'docs/open.md', 'docs/open.md', 'shared')")  # fmt: skip
    oc.commit()
    hc.execute("INSERT INTO epistemic_sources (id, title, source_url, visibility) VALUES (?, 'Their plan', ?, 'local')",
               ("h-plan", str(owner / "docs" / "plan.md")))  # fmt: skip
    hc.execute("INSERT INTO epistemic_sources (id, title, source_url, visibility) VALUES (?, 'Unregistered', ?, 'local')",
               ("h-other", str(owner / "docs" / "open.md")))  # fmt: skip
    (owner / "docs" / "loose.md").write_text("# not registered by the owner\n")
    hc.execute("INSERT INTO epistemic_sources (id, title, source_url, visibility) VALUES (?, 'Loose', ?, 'local')",
               ("h-loose", str(owner / "docs" / "loose.md")))  # fmt: skip
    hc.commit()
    return holder, hc, owner


def test_sources_held_for_another_practice_are_listed_with_the_owners_source(two):
    holder, hc, _owner = two
    held = {h["id"]: h for h in pp.held_for_others(hc, holder)}
    assert held["h-plan"]["owner"] == "owner" and held["h-plan"]["owner_source_id"] == "o-plan"
    assert "source-update --source-id h-plan --url practice://owner/o-plan" in held["h-plan"]["command"]
    assert held["h-loose"]["owner_source_id"] is None and "ask owner to register" in held["h-loose"]["action"]


def test_a_pointer_to_a_local_source_shows_title_owner_and_path_never_content(two):
    holder, hc, _owner = two
    hc.execute("UPDATE epistemic_sources SET source_url = 'practice://owner/o-plan' WHERE id = 'h-plan'")
    view = sv.load(hc, {"kind": "source", "id": "h-plan"}, str(holder))
    assert view["missing"] == "owned_local" and view["owner"] == "owner" and view["owner_title"] == "Plan"
    assert "Owner's plan" not in json.dumps(view) and "owner" in sv.render_terminal(view)


def test_a_pointer_to_a_shared_source_shows_its_content(two):
    holder, hc, _owner = two
    hc.execute("UPDATE epistemic_sources SET source_url = 'practice://owner/o-open' WHERE id = 'h-other'")
    view = sv.load(hc, {"kind": "source", "id": "h-other"}, str(holder))
    assert "Shared doc" in (view.get("text") or "") and not view.get("missing")


def test_repointing_to_a_practice_pointer_needs_no_fetch(two, monkeypatch, capsys):
    holder, _hc, _owner = two
    from empirica.cli.command_handlers import sources_update_commands as su

    db_file = holder / ".empirica" / "sessions" / "sessions.db"

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(str(db_file))

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    monkeypatch.setattr("empirica.core.canonical.empirica_git.due_note.restamp_source", lambda *a, **k: None)
    args = SimpleNamespace(source_id="h-plan", url="practice://owner/o-plan", review=None, output="json")
    assert su.handle_source_update_command(args) == 0
    url, cpath, log = (
        sqlite3.connect(str(db_file))
        .execute("SELECT source_url, canonical_path, lifecycle_audit_log FROM epistemic_sources WHERE id = 'h-plan'")
        .fetchone()
    )
    assert url == "practice://owner/o-plan" and cpath is None and json.loads(log)[-1]["event"] == "repointed"
