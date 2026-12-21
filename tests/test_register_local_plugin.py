"""One registration for every plugin in the local directory marketplace (agreed with cortex 2026-12-21): core's
setup-claude-code and Cortex's `skill-fetch --cortex` installer both call register_local_plugin, so there is one copy.

A plugin is loaded through a marketplace: its entry in ~/.claude/plugins/local/.claude-plugin/marketplace.json, its
row in installed_plugins.json, the 'local' marketplace in known_marketplaces.json, and enabledPlugins in
settings.json. A sibling's entry is never touched, and a person's disable sticks: enabling happens on first install only."""

from __future__ import annotations

import json

from empirica.cli.command_handlers.setup_claude_code import register_local_plugin


def _read(path):
    return json.loads(path.read_text())


def test_a_second_plugin_registers_beside_empirica_and_is_enabled_once(tmp_path):
    claude = tmp_path / ".claude"
    folder = claude / "plugins" / "local" / "cortex"
    folder.mkdir(parents=True)
    register_local_plugin("empirica", "1.20.0", claude / "plugins" / "local" / "empirica", claude_dir=claude)
    out = register_local_plugin("cortex", "3.1.0", folder, description="Cortex skills and monitors", claude_dir=claude)

    market = _read(claude / "plugins" / "local" / ".claude-plugin" / "marketplace.json")
    assert {p["name"]: p["version"] for p in market["plugins"]} == {"empirica": "1.20.0", "cortex": "3.1.0"}
    assert next(p for p in market["plugins"] if p["name"] == "cortex")["source"] == "./cortex"
    installed = _read(claude / "plugins" / "installed_plugins.json")["plugins"]
    assert (
        installed["cortex@local"][0]["installPath"] == str(folder)
        and installed["cortex@local"][0]["version"] == "3.1.0"
    )
    assert "empirica@local" in installed
    assert _read(claude / "plugins" / "known_marketplaces.json")["local"]["source"]["source"] == "directory"
    assert _read(claude / "settings.json")["enabledPlugins"]["cortex@local"] is True
    assert out["plugin_key"] == "cortex@local" and out["enabled"] is True


def test_a_disable_sticks_and_an_update_only_moves_the_version(tmp_path):
    claude = tmp_path / ".claude"
    folder = claude / "plugins" / "local" / "cortex"
    folder.mkdir(parents=True)
    register_local_plugin("cortex", "3.1.0", folder, claude_dir=claude)
    settings = _read(claude / "settings.json")
    settings["enabledPlugins"]["cortex@local"] = False  # the person turned it off
    settings["other"] = 1
    (claude / "settings.json").write_text(json.dumps(settings))

    out = register_local_plugin("cortex", "3.2.0", folder, claude_dir=claude)
    assert _read(claude / "settings.json")["enabledPlugins"]["cortex@local"] is False
    assert _read(claude / "settings.json")["other"] == 1
    market = _read(claude / "plugins" / "local" / ".claude-plugin" / "marketplace.json")
    assert [p["version"] for p in market["plugins"] if p["name"] == "cortex"] == ["3.2.0"]
    assert out["enabled"] is False


def test_a_name_that_is_not_a_plain_slug_is_refused(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        register_local_plugin("../evil", "1.0.0", tmp_path, claude_dir=tmp_path / ".claude")
