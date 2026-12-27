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
    for table in (*TABLES, "noted_fields"):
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

    def put(self, entry, impact, noted=True, **more):
        if noted:  # the note the logging command writes
            gx._write_note(str(self.repo), f"empirica/unknowns/{entry}", {"unknown_id": entry, "unknown": "u"})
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

    def set(self, entry, **columns):
        for column, value in columns.items():
            self.db.conn.execute(f"UPDATE project_unknowns SET {column} = ? WHERE id = ?", (value, entry))
        self.db.conn.commit()

    def get(self, entry, column):
        return self.db.conn.execute(f"SELECT {column} FROM project_unknowns WHERE id = ?", (entry,)).fetchone()[0]

    def apply(self, brought_back=()):
        held = gx._held_ids(self.db.conn) - set(brought_back)
        return dn.apply_detail_notes(self.db.conn, str(self.repo), held)

    def impact(self, entry):
        return self.db.conn.execute("SELECT impact FROM project_unknowns WHERE id = ?", (entry,)).fetchone()[0]


@pytest.fixture
def machines(repo, monkeypatch):
    (repo / ".empirica").mkdir()
    (repo / ".empirica" / "project.yaml").write_text("project_id: p\n")
    made = [Machine(repo, name, monkeypatch) for name in ("one", "two")]
    yield made
    for machine in made:
        machine.db.close()


def _noted(repo, entry):
    return {f: value for f, (value, _when) in dn.noted_details(str(repo))[0][entry][1].items()}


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
    one.export()
    subprocess.run(["git", "update-ref", "-d", f"refs/notes/empirica/unknowns/{deleted}"], cwd=repo, check=True)
    one.db.conn.execute("DELETE FROM project_unknowns")
    one.put(_id(), 0.4)
    one.db.conn.commit()
    one.export()
    noted = dn.noted_details(str(repo))[0]
    assert "impact" in noted[kept][1] and set(noted[deleted][1]) == {"deleted"}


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
    said = {
        entry: ["unknown", {"impact": [0.4, 5.0], "mood": ["blue", 5.0]}],
        other: ["hunch", {"x": [1, 5.0]}],
        "bad": 3,
    }
    gx._write_note(
        str(repo), f"{dn.DETAIL_PREFIX}/newer/{entry[:2]}", {"writer": "newer", "shard": entry[:2], "details": said}
    )
    one.apply([entry])
    assert one.impact(entry) == 0.4
    one.say(entry, 0.6)
    one.export()
    assert _noted(repo, entry) == {"impact": 0.6, "mood": "blue"}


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
        gx._write_note(str(root), ref, payload | {"details": {entry: ["unknown", {"impact": [impact, impact * 100]}]}})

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
    gx._write_note(str(repo), f"{dn.DETAIL_PREFIX}/w/ab", {"details": {_id(): ["unknown", {"subject": [secret, 1.0]}]}})
    assert scrub_notes(repo, apply=True) == {"notes": 1, "applied": True}
    assert scrub_notes(repo) == {"notes": 0, "applied": False}


# --- entries that have no note of their own, and what a rebuild does with rows and texts it already has


def _state(practice) -> dict:
    """Every row, without what only a note or a command run on the side knows."""
    skip = {"created_by_ai", "retrieval_count_at_resolution", "entity_id", "entity_type", "transaction_id"}
    return {
        k: {c: v for c, v in row.items() if c not in skip and not c.endswith("_data")}
        for k, row in _rows(practice).items()
    }


