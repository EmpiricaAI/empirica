"""
Pytest configuration and shared fixtures for Empirica tests

This file provides common fixtures and configuration for all Empirica tests,
following patterns from Pydantic AI's testing approach.
"""

import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _pytest.monkeypatch import MonkeyPatch

# =============================================================================
# Instance Isolation: Prevent tests from corrupting live Empirica state
# =============================================================================
#
# Root cause (2026-04-09, KNOWN_ISSUES 11.17 + handoff):
# Tests inherit TMUX_PANE from the test runner. Subprocess-spawned `empirica`
# commands resolve get_instance_id() → same tmux pane → write test session IDs
# into ~/.empirica/instance_projects/{pane}.json, overwriting the LIVE session.
# This breaks ALL Claude instances on that pane.
#
# Fix: Set EMPIRICA_INSTANCE_ID (priority 1 in get_instance_id(), overrides
# TMUX_PANE at priority 2) to a test-specific value. Also strip all terminal
# identity vars and set EMPIRICA_HEADLESS=true. Tests that need DB access
# should use EMPIRICA_SESSION_DB (priority 0 in get_session_db_path()) per
# the pattern in test_ai_agent_workflow.py (11.17 fix).


def _restore_untouched_transaction_files(backup: dict) -> list[str]:
    """Put back only the snapshots nobody else wrote to. Returns what was left alone.

    A file whose mtime moved during the run has a writer that is not this fixture.
    Restoring it is a last-write-wins clobber of live state — see the snapshot
    comment for the transaction it ate. Leaving it is the correct outcome, and
    saying so is what distinguishes "a practitioner was working" from "a test
    escaped the instance-id pin", which look identical from here.
    """
    clobbered = []
    for filepath, (contents, mtime_ns) in backup.items():
        try:
            st = os.stat(filepath)
            if st.st_mtime_ns != mtime_ns:
                clobbered.append(filepath)
                continue
            with open(filepath) as f:
                if f.read() == contents:
                    # Untouched. Writing the same bytes back would still move the mtime, and the reaper below and every
                    # chooser that ranks transaction files by recency read it (all 23 in core's .empirica once shared one).
                    continue
            with open(filepath, "w") as f:
                f.write(contents)
            os.utime(filepath, ns=(st.st_atime_ns, mtime_ns))
        except FileNotFoundError:
            # Deleted during the run. Recreating it would resurrect state its
            # owner chose to drop — the same clobber in the other direction.
            clobbered.append(filepath)
        except Exception:
            pass

    if clobbered:
        print(
            f"\n[conftest] left {len(clobbered)} active_transaction file(s) as their writer "
            f"left them, snapshot NOT restored: {', '.join(sorted(clobbered))}",
            file=sys.stderr,
        )
    return clobbered


@pytest.fixture(autouse=True, scope="session")
def pin_suite_session_db():
    """Point a bare SessionDatabase() at a throwaway file for the whole suite."""
    # Default the session database to a throwaway file for the WHOLE suite.
    #
    # Root cause (2026-09-21): a bare `SessionDatabase()` resolves from the
    # working directory, and the suite runs from the checkout, so any test that
    # reached one without pinning a path wrote into the developer's live
    # sessions.db. Three files did, through GitEnhancedReflexLogger: 42 reflex
    # rows per suite run, 9264 since 2026-06-23, all under the git-remote-hash
    # fallback project id. 685 of them were POSTFLIGHTs with no verification,
    # which read as a calibration outage when counted against real ones.
    #
    # EMPIRICA_SESSION_DB is priority 0 in get_session_db_path(), and subprocess
    # tests inherit os.environ, so one variable covers both paths. A test that
    # sets or deletes it at function scope still wins and restores to this.
    if os.environ.get("EMPIRICA_SESSION_DB"):
        yield
        return

    import shutil
    import tempfile

    suite_db_dir = tempfile.mkdtemp(prefix="empirica-suite-db-")
    os.environ["EMPIRICA_SESSION_DB"] = str(Path(suite_db_dir) / "sessions.db")
    try:
        yield
    finally:
        os.environ.pop("EMPIRICA_SESSION_DB", None)
        shutil.rmtree(suite_db_dir, ignore_errors=True)


