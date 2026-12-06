"""`empirica source-show`: send one source or artifact to the person's phone through Cortex (goal 30306836).

Cortex's POST /v1/show (08001163) resolves the ref as the caller and sends one notification whose link opens a read-only
view for 24 h. Core resolves the id here first: a source by its id or cortex_uuid, else an artifact. A local item is
not on Cortex, so it is not sent (how local items are shown is still being designed with David).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from empirica.cli.command_handlers import source_show_commands as ss
from empirica.data.session_database import SessionDatabase

SRC, CUUID, FND = (
    "5c000000-0000-4000-8000-000000000001",
    "c0000000-0000-4000-8000-0000000000c1",
    "f1000000-0000-4000-8000-000000000001",
)


@pytest.fixture
def db(tmp_path):
    d = SessionDatabase(db_path=str(tmp_path / "s.db"))
    d.conn.execute("PRAGMA foreign_keys=OFF")
    d.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, confidence, epistemic_layer, visibility, cortex_uuid, discovered_at) "
        "VALUES (?, 'p', 'document', 'Spec', 0.7, 'noetic', 'shared', ?, 0)",
        (SRC, CUUID),
    )
    d.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, confidence, epistemic_layer, visibility, discovered_at) "
        "VALUES ('5c000000-0000-4000-8000-000000000002', 'p', 'document', 'Mine', 0.7, 'noetic', 'local', 0)"
    )
    d.conn.execute(
        "INSERT INTO project_findings (id, project_id, session_id, finding, created_timestamp, finding_data, visibility) "
        "VALUES (?, 'p', 's', 'x', 0, '{}', 'shared')",
        (FND,),
    )
    d.conn.commit()
    yield d
    d.close()


def _args(ref, **extra):
    base = {
        "to": "phone",
        "create_pane": False,
        "watch": False,
        "ref": None,
        "query": None,
        "share_with": None,
        "cited": False,
        "upload_once": False,
    }
    return argparse.Namespace(id=ref, practice=None, output="json", cortex_url=None, api_key=None, **{**base, **extra})


def _run(db, ref, monkeypatch, capsys, reply=(200, {"ok": True, "sent": True, "link_expires_at": "t"})):
    sent = []
    from types import SimpleNamespace

    monkeypatch.setattr(ss, "_open_db", lambda: SimpleNamespace(conn=db.conn, close=lambda: None))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))

    def post(url, bearer, payload):
        sent.append((url, payload))
        return reply

    monkeypatch.setattr(ss, "_post_json", post)
    code = ss.handle_source_show_command(_args(ref))
    return code, json.loads(capsys.readouterr().out), sent


def test_a_shared_source_is_sent_by_its_cortex_id(db, monkeypatch, capsys):
    code, out, sent = _run(db, SRC, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert sent == [("https://c/v1/show", {"kind": "source", "ref": CUUID})]


def test_an_artifact_is_sent_as_an_artifact(db, monkeypatch, capsys):
    code, _out, sent = _run(db, FND, monkeypatch, capsys)
    assert code == 0 and sent == [("https://c/v1/show", {"kind": "artifact", "ref": FND})]


def test_a_local_item_is_uploaded_for_the_person_alone(db, monkeypatch, capsys, tmp_path):
    """David 2026-12-03: a local item goes to the phone as an upload for the person alone (deleted after 24 h), never via
    /v1/show; the answer says so and suggests moving it to shared."""
    uploads = []
    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: __import__("types").SimpleNamespace(
            conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
        ),
    )
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_json", lambda *a: pytest.fail("a local item must not go through /v1/show"))

    def upload(url, bearer, body, headers, **kw):
        uploads.append((url, body, headers))
        return 200, {"ok": True, "kind": "source", "ref": "local_x", "sent": True, "link_expires_at": 1.0}

    monkeypatch.setattr(ss, "_post_bytes", upload)
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="phone", upload_once=True))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] is True and out["uploaded"] is True
    url, body, headers = uploads[0]
    assert url == "https://c/v1/show/upload" and headers["X-Show-Local-Id"].endswith("0002")
    assert headers["X-Show-Title"] == "Mine" and body  # the item's text when it has no file
    assert "24 h" in out["note"] and "anyone" in out["note"] and "update-artifacts" in out["suggest_share"]


def test_a_too_large_local_item_says_so(db, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: __import__("types").SimpleNamespace(
            conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
        ),
    )
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a, **k: (413, {"error": "too_large", "limit_bytes": 10}))
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="phone", upload_once=True))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "too_large" and "--to browser" in out["hint"]


def test_an_unknown_id_is_not_sent(db, monkeypatch, capsys):
    code, out, sent = _run(db, "00000000-0000-4000-8000-0000000000ff", monkeypatch, capsys)
    assert code == 1 and sent == [] and "not in this practice" in out["error"]


def test_cortex_refusal_reads_not_available_to_you(db, monkeypatch, capsys):
    code, out, _sent = _run(db, SRC, monkeypatch, capsys, reply=(404, {"error": "source/x: not available to you"}))
    assert code == 1 and "not available to you" in out["error"]


# --- --to: phone, pane, browser, auto (David 2026-12-03) ---------------------------------------------------------------


@pytest.mark.parametrize(
    "pane, at_machine, cortex, local, expected",
    [
        (True, True, True, False, "pane"),
        (True, None, False, True, "pane"),  # no tmux client to read: assume the person is here
        (False, True, True, False, "browser"),
        (False, None, False, True, "browser"),
        (True, False, True, False, "phone"),  # away, on Cortex
        (False, False, True, False, "phone"),
        (
            False,
            False,
            True,
            True,
            "browser",
        ),  # away, local: stays on the machine unless --upload-once (David 2026-12-05)
        (False, False, False, False, "browser"),  # away, no Cortex: shown here for when they are back (prop_m4s4axii)
        (True, False, False, True, "pane"),  # away, no Cortex, a pane runs
    ],
)
def test_auto_picks_where_the_person_is(pane, at_machine, cortex, local, expected):
    assert ss.choose_target(pane=pane, at_machine=at_machine, cortex=cortex, local=local) == expected


def test_at_machine_reads_the_latest_tmux_client_activity(monkeypatch):
    now = 1_000_000.0
    monkeypatch.setattr(ss.time, "time", lambda: now)
    monkeypatch.setattr(ss, "_tmux", lambda *a: "/dev/pts/1 900000\n/dev/pts/2 999900\n")
    assert ss.at_machine(away_after=600) is True
    monkeypatch.setattr(ss, "_tmux", lambda *a: "/dev/pts/1 900000\n")
    assert ss.at_machine(away_after=600) is False
    monkeypatch.setattr(ss, "_tmux", lambda *a: None)
    assert ss.at_machine(away_after=600) is None


def test_the_pane_is_found_by_its_role(monkeypatch):
    monkeypatch.setattr(ss, "_tmux", lambda *a: "%1  bash\n%7 artifacts empirica\n")
    assert ss.find_pane() == "%7"
    monkeypatch.setattr(ss, "_tmux", lambda *a: "%1  bash\n")
    assert ss.find_pane() is None


def test_pane_without_a_viewer_is_offered_not_created(db, monkeypatch, capsys, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(ss, "_open_db", lambda: SimpleNamespace(conn=db.conn, close=lambda: None))
    monkeypatch.setattr(ss, "find_pane", lambda: None)
    monkeypatch.setattr(ss, "_show_dir", lambda: tmp_path)
    created = []
    monkeypatch.setattr(ss, "create_pane", lambda: created.append(1) or "%9")
    code = ss.handle_source_show_command(_args(SRC, to="pane", create_pane=False))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "no_pane" and "--create-pane" in out["hint"] and not created
    code = ss.handle_source_show_command(_args(SRC, to="pane", create_pane=True))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and created and out["to"] == "pane"
    request = json.loads((tmp_path / "request.json").read_text())
    assert request["id"] == SRC and request["kind"] == "source"


def test_a_local_item_goes_to_the_browser_without_leaving_the_machine(db, monkeypatch, capsys, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(ss, "_open_db", lambda: SimpleNamespace(conn=db.conn, close=lambda: None))
    monkeypatch.setattr(ss, "_show_dir", lambda: tmp_path)
    monkeypatch.setattr(ss, "_browser_dir", lambda: tmp_path)
    opened = []
    monkeypatch.setattr(ss, "_open_browser", lambda uri: opened.append(uri) or True)
    monkeypatch.setattr(ss, "_post_json", lambda *a: pytest.fail("a local item must not reach Cortex"))
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="browser"))
    out = json.loads(capsys.readouterr().out)
    page = tmp_path / "5c000000-0000-4000-8000-000000000002.html"
    assert code == 0 and out["to"] == "browser" and opened == [page.as_uri()]
    assert "Mine" in page.read_text() and (page.stat().st_mode & 0o077) == 0


# --- --query: find by words; a clear winner is shown, else one predictive question (David 2026-12-03) ----------------


@pytest.fixture
def words_db(db):
    rows = [
        ("5c000000-0000-4000-8000-0000000000a1", "Pricing model for the consult offer", "tiers and discounts"),
        ("5c000000-0000-4000-8000-0000000000a2", "Pricing notes", "older draft"),
        ("5c000000-0000-4000-8000-0000000000a3", "Onboarding checklist", "pricing is mentioned once"),
    ]
    for sid, title, desc in rows:
        db.conn.execute(
            "INSERT INTO epistemic_sources (id, project_id, source_type, title, description, confidence, epistemic_layer, "
            "visibility, discovered_at) VALUES (?, 'p', 'document', ?, ?, 0.7, 'noetic', 'shared', 0)",
            (sid, title, desc),
        )
    db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, confidence, epistemic_layer, visibility, "
        "discovered_at, archived) VALUES ('5c000000-0000-4000-8000-0000000000a9', 'p', 'document', "
        "'Pricing model consult offer archived', 0.7, 'noetic', 'shared', 0, 1)"
    )
    db.conn.commit()
    return db


def test_a_clear_winner_is_found_by_words(words_db):
    found = ss.search(words_db.conn, "consult pricing model")
    assert found[0]["id"].endswith("a1") and ss.is_clear(found)
    assert all(not c["id"].endswith("a9") for c in found)  # archived sources are not offered


def test_close_matches_are_ranked_not_guessed(words_db):
    found = ss.search(words_db.conn, "pricing")
    assert len(found) >= 3 and not ss.is_clear(found)
    assert found[0]["score"] >= found[1]["score"]


def test_an_ambiguous_query_returns_candidates_with_the_top_one_recommended(words_db, monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.setattr(ss, "_open_db", lambda: SimpleNamespace(conn=words_db.conn, close=lambda: None))
    code = ss.handle_source_show_command(_args(None, query="pricing", to="phone"))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "ambiguous"
    assert out["recommended"] == out["candidates"][0]["id"] and len(out["candidates"]) <= 4


def test_a_query_with_no_match_says_so(words_db, monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.setattr(ss, "_open_db", lambda: SimpleNamespace(conn=words_db.conn, close=lambda: None))
    code = ss.handle_source_show_command(_args(None, query="zebra quantum", to="phone"))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "no_match"


def test_a_source_title_outranks_an_artifact_that_only_mentions_the_words(words_db):
    """An artifact's text is all 'title': a long finding containing the words must not tie with the source named by them."""
    words_db.conn.execute(
        "INSERT INTO project_findings (id, project_id, session_id, finding, created_timestamp, finding_data, visibility) "
        "VALUES ('f1000000-0000-4000-8000-0000000000b1', 'p', 's', "
        "'The onboarding checklist review found the consult pricing model needs a second pass', 0, '{}', 'shared')"
    )
    found = ss.search(words_db.conn, "consult pricing model")
    assert found[0]["kind"] == "source" and ss.is_clear(found)


