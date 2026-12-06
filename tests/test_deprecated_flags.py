"""Deprecated flags get the same notice as deprecated commands (goal 95c3ee16).

The list in config/deprecated_commands.yaml held commands only, so aliases kept as flags (postflight-submit --changes and the
like) had no way to announce their removal. The four flags listed first were removed in 1.18.0 (goal 17a05c2f), so the
notice tests run on a stand-in entry: the machinery stays for the next flag to go.
"""

from __future__ import annotations

import pytest

from empirica.core import deprecations

_STAND_IN = [
    {
        "command": "postflight-submit",
        "flag": "--reasoning",
        "since": "1.17.18",
        "remove_in": "9.0.0",
        "replacement": "--vectors",
        "reason": "x",
    },
    {
        "command": "checkpoint-load",
        "flag": "--phase",
        "since": "1.17.18",
        "remove_in": "9.0.0",
        "replacement": None,
        "reason": "x",
    },
]


@pytest.fixture
def stand_in(monkeypatch):
    monkeypatch.setattr(deprecations, "deprecated_flags", lambda: _STAND_IN)


def test_every_flag_entry_is_complete():
    for e in deprecations.deprecated_flags():
        assert (
            e.get("command") and str(e.get("flag", "")).startswith("--") and e.get("remove_in") and e.get("reason")
        ), e


def test_a_used_flag_prints_its_notice(stand_in):
    lines = deprecations.flag_notices("postflight-submit", ["postflight-submit", "-", "--reasoning", "x"])
    assert len(lines) == 1 and "--reasoning" in lines[0] and "--vectors" in lines[0] and "9.0.0" in lines[0]


def test_the_equals_form_counts_and_other_commands_do_not(stand_in):
    assert deprecations.flag_notices("checkpoint-load", ["checkpoint-load", "--phase=PREFLIGHT"])
    assert deprecations.flag_notices("preflight-submit", ["preflight-submit", "--reasoning", "x"]) == []
    assert deprecations.flag_notices("postflight-submit", ["postflight-submit", "--vectors", "x"]) == []


def test_every_listed_flag_exists_on_its_command():
    from empirica.cli.cli_core import create_argument_parser

    parser = create_argument_parser()
    sub = next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")
    for e in [*deprecations.deprecated_flags(), *_STAND_IN]:
        options = {o for a in sub.choices[e["command"]]._actions for o in a.option_strings}
        assert e["flag"] in options, e


def test_no_deprecated_flag_outlives_its_removal_release():
    from empirica import __version__

    def release(v):
        return tuple(int(x) for x in str(v).split(".")[:3])

    overdue = [e for e in deprecations.deprecated_flags() if release(__version__) >= release(e["remove_in"])]
    assert not overdue, f"remove these flags (and their entries) in {__version__}: {overdue}"


@pytest.mark.parametrize(
    ("command", "flag"),
    [
        ("check", "--remaining-unknowns"),
        ("postflight-submit", "--changes"),
        ("checkpoint-load", "--format"),
        ("delete-artifacts", "--dry-run"),
    ],
)
def test_the_flags_removed_in_1_18_0_are_gone(command, flag):
    from empirica.cli.cli_core import create_argument_parser

    sub = next(a for a in create_argument_parser()._actions if a.__class__.__name__ == "_SubParsersAction")
    assert flag not in {o for a in sub.choices[command]._actions for o in a.option_strings}
