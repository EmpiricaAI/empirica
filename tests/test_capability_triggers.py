"""Triggers delivered at the moment, not left to be noticed (capability review pass 2, David 2026-12-02).

/practice-model and /architecture-review were never loaded in 60 days although their moments came up: a trigger the model
must notice in itself rarely fires. A cross-practice --project-id and a committal decision now say so where they happen.
"""

from __future__ import annotations

import yaml

from empirica.cli import cli_core
from empirica.utils import yaml_cache

HERE, OTHER = "a0000000-0000-4000-8000-00000000000a", "b0000000-0000-4000-8000-00000000000b"


def _practice(tmp_path):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text(yaml.safe_dump({"name": "here", "project_id": HERE}))
    yaml_cache.clear_cache()
    return tmp_path


def test_a_project_id_naming_another_practice_points_at_practice_model(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(_practice(tmp_path))
    cli_core._hint_other_practice(OTHER)
    assert "/practice-model" in capsys.readouterr().err
    cli_core._hint_other_practice(HERE)
    assert capsys.readouterr().err == ""


def test_no_hint_outside_a_practice(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    cli_core._hint_other_practice(OTHER)
    assert capsys.readouterr().err == ""


def test_a_committal_decision_carries_the_architecture_review_hint():
    import inspect

    from empirica.cli.command_handlers import artifact_log_commands as alc

    assert "/architecture-review" in alc.ARCHITECTURE_REVIEW_HINT
    src = inspect.getsource(alc.handle_decision_log_command)
    assert 'reversibility == "committal"' in src and "ARCHITECTURE_REVIEW_HINT" in src


def test_the_cli_run_cleanup_loop_names_no_skill():
    from empirica.core.cockpit.canonical_loops import canonical_loop_by_name

    entry = canonical_loop_by_name("message-cleanup") or {}
    assert entry.get("body_kind") == "cli" and "body_skill" not in entry
