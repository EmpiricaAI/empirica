"""Writers record THIS clone's id in a shared repo as its own `owners` entry, and never assume whose an id is
(goal c4714d29, David 2026-12-01; review of 550d6613f).

The tracked top-level project_id of a shared repo may be any member's. Only Cortex can say whose: project-register posts
it under this clone's sign-in, records it when Cortex registers it as ours, and mints this clone's own copy when Cortex
refuses it. Every other writer refuses to record an id it cannot attribute.
"""

from __future__ import annotations

import sqlite3

import pytest
import yaml

from empirica.cli.command_handlers import projects_commands as pc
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


def _local(root) -> dict:
    return yaml.safe_load((root / ".empirica" / "project.local.yaml").read_text()) or {}


SHARED = {"name": "empirica-consult", "seats": "per-clone", "project_id": DAVID, "owners": {"david": DAVID}}
LEGACY = {"name": "empirica-consult", "seats": "per-clone", "project_id": DAVID}


# --- with_seat_project_id -------------------------------------------------------------------------------------------


def test_an_unmarked_repo_sets_the_top_level_id():
    out = yaml_cache.with_seat_project_id({"name": "p", "project_id": DAVID}, "/nowhere", FRANCISCO)
    assert out["project_id"] == FRANCISCO


def test_a_shared_repo_adds_the_clones_entry_and_keeps_the_top_level_id(tmp_path):
    root = _clone(tmp_path, SHARED)
    out = yaml_cache.with_seat_project_id(SHARED, root / ".empirica", FRANCISCO)
    assert out["owners"] == {"david": DAVID, "francisco": FRANCISCO} and out["project_id"] == DAVID


def test_another_members_id_is_never_recorded_as_this_clones(tmp_path):
    root = _clone(tmp_path, SHARED)
    with pytest.raises(ValueError, match="another member"):
        yaml_cache.with_seat_project_id(SHARED, root / ".empirica", DAVID)


@pytest.mark.parametrize("tracked", [SHARED | {"owners": {"x": FRANCISCO}}, LEGACY])
def test_the_tracked_id_is_recorded_only_when_cortex_confirmed_it(tmp_path, tracked):
    root = _clone(tmp_path, tracked)
    with pytest.raises(ValueError, match="only Cortex"):
        yaml_cache.with_seat_project_id(tracked, root / ".empirica", DAVID)
    out = yaml_cache.with_seat_project_id(tracked, root / ".empirica", DAVID, verified_owner=True)
    assert out["owners"]["francisco"] == DAVID


def test_a_clone_without_a_tenant_cannot_record_an_entry(tmp_path):
    root = _clone(tmp_path, SHARED, tenant=None)
    with pytest.raises(ValueError, match="tenant_slug"):
        yaml_cache.with_seat_project_id(SHARED, root / ".empirica", FRANCISCO)


def test_reconcile_refuses_before_rekeying_anything(tmp_path):
    from empirica.core.identity_migration import reconcile_project_identity

    root = _clone(tmp_path, SHARED)
    with pytest.raises(ValueError):
        reconcile_project_identity(root, FRANCISCO, DAVID, workspace_db=tmp_path / "none.db")  # DAVID is another's
    assert _tracked(root) == SHARED


def test_marking_a_repo_shared_records_no_owner(tmp_path):
    """The tracked tenant_slug may be whoever ran setup last, so it names nobody's copy (review of 550d6613f)."""
    from empirica.cli.command_handlers.setup_claude_code import mark_shared_repo

    root = _clone(tmp_path, {"name": "c", "project_id": DAVID, "tenant_slug": "francisco"}, tenant=None)
    assert mark_shared_repo(root) is True
    tracked = _tracked(root)
    assert "owners" not in tracked and "tenant_slug" not in tracked and tracked["project_id"] == DAVID


def test_unrecorded_and_unclaimed_seats(tmp_path):
    legacy = _clone(tmp_path / "a", LEGACY)
    assert yaml_cache.shared_seat_unrecorded(legacy) and not yaml_cache.unclaimed_shared_seat(legacy)
    member = _clone(tmp_path / "b", SHARED)
    assert yaml_cache.shared_seat_unrecorded(member) and yaml_cache.unclaimed_shared_seat(member)
    owner = _clone(tmp_path / "c", SHARED, tenant="david")
    assert not yaml_cache.shared_seat_unrecorded(owner) and not yaml_cache.unclaimed_shared_seat(owner)


def test_a_numeric_project_id_in_an_unmarked_repo_still_reads():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        root = _clone(Path(d), {"name": "p", "project_id": 12345})
        assert yaml_cache.seat_project_id(root) == "12345"


# --- project-register's claim ---------------------------------------------------------------------------------------


class _Args:
    no_cortex = False
    force = False
    timeout = 5.0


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