def _enter_suite_home() -> tuple[str | None, str]:
    """Move HOME to a throwaway directory for the whole run. Returns (real, suite)."""
    real = os.environ.get("HOME")
    suite = tempfile.mkdtemp(prefix="empirica-suite-home-")
    os.makedirs(os.path.join(suite, ".empirica"), exist_ok=True)
    os.environ["HOME"] = suite
    return real, suite


def _leave_suite_home(real: str | None, suite: str) -> None:
    if real is not None:
        os.environ["HOME"] = real
    else:
        os.environ.pop("HOME", None)
    shutil.rmtree(suite, ignore_errors=True)


@pytest.fixture(autouse=True, scope="session")
def isolate_empirica_instance():
    """Prevent tests from polluting live Empirica instance state.

    Sets EMPIRICA_INSTANCE_ID to a test-specific value (priority 1 in
    get_instance_id), overriding TMUX_PANE. Strips all terminal identity
    vars as belt-and-suspenders. Also backs up and restores active_transaction
    files for extra safety.

    See: docs/architecture/instance_isolation/KNOWN_ISSUES.md #11.17
    See: .empirica/handoffs/transaction-pollution-fix.md
    """
    import glob

    test_instance_id = f"test-{os.getpid()}"

    # A throwaway HOME for the whole suite, inherited by every subprocess.
    #
    # Root cause (2026-09-22, strace over a full serial run): the suite opened
    # the developer's live ~/.empirica/workspace/workspace.db for writing 37
    # times and its journal 250 times, and left ten more files in ~/.empirica.
    # Every writer builds its path from Path.home() at call time, and several
    # run in subprocesses, where no monkeypatch reaches. Pinning the module
    # constants (below) closes the in-process cases only. Setting HOME closes
    # all of them at once: Path.home() honours it, and children inherit it.
    #
    # Tests that need the real home for a read set HOME back at function scope.
    _real_home, _suite_home = _enter_suite_home()

    # Save and strip terminal identity vars
    saved_env = {}
    identity_vars = (
        "TMUX",
        "TMUX_PANE",
        "WINDOWID",
        "TERM_SESSION_ID",
        "EMPIRICA_INSTANCE_ID",
        "EMPIRICA_HEADLESS",
        "EMPIRICA_ENABLE_EMBEDDINGS",
        "EMPIRICA_COCKPIT_SERVER_UNIT",
        # A socket cockpit's panes carry it; left set, tmux_argv sends the fixtures' tmux calls to that live server
        # instead of their private TMUX_TMPDIR one (1.17.11 third pass).
        "EMPIRICA_TMUX_SOCKET",
    )
    for var in identity_vars:
        saved_env[var] = os.environ.get(var)

    # Set test-specific instance identity (priority 1 in get_instance_id)
    os.environ["EMPIRICA_INSTANCE_ID"] = test_instance_id
    os.environ["EMPIRICA_HEADLESS"] = "true"
    # A cockpit test's private tmux server must not start a real systemd user unit (tests must not measure the box).
    os.environ["EMPIRICA_COCKPIT_SERVER_UNIT"] = "off"

    # Disable embeddings for the WHOLE suite — tests must not measure the box.
    #
    # Root cause (2026-08-16): tests isolated the SQL side (EMPIRICA_SESSION_DB →
    # tmp) but not the Qdrant side, so subprocess CLI calls (goals-create etc.)
    # embedded into the LIVE per-project collections — 38 orphan
    # "Test AI-first goal creation" points accumulated to 44% of the goals
    # collection, eternally in_progress, polluting every PREFLIGHT/CHECK
    # retrieval. _check_qdrant_available() reads this flag (and caches the
    # answer per-process), and subprocess tests inherit os.environ, so one env
    # var covers both in-process and CLI-subprocess paths.
    #
    # Tests that deliberately exercise embeddings must opt back in explicitly:
    #   monkeypatch.setenv("EMPIRICA_ENABLE_EMBEDDINGS", "true")
    #   import empirica.core.qdrant.connection as qc; qc._qdrant_available = None
    # (the cache reset is required — the first check pins the answer). Tests
    # that mock _check_qdrant_available / the client are unaffected.
    os.environ["EMPIRICA_ENABLE_EMBEDDINGS"] = "false"
    # The local server warms its embedding model in a background thread at startup (goal db2cf3fa); in tests that would
    # download the model wherever fastembed is installed, CI included.
    os.environ["EMPIRICA_LOCAL_NO_WARM"] = "1"

    # Strip terminal vars so subprocesses don't inherit them.
    # CRITICAL: TMUX is included — without it, any test that subshells `tmux`
    # without a -t target (e.g. `tmux detach-client`) acts on the user's
    # live tmux server. test_detach_handler_writes_clean_marker actually
    # detached the dev's live tmux session before this was added.
    for var in ("TMUX", "TMUX_PANE", "WINDOWID", "TERM_SESSION_ID", "EMPIRICA_TMUX_SOCKET"):
        os.environ.pop(var, None)

    # Pin the DURABLE practitioner key to a test value.
    #
    # Setting EMPIRICA_INSTANCE_ID above is not sufficient on its own. When the
    # exact per-instance transaction file is missing — which it always is under
    # test — `_find_transaction_file` deliberately falls back to SCANNING for
    # any active_transaction_*.json matching the durable claude_session_id
    # (KNOWN_ISSUES 11.21, added so a transaction survives a compaction that
    # rotated the instance suffix). That key is tty-anchored and resolves to the
    # developer's real session, so the scan reached past the isolation and found
    # the live transaction of whoever was running the suite.
    #
    # The symptom was a test that passed on CI and on a developer box between
    # transactions, and failed inside one: a reconcile test got
    # `blocked: open_transaction` because the code correctly refuses to rekey a
    # live session's rows. The test was measuring the author's session.
    #
    # Pinning the key here makes the scan structurally unable to match a real
    # file. Tests that exercise the resolver patch this themselves at function
    # scope, which still wins and restores to this stub.
    mp = MonkeyPatch()
    try:
        import empirica.utils.session_resolver as _sr

        mp.setattr(_sr, "get_claude_session_id", lambda: f"test-cc-{os.getpid()}", raising=False)
        # The real resolver now reads CLAUDE_CODE_SESSION_ID first (goal c492895d): a suite run inside Claude Code must
        # not see the developer's conversation through it either.
        mp.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
        # Nor the developer's Claude process: the wake follower's lock and the arm hook's wait key on these (prop_ku3jtvgl).
        mp.delenv("CLAUDE_PID", raising=False)
        mp.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    except Exception:
        pass

    # Belt-and-suspenders: snapshot the live active_transaction files, so a test
    # that reaches past the isolation above can be UNDONE — but never at the cost
    # of clobbering a writer who is not us.
    #
    # The unconditional version of this restore ate a live transaction. The
    # release gate runs a ~12-minute suite; a PREFLIGHT submitted inside that
    # window rewrote `active_transaction_tmux_6.json`, and teardown wrote the
    # pre-run snapshot back over it. The practitioner's POSTFLIGHT then read the
    # PREVIOUS, already-closed transaction: its two declared claims kept NULL
    # verdicts, its artifact counts were reported against the wrong window, and
    # the only visible trace was a `dropped_adjudications` note that reads like a
    # payload-shape error. Two writers, one key, last-write-wins — and the writer
    # who lost was the one doing real work.
    #
    # So the snapshot records CONTENT plus the mtime it was read at, and teardown
    # restores a file only when it is byte-identical to the snapshot (a no-op that
    # keeps the code honest) or untouched since. A file that CHANGED during the run
    # is left exactly as its writer left it, and reported — see the teardown below.
    backup = {}
    patterns = [
        str(Path.home() / ".empirica" / "active_transaction*.json"),
        str(Path.cwd() / ".empirica" / "active_transaction*.json"),
    ]
    for pattern in patterns:
        for filepath in glob.glob(pattern):
            try:
                with open(filepath) as f:
                    contents = f.read()
                backup[filepath] = (contents, os.stat(filepath).st_mtime_ns)
            except Exception:
                pass

    yield

    mp.undo()

    # Restore environment
    for var in identity_vars:
        if saved_env[var] is not None:
            os.environ[var] = saved_env[var]
        else:
            os.environ.pop(var, None)

    _restore_untouched_transaction_files(backup)

    _leave_suite_home(_real_home, _suite_home)

    # Reap test-created transaction files. Two passes, because scoping to this
    # process's pid alone under-collects: a test that shells out to the CLI gets
    # a SUBPROCESS pid, so its file is stamped `test-<other-pid>` and no run ever
    # owns it. Measured 2026-08-21: 134 such files in one live project's
    # `.empirica/`, the oldest months old.
    #
    # Pass 2 is bounded by age rather than by pid. A concurrently running suite
    # touches its own files continuously, so an hour-stale `test-*` file is
    # abandoned by construction — and the `test-` prefix cannot collide with a
    # real practitioner id, which is tty/tmux/x11-derived.
    stale_before = time.time() - 3600
    for pattern in patterns:
        parent = Path(pattern).parent
        for filepath in glob.glob(str(parent / f"active_transaction_{test_instance_id}*.json")):
            try:
                os.unlink(filepath)
            except Exception:
                pass
        for filepath in glob.glob(str(parent / "active_transaction_test-*.json")):
            try:
                if os.stat(filepath).st_mtime < stale_before:
                    os.unlink(filepath)
            except Exception:
                pass


