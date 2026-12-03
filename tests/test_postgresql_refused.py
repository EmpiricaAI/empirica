"""PostgreSQL is refused with a plain message, not left to fail on the first write (David 2026-12-03).

A PostgreSQL store is built from the schema modules only (migrations run on SQLite), and measured on 2026-12-03 it
lacked 7 tables and 78 columns: an ordinary write would fail. Nothing uses it; a shared store also conflicts with
per-member copies. The adapter stays for a future hosted practice, which would bring the schema level first.
"""

from __future__ import annotations

import pytest

from empirica.data.session_database import SessionDatabase


def test_choosing_postgresql_fails_at_start_with_the_reason():
    with pytest.raises(ValueError, match="PostgreSQL is not maintained"):
        SessionDatabase(db_type="postgresql")


def test_postgresql_from_the_environment_is_refused_too(monkeypatch):
    monkeypatch.setenv("EMPIRICA_DB_TYPE", "postgresql")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="SQLite"):
        SessionDatabase()


def test_sqlite_is_unaffected(tmp_path):
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    db.close()
