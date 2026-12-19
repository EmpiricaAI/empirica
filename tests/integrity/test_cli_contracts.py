"""
CLI Contract Tests

Validates that CLI commands producing JSON output follow consistent contracts:
- Valid JSON output
- Success responses have 'ok': true
- Error responses have 'ok': false + 'error' key
- No contradictory state (ok:true with high-severity errors)

Catches bugs like issue #60 where project-bootstrap returned ok:true
alongside an auto-captured high-severity error.
"""

import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import pytest

# ---------------------------------------------------------------------------
# Discovery: find every CLI command that declares --output with a json choice
# ---------------------------------------------------------------------------


def _discover_json_output_commands():
    """Parse CLI parser source files to find commands supporting --output json.

    Returns a sorted list of command names (e.g. ['calibration-report', ...]).
    """
    parsers_dir = Path(__file__).resolve().parents[2] / "empirica" / "cli" / "parsers"
    if not parsers_dir.is_dir():
        return []

    commands = set()

    for py_file in parsers_dir.glob("*.py"):
        content = py_file.read_text()

        # Build a mapping of parser variable names -> command names.
        # Pattern: foo_parser = subparsers.add_parser('command-name', ...)
        var_to_cmd = {}
        for m in re.finditer(
            r"(\w+_parser)\s*=\s*subparsers\.add_parser\(\s*[\"']([a-z][-a-z0-9]*)[\"']",
            content,
        ):
            var_to_cmd[m.group(1)] = m.group(2)

        # Find lines where a parser variable adds '--output' with 'json' choice.
        # Quote-agnostic + DOTALL so it survives ruff-format reflow (multi-line
        # add_argument, double-quoted strings).
        for m in re.finditer(
            r"(\w+_parser)\.add_argument\(\s*[\"']--output[\"'].*?[\"']json[\"']",
            content,
            re.DOTALL,
        ):
            var_name = m.group(1)
            if var_name in var_to_cmd:
                commands.add(var_to_cmd[var_name])

    return sorted(commands)


# Pre-compute once at import time so parametrize can use it.
ALL_JSON_COMMANDS = _discover_json_output_commands()

# Commands that can be executed with --output json without creating sessions,
# projects, or other stateful prerequisites.  They should return valid JSON
# even when there is no matching data (empty lists, etc.).
STATELESS_COMMANDS = [
    "goals-list",
    "project-list",
    "calibration-report",
    "identity-list",
    "sessions-list",
    "epistemics-list",
    "system-status",
    "project-bootstrap",
    # The list verbs agents pipe into jq most (goal 4fa7ecf8, 2026-12-10)
    "unknown-list",
    "source-list",
    "sources-map",
    "sources-check",
    "falsifier-list",
    "goals-ready",
]

# Commands whose JSON output is known to omit the 'ok' field.
# These are status/diagnostic endpoints with a different response shape.
# Listed here so Test 2 can skip them explicitly rather than fail.
KNOWN_NO_OK_FIELD = {
    "system-status",  # Returns a status snapshot (timestamp, node, config, ...)
}

# Restrict to commands that actually exist in the discovered set.
RUNNABLE_STATELESS = [cmd for cmd in STATELESS_COMMANDS if cmd in ALL_JSON_COMMANDS]


# 120 s, not 30: project-bootstrap against the checkout's real store takes ~1.1 s alone but passed 30 s under a full
# `-n auto` run, timing out the three bootstrap probes intermittently (captured 2026-11-18: subprocess.TimeoutExpired).
#: A failing stand-in for the optional beads CLI, first on the probes' PATH (see _run_empirica).
_NO_BD_DIR = str(Path(__file__).resolve().parent / "no_bd")


