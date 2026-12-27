"""Links between artifacts, falsifiers and lessons into the git notes, so a rebuild stops losing them (goal 966808c0).

These lived in SQLite (and lessons in their own store) only. David chose (2026-11-12) one exporter run at each POSTFLIGHT,
in the detached storage pipeline, and in full by ``doctor --reconcile-notes``, over hooking every writer: it covers all of
them, stays off the POSTFLIGHT response path, and leaves the same window the rest of a transaction has.

Links: one note per source artifact, ``empirica/edges/<from_id>``, listing every edge from it. Incremental: a watermark in
``.empirica/notes_export.json`` (the newest edge time and source id exported) says where the last run stopped, so a run
writes only the sources with an edge newer than that, at most ``limit`` of them; the next run resumes.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import re
import sqlite3
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from empirica.core.canonical.empirica_git.note_lifecycle import _git, note_target

logger = logging.getLogger(__name__)

EDGE_PREFIX = "empirica/edges"
WATERMARK_FILE = "notes_export.json"
#: Per POSTFLIGHT run: a first run on a practice with thousands of sources backfills over several runs instead of one.
DEFAULT_LIMIT = 200


def _watermarks(root: str) -> dict:
    try:
        return json.loads((Path(root) / ".empirica" / WATERMARK_FILE).read_text())
    except (OSError, ValueError):
        return {}


_THREAD_LOCK = threading.Lock()


@contextlib.contextmanager
def _watermark_lock(root: str):
    """One writer at a time on the watermark file: a thread lock, and an inter-process flock where fcntl exists (on
    Windows the file lock is skipped, as the credentials refresh lock does)."""
    with _THREAD_LOCK:
        try:
            import fcntl
        except ImportError:
            yield
            return
        try:
            directory = Path(root) / ".empirica"
            directory.mkdir(parents=True, exist_ok=True)
            fh = open(directory / f".{WATERMARK_FILE}.lock", "a")  # noqa: SIM115 — held for the with-block
        except OSError as e:
            logger.warning("notes export watermark lock unavailable, writing unserialised: %s", e)
            yield
            return
        try:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX)
            except OSError as e:  # ENOLCK on NFS mounted nolock, some FUSE/SMB: best effort, as above (goal 33ffc93c)
                logger.warning("notes export watermark lock unavailable, writing unserialised: %s", e)
            yield
        finally:
            fh.close()  # releases the flock


def _update_watermarks(root: str, change) -> None:
    """Read, change and write the watermark file under the lock: a mark another writer adds meanwhile is never lost, and
    each writer has its own temp file, so two writers cannot corrupt it (goal 11d666e6)."""
    path = Path(root) / ".empirica" / WATERMARK_FILE
    with _watermark_lock(root):
        marks = change(_watermarks(root))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(marks, indent=2))
            tmp.replace(path)
        except OSError as e:
            logger.warning("notes export watermark not saved: %s", e)


def _save_watermark(root: str, kind: str, value) -> None:
    _update_watermarks(root, lambda marks: {**marks, kind: value})


def _write_note(root: str, ref: str, payload: dict) -> bool:
    try:
        target = note_target(ref, root)
    except Exception as e:  # no HEAD yet: nothing to attach a note to
        logger.debug("note %s not written: %s", ref, e)
        return False
    done = _git(["notes", f"--ref={ref}", "add", "-f", "-F", "-", target], root, input=json.dumps(payload, indent=2))
    return bool(done and done.returncode == 0)


def mark_edges_dirty(conn, from_ids) -> None:
    """Record sources whose links were deleted or rewritten, so the next export rewrites their notes from what is committed.

    The export only reads sources that still have a link, ordered by when it was made, so a deleted link (and an id swapped in
    place, which keeps its timestamp) stayed in its note and came back on a rebuild (goal b29f37b0). Callers mark after the
    change; the note is rebuilt from the committed rows at export, so a rolled-back delete leaves the note as it was. Best
    effort: a database outside a practice, or a file that cannot be written, marks nothing."""
    ids = {i for i in from_ids if i}
    if not ids:
        return
    try:
        from empirica.core.canonical.empirica_git.goal_note_state import _project_root

        root = _project_root(conn)
    except Exception:
        root = None
    if not root:
        return
    token = (
        uuid.uuid4().hex
    )  # a fresh token per mark: an export clears a source only if nobody marked it again meanwhile
    _update_watermarks(root, lambda marks: {**marks, "edges_dirty": {**_dirty(marks), **dict.fromkeys(ids, token)}})


def _dirty(marks: dict) -> dict:
    """The dirty sources as ``{from_id: token}``. The older form, a plain list, reads as tokens of None."""
    value = marks.get("edges_dirty") or {}
    if isinstance(value, list):
        return dict.fromkeys(value)
    return dict(value) if isinstance(value, dict) else {}


def edge_sources_touching(conn, artifact_id: str) -> set[str]:
    """The sources whose notes change when every link from or to ``artifact_id`` goes: itself and whatever links to it."""
    try:
        rows = conn.execute(
            "SELECT DISTINCT from_id FROM artifact_edges WHERE from_id = ? OR to_id = ?", (artifact_id, artifact_id)
        ).fetchall()
    except Exception:
        return set()
    return {r[0] for r in rows}


def _edge_payload(conn, from_id: str) -> dict:
    edges = conn.execute(
        "SELECT to_id, relation, created_at, metadata FROM artifact_edges WHERE from_id = ? ORDER BY created_at, to_id",
        (from_id,),
    ).fetchall()
    return {
        "from_id": from_id,
        # Empty when every link went: the note says so, and a rebuild restores nothing for it.
        "edges": [{"to_id": t, "relation": r, "created_at": c, "metadata": m} for t, r, c, m in edges],
        "exported_at": datetime.now(timezone.utc).isoformat(),
    }


def _noted_sources(root: str) -> set[str]:
    refs = _git(["for-each-ref", "--format=%(refname)", f"refs/notes/{EDGE_PREFIX}/"], root)
    prefix = f"refs/notes/{EDGE_PREFIX}/"
    return {r.removeprefix(prefix) for r in (refs.stdout.split() if refs and refs.returncode == 0 else [])}


def export_edge_notes(conn, root: str, *, limit: int | None = DEFAULT_LIMIT, full: bool = False) -> dict:
    """Write the edge notes of every source artifact with an edge newer than the watermark (all of them when ``full``), and of
    every source marked dirty since the last run. Returns ``{"written", "failed", "remaining"}``; ``remaining`` is True when
    ``limit`` stopped the run early.

    The watermark is the newest edge time exported and the sources already exported in that second: a link written later in
    the same second, from a source that sorts first, used to be skipped (one-second timestamps)."""
    marks = _watermarks(root)
    written = failed = 0

    # Sources whose links were deleted or rewritten: their notes are rewritten from the committed rows, all of them.
    snapshot = _dirty(marks)
    dirty = set(snapshot)
    if full:
        dirty |= _noted_sources(root) - {r[0] for r in conn.execute("SELECT DISTINCT from_id FROM artifact_edges")}
    done = set()
    for from_id in sorted(dirty):
        if _write_note(root, f"{EDGE_PREFIX}/{from_id}", _edge_payload(conn, from_id)):
            written += 1
            done.add(from_id)
        else:
            failed += 1
            break
    if snapshot or done:
        # Clear only what was written from a mark this run read: a source marked again after its note was built (a link
        # deleted meanwhile) carries a new token and stays for the next run (1.16.2 sweep B7).
        # One locked read-and-write, so a mark added between the read and the write is kept too (goal 11d666e6).
        def _clear(current_marks: dict) -> dict:
            current = _dirty(current_marks)
            kept = {i: t for i, t in current.items() if not (i in done and t == snapshot.get(i))}
            return {**current_marks, "edges_dirty": kept}

        _update_watermarks(root, _clear)
    if failed:
        return {"written": written, "failed": failed, "remaining": True}

    mark = None if full else marks.get("edges")
    if isinstance(
        mark, list
    ):  # the older [time, id] form: re-read its second rather than skip what sorts before the id
        mark = {"ts": mark[0], "ids": []}
    since_ts = (mark or {}).get("ts") or ""
    seen = set((mark or {}).get("ids") or [])
    rows = [
        (from_id, newest)
        for from_id, newest in conn.execute(
            "SELECT from_id, MAX(created_at) AS newest FROM artifact_edges GROUP BY from_id "
            "HAVING newest >= ? ORDER BY newest, from_id",
            (since_ts,),
        ).fetchall()
        if not (newest == since_ts and from_id in seen) and from_id not in done
    ]
    batch = rows if (full or limit is None) else rows[:limit]
    last_ts, last_ids = since_ts, set(seen)
    for from_id, newest in batch:
        if _write_note(root, f"{EDGE_PREFIX}/{from_id}", _edge_payload(conn, from_id)):
            written += 1
            if newest != last_ts:
                last_ts, last_ids = newest, set()
            last_ids.add(from_id)
        else:
            failed += 1
            break  # resume from here next run rather than skip past a source whose note was not written
    if last_ts != since_ts or last_ids != seen:
        _save_watermark(root, "edges", {"ts": last_ts, "ids": sorted(last_ids)})
    return {"written": written, "failed": failed, "remaining": len(batch) < len(rows) or failed > 0}


def discover_edge_notes(root: str) -> list[dict]:
    """Every edge note's payload, for the rebuild."""
    return [p for p in _discover(root, EDGE_PREFIX) if isinstance(p.get("edges"), list)]


