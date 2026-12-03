"""release.py --prepare checks the installed pre-push hook before it merges to main or builds (1.17.21 sweep).

A stale hook is a cheap precondition: refusing after the merge left the release on main with built artifacts and no
recovery line."""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

RELEASE_PY = Path(__file__).parent.parent / "scripts" / "release.py"


def test_the_hook_gate_runs_before_the_merge_to_main():
    spec = importlib.util.spec_from_file_location("release_script_hook_order", RELEASE_PY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    src = inspect.getsource(module.ReleaseManager.run_prepare)
    assert src.index("installed_hook_is_current") < src.index("ensure_main_branch()")