@pytest.fixture
def no_tx(monkeypatch):
    from empirica.utils.session_resolver import InstanceResolver

    monkeypatch.setattr(InstanceResolver, "transaction_read", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(pc, "_require_signed_in_tenant", lambda args, project_yaml, tenant: None)


def _cortex_answers(monkeypatch, answer):
    posted = []

    def step(args, *, project_id, **kw):
        posted.append(project_id)
        return answer(project_id)

    monkeypatch.setattr(pc, "_project_register_cortex_step", step)
    return posted


def _refuses_tracked(pid):
    if pid == DAVID:
        return {"ok": False, "outcome": "owner_conflict"}
    return {"ok": True, "status": 201, "outcome": "registered", "project_id": pid, "named_id": pid}


def test_a_second_clone_of_the_same_member_records_the_copy_cortex_already_holds(tmp_path, monkeypatch, no_tx):
    """Cortex keeps one copy per org, name and owner: a second clone's new id is answered with the first copy's."""
    root = _clone(tmp_path, SHARED)

    def answer(pid):
        if pid == DAVID:
            return {"ok": False, "outcome": "owner_conflict"}
        return {
            "ok": True,
            "status": 200,
            "outcome": "registered",
            "project_id": FRANCISCO,
            "named_id": FRANCISCO,
            "diverged": True,
        }

    _cortex_answers(monkeypatch, answer)
    claim = pc._claim_own_copy(_Args(), root, SHARED)
    assert claim["project_id"] == FRANCISCO and _tracked(root)["owners"]["francisco"] == FRANCISCO


def test_a_minted_copy_cortex_does_not_register_is_not_recorded(tmp_path, monkeypatch, no_tx):
    root = _clone(tmp_path, SHARED)
    _cortex_answers(monkeypatch, lambda pid: {"ok": False, "outcome": "owner_conflict"})
    with pytest.raises(ValueError, match="did not register a copy"):
        pc._claim_own_copy(_Args(), root, SHARED)
    assert _tracked(root) == SHARED


def test_cortex_refusing_the_tracked_id_mints_this_clones_own_copy(tmp_path, monkeypatch, no_tx):
    root = _clone(tmp_path, SHARED)
    _store(root, DAVID)  # this clone's own earlier work, under the tracked id
    posted = _cortex_answers(monkeypatch, _refuses_tracked)

    claim = pc._claim_own_copy(_Args(), root, SHARED)

    mine = claim["project_id"]
    assert posted[0] == DAVID and posted[1:] == [mine] and mine not in (DAVID, FRANCISCO)
    assert claim["rekeyed_from"] == DAVID
    assert _tracked(root)["owners"] == {"david": DAVID, "francisco": mine} and _tracked(root)["project_id"] == DAVID
    assert _store_ids(root) == {mine}
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(root) == mine


def test_cortex_confirming_the_tracked_id_records_it_without_rekeying(tmp_path, monkeypatch, no_tx):
    """The owner's own clone after an owners map appeared without them: Cortex says the id is theirs; nothing forks."""
    root = _clone(tmp_path, SHARED | {"owners": {"francisco": FRANCISCO}}, tenant="david")
    _store(root, DAVID)
    _cortex_answers(
        monkeypatch,
        lambda pid: {"ok": True, "status": 200, "outcome": "registered", "project_id": pid, "named_id": pid},
    )

    claim = pc._claim_own_copy(_Args(), root, SHARED)

    assert claim["project_id"] == DAVID and claim["verified"] is True
    assert _tracked(root)["owners"] == {"francisco": FRANCISCO, "david": DAVID}
    assert _store_ids(root) == {DAVID}


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": False, "reason": "network: URLError"},
        {"skipped": True, "reason": "no Cortex url or sign-in resolved"},
        # Answers that name no id are no proof (review 2): a 409 from a local server, a 200 whose body was not JSON.
        {"ok": True, "status": 409, "outcome": "already_registered", "project_id": DAVID, "named_id": None},
        {"ok": True, "status": 200, "outcome": "registered", "project_id": DAVID, "named_id": None},
    ],
)
def test_no_clear_answer_from_cortex_records_nothing(tmp_path, monkeypatch, no_tx, answer):
    root = _clone(tmp_path, SHARED)
    _store(root, DAVID)
    _cortex_answers(monkeypatch, lambda pid: answer)
    with pytest.raises(ValueError, match="could not confirm"):
        pc._claim_own_copy(_Args(), root, SHARED)
    assert _tracked(root) == SHARED and _store_ids(root) == {DAVID}


def test_no_claim_without_cortex_or_inside_a_transaction(tmp_path, monkeypatch):
    from empirica.utils.session_resolver import InstanceResolver

    root = _clone(tmp_path, SHARED)
    offline = _Args()
    offline.no_cortex = True
    with pytest.raises(ValueError, match="needs Cortex"):
        pc._claim_own_copy(offline, root, SHARED)
    monkeypatch.setattr(InstanceResolver, "transaction_read", staticmethod(lambda *a, **k: {"status": "open"}))
    with pytest.raises(ValueError, match="open transaction"):
        pc._claim_own_copy(_Args(), root, SHARED)
    assert _tracked(root) == SHARED


def test_no_claim_outside_a_shared_repo(tmp_path):
    root = _clone(tmp_path, {"name": "p", "project_id": DAVID})
    assert not yaml_cache.shared_seat_unrecorded(root)


# --- fallbacks fail closed in an unclaimed member clone -------------------------------------------------------------


def _hook(name):
    import importlib.util
    from pathlib import Path

    hooks = Path(__file__).resolve().parents[1] / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), hooks / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workspace_with(root, project_id, home):
    ws = home / ".empirica" / "workspace"
    ws.mkdir(parents=True)
    conn = sqlite3.connect(ws / "workspace.db")
    conn.execute("CREATE TABLE global_projects (id TEXT, trajectory_path TEXT, name TEXT, status TEXT)")
    for form in (str(root), str(root / ".empirica")):
        conn.execute("INSERT INTO global_projects VALUES (?, ?, 'empirica-consult', 'active')", (project_id, form))
    conn.commit()
    conn.close()


@pytest.mark.parametrize(
    "hook, fn",
    [("session-init", "_lookup_project_id_by_trajectory"), ("post-compact", "_lookup_project_id_from_trajectory")],
)
def test_the_hooks_workspace_lookup_answers_nothing_for_an_unclaimed_clone(tmp_path, monkeypatch, hook, fn):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _clone(tmp_path / "clone", SHARED)
    _workspace_with(root, DAVID, home)
    assert getattr(_hook(hook), fn)(root) is None


def test_the_daemon_does_not_match_an_unclaimed_clone_by_folder_name(tmp_path):
    from empirica.api import daemon_project

    root = _clone(tmp_path / "empirica-consult", SHARED)
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir()
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE projects (id TEXT, name TEXT)")
    conn.execute("INSERT INTO projects VALUES (?, 'empirica-consult')", (DAVID,))
    conn.commit()
    conn.close()
    assert daemon_project._resolve_project_uuid(root, None) is None


def test_session_create_binds_nothing_in_an_unclaimed_clone(tmp_path, monkeypatch):
    from empirica.cli.command_handlers import session_create

    root = _clone(tmp_path, SHARED)
    monkeypatch.chdir(root)
    monkeypatch.setattr(session_create, "_resolve_from_context_files", lambda: DAVID)
    monkeypatch.setattr(session_create, "_resolve_from_git_remote", lambda: DAVID)
    assert session_create._resolve_early_project_id(None) is None


# --- second review (5a5604504) ---------------------------------------------------------------------------------------


def test_a_lost_entry_is_re_recorded_from_this_clones_own_record_without_minting(tmp_path, monkeypatch, no_tx):
    root = _clone(tmp_path, SHARED)
    (root / ".empirica" / "project.local.yaml").write_text(
        yaml.safe_dump({"tenant_slug": "francisco", "own_copy_id": FRANCISCO})
    )
    yaml_cache.clear_cache()
    posted = _cortex_answers(
        monkeypatch,
        lambda pid: {"ok": True, "status": 200, "outcome": "registered", "project_id": pid, "named_id": pid},
    )
    assert yaml_cache.seat_project_id(root) == FRANCISCO  # readers already act as the recorded copy
    claim = pc._claim_own_copy(_Args(), root, SHARED)
    assert claim["project_id"] == FRANCISCO and posted == [FRANCISCO]  # the record is re-verified, not trusted
    assert _tracked(root)["owners"] == {"david": DAVID, "francisco": FRANCISCO}