def test_an_entry_stored_without_a_note_gets_one_and_comes_back_in_its_state(box):
    """As the hook that records a subagent's findings stores them, and as log-artifacts did before 2026-09."""
    practice, run = box
    session = _preflight(run)["session_id"]
    db = SessionDatabase(db_path=str(practice / ".empirica" / "sessions" / "sessions.db"))
    project = db.conn.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session,)).fetchone()[0]
    where = {"project_id": project, "session_id": session}
    ids = {
        "finding": db.log_finding(finding="[helper] f", impact=0.7, description="BODY", **where),
        "wrong": db.log_finding(finding="was wrong", **where),
        "unknown": db.log_unknown(unknown="[helper] u", impact=0.4, **where),
        "dead_end": db.log_dead_end(approach="[helper] a", why_failed="w", impact=0.3, **where),
        "mistake": db.log_mistake(mistake="m", why_wrong="w", prevention="p", impact=0.9, **where),
        "decision": db.log_decision(choice="c", rationale="r", reversibility="forced", confidence=0.8, **where),
        "assumption": db.log_assumption(assumption="s", confidence=0.6, **where),
    }
    execute = db.conn.execute
    execute(
        "UPDATE project_findings SET is_resolved = 1, resolution = 'no', resolution_kind = 'retracted', resolved_timestamp = 1700000000.0 WHERE id = ?",
        (ids["wrong"],),
    )
    execute("UPDATE project_unknowns SET is_resolved = 1, resolved_by = 'so', resolved_timestamp = 1700000001.0")
    execute(
        "UPDATE project_dead_ends SET is_invalidated = 1, invalidated_at = 1700000002.0, invalidation_reason = 'x', created_timestamp = 1690000000.0"
    )
    execute("UPDATE decisions SET outcome = 'reversed', outcome_assessed_at = 1700000003.0, regret_score = 0.4")
    execute("UPDATE assumptions SET status = 'falsified', resolved_timestamp = 1700000004.0, due_at = '2027-01-01'")
    db.conn.commit()
    assert gx.plan_graph_notes(db.conn, str(practice))["entries_without_a_note"] == 7
    said = gx.export_graph_notes(db.conn, str(practice))
    assert said["details"]["written"] and not said["details"]["failed"]
    assert gx.export_graph_notes(db.conn, str(practice))["details"]["written"] == 0
    before = _state(practice)
    for table in (*TABLES, "noted_fields"):
        execute(f"DELETE FROM {table}")
    db.conn.commit()
    db.close()
    for _ in range(2):  # the second finds every entry here and must not add one: mistakes came back twice
        done = run(*CLI, "rebuild", "--output", "json")
        assert done.returncode == 0, done.stdout + done.stderr[-400:]
    after = _state(practice)
    assert after.keys() == before.keys()
    lost = {
        (key[0], column): (value, after[key][column])
        for key, row in before.items()
        for column, value in row.items()
        if after[key][column] != value and not (isinstance(value, float) and abs(after[key][column] - value) < 0.001)
    }
    assert lost == {}


def test_an_archived_entry_does_not_travel(machines, repo):
    from empirica.core.canonical.empirica_git.note_lifecycle import archive_note

    one, _two = machines
    entry = _id()
    one.put(entry, 0.4)
    assert archive_note("unknowns", entry, str(repo))["archived"]
    one.export(full=True)
    assert dn.noted_details(str(repo))[0] == {}


def test_two_entries_with_the_same_text_stay_two(box):
    practice, run = box
    for name, when in (("aaaaaaaa", 1.0), ("bbbbbbbb", 2.0)):
        entry = f"{name}-0000-4000-8000-000000000000"
        payload = {
            "finding_id": entry,
            "project_id": "p",
            "session_id": "s",
            "ai_id": "lab",
            "finding": "same",
            "created_at": when,
        }
        gx._write_note(str(practice), f"empirica/findings/{entry}", payload)
    assert run(*CLI, "rebuild", "--output", "json").returncode == 0
    assert len([k for k in _rows(practice) if k[0] == "project_findings"]) == 2


def test_words_in_an_impact_do_not_lose_the_entry(box):
    practice, run = box
    session = _preflight(run)["session_id"]
    nodes = [
        {"ref": n["type"], "type": n["type"], "data": n["data"] | {"impact": "high"}} for n in (BATCH[1], BATCH[3])
    ]
    done = run(*CLI, "log-artifacts", "-", stdin=json.dumps({"session_id": session, "nodes": nodes, "edges": []}))
    assert done.returncode == 0, done.stdout
    assert {k[0] for k in _rows(practice)} == {"project_unknowns", "mistakes_made"}


