"""What a person said about an entry beyond its text, and entries that have no note of their own, in the notes (goal 121b04f9).

An entry's own note holds its text and state. Its description, impact, subject, origin, domain and links to an entity were only in
SQLite, so a rebuild from the notes brought the entry back without them, and unknowns with an impact nobody gave. And what was stored
without a logging command (findings recorded from a subagent's work, the batch path before 2026-09) had no note at all, so it was lost
whole; of such an entry every column travels here.

They are written from the store at POSTFLIGHT, whichever command put them there, under
``refs/notes/empirica-details/<writer>/<first two characters of the id>``. Only a checkout writes its own part, so machines never write
the same ref: writing a missing note where the entry's own note belongs would fork one that another machine already has. Outside
``refs/notes/empirica/`` because an older Empirica pushes and pulls everything under that, other checkouts' parts included.

Every field carries the time it was said, and the latest wins, field by field. The store remembers in ``noted_fields`` which version of
each field it holds, so:

- only a field changed here since is written as new, a cleared one included, dated when update-artifacts or the API changed it and
  otherwise at the POSTFLIGHT that finds the change;
- a field another machine changed later is taken at the next rebuild;
- what a rebuild had to fill in, because nothing was noted, is remembered as not said and never written.

How an entry was closed is one field, ``state``, dated when it was closed. The entry's own note says it too, and an Empirica before this
one writes it only there, so a rebuild compares the two by their dates; older notes that say nothing are completed.

A store that remembers nothing (the first run, or one an older Empirica rebuilt) cannot date its values. They count as older than any
change, and among themselves the store the entry was logged in wins over one it was rebuilt in.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any, NamedTuple

from empirica.core.canonical.empirica_git import graph_note_export as notes
from empirica.core.canonical.empirica_git.note_lifecycle import ARCHIVE_PREFIX
from empirica.core.redaction import redact_for_storage
from empirica.data.artifact_fields import (
    ARTIFACT_EDGE_DATA_COLUMNS,
    ARTIFACT_NOTE_NAMESPACES,
    ARTIFACT_TABLES,
    ARTIFACT_UPDATABLE_FIELDS,
)

logger = logging.getLogger(__name__)

DETAIL_PREFIX = "empirica-details"
_COMMON = (
    "project_id",
    "impact",
    "subject",
    "epistemic_source",
    "transaction_id",
    "entity_type",
    "entity_id",
    "description",
    "domain",
)
#: The columns that travel for an entry with a note of its own. Not here: the text and state, which that note holds; visibility and
#: links, which have notes of their own; ids of sessions and goals (own note). prevention and reversibility are here because
#: update-artifacts changes them, and an older batch path noted the wrong reversibility.
DETAIL_COLUMNS: dict[str, tuple[str, ...]] = {
    "finding": (*_COMMON, "source_refs"),
    "unknown": (*_COMMON, "due_at"),
    "dead_end": _COMMON,
    "mistake": (*_COMMON, "prevention"),
    "decision": (*_COMMON, "evidence_refs", "reversibility"),
    "assumption": (*_COMMON, "due_at", "confidence"),
}
#: How an entry was closed: what tells that it is, when, and the rest. They travel together as the field ``state``: one by one, two
#: closings on two machines became a third that nobody made.
STATE_COLUMNS: dict[str, tuple[str, ...]] = {
    "finding": ("is_resolved", "resolved_timestamp", "resolution", "superseded_by", "resolution_kind"),
    "unknown": ("is_resolved", "resolved_timestamp", "resolved_by", "resolution_finding_id"),
    "dead_end": ("is_invalidated", "invalidated_at", "invalidation_reason", "invalidated_by"),
    "mistake": ("is_invalidated", "invalidated_at", "invalidation_reason", "invalidated_by"),
    "decision": ("outcome", "outcome_assessed_at", "regret_score"),
    "assumption": ("status", "resolved_timestamp", "resolution_finding_id"),
}
_STATE = "state"
#: What the first of them holds while nobody closed the entry.
_OPEN: dict[str, Any] = {"decision": None, "assumption": "unverified"}
#: The entry's own note is rewritten when these change, by older versions too, so it knows better than a value nobody can date.
_KEPT_BY_OWN_NOTE = {"due_at", "confidence"}
#: Versions below this are ranks, not times: nobody could date the value.
_UNDATED = 1000.0
#: What an entry says: the columns by which two entries are the same.
TEXT_COLUMNS: dict[str, tuple[str, ...]] = {
    "finding": ("finding",),
    "unknown": ("unknown",),
    "dead_end": ("approach", "why_failed"),
    "mistake": ("mistake", "why_wrong"),
    "decision": ("choice", "rationale"),
    "assumption": ("assumption",),
}
#: Never here, for any entry: visibility has its notes, and what a machine counts for itself is its own.
_NEVER = {"visibility", "last_retrieved_at", "retrieval_count", "retrieval_count_at_resolution"}
#: In an entry's JSON column: the text and state repeated there, and the links, are noted elsewhere.
_NOT_IN_DATA = frozenset(
    {"edges", "finding", "unknown", "approach", "why_failed", "mistake", "why_wrong", "prevention", "cost_estimate"}
    | {"root_cause_vector", "goal_id", "subtask_id", "timestamp"}
)
#: The field that says an entry without a note of its own was deleted on the machine that writes it.
_DELETED = "deleted"

Said = dict[str, tuple[Any, float]]


class Entry(NamedTuple):
    kind: str
    fields: dict[str, Any]
    #: How much a value nobody can date counts for: 3 logged in a transaction, 2 in a session of this store, 1 rebuilt.
    rank: float


class _Own(NamedTuple):
    active: set[str]
    archived: set[str]


def _columns(conn, kind: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({ARTIFACT_TABLES[kind][0]})")]


def _data_column(kind: str, columns: list[str]) -> str | None:
    name = ARTIFACT_EDGE_DATA_COLUMNS.get(kind)
    return name if name in columns else None


def _loaded(text) -> dict:
    try:
        value = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _text(kind: str, row: dict, clean: bool = False) -> tuple[str, ...]:
    """What the entry says, for comparing. ``clean`` where a text from the notes is compared: credentials are gone from it. Not among
    rows, where it would cost seconds at every POSTFLIGHT."""
    said = (redact_for_storage(str(row.get(c) or "")) if clean else str(row.get(c) or "") for c in TEXT_COLUMNS[kind])
    return (kind, str(row.get("project_id") or ""), *(" ".join(text.lower().split()) for text in said))


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fits(field: str, value) -> bool:
    """Whether a value is one the field can hold: a note may be damaged, and an old row may hold words as its impact."""
    if value is None or field.startswith("data."):
        return True
    if field == _STATE:
        return isinstance(value, dict) and all(v is None or isinstance(v, (str, int, float)) for v in value.values())
    return _number(value) if field == "impact" else isinstance(value, (str, int, float))


def own_notes(root: str) -> _Own:
    """The ids of the entries with a note of their own, and of those whose note was archived. Raises NotesUnreadable when git cannot
    list them, which is never to be taken for "there are none"."""
    listed = notes._git(["for-each-ref", "--format=%(refname)", "refs/notes/empirica/", f"{ARCHIVE_PREFIX}/"], root)
    if not listed or listed.returncode != 0:
        raise notes.NotesUnreadable("the entries' own notes could not be listed")
    kinds = {ARTIFACT_NOTE_NAMESPACES[k] for k in DETAIL_COLUMNS}
    own = _Own(set(), set())
    for ref in listed.stdout.split():
        namespace, _, artifact_id = ref.rpartition("/")
        where, _, kind = namespace.rpartition("/")
        if kind in kinds:
            (own.archived if where == ARCHIVE_PREFIX else own.active).add(artifact_id)
    return own


def _practice_id(root: str) -> str | None:
    import yaml

    try:
        config = yaml.safe_load((Path(root) / ".empirica" / "project.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return None
    return config.get("project_id") if isinstance(config, dict) else None


def _rows(conn, kind: str) -> list[dict]:
    names = _columns(conn, kind)
    if "id" not in names:
        return []
    order = " ORDER BY created_timestamp" if "created_timestamp" in names else ""
    found = conn.execute(f"SELECT {', '.join(names)} FROM {ARTIFACT_TABLES[kind][0]}{order}").fetchall()
    return [row for row in (dict(zip(names, r, strict=True)) for r in found) if row["id"]]


def _rank(row: dict, sessions: dict[str, str]) -> float:
    if row.get("transaction_id"):
        return 3.0
    return 2.0 if sessions.get(row.get("session_id") or "", "rebuilt") != "rebuilt" else 1.0


def _fields(kind: str, row: dict, whole: bool) -> dict[str, Any]:
    data_col = _data_column(kind, list(row))
    state = STATE_COLUMNS[kind]
    names = [c for c in row if c not in _NEVER | {"id", data_col, *state}] if whole else DETAIL_COLUMNS[kind]
    out = {c: row[c] for c in names if row.get(c) is not None and _fits(c, row[c])}
    if row.get(state[0]) not in (None, _OPEN.get(kind, 0)):
        out[_STATE] = {c: row[c] for c in state if row.get(c) is not None}
    left_out = {"edges"} if whole else _NOT_IN_DATA
    for key, value in _loaded(row.get(data_col)).items() if data_col else ():
        if value is not None and key not in left_out:
            out[f"data.{redact_for_storage(key)}"] = value
    return out


def _closed_at(kind: str, state: dict | None) -> float | None:
    """When an entry with this state was closed, if it is and that can be a time."""
    when = (state or {}).get(STATE_COLUMNS[kind][1])
    return float(when) if _number(when) and _UNDATED < when <= time.time() + 86400 else None  # type: ignore[operator]


def entries_held(conn, root: str, own: _Own) -> tuple[dict[str, Entry], set[str]]:
    """({id: what of it travels}, every id in the store). An entry without a note of its own travels whole, except when it is not
    this practice's, when its note was archived, or when it says what another entry already says (an older rebuild added copies)."""
    try:
        sessions = dict(conn.execute("SELECT session_id, ai_id FROM sessions").fetchall())
    except sqlite3.Error:
        sessions = {}
    rows = {kind: _rows(conn, kind) for kind in DETAIL_COLUMNS}
    ours = {None, "", _practice_id(root)}
    texts = {_text(kind, row) for kind, found in rows.items() for row in found if row["id"] in own.active}
    held, everything = {}, set()
    for kind, found in rows.items():
        for row in found:
            artifact_id = str(row["id"])
            everything.add(artifact_id)
            whole = artifact_id not in own.active
            if whole:
                text = _text(kind, row)
                if artifact_id in own.archived or row.get("project_id") not in ours or text in texts:
                    continue
                texts.add(text)
            fields = _fields(kind, row, whole)
            if fields:
                held[artifact_id] = Entry(kind, fields, _rank(row, sessions))
    return held, everything


