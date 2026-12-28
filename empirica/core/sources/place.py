"""One name for the place a shared source has, the same whoever registers it (goal e193e39b, agreed with cortex and workspace 2026-12-28).

Two people with clones of one repository, or two practices that share a page, each have a row on Cortex. Cortex keeps both, with the
rights of each, and shows rows of one organisation with the same place as one source to whoever may read them. It imports this module, so
both sides make the same strings:

    web:<host>/<path>?<query>#<part>                a web page (identity.web_page: no scheme, sign-in, default port)
    repo:<host>/<owner>/<name>:<path in it>         a tracked file, one string for each remote
    record:<org_id>/<type>/<id>                     a Records row, as given; and any other address with a scheme, as it is

A file nobody tracks, one in a repository without a remote, or one whose remote is a folder has no place: never a guess. Two branches are
one place; the content hash says that they differ. The strings are made for shared and public sources only: asking about a local one would
tell that it exists.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from empirica.core.sources.identity import is_snapshot, web_page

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


def _git(folder: Path, *args: str) -> str:
    try:
        said = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return said.stdout if said.returncode == 0 else ""


def places(url: str | None, path: str | Path | None) -> list[str]:
    """Every place of one source, from its address and its absolute path. A page keeps a snapshot of what it said: there the address
    counts. Otherwise a source with a file is that file, whatever address stands beside it."""
    file = Path(path) if path else None
    if file is None or is_snapshot(file.as_posix()):
        place = of_address(url)
        return [place] if place else []
    if not (file.is_absolute() and file.parent.is_dir()):
        return []
    inside = _git(file.parent, "ls-files", "--full-name", "-z", "--", file.name).split("\0")[0]
    if not inside:
        return []
    said = _git(file.parent, "config", "--get-regexp", r"^remote\..*\.url$")
    return of_file([line.split(" ", 1)[1] for line in said.splitlines() if " " in line], inside)