# --- the scenarios an independent review reproduced against the first form (2026-12-27)


def test_changing_one_field_does_not_set_another_back(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, subject="old", transaction_id="t")
    one.export()
    two.put(entry, 0.5)
    two.apply([entry])
    one.set(entry, impact=0.9)
    one.export()
    two.set(entry, subject="new")  # two still holds impact 0.4
    two.export()
    assert (_noted(repo, entry)["impact"], _noted(repo, entry)["subject"]) == (0.9, "new")
    for machine in (one, two):
        machine.apply()
        assert (machine.get(entry, "impact"), machine.get(entry, "subject")) == (0.9, "new")


@pytest.mark.parametrize("transaction", [None, "t"])
def test_what_a_rebuild_filled_in_is_never_said(machines, repo, transaction):
    """The entry reached the second machine before its details did."""
    one, two = machines
    entry = _id()
    one.db.conn.execute(
        "INSERT INTO sessions (session_id, ai_id, start_time, components_loaded) VALUES ('s', 'lab', 'x', 0)"
    )
    one.put(entry, 0.9, **({"transaction_id": transaction} if transaction else {}))
    two.put(entry, 0.5)
    two.apply([entry])
    two.export()
    assert "impact" not in dn.noted_details(str(repo))[0].get(entry, ("", {}))[1]
    two.set(entry, subject="corrected")
    two.export()
    one.export()
    assert (_noted(repo, entry)["impact"], _noted(repo, entry)["subject"]) == (0.9, "corrected")
    one.apply()
    two.apply()
    assert (one.impact(entry), two.impact(entry)) == (0.9, 0.9)
    assert one.get(entry, "subject") == "corrected"


def test_a_change_made_while_the_notes_were_missing_still_wins(machines, repo):
    one, _two = machines
    entry = _id()
    one.put(entry, 0.6)
    one.export()
    ref = f"refs/notes/{dn.DETAIL_PREFIX}/one/{entry[:2]}"
    git = lambda *a: subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()  # noqa: E731
    old = git("rev-parse", ref)
    git("update-ref", "-d", ref)
    one.say(entry, 0.9)
    one.export()
    git("update-ref", f"refs/notes/{dn.DETAIL_PREFIX}/earlier/{entry[:2]}", old)
    one.apply()
    assert one.impact(entry) == 0.9 == _noted(repo, entry)["impact"]


def test_a_cleared_value_stays_cleared(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, subject="the wrong client")
    one.export()
    two.put(entry, 0.5)
    two.apply([entry])
    one.set(entry, subject=None)
    one.export()
    assert _noted(repo, entry)["subject"] is None
    one.apply()
    two.apply()
    assert one.get(entry, "subject") is None and two.get(entry, "subject") is None
    assert one.export(full=True)["written"] == two.export(full=True)["written"] == 0


def test_an_entry_without_a_note_never_forks_the_place_another_machine_may_have_written(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, noted=False)
    one.export()
    refs = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/notes/"], cwd=repo, capture_output=True, text=True
    ).stdout.split()
    assert refs == [f"refs/notes/{dn.DETAIL_PREFIX}/one/{entry[:2]}"]
    assert dn.restore_whole_entries(two.db.conn, dn.noted_whole(str(repo))) == 1
    assert two.impact(entry) == 0.4
    one.db.conn.execute("DELETE FROM project_unknowns")
    one.put(_id(), 0.4)
    one.db.conn.commit()
    one.export()
    assert dn.noted_whole(str(repo)) == {}


def test_a_deletion_holds_where_another_machine_also_wrote_the_entry(machines, repo):
    one, two = machines
    entry = _id()
    for machine in machines:
        machine.put(entry, 0.4, noted=False, subject=machine.name, transaction_id="t")
        machine.export()
    two.say(entry, 0.7)
    two.export()
    assert set(dn.noted_whole(str(repo))) == {entry}
    one.db.conn.execute("DELETE FROM project_unknowns")
    one.put(_id(), 0.4)
    one.db.conn.commit()
    one.export()
    assert dn.noted_whole(str(repo)) == {}