def _run_empirica(*args, timeout=120, practice: Path | None = None):
    """Run an empirica CLI command and return the CompletedProcess. ``practice``: run inside that throwaway practice instead
    of the checkout, for probes that fail on purpose (a failure is auto-captured as an issue into the practice's store)."""
    # These are read-only contract probes against the checkout's own store. The
    # suite pins EMPIRICA_SESSION_DB to an empty throwaway file (conftest), and
    # against that every probe here SKIPS as "no project" — eight contracts going
    # unchecked while the run stays green. Opting back in is said here, once.
    env = {k: v for k, v in os.environ.items() if k != "EMPIRICA_SESSION_DB"}
    # The suite's throwaway HOME holds no project registry either, so the
    # checkout the probes run in is declared the project. Without this, eight
    # probes skip as "no project" and the run stays green while checking nothing.
    env["EMPIRICA_CWD_RELIABLE"] = "true"
    # The optional beads CLI on this machine's PATH made goals-ready take the beads path (5 s a call) here and the no-beads
    # path in CI: a stand-in `bd` that fails puts every machine on the same path (test-suite check, goal 07a08382).
    env["PATH"] = f"{_NO_BD_DIR}{os.pathsep}{env.get('PATH', '')}"
    if practice is not None:
        env["EMPIRICA_SESSION_DB"] = str(practice / ".empirica" / "sessions" / "sessions.db")
    # A probe that runs past the timeout is aborted, not killed: with the fault handler on, SIGABRT makes it print every
    # thread's stack, so the failure says what it waited on (goal f586c30f; three blind 120 s timeouts on 2026-12-16..18).
    env["PYTHONFAULTHANDLER"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-m", "empirica.cli", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        cwd=practice,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            proc.send_signal(signal.SIGABRT)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
        pytest.fail(f"empirica {' '.join(args)} ran past {timeout} s; its stacks when aborted:\n{(err or '')[-6000:]}")
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


@pytest.fixture
def throwaway_practice(tmp_path):
    """A practice of its own for the probes that fail on purpose: each failure is auto-captured as an issue into the store of
    the practice it ran in, and against the checkout that wrote 344 'nonexistent-session-id' issues into the real one
    (goal a1c1a245)."""
    from empirica.data.session_database import SessionDatabase

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".empirica" / "sessions").mkdir(parents=True)
    SessionDatabase(db_path=str(tmp_path / ".empirica" / "sessions" / "sessions.db")).close()
    return tmp_path


#: Listed as stateless but they read a session: under the suite's made-up EMPIRICA_INSTANCE_ID there is none, so they exited 1
#: and their checks skipped everywhere (8 checks, test-suite check goal 07a08382). They are probed in a throwaway practice
#: with a session created there, by --session-id.
SESSION_BOUND = {"system-status", "epistemics-list"}


@pytest.fixture(scope="module")
def probe_session(tmp_path_factory):
    """(practice path, session id) for the session-bound probes: a throwaway practice, never the checkout's store."""
    practice = tmp_path_factory.mktemp("probe-practice")
    subprocess.run(["git", "init", "-q"], cwd=practice, check=True)
    created = _run_empirica(
        "session-create", "--ai-id", "contract-probe", "--auto-init", "--output", "json", practice=practice
    )
    session_id = json.loads(created.stdout or "{}").get("session_id")
    assert session_id, f"the probe session could not be created: {created.stdout[-300:]} {created.stderr[-300:]}"
    return practice, session_id


def _probe(command: str, probe_session) -> subprocess.CompletedProcess:
    """One stateless probe; a session-bound command runs in the probe practice with its session."""
    if command in SESSION_BOUND:
        practice, session_id = probe_session
        return _run_empirica(command, "--session-id", session_id, "--output", "json", practice=practice)
    return _run_empirica(command, "--output", "json")


@pytest.fixture(scope="module")
def cli_parser():
    """The CLI's argument parser, built once per module (building it is what a spawned process pays for on every call)."""
    from empirica.cli.cli_core import create_argument_parser

    return create_argument_parser()


def _is_registered(parser, command: str) -> bool:
    """True when `command` is a registered subcommand of the built parser."""
    import argparse

    return any(
        command in action.choices for action in parser._actions if isinstance(action, argparse._SubParsersAction)
    )


# ===================================================================
# Test 1: All JSON-output commands produce valid JSON
# ===================================================================


