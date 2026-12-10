"""Confidently wrong names (cortex prop_ecolrkzc, 2026-12-10): an unknown verb or flag answers with the nearest valid
names instead of the whole list (230 verbs) or nothing."""

from __future__ import annotations

import pytest

from empirica.cli import cli_core


def _run(argv, capsys):
    with pytest.raises(SystemExit) as e:
        cli_core.main(argv)
    return e.value.code, capsys.readouterr().err


def test_an_unknown_verb_names_the_nearest(capsys):
    code, err = _run(["goals-lsit"], capsys)
    assert code == 2 and "goals-list" in err and "did you mean" in err.lower()
    assert "sessions-list, session-list" not in err  # not the 230-verb dump


def test_a_verb_with_nothing_near_says_where_to_look(capsys):
    code, err = _run(["zzzzqqqq"], capsys)
    assert code == 2 and "empirica --help" in err


def test_an_unknown_flag_names_the_nearest_flag_of_that_verb(capsys):
    code, err = _run(["goals-list", "--stauts", "x"], capsys)
    assert code == 2 and "--status" in err and "did you mean" in err.lower()


def test_the_tool_failure_hook_nudges_a_read_of_the_names_only_for_name_errors():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/tool-failure.py"
    spec = importlib.util.spec_from_file_location("tool_failure_hook", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for err in ("Error: in prepare, no such column: is_archived", "empirica: error: unrecognized arguments: --stauts",
                "argument <command>: invalid choice: 'goals-lsit'"):  # fmt: skip
        assert "--help" in mod._name_error_nudge(err)
    for err in ("Permission denied", "No such file or directory: /tmp/x", "timed out after 120 seconds"):
        assert mod._name_error_nudge(err) is None


def test_a_jq_failure_on_a_pipe_that_merged_stderr_says_to_drop_it():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/tool-failure.py"
    spec = importlib.util.spec_from_file_location("tool_failure_hook_jq", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    merged = {"command": "empirica goals-create --objective x --output json 2>&1 | jq -r .goal_id"}
    alone = {"command": "empirica goals-create --objective x --output json 2>/dev/null | jq -r .goal_id"}
    err = "jq: parse error: Invalid numeric literal at line 1, column 5"
    assert "2>&1" in mod._merged_stderr_nudge(merged, err)
    assert mod._merged_stderr_nudge(alone, err) is None  # stdout alone: a real non-JSON stdout, not this
    assert mod._merged_stderr_nudge(merged, "Permission denied") is None


def test_the_hook_nudges_hold_their_near_misses():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/tool-failure.py"
    spec = importlib.util.spec_from_file_location("tool_failure_hook_near", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    parse = "jq: parse error: Invalid numeric literal at line 1, column 5"
    earlier = {"command": "make lint > out.log 2>&1; empirica goals-list --output json | jq .x"}
    assert mod._merged_stderr_nudge(earlier, parse) is None  # the 2>&1 belongs to the earlier command
    merged = {"command": "empirica goals-list --output json 2>&1 | jq .x"}
    assert (
        mod._merged_stderr_nudge(merged, "jq: error: syntax error, unexpected INVALID_CHARACTER") is None
    )  # a filter error
    pytest_run = {"command": "python -m pytest tests/test_x.py -q"}
    assert mod._name_error_nudge("E   AssertionError: no such column: x", pytest_run) is None  # a test's own output


def test_a_nested_verb_gets_its_own_flags_suggested(capsys):
    code, err = _run(["mailbox", "reply", "--parent-id", "p", "--comit-sha", "abc"], capsys)
    assert code == 2 and "--commit-sha" in err


def test_a_removed_flag_names_its_replacement(capsys):
    code, err = _run(["postflight-submit", "--changes", "x"], capsys)
    assert code == 2 and "--changes was removed in 1.18.0" in err and "postflight-submit --reasoning" in err


def test_jq_1_6_parse_errors_without_the_prefix_are_read_too():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/tool-failure.py"
    spec = importlib.util.spec_from_file_location("tool_failure_hook_jq16", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    merged = {"command": "empirica goals-list --output json 2>&1 | jq .x"}
    assert mod._merged_stderr_nudge(merged, "parse error: Invalid numeric literal at line 1, column 5")
