"""An update of Empirica's plugin keeps skills it does not ship, except an old copy of one that Cortex's own plugin now has."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from empirica.cli.command_handlers import setup_claude_code as sc


def _skill(folder: Path, name: str, text: str = "x") -> None:
    (folder / "skills" / name).mkdir(parents=True)
    (folder / "skills" / name / "SKILL.md").write_text(text)


def _update(tmp_path, *, cortex: bool, enabled) -> set[str]:
    source, local = tmp_path / "source", tmp_path / ".claude" / "plugins" / "local"
    _skill(source, "shipped", "new")
    for name in ("shipped", "cortex-mailbox-send", "my-own"):
        _skill(local / "empirica", name, "old")
    if cortex:
        _skill(local / "cortex", "cortex-mailbox-send", "current")
        _skill(local / "cortex", "shipped", "not ours to touch")
    if enabled != "no settings":
        (tmp_path / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {"cortex@local": enabled}}))
    sc._install_plugin_files(source, local / "empirica", "json")
    assert (local / "empirica" / "skills" / "shipped" / "SKILL.md").read_text() == "new"
    if cortex:
        assert (local / "cortex" / "skills" / "cortex-mailbox-send" / "SKILL.md").read_text() == "current"
    return {p.name for p in (local / "empirica" / "skills").iterdir() if p.is_dir()}


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


def test_the_second_copy_goes_and_a_persons_own_skill_stays(tmp_path):
    assert _update(tmp_path, cortex=True, enabled=True) == {"shipped", "my-own"}


@pytest.mark.parametrize(
    ("cortex", "enabled"), [(False, True), (True, False), (True, "no settings"), (False, "no settings")]
)
def test_the_only_working_copy_is_kept(tmp_path, cortex, enabled):
    assert _update(tmp_path, cortex=cortex, enabled=enabled) == {"shipped", "my-own", "cortex-mailbox-send"}