class TestValidJson:
    """Every command that advertises --output json must actually produce
    parseable JSON when invoked."""

    @pytest.mark.parametrize("command", ALL_JSON_COMMANDS)
    def test_command_exists(self, command, cli_parser, capsys):
        """Each JSON-output command is registered in the built parser and `--help` renders its options, in process.

        This was a subprocess per command (185 spawns, ~200s, a third of the suite's cost) asserting `returncode == 0 or command in
        output`, which passes for a command that does not exist: the error text echoes the name. Here the registration is checked
        against the parser itself, so an unregistered command fails."""
        assert _is_registered(cli_parser, command), f"Command '{command}' is not registered in the CLI"
        with pytest.raises(SystemExit) as stopped:
            cli_parser.parse_args([command, "--help"])
        assert stopped.value.code == 0
        assert "--output" in capsys.readouterr().out, f"'{command} --help' does not list --output"

    def test_the_registration_check_rejects_a_command_that_does_not_exist(self, cli_parser):
        """Negative control: the replaced assertion passed for this name."""
        assert not _is_registered(cli_parser, "definitely-not-a-command")

    def test_the_installed_entry_point_starts_and_answers_help(self):
        """The one subprocess left: `python -m empirica.cli <command> --help` imports and runs end to end."""
        result = _run_empirica(ALL_JSON_COMMANDS[0], "--help")
        assert result.returncode == 0 and "--output" in result.stdout

    @pytest.mark.parametrize("command", RUNNABLE_STATELESS)
    def test_stateless_command_returns_valid_json(self, command, probe_session):
        """Stateless commands must return valid JSON on stdout."""
        result = _probe(command, probe_session)

        stdout = result.stdout.strip()

        # Skip if no output at all (needs session state we can't provide)
        if not stdout:
            pytest.skip(f"{command} exited {result.returncode} with no stdout (likely needs session state)")

        # Non-JSON stdout fails: this contract skipped it until 2026-12-10 (goal 4fa7ecf8), so the one guard for "stdout under
        # --output json is JSON" could never fail. Tips and warnings belong on stderr.
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as e:
            pytest.fail(f"{command} --output json printed non-JSON on stdout ({e}): {stdout[:300]}")

        assert isinstance(data, (dict, list)), f"{command} JSON root must be a dict or list, got {type(data).__name__}"


# ===================================================================
# Test 2: Success responses have 'ok' field
# ===================================================================


class TestOkField:
    """Successful JSON responses should include an 'ok' field."""

    @pytest.mark.parametrize("command", RUNNABLE_STATELESS)
    def test_success_response_has_ok_field(self, command, probe_session):
        """When a stateless command succeeds (rc=0) its JSON must have 'ok'."""
        result = _probe(command, probe_session)

        if result.returncode != 0:
            pytest.skip(f"{command} exited {result.returncode} -- not a success case")

        stdout = result.stdout.strip()
        if not stdout:
            pytest.skip(f"{command} produced empty stdout")

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            pytest.skip(f"{command} did not produce valid JSON (covered by Test 1)")

        if not isinstance(data, dict):
            pytest.skip(f"{command} returned a JSON list, 'ok' field not applicable")

        if command in KNOWN_NO_OK_FIELD:
            pytest.skip(
                f"{command} is a known exception (status/diagnostic endpoint "
                f"without 'ok' field). Keys: {list(data.keys())}"
            )

        assert "ok" in data, (
            f"{command} returned a JSON dict without an 'ok' field. Top-level keys: {list(data.keys())}"
        )


# ===================================================================
# Test 3: No response has both ok:true AND high-severity error
#         (the issue #60 pattern)
# ===================================================================


