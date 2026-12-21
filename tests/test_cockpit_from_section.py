"""A cockpit config from the protocol's closed `cockpit` section (goal e34afe62; mapping agreed with mesh-support 2026-12-21).

The section requests a layout and carries no command: every refusal below is a way a command could try to ride in it."""

from __future__ import annotations

import pytest

from empirica.core.cockpit.launcher import from_section as fs
from empirica.core.cockpit.launcher.config import validate_config

PRACTICES = [
    {"name": "empirica", "path": "/home/x/empirica", "harness": "claude-code"},
    {"name": "docs", "path": "/home/x/docs", "harness": "ecodex"},
    {"name": "desk", "path": "/home/x/desk", "harness": "none"},
]


def _have(*present):
    return lambda program: program in present


def _build(section, practices=PRACTICES, have=("term-browser", "artifact-view")):
    return fs.build_config(section, practices, have=_have(*have))


def test_each_tab_becomes_a_window_in_the_profile_order():
    config, notes = _build(
        {
            "tabs": ["settings", "practices", "sites", "monitor", "artifacts"],
            "sites": [{"url": "https://app.getempirica.com", "name": "Team app"}],
        }
    )
    assert [g.name for g in config.groups] == ["settings", "practices", "sites", "monitor", "artifacts"]
    assert notes == [] and validate_config(config) == ([], validate_config(config)[1])


def test_practices_default_to_every_provisioned_practice_with_a_pane():
    config, _ = _build({"tabs": ["practices"]})
    assert [(p.name, p.launch) for p in config.projects] == [
        ("empirica", "claude"),
        ("docs", "ecodex"),
    ]  # harness none: no pane


def test_listed_practices_use_their_own_launch_word_and_only_that_word():
    config, _ = _build(
        {
            "tabs": ["practices"],
            "practices": [{"practice": "docs", "launch": "codex"}, {"practice": "empirica", "launch": "claude"}],
        }
    )
    assert [(p.name, p.launch) for p in config.projects] == [("docs", "codex"), ("empirica", "claude")]


@pytest.mark.parametrize(
    "launch",
    ["claude --dangerously-skip-permissions", "claude --continue", "bash", "claude; rm -rf ~", "", None, "Claude"],
)
def test_a_launch_outside_the_three_words_is_refused(launch):
    with pytest.raises(fs.SectionError, match="launch"):
        _build({"tabs": ["practices"], "practices": [{"practice": "docs", "launch": launch}]})


@pytest.mark.parametrize("name", ["../x", "a b", "A", "x;y", "", "-x", "a" * 70])
def test_a_practice_name_that_is_not_a_slug_is_refused(name):
    with pytest.raises(fs.SectionError, match="practice name"):
        _build({"tabs": ["practices"], "practices": [{"practice": name, "launch": "claude"}]})


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://a.example/x y",
        "https://a.example/$(id)",
        "https://a.example/`id`",
        "https://a.example/\nx",
        "https://a.example/'x",
        "ftp://a.example",
        "https://" + "a" * 2100,
    ],
)
def test_a_site_that_is_not_one_plain_https_token_is_refused(url):
    with pytest.raises(fs.SectionError, match="https"):
        _build({"tabs": ["sites"], "sites": [{"url": url, "name": "x"}]})


def test_a_site_pane_runs_term_browser_with_the_url_quoted_and_the_name_as_label():
    config, _ = _build({"tabs": ["sites"], "sites": [{"url": "https://a.example/p?x=1", "name": "Team app"}]})
    pane = config.groups[0].panes[0]
    assert pane.inline_command == "term-browser 'https://a.example/p?x=1'" and pane.label == "Team app"  # quoted for sh
    plain, _ = _build({"tabs": ["sites"], "sites": [{"url": "https://a.example", "name": "x"}]})
    assert plain.groups[0].panes[0].inline_command == "term-browser https://a.example"


def test_a_missing_tool_leaves_its_tab_out_and_says_so():
    config, notes = _build(
        {"tabs": ["practices", "sites", "artifacts"], "sites": [{"url": "https://a.example", "name": "x"}]}, have=()
    )
    assert [g.name for g in config.groups] == ["practices"]
    assert any("term-browser" in n for n in notes) and any("artifact-view" in n for n in notes)


def test_no_tabs_or_nothing_left_keeps_the_automatic_layout():
    assert _build({})[0] is None and _build({"tabs": []})[0] is None
    config, notes = _build({"tabs": ["sites"], "sites": [{"url": "https://a.example", "name": "x"}]}, have=())
    assert config is None and any("automatic layout" in n for n in notes)


