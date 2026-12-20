"""Tests for `empirica listener on/arm/off` (prop_oxrhoehv4zeelbi2pjvjv2wfum).

AI-ergonomic facade — 3 new verbs that collapse the multi-step in-session
arming protocol to single tool calls. The 9 power-user verbs stay
untouched.
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from unittest.mock import patch

import pytest

from empirica.cli.command_handlers.cockpit_commands import (
    _resolve_canonical_ai_id,
    handle_listener_arm_command,
    handle_listener_off_command,
    handle_listener_on_command,
)


@pytest.fixture(autouse=True)
def _mock_notification_channels(monkeypatch):
    """Mock cortex's notification-channels resolver so tests don't reach prod.

    `handle_listener_on_command` calls `resolve_orchestration_events_topic`
    which fans out to cortex's `/v1/users/me/notification-channels`. CI
    runners don't have cortex credentials, so the unmocked call raises
    RuntimeError ("Cannot resolve the per-org orchestration-events
    topic…") and breaks every test that exercises `on`. Autouse fixture
    returns a canonical-looking topic string so the listener-on path
    proceeds without external dependency.

    Individual tests that need to override (e.g. the explicit-topic
    test) patch the same symbol in their own `with patch(...)` block —
    pytest applies the inner mock and the autouse remains harmless.
    """
    monkeypatch.setattr(
        "empirica.core.cockpit.notification_channels.resolve_orchestration_events_topic",
        lambda ai_id: f"ntfy:empirica-orchestration-events?tags={ai_id}",
    )
    # listener on asks which mesh this machine uses when the topic cannot resolve; never probe the real local server.
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda *a, **k: {"edition": None})


def _make_args(**overrides):
    defaults = {
        "ai_id": None,
        "name": None,
        "topic": None,
        "instance": "test_instance",
        "task_id": None,
        "output": "json",
    }
    defaults.update(overrides)
    return types.SimpleNamespace(**defaults)


# ─── _resolve_canonical_ai_id ─────────────────────────────────────────


def test_resolve_canonical_ai_id_uses_explicit_flag():
    args = _make_args(ai_id="explicit-ai")
    assert _resolve_canonical_ai_id(args) == "explicit-ai"


def test_resolve_canonical_ai_id_returns_none_when_unresolvable(tmp_path, monkeypatch):
    """All five priority steps return nothing → None."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    # tmp_path has no .empirica/project.yaml; basename(tmp_path) is
    # non-empty so basename step would normally return, but we mock
    # Path.cwd().name to '' to exercise the all-empty branch.
    args = _make_args(ai_id=None)
    with (
        patch(
            "empirica.cli.command_handlers.cockpit_commands.Path.cwd",
            return_value=Path("/"),
        ),
        patch(
            "empirica.utils.session_resolver.InstanceResolver.ai_id",
            return_value=None,
        ),
    ):
        assert _resolve_canonical_ai_id(args) is None


def test_resolve_canonical_ai_id_env_override_wins_over_cwd(tmp_path, monkeypatch):
    """EMPIRICA_AI_ID env var wins over cwd-based resolution.

    Codex/Kimi/ecodex-lab launch pattern: harness sets EMPIRICA_AI_ID at
    process start so identity is explicit regardless of where the
    process happens to be running from.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EMPIRICA_AI_ID", "launched-from-env")
    args = _make_args(ai_id=None)
    assert _resolve_canonical_ai_id(args) == "launched-from-env"


def test_resolve_canonical_ai_id_reads_cwd_project_yaml(tmp_path, monkeypatch):
    """cwd/.empirica/project.yaml ai_id field wins over basename + resolver.

    This is the lab→ecodex-lab case ecodex flagged in
    prop_sdjcbttkcneptjatmvsc5tmkbq: practitioner running from
    ~/empirical-ai/ecodex-lab declares `ai_id: ecodex-lab` in
    project.yaml; the resolver must honor that even when the
    session-bound InstanceResolver would return the unrelated `ecodex`.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text(
        "ai_id: ecodex-lab\n",
        encoding="utf-8",
    )
    args = _make_args(ai_id=None)
    with patch("empirica.utils.session_resolver.InstanceResolver.ai_id", return_value="ecodex"):
        # Without the fix, InstanceResolver returned 'ecodex' (wrong).
        # With the fix, project.yaml resolves to 'ecodex-lab' first.
        assert _resolve_canonical_ai_id(args) == "ecodex-lab"


def test_resolve_canonical_ai_id_falls_back_to_cwd_basename(tmp_path, monkeypatch):
    """No flag, no env, no project.yaml → basename(cwd) (strict-canonical).

    `empirica-` prefix kept per 1.11.x policy. So a session in
    `~/empirical-ai/empirica-extension` with no project.yaml resolves
    to `empirica-extension`, not the stripped `extension`.
    """
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    practice_dir = tmp_path / "empirica-extension"
    practice_dir.mkdir()
    monkeypatch.chdir(practice_dir)
    args = _make_args(ai_id=None)
    with patch("empirica.utils.session_resolver.InstanceResolver.ai_id", return_value="wrong-session-pointer"):
        assert _resolve_canonical_ai_id(args) == "empirica-extension"


def test_resolve_canonical_ai_id_falls_back_to_instance_resolver(tmp_path, monkeypatch):
    """Final fallback: InstanceResolver.ai_id() when cwd has no basename.

    Edge case — only kicks in at filesystem root or other no-basename
    paths. Documented as last-resort because it's session-bound, not
    cwd-bound.
    """
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    args = _make_args(ai_id=None)
    with (
        patch(
            "empirica.cli.command_handlers.cockpit_commands.Path.cwd",
            return_value=Path("/"),
        ),
        patch(
            "empirica.utils.session_resolver.InstanceResolver.ai_id",
            return_value="resolver-fallback",
        ),
    ):
        assert _resolve_canonical_ai_id(args) == "resolver-fallback"


# ─── on: short-circuit on persistent service ──────────────────────────


def test_on_persistent_service_returns_tail_monitor(tmp_path, monkeypatch, capsys):
    """When persistent service is up, `on` returns a tail-Monitor command
    that bridges loop_fires.log into this session — NOT 'no Monitor needed'
    (which was the Phase-3 wake-delivery gap).

    The tail-Monitor doesn't spawn a duplicate ntfy curl; it just tails
    the log the persistent service writes to.
    """
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="empirica")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=True,
    ):
        rc = handle_listener_on_command(args)
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["status"] == "persistent_service_tail_session"
    ns = out["next_step"]
    assert ns is not None, (
        "next_step must include a Monitor command — the persistent service alone does not deliver wakes into the session"
    )
    assert ns["tool"] == "Monitor"
    cmd = ns["args"]["command"]
    assert cmd == "empirica mesh tail empirica"  # core follows the log from its end; a read the Sentinel passes
    assert "-n 0" not in cmd  # no tail: core follows the log itself
    # Filter scopes the tail to events for this ai_id. Strict-canonical
    # match (transition-compat `(empirica-)?` form retired in 1.11.8 —
    # session-init's project.yaml ai_id heal runs before the Monitor
    # arms, so the canonical form is always what reaches loop_fires.log).
    assert cmd.endswith(" empirica")  # mesh tail matches '"instance_id": "empirica"' literally
    assert "(empirica-)?" not in cmd  # transition-compat regex retired
    # Crucially, no duplicate ntfy subscriber
    assert "empirica loop listen" not in cmd
    assert "curl" not in cmd
    assert "persistent" not in ns["args"], (
        "Claude Code 2.1.271 removed the no-timeout persistent option; emitting it promises a watch that never arrives"
    )
    assert ns["args"]["timeout_ms"] == 1_800_000
    assert "re-arm" in ns["expiry"].lower()
    assert "after_arm" in ns


