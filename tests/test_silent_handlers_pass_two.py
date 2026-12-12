"""Silent-handler pass (goal 61da889f), second chunk: failures that read as confident answers now say so."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from empirica.cli.command_handlers import _workflow_shared as ws
from empirica.cli.command_handlers import blindspot_commands as bc
from empirica.core.notify.config import load_config
from empirica.core.post_test.dynamic_thresholds import compute_check_brier


def test_an_edge_count_that_failed_never_blocks_check(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE project_findings (id TEXT, session_id TEXT, transaction_id TEXT)")  # no artifact_edges
    monkeypatch.setattr(ws, "_get_db_for_session", lambda sid: SimpleNamespace(conn=conn, close=lambda: None))
    monkeypatch.setattr(ws, "_retro_count_artifacts", lambda *a, **k: {"findings": 3})
    unmeasured: list[str] = []
    assert ws._retro_count_edges(conn.cursor(), "S", None, unmeasured) == 0 and "project_findings" in unmeasured
    assert ws._weave_enforcement_block("S", None) is None


def test_a_skipped_check_is_not_graded_as_a_pass():
    results = [
        {"check_id": "a", "predicted_pass": 0.1, "passed": True, "skipped": True},
        {"check_id": "b", "predicted_pass": 0.9, "passed": True},
    ]
    out = compute_check_brier(results)
    assert out is not None and [c["check_id"] for c in out["per_check"]] == ["b"]


def test_a_notify_yaml_that_cannot_be_read_says_so(tmp_path):
    bad = tmp_path / "notify.yaml"
    bad.write_text("default_backend: [ntfy\n")
    cfg = load_config(bad)
    assert cfg.default_backend == "stdout" and cfg.load_error and "could not be read" in cfg.load_error
    good = tmp_path / "ok.yaml"
    good.write_text("default_backend: ntfy\n")
    assert load_config(good).load_error is None


def test_a_blindspot_scan_that_could_not_run_gives_no_verdict(monkeypatch, capsys):
    class _DB:
        goals = SimpleNamespace(get_goal_tree=lambda sid: (_ for _ in ()).throw(RuntimeError("db gone")))
        conn = None

        def close(self):
            pass

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", _DB)
    monkeypatch.setattr(bc, "_read_broken_premises", lambda db: [])
    bc.handle_blindspot_scan_command(SimpleNamespace(session_id="S", include_planned=False, output="human"))
    out = capsys.readouterr().out
    assert "could not run" in out and "no intent gaps" not in out


def test_unreadable_subagent_transcripts_are_said_not_read_as_off(monkeypatch):
    from empirica.cli.command_handlers import _workflow_postflight as wp

    def broken():
        raise RuntimeError("store unavailable")

    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", broken)
    assert wp._subagent_transcripts("S") == ("unreadable", [])
    result: dict = {}
    wp._attach_subagent_transcripts(result, "S", "json")
    assert result["subagent_transcripts"] == "unreadable"


def test_a_table_without_source_refs_is_skipped_quietly(caplog):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE project_findings (id TEXT, session_id TEXT, transaction_id TEXT, source_refs TEXT)")
    conn.execute("CREATE TABLE project_unknowns (id TEXT, session_id TEXT, transaction_id TEXT)")
    unmeasured: list[str] = []
    with caplog.at_level("WARNING"):
        ws._retro_count_sources(conn.cursor(), "S", None, unmeasured)
    assert unmeasured == [] and "unmeasured" not in caplog.text


def test_the_weave_verdict_is_not_drawn_from_an_unmeasured_edge_count():
    conn = sqlite3.connect(":memory:")  # no artifact_edges: every edge count fails
    conn.execute("CREATE TABLE project_findings (id TEXT, session_id TEXT, transaction_id TEXT)")
    retro: dict = {}
    ws._add_edge_density(retro, conn.cursor(), "S", None, 3)
    assert retro["edges_with_artifacts"] is None and "edge_density_note" not in retro
    ws._maybe_add_weave_gate(conn.cursor(), "S", None, retro, 3)
    assert "weave_gate" not in retro
