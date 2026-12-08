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


def _get(url: str, timeout: float) -> tuple[int, str, bytes]:
    """(status, content type, body up to MAX_BYTES + 1). Raises on a network failure."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "empirica-source-snapshot"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type") or "", resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type") or "", b""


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
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return None
    try:
        status, ctype, body = _get(url, timeout)
    except Exception:
        return None
    if status != 200 or not body or len(body) > MAX_BYTES:
        return None
    mime = ctype.split(";")[0].strip().lower() or "application/octet-stream"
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