# =============================================================================
# Fixtures: Temporary Directories
# ============================================================================


@pytest.fixture
def temp_empirica_dir() -> Iterator[Path]:
    """Create temporary .empirica directory for testing"""
    with tempfile.TemporaryDirectory() as tmpdir:
        empirica_path = Path(tmpdir) / ".empirica"
        empirica_path.mkdir()
        (empirica_path / "sessions").mkdir()

        # Create credentials template
        creds_template = empirica_path / "credentials.yaml.template"
        creds_template.write_text("""# Empirica Credentials Template
# Copy to credentials.yaml and add your API keys

# OpenAI
openai_api_key: \"your-key-here\"

# Anthropic
anthropic_api_key: \"your-key-here\"
""")

        yield empirica_path


@pytest.fixture
def temp_reflex_logs_dir() -> Iterator[Path]:
    """Create temporary reflex logs directory for testing"""
    with tempfile.TemporaryDirectory() as tmpdir:
        logs_path = Path(tmpdir) / ".empirica_reflex_logs"
        logs_path.mkdir()
        (logs_path / "cascade").mkdir()
        yield logs_path


# =============================================================================
# Fixtures: Database
# ============================================================================


@pytest.fixture
def temp_session_db(temp_empirica_dir):
    """Create temporary session database for testing"""
    from empirica.data.session_database import SessionDatabase

    db_path = temp_empirica_dir / "sessions" / "test.db"
    db = SessionDatabase(db_path=str(db_path))

    yield db

    db.close()


