"""``empirica source-show <id> [--to auto|pane|browser|phone]``: show one source or artifact where the person is
(goal 30306836, David 2026-12-03).

- pane: the cockpit's artifacts pane (``source-show --watch`` in a tmux pane, tagged @empirica_role=artifacts) renders it
  by ``display_class``; when none runs, ``--create-pane`` opens one. Markdown goes to the cockpit's docs pane (the pane
  tagged @empirica_pane_role=docs) through ``cockpit-doc`` when there is one; nothing is ever typed into it, and when
  ``cockpit-doc`` does not take the file it falls to a free shell pane (glow, bat, less) or reports no pane.
- browser: a page only its owner can read, under ~/.empirica/show/, opened in the default browser.
- phone: Cortex's ``POST /v1/show`` resolves it as the caller and sends one notification whose link opens a read-only
  view for 24 h (the link is never returned here). Needs Cortex and a non-local item.
- auto: the pane when the person is at the machine (a tmux client's last keypress within 10 minutes), the browser when
  no pane runs, the phone when they are away.

The pane and the browser read this machine only, so a local item is shown there without leaving it. Core resolves the id
first: a source by id or cortex_uuid, else an artifact.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

ARTIFACT_TABLES = (
    "project_findings",
    "project_unknowns",
    "project_dead_ends",
    "mistakes_made",
    "assumptions",
    "decisions",
    "goals",
)


def _open_db():
    from empirica.data.session_database import SessionDatabase

    return SessionDatabase()


def _cortex(args) -> tuple[str | None, str | None]:
    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    return _resolve_cortex_config(args)


def _post_json(url: str, bearer: str, payload: dict, timeout: float = 30.0) -> tuple[int, dict]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        from empirica.core.cortex_capability import annotate_unavailable

        try:  # a 501 names its capability under 'error', so callers that print it say what is missing, not "HTTP 501"
            return e.code, annotate_unavailable(e.code, json.loads(e.read().decode("utf-8") or "{}"))
        except Exception:
            return e.code, {"error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return 0, {"error": f"{type(e).__name__}: {e}"}


def _post_bytes(url: str, bearer: str, body: bytes, headers: dict, timeout: float = 120.0) -> tuple[int, dict]:
    """POST raw bytes (Cortex's /v1/show/upload); (status, json body), never raises."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url, data=body, method="POST", headers={"Authorization": f"Bearer {bearer}", **headers}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        from empirica.core.cortex_capability import annotate_unavailable

        try:  # a 501 names its capability under 'error', so callers that print it say what is missing, not "HTTP 501"
            return e.code, annotate_unavailable(e.code, json.loads(e.read().decode("utf-8") or "{}"))
        except Exception:
            return e.code, {"error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return 0, {"error": f"{type(e).__name__}: {e}"}


#: Said with every phone send (David 2026-12-03): the link opens without sign-in.
LINK_WARNING = "The link opens without a sign-in: anyone you forward it to can see the item until it expires."


def _upload_limit() -> int:
    """The largest body Cortex takes: the cap reconcile learned from a 413 this run, else its default (50 MiB)."""
    from empirica.cli.command_handlers import sources_reconcile_commands as rc

    return min(rc._SMALL_BODY_THRESHOLD, rc._learned_limit) if rc._learned_limit else rc._SMALL_BODY_THRESHOLD


def _local_body(item: dict) -> tuple[bytes, str, str] | str | None:
    """(bytes, MIME type, title) of a local item for an upload: a source's file, else its text (an artifact, or a
    source without a file here: its title, description and address)."""
    import mimetypes

    from empirica.core import source_view

    db = _open_db()
    try:
        view = source_view.load(db.conn, item, _root_of(db))
    finally:
        db.close()
    if not view:
        return None
    if view.get("missing") in ("deleted", "outside_practice"):
        return view["missing"]  # its file is not here: never a stub, the caller refuses with the reason (pass-2 audit)
    title = str(view.get("title") or item["id"])[:200]
    path = view.get("path")
    if path:
        try:
            if Path(path).stat().st_size > _upload_limit():
                return "too_large"  # checked before reading: a large file is never loaded only to be refused
            data = Path(path).read_bytes()
            return data, (mimetypes.guess_type(path)[0] or "application/octet-stream"), title
        except OSError:
            pass
    text = source_view.render_terminal(view)
    from empirica.core.sources import outgoing

    return (outgoing.text(text) or "").encode("utf-8"), "text/plain; charset=utf-8", title


def _upload(args, item: dict, cortex_url: str, bearer: str, *, notify: bool = True) -> tuple[dict | None, dict | None]:
    """Upload a local item's copy to Cortex for the person alone: (Cortex's reply, None), or (None, a failure payload
    with its hint). ``notify=False`` sends X-Show-Notify: 0 (cortex 46047bf5e): stored, no push, so a list that carries
    it is the one notification."""
    from urllib.parse import quote

    body = _local_body(item)
    if body is None:
        return None, {"ok": False, "error": "not_loaded", "hint": "the item could not be read"}
    if body == "too_large":
        hint = f"too large for the phone (Cortex takes up to {_upload_limit() // (1024 * 1024)} MiB); use --to browser or --to pane"
        return None, {"ok": False, "error": "too_large", "limit_bytes": _upload_limit(), "hint": hint}
    if isinstance(body, str):
        from empirica.core.source_view import _MISSING_TEXT

        return None, {"ok": False, "error": body, "hint": _MISSING_TEXT.get(body, body)}
    data, mime, title = body
    from empirica.cli.command_handlers.sources_reconcile_commands import _upload_timeout
    from empirica.core.sources import outgoing

    headers = {
        "Content-Type": mime,
        "X-Show-Title": quote(outgoing.text(title) or "", safe=""),
        "X-Show-Local-Id": item["id"],
    }
    if not notify:
        headers["X-Show-Notify"] = "0"
    if getattr(args, "practice", None):
        headers["X-Show-Practice"] = re.sub(r"[\r\n]", "", args.practice)  # a header cannot carry a line break
    url = f"{cortex_url.rstrip('/')}/v1/show/upload"
    status, reply = _post_bytes(url, bearer, data, headers, timeout=_upload_timeout(len(data)))
    if status == 413:
        limit = reply.get("limit_bytes")
        took = f"Cortex takes up to {limit} bytes" if isinstance(limit, int) else "Cortex refused it as too large"
        hint = f"too large for the phone ({len(data)} bytes; {took}); use --to browser or --to pane"
        return None, {"ok": False, "error": "too_large", "limit_bytes": limit, "hint": hint}
    if status == 429:
        hint = "the hourly limit for sending to the phone is reached; try later, or use --to browser"
        return None, {"ok": False, "error": "limit_reached", "hint": hint}
    if not (status == 200 and reply.get("ok")):
        error = reply.get("error") or f"HTTP {status}"
        return None, {"ok": False, "error": error, "status": status, "hint": error}
    return reply, None


def _upload_local(args, item: dict, cortex_url: str, bearer: str, done) -> int:
    """A local item to the phone, for the person alone (David 2026-12-03): Cortex stores the copy for them only and
    deletes it after 24 h; the item stays local here and is not in Cortex's catalogue."""
    reply, failed = _upload(args, item, cortex_url, bearer)
    if failed or reply is None:
        failed = failed or {"ok": False, "error": "no_reply", "hint": "Cortex gave no answer"}
        return done(failed, f"❌ {failed['hint']}")
    kind = "artifact" if item["kind"] == "artifact" else "source"
    share = f"empirica update-artifacts (type {kind}, id {item['id']}, visibility shared)"
    note = (
        "Sent for you alone: a copy is held on Cortex for 24 h, then deleted; the item stays local here. "
        + LINK_WARNING
    )
    result = {
        "ok": True, "to": "phone", "uploaded": True, "kind": reply.get("kind"), "ref": reply.get("ref"),
        "sent": reply.get("sent"), "link_expires_at": reply.get("link_expires_at"), "note": note,
        "suggest_share": f"To share it with your organisation from now on: {share}",
    }  # fmt: skip
    human = f"📱 {note}\n   Want it shared with your organisation? {share}"
    return done(result, human)


def _one(conn, sql: str, ref: str) -> tuple | None:
    """The single row whose id is ``ref`` or starts with it (8 characters at least); None when none or several match."""
    try:
        rows = conn.execute(sql + " = ?", (ref,)).fetchall()
        prefix = ref.replace("%", "").replace("_", "")  # ids are hex and dashes: a wildcard is never part of one
        if not rows and len(prefix) >= 8:  # measured after stripping: "________" is no prefix (sweep 2)
            rows = conn.execute(sql + " LIKE ?", (prefix + "%",)).fetchall()
    except Exception:
        return None
    return rows[0] if len(rows) == 1 else None


def resolve(conn, ref: str) -> dict | None:
    """{kind, ref, visibility, id} for an id held here: a source (by id, then cortex_uuid), else an artifact. A prefix
    must be unique across all of them: one that matches a source and an artifact resolves nothing (sweep 2)."""
    from empirica.data.visibility import normalize_source_visibility, normalize_visibility

    matches: list[dict] = []
    row = _one(conn, "SELECT id, visibility, cortex_uuid FROM epistemic_sources WHERE id", ref) or _one(
        conn, "SELECT id, visibility, cortex_uuid FROM epistemic_sources WHERE cortex_uuid", ref
    )
    if row:
        matches.append(
            {"kind": "source", "id": row[0], "ref": row[2] or row[0], "visibility": normalize_source_visibility(row[1])}
        )
    for table in ARTIFACT_TABLES:
        row = _one(conn, f"SELECT id, visibility FROM {table} WHERE id", ref)
        if row:
            matches.append(
                {"kind": "artifact", "id": row[0], "ref": row[0], "visibility": normalize_visibility(row[1])}
            )
    exact = [m for m in matches if ref in (m["id"], m["ref"])]
    if exact:
        return exact[0]
    return matches[0] if len(matches) == 1 else None


def _words(text: str) -> list[str]:
    import re

    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) >= 2]


