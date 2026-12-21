"""Every pytest marker the tests use is registered in the file pytest reads (1.20.2 release gate).

The repo has a pytest.ini, and pytest reads it INSTEAD of pyproject.toml's [tool.pytest.ini_options], so a marker declared only
in pyproject is unknown at run time: the gate printed 'Unknown pytest.mark.network' for the marker added with the network guard,
the same slip as live_local_probe before it. This fails the moment a test uses a marker that pytest.ini does not declare."""

from __future__ import annotations

import configparser
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent
BUILTIN = {
    "parametrize",
    "skip",
    "skipif",
    "xfail",
    "usefixtures",
    "filterwarnings",
    "asyncio",
    "anyio",
    "timeout",
}


def _registered() -> set[str]:
    cfg = configparser.ConfigParser()
    cfg.read(ROOT / "pytest.ini")
    lines = [ln.strip() for ln in cfg["pytest"]["markers"].splitlines() if ln.strip()]
    return {ln.split(":", 1)[0].strip() for ln in lines}


def test_every_marker_used_in_tests_is_declared_in_pytest_ini():
    used: dict[str, str] = {}
    pattern = re.compile(r"pytest\.mark\.([A-Za-z_][A-Za-z0-9_]*)")
    for path in (ROOT / "tests").rglob("*.py"):
        if path.name == Path(__file__).name:
            continue
        for name in pattern.findall(path.read_text(encoding="utf-8", errors="replace")):
            used.setdefault(name, str(path.relative_to(ROOT)))
    unknown = {n: f for n, f in used.items() if n not in BUILTIN and n not in _registered()}
    assert not unknown, f"markers used but not declared in pytest.ini (pytest ignores pyproject's list): {unknown}"


def test_pyprojects_marker_list_is_a_subset_of_pytest_inis():
    """pyproject's list is dead while pytest.ini exists: it must not name a marker pytest.ini lacks, or it misleads."""
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"][
        "markers"
    ]
    in_pyproject = {m.split(":", 1)[0].strip() for m in declared}
    assert in_pyproject <= _registered(), sorted(in_pyproject - _registered())