# =============================================================================
# Fixtures: Sample Data
# ============================================================================


@pytest.fixture
def sample_assessment_response() -> dict[str, Any]:
    """Sample genuine assessment response for testing"""
    return {
        "engagement": {"score": 0.8, "rationale": "Genuine collaborative intelligence with user"},
        "foundation": {
            "know": {"score": 0.6, "rationale": "Moderate domain knowledge of the task area"},
            "do": {"score": 0.7, "rationale": "Good execution capability for this type of task"},
            "context": {"score": 0.5, "rationale": "Adequate environmental context, but some gaps"},
        },
        "comprehension": {
            "clarity": {"score": 0.8, "rationale": "Clear semantic understanding of requirements"},
            "coherence": {"score": 0.7, "rationale": "Coherent grasp of context and relationships"},
            "signal": {"score": 0.6, "rationale": "Key priority signals identified"},
            "density": {"score": 0.4, "rationale": "Manageable cognitive complexity"},
        },
        "execution": {
            "state": {"score": 0.5, "rationale": "Basic environment state mapping"},
            "change": {"score": 0.6, "rationale": "Can track modification trajectories"},
            "completion": {"score": 0.7, "rationale": "Clear path to completion criteria"},
            "impact": {"score": 0.6, "rationale": "Understand consequence propagation"},
        },
        "uncertainty": {"score": 0.4, "rationale": "Moderate uncertainty about edge cases and unknowns"},
    }


@pytest.fixture
def sample_preflight_vectors() -> dict[str, float]:
    """Sample preflight vector scores for testing"""
    return {
        "know": 0.5,
        "do": 0.6,
        "context": 0.4,
        "clarity": 0.7,
        "coherence": 0.6,
        "signal": 0.5,
        "density": 0.5,
        "state": 0.4,
        "change": 0.5,
        "completion": 0.6,
        "impact": 0.5,
        "engagement": 0.7,
        "uncertainty": 0.5,
    }


