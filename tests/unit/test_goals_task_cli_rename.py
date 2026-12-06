"""
CLI surface regression test for the subtask→task rename (clean break).

Pins:
1. New verbs (goals-add-task, goals-complete-task, goals-get-tasks) are
   registered in the parser.
2. Old verbs (goals-add-subtask, goals-complete-subtask, goals-get-subtasks)
   are GONE — invoking them prints argparse's "invalid choice" error.
3. --task-id is the canonical flag; --subtask-id no longer exists on
   goals-complete-task.
4. The singular aliases those verbs once had are gone too (removed in 1.18.0, goal 17a05c2f).

The clean-break decision means no backward-compat shim — old verbs are not
deprecated, they're removed.
"""

import subprocess
import sys


def _run(args: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(
        [sys.executable, "-m", "empirica.cli", *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return p.returncode, p.stdout, p.stderr


class TestNewVerbsRegistered:
    def test_goals_add_task_help_works(self):
        rc, out, _err = _run(["goals-add-task", "--help"])
        assert rc == 0
        assert "goals-add-task" in out
        assert "--goal-id" in out
        assert "--description" in out

    def test_goals_complete_task_help_works(self):
        rc, out, _err = _run(["goals-complete-task", "--help"])
        assert rc == 0
        assert "goals-complete-task" in out
        assert "--task-id" in out
        assert "--evidence" in out

    def test_goals_get_tasks_help_works(self):
        rc, out, _err = _run(["goals-get-tasks", "--help"])
        assert rc == 0
        assert "goals-get-tasks" in out
        assert "--goal-id" in out


class TestOldVerbsRemoved:
    def test_goals_add_subtask_is_gone(self):
        rc, _out, err = _run(["goals-add-subtask", "--help"])
        assert rc != 0
        assert "invalid choice: 'goals-add-subtask'" in err

    def test_goals_complete_subtask_is_gone(self):
        rc, _out, err = _run(["goals-complete-subtask", "--help"])
        assert rc != 0
        assert "invalid choice: 'goals-complete-subtask'" in err

    def test_goals_get_subtasks_is_gone(self):
        rc, _out, err = _run(["goals-get-subtasks", "--help"])
        assert rc != 0
        assert "invalid choice: 'goals-get-subtasks'" in err


class TestSubtaskIdFlagRemoved:
    def test_complete_task_rejects_subtask_id_flag(self):
        rc, _out, err = _run(
            [
                "goals-complete-task",
                "--subtask-id",
                "deadbeef",
                "--evidence",
                "should not work",
            ]
        )
        assert rc != 0
        # argparse reports the missing-required first, but the --subtask-id flag
        # must NOT have been silently accepted as --task-id (clean break, no alias).
        assert "required" in err and "--task-id" in err

    def test_complete_task_requires_task_id(self):
        rc, _out, err = _run(["goals-complete-task"])
        assert rc != 0
        assert "--task-id" in err


class TestSingularAliasesRemoved:
    def test_the_singular_task_aliases_are_invalid_choices(self):
        for alias in ("goal-add-task", "goal-complete-task"):
            rc, _out, err = _run([alias, "--help"])
            assert rc != 0
            assert "invalid choice" in err or "was removed in 1.18.0" in err  # the 1.18.0 hint names the replacement


# The "silent success on phantom UUID" regression is pinned at the repo
# layer by tests/unit/test_subtask_resolve_validation.py:
#   - test_update_returns_false_for_nonexistent_full_uuid
#   - test_update_returns_false_for_nonexistent_partial
# That's the contract that matters — the CLI handler just propagates the
# repo return. A CLI-level integration test is too environment-dependent
# (CWD, session DB presence, conftest fixture interactions) to be
# reliable across local + CI runners. If the contract above holds, the
# silent-success bug cannot recur.
