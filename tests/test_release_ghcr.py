"""Releases are also published to GitHub's registry, as ghcr.io/empiricaai/empirica (goal cf639e11, David yes 2026-12-22). Docker Hub's
nubaeon/empirica stays, and a problem at the new registry must not reach it: the images are copied after they are up there."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import types
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
JOB = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())["jobs"]["docker"]
STEPS = JOB["steps"]


def _release_script():
    spec = importlib.util.spec_from_file_location("release_ghcr_under_test", ROOT / "scripts" / "release.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _index(name: str) -> int:
    return next(i for i, s in enumerate(STEPS) if s.get("name") == name)


def test_every_tag_docker_hub_gets_is_copied_to_github_after_it():
    pushed = {
        t.strip()
        for s in STEPS
        for t in str(s.get("with", {}).get("tags", "")).splitlines()
        if t.strip().startswith("nubaeon/")
    }
    copy = STEPS[_index("Copy the images to GitHub's registry")]
    tags = re.search(r"for tag in (.+); do", copy["run"])
    assert tags
    copied = {t.strip('"').replace("${VERSION}", "${{ steps.ver.outputs.version }}") for t in tags[1].split()}
    assert {f"nubaeon/empirica:{t}" for t in copied} == pushed and len(pushed) == 3
    assert _index("Copy the images to GitHub's registry") > max(
        _index("Build + push Debian"), _index("Build + push Alpine")
    )


def test_the_job_may_write_packages_and_signs_in_with_its_own_token():
    assert JOB["permissions"] == {"contents": "read", "packages": "write"}
    login = STEPS[_index("GitHub registry login")]["with"]
    assert login["registry"] == "ghcr.io" and "secrets.GITHUB_TOKEN" in login["password"]
    assert _index("GitHub registry login") > _index("Build + push Alpine")  # a refused login cannot stop Docker Hub


# ── --verify asks whether anyone can pull it ────────────────────────────────────────────────────────────────────────


def _registry(monkeypatch, token, manifest, images: dict[str, bytes] | None = None):
    """The registry's two answers in turn: a status, or an exception for an unreachable host."""

    def urlopen(request, timeout=None):
        url = request if isinstance(request, str) else request.full_url
        answer = token if "/token?" in url else manifest
        if isinstance(answer, Exception):
            raise answer
        if answer != 200:
            raise urllib.error.HTTPError(url, answer, "no", {}, None)  # type: ignore[arg-type]
        if "/token?" not in url:
            assert not isinstance(request, str) and request.get_header("Authorization") == "Bearer anon"
        if "/token?" in url:
            return io.BytesIO(json.dumps({"token": "anon"}).encode())
        return io.BytesIO((images or {}).get(url.rsplit("/", 1)[1], b"same"))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)


@pytest.mark.parametrize(
    ("token", "manifest", "ok", "says"),
    [
        (200, 200, True, "present"),
        (200, 404, False, "not found"),
        (403, 403, False, "private"),  # what ghcr.io answers for a package that is private or was never pushed
        (401, 401, False, "private"),
        (OSError("no route"), 200, None, "UNKNOWN"),
        (200, OSError("no route"), None, "UNKNOWN"),
        (500, 200, None, "UNKNOWN"),
        (200, 503, None, "UNKNOWN"),
    ],
)
def test_the_public_pull_check(monkeypatch, token, manifest, ok, says):
    mod = _release_script()
    _registry(monkeypatch, token, manifest)
    got, detail = mod.ReleaseManager._ghcr_tag("1.20.4")
    assert got is ok and says in detail


def test_latest_has_to_be_the_same_image_as_the_version(monkeypatch):
    mod = _release_script()
    _registry(monkeypatch, 200, 200, {"latest": b"old"})
    assert mod.ReleaseManager._ghcr_tag("latest", "1.20.4") == (False, "not the same image as 1.20.4")
    _registry(monkeypatch, 200, 200)
    assert mod.ReleaseManager._ghcr_tag("latest", "1.20.4") == (True, "the same image as 1.20.4")


@pytest.mark.parametrize(
    ("missing", "landed", "unknown", "republish"),
    [
        (["GitHub registry 1.20.4-alpine"], True, False, False),
        (["PyPI empirica", "GitHub registry 1.20.4"], True, False, False),  # PyPI's index lags, the package is private
        (["PyPI empirica", "GitHub registry 1.20.4"], None, True, False),  # PyPI could not be asked
        (["Homebrew tap", "GitHub registry 1.20.4"], True, False, True),  # the tap can be repaired by republishing
    ],
)
def test_the_new_registry_never_turns_the_advice_into_republishing(missing, landed, unknown, republish):
    hint = _release_script().ReleaseManager._recovery_hint(missing, landed, "1.20.4", unknown=unknown)
    assert ("--local-artifacts" in hint) is republish and "do NOT republish for it" in hint
    copied = hint.split("for tag in ")[1].split(";")[0].split()
    assert copied == [n.rsplit(" ", 1)[1] for n in missing if n.startswith("GitHub")]


def _verify(monkeypatch, capsys, ghcr) -> tuple[bool, str]:
    """run_verify with every other channel answering 'landed': (did it pass, what it printed)."""
    mod = _release_script()
    rm = mod.ReleaseManager.__new__(mod.ReleaseManager)
    rm.repo_root = ROOT
    rm.read_version = lambda: "1.20.4"
    rm._verify_install_closure = lambda v: (True, "resolves")
    rm._ghcr_tag = ghcr
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: _Page(b"empirica-1.20.4 1.20.4"))
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="2"))
    try:
        rm.run_verify()
        passed = True
    except SystemExit:
        passed = False
    return passed, capsys.readouterr().out


class _Page(io.BytesIO):
    status = 200


def test_verify_asks_for_both_images(monkeypatch, capsys):
    asked = []
    passed, out = _verify(monkeypatch, capsys, lambda tag, same_as: asked.append((tag, same_as)) or (True, "present"))
    assert passed and asked == [("1.20.4", None), ("1.20.4-alpine", None), ("latest", "1.20.4")]
    assert "All 9 channels" in out


def test_a_private_package_fails_verify_and_is_not_answered_with_republishing(monkeypatch, capsys):
    passed, out = _verify(monkeypatch, capsys, lambda tag, same_as: (False, "private"))
    assert not passed
    assert "do NOT republish" in out and "public once" in out and "--local-artifacts" not in out


def test_an_unreachable_registry_fails_verify_without_republishing(monkeypatch, capsys):
    passed, out = _verify(monkeypatch, capsys, lambda tag, same_as: (None, "UNKNOWN"))
    assert not passed and "--local-artifacts" not in out and "re-run --verify" in out
