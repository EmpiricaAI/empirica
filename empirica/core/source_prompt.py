"""What a transaction read and produced, so artifacts cite their sources and produced documents become sources.

David 2026-12-03 (goal 26056aa1, decision: prompt at the moment, check at POSTFLIGHT, never block logging). Measured
before: 5 of 232 search-tagged findings in 30 days cited a source; 28 documents were added against 6 sources registered;
no published Claude artifact was a source.

A PostToolUse hook records, per Claude conversation, the reads (Read paths, WebFetch URLs, WebSearch queries) and the
documents produced (a Write that creates a document file outside code and scratch folders, an Artifact publish, a Claude
Docs create). At the moment of producing a document it says how to register it; the log commands suggest the reads as
sources; POSTFLIGHT lists produced documents still unregistered. Records live under ~/.empirica/source_prompt/.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

DOCUMENT_EXTENSIONS = (".md", ".markdown", ".pdf", ".html", ".htm", ".docx", ".pptx", ".xlsx", ".odt", ".rtf")
#: Path parts that mark code, tests, tooling or scratch: a document written there is not a deliverable.
_NOT_DELIVERABLE_PARTS = frozenset(
    {".empirica", ".git", ".claude", "node_modules", "tests", "test", "__pycache__", "scratchpad", "tmp", ".venv"}
)
_CLAUDE_LINK = re.compile(r"https://claude\.ai/[A-Za-z0-9_./?=&%-]+")
_MAX_ENTRIES = 500


def _dir() -> Path:
    path = Path.home() / ".empirica" / "source_prompt"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _file(session: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session or "unknown")[:80]
    return _dir() / f"{safe}.jsonl"


def record(session: str, kind: str, ref: str, **extra) -> None:
    """Append one entry: kind is read, produced; never raises."""
    try:
        line = json.dumps({"ts": time.time(), "kind": kind, "ref": ref, **extra})
        path = _file(session)
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > _MAX_ENTRIES:
            path.write_text("\n".join(lines[-_MAX_ENTRIES:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def entries(session: str, since: float = 0.0, kind: str | None = None) -> list[dict]:
    try:
        lines = _file(session).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("ts", 0) >= since and (kind is None or e.get("kind") == kind):
            out.append(e)
    return out


def is_deliverable_document(path: str) -> bool:
    """A document file (by extension) outside code, test, tooling and scratch folders."""
    p = Path(path)
    if not p.name.lower().endswith(DOCUMENT_EXTENSIONS):
        return False
    import tempfile

    in_temp = str(p).startswith(tempfile.gettempdir().rstrip("/") + "/")  # a temp file is scratch, not a deliverable
    return not (_NOT_DELIVERABLE_PARTS & {part.lower() for part in p.parts}) and not in_temp


def claude_link(text: str) -> str | None:
    """The first claude.ai link in a tool's response (an Artifact publish or a Claude Docs create)."""
    m = _CLAUDE_LINK.search(text or "")
    return m.group(0).rstrip(".,)") if m else None


def produced_from_tool(tool_name: str, tool_input: dict, tool_response) -> str | None:
    """The document a tool call produced, or None: a Write that created a deliverable document, an Artifact publish, a
    Claude Docs create."""
    tool_input = tool_input or {}
    response_text = tool_response if isinstance(tool_response, str) else json.dumps(tool_response or {}, default=str)
    if tool_name == "Write":
        path = tool_input.get("file_path") or ""
        created = not isinstance(tool_response, dict) or tool_response.get("type", "create") == "create"
        return path if path and created and is_deliverable_document(path) else None
    if tool_name == "Artifact":
        action = (tool_input.get("action") or "publish").lower()
        if action != "publish" or tool_input.get("asset"):
            return None
        return claude_link(response_text)
    if tool_name.startswith("mcp__") and "Claude_Docs" in tool_name and tool_name.endswith("__batch"):
        if "create" not in json.dumps((tool_input.get("container") or {}), default=str):
            return None
        return claude_link(response_text)
    return None


def read_from_tool(tool_name: str, tool_input: dict) -> str | None:
    """What a read tool call read: a file path, a URL, or a search query (prefixed 'search:')."""
    tool_input = tool_input or {}
    if tool_name == "Read":
        return tool_input.get("file_path") or None
    if tool_name == "WebFetch":
        return tool_input.get("url") or None
    if tool_name == "WebSearch":
        q = tool_input.get("query")
        return f"search:{q}" if q else None
    return None


def registered(conn, ref: str) -> bool:
    """True when a source row names this path or URL (as given, or by its last path parts)."""
    if not ref:
        return False
    tail = "/".join(Path(ref).parts[-2:]) if not ref.startswith("http") else ref
    try:
        row = conn.execute(
            "SELECT 1 FROM epistemic_sources WHERE source_url = ? OR canonical_path = ? "
            "OR (? NOT LIKE 'http%' AND (source_url LIKE ? OR canonical_path LIKE ?)) LIMIT 1",
            (ref, ref, ref, f"%{tail}", f"%{tail}"),
        ).fetchone()
    except Exception:
        return False
    return row is not None


def unregistered_produced(conn, session: str, since: float) -> list[str]:
    """Documents produced in this window that no source row names, in order, once each."""
    seen: list[str] = []
    for e in entries(session, since, "produced"):
        ref = e.get("ref") or ""
        if ref and ref not in seen and not registered(conn, ref):
            seen.append(ref)
    return seen


def register_command(ref: str) -> str:
    """The exact command that registers a produced document."""
    title = Path(ref).name if not ref.startswith("http") else "<title>"
    flag = f"--url '{ref}'" if ref.startswith("http") else f"--path '{ref}'"
    return f"empirica source-add {flag} --title '{title}' --praxic"


def recent_reads(session: str, since: float, limit: int = 3) -> list[str]:
    """The latest distinct reads in this window, newest first: candidates for --cite."""
    out: list[str] = []
    for e in reversed(entries(session, since, "read")):
        ref = e.get("ref") or ""
        if ref and ref not in out and not ref.startswith("search:"):
            out.append(ref)
        if len(out) >= limit:
            break
    return out
