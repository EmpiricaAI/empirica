"""One name for the place a shared source has, the same whoever registers it (goal e193e39b, agreed with cortex and workspace 2026-12-28).

Two people with clones of one repository, or two practices that share a page, each have a row on Cortex. Cortex keeps both, with the
rights of each, and shows rows of one organisation with the same place as one source to whoever may read them. It imports this module, so
both sides make the same strings:

    web:<host>/<path>?<query>                       a web page (identity.web_page: no scheme, sign-in, default port or page anchor)
    repo:<host>/<owner>/<name>:<path in it>         a tracked file, one string for each remote
    record:<org_id>/<type>/<id>                     a Records row, as given; and any other address with a scheme, as it is

A file nobody tracks, one in a repository without a remote, or one whose remote is a folder has no place: never a guess. Two branches are
one place; the content hash says that they differ. The strings are made for shared and public sources only: asking about a local one would
tell that it exists.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from empirica.core.sources.identity import Places, web_page

#: git@host:owner/name, the short form of an ssh address. A Windows path (C:\\...) has one letter before the colon.
_SCP = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]{2,}):(?!//)(.+)$")
_REMOTES = ("http://", "https://", "ssh://", "git://", "git+ssh://", "git+https://")
#: More than a few remotes say nothing more about where a file is.
_MOST = 5


def repository(remote: str) -> str | None:
    """``host/owner/name`` of a remote address in any spelling, without its sign-in; None for a folder."""
    remote = remote.strip()
    if remote.lower().startswith(_REMOTES):
        try:
            parts = urlsplit(remote)
        except ValueError:
            return None
        host, path = parts.hostname or "", parts.path
    else:
        short = _SCP.match(remote)
        if not short:
            return None
        host, path = short.groups()
    path = path.strip("/").removesuffix(".git").rstrip("/")
    return f"{host}/{path}".lower() if host and path else None  # hosts of repositories take owner and name in any case


def of_address(address: str | None) -> str | None:
    """The place of a source that has an address with a scheme; None for a path."""
    address = (address or "").strip()
    page = web_page(address)
    if page:
        return f"web:{page}"
    scheme = re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]+:", address)
    if not scheme or len(scheme.group()) == 2 or address.lower().startswith("file:"):
        return None
    return address.rstrip("/")


def of_file(remotes: list[str], inside: str) -> list[str]:
    """The places of a tracked file: ``inside`` is its path from the top of the repository."""
    names = dict.fromkeys(name for name in map(repository, remotes) if name)
    return [f"repo:{name}:{inside}" for name in sorted(names)[:_MOST]]


def places(url: str | None, path: str | Path | None, git: Places | None = None) -> list[str]:
    """Every place of one source, from its address and its absolute path. A page keeps a snapshot under .empirica: there the address
    counts. Otherwise a source with a file is that file, whatever address stands beside it."""
    file = Path(path) if path else None
    if file and ".empirica" not in file.parts and file.is_absolute():
        found = (git or Places(None)).tracked(file)
        if found:
            return of_file(*found)
        return []
    place = of_address(url)
    return [place] if place else []
