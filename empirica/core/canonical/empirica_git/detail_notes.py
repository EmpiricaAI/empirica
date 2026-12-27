"""What a person said about an entry beyond its text, in the notes (goal 121b04f9).

An entry's own note holds its text and state. Its description, impact, subject, origin, domain and links to an entity were only in
SQLite, so a rebuild from the notes brought the entry back without them, and unknowns with an impact nobody gave.

They travel as the links and the visibility tags do: written from the store at POSTFLIGHT, whichever command put them there, under
``refs/notes/empirica-details/<writer>/<first two characters of the id>``. Only a checkout writes its own part, so machines never
write the same ref. Outside ``refs/notes/empirica/`` because an older Empirica pushes and pulls everything under that, other
checkouts' parts included.

The store remembers, in its table ``noted_details``, what each entry held when it last agreed with the notes and which version that was.
So only what changed here since is written as new; a value another machine changed is taken at the next rebuild; and a store that was
lost, or rebuilt by an older Empirica that invents values, remembers nothing and overrules nobody. Where nothing is remembered and the
two disagree, the copy that knows more is the original.

A value missing here never removes one that is noted: no command clears one. An entry that is not in the store stays noted while its own
note exists; deleting an entry takes that note away, and then its details go too.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time

from empirica.core.canonical.empirica_git import graph_note_export as notes
from empirica.core.redaction import redact_for_storage
from empirica.data.artifact_fields import ARTIFACT_EDGE_DATA_COLUMNS, ARTIFACT_NOTE_NAMESPACES, ARTIFACT_TABLES

logger = logging.getLogger(__name__)

DETAIL_PREFIX = "empirica-details"
#: Shards written in one POSTFLIGHT.
DEFAULT_SHARDS = 64
_COMMON = (
    "impact",
    "subject",
    "epistemic_source",
    "transaction_id",
    "entity_type",
    "entity_id",
    "description",
    "domain",
)
#: The columns that travel, for each kind. Not here: the text and state, which the entry's own note holds; visibility and links, which
#: have notes of their own; ids of sessions and goals (own note); and what a machine counts for itself (retrievals).
#: prevention and reversibility are here too: update-artifacts changes them, and an older batch path noted the wrong reversibility.
DETAIL_COLUMNS: dict[str, tuple[str, ...]] = {
    "finding": (*_COMMON, "source_refs"),
    "unknown": _COMMON,
    "dead_end": _COMMON,
    "mistake": (*_COMMON, "prevention"),
    "decision": (*_COMMON, "evidence_refs", "reversibility"),
    "assumption": _COMMON,
}
#: In an entry's JSON column: the text and state repeated there, and the links, are noted elsewhere.
_NOT_IN_DATA = frozenset(
    {"edges", "finding", "unknown", "approach", "why_failed", "mistake", "why_wrong", "prevention", "cost_estimate"}
    | {"root_cause_vector", "goal_id", "subtask_id", "timestamp"}
)


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _loaded(text) -> dict:
    try:
        value = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def details_held(conn) -> dict[str, tuple[str, dict, float]]:
    """{id: (kind, what this store holds beyond the entry's own note, when the entry was made)}."""
    out: dict[str, tuple[str, dict, float]] = {}
    for kind, wanted in DETAIL_COLUMNS.items():
        table, id_col = ARTIFACT_TABLES[kind]
        have = _columns(conn, table)
        if id_col not in have:
            continue
        data_col = ARTIFACT_EDGE_DATA_COLUMNS.get(kind)
        data_col = data_col if data_col in have else None
        picked = [c for c in wanted if c in have]
        made_col = "created_timestamp" if "created_timestamp" in have else "0"
        names = [id_col, made_col, *picked, *([data_col] if data_col else [])]
        for row in conn.execute(f"SELECT {', '.join(names)} FROM {table}").fetchall():
            held = {c: v for c, v in zip(picked, row[2:], strict=False) if v is not None}
            if data_col:
                data = {k: v for k, v in _loaded(row[-1]).items() if v is not None and k not in _NOT_IN_DATA}
                if data:
                    held["data"] = data
            if row[0] and held:
                out[str(row[0])] = (kind, held, float(row[1]) if isinstance(row[1], (int, float)) else 0.0)
    return out


def _entries(payload: dict) -> dict[str, tuple[str, dict, float]]:
    found = payload.get("details")
    out = {}
    for artifact_id, entry in found.items() if isinstance(found, dict) else ():
        if not (
            isinstance(entry, list) and len(entry) == 3 and entry[0] in DETAIL_COLUMNS and isinstance(entry[1], dict)
        ):
            continue  # a newer Empirica's kind, or a damaged entry
        when = entry[2]
        if isinstance(when, bool) or not isinstance(when, (int, float)) or not 0 <= when <= time.time() + 86400:
            when = 0.0  # as the visibility notes: a time that cannot be is the oldest
        out[artifact_id] = (entry[0], entry[1], float(when))
    return out


def _merged(older: dict, newer: dict) -> dict:
    data = {**older.get("data", {}), **newer.get("data", {})}
    return {**older, **newer, **({"data": data} if data else {})}


def noted_details(root: str) -> tuple[dict[str, tuple[str, dict, float]], dict[str, dict]]:
    """(the details of every entry over all writers, the newest value of each field winning; {writer/shard: its entries}). Raises
    NotesUnreadable when git cannot say, never to be taken for "there are none"."""
    parts: dict[str, dict] = {}
    for payload in notes._discover(root, DETAIL_PREFIX):
        parts[f"{payload.get('writer')}/{payload.get('shard')}"] = _entries(payload)
    best: dict[str, tuple[str, dict, float]] = {}
    for part in parts.values():
        for artifact_id, (kind, held, when) in part.items():
            known = best.get(artifact_id)
            if known is None:
                best[artifact_id] = (kind, held, when)
                continue
            older, newer = (known, (kind, held, when)) if when >= known[2] else ((kind, held, when), known)
            best[artifact_id] = (kind, _merged(older[1], newer[1]), newer[2])
    return best, parts


def _with_own_note(root: str) -> set[str]:
    """The ids of all entries that have a note of their own."""
    listed = notes._git(["for-each-ref", "--format=%(refname)", "refs/notes/empirica/"], root)
    if not listed or listed.returncode != 0:
        raise notes.NotesUnreadable("the entries' own notes could not be listed")
    kinds = {ARTIFACT_NOTE_NAMESPACES[k] for k in DETAIL_COLUMNS}
    split = (ref.removeprefix("refs/notes/empirica/").split("/", 1) for ref in listed.stdout.split())
    return {rest[1] for rest in split if len(rest) == 2 and rest[0] in kinds}


def _digest(held: dict) -> str:
    return hashlib.sha256(json.dumps(held, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _fields(held: dict) -> set[str]:
    return {k for k in held if k != "data"} | {f"data.{k}" for k in held.get("data", {})}


def _clean(held: dict) -> dict:
    """Text from before credentials were taken out at logging must not reach a remote with the notes."""
    out = {k: redact_for_storage(v) if isinstance(v, str) else v for k, v in held.items()}
    if "data" in out:
        out["data"] = _clean(out["data"])
    return out


def _remembered(conn) -> dict[str, tuple[str, float]]:
    return {
        r[0]: (r[1], float(r[2] or 0.0)) for r in conn.execute("SELECT id, digest, at FROM noted_details").fetchall()
    }


def _remember(conn, known: dict[str, tuple[str, float]], gone=()) -> None:
    conn.executemany("DELETE FROM noted_details WHERE id = ?", [(i,) for i in gone])
    conn.executemany(
        "INSERT INTO noted_details (id, digest, at) VALUES (?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET digest = excluded.digest, at = excluded.at",
        [(i, digest, at) for i, (digest, at) in known.items()],
    )
    conn.commit()


def _to_write(
    values: dict, made: float, known: tuple | None, memory: tuple | None, now: float
) -> tuple[dict | None, float]:
    """(what to note for one entry, or None to leave the notes as they are; the version this store then stands at)."""
    unchanged = memory is not None and memory[0] == _digest(values)
    ours = _clean(values)
    if known is None:
        return ours, memory[1] if memory and unchanged and memory[1] else min(made, now)
    _kind, said, when = known
    merged = _merged(said, ours)
    if memory is not None:
        if not unchanged:
            return (merged, now) if merged != said else (None, when)
        # Noted from here before, and the notes went back (this checkout's part was replaced by an older one in a pull).
        return (merged, memory[1]) if when < memory[1] and merged != said else (None, memory[1])
    if merged == said:
        return None, when if _fields(ours) == _fields(said) else 0.0
    if _fields(ours) > _fields(said):
        return merged, when + 0.001  # newer than the poorer copy only, not than a change made elsewhere meanwhile
    filled = _merged(ours, said)
    if filled != said:
        return filled, when + 0.001
    return None, when if _fields(ours) == _fields(said) else 0.0


def export_detail_notes(conn, root: str, *, limit: int | None = DEFAULT_SHARDS, full: bool = False) -> dict:
    """Write this checkout's part: the entries whose details changed here since the store last agreed with the notes (all are compared
    when ``full``). ``limit`` shards a run, so the first run on a large practice is spread over several.
    ``{"written", "failed", "remaining"}``."""
    held = details_held(conn)
    memory = _remembered(conn)
    rewrite = set(notes._watermarks(root).get("details_rewrite") or [])
    gone = {i for i in memory if i not in held}
    look: dict[str, set[str]] = {}
    for artifact_id, (_kind, values, _made) in held.items():
        shard = notes._visibility_shard(artifact_id)
        if full or shard in rewrite or memory.get(artifact_id, ("",))[0] != _digest(values):
            look.setdefault(shard, set()).add(artifact_id)
    for artifact_id in gone:
        look.setdefault(notes._visibility_shard(artifact_id), set())
    if not look:
        return {"written": 0, "failed": 0, "remaining": False}
    noted, parts = noted_details(root)
    alive = _with_own_note(root) if gone or full else None
    writer = notes.writer_id(root)
    now, written, failed = time.time(), 0, 0
    todo = sorted(look)
    batch = todo if full or limit is None else todo[:limit]
    for shard in batch:
        own = parts.get(f"{writer}/{shard}", {})
        new = {i: e for i, e in own.items() if alive is None or i in held or i in alive}
        learned: dict[str, tuple[str, float]] = {}
        for artifact_id in look[shard]:
            kind, values, made = held[artifact_id]
            said, at = _to_write(values, made, noted.get(artifact_id), memory.get(artifact_id), now)
            if said is not None:
                new[artifact_id] = (kind, said, at)
            learned[artifact_id] = (_digest(values), at)
        if new != own:
            payload = {"writer": writer, "shard": shard, "details": {i: list(e) for i, e in sorted(new.items())}}
            if not notes._write_note(root, f"{DETAIL_PREFIX}/{writer}/{shard}", payload):
                failed += 1
                continue  # not remembered, so looked at again next time
            written += 1
        _remember(conn, learned, [i for i in gone if notes._visibility_shard(i) == shard])
        rewrite.discard(shard)
    if not failed and rewrite <= set(batch):
        notes._save_watermark(root, "details_rewrite", [])
    return {"written": written, "failed": failed, "remaining": len(batch) < len(todo) or failed > 0}


def mark_details_for_rewrite(root: str, shards: set[str]) -> None:
    """Look at these shards again at the next export: this checkout's part of them was replaced by the remote's in a pull."""
    if shards:
        notes._update_watermarks(
            root, lambda marks: {**marks, "details_rewrite": sorted({*(marks.get("details_rewrite") or []), *shards})}
        )


def _takes_the_notes(held: dict, noted: tuple, memory: tuple | None, brought_back: bool) -> bool:
    """Whether what is noted replaces what this row holds; otherwise it only fills what the row lacks."""
    if brought_back:
        return True
    if memory is None:
        return _fields(noted[1]) > _fields(held)
    return memory[0] == _digest(held) and noted[2] > memory[1]


def apply_detail_notes(conn, root: str, held_before: set[str]) -> int:
    """After a rebuild brought the entries back: give each its details; return how many changed. An entry that was here before takes a
    value only where it has none, or where the notes hold a later version and nothing changed here. Columns this version does not know
    are left alone."""
    noted, _parts = noted_details(root)
    held = details_held(conn)
    memory = _remembered(conn)
    columns = {k: _columns(conn, ARTIFACT_TABLES[k][0]) for k in DETAIL_COLUMNS}
    done, learned = 0, {}
    for artifact_id, entry in noted.items():
        kind, said, when = entry
        table, id_col = ARTIFACT_TABLES[kind]
        data_col = ARTIFACT_EDGE_DATA_COLUMNS.get(kind)
        data_col = data_col if data_col in columns[kind] else None
        names = [c for c in DETAIL_COLUMNS[kind] if c in columns[kind]]
        row = conn.execute(f"SELECT {data_col or 'NULL'} FROM {table} WHERE {id_col} = ?", (artifact_id,)).fetchone()
        if row is None:
            continue
        here = held.get(artifact_id, (kind, {}, 0.0))[1]
        takes = _takes_the_notes(here, entry, memory.get(artifact_id), artifact_id not in held_before)
        after = _merged(here, said) if takes else _merged(said, here)
        new = {c: after[c] for c in names if c in after and after[c] != here.get(c)}
        if data_col and after.get("data", {}) != here.get("data", {}):
            new[data_col] = json.dumps({**_loaded(row[0]), **after["data"]})
        if new:
            try:
                conn.execute(
                    f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in new)} WHERE {id_col} = ?",
                    (*new.values(), artifact_id),
                )
                done += 1
            except sqlite3.Error as e:
                logger.warning("details of %s %s not restored: %s", kind, artifact_id[:8], e)
                continue
        if takes:
            learned[artifact_id] = when
    now_held = details_held(conn)
    _remember(conn, {i: (_digest(now_held[i][1]), at) for i, at in learned.items() if i in now_held})
    return done
