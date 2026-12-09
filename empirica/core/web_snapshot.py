"""A snapshot of a cited web page (goal 34b9961d, David 2026-12-08).

Web pages change and disappear, so a citation to a live URL rots: later, nobody can see what the claim rested on. When a
page is cited, one anonymous fetch (no cookies, no sign-in) gives its title, so `--cite-url` alone is enough, and a copy
of what it said that day, kept under ``<practice>/.empirica/sources/web/`` with its hash and fetch time. The folder carries
its own ``.gitignore`` (``*``), so a copy of someone else's page is never committed, whatever the practice ignores.

Online pages are already public, so the source is shared by default and the existing source sync can send the copy to
Cortex for the organisation (decision a7e2f353). A page that needs signing in fetches as something else (a login page,
an error): it is not snapshotted.
"""

from __future__ import annotations

import hashlib
import html
import re
import time
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024
_TIMEOUT = 8.0
_EXT = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "application/json": ".json",
    "text/csv": ".csv",
}
_TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _get(url: str, timeout: float) -> tuple[int, str, bytes, str]:
    """(status, content type, body up to MAX_BYTES + 1, the address it ended at). Raises on a network failure."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "empirica-source-snapshot"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type") or "", resp.read(MAX_BYTES + 1), resp.geturl() or url
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type") or "", b"", url


#: Query keys that carry a credential: an address holding one is not public, whatever its host (1.18.2 sweep).
_SECRET_KEYS = re.compile(
    r"(?:^|[?&])(?:token|access_token|id_token|auth|key|api_key|apikey|sig|signature|code|session|password|secret|"
    r"x-amz-[a-z-]+|x-goog-[a-z-]+)=",
    re.IGNORECASE,
)
_SIGN_IN_PATH = re.compile(r"(?:^|[/.])(?:login|log-in|signin|sign-in|sso|oauth2?|auth)(?:[/?.]|$)", re.IGNORECASE)
_SIGN_IN_TITLE = re.compile(r"\b(?:sign[ -]?in|log[ -]?in|single sign-on)\b", re.IGNORECASE)


def is_public_url(url: str) -> bool:
    """An address anyone could open: http(s), a named host on the public internet (not localhost, a private or local
    address, or a one-word intranet name, not .local/.internal/.lan/.corp/.home), and no credential in its query.
    Only such pages are snapshotted and registered shared (1.18.2 sweep of decision a7e2f353)."""
    import ipaddress
    from urllib.parse import urlparse

    if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")):
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host or host == "localhost" or "." not in host:
        return False
    if host.rsplit(".", 1)[-1] in ("local", "internal", "lan", "corp", "home", "localhost", "intranet"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        pass
    return not _SECRET_KEYS.search("?" + (parsed.query or ""))


def _signed_in_wall(url: str, final: str, title: str | None) -> bool:
    """The fetch landed on a sign-in page: redirected to another host or to a login address, or titled as one."""
    from urllib.parse import urlparse

    a, b = urlparse(url), urlparse(final or url)
    moved = (a.hostname or "", a.path) != (b.hostname or "", b.path)
    if moved and _SIGN_IN_PATH.search((b.hostname or "") + (b.path or "")):
        return True
    return bool(title and _SIGN_IN_TITLE.search(title))


def _title(body: bytes, mime: str) -> str | None:
    if mime in ("text/html", "application/xhtml+xml"):
        m = _TITLE.search(body[:200_000])
        if m:
            text = " ".join(html.unescape(m.group(1).decode("utf-8", "replace")).split())
            return text[:200] or None
    if mime in ("text/markdown", "text/plain"):
        for line in body[:20_000].decode("utf-8", "replace").splitlines():
            if line.strip().startswith("#"):
                return line.strip().lstrip("#").strip()[:200] or None
    return None


def _folder(root: Path) -> Path:
    folder = root / ".empirica" / "sources" / "web"
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# copies of cited web pages: never committed (goal 34b9961d)\n*\n", encoding="utf-8")
    return folder


def snapshot(url: str, root: Path, timeout: float = _TIMEOUT) -> dict | None:
    """Fetch ``url`` once and keep a copy: {title, content_hash, size_bytes, mime_type, canonical_path (relative to the
    practice), fetched_at}; None when it is not an http(s) address, the fetch fails, the answer is not 200, or the body is
    larger than MAX_BYTES. Never raises."""
    if not is_public_url(url):
        return None
    try:
        got = _get(url, timeout)
    except Exception:
        return None
    status, ctype, body = got[0], got[1], got[2]
    final = got[3] if len(got) > 3 else url
    if status != 200 or not body or len(body) > MAX_BYTES:
        return None
    mime = ctype.split(";")[0].strip().lower() or "application/octet-stream"
    if _signed_in_wall(url, final, _title(body, mime)):
        return None  # a sign-in page is not what was cited
    digest = hashlib.sha256(body).hexdigest()
    try:
        path = _folder(Path(root)) / f"{digest[:32]}{_EXT.get(mime, '.bin')}"
        if not path.exists():
            path.write_bytes(body)
    except OSError:
        return None
    return {
        "title": _title(body, mime),
        "content_hash": f"sha256:{digest}",
        "size_bytes": len(body),
        "mime_type": mime,
        "canonical_path": str(path.relative_to(Path(root))),
        "fetched_at": time.time(),
    }


def cite_fields(title: str | None, url: str | None, root: Path | None) -> tuple[str | None, dict | None]:
    """The title to cite under and the snapshot, for an inline citation. A web address is fetched once (the title comes
    from the page when none was given, else the address); a path takes its file name."""
    if not url:
        return title, None
    if url.startswith(("http://", "https://")):
        snap = snapshot(url, root) if root else None
        return title or (snap or {}).get("title") or url, snap
    return title or Path(url.removeprefix("file://")).name or url, None
