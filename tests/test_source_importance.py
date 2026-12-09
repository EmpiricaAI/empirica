"""Source importance (goal 17ef026d, David 2026-12-09): three levels, predicted by the AI at registration and stored as
unconfirmed, confirmed by a person per folder group in the gardening pass through update-artifacts."""

from __future__ import annotations

import sqlite3

from empirica.data import artifact_fields as af
from empirica.data.migrations import migrations as m


def test_the_migration_adds_importance_and_is_registered():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT)")
    m.migration_083_source_importance(conn.cursor())
    m.migration_083_source_importance(conn.cursor())  # idempotent
    cols = {r[1] for r in conn.execute("PRAGMA table_info(epistemic_sources)")}
    assert {"importance", "importance_confirmed", "importance_at"} <= cols
    assert any(name == "083_source_importance" for name, *_ in m.ALL_MIGRATIONS)


def test_only_the_three_levels_are_accepted():
    assert "importance" in af.updatable_fields("source")
    assert af.value_problems("source", {"importance": "core"}) == {}
    assert "importance" in af.value_problems("source", {"importance": "vital"})


def test_a_correction_through_update_artifacts_is_a_confirmation():
    moved = af.sibling_updates("source", {"importance": "supporting"}, 123.0)
    assert moved == {"importance_confirmed": 1, "importance_at": 123.0}


def test_source_add_records_a_predicted_level(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from empirica.cli.command_handlers import artifact_log_commands as alc

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE epistemic_sources (id TEXT, importance TEXT, importance_confirmed INT DEFAULT 0, importance_at REAL)"
    )
    conn.execute("INSERT INTO epistemic_sources (id) VALUES ('s1')")
    alc._record_predicted_importance(SimpleNamespace(conn=conn), "s1", SimpleNamespace(importance="core"))
    assert conn.execute("SELECT importance, importance_confirmed FROM epistemic_sources").fetchone() == ("core", 0)
    alc._record_predicted_importance(
        SimpleNamespace(conn=conn), "s1", SimpleNamespace(importance=None)
    )  # nothing given
    assert conn.execute("SELECT importance FROM epistemic_sources").fetchone() == ("core",)
