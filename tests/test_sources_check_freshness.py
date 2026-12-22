"""sources-check notices a source whose file changed since it was registered (goal 15ad49c2): 33 sources' files had
changed (2026-12-08), so their recorded content identity was stale. Listed always; refreshed only with --apply.
Changed content is freshness, not rot: it never fails the check on its own."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

from empirica.cli.command_handlers import sources_check_commands as sc


def _h(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _run(root, capsys, sources, **kw):
    refreshed = []
    args = SimpleNamespace(output="json", timeout=1.0, staleness_days=0, project_id="p", **kw)
    rc = sc.handle_sources_check_command(
        args,
        _list_sources=lambda _pid: sources,
        _probe=lambda url, t: ("live", "200"),
        _project_root=root,
        _repoint=lambda sid, path: {"ok": True},
        _refresh=lambda sid: refreshed.append(sid) or {"ok": True},
    )
    return rc, json.loads(capsys.readouterr().out), refreshed


def _world(tmp_path):
    root = tmp_path / "practice"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "plan.md").write_text("# Plan, edited\n")
    (root / "docs" / "same.md").write_text("# Same\n")
    (root / "docs" / "unhashed.md").write_text("# No identity recorded\n")
    return root, [
        {"id": "s-plan", "title": "Plan", "source_url": "docs/plan.md", "content_hash": _h("# Plan\n")},
        {"id": "s-same", "title": "Same", "source_url": "docs/same.md", "content_hash": _h("# Same\n")},
        {"id": "s-none", "title": "None", "source_url": "docs/unhashed.md", "content_hash": None},
    ]


def test_a_changed_file_is_listed_and_does_not_fail_the_check(tmp_path, capsys):
    root, sources = _world(tmp_path)
    rc, out, refreshed = _run(root, capsys, sources)
    assert [c["id"] for c in out["changed"]] == ["s-plan"]
    assert out["changed"][0]["new_hash"] == _h("# Plan, edited\n") and refreshed == [] and rc == 0


def test_apply_refreshes_each_changed_source(tmp_path, capsys):
    root, sources = _world(tmp_path)
    _rc, out, refreshed = _run(root, capsys, sources, apply=True)
    assert refreshed == ["s-plan"] and out["changed"][0]["refreshed"] is True


def test_a_refresh_pushes_a_body_only_where_cortex_already_holds_one(monkeypatch, tmp_path):
    import hashlib
    import sqlite3

    import empirica.data.session_database as sdb
    from empirica.cli.command_handlers import projects_commands
    from empirica.cli.command_handlers import sources_reconcile_commands as rc

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, size_bytes INT, canonical_path TEXT, "
        "mime_type TEXT, source_type TEXT, visibility TEXT)"
    )
    doc = tmp_path / "a.md"
    doc.write_text("the text now")
    rows = [("local", "c-local", "local"), ("held", "c-held", "shared"), ("notheld", "c-new", "shared")]
    for sid, cuuid, vis in rows:
        conn.execute(
            "INSERT INTO epistemic_sources VALUES (?, ?, 10, ?, 'text/markdown', 'doc', ?)", (sid, cuuid, str(doc), vis)
        )
    older = hashlib.sha256(b"the text before the edit").hexdigest()  # what Cortex holds: behind the file

    class FakeDB:
        def __init__(self):
            self.conn = conn

        def close(self):
            pass

    pushed = []
    monkeypatch.setattr(sdb, "SessionDatabase", FakeDB)
    monkeypatch.setattr(projects_commands, "_resolve_cortex_config", lambda a: ("https://cortex.invalid", "k"))
    monkeypatch.setattr(rc, "_catalogue_held", lambda u, k: {"c-held": older, "c-local": older})
    monkeypatch.setattr(
        rc, "_maybe_push_small_body", lambda u, k, c, d, replace=False: pushed.append((c, replace)) or {"pushed": True}
    )
    cache: dict = {}
    assert sc._push_body_if_held("local", cache) is None  # a local source never leaves the machine
    assert sc._push_body_if_held("notheld", cache) is None  # Cortex has no body for it: nothing new is sent
    assert sc._push_body_if_held("held", cache) is True
    assert pushed == [("c-held", True)]  # a body Cortex holds that is behind the file is REPLACED (it was a 409 before)


def test_a_refresh_that_fails_under_apply_fails_the_check(tmp_path, capsys):
    root, sources = _world(tmp_path)
    args = SimpleNamespace(output="json", timeout=1.0, staleness_days=0, project_id="p", apply=True)
    rc = sc.handle_sources_check_command(
        args, _list_sources=lambda _pid: sources, _probe=lambda url, t: ("live", "200"), _project_root=root,
        _repoint=lambda sid, path: {"ok": True}, _refresh=lambda sid: {"ok": False, "error": "unreachable"},
    )  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["changed"][0]["refresh_error"] == "unreachable"
