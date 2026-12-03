"""workspace-init writes only PROJECT_CONFIG.yaml keys some code reads (goal b51d9c5a, 2026-12-03).

It generated a 1.0-era bootstrap section (essential_docs, tech_stack, has_beads) no code reads. Code reads the
transaction turn limits (the transaction-enforcer and context-shift-tracker hooks); the project block names the repo.
"""

from __future__ import annotations

import yaml

from empirica.cli.command_handlers import workspace_init as wi


def test_the_generated_config_holds_no_section_without_a_reader(tmp_path):
    (tmp_path / "README.md").write_text("x")
    wi._generate_project_config(tmp_path, "pid-1", {"name": "acme", "path": str(tmp_path), "tech_stack": ["python"]})
    config = yaml.safe_load((tmp_path / ".empirica-project" / "PROJECT_CONFIG.yaml").read_text())
    assert set(config) == {"project", "transaction"}
    assert config["transaction"] == {
        "max_transaction_turns": 20,
        "soft_reminder_turns": 12,
        "log_artifacts_reminder_turns": 15,
    }
    assert config["project"]["name"] == "acme"
