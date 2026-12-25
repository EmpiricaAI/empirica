"""`sources-check` must see LOCAL file rot, not just URL rot.

The probe gated on http(s), so file-backed sources were skipped entirely: one
practice reported "all probed source links resolve" while 25 of its 50 sources
could not be served at all. A source whose file is gone is exactly as dead as a 404.
"""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers.sources_check_commands import (
    _classify_local_source,
    _looks_like_a_path,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("docs/01_START_HERE.md", True),
        ("/abs/path/file.md", True),
        ("notes.md", True),
        ("LarQL — Neural Model as Database", False),  # a title, never a file
        ("Empirica: Reliable AI Architecture", False),
        ("some sentence with. a dot", False),
    ],
)
def test_looks_like_a_path_separates_locators_from_prose(value, expected):
    assert _looks_like_a_path(value) is expected


def test_existing_file_relative_to_project_root(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("x", encoding="utf-8")
    # stored WITHOUT the docs/ prefix — resolved via _SOURCE_PATH_PREFIXES
    assert _classify_local_source("guide.md", tmp_path)[0] == "ok"
    assert _classify_local_source("docs/guide.md", tmp_path)[0] == "ok"


def test_absolute_path_that_is_gone_is_missing(tmp_path):
    category, detail = _classify_local_source(str(tmp_path / "vanished.md"), tmp_path)
    assert category == "missing"
    assert "not on disk" in detail


def test_relative_path_not_found_is_missing(tmp_path):
    category, detail = _classify_local_source("docs/never_existed.md", tmp_path)
    assert category == "missing"
    assert "tried" in detail


def test_title_in_source_url_is_not_a_locator_rather_than_missing(tmp_path):
    """These need RE-POINTING, not a file hunt — so they must not be lumped in with
    genuinely-missing files."""
    category, detail = _classify_local_source("LarQL — Neural Model as Database", tmp_path)
    assert category == "not_a_locator"
    assert "title" in detail


def test_no_project_root_still_classifies(tmp_path):
    """A relative path with no resolvable root is not a crash, and not missing either: nobody could look."""
    assert _classify_local_source("docs/x.md", None)[0] == "out_of_scope"


def test_prefixes_match_the_daemon(tmp_path):
    """These must mirror the daemon's resolution or the two disagree about whether a
    source is rotted — the exact class of divergence this work keeps hitting."""
    from empirica.api.routes.artifacts import _SOURCE_PATH_PREFIXES as daemon_prefixes
    from empirica.cli.command_handlers.sources_check_commands import _SOURCE_PATH_PREFIXES as check_prefixes

    assert set(check_prefixes) == set(daemon_prefixes)


# ── check cadence (timestamped verdicts; a check is not a review, goal 15ad49c2) ─────────────────────────────


def test_stamp_checks_writes_timestamped_verdicts(tmp_path, monkeypatch):
    """A source nobody has verified is an assertion with a date on it, not ground
    truth. Stamping is what turns sources-check into a CADENCE (decision f5c59ec8)."""
    import sqlite3

    from empirica.cli.command_handlers import sources_check_commands as sc

    db_file = tmp_path / "s.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT PRIMARY KEY, last_checked_at TEXT, check_verdict TEXT)")
    conn.executemany("INSERT INTO epistemic_sources (id) VALUES (?)", [("a",), ("b",)])
    conn.commit()
    conn.close()

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(str(db_file))

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    stamped = sc._stamp_checks({"a": "live", "b": "missing"})

    assert stamped == 2
    conn = sqlite3.connect(str(db_file))
    rows = dict(conn.execute("SELECT id, check_verdict FROM epistemic_sources").fetchall())
    times = [r[0] for r in conn.execute("SELECT last_checked_at FROM epistemic_sources").fetchall()]
    conn.close()
    assert rows == {"a": "live", "b": "missing"}
    assert all(t for t in times), "every checked source must carry a check timestamp"


def test_stamp_checks_tolerates_a_db_predating_the_columns(tmp_path, monkeypatch):
    """An older practice DB must not fail the check just because it can't record."""
    import sqlite3

    from empirica.cli.command_handlers import sources_check_commands as sc

    db_file = tmp_path / "old.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE epistemic_sources (id TEXT PRIMARY KEY)")  # no review columns
    conn.execute("INSERT INTO epistemic_sources (id) VALUES ('a')")
    conn.commit()
    conn.close()

    class _DB:
        def __init__(self):
            self.conn = sqlite3.connect(str(db_file))

        def close(self):
            self.conn.close()

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    assert sc._stamp_checks({"a": "live"}) == 0  # degrades, does not raise


def test_stamp_checks_noop_on_empty(tmp_path):
    from empirica.cli.command_handlers import sources_check_commands as sc

    assert sc._stamp_checks({}) == 0


def test_non_http_uris_are_out_of_scope_not_rotted(tmp_path):
    """mailto:/ftp:/doi: are valid locators the DISK check cannot speak to. Calling
    them missing (or unpointed) would send a gardener to fix what isn't broken."""
    from empirica.cli.command_handlers.sources_check_commands import _classify_local_source

    for uri in ("mailto:x@y.com", "ftp://host/f.txt", "doi:10.1000/182"):
        assert _classify_local_source(uri, tmp_path)[0] == "out_of_scope", uri


def test_a_windows_drive_path_is_still_treated_as_a_path(tmp_path):
    """The URI-scheme guard must not swallow "C:\\path" — a single-char scheme is a
    drive letter, not a protocol."""
    from empirica.cli.command_handlers.sources_check_commands import _is_non_local_uri

    assert _is_non_local_uri("C:\\Users\\x\\doc.md") is False
    assert _is_non_local_uri("mailto:a@b.c") is True


def test_file_uris_are_CHECKED_not_exempted(tmp_path):
    """`file://` names a local path, so the disk check has plenty to say about it.

    Treating it as `out_of_scope` alongside mailto:/doi: silently excused a whole
    class of local sources from rot-checking — the opposite of the check's purpose.
    Found during a gardening pass: a source whose target had MOVED sat unverifiable
    behind the exemption, reporting clean while pointing at nothing.
    """
    from empirica.cli.command_handlers.sources_check_commands import (
        _classify_local_source,
        _is_non_local_uri,
    )

    real = tmp_path / "doc.md"
    real.write_text("x", encoding="utf-8")

    assert _is_non_local_uri(f"file://{real}") is False, "file: must NOT be exempted"
    assert _classify_local_source(f"file://{real}", tmp_path)[0] == "ok"
    # The case the exemption was hiding: a file:// target that is gone.
    assert _classify_local_source(f"file://{tmp_path}/vanished.md", tmp_path)[0] == "missing"


def test_a_directory_referent_is_present_not_missing(tmp_path):
    """A source may legitimately point at a DIRECTORY — a repo, a docs tree, a
    practice root. Requiring a regular file reported those as rotted while they sat
    on disk, sending a gardener to repair something unbroken."""
    from empirica.cli.command_handlers.sources_check_commands import _classify_local_source

    d = tmp_path / "a-practice-root"
    d.mkdir()

    assert _classify_local_source(str(d), tmp_path)[0] == "ok"
    assert _classify_local_source(f"file://{d}", tmp_path)[0] == "ok"


def test_unknown_schemes_remain_out_of_scope(tmp_path):
    """Narrowing the exemption for `file:` must not widen it for anything else —
    `cortex://` is a real locator the disk simply cannot speak to."""
    from empirica.cli.command_handlers.sources_check_commands import _classify_local_source

    assert _classify_local_source("cortex://prop_abc123", tmp_path)[0] == "out_of_scope"
