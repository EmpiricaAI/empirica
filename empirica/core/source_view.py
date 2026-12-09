"""Load one source or artifact and render it for a browser page or the cockpit's artifacts pane (goal 30306836).

Both views read this practice's own store and files, so a local item is shown without leaving the machine. How each item
is shown comes from ``display_class``. File paths resolve inside the practice only (as the daemon's content route does):
a stored path that escapes the practice root is not read.
"""

from __future__ import annotations

import html
import json
import mimetypes
import re
from pathlib import Path
from typing import Any

from empirica.core.source_display import display_class

_PATH_PREFIXES = ("", ".empirica/sources", "docs", "docs/sources")
_MAX_TEXT_BYTES = 1024 * 1024

#: The table each artifact type lives in, and the field that names it.
ARTIFACT_TYPES = {
    "project_findings": ("finding", "finding"),
    "project_unknowns": ("unknown", "unknown"),
    "project_dead_ends": ("dead_end", "approach"),
    "mistakes_made": ("mistake", "mistake"),
    "assumptions": ("assumption", "assumption"),
    "decisions": ("decision", "choice"),
    "goals": ("goal", "objective"),
}
_SKIPPED_FIELDS = {"id", "project_id", "session_id", "transaction_id", "goal_id", "subtask_id", "finding_data"}


def _row(conn, sql: str, args: tuple) -> dict | None:
    cur = conn.execute(sql, args)
    names = [d[0] for d in cur.description]
    r = cur.fetchone()
    return dict(zip(names, r)) if r else None


def _local_path(raw: str) -> str:
    """A stored path or file:// URL as a plain path (pass-2 audit: file:// was never parsed by any local reader)."""
    from urllib.parse import unquote, urlparse

    if raw.lower().startswith("file://"):
        return unquote(urlparse(raw).path)
    return raw


def _missing_reason(root: Path, raw: str) -> str:
    """Why a stored path is not shown: no_path, outside_practice (a real file outside the practice root, never read), or
    deleted (no such file where the practice keeps sources)."""
    raw = _local_path(raw or "")
    if not raw:
        return "no_path"
    try:
        if Path(raw).is_absolute() and Path(raw).is_dir():
            return "folder"
    except OSError:
        pass
    try:
        target = Path(raw).resolve() if Path(raw).is_absolute() else (root / raw).resolve()
        target.relative_to(root)
    except ValueError:
        return "outside_practice"
    except (OSError, RuntimeError):
        return "deleted"
    return "deleted"


def _inside(root: Path, raw: str) -> Path | None:
    """The first existing file for ``raw`` under the practice root's usual source folders; None if none, or if it escapes."""
    raw = _local_path(raw or "")
    if not raw:
        return None
    for prefix in _PATH_PREFIXES:
        candidate = (root / prefix / raw) if prefix else (root / raw)
        try:
            resolved = candidate.resolve()
            resolved.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            continue
        try:
            if resolved.is_file():
                return resolved
        except OSError:
            continue
    return None


def _read_text_ex(path: Path) -> tuple[str | None, bool]:
    """The text of a file up to _MAX_TEXT_BYTES and whether it was cut. A cut inside a multi-byte character drops only
    that character; text that is not UTF-8 is read as Latin-1 (every byte decodes) rather than shown as nothing."""
    try:
        with path.open("rb") as f:
            data = f.read(_MAX_TEXT_BYTES + 1)
    except OSError:
        return None, False
    truncated = len(data) > _MAX_TEXT_BYTES
    data = data[:_MAX_TEXT_BYTES]
    try:
        return data.decode("utf-8"), truncated
    except UnicodeDecodeError as e:
        if truncated and e.start >= len(data) - 3:
            try:
                return data[: e.start].decode("utf-8"), truncated
            except UnicodeDecodeError:
                pass
        return data.decode("latin-1"), truncated


def _read_text(path: Path) -> str | None:
    text, truncated = _read_text_ex(path)
    if text is not None and truncated:
        text += f"\n\n… truncated at {_MAX_TEXT_BYTES // (1024 * 1024)} MiB; the full file is at {path}"
    return text