def test_a_lost_owners_map_still_reads_this_clones_own_copy(tmp_path):
    root = _clone(tmp_path, LEGACY)
    (root / ".empirica" / "project.local.yaml").write_text(
        yaml.safe_dump({"tenant_slug": "francisco", "own_copy_id": FRANCISCO})
    )
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(root) == FRANCISCO


@pytest.mark.parametrize(
    "me, match",
    [
        ({"org_id": "org-t", "tenant_slug": "david"}, "sign-in is 'david'"),
        ({"org_id": "local", "tenant_slug": "francisco"}, "local edition"),  # it registers any id to its one user
        ({"org_id": "org-x", "tenant_slug": "francisco"}, "belongs to org-t"),
        (None, "not answering"),
        (["not", "a", "map"], "not answering"),
    ],
)
def test_only_a_team_sign_in_as_this_tenant_can_prove_ownership(monkeypatch, me, match):
    from empirica.cli.command_handlers import setup_claude_code

    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda args, org_id=None: ("https://c", "k"))
    monkeypatch.setattr(setup_claude_code, "_fetch_tenant_metadata", lambda url, key, timeout=10.0: me)
    with pytest.raises(ValueError, match=match):
        pc._require_signed_in_tenant(_Args(), {"org_id": "org-t"}, "francisco")


def test_a_team_sign_in_as_this_tenant_passes(monkeypatch):
    from empirica.cli.command_handlers import setup_claude_code

    me = {"org_id": "org-t", "tenant_slug": "francisco"}
    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda args, org_id=None: ("https://c", "k"))
    monkeypatch.setattr(setup_claude_code, "_fetch_tenant_metadata", lambda url, key, timeout=10.0: me)
    pc._require_signed_in_tenant(_Args(), {"org_id": "org-t"}, "francisco")


def test_recording_an_entry_keeps_comments_unicode_and_other_entries(tmp_path):
    text = (
        "# the consult practice — für das Team\nname: consult  # display\nseats: per-clone\nproject_id: "
        + DAVID
        + "\nowners:\n  david: "
        + DAVID
        + "\n"
    )
    root = _clone(tmp_path, {})
    (root / ".empirica" / "project.yaml").write_text(text)
    yaml_cache.clear_cache()
    pc._record_owner_entry(root, "francisco", FRANCISCO)
    out = (root / ".empirica" / "project.yaml").read_text()
    assert out == text + "  francisco: " + FRANCISCO + "\n"  # in key order, after david


def test_reconcile_is_not_used_in_a_shared_practice(tmp_path, monkeypatch):
    root = _clone(tmp_path, SHARED, tenant="david")
    monkeypatch.setattr(pc, "_cortex_canonical_project_id", lambda path, outcome: FRANCISCO)

    class A:
        reconcile = True
        force = True

    info = pc._reconcile_identity_if_diverged(A(), root, DAVID, {"outcome": "registered"}, "json")
    assert info["blocked"] == "shared_practice" and _tracked(root) == SHARED


def test_migration_does_nothing_in_a_shared_practice(tmp_path):
    from empirica.core.identity_migration import migrate_project_to_uuid

    root = _clone(tmp_path, {"name": "consult", "seats": "per-clone", "project_id": "consult"})
    out = migrate_project_to_uuid(root, workspace_db=tmp_path / "none.db", mint=lambda: FRANCISCO)
    assert out["status"] == "shared_practice" and _tracked(root)["project_id"] == "consult"


def test_a_record_naming_another_members_copy_is_ignored(tmp_path):
    root = _clone(tmp_path, SHARED)
    local = {"tenant_slug": "francisco", "own_copy_id": DAVID}
    (root / ".empirica" / "project.local.yaml").write_text(yaml.safe_dump(local))
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(root) is None and yaml_cache.unclaimed_shared_seat(root)


def test_a_crlf_file_keeps_its_line_endings():
    text = "name: c\r\nseats: per-clone\r\nowners:\r\n  david: " + DAVID + "\r\n"
    out = yaml_cache.set_owner_entry_text(text, "francisco", FRANCISCO)
    assert out == text + "  francisco: " + FRANCISCO + "\r\n"


def _claimed(tmp_path):
    root = _clone(tmp_path, SHARED | {"owners": {"david": DAVID, "francisco": FRANCISCO}})
    return root