def test_a_copy_an_older_rebuild_added_and_another_practices_entry_do_not_travel(machines, repo):
    one, _two = machines
    one.put(_id(), 0.4)
    copy, foreign = _id(), _id()
    one.put(copy, 0.5, noted=False)
    one.put(foreign, 0.5, noted=False, project_id="another", unknown="theirs")
    one.export()
    assert not {copy, foreign} & set(dn.noted_details(str(repo))[0])


def test_credentials_inside_lists_and_reasons_are_taken_out(machines, repo):
    one, _two = machines
    secret, entry = "ghp_" + "a1B2" * 9, _id()
    data = json.dumps({"source_refs": {"files": [{"file": secret}]}})
    one.put(entry, 0.5, noted=False, unknown_data=data, resolved_by=secret)
    one.export()
    noted = json.dumps(dn.noted_details(str(repo)))
    assert entry in noted and secret not in noted
    assert one.export(full=True)["written"] == 0


@pytest.mark.parametrize(
    "said", [["unknown", "words"], ["unknown", {"impact": "high", "subject": ["ok", "when"], "domain": [["l"], 3]}]]
)
def test_a_damaged_entry_costs_only_itself(machines, repo, said):
    one, _two = machines
    bad, good = "ab" + _id()[2:], "ab" + _id()[2:]
    for entry in (bad, good):
        one.put(entry, 0.5)
    details = {bad: said, good: ["unknown", {"impact": [0.8, 5.0]}]}
    gx._write_note(str(repo), f"{dn.DETAIL_PREFIX}/w/ab", {"writer": "w", "shard": "ab", "details": details})
    one.apply([bad, good])
    assert one.impact(good) == 0.8
    one.say(good, 0.3)
    assert one.export() == {"written": 1, "failed": 0, "remaining": False}


def test_a_finding_with_words_as_its_impact_does_not_cost_the_others(box):
    practice, run = box
    for n, impact in enumerate(("high", 0.4, 0.9)):
        entry = f"{n}aaaaaaa-0000-4000-8000-000000000000"
        payload = {
            "finding_id": entry,
            "project_id": "p",
            "session_id": "s",
            "ai_id": "lab",
            "finding": f"f{n}",
            "impact": impact,
        }
        gx._write_note(str(practice), f"empirica/findings/{entry}", payload)
    assert run(*CLI, "rebuild", "--output", "json").returncode == 0
    assert len([k for k in _rows(practice) if k[0] == "project_findings"]) == 3


def test_doctor_does_not_write_an_older_assessment_over_a_newer_one(box):
    practice, run = box
    session = _preflight(run)["session_id"]
    assert run(*CLI, *SINGLE[5], "--session-id", session, "--output", "json").returncode == 0
    note = gx._discover(str(practice), "empirica/assumptions")[0]
    gx._write_note(str(practice), f"empirica/assumptions/{note['assumption_id']}", note | {"status": "falsified"})
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("UPDATE assumptions SET status = 'verified'")
    store.commit()
    assert run(*CLI, "doctor", "--reconcile-notes", "--apply").returncode == 0
    assert gx._discover(str(practice), "empirica/assumptions")[0]["status"] == "falsified"


def test_a_rebuilt_entry_is_never_visible_under_an_id_that_is_not_its_own(box, monkeypatch):
    from empirica.cli.command_handlers import sync_commands as sc

    practice, _run = box
    db = SessionDatabase(db_path=str(practice / "fresh.db"))
    sc._rebuild_ensure_projects(db, {"p"}, 1.0, {"projects": 0})
    sc._rebuild_ensure_sessions(db, {"s"}, [[{"session_id": "s", "project_id": "p"}]], {"sessions": 0})
    seen = []
    restore = sc._rebuild_restore_identity
    monkeypatch.setattr(
        sc, "_rebuild_restore_identity", lambda d, k, new, item, t: (seen.append(new), restore(d, k, new, item, t))[1]
    )
    items = [
        {"finding_id": _id(), "project_id": "p", "session_id": "s", "finding": f"f{n}", "impact": 0.4} for n in range(3)
    ]
    sc._rebuild_insert_breadcrumbs(db, items, [], [], [], set(), {"findings": 0})
    assert seen == [i["finding_id"] for i in items]
    db.close()