def test_on_persistent_service_writes_tail_mode_state_file(tmp_path, monkeypatch):
    """Tail-mode state file is written with mode='tail' so `listener off`
    can distinguish the cleanup path later."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="empirica")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=True,
    ):
        handle_listener_on_command(args)
    # Default instance from _make_args is 'test_instance'
    state_file = tmp_path / ".empirica" / "listener_active_test_instance_empirica-inbox.json"
    assert state_file.exists()
    state = json.loads(state_file.read_text())
    assert state["mode"] == "tail"
    assert state["ai_id"] == "empirica"
    assert state["monitor_task_id"] is None  # filled by `arm`


def test_on_arms_in_session_when_no_persistent_service(tmp_path, monkeypatch):
    """No persistent service → register + write state file + emit Monitor next_step."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="myai")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        rc = handle_listener_on_command(args)
    assert rc == 0


def test_on_emits_monitor_next_step_with_correct_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="myai")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        handle_listener_on_command(args)
    out = json.loads(capsys.readouterr().out)
    ns = out["next_step"]
    assert ns["tool"] == "Monitor"
    # Standalone Monitor wraps the listener spawn in a supervisor loop —
    # the listener's design assumes a relauncher (systemd/launchd) on its
    # intentional clean exits (SIGTERM during reconnect, ListenerUpgraded
    # on drift); Claude Code's Monitor isn't a supervisor, so the wrapper
    # provides those semantics by default. cf. cockpit_commands.py L1647+
    # + cortex prop_6kevxb63 (the SIGTERM-during-reconnect finding).
    # Asserted as PROPERTIES, not as a literal string. The literal used to be
    # `...; sleep 3; done` and this assertion pinned it — a fixed 3s respawn that
    # produced a measured 5,982 requests/day when a wrong credential made the
    # listener exit on start. A test that encodes the surface form defends the
    # defect; one that encodes the contract catches it.
    _cmd = ns["args"]["command"]
    assert "empirica loop listen --instance myai" in _cmd
    assert "; sleep 3; done" not in _cmd, "the flat respawn interval is back"
    assert "d=$((d*2))" in _cmd, "respawn delay must grow on repeated fast exits"
    assert "-gt 300" in _cmd, "and must be capped"
    assert "persistent" not in ns["args"], (
        "Claude Code 2.1.271 removed the no-timeout persistent option; emitting it promises a watch that never arrives"
    )
    assert ns["args"]["timeout_ms"] == 1_800_000
    assert "re-arm" in ns["expiry"].lower()
    assert "after_arm" in ns
    assert "empirica listener arm" in ns["after_arm"]


