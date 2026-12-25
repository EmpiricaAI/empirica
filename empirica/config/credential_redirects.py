"""A sign-in stays with the server it was meant for (goal ad84ab0b).

``urllib`` follows a redirect with every header of the first request, so a server that answered with a redirect to another host had the
Cortex sign-in sent there. curl, browsers and ``requests`` drop it; so does this process once it has read any credential.

It changes the one method all of urllib's openers share, not each of core's 60 calls: a new call is covered without knowing about it,
and so is one that brings its own SSL context, which an installed opener would miss.
"""

from __future__ import annotations

import threading
import urllib.parse
import urllib.request

#: Headers that say who asks. Compared without regard to case: urllib stores ``X-cortex-act-as``.
CREDENTIAL_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "cookie", "x-cortex-act-as", "x-api-key", "api-key", "x-ntfy-token"}
)
_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOCK = threading.Lock()


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), parts.port or _DEFAULT_PORTS.get(scheme)


def same_server(first: str, second: str) -> bool:
    """Whether a sign-in for ``first`` may go to ``second``: the same scheme, host and port, or the same host moving from plain
    http to https on their usual ports. Never from https to http. An address that cannot be read is another server."""
    try:
        a, b = _origin(first), _origin(second)
    except ValueError:
        return False
    return a == b or (a[1] == b[1] and (a[0], a[2], b[0], b[2]) == ("http", 80, "https", 443))


def keep_credentials_home() -> None:
    """From now on, no redirect in this process takes a credential to another server. Safe to call again."""
    handler = urllib.request.HTTPRedirectHandler
    with _LOCK:
        original = handler.redirect_request
        if getattr(original, "keeps_credentials_home", False):
            return

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            new = original(self, req, fp, code, msg, headers, newurl)
            if new is not None and not same_server(req.full_url, newurl):
                for held in (new.headers, new.unredirected_hdrs):
                    for name in [n for n in held if n.lower() in CREDENTIAL_HEADERS]:
                        del held[name]
            return new

        redirect_request.keeps_credentials_home = True  # type: ignore[attr-defined]
        handler.redirect_request = redirect_request  # type: ignore[method-assign]