FALSIFIER_PREFIX = "empirica/falsifiers"


def export_falsifier_notes(conn, root: str, *, full: bool = False) -> dict:
    """Write the note of every falsifier registered or adjudicated since the watermark (all of them when ``full``): the whole
    row, so a rebuild brings it back with its verdict. ``{"written", "failed"}``."""
    since = 0.0 if full else float(_watermarks(root).get("falsifiers") or 0.0)
    cur = conn.execute(
        "SELECT *, MAX(COALESCE(adjudicated_at, 0), COALESCE(registered_at, 0)) AS changed FROM falsifiers "
        "WHERE MAX(COALESCE(adjudicated_at, 0), COALESCE(registered_at, 0)) > ? ORDER BY changed",
        (since,),
    )
    names = [d[0] for d in cur.description]
    written = failed = 0
    newest = since
    for row in cur.fetchall():
        record = dict(zip(names, row, strict=True))
        changed = record.pop("changed") or 0.0
        if _write_note(root, f"{FALSIFIER_PREFIX}/{record['id']}", {"falsifier": record}):
            written += 1
            newest = max(newest, float(changed))
        else:
            failed += 1
            break
    if written:
        _save_watermark(root, "falsifiers", newest)
    return {"written": written, "failed": failed}


def discover_falsifier_notes(root: str) -> list[dict]:
    """Every falsifier note's row, for the rebuild."""
    return [p["falsifier"] for p in _discover(root, FALSIFIER_PREFIX) if isinstance(p.get("falsifier"), dict)]


def _objects(root: str, names: list[str]) -> dict[str, tuple[str, bytes]]:
    """{name: (type, content)} for git objects, in one process; a name git does not have, or whose content is damaged, is left
    out. For damaged content git either stops there, or answers with less than it announced and no error at all. An
    object's name is the hash of its content, so each answer is checked against it, and git is asked again for the names
    after a damaged one."""
    out: dict[str, tuple[str, bytes]] = {}
    for _ in range(_DAMAGED_MAX):
        run = subprocess.run(
            ["git", "--no-replace-objects", "cat-file", "--batch"],
            cwd=root,
            input="\n".join(names).encode(),
            capture_output=True,
            timeout=60,
        )
        data, at, damaged = run.stdout, 0, None
        for n, name in enumerate(names):
            end = data.find(b"\n", at)
            head = data[at:end].split() if end >= 0 else []
            at = end + 1
            if len(head) == 2:  # "<name> missing"
                continue
            size = int(head[2]) if len(head) == 3 else 0
            content = data[at : at + size]
            if len(head) != 3 or not _is_object(name, head[1], content):
                damaged = n
                break
            out[name] = (head[1].decode(), content)
            at += size + 1
        if damaged is None or not names[damaged + 1 :]:
            return out
        names = names[damaged + 1 :]
    raise ValueError(f"more than {_DAMAGED_MAX - 1} damaged objects")


def _is_object(name: str, kind: bytes, content: bytes) -> bool:
    import hashlib

    whole = b"%s %d\0%s" % (kind, len(content), content)
    digest = hashlib.sha256(whole) if len(name) == 64 else hashlib.sha1(whole, usedforsecurity=False)
    return digest.hexdigest() == name


_DAMAGED_MAX = 50  # one git process for each damaged object; past this the repository itself is the problem