def test_on_default_name_is_ai_id_inbox(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="cortex")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        handle_listener_on_command(args)
    out = json.loads(capsys.readouterr().out)
    assert out["name"] == "cortex-inbox"


def test_on_default_topic_includes_canonical_ntfy_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="cortex")
    with (
        patch(
            "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
            return_value=False,
        ),
        patch(
            "empirica.core.cockpit.notification_channels.resolve_orchestration_events_topic",
            return_value="ntfy:empirica-orchestration-events?tags=cortex",
        ),
    ):
        handle_listener_on_command(args)
    out = json.loads(capsys.readouterr().out)
    # Default topic is the per-org-prefixed canonical wake topic (NOT the
    # deprecated bare 'orchestration-events', which has no ACL grant).
    assert out["topic"] == "ntfy:empirica-orchestration-events?tags=cortex"


def test_on_writes_placeholder_state_file(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    args = _make_args(ai_id="myai")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        handle_listener_on_command(args)
    state_file = tmp_path / ".empirica" / "listener_active_test_instance_myai-inbox.json"
    assert state_file.exists()
    data = json.loads(state_file.read_text())
    assert data["monitor_task_id"] is None  # placeholder
    assert data["ai_id"] == "myai"
    assert data["mode"] == "standalone"  # distinguishes from tail-mode


def test_on_errors_when_ai_id_unresolved(capsys, monkeypatch):
    """Every priority step returns nothing → handler errors with 'ai_id unresolved'.

    Mocks Path.cwd() to filesystem root (empty basename) so the new
    cwd-anchored resolver can't pick up the test runner's cwd.
    """
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    args = _make_args(ai_id=None)
    with (
        patch(
            "empirica.cli.command_handlers.cockpit_commands.Path.cwd",
            return_value=Path("/"),
        ),
        patch(
            "empirica.utils.session_resolver.InstanceResolver.ai_id",
            return_value=None,
        ),
    ):
        rc = handle_listener_on_command(args)
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert "ai_id unresolved" in out["error"]


# ─── arm: state file update ───────────────────────────────────────────


def test_arm_replaces_placeholder_task_id(tmp_path, monkeypatch, capsys):
    """arm <task_id> updates the state file's monitor_task_id field."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    # Set up placeholder via `on`
    args_on = _make_args(ai_id="myai")
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        handle_listener_on_command(args_on)
    capsys.readouterr()  # drain
    # Now arm
    args_arm = _make_args(ai_id="myai", task_id="tk_abc123")
    rc = handle_listener_arm_command(args_arm)
    assert rc == 0
    state_file = tmp_path / ".empirica" / "listener_active_test_instance_myai-inbox.json"
    data = json.loads(state_file.read_text())
    assert data["monitor_task_id"] == "tk_abc123"


def test_arm_with_no_state_file_creates_it_and_says_so_when_it_cannot(tmp_path, monkeypatch, capsys):
    """`arm` used to refuse ("run `listener on` first"). The SessionStart hook now asks `listener on --dry-run`, which
    writes nothing, so the first real arm creates the record (tests/test_listener_on_dry_run.py). When it cannot, the
    error says creation failed and why."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()

    def unreachable(_ai_id):
        raise RuntimeError("cortex unreachable")

    monkeypatch.setattr("empirica.core.cockpit.notification_channels.resolve_orchestration_events_topic", unreachable)
    args = _make_args(ai_id="myai", task_id="tk_xyz")
    rc = handle_listener_arm_command(args)
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert "no active state file" in out["error"] and "creating it failed" in out["error"]
    assert "cortex unreachable" in out["error"]


def test_arm_errors_without_task_id(capsys):
    args = _make_args(ai_id="myai", task_id=None)
    rc = handle_listener_arm_command(args)
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert "task_id required" in out["error"]


def test_arm_errors_when_name_unresolved(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    args = _make_args(ai_id=None, name=None, task_id="tk_x")
    with (
        patch(
            "empirica.cli.command_handlers.cockpit_commands.Path.cwd",
            return_value=Path("/"),
        ),
        patch(
            "empirica.utils.session_resolver.InstanceResolver.ai_id",
            return_value=None,
        ),
    ):
        rc = handle_listener_arm_command(args)
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert "name unresolved" in out["error"]


# ─── off: TaskStop + unregister next_step ─────────────────────────────


def test_off_emits_task_stop_when_armed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    # Arm a listener via on + arm
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        handle_listener_on_command(_make_args(ai_id="myai"))
    handle_listener_arm_command(_make_args(ai_id="myai", task_id="tk_999"))
    capsys.readouterr()
    # Now off
    rc = handle_listener_off_command(_make_args(ai_id="myai"))
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    ns = out["next_step"]
    assert ns["tool"] == "TaskStop"
    assert ns["args"]["task_id"] == "tk_999"
    assert "empirica listener unregister myai-inbox" in ns["after_stop"]


def test_off_handles_no_state_file_gracefully(tmp_path, monkeypatch, capsys):
    """No state file means not_armed — emit unregister-only next_step."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    args = _make_args(ai_id="myai")
    rc = handle_listener_off_command(args)
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "not_armed"
    assert "empirica listener unregister" in out["next_step"]["after_stop"]


def test_off_recovers_via_description_when_arm_skipped(tmp_path, monkeypatch, capsys):
    """on without arm → null task_id → off recovers the teardown handle via
    the Monitor description (TaskList → match → TaskStop).

    This closes the silent gap: a live in-session Monitor whose `arm` step was
    skipped is neither TaskStop-able by id (none recorded) nor reap-able (not a
    PID-1 orphan while its session lives). Without the description fallback,
    `off` would report 'never armed' while the Monitor kept running. `on` now
    records monitor_description so `off` can always surface a stop handle.
    """
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        handle_listener_on_command(_make_args(ai_id="myai"))
    capsys.readouterr()
    rc = handle_listener_off_command(_make_args(ai_id="myai"))
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    ns = out["next_step"]
    # Recovery path: no task_id, but the description gives a deterministic handle.
    assert ns["tool"] == "TaskList"
    assert ns["match_description"]  # the exact Monitor description to match
    assert "myai" in ns["match_description"]
    assert "unregister" in ns["after_stop"]


def test_off_unregister_only_for_pre_fix_marker(tmp_path, monkeypatch, capsys):
    """A pre-fix marker (no monitor_task_id AND no monitor_description) falls
    back to unregister-only — the old markers that predate the description fix."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    # Hand-write a legacy marker with neither handle.
    marker = tmp_path / ".empirica" / "listener_active_test_instance_myai-inbox.json"
    marker.write_text(
        json.dumps({"monitor_task_id": None, "ai_id": "myai", "name": "myai-inbox", "mode": "tail"}),
        encoding="utf-8",
    )
    rc = handle_listener_off_command(_make_args(ai_id="myai"))
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["next_step"]["tool"] is None
    assert "unregister" in out["next_step"]["after_stop"]


def test_off_errors_when_name_unresolved(capsys, monkeypatch):
    monkeypatch.delenv("EMPIRICA_AI_ID", raising=False)
    args = _make_args(ai_id=None, name=None)
    with (
        patch(
            "empirica.cli.command_handlers.cockpit_commands.Path.cwd",
            return_value=Path("/"),
        ),
        patch(
            "empirica.utils.session_resolver.InstanceResolver.ai_id",
            return_value=None,
        ),
    ):
        rc = handle_listener_off_command(args)
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert "name unresolved" in out["error"]


# ─── End-to-end flow ──────────────────────────────────────────────────


def test_on_arm_off_full_cycle(tmp_path, monkeypatch, capsys):
    """Full lifecycle: on → arm → off should produce coherent state transitions."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("empirica.core.cockpit.listener_registry.EMPIRICA_DIR", tmp_path / ".empirica")
    (tmp_path / ".empirica").mkdir()
    state_file = tmp_path / ".empirica" / "listener_active_test_instance_myai-inbox.json"

    # 1. on
    with patch(
        "empirica.core.loop_scheduler.persistent_listener.is_listener_running",
        return_value=False,
    ):
        rc1 = handle_listener_on_command(_make_args(ai_id="myai"))
    assert rc1 == 0
    assert state_file.exists()
    assert json.loads(state_file.read_text())["monitor_task_id"] is None
    capsys.readouterr()

    # 2. arm
    rc2 = handle_listener_arm_command(_make_args(ai_id="myai", task_id="tk_777"))
    assert rc2 == 0
    assert json.loads(state_file.read_text())["monitor_task_id"] == "tk_777"
    capsys.readouterr()

    # 3. off — emits TaskStop(tk_777) + after_stop=unregister
    rc3 = handle_listener_off_command(_make_args(ai_id="myai"))
    assert rc3 == 0
    out = json.loads(capsys.readouterr().out)
    assert out["next_step"]["tool"] == "TaskStop"
    assert out["next_step"]["args"]["task_id"] == "tk_777"


def test_on_with_no_cortex_offers_the_local_server_tail(monkeypatch, capsys):
    """`listener on` errored on a local-only machine (prop_z2qcr27 #9, goal 489c7fa0); it now returns the local tail."""

    def unreachable(_ai_id):
        raise RuntimeError("Cannot resolve the per-org orchestration-events topic")

    monkeypatch.setattr("empirica.core.cockpit.notification_channels.resolve_orchestration_events_topic", unreachable)
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda *a, **k: {"edition": "local"})
    rc = handle_listener_on_command(_make_args(ai_id="myai", output="json"))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["mode"] == "local_server_tail"
    assert out["next_step"]["tool"] == "Monitor" and out["next_step"]["args"]["command"].startswith(
        "empirica mesh tail "
    )
    assert out["next_step"]["args"]["command"] == "empirica mesh tail myai"


def test_on_with_an_unreachable_cortex_still_errors(monkeypatch, capsys):
    def unreachable(_ai_id):
        raise RuntimeError("cortex unreachable")

    monkeypatch.setattr("empirica.core.cockpit.notification_channels.resolve_orchestration_events_topic", unreachable)
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda *a, **k: {"edition": "cortex"})
    rc = handle_listener_on_command(_make_args(ai_id="myai", output="json"))
    assert rc == 1 and "cortex unreachable" in json.loads(capsys.readouterr().out)["error"]
