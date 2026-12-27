"""What a person said about an entry comes back when the store is rebuilt from the notes (goal 121b04f9).

Measured on 2026-12-27: after a rebuild every description was gone, unknowns and dead ends had lost their subject, and unknowns had an
impact nobody gave them. The store of a practice is meant to be replaceable from its notes."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import uuid

import pytest

from empirica.core.canonical.empirica_git import detail_notes as dn
from empirica.core.canonical.empirica_git import graph_note_export as gx
from empirica.data.session_database import SessionDatabase
from tests.practice_box import _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]

# ruff: noqa: F811 (a test takes the fixture it imports by name)

CLI = (sys.executable, "-m", "empirica.cli.cli_core")
TABLES = ("project_findings", "project_unknowns", "project_dead_ends", "mistakes_made", "decisions", "assumptions")
SAID = ("--description", "BODY **md**", "--epistemic-source", "intuition")
SINGLE = (
    ("finding-log", "--finding", "f", "--impact", "0.7", "--subject", "sub", *SAID),
    ("unknown-log", "--unknown", "u", "--impact", "0.4", "--subject", "sub", *SAID),
    ("deadend-log", "--approach", "a", "--why-failed", "w", "--impact", "0.3", "--subject", "sub", *SAID),
    ("mistake-log", "--mistake", "m", "--why-wrong", "w", "--prevention", "p", *SAID),
    ("decision-log", "--choice", "c", "--rationale", "r", "--domain", "dom", *SAID),
    ("assumption-log", "--assumption", "s", "--confidence", "0.6", "--domain", "dom", *SAID),
)
_MORE = {"description": "BODY **md**", "epistemic_source": "intuition"}
BATCH = [
    {"type": "finding", "data": {"finding": "f", "impact": 0.7, "subject": "sub"}},
    {"type": "unknown", "data": {"unknown": "u", "impact": 0.4, "subject": "sub"}},
    {"type": "dead_end", "data": {"approach": "a", "why_failed": "w", "impact": 0.3, "subject": "sub"}},
    {"type": "mistake", "data": {"mistake": "m", "why_wrong": "w", "prevention": "p", "impact": 0.9}},
    {"type": "decision", "data": {"choice": "c", "rationale": "r", "domain": "dom"}},
    {"type": "assumption", "data": {"assumption": "s", "confidence": 0.6, "domain": "dom"}},
]


def _rows(practice) -> dict:
    db = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    db.row_factory = sqlite3.Row
    out = {}
    for table in TABLES:
        for row in db.execute(f"SELECT * FROM {table}"):
            values = dict(row)
            for column in [c for c in values if c.endswith("_data")]:
                values[column] = {
                    k: v for k, v in json.loads(values[column]).items() if k != "timestamp" and v is not None
                }
            out[table, values["id"]] = values
    db.close()
    return out


@pytest.mark.parametrize("way", ["single commands", "log-artifacts"])
def test_every_field_of_every_kind_is_the_same_after_a_rebuild(box, way):
    practice, run = box
    session = _preflight(run)["session_id"]

    def say(*command, stdin=""):
        done = run(*CLI, *command, stdin=stdin)
        assert done.returncode == 0, done.stdout + done.stderr[-500:]
        return json.loads(done.stdout)

    if way == "log-artifacts":
        nodes = [{"ref": f"n{i}", "type": n["type"], "data": n["data"] | _MORE} for i, n in enumerate(BATCH)]
        say("log-artifacts", "-", stdin=json.dumps({"session_id": session, "nodes": nodes, "edges": []}))
    else:
        goal = say("goals-create", "--objective", "g", "--session-id", session, "--output", "json")["goal_id"]
        for command in SINGLE:  # with a goal: the link to it is still in the store when the entry comes back
            say(*command, "--goal-id", goal, "--session-id", session, "--output", "json")
    db = SessionDatabase(db_path=str(practice / ".empirica" / "sessions" / "sessions.db"))
    said = gx.export_graph_notes(db.conn, str(practice))
    assert said["details"]["written"] and not said["details"]["failed"], said
    before = _rows(practice)
    assert len(before) == 6
    held = {t: v for (t, _i), v in before.items()}
    assert {t: v["domain"] for t, v in held.items() if "domain" in v and t != "project_dead_ends"} == {
        "decisions": "dom",
        "assumptions": "dom",
    }
    assert (held["project_unknowns"]["impact"], held["project_dead_ends"]["impact"]) == (0.4, 0.3)
    assert all("BODY **md**" in json.dumps(v) for v in held.values()), "said, and not stored"
    for table in (*TABLES, "noted_details"):
        db.conn.execute(f"DELETE FROM {table}")
    db.conn.commit()
    db.close()
    assert say("rebuild", "--output", "json")["ok"]
    after = _rows(practice)
    assert after.keys() == before.keys()
    lost = {
        (key[0], column): (value, after[key][column])
        for key, row in before.items()
        for column, value in row.items()
        if after[key][column] != value
        # The note is written a moment after the row, and names the AI where the batch path's row does not.
        and not (column == "created_timestamp" and abs(after[key][column] - value) < 5)
        and not (column == "created_by_ai" and value is None)
    }
    assert lost == {}


# --- two stores, or a store and its notes, that disagree


@pytest.fixture
def repo(tmp_path):
    for args in (
        ("init", "-q"),
        ("config", "user.email", "t@example.invalid"),
        ("config", "user.name", "t"),
        ("commit", "-q", "--allow-empty", "-m", "c"),
    ):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    return tmp_path


class Machine:
    """A store and a writer of its own; all of them see the same notes, as after a push and a pull."""

    def __init__(self, repo, name, monkeypatch):
        self.repo, self.name, self.monkeypatch = repo, name, monkeypatch
        self.home = repo / name
        (self.home / ".empirica").mkdir(parents=True)
        self.db = SessionDatabase(db_path=str(self.home / "s.db"))

    def put(self, entry, impact, **more):
        columns = {"id": entry, "project_id": "p", "session_id": "s", "unknown": "u", "created_timestamp": 1.0} | {
            "unknown_data": "{}",
            "impact": impact,
            **more,
        }
        self.db.conn.execute(
            f"INSERT INTO project_unknowns ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            tuple(columns.values()),
        )
        self.db.conn.commit()

    def say(self, entry, impact):
        self.db.conn.execute("UPDATE project_unknowns SET impact = ? WHERE id = ?", (impact, entry))
        self.db.conn.commit()

    def export(self, **kw):
        self.monkeypatch.setattr(gx, "writer_id", lambda root: self.name)
        return dn.export_detail_notes(self.db.conn, str(self.repo), **kw)

    def apply(self, brought_back=()):
        held = gx._held_ids(self.db.conn) - set(brought_back)
        return dn.apply_detail_notes(self.db.conn, str(self.repo), held)

    def impact(self, entry):
        return self.db.conn.execute("SELECT impact FROM project_unknowns WHERE id = ?", (entry,)).fetchone()[0]


@pytest.fixture
def machines(repo, monkeypatch):
    made = [Machine(repo, name, monkeypatch) for name in ("one", "two")]
    yield made
    for machine in made:
        machine.db.close()


def _noted(repo, entry):
    return dn.noted_details(str(repo))[0][entry][1]


def _id():
    return str(uuid.uuid4())


def test_a_change_on_one_machine_reaches_the_other_and_neither_overwrites_it_in_turn(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, subject="sub")
    one.export()
    two.put(entry, 0.5)
    two.apply([entry])
    assert two.impact(entry) == 0.4
    one.say(entry, 0.9)
    one.export()
    assert two.export()["written"] == 0, "it holds an older version, not a change"
    assert two.export(full=True)["written"] == 0
    assert _noted(repo, entry)["impact"] == 0.9
    two.apply()
    assert two.impact(entry) == 0.9
    two.say(entry, 0.2)
    two.export()
    one.export(full=True)
    one.apply()
    assert one.impact(entry) == 0.2 == _noted(repo, entry)["impact"]


def test_a_change_made_here_and_not_yet_noted_is_kept_by_a_rebuild(machines):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4)
    one.export()
    two.put(entry, 0.5)
    two.apply([entry])
    two.say(entry, 0.8)
    one.say(entry, 0.6)
    one.export()
    two.apply()
    assert two.impact(entry) == 0.8
    two.export()
    assert _noted(two.repo, entry)["impact"] == 0.8


@pytest.mark.parametrize("first", ["the copy", "the original"])
def test_a_copy_an_older_empirica_rebuilt_with_an_invented_impact_never_wins(machines, repo, first):
    original, copy = machines
    entry = _id()
    original.put(entry, 0.4, subject="sub", transaction_id="t")
    copy.put(entry, 0.7)
    for machine in (copy, original) if first == "the copy" else (original, copy):
        machine.export()
    copy.export(full=True)
    assert _noted(repo, entry)["impact"] == 0.4
    copy.apply()
    original.apply()
    assert (copy.impact(entry), original.impact(entry)) == (0.4, 0.4)


def test_a_store_with_gaps_does_not_empty_the_notes_and_a_deleted_entry_leaves_them(machines, repo):
    one, _two = machines
    kept, deleted = _id(), _id()
    for entry in (kept, deleted):
        one.put(entry, 0.4, subject="sub")
        gx._write_note(str(repo), f"empirica/unknowns/{entry}", {"unknown_id": entry})
    one.export()
    subprocess.run(["git", "update-ref", "-d", f"refs/notes/empirica/unknowns/{deleted}"], cwd=repo, check=True)
    one.db.conn.execute("DELETE FROM project_unknowns")
    one.db.conn.commit()
    one.export()
    noted = dn.noted_details(str(repo))[0]
    assert kept in noted and deleted not in noted


def test_the_first_run_is_spread_and_the_next_ones_finish_it(machines, repo):
    one, _two = machines
    entries = [f"{i:02x}000000-0000-4000-8000-000000000000" for i in range(5)]
    for entry in entries:
        one.put(entry, 0.4)
    assert one.export(limit=2) == {"written": 2, "failed": 0, "remaining": True}
    assert one.export(limit=3) == {"written": 3, "failed": 0, "remaining": False}
    assert one.export() == {"written": 0, "failed": 0, "remaining": False}
    assert set(dn.noted_details(str(repo))[0]) == set(entries)


def test_a_part_the_pull_set_back_is_written_again(machines, repo, monkeypatch):
    one, _two = machines
    entry = _id()
    one.put(entry, 0.4)
    one.export()
    ref = f"refs/notes/{dn.DETAIL_PREFIX}/one/{entry[:2]}"
    old = subprocess.run(["git", "rev-parse", ref], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    one.say(entry, 0.9)
    one.export()
    subprocess.run(["git", "update-ref", ref, old], cwd=repo, check=True)
    (repo / ".empirica").mkdir(exist_ok=True)
    dn.mark_details_for_rewrite(str(repo), {entry[:2]})
    one.export()
    assert _noted(repo, entry)["impact"] == 0.9
    assert gx._watermarks(str(repo))["details_rewrite"] == []


def test_a_field_or_kind_a_newer_empirica_noted_is_left_alone(machines, repo):
    one, _two = machines
    entry, other = _id(), _id()
    one.put(entry, 0.5)
    said = {entry: ["unknown", {"impact": 0.4, "mood": "blue"}, 5.0], other: ["hunch", {"x": 1}, 5.0], "bad": 3}
    gx._write_note(
        str(repo), f"{dn.DETAIL_PREFIX}/newer/{entry[:2]}", {"writer": "newer", "shard": entry[:2], "details": said}
    )
    one.apply([entry])
    assert one.impact(entry) == 0.4
    one.say(entry, 0.6)
    one.export()
    assert _noted(repo, entry) == {"impact": 0.6, "mood": "blue", "entity_type": "project"}


def test_a_credential_in_an_old_entry_does_not_leave_with_the_notes(machines, repo):
    one, _two = machines
    entry = _id()
    secret = "ghp_" + "a1B2" * 9
    one.put(entry, 0.5, subject=f"token {secret}")
    one.export()
    assert secret not in json.dumps(_noted(repo, entry))
    assert one.export(full=True)["written"] == 0, "the cleaned text must not look like a change every time"


# --- over a real remote


@pytest.fixture
def clones(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = t\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))

    def git(cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout

    git(tmp_path, "init", "-q", "--bare", "remote.git")
    git(tmp_path, "clone", "-q", "remote.git", "a")
    git(tmp_path / "a", "commit", "-q", "--allow-empty", "-m", "c")
    git(tmp_path / "a", "push", "-q", "origin", "HEAD")
    git(tmp_path, "clone", "-q", "remote.git", "b")
    return tmp_path / "a", tmp_path / "b", git


@pytest.mark.parametrize("verbs", ["sync", "profile-sync"])
def test_the_details_travel_and_each_checkout_sends_only_its_own(clones, monkeypatch, verbs):
    from empirica.cli.command_handlers import profile_commands as pc
    from empirica.cli.command_handlers import sync_commands as sc

    a, b, git = clones
    entry = _id()

    def at(root):
        for module in (sc, pc):
            monkeypatch.setattr(module, "_get_workspace_root", lambda: str(root))

    def push(root):
        at(root)
        if verbs == "sync":
            pushed, errors = sc._push_note_namespaces("origin")
            assert pushed["empirica-details"], errors
        else:
            done = pc._push_notes("origin")
            assert done["ok"], done

    def pull(root):
        at(root)
        if verbs == "sync":
            fetched, errors = {}, []
            sc._fetch_empirica_notes("origin", fetched, errors)
            assert fetched["empirica-details"] and not errors, errors
        else:
            done = pc._fetch_notes("origin")
            assert done["ok"], done

    def say(root, impact):
        ref = f"{dn.DETAIL_PREFIX}/{gx.writer_id(str(root))}/{entry[:2]}"
        payload = {"writer": gx.writer_id(str(root)), "shard": entry[:2]}
        gx._write_note(str(root), ref, payload | {"details": {entry: ["unknown", {"impact": impact}, impact * 100]}})

    for root in (a, b):
        (root / ".empirica").mkdir()
        gx._write_note(str(root), f"empirica/unknowns/{_id()}", {"unknown_id": "x"})
    say(a, 0.4)
    push(a)
    pull(b)
    assert _noted(b, entry)["impact"] == 0.4
    say(b, 0.9)
    say(a, 0.5)  # a moved on; b still holds its earlier part and must neither send it nor be refused
    push(a)
    push(b)
    pull(a)
    pull(b)
    assert _noted(a, entry)["impact"] == _noted(b, entry)["impact"] == 0.9
    assert len(git(a, "ls-remote", "origin", "refs/notes/empirica-details/*").splitlines()) == 2


def test_the_credential_scrubber_reads_the_details(repo):
    from empirica.core.secret_scrub import scrub_notes

    secret = "ghp_" + "a1B2" * 9
    gx._write_note(str(repo), f"{dn.DETAIL_PREFIX}/w/ab", {"details": {_id(): ["unknown", {"subject": secret}, 1.0]}})
    assert scrub_notes(repo, apply=True) == {"notes": 1, "applied": True}
    assert scrub_notes(repo) == {"notes": 0, "applied": False}