# --- second sweep pass (2026-12-03) ------------------------------------------------------------------------------------


def test_stop_words_do_not_rank_and_every_content_word_must_match(words_db):
    words_db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, confidence, epistemic_layer, visibility, "
        "discovered_at) VALUES ('5c000000-0000-4000-8000-0000000000b7', 'p', 'document', 'The roadmap doc for the team', "
        "0.7, 'noetic', 'shared', 0)"
    )
    found = ss.search(words_db.conn, "open the pricing doc")
    assert found and "Pricing" in found[0]["title"]
    assert all("roadmap" not in c["title"].lower() for c in found)


def test_many_partial_matches_do_not_crowd_out_the_named_item(words_db):
    for i in range(250):
        words_db.conn.execute(
            "INSERT INTO epistemic_sources (id, project_id, source_type, title, confidence, epistemic_layer, visibility, "
            "discovered_at) VALUES (?, 'p', 'document', ?, 0.7, 'noetic', 'shared', 0)",
            (f"5d000000-0000-4000-8000-{i:012d}", f"notes on the model {i}"),
        )
    found = ss.search(words_db.conn, "consult pricing model")
    assert found[0]["id"].endswith("a1")


def test_create_pane_means_the_pane_even_under_auto(db, monkeypatch, capsys, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: SimpleNamespace(
            conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
        ),
    )
    monkeypatch.setattr(ss, "find_pane", lambda: None)
    monkeypatch.setattr(ss, "_show_dir", lambda: tmp_path)
    monkeypatch.setattr(ss, "create_pane", lambda: "%9")
    monkeypatch.setattr(ss, "at_machine", lambda: True)
    monkeypatch.setattr(ss, "_cortex", lambda args: (None, None))
    code = ss.handle_source_show_command(_args(SRC, to="auto", create_pane=True))
    assert code == 0 and json.loads(capsys.readouterr().out)["to"] == "pane"