def test_after_a_claim_every_path_lookup_answers_this_clones_copy(tmp_path, monkeypatch):
    """Review 2: workspace.db and the store's folder-name row still said the owner's id; every lookup must say ours."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    root = _claimed(tmp_path / "clone")
    _workspace_with(root, DAVID, home)
    assert _hook("session-init")._lookup_project_id_by_trajectory(root) == FRANCISCO
    assert _hook("post-compact")._lookup_project_id_from_trajectory(root) == FRANCISCO
    assert yaml_cache.own_copy_row({"id": DAVID, "trajectory_path": str(root / ".empirica")})["id"] == FRANCISCO
    from empirica.utils.session_resolver import _resolve_via_workspace_db

    assert (_resolve_via_workspace_db(str(root)) or {}).get("project_id") in (FRANCISCO, None)


def test_session_create_from_a_subdirectory_binds_this_clones_copy(tmp_path, monkeypatch):
    from empirica.cli.command_handlers import session_create

    root = _claimed(tmp_path)
    sub = root / "src"
    sub.mkdir()
    monkeypatch.chdir(sub)
    monkeypatch.setattr(session_create, "_resolve_from_context_files", lambda: DAVID)
    monkeypatch.setattr(session_create, "_resolve_from_git_remote", lambda: DAVID)
    assert session_create._resolve_early_project_id(None) == FRANCISCO
    unclaimed = _clone(tmp_path / "u", SHARED)
    (unclaimed / "src").mkdir()
    monkeypatch.chdir(unclaimed / "src")
    assert session_create._resolve_early_project_id(None) is None


# --- third review (8b2febc37) ----------------------------------------------------------------------------------------


def _recorded(tmp_path, tenant="francisco", own=FRANCISCO, tracked=LEGACY):
    root = _clone(tmp_path, tracked)
    (root / ".empirica" / "project.local.yaml").write_text(yaml.safe_dump({"tenant_slug": tenant, "own_copy_id": own}))
    yaml_cache.clear_cache()
    return root


def test_a_nested_repo_or_practice_is_never_answered_with_the_enclosing_clones_copy(tmp_path):
    root = _claimed(tmp_path)
    nested_repo = root / "vendor" / "lib"
    (nested_repo / ".git").mkdir(parents=True)
    nested_practice = root / "tools" / "other"  # another practice's store, without a yaml
    (nested_practice / ".empirica" / "sessions").mkdir(parents=True)
    (nested_practice / ".empirica" / "sessions" / "sessions.db").write_bytes(b"")
    assert yaml_cache.shared_seat(nested_repo) == (False, None)
    assert yaml_cache.shared_seat(nested_practice) == (False, None)
    assert yaml_cache.shared_seat(root / "src" / "deep") == (True, FRANCISCO)


def test_a_git_worktree_reads_the_main_clones_per_person_file(tmp_path):
    main = _claimed(tmp_path / "main")
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / ".empirica").mkdir(parents=True)
    (wt / ".empirica" / "project.yaml").write_text((main / ".empirica" / "project.yaml").read_text())
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(wt) == FRANCISCO


def test_mesh_connect_and_the_compaction_hook_read_the_own_copy_record(tmp_path):
    from empirica.core import mesh_connect

    root = _recorded(tmp_path)  # a shared repo whose owners map was lost; the record remains
    assert (mesh_connect.practice_of(str(root)) or {}).get("project_id") == FRANCISCO
    assert _hook("pre-compact")._practice_project_id(root) == FRANCISCO


def test_naming_the_practice_resolves_to_this_clones_copy(tmp_path, monkeypatch):
    from empirica.cli.utils import project_resolver

    root = _claimed(tmp_path)
    monkeypatch.chdir(root)

    class DB:
        def resolve_project_id(self, name):
            return DAVID  # the store's stale row

        def close(self):
            pass

    assert project_resolver.resolve_project_id("empirica-consult", db=DB()) == FRANCISCO
    unclaimed = _clone(tmp_path / "u", SHARED)
    monkeypatch.chdir(unclaimed)
    with pytest.raises(project_resolver.ProjectNotFoundError):
        project_resolver.resolve_project_id("empirica-consult", db=DB())


def test_a_context_file_naming_a_shared_clone_binds_only_its_copy(tmp_path):
    from empirica.cli.command_handlers import session_create

    root = _claimed(tmp_path)
    ctx = {"project_path": str(root), "folder_name": "empirica-consult", "project_id": DAVID}
    assert session_create._get_project_id_from_context(ctx) == FRANCISCO


# --- fourth review (fc42cee04): own work moves by provenance, never by timing ----------------------------------------


def _store_with_synced(root, own_session=True):
    """A member's store: its own session and finding under the tracked id, and a finding synced in from the owner."""
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, project_id TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE project_findings (id TEXT, project_id TEXT, session_id TEXT)")
    conn.execute("CREATE TABLE projects (id TEXT, name TEXT)")
    conn.execute("CREATE TABLE project_relationships (source_project_id TEXT, target_project_id TEXT)")
    if own_session:
        conn.execute("INSERT INTO sessions VALUES ('mine', ?, '2026-12-01')", (DAVID,))
    conn.execute("INSERT INTO project_findings VALUES ('f-mine', ?, 'mine')", (DAVID,))
    conn.execute("INSERT INTO project_findings VALUES ('f-synced', ?, 'davids-session')", (DAVID,))  # from git notes
    conn.execute("INSERT INTO projects VALUES (?, 'empirica-consult')", (DAVID,))
    conn.execute("INSERT INTO project_relationships VALUES (?, 'other')", (DAVID,))
    conn.commit()
    conn.close()


def _rows(root, sql):
    conn = sqlite3.connect(root / ".empirica" / "sessions" / "sessions.db")
    try:
        return list(conn.execute(sql))
    finally:
        conn.close()


def test_only_this_clones_own_work_moves_and_synced_rows_stay_with_their_member(tmp_path):
    from empirica.core.identity_migration import rekey_own_work

    root = _claimed(tmp_path)
    _store_with_synced(root)
    report = rekey_own_work(root, DAVID, FRANCISCO)
    assert dict(_rows(root, "SELECT id, project_id FROM project_findings")) == {"f-mine": FRANCISCO, "f-synced": DAVID}
    assert _rows(root, "SELECT project_id FROM sessions") == [(FRANCISCO,)]
    assert _rows(root, "SELECT id FROM projects") == [(FRANCISCO,)]
    assert _rows(root, "SELECT source_project_id FROM project_relationships") == [(FRANCISCO,)]
    assert report and rekey_own_work(root, DAVID, FRANCISCO) == {}  # idempotent: a second run finds nothing


def test_every_register_finishes_an_interrupted_claim_without_taking_synced_rows(tmp_path):
    root = _claimed(tmp_path)  # entry recorded, re-key never ran
    _store_with_synced(root)
    pc._settle_own_work(root)
    assert dict(_rows(root, "SELECT id, project_id FROM project_findings")) == {"f-mine": FRANCISCO, "f-synced": DAVID}
    _clone(tmp_path / "owner", SHARED, tenant="david")  # the owner's clone: its copy is the tracked id
    assert pc._settle_own_work(tmp_path / "owner") == {}


def test_settling_does_nothing_in_an_unmarked_repo(tmp_path):
    root = _clone(tmp_path, {"name": "p", "project_id": DAVID})
    _store_with_synced(root)
    assert pc._settle_own_work(root) == {}
    assert _rows(root, "SELECT project_id FROM sessions") == [(DAVID,)]


def test_a_store_without_sessions_cannot_tell_provenance_and_moves_no_artifact(tmp_path):
    from empirica.core.identity_migration import rekey_own_work

    root = _claimed(tmp_path)
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE project_findings (id TEXT, project_id TEXT, session_id TEXT)")
    conn.execute("INSERT INTO project_findings VALUES ('f', ?, 's')", (DAVID,))
    conn.commit()
    conn.close()
    rekey_own_work(root, DAVID, FRANCISCO)
    assert _rows(root, "SELECT project_id FROM project_findings") == [(DAVID,)]


def test_recording_refuses_once_the_checkout_is_no_longer_shared(tmp_path):
    root = _clone(tmp_path, {"name": "p", "project_id": DAVID})
    with pytest.raises(ValueError, match="no longer marked shared"):
        pc._record_owner_entry(root, "francisco", FRANCISCO)
    assert _tracked(root) == {"name": "p", "project_id": DAVID}


def test_a_stray_cache_dir_in_a_subdirectory_does_not_switch_the_guard_off(tmp_path):
    root = _claimed(tmp_path)
    (root / "sub" / ".empirica").mkdir(parents=True)
    assert yaml_cache.shared_seat(root / "sub") == (True, FRANCISCO)