@pytest.fixture
def sample_postflight_vectors() -> dict[str, float]:
    """Sample postflight vector scores (showing learning)"""
    return {
        "know": 0.7,  # Increased
        "do": 0.7,  # Increased
        "context": 0.6,  # Increased
        "clarity": 0.8,  # Increased
        "coherence": 0.7,
        "signal": 0.6,
        "density": 0.5,
        "state": 0.6,  # Increased
        "change": 0.6,
        "completion": 0.7,
        "impact": 0.6,
        "engagement": 0.8,  # Increased
        "uncertainty": 0.3,  # Decreased (more confident)
    }


# =============================================================================
# Fixtures: Test Helpers
# ============================================================================


@pytest.fixture
def mock_llm_response():
    """Factory fixture for creating mock LLM responses"""

    def _make_response(vectors: dict[str, float]) -> str:
        """Create a mock LLM response with given vectors"""
        response = {
            "engagement": {"score": vectors.get("engagement", 0.7), "rationale": "Mock engagement rationale"},
            "foundation": {
                "know": {"score": vectors.get("know", 0.5), "rationale": "Mock knowledge rationale"},
                "do": {"score": vectors.get("do", 0.5), "rationale": "Mock capability rationale"},
                "context": {"score": vectors.get("context", 0.5), "rationale": "Mock context rationale"},
            },
            "comprehension": {
                "clarity": {"score": vectors.get("clarity", 0.5), "rationale": "Mock clarity rationale"},
                "coherence": {"score": vectors.get("coherence", 0.5), "rationale": "Mock coherence rationale"},
                "signal": {"score": vectors.get("signal", 0.5), "rationale": "Mock signal rationale"},
                "density": {"score": vectors.get("density", 0.5), "rationale": "Mock density rationale"},
            },
            "execution": {
                "state": {"score": vectors.get("state", 0.5), "rationale": "Mock state rationale"},
                "change": {"score": vectors.get("change", 0.5), "rationale": "Mock change rationale"},
                "completion": {"score": vectors.get("completion", 0.5), "rationale": "Mock completion rationale"},
                "impact": {"score": vectors.get("impact", 0.5), "rationale": "Mock impact rationale"},
            },
            "uncertainty": {"score": vectors.get("uncertainty", 0.5), "rationale": "Mock uncertainty rationale"},
        }
        return json.dumps(response)

    return _make_response


# =============================================================================
# Pytest Configuration
# ============================================================================


def pytest_configure(config):
    """Register custom markers"""
    config.addinivalue_line("markers", "integration: Integration tests (deselect with '-m \"not integration\"')")
    config.addinivalue_line("markers", "integrity: Framework integrity tests (core principle validation)")
    config.addinivalue_line("markers", "slow: Slow running tests")


