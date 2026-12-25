"""provision-practice called a Forgejo backup wired when the repository did not exist (support, 2026-12-25, goal 97885374).

Run against real git repositories: a folder stands in for the server."""

from __future__ import annotations

import re
import shlex
import subprocess

import pytest

from empirica.cli.command_handlers import provision_practice_commands as ppc


def _git(folder, *args):
    return subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True)


@pytest.fixture
def practice(tmp_path, monkeypatch):
    """(practice folder, server folder, the empirica commands run; set ``push`` to make sync-push fail)"""
    lab, server = tmp_path / "my lab", tmp_path / "server"
    lab.mkdir()
    (server / "ada").mkdir(parents=True)
    _git(lab, "init", "-q")
    ran, real = [], ppc._run
    ran_push = {"ok": (True, "")}

    def run(cmd, cwd, dry_run, env=None):
        if cmd[0] != "empirica":
            return real(cmd, cwd, dry_run)
        ran.append(cmd[1])
        return ran_push["ok"] if cmd[1] == "sync-push" else (True, "")

    monkeypatch.setattr(ppc, "_run", run)
    return lab, server, ran, ran_push


def test_a_repository_that_is_not_there_is_no_backup_and_nothing_is_wired(practice):
    lab, server, ran, _push = practice
    ok, err = ppc._wire_forgejo(lab, "lab", "ada", str(server), False)
    assert ok is False and err and "no backup confirmed" in err and str(server / "ada" / "lab.git") in err
    assert ran == [] and _git(lab, "remote").stdout == ""


def test_the_command_the_error_names_is_one_the_parser_takes(practice):
    from empirica.cli.cli_core import create_argument_parser

    lab, server, _ran, _push = practice
    err = ppc._wire_forgejo(lab, "lab", "ada", str(server), False)[1] or ""
    command = re.search(r"`empirica (.+?)`", err)
    assert command
    parsed = create_argument_parser().parse_args(shlex.split(command[1]))
    assert parsed.command == "forgejo-publish" and parsed.path == str(lab)
    # Cortex creates nothing for a project it has on record as published, and answers ok; only --rotate creates again
    assert (
        "--rotate" in err and create_argument_parser().parse_args([*shlex.split(command[1]), "--rotate"]).rotate is True
    )


def test_a_repository_that_is_there_is_wired_and_running_again_changes_nothing(practice):
    lab, server, ran, _push = practice
    _git(server, "init", "-q", "--bare", "ada/lab.git")  # empty, as a new one is
    for _ in range(2):
        assert ppc._wire_forgejo(lab, "lab", "ada", str(server), False) == (True, None)
    assert _git(lab, "remote").stdout.split() == ["forgejo"] and ran[:3] == ["sync-config", "sync-config", "sync-push"]


def test_a_remote_wired_earlier_to_nothing_is_said(practice):
    """What the old version left behind: running it again must not call it ready either."""
    lab, server, ran, _push = practice
    _git(lab, "remote", "add", "forgejo", str(server / "ada" / "gone.git"))
    ok, err = ppc._wire_forgejo(lab, "lab", "ada", str(server), False)
    assert ok is False and "gone.git" in (err or "") and ran == []


def test_a_first_push_that_fails_is_said(practice):
    lab, server, _ran, push = practice
    _git(server, "init", "-q", "--bare", "ada/lab.git")
    token = "tok" + "Zq81kfPw02Xy"
    push["ok"] = (False, f'{{"remote_url": "https://{token}@git.example/x.git", "error": "remote rejected"}}')
    ok, err = ppc._wire_forgejo(lab, "lab", "ada", str(server), False)
    assert ok is False and err and "remote rejected" in err and token not in err


def test_a_dry_run_asks_no_server(practice, monkeypatch):
    lab, server, _ran, _push = practice
    monkeypatch.setattr(ppc, "_remote_answers", lambda *a: pytest.fail("asked the server"))
    assert ppc._wire_forgejo(lab, "lab", "ada", str(server), True)[0] is True


