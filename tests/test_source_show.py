"""`empirica source-show`: send one source or artifact to the person's phone through Cortex (goal 30306836).

Cortex's POST /v1/show (08001163) resolves the ref as the caller and sends one notification whose link opens a read-only
view for 24 h. Core resolves the id here first: a source by its id or cortex_uuid, else an artifact. A local item is
not on Cortex, so it is not sent (how local items are shown is still being designed with David).
"""

from __future__ import annotations

import argparse
import json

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
    base = {"to": "phone", "create_pane": False, "watch": False, "ref": None}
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


def test_a_local_item_is_not_sent(db, monkeypatch, capsys):
    code, out, sent = _run(db, "5c000000-0000-4000-8000-000000000002", monkeypatch, capsys)
    assert code == 1 and sent == [] and out["error"] == "local"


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
        (False, False, True, True, None),  # away, local: nowhere reaches the person
        (False, False, False, False, None),  # away, no Cortex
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
    monkeypatch.setattr(ss, "_tmux", lambda *a: "%1 \n%7 artifacts\n")
    assert ss.find_pane() == "%7"
    monkeypatch.setattr(ss, "_tmux", lambda *a: "%1 \n")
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
    opened = []
    monkeypatch.setattr(ss, "_open_browser", lambda uri: opened.append(uri) or True)
    monkeypatch.setattr(ss, "_post_json", lambda *a: pytest.fail("a local item must not reach Cortex"))
    code = ss.handle_source_show_command(_args("5c000000-0000-4000-8000-000000000002", to="browser"))
    out = json.loads(capsys.readouterr().out)
    page = tmp_path / "5c000000-0000-4000-8000-000000000002.html"
    assert code == 0 and out["to"] == "browser" and opened == [page.as_uri()]
    assert "Mine" in page.read_text() and (page.stat().st_mode & 0o077) == 0