def _said(payload: dict) -> dict[str, tuple[str, Said]]:
    """{id: (kind, {field: (value, when)})} of one note. What cannot be read costs only itself; a newer Empirica's kinds are left."""
    found = payload.get("details")
    latest = time.time() + 86400
    out: dict[str, tuple[str, Said]] = {}
    for artifact_id, entry in found.items() if isinstance(found, dict) else ():
        if not (
            isinstance(entry, list) and len(entry) == 2 and entry[0] in DETAIL_COLUMNS and isinstance(entry[1], dict)
        ):
            continue
        said: Said = {}
        for field, version in entry[1].items():
            if isinstance(version, list) and len(version) == 2 and _fits(field, version[0]):
                when = version[1]
                # As for the visibility notes: a time that cannot be is the oldest.
                said[field] = (version[0], float(when) if _number(when) and 0 <= when <= latest else 0.0)
        if said:
            out[artifact_id] = (entry[0], said)
    return out


def noted_details(root: str) -> tuple[dict[str, tuple[str, Said]], dict[str, dict[str, tuple[str, Said]]]]:
    """({id: (kind, the latest version of each field over all writers)}, {writer/shard: that part}). Raises NotesUnreadable when git
    cannot say."""
    parts = {f"{p.get('writer')}/{p.get('shard')}": _said(p) for p in notes._discover(root, DETAIL_PREFIX)}
    best: dict[str, tuple[str, Said]] = {}
    for name in sorted(parts):  # a tie goes to the same writer on every machine
        for artifact_id, (kind, said) in parts[name].items():
            known = best.setdefault(artifact_id, (kind, {}))[1]
            for field, version in said.items():
                if field not in known or version[1] > known[field][1]:
                    known[field] = version
    return best, parts


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:10]