def test_a_password_in_the_address_is_not_repeated(practice):
    lab, _server, _ran, _push = practice
    secret = "s3cr3t" + "Zq81kfPw02"
    err = ppc._wire_forgejo(lab, "lab", "ada", f"http://ada:{secret}@127.0.0.1:9", False)[1] or ""
    assert "no backup confirmed" in err and secret not in err


def test_the_new_practice_is_set_up_and_not_the_one_that_asked(tmp_path, monkeypatch):
    """A session with an open transaction sets up another practice: the settings and the notes were the caller's."""
    import json
    import os
    import sys

    from empirica.utils import session_resolver as sr

    home, server = tmp_path / "home", tmp_path / "server"
    binary = tmp_path / "bin" / "empirica"
    binary.parent.mkdir()
    binary.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m empirica.cli.cli_core "$@"\n')
    binary.chmod(0o755)
    practices = {}
    for name in ("caller", "fresh"):
        root = practices[name] = tmp_path / name
        (root / ".empirica").mkdir(parents=True)
        (root / ".empirica" / "project.yaml").write_text(f"name: {name}\nai_id: {name}\n")
        _git(root, "init", "-q")
        for key, value in (("user.email", "t@example.invalid"), ("user.name", "t")):
            _git(root, "config", key, value)
        _git(root, "commit", "-q", "--allow-empty", "-m", "c")
        _git(root, "notes", f"--ref=empirica/findings/{name}", "add", "-m", json.dumps({"finding_id": name}), "HEAD")
        _git(tmp_path, "init", "-q", "--bare", str(server / "ada" / f"{name}.git"))
    _git(practices["caller"], "remote", "add", "forgejo", str(server / "ada" / "caller.git"))
    (home / ".empirica" / "instance_projects").mkdir(parents=True)
    (home / ".empirica" / "instance_projects" / "seat.json").write_text(
        json.dumps({"project_path": str(practices["caller"])})
    )
    transaction = {"status": "open", "transaction_id": "t", "session_id": "s", "project_path": str(practices["caller"])}
    (practices["caller"] / ".empirica" / "active_transaction_seat.json").write_text(json.dumps(transaction))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("EMPIRICA_INSTANCE_ID", "seat")
    monkeypatch.setenv("PYTHONPATH", str(ppc.Path(sr.__file__).parents[2]))
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("EMPIRICA_CWD_RELIABLE", raising=False)

    assert ppc._wire_forgejo(practices["fresh"], "fresh", "ada", str(server), False) == (True, None)
    pushed = {n: _git(server / "ada" / f"{n}.git", "for-each-ref", "--format=%(refname)").stdout for n in practices}
    assert "refs/notes/empirica/findings/fresh" in pushed["fresh"] and pushed["caller"] == ""


def test_the_check_uses_the_ssh_command_a_person_configured(practice, monkeypatch):
    lab, _server, _ran, _push = practice
    seen = []
    real = subprocess.run
    monkeypatch.setattr(ppc.subprocess, "run", lambda cmd, **k: seen.append((cmd, k.get("env"))) or real(cmd, **k))
    for name in ("GIT_SSH", "GIT_SSH_COMMAND"):
        monkeypatch.delenv(name, raising=False)
    ppc._remote_answers("./nothing", lab)
    _git(lab, "config", "core.sshCommand", "ssh -i backup_key")
    ppc._remote_answers("./nothing", lab)
    asked = [env.get("GIT_SSH_COMMAND") for cmd, env in seen if cmd[:2] == ["git", "ls-remote"]]
    assert asked == ["ssh -o BatchMode=yes -o ConnectTimeout=10", None]


def test_a_token_alone_in_the_address_is_not_repeated(practice):
    lab, _server, _ran, _push = practice
    token = "tok" + "Zq81kfPw02Xy"
    err = ppc._wire_forgejo(lab, "lab", "ada", f"http://{token}@127.0.0.1:9", False)[1] or ""
    assert "no backup confirmed" in err and token not in err