def test_a_worktree_setup_writes_the_main_clones_per_person_file(tmp_path):
    from empirica.cli.command_handlers.setup_claude_code import _write_local_person_keys

    main = _recorded(tmp_path / "main")
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / ".empirica").mkdir(parents=True)
    (wt / ".empirica" / "project.yaml").write_text((main / ".empirica" / "project.yaml").read_text())
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    yaml_cache.clear_cache()
    _write_local_person_keys(wt, _tracked(wt), "francisco", "empirica.francisco")
    yaml_cache.clear_cache()
    assert not (wt / ".empirica" / "project.local.yaml").exists()
    assert yaml_cache.seat_project_id(wt) == FRANCISCO


# --- fifth review (b63a59394): a rebuild's stubs are no proof of authorship ------------------------------------------


def test_rows_under_rebuild_stub_sessions_and_tables_without_a_session_stay_put(tmp_path):
    from empirica.core.identity_migration import rekey_own_work

    root = _claimed(tmp_path)
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT)")
    conn.execute("CREATE TABLE project_findings (id TEXT, project_id TEXT, session_id TEXT)")
    conn.execute("CREATE TABLE lessons (id TEXT, project_id TEXT)")
    conn.execute("CREATE TABLE projects (id TEXT, name TEXT, project_data TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('mine', 'empirica-consult', ?)", (DAVID,))
    conn.execute("INSERT INTO sessions VALUES ('alices', 'rebuilt', ?)", (DAVID,))  # stub from sync-pull --rebuild
    conn.execute("INSERT INTO project_findings VALUES ('f-mine', ?, 'mine')", (DAVID,))
    conn.execute("INSERT INTO project_findings VALUES ('f-alice', ?, 'alices')", (DAVID,))
    conn.execute("INSERT INTO lessons VALUES ('les-alice', ?)", (DAVID,))
    conn.execute("INSERT INTO projects VALUES (?, 'project-d0', '{\"rebuilt\": true}')", (DAVID,))
    conn.commit()
    conn.close()
    rekey_own_work(root, DAVID, FRANCISCO)
    assert dict(_rows(root, "SELECT id, project_id FROM project_findings")) == {"f-mine": FRANCISCO, "f-alice": DAVID}
    assert _rows(root, "SELECT project_id FROM lessons") == [(DAVID,)]
    assert dict(_rows(root, "SELECT session_id, project_id FROM sessions")) == {"mine": FRANCISCO, "alices": DAVID}
    assert _rows(root, "SELECT id FROM projects") == [(DAVID,)]  # a rebuild's stub row is not this clone's


# --- fifth review, read side: an unreadable shared yaml fails closed --------------------------------------------------


def test_a_shared_yaml_with_conflict_markers_answers_nothing(tmp_path):
    from empirica.utils.session_resolver import _get_project_id_from_local_db

    root = _clone(tmp_path, SHARED)  # an unclaimed member; the store still carries the owner's id
    _store(root, DAVID)
    text = (root / ".empirica" / "project.yaml").read_text()
    conflicted = text + "<<<<<<< HEAD\n  bob: x\n=======\n  carol: y\n>>>>>>> theirs\n"
    (root / ".empirica" / "project.yaml").write_text(conflicted)
    yaml_cache.clear_cache()
    assert yaml_cache.load_yaml_cached(root / ".empirica" / "project.yaml") == {}
    assert yaml_cache.shared_seat(root) == (True, None)
    assert _get_project_id_from_local_db(root) is None


def test_unregister_never_reaches_past_a_nested_repo(tmp_path, monkeypatch):
    root = _claimed(tmp_path)
    nested = root / "vendor" / "lib"
    (nested / ".git").mkdir(parents=True)
    monkeypatch.chdir(nested)
    assert pc._resolve_project_id_from_yaml() is None
    monkeypatch.chdir(root)
    assert pc._resolve_project_id_from_yaml() == FRANCISCO


# --- sixth review (6be38f771) ---------------------------------------------------------------------------------------


def test_a_claim_needs_the_practice_to_name_its_org(monkeypatch):
    from empirica.cli.command_handlers import setup_claude_code

    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda args, org_id=None: ("https://c", "k"))
    me = {"org_id": "org-b", "tenant_slug": "francisco"}
    monkeypatch.setattr(setup_claude_code, "_fetch_tenant_metadata", lambda url, key, timeout=10.0: me)
    with pytest.raises(ValueError, match="names no org_id"):
        pc._require_signed_in_tenant(_Args(), {}, "francisco")


def test_settling_refuses_a_copy_two_entries_name(tmp_path):
    root = _clone(tmp_path, SHARED | {"owners": {"david": DAVID, "francisco": FRANCISCO, "xavier": FRANCISCO}})
    _store_with_synced(root)
    assert pc._settle_own_work(root) == {}
    assert _rows(root, "SELECT project_id FROM sessions") == [(DAVID,)]


def test_register_moves_own_work_only_after_cortex_names_the_copy():
    src = __import__("inspect").getsource(pc.handle_project_register_command)
    assert "_settle_own_work(project_path)" in src and 'cortex_outcome.get("named_id") == project_id' in src
    assert "_settle_own_work" not in __import__("inspect").getsource(pc._register_project_id)


def test_an_atomic_write_keeps_the_files_mode_and_its_symlink(tmp_path):
    import os
    import stat

    target = tmp_path / "real.yaml"
    target.write_text("a: 1\n")
    os.chmod(target, 0o644)
    link = tmp_path / "project.yaml"
    link.symlink_to(target)
    yaml_cache.write_text_atomic(link, "a: 2\n")
    assert link.is_symlink() and target.read_text() == "a: 2\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o644


def test_a_name_resolves_by_the_store_being_asked_not_the_cwd(tmp_path, monkeypatch):
    from empirica.cli.utils import project_resolver

    root = _claimed(tmp_path / "clone")
    outside = tmp_path / "scratch"
    outside.mkdir()
    monkeypatch.chdir(outside)

    class DB:
        db_path = root / ".empirica" / "sessions" / "sessions.db"

        def resolve_project_id(self, name):
            return DAVID

        def close(self):
            pass

    assert project_resolver.resolve_project_id("empirica-consult", db=DB()) == FRANCISCO


def test_project_init_refuses_a_shared_yaml_that_does_not_parse(tmp_path):
    from empirica.cli.command_handlers.project_init import _shared_practice_init_refusal

    root = _clone(tmp_path, SHARED)
    yaml_path = root / ".empirica" / "project.yaml"
    yaml_path.write_text(yaml_path.read_text() + "<<<<<<< HEAD\n  x: 1\n=======\n  y: 2\n>>>>>>> b\n")
    yaml_cache.clear_cache()

    class A:
        project_id = None

    assert "does not parse" in (_shared_practice_init_refusal(A(), root, yaml_path) or "")


# --- seventh review (add870ace) -------------------------------------------------------------------------------------


