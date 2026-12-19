"""POSTFLIGHT's copy of a session's findings into global_learnings follows the federation rule (goal ff2a1721).

David's ruling 2026-10-06: only shared/public, unresolved artifacts enter global_learnings. sync_high_impact_to_global and
purge_ineligible_from_global applied it; auto_sync_session_to_global, run at every POSTFLIGHT, did not, and re-added local
findings (102 of core's 1,863 global points, measured 2026-12-19)."""

from __future__ import annotations

from empirica.core.qdrant import decay


def test_only_shared_or_public_unresolved_findings_of_this_session_are_copied(tmp_path, monkeypatch):
    from empirica.data.session_database import SessionDatabase

    store = tmp_path / ".empirica" / "sessions" / "sessions.db"
    store.parent.mkdir(parents=True)
    db = SessionDatabase(db_path=str(store))
    pid = db.create_project(name="p")
    rows = [
        ("f-shared", "S", 0.9, "shared", 0),
        ("f-public", "S", 0.8, "public", 0),
        ("f-local", "S", 0.9, "local", 0),
        ("f-default", "S", 0.9, None, 0),
        ("f-resolved", "S", 0.9, "shared", 1),
        ("f-low", "S", 0.5, "shared", 0),
        ("f-other-session", "T", 0.9, "shared", 0),
    ]
    for fid, sid, impact, vis, resolved in rows:
        db.conn.execute(
            "INSERT INTO project_findings (id, project_id, session_id, finding, impact, visibility, is_resolved, created_timestamp, finding_data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, '{}')",
            (fid, pid, sid, f"text {fid}", impact, vis, resolved),
        )
    db.conn.commit()
    db.close()

    copied = []
    monkeypatch.setattr(decay, "_check_qdrant_available", lambda: True)
    monkeypatch.setattr(
        "empirica.utils.session_resolver.InstanceResolver.project_path", staticmethod(lambda: str(tmp_path))
    )
    monkeypatch.setattr(
        "empirica.core.qdrant.global_sync.embed_to_global", lambda **kw: copied.append(kw["item_id"]) or True
    )
    monkeypatch.setattr(decay, "embed_to_global", lambda **kw: copied.append(kw["item_id"]) or True, raising=False)
    assert decay.auto_sync_session_to_global(pid, "S") == 2
    assert sorted(copied) == ["f-public", "f-shared"]