#: Words that say nothing about which item is meant ("open the pricing doc"): not matched, not scored (sweep 2).
_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "doc",
        "docs",
        "document",
        "file",
        "for",
        "from",
        "get",
        "give",
        "in",
        "into",
        "is",
        "it",
        "its",
        "let",
        "me",
        "my",
        "of",
        "on",
        "open",
        "or",
        "please",
        "pull",
        "put",
        "send",
        "show",
        "that",
        "the",
        "their",
        "this",
        "to",
        "up",
        "us",
        "we",
        "what",
        "which",
        "with",
        "you",
        "your",
    ]
)


def search(conn, query: str, limit: int = 200) -> list[dict]:
    """Sources and artifacts here matching the words, best first. Common words are dropped; every remaining word must
    match (in a source's title or description, or an artifact's text), else any of them. A word in a source's title
    scores 3, in an artifact's text 2 (its whole text stands as its title, so it matches more by chance), in a
    description or address 1. Archived sources are left out. Lexical on purpose: it runs without Qdrant, and a person
    names what they remember of a title."""
    from empirica.core.source_view import ARTIFACT_TYPES
    from empirica.data.visibility import normalize_source_visibility, normalize_visibility

    words = [w for w in _words(query) if w not in _STOP_WORDS] or _words(query)
    if not words:
        return []

    def score(title: str, other: str = "", in_title: int = 3) -> int:
        t, o = set(_words(title)), set(_words(other))
        return sum(in_title if w in t else 1 if w in o else 0 for w in words)

    def rows_for(match_all: bool) -> list[dict]:
        joiner = " AND " if match_all else " OR "
        cap = f" LIMIT {int(limit) * (5 if match_all else 1)}"  # all-words matches are few; both stay bounded
        found: list[dict] = []
        source_clause = joiner.join(["(lower(title) LIKE ? OR lower(description) LIKE ?)"] * len(words))
        try:
            rows = conn.execute(
                "SELECT id, title, description, source_url, visibility, cortex_uuid FROM epistemic_sources "
                f"WHERE coalesce(archived, 0) = 0 AND ({source_clause}){cap}",
                tuple(a for w in words for a in (f"%{w}%", f"%{w}%")),
            ).fetchall()
        except Exception:
            rows = []
        for r in rows:
            found.append(
                {
                    "kind": "source", "id": r[0], "ref": r[5] or r[0], "visibility": normalize_source_visibility(r[4]),
                    "type": "source", "title": r[1] or r[3] or r[0],
                    "score": score(r[1] or "", f"{r[2] or ''} {r[3] or ''}"),
                }
            )  # fmt: skip
        for table, (atype, field) in ARTIFACT_TYPES.items():
            clause = joiner.join([f"lower({field}) LIKE ?"] * len(words))
            try:
                rows = conn.execute(
                    f"SELECT id, {field}, visibility FROM {table} WHERE {clause}{cap}", tuple(f"%{w}%" for w in words)
                ).fetchall()
            except Exception:
                continue
            for r in rows:
                found.append(
                    {
                        "kind": "artifact", "id": r[0], "ref": r[0], "visibility": normalize_visibility(r[2]),
                        "type": atype, "title": str(r[1] or r[0]), "score": score(str(r[1] or ""), in_title=2),
                    }
                )  # fmt: skip
        return [f for f in found if f["score"] > 0]

    found = rows_for(match_all=True) or rows_for(match_all=False)
    found.sort(key=lambda f: (-f["score"], f["kind"] != "source"))
    return found