def test_setup_never_writes_a_shared_practices_org_from_one_sign_in(tmp_path):
    from empirica.cli.command_handlers.setup_claude_code import _persist_tenant_metadata

    root = _clone(tmp_path, SHARED, tenant=None)
    _persist_tenant_metadata(root, org_id="org-other", tenant_slug="bob", mesh_id_prefix="empirica.bob")
    assert "org_id" not in _tracked(root)
    assert _local(root)["tenant_slug"] == "bob"


def test_a_non_string_owners_value_does_not_make_the_guard_raise(tmp_path):
    from empirica.utils.session_resolver import _get_project_id_from_local_db

    root = _clone(tmp_path, SHARED | {"owners": {"david": DAVID, "carol": ["x"]}})
    _store(root, DAVID)
    assert yaml_cache.shared_seat(root) == (True, None)
    assert _get_project_id_from_local_db(root) is None


# --- eighth review (7934c4e56) --------------------------------------------------------------------------------------


def test_a_worktree_with_its_own_old_file_still_reads_the_main_clones_copy(tmp_path):
    main = _recorded(tmp_path / "main")
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / ".empirica").mkdir(parents=True)
    (wt / ".empirica" / "project.yaml").write_text((main / ".empirica" / "project.yaml").read_text())
    (wt / ".empirica" / "project.local.yaml").write_text("tenant_slug: francisco\n")  # an older setup's own file
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(wt) == FRANCISCO and yaml_cache.shared_seat(wt) == (True, FRANCISCO)


def test_no_name_resolves_while_the_shared_yaml_does_not_parse(tmp_path):
    from empirica.cli.utils import project_resolver

    root = _claimed(tmp_path / "acme-alice")
    y = root / ".empirica" / "project.yaml"
    y.write_text(y.read_text() + "<<<<<<< HEAD\n  x: 1\n=======\n  y: 2\n>>>>>>> b\n")
    yaml_cache.clear_cache()

    class DB:
        db_path = root / ".empirica" / "sessions" / "sessions.db"

        def resolve_project_id(self, name):
            return DAVID

        def close(self):
            pass

    with pytest.raises(project_resolver.ProjectNotFoundError):
        project_resolver.resolve_project_id("empirica-consult", db=DB())


def test_bootstrap_never_walks_past_a_shared_practice_to_the_enclosing_one(tmp_path, monkeypatch):
    from empirica.cli.command_handlers import project_bootstrap

    outer = _clone(tmp_path, {"name": "outer", "project_id": "e0000000-0000-4000-8000-00000000000e"}, tenant=None)
    inner = _clone(outer / "team", SHARED)  # unclaimed
    monkeypatch.chdir(inner)
    assert project_bootstrap._resolve_project_via_cwd() is None


# --- ninth review (37d77473b) ---------------------------------------------------------------------------------------


def _session_store(root, sid, pid):
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS sessions (session_id TEXT, project_id TEXT)")
    conn.execute("INSERT INTO sessions VALUES (?, ?)", (sid, pid))
    conn.commit()

    from types import SimpleNamespace

    return SimpleNamespace(db_path=sessions / "sessions.db", conn=conn)


def test_a_session_bound_before_the_owners_map_no_longer_writes_under_the_tracked_id(tmp_path):
    from empirica.cli.command_handlers import artifact_log_commands as alc

    unclaimed = _clone(tmp_path / "u", SHARED)
    db = _session_store(unclaimed, "s1", DAVID)
    assert alc._resolve_project_id_for_artifact(None, "s1", db) == alc.UNRESOLVED_PROJECT_ID
    claimed = _claimed(tmp_path / "c")
    db = _session_store(claimed, "s1", DAVID)
    assert alc._resolve_project_id_for_artifact(None, "s1", db) == FRANCISCO
    unmarked = _clone(tmp_path / "p", {"name": "p", "project_id": DAVID})
    db = _session_store(unmarked, "s1", DAVID)
    assert alc._resolve_project_id_for_artifact(None, "s1", db) == DAVID


def test_a_goal_saved_under_an_older_session_row_takes_the_clones_own_copy(tmp_path):
    from empirica.data.repositories.goals import GoalDataRepository as GoalRepository

    claimed = _claimed(tmp_path)
    db = _session_store(claimed, "s1", DAVID)
    repo = GoalRepository(db.conn)
    db.conn.execute(
        "CREATE TABLE goals (id TEXT, session_id TEXT, objective TEXT, description TEXT, scope TEXT, status TEXT, "
        "created_timestamp REAL, is_completed INTEGER, goal_data TEXT, beads_issue_id TEXT, project_id TEXT, "
        "visibility TEXT)"
    )
    import inspect

    create = next(getattr(repo, n) for n in ("create_goal", "save_goal", "add_goal") if hasattr(repo, n))
    params = inspect.signature(create).parameters
    kwargs = {k: v for k, v in {"session_id": "s1", "objective": "o", "description": "d"}.items() if k in params}
    create(**kwargs)
    assert [r[0] for r in db.conn.execute("SELECT project_id FROM goals")] == [FRANCISCO]


# --- tenth review (7e5398f83): the session row itself is corrected at the source ------------------------------------


def test_a_stale_session_row_is_corrected_to_the_own_copy_or_nothing(tmp_path):
    unclaimed = _clone(tmp_path / "u", SHARED)
    db = _session_store(unclaimed, "s1", DAVID)
    assert yaml_cache.correct_session_row(db.conn, "s1") is None
    assert [r[0] for r in db.conn.execute("SELECT project_id FROM sessions")] == [None]
    claimed = _claimed(tmp_path / "c")
    db = _session_store(claimed, "s1", DAVID)
    assert yaml_cache.correct_session_row(db.conn, "s1") == FRANCISCO
    unmarked = _clone(tmp_path / "p", {"name": "p", "project_id": DAVID})
    db = _session_store(unmarked, "s1", DAVID)
    assert yaml_cache.correct_session_row(db.conn, "s1") == DAVID


def test_get_session_returns_the_corrected_binding(tmp_path):
    from empirica.data.repositories.sessions import SessionRepository

    claimed = _claimed(tmp_path)
    db = _session_store(claimed, "s1", DAVID)
    assert SessionRepository(db.conn).get_session("s1")["project_id"] == FRANCISCO


def test_settling_adopts_the_unclaimed_windows_own_work(tmp_path):
    root = _claimed(tmp_path)
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT)")
    conn.execute("CREATE TABLE project_findings (id TEXT, project_id TEXT, session_id TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('w', 'empirica-consult', NULL)")  # bound to nothing while unclaimed
    conn.execute("INSERT INTO sessions VALUES ('stub', 'rebuilt', NULL)")
    conn.execute("INSERT INTO project_findings VALUES ('f', 'unresolved-project', 'w')")
    conn.execute("INSERT INTO project_findings VALUES ('g', 'unresolved-project', 'elsewhere')")
    conn.commit()
    conn.close()
    pc._settle_own_work(root)
    assert dict(_rows(root, "SELECT session_id, project_id FROM sessions")) == {"w": FRANCISCO, "stub": None}
    assert dict(_rows(root, "SELECT id, project_id FROM project_findings")) == {
        "f": FRANCISCO,
        "g": "unresolved-project",
    }


