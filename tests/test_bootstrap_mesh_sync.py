"""Tests for the mesh-agreements sync (trigger #1 of the MESH_SHARING_AGREEMENTS.md sync contract).

``empirica.core.mesh_sharing.sync_agreements_now`` refreshes the local entity_registry mirror as a non-fatal step. It ran
on every project-bootstrap until 1.20; the listener's heartbeat now runs it, rate-limited (goal f586c30f).

Coverage:
1. Sync runs when cortex creds are present; uses returned SyncResult.
2. Sync silently skips when cortex creds are missing (e.g. offline-first
   install).
3. Sync logs a debug message on cortex transport error without raising.
4. Sync logs a debug message on any unexpected exception without raising.
"""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _sync_marker_in_tmp(tmp_path, monkeypatch):
    """The sync records its outcome beside a box-wide marker: keep it under tmp_path, never the real ~/.empirica."""
    from empirica.core import mesh_sharing

    monkeypatch.setattr(mesh_sharing, "SYNC_MARKER", tmp_path / "mesh_sharing_sync.last")
    return tmp_path / "mesh_sharing_sync.status.json"


def test_sync_runs_when_creds_present(caplog):
    """Happy path: creds resolve → WorkspaceDBRepository.open is called,
    sync_from_cortex result logged at INFO."""
    from empirica.core.mesh_sharing import sync_agreements_now as _sync_mesh_sharing_agreements

    mock_result = MagicMock()
    mock_result.error = None
    mock_result.added = 2
    mock_result.updated = 1
    mock_result.marked_revoked = 0

    fake_repo = MagicMock()
    fake_repo.__enter__ = MagicMock(return_value=fake_repo)
    fake_repo.__exit__ = MagicMock(return_value=False)

    with (
        patch(
            "empirica.config.credentials_loader.get_credentials_loader",
        ) as cred_loader,
        patch(
            "empirica.data.repositories.workspace_db.WorkspaceDBRepository.open",
            return_value=fake_repo,
        ),
        patch(
            "empirica.core.mesh_sharing.sync_from_cortex",
            return_value=mock_result,
        ) as mock_sync,
        caplog.at_level(logging.INFO, logger="empirica.core.mesh_sharing"),
    ):
        # An OAuth sign-in, the only Cortex credential core carries (goal 739e47b2). Modelled explicitly: a bare
        # MagicMock would hand back a truthy mock from every method, not a seat.
        cred_loader.return_value.get_cortex_config.return_value = {"url": "https://example.com", "api_key": None}
        cred_loader.return_value.get_cortex_oauth.return_value = {"refresh_owner": "daemon"}
        cred_loader.return_value.cortex_access_token.return_value = "oauth_test_token"
        _sync_mesh_sharing_agreements()

    mock_sync.assert_called_once()
    # Repo + url + credential passed through
    args, _kwargs = mock_sync.call_args
    assert args[0] is fake_repo
    assert args[1] == "https://example.com"
    assert args[2] == "oauth_test_token"
    # Result counts logged
    assert any("2 added" in r.message and "1 updated" in r.message for r in caplog.records)


def test_sync_skips_when_creds_missing(caplog, _sync_marker_in_tmp):
    """No cortex url/key in config → skip with debug log, no exception."""
    from empirica.core.mesh_sharing import sync_agreements_now as _sync_mesh_sharing_agreements

    with (
        patch(
            "empirica.config.credentials_loader.get_credentials_loader",
        ) as cred_loader,
        patch("empirica.core.mesh_sharing.sync_from_cortex") as mock_sync,
        caplog.at_level(logging.DEBUG, logger="empirica.core.mesh_sharing"),
    ):
        cred_loader.return_value.get_cortex_config.return_value = {}
        cred_loader.return_value.get_cortex_oauth.return_value = {}
        cred_loader.return_value.cortex_access_token.return_value = None
        _sync_mesh_sharing_agreements()

    mock_sync.assert_not_called()
    # Asserts that a REASON was logged, not its exact wording — the previous
    # version pinned the string "creds missing" and broke on a message that says
    # the same thing better.
    assert any("skipped" in r.message for r in caplog.records)
    import json

    status = json.loads(_sync_marker_in_tmp.read_text())
    assert status["ok"] is False and status["reason"].startswith("skipped"), "a skip is visible outside the debug log"