def is_clear(found: list[dict]) -> bool:
    """One match, or the best scoring at least half again as much as the next: show it without asking."""
    if not found:
        return False
    if len(found) == 1:
        return True
    return found[0]["score"] >= 1.5 * found[1]["score"]


def _when(value) -> str:
    """Cortex returns the expiry as epoch seconds; say it as a local time."""
    from datetime import datetime

    try:
        return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return str(value)


AWAY_AFTER_SECONDS = 600
PANE_ROLE = "artifacts"
_SHELLS = {"bash", "zsh", "sh", "fish", "dash", "ksh", "tcsh", "csh", "nu", "tmux"}


def _tmux(*argv: str) -> str | None:
    """tmux's stdout, or None when there is no tmux server or the call fails."""
    import shutil
    import subprocess

    if not shutil.which("tmux"):
        return None
    try:
        r = subprocess.run(["tmux", *argv], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def at_machine(away_after: float = AWAY_AFTER_SECONDS) -> bool | None:
    """True when a tmux client had a keypress within ``away_after`` seconds, False when none did, None when nobody can tell
    (no tmux, or a server with no client attached): then the caller assumes the person is here."""
    out = _tmux("list-clients", "-F", "#{client_name} #{client_activity}")
    if out is None:
        return None  # no tmux here: nobody can tell
    if not out.strip():
        # No client attached cannot tell: the cockpit keeps a tmux server as a service, and a person may be working in a
        # terminal outside tmux (sweep 3, reversing sweep 2). Cortex's presence signal would tell; it is not read yet.
        return None
    latest = 0.0
    for line in out.splitlines():
        try:
            latest = max(latest, float(line.rsplit(" ", 1)[1]))
        except (IndexError, ValueError):
            continue
    return (time.time() - latest) <= away_after if latest else None


def find_pane() -> str | None:
    """The tmux pane running the artifacts viewer (it tags itself with @empirica_role=artifacts), if any."""
    out = _tmux("list-panes", "-a", "-F", "#{pane_id} #{@empirica_role} #{pane_current_command}")
    for line in (out or "").splitlines():
        parts = line.split(" ")
        if len(parts) >= 3 and parts[1] == PANE_ROLE and parts[2] not in _SHELLS:
            return parts[0]  # a tag left on a pane whose viewer exited (back at a shell) is not a pane (sweep 2)
    return None


def create_pane() -> str | None:
    """Open the viewer beside the current pane (inside tmux), else as a window in the first tmux session; None without
    tmux. The viewer tags its own pane, so find_pane sees it from then on."""
    import os

    # exec: tmux runs this as `<default-shell> -c ...`; under fish or dash the shell stays the pane's command, and
    # find_pane would never see the viewer (sweep 3).
    command = "exec empirica source-show --watch"
    if os.environ.get("TMUX"):
        out = _tmux("split-window", "-h", "-l", "40%", "-d", "-P", "-F", "#{pane_id}", command)
    else:
        sessions = (_tmux("list-sessions", "-F", "#{session_name}") or "").split()
        if not sessions:
            return None
        out = _tmux("new-window", "-d", "-t", sessions[0], "-n", PANE_ROLE, "-P", "-F", "#{pane_id}", command)
    pane = (out or "").strip() or None
    if pane:
        _tmux("set-option", "-p", "-t", pane, "@empirica_role", PANE_ROLE)
    return pane


def choose_target(*, pane: bool, at_machine: bool | None, cortex: bool, local: bool, upload_once: bool = False) -> str:
    """Where --to auto shows an item: the pane when the person is at the machine and one runs; the browser when they are
    here without a pane; the phone when they are away and Cortex is configured; without Cortex, the pane or browser."""
    here = at_machine is not False
    if here:
        return "pane" if pane else "browser"
    if cortex and (not local or upload_once):
        return "phone"  # a local item only with --upload-once: it never leaves the machine unasked (David 2026-12-05)
    # No Cortex (an open-source, single-developer seat): never toward the phone; shown here for when they are back
    # (David via cortex prop_m4s4axii).
    return "pane" if pane else "browser"


def _show_dir() -> Path:
    path = Path.home() / ".empirica" / "show"
    path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.chmod(0o700)
    return path


def _browser_dir() -> Path:
    """Where the browser page goes: a folder browsers can read. Snap browsers (Chromium here) cannot read hidden folders
    such as ~/.empirica, so the page lives under the Downloads folder (2026-12-04)."""
    import subprocess

    base = None
    try:
        out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=5).stdout.strip()
        base = Path(out) if out and Path(out) != Path.home() else None
    except (OSError, subprocess.SubprocessError):
        base = None
    path = (base or Path.home() / "Downloads") / "empirica-show"
    path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.chmod(0o700)
    return path


