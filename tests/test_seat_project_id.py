"""A member's clone of a shared practice reads its OWN copy's id (goal c4714d29, David 2026-12-01).

A repo marked `seats: per-clone` lists each member's copy in the tracked `owners: {<tenant_slug>: <project_id>}`; the
clone's tenant comes from its untracked project.local.yaml. The seat's id is `owners[my tenant]`, never the top-level
id or another member's entry: that fallback is how a member's clone joined the owner's copy.
"""

from __future__ import annotations

import yaml

from empirica.utils import yaml_cache

DAVID, FRANCISCO = "d0000000-0000-4000-8000-00000000000d", "f0000000-0000-4000-8000-00000000000f"


def _repo(tmp_path, tracked: dict, local: dict | None = None):
    emp = tmp_path / ".empirica"
    emp.mkdir(parents=True, exist_ok=True)
    (emp / "project.yaml").write_text(yaml.safe_dump(tracked))
    if local is not None:
        (emp / "project.local.yaml").write_text(yaml.safe_dump(local))
    yaml_cache.clear_cache()
    return tmp_path


def _shared(owners=None, top=DAVID):
    data = {"name": "empirica-consult", "seats": "per-clone", "project_id": top}
    if owners is not None:
        data["owners"] = owners
    return data


def test_each_member_reads_their_own_entry(tmp_path):
    owners = {"david": DAVID, "francisco": FRANCISCO}
    a = _repo(tmp_path / "a", _shared(owners), {"tenant_slug": "david"})
    b = _repo(tmp_path / "b", _shared(owners), {"tenant_slug": "francisco"})
    assert yaml_cache.load_project_yaml(a)["project_id"] == DAVID
    assert yaml_cache.load_project_yaml(b)["project_id"] == FRANCISCO
    assert yaml_cache.seat_project_id(b) == FRANCISCO


def test_a_member_without_an_entry_has_no_id_never_the_top_level_one(tmp_path):
    root = _repo(tmp_path, _shared({"david": DAVID}), {"tenant_slug": "francisco"})
    assert "project_id" not in yaml_cache.load_project_yaml(root)
    assert yaml_cache.seat_project_id(root) is None


def test_a_clone_that_does_not_know_its_tenant_has_no_id(tmp_path):
    root = _repo(tmp_path, _shared({"david": DAVID}))
    assert yaml_cache.seat_project_id(root) is None


def test_a_shared_repo_without_an_owners_map_reads_as_before(tmp_path):
    root = _repo(tmp_path, _shared(None), {"tenant_slug": "francisco"})
    assert yaml_cache.seat_project_id(root) == DAVID


def test_an_unmarked_repo_ignores_owners_and_reads_the_top_level_id(tmp_path):
    root = _repo(tmp_path, {"name": "p", "project_id": DAVID, "owners": {"x": FRANCISCO}, "tenant_slug": "x"})
    assert yaml_cache.seat_project_id(root) == DAVID


def test_a_malformed_owners_entry_is_not_an_id(tmp_path):
    root = _repo(tmp_path, _shared({"francisco": ["nope"]}), {"tenant_slug": "francisco"})
    assert yaml_cache.seat_project_id(root) is None


def test_no_project_yaml_is_none(tmp_path):
    assert yaml_cache.seat_project_id(tmp_path) is None


def _store_with_session(root, project_id):
    import sqlite3

    db = root / ".empirica" / "sessions"
    db.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db / "sessions.db")
    conn.execute("CREATE TABLE sessions (project_id TEXT, created_at TEXT)")
    conn.execute("INSERT INTO sessions VALUES (?, '2026-12-01')", (project_id,))
    conn.commit()
    conn.close()


def test_the_central_resolver_gives_a_member_their_own_copy(tmp_path):
    from empirica.utils.session_resolver import _get_project_id_from_local_db

    root = _repo(tmp_path, _shared({"david": DAVID, "francisco": FRANCISCO}), {"tenant_slug": "francisco"})
    assert _get_project_id_from_local_db(root) == FRANCISCO


def test_an_unregistered_member_never_gets_the_owners_id_from_their_store(tmp_path):
    """The member's sessions.db still carries the owner's id from before; the resolver must not resurrect it."""
    from empirica.utils.session_resolver import _get_project_id_from_local_db

    root = _repo(tmp_path, _shared({"david": DAVID}), {"tenant_slug": "francisco"})
    _store_with_session(root, DAVID)
    assert _get_project_id_from_local_db(root) is None


def test_an_unmarked_repo_without_an_id_still_falls_back_to_its_store(tmp_path):
    from empirica.utils.session_resolver import _get_project_id_from_local_db

    root = _repo(tmp_path, {"name": "p"})
    _store_with_session(root, FRANCISCO)
    assert _get_project_id_from_local_db(root) == FRANCISCO


def test_load_project_config_never_keeps_the_owners_id_for_an_unregistered_member(tmp_path):
    from empirica.config.project_config_loader import load_project_config

    root = _repo(tmp_path, _shared({"david": DAVID}), {"tenant_slug": "francisco"})
    cfg = load_project_config(root)
    assert cfg is not None
    assert cfg.project_id is None
