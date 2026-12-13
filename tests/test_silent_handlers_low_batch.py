"""Silent-handler pass (goal 61da889f), the low-severity batch."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from empirica.cli.command_handlers import _workflow_postflight as wp
from empirica.core.cockpit import liveness


def test_a_process_owned_by_another_user_is_alive(monkeypatch):
    def kill(pid, sig):
        raise PermissionError("not yours")

    monkeypatch.setattr(liveness.os, "kill", kill)
    assert liveness._process_alive(12345) is True


def test_a_gone_process_is_dead(monkeypatch):
    def kill(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(liveness.os, "kill", kill)
    assert liveness._process_alive(12345) is False


def test_edges_are_read_for_more_artifacts_than_one_sql_statement_can_bind():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE artifact_edges (from_id TEXT, to_id TEXT, relation TEXT)")
    ids = [f"a{i}" for i in range(40000)]
    conn.executemany("INSERT INTO artifact_edges VALUES (?, ?, 'evidence')", [(i, "t" + i) for i in ids[::1000]])
    edges, targets = wp._cortex_graph_edges(SimpleNamespace(conn=conn), set(ids))
    assert len(edges) == 40 and len(targets) == 40


def test_a_store_without_artifact_edges_sends_none_quietly(caplog):
    conn = sqlite3.connect(":memory:")
    with caplog.at_level("WARNING"):
        assert wp._cortex_graph_edges(SimpleNamespace(conn=conn), {"a"}) == ([], set())
    assert "not sent" not in caplog.text


def test_a_failed_local_lookup_withholds_the_edges():
    class _Conn:
        def execute(self, *a):
            raise sqlite3.OperationalError("disk I/O error")

    assert wp._cortex_local_source_ids(SimpleNamespace(conn=_Conn()), ["a", "b"]) == {"a", "b"}


def test_the_local_lookup_reads_past_the_variable_limit():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE goals (id TEXT, visibility TEXT)")
    ids = [f"g{i}" for i in range(40000)]
    conn.executemany("INSERT INTO goals VALUES (?, 'local')", [(i,) for i in ids[::4000]])
    assert len(wp._cortex_local_source_ids(SimpleNamespace(conn=conn), ids)) == 10