def _clean(value):
    """Text from before credentials were taken out at logging must not reach a remote with the notes."""
    if isinstance(value, str):
        return redact_for_storage(value)
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    return [_clean(v) for v in value] if isinstance(value, list) else value


class Memory(NamedTuple):
    #: {field: [digest of the value, its version; None for one nobody said]}; None when this store remembers nothing of the entry.
    known: dict[str, list] | None
    #: {field: when it was changed}, for changes not yet written.
    changed: dict[str, float]


_NOTHING = Memory(None, {})


def _remembered(conn) -> dict[str, Memory]:
    out = {}
    for artifact_id, text in conn.execute("SELECT id, fields FROM noted_fields").fetchall():
        stored = _loaded(text)
        changed = {f[1:]: at for f, at in stored.items() if f.startswith("~")}
        out[artifact_id] = Memory({f: v for f, v in stored.items() if not f.startswith("~")} or None, changed)
    return out


def _remember(conn, known: dict[str, Memory], gone=()) -> None:
    conn.executemany("DELETE FROM noted_fields WHERE id = ?", [(i,) for i in gone])
    conn.executemany(
        "INSERT INTO noted_fields (id, fields) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET fields = excluded.fields",
        [
            (i, json.dumps((m.known or {}) | {f"~{f}": at for f, at in m.changed.items()}, separators=(",", ":")))
            for i, m in known.items()
        ],
    )
    conn.commit()


