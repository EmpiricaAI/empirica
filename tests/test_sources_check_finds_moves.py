"""sources-check finds where a missing source's file went (goal 55e1b8c3): 160 of 583 live sources pointed at files
that had moved or been deleted (2026-12-08). A rename in git, or the same name with the same content, is a move; the
source is re-pointed only with --repoint, keeping its id and edges."""

from __future__ import annotations

import hashlib
import json
import subprocess
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import sources_check_commands as sc


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _h(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "practice"
    (root / "docs").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "T")
    (root / "docs" / "plan.md").write_text("# Plan\n")
    (root / "docs" / "brief.md").write_text("# Brief\n")
    (root / "docs" / "gone.md").write_text("# Gone\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    (root / "archive").mkdir()
    _git(root, "mv", "docs/plan.md", "archive/plan-2026.md")  # a rename git records
    _git(root, "commit", "-qm", "move plan")
    (root / "notes").mkdir()
    (root / "docs" / "brief.md").rename(root / "notes" / "brief.md")  # a plain mv, same name, same content
    _git(root, "rm", "-q", "docs/gone.md")
    _git(root, "commit", "-qam", "shuffle")
    return root


def _sources():
    return [
        {"id": "s-plan", "title": "Plan", "source_url": "docs/plan.md", "content_hash": _h("# Plan\n")},
        {"id": "s-brief", "title": "Brief", "source_url": "docs/brief.md", "content_hash": _h("# Brief\n")},
        {"id": "s-gone", "title": "Gone", "source_url": "docs/gone.md", "content_hash": _h("# Gone\n")},
    ]


def _run(repo, capsys, **kw):
    calls = []
    args = SimpleNamespace(output="json", timeout=1.0, staleness_days=0, project_id="p", **kw)
    rc = sc.handle_sources_check_command(
        args,
        _list_sources=lambda _pid: _sources(),
        _probe=lambda url, t: ("live", "200"),
        _project_root=repo,
        _repoint=lambda sid, path: calls.append((sid, path)) or {"ok": True},
        _refresh=lambda sid: {"ok": True},
    )
    return rc, json.loads(capsys.readouterr().out), calls


def test_moves_are_found_and_only_suggested_without_the_flag(repo, capsys):
    rc, out, calls = _run(repo, capsys)
    moved = {m["id"]: (m["new_path"], m["via"]) for m in out["moved"]}
    assert moved["s-plan"] == (str(repo / "archive" / "plan-2026.md"), "git_rename")
    assert moved["s-brief"] == (str(repo / "notes" / "brief.md"), "same_content")
    assert [m["id"] for m in out["local_missing"]] == ["s-gone"]  # deleted: nothing to re-point, still missing
    assert calls == [] and rc == 1
    assert all("source-update --source-id" in m["command"] for m in out["moved"])


def test_apply_repoints_each_certain_move_through_source_update(repo, capsys):
    rc, out, calls = _run(repo, capsys, apply=True)
    assert sorted(calls) == [
        ("s-brief", str(repo / "notes" / "brief.md")),
        ("s-plan", str(repo / "archive" / "plan-2026.md")),
    ]
    assert {m["id"] for m in out["moved"] if m.get("repointed")} == {"s-plan", "s-brief"}
    assert rc == 1  # s-gone is still missing


def test_a_same_name_file_with_other_content_is_only_a_suggestion(repo, capsys):
    (repo / "elsewhere").mkdir()
    (repo / "elsewhere" / "gone.md").write_text("# A different document that happens to share the name\n")
    _rc, out, calls = _run(repo, capsys, apply=True)
    gone = next(m for m in out["moved"] if m["id"] == "s-gone")
    assert gone["via"] == "same_name" and not gone.get("repointed") and all(c[0] != "s-gone" for c in calls)


def test_a_unique_same_name_file_with_edited_content_is_suggested_never_applied(repo, capsys):
    (repo / "notes" / "brief.md").write_text("# Brief, edited after the move\n")
    _rc, out, calls = _run(repo, capsys, apply=True)
    brief = next(m for m in out["moved"] if m["id"] == "s-brief")
    assert brief["via"] == "same_name" and not brief.get("repointed")
    assert ("s-brief", str(repo / "notes" / "brief.md")) not in calls


def test_a_generic_name_is_never_matched_by_name(repo, capsys):
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "README.md").write_text("# readme\n")
    sources = [{"id": "s-r", "title": "R", "source_url": "old/README.md", "content_hash": None}]
    missing = [{"id": "s-r", "title": "R", "url": "old/README.md"}]
    assert sc.find_moves(repo, missing, sources) == []