def _private_write(path: Path, text: str) -> None:
    """Write a file only its owner can read: it may hold a local item's content."""
    import os

    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    with contextlib.suppress(OSError):
        path.chmod(0o600)


def _open_browser(uri: str) -> bool:
    import webbrowser

    try:
        return bool(webbrowser.open(uri))
    except Exception:
        return False


def _root_of(db) -> str:
    """The practice whose store was opened: <root>/.empirica/sessions/sessions.db. SessionDatabase picks the practice from
    the session context, not the working directory, so the root must come from the store, not from cwd (sweep 2)."""
    path = Path(str(getattr(db, "db_path", "") or ""))
    if path.name == "sessions.db" and path.parent.name == "sessions" and path.parent.parent.name == ".empirica":
        return str(path.parent.parent.parent)
    from empirica.utils.yaml_cache import _practice_root as root_of

    return str(root_of(Path.cwd()) or Path.cwd())


def _record_open(source_id: str) -> None:
    """An open counts as use for the source's relevance band (goal 17ef026d): recorded in the read log with the
    practice's folder, under this conversation (or 'source-show' outside Claude Code). Never raises."""
    try:
        from empirica.core import source_prompt as sp
        from empirica.core.source_importance import _ref
        from empirica.utils.session_resolver import get_claude_session_id

        db = _open_db()
        try:
            row = db.conn.execute(
                "SELECT source_url, canonical_path FROM epistemic_sources WHERE id = ?", (source_id,)
            ).fetchone()
            root = sp._db_practice_root(db.conn)
        finally:
            db.close()
        if row and root is not None:
            conversation = get_claude_session_id() or "source-show"
            sp.record(conversation, "read", _ref(root, row[0], row[1]), tool="source-show", cwd=str(root))
    except Exception:
        pass


def _ensure_body_on_cortex(item: dict, cortex_url: str, bearer: str) -> dict | None:
    """Before a shared source's link goes out, push its file when Cortex lists the source without it (pass-1 audit: the
    page showed only the description). Cortex's show answer carries no body flag and publishes before it returns, so
    the check comes first: the practice catalogue's held bodies; unreadable, the push goes ahead (Cortex deduplicates
    by hash). Best-effort: a failed push still sends the link."""
    from empirica.cli.command_handlers import sources_reconcile_commands as rc

    if item["kind"] != "source":
        return None
    db = _open_db()
    try:
        cur = db.conn.execute(
            "SELECT cortex_uuid, size_bytes, canonical_path, mime_type, source_type FROM epistemic_sources WHERE id = ?",
            (item["id"],),
        )
        row = cur.fetchone()
        names = [d[0] for d in cur.description]
    finally:
        db.close()
    data = dict(zip(names, row, strict=False)) if row else {}
    cuuid = data.get("cortex_uuid")
    if not (cuuid and data.get("canonical_path") and data.get("size_bytes") is not None):
        return None
    held = rc._catalogue_held(cortex_url, bearer)
    if held is not None and cuuid in held:
        return None
    return rc._maybe_push_small_body(cortex_url, bearer, cuuid, data)


def _to_phone(args, item: dict, done, share_with: str | None = None) -> int:
    cortex_url, bearer = _cortex(args)
    if not (cortex_url and bearer):
        hint = (
            "Cortex is not configured here (`empirica auth login`); --to pane or --to browser show it on this machine"
        )
        return done({"ok": False, "error": "no_cortex", "hint": hint}, f"❌ {hint}")
    if item["visibility"] == "local":
        if share_with:
            share = f"empirica update-artifacts (type {item['kind']}, id {item['id']}, visibility shared)"
            hint = (
                "a local item is not shared with someone else (an upload is for you alone). Share it with your "
                f"organisation first ({share}), then --share-with again."
            )
            return done({"ok": False, "error": "local", "hint": hint}, f"❌ {hint}")
        if not getattr(args, "upload_once", False):
            # David 2026-12-05: refuse by default; the item never leaves the machine unasked.
            share = f"empirica update-artifacts (type {item['kind']}, id {item['id']}, visibility shared)"
            hint = (
                "this item is local, so it never leaves the machine unasked. Share it with your organisation for "
                f"lasting access, and it can reach your phone: {share}. If it must stay private (client, personal or "
                "contact data): --upload-once sends a copy for you alone, deleted after 24 h. --to pane or --to browser "
                "show it here."
            )
            return done({"ok": False, "error": "local", "hint": hint}, f"❌ {hint}")
        return _upload_local(args, item, cortex_url, bearer, done)
    _ensure_body_on_cortex(item, cortex_url, bearer)
    payload: dict[str, Any] = {"kind": item["kind"], "ref": item["ref"]}
    if share_with:
        payload["to"] = share_with  # cortex 82d8c9b2: the seat's owner gets the one-item link, resting on your access
    if getattr(args, "practice", None):
        payload["practice"] = args.practice
    status, body = _post_json(f"{cortex_url.rstrip('/')}/v1/show", bearer, payload)
    if status == 200 and body.get("ok"):
        keys = ("kind", "ref", "practice", "sent", "link_expires_at")
        result = {"ok": True, "to": "phone", **{k: body.get(k) for k in keys}, "note": LINK_WARNING}
        if share_with:
            result["shared_with"] = body.get("shared_with") or share_with
            note = (
                f"Shared with {result['shared_with']}: they get a one-item link for 24 h, resting on your access "
                f"(it opens nothing if you lose it). {LINK_WARNING}"
            )
            result["note"] = note
            return done(result, f"🤝 {note}")
        return done(
            result,
            f"📱 sent to your phone: {item['kind']} {item['id'][:8]} (link valid until "
            f"{_when(body.get('link_expires_at'))}). {LINK_WARNING}",
        )
    # Cortex holds a source this seat registered under its cortex_uuid (ref differs from id); a 404 on one is a refusal.
    never_reached = item["kind"] == "artifact" or item["ref"] == item["id"]
    if status == 404 and not share_with and never_reached:
        # A shared item Cortex does not hold yet (never registered or federated): send a copy for the person alone, as
        # for a local item, and say why (pass-2 audit: the 404 ended the request with no next step).
        def said(result: dict, text: str) -> int:
            if result.get("ok"):
                why = "This shared item is not on Cortex yet (a sync-push sends it), so a copy went to you alone. "
                result["note"] = why + str(result.get("note") or "")
                text = f"📱 {result['note']}"
            return done(result, text)

        return _upload_local(args, item, cortex_url, bearer, said)
    error = body.get("error") or f"HTTP {status}"
    if status == 404 and share_with and never_reached:
        error += "; it is not on Cortex yet, so it cannot be shared: sources-reconcile --register-shared sends it"
    return done({"ok": False, "error": error, "status": status}, f"❌ {error}")


