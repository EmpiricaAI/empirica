"""Host vs Empirica identity: codex threads found through instance_id, stale pointers named, and the CLI's --project-id
rewrite reaching the right store (goal 62d369b7)."""

from __future__ import annotations

import json
import sqlite3

from empirica.core import grounding_card
from empirica.core.host_sessions import current_identity, pointer_files_naming, sessions_for_host

THREAD = "01a21cb8-d670-7143-8898-b897173b0575"


def test_a_codex_thread_is_found_through_instance_id_and_says_so():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT, start_time TEXT, end_time TEXT, "
        "parent_session_id TEXT, instance_id TEXT, practitioner_id TEXT)"
    )
    conn.executemany(
        "INSERT INTO sessions VALUES (?, 'lab', 'P', ?, NULL, NULL, ?, ?)",
        [
            ("codex-s", "2026-12-07T00:00:00+00:00", THREAD, None),
            ("pane-s", "2026-12-08T00:00:00+00:00", "tmux_21", None),
        ],
    )
    r = sessions_for_host(conn, THREAD)
    assert r["state"] == "found" and [(s["session_id"], s["matched_on"]) for s in r["sessions"]] == [
        ("codex-s", "instance_id")
    ]
    # a pane name is not a host id, so it does not make absence verifiable on its own
    assert r["recorded_since"] == "2026-12-07T00:00:00+00:00"


def test_a_stale_pointer_is_named_with_its_file(tmp_path):
    (tmp_path / ".empirica" / "instance_projects").mkdir(parents=True)
    (tmp_path / ".empirica" / "active_session_x").write_text(json.dumps({"session_id": "650d4a9a"}))
    (tmp_path / ".empirica" / "instance_projects" / "y.json").write_text(
        json.dumps({"empirica_session_id": "650d4a9a"})
    )
    (tmp_path / ".empirica" / "active_work_z.json").write_text(json.dumps({"empirica_session_id": "other"}))
    files = sorted(p["file"].rsplit("/", 1)[1] for p in pointer_files_naming("650d4a9a", home=tmp_path))
    assert files == ["active_session_x", "y.json"]


def test_current_identity_reports_codex_and_the_disagreeing_bindings(tmp_path):
    (tmp_path / ".empirica" / "instance_projects").mkdir(parents=True)
    (tmp_path / ".empirica" / f"active_work_{THREAD}.json").write_text(json.dumps({"empirica_session_id": "stale"}))
    (tmp_path / ".empirica" / "instance_projects" / f"{THREAD}.json").write_text(
        json.dumps({"empirica_session_id": "live"})
    )
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE sessions (session_id TEXT, end_time TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('live', NULL)")
    ident = current_identity(conn, home=tmp_path, environ={"CODEX_THREAD_ID": THREAD, "EMPIRICA_INSTANCE_ID": THREAD})
    assert ident["host_type"] == "codex" and ident["host_id"] == THREAD and ident["host_id_source"] == "CODEX_THREAD_ID"
    assert ident["bindings_disagree"] is True and ident["empirica_session_id"] == "stale"
    assert ident["session_in_store"] is False  # the first binding names a session the store does not hold


def test_practice_root_for_never_falls_back_to_the_current_folder(tmp_path, monkeypatch):
    """The CLI rewrites --project-id names to ids; an id the lookup did not know became Path(''), i.e. the cwd's practice."""
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("ai_id: here\n")
    monkeypatch.chdir(tmp_path)

    class Repo:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_project_by_name(self, name):
            return None

        def get_project_by_id(self, pid):
            return {"trajectory_path": str(tmp_path / "elsewhere" / ".empirica")} if pid == "known-id" else None

    from empirica.data.repositories import workspace_db

    monkeypatch.setattr(workspace_db.WorkspaceDBRepository, "open", classmethod(lambda cls, **k: Repo()))
    assert grounding_card.practice_root_for("unknown") is None
    (tmp_path / "elsewhere" / ".empirica").mkdir(parents=True)
    (tmp_path / "elsewhere" / ".empirica" / "project.yaml").write_text("ai_id: elsewhere\n")
    assert grounding_card.practice_root_for("known-id") == tmp_path / "elsewhere"
