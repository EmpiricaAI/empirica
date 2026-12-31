"""Leftovers of the 1.20.10 review: the check ran on the server only, and a token as the name in an address stayed readable."""

from __future__ import annotations

import json
import time
from argparse import Namespace

import pytest

from empirica.cli.command_handlers import mailbox_commands as mc
from empirica.core.orchestration.leak_guard import LOOSE, find_secrets
from empirica.core.redaction import REDACTED, redact_secrets

TOKEN = "abcd1234" * 5
BAD = f"clone it from https://{TOKEN}@github.com/a/b"


def _never(*_a, **_k):
    raise AssertionError("something was sent")


@pytest.mark.parametrize("where", ["title", "summary", "payload"])
def test_send_and_reply_refuse_before_anything_is_sent(where, capsys):
    text = {"title": "t", "summary": "s", "payload": None}
    text[where] = json.dumps({"x": BAD}) if where == "payload" else BAD
    send = Namespace(to=["o.t.p"], source_claude="o.t.me", type=None, output="json", **text)
    assert mc.handle_mailbox_send_command(send, _resolve_cortex_creds=lambda: ("http://c", "k"), _http_post=_never) == 1
    out = capsys.readouterr()
    assert json.loads(out.out)["ok"] is False and where in out.err and TOKEN not in out.err + out.out

    reply = Namespace(
        parent_id="prop_x",
        source_claude="o.t.me",
        target_claudes="o.t.p",
        type=None,
        no_close=True,
        output="json",
        **text,
    )
    code = mc.handle_mailbox_reply_command(
        reply,
        _resolve_cortex_creds=lambda: ("http://c", "k"),
        _http_post=_never,
        _fetch_parent=lambda *_a: {"title": "q", "source_claude": "o.t.p"},
    )
    out = capsys.readouterr()
    assert code == 1 and "nothing was sent" in out.err and where in out.err and TOKEN not in out.err + out.out


@pytest.mark.parametrize("end", ["", ":", ":x-oauth-basic"])
def test_a_token_as_the_name_is_masked(end):
    assert redact_secrets(f"https://{TOKEN}{end}@h.org/a") == f"https://{REDACTED}@h.org/a"


@pytest.mark.parametrize("name", ["alice", "contoso-engineering-team"])
def test_an_account_stays_readable(name):
    assert redact_secrets(f"https://{name}@h.org/a") == f"https://{name}@h.org/a"


@pytest.mark.parametrize("before", ["", "key:\n", "a\t", "\r\n", "Schlüssel ü\n", "the key:\\n", "鍵は", "키"])
@pytest.mark.parametrize("wrap", [lambda t: {"body": t}, lambda t: {"a": [{"b": t}]}, lambda t: {t: 1}])
def test_a_key_anywhere_in_a_payload_is_seen(before, wrap):
    from empirica.core.orchestration.leak_guard import refusal

    key = "ctx_acme_adm_" + "ab12" * 8
    said = refusal("t", "s", wrap(before + key))
    assert said and "payload" in said and key not in said
    assert refusal("t", "s", wrap(before + "nothing")) is None


def test_a_reason_and_a_commit_are_checked_too(capsys):
    creds = {"_resolve_cortex_creds": lambda: ("http://c", "k"), "_http_post": _never}
    archive = Namespace(proposal_id="prop_x", ai_id="o.t.me", reason=BAD, output="json")
    assert mc.handle_mailbox_archive_command(archive, **creds) == 1
    reply = Namespace(
        parent_id="prop_x",
        source_claude="o.t.me",
        target_claudes="o.t.p",
        type=None,
        no_close=False,
        output="json",
        title="t",
        summary="s",
        payload=None,
        commit_sha=BAD,
        result="shipped",
    )
    parent = {"title": "q", "source_claude": "o.t.p"}
    assert (
        mc.handle_mailbox_reply_command(
            reply, _fetch_parent=lambda *_a: parent, _commit_on_remote=lambda _s: True, **creds
        )
        == 1
    )
    assert TOKEN not in capsys.readouterr().err


@pytest.mark.parametrize("unit", ["eyJaaaaaaaa-", "eyJaaaaaaaa.", "eyJaaaaaaaa.eyJaaaaaaaa-", "eyJ-"])
def test_the_check_for_a_jwt_stays_fast(unit):
    text = unit * (200_000 // len(unit))
    began = time.perf_counter()
    find_secrets(text)
    LOOSE["jwt"].sub("", text)
    assert time.perf_counter() - began < 6  # 13 s and 16 s before


def test_a_long_jwt_is_still_found():
    jwt = "eyJ" + "a" * 1500 + ".eyJ" + "b" * 20_000 + "." + "c" * 43
    assert find_secrets(f"x {jwt} y") == [("jwt", jwt)]


@pytest.mark.parametrize("text", ["the key:\\n{}", "鍵は{}です", "({})", "x={},"])
def test_a_key_is_seen_and_masked_wherever_it_begins(text):
    key = "ctx_acme_adm_" + "ab12" * 8
    assert find_secrets(text.format(key)) == [("cortex_api_key", key)]
    assert key not in (redact_secrets(text.format(key)) or "")


def test_a_deep_payload_is_answered():
    from empirica.core.orchestration.leak_guard import refusal

    deep: object = BAD
    for _ in range(5_000):
        deep = [deep]
    assert "payload" in (refusal("t", "s", {"x": deep}) or "")
