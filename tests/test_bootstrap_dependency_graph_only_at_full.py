"""The dependency graph is built only for an explicit --depth full (goal f586c30f).

At the default depth it was 60 KB of the 175 KB the session hooks receive, and nothing they render reads it."""

from __future__ import annotations

import subprocess
from unittest.mock import patch


def test_the_default_depth_does_not_build_the_dependency_graph(tmp_path, monkeypatch):
    from empirica.data.session_database import SessionDatabase

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    db_path = tmp_path / ".empirica" / "sessions" / "sessions.db"
    db_path.parent.mkdir(parents=True)
    monkeypatch.setenv("EMPIRICA_SESSION_DB", str(db_path))
    db = SessionDatabase(db_path=str(db_path))
    calls = []
    try:
        pid = db.create_project(name="light")
        with patch.object(
            SessionDatabase,
            "_generate_dependency_summary",
            lambda self, root: calls.append(root) or {"module_count": 1},
        ):
            default = db.bootstrap_project_breadcrumbs(pid, project_root=str(tmp_path))
            assert calls == [] and "dependency_graph" not in default
            full = db.bootstrap_project_breadcrumbs(pid, project_root=str(tmp_path), depth="full")
    finally:
        db.close()
    assert calls == [str(tmp_path)] and full["dependency_graph"] == {"module_count": 1}
