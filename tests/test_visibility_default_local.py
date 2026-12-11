"""Migration 085: the visibility column defaults to 'local', so an insert that omits it does not reach Cortex, and a row
written before the column existed keeps reading 'shared' (cortex, prop_4s5iem4q2ngrhjszyjd5uw64da)."""

from __future__ import annotations

import sqlite3

from empirica.data.migrations.migrations import migration_085_visibility_default_local as m085


def _db(tmp_path):
    conn = sqlite3.connect(tmp_path / "s.db")
    conn.execute("CREATE TABLE decisions (id TEXT PRIMARY KEY, choice TEXT)")
    conn.execute("INSERT INTO decisions VALUES ('old', 'written before the column existed')")
    conn.execute("ALTER TABLE decisions ADD COLUMN visibility TEXT DEFAULT 'shared'")  # migration 039's form
    conn.execute("CREATE INDEX idx_decisions_visibility ON decisions(visibility)")
    conn.execute("INSERT INTO decisions VALUES ('local', 'c', 'local')")
    conn.commit()
    return conn


def _vis(conn, row_id):
    return conn.execute("SELECT visibility FROM decisions NOT INDEXED WHERE id = ?", (row_id,)).fetchone()[0]


def test_an_insert_that_omits_the_column_reads_local(tmp_path):
    conn = _db(tmp_path)
    m085(conn.cursor())
    conn.commit()
    conn.execute("INSERT INTO decisions (id, choice) VALUES ('new', 'c')")
    assert _vis(conn, "new") == "local"


def test_a_row_from_before_the_column_keeps_shared(tmp_path):
    conn = _db(tmp_path)
    m085(conn.cursor())
    conn.commit()
    fresh = sqlite3.connect(tmp_path / "s.db")
    assert _vis(fresh, "old") == "shared" and _vis(fresh, "local") == "local"
    assert fresh.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_without_storing_the_value_the_old_row_would_flip(tmp_path):
    """The hazard the in-place rewrite guards against: the old row reads the schema's default."""
    conn = _db(tmp_path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'decisions'").fetchone()[0]
    version = conn.execute("PRAGMA schema_version").fetchone()[0]
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute("UPDATE sqlite_master SET sql = ? WHERE name = 'decisions'", (sql.replace("'shared'", "'local'"),))
    conn.execute(f"PRAGMA schema_version = {version + 1}")
    conn.execute("PRAGMA writable_schema = OFF")
    conn.commit()
    assert _vis(sqlite3.connect(tmp_path / "s.db"), "old") == "local"


def test_it_is_idempotent(tmp_path):
    conn = _db(tmp_path)
    m085(conn.cursor())
    conn.commit()
    version = conn.execute("PRAGMA schema_version").fetchone()[0]
    m085(conn.cursor())
    conn.commit()
    assert conn.execute("PRAGMA schema_version").fetchone()[0] == version