def _first_entry(tree: bytes, name_bytes: int) -> str | None:
    """The object a tree's first entry points to: a notes ref here holds one note, under fan-out folders or not."""
    end = tree.find(b"\0")
    return tree[end + 1 : end + 1 + name_bytes].hex() if end > 0 else None


class NotesUnreadable(RuntimeError):
    """git could not say what the notes hold. Never to be taken for "there are none": a rebuild would act on that."""


def _first_notes(root: str, prefix: str) -> tuple[list[bytes], int]:
    """(the first note under each ref below ``prefix``, how many refs could not be read), in a handful of git processes however many
    refs there are. It was two processes a ref: 1 to 4 s for one practice's visibility notes. One damaged ref costs that ref, not
    the others: the listing names commits without opening them. Raises NotesUnreadable when git itself fails."""
    try:
        listing = subprocess.run(
            ["git", "for-each-ref", "--format=%(objectname)", f"refs/notes/{prefix}/"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        waiting = listing.stdout.split()
        bodies: list[bytes] = []
        unread = 0  # what git could not open; a ref whose note was removed (an empty tree) is not one
        for _ in range(12):  # commit, tree, then one fan-out folder a round; git never nests notes this far
            if not waiting:
                break
            held = _objects(root, sorted(set(waiting)))
            deeper: list[str | None] = []
            for name in waiting:
                kind, content = held.get(name, ("", b""))
                if kind == "blob":
                    bodies.append(content)
                elif kind == "tree":
                    deeper.append(_first_entry(content, len(name) // 2))
                elif kind == "commit" and content.startswith(b"tree "):
                    deeper.append(content.split(b"\n", 1)[0][5:].decode())
                else:
                    unread += 1
            waiting = [d for d in deeper if d]
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise NotesUnreadable(f"the notes under {prefix} could not be read: {e}") from e
    return bodies, unread + len(waiting)


def _in_a_repository(root: str) -> bool:
    """Whether ``root`` lies in a git repository, without asking git, which has just failed. A practice can be a subfolder of one."""
    here = Path(root).resolve()
    marks = ((folder / ".git") for folder in (here, *here.parents))
    return any(mark.is_file() or (mark / "HEAD").exists() for mark in marks)  # a file in a worktree or a submodule


def _discover(root: str, prefix: str) -> list[dict]:
    try:
        bodies, unread = _first_notes(root, prefix)
    except NotesUnreadable as e:
        if _in_a_repository(root):
            raise
        logger.debug("%s", e)  # not a repository: there are no notes to read
        return []
    if unread:
        logger.warning("%d of the notes under %s could not be read", unread, prefix)
    out = []
    for body in bodies:
        try:
            payload = json.loads(body)
        except ValueError:
            continue
        if isinstance(payload, dict):
            out.append(payload)
    return out


LESSON_PREFIX = "empirica/lessons"


def export_lesson_notes(conn, root: str, *, full: bool = False) -> dict:
    """Write the note of every lesson updated since the watermark (all of them when ``full``): its full content from the
    cold YAML under .empirica/lessons (which git ignores) when the file exists, else the record the lessons table keeps,
    which the store reads as its fallback. ``{"written", "failed"}``."""
    import yaml

    folder = Path(root) / ".empirica" / "lessons"
    since = 0.0 if full else float(_watermarks(root).get("lessons") or 0.0)
    rows = conn.execute(
        "SELECT id, lesson_data, MAX(COALESCE(updated_timestamp, 0), COALESCE(created_timestamp, 0)) AS changed "
        "FROM lessons WHERE MAX(COALESCE(updated_timestamp, 0), COALESCE(created_timestamp, 0)) > ? ORDER BY changed",
        (since,),
    ).fetchall()
    written = failed = 0
    newest = since
    for lesson_id, stored, changed in rows:
        data = None
        path = folder / f"{lesson_id}.yaml"
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else json.loads(stored or "null")
        except (OSError, ValueError, yaml.YAMLError) as e:
            logger.warning("lesson %s not exported: %s", lesson_id, e)
        if not isinstance(data, dict):
            # Could not be read: stop here, so the watermark does not move past it and the next run retries (1.16.1 sweep).
            failed += 1
            break
        data.setdefault("id", lesson_id)
        if _write_note(root, f"{LESSON_PREFIX}/{lesson_id}", {"lesson": data}):
            written += 1
            newest = max(newest, float(changed or 0.0))
        else:
            failed += 1
            break
    if written:
        _save_watermark(root, "lessons", newest)
    return {"written": written, "failed": failed}


def discover_lesson_notes(root: str) -> list[dict]:
    """Every lesson note's full lesson, for the rebuild."""
    return [p["lesson"] for p in _discover(root, LESSON_PREFIX) if isinstance(p.get("lesson"), dict)]


VISIBILITY_PREFIX = "empirica/visibility"
#: The tables whose rows carry a visibility tag a rebuild must restore (the per-artifact notes carry none).
VISIBILITY_TABLES = (
    "project_findings",
    "project_unknowns",
    "project_dead_ends",
    "mistakes_made",
    "assumptions",
    "decisions",
    "epistemic_sources",
    "goals",
)
_TIERS = ("shared", "public", "people", "local")  # people: sources only (1.20.1)


def _visibility_shard(artifact_id: str) -> str:
    """The shard an id's tag lives in: its first two characters, lowercased (256 shards for UUIDs). An id whose start
    cannot name a git ref ('../x', '.h', 'a:b') goes to the shard 'other', or its note failed at every POSTFLIGHT."""
    head = str(artifact_id)[:2].lower()
    return head if re.fullmatch(r"[0-9a-z]{2}", head) else "other"


def machine_name() -> str:
    """This machine's namespace for its visibility notes: the hostname, ref-safe, plus a short hash of /etc/machine-id (or of
    the hostname) so two machines with the same hostname do not share refs (goal 221679b1)."""
    import hashlib
    import socket

    host = re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().lower()).strip("-")[:40] or "host"
    try:
        machine_id = Path("/etc/machine-id").read_text().strip()
    except OSError:
        machine_id = ""
    return f"{host}-{hashlib.sha256((machine_id or host).encode()).hexdigest()[:6]}"


#: Where a checkout keeps its visibility writer id: ``.empirica/`` is not versioned, so each checkout has its own.
WRITER_FILE = "visibility_writer.json"
_WRITER_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")


def _checkout_key(root: str) -> str:
    """What binds a writer id to one checkout: the inode of its writer file. Moving or renaming the checkout, or the
    machine, keeps it; a copy (cp -r, rsync) makes a new file with a new inode, so the copy gets a new id and two checkouts
    never write the same refs. Binding to the path stranded a moved checkout's writer (goal 38510fdd, second review)."""
    try:
        return f"inode:{(Path(root) / '.empirica' / WRITER_FILE).stat().st_ino}"
    except OSError:
        return ""


def _writer_file(root: str) -> dict:
    try:
        data = json.loads((Path(root) / ".empirica" / WRITER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def push_writers(root: str) -> list[str]:
    """The writer ids whose visibility notes this checkout pushes: its current one and the ids it had before its writer
    file got a new inode (restored from a backup, moved across filesystems), so notes it wrote under an earlier id and
    never pushed still leave the machine; git pushes them only as fast-forwards (goal 38510fdd, third review)."""
    data = _writer_file(root)
    previous = data.get("previous")
    # A hand-edited file with a non-list here crashed doctor's visibility check (1.17.18 sixth pass).
    ids = [current_writer(root)] + [w for w in (previous if isinstance(previous, list) else []) if isinstance(w, str)]
    return [w for w in dict.fromkeys(ids) if w and _WRITER_RE.fullmatch(w)]


def current_writer(root: str) -> str | None:
    """This checkout's visibility writer id, or None before its first export or when the file was made for another
    checkout (goal 38510fdd)."""
    try:
        data = json.loads((Path(root) / ".empirica" / WRITER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    writer = data.get("writer") if isinstance(data, dict) else None
    if not (isinstance(writer, str) and _WRITER_RE.fullmatch(writer)) or data.get("checkout") != _checkout_key(root):
        return None
    return writer


#: Where a checkout keeps its visibility baseline: what it last learned the notes say, {id: [tier, changed_at]}, written
#: by every rebuild and every export. The export compares the database with it, so only a tag changed here since is
#: stamped now, and the rebuild leaves a row with an unexported change here alone (goal 38510fdd review).
BASELINE_FILE = "visibility_baseline.json"


REBUILD_MARKER = "visibility_rebuild.pending"
#: Written once this checkout has synced under the per-writer layout: a full export with no failed write, or a finished
#: rebuild. Until then a tag matching another writer's entry is taken as adopted (it keeps that writer's time); after,
#: as set here (goal 8b802b67, review round 7: an empty or partial baseline is not the test).
SYNCED_MARKER = "visibility_synced"


def _synced(root: str) -> bool:
    return (Path(root) / ".empirica" / SYNCED_MARKER).exists()


def _mark_synced(root: str) -> None:
    path = Path(root) / ".empirica" / SYNCED_MARKER
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(time.time()), encoding="utf-8")


@contextlib.contextmanager
def _baseline_lock(root: str):
    """Serialise the baseline's read-modify-write across processes: a background POSTFLIGHT export and a rebuild can run
    at once (goal 38510fdd, second review). POSIX only; elsewhere it does not lock."""
    path = Path(root) / ".empirica" / "visibility_baseline.lock"
    try:
        import fcntl

        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a")
    except (ImportError, OSError):
        yield
        return
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        handle.close()


def rebuild_started(root: str, held_before: set[str] | None = None) -> set[str] | None:
    """Mark a rebuild as under way, with the ids its database held before it began: rows come back untagged before the
    visibility step sets them, and an export in between would read every share as withdrawn. apply_visibility_notes clears
    it (goal 38510fdd, second review). Returns None, or, when an earlier rebuild's marker is still there (it crashed), the
    ids that one held before it began: the rows it inserted since are the only ones it can have left untagged, so the
    caller trusts the notes for those and keeps any change made here to the others (third and fourth reviews)."""
    with _baseline_lock(root):  # an export reads the marker under this lock, so it sees the rebuild or none of it
        return _rebuild_started(Path(root) / ".empirica" / REBUILD_MARKER, held_before)


def _rebuild_started(path: Path, held_before: set[str] | None) -> set[str] | None:
    earlier: set[str] | None = None
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            earlier = {str(i) for i in data.get("held_before") or []} if isinstance(data, dict) else set()
        except (OSError, ValueError):
            earlier = set()
    if earlier is not None and held_before is not None:
        held_before = held_before & earlier  # keep the earliest known pre-crash set across repeated crashes
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": time.time(), "held_before": sorted(held_before or [])}
        path.write_text(json.dumps(record), encoding="utf-8")
    return earlier


def visibility_health(root: str) -> dict:
    """What doctor reports about this checkout's visibility notes: a rebuild marker left behind (visibility exports are
    skipped until a rebuild finishes; run `empirica sync-pull --rebuild`), and the writer ids it pushes."""
    marker = Path(root) / ".empirica" / REBUILD_MARKER
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        age = time.time() - float(data.get("ts") if isinstance(data, dict) else data)
    except (OSError, ValueError, TypeError):
        age = None
    return {"rebuild_pending": marker.exists(), "rebuild_marker_age_s": age, "writers": push_writers(root)}


def visibility_agreement(conn, root: str) -> dict:
    """Whether each artifact's tag in this store is the one its notes say (goal 98f65db8). Counts: ``agree``; ``pending``, changed
    here since the last export, which the next POSTFLIGHT writes, ``opened`` of them to a more open tier; ``elsewhere``, noted but not in this store; ``unnoted``, open
    here with no note. ``differ`` lists the rest as (id, table, store tier, note tier): a share that came back after it was
    withdrawn is one of those. Reads only; raises when the notes cannot be read, so that is never taken for agreement."""
    bodies, unread = _first_notes(root, VISIBILITY_PREFIX)
    winners: dict[str, list] = {}
    for body in bodies:
        try:
            entries = _entries(json.loads(body))
        except ValueError:
            unread += 1
            continue
        for artifact_id, entry in entries.items():
            if artifact_id not in winners or _beats(entry, winners[artifact_id]):
                winners[artifact_id] = entry
    store: dict[str, tuple[str, str]] = {}
    for table in VISIBILITY_TABLES:
        try:
            rows = conn.execute(f"SELECT id, visibility FROM {table}").fetchall()
        except sqlite3.OperationalError as e:
            if not str(e).startswith(
                "no such"
            ):  # a table or column this store lacks; anything else is a store not read
                raise
            continue
        store.update({str(i): (tier or "local", table) for i, tier in rows if i})
    baseline = load_baseline(root) or _own_entries(root)
    out: dict = {"agree": 0, "pending": 0, "opened": 0, "elsewhere": 0, "unread": unread, "differ": []}
    for artifact_id, (tier, _when) in winners.items():
        if artifact_id not in store:
            out["elsewhere"] += 1
            continue
        current, table = store[artifact_id]
        if current == tier:
            out["agree"] += 1
        elif artifact_id in baseline and baseline[artifact_id][0] != current:
            out["pending"] += 1
            out["opened"] += _more_public(current, tier)
        else:
            out["differ"].append((artifact_id, table, current, tier))
    out["unnoted"] = sum(tier != "local" and i not in winners for i, (tier, _table) in store.items())
    return out


def load_baseline(root: str) -> dict[str, list]:
    try:
        data = json.loads((Path(root) / ".empirica" / BASELINE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return _entries({"tiers": data}) if isinstance(data, dict) else {}


def save_baseline(root: str, baseline: dict[str, list]) -> None:
    path = Path(root) / ".empirica" / BASELINE_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(baseline, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def writer_id(root: str) -> str:
    """The namespace this checkout writes its visibility notes under: the hostname for readability plus a random suffix,
    made once and kept in ``.empirica/`` (goal 38510fdd). Per checkout, not per host: 1.17.15 named it from the hostname,
    so two clones on one host wrote the same refs and a renamed machine could not override its own older entries."""
    import secrets
    import socket

    existing = current_writer(root)
    if existing:
        return existing
    old = _writer_file(root)  # made for another inode: keep its id among the ones this checkout pushes
    earlier = old.get("previous")
    earlier = earlier if isinstance(earlier, list) else []  # hand-edited: not a list
    previous = [w for w in [*earlier, old.get("writer")] if isinstance(w, str) and _WRITER_RE.fullmatch(w)]
    host = re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().lower()).strip("-")[:40] or "host"
    writer = f"{host}-{secrets.token_hex(4)}"
    path = Path(root) / ".empirica" / WRITER_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"writer": writer}) + "\n", encoding="utf-8")
    # Rewritten in place, so the inode recorded is this file's own.
    record = {"writer": writer, "checkout": _checkout_key(root), "previous": previous[-8:]}
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    return writer


def _visibility_refs(root: str) -> dict[str, list[str]]:
    """{shard: [namespace, ...]} for every visibility note ref; the 1.17.14 flat layout's namespace is ""."""
    prefix = f"refs/notes/{VISIBILITY_PREFIX}/"
    refs = _git(["for-each-ref", "--format=%(refname)", prefix], root)
    out: dict[str, list[str]] = {}
    for ref in refs.stdout.split() if refs and refs.returncode == 0 else []:
        if not ref.startswith(prefix):
            continue
        namespace, _, shard = ref[len(prefix) :].rpartition("/")
        out.setdefault(shard, []).append(namespace)
    return out


def _existing_visibility_shards(root: str, machine: str) -> set[str]:
    """The shard notes this machine has already written, so a full export also rewrites the ones that have emptied."""
    refs = _git(["for-each-ref", "--format=%(refname)", f"refs/notes/{VISIBILITY_PREFIX}/{machine}/"], root)
    return {r.rsplit("/", 1)[-1] for r in (refs.stdout.split() if refs and refs.returncode == 0 else [])}


def _visibility_shards(conn) -> dict[str, dict[str, str]]:
    """{shard: {id: tier}} for every non-local row of this database."""
    shards: dict[str, dict[str, str]] = {}
    for table in VISIBILITY_TABLES:
        try:
            rows = conn.execute(
                f"SELECT id, visibility FROM {table} WHERE visibility IN ('shared', 'public', 'people')"
            ).fetchall()
        except Exception:  # a table or column this store lacks
            continue
        for artifact_id, tier in rows:
            if artifact_id:
                shards.setdefault(_visibility_shard(artifact_id), {})[str(artifact_id)] = tier
    return shards


def _held_ids(conn) -> set[str]:
    """Every artifact id this database holds, whatever its tag."""
    held: set[str] = set()
    for table in VISIBILITY_TABLES:
        try:
            held.update(str(r[0]) for r in conn.execute(f"SELECT id FROM {table}").fetchall() if r[0])
        except Exception:
            continue
    return held


def _entries(payload) -> dict[str, list]:
    """A note's tiers as {id: [tier, changed_at]}; the 1.17.14 flat layout ({id: tier}) reads as changed_at 0 (oldest)."""
    tiers = payload.get("tiers") if isinstance(payload, dict) else None
    out: dict[str, list] = {}
    for artifact_id, value in (tiers or {}).items() if isinstance(tiers, dict) else []:
        tier, when = (
            (value, 0.0)
            if isinstance(value, str)
            else (list(value) + [0.0])[:2]
            if isinstance(value, list) and value
            else (None, 0.0)
        )
        if tier in _TIERS:
            out[str(artifact_id)] = [tier, _sane_time(when)]
    return out


def _sane_time(when) -> float:
    """A changed_at as a time, or 0.0 (oldest) when it is not one: not a number, not finite, negative, or more than a day
    ahead of this clock. A NaN or far-future time used to win every comparison and lock the tag (1.17.15 sweep)."""
    try:
        value = float(when)
    except (TypeError, ValueError):
        return 0.0
    return value if math.isfinite(value) and 0.0 <= value <= time.time() + 86400 else 0.0


def _read_shard(root: str, path: str) -> dict[str, list]:
    """The entries a note under empirica/visibility/<path> holds now ({} when there is none)."""
    ref = f"{VISIBILITY_PREFIX}/{path}"
    listed = _git(["notes", f"--ref={ref}", "list"], root)
    first = (listed.stdout.splitlines() or [""])[0].split() if listed and listed.returncode == 0 else []
    if len(first) < 2:
        return {}
    shown = _git(["notes", f"--ref={ref}", "show", first[1]], root)
    try:
        return _entries(json.loads(shown.stdout) if shown and shown.returncode == 0 else {})
    except ValueError:
        return {}


#: The export record's value for a shard whose write failed, ``retry:<failures>``: never a real digest, so the shard is
#: rewritten next time. Up to _RETRY_FULL failures it forces a full export (the only kind that recomputes the 1.17.14
#: overrides); after that the shard is retried on its own, so a write that always fails does not make every POSTFLIGHT a
#: full export (1.17.16 sweep: 514 git calls, about 4.5 s, on 256 shards).
_RETRY = "retry:"
_RETRY_FULL = 3


def _failures(value) -> int:
    try:
        return int(str(value)[len(_RETRY) :]) if str(value).startswith(_RETRY) else 0
    except ValueError:
        return 1


def export_visibility_notes(conn, root: str, *, full: bool = False) -> dict:
    """Write this machine's visibility shard notes (goals ecea0fd4, 221679b1): empirica/visibility/<machine>/<shard>, each
    entry [tier, changed_at] for the ids this database holds as shared or public, and a tag moved back to local kept as
    local, so it can win. Only this machine writes its namespace, so syncing machines never write the same ref (1.17.14
    shared one set of refs, and two machines refused each other's sync). A shard is rewritten when this database's tags in
    it changed since the last export (every shard of this machine when ``full`` or with no watermark). ``{"written",
    "failed", "shards"}``."""
    # A rebuild that has not finished (or crashed) left the rows it inserted untagged; they are left out rather than read
    # as withdrawals, and every other row is exported as usual (goal 8b802b67: skipping the whole export stalled it
    # silently, and a change made meanwhile was overwritten by the retried rebuild).
    with _baseline_lock(root):
        # Inside the lock: read before it, a rebuild could start while this export waited, and its untagged rows were
        # then read as withdrawals (1.17.18 sweep). rebuild_started writes its marker under the same lock.
        unknown = _rows_of_unfinished_rebuild(conn, root)
        return _export_visibility_notes(conn, root, full=full, unknown=unknown)


def _rows_of_unfinished_rebuild(conn, root: str) -> set[str]:
    """The ids an unfinished rebuild inserted: held now but not before it began (its marker records those). Empty when
    no rebuild is under way."""
    marker = Path(root) / ".empirica" / REBUILD_MARKER
    if not marker.exists():
        return set()
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        before = {str(i) for i in data.get("held_before") or []} if isinstance(data, dict) else None
    except (OSError, ValueError):
        before = None
    held = _held_ids(conn)
    return held if before is None else held - before


def _export_visibility_notes(conn, root: str, *, full: bool = False, unknown: set[str] | None = None) -> dict:
    import hashlib

    machine = writer_id(root)
    unknown = unknown or set()
    shards = {
        shard: {i: t for i, t in tiers.items() if i not in unknown} for shard, tiers in _visibility_shards(conn).items()
    }
    shards = {shard: tiers for shard, tiers in shards.items() if tiers}
    baseline = load_baseline(root)
    # Only a checkout that has not yet synced under this layout adopts another writer's time for a matching tag: once it
    # has, an id missing from its baseline was never adopted here, so a matching tag was set here (goal 8b802b67).
    adopt_elsewhere = not _synced(root)
    # Per machine: 1.17.14 kept one record for its flat layout, and matching it skipped this machine's first export,
    # so a later withdrawal had no entry to override (1.17.15 second pass). A new name starts with a full export.
    record = f"visibility:{machine}"
    marks = _watermarks(root)
    previous = dict(marks.get(record) or {})
    # An empty record is not a first export (1.17.15 second pass); a write that failed is retried by a full export, the only
    # one that recomputes the 1.17.14 overrides (goal c29b6931).
    everything = full or record not in marks or any(0 < _failures(v) <= _RETRY_FULL for v in previous.values())
    candidates = set(shards) | set(previous) | (_existing_visibility_shards(root, machine) if everything else set())
    # Shards where the database's tag differs from the baseline: a tag adopted by a rebuild and changed here since (a
    # withdrawal of an adopted share leaves nothing shared in the shard, and this writer may never have written it).
    tagged = {i: t for tiers in shards.values() for i, t in tiers.items()}
    differs = {_visibility_shard(i) for i, (t, _w) in baseline.items() if tagged.get(i, "local") != t}
    candidates |= differs
    held: set[str] | None = None
    # This checkout's older namespaces: 1.17.14's flat notes (one shared set of refs) and the hostname namespace 1.17.15
    # and 1.17.16 wrote, when its export record is here. A full export overrides their shared or public entries for ids this
    # database holds as local, while one of them is still the winner: they were this checkout's own tags, and a share
    # withdrawn while the export was off or under another name is in no current note (1.17.15 second pass, goal 38510fdd).
    # Another writer's entries are never overridden: a row merely never shared here is not a withdrawal.
    refs = _visibility_refs(root)
    legacy_local = _owned_legacy_overrides(conn, root, refs, machine, marks, shards) if everything else {}
    candidates |= set(legacy_local)
    current: dict[str, str] = {}
    written = failed = 0
    now = time.time()
    for shard in sorted(candidates):
        mine = shards.get(shard, {})
        digest = hashlib.sha256(json.dumps(mine, sort_keys=True).encode()).hexdigest()[:16]
        current[shard] = digest
        # Unchanged since the last export, unless a rebuild moved the baseline in between (shared, local by a rebuild,
        # shared again reads as the same digest).
        if not everything and previous.get(shard) == digest and shard not in differs:
            continue
        note = _read_shard(root, f"{machine}/{shard}")
        others = [ns for ns in refs.get(shard, []) if ns != machine]
        if held is None:
            held = _held_ids(conn) - unknown
        merged = _stamp_tags(
            mine,
            note,
            {i: e for i, e in baseline.items() if _visibility_shard(i) == shard},
            held,
            (lambda shard=shard, others=others: _shard_winners(root, shard, others)) if adopt_elsewhere else dict,
            now,
            # The first export cannot say when a tag it has no history for was set: it is stamped unknown (0), so any
            # recorded entry, a peer's earlier withdrawal above all, outranks it. After that, an id missing from the
            # baseline was set here, now (1.17.21 sweep, goal 316e599c: under unknown provenance the more private wins).
            unknown_at=0.0 if adopt_elsewhere else now,
        )
        for artifact_id in legacy_local.get(shard, ()):
            if artifact_id not in merged:
                merged[artifact_id] = ["local", now]
        if merged == note:
            baseline.update(merged)
            continue
        if _write_note(root, f"{VISIBILITY_PREFIX}/{machine}/{shard}", {"machine": machine, "tiers": merged}):
            baseline.update(merged)  # only what reached the notes: a failed write keeps the change pending
            written += 1
        else:
            failed += 1
            current[shard] = f"{_RETRY}{_failures(previous.get(shard)) + 1}"  # retried next time (goal c29b6931)
    _save_watermark(root, record, {k: v for k, v in current.items() if v})
    save_baseline(root, baseline)
    if everything and not failed and not unknown:
        _mark_synced(root)
    return {"written": written, "failed": failed, "shards": len(shards)}


def _owned_legacy_overrides(
    conn, root: str, refs: dict, machine: str, marks: dict, shards: dict
) -> dict[str, set[str]]:
    """{shard: ids} a full export writes as local: entries in this checkout's older namespaces (1.17.14's flat notes and
    the hostname namespace 1.17.15 and 1.17.16 wrote, each when its export record is here) that are still the winner, shared or
    public, for ids this database holds as local. They were this checkout's own tags, and a share withdrawn while the export
    was off or under another name is in no current note (1.17.15 second pass, goal 38510fdd). Another writer's entries are
    never overridden: a row merely never shared here is not a withdrawal."""
    old_name = machine_name()
    # The flat namespace is this checkout's only when its 1.17.14 export record ("visibility") is here: in a repo several
    # people push to, flat notes may be another machine's, and a row merely held local here is not a withdrawal of
    # theirs (1.17.21 sweep C3).
    owned = ({""} if "visibility" in marks else set()) | (
        {old_name} if old_name != machine and f"visibility:{old_name}" in marks else set()
    )
    if not any(owned & set(namespaces) for namespaces in refs.values()):
        return {}
    held = _held_ids(conn)
    shared_here = {i for tiers in shards.values() for i in tiers}
    out: dict[str, set[str]] = {}
    for shard, namespaces in refs.items():
        for artifact_id, (tier, _when, source) in _shard_winners(root, shard, namespaces).items():
            if source in owned and tier != "local" and artifact_id in held and artifact_id not in shared_here:
                out.setdefault(shard, set()).add(artifact_id)
    return out


def _stamp_tags(
    mine: dict[str, str],
    note: dict[str, list],
    baseline: dict[str, list],
    held: set[str],
    elsewhere,
    now: float,
    unknown_at: float | None = None,
) -> dict[str, list]:
    """This checkout's entries for one shard, [tier, changed_at] (goal 38510fdd). For each id this checkout has a tag for
    (shared or public in the database, or in its baseline or its own note), with the database's tier (local when it holds
    the row untagged): when the baseline knows the id, it decides: the same tier keeps the baseline's entry and its time
    (including a withdrawal copied from another writer), any other tier was changed here, now (a re-share after a rebuild
    brought a withdrawal). Without a baseline entry, this writer's own entry with that tier is kept; else another writer's
    latest entry with that tier (adopted before this checkout had a baseline); else the tier was set here at
    ``unknown_at`` (now, or 0 on a first export, which cannot say when). A row this checkout holds local and never had a
    tag for is not written: it is not a withdrawal. An id this database does not hold keeps its entry. ``elsewhere`` reads
    the other writers' entries, only when needed."""
    others: dict | None = None
    merged: dict[str, list] = {}
    for artifact_id in set(mine) | set(baseline) | set(note):
        tier = mine.get(artifact_id) or ("local" if artifact_id in held else None)
        if tier is None:
            if artifact_id in note:
                merged[artifact_id] = note[artifact_id]
            elif artifact_id in baseline:  # this note lost it: a row not here now is no reason for the others to
                merged[artifact_id] = baseline[artifact_id]
            continue
        known = baseline.get(artifact_id)
        if known:  # what this checkout last learned decides: same tier, keep its time; any other, changed here
            merged[artifact_id] = known if known[0] == tier else [tier, now]
            continue
        own = note.get(artifact_id)
        if own and own[0] == tier:
            merged[artifact_id] = own
            continue
        if tier == "local" and not own:
            continue
        if others is None:
            others = elsewhere()
        win = others.get(artifact_id)
        merged[artifact_id] = (
            [tier, win[1]] if win and win[0] == tier else [tier, now if unknown_at is None else unknown_at]
        )
    return merged


def _shard_winners(root: str, shard: str, namespaces: list[str]) -> dict[str, tuple[str, float, str]]:
    """{id: (tier, changed_at, namespace)}: the latest entry per id in one shard across the given namespaces."""
    best: dict[str, tuple[str, float, str]] = {}
    for namespace in namespaces:
        for artifact_id, (tier, when) in _read_shard(root, f"{namespace}/{shard}" if namespace else shard).items():
            held = best.get(artifact_id)
            # An exact tie (same tier, same time) goes to a writer's namespace over the 1.17.14 flat one, so whether the
            # flat entry counts as the winner never depends on the order the refs are read in (sweep 2, N-2).
            tie_to_writer = held is not None and (tier, when) == held[:2] and held[2] == "" and namespace != ""
            if held is None or _beats((tier, when), held) or tie_to_writer:
                best[artifact_id] = (tier, when, namespace)
    return best


def _winning_entries(root: str) -> dict[str, list]:
    """{id: [tier, changed_at]}: the latest entry per id across every machine's notes and the 1.17.14 flat layout."""
    best: dict[str, list] = {}
    for payload in _discover(root, VISIBILITY_PREFIX):
        for artifact_id, entry in _entries(payload).items():
            if artifact_id not in best or _beats(entry, best[artifact_id]):
                best[artifact_id] = entry
    return best


_PRIVACY_RANK = {"local": 0, "shared": 1, "public": 2}


def _more_public(tier: str, than: str) -> bool:
    return _PRIVACY_RANK.get(tier, 2) > _PRIVACY_RANK.get(than, 2)


def _beats(entry, best) -> bool:
    """The later entry wins; on a tie the more private tier wins, so no order of reading lets a share outlast an equally
    recent withdrawal (goal 38510fdd review: two entries at time 0 were settled by the writer ids' order), nor public an
    equally recent shared (two first exports both stamp 0, goal 316e599c)."""
    return entry[1] > best[1] or (entry[1] == best[1] and _more_public(best[0], entry[0]))


def prepare_visibility_rebuild(conn, root: str) -> set[str]:
    """What a rebuild does before restoring rows, in order (goal 38510fdd, fifth review): export this checkout's tags
    first, when the export is on, so a change made here since the last POSTFLIGHT reaches the notes and its baseline rather
    than being overwritten by them (a share or a public tag on an id this checkout had never synced was lost); then record
    the ids held now and mark the rebuild under way. Returns the ids whose tags may carry a change made here: those held
    before this rebuild, narrowed to those held before an earlier rebuild that crashed (its inserted rows take the notes'
    tag)."""
    if visibility_notes_enabled():
        export_visibility_notes(conn, root)
    held_before = _held_ids(conn)
    crashed = rebuild_started(root, held_before)
    return held_before & crashed if crashed is not None else held_before


def apply_visibility_notes(conn, root: str, *, held_before: set[str] | None = None) -> int:
    """Set each artifact's tag from the notes (the latest entry per id across writers) and record it in this checkout's
    baseline; return how many shares and public tags were restored. A row that existed before this rebuild and whose tag
    differs from the baseline was changed here and not yet exported: it is left alone, so a pull before POSTFLIGHT does
    not undo a withdrawal (goal 38510fdd review). Rows this rebuild created (``held_before`` lacks them) always take the
    notes' tag. A withdrawal made while the notes were off was never written, so a peer's share wins here (goal 316e599c:
    it cannot be told from a row never shared, and refusing every share to rows held here would stop shares spreading)."""
    with _baseline_lock(root):
        restored = _apply_visibility_notes(conn, root, held_before or set())
    _mark_synced(root)
    with contextlib.suppress(OSError):
        (Path(root) / ".empirica" / REBUILD_MARKER).unlink()
    return restored


def mark_for_rewrite(root: str, shards: set[str]) -> None:
    """Make the next export rewrite these shards of this writer (a diverged note of its own was replaced by the remote's
    in a pull, so this checkout's state must be written again on top of it)."""
    writer = current_writer(root)
    if not writer or not shards:
        return
    record = f"visibility:{writer}"
    marks = dict(_watermarks(root).get(record) or {})
    marks.update(dict.fromkeys(shards, f"{_RETRY}0"))
    _save_watermark(root, record, marks)


def _own_entries(root: str) -> dict[str, list]:
    """This checkout's own exported entries (its writer namespace, and the hostname namespace 1.17.15-16 wrote): what the
    baseline would hold, for a checkout that has none yet or lost it (goal 38510fdd, second review)."""
    namespaces = [w for w in (current_writer(root), machine_name()) if w]
    own: dict[str, list] = {}
    for shard, found in _visibility_refs(root).items():
        for namespace in namespaces:
            if namespace in found:
                for artifact_id, entry in _read_shard(root, f"{namespace}/{shard}").items():
                    if artifact_id not in own or entry[1] > own[artifact_id][1]:
                        own[artifact_id] = entry
    return own


def _apply_visibility_notes(conn, root: str, held_before: set[str]) -> int:
    baseline = load_baseline(root)
    if not baseline and held_before:
        baseline = _own_entries(root)
    restored = 0
    winning = _winning_entries(root)
    # Never older than what this checkout already knew: every baseline entry was written to its own note or adopted from
    # another's, so one newer than all of them means a note is lost or cannot be read. Without this a rebuild took the gap for
    # a withdrawal, or let a peer's older share outlast one. The next export writes the entry again.
    for artifact_id, entry in baseline.items():
        if artifact_id not in winning or _beats(entry, winning[artifact_id]):
            winning[artifact_id] = entry
    for artifact_id, (tier, when) in winning.items():
        for table in VISIBILITY_TABLES:
            try:
                row = conn.execute(f"SELECT visibility FROM {table} WHERE id = ?", (artifact_id,)).fetchone()
            except Exception:
                continue
            if row is None:
                continue
            current = row[0] or "local"
            known = baseline.get(artifact_id)
            if artifact_id in held_before and known and current != known[0]:
                break  # changed here since this checkout last synced
            conn.execute(f"UPDATE {table} SET visibility = ? WHERE id = ?", (tier, artifact_id))
            baseline[artifact_id] = [tier, when]
            restored += tier != "local"
            break
    conn.commit()
    save_baseline(root, baseline)
    return restored


def discover_visibility_notes(root: str) -> dict[str, str]:
    """{id: tier} for the rebuild: across every machine's notes (and the 1.17.14 flat layout, as oldest), the entry with
    the latest changed_at wins, so a move back to local on one machine outranks an older shared tag on another."""
    return {artifact_id: entry[0] for artifact_id, entry in _winning_entries(root).items()}


def export_graph_notes(conn, root: str, *, full: bool = False) -> dict:
    """Entries without a note, links, falsifiers, lessons and details into notes: incremental and bounded at each POSTFLIGHT, everything when ``full``
    (doctor --reconcile-notes --apply). Never raises; each part reports its own counts."""
    from empirica.core.canonical.empirica_git.detail_notes import export_detail_notes
    from empirica.core.canonical.empirica_git.own_notes import export_missing_notes

    out: dict = {}
    for name, run in (
        ("entries", lambda: export_missing_notes(conn, root, full=full)),
        ("edges", lambda: export_edge_notes(conn, root, full=full)),
        ("falsifiers", lambda: export_falsifier_notes(conn, root, full=full)),
        ("lessons", lambda: export_lesson_notes(conn, root, full=full)),
        ("details", lambda: export_detail_notes(conn, root, full=full)),
    ):
        try:
            out[name] = run()
        except Exception as e:  # one part failing must not stop the others
            logger.warning("notes export (%s) failed: %s", name, e)
            out[name] = {"error": f"{type(e).__name__}: {e}"}
    if visibility_notes_enabled():
        try:
            out["visibility"] = export_visibility_notes(conn, root, full=full)
        except Exception as e:
            logger.warning("notes export (visibility) failed: %s", e)
            out["visibility"] = {"error": f"{type(e).__name__}: {e}"}
    return out


def visibility_notes_enabled() -> bool:
    """On by default; EMPIRICA_VISIBILITY_NOTES=0 (or false, off, no) turns it off. Opt-in until the multi-machine design (goal 38510fdd)
    ran for a week on David's machine (goal cbe438c6, 2026-11-23..30): in three practices all 11,275 artifacts agreed
    between notes and stores, and no visibility or sync error was captured in six. David, 2026-11-23: "Run it here first,
    then default on"."""
    # 0/false/off/no all mean off: with the default flipped on, a value set to mean off must not turn notes on (1.17.21
    # sweep). Unset or empty is the default, on.
    return os.environ.get("EMPIRICA_VISIBILITY_NOTES", "").strip().lower() not in {"0", "false", "off", "no"}


def plan_graph_notes(conn, root: str) -> dict:
    """What a full export would write: counts only (doctor's dry run)."""
    from empirica.core.canonical.empirica_git.own_notes import without_a_note

    return {
        "entries_without_a_note": {kind: len(ids) for kind, ids in without_a_note(conn, root).items()},
        "edge_sources": conn.execute("SELECT COUNT(DISTINCT from_id) FROM artifact_edges").fetchone()[0],
        "falsifiers": conn.execute("SELECT COUNT(*) FROM falsifiers").fetchone()[0],
        "lessons": conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0],
        "visibility_tagged": sum(len(t) for t in _visibility_shards(conn).values()),
    }
