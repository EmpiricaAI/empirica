"""One owner per document (goal 5523eef5, David 2026-12-08/09).

The practice whose repository holds a file owns its source. Another practice citing that file points at the owner's
source, ``practice://<owner>/<source id>``, instead of holding its own row for the file. Opening a pointer reads the
owner's store read-only: when the owner keeps the source local, the pointer shows its title, owner and path only, never
the content (local means it never leaves the owner unasked, and a citation cannot override that); shared or public,
the content is shown.

Measured 2026-12-09: 51 sources pointed into another practice's repository, and for 48 the owner had no source of its
own, so the usual step is: the owner registers the file, then the holder re-points to it.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

SCHEME = "practice://"


def practice_roots(root: Path) -> dict[str, Path]:
    """name -> root of the practices beside this one (siblings with a store)."""
    root = Path(root).resolve()
    out = {}
    try:
        for d in root.parent.iterdir():
            if (d / ".empirica" / "sessions" / "sessions.db").is_file():
                out[d.name] = d.resolve()
    except OSError:
        pass
    return out


def owner_of(path: Path, root: Path) -> tuple[str, Path] | None:
    """The other practice whose repository holds ``path``, or None (inside this practice, or in none)."""
    try:
        target = Path(path).resolve()
    except (OSError, RuntimeError):
        return None
    me = Path(root).resolve()
    for name, other in practice_roots(root).items():
        if other == me:
            continue
        try:
            target.relative_to(other)
        except ValueError:
            continue
        return name, other
    return None


def _owner_conn(owner_root: Path):
    db = owner_root / ".empirica" / "sessions" / "sessions.db"
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def owner_source(owner_root: Path, path: Path) -> tuple[str, str] | None:
    """(source id, visibility) of the owner's own live source for ``path``, or None."""
    rel = str(Path(path).resolve().relative_to(owner_root))
    try:
        conn = _owner_conn(owner_root)
        row = conn.execute(
            "SELECT id, COALESCE(visibility, 'local') FROM epistemic_sources WHERE COALESCE(archived, 0) = 0 AND "
            "(source_url IN (?, ?, ?) OR canonical_path IN (?, ?)) LIMIT 1",
            (rel, str(path), "file://" + str(path), rel, str(path)),
        ).fetchone()
        conn.close()
    except sqlite3.Error:
        return None
    return (str(row[0]), str(row[1])) if row else None


def held_for_others(conn, root: Path) -> list[dict]:
    """This practice's live sources whose file lies in another practice's repository, with the owner's own source when
    it has one (then the command that re-points to it) or the ask (the owner registers it first)."""
    try:
        rows = conn.execute(
            "SELECT id, title, source_url, canonical_path FROM epistemic_sources WHERE COALESCE(archived, 0) = 0"
        ).fetchall()
    except sqlite3.Error:
        return []
    out = []
    for sid, title, url, cpath in rows:
        loc = str(url or cpath or "").removeprefix("file://")
        if not loc.startswith("/"):
            continue  # relative paths resolve inside this practice; web and pointers are not files here
        found = owner_of(Path(loc), root)
        if not found:
            continue
        name, other = found
        own = owner_source(other, Path(loc)) if Path(loc).exists() else None
        entry = {"id": sid, "title": title, "path": loc, "owner": name,
                 "owner_source_id": own[0] if own else None, "owner_visibility": own[1] if own else None}  # fmt: skip
        if own:
            entry["command"] = f"empirica source-update --source-id {sid} --url {SCHEME}{name}/{own[0]}"
        else:
            entry["action"] = f"ask {name} to register {loc}, then point at its source"
        out.append(entry)
    return out


def parse(url: str) -> tuple[str, str] | None:
    """(owner, source id) from practice://<owner>/<source id>, or None."""
    if not str(url).lower().startswith(SCHEME):  # a scheme is case-insensitive (1.18.3)
        return None
    owner, _, sid = str(url)[len(SCHEME) :].partition("/")
    return (owner, sid) if owner and sid else None


def load(url: str, root: Path) -> dict | None:
    """What a pointer may show: owner, the owner's title, path and visibility, and the content only when the owner
    shares it. None when the owner or its source is not on this machine."""
    parsed = parse(url)
    if not parsed:
        return None
    owner, sid = parsed
    other = practice_roots(root).get(owner)
    if other is None:
        return None
    try:
        conn = _owner_conn(other)
        # An exact id, or a prefix of 8 or more plain id characters: never a LIKE wildcard, never an archived row.
        prefix_ok = len(sid) >= 8 and re.fullmatch(r"[A-Za-z0-9-]+", sid) is not None
        row = conn.execute(
            "SELECT title, source_url, canonical_path, COALESCE(visibility, 'local') FROM epistemic_sources "
            "WHERE COALESCE(archived, 0) = 0 AND (id = ? OR (? AND id LIKE ?)) LIMIT 1",
            (sid, 1 if prefix_ok else 0, f"{sid}%"),
        ).fetchone()
        conn.close()
    except sqlite3.Error:
        return None
    if not row:
        return None
    title, src_url, cpath, visibility = row
    rel = str(cpath or src_url or "").removeprefix("file://")
    if not rel or rel.lower().startswith(("http://", "https://")):
        path = None
    else:
        path = (Path(rel) if Path(rel).is_absolute() else other / rel).resolve()  # checked to lie in the owner below
    out = {"owner": owner, "owner_title": title, "owner_path": rel, "owner_visibility": visibility}
    if visibility in ("shared", "public") and path and path.is_file():
        try:
            path.relative_to(other)
            out["path"] = path
        except ValueError:
            pass
    return out