def test_an_unknown_tab_is_refused_and_a_repeated_tab_counts_once():
    with pytest.raises(fs.SectionError, match="unknown tab"):
        _build({"tabs": ["practices", "terminal"]})
    config, _ = _build({"tabs": ["monitor", "monitor", "settings"]})
    assert [g.name for g in config.groups] == ["monitor", "settings"]


def test_a_listed_practice_that_was_not_provisioned_is_left_out_with_a_note():
    config, notes = _build(
        {
            "tabs": ["practices"],
            "practices": [{"practice": "ghost", "launch": "claude"}, {"practice": "docs", "launch": "ecodex"}],
        }
    )
    assert [p.name for p in config.projects] == ["docs"] and any("ghost" in n for n in notes)


def test_no_command_in_the_result_comes_from_the_section_except_a_quoted_url():
    config, _ = _build(
        {
            "tabs": list(fs.TABS),
            "practices": [{"practice": "docs", "launch": "ecodex"}],
            "sites": [{"url": "https://a.example", "name": "x"}],
        }
    )
    commands = {p.inline_command for g in config.groups for p in g.panes if p.inline_command}
    assert commands == {
        "term-browser https://a.example",
        fs._MONITOR_COMMAND,
        "artifact-view",
        fs._SETTINGS_COMMAND,
    }
    assert all("dangerously" not in p.launch and "--continue" not in p.launch for p in config.projects)


# ── 1.20.2 sweep ─────────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "https://a.example/?a=1&b=2",
        "https://en.wikipedia.org/wiki/Foo_(bar)",
        "https://a.example/x;y",
        "https://a.example/a|b",
        "https://a.example/a<b>c",
        "https://a.example/#section",
        "https://a.example/%20x",
        "https://a.example/ü",
    ],
)
def test_an_ordinary_url_is_accepted_and_stays_inert_in_a_shell(url):
    """The schema accepts any https URL, and a writer that refused `&` or `)` aborted a whole provisioning run over an
    ordinary link. The URL is one shlex-quoted argument: a real sh hands it to the program exactly as written."""
    import shlex
    import subprocess

    config, _ = _build({"tabs": ["sites"], "sites": [{"url": url, "name": "x"}]})
    command = config.groups[0].panes[0].inline_command
    assert command.startswith("term-browser ")
    echoed = subprocess.run(
        ["sh", "-c", command.replace("term-browser", "printf %s", 1)], capture_output=True, text=True
    )
    assert echoed.stdout == url and echoed.returncode == 0
    assert shlex.split(command) == ["term-browser", url]


@pytest.mark.parametrize("command_of", ["monitor", "settings"])
def test_the_monitor_and_settings_commands_do_not_depend_on_the_users_shell(command_of):
    """tmux runs a pane command through default-shell; fish cannot parse `while ...; done` or `${SHELL:-sh}`. Each is one
    `sh -c <script>` so any shell starts it (bar.py wraps its commands the same way, 1.17.7)."""
    import shlex

    config, _ = _build({"tabs": [command_of]})
    parts = shlex.split(config.groups[0].panes[0].inline_command)
    assert parts[:2] == ["sh", "-c"] and len(parts) == 3
    assert "empirica" in parts[2]


def test_a_site_name_cannot_be_expanded_as_a_tmux_format():
    config, _ = _build({"tabs": ["sites"], "sites": [{"url": "https://a.example", "name": "#{pane_id} #(id)"}]})
    assert config.groups[0].panes[0].label == "##{pane_id} ##(id)"  # '##' is tmux's literal '#'


def test_what_a_default_pane_cannot_carry_is_said_not_dropped_silently():
    practices = [
        {"name": "empirica", "path": "/p/e", "harness": "both", "model": "opus"},
        {"name": "docs", "path": "/p/d", "harness": "claude-code"},
    ]
    config, notes = _build({"tabs": ["practices"]}, practices)
    assert [p.launch for p in config.projects] == ["claude", "claude"]
    assert any("empirica" in n and "model" in n for n in notes)
    assert any("empirica" in n and "second pane" in n for n in notes)
    assert not any("docs" in n for n in notes)


def test_the_tool_check_is_made_when_the_config_is_built(monkeypatch):
    """The default `have` was bound at import, so nothing could stand in for PATH from outside."""
    monkeypatch.setattr(fs.shutil, "which", lambda p: "/usr/bin/" + p)
    config, notes = fs.build_config({"tabs": ["artifacts"]}, PRACTICES)
    assert [g.name for g in config.groups] == ["artifacts"] and notes == []
    monkeypatch.setattr(fs.shutil, "which", lambda p: None)
    assert fs.build_config({"tabs": ["artifacts"]}, PRACTICES)[0] is None
