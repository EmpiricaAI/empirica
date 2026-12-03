"""How a source is shown: one function, owned by core, imported by Cortex (goal 30306836, David 2026-12-03).

``display_class`` decides how a viewer renders a source: the phone's one-item view on Cortex, the cockpit's artifacts
pane, the daemon's browser view. Cortex imports it rather than keeping a copy, so the classes stay one set.

Order: the MIME type when there is one (it is what the bytes are), then the extension of the path or URL, then the
source type. A web address nothing else classifies is shown as a link; anything else is offered as a file.
"""

from __future__ import annotations

import mimetypes
from typing import Final
from urllib.parse import urlparse

DISPLAY_CLASSES: Final = ("text", "markdown", "image", "pdf", "url", "audio", "video", "file")

_MARKDOWN_EXTENSIONS: Final = (".md", ".markdown", ".mdown", ".mkd")
#: Text a viewer can print as is, beyond text/*: structured data and code (mimetypes knows few code types).
_TEXT_MIME: Final = {
    "application/json",
    "application/xml",
    "application/yaml",
    "application/x-yaml",
    "application/toml",
    "application/javascript",
    "application/x-sh",
    "application/sql",
}
_TEXT_EXTENSIONS: Final = (
    ".txt", ".log", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".sh", ".bash", ".rs", ".go", ".java", ".kt", ".c", ".h", ".cpp", ".rb",
    ".sql", ".html", ".css", ".rst",
)  # fmt: skip


def _from_mime(mime: str) -> str | None:
    mime = mime.split(";", 1)[0].strip().lower()
    if not mime:
        return None
    if mime in ("text/markdown", "text/x-markdown"):
        return "markdown"
    for prefix in ("image", "audio", "video"):  # before the +xml rule: image/svg+xml is an image
        if mime.startswith(prefix + "/"):
            return prefix
    if mime.startswith("text/") or mime in _TEXT_MIME or mime.endswith(("+json", "+xml", "+yaml")):
        return "text"
    if mime == "application/pdf":
        return "pdf"
    return "file"


def _path_of(url: str) -> str:
    parsed = urlparse(url)
    return parsed.path if parsed.scheme in ("http", "https", "file") else url


def display_class(mime: str | None, source_type: str | None, url: str | None) -> str:
    """One of ``DISPLAY_CLASSES`` for a source, from its MIME type, its path or URL, and its source type."""
    if mime:
        found = _from_mime(mime)
        if found:
            return found
    path = _path_of(url or "").lower()
    if path.endswith(_MARKDOWN_EXTENSIONS):
        return "markdown"
    if path.endswith(_TEXT_EXTENSIONS):
        return "text"
    guessed, _ = mimetypes.guess_type(path) if path else (None, None)
    if guessed:
        found = _from_mime(guessed)
        if found and found != "file":
            return found
    if (url or "").lower().startswith(("http://", "https://")) or (source_type or "").lower() in ("web", "url"):
        return "url"
    return "file"
