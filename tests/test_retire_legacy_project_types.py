"""Legacy project types are retired (David, 2026-12-13, goal 050341d2): documentation becomes content; the four with no single
successor become unclassified and keep their old name as a tag."""

from __future__ import annotations

import json
import sqlite3

from empirica.core.project_types import LEGACY_SUCCESSOR, retire_legacy_type
from empirica.data.migrations.migrations import migration_086_retire_legacy_project_types as m086
from empirica.data.repositories.workspace_db import _retire_legacy_project_types


def test_the_mapping():
    assert retire_legacy_type("documentation", '["x"]') == ("content", '["x"]')
    out = retire_legacy_type("product", '["ai"]')
    assert out is not None
    t, tags = out
    assert t is None and tags is not None and json.loads(tags) == ["ai", "legacy-type:product"]
    assert retire_legacy_type("cli", None) is None and retire_legacy_type(None, None) is None
    assert set(LEGACY_SUCCESSOR) == {"documentation", "software", "product", "application", "feature"}


def test_unreadable_tags_still_get_the_marker():
    out = retire_legacy_type("software", "not json")
    assert out is not None
    t, tags = out
    # A value that is not JSON is kept as a tag, not dropped (1.18.9 sweep); the marker is added after it.
    assert t is None and tags is not None and json.loads(tags) == ["not json", "legacy-type:software"]


def _store(table):
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE {table} (id TEXT, project_type TEXT, project_tags TEXT)")
    conn.executemany(
        f"INSERT INTO {table} VALUES (?, ?, ?)",
        [("a", "product", None), ("b", "documentation", "[]"), ("c", "cli", '["x"]'), ("d", None, None)],
    )
    return conn


def _rows(conn, table):
    return {r[0]: (r[1], r[2]) for r in conn.execute(f"SELECT id, project_type, project_tags FROM {table}")}


def test_the_migration_retires_only_legacy_rows_and_is_idempotent():
    conn = _store("projects")
    m086(conn.cursor())
    rows = _rows(conn, "projects")
    assert rows["a"] == (None, '["legacy-type:product"]') and rows["b"] == ("content", "[]")
    assert rows["c"] == ("cli", '["x"]') and rows["d"] == (None, None)
    m086(conn.cursor())
    assert _rows(conn, "projects") == rows


def test_the_registry_is_retired_by_the_same_rule():
    conn = _store("global_projects")
    _retire_legacy_project_types(conn.cursor())
    assert _rows(conn, "global_projects")["a"] == (None, '["legacy-type:product"]')


def test_a_store_without_the_columns_is_left_alone():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE projects (id TEXT, name TEXT)")
    m086(conn.cursor())  # no error, nothing to do


def test_project_update_writes_retire_a_legacy_type_and_keep_the_marker():
    from empirica.core.project_types import normalized_type_and_tags

    assert normalized_type_and_tags("software", ["a"], '["legacy-type:product"]') == (
        None,
        ["a", "legacy-type:product", "legacy-type:software"],
    )
    assert normalized_type_and_tags("cli", ["a"], '["legacy-type:product"]') == ("cli", ["a", "legacy-type:product"])
    assert normalized_type_and_tags("documentation", [], None) == ("content", [])


def test_comma_string_tags_are_kept_not_dropped():
    out = retire_legacy_type("product", "alpha,beta")
    assert out is not None and json.loads(out[1] or "[]") == ["alpha", "beta", "legacy-type:product"]


def test_tag_shapes_from_yaml_and_store():
    from empirica.core.project_types import normalized_type_and_tags

    assert normalized_type_and_tags("cli", "foo") == ("cli", ["foo"])  # a YAML `tags: foo` is one tag
    assert retire_legacy_type("software", "null") == (None, '["legacy-type:software"]')  # JSON null is no tags


def test_create_project_retires_a_legacy_type(tmp_path):
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    try:
        pid = db.create_project("p", project_type="software", project_tags=["x"])
        row = db.conn.execute("SELECT project_type, project_tags FROM projects WHERE id = ?", (pid,)).fetchone()
    finally:
        db.close()
    assert row[0] is None and json.loads(row[1]) == ["x", "legacy-type:software"]