def said_now(conn, kind: str, artifact_id: str, fields) -> None:
    """Date a change where it is made. Without this it counts from the POSTFLIGHT that finds it, and a value given earlier on one
    machine beat one given later on another. Best-effort: the change itself must not fail on it."""
    now = time.time()
    named = {f: now for f in fields if f in DETAIL_COLUMNS.get(kind, ())}
    if set(fields) & set(STATE_COLUMNS.get(kind, ())):
        named[_STATE] = now  # a corrected status keeps its old closing time, and an entry set open again has none
    if not named:
        return
    try:
        before = _remembered(conn).get(artifact_id, _NOTHING)
        _remember(conn, {artifact_id: Memory(before.known, before.changed | named)})
    except sqlite3.Error as e:
        logger.debug("change of %s %s not dated: %s", kind, artifact_id[:8], e)


def _still_valid(memory: Memory, entry: Entry) -> Memory:
    """Nothing when the row was replaced under the memory. A transaction id that is gone means that, except where marking the entry as
    harvested took it out of its transaction."""
    gone = "transaction_id" in (memory.known or {}) and "transaction_id" not in entry.fields
    kept = entry.fields.get("epistemic_source") == "harvested" or "transaction_id" in memory.changed
    return _NOTHING if gone and not kept else memory


def _undated(entry: Entry, field: str) -> float:
    if field == "impact" and entry.fields.get(field) == 0.5:
        return 0.5  # what every kind gets when nobody gave one
    return entry.rank


def _versions(entry: Entry, memory: Memory, now: float) -> dict[str, tuple[Any, float | None, bool]]:
    """{field: (value, the version this store holds, whether it changed here since)}."""
    known = memory.known or {}
    names = set(entry.fields)
    can_go = {_STATE, "transaction_id", *ARTIFACT_UPDATABLE_FIELDS[entry.kind]}
    names |= {*known, *memory.changed} & can_go  # cleared, reopened
    out: dict[str, tuple[Any, float | None, bool]] = {}
    for field in names:
        value = entry.fields.get(field, {} if field == _STATE else None)
        digest, seen = known.get(field, (None, None))
        if digest == _digest(value):
            out[field] = (value, seen, False)
            continue
        at = memory.changed.get(field)
        if field == _STATE and at is None:
            at = _closed_at(entry.kind, value)
        if at is None:
            at = _undated(entry, field) if memory.known is None else now
        out[field] = (value, max(at, (seen or 0.0) + 0.001) if seen is not None else at, True)
    return out