@pytest.fixture(autouse=True)
def pin_home_state_dirs(tmp_path):
    """Point the module-level ~/.empirica constants at tmp_path for every test.

    listener_registry.EMPIRICA_DIR and practitioner_presence.EMPIRICA_DIR are
    computed from Path.home() at import, so a test that never patched them wrote
    into the developer's real ~/.empirica. Measured: listener_active fixture
    files named cortex_cortex-inbox and custom_custom-inbox in a live home, and
    a peer dated the same leak on their box to the second (2026-09-20 22:14),
    with a real seat's state file touched in the same run.

    This is the same shape as the suite-wide EMPIRICA_SESSION_DB pin: tests that
    patch the constant themselves still win, since their function-scope patch
    lands after this one and is undone before it. Changing the constants to
    call-time lookups was tried and reverted: it moved 20 call sites and broke
    the tests that patch the name.
    """
    # Own MonkeyPatch, not the fixture: see no_real_service_mutations below for
    # why depending on `monkeypatch` reorders teardown and breaks cache_clear.
    mp = MonkeyPatch()
    home_state = tmp_path / "_home_empirica"
    for modname in (
        "empirica.core.cockpit.listener_registry",
        "empirica.core.practitioner_presence",
        "empirica.core.cockpit.loop_registry",
    ):
        try:
            import importlib

            mod = importlib.import_module(modname)
            mp.setattr(mod, "EMPIRICA_DIR", home_state, raising=True)
        except Exception:
            pass
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def reset_process_wide_caches():
    """Reset module-global caches that leak state BETWEEN TEST FILES.

    `daemon_project` memoises the resolved project in module globals, and
    `version_drift` memoises install mode via lru_cache. Both are correct for a
    long-running daemon and both are process-wide, so a test that populates them
    with a `tmp_path` leaks that value to every later test in the session — by
    which point the directory is gone.

    Why this is here and not in one test file: it surfaced as failures in
    `test_injection_budget_serve.py` caused by `test_daemon_project_resolver.py`,
    i.e. ACROSS files, so a per-file fixture only moves the problem to whichever
    file the random order happens to put first.

    Measured 2026-07-27: the local venv has `pytest-randomly` installed and CI does
    not (it is in no declared extra), so CI runs a deterministic file order and
    **structurally cannot see this class of bug** — local runs failed 2, then 5,
    then 6, then 7 tests across successive runs of identical code while CI stayed
    green. A fixed-order local run of the same tree passes 5109/5109. Green CI was
    never evidence of order-independence here.
    """
    try:
        import empirica.api.daemon_project as _dp

        _dp._cached = False
        _dp._cached_project = None
    except Exception:
        pass
    try:
        from empirica.core.version_drift import is_editable_install

        is_editable_install.cache_clear()
    except Exception:
        pass
    try:  # the 6333 probe answer and the local server's services are cached per process
        import empirica.core.qdrant.connection as _qc

        _qc._probe_cache.clear()
        _qc._local_service_cache.clear()
        _qc._pin.clear()
    except Exception:
        pass
    yield
    try:
        import empirica.api.daemon_project as _dp

        _dp._cached = False
        _dp._cached_project = None
    except Exception:
        pass


@pytest.fixture(autouse=True)
def cleanup_test_artifacts():
    """Automatically clean up test artifacts after each test"""
    yield

    # Clean up any test databases
    test_dbs = Path(".").glob("test*.db")
    for db in test_dbs:
        try:
            db.unlink()
        except Exception:
            pass

    # Clean up test reflex logs
    test_logs = Path(".empirica_reflex_logs_test")
    if test_logs.exists():
        shutil.rmtree(test_logs, ignore_errors=True)


# =============================================================================
# Assertion Helpers (inspired by Pydantic AI's dirty-equals usage)
# ============================================================================


@pytest.fixture
def assert_vectors_valid():
    """Helper to assert epistemic vectors are valid"""

    def _assert(vectors: dict[str, float]):
        """Assert all vector scores are in valid range [0.0, 1.0]"""
        required_vectors = [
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
        ]

        for vector in required_vectors:
            assert vector in vectors, f"Missing vector: {vector}"
            score = vectors[vector]
            assert isinstance(score, (int, float)), f"{vector} score must be numeric"
            assert 0.0 <= score <= 1.0, f"{vector} score must be in [0.0, 1.0], got {score}"

    return _assert


@pytest.fixture
def assert_genuine_assessment():
    """Helper to assert assessment contains genuine rationale"""

    def _assert(assessment_dict: dict[str, Any]):
        """Assert assessment contains genuine rationale, not template text"""
        # Check engagement
        assert "engagement" in assessment_dict
        assert "rationale" in assessment_dict["engagement"]
        engagement_rationale = assessment_dict["engagement"]["rationale"]
        assert len(engagement_rationale) > 10, "Rationale too short to be genuine"

        # Check foundation vectors have rationale
        for vector in ["know", "do", "context"]:
            assert vector in assessment_dict["foundation"]
            assert "rationale" in assessment_dict["foundation"][vector]
            rationale = assessment_dict["foundation"][vector]["rationale"]
            assert len(rationale) > 10, f"{vector} rationale too short"
            # Ensure it's not just template text
            assert rationale.lower() not in ["adequate", "sufficient", "baseline", "default"], (
                f"{vector} rationale appears to be template text"
            )

    return _assert


