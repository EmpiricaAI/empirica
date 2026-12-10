"""release.py --verify waits out PyPI's CDN instead of failing on it, and names republishing only when PyPI itself does not
list the version (goal 5d76e3d1; 1.18.3 needed two manual re-runs over about five minutes)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

RELEASE_PY = Path(__file__).resolve().parents[1] / "scripts" / "release.py"


def _manager():
    spec = importlib.util.spec_from_file_location("release_verify_under_test", RELEASE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rm = mod.ReleaseManager.__new__(mod.ReleaseManager)
    slept: list[int] = []
    rm._sleep = slept.append
    rm.PROPAGATION_SECONDS, rm.PROPAGATION_STEP = 180, 60
    return mod, rm, slept


def test_a_miss_that_propagates_passes_without_sleeping_for_real():
    _mod, rm, slept = _manager()
    answers = iter([(False, "absent"), (False, "absent"), (True, "simple index")])
    ok, detail, waited = rm._await_propagation(lambda: next(answers), "PyPI empirica")
    assert (ok, detail, waited) == (True, "simple index", 120) and slept == [60, 60]


def test_a_real_absence_stays_a_miss_after_the_window_and_unknown_is_not_retried():
    _mod, rm, slept = _manager()
    assert rm._await_propagation(lambda: (False, "absent"), "x")[:2] == (False, "absent") and len(slept) == 3
    _mod, rm, slept = _manager()
    assert rm._await_propagation(lambda: (None, "could not reach"), "x")[0] is None and slept == []


def test_the_json_api_tells_propagation_from_absence():
    mod, _rm, _s = _manager()
    lists = mod.ReleaseManager._pypi_json_lists
    assert lists(json.dumps({"info": {"version": "1.18.3"}, "releases": {}}), "1.18.3") is True
    assert lists(json.dumps({"info": {"version": "1.18.2"}, "releases": {"1.18.2": []}}), "1.18.3") is False
    assert lists(None, "1.18.3") is None and lists("not json", "1.18.3") is None


def test_republishing_is_named_only_when_pypi_itself_lacks_the_version():
    mod, _rm, _s = _manager()
    hint = mod.ReleaseManager._recovery_hint
    lag = hint(["PyPI empirica", "Install check (pip -U)"], True, "1.18.3")
    assert "Do NOT republish" in lag and "--local-artifacts" not in lag
    assert "--local-artifacts" in hint(["PyPI empirica"], False, "1.18.3")
    assert "--local-artifacts" in hint(["PyPI empirica", "Docker 1.18.3"], True, "1.18.3")  # Docker is not CDN lag


def test_an_unknown_check_never_suggests_republishing():
    mod, _rm, _s = _manager()
    hint = mod.ReleaseManager._recovery_hint(["PyPI empirica"], None, "1.18.4", unknown=True)
    assert "UNKNOWN" in hint and "--local-artifacts" not in hint


def test_the_wait_setting_survives_bad_values(monkeypatch):
    mod, _rm, _s = _manager()
    for raw, want in (("abc", 420), ("7.5", 7), ("", 420), ("0", 0), ("-5", 0), ("inf", 420), ("1e400", 420)):
        monkeypatch.setenv("EMPIRICA_VERIFY_PROPAGATION_SECONDS", raw)
        assert mod._env_seconds("EMPIRICA_VERIFY_PROPAGATION_SECONDS", 420) == want, raw


def test_unknown_pypi_beside_a_real_docker_miss_still_names_recovery():
    mod, _rm, _s = _manager()
    hint = mod.ReleaseManager._recovery_hint(["PyPI empirica", "Docker 1.18.4"], None, "1.18.4", unknown=True)
    assert "UNKNOWN" in hint and "--local-artifacts" in hint