def export_detail_notes(conn, root: str, *, full: bool = False) -> dict:
    """Write this checkout's part: every field changed here since the store last agreed with the notes (all are compared when
    ``full``). ``{"written", "failed", "remaining"}``."""
    own = own_notes(root)
    held, everything = entries_held(conn, root, own)
    memory = _remembered(conn)
    rewrite = set(notes._watermarks(root).get("details_rewrite") or [])
    gone = memory.keys() - everything if everything else set()  # an empty store was lost, nobody deleted all of it
    now = time.time()
    look: dict[str, dict[str, dict]] = {}
    for artifact_id, entry in held.items():
        shard = notes._visibility_shard(artifact_id)
        versions = _versions(entry, _still_valid(memory.get(artifact_id, _NOTHING), entry), now)
        if full or shard in rewrite or any(changed for _v, _at, changed in versions.values()):
            look.setdefault(shard, {})[artifact_id] = versions
    for artifact_id in gone:
        look.setdefault(notes._visibility_shard(artifact_id), {})
    if not look:
        return {"written": 0, "failed": 0, "remaining": False}
    noted, parts = noted_details(root)
    writer = notes.writer_id(root)
    written = failed = 0
    for shard in sorted(look):
        before = parts.get(f"{writer}/{shard}", {})
        part = {i: (kind, dict(said)) for i, (kind, said) in before.items()}
        gone_here = [i for i in gone if notes._visibility_shard(i) == shard]
        for artifact_id in gone_here:
            _forget(part, artifact_id, noted, own, now)
        learned: dict[str, Memory] = {}
        for artifact_id, versions in look[shard].items():
            learned[artifact_id] = _merge_into(part, artifact_id, held[artifact_id].kind, versions, noted)
        if part != before:
            details = {
                i: [kind, {f: list(v) for f, v in sorted(said.items())}] for i, (kind, said) in sorted(part.items())
            }
            payload = {"writer": writer, "shard": shard, "details": details}
            if not notes._write_note(root, f"{DETAIL_PREFIX}/{writer}/{shard}", payload):
                failed += 1
                continue  # not remembered, so looked at again next time
            written += 1
        _remember(conn, learned, gone_here)
    if rewrite and not failed:
        notes._save_watermark(root, "details_rewrite", [])
    return {"written": written, "failed": failed, "remaining": failed > 0}


def _forget(part: dict, artifact_id: str, noted: dict, own: _Own, now: float) -> None:
    """An entry deleted here since the last export. While its own note exists its details stay: the row was lost, not deleted. One
    that travels whole is marked as deleted, for the machines that have made a row of it by now."""
    if artifact_id in own.active:
        return
    part.pop(artifact_id, None)
    if artifact_id in noted and artifact_id not in own.archived:
        part[artifact_id] = (noted[artifact_id][0], {_DELETED: (True, now)})


def _merge_into(part: dict, artifact_id: str, kind: str, versions: dict, noted: dict) -> Memory:
    """Put this store's later versions of one entry's fields into the part; return what to remember."""
    known = noted.get(artifact_id, (kind, {}))[1]
    memory: dict[str, list] = {}
    for field, (value, at, _changed) in versions.items():
        remembered = at
        if at is not None:
            said = _clean(value)
            if field not in known or at > known[field][1]:
                part.setdefault(artifact_id, (kind, {}))[1][field] = (said, at)
            elif known[field][0] == said:
                remembered = known[field][1]
        memory[field] = [_digest(value), remembered]
    return Memory(memory, {})


def mark_details_for_rewrite(root: str, shards: set[str]) -> None:
    """Look at these shards again at the next export: this checkout's part of them was replaced by the remote's in a pull."""
    if shards:
        notes._update_watermarks(
            root, lambda marks: {**marks, "details_rewrite": sorted({*(marks.get("details_rewrite") or []), *shards})}
        )


