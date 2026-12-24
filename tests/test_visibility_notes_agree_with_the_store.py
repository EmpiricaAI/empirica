"""doctor compares every artifact's tag with its notes (goal 98f65db8); it used to pass on the absence of a rebuild marker. And the
reader under it, which a rebuild uses too: one git process for all notes instead of two for each."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from empirica.cli.command_handlers import doctor
from empirica.core.canonical.empirica_git import graph_note_export as gx

IDS = {
    name: f"{n:02x}000000-0000-4000-8000-{n:012x}"
    for n, name in enumerate(("same", "back", "hidden", "changed", "gone", "new"), 1)
}


def _git(root, *args, **kw):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True, **kw).stdout.strip()


@pytest.fixture
def practice(tmp_path, monkeypatch):
    monkeypatch.delenv("EMPIRICA_VISIBILITY_NOTES", raising=False)
    root = tmp_path / "p"
    (root / ".empirica" / "sessions").mkdir(parents=True)
    _git(root, "init", "-q")
    for key, value in (("user.email", "t@example.invalid"), ("user.name", "t")):
        _git(root, "config", key, value)
    _git(root, "commit", "-q", "--allow-empty", "-m", "c")
    conn = sqlite3.connect(root / ".empirica" / "sessions" / "sessions.db")
    conn.execute("CREATE TABLE project_findings (id TEXT PRIMARY KEY, visibility TEXT)")
    yield root, conn
    conn.close()


def _set(conn, name, tier):
    conn.execute("INSERT OR REPLACE INTO project_findings VALUES (?, ?)", (IDS[name], tier))
    conn.commit()


def _note(root, writer, entries):
    """What a checkout named ``writer`` wrote: {name: (tier, changed_at)}, one note for each shard."""
    shards: dict[str, dict] = {}
    for name, entry in entries.items():
        shards.setdefault(gx._visibility_shard(IDS[name]), {})[IDS[name]] = list(entry)
    for shard, tiers in shards.items():
        ref = f"{gx.VISIBILITY_PREFIX}/{writer}/{shard}"
        _git(root, "notes", f"--ref={ref}", "add", "-f", "-m", json.dumps({"tiers": tiers}), "HEAD")


def test_every_kind_of_difference_is_told_apart(practice):
    root, conn = practice
    for name, tier in {
        "same": "shared",
        "back": "shared",
        "hidden": "local",
        "changed": "local",
        "new": "shared",
    }.items():
        _set(conn, name, tier)
    _note(
        root,
        "one",
        {
            "same": ("shared", 5),
            "back": ("shared", 5),
            "hidden": ("public", 5),
            "changed": ("shared", 5),
            "gone": ("shared", 5),
        },
    )
    _note(root, "two", {"back": ("local", 9)})  # withdrawn later on another machine, and open here all the same
    gx.save_baseline(str(root), {IDS["changed"]: ["shared", 5.0], IDS["back"]: ["shared", 5.0]})
    found = gx.visibility_agreement(conn, str(root))
    assert {k: found[k] for k in ("agree", "pending", "elsewhere", "unnoted", "unread")} == {
        "agree": 1,
        "pending": 1,
        "elsewhere": 1,
        "unnoted": 1,
        "unread": 0,
    }
    assert {(i, store, note) for i, _table, store, note in found["differ"]} == {
        (IDS["back"], "shared", "local"),
        (IDS["hidden"], "local", "public"),
    }


def test_doctor_names_a_share_that_came_back_and_the_command_it_names_ends_it(practice):
    root, conn = practice
    _set(conn, "back", "shared")
    _note(root, "one", {"back": ("local", 9)})
    check = doctor.check_visibility_notes(root)
    assert (
        check.status == doctor.WARN
        and "1 of them open here though withdrawn" in check.detail
        and IDS["back"][:8] in check.detail
    )
    assert check.hint.startswith("empirica rebuild ")  # no remote here, and sync-pull refuses without one
    _git(root, "remote", "add", "origin", str(root))
    assert "sync-pull --rebuild" in doctor.check_visibility_notes(root).hint
    gx.apply_visibility_notes(conn, str(root), held_before=gx._held_ids(conn))  # what that command does to the tags
    assert doctor.check_visibility_notes(root).status == doctor.PASS


def test_doctor_passes_on_agreement_with_the_number_it_compared(practice):
    root, conn = practice
    for name in ("same", "hidden"):
        _set(conn, name, "shared")
    _note(root, "one", {"same": ("shared", 1), "hidden": ("shared", 1)})
    check = doctor.check_visibility_notes(root)
    assert check.status == doctor.PASS and "2 artifacts have the tag" in check.detail


def test_doctor_does_not_pass_when_it_could_not_look(practice, monkeypatch):
    root, conn = practice
    _set(conn, "same", "shared")

    def broken(*a, **k):
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(gx, "_first_notes", broken)
    check = doctor.check_visibility_notes(root)
    assert check.status == doctor.WARN and "not compared" in check.detail


def test_a_note_that_cannot_be_read_is_counted_not_dropped(practice):
    root, conn = practice
    _set(conn, "same", "shared")
    _set(conn, "back", "shared")
    _note(root, "one", {"same": ("shared", 1), "back": ("shared", 1)})
    ref = f"refs/notes/{gx.VISIBILITY_PREFIX}/one/{gx._visibility_shard(IDS['back'])}"
    blob = _git(root, "ls-tree", "-r", ref).split()[2]
    path = root / ".git" / "objects" / blob[:2] / blob[2:]
    path.chmod(0o644)
    path.unlink()
    found = gx.visibility_agreement(conn, str(root))
    assert found["unread"] == 1 and found["agree"] == 1
    check = doctor.check_visibility_notes(root)
    assert check.status == doctor.WARN and "1 note(s) could not be read" in check.detail


def test_a_folder_without_a_store_is_not_a_disagreement(practice):
    root, conn = practice
    conn.close()
    (root / ".empirica" / "sessions" / "sessions.db").unlink()
    check = doctor.check_visibility_notes(root)
    assert check.status == doctor.PASS and "no store here" in check.detail


# ── the reader ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_note_under_fan_out_folders_is_found(practice):
    """git moves notes into aa/bb… folders when a ref holds many; one written that way must still be read."""
    root, _conn = practice
    head = _git(root, "rev-parse", "HEAD")
    blob = _git(root, "hash-object", "-w", "--stdin", input='{"tiers": {"x": ["shared", 1]}}')
    leaf = _git(root, "mktree", input=f"100644 blob {blob}\t{head[4:]}\n")
    middle = _git(root, "mktree", input=f"040000 tree {leaf}\t{head[2:4]}\n")
    top = _git(root, "mktree", input=f"040000 tree {middle}\t{head[:2]}\n")
    commit = _git(root, "commit-tree", top, "-m", "n")
    _git(root, "update-ref", f"refs/notes/{gx.VISIBILITY_PREFIX}/w/ab", commit)
    assert gx._discover(str(root), gx.VISIBILITY_PREFIX) == [{"tiers": {"x": ["shared", 1]}}]


def test_the_same_note_under_two_refs_is_read_for_each_and_text_is_kept(practice):
    root, _conn = practice
    body = json.dumps({"falsifier": {"statement": "ligne\nдва 会"}}, ensure_ascii=False)
    for name in ("a", "b"):
        _git(root, "notes", f"--ref={gx.FALSIFIER_PREFIX}/{name}", "add", "-m", body, "HEAD")
    assert gx.discover_falsifier_notes(str(root)) == [{"statement": "ligne\nдва 会"}] * 2


def test_reading_does_not_cost_a_process_for_each_note(practice, monkeypatch):
    root, _conn = practice
    for n in range(12):
        _git(root, "notes", f"--ref={gx.LESSON_PREFIX}/{n}", "add", "-m", json.dumps({"n": n}), "HEAD")
    calls = []
    real = subprocess.run
    monkeypatch.setattr(gx.subprocess, "run", lambda *a, **k: calls.append(a) or real(*a, **k))
    assert sorted(p["n"] for p in gx._discover(str(root), gx.LESSON_PREFIX)) == list(range(12))
    assert len(calls) == 4  # the list, then the commits, the trees and the notes


def test_a_folder_that_is_no_repository_reads_as_no_notes(tmp_path):
    assert gx._discover(str(tmp_path), gx.VISIBILITY_PREFIX) == []
    assert Path(tmp_path).exists()


def _damage(root, ref):
    """Remove the commit ``ref`` points at, as a disk fault would."""
    name = _git(root, "rev-parse", f"refs/notes/{ref}")
    (root / ".git" / "objects" / name[:2] / name[2:]).unlink()


def test_one_damaged_note_costs_that_note_and_not_the_others(practice):
    """The listing opened every commit, so one missing object made git fail and the reader answer "no notes"."""
    root, _conn = practice
    for n in range(3):
        _git(root, "notes", f"--ref={gx.LESSON_PREFIX}/{n}", "add", "-m", json.dumps({"n": n}), "HEAD")
    _damage(root, f"{gx.LESSON_PREFIX}/1")
    assert sorted(p["n"] for p in gx._discover(str(root), gx.LESSON_PREFIX)) == [0, 2]
    assert gx._first_notes(str(root), gx.LESSON_PREFIX)[1] == 1


def test_a_note_that_was_removed_is_not_one_that_cannot_be_read(practice):
    root, _conn = practice
    _git(root, "notes", f"--ref={gx.LESSON_PREFIX}/1", "add", "-m", "{}", "HEAD")
    _git(root, "notes", f"--ref={gx.LESSON_PREFIX}/1", "remove", "HEAD")
    assert gx._first_notes(str(root), gx.LESSON_PREFIX) == ([], 0)


def test_when_git_fails_the_notes_are_unreadable_not_absent(practice, monkeypatch):
    root, _conn = practice

    def broken(*a, **k):
        raise subprocess.TimeoutExpired("git", 60)

    monkeypatch.setattr(gx.subprocess, "run", broken)
    with pytest.raises(gx.NotesUnreadable):
        gx._discover(str(root), gx.VISIBILITY_PREFIX)


@pytest.mark.parametrize("damaged", [True, False])
def test_a_share_whose_note_cannot_be_read_is_not_exported_as_withdrawn(practice, damaged):
    root, conn = practice
    _set(conn, "same", "shared")
    gx.export_visibility_notes(conn, str(root))
    ref = _git(root, "for-each-ref", "--format=%(refname)", f"refs/notes/{gx.VISIBILITY_PREFIX}/")
    conn.execute("DELETE FROM project_findings")  # the store is lost and rebuilt; its baseline file is still there
    held = gx.prepare_visibility_rebuild(conn, str(root))
    _set(conn, "same", "local")  # a rebuilt row comes back untagged
    if damaged:
        _damage(root, ref.removeprefix("refs/notes/"))
    gx.apply_visibility_notes(conn, str(root), held_before=held)
    assert (root / ".empirica" / gx.REBUILD_MARKER).exists() is damaged
    tier = conn.execute("SELECT visibility FROM project_findings").fetchone()[0]
    assert tier == ("local" if damaged else "shared")
    if damaged:
        assert IDS["same"] in gx._rows_of_unfinished_rebuild(conn, str(root))  # left out of the next export


def test_doctor_says_when_a_rebuild_would_open_what_is_private_here(practice):
    root, conn = practice
    _set(conn, "hidden", "local")
    _note(root, "one", {"hidden": ("public", 9)})
    check = doctor.check_visibility_notes(root)
    assert check.status == doctor.WARN and "would be OPENED by a rebuild" in check.hint


def test_doctor_does_not_pass_on_a_store_it_cannot_read(practice):
    root, conn = practice
    _set(conn, "same", "shared")
    conn.commit()
    _note(root, "one", {"same": ("shared", 1)})
    store = root / ".empirica" / "sessions" / "sessions.db"
    store.write_bytes(store.read_bytes()[:100] + b"\0" * 4000)
    assert doctor.check_visibility_notes(root).status == doctor.WARN
