"""The Sentinel's confidence gate for remote work, by behaviour (R5 test review, goal c8e5c548).

tests/core/post_test/test_gate_semantic.py checked only that one line of source existed. These run the function on a real
reflexes table: the gate passes when the latest PREFLIGHT or CHECK in the session reports uncertainty at or under the
remote_infra limit, and in every other case says nothing (fail closed: normal gating applies)."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

_HOOK_DIR = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
SID = "empirica-session-1"


@pytest.fixture(autouse=True)
def _no_real_home(tmp_path, monkeypatch):
    """The gate falls back to ~/.empirica/sessions.db: a test must not read this machine's."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))


@pytest.fixture
def gate():
    lib = str(_HOOK_DIR.parent / "lib")
    sys.path.insert(0, lib)
    try:
        spec = importlib.util.spec_from_file_location("sentinel_gate_remote_conf", _HOOK_DIR / "sentinel-gate.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path.remove(lib)


def _practice(tmp_path, rows):
    db_dir = tmp_path / ".empirica"
    db_dir.mkdir(exist_ok=True)
    conn = sqlite3.connect(db_dir / "sessions.db")
    conn.execute(
        "CREATE TABLE reflexes (id INTEGER PRIMARY KEY, session_id TEXT, phase TEXT, timestamp REAL, reflex_data TEXT)"
    )
    for ts, phase, vectors in rows:
        conn.execute(
            "INSERT INTO reflexes (session_id, phase, timestamp, reflex_data) VALUES (?,?,?,?)",
            (SID, phase, ts, json.dumps({"vectors": vectors})),
        )
    conn.commit()
    conn.close()
    return tmp_path


def _wire(gate, monkeypatch, practice):
    monkeypatch.setattr(gate, "_resolve_empirica_session_id", lambda _sid: SID)
    monkeypatch.setattr(gate, "get_active_project_path", lambda _sid: str(practice))


def _limit(gate) -> float:
    return gate._CONFIDENCE_GATE_THRESHOLDS["remote_infra"]["uncertainty_max"]


def test_low_uncertainty_passes_and_names_the_phase_it_read(gate, monkeypatch, tmp_path):
    _wire(gate, monkeypatch, _practice(tmp_path, [(1.0, "PREFLIGHT", {"know": 0.2, "uncertainty": 0.2})]))
    verdict = gate._confidence_gate_remote("claude-1")
    assert (
        verdict == f"unc=0.20<={_limit(gate)}, from PREFLIGHT"
    )  # know is not evaluated (uncertainty only, 2026-04-07)


def test_uncertainty_above_the_limit_says_nothing(gate, monkeypatch, tmp_path):
    _wire(gate, monkeypatch, _practice(tmp_path, [(1.0, "CHECK", {"know": 0.99, "uncertainty": _limit(gate) + 0.01})]))
    assert gate._confidence_gate_remote("claude-1") == ""  # high know does not rescue it


def test_the_limit_itself_passes(gate, monkeypatch, tmp_path):
    _wire(gate, monkeypatch, _practice(tmp_path, [(1.0, "CHECK", {"uncertainty": _limit(gate)})]))
    assert gate._confidence_gate_remote("claude-1").startswith("unc=")


def test_the_latest_assessment_wins_in_either_direction(gate, monkeypatch, tmp_path):
    _wire(
        gate,
        monkeypatch,
        _practice(tmp_path, [(1.0, "PREFLIGHT", {"uncertainty": 0.1}), (2.0, "CHECK", {"uncertainty": 0.6})]),
    )
    assert gate._confidence_gate_remote("claude-1") == ""  # confident then, unsure now
    other = tmp_path / "other"
    other.mkdir()
    _wire(
        gate,
        monkeypatch,
        _practice(other, [(1.0, "PREFLIGHT", {"uncertainty": 0.6}), (2.0, "CHECK", {"uncertainty": 0.1})]),
    )
    assert gate._confidence_gate_remote("claude-1").endswith("from CHECK")


def test_a_postflight_is_not_an_assessment_for_this_gate(gate, monkeypatch, tmp_path):
    _wire(
        gate,
        monkeypatch,
        _practice(tmp_path, [(1.0, "PREFLIGHT", {"uncertainty": 0.6}), (2.0, "POSTFLIGHT", {"uncertainty": 0.05})]),
    )
    assert gate._confidence_gate_remote("claude-1") == ""


def test_an_uncertainty_of_exactly_zero_is_a_reading_not_a_missing_value(gate, monkeypatch, tmp_path):
    """`float(u) if u else 1.0` read 0.0 as missing, so the most certain assessment possible failed the gate."""
    _wire(gate, monkeypatch, _practice(tmp_path, [(1.0, "PREFLIGHT", {"uncertainty": 0.0})]))
    assert gate._confidence_gate_remote("claude-1").startswith("unc=0.00")


@pytest.mark.parametrize("vectors", [{}, {"know": 0.9}, {"uncertainty": None}])
def test_a_missing_uncertainty_fails_closed(gate, monkeypatch, tmp_path, vectors):
    _wire(gate, monkeypatch, _practice(tmp_path, [(1.0, "PREFLIGHT", vectors)]))
    assert gate._confidence_gate_remote("claude-1") == ""


def test_nothing_readable_fails_closed(gate, monkeypatch, tmp_path):
    monkeypatch.setattr(gate, "_resolve_empirica_session_id", lambda _sid: None)
    assert gate._confidence_gate_remote("claude-1") == ""  # no session
    monkeypatch.setattr(gate, "_resolve_empirica_session_id", lambda _sid: SID)
    monkeypatch.setattr(gate, "get_active_project_path", lambda _sid: None)
    assert gate._confidence_gate_remote("claude-1") == ""  # no practice
    _wire(gate, monkeypatch, _practice(tmp_path, []))
    assert gate._confidence_gate_remote("claude-1") == ""  # no assessment yet
    monkeypatch.setattr(gate, "get_active_project_path", lambda _sid: str(tmp_path / "missing"))
    assert gate._confidence_gate_remote("claude-1") == ""  # no database
