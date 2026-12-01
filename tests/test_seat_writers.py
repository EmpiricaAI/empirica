"""Writers record THIS clone's id in a shared repo as its own `owners` entry (goal c4714d29, David 2026-12-01).

The tracked top-level project_id of a shared repo may be another member's; every writer that used to set it (project-init,
identity reconcile and migration, project-register) writes the clone's own entry instead, and refuses before re-keying
anything when it cannot tell whose entry to write.
"""

from __future__ import annotations

import sqlite3

import pytest
import yaml

from empirica.utils import yaml_cache

DAVID, FRANCISCO = "d0000000-0000-4000-8000-00000000000d", "f0000000-0000-4000-8000-00000000000f"


def _clone(tmp_path, tracked: dict, tenant: str | None = "francisco"):
    emp = tmp_path / ".empirica"
    emp.mkdir(parents=True, exist_ok=True)
    (emp / "project.yaml").write_text(yaml.safe_dump(tracked, sort_keys=False))
    if tenant:
        (emp / "project.local.yaml").write_text(yaml.safe_dump({"tenant_slug": tenant}))
    yaml_cache.clear_cache()
    return tmp_path


def _tracked(root) -> dict:
    return yaml.safe_load((root / ".empirica" / "project.yaml").read_text())


SHARED = {"name": "empirica-consult", "seats": "per-clone", "project_id": DAVID, "owners": {"david": DAVID}}


def test_an_unmarked_repo_sets_the_top_level_id():
    out = yaml_cache.with_seat_project_id({"name": "p", "project_id": DAVID}, "/nowhere", FRANCISCO)
    assert out["project_id"] == FRANCISCO


def test_a_shared_repo_adds_the_clones_entry_and_keeps_the_top_level_id(tmp_path):
    root = _clone(tmp_path, SHARED)
    out = yaml_cache.with_seat_project_id(SHARED, root / ".empirica", FRANCISCO)
    assert out["owners"] == {"david": DAVID, "francisco": FRANCISCO}
    assert out["project_id"] == DAVID


def test_a_clone_without_a_tenant_cannot_record_an_entry(tmp_path):
    root = _clone(tmp_path, SHARED, tenant=None)
    with pytest.raises(ValueError, match="tenant_slug"):
        yaml_cache.with_seat_project_id(SHARED, root / ".empirica", FRANCISCO)


def test_a_shared_repo_without_owners_will_not_drop_the_unattributed_top_level_id(tmp_path):
    tracked = {"name": "c", "seats": "per-clone", "project_id": DAVID}
    root = _clone(tmp_path, tracked)
    with pytest.raises(ValueError, match="owners"):
        yaml_cache.with_seat_project_id(tracked, root / ".empirica", FRANCISCO)
    # The owner recording their own id seeds the map.
    assert yaml_cache.with_seat_project_id(tracked, root / ".empirica", DAVID)["owners"] == {"francisco": DAVID}


def test_reconcile_refuses_before_rekeying_anything(tmp_path):
    from empirica.core.identity_migration import reconcile_project_identity

    root = _clone(tmp_path, SHARED, tenant=None)
    with pytest.raises(ValueError):
        reconcile_project_identity(root, DAVID, FRANCISCO, workspace_db=tmp_path / "none.db")
    assert _tracked(root) == SHARED


def test_marking_a_repo_shared_names_the_existing_copys_owner(tmp_path):
    from empirica.cli.command_handlers.setup_claude_code import mark_shared_repo

    root = _clone(tmp_path, {"name": "c", "project_id": DAVID, "tenant_slug": "david"}, tenant=None)
    assert mark_shared_repo(root) is True
    tracked = _tracked(root)
    assert tracked["owners"] == {"david": DAVID} and "tenant_slug" not in tracked


def _store(root, project_id):
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, project_id TEXT, created_at TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('s1', ?, '2026-12-01')", (project_id,))
    conn.commit()
    conn.close()


def _store_ids(root):
    conn = sqlite3.connect(root / ".empirica" / "sessions" / "sessions.db")
    try:
        return {r[0] for r in conn.execute("SELECT project_id FROM sessions")}
    finally:
        conn.close()


def test_claiming_ones_own_copy_rekeys_this_clones_work_and_records_the_entry(tmp_path, monkeypatch):
    from empirica.cli.command_handlers import projects_commands as pc
    from empirica.core import identity_migration as im

    monkeypatch.setattr(im, "_rekey_workspace_db", lambda old, new, workspace_db=None: {})
    monkeypatch.setattr(im, "_rekey_registry_yaml", lambda old, new: False)
    root = _clone(tmp_path, SHARED)
    _store(root, DAVID)  # this clone's own work, done under the tracked id before the change

    claim = pc._claim_own_copy(root)

    assert claim is not None
    mine = claim["project_id"]
    assert mine not in (DAVID, FRANCISCO) and claim["rekeyed_from"] == DAVID
    assert _tracked(root)["owners"] == {"david": DAVID, "francisco": mine}
    assert _tracked(root)["project_id"] == DAVID
    assert _store_ids(root) == {mine}
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(root) == mine


def test_no_claim_outside_a_shared_repo_listing_owners(tmp_path):
    from empirica.cli.command_handlers import projects_commands as pc

    root = _clone(tmp_path, {"name": "p", "project_id": DAVID})
    assert pc._claim_own_copy(root) is None


def test_the_session_start_heal_never_rewrites_a_shared_repo(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    hooks = Path(__file__).resolve().parents[1] / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    spec = importlib.util.spec_from_file_location("session_init_hook", hooks / "session-init.py")
    assert spec and spec.loader
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    tracked = {"name": "c", "seats": "per-clone", "project_id": "empirica-consult", "owners": {"david": DAVID}}
    root = _clone(tmp_path, tracked)
    monkeypatch.setattr(hook, "_lookup_project_id_by_trajectory", lambda r: FRANCISCO)
    hook._heal_project_yaml_project_id_at_init(str(root))
    assert _tracked(root) == tracked