def test_how_an_entry_was_closed_travels_and_an_undated_open_never_reopens_it(machines, repo):
    one, two = machines
    entry, other = _id(), _id()
    one.put(entry, 0.4, is_resolved=1, resolved_by="because", resolved_timestamp=5.0, transaction_id="t")
    one.put(other, 0.4, transaction_id="t")
    one.export()
    two.put(
        entry, 0.5, is_resolved=1, resolved_by="resolved", resolved_timestamp=9.0
    )  # as a rebuild makes it from an older note
    two.put(other, 0.5, is_resolved=1, resolved_by="closed by an older Empirica")
    two.apply([entry, other])
    assert (two.get(entry, "resolved_by"), two.get(entry, "resolved_timestamp")) == ("because", 5.0)
    assert (two.get(other, "is_resolved"), two.get(other, "resolved_by")) == (1, "closed by an older Empirica")
    one.set(entry, is_resolved=0, resolved_by=None, resolved_timestamp=None)
    one.export()
    two.apply()
    assert (two.get(entry, "is_resolved"), two.get(entry, "resolved_by")) == (0, None)


def test_a_rebuild_over_a_complete_store_keeps_how_an_entry_was_closed(box):
    practice, run = box
    session = _preflight(run)["session_id"]
    assert run(*CLI, *SINGLE[1], "--session-id", session, "--output", "json").returncode == 0
    note = gx._discover(str(practice), "empirica/unknowns")[0]
    gx._write_note(str(practice), f"empirica/unknowns/{note['unknown_id']}", note | {"is_resolved": True})
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute("UPDATE project_unknowns SET is_resolved = 1, resolved_by = 'because', resolved_timestamp = 5.0")
    store.commit()
    assert run(*CLI, "rebuild", "--output", "json").returncode == 0
    assert store.execute("SELECT resolved_by, resolved_timestamp FROM project_unknowns").fetchall() == [
        ("because", 5.0)
    ]


def test_rebuilding_again_does_not_reopen_what_its_own_note_says_is_closed(machines, repo):
    """The entry was written while open; its own note learned of the closing before the details did."""
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, transaction_id="t")
    one.export()
    two.put(entry, 0.5, is_resolved=1, resolved_by="because", resolved_timestamp=1700000000.0)
    two.apply([entry])
    for _ in range(3):
        two.apply()
        two.export()
        assert (two.get(entry, "is_resolved"), two.get(entry, "resolved_by")) == (1, "because")


def test_the_later_of_two_closings_wins_as_a_whole(machines, repo):
    one, two = machines
    entry = _id()
    for machine in machines:
        machine.put(entry, 0.4)
        machine.export()
    one.set(entry, is_resolved=1, resolved_by="first", resolution_finding_id="z", resolved_timestamp=1700000000.0)
    two.set(entry, is_resolved=1, resolved_by="second", resolved_timestamp=1700000009.0)
    for machine in (two, one, two):
        machine.export()
        machine.apply()
    one.apply()
    for machine in machines:
        assert (machine.get(entry, "resolved_by"), machine.get(entry, "resolution_finding_id")) == ("second", None)


def test_a_closing_only_an_older_empirica_wrote_wins_over_an_earlier_one_here(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, is_resolved=1, resolved_by="earlier", resolved_timestamp=1700000000.0)
    one.export()
    two.put(
        entry, 0.5, is_resolved=1, resolved_by="later", resolved_timestamp=1700000009.0
    )  # from the entry's own note
    two.apply([entry])
    assert two.get(entry, "resolved_by") == "later"


