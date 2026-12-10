"""A 'shipped' reply must not name a commit the peer cannot fetch (forecast pass 2026-12-10: a commit was reported shipped
to a peer before it reached origin)."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from empirica.cli.command_handlers import mailbox_commands as mc


def _never(*_a, **_k):
    raise AssertionError("nothing may be sent")


def test_a_shipped_reply_naming_an_unpushed_commit_is_refused_before_anything_is_sent(capsys):
    args = SimpleNamespace(parent_id="prop_x", summary="done", result="shipped", commit_sha="abc1234")
    rc = mc.handle_mailbox_reply_command(
        args, _resolve_cortex_creds=_never, _http_post=_never, _commit_on_remote=lambda sha: False
    )
    assert rc == 1 and "on no remote branch" in capsys.readouterr().err


def test_pushed_unknown_or_not_shipped_is_not_refused():
    assert mc._unpushed_refusal("shipped", "abc", lambda s: True) is None
    assert mc._unpushed_refusal("shipped", "abc", lambda s: None) is None  # another repository's commit: cannot tell
    assert mc._unpushed_refusal("failed", "abc", lambda s: False) is None
    assert mc._unpushed_refusal(None, None, lambda s: False) is None
    assert mc._unpushed_refusal(None, "abc", lambda s: False)  # result defaults to shipped


def test_the_git_probe_reads_this_repository(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"],
        check=True,
        capture_output=True,
    )
    sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert mc._default_commit_on_remote(sha) is None  # no remote at all: peers read this repository directly
    assert mc._default_commit_on_remote("0" * 40) is None  # not a commit here
    subprocess.run(["git", "remote", "add", "origin", str(tmp_path / "nowhere.git")], check=True, capture_output=True)
    assert mc._default_commit_on_remote(sha) is False  # a remote exists and holds no branch with it


def test_no_close_sends_no_sha_so_nothing_is_checked(capsys):
    from types import SimpleNamespace

    args = SimpleNamespace(parent_id="prop_x", summary="q", result="shipped", commit_sha="abc1234", no_close=True)
    rc = mc.handle_mailbox_reply_command(
        args, _resolve_cortex_creds=lambda: (None, None), _commit_on_remote=lambda sha: False
    )
    assert rc == 1 and "no remote branch" not in capsys.readouterr().err  # it got past the check (stopped at sign-in)