class TestNoContradictoryState:
    """Catches the exact bug from issue #60: project-bootstrap returned
    ok:true alongside an auto-captured high-severity error."""

    @pytest.mark.parametrize("command", RUNNABLE_STATELESS)
    def test_ok_true_has_no_top_level_error(self, command, probe_session):
        """If ok:true, there must not be a top-level 'error' key."""
        result = _probe(command, probe_session)

        if result.returncode != 0 or not result.stdout.strip():
            pytest.skip(f"{command} did not succeed or produced no output")

        try:
            data = json.loads(result.stdout.strip())
        except json.JSONDecodeError:
            pytest.skip(f"{command} JSON parse failed (covered elsewhere)")

        if not isinstance(data, dict):
            pytest.skip("Not a dict response")

        if data.get("ok") is True:
            assert "error" not in data, (
                f"{command} returned ok:true but also has a top-level 'error' key. error value: {data.get('error')!r}"
            )

    @pytest.mark.parametrize("command", RUNNABLE_STATELESS)
    def test_ok_true_no_high_severity_auto_issues(self, command, probe_session):
        """If ok:true, the command must not have captured a high-severity issue while it ran. Issues already in the store
        (captured by other commands earlier) are not this command's contradiction: counting them made the probe fail on
        whatever this machine's practice holds (goal ea463a52)."""
        from datetime import datetime, timedelta, timezone

        started = datetime.now(timezone.utc) - timedelta(seconds=1)
        result = _probe(command, probe_session)

        if result.returncode != 0 or not result.stdout.strip():
            pytest.skip(f"{command} did not succeed or produced no output")

        try:
            data = json.loads(result.stdout.strip())
        except json.JSONDecodeError:
            pytest.skip(f"{command} JSON parse failed (covered elsewhere)")

        if not isinstance(data, dict):
            pytest.skip("Not a dict response")

        if data.get("ok") is not True:
            pytest.skip("Response is not ok:true")

        # Walk the entire response looking for auto_captured_issues at any depth.
        high_severity = _find_high_severity_issues(data, since=started)

        assert not high_severity, (
            f"{command} returned ok:true but contains high-severity auto-captured issue(s): {high_severity}"
        )