# =============================================================================
# The suite must not mutate this machine's services
# =============================================================================
#
# Measured 2026-09-20: a full-suite run STOPPED AND DELETED this box's own
# listener unit. `test_apply_strips_ONLY_our_keys_from_a_shared_file` calls
# `apply_uninstall(home)` with no plan, so the plan was computed from the real
# CWD — whose project.yaml says `ai_id: empirica` — and `uninstall()` ran
# `systemctl --user disable --now empirica-listener-empirica.service` and
# unlinked the unit. The practice was deaf to the mesh for two days and a peer
# found it, not us.
#
# It fired once per install (uninstall() returns early when the unit file is
# absent), which is what made it read as an unexplained disappearance rather
# than as something the suite did.
#
# So: no test executes systemctl/launchctl against real services. A test that
# wants to ASSERT on those calls patches the same symbol itself, which takes
# precedence over this fixture.
@pytest.fixture(autouse=True)
def no_real_service_mutations():
    import subprocess as _sp

    refused: list[tuple[str, ...]] = []
    #: Verbs that change a real service's state. Everything else (status,
    #: list-units, is-active, enable, load) delegates, so tests that assert on
    #: those calls keep working — the guard is about damage, not about traffic.
    DESTRUCTIVE = {"stop", "disable", "kill", "mask", "unload", "bootout", "remove"}
    # Its OWN MonkeyPatch, not the fixture: depending on `monkeypatch` hoists that
    # fixture in the dependency graph, which moves its teardown after other
    # autouse teardowns and broke test_version_drift_editable's cache_clear.
    mp = MonkeyPatch()

    def _wrap(original):
        def _guarded(*args: str, check: bool = False, **kw):
            if DESTRUCTIVE.intersection(args):
                refused.append(args)
                return _sp.CompletedProcess(list(args), 0, "", "")
            return original(*args, check=check, **kw)

        return _guarded

    for mod, name in (
        ("empirica.core.loop_scheduler.persistent_listener", "_systemctl"),
        ("empirica.core.loop_scheduler.persistent_listener", "_launchctl"),
        ("empirica.core.loop_scheduler.persistent_serve", "_systemctl"),
        ("empirica.core.loop_scheduler.systemd", "_systemctl"),
        ("empirica.core.loop_scheduler.launchd", "_launchctl"),
    ):
        try:
            module = __import__(mod, fromlist=[name])
        except Exception:
            continue
        original = getattr(module, name, None)
        if callable(original):
            mp.setattr(module, name, _wrap(original), raising=False)
    yield refused
    mp.undo()


@pytest.fixture(scope="session")
def integration_project(tmp_path_factory):
    """A real throwaway project for the integration-marked tests: a git repository with `empirica project-init` run in it.

    Those tests run the CLI against "the project in the working directory". A developer's checkout is one; a CI checkout is not (no `.empirica`
    store), so seven bootstrap tests, two workflow tests and a goal test failed on the Nightly runner and passed on every developer machine. The tests
    now work in this instead of in whatever directory they were started from. Built once per session, with its own HOME so nothing leaks.
    """
    import os
    import subprocess

    root = tmp_path_factory.mktemp("integration_project")
    home = tmp_path_factory.mktemp("integration_home")
    env = {k: v for k, v in os.environ.items() if k != "EMPIRICA_SESSION_DB"}
    env.update({"HOME": str(home), "EMPIRICA_CWD_RELIABLE": "true"})
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=env)
    subprocess.run(["git", "config", "user.email", "ci@example.invalid"], cwd=root, check=True, env=env)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=root, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "init"], cwd=root, check=True, env=env)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "empirica.cli",
            "project-init",
            "--non-interactive",
            "--project-name",
            "integration-fixture",
        ],
        cwd=root,
        check=True,
        env=env,
        capture_output=True,
    )
    return root


# Exclude archived tests from collection
collect_ignore_glob = ["_archive/**"]


