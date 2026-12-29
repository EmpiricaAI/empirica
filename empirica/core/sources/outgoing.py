"""What a registration may tell Cortex, checked in one place just before it is sent (goal e193e39b).

A source is shared by its title, address and place in a repository, and each of them can hold what nobody meant to share: a sign-in or a
token in an address, an address used as a title, the folders of this machine. The writers cannot each remember that; what a
registration, an upload and the sync at POSTFLIGHT tell Cortex of a source passes here. An address in a private network travels: sharing
it was asked for, and colleagues can open it.
"""

from __future__ import annotations

import re

from empirica.core.web_snapshot import _SECRET_KEYS, strip_secrets

#: ``user:password@`` in an address, whatever stands in it (a user name can be an e-mail address), and at the start of a word.
_SIGN_IN = re.compile(r"(://)[^/?#\s]*@|(?<![^\s\"'(<])[^\s/@:]+:[^\s/@]+@(?=[\w.-]+)")
#: A word with a question mark or a # in it, an address with or without its scheme.
_WITH_QUERY = re.compile(r"[^\s\"'<>()]+[?#][^\s\"'<>()]*")
_FOLDERS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/|~/|file:/)")


def _holds_a_token(value: str) -> bool:
    after = re.split(r"[?#;]", value, maxsplit=1)
    return len(after) > 1 and any(_SECRET_KEYS.search(f"?{part}") for part in re.split(r"[?#;&]", after[1]))


def text(value: str | None) -> str | None:
    """A title or description without sign-ins, with addresses that hold a token cut before it, and a path cut to its file's name."""
    if not value:
        return value
    if _FOLDERS.match(value) and "\n" not in value:
        value = re.split(r"[\\/]", value.rstrip("\\/"))[-1]
    clean = _SIGN_IN.sub(lambda m: m.group(1) or "", value)
    return _WITH_QUERY.sub(
        lambda m: re.split(r"[?#;]", m.group())[0] if _holds_a_token(m.group()) else m.group(), clean
    )


def address(value: str | None) -> str | None:
    """A web address without its sign-in, or None when it holds a token: opened by somebody else it would act as this person."""
    if not value:
        return None
    clean = _SIGN_IN.sub(lambda m: m.group(1) or "", value)
    return None if _holds_a_token(clean) else clean


def note_text(value: str | None) -> str | None:
    """A title or description for the practice's own notes: as it was written, except for what signs somebody in inside an address.

    A rebuild writes the note back into the store, so what is cut here is lost: paths, image digests and mail addresses stay.
    """
    if not value or "://" not in value:
        return value
    return re.sub(r"[a-zA-Z][a-zA-Z0-9+.\-]{0,30}://[^\s\"'<>()]+", lambda m: note_address(m.group()) or "", value)


def note_address(value: str | None) -> str | None:
    """An address for the practice's own notes: without its sign-in and without the parameters that hold a token.

    The other parameters stay, or two pages would become one source after a rebuild.
    """
    if not value:
        return value
    if "://" not in value:
        clean = re.sub(r"^(?!mailto:)[^\s/@:]+:[^\s/@]+@(?!sha\d+:)", "", value)
        return re.split(r"[?#;]", clean)[0] if _holds_a_token(clean) else clean
    clean = re.sub(r"(://)(?!git@)[^/?#\s]*@", r"\1", value)
    try:
        return strip_secrets(clean) if _holds_a_token(clean) else clean
    except ValueError:  # an address nobody can take apart: cut before the token
        return re.split(r"[?#;]", clean)[0]


def remote(value: str | None) -> str | None:
    """The address of a git remote without the token or password some people keep in it. ``git@`` stays: it is everybody's."""
    if not value or "://" not in value:
        return value
    clean = re.sub(r"(://)(?!git@[^/@\s]*(?:/|$))[^/\s]*@", r"\1", value)
    return re.split(r"[?#]", clean)[0]  # no remote needs what stands there, and a token can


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
