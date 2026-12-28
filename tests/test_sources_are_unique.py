"""Registering the same thing twice gives one source, whoever and whatever registers it (goal e193e39b, David 2026-12-27: sources must be
unique). Before, no writer looked for an existing one: 88 of 983 live sources on one machine were copies."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys

import pytest

from empirica.core.sources.identity import place_of
from tests.practice_box import ROOT, _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]

# ruff: noqa: F811 (a test takes the fixture it imports by name)

CLI = (sys.executable, "-m", "empirica.cli.cli_core")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text(
        '[user]\n\tname = t\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n[protocol "file"]\n\tallow = always\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    made = tmp_path / "one"
    (made / "docs").mkdir(parents=True)
    (made / "docs" / "guide.md").write_text("first\n")
    git(made, "init", "-q")
    git(made, "add", ".")
    git(made, "commit", "-q", "-m", "c")
    return made


# --- what makes two addresses the same


def same(a, b, root=None, other=None):
    first, second = place_of(a, root), place_of(b, other or root)
    assert first and second
    return first == second


@pytest.mark.parametrize(
    "other",
    [
        "http://Example.org/a/",
        "https://example.org:443/a#:~:text=part",
        "https://me:secret@example.org/a",
        " https://example.org/a ",
    ],
)
def test_spellings_of_one_web_page_are_one(other):
    assert same(other, "https://example.org/a")


@pytest.mark.parametrize(
    "other",
    [
        "https://example.org/b",
        "https://example.org/a?id=2",
        "https://docs.example.org/a",
        "https://example.org:8443/a",
        "https://example.org/A",
        "https://example.org/a#/doc/1",
        "https://example.org/a#111",
    ],
)
def test_other_pages_are_other_sources(other):
    assert not same(other, "https://example.org/a")
    assert not same("https://example.org/#/doc/1", "https://example.org/#/doc/2")
    assert not same("https://mail.example.org/u/0/#inbox/A", "https://mail.example.org/u/0/#inbox/B")


def test_a_record_is_known_by_its_address():
    assert same("record:o/contact/42", "record:o/contact/42/") and not same(
        "record:o/contact/42", "record:o/contact/43"
    )


def test_a_file_is_the_same_by_every_path_to_it(repo, tmp_path):
    (tmp_path / "link").symlink_to(repo / "docs")
    assert same("docs/guide.md", "guide.md", repo, repo / "docs")
    assert same("docs/guide.md", f"file://{repo}/docs/../docs/guide.md", repo)
    assert same("docs/guide.md", str(tmp_path / "link" / "guide.md"), repo)
    assert not same("docs/guide.md", "guide.md", repo)


def test_projects_made_from_one_template_and_files_with_one_content_stay_apart(repo, tmp_path):
    for name in ("acme", "globex"):
        git(tmp_path, "clone", "-q", str(repo), name)
    assert not same("docs/guide.md", "docs/guide.md", tmp_path / "acme", tmp_path / "globex")
    for name in ("mon.md", "tue.md"):
        (repo / name).write_text("template")
    assert not same("mon.md", "tue.md", repo)


# --- every way of registering


@pytest.fixture
def lab(box):
    practice, run = box
    session = _preflight(run)["session_id"]
    (practice / "docs").mkdir()
    (practice / "docs" / "guide.md").write_text("first\n")
    run("git", "add", "docs")
    run("git", "commit", "-q", "-m", "docs")

    def say(*command, stdin=""):
        done = run(*CLI, *command, stdin=stdin)
        assert done.returncode == 0, done.stdout + done.stderr[-500:]
        return json.loads(done.stdout)

    def rows(where="COALESCE(archived, 0) = 0"):
        store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
        store.row_factory = sqlite3.Row
        return [dict(r) for r in store.execute(f"SELECT * FROM epistemic_sources WHERE {where} ORDER BY discovered_at")]

    return practice, say, rows, ("--session-id", session, "--output", "json"), session


def test_registering_a_file_again_after_an_edit_returns_the_same_source(lab):
    practice, say, rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)
    before = rows()[0]["content_hash"]
    (practice / "docs" / "guide.md").write_text("second\n")
    again = say("source-add", "--title", "The guide", "--path", str(practice / "docs" / "guide.md"), "--praxic", *tail)
    assert again["source_id"] == first["source_id"] and again["already_registered"] and again["content_changed"]
    (row,) = rows()
    assert row["title"] == "Guide" and row["content_hash"] != before


def test_a_draft_stays_one_source_when_it_is_edited_and_committed(lab):
    practice, say, rows, tail, _ = lab
    ids = set()
    for step in ("one", "two", "three"):
        (practice / "draft.md").write_text(step)
        if step == "three":
            git(practice, "add", "draft.md")
            git(practice, "commit", "-q", "-m", "draft")
        ids.add(say("source-add", "--title", "Draft", "--path", "draft.md", "--praxic", *tail)["source_id"])
    assert len(ids) == 1 == len(rows())


def test_every_way_of_naming_a_place_finds_it(lab):
    practice, say, rows, tail, session = lab
    page = "http://127.0.0.1:9/page"
    source = say("source-add", "--title", "Page", "--url", page, "--noetic", *tail)["source_id"]
    say("finding-log", "--finding", "f", "--cite", "The page", "--cite-url", page + "/", *tail)
    nodes = [
        {"ref": "s", "type": "source", "data": {"title": "p", "url": page + "#:~:text=x"}},
        {"ref": "f", "type": "finding", "data": {"finding": "g"}},
    ]
    graph = {"session_id": session, "nodes": nodes, "edges": [{"from": "f", "to": "s", "relation": "sourced_from"}]}
    say("log-artifacts", "-", stdin=json.dumps(graph))
    assert [r["id"] for r in rows()] == [source]
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    cited = store.execute(
        "SELECT COUNT(*) FROM artifact_edges WHERE to_id = ? AND relation = 'sourced_from'", (source,)
    ).fetchone()[0]
    assert cited == 2


def test_registering_again_can_share_a_source_and_never_unshares_it(lab):
    _practice, say, rows, tail, _ = lab
    for asked, held in (("local", "local"), ("shared", "shared"), ("local", "shared"), ("public", "public")):
        say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", "--visibility", asked, *tail)
        assert [r["visibility"] for r in rows()] == [held]


def test_an_archived_source_is_not_brought_back(lab):
    _practice, say, rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    say("source-archive", "--source-id", first, "--reason", "user_deleted", "--output", "json")
    second = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    assert second != first and [r["id"] for r in rows()] == [second]


# --- copies made before


def test_copies_are_merged_with_their_citations_and_nothing_is_deleted(lab):
    practice, say, rows, tail, _ = lab
    keep = say("source-add", "--title", "Guide", "--path", str(practice / "docs" / "guide.md"), "--noetic", *tail)[
        "source_id"
    ]
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    names = [r[1] for r in store.execute("PRAGMA table_info(epistemic_sources)")]
    both = say("finding-log", "--finding", "cites both", "--source", keep, *tail)["finding_id"]
    for copy in ("copy-1", "copy-2"):  # as the writers before this one made them: no key, another content
        picked = ", ".join(
            {"id": f"'{copy}'", "content_hash": f"'sha256:{copy}'", "discovered_at": "discovered_at + 100"}.get(n, n)
            for n in names
        )
        store.execute(f"INSERT INTO epistemic_sources SELECT {picked} FROM epistemic_sources WHERE id = ?", (keep,))
        store.execute(
            "INSERT INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'sourced_from')", (both, copy)
        )
    store.commit()
    only = say("finding-log", "--finding", "cites a copy", *tail)["finding_id"]
    store.execute("INSERT INTO artifact_edges (from_id, to_id, relation) VALUES (?, 'copy-1', 'sourced_from')", (only,))
    store.execute("UPDATE project_findings SET source_refs = ? WHERE id = ?", (json.dumps(["copy-1", keep]), only))
    store.commit()

    seen = say("sources-check", "--merge", "--output", "json")
    assert (seen["applied"], seen["sources"], seen["copies"]) == (False, 1, 2) and len(rows()) == 3
    done = say("sources-check", "--merge", "--apply", "--output", "json")
    assert done["failed"] == [] and [r["id"] for r in rows()] == [done["groups"][0]["keep"]["id"]]
    kept = rows()[0]["id"]
    assert {(r["archive_reason"], r["archive_target_id"]) for r in rows("archived = 1")} == {("superseded", kept)}
    links = store.execute(
        "SELECT from_id, to_id FROM artifact_edges WHERE relation = 'sourced_from' ORDER BY 1"
    ).fetchall()
    assert sorted(links) == sorted([(both, kept), (only, kept)])
    assert json.loads(
        store.execute("SELECT source_refs FROM project_findings WHERE id = ?", (only,)).fetchone()[0]
    ) == [kept]
    assert say("sources-check", "--merge", "--output", "json")["sources"] == 0


def _copy(practice, source, **changed):
    """Another row for the same source, as the writers before this one made them."""
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    names = [r[1] for r in store.execute("PRAGMA table_info(epistemic_sources)")]
    changed = {"id": "copy-1", "discovered_at": 9e9} | changed
    picked = ", ".join("?" if n in changed else n for n in names)
    values = [changed[n] for n in names if n in changed]
    store.execute(
        f"INSERT INTO epistemic_sources SELECT {picked} FROM epistemic_sources WHERE id = ?", (*values, source)
    )
    store.commit()
    return store


def test_copies_shared_differently_wait_for_a_person(lab):
    practice, say, rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    _copy(practice, first, visibility="shared")
    seen = say("sources-check", "--merge", "--apply", "--output", "json")
    assert ("shared differently" in seen["groups"][0]["wait"], seen["groups"][0]["merged"], len(rows())) == (
        True,
        False,
        2,
    )


def test_the_oldest_is_kept_with_what_was_said_only_about_the_copy(lab):
    practice, say, rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    said = {"description": "why it matters", "importance": "core", "importance_confirmed": 1, "cortex_uuid": None}
    store = _copy(practice, first, **said)
    store.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, discovered_at, archived, archive_target_id) VALUES ('old', 'p', 'document', 'o', 1, 1, 'copy-1')"
    )
    store.commit()
    assert say("sources-check", "--merge", "--apply", "--output", "json")["failed"] == []
    (row,) = rows()
    assert (row["id"], row["description"], row["importance"], row["importance_confirmed"]) == (
        first,
        "why it matters",
        "core",
        1,
    )
    assert store.execute("SELECT archive_target_id FROM epistemic_sources WHERE id = 'old'").fetchone()[0] == first


# --- the scenarios an independent review reproduced (2026-12-27): two things taken for one, mostly


def test_a_cited_page_is_its_address_and_not_the_snapshot_of_it(lab):
    practice, say, rows, tail, _ = lab
    for name in ("a", "b"):  # two sites that answered with the same text, as a cite with a snapshot stores them
        source = say(
            "source-add", "--title", name, "--url", f"https://{name}.example.invalid/terms", "--noetic", *tail
        )["source_id"]
        store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
        store.execute(
            "UPDATE epistemic_sources SET canonical_path = '.empirica/sources/web/x.txt', content_hash = 'sha256:1' WHERE id = ?",
            (source,),
        )
        store.commit()
    assert say("sources-check", "--merge", "--output", "json")["sources"] == 0
    again = say("source-add", "--title", "b", "--url", "https://b.example.invalid/terms/", "--noetic", *tail)
    assert again["source_id"] == source and len(rows()) == 2


def test_a_name_typed_in_a_subfolder_is_not_the_file_at_the_root(lab):
    practice, say, rows, tail, _ = lab
    run = [*CLI, "source-add", "--title", "Docs plan", "--path", "plan.md", "--noetic", *tail]
    (practice / "docs" / "plan.md").write_text("in docs")
    (practice / "plan.md").write_text("at the root")
    env = {
        "HOME": str(practice.parent),
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": str(ROOT),
        "EMPIRICA_QDRANT_URL": "http://127.0.0.1:9",
        "CLAUDE_CODE_SESSION_ID": "s1",
        "CLAUDE_PID": "1",
    }
    done = subprocess.run(run, cwd=practice / "docs", env=env, capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stdout + done.stderr[-300:]
    root = say("source-add", "--title", "Root plan", "--path", "plan.md", "--noetic", *tail)
    assert "already_registered" not in root and len(rows()) == 2


def test_a_source_pointed_elsewhere_is_known_by_its_new_address(lab):
    practice, say, _rows, tail, _ = lab
    first = say("source-add", "--title", "Alpha", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    git(practice, "mv", "docs/guide.md", "docs/alpha.md")
    say("source-update", "--source-id", first, "--url", "docs/alpha.md", "--output", "json")
    (practice / "docs" / "guide.md").write_text("another document")
    other = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    assert other != first
    assert say("source-add", "--title", "Alpha", "--path", "docs/alpha.md", "--noetic", *tail)["source_id"] == first


def test_citing_a_page_does_not_share_a_source_that_was_kept_local(lab):
    _practice, say, rows, tail, _ = lab
    page = "http://127.0.0.1:9/vendor"
    say("source-add", "--title", "Shortlist", "--url", page, "--noetic", "--visibility", "local", *tail)
    say("finding-log", "--finding", "f", "--cite-url", page, "--visibility", "shared", *tail)
    assert [r["visibility"] for r in rows()] == ["local"]


def test_a_document_named_another_way_counts_as_registered(lab):
    from empirica.core.source_prompt import registered

    practice, say, _rows, tail, _ = lab
    say("source-add", "--title", "D", "--url", "https://claude.ai/artifact/1/", "--praxic", *tail)
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    assert registered(store, "https://claude.ai/artifact/1") and not registered(store, "https://claude.ai/artifact/2")


def test_a_source_under_an_earlier_project_id_is_found(lab):
    practice, say, _rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("UPDATE epistemic_sources SET project_id = 'earlier'")
    store.commit()
    assert say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"] == first


def test_the_content_an_earlier_registration_had_is_on_record(lab):
    practice, say, rows, tail, _ = lab
    say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)
    before = rows()[0]["content_hash"]
    (practice / "docs" / "guide.md").write_text("second\n")
    say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)
    event = json.loads(rows()[0]["lifecycle_audit_log"])[-1]
    assert (event["old_content_hash"], event["new_content_hash"]) == (before, rows()[0]["content_hash"])


def test_two_files_with_one_address_beside_them_stay_two(lab):
    practice, say, rows, tail, _ = lab
    ids = []
    for name in ("ch1.md", "ch2.md", "ch1.md"):
        (practice / name).write_text(name)
        ids.append(
            say(
                "source-add",
                "--title",
                name,
                "--path",
                name,
                "--url",
                "https://book.example.invalid",
                "--praxic",
                *tail,
            )["source_id"]
        )
    assert ids[0] == ids[2] != ids[1] and len(rows()) == 2
    assert say("sources-check", "--merge", "--output", "json")["sources"] == 0


def test_reports_two_agents_wrote_in_their_worktrees_stay_two(repo, tmp_path):
    git(repo, "worktree", "add", "-q", str(tmp_path / "tree"), "-b", "side")
    for folder in (repo, tmp_path / "tree"):
        (folder / "REPORT.md").write_text(str(folder))
        git(folder, "add", "REPORT.md")
        git(folder, "commit", "-q", "-m", "report")
    assert not same("REPORT.md", str(tmp_path / "tree" / "REPORT.md"), repo)


@pytest.mark.parametrize("asked", [(), ("--visibility", "local"), ("--visibility", "shared")])
def test_only_asking_offers_an_old_shared_source_to_cortex(lab, monkeypatch, asked):
    from types import SimpleNamespace

    from empirica.cli.command_handlers import artifact_log_commands as al
    from empirica.data.session_database import SessionDatabase
    from empirica.data.visibility import normalize_source_visibility

    practice, say, _rows, tail, session = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    store = practice / ".empirica" / "sessions" / "sessions.db"
    conn = sqlite3.connect(store)
    conn.execute("UPDATE epistemic_sources SET visibility = 'shared'")
    conn.commit()
    offered = []
    monkeypatch.setattr(al, "_register_shared_source_if_applicable", lambda *a, **k: offered.append(a[1]))
    monkeypatch.setattr(al, "_resolve_goal_for_artifact", lambda *a, **k: None)
    db = SessionDatabase(db_path=str(store))
    known = al._known_source(db, str(practice / "docs" / "guide.md"))
    assert known and known["id"] == first
    wanted = normalize_source_visibility(asked[1] if asked else None)
    al._source_registered_again(
        SimpleNamespace(), db, known, {}, project_id=known["project_id"], session_id=session, transaction_id=None,
        visibility=wanted, media_path=None, output_format="json",
    )  # fmt: skip
    assert offered == ([first] if "shared" in asked else [])


def test_a_merge_keeps_what_cortex_already_has(lab, monkeypatch):
    from empirica.core.canonical.empirica_git import graph_note_export
    from empirica.core.sources import identity

    practice, say, rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    store = _copy(
        practice,
        first,
        cortex_uuid="on-cortex",
        source_metadata='{"auto_body": true}',
        last_reviewed_at="2026-12-01",
        review_verdict="ok",
    )
    monkeypatch.setattr(graph_note_export, "mark_edges_dirty", lambda *a: None)
    (group,) = identity.copies(store, practice)
    identity.move_references(store, group["copies"][0], group["keep"])
    kept = next(r for r in rows() if r["id"] == first)
    assert (kept["cortex_uuid"], kept["review_verdict"]) == ("on-cortex", "ok")
    assert json.loads(kept["source_metadata"])["auto_body"] is True


@pytest.mark.parametrize("beside", [(), ("--url", "https://book.example.invalid")])
def test_a_source_rebuilt_from_the_notes_is_known_again(lab, beside):
    practice, say, rows, tail, _ = lab
    add = ("source-add", "--title", "Guide", "--path", "docs/guide.md", *beside, "--noetic", *tail)
    first = say(*add)["source_id"]
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("DELETE FROM epistemic_sources")
    store.commit()
    say("rebuild", "--output", "json")
    assert [r["canonical_path"] for r in rows()] == ["docs/guide.md"]
    assert say(*add)["source_id"] == first


def test_sharing_shows_what_was_written_for_others_and_not_the_private_note(lab):
    _practice, say, rows, tail, _ = lab
    page = "https://vendor.example.invalid/pricing"
    say(
        "source-add",
        "--title",
        "Client X shortlist",
        "--description",
        "they want to undercut",
        "--url",
        page,
        "--noetic",
        *tail,
    )
    done = say("source-add", "--title", "Vendor pricing", "--url", page, "--noetic", "--visibility", "shared", *tail)
    (row,) = rows()
    assert (row["title"], row["description"], done["title"]) == ("Vendor pricing", None, "Vendor pricing")
    assert "Client X" in row["lifecycle_audit_log"]


def test_what_a_source_lacked_is_added_and_a_title_that_stays_is_said(lab):
    from empirica.core.source_prompt import registered

    practice, say, rows, tail, _ = lab
    say("source-add", "--title", "R", "--path", "docs/guide.md", "--noetic", *tail)
    link = "https://claude.ai/artifact/77"
    done = say(
        "source-add",
        "--title",
        "Report",
        "--path",
        "docs/guide.md",
        "--url",
        link,
        "--description",
        "d",
        "--importance",
        "core",
        "--praxic",
        *tail,
    )
    (row,) = rows()
    assert (row["title"], row["source_url"], row["description"], row["importance"], row["epistemic_layer"]) == (
        "R",
        link,
        "d",
        "core",
        "praxic",
    )
    assert (
        set(done["added"]) == {"source_url", "description", "epistemic_layer", "importance"}
        and 'title stays "R"' in done["message"]
    )
    assert registered(sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db"), link)
    assert say("source-add", "--title", "R", "--path", "docs/guide.md", "--noetic", *tail)["source_id"] == row["id"]


def test_a_file_pointed_at_a_page_is_that_page(lab):
    practice, say, _rows, tail, _ = lab
    first = say("source-add", "--title", "G", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("UPDATE epistemic_sources SET source_url = 'https://e.example.invalid/g', canonical_path = NULL")
    store.commit()
    assert (
        say("source-add", "--title", "G", "--url", "https://e.example.invalid/g/", "--noetic", *tail)["source_id"]
        == first
    )


def test_a_path_outside_the_practice_stays_on_this_machine(lab):
    from empirica.core.canonical.empirica_git.due_note import restamp_source
    from empirica.core.canonical.empirica_git.source_store import GitSourceStore

    practice, say, _rows, tail, _ = lab
    (practice.parent / "private.md").write_text("x")
    source = say("source-add", "--title", "P", "--path", "../private.md", "--noetic", *tail)["source_id"]
    restamp_source(sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db"), source)
    assert str(practice.parent) not in json.dumps(GitSourceStore(workspace_root=str(practice)).load_source(source))


def test_a_source_from_a_note_of_an_older_version_is_known_again(lab):
    from empirica.core.canonical.empirica_git import graph_note_export
    from empirica.core.canonical.empirica_git.source_store import GitSourceStore

    practice, say, rows, tail, _ = lab
    first = say("source-add", "--title", "Guide", "--path", str(practice / "docs" / "guide.md"), "--noetic", *tail)[
        "source_id"
    ]
    notes = GitSourceStore(workspace_root=str(practice))
    note = notes.load_source(first) or {}
    kept = (
        "source_id",
        "project_id",
        "session_id",
        "title",
        "source_type",
        "source_url",
        "doc_path",
        "description",
        "confidence",
        "direction",
        "ai_id",
        "created_at",
    )
    older = {k: note[k] for k in kept} | {"doc_path": str(practice / "docs" / "guide.md")}
    assert graph_note_export._write_note(str(practice), f"empirica/sources/{first}", older)
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("DELETE FROM epistemic_sources")
    store.commit()
    say("rebuild", "--output", "json")
    assert (
        say("source-add", "--title", "Guide", "--path", "docs/guide.md", "--noetic", *tail)["source_id"] == first
        and len(rows()) == 1
    )


def test_a_rebuild_keeps_what_the_source_became(lab):
    """Pointed at a page, and shared under a title of its own: the note held the file, the private title and the description."""
    practice, say, rows, tail, _ = lab
    add = ("source-add", "--path", "docs/guide.md", "--noetic", *tail)
    first = say(*add, "--title", "Client X", "--description", "private")["source_id"]
    say(*add, "--title", "Pricing", "--visibility", "shared")
    say(
        "source-update",
        "--source-id",
        first,
        "--url",
        "practice://owner/11111111-1111-1111-1111-111111111111",
        "--output",
        "json",
    )
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("DELETE FROM epistemic_sources")
    store.commit()
    say("rebuild", "--output", "json")
    (row,) = rows()
    assert (row["title"], row["description"], row["canonical_path"]) == ("Pricing", None, None)
    assert say(*add, "--title", "Another")["source_id"] != first


def test_a_short_path_in_an_older_note_is_not_guessed(lab):
    from empirica.core.canonical.empirica_git.source_store import _place_of_older_note

    practice, _say, _rows, _tail, _ = lab
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    assert _place_of_older_note(store, {"doc_path": "docs/guide.md"}) is None
    assert _place_of_older_note(store, {"doc_path": str(practice / "docs" / "guide.md")}) == "docs/guide.md"


def test_a_file_name_with_a_colon_is_a_file(repo):
    assert not same("RFC:12.md", "RFC:12.md", repo, repo / "docs")


def test_looking_for_many_documents_takes_no_time(tmp_path):
    import time

    from empirica.core.sources.identity import find_source
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    rows = [(f"s{n}", "p", "document", f"t{n}", n, f"d{n % 100}/README.md") for n in range(1000)]
    db.conn.executemany(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, discovered_at, canonical_path) VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    began = time.perf_counter()
    for n in range(50):
        assert find_source(db.conn, f"new{n}.md", tmp_path) is None
    assert time.perf_counter() - began < 2
    db.close()


def test_copies_an_older_version_may_have_mixed_up_wait_for_a_person(lab):
    """Before 1.20.9 plan.md typed in docs/ was noted as the one at the root."""
    practice, say, rows, tail, _ = lab
    (practice / "plan.md").write_text("root")
    first = say("source-add", "--title", "Root plan", "--path", "plan.md", "--noetic", *tail)["source_id"]
    _copy(practice, first, title="Docs plan", content_hash="sha256:other")
    (group,) = say("sources-check", "--merge", "--apply", "--output", "json")["groups"]
    assert "content differs" in group["wait"] and not group["merged"] and len(rows()) == 2


def test_what_is_added_without_asking_to_share_stays_out_of_a_shared_source(lab):
    _practice, say, rows, tail, _ = lab
    path = ("--path", "docs/guide.md", "--noetic")
    say("source-add", "--title", "Guide", *path, "--visibility", "shared", *tail)
    done = say(
        "source-add", "--title", "Guide", *path, "--description", "private", "--url", "https://e.example.org/p", *tail
    )
    (row,) = rows()
    assert (row["description"], row["source_url"]) == (None, "docs/guide.md") and "not added" in done["message"]


def test_a_source_a_former_default_marked_shared_shows_the_title_given_when_it_is_first_shared(lab):
    practice, say, rows, tail, _ = lab
    path = ("--path", "docs/guide.md", "--noetic")
    say("source-add", "--title", "Client Y shortlist", *path, *tail)
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("UPDATE epistemic_sources SET visibility = 'shared'")
    store.commit()
    say("source-add", "--title", "Vendor list", *path, "--visibility", "shared", *tail)
    assert [r["title"] for r in rows()] == ["Vendor list"]


def test_files_on_two_servers_are_two():
    assert not same("file://alpha/share/x.md", "file://beta/share/x.md")


def test_files_on_two_servers_are_two_on_the_command_line(lab):
    _practice, say, rows, tail, _ = lab
    for server in ("alpha", "beta"):
        say("source-add", "--title", server, "--url", f"file://{server}/share/x.md", "--noetic", *tail)
    assert len(rows()) == 2


def test_a_source_cited_inline_or_in_a_graph_survives_a_rebuild(lab):
    practice, say, rows, tail, session = lab
    say("finding-log", "--finding", "f", "--cite", "Guide", "--cite-url", "docs/guide.md", *tail)
    nodes = [
        {"ref": "s", "type": "source", "data": {"title": "Page", "url": "http://127.0.0.1:9/p", "description": "d"}}
    ]
    say("log-artifacts", "-", stdin=json.dumps({"session_id": session, "nodes": nodes, "edges": []}))
    kept = (
        "id",
        "title",
        "source_url",
        "canonical_path",
        "description",
        "content_hash",
        "epistemic_layer",
        "source_type",
    )
    before = [{k: r[k] for k in kept} for r in rows()]
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("DELETE FROM epistemic_sources")
    store.commit()
    say("rebuild", "--output", "json")
    after = [{k: r[k] for k in kept} for r in rows()]
    assert len(before) == 2 and sorted(before, key=lambda r: r["id"]) == sorted(after, key=lambda r: r["id"])
    assert say("source-add", "--title", "G", "--path", "docs/guide.md", "--noetic", *tail)["already_registered"]


def test_a_note_that_is_missing_for_an_older_source_is_not_written_here(lab):
    """It may be on another machine: two first notes make two histories."""
    practice, say, _rows, tail, _ = lab
    first = say("source-add", "--title", "G", "--path", "docs/guide.md", "--noetic", *tail)["source_id"]
    ref = f"refs/notes/empirica/sources/{first}"
    git(practice, "update-ref", "-d", ref)
    say("finding-log", "--finding", "f", "--cite", "G", "--cite-url", "docs/guide.md", *tail)
    say("source-add", "--title", "G", "--path", "docs/guide.md", "--noetic", *tail)
    assert git(practice, "for-each-ref", ref) == ""


def test_a_sign_in_in_an_address_does_not_reach_the_notes(lab):
    from empirica.core.canonical.empirica_git import graph_note_export

    practice, say, rows, tail, _ = lab
    leak = "http://me:pw12345@127.0.0.1:9/x?token=s3cret"
    say("finding-log", "--finding", "f", "--cite-url", leak, *tail)
    say("source-add", "--title", f"see {leak}", "--url", leak.replace("/x", "/y"), "--noetic", *tail)
    notes = json.dumps(graph_note_export._discover(str(practice), "empirica/sources"))
    assert len(rows()) == 2 and notes.count("127.0.0.1:9/") >= 2 and "pw12345" not in notes and "s3cret" not in notes
