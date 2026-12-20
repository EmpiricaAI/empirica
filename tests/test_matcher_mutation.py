"""Each registered matcher's near-miss test catches a loosened matcher (goal bcfa8412, from 3fcde812 task 3).

test_matcher_inventory.py requires every keyword-list matcher to name a near-miss test. This checks the test bites: every
keyword of the matcher is loosened the way its use reads it (a prefix match loses its last character, a suffix match its
first, a substring match its last), so the matcher fires on more text, and the registered near-miss test must then fail.
A test that still passes guards nothing against the failure class it was registered for.

The mutants run on a copy of the package under a temporary folder, never the working tree: the tree is live code for every
session on the machine. One copy; each mutant is written, its test run, the original restored. The integration marker keeps
it out of per-push CI; the nightly job and ``release.py --prepare`` run it (about 30 s).
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_matcher_inventory import NEAR_MISS_TESTS, ROOT


def matcher_forms(source: str, const: str) -> set[str]:
    """How ``const`` is matched in ``source``: 'substring', 'startswith', 'endswith'."""
    forms = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.GeneratorExp)
            and node.generators
            and isinstance(node.generators[0].iter, ast.Name)
            and node.generators[0].iter.id == const
            and isinstance(node.elt, ast.Compare)
            and any(isinstance(op, ast.In) for op in node.elt.ops)
        ):
            forms.add("substring")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("startswith", "endswith")
            and node.args
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id == const
        ):
            forms.add(node.func.attr)
    return forms


def loosen(keyword: str, form: str) -> str:
    """A shorter keyword that the given form matches wherever it matched the original, and on more text besides."""
    if len(keyword) < 2:
        return keyword
    return keyword[1:] if form == "endswith" else keyword[:-1]


def mutate(source: str, const: str, form: str) -> str | None:
    """``source`` with every string in the module-level ``const`` loosened for ``form``; None when nothing changes."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) == 1 and isinstance(targets[0], ast.Name) and targets[0].id == const:
            elts = [
                e for e in getattr(node.value, "elts", []) if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
            out, changed = source, False
            for e in sorted(elts, key=lambda e: (e.lineno, e.col_offset), reverse=True):
                new = loosen(e.value, form)
                if new == e.value or e.end_lineno is None or e.end_col_offset is None:
                    continue
                start = offsets[e.lineno - 1] + e.col_offset
                end = offsets[e.end_lineno - 1] + e.end_col_offset
                out, changed = out[:start] + repr(new) + out[end:], True
            return out if changed else None
    return None


# ── fast controls on the mutation itself ──────────────────────────────────────────────────────────────────────────────


def test_loosening_follows_the_match_form():
    src = 'EXT = (".md", ".txt")\nPRE = ["git ", "gh "]\ndef a(p):\n    return p.endswith(EXT)\ndef b(c):\n    return c.startswith(PRE)\n'
    assert matcher_forms(src, "EXT") == {"endswith"} and matcher_forms(src, "PRE") == {"startswith"}
    assert "EXT = ('md', 'txt')" in mutate(src, "EXT", "endswith")
    assert "PRE = ['git', 'gh']" in mutate(src, "PRE", "startswith")
    assert mutate('X = ("a", "b")\n', "X", "substring") is None  # nothing to shorten


#: Registered matchers no length mutation can loosen, each with why. Their near-miss tests stand without a mutant.
NOT_MUTATED: dict[str, str] = {
    "empirica/plugins/claude-code-integration/hooks/sentinel-gate.py:_TIER1_WRITE_OPTIONS": (
        "the keyword is the receiver, option.startswith(flag) (an argparse abbreviation), so a shorter keyword narrows it"
    ),
}


def test_every_registered_matcher_has_a_form_the_mutator_reads():
    for key in NEAR_MISS_TESTS:
        path, _, const = key.partition(":")
        if key in NOT_MUTATED:
            continue
        assert matcher_forms((ROOT / path).read_text(), const), f"{key}: no form found; the mutator would test nothing"
    assert set(NOT_MUTATED) <= set(NEAR_MISS_TESTS), "NOT_MUTATED names only registered matchers"


# ── the mutation run ───────────────────────────────────────────────────────────────────────────────────────────────────

_RUNNER = (
    "import sys\n"
    "sys.meta_path = [f for f in sys.meta_path if '__editable__' not in (getattr(f, '__module__', '') or '') "
    "and 'editable' not in type(f).__name__.lower()]\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import pytest\n"
    "sys.exit(pytest.main(['-q', '-x', '-p', 'no:cacheprovider', '-o', 'addopts=', sys.argv[2]]))\n"
)


def _run(copy: Path, node: str) -> int:
    """The test's exit code in the copy (0 passed, 1 failed; anything else is not a verdict). The editable install would
    send ``import empirica`` back to the working tree, so its finder is dropped and the copy put first."""
    r = subprocess.run(
        [sys.executable, "-c", _RUNNER, str(copy), node], cwd=copy, capture_output=True, text=True, timeout=300
    )
    return r.returncode


@pytest.mark.integration
def test_each_near_miss_test_fails_when_its_matcher_is_loosened(tmp_path):
    copy = tmp_path / "repo"
    shutil.copytree(ROOT / "empirica", copy / "empirica", ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "tests").mkdir()
    for name in ("__init__.py", "conftest.py"):
        shutil.copy2(ROOT / "tests" / name, copy / "tests" / name)
    for ref in set(NEAR_MISS_TESTS.values()):
        shutil.copy2(ROOT / ref.partition("::")[0], copy / ref.partition("::")[0])
    shutil.copy2(ROOT / "pyproject.toml", copy / "pyproject.toml")

    survivors, unclear = [], []
    for key, ref in sorted(NEAR_MISS_TESTS.items()):
        if key in NOT_MUTATED:
            continue
        path, _, const = key.partition(":")
        target = copy / path
        original = target.read_text()
        assert _run(copy, ref) == 0, (
            f"positive control: {ref} fails on the unmutated copy, so no mutant verdict can be read"
        )
        for form in sorted(matcher_forms(original, const)):
            mutant = mutate(original, const, form)
            if mutant is None:
                continue
            target.write_text(mutant)
            try:
                code = _run(copy, ref)
            finally:
                target.write_text(original)
            if code == 0:
                survivors.append(f"{key} ({form}): {ref} still passes")
            elif code != 1:
                unclear.append(f"{key} ({form}): exit {code}")
    assert not unclear, f"mutant runs that gave no verdict (collection or usage errors): {unclear}"
    assert not survivors, (
        "near-miss test(s) that do not catch a loosened matcher: add the nearest text the shorter keyword would wrongly match "
        f"(it fires now, so the test must assert it does not): {survivors}"
    )