def test_sync_runs_for_an_oauth_only_seat(caplog):
    """The capability this gate used to deny.

    A seat authenticated by `empirica auth login` has no api_key at all. The old
    gate read `url and api_key` and skipped the sync entirely, at debug level —
    so the mirror silently never refreshed and nothing said why. The fetcher
    already sends `Authorization: Bearer {...}`, so the token is a drop-in.
    """
    from empirica.core.mesh_sharing import sync_agreements_now as _sync_mesh_sharing_agreements

    mock_result = MagicMock()
    mock_result.error = None
    mock_result.added = mock_result.updated = mock_result.marked_revoked = 0

    fake_repo = MagicMock()
    fake_repo.__enter__ = MagicMock(return_value=fake_repo)
    fake_repo.__exit__ = MagicMock(return_value=False)

    with (
        patch("empirica.config.credentials_loader.get_credentials_loader") as cred_loader,
        patch(
            "empirica.data.repositories.workspace_db.WorkspaceDBRepository.open",
            return_value=fake_repo,
        ),
        patch("empirica.core.mesh_sharing.sync_from_cortex", return_value=mock_result) as mock_sync,
        caplog.at_level(logging.DEBUG, logger="empirica.core.mesh_sharing"),
    ):
        cred_loader.return_value.get_cortex_config.return_value = {"url": "https://example.com"}
        cred_loader.return_value.get_cortex_oauth.return_value = {"refresh_owner": "cli"}
        cred_loader.return_value.cortex_access_token.return_value = "oauth_access_token"
        _sync_mesh_sharing_agreements()

    mock_sync.assert_called_once()
    args, _ = mock_sync.call_args
    assert args[1] == "https://example.com"
    assert args[2] == "oauth_access_token", "the OAuth token must reach the fetcher, not an absent api_key"


def test_sync_transport_error_is_non_fatal(caplog):
    """sync_from_cortex returns SyncResult(error='...') → debug log, no
    exception."""
    from empirica.core.mesh_sharing import sync_agreements_now as _sync_mesh_sharing_agreements

    mock_result = MagicMock()
    mock_result.error = "fetch failed: HTTP 503"
    mock_result.added = 0
    mock_result.updated = 0
    mock_result.marked_revoked = 0

    fake_repo = MagicMock()
    fake_repo.__enter__ = MagicMock(return_value=fake_repo)
    fake_repo.__exit__ = MagicMock(return_value=False)

    with (
        patch(
            "empirica.config.credentials_loader.get_credentials_loader",
        ) as cred_loader,
        patch(
            "empirica.data.repositories.workspace_db.WorkspaceDBRepository.open",
            return_value=fake_repo,
        ),
        patch(
            "empirica.core.mesh_sharing.sync_from_cortex",
            return_value=mock_result,
        ),
        caplog.at_level(logging.DEBUG, logger="empirica.core.mesh_sharing"),
    ):
        cred_loader.return_value.get_cortex_config.return_value = {
            "url": "https://example.com",
            "api_key": "ctx_key",
        }
        _sync_mesh_sharing_agreements()  # must not raise

    assert any("HTTP 503" in r.message for r in caplog.records)


def test_sync_unexpected_exception_is_swallowed(caplog):
    """If any underlying call throws (DB locked, import error, etc.),
    bootstrap continues — _sync swallows + debug logs."""
    from empirica.core.mesh_sharing import sync_agreements_now as _sync_mesh_sharing_agreements

    with (
        patch(
            "empirica.config.credentials_loader.get_credentials_loader",
            side_effect=RuntimeError("simulated import error"),
        ),
        caplog.at_level(logging.DEBUG, logger="empirica.core.mesh_sharing"),
    ):
        _sync_mesh_sharing_agreements()  # must not raise

    assert any("skipped" in r.message and "simulated" in r.message for r in caplog.records)


def test_the_sync_writes_in_one_transaction_and_rolls_back_on_error(tmp_path):
    """23 upserts made 27 commits a run; inside deferred_commits they make one, and a failure leaves nothing half-written."""
    import sqlite3

    from empirica.data.repositories.base import BaseRepository

    conn = sqlite3.connect(tmp_path / "w.db")
    conn.execute("CREATE TABLE t (x)")
    repo = BaseRepository(conn)
    commits = []
    conn.set_trace_callback(lambda sql: commits.append(sql) if sql.strip().upper() == "COMMIT" else None)
    with repo.deferred_commits():
        for i in range(5):
            conn.execute("INSERT INTO t VALUES (?)", (i,))
            repo.commit()
    assert len(commits) == 1
    try:
        with repo.deferred_commits():
            conn.execute("INSERT INTO t VALUES (99)")
            repo.commit()
            raise RuntimeError("cortex row malformed")
    except RuntimeError:
        pass
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 5
    conn.execute("INSERT INTO t VALUES (7)")
    repo.commit()  # outside the block, commit() commits again
    assert len(commits) == 2


def test_the_sync_runs_at_most_once_per_interval_on_a_machine(tmp_path):
    from empirica.core.mesh_sharing import sync_agreements_if_due

    calls = []
    marker = tmp_path / "mesh_sharing_sync.last"
    assert sync_agreements_if_due(900, marker=marker, sync=lambda: calls.append(1)) is True
    # a second practice's heartbeat in the same cycle: no second call
    assert sync_agreements_if_due(900, marker=marker, sync=lambda: calls.append(1)) is False
    later = marker.stat().st_mtime + 901
    assert sync_agreements_if_due(900, marker=marker, now=later, sync=lambda: calls.append(1)) is True
    assert calls == [1, 1]


def test_project_bootstrap_no_longer_contacts_cortex_for_agreements():
    import inspect

    from empirica.cli.command_handlers import project_bootstrap

    src = inspect.getsource(project_bootstrap.handle_project_bootstrap_command)
    assert (
        "sync_agreements_if_due(" not in src and "sync_agreements_now(" not in src and "_sync_mesh_sharing" not in src
    )