# --- eleventh review (4e394a94b) ------------------------------------------------------------------------------------


def test_a_rebuild_stub_session_is_never_rebound(tmp_path):
    root = _claimed(tmp_path)
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('stub-david', 'rebuilt', ?)", (DAVID,))
    conn.commit()
    assert yaml_cache.correct_session_row(conn, "stub-david") == DAVID
    assert [r[0] for r in conn.execute("SELECT project_id FROM sessions")] == [DAVID]


def test_unclaimed_reflexes_go_to_the_bucket_the_claim_adopts(tmp_path):
    from empirica.data.repositories.vectors import _unclaimed_bucket

    unclaimed = _clone(tmp_path / "u", SHARED)
    db = _session_store(unclaimed, "s1", None)
    assert _unclaimed_bucket(db.conn) == "unresolved-project"
    unmarked = _clone(tmp_path / "p", {"name": "p", "project_id": DAVID})
    db = _session_store(unmarked, "s1", DAVID)
    assert _unclaimed_bucket(db.conn) is None


# --- twelfth review lows (goal 566041be) ----------------------------------------------------------------------------


def test_settling_adopts_own_rows_stamped_with_no_project(tmp_path):
    root = _claimed(tmp_path)
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT)")
    conn.execute("CREATE TABLE mistakes_made (id TEXT, project_id TEXT, session_id TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('w', 'empirica-consult', NULL)")
    conn.execute("INSERT INTO sessions VALUES ('stub', 'rebuilt', NULL)")
    conn.execute("INSERT INTO mistakes_made VALUES ('m-own', NULL, 'w')")
    conn.execute("INSERT INTO mistakes_made VALUES ('m-synced', NULL, 'stub')")
    conn.commit()
    conn.close()
    pc._settle_own_work(root)
    assert dict(_rows(root, "SELECT id, project_id FROM mistakes_made")) == {"m-own": FRANCISCO, "m-synced": None}


def test_a_copy_two_owners_entries_name_is_no_seat(tmp_path):
    root = _clone(tmp_path, SHARED | {"owners": {"david": DAVID, "francisco": DAVID}})
    assert yaml_cache.seat_project_id(root) is None
    assert yaml_cache.shared_seat_unrecorded(root)
    recorded = _clone(tmp_path / "r", SHARED | {"owners": {"david": DAVID, "francisco": DAVID}})
    (recorded / ".empirica" / "project.local.yaml").write_text(
        yaml.safe_dump({"tenant_slug": "francisco", "own_copy_id": FRANCISCO})
    )
    yaml_cache.clear_cache()
    assert yaml_cache.seat_project_id(recorded) == FRANCISCO  # its own verified record, not the shared entry


def test_bind_store_sessions_never_binds_rebuild_stubs():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "scripts" / "bind_store_sessions.py").read_text()
    assert "NOT IN ('test-ai', 'rebuilt')" in src


def test_the_daemon_rereads_its_project_when_the_seat_changes(tmp_path, monkeypatch):
    """Goal 55d493e5: a claim or a pulled owners map while `empirica serve` runs changes the seat's id."""
    import os

    from empirica.api import daemon_project

    root = _clone(tmp_path, LEGACY)  # a shared repo still reading its tracked id
    calls = []

    def resolve():
        calls.append(1)
        return {"project_id": yaml_cache.seat_project_id(root), "project_path": str(root)}

    monkeypatch.setattr(daemon_project, "resolve_daemon_project", resolve)
    assert daemon_project.get_cached_daemon_project(refresh=True)["project_id"] == DAVID
    assert daemon_project.get_cached_daemon_project()["project_id"] == DAVID and len(calls) == 1  # cached
    local = root / ".empirica" / "project.local.yaml"
    local.write_text(yaml.safe_dump({"tenant_slug": "francisco", "own_copy_id": FRANCISCO, "pad": "xxxxxxxx"}))
    os.utime(local, ns=(local.stat().st_atime_ns, local.stat().st_mtime_ns + 10_000_000))
    yaml_cache.clear_cache()
    assert daemon_project.get_cached_daemon_project()["project_id"] == FRANCISCO and len(calls) == 2


def test_a_worktree_claim_records_the_copy_in_the_main_clones_file(tmp_path):
    main = _recorded(tmp_path / "main", own=DAVID)  # the main file's stale record
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / ".empirica").mkdir(parents=True)
    (wt / ".empirica" / "project.yaml").write_text((main / ".empirica" / "project.yaml").read_text())
    (wt / ".empirica" / "project.local.yaml").write_text("tenant_slug: francisco\n")  # an older own file
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    yaml_cache.clear_cache()
    pc._set_local_keys(wt, {"own_copy_id": FRANCISCO})
    yaml_cache.clear_cache()
    assert _local(main)["own_copy_id"] == FRANCISCO and yaml_cache.seat_project_id(wt) == FRANCISCO


# --- 1.17.21 sweep: the original owner, confirmed on its tracked id, still adopts its unclaimed window ----------------


def test_the_original_owner_adopts_its_unclaimed_windows_work(tmp_path):
    """A teammate claimed first and committed only their own entry, so this clone (the tracked id's owner) was unclaimed
    for a while; Cortex then confirms the tracked id as its copy. The rekey is a no-op, but the adoption must still run."""
    root = _clone(tmp_path, SHARED, tenant="david")
    sessions = root / ".empirica" / "sessions"
    sessions.mkdir(parents=True)
    conn = sqlite3.connect(sessions / "sessions.db")
    conn.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT, project_id TEXT)")
    conn.execute("CREATE TABLE project_findings (id TEXT, project_id TEXT, session_id TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('w', 'empirica-consult', NULL)")
    conn.execute("INSERT INTO project_findings VALUES ('f', 'unresolved-project', 'w')")
    conn.execute("INSERT INTO project_findings VALUES ('g', 'unresolved-project', 'elsewhere')")
    conn.commit()
    conn.close()
    pc._settle_own_work(root)
    assert dict(_rows(root, "SELECT session_id, project_id FROM sessions")) == {"w": DAVID}
    assert dict(_rows(root, "SELECT id, project_id FROM project_findings")) == {"f": DAVID, "g": "unresolved-project"}


