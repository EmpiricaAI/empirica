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
    return argparse.Namespace(id=ref, practice=None, output="json", cortex_url=None, api_key=None, **extra)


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
