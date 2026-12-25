"""Where the mesh paths send their requests: a configured Cortex, else the local server (1.15.1, goal b4cdb5db).

David's ruling (2026-11-10): on a machine with no Cortex, practices hand work to each other through empirica-local, with no
setting to make. A configured Cortex always wins. With none, ``mesh_bearer()`` uses ``empirica serve`` when it answers
``GET /v1/health`` on loopback with ``"edition": "local"``; a development Cortex on the same port, an older serve without
the local routes, or nothing listening are all "no endpoint".

Only the mesh paths call this (mailbox, project registration, listener catch-up, heartbeats, system events). Everything
else keeps calling ``cortex_bearer()`` / ``get_cortex_config()``, which mean "a real Cortex seat": the reader audit found 11
readers that break if "no Cortex" starts returning a local URL (the engagement-write gate, the prompt render, the setup
wizard, identity minting, seat backfill, ``auth login`` among them).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

PROBE_TIMEOUT = 0.5  # loopback: a refused connection is ~1 ms; this only bounds a port held by something that hangs


def _cortex_bearer(loader=None) -> dict[str, Any]:
    # The same import the moved callers used (`from empirica.core.auth import cortex_bearer`), at call time, so whatever
    # empirica.core.auth holds is what runs: a patched attribute, or a module replaced in sys.modules.
    from empirica.core.auth import cortex_bearer

    return cortex_bearer() if loader is None else cortex_bearer(loader)


_ACTING_FOR: contextvars.ContextVar[str | None] = contextvars.ContextVar("empirica_acting_for", default=None)


def acting_for_instance() -> str | None:
    """The practice (instance id) a listener declared for the credential lookups it makes; None outside one."""
    return _ACTING_FOR.get()


@contextlib.contextmanager
def acting_for(instance: str | None):
    """Credential lookups inside use ``instance``'s practice team (when signed in here), never the working directory's.
    A context variable rather than an argument: every caller and test double of cortex_bearer keeps its signature."""
    token = _ACTING_FOR.set(instance)
    try:
        yield
    finally:
        _ACTING_FOR.reset(token)


_ACTING_AS: contextvars.ContextVar[str | None] = contextvars.ContextVar("empirica_mesh_acting_as", default=None)


def acting_as_seat() -> str | None:
    """The user id of the person's own seat in another organisation that requests are made as; None outside acting_as."""
    return _ACTING_AS.get()


@contextlib.contextmanager
def acting_as(user_id: str):
    """Requests inside that use ``auth_headers`` act as the person's seat ``user_id``. Only ever for one command, from its own
    option: never from a file or the environment, so nothing is sent as another seat by accident."""
    token = _ACTING_AS.set(user_id)
    try:
        yield
    finally:
        _ACTING_AS.reset(token)


def _keep_home() -> None:
    """This module can hand out a token without the credentials loader, which does the same."""
    from empirica.config.credential_redirects import keep_credentials_home

    keep_credentials_home()


def auth_headers(bearer: str) -> dict[str, str]:
    """The headers that say who asks: the sign-in, and the seat it acts as when a command chose one. Cortex checks the seat
    against the person on every request, and logs it."""
    _keep_home()
    seat = acting_as_seat()
    return {"Authorization": f"Bearer {bearer}", **({"X-Cortex-Act-As": seat} if seat else {})}