def _to_browser(item: dict, done) -> int:
    from empirica.core import source_view

    db = _open_db()
    try:
        view = source_view.load(db.conn, item, _root_of(db))
    finally:
        db.close()
    if view is None:
        return done({"ok": False, "error": "not_loaded"}, "❌ the item could not be read")
    page = _browser_dir() / f"{item['id']}.html"
    _private_write(page, source_view.render_html(view))
    opened = _open_browser(page.as_uri())
    payload = {"ok": True, "to": "browser", "page": str(page), "opened": opened, "display": view.get("display")}
    note = "opened in your browser" if opened else f"no browser could be opened; the page is {page}"
    return done(payload, f"🌐 {item['kind']} {item['id'][:8]}: {note}")


#: Shown in the artifacts tab's term-browser (David 2026-12-04): what a browser renders.
_WEB_CLASSES = frozenset({"image", "pdf", "url", "audio", "video"})
#: Shown in the shell pane of this window with glow or bat: markdown, code, tables, plain text.
_TEXT_CLASSES = frozenset({"text", "markdown"})
TERM_BROWSER_SESSION = "artifacts"
#: The viewers a show starts in the shell pane: one still open is closed (q) before the next item, never another program.
_OUR_VIEWERS = frozenset({"glow", "bat", "less"})


def _have(command: str) -> bool:
    import shutil

    return shutil.which(command) is not None


def _pane_role(pane: str) -> str | None:
    """The tmux pane option @empirica_pane_role (the docs pane sets it on itself): '' when the pane has none, None when tmux
    could not be asked. Read by format expansion, not `show-options -v`: for an option that is not set, show-options exits 1
    ('invalid option'), which _tmux reports as None, and a role that cannot be told from a failed call would skip every
    ordinary pane. The format answers '' with exit 0 (verified on tmux 3.6)."""
    out = _tmux("display-message", "-p", "-t", pane, "#{@empirica_pane_role}")
    return None if out is None else out.strip()


def docs_pane() -> str | None:
    """The cockpit's docs pane in this window: the pane whose role is exactly 'docs', whatever runs in it (the viewer, or
    its fallback shell after a quit). Mesh-support's md-pane sets the role itself (goal d7e52f5f)."""
    import os

    me = os.environ.get("TMUX_PANE")
    if not me:
        return None
    out = _tmux("list-panes", "-t", me, "-F", "#{pane_id} #{pane_current_command}")
    for line in (out or "").splitlines():
        pane = line.split(" ", 1)[0]
        if pane and pane != me and _pane_role(pane) == "docs":
            return pane
    return None


def shell_pane() -> str | None:
    """A pane of the current tmux window, other than this one, sitting at a shell prompt: the cockpit core tab's docs
    pane (David 2026-12-04: 'the pane that has no claude sessions running in it in this tmux window'). A pane running a
    program (claude, vim, a pager) is never typed into, and a pane with the docs role is never taken: its fallback
    shell is the viewer's, not ours (it ran glow there and fell over the viewer, 2026-12-21)."""
    import os

    me = os.environ.get("TMUX_PANE")
    if not me:
        return None
    out = _tmux("list-panes", "-t", me, "-F", "#{pane_id} #{pane_current_command}")
    for line in (out or "").splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[0] != me and parts[1].strip() in (_SHELLS - {"tmux"}) | _OUR_VIEWERS:
            if _pane_role(parts[0]) in ("docs", None):  # the docs pane, or one we cannot tell: never typed into
                continue
            return parts[0]
    return None


def _run_cockpit_doc(path: str) -> bool:
    """cockpit-doc PATH [--practice <this pane's practice>]; True when it exited 0."""
    import shutil
    import subprocess

    from empirica.core import docs_feed

    exe = shutil.which("cockpit-doc")
    if not exe:
        return False
    cmd = [exe, path]
    practice = docs_feed._pane_practice()
    if practice:
        cmd += ["--practice", practice]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _show_in_docs_pane(display: str | None, path: str) -> dict | None:
    """A markdown file goes to the docs pane through cockpit-doc when that pane exists; None otherwise (glow or bat in a
    shell pane is the fallback). Nothing is typed into the docs pane."""
    if display != "markdown" or not _have("cockpit-doc"):
        return None
    pane = docs_pane()
    if not pane or not _run_cockpit_doc(path):
        return None
    return {"ok": True, "to": "pane", "pane": pane, "via": "cockpit-doc", "path": path}


def web_pane() -> str | None:
    """The artifacts tab's term-browser pane (titled 'artifacts'), if one runs."""
    out = _tmux("list-panes", "-a", "-F", "#{pane_id} #{pane_current_command} #{pane_title}")
    for line in (out or "").splitlines():
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[1] == "term-browser" and parts[2].strip() == TERM_BROWSER_SESSION:
            return parts[0]
    return None