def noted_whole(root: str) -> dict[str, dict[str, Any]]:
    """{id: its columns, with ``kind``} of the entries that are only in these notes, for the rebuild to create."""
    own = own_notes(root)
    out = {}
    for artifact_id, (kind, said) in noted_details(root)[0].items():
        if artifact_id in own.active or artifact_id in own.archived or _DELETED in said:
            continue
        if all(said.get(c, (None,))[0] for c in TEXT_COLUMNS[kind][:1]):
            fields = {f: v for f, (v, _when) in said.items()}
            out[artifact_id] = {"kind": kind} | fields | (fields.get(_STATE) or {})
    return out


def restore_whole_entries(conn, entries: dict[str, dict[str, Any]]) -> int:
    """Create the entries that are only in these notes, unless the store has them or an entry that says the same; how many."""
    texts = {_text(kind, row, clean=True) for kind in DETAIL_COLUMNS for row in _rows(conn, kind)}
    done = 0
    for artifact_id, entry in entries.items():
        kind = entry["kind"]
        table, _id = ARTIFACT_TABLES[kind]
        if (
            _text(kind, entry, clean=True) in texts
            or conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (artifact_id,)).fetchone()
        ):
            continue
        columns = _columns(conn, kind)
        row = {c: entry[c] for c in columns if entry.get(c) is not None and c not in _NEVER} | {"id": artifact_id}
        if "visibility" in columns:
            row["visibility"] = "local"  # until the visibility notes say otherwise
        data_col = _data_column(kind, columns)
        if data_col:
            row[data_col] = json.dumps({f.removeprefix("data."): v for f, v in entry.items() if f.startswith("data.")})
        for without in ((), ("goal_id", "subtask_id")):  # a goal that did not come back must not cost the entry
            values = {c: v for c, v in row.items() if c not in without}
            try:
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                    tuple(values.values()),
                )
                texts.add(_text(kind, entry, clean=True))
                done += 1
                break
            except sqlite3.IntegrityError as e:
                logger.warning("%s %s not restored: %s", kind, artifact_id[:8], e)
    conn.commit()
    return done


def _later_state(entry: Entry, said: tuple[Any, float], memory: Memory, since: float | None) -> bool:
    """Whether the noted state of an entry replaces the one its row holds. ``since``: a closing dated after that got its time from the
    rebuild, because the entry's own note gives none."""
    state, when = said
    here = entry.fields.get(_STATE) or {}
    digest, seen = (memory.known or {}).get(_STATE, (None, None))
    if digest == _digest(here) and seen is not None:
        return when > seen
    changed = memory.changed.get(_STATE)
    if not here:
        # Open because nobody closed it as far as this store knows, or because it was opened again here and that is not written yet.
        opened_again = digest not in (None, _digest({}))
        return bool(state) and (when > changed if changed else not opened_again)
    closed_here = _closed_at(entry.kind, here)
    if since is not None and closed_here is not None and closed_here >= since:
        closed_here = None
    closed_here = max(closed_here or 0.0, changed or 0.0) or None
    if not state:
        return when > max(_UNDATED, closed_here or 0.0)  # opened again after that
    noted = when if when >= _UNDATED else _closed_at(entry.kind, state) or 0.0
    return closed_here is None or noted >= closed_here - (0 if changed else 1)


def _taken(
    entry: Entry, said: Said, memory: Memory, brought_back: bool, whole: bool, since: float | None
) -> dict[str, Any]:
    """The fields of a row that the notes know a later version of."""
    out = {}
    for field, (value, when) in said.items():
        if not (whole or field == _STATE or field in DETAIL_COLUMNS[entry.kind] or field.startswith("data.")):
            continue  # the entry has a note of its own by now, and that one holds its text
        here = entry.fields.get(field)
        if here == value or (field == _STATE and not here and not value):
            continue
        digest, seen = (memory.known or {}).get(field, (None, None))
        if field == _STATE:
            later = _later_state(entry, (value, when), memory, since)
        elif brought_back:
            later = when >= _UNDATED or here is None or whole or field not in _KEPT_BY_OWN_NOTE
        elif field in memory.changed:
            later = when > memory.changed[field]
        elif memory.known is None:
            later = here is None or when > _undated(entry, field)
        else:
            later = digest == _digest(here) and when > (seen or 0.0) if field in memory.known else here is None
        if later:
            out[field] = value
    return out