THIRD = "70000000-0000-4000-8000-000000000007"


@pytest.mark.parametrize("make", [lambda p: _claimed(p), lambda p: _clone(p, SHARED)])
def test_a_session_pinned_to_another_practice_keeps_its_pin(tmp_path, make):
    """session-create --project-id OTHER in a shared clone (1.17.21 sweep): only an id this clone could have bound by
    mistake (the tracked id, an owners entry) is corrected; a third practice's id was chosen, and stays."""
    root = make(tmp_path)
    db = _session_store(root, "s1", THIRD)
    assert yaml_cache.correct_session_row(db.conn, "s1") == THIRD
    assert [r[0] for r in db.conn.execute("SELECT project_id FROM sessions")] == [THIRD]


@pytest.mark.parametrize("value", ["per-clone-legacy", "per-cloned", "per-clone_x"])
def test_an_unreadable_yaml_with_a_longer_seats_value_is_not_shared(tmp_path, value):
    """1.17.21 sweep: the unanchored match read `seats: per-clone-legacy` as shared, so an unmarked repo with a broken
    yaml stopped falling back to its store. Only the exact value (quoted or not, comment allowed) counts."""
    root = _clone(tmp_path, {"name": "p", "project_id": DAVID}, tenant=None)
    (root / ".empirica" / "project.yaml").write_text(f"name: p\nseats: {value}\n<<<<<<< HEAD\n")
    yaml_cache.clear_cache()
    assert yaml_cache.unreadable_shared(root / ".empirica") is False
    (root / ".empirica" / "project.yaml").write_text("name: p\nseats: 'per-clone'  # shared\n<<<<<<< HEAD\n")
    yaml_cache.clear_cache()
    assert yaml_cache.unreadable_shared(root / ".empirica") is True


def test_the_correction_never_commits_a_callers_open_transaction(tmp_path):
    """1.17.21 sweep B3: correct_session_row runs inside readers; with the caller mid-write it must not commit the
    caller's pending rows. Its own UPDATE joins the caller's transaction, which the caller commits or rolls back."""
    claimed = _claimed(tmp_path)
    db = _session_store(claimed, "s1", DAVID)
    db.conn.execute("CREATE TABLE pending (x TEXT)")
    db.conn.commit()
    db.conn.execute("INSERT INTO pending VALUES ('uncommitted')")  # the caller's write, not yet committed
    assert db.conn.in_transaction
    assert yaml_cache.correct_session_row(db.conn, "s1") == FRANCISCO
    db.conn.rollback()  # the caller abandons its work
    assert list(db.conn.execute("SELECT x FROM pending")) == []
    db2 = _session_store(_claimed(tmp_path / "again"), "s2", DAVID)
    assert yaml_cache.correct_session_row(db2.conn, "s2") == FRANCISCO  # alone, it commits its own correction
    assert not db2.conn.in_transaction


def test_the_daemon_notices_a_claim_recorded_in_the_main_clones_file(tmp_path):
    """1.17.21 sweep A2: a worktree with its own older per-person file reads the main clone's own_copy_id, so the daemon's
    signature must watch the main clone's file too, or a claim run from the main clone is never seen until a restart."""
    from empirica.api import daemon_project

    main = _recorded(tmp_path / "main")
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / ".empirica").mkdir(parents=True)
    (wt / ".empirica" / "project.yaml").write_text((main / ".empirica" / "project.yaml").read_text())
    (wt / ".empirica" / "project.local.yaml").write_text("tenant_slug: francisco\n")
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    before = daemon_project._project_signature({"project_path": str(wt)})
    local = main / ".empirica" / "project.local.yaml"
    local.write_text(local.read_text() + "# claimed again\n")
    assert daemon_project._project_signature({"project_path": str(wt)}) != before


def test_a_registry_row_for_a_folder_inside_a_claimed_clone_keeps_its_id(tmp_path):
    """1.17.21 sweep A4: own_copy_row walked up from the row's path, so a row for a nested folder with no project.yaml of
    its own (a stale nested practice, a plain subdirectory) was rewritten to the enclosing clone's copy id."""
    root = _claimed(tmp_path / "clone")
    nested = root / "vendor" / "old-practice"
    nested.mkdir(parents=True)
    row = {"id": THIRD, "trajectory_path": str(nested / ".empirica")}
    assert yaml_cache.own_copy_row(row) == row
    assert yaml_cache.own_copy_row({"id": DAVID, "trajectory_path": str(root / ".empirica")})["id"] == FRANCISCO


def test_a_hand_edited_owners_value_does_not_make_the_correction_raise(tmp_path):
    """Sweep 2: set(owners.values()) raised on a list value, and get_session calls the correction without a try."""
    root = _clone(tmp_path, SHARED | {"owners": {"david": DAVID, "francisco": FRANCISCO, "bob": ["a", "b"]}})
    db = _session_store(root, "s1", DAVID)
    assert yaml_cache.correct_session_row(db.conn, "s1") == FRANCISCO


def test_an_unreadable_shared_yaml_answers_nothing_and_writes_nothing(tmp_path):
    """Sweep 2: with conflict markers the yaml reads as {}, every id looked pinned, and the stale tracked id came back.
    It must fail closed: answer None and leave the row as it is until the yaml is fixed."""
    root = _claimed(tmp_path)
    y = root / ".empirica" / "project.yaml"
    y.write_text(y.read_text() + "<<<<<<< HEAD\n  x: 1\n=======\n  y: 2\n>>>>>>> b\n")
    yaml_cache.clear_cache()
    db = _session_store(root, "s1", DAVID)
    assert yaml_cache.correct_session_row(db.conn, "s1") is None
    assert [r[0] for r in db.conn.execute("SELECT project_id FROM sessions")] == [DAVID]


def test_a_registry_path_with_a_trailing_slash_is_still_its_practice(tmp_path):
    root = _claimed(tmp_path / "clone")
    assert yaml_cache.own_copy_row({"id": DAVID, "trajectory_path": str(root / ".empirica") + "/"})["id"] == FRANCISCO


def test_the_daemon_walk_up_stops_at_a_nested_repo(tmp_path):
    """Goal e3fc5e6a (pass 9 #3): the daemon's walk-up had no repo boundary, so a nested repo inside a claimed clone was
    answered with the enclosing clone's practice."""
    from empirica.api import daemon_project

    root = _claimed(tmp_path / "clone")
    nested = root / "vendor" / "lib"
    (nested / ".git").mkdir(parents=True)
    (nested / "src").mkdir()
    assert daemon_project._walk_up_for_empirica(nested / "src") is None
    (root / "docs").mkdir()
    assert daemon_project._walk_up_for_empirica(root / "docs") == root.resolve()
