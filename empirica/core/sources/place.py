"""One name for the place a shared source has, the same whoever registers it (goal e193e39b, agreed with cortex and workspace 2026-12-28).

Two people with clones of one repository, or two practices that share a page, each have a row on Cortex. Cortex keeps both, with the
rights of each, and shows rows of one organisation with the same place as one source to whoever may read them. It imports this module, so
both sides make the same strings:

    web:<host>/<path>?<query>#<part>                a public web page
    repo:<host>/<owner>/<name>:<path in it>         a file git tracks, one string for each remote on a public host
    record:<org_id>/<type>/<id>                     a Records row, as given

These strings leave the machine, so there is one only where the address is plainly public and whole. None for an address with a sign-in or
a token, a host in a private network, a remote that is a folder or that a helper reads (``gcrypt::...``), a file nobody tracks: no place
costs a second entry in a list, a wrong or a private one costs more. Made only for sources that reach Cortex at all.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from empirica.core.sources.identity import is_snapshot, web_page
from empirica.core.web_snapshot import is_public_url

#: git@host:owner/name, the short form of an ssh address.
_SHORT = re.compile(r"^(?:git@)?([A-Za-z0-9.-]+):([^/:~\\\s][^:\s]*)$")
#: Ends in a name of the internet. ``github.com-work`` is an alias from somebody's ssh settings.
_HOST = re.compile(r"\.[A-Za-z]{2,}$")
_OWNER_AND_NAME = re.compile(r"^[\w.-]+(/[\w.-]+){1,5}$")
#: First folders of a path on a server's disk, as ``ssh://nas.example/home/me/x.git`` has one.
_DISK = {"home", "users", "root", "srv", "var", "mnt", "media", "opt", "tmp", "volume1", "volumes", "data"}
_RECORD = re.compile(r"^record:[\w.-]+/[a-z_]+/[\w.:-]+$")
_MOST = 5


def repository(remote: str) -> str | None:
    """``host/owner/name`` of a remote on a public host, in any spelling and without its sign-in; else None."""
    remote = remote.strip()
    if remote.lower().startswith(("http://", "https://", "ssh://", "git://")):
        try:
            parts = urlsplit(remote)
            host, path, port = parts.hostname or "", parts.path.lstrip("/"), parts.port
        except ValueError:
            return None
        web = remote.lower().startswith("http")
        if parts.query or parts.fragment:
            return None
        if not web and (parts.username not in (None, "git") or port not in (None, 22, 9418)):
            return (
                None  # a person's own account is a disk; another port is another server, which the name could not say
            )
        named = f"{host}:{port}" if web and port not in (None, 80, 443) else host
        disk = not web
    else:
        short = _SHORT.match(remote)
        if not short:
            return None
        host, path = short.groups()
        named, disk = host, True
    path = path.rstrip("/").removesuffix(".git").rstrip("/")
    if (
        not _OWNER_AND_NAME.match(path)
        or ".." in path.split("/")
        or not _HOST.search(host)
        or not is_public_url(f"https://{host}/")
    ):
        return None
    if disk and path.split("/")[0].lower() in _DISK:
        return None
    return f"{named}/{path}".lower()  # hosts of repositories take owner and name in any case


def of_address(address: str | None) -> str | None:
    """The place of a public web page or a record; None for anything else."""
    address = (address or "").strip()
    if _RECORD.match(address):
        return address
    return f"web:{web_page(address)}" if is_public_url(address) else None


def of_file(remotes: list[str], inside: str) -> list[str]:
    """The places of a tracked file: ``inside`` is its path from the top of the repository."""
    names = {name for name in map(repository, remotes) if name}
    return [f"repo:{name}:{inside}" for name in sorted(names)[:_MOST]]


def _git(folder: Path, *args: str) -> str:
    try:
        said = subprocess.run(
            ["git", "--literal-pathspecs", *args], cwd=folder, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return said.stdout if said.returncode == 0 else ""


def places(address: str | None, path: str | Path | None) -> list[str]:
    """Every place of one source, from its address and its absolute path. A page keeps a snapshot of what it said: there the address
    counts. Otherwise a source with a file is that file, whatever address stands beside it."""
    file = Path(path) if path else None
    if file is None or is_snapshot(file.as_posix()):
        place = of_address(address)
        return [place] if place else []
    if not (file.is_absolute() and file.parent.is_dir()):
        return []
    inside = _git(file.parent, "ls-files", "--full-name", "-z", "--", file.name).split("\0")[0]
    if not inside or inside.rpartition("/")[2] != file.name:
        return []
    said = _git(file.parent, "config", "--get-regexp", r"^remote\..*\.url$")
    return of_file([line.split(" ", 1)[1] for line in said.splitlines() if " " in line], inside)
