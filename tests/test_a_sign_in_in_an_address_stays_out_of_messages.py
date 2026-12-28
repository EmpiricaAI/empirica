"""leak_guard refuses a message with a sign-in inside an address (goal 5c556923; two such keys stood in messages, cortex 2026-12-28), and
lets through what people write about addresses."""

from __future__ import annotations

import pytest

from empirica.core.orchestration.leak_guard import find_secrets, first_secret, redact

KEY = "a1B2" * 9


@pytest.mark.parametrize(
    "text",
    [
        f"git clone https://david:{KEY}@git.getempirica.com/a/b.git", f"https://ghp_{KEY}@github.com/a/b", f"https://x-access-token:ghs_{KEY}@github.com/a/b",
        "postgres://app:Tr0ub4dor3xyz@db.internal:5432/x", f'{{"url": "https://:{KEY}@h.org/x"}}', "redis://:s3cr3tpassw0rd@10.0.0.4/0",
    ],
)  # fmt: skip
def test_a_sign_in_is_found_refused_and_taken_out(text):
    assert [kind for kind, _ in find_secrets(text)] == ["address_sign_in"]
    assert first_secret("fine", text) == (1, "address_sign_in")
    clean = redact(text) or ""
    assert (
        KEY not in clean
        and "Tr0ub4dor3xyz" not in clean
        and "s3cr3tpassw0rd" not in clean
        and "[REDACTED:address_sign_in]" in clean
    )


@pytest.mark.parametrize(
    "text",
    [
        "https://name:secret@host/x", "https://user:password@example.com/x", "https://me:<token>@github.com/a", "https://me:$TOKEN@github.com/a",
        "https://me:${GH_TOKEN_2}@github.com/a", "https://me:********@github.com/a", "ssh://git@github.com/a/b", "git@github.com:a/b1234567890.git",
        "http://admin:admin1234@localhost:3000", "http://admin:admin1234@127.0.0.1:8080/x", f"https://me:{KEY}@h.example.org/x", f"https://me:{KEY}@h.example/x",
        "https://h.org/a:b1234567890@2x.png", "see https://h.org:8443/x and ann2024@example.org", "https://github.com/a/b/blob/0123456789abcdef0123/x.md",
        "at 10:30 https://h.org/@user1234567890abcdefg", "",
    ],
)  # fmt: skip
def test_what_people_write_about_addresses_passes(text):
    assert find_secrets(text) == [] and redact(text) == text
