"""doctor lists processes a test or a trial left running, and nothing it cannot prove (goal efbfc91f, asked by ecodex)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from empirica.cli.command_handlers.doctor import PASS, WARN, _orphaned_processes, check_leftover_processes

pytestmark = pytest.mark.skipif(not Path("/proc/self/exe").exists(), reason="needs /proc")

SECRET = "ghp_" + "a1B2" * 9


def proc(**more) -> dict:
    return {
        "pid": 1, "name": "x", "age_days": 3.0, "children": 0, "command": "x", "cwd": "/home/p", "exe": "/usr/bin/x", "from_test": False,
    } | more  # fmt: skip


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"cwd": "/home/p/run (deleted)"}, "folder is gone"),
        ({"exe": "/home/p/code/target/debug/x (deleted)"}, "built for a trial"),
        ({"exe": "/tmp/try/x (deleted)"}, "built for a trial"),
        ({"from_test": True}, "test run started it"),
    ],
)
def test_each_proven_kind_is_listed_with_its_reason(more, why):
    found = check_leftover_processes([proc(**more), proc()])
    assert found.status == WARN and why in found.detail and len(found.data["left"]) == 1


@pytest.mark.parametrize(
    "more", [{}, {"exe": "/usr/lib/firefox/firefox (deleted)"}, {"exe": "/home/p/.local/bin/x (deleted)"}]
)
def test_a_service_and_a_program_that_was_only_updated_are_not(more):
    assert check_leftover_processes([proc(**more)]).status == PASS


def test_a_credential_in_a_command_is_not_printed():
    found = check_leftover_processes([proc(from_test=True, command=f"x --token {SECRET}")])
    assert SECRET not in found.detail and SECRET not in str(found.data)


def test_the_longest_running_come_first_and_the_rest_are_counted():
    found = check_leftover_processes([proc(pid=n, age_days=float(n), from_test=True) for n in range(1, 9)])
    assert (
        found.detail.index("pid 8 ") < found.detail.index("pid 4 ")
        and "pid 3 " not in found.detail
        and "+3 more" in found.detail
    )


@pytest.fixture
def orphan(tmp_path):
    """Starts a real process whose parent ends at once; returns its pid."""
    started = []

    def start(folder: Path, program: str = sys.executable, **env) -> int:
        script = (
            "import subprocess, sys; p = subprocess.Popen(sys.argv[1:], start_new_session=True, stdin=subprocess.DEVNULL, "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(p.pid)"
        )
        plain = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"} | env
        sleeper = [program, "120"] if program != sys.executable else [program, "-c", "import time; time.sleep(120)"]
        said = subprocess.run(
            [sys.executable, "-c", script, *sleeper], cwd=folder, env=plain, capture_output=True, text=True, check=True
        )
        started.append(int(said.stdout))
        for _ in range(100):  # until the kernel has given it its new parent
            if any(p["pid"] == started[-1] for p in _orphaned_processes(0)):
                return started[-1]
            time.sleep(0.05)
        pytest.skip("orphans here go to neither pid 1 nor a systemd")

    yield start
    for pid in started:
        subprocess.run(["kill", str(pid)], capture_output=True)


def _listed(older_than: float = 0) -> dict[int, str]:
    found = check_leftover_processes(older_than=older_than)
    return {p["pid"]: p["why"] for p in (found.data or {}).get("left", [])}


def test_real_processes(orphan, tmp_path):
    gone, stays, builds = tmp_path / "gone", tmp_path / "stays", Path("/tmp") / f"eb-left-{os.getpid()}"
    for folder in (gone, stays, builds):
        folder.mkdir()
    shutil.copy(shutil.which("sleep") or "/bin/sleep", builds / "trial")
    in_gone, fine, from_test = orphan(gone), orphan(stays), orphan(stays, PYTEST_CURRENT_TEST="x")
    trial = orphan(stays, str(builds / "trial"))
    shutil.rmtree(gone)
    shutil.rmtree(builds)
    listed = _listed()
    assert "folder" in listed[in_gone] and "test run" in listed[from_test] and "trial" in listed[trial]
    assert fine not in listed
    assert not {in_gone, from_test, trial} & set(_listed(older_than=3600)), "young ones are nobody's leftovers yet"