def _org_in(root: Path) -> str | None:
    try:
        import yaml

        data = yaml.safe_load((root / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, ImportError):
        return None
    except Exception:  # a malformed project.yaml names no org
        return None
    org = data.get("org_id") if isinstance(data, dict) else None
    return org if isinstance(org, str) and org else None


def practice_org_id(instance: str | None = None) -> str | None:
    """The org of the practice in play: ``instance`` (a listener's ai_id) through the registry, else the practice that
    contains the working directory. None when neither names one. Reads only (the registry is loaded without its dedupe
    rewrite); no subprocess, since heartbeats call this on every beat."""
    if instance:
        try:
            from empirica.api.registry import load_registry

            for proj in load_registry(auto_dedupe=False).get("projects", []):
                if not isinstance(proj, dict) or not proj.get("path"):
                    continue
                if instance in {str(proj.get(k)) for k in ("ai_id", "name", "project_id", "id") if proj.get(k)}:
                    return _org_in(Path(proj["path"]))
        except Exception:
            return None
        return None
    try:
        here = Path.cwd().resolve()
        home = Path.home().resolve()  # resolved like the working directory: a symlinked $HOME still contains it
    except (OSError, RuntimeError):
        return None
    # Up to $HOME and no further; outside $HOME only the working directory itself (a project.yaml in /tmp or / must not
    # choose a team for whatever runs below it; 1.17.2 sweep).
    roots = (here, *here.parents) if here == home or home in here.parents else (here,)
    for root in roots:
        if (root / ".empirica" / "project.yaml").is_file():
            return _org_in(root)
        if root == home:
            break
    return None


def _probe_health(url: str) -> dict | None:
    """The health document at ``url``, or None for anything that is not one (refused, timed out, not JSON)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=PROBE_TIMEOUT) as resp:
            body = json.loads(resp.read().decode("utf-8") or "{}")
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


LOCAL_ORG = "local"


def slug(text: str) -> str:
    """A name as an address part: lowercase letters, digits and hyphens."""
    import re

    return re.sub(r"[^a-z0-9-]+", "-", text.strip().lower()).strip("-") or "user"


def local_user() -> str:
    """The tenant of a machine with no Cortex: EMPIRICA_LOCAL_USER, else the login name. Addresses are
    local.<this>.<practice>; the local server and provision-practice both read it here."""
    import getpass

    return slug(os.environ.get("EMPIRICA_LOCAL_USER") or getpass.getuser())


def same_local_url(a: str | None, b: str | None) -> bool:
    """Whether two URLs name the same local server: `localhost` and `127.0.0.1` are one host, a trailing slash is not
    part of the address."""

    def norm(u: str | None) -> str:
        return str(u or "").rstrip("/").replace("://localhost", "://127.0.0.1")

    return bool(a) and norm(a) == norm(b)


def same_origin(a: str | None, b: str | None) -> bool:
    """Whether two URLs name the same server: scheme, host and port (localhost and 127.0.0.1 are one host; a path or a
    trailing slash does not matter). A stored token goes only to its own origin (triage 36f3ddcc)."""
    from urllib.parse import urlparse

    def key(u: str | None):
        p = urlparse(str(u or "").strip())
        scheme = p.scheme.lower()
        host = (p.hostname or "").lower().replace("localhost", "127.0.0.1")
        if scheme not in ("http", "https") or not host:
            return None  # 'evil.com' parses with no host: two such strings must not compare equal (1.18.3 sweep)
        try:
            port = p.port or {"http": 80, "https": 443}[scheme]
        except ValueError:
            return None  # an unparseable port is no origin, not a traceback
        return (scheme, host, port)

    ka, kb = key(a), key(b)
    return ka is not None and ka == kb


def local_server_url() -> str:
    return f"http://127.0.0.1:{os.environ.get('EMPIRICA_SERVE_PORT', '8000')}"


class LocalTokenUnreadable(Exception):
    """credentials.yaml exists but cannot be read (permissions, a directory, not UTF-8, not YAML, not a mapping), so
    whether a token is required cannot be told."""


def configured_local_token(*, strict: bool = False) -> str | None:
    """The token the local server requires: EMPIRICA_LOCAL_TOKEN, else ``local_server_token`` in
    ~/.empirica/credentials.yaml, else None. Defined here, without FastAPI, so a client whose interpreter lacks the [api]
    extra reads the same token the server checks (serve may run from another venv; 1.15.1 sweep, R4).

    A file that exists and cannot be read as a mapping means "no token" for a client (it sends "local" and the server decides), but
    ``strict=True`` raises ``LocalTokenUnreadable``: the server must not read a broken file as "no token required", which
    switched authentication off without a word (1.15.1 third pass, D2)."""
    token = os.environ.get("EMPIRICA_LOCAL_TOKEN")
    if token:
        return token
    from pathlib import Path

    path = Path.home() / ".empirica" / "credentials.yaml"
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return None  # no file: no token
    except Exception as e:  # unreadable (permissions, a directory), not UTF-8, not YAML (YAMLError is not a ValueError)
        if strict:
            raise LocalTokenUnreadable(f"{path}: {type(e).__name__}") from e
        return None
    if not isinstance(data, dict):  # a list, or a typo like `local_server_token=s3cret` (a bare string)
        if strict:
            raise LocalTokenUnreadable(f"{path}: not a mapping")
        return None
    value = data.get("local_server_token")
    return str(value) if value else None


def _local_token() -> str:
    """The token the local server checks, when one is configured; otherwise any bearer passes and "local" is sent."""
    _keep_home()
    return configured_local_token() or "local"


def mesh_bearer(
    loader=None, *, probe: Callable[[str], dict | None] | None = None, instance: str | None = None
) -> dict[str, Any]:
    """``{url, bearer, source, edition}`` for the mesh paths, the shape of ``cortex_bearer()`` plus ``edition``.

    With several teams signed in, the sign-in of the practice in play (``instance``, else the working directory's).

    ``edition`` is ``"cortex"`` when a Cortex is configured (even one whose credential is unusable: that surfaces as its
    ``reason``, it does not quietly switch the practice to local), ``"local"`` for the local server, None for neither.
    """
    with acting_for(instance) if instance else contextlib.nullcontext():
        creds = dict(_cortex_bearer(loader))
    if creds.get("url"):
        return {**creds, "edition": "cortex"}
    base = local_server_url()
    doc = (probe or _probe_health)(f"{base}/v1/health")
    if isinstance(doc, dict) and doc.get("edition") == "local":
        return {"url": base, "bearer": _local_token(), "edition": "local", "source": "local"}
    return {**creds, "edition": None}
