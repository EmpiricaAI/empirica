"""The review of 1.20.10: cleaning a source's note cut ordinary text, and the message check took time with the square of the length."""

from __future__ import annotations

import time

import pytest

from empirica.core.orchestration.leak_guard import LOOSE, find_secrets
from empirica.core.sources import outgoing

KEY = "abcd1234" * 5


@pytest.mark.parametrize(
    "text",
    [
        "/forecast skill",
        "/etc/hosts entries and why a/b tests matter",
        "node:20-alpine@sha256:abcd",
        "mailto:ann@corp.org",
        "docker://node:20-alpine@sha256:abcd",
        "abfss://raw@acct.dfs.core.windows.net/x",
        "ssh://alice@h.org/a",
        "mid:CAF123@mail.gmail.com",
        "record:ann@corp.org",
        "docs/q;code=7.md, R&D; C# and AT&T;",
        "why a? and b; c & d # e",
        "see https://h.org/doc?id=43&page=2 and ssh://git@h.org/a/b",
    ],
)
def test_a_note_keeps_text_that_signs_nobody_in(text):
    assert outgoing.note_text(text) == text


def test_two_pages_stay_two_when_a_token_is_left_out():
    a, b = (outgoing.note_address(f"https://h.org/doc?key={KEY}&id={n}") for n in (43, 44))
    assert (a, b) == ("https://h.org/doc?id=43", "https://h.org/doc?id=44")


@pytest.mark.parametrize("start", ["https://", "ftp://", "git+https://", ""])
def test_no_address_in_a_note_holds_a_password(start):
    assert outgoing.note_address(f"{start}me:pw12345@h.org/x") == f"{start}h.org/x"
    assert "s3cret" not in (outgoing.note_address(f"{start}h.org/x?token=s3cret") or "")
    if start:
        assert outgoing.note_text(f"got it from {start}me:pw12345@h.org/x today") == f"got it from {start}h.org/x today"


@pytest.mark.parametrize("unit", ["a.", "a-", "a+", "a.b-", "a://", "https://a:", "https://a1"])
def test_the_check_of_a_long_message_stays_fast(unit):
    text = unit * (200_000 // len(unit))
    began = time.perf_counter()
    find_secrets(text)
    LOOSE["address_sign_in"].sub("", text)
    assert time.perf_counter() - began < 3  # 100 KB took 34 s


@pytest.mark.parametrize(
    "text",
    [
        "docker://node:20-bullseye@sha256:" + "ab" * 32,
        "docker-image://python:3.12-slim@sha256:" + "ab" * 32,
        "abfss://analytics-raw-zone-2024@acct.dfs.core.windows.net/x",
        "ssh://deploy-user-production-01@host.org",
        "http://admin:admin1234@0.0.0.0:3000",
        "http://admin:admin1234@127.0.0.1:3000",
        "Try https://me:abcd1234@example.com.",
        "[https://me:abcd1234@example.com]",
        "https://me:abcd1234@example.com?x=1",
        "https://me:abcd1234@example.com\\nnext",
    ],
)
def test_harmless_addresses_pass(text):
    assert find_secrets(text) == []


@pytest.mark.parametrize(
    "text",
    [
        f"https://{KEY}@github.com/a/b",
        f"https://{KEY}:@github.com/a/b",
        f"https://{KEY}:x-oauth-basic@github.com/a/b",
        f"git+https://{KEY}@github.com/a/b",
        f"HTTPS://{KEY}@h.org",
        f"wss://{KEY}@h.org",
        f"redis://{KEY}@h.org",
        "1.https://me:abcd1234@host.org",
        "https://me:abcd1234@localhost.evil.org",
        "https://me:abcd1234@127.corp.org",
        "https://me:abcd1234@example.com.evil.org",
    ],
)
def test_sign_ins_are_found(text):
    assert [kind for kind, _ in find_secrets(text)] == ["address_sign_in"]


@pytest.mark.parametrize(
    "address",
    [
        "abfss://curated@acct.dfs.core.windows.net/x",
        "docs/q;code=7.md",
        "C:\\\\Users\\\\ann@corp\\\\lab\\\\plan.md",
        "https://h.org/a?q=a%20b/c&x=#part",
        "https://h.org/#/doc/43",
        "record:ann@corp.org",
    ],
)
def test_an_address_without_a_secret_stays_letter_for_letter(address):
    assert outgoing.note_address(address) == address


@pytest.mark.parametrize(
    ("address", "kept"),
    [
        ("https://h.org/p;token=s3cret", "https://h.org/p"),
        ("https://h.org/#/doc/43?key=s3cret", "https://h.org/#/doc/43"),
        ("https://h.org/a?token=s3cret&q=a%20b&id=1#part", "https://h.org/a?q=a%20b&id=1#part"),
        ("https://h.org/a?id=1&sig=s3cret#part", "https://h.org/a?id=1#part"),
        ("https://h.org/go?next=https://h2.org/y?token=s3cret", "https://h.org/go?next=https://h2.org/y"),
        ("https://h.org/go?id=1&next=https%3A%2F%2Fh2.org%2Fy%3Ftoken%3Ds3cret", "https://h.org/go?id=1"),
        ("https://h.org/go?next=https%3A%2F%2Fme%3As3cret%40h2.org", "https://h.org/go"),
        ("https://s3cret@h.org/a", "https://h.org/a"),
        ("y?token=s3cret", "y"),
        ("p;token=s3cret", "p"),
    ],
)
def test_only_the_secret_leaves_an_address(address, kept):
    assert outgoing.note_address(address) == kept
    assert outgoing.note_text(f"from {address}, today") == f"from {kept}, today"


@pytest.mark.parametrize("unit", ["a?", "a;", "a-", "a://", "x=1&", "%25", "a:b@", "?token=", "https://a:b@"])
def test_cleaning_a_long_text_stays_fast(unit):
    text = unit * (200_000 // len(unit))
    began = time.perf_counter()
    outgoing.note_text(text)
    assert time.perf_counter() - began < 5