def _cockpit_show(page: Path) -> bool:
    """Hand a page to the cockpit's artifacts pane: cockpit-show copies it into the folder artifact-view serves, and the
    pane shows the newest within a second over 127.0.0.1. False when the cockpit is not installed or the copy failed."""
    import shutil
    import subprocess

    exe = shutil.which("cockpit-show") or str(Path.home() / ".empirica" / "cockpit" / "bin" / "cockpit-show")
    if not Path(exe).is_file():
        return False
    try:
        r = subprocess.run([exe, str(page)], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    # It exits 0 even when it skips a file ("skipped (...)"); a copy is the path it prints, and that path exists.
    landed = (r.stdout or "").strip().splitlines()[-1:] or [""]
    return r.returncode == 0 and Path(landed[0]).is_file()


def _term_browser_open(uri: str) -> bool:
    """Navigate the running term-browser session to ``uri``; True when it took it."""
    import subprocess

    try:
        r = subprocess.run(
            ["term-browser", "open", "--session", TERM_BROWSER_SESSION, uri], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def _typed_pane(item: dict) -> tuple[str | None, dict | None]:
    """(pane, view) for this item's type: the term-browser pane for what a browser renders, the shell pane for text;
    (None, view) when the pane its type needs does not run."""
    from empirica.core import source_view

    db = _open_db()
    try:
        view = source_view.load(db.conn, item, _root_of(db))
    finally:
        db.close()
    display = (view or {}).get("display")
    if display in _WEB_CLASSES:
        return web_pane(), view
    if display in _TEXT_CLASSES:
        # a markdown file goes to the docs pane when the cockpit has one (cockpit-doc); other text to a shell pane
        docs = docs_pane() if display == "markdown" and _have("cockpit-doc") else None
        return docs or shell_pane(), view
    return None, view


def _show_in_typed_pane(item: dict) -> dict | None:
    """Show the item in the pane its type belongs in; None when that pane does not run or did not take it."""
    import shlex

    from empirica.core import source_view

    pane, view = _typed_pane(item)
    if not (pane and view):
        return None
    display = view.get("display")
    if display in _WEB_CLASSES:
        # The cockpit's own drop folder first: navigating the pane's browser away from artifact-view strands it there.
        page = _browser_dir() / f"{item['id']}.html"
        _private_write(page, source_view.render_html(view))
        if _cockpit_show(page):
            return {"ok": True, "to": "pane", "pane": pane, "via": "cockpit-show", "page": str(page)}
        uri = view["url"] if display == "url" and view.get("url") else page.as_uri()
        return (
            {"ok": True, "to": "pane", "pane": pane, "via": "term-browser", "opened": uri}
            if _term_browser_open(uri)
            else None
        )
    path = view.get("path")
    if not path:  # an artifact, or a source with no file here: its text, in a folder glow and bat can read
        text_file = _browser_dir() / f"{item['id']}.md"
        _private_write(text_file, source_view.render_terminal(view))
        path = str(text_file)
    docs = _show_in_docs_pane(display, path)
    if docs:
        return docs
    if pane == docs_pane():  # cockpit-doc did not take it: nothing is ever typed into the docs pane (1.20.2 sweep)
        pane = shell_pane()
        if not pane:
            return None
    # The viewer's command, quoted for sh: glow pages through less -R, which passes colour but not other control
    # sequences (a source cannot write the clipboard with OSC 52; 1.17.22 sweep A3).
    if display == "markdown" and _have("glow"):
        via, command = "glow", f"glow -p {shlex.quote(path)}"
    elif _have("bat"):
        via, command = "bat", f"bat --paging=always {shlex.quote(path)}"
    else:
        via, command = "less", f"less -R {shlex.quote(path)}"
    # Nothing derived from the item is typed into the pane's shell (1.17.22 sweep A1: shlex.quote is POSIX quoting, and
    # fish ran $(...) from a crafted file name). The pane runs a fixed launcher that sh reads instead.
    # One launcher per pane (two windows showing at once never swap items), and exec, so the viewer replaces the
    # launcher's sh: tmux then reports glow/bat/less, and the next show closes it first (second sweep pass #1, #6).
    launcher = _browser_dir() / f"pane-view-{re.sub(r'[^A-Za-z0-9]', '', pane)}.sh"
    # PAGER on its own line: `exec PAGER=... glow` would exec a program named 'PAGER=...' (third look, 2026-12-06).
    _private_write(launcher, f"#!/bin/sh\nexport PAGER='less -R'\nexec {command}\n")
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", str(launcher)):
        return None  # a home path no shell can take unquoted: fall back to the watch viewer or the browser
    if (_tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}") or "").strip() == "1":
        _tmux("send-keys", "-t", pane, "-X", "cancel")  # copy mode would swallow the keys (sweep A2)
    running = (_tmux("display-message", "-p", "-t", pane, "#{pane_current_command}") or "").strip()
    if running in _OUR_VIEWERS:
        _tmux("send-keys", "-t", pane, "q")  # the previous item's viewer: back to the prompt first
        time.sleep(0.3)
    _tmux("send-keys", "-t", pane, "C-u")  # a half-typed line would be prefixed to the command (sweep A2)
    _tmux("send-keys", "-t", pane, "-l", f"sh {launcher}")
    _tmux("send-keys", "-t", pane, "Enter")
    time.sleep(0.5)
    now = (_tmux("display-message", "-p", "-t", pane, "#{pane_current_command}") or "").strip()
    started = now in _OUR_VIEWERS
    return {"ok": True, "to": "pane", "pane": pane, "via": via, "path": path, "started": started}


def _to_pane(args, item: dict, done) -> int:
    shown = _show_in_typed_pane(item)
    if shown:
        if shown.get("started") is False:
            note = f"sent to pane {shown['pane']}, but {shown['via']} did not start there"
            return done(shown, f"🖥  {item['kind']} {item['id'][:8]} {note}")
        return done(shown, f"🖥  {item['kind']} {item['id'][:8]} shown in pane {shown['pane']} ({shown['via']})")
    pane = find_pane()
    if pane is None:
        if not getattr(args, "create_pane", False):
            hint = (
                "no artifacts pane is running. Rerun with --create-pane to open one (a split beside this pane, or a "
                "window in your tmux session), or use --to browser."
            )
            return done({"ok": False, "error": "no_pane", "hint": hint}, f"❌ {hint}")
        pane = create_pane()
        if pane is None:
            hint = "no tmux here, so no pane can be opened; use --to browser"
            return done({"ok": False, "error": "no_tmux", "hint": hint}, f"❌ {hint}")
    db = _open_db()
    try:
        root = _root_of(db)
    finally:
        db.close()
    request = {"kind": item["kind"], "id": item["id"], "root": root, "at": time.time()}
    _private_write(_show_dir() / "request.json", json.dumps(request))
    return done(
        {"ok": True, "to": "pane", "pane": pane}, f"🖥  {item['kind']} {item['id'][:8]} shown in the artifacts pane"
    )


def _watch() -> int:
    """The artifacts pane's program: tag this pane, then render each show request as it arrives (Ctrl-C ends it)."""
    import os

    from empirica.core import source_view
    from empirica.data.session_database import SessionDatabase

    if os.environ.get("TMUX_PANE"):
        _tmux("set-option", "-p", "-t", os.environ["TMUX_PANE"], "@empirica_role", PANE_ROLE)
    request_file = _show_dir() / "request.json"
    seen = None
    print("artifacts pane: waiting for `empirica source-show <id>` …", flush=True)
    try:
        while True:
            try:
                stamp = request_file.stat().st_mtime
            except OSError:
                stamp = None
            if stamp and stamp != seen:
                seen = stamp
                try:
                    request = json.loads(request_file.read_text())
                    db = SessionDatabase(db_path=str(Path(request["root"]) / ".empirica" / "sessions" / "sessions.db"))
                    try:
                        view = source_view.load(db.conn, request, request["root"])
                    finally:
                        db.close()
                    rows = shutil.get_terminal_size((100, 40)).lines - 1
                    text = (
                        source_view.render_terminal(view, max_lines=rows) if view else f"{request.get('id')}: not found"
                    )
                except Exception as e:  # the pane keeps running; one bad request is reported, not fatal
                    text = f"could not show the request: {type(e).__name__}: {e}"
                print("\033[2J\033[H" + text, flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    finally:
        if os.environ.get("TMUX_PANE"):
            _tmux("set-option", "-p", "-u", "-t", os.environ["TMUX_PANE"], "@empirica_role")


def _find_item(ref: str, query: str, done) -> tuple[dict | None, int | None]:
    """(the item named by ref, or found by query, None), or (None, the exit code): no match, or an ambiguous query."""
    db = _open_db()
    try:
        found = search(db.conn, query) if query and not ref else None
        item = resolve(db.conn, ref) if ref else None
    finally:
        db.close()
    if found is None:
        return item, None
    if not found:
        return None, done({"ok": False, "error": "no_match", "query": query}, f"❌ nothing here matches {query!r}")
    if not is_clear(found):
        top = [{k: c[k] for k in ("id", "kind", "type", "title", "score", "visibility")} for c in found[:4]]
        lines = "\n".join(f"  {c['id'][:8]}  {c['type']:<10} {c['title'][:70]}" for c in top)
        payload = {"ok": False, "error": "ambiguous", "query": query, "recommended": top[0]["id"], "candidates": top}
        return None, done(payload, f"❓ {len(found)} matches for {query!r}; the most likely first:\n{lines}")
    return found[0], None


def _cited_item(item: dict, done) -> tuple[dict, int | None]:
    """(the source an artifact cites, None), or (item, the exit code of a refusal): it cites none, or several (goal
    81430ee4)."""
    from empirica.core.source_view import cited_sources

    db = _open_db()
    try:
        cites = cited_sources(db.conn, item["id"])
        chosen = resolve(db.conn, cites[0]["id"]) if len(cites) == 1 else None
    finally:
        db.close()
    if not cites:
        msg = f"{item['id'][:8]} cites no source (no sourced_from edge)"
        return item, done({"ok": False, "error": "cites_nothing", "hint": msg}, f"❌ {msg}")
    if chosen is None:
        lines = "\n".join(f"  {c['id'][:8]}  {c['title'][:70]}" for c in cites)
        payload = {"ok": False, "error": "ambiguous", "recommended": cites[0]["id"], "candidates": cites}
        return item, done(payload, "❓ it cites several sources:\n" + lines)
    return chosen, None


#: Cortex's cap on one list message (cortex ab53bc05).
LIST_MAX = 20


def _list_items(args, items: list, cortex_url: str, bearer: str) -> tuple[list[dict], dict | None]:
    """The list's items, local ones uploaded quietly first (cortex 46047bf5e: the list is the one notification), or
    ([], a failure payload). All or nothing: a failed upload sends no list; a copy already uploaded expires with
    Cortex's 24 h hold."""
    out: list[dict] = []
    for ref, item in items:
        if not item:
            continue
        if item["visibility"] != "local":
            _ensure_body_on_cortex(item, cortex_url, bearer)
            out.append({"kind": item["kind"], "ref": item["ref"]})
            continue
        reply, failed = _upload(args, item, cortex_url, bearer, notify=False)
        if failed or reply is None:
            failed = failed or {"ok": False, "error": "no_reply", "hint": "Cortex gave no answer"}
            return [], {**failed, "refs": [ref], "hint": f"{ref}: {failed['hint']}; nothing was sent"}
        out.append({"kind": reply.get("kind") or "source", "ref": reply.get("ref")})
    return out, None


def _list_to_phone(args, refs: list[str], done) -> int:
    """Several items as ONE notification whose link opens a list, to your phone or --share-with (goal 83bf57c0; David
    2026-12-10: all or nothing, so a list never arrives partly; cortex ab53bc05: POST /v1/show with items). A local item rides
    in the list only with --upload-once, uploaded quietly first (goal a66e8b4a), and never with --share-with."""
    share_with = (getattr(args, "share_with", None) or "").strip()
    to = getattr(args, "to", None) or "auto"
    refs = list(dict.fromkeys(r.strip() for r in refs if r.strip()))  # the same ref twice is one item (1.18.5 sweep)
    if not refs:
        hint = "no ref given"
        return done({"ok": False, "error": "no_ref", "hint": hint}, f"❌ {hint}")
    if len(refs) == 1:
        args.ref = refs
        return handle_source_show_command(args)
    if getattr(args, "cited", False):
        hint = "--cited follows one artifact to the source it cites: give one ref with it, not several"
        return done({"ok": False, "error": "cited_one_at_a_time", "hint": hint}, f"❌ {hint}")
    if share_with:
        parts = share_with.split(".")
        if len(parts) != 3 or not all(parts):
            hint = f"--share-with takes the canonical seat org.tenant.practice, got {share_with!r}"
            return done({"ok": False, "error": "bad_seat", "hint": hint}, f"❌ {hint}")
    if to in ("pane", "browser"):
        hint = "the pane and the browser show one item at a time; several go to the phone (--to phone) or --share-with"
        return done({"ok": False, "error": "one_at_a_time", "hint": hint}, f"❌ {hint}")
    if len(refs) > LIST_MAX:
        hint = f"{len(refs)} items: one message carries up to {LIST_MAX}"
        return done({"ok": False, "error": "too_many", "hint": hint}, f"❌ {hint}")
    db = _open_db()
    try:
        items = [(ref, resolve(db.conn, ref.strip())) for ref in refs]
    finally:
        db.close()
    seen: set[str] = set()  # a prefix and the full id of one item are one entry (second pass)
    items = [(ref, item) for ref, item in items if item is None or not (item["id"] in seen or seen.add(item["id"]))]
    missing = [ref for ref, item in items if item is None]
    if missing:
        hint = f"not in this practice (or the prefix matches several): {', '.join(missing)}; nothing was sent"
        return done({"ok": False, "error": "not_found", "refs": missing, "hint": hint}, f"❌ {hint}")
    local = [ref for ref, item in items if item and item["visibility"] == "local"]
    # A local item travels only with --upload-once, and only to your own phone: an upload is for you alone (David
    # 2026-12-03), so --share-with still refuses it.
    if local and (share_with or not getattr(args, "upload_once", False)):
        hint = (
            f"local, so they never leave this machine unasked: {', '.join(local)}. Share them with your organisation, or "
            + (
                "send them to yourself, not to someone else"
                if share_with
                else "add --upload-once to send them in the list for you alone"
            )
            + "; nothing was sent"
        )
        return done({"ok": False, "error": "local", "refs": local, "hint": hint}, f"❌ {hint}")
    cortex_url, bearer = _cortex(args)
    if not (cortex_url and bearer):
        hint = "no Cortex sign-in on this machine (empirica auth login); the phone needs Cortex"
        return done({"ok": False, "error": "no_cortex", "hint": hint}, f"❌ {hint}")
    list_items, failed = _list_items(args, items, cortex_url, bearer)
    if failed:
        return done(failed, f"❌ {failed['hint']}")
    payload: dict[str, Any] = {"items": list_items}
    if share_with:
        payload["to"] = share_with
    if getattr(args, "practice", None):
        payload["practice"] = args.practice
    status, body = _post_json(f"{cortex_url.rstrip('/')}/v1/show", bearer, payload)
    if status == 200 and body.get("ok"):
        keys = ("list_ref", "sent", "link_expires_at", "shared_with")
        result = {"ok": True, "to": "phone", "count": len(items), **{k: body.get(k) for k in keys if k in body}}
        result["note"] = LINK_WARNING
        who = f"shared with {body.get('shared_with') or share_with}" if share_with else "sent to your phone"
        until = _when(body.get("link_expires_at"))
        return done(result, f"📱 {len(items)} items {who} as one list (link valid until {until}). {LINK_WARNING}")
    error = body.get("error") or body.get("detail") or f"HTTP {status}"
    hint = (
        "a shared source Cortex does not hold yet: register it (empirica sources-reconcile --register-shared), or send "
        "it alone, which falls back to a private copy"
        if re.search(r"items\[\d+\]", str(error)) and "not available" in str(error)  # an item, not a seat or practice
        else None
    )
    out = {"ok": False, "error": error, "status": status, **({"hint": hint} if hint else {})}
    return done(out, f"❌ Cortex refused the list: {error}" + (f"\n   {hint}" if hint else ""))


def handle_source_show_command(args) -> int:
    output = getattr(args, "output", "human")

    def done(payload: dict[str, Any], human: str) -> int:
        print(json.dumps(payload) if output == "json" else human)
        return 0 if payload.get("ok") else 1

    if getattr(args, "watch", False):
        return _watch()
    refs = getattr(args, "ref", None) or []
    refs = [refs] if isinstance(refs, str) else list(refs)
    if len(refs) > 1:
        return _list_to_phone(args, refs, done)
    ref = (refs[0] if refs else getattr(args, "id", None) or "").strip()
    item, refused = _find_item(ref, (getattr(args, "query", None) or "").strip(), done)
    if refused is not None:
        return refused
    if item is None:
        msg = f"{ref or 'no id'}: not in this practice (or the prefix matches several)"
        return done({"ok": False, "error": msg}, f"❌ {msg}")
    if getattr(args, "cited", False) and item["kind"] == "artifact":
        item, refused = _cited_item(item, done)
        if refused is not None:
            return refused
    if item["kind"] == "source":
        _record_open(item["id"])
    share_with = (getattr(args, "share_with", None) or "").strip()
    if share_with:
        parts = share_with.split(".")
        if len(parts) != 3 or not all(parts):
            hint = f"--share-with takes the canonical seat org.tenant.practice, got {share_with!r}"
            return done({"ok": False, "error": "bad_seat", "hint": hint}, f"❌ {hint}")
        return _to_phone(args, item, done, share_with=share_with)
    to = getattr(args, "to", None) or "auto"
    if to == "auto" and getattr(args, "create_pane", False):
        to = "pane"  # asking for a pane to be opened is asking for the pane (sweep 2)
    if to == "auto":
        cortex_url, bearer = _cortex(args)
        to = choose_target(
            pane=find_pane() is not None or _typed_pane(item)[0] is not None,
            at_machine=at_machine(),
            cortex=bool(cortex_url and bearer),
            local=item["visibility"] == "local",
            upload_once=bool(getattr(args, "upload_once", False)),
        )
    if to == "phone":
        return _to_phone(args, item, done)
    if to == "pane":
        return _to_pane(args, item, done)
    return _to_browser(item, done)