def test_a_change_counts_from_when_it_was_made(machines, repo):
    one, two = machines
    entry = _id()
    for machine in machines:
        machine.put(entry, 0.4)
        machine.export()
    one.say(entry, 0.2)
    dn.said_now(one.db.conn, "unknown", entry, {"impact": 0.2})
    two.say(entry, 0.8)
    dn.said_now(two.db.conn, "unknown", entry, {"impact": 0.8})
    two.export()
    one.apply()
    one.export()
    two.apply()
    assert one.impact(entry) == two.impact(entry) == 0.8


def test_a_change_made_before_the_first_export_is_dated_too(machines, repo):
    one, two = machines
    entry = _id()
    two.put(entry, 0.6)
    two.export()
    one.put(entry, 0.4)
    one.say(entry, 0.9)
    dn.said_now(one.db.conn, "unknown", entry, {"impact": 0.9})
    one.apply()
    one.export()
    two.apply()
    assert one.impact(entry) == two.impact(entry) == 0.9


def test_updating_an_entry_dates_the_change(box):
    practice, run = box
    session = _preflight(run)["session_id"]
    entry = json.loads(run(*CLI, *SINGLE[0], "--session-id", session, "--output", "json").stdout)["finding_id"]
    change = json.dumps({"updates": [{"type": "finding", "id": entry, "impact": 0.2}]})
    done = run(*CLI, "update-artifacts", "-", stdin=change)
    assert done.returncode == 0, done.stdout + done.stderr[-300:]
    db = SessionDatabase(db_path=str(practice / ".empirica" / "sessions" / "sessions.db"))
    assert dn._remembered(db.conn)[entry].changed["impact"] > 1700000000
    db.close()


def test_updating_an_entry_over_the_api_dates_the_change(tmp_path, monkeypatch):
    import sqlite3 as _sqlite3
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    import empirica.api.daemon_project as dp
    from empirica.api.serve_app import create_serve_app
    from tests.test_data_layer_sweep_fixes import _api_project

    dp._cached, dp._cached_project = False, None
    pid = "33333333-3333-3333-3333-333333333333"
    proj, db_path = _api_project(tmp_path, pid)
    c = _sqlite3.connect(db_path)
    c.execute(
        "CREATE TABLE project_unknowns (id TEXT PRIMARY KEY, project_id TEXT, session_id TEXT, unknown TEXT, "
        "is_resolved INTEGER DEFAULT 0, created_timestamp REAL, unknown_data TEXT, subject TEXT, impact REAL, "
        "epistemic_source TEXT, visibility TEXT, due_at TEXT)"
    )
    c.execute("CREATE TABLE noted_fields (id TEXT PRIMARY KEY, fields TEXT NOT NULL)")
    c.execute("INSERT INTO project_unknowns (id, project_id, session_id, unknown, created_timestamp) VALUES "
              "('44444444-4444-4444-4444-444444444444', ?, 's', 'u', 1.0)", (pid,))  # fmt: skip
    c.commit()
    c.close()
    with patch("empirica.utils.session_resolver.InstanceResolver.project_path", return_value=str(proj)):
        monkeypatch.chdir(proj)
        client = TestClient(create_serve_app(), raise_server_exceptions=False)
        resp = client.patch("/api/v1/artifacts/44444444-4444-4444-4444-444444444444", json={"subject": "new"})
    dp._cached, dp._cached_project = False, None
    assert resp.status_code == 200, resp.text
    store = SessionDatabase(db_path=str(db_path))
    assert dn._remembered(store.conn)["44444444-4444-4444-4444-444444444444"].changed["subject"] > 1700000000
    store.close()


def test_a_deleted_entry_that_another_machine_rebuilt_stays_deleted(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, noted=False)
    one.export()
    dn.restore_whole_entries(two.db.conn, dn.noted_whole(str(repo)))
    two.apply([entry])
    one.db.conn.execute("DELETE FROM project_unknowns WHERE id = ?", (entry,))
    one.put(_id(), 0.4)
    one.export()
    two.export(full=True)
    assert dn.noted_whole(str(repo)) == {}


