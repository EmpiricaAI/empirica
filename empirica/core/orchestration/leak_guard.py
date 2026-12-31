"""Credential shapes that must never ride in free text (proposals, notes, alert details), and the one table of them.

A proposal body, a completion note and an alert detail are all stored, indexed and READ BACK:
retrieved into other sessions' context, shown in a pane, promoted into shared memory. A key
written once is served again on every relevant query. The sweep that motivated this found a live
admin key in plaintext 43 times in five memory collections and a revoked one inside a
cortex-to-mesh-support proposal, so the boundary is worth a pattern.

Two tiers per shape, because two callers want opposite errors:

  * **exact**, for a gate. ``Proposal.validate`` refuses a proposal whose text matches, so a match
    must be unmistakably a credential: a false positive on prose blocks a message.
  * **loose**, for redaction (``empirica.core.redaction``). A miss there leaks a credential, so it
    errs the other way. ``redaction.py`` reads the loose tier from here; it scrubs exactly what it
    scrubbed before these shapes moved into this table.

The shapes:

  * ``ctx_<org>_<scope>_<32 hex>``   a Cortex API key; the ``ctx_test_*`` form is the fixture
                                      convention and is allowed by the gate.
  * ``tk_<24+ base32>``              an ntfy bearer token.
  * three base64url segments ``eyJ...``  a JWT (Cortex mints HS256 access tokens).
  * ``scheme://name:secret@host``     a sign-in inside an address, or a token in the place of the name. Two such keys stood in
                                      messages for half a year (cortex, 2026-12-28). The gate wants eight characters with a
                                      digit, so ``user:password@`` in an example passes, and leaves local and example hosts alone.

``find_secrets``, ``first_secret``, ``redact`` and ``scan_all`` and the ``[REDACTED:kind]`` marker
use the exact tier and are byte-compatible with Cortex's original module, which Cortex's tests pin.
Moved from Cortex (src/cortex/leak_guard.py) on David's ruling of 2026-11-06.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Where a key can begin: not inside a word of ASCII letters, and also after a line break written as two characters, as a shell or a
#: JSON text inside a JSON leaves it. ``\\b`` saw no beginning there, nor directly after a Chinese or Japanese character.
_START = r"(?:(?<![A-Za-z0-9_])|(?<=\\[nrt]))"

#: name -> (exact pattern for a gate, loose pattern for redaction).
SHAPES: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "cortex_api_key": (
        re.compile(_START + r"ctx_[a-z0-9_]{1,12}?_[a-z]{3}_[0-9a-f]{32}(?![A-Za-z0-9_])"),
        re.compile(_START + r"ctx_[A-Za-z0-9_\-]{8,}"),
    ),
    "ntfy_token": (
        re.compile(_START + r"tk_[a-z0-9]{24,}(?![A-Za-z0-9_])"),
        re.compile(_START + r"tk_[A-Za-z0-9]{20,}"),
    ),
    "jwt": (
        # The first part is bounded, or a long run of eyJ...-eyJ... takes time with the square of its length (200 KB, 13 s).
        re.compile(_START + r"eyJ[A-Za-z0-9_-]{8,2048}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_])"),
        re.compile(_START + r"eyJ[A-Za-z0-9_\-]{6,2048}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]+"),
    ),
    # The scheme's length is bounded: unbounded, a long run of dotted text took time with the square of its length (100 KB, 34 s).
    "address_sign_in": (
        re.compile(
            r"\b[a-zA-Z][a-zA-Z0-9+.\-]{0,30}://"
            r"(?:[^/\s:@<>${}*]*:(?=[^/\s@]*\d)(?=[^/\s@]*[A-Za-z])[A-Za-z0-9._~+%!\-]{8,}"
            # A token in the place of the name, with nothing or GitHub's fixed word as its password. Only in a web, redis or nats address: a long
            # name is a user in ssh:// and a container in abfss://.
            r"|(?i:(?<=ttp://)|(?<=tps://)|(?<=ws://)|(?<=wss://)|(?<=dis://)|(?<=iss://)|(?<=ats://))(?=[^/\s:@]*\d)(?=[^/\s:@]*[A-Za-z])[A-Za-z0-9_\-]{20,}(?::(?:x-oauth-basic)?)?)"
            r"@(?!sha(?:256|512):)"  # the digest of a container image
            r"(?!(?:127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[::1\]|(?:[a-z0-9.\-]+\.)?(?:example(?:\.[a-z]+)?|invalid|test|localhost))"
            r"(?=[:/\s\"'`)>,;?#\]}\\]|\.(?![a-zA-Z0-9])|$))"
            r"(?=[a-zA-Z0-9\[])"
        ),
        re.compile(r"(://)([^/\s:@]+):([^/\s@]{4,})@"),
    ),
}

#: The loose tier by name, for ``empirica.core.redaction``.
LOOSE: dict[str, re.Pattern[str]] = {name: loose for name, (_exact, loose) in SHAPES.items()}

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple((name, exact) for name, (exact, _loose) in SHAPES.items())
_ALLOWED = (re.compile(r"\bctx_test_[a-z]{3}_"), re.compile(r"\btk_[a-z]+_test_"))


def find_secrets(text: str | None) -> list[tuple[str, str]]:
    """``[(kind, matched text)]`` for every credential-shaped string in ``text``."""
    if not text or not isinstance(text, str):
        return []
    out: list[tuple[str, str]] = []
    for kind, rx in _PATTERNS:
        for m in rx.finditer(text):
            if any(a.search(m.group(0)) for a in _ALLOWED):
                continue
            out.append((kind, m.group(0)))
    return out


def first_secret(*texts: str | None) -> tuple[int, str] | None:
    """``(index of the text it was found in, kind)`` for the first credential-shaped string."""
    for i, t in enumerate(texts):
        found = find_secrets(t)
        if found:
            return i, found[0][0]
    return None


def _texts(value: object) -> Iterable[str]:
    """Every text in a payload, keys included, as it was written. In its JSON a line break is the letters ``\\n``, and a key that
    began a line was not seen (review of 1.20.11). A list of what is left and not recursion: a deep payload is refused or sent, never
    a crash."""
    left = [value]
    while left:
        one = left.pop()
        if isinstance(one, dict):
            left.extend(one.keys())
            left.extend(one.values())
        elif isinstance(one, (list, tuple, set)):
            left.extend(one)
        elif one is not None:
            yield str(one)


def refusal(title: str | None, summary: str | None, payload: dict | None) -> str | None:
    """Why a message with this text may not be sent, or None. The server asks it on arrival and the command line before sending: a
    credential that was sent has left the machine, whatever the server answers."""
    texts = [title, summary, *_texts(payload)]
    hit = first_secret(*texts)
    if hit is None:
        return None
    return (
        f"the {('title', 'summary', 'payload')[min(hit[0], 2)]} contains what looks like a credential ({hit[1]}). A proposal is "
        "stored, searchable and read back into other sessions, so credentials never "
        "ride in one: remove it and hand the credential over out of band."
    )


def redact(text: str | None) -> str | None:
    """``text`` with every credential-shaped string replaced by a visible marker. ``None`` stays
    ``None``. The marker names the kind and nothing of the value."""
    if not text or not isinstance(text, str):
        return text
    for kind, rx in _PATTERNS:
        text = rx.sub(
            lambda m, k=kind: m.group(0) if any(a.search(m.group(0)) for a in _ALLOWED) else f"[REDACTED:{k}]",
            text,
        )
    return text


def scan_all(values: Iterable[str | None]) -> list[str]:
    return [k for v in values for k, _ in find_secrets(v)]