def apply_detail_notes(conn, root: str, held_before: set[str], since: float | None = None) -> int:
    """After a rebuild that began at ``since`` brought the entries back: give each what was said about it; return how many changed. An
    entry that was here before takes a field only where the notes hold a later version. Columns this version does not know are left."""
    noted, _parts = noted_details(root)
    own = own_notes(root)
    memory = _remembered(conn)
    sessions = dict(conn.execute("SELECT session_id, ai_id FROM sessions").fetchall())
    done, touched = 0, {}
    for kind in DETAIL_COLUMNS:
        columns = _columns(conn, kind)
        for row in _rows(conn, kind):
            artifact_id = str(row["id"])
            brought_back = artifact_id not in held_before
            of_kind, said = noted.get(artifact_id, (kind, {}))
            said = said if of_kind == kind else {}
            if not said and not brought_back:
                continue
            whole = artifact_id not in own.active
            entry = Entry(kind, _fields(kind, row, whole), _rank(row, sessions))
            valid = _NOTHING if brought_back else _still_valid(memory.get(artifact_id, _NOTHING), entry)
            taken = _taken(entry, said, valid, brought_back, whole, since)
            new = _as_columns(kind, taken, row, columns)
            if new:
                try:
                    sets = ", ".join(f"{c} = ?" for c in new)
                    conn.execute(
                        f"UPDATE {ARTIFACT_TABLES[kind][0]} SET {sets} WHERE id = ?", (*new.values(), artifact_id)
                    )
                    done += 1
                except sqlite3.Error as e:
                    logger.warning("details of %s %s not restored: %s", kind, artifact_id[:8], e)
                    continue
            if brought_back or valid.known is not None:
                touched[artifact_id] = (whole, said, taken, valid)
    _remember(conn, _after_applying(conn, touched))
    return done


def _as_columns(kind: str, taken: dict[str, Any], row: dict, columns: list[str]) -> dict[str, Any]:
    """The taken fields as the columns of the row to set."""
    new = {c: v for c, v in taken.items() if c in columns and c not in _NEVER | {"id"}}
    if _STATE in taken:
        new |= {c: (taken[_STATE] or {}).get(c) for c in STATE_COLUMNS[kind] if c in columns}
        if not taken[_STATE]:
            new[STATE_COLUMNS[kind][0]] = _OPEN.get(kind, 0)
    data_col = _data_column(kind, columns)
    in_data = {f.removeprefix("data."): v for f, v in taken.items() if f.startswith("data.")}
    if data_col and in_data:
        new[data_col] = json.dumps({k: v for k, v in (_loaded(row[data_col]) | in_data).items() if v is not None})
    return new


def _after_applying(conn, touched: dict) -> dict[str, Memory]:
    """What each row holds now and which version that is, read back from the store: a column may turn 1 into 1.0."""
    out = {}
    for kind in DETAIL_COLUMNS:
        for row in _rows(conn, kind):
            if row["id"] not in touched:
                continue
            whole, said, taken, before = touched[row["id"]]
            fields = _fields(kind, row, whole)
            known = dict(before.known or {})
            for field in fields.keys() | taken.keys():
                if before.known is None or field in taken:
                    value = fields.get(field, {} if field == _STATE else None)
                    agrees = field in said and (field in taken or said[field][0] == value)
                    known[field] = [_digest(value), said[field][1] if agrees else None]
            out[row["id"]] = Memory(known, {f: at for f, at in before.changed.items() if f not in taken})
    return out


def state_said_here(conn) -> dict[str, float]:
    """{id: when} of the last version this store knows of how an entry is closed or that it is open, for comparing with what the entry's
    own note says."""
    out = {}
    for artifact_id, memory in _remembered(conn).items():
        seen = (memory.known or {}).get(_STATE, (None, None))[1]
        latest = max(seen or 0.0, memory.changed.get(_STATE, 0.0))
        if latest >= _UNDATED:
            out[artifact_id] = latest
    return out
