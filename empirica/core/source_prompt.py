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
import os
import re
import time
from pathlib import Path

DOCUMENT_EXTENSIONS = (".md", ".markdown", ".pdf", ".html", ".htm", ".docx", ".pptx", ".xlsx", ".odt", ".rtf")
#: Path parts that mark code, tests, tooling (a skill's SKILL.md is agent instructions) or scratch: not a deliverable.
_NOT_DELIVERABLE_PARTS = frozenset(
    {".empirica", ".git", ".claude", "node_modules", "tests", "test", "__pycache__", "scratchpad", "tmp", ".venv",
     "templates", "static", "site-packages", "dist", "build", "skills", "hooks"}
)  # fmt: skip
_CLAUDE_LINK = re.compile(r"https://claude\.ai/[A-Za-z0-9_./?=&%-]+")
_MAX_ENTRIES = 500


def _dir() -> Path:
    path = Path.home() / ".empirica" / "source_prompt"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _file(session: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session or "unknown")[:80]
    return _dir() / f"{safe}.jsonl"


def _lock(f) -> None:
    """An exclusive advisory lock on an open file, released when it closes; a no-op where fcntl is missing (Windows)."""
    try:
        import fcntl

        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
    except (ImportError, OSError):
        pass


def _trim(path: Path) -> None:
    """Past twice the cap, keep the newest reads and every produced entry; written aside and swapped in. Runs under
    record()'s lock, so no append lands between the read and the swap."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > 2 * _MAX_ENTRIES:
        produced = [x for x in lines if '"kind": "produced"' in x]
        reads = [x for x in lines if '"kind": "produced"' not in x][-_MAX_ENTRIES:]
        keep = [x for x in lines if x in set(produced) or x in set(reads)]
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        os.replace(tmp, path)


def record(session: str, kind: str, ref: str, **extra) -> None:
    """Append one entry: kind is read, produced; never raises. Append-only on the hot path (parallel tool calls append
    safely); past twice the cap the file is trimmed to the newest reads plus EVERY produced entry, written aside and
    swapped in, so a deliverable is never evicted before POSTFLIGHT asks about it (1.17.22 sweep C2)."""
    try:
        line = json.dumps({"ts": time.time(), "kind": kind, "ref": ref, **extra})
        path = _file(session)
        # A separate lock file: locking the data file itself would let a waiter append to the inode the trim swapped
        # out. Appends and the trim are serialised across parallel hooks (second sweep pass #5).
        with path.with_suffix(".lock").open("a") as lock:
            _lock(lock)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            _trim(path)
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
    return not (_NOT_DELIVERABLE_PARTS & {part.lower() for part in _parts_below_repo(p)}) and not in_temp


def _parts_below_repo(p: Path) -> tuple[str, ...]:
    """The folder names between the practice (the nearest folder holding .empirica, else the nearest holding .git) and the
    file: a practice kept under ~/code/hooks/ is not a hooks folder (1.18.3). A git fixture or a submodule inside the
    practice is not its root (1.18.3 sweep: tests/fixtures/sample/README.md counted as a deliverable). Every part when no
    repository is found."""
    # .empirica/project.yaml, not .empirica alone: ~/.empirica is the global data folder on every seat (second pass)
    for marker in (lambda d: (d / ".empirica" / "project.yaml").is_file(), lambda d: (d / ".git").exists()):
        for parent in p.parents:
            if marker(parent):
                try:
                    return p.parent.relative_to(parent).parts
                except ValueError:
                    break
    return p.parent.parts


def claude_link(text: str) -> str | None:
    """The produced item's claude.ai link in a tool's response: an artifact link first (a result can also mention the
    gallery, claude.ai/code/artifacts, before it; sweep C4), else the first claude.ai link."""
    links = [m.group(0).rstrip(".,)") for m in _CLAUDE_LINK.finditer(text or "")]
    for link in links:
        if re.match(r"https://claude\.ai/(?:code/)?artifact/[A-Za-z0-9_-]+(?:[/?#.]|$)", link):
            return link
    return links[0] if links else None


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
    if tool_name.startswith("mcp__") and "Claude_Docs" in tool_name and tool_name.endswith("__create"):
        return claude_link(response_text)
    if tool_name.startswith("mcp__") and "Claude_Docs" in tool_name and tool_name.endswith("__batch"):
        container = tool_input.get("container") or {}
        if not (isinstance(container, dict) and container.get("create")):
            return None  # the create KEY, not the word anywhere (a container id 'recreate-q3'; sweep C8)
        return claude_link(response_text)
    return None


def _without_secrets(url: str) -> str:
    """A web address as a read may record it: credential parameters, fragment and user info removed (1.18.2 sweep)."""
    if not url.lower().startswith(("http://", "https://")):
        return url
    try:
        from empirica.core.web_snapshot import strip_secrets

        return strip_secrets(url)
    except Exception:
        return url.split("#", 1)[0].split("?", 1)[0]


def read_from_tool(tool_name: str, tool_input: dict) -> str | None:
    """What a read tool call read: a file path, a URL, or a search query (prefixed 'search:')."""
    tool_input = tool_input or {}
    if tool_name == "Read":
        return tool_input.get("file_path") or None
    if tool_name == "WebFetch":
        url = tool_input.get("url")
        return _without_secrets(url) if isinstance(url, str) and url else None
    if tool_name == "WebSearch":
        q = tool_input.get("query")
        return f"search:{q}" if q else None
    if tool_name in ("mcp__claude-in-chrome__navigate", "mcp__cortex__scrape_url"):  # pages read another way (34b9961d)
        url = tool_input.get("url")
        if not (isinstance(url, str) and url.lower().startswith(("http://", "https://"))):
            return None
        # A signed-in page's address can carry a code or token in its query or fragment: never recorded (1.18.2 sweep).
        return _without_secrets(url)
    return None


def _db_practice_root(conn) -> Path | None:
    """The practice root of the database ``conn`` opened (<root>/.empirica/sessions/sessions.db), or None."""
    try:
        for row in conn.execute("PRAGMA database_list").fetchall():
            if row[1] == "main" and row[2]:
                db = Path(row[2])
                return db.parents[2] if db.parent.name == "sessions" and db.parents[1].name == ".empirica" else None
    except Exception:
        return None
    return None


def _repo_relative(ref: str, conn=None) -> str | None:
    """``ref`` relative to the practice the database belongs to, as source-add stores a path inside the repository;
    None otherwise. The root comes from the database itself when it can (1.18.1: the instance's root could be another
    practice's when the database was chosen from the transaction)."""
    try:
        from empirica.core.sources.canonical_path import PORTABLE, normalise

        root = _db_practice_root(conn) if conn is not None else None
        stored, portability = normalise(ref, root) if root else normalise(ref)
        return stored if portability == PORTABLE else None
    except Exception:
        return None


def registered(conn, ref: str) -> bool:
    """True when a source row names this path or URL (see source_id_for)."""
    return source_id_for(conn, ref) is not None


def _same_place(conn, ref: str) -> str | None:
    """The source this names in another spelling of the address, or from another worktree. The rules after it stand without this."""
    from empirica.core.sources.identity import find_source

    try:
        found = find_source(conn, ref, _db_practice_root(conn))
    except Exception:
        return None
    return str(found["id"]) if found else None


def source_id_for(conn, ref: str) -> str | None:
    """The id of a source row naming this path or URL: as given, or a path whose last two parts are the same whole
    parts (never a suffix of a longer folder name, never a LIKE wildcard; 1.17.22 sweep C1). None when none does."""
    if not ref:
        return None
    try:
        hit = conn.execute(
            "SELECT id FROM epistemic_sources WHERE source_url = ? OR canonical_path = ? LIMIT 1", (ref, ref)
        ).fetchone()
        if hit:
            return str(hit[0])
        if ref.startswith("http"):
            return _same_place(conn, ref)
        tail = "/".join(Path(ref).parts[-2:])
        name = Path(ref).name
        relative = _repo_relative(
            ref, conn
        )  # a document at the repository root is stored as 'README.md' (sweep pass 2 #4)
        rows = conn.execute(
            "SELECT id, source_url, canonical_path FROM epistemic_sources WHERE instr(source_url, ?) > 0 "
            "OR instr(canonical_path, ?) > 0",
            (name, name),
        ).fetchall()
    except Exception:
        return None
    for row in rows:
        for value in row[1:]:
            v = str(value or "").removeprefix("file://")
            if v == tail or v.endswith("/" + tail) or (relative and v == relative):
                return str(row[0])
    return _same_place(conn, ref)


def _git_out(root: Path, *args: str) -> str:
    import subprocess

    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _status_arrivals(root: Path, since: float) -> list[tuple[str, str | None]]:
    """Untracked and staged (added, renamed, copied) files whose mtime or ctime is in the window: (path, old path of a
    rename or None), relative to the repository."""

    def in_window(rel: str) -> bool:
        try:
            st = (root / rel).stat()
        except OSError:
            return False
        return max(st.st_mtime, st.st_ctime) >= since

    found: list[tuple[str, str | None]] = []
    status = _git_out(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
    i = 0
    while i < len(status):
        entry = status[i]
        i += 1
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:]
        old = None
        if code[0] in "RC":  # -z puts a rename's old path in the next field
            old = status[i] if i < len(status) else None
            i += 1
        if (code == "??" or code[0] in "ARC") and in_window(rel):
            found.append((rel, old if code[0] == "R" else None))
    return found


def _committed_arrivals(root: Path, since: float) -> list[tuple[str, str | None]]:
    """Files added or renamed by commits this machine's git committer made in the window (a pull of other people's
    commits is not this transaction's work)."""
    email = _git_out(root, "config", "user.email").strip()
    if not email:
        return []  # without an identity, a pull of other people's commits could not be told apart (1.18.2 sweep)
    # -z keeps non-ASCII paths unquoted; '<email>' as a fixed string matches this identity only, not a longer one.
    args = ["log", "-z", f"--since=@{int(since)}", "-M", "--diff-filter=AR", "--name-status", "--format=",
            "--fixed-strings", f"--committer=<{email}>"]  # fmt: skip
    fields = [f for f in _git_out(root, *args).split("\0") if f != ""]
    found: list[tuple[str, str | None]] = []
    i = 0
    while i < len(fields):
        status = fields[i].strip()
        if status == "A" and i + 1 < len(fields):
            found.append((fields[i + 1], None))
            i += 2
        elif status.startswith("R") and i + 2 < len(fields):
            found.append((fields[i + 2], fields[i + 1]))
            i += 3
        else:
            i += 1
    return found


def arrived_in_repo(conn, since: float) -> list[tuple[str, str | None]]:
    """Deliverable documents that arrived in the practice's repository since ``since`` by any route the Write hook does
    not see (cp, mv, git mv, a script, a commit) and that no source names: (absolute path, absolute old path for a
    rename or None). Untracked and staged files count when their mtime or ctime is in the window (an old untracked
    file is not new); commits count when this machine's git committer made them in the window (a pull of other
    people's documents is not this transaction's work). Gitignored files are never listed. Goal 29e55107."""
    if not since or since <= 0:
        return []
    root = _db_practice_root(conn)
    if root is None or not (root / ".git").exists():
        return []
    found = _status_arrivals(root, since) + _committed_arrivals(root, since)
    out: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for rel, old in found:
        rel_parts = {part.lower() for part in Path(rel).parts}
        if rel in seen or not rel.lower().endswith(DOCUMENT_EXTENSIONS) or (_NOT_DELIVERABLE_PARTS & rel_parts):
            continue
        seen.add(rel)
        path = str(root / rel)
        if (root / rel).is_file() and not registered(conn, path):
            out.append((path, str(root / old) if old else None))
    return out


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
    import shlex

    title = shlex.quote(Path(ref).name) if not ref.startswith("http") else "'<title>'"
    flag = f"--url {shlex.quote(ref)}" if ref.startswith("http") else f"--path {shlex.quote(ref)}"
    return f"empirica source-add {flag} --title {title} --praxic"  # valid shell for any name (sweep C5)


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


# --- held citations (goal 26056aa1, David 2026-12-06: a per-practice setting, off by default) ------------------------

#: Artifact tables that carry epistemic_source, with the column holding their text.
_CITABLE = (
    ("finding", "project_findings", "finding"),
    ("unknown", "project_unknowns", "unknown"),
    ("assumption", "assumptions", "assumption"),
    ("decision", "decisions", "choice"),
    ("dead_end", "project_dead_ends", "approach"),
    ("mistake", "mistakes_made", "mistake"),
)


def citations_held(project_path) -> bool:
    """True when the practice set `sources: {citations: held}` in .empirica/project.yaml. Off by default: some people
    do not want sources forced ('might be seen as too academic')."""
    try:
        import yaml

        data = yaml.safe_load((Path(project_path) / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
        value = ((data.get("sources") or {}) if isinstance(data, dict) else {}).get("citations")
    except Exception:
        return False
    return str(value or "").strip().lower() == "held"


SUBAGENT_CAPTURE_MODES = ("off", "listed", "held")


def subagent_capture(project_path) -> str:
    """`subagents: {capture: off | listed | held}` in .empirica/project.yaml; listed by default (goal 3e1112c0, David
    2026-12-11): subagent threads run in parallel, so the practitioner who started them manages the graph. off records
    nothing; listed registers each transcript as a source and POSTFLIGHT lists the untriaged ones; held makes POSTFLIGHT
    refuse until each is triaged (source-update --review) or exempted with a reason."""
    try:
        import yaml

        data = yaml.safe_load((Path(project_path) / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
        value = ((data.get("subagents") or {}) if isinstance(data, dict) else {}).get("capture")
    except Exception:
        return "listed"
    if value is False:
        return "off"  # YAML reads a bare `off` (or `no`) as false: `capture: off` must mean off, not the default
    value = str(value or "").strip().lower()
    return value if value in SUBAGENT_CAPTURE_MODES else "listed"


def untriaged_subagent_transcripts(conn, session_id: str) -> list[tuple[str, str]]:
    """(id, title) of this session's subagent transcripts nobody has triaged (reviewed) yet. Scoped to the session, not a
    time window: another session's subagent never blocks this one, a transcript registered between transactions is
    listed, and an untriaged one stays listed for the rest of the session (sessions roll over at compaction), so opening
    a new transaction does not escape 'held'."""
    try:
        rows = conn.execute(
            "SELECT id, title FROM epistemic_sources WHERE source_type = 'subagent_transcript' AND last_reviewed_at IS NULL "
            "AND COALESCE(archived, 0) = 0 AND session_id = ? ORDER BY discovered_at",
            (session_id,),
        ).fetchall()
    except Exception:
        return []
    return [(str(r[0]), str(r[1] or "")) for r in rows]


def uncited_search_artifacts(conn, session_id: str, since: float) -> list[tuple[str, str, str]]:
    """(type, id, text) for artifacts logged in this session since ``since``, tagged as coming from a search (search or
    mixed), that link no source (no sourced_from edge). A table without the columns is skipped."""
    out: list[tuple[str, str, str]] = []
    for kind, table, text_col in _CITABLE:
        # A link counts only when it reaches a real source (an edge to nothing, e.g. --source with a mistyped id, does
        # not; 1.18.1 sweep). A store without the sources table falls back to the edge alone.
        real = (
            " AND (e.to_id IN (SELECT id FROM epistemic_sources) OR e.to_id IN "
            "(SELECT cortex_uuid FROM epistemic_sources WHERE cortex_uuid IS NOT NULL) OR (length(e.to_id) >= 8 AND "
            "EXISTS (SELECT 1 FROM epistemic_sources s WHERE substr(s.id, 1, length(e.to_id)) = e.to_id)))"
        )  # a source cited by an id prefix (--source abcd1234) is stored as given, and counts
        rows = None
        for check in (real, ""):
            try:
                rows = conn.execute(
                    f"SELECT id, {text_col} FROM {table} WHERE session_id = ? AND created_timestamp >= ? "
                    "AND epistemic_source IN ('search', 'mixed') AND NOT EXISTS ("
                    f"SELECT 1 FROM artifact_edges e WHERE e.from_id = {table}.id AND e.relation = 'sourced_from'{check})",
                    (session_id, since),
                ).fetchall()
                break
            except Exception:
                continue
        if rows is None:
            continue
        out.extend((kind, str(r[0]), str(r[1] or "")) for r in rows)
    return out