def test_a_tmux_server_with_no_client_attached_cannot_tell(monkeypatch):
    """Sweep 3 reverses sweep 2: the cockpit keeps a tmux server as a service, so no client attached is normal for a
    person working in a terminal outside tmux. It reads as 'cannot tell' (assume here), not away."""
    monkeypatch.setattr(ss, "_tmux", lambda *a: "")
    assert ss.at_machine() is None


def test_the_pane_runs_the_viewer_with_exec_so_tmux_reports_it(monkeypatch):
    """Sweep 3: tmux runs a pane command as `<default-shell> -c ...`; fish and dash keep the shell as the pane's command,
    which find_pane reads as no viewer. exec makes the viewer the pane's process under any shell."""
    calls = []
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setattr(ss, "_tmux", lambda *a: calls.append(a) or ("main\n" if a[0] == "list-sessions" else "%5\n"))
    assert ss.create_pane() == "%5"
    command = next(a for a in calls if a[0] == "new-window")[-1]
    assert command.startswith("exec ")


def test_a_role_tag_left_on_a_shell_is_not_a_running_pane(monkeypatch):
    monkeypatch.setattr(ss, "_tmux", lambda *a: "%1  bash\n%7 artifacts bash\n%8 artifacts python3\n")
    assert ss.find_pane() == "%8"
    monkeypatch.setattr(ss, "_tmux", lambda *a: "%7 artifacts zsh\n")
    assert ss.find_pane() is None