def _load_source(conn, source_id: str, root: Path) -> dict | None:
    row = _row(conn, "SELECT * FROM epistemic_sources WHERE id = ? OR cortex_uuid = ?", (source_id, source_id))
    if not row:
        return None
    url = row.get("source_url") or ""
    display = display_class(row.get("mime_type"), row.get("source_type"), url or row.get("canonical_path"))
    view: dict[str, Any] = {
        "kind": "source",
        "type": row.get("source_type") or "source",
        "id": row["id"],
        "title": row.get("title") or url or row["id"],
        "display": display,
        "description": row.get("description") or "",
        "visibility": row.get("visibility") or "local",
    }
    if url.lower().startswith(("http://", "https://")):
        view["url"] = url
        return view
    if url.lower().startswith("cortex://"):
        view["missing"] = "cortex_link"
        view["cortex_ref"] = url[len("cortex://") :]
        return view
    if url.lower().startswith("practice://"):
        return _pointer_view(view, url, root, display)
    path = _inside(root, url) or _inside(root, row.get("canonical_path") or "")
    if not path and _added_here(conn, row):
        path = _outside_ok(url) or _outside_ok(row.get("canonical_path") or "")
    if path:
        view["path"] = str(path)
        if display in ("text", "markdown"):
            view["text"] = _read_text(path)
    else:
        view["missing"] = _missing_reason(root, url or row.get("canonical_path") or "")
    return view


def _pointer_view(view: dict, url: str, root: Path, display: str) -> dict:
    """A source owned by another practice (goal 5523eef5): its title, owner and path; the content only when the owner
    shares it (David: a document its owner keeps local shows a pointer only)."""
    from empirica.core import practice_pointer as pp

    owned = pp.load(url, root)
    if not owned:
        view["missing"] = "owner_unreachable"
        view["owner"] = (pp.parse(url) or ("?", ""))[0]
        return view
    view.update({k: v for k, v in owned.items() if k != "path"})
    path = owned.get("path")
    if path is None:
        view["missing"] = "owned_local" if owned["owner_visibility"] == "local" else "owned_unreadable"
        return view
    view["path"] = str(path)
    view["display"] = display = display_class(
        None, None, str(path)
    )  # the owner's file says what it is, not the pointer
    if display in ("text", "markdown"):
        view["text"] = _read_text(path)
    return view


def _added_here(conn, row: dict) -> bool:
    """True when this machine added the source: its session is in this practice's store and was not created by a
    rebuild from notes (ai_id 'rebuilt'). A row that arrived from elsewhere is never followed outside the practice
    (goal 4672a18c, David 2026-12-07)."""
    sid = row.get("session_id")
    if not sid:
        return False
    try:
        hit = conn.execute("SELECT ai_id FROM sessions WHERE session_id = ? LIMIT 1", (sid,)).fetchone()
    except Exception:
        return False
    return bool(hit) and str(hit[0] or "") != "rebuilt"


def _outside_ok(raw: str) -> Path | None:
    """An existing file outside the practice that may be shown: resolved (symlinks followed) and with no hidden folder or
    file anywhere on its path (~/.ssh, ~/.config, a repo's .git), so a source can never read a private file."""
    raw = _local_path(raw or "")
    if not raw or not Path(raw).is_absolute():
        return None
    try:
        target = Path(raw).resolve()
    except (OSError, RuntimeError):
        return None
    if any(part.startswith(".") for part in target.parts[1:]):
        return None
    try:
        return target if target.is_file() else None
    except OSError:
        return None


def _load_artifact(conn, artifact_id: str) -> dict | None:
    for table, (atype, title_field) in ARTIFACT_TYPES.items():
        try:
            row = _row(conn, f"SELECT * FROM {table} WHERE id = ?", (artifact_id,))
        except Exception:
            continue
        if not row:
            continue
        lines = [
            f"{k}: {v}"
            for k, v in row.items()
            if k not in _SKIPPED_FIELDS and k != title_field and v not in (None, "", "{}", "[]")
        ]
        return {
            "kind": "artifact",
            "type": atype,
            "id": row["id"],
            "title": str(row.get(title_field) or row["id"]),
            "display": "text",
            "text": "\n".join(lines),
            "visibility": row.get("visibility") or "local",
            "cites": cited_sources(conn, row["id"]),
        }
    return None


def cited_sources(conn, artifact_id: str) -> list[dict]:
    """[{id, title}] of the sources an artifact cites (sourced_from edges), so they can be opened from it (goal
    81430ee4)."""
    try:
        rows = conn.execute(
            "SELECT s.id, COALESCE(s.title, s.source_url, s.id) FROM artifact_edges e "
            "JOIN epistemic_sources s ON s.id = e.to_id WHERE e.from_id = ? AND e.relation = 'sourced_from'",
            (artifact_id,),
        ).fetchall()
    except Exception:
        return []
    return [{"id": r[0], "title": str(r[1])} for r in rows]


