"""What a registration may tell Cortex, checked in one place just before it is sent (goal e193e39b).

A source is shared by its title, address and place in a repository, and each of them can hold what nobody meant to share: a sign-in or a
token in an address, an address used as a title, the folders of this machine. The writers cannot each remember that; everything that
goes to Cortex's register passes here.
"""

from __future__ import annotations

import re

from empirica.core.web_snapshot import _SECRET_KEYS

#: ``user:password@`` after a scheme, or at the start of a word: how an address without its scheme looks.
_SIGN_IN = re.compile(r"(://)[^/?#\s@]*(?::[^/?#\s]*)?@|(?<![^\s\"'(<])[^\s/@:]+:[^\s/@]+@(?=[\w.-]+\.\w)")
_WEB = re.compile(r"https?://[^\s\"'<>)]+", re.IGNORECASE)


def text(value: str | None) -> str | None:
    """A title or description without sign-ins, and with addresses that hold a token cut before it."""
    if not value:
        return value
    clean = _SIGN_IN.sub(lambda m: m.group(1) or "", value)
    return _WEB.sub(lambda m: address(m.group()) or re.split(r"[?#;]", m.group())[0], clean)


def address(value: str | None) -> str | None:
    """A web address without its sign-in, or None when it holds a token: opened by somebody else it would act as this person."""
    if not value:
        return None
    clean = _SIGN_IN.sub(lambda m: m.group(1) or "", value)
    after = re.split(r"[?#;]", clean, maxsplit=1)
    return (
        None
        if len(after) > 1 and any(_SECRET_KEYS.search(f"?{part}") for part in re.split(r"[?#;&]", after[1]))
        else clean
    )


def path(value) -> str | None:
    """The path of a file in the practice, or None for anything that names this machine or is no path at all."""
    value = str(value or "")
    if not value or value.startswith(("/", "~", "\\")) or "\\" in value or "@" in value.split("/")[0]:
        return None
    parts = value.split("/")
    return (
        None
        if ".." in parts or (":" in parts[0] and ("" in parts or len(parts[0]) < 3 or parts[0].endswith(":")))
        else value
    )


def registration(payload: dict) -> dict:
    """The payload as it may leave the machine."""
    out = dict(payload)
    for name, clean in (("title", text), ("description", text), ("url", address), ("canonical_path", path)):
        if name in out:
            out[name] = clean(out[name])
            if out[name] is None:
                del out[name]
    out.setdefault("title", "source")
    return out