def test_a_wildcard_ref_is_not_a_prefix(db):
    assert ss.resolve(db.conn, "________") is None
    assert ss.resolve(db.conn, "%%%%%%%%") is None


def test_a_prefix_shared_by_a_source_and_an_artifact_resolves_nothing(db):
    db.conn.execute(
        "INSERT INTO project_findings (id, project_id, session_id, finding, created_timestamp, finding_data, visibility) "
        "VALUES ('5c000000-0000-4000-8000-0000000000ff', 'p', 's', 'y', 0, '{}', 'shared')"
    )
    assert ss.resolve(db.conn, "5c000000-0000-4000-8000-00000000000") is None


def test_the_practice_root_is_the_store_that_was_opened(tmp_path):
    from types import SimpleNamespace

    store = tmp_path / "acme" / ".empirica" / "sessions" / "sessions.db"
    assert ss._root_of(SimpleNamespace(db_path=str(store))) == str(tmp_path / "acme")


# --- sharing with another person (cortex 82d8c9b2, goal ebfac143) ---------------------------------------------------------


def test_share_with_sends_to_the_named_seat(db, monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(ss, "_open_db", lambda: __import__("types").SimpleNamespace(conn=db.conn, close=lambda: None))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(
        ss,
        "_post_json",
        lambda url, bearer, payload: (
            sent.append(payload) or (200, {"ok": True, "sent": True, "shared_with": "empirica.bob.consult"})
        ),
    )
    code = ss.handle_source_show_command(_args(SRC, to="auto", share_with="empirica.bob.consult"))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and sent == [{"kind": "source", "ref": CUUID, "to": "empirica.bob.consult"}]
    assert out["shared_with"] == "empirica.bob.consult" and "anyone" in out["note"]


@pytest.mark.parametrize("seat", ["bob", "empirica.bob", "a.b.c.d", "empirica..consult"])
def test_share_with_needs_the_canonical_three_part_seat(db, monkeypatch, capsys, seat):
    monkeypatch.setattr(ss, "_post_json", lambda *a: pytest.fail("nothing is sent for a malformed seat"))
    monkeypatch.setattr(ss, "_open_db", lambda: __import__("types").SimpleNamespace(conn=db.conn, close=lambda: None))
    code = ss.handle_source_show_command(_args(SRC, share_with=seat))
    assert code == 1 and json.loads(capsys.readouterr().out)["error"] == "bad_seat"


def test_a_local_item_is_not_shared_with_someone_else(db, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: __import__("types").SimpleNamespace(conn=db.conn, close=lambda: None, db_path=str(tmp_path / "s.db")),
    )
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_json", lambda *a: pytest.fail("a local item is not shared"))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a: pytest.fail("a local item is not uploaded for someone else"))
    code = ss.handle_source_show_command(
        _args("5c000000-0000-4000-8000-000000000002", share_with="empirica.bob.consult")
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "local" and "update-artifacts" in out["hint"]


def test_cited_opens_the_source_an_artifact_cites(db, monkeypatch, capsys, tmp_path):
    db.conn.execute("INSERT INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'sourced_from')", (FND, SRC))
    db.conn.commit()
    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: __import__("types").SimpleNamespace(
            conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
        ),
    )
    monkeypatch.setattr(ss, "_show_dir", lambda: tmp_path)
    monkeypatch.setattr(ss, "_open_browser", lambda uri: True)
    code = ss.handle_source_show_command(_args(FND, to="browser", cited=True))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["page"].endswith(f"{SRC}.html")


def test_cited_on_an_artifact_citing_nothing_says_so(db, monkeypatch, capsys):
    monkeypatch.setattr(ss, "_open_db", lambda: __import__("types").SimpleNamespace(conn=db.conn, close=lambda: None))
    code = ss.handle_source_show_command(_args(FND, to="browser", cited=True))
    assert code == 1 and json.loads(capsys.readouterr().out)["error"] == "cites_nothing"


def test_the_browser_page_is_written_where_snap_browsers_can_read(db, monkeypatch, capsys, tmp_path):
    """2026-12-04: snap Chromium cannot read hidden folders; the page under ~/.empirica/show failed while the CLI said opened."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: __import__("types").SimpleNamespace(
            conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
        ),
    )
    monkeypatch.setattr(ss, "_open_browser", lambda uri: True)
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="browser"))
    out = json.loads(capsys.readouterr().out)
    from pathlib import Path

    page = Path(out["page"])
    assert code == 0 and page.exists()
    assert not any(part.startswith(".") for part in page.relative_to(tmp_path).parts)


def test_a_local_source_whose_file_is_missing_is_not_sent_as_a_stub(db, monkeypatch, capsys, tmp_path):
    db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, source_url, confidence, epistemic_layer, visibility, discovered_at) "
        "VALUES ('5c000000-0000-4000-8000-0000000000dd', 'p', 'document', 'Gone', 'gone.md', 0.7, 'noetic', 'local', 0)"
    )
    monkeypatch.setattr(
        ss,
        "_open_db",
        lambda: __import__("types").SimpleNamespace(
            conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
        ),
    )
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a: pytest.fail("a missing file is not uploaded as a stub"))
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-0000000000dd", to="phone", upload_once=True))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "deleted"


# --- phone sends: size before reading, a scaled timeout, a 413 without a limit, a shared item Cortex lacks (pass 2) -----


def _ns_db(db, tmp_path):
    return lambda: __import__("types").SimpleNamespace(
        conn=db.conn, close=lambda: None, db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")
    )


def _file_source(db, tmp_path, name, size, visibility="local", sid="5c000000-0000-4000-8000-0000000000f1"):
    (tmp_path / name).write_bytes(b"x" * size)
    db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, source_url, confidence, epistemic_layer, visibility, discovered_at) "
        f"VALUES ('{sid}', 'p', 'document', 'Big', ?, 0.7, 'noetic', '{visibility}', 0)",
        (name,),
    )
    return sid


def test_a_file_over_the_limit_is_refused_before_it_is_read(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "big.bin", 2048)
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_upload_limit", lambda: 1024)
    monkeypatch.setattr(ss, "_post_bytes", lambda *a, **k: pytest.fail("too large: nothing is sent"))
    code = ss.handle_source_show_command(_args(sid, to="phone", upload_once=True))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "too_large" and "--to browser" in out["hint"]


def test_the_upload_timeout_grows_with_the_file(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "mid.bin", 4 * 1024 * 1024)
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    seen = {}

    def upload(url, bearer, body, headers, timeout=120.0):
        seen["timeout"] = timeout
        return 200, {"ok": True, "sent": True}

    monkeypatch.setattr(ss, "_post_bytes", upload)
    assert ss.handle_source_show_command(_args(sid, to="phone", upload_once=True)) == 0
    capsys.readouterr()
    assert seen["timeout"] == pytest.approx(30.0 + 16.0)  # reconcile's scale: 30 s plus a second per 256 KiB


def test_a_413_without_a_limit_does_not_say_none(db, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a, **k: (413, {"error": "HTTP 413"}))
    ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="phone", upload_once=True))
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "too_large" and "None" not in out["hint"]


def test_a_shared_item_cortex_does_not_hold_is_sent_for_the_person_alone(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "notes.md", 10, visibility="shared")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_json", lambda *a: (404, {"error": "not available to you"}))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a, **k: (200, {"ok": True, "sent": True}))
    code = ss.handle_source_show_command(_args(sid, to="phone"))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["uploaded"] is True and "not on Cortex yet" in out["note"]


def test_a_non_ascii_title_is_percent_encoded_for_cortex():
    from empirica.cli.command_handlers import artifact_log_commands as alc

    assert alc._title_header("Über café") == "%C3%9Cber%20caf%C3%A9"


# --- a shared source Cortex lists without its file gets the file first (task 8f749f67) -----------------------------


@pytest.mark.parametrize("held, pushes", [(set(), 1), ({CUUID}, 0), (None, 1)])
def test_a_shared_source_without_its_body_on_cortex_gets_it_before_the_link(
    db, monkeypatch, capsys, tmp_path, held, pushes
):
    from empirica.cli.command_handlers import sources_reconcile_commands as rc

    (tmp_path / "doc.md").write_text("# Doc\n")
    db.conn.execute(
        "UPDATE epistemic_sources SET canonical_path = ?, size_bytes = 6, mime_type = 'text/markdown' WHERE id = ?",
        (str(tmp_path / "doc.md"), SRC),
    )
    order = []
    monkeypatch.setattr(rc, "_catalogue_held", lambda url, key: held)
    monkeypatch.setattr(
        rc, "_maybe_push_small_body", lambda url, key, cuuid, row: order.append(("push", cuuid)) or {"pushed": True}
    )
    code, _out, sent = _run(db, SRC, monkeypatch, capsys)
    order.extend(("show", p["ref"]) for _u, p in sent)
    assert code == 0 and order[-1] == ("show", CUUID)
    assert [o for o in order if o[0] == "push"] == [("push", CUUID)] * pushes


# --- two panes by type (David 2026-12-04): text-like to the shell pane of this window (glow/bat), web-renderable to the
# --- artifacts tab's term-browser -------------------------------------------------------------------------------------


def _fake_tmux(sent, web=True, shell=True):
    def fake(*argv):
        if argv[:2] == ("list-panes", "-t"):
            return "%1 claude\n" + ("%2 bash\n" if shell else "%3 vim\n")
        if argv[:2] == ("list-panes", "-a") and "pane_title" in argv[-1]:
            return "%9 term-browser artifacts\n%8 term-browser browser\n" if web else "%8 term-browser browser\n"
        if argv[:2] == ("list-panes", "-a"):
            return ""
        if argv[0] == "send-keys":
            sent.append(argv)
            return ""
        return ""

    return fake


def test_markdown_goes_to_the_shell_pane_of_this_window_with_glow(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "notes.md", 10)
    sent = []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux(sent))
    monkeypatch.setattr(ss, "_have", lambda command: True)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    code = ss.handle_source_show_command(_args(sid, to="pane"))
    out = json.loads(capsys.readouterr().out)
    typed = [a[-1] for a in sent if "-l" in a]
    assert code == 0 and out["pane"] == "%2" and out["via"] == "glow"
    assert len(typed) == 1 and typed[0].startswith("sh ") and "notes" not in typed[0]  # nothing from the item is typed
    script = Path(typed[0][3:]).read_text()
    assert "glow -p " in script and str(tmp_path / "notes.md") in script and "export PAGER='less -R'" in script
    # exec, so tmux reports the viewer and the next show closes it; one launcher per pane (second sweep pass #1, #6)
    assert "\nexec " in script and Path(typed[0][3:]).name == "pane-view-2.sh"


def test_code_goes_to_the_shell_pane_with_bat(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "tool.py", 10, sid="5c000000-0000-4000-8000-0000000000f2")
    sent = []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux(sent))
    monkeypatch.setattr(ss, "_have", lambda command: True)
    ss.handle_source_show_command(_args(sid, to="pane"))
    out = json.loads(capsys.readouterr().out)
    typed = [a[-1] for a in sent if "-l" in a]
    assert out["via"] == "bat" and "bat --paging=always" in Path(typed[0][3:]).read_text()


def test_an_image_goes_to_the_cockpit_artifacts_pane(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "pic.png", 10, sid="5c000000-0000-4000-8000-0000000000f3")
    handed, opened = [], []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux([]))
    monkeypatch.setattr(ss, "_cockpit_show", lambda page: handed.append(page) or True)
    monkeypatch.setattr(ss, "_term_browser_open", lambda uri: opened.append(uri) or True)
    code = ss.handle_source_show_command(_args(sid, to="pane"))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["pane"] == "%9" and out["via"] == "cockpit-show" and not opened
    assert str(handed[0]).endswith(".html")


def test_without_the_cockpit_the_artifacts_browser_is_navigated(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "pic.png", 10, sid="5c000000-0000-4000-8000-0000000000f4")
    opened = []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux([]))
    monkeypatch.setattr(ss, "_cockpit_show", lambda page: False)
    monkeypatch.setattr(ss, "_term_browser_open", lambda uri: opened.append(uri) or True)
    ss.handle_source_show_command(_args(sid, to="pane"))
    out = json.loads(capsys.readouterr().out)
    assert out["via"] == "term-browser" and opened[0].startswith("file://")


def test_cockpit_show_counts_only_a_copy_that_landed(monkeypatch, tmp_path):
    import subprocess

    exe = tmp_path / "cockpit-show"
    exe.write_text("")
    monkeypatch.setattr("shutil.which", lambda name: str(exe))
    landed = tmp_path / "copy.html"
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "skipped (not an .html file): x\n", "")
    )
    assert ss._cockpit_show(tmp_path / "p.html") is False
    landed.write_text("x")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, f"{landed}\n", ""))
    assert ss._cockpit_show(tmp_path / "p.html") is True


def test_a_busy_shell_pane_is_not_typed_into(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "notes.md", 10)
    sent = []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux(sent, web=False, shell=False))
    code = ss.handle_source_show_command(_args(sid, to="pane"))
    out = json.loads(capsys.readouterr().out)
    assert not sent and code == 1 and out["error"] == "no_pane"


def test_the_previous_viewer_is_closed_before_the_next_item(db, monkeypatch, capsys, tmp_path):
    sid = _file_source(db, tmp_path, "notes.md", 10)
    sent = []
    base = _fake_tmux(sent)

    def fake(*argv):
        if argv[:2] == ("list-panes", "-t"):
            return "%1 claude\n%2 glow\n"
        if argv[0] == "display-message":
            return "glow\n"
        return base(*argv)

    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", fake)
    monkeypatch.setattr(ss, "_have", lambda command: True)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    ss.handle_source_show_command(_args(sid, to="pane"))
    capsys.readouterr()
    assert sent[0] == ("send-keys", "-t", "%2", "q") and sent[1] == ("send-keys", "-t", "%2", "C-u")
    assert sent[2][-1].startswith("sh ")


# --- local items: refused by default, --upload-once sends a copy (David 2026-12-05) ---------------------------------


def test_a_local_item_is_refused_for_the_phone_by_default(db, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://c", "tok"))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a, **k: pytest.fail("a local item never leaves unasked"))
    monkeypatch.setattr(ss, "_post_json", lambda *a, **k: pytest.fail("a local item never leaves unasked"))
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="phone"))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "local" and "--upload-once" in out["hint"] and "share" in out["hint"]


def test_auto_keeps_a_local_item_on_the_machine_when_away():
    assert ss.choose_target(pane=False, at_machine=False, cortex=True, local=True) == "browser"
    assert ss.choose_target(pane=True, at_machine=False, cortex=True, local=True) == "pane"
    assert ss.choose_target(pane=False, at_machine=False, cortex=True, local=True, upload_once=True) == "phone"


def test_a_crafted_file_name_is_never_typed_into_the_shell(db, monkeypatch, capsys, tmp_path):
    """1.17.22 sweep A1: fish ran $(...) from a name shlex.quote had quoted for POSIX shells."""
    sid = _file_source(db, tmp_path, "x'$(touch PWNED)\" #.md", 10, sid="5c000000-0000-4000-8000-0000000000f9")
    sent = []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux(sent))
    monkeypatch.setattr(ss, "_have", lambda command: True)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    ss.handle_source_show_command(_args(sid, to="pane"))
    capsys.readouterr()
    typed = [a[-1] for a in sent if "-l" in a]
    assert typed and all("PWNED" not in t and "$" not in t for t in typed)


def test_the_launcher_runs_under_sh(db, monkeypatch, capsys, tmp_path):
    """The launcher must be valid sh: `exec PAGER=x cmd` is not (it execs a program named 'PAGER=x')."""
    import shutil
    import subprocess

    if not shutil.which("sh"):
        pytest.skip("no sh")
    sid = _file_source(db, tmp_path, "notes.md", 10)
    sent = []
    monkeypatch.setenv("TMUX_PANE", "%1")
    monkeypatch.setattr(ss, "_open_db", _ns_db(db, tmp_path))
    monkeypatch.setattr(ss, "_tmux", _fake_tmux(sent))
    monkeypatch.setattr(ss, "_have", lambda command: True)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    ss.handle_source_show_command(_args(sid, to="pane"))
    capsys.readouterr()
    script = Path(next(a[-1] for a in sent if "-l" in a)[3:]).read_text().replace("exec glow -p", "exec echo")
    probe = tmp_path / "probe.sh"
    probe.write_text(script)
    out = subprocess.run(["sh", str(probe)], capture_output=True, text=True, timeout=10)
    assert out.returncode == 0 and str(tmp_path / "notes.md") in out.stdout
