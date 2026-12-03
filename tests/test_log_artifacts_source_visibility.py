"""A source node in log-artifacts is stored local unless it says otherwise (goal 30306836, 2026-12-03).

add_reference_doc named no visibility column, so the row took the column default, which migration 049 set to 'shared':
a source logged through log-artifacts became eligible for Cortex registration without anyone choosing it."""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers import graph_commands as gc
from empirica.data.session_database import SessionDatabase


@pytest.fixture
def db(tmp_path):
    d = SessionDatabase(db_path=str(tmp_path / "s.db"))
    d.conn.execute("PRAGMA foreign_keys=OFF")
    yield d
    d.close()


def _visibility(db, sid):
    return db.conn.execute("SELECT visibility FROM epistemic_sources WHERE id = ?", (sid,)).fetchone()[0]


@pytest.mark.parametrize("given, expected", [(None, "local"), ("shared", "shared"), ("public", "public")])
def test_a_source_node_gets_the_visibility_it_names_or_local(db, given, expected):
    data = {"title": "Spec", "source_type": "document", **({"visibility": given} if given else {})}
    sid = gc._create_node(db, {"type": "source", "data": data}, {"session_id": "s", "project_id": "p"})
    assert sid and _visibility(db, sid) == expected


@pytest.mark.parametrize(
    "given, expected", [("LOCAL", "local"), (" local", "local"), ("private", "local"), ("Shared", "shared")]
)
def test_a_source_nodes_visibility_is_normalised_like_every_other_writer(db, given, expected):
    """Sweep 2: stored as given, 'LOCAL' or 'private' failed the != 'local' checks and read as shareable."""
    sid = gc._create_node(
        db, {"type": "source", "data": {"title": "x", "visibility": given}}, {"session_id": "s", "project_id": "p"}
    )
    assert _visibility(db, sid) == expected