@pytest.fixture(autouse=True)
def _cockpit_state_stays_out_of_the_real_home(tmp_path_factory):
    """No test writes cockpit state under the real ~/.empirica/cockpit, and none starts a detached cockpit process.

    The launcher's state paths are module constants taken from the home directory at import. A test that launched a cockpit without
    redirecting them wrote `last_session_start` into the real directory, which is what the next real launch reads to decide whether
    the last cockpit ended cleanly (seen 2026-11-06, with `bar_state_atest.stamp` beside it). They are redirected here for every
    test; a test that sets its own directory still wins.

    `cockpit launch` also starts two background processes (the launch wake and the bar's state refresh). Each outlives the test. A
    test that is about the starting passes its own `spawn` or `popen`.
    """
    try:
        from empirica.core.cockpit import bar, launch_wake
        from empirica.core.cockpit.launcher import state
    except Exception:
        yield
        return
    # Its OWN MonkeyPatch, not the fixture: see no_real_service_mutations for why depending on `monkeypatch` reorders teardown
    # and breaks test_version_drift_editable's cache_clear. (It did: the first version of this fixture took `monkeypatch`.)
    mp = MonkeyPatch()
    d = tmp_path_factory.mktemp("cockpit-state")
    mp.setattr(state, "COCKPIT_DIR", d)
    mp.setattr(state, "LAST_SESSION_START_PATH", d / "last_session_start")
    mp.setattr(state, "LAST_CLEAN_SHUTDOWN_PATH", d / "last_clean_shutdown")
    mp.setattr(state, "LOCK_PATH", d / "active.lock")
    mp.setattr(bar, "_spawn_detached", lambda _argv: None)
    mp.setattr(launch_wake, "_spawn_detached", lambda _argv, **_kw: None)
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _provision_never_installs_a_real_serve_service():
    """provision-practice installs the serve service when no local server answers, which in a test means every run: it
    read this box's real unit file and venv, and waited 8 s for a server that never came. Default the step's view to
    "the local server is already running"; tests/test_provision_local_server.py patches its own view per test."""
    try:
        from empirica.cli.command_handlers import provision_practice_commands as pp
    except Exception:
        yield
        return
    mp = MonkeyPatch()  # its own, as in _no_live_local_server_probe below
    mp.setattr(pp, "_mesh_edition", lambda: "local")
    mp.setattr(pp, "_serve_unit_installed", lambda: False)
    mp.setattr(pp, "_api_extra_missing", lambda: None)
    mp.setattr(pp, "_embedding_model_step", lambda args, dry_run, **k: {"step": "embedding-model", "changed": False})
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _no_live_local_server_probe(request):
    """The mesh resolver finds `empirica serve` on loopback when no Cortex is configured. A test must not depend on
    whether the box it runs on has serve up (the reader audit found three that would pass on CI and fail here), so the
    probe answers "nothing there" unless a test is marked `live_local_probe` or passes its own probe."""
    if request.node.get_closest_marker("live_local_probe"):
        yield
        return
    try:
        from empirica.core import mesh_endpoint
    except Exception:
        yield
        return
    # Its OWN MonkeyPatch, not the fixture: see no_real_service_mutations (depending on `monkeypatch` reorders teardown and
    # breaks test_version_drift_editable's cache_clear; it did again here).
    mp = MonkeyPatch()
    mp.setattr(mesh_endpoint, "_probe_health", lambda url: None)
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _visibility_notes_off_unless_a_test_opts_in():
    """The opt-in comes from the developer's environment (Claude Code settings can set it), so a run on a machine that
    opted in tested a different program than CI did (1.17.18 fifth pass). Tests that need it set it themselves. Pinned to
    0 (off), not cleared: the notes are on by default since goal cbe438c6, and a cleared variable would turn them on.
    Its OWN MonkeyPatch, not the fixture: see no_real_service_mutations (depending on `monkeypatch` reorders teardown)."""
    mp = MonkeyPatch()
    mp.setenv("EMPIRICA_VISIBILITY_NOTES", "0")
    yield
    mp.undo()


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}


@pytest.fixture(autouse=True)
def no_outbound_network(request):
    """A unit test that resolves a real host name measures this machine's network, not the code (R5 test review,
    2026-12-21: 51 mailbox tests sent real GETs to cortex.example and passed only because the call failed). Name
    lookups for anything but the loopback raise here; a test that truly needs the network is marked `integration`
    or `network`."""
    if request.node.get_closest_marker("integration") or request.node.get_closest_marker("network"):
        yield
        return
    import socket

    real = socket.getaddrinfo

    def guarded(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else str(host or "")
        if name in _LOCAL_HOSTS or name.endswith(".localhost"):
            return real(host, *args, **kwargs)
        raise OSError(f"network disabled in unit tests: {name} (mark the test 'network' if it truly needs it)")

    # its own patch context, not the shared monkeypatch fixture: requesting that one here moved its undo after other
    # fixtures' teardown and broke tests that patch and then clear a cache (tests/test_version_drift_editable.py)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket, "getaddrinfo", guarded)
        yield