def load(conn, item: dict, project_root: str) -> dict | None:
    """The view of a resolved item ({kind, id}): title, display class, and its text, path or url when there is one."""
    root = Path(project_root).resolve()
    if item.get("kind") == "source":
        return _load_source(conn, item["id"], root)
    return _load_artifact(conn, item["id"])


def _is_pdf(path: str) -> bool:
    """The file really is a PDF: its first bytes say so, whatever its name (a stored PDF may have no extension)."""
    try:
        with open(path, "rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


_EMBED_MAX = 8 * 1024 * 1024
#: Said when a source's file is not shown, by reason (pass-2 audit: one message covered three different cases).
_MISSING_TEXT = {
    "deleted": "The file is deleted (not found where it was recorded); re-point it with source-update.",
    "outside_practice": "The file is outside practice and was not added on this machine (or sits in a hidden folder), so it is not read from here. Open it directly.",
    "no_path": "This source records no path or address (no path).",
    "folder": "This source is a folder, not a file: open the folder directly, or register the documents in it.",
    "cortex_link": "A Cortex proposal, not a file: open it with `empirica mailbox show {ref}`.",
    "owned_local": "Owned by practice {owner}, which keeps it local: '{owner_title}' at {owner_path}. Open it in that practice.",
    "owned_unreadable": "Owned by practice {owner} ('{owner_title}' at {owner_path}); its file is not readable here.",
    "owner_unreachable": "Owned by practice {owner}, which is not on this machine.",
}


def _embed(path: str, mime: str | None = None) -> str:
    """A data: URI for a file up to 8 MB, so the page needs no link into the practice's hidden folders (snap browsers
    cannot read them, 2026-12-04); larger files keep a file:// link."""
    import base64

    p = Path(path)
    try:
        if p.stat().st_size <= _EMBED_MAX:
            mime = mime or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"
    except OSError:
        pass
    return p.as_uri()


def _markdown_html(text: str) -> str:
    """Markdown rendered to HTML (headings, lists, tables, code); raw HTML inside it is escaped, so nothing runs. Falls
    back to preformatted text when markdown-it is not installed."""
    try:
        from markdown_it import MarkdownIt

        return MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").render(text)
    except Exception:
        return f"<pre>{html.escape(text)}</pre>"


_TABLE_MAX_ROWS = 2000


def _text_html(text: str, name: str) -> str:
    """Text by its kind (goal c2e98118): csv and tsv as a table, json indented, code highlighted by its file name
    (Pygments, rich's dependency), anything else preformatted. Every cell and token is escaped, so nothing runs."""
    import csv
    import io

    low = name.lower()
    if low.endswith((".csv", ".tsv")):
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter="\t" if low.endswith(".tsv") else ","))
        except csv.Error:
            rows = []
        if rows:
            head, body = rows[0], rows[1 : _TABLE_MAX_ROWS + 1]
            out = ["<table><thead><tr>", *(f"<th>{html.escape(c)}</th>" for c in head), "</tr></thead><tbody>"]
            out += ["<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in body]
            more = len(rows) - 1 - len(body)
            out.append("</tbody></table>" + (f"<p>… {more} more rows</p>" if more > 0 else ""))
            return "".join(out)
    if low.endswith(".json"):
        try:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except ValueError:
            pass
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import get_lexer_for_filename
        from pygments.util import ClassNotFound

        try:
            lexer = get_lexer_for_filename(name or "x.txt", stripnl=False)
        except ClassNotFound:
            lexer = None
        if lexer is not None and lexer.name != "Text only":
            return highlight(text, lexer, HtmlFormatter(noclasses=True, nobackground=True))
    except ImportError:
        pass
    return f"<pre>{html.escape(text)}</pre>"


def missing_text(view: dict) -> str:
    """Why this item's content is not shown, in words (with a Cortex link's reference filled in)."""
    reason = view.get("missing") or ""
    text = _MISSING_TEXT.get(reason, reason).replace("{ref}", str(view.get("cortex_ref") or ""))
    for key in ("owner", "owner_title", "owner_path"):
        text = text.replace("{" + key + "}", str(view.get(key) or ""))
    return text


def render_html(view: dict) -> str:
    """A self-contained page for one item. Every value is escaped; media embed the local file."""
    esc = html.escape
    title = esc(str(view.get("title") or ""))
    meta = esc(
        f"{view.get('type', '')} · {view.get('display', '')} · {view.get('visibility', '')} · {view.get('id', '')}"
    )
    body = ""
    display = view.get("display")
    path = view.get("path")
    uri = Path(path).as_uri() if path else ""
    if view.get("url"):
        body = f'<p><a href="{esc(view["url"])}" rel="noopener noreferrer">{esc(view["url"])}</a></p>'
    elif display == "markdown" and view.get("text") is not None:
        body = f"<article>{_markdown_html(view['text'])}</article>"
    elif display == "text" and view.get("text") is not None:
        body = _text_html(view["text"], str(view.get("path") or view.get("title") or ""))
    elif display == "image" and path:
        body = f'<img src="{esc(_embed(path))}" alt="{title}">'
    elif display == "pdf" and path:
        if _is_pdf(path):
            body = (
                f'<embed src="{esc(_embed(path, "application/pdf"))}" type="application/pdf" width="100%" height="90%">'
            )
        else:  # the address said pdf but the file is not one (svg, html): never embedded, it could run script (A5)
            body = f"<p>The file is not a PDF: {esc(Path(path).name)}</p>"
    elif display in ("audio", "video") and path:
        body = f'<{display} controls src="{esc(_embed(path))}"></{display}>'
    elif uri:
        body = f'<p><a href="{esc(uri)}">{esc(path or "")}</a></p>'
    else:
        body = f"<p>{esc(missing_text(view) or 'No content stored on this machine for this item.')}</p>"
    desc = f"<p>{esc(view['description'])}</p>" if view.get("description") else ""
    if view.get("cites"):
        items = "".join(f"<li>{esc(c['title'])} <code>{esc(c['id'][:8])}</code></li>" for c in view["cites"])
        desc += f"<p class='m'>Cites:</p><ul>{items}</ul>"
    return (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>{title}</title><style>body{{font-family:system-ui,sans-serif;max-width:60rem;margin:2rem auto;"
        "padding:0 1rem}pre{white-space:pre-wrap;background:#f4f4f4;padding:1rem}img{max-width:100%}"
        "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.3rem .6rem}code{background:#f4f4f4}"
        ".m{color:#666;font-size:.9rem}</style></head>"
        f"<body><h1>{title}</h1><p class='m'>{meta}</p>{desc}{body}</body></html>"
    )


_CONTROL = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b.|[\x00-\x08\x0b-\x1f\x7f]")


def _plain(text) -> str:
    """Text with terminal control sequences removed (OSC 52 writes the clipboard; CSI moves the cursor); newlines and
    tabs stay. The HTML view escapes; the pane must strip (sweep 2)."""
    return _CONTROL.sub("", str(text))


def render_terminal(view: dict, max_lines: int | None = None) -> str:
    """Plain text for the cockpit pane, control sequences stripped. With max_lines, the output fits that many lines and
    the header stays on screen: the body is cut and the last line says how much is left and where to read it all."""
    head = (
        f"{view.get('title')}\n{view.get('type')} · {view.get('display')} · {view.get('visibility')} · {view.get('id')}"
    )
    parts = [head, "─" * min(80, max(20, len(str(view.get("title") or ""))))]
    if view.get("description"):
        parts.append(str(view["description"]))
    if view.get("url"):
        parts.append(view["url"])
    elif view.get("text") is not None:
        parts.append(view["text"])
    elif view.get("path"):
        parts.append(f"file: {view['path']}")
    if view.get("missing"):
        parts.append(missing_text(view))
    for cited in view.get("cites") or []:
        parts.append(f"cites: {cited['title']} ({cited['id'][:8]}; open it with source-show {cited['id'][:8]})")
    out = _plain("\n".join(parts))
    if max_lines and max_lines > 3:
        lines = out.splitlines()
        if len(lines) > max_lines:
            rest = len(lines) - (max_lines - 1)
            more = f"… {rest} more lines: source-show {str(view.get('id') or '')[:8]} --to browser for the rest"
            out = "\n".join([*lines[: max_lines - 1], more])
    return out


def to_json(view: dict) -> str:
    return json.dumps(view, default=str)