def test_a_closing_made_elsewhere_reaches_the_store_that_logged_the_entry(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, transaction_id="t")
    one.export()
    two.put(entry, 0.5)
    two.apply([entry])
    two.set(entry, is_resolved=1, resolved_by="because", resolved_timestamp=1700000000.0)
    two.export()
    one.apply()
    assert (one.get(entry, "is_resolved"), one.get(entry, "resolved_by")) == (1, "because")


@pytest.mark.parametrize("dated", [True, False])
def test_opening_an_entry_again_holds_before_it_is_written(machines, repo, dated):
    one, _two = machines
    entry = _id()
    one.put(entry, 0.4, is_resolved=1, resolved_by="because", resolved_timestamp=1700000000.0)
    one.export()
    one.set(entry, is_resolved=0, resolved_by=None, resolved_timestamp=None)
    if dated:
        dn.said_now(one.db.conn, "unknown", entry, {"is_resolved": 0})
    one.apply()
    assert one.get(entry, "is_resolved") == 0
    one.export()
    assert _noted(repo, entry)["state"] == {}


def test_a_corrected_verdict_counts_from_the_correction(machines, repo):
    one, two = machines
    entry = _id()
    for machine in machines:
        machine.put(entry, 0.4, is_resolved=1, resolved_by="first", resolved_timestamp=1700000000.0)
        machine.export()
    two.set(entry, resolved_by="second", resolved_timestamp=1700000009.0)
    two.export()
    one.set(entry, resolved_by="corrected")  # the closing time stays what it was
    dn.said_now(one.db.conn, "unknown", entry, {"resolved_by": "corrected"})
    for machine in (one, two):
        machine.apply()
        machine.export()
    two.apply()
    assert one.get(entry, "resolved_by") == two.get(entry, "resolved_by") == "corrected"


def test_an_entry_marked_as_harvested_stays_out_of_its_transaction(machines, repo):
    one, two = machines
    entry = _id()
    one.put(entry, 0.4, transaction_id="t", epistemic_source="search")
    one.export()
    two.put(entry, 0.5)
    two.apply([entry])
    one.set(entry, epistemic_source="harvested", transaction_id=None)
    dn.said_now(one.db.conn, "unknown", entry, {"epistemic_source": "harvested", "transaction_id": None})
    one.export()
    for machine in machines:
        machine.apply()
        assert (machine.get(entry, "epistemic_source"), machine.get(entry, "transaction_id")) == ("harvested", None)


def test_a_store_that_has_the_entry_takes_a_later_verdict_from_its_own_note(box):
    """What an Empirica before this one writes when it assesses an entry."""
    practice, run = box
    session = _preflight(run)["session_id"]
    for command in (SINGLE[0], SINGLE[4], SINGLE[5]):
        assert run(*CLI, *command, "--session-id", session, "--output", "json").returncode == 0
    store = sqlite3.connect(practice / ".empirica" / "sessions" / "sessions.db")
    store.execute(
        "UPDATE project_findings SET is_resolved = 1, resolution_kind = 'stale', resolved_timestamp = 1700000000.0"
    )
    store.execute("UPDATE assumptions SET status = 'verified', resolved_timestamp = 1700000000.0")
    store.commit()
    late = 1700000100.0
    for kind, said in (
        (
            "finding",
            {"is_resolved": True, "resolution": "wrong", "resolution_kind": "retracted", "resolved_timestamp": late},
        ),
        ("assumption", {"status": "falsified", "resolved_timestamp": late}),
        ("decision", {"outcome": "reversed", "outcome_assessed_at": late}),
    ):
        note = gx._discover(str(practice), f"empirica/{kind}s")[0]
        gx._write_note(str(practice), f"empirica/{kind}s/{note[f'{kind}_id']}", note | said)
    assert run(*CLI, "rebuild", "--output", "json").returncode == 0
    assert store.execute("SELECT resolution_kind FROM project_findings").fetchall() == [("retracted",)]
    assert store.execute("SELECT status FROM assumptions").fetchall() == [("falsified",)]
    assert store.execute("SELECT outcome FROM decisions").fetchall() == [("reversed",)]