def _created_since(issue: dict, since) -> bool:
    """Was the issue created at or after ``since``? An unreadable or missing time counts as new (never hidden)."""
    from datetime import datetime, timezone

    if since is None:
        return True
    try:
        created = datetime.fromisoformat(str(issue.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        return True
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created >= since


def _find_high_severity_issues(obj, path="", since=None):
    """Recursively search for auto_captured_issues with severity 'high' (created since ``since``, when given)."""
    found = []

    if isinstance(obj, dict):
        # Direct key check
        if "auto_captured_issues" in obj:
            issues = obj["auto_captured_issues"]
            if isinstance(issues, list):
                for issue in issues:
                    if isinstance(issue, dict) and issue.get("severity") == "high" and _created_since(issue, since):
                        found.append(f"{path}.auto_captured_issues: {issue.get('message', issue)}")

        # Recurse into all values
        for key, value in obj.items():
            found.extend(_find_high_severity_issues(value, path=f"{path}.{key}", since=since))

    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_find_high_severity_issues(item, path=f"{path}[{idx}]", since=since))

    return found


# ===================================================================
# Test 4: Error responses have structured format
# ===================================================================


class TestErrorFormat:
    """When a command fails, the output should contain JSON with ok:false
    and an 'error' key carrying a human-readable message."""

    # Commands invoked with deliberately wrong arguments to provoke errors.
    # Each tuple: (command, extra_args_that_cause_failure)
    ERROR_SCENARIOS: ClassVar[list] = [
        # Non-existent session ID
        ("session-snapshot", ["nonexistent-session-id", "--output", "json"]),
        # Non-existent goal ID
        ("goals-complete", ["--goal-id", "nonexistent-goal-id", "--output", "json"]),
        # Non-existent checkpoint session
        ("checkpoint-list", ["--session-id", "nonexistent-id", "--output", "json"]),
    ]

    # Filter to only scenarios whose command actually supports --output json
    VALID_SCENARIOS: ClassVar[list] = [(cmd, args) for cmd, args in ERROR_SCENARIOS if cmd in ALL_JSON_COMMANDS]

    @pytest.mark.parametrize(
        "command,extra_args",
        VALID_SCENARIOS,
        ids=[s[0] for s in VALID_SCENARIOS],
    )
    def test_error_response_structure(self, command, extra_args, throwaway_practice):
        """Error responses should be JSON with ok:false and an 'error' key."""
        result = _run_empirica(command, *extra_args, practice=throwaway_practice)

        # Combine stdout and stderr; some commands write errors to either.
        combined = (result.stdout.strip() or "") + (result.stderr.strip() or "")

        if not combined:
            pytest.skip(f"{command} produced no output on error")

        # Try to extract JSON from the combined output.  Some commands mix
        # human text with JSON; look for the first { ... } block.
        json_data = _extract_json(combined)

        if json_data is None:
            # If the command returned non-zero but no JSON at all, that is
            # acceptable for some commands (e.g. argparse errors).  Only fail
            # if the command claims to support --output json AND exited non-zero
            # with non-JSON output.
            if result.returncode != 0:
                pytest.skip(
                    f"{command} exited {result.returncode} but did not produce JSON "
                    f"(may be an argparse/usage error, not a runtime error)"
                )
            return

        if not isinstance(json_data, dict):
            pytest.skip(f"{command} error response is not a dict")

        # If the command actually succeeded (e.g. empty list is not an error),
        # skip -- we are only testing error paths here.
        if result.returncode == 0 and json_data.get("ok") is True:
            pytest.skip(f"{command} unexpectedly succeeded (rc=0, ok:true) -- not an error path")

        # Core assertions for error responses
        if json_data.get("ok") is False:
            assert "error" in json_data, (
                f"{command} returned ok:false but has no 'error' key. Keys present: {list(json_data.keys())}"
            )
            error_msg = json_data["error"]
            assert isinstance(error_msg, str) and len(error_msg) > 0, (
                f"{command} 'error' field should be a non-empty string, got: {error_msg!r}"
            )


def _extract_json(text):
    """Attempt to parse JSON from text, trying the full text first, then
    looking for the first top-level JSON object."""
    text = text.strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        pass

    # Try to find a JSON object in the text
    brace_start = text.find("{")
    if brace_start == -1:
        return None

    depth = 0
    for i in range(brace_start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[brace_start : i + 1])
                except (json.JSONDecodeError, ValueError):
                    return None
    return None


# ===================================================================
# Parametrize sanity check
# ===================================================================


class TestDiscovery:
    """Meta-tests: ensure our discovery machinery found a reasonable number
    of commands."""

    def test_discovered_commands_not_empty(self):
        """We should discover a substantial number of JSON-output commands."""
        assert len(ALL_JSON_COMMANDS) >= 30, (
            f"Expected at least 30 commands with --output json, found {len(ALL_JSON_COMMANDS)}: {ALL_JSON_COMMANDS}"
        )

    def test_known_commands_in_discovered_set(self):
        """Key commands must appear in the discovered set."""
        expected = {
            "goals-list",
            "project-list",
            "project-bootstrap",
            "calibration-report",
            "sessions-list",
            "system-status",
            "finding-log",
            "unknown-log",
            "deadend-log",
            "session-create",
            "goals-create",
            "goals-complete",
        }
        missing = expected - set(ALL_JSON_COMMANDS)
        assert not missing, f"Expected commands missing from discovered set: {missing}"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])


def test_only_issues_created_during_the_probe_count():
    """Goal ea463a52: an old high-severity issue in the store is not the probed command's contradiction; a new one is."""
    from datetime import datetime, timezone

    since = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    data = {
        "breadcrumbs": {
            "auto_captured_issues": [
                {"severity": "high", "message": "old", "created_at": "2026-11-27T11:00:00+00:00"},
                {"severity": "high", "message": "new", "created_at": "2026-11-27T12:00:05+00:00"},
                {"severity": "high", "message": "undated"},
            ]
        }
    }
    found = _find_high_severity_issues(data, since=since)
    assert len(found) == 2 and not any(": old" in f for f in found)
