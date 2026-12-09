"""The JSON reflex-log checkpoints are retired (goal 51fbf923, David 2026-12-09): no UI read them, the exporter had no
callers, and each checkpoint already lives in git notes and the reflexes table. The fallback lookup reads the table."""

from __future__ import annotations

import importlib

from empirica.core.canonical.git_enhanced_reflex_logger import GitEnhancedReflexLogger


def test_a_checkpoint_writes_no_json_and_the_fallback_reads_the_database(tmp_path):
    logs = tmp_path / ".empirica_reflex_logs"
    logger = GitEnhancedReflexLogger(session_id="retired-json-session", enable_git_notes=False, base_log_dir=str(logs))
    logger.add_checkpoint("PREFLIGHT", 1, {"know": 0.7, "do": 0.8})
    assert not logs.exists()  # nothing written to the folder, not even the folder
    found = logger.get_last_checkpoint(phase="PREFLIGHT")
    assert found and found["phase"] == "PREFLIGHT" and found["vectors"]["know"] == 0.7
    assert logger.get_last_checkpoint(phase="POSTFLIGHT") is None


def test_the_dead_exporter_is_gone():
    formatters = importlib.import_module("empirica.data.formatters")
    assert not hasattr(formatters, "export_to_reflex_logs")
