"""Messages that were only checked by looking for their words in the source, run for real (goal c4d36b1f): the version notice at session
start, the firewall warning on a PREFLIGHT whose transaction file could not be written, the retrieval's scope label, the release sweep."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "empirica" / "plugins" / "claude-code-integration"


@pytest.fixture
def box(tmp_path):
    """An empty home with one practice in it, and what a command run there sees: nothing of this machine but the interpreter."""
    home = tmp_path / "home"
    practice = home / "lab"
    practice.mkdir(parents=True)
    env = {
        "HOME": str(home),
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}/usr/bin:/bin",
        "PYTHONPATH": str(ROOT),
    }
    # Both, as Claude Code sets them: without the process id the session id is ignored and the answer hangs on the terminal
    env |= {
        "EMPIRICA_QDRANT_URL": "http://127.0.0.1:9",
        "GIT_CONFIG_NOSYSTEM": "1",
        "CLAUDE_CODE_SESSION_ID": "s1",
        "CLAUDE_PID": str(os.getpid()),
    }

    def run(*argv: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(argv, cwd=practice, env=env, input=stdin, capture_output=True, text=True, timeout=90)

    for command in (
        ("init", "-q"),
        ("config", "user.email", "t@example.invalid"),
        ("config", "user.name", "t"),
        ("commit", "-q", "--allow-empty", "-m", "c"),
    ):
        run("git", *command)
    made = run(
        sys.executable, "-m", "empirica.cli.cli_core", "project-init", "--non-interactive", "--project-name", "lab"
    )
    assert made.returncode == 0, made.stderr[-400:]
    return practice, run


# ── session start says when the hooks are newer than the installed core ─────────────────────────────────────────────


def _hooks_released_with(tmp_path, version: str | None) -> Path:
    """The plugin as a harness has it, its hooks claiming ``version``; None: vendored without the module that says so."""
    plugin = tmp_path / "plugin"
    shutil.copytree(PLUGIN, plugin, ignore=shutil.ignore_patterns("__pycache__", "skills"))
    module = plugin / "lib" / "hook_vintage.py"
    if version is None:
        module.unlink()
    else:
        text, changed = re.subn(
            r'^HOOK_VINTAGE\s*=\s*"[^"]+"', f'HOOK_VINTAGE = "{version}"', module.read_text(), flags=re.M
        )
        assert changed == 1
        module.write_text(text)
    return plugin / "hooks" / "session-init.py"


def _session_start(box, hook: Path) -> tuple[str, str]:
    _practice, run = box
    done = run(sys.executable, str(hook), stdin=json.dumps({"session_id": "s1", "source": "startup"}))
    assert done.returncode == 0, done.stderr[-600:]
    return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"], done.stderr


def test_a_core_older_than_its_hooks_is_said_to_the_model_and_to_the_person(box, tmp_path):
    context, banner = _session_start(box, _hooks_released_with(tmp_path, "99.0.0"))
    assert "99.0.0" in context and "99.0.0" in banner


def test_hooks_vendored_without_that_module_still_start_a_session(box, tmp_path):
    context, _banner = _session_start(box, _hooks_released_with(tmp_path, None))
    assert "PREFLIGHT" in context and "99.0.0" not in context


# ── a PREFLIGHT the Sentinel cannot see says so ─────────────────────────────────────────────────────────────────────

VECTORS = dict.fromkeys(
    (
        "know",
        "do",
        "context",
        "clarity",
        "coherence",
        "signal",
        "density",
        "state",
        "change",
        "completion",
        "impact",
        "engagement",
        "uncertainty",
    ),
    0.7,
)


def _preflight(run) -> dict:
    session = json.loads(
        run(
            sys.executable, "-m", "empirica.cli.cli_core", "session-create", "--ai-id", "lab", "--output", "json"
        ).stdout
    )["session_id"]
    done = run(
        sys.executable,
        "-m",
        "empirica.cli.cli_core",
        "preflight-submit",
        "-",
        stdin=json.dumps({"session_id": session, "vectors": VECTORS, "reasoning": "x"}),
    )
    return json.loads(done.stdout)


def test_a_transaction_file_that_cannot_be_written_is_on_the_response(box):
    practice, run = box
    _session_start(
        box, PLUGIN / "hooks" / "session-init.py"
    )  # the practice is found through the session, as in real use
    seen = _preflight(run)
    assert seen["ok"] is True and "firewall_warning" not in seen
    written = list((practice / ".empirica").glob("active_transaction*.json"))
    assert len(written) == 1
    written[0].unlink()
    written[0].mkdir()  # nothing can be written there now
    (written[0] / "x").write_text("")
    blind = _preflight(run)
    assert blind["ok"] is True and blind["firewall_warning"]["transaction_file_written"] is False
    assert blind["firewall_warning"]["error"] and "Re-run PREFLIGHT" in blind["firewall_warning"]["recovery"]


# ── the label that says which practice was searched is not itself a result ──────────────────────────────────────────


@pytest.mark.parametrize(("found", "state"), [({"lessons": []}, "empty"), ({"lessons": [{"name": "x"}]}, "ok")])
def test_an_empty_search_reads_as_empty_and_still_names_its_practice(found, state):
    from empirica.cli.command_handlers._workflow_preflight import _patterns_block

    block = _patterns_block({"retrieved_from": {"project_id": "p-1"}, "time_gap": {"note": "1 h"}, **found})
    assert block["state"] == state and block["retrieved_from"] == {"project_id": "p-1"}


# ── the release sets and commits the hooks' version ─────────────────────────────────────────────────────────────────


def test_the_release_sweep_sets_the_hooks_version_and_commits_the_file(tmp_path):
    spec = importlib.util.spec_from_file_location("release_vintage", ROOT / "scripts" / "release.py")
    assert spec and spec.loader
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    rm = release.ReleaseManager.__new__(release.ReleaseManager)
    rm.repo_root, rm.version, rm.dry_run, rm.old_version = tmp_path, "9.8.7", False, "1.0.0"
    rel = "empirica/plugins/claude-code-integration/lib/hook_vintage.py"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text((ROOT / rel).read_text())
    rm.update_version_strings()
    assert 'HOOK_VINTAGE = "9.8.7"' in (tmp_path / rel).read_text()
    assert rel in rm._staged_release_paths()


def test_the_rebuild_doctor_recommends_runs_without_a_remote(box):
    _practice, run = box
    done = run(sys.executable, "-m", "empirica.cli.cli_core", "rebuild", "--output", "json")
    assert done.returncode == 0, done.stderr[-400:]
    assert json.loads(done.stdout)["ok"] is True
