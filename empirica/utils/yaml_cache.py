"""Re-parsing an unchanged file is work that buys nothing, and at 2 Hz it is a defect.

Measured on David's box: `empirica tui` (PID 173117) had held **54.3% of a core for
17.8 days**. One `aggregate_all()` cost 1.7–2.0 s wall, and a cProfile run attributed
**3.24 s of 4.08 s (79%) to 417 `yaml.safe_load` calls** — for 11 instances. Four
independent call sites each open the SAME `<project>/.empirica/project.yaml`, on every
instance, on every refresh:

    session_resolver.ai_id            -> ai_id
    compliance_view._project_id_from_path -> project_id
    services_view._project_id_from_path   -> project_id   (a copy of the line above)
    project_cockpit_config.project_cockpit  -> cockpit

Nothing was wrong with any one of them. The cost is that none of them knew the other
three existed, and the file had not changed in days.

**The key is (mtime_ns, size), not a TTL.** A TTL answers *"is this old?"*; the caller's
real question is *"has this changed?"* — and those come apart exactly where it matters:
a TTL re-parses a file nobody touched (the whole cost here) and serves a file someone
just edited (the whole risk). Keying on the stat means an edit is picked up on the very
next call, and an untouched file is never parsed twice.

**Non-raising, like every site it replaces.** A missing or malformed project.yaml
returns `{}` — same contract the four call sites already had, so this cannot change
behaviour, only cost. The parse failure is logged at debug rather than swallowed
outright, because a project.yaml that has been unparseable for a week should be
findable by someone who goes looking.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: Bound on distinct files held. The cockpit sees one project.yaml per instance
#: (~11 here), so this is generous. It exists because the TUI is a long-lived
#: process and an unbounded dict in a 17-day process is a leak, not a cache.
_MAX_ENTRIES = 256

_lock = threading.Lock()
#: path -> (mtime_ns, size, parsed)
_cache: dict[str, tuple[int, int, dict[str, Any]]] = {}


def load_yaml_cached(path: str | Path) -> dict[str, Any]:
    """Parse a YAML file, reusing the previous parse while it is unchanged.

    Returns ``{}`` for a missing file, a parse error, or a document that is not a
    mapping — the contract every caller here already had.

    The cache is invalidated by the file's own ``(mtime_ns, size)``, so a write is
    visible to the next call. There is no time-based expiry to wait out.
    """
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        # Missing (or unreadable) — drop any entry so a later re-creation is not
        # served from a cache the file no longer backs.
        with _lock:
            _cache.pop(str(p), None)
        return {}

    key = str(p)
    stamp = (st.st_mtime_ns, st.st_size)

    with _lock:
        hit = _cache.get(key)
        if hit is not None and (hit[0], hit[1]) == stamp:
            return hit[2]

    # Parse outside the lock: yaml.safe_load on a large file is the expensive part
    # and holding the lock across it would serialise every cockpit thread behind
    # the slowest file.
    try:
        import yaml

        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except Exception as e:
        logger.debug(f"yaml_cache: {p} did not parse, treating as empty: {e}")
        data = None

    parsed: dict[str, Any] = data if isinstance(data, dict) else {}

    with _lock:
        if len(_cache) >= _MAX_ENTRIES and key not in _cache:
            # Cheap eviction — this is a working-set cache over a handful of
            # project files, not an LRU workload worth the bookkeeping.
            _cache.clear()
        _cache[key] = (stamp[0], stamp[1], parsed)
    return parsed


#: The keys that differ per person in a shared practice repo (one project, one ai_id, a seat each; goal cdc2e27c, David
#: 2026-11-16). A repo is shared only when its tracked project.yaml says so (`seats: per-clone`): then these keys come from
#: each clone's untracked `.empirica/project.local.yaml` and never from the tracked file, which another person may have
#: committed theirs into. An unmarked practice reads exactly as before.
PERSON_KEYS = ("tenant_slug", "mesh_id_prefix", "canonical_seat")
SHARED_MARKER = ("seats", "per-clone")


def is_shared_repo(data: dict[str, Any]) -> bool:
    return isinstance(data, dict) and data.get(SHARED_MARKER[0]) == SHARED_MARKER[1]


def _main_worktree_local(empirica_dir: str | Path) -> Path | None:
    """The main worktree's project.local.yaml when ``empirica_dir`` is in a git worktree (``.git`` is a file pointing at
    ``<main>/.git/worktrees/<name>``), else None."""
    dot_git = Path(empirica_dir).parent / ".git"
    try:
        if not dot_git.is_file():
            return None
        gitdir = Path(dot_git.read_text(encoding="utf-8").split(":", 1)[1].strip())
        if not gitdir.is_absolute():
            gitdir = (dot_git.parent / gitdir).resolve()
        common = gitdir / "commondir"
        main_git = (gitdir / common.read_text(encoding="utf-8").strip()).resolve() if common.is_file() else None
        if main_git is not None and main_git.name == ".git":
            candidate = main_git.parent / ".empirica" / "project.local.yaml"
            return candidate if candidate.is_file() else None
    except (OSError, IndexError):
        pass
    return None


def local_file(empirica_dir: str | Path) -> Path:
    """This clone's untracked project.local.yaml, for writing. A git worktree writes the main worktree's: the same person
    and the same copy (goal c4714d29)."""
    own = Path(empirica_dir) / "project.local.yaml"
    if own.is_file():
        return own
    return _main_worktree_local(empirica_dir) or own


def local_data(empirica_dir: str | Path) -> dict[str, Any]:
    """This clone's per-person keys, for reading. In a worktree that has a file of its own (older setups wrote one with
    only tenant_slug), the main clone's file is read too, and its own_copy_id wins: the copy is the person's, not the
    checkout's."""
    own = load_yaml_cached(Path(empirica_dir) / "project.local.yaml")
    main_path = _main_worktree_local(empirica_dir)
    main = load_yaml_cached(main_path) if main_path else {}
    own = own if isinstance(own, dict) else {}
    main = main if isinstance(main, dict) else {}
    merged = {**main, **own}
    if main.get(OWN_COPY_KEY):
        merged[OWN_COPY_KEY] = main[OWN_COPY_KEY]
    return merged


def with_person_overlay(data: dict[str, Any], empirica_dir: Path) -> dict[str, Any]:
    """``data`` as this clone sees it: in a shared repo the per-person keys come only from project.local.yaml (string
    values only; anything else there is ignored). A copy: cached dicts are never mutated. Unmarked: ``data`` unchanged."""
    if not is_shared_repo(data):
        return data
    local = local_data(empirica_dir)
    mine = {k: local[k] for k in PERSON_KEYS if isinstance(local, dict) and isinstance(local.get(k), str) and local[k]}
    # `tenant` is the older spelling of tenant_slug: a tracked one is someone's too.
    seen = {k: v for k, v in data.items() if k not in (*PERSON_KEYS, "tenant")}
    owners = data.get(OWNERS_KEY)
    # A copy per member (goal c4714d29): this seat's id is its own owners entry, else this clone's own record of the copy
    # it claimed (kept in its untracked local file, so a lost or unmerged entry cannot lose it), never the top-level id
    # or another member's. Without an owners map and without a record, the top-level id as before.
    own = owners.get(mine.get("tenant_slug")) if isinstance(owners, dict) and mine.get("tenant_slug") else None
    if isinstance(owners, dict) and isinstance(own, str) and own:
        holders = [k for k, v in owners.items() if v == own]
        if len(holders) > 1:
            own = None  # two members' entries name one copy (a bad merge): whose it is cannot be told (goal 566041be)
    recorded = local.get(OWN_COPY_KEY) if isinstance(local, dict) else None
    others = (
        {v for k, v in owners.items() if k != mine.get("tenant_slug") and isinstance(v, str)}
        if isinstance(owners, dict)
        else set()
    )  # string values only: a hand-edited list or map must not make the guard raise (and callers fall back)
    if not (isinstance(own, str) and own) and isinstance(recorded, str) and recorded and recorded not in others:
        own = recorded  # never a record that names another member's entry (a copied local file, say)
    if isinstance(own, str) and own:
        seen["project_id"] = own
    elif isinstance(owners, dict) and owners:
        seen.pop("project_id", None)
    return {**seen, **mine}


#: This clone's own copy, as it claimed it: written to the untracked project.local.yaml by project-register (goal c4714d29).
OWN_COPY_KEY = "own_copy_id"


#: In a shared repo, each member's own copy of the practice: `owners: {<tenant_slug>: <project_id>}` (goal c4714d29,
#: David 2026-12-01). Without the map a shared repo still reads its top-level project_id, as before.
OWNERS_KEY = "owners"


def load_project_yaml(project_path: str | Path | None) -> dict[str, Any]:
    """`<project_path>/.empirica/project.yaml`, cached, with this clone's per-person keys from project.local.yaml.
    ``{}`` when absent."""
    if not project_path:
        return {}
    emp = Path(project_path) / ".empirica"
    data = load_yaml_cached(emp / "project.yaml")
    return with_person_overlay(data, emp) if data else data


def with_seat_project_id(
    tracked: dict[str, Any], empirica_dir: str | Path, new_id: str, *, verified_owner: bool = False
) -> dict[str, Any]:
    """``tracked`` (the raw project.yaml) with THIS clone's id set, as a copy: its ``owners`` entry in a shared repo, the
    top-level ``project_id`` otherwise (goal c4714d29).

    In a shared repo the top-level id is never rewritten, and ownership is never assumed: an id another member's entry
    holds is refused, and the tracked top-level id is recorded as this clone's only when Cortex confirmed it is
    (``verified_owner``; project-register asks). Raises ValueError for those, and when the clone does not know its
    tenant."""
    out = dict(tracked)
    if not is_shared_repo(tracked):
        out["project_id"] = new_id
        return out
    tenant = with_person_overlay(tracked, Path(empirica_dir)).get("tenant_slug")
    if not tenant:
        raise ValueError(
            "this clone of a shared practice has no tenant_slug in .empirica/project.local.yaml, so it cannot record its "
            "own copy: run `empirica setup-claude-code` here (it writes the seat from Cortex)"
        )
    owners = tracked.get(OWNERS_KEY)
    owners = dict(owners) if isinstance(owners, dict) else {}
    if owners.get(tenant) == new_id:
        return out
    if any(v == new_id for k, v in owners.items() if k != tenant):
        raise ValueError(
            f"{new_id} is another member's copy of this practice (project.yaml owners); not recording it as yours"
        )
    if new_id == tracked.get("project_id") and not verified_owner:
        raise ValueError(
            f"{new_id} is this shared practice's tracked id, and only Cortex can confirm it is yours: "
            "`empirica project-register` asks, and registers your own copy when it is not"
        )
    out[OWNERS_KEY] = {**owners, tenant: new_id}
    return out


def seat_project_id(project_path: str | Path | None) -> str | None:
    """The project_id THIS clone acts as: its own `owners` entry in a shared repo, else the top-level id.

    None when there is no project.yaml, or when a shared repo lists owners and this clone has no entry (it has not
    registered its own copy yet): callers must not fall back to someone else's id (see ``unclaimed_shared_seat``)."""
    pid = load_project_yaml(project_path).get("project_id")
    if pid is None or isinstance(pid, bool | dict | list) or pid == "":
        return None
    return str(pid)


def _practice_root(project_path: str | Path) -> Path | None:
    """The practice ``project_path`` is in: the nearest directory at or above it holding .empirica/project.yaml, never
    past a boundary of its own (a repo root, or an .empirica of another practice without its yaml), so a nested repo or
    practice is never answered with the enclosing clone's copy."""
    try:
        start = Path(project_path).resolve()
    except OSError:
        start = Path(project_path).absolute()
    for d in (start, *start.parents):
        if (d / ".empirica" / "project.yaml").is_file():
            return d
        # A repo root, or another practice's store. A bare, cache-only .empirica/ (made when a command runs from a
        # subdirectory) is not a boundary: stopping there would switch the guard off for the enclosing clone.
        if (d / ".git").exists() or (d / ".empirica" / "sessions" / "sessions.db").is_file():
            return None
    return None


def shared_seat(project_path: str | Path | None) -> tuple[bool, str | None]:
    """(applies, id) for the practice at or above ``project_path`` (goal c4714d29).

    ``applies`` for a shared repo that lists owners or where this clone recorded its own copy: there every lookup that
    would find the practice by path, folder name, git remote, context file, sessions.db or workspace.db must answer
    ``id`` and nothing else, because this clone's stores and this machine's registry may still carry another member's id
    from before. ``id`` is this clone's own copy, or None before it has one (then: `empirica project-register`)."""
    root = _practice_root(project_path) if project_path else None
    if root is None:
        return False, None
    emp = root / ".empirica"
    tracked = load_yaml_cached(emp / "project.yaml")
    if not is_shared_repo(tracked):
        # A shared repo's yaml that does not parse (a merge left conflict markers, say) reads as {}: fail closed, or
        # every fallback would answer again for those minutes.
        return (True, None) if unreadable_shared(emp) else (False, None)
    owners = tracked.get(OWNERS_KEY)
    local = local_data(emp)
    recorded = local.get(OWN_COPY_KEY) if isinstance(local, dict) else None
    if not ((isinstance(owners, dict) and owners) or (isinstance(recorded, str) and recorded)):
        return False, None
    return True, seat_project_id(root)


def unreadable_shared(empirica_dir: str | Path) -> bool:
    """True when a practice's project.yaml exists but does not parse to a mapping, and it is, or this clone has been, part
    of a shared practice (the marker in the raw text, or this clone's per-person record). Readers then answer nothing."""
    import re

    emp = Path(empirica_dir)
    yaml_path = emp / "project.yaml"
    if not yaml_path.is_file() or load_yaml_cached(yaml_path):
        return False
    try:
        raw = yaml_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    # Anchored at the value's end (closing quote optional, then a comment or the line's end): `per-clone-legacy` is not
    # the marker (1.17.21 sweep).
    if re.search(r"""(?m)^["']?seats["']?\s*:\s*["']?per-clone["']?[ \t]*(?:#.*)?$""", raw):
        return True
    local = local_data(emp)
    return isinstance(local, dict) and bool(local.get(OWN_COPY_KEY))


def own_copy_for_store(db_path: str | Path | None, project_id: str | None) -> tuple[bool, str | None]:
    """(applies, id) for an id read from a store's session row (goal c4714d29). A session bound before this clone had an
    owners map, or before it claimed, still names the tracked id; in a shared practice the store's own clone acts only
    as its own copy, so that copy (or nothing) replaces whatever the row says."""
    path = Path(str(db_path or ""))
    if path.name != "sessions.db" or path.parent.name != "sessions":
        return False, project_id
    applies, own = shared_seat(path.parent.parent.parent)
    return (True, own) if applies else (False, project_id)


def _bindable_by_mistake(db_file) -> set[str] | None:
    """The ids a shared clone's session row could name by mistake: the tracked id (bound before a claim) and the owners
    entries (another member's copy). Any other id was chosen with --project-id. None when the yaml cannot be read
    (conflict markers, a broken edit): then nothing can be told, and the caller fails closed (sweep 2)."""
    try:
        tracked = load_yaml_cached(Path(str(db_file)).parent.parent / "project.yaml")
    except Exception:
        return None
    if not tracked:
        return None
    ids = {tracked.get("project_id")}
    owners = tracked.get("owners")
    if isinstance(owners, dict):
        ids |= {v for v in owners.values() if isinstance(v, str)}  # a hand-edited list or map must not raise
    return {i for i in ids if isinstance(i, str) and i}


def correct_session_row(conn, session_id: str | None) -> str | None:
    """Make a session row in a shared practice's store name this clone's own copy, or nothing (goal c4714d29).

    A session bound while the clone still read the tracked id (before an owners map arrived, or before it claimed)
    keeps naming it, and some twenty readers stamp or send whatever the row says. Correcting the row at the points
    every session passes through (session start, compaction, each transaction, get_session) keeps them all on the
    clone's own copy. A row naming a third practice was pinned with --project-id and is left alone. Returns the row's
    project_id after correction; unmarked stores are never touched."""
    if not session_id:
        return None
    try:
        row = conn.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if row is None:
            return None
        current = row[0]
        cols = {r[1] for r in conn.execute('PRAGMA table_info("sessions")')}
        stub = (
            "ai_id" in cols
            and conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ? AND ai_id = 'rebuilt'", (session_id,)
            ).fetchone()
        )
        if stub:
            return current  # a rebuild's stub of another member's session: theirs, never re-bound
        db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    except Exception:
        return None
    applies, own = own_copy_for_store(db_file, current)
    if applies and own != current and current:
        bindable = _bindable_by_mistake(db_file)
        if bindable is None:
            return None  # the shared yaml cannot be read: answer nothing, write nothing, until it is fixed (sweep 2)
        if current not in bindable:
            return current  # pinned with --project-id to a third practice: chosen, not stale (1.17.21 sweep)
    if applies and own != current:
        try:
            # Inside a caller's open transaction the UPDATE joins it, and the caller commits or rolls back: committing
            # here would commit the caller's pending writes from inside a read (1.17.21 sweep B3).
            owned = not getattr(conn, "in_transaction", False)
            conn.execute("UPDATE sessions SET project_id = ? WHERE session_id = ?", (own, session_id))
            if owned:
                conn.commit()
        except Exception:
            return own
        return own
    return current


def own_copy_row(row: dict[str, Any], id_key: str = "id", path_key: str = "trajectory_path") -> dict[str, Any] | None:
    """A registry row (workspace.db global_projects and the like) as this machine's clone sees it: in a shared practice
    its own copy's id, or None before it has one; the row's id may be another member's from before (goal c4714d29)."""
    path = str(row.get(path_key) or "").rstrip("/")  # '<root>/.empirica/' is the same practice (sweep 2)
    root = path[: -len("/.empirica")] if path.endswith("/.empirica") else path
    if not root:
        return row
    if not (Path(root) / ".empirica" / "project.yaml").is_file():
        return row  # not a practice root: shared_seat would walk up to an enclosing clone (1.17.21 sweep A4)
    try:
        applies, own = shared_seat(root)
    except Exception:
        return row
    if not applies:
        return row
    return {**row, id_key: own} if own else None


def unclaimed_shared_seat(project_path: str | Path | None) -> bool:
    """True for a member's clone of a shared practice without its own copy yet (see ``shared_seat``)."""
    applies, own = shared_seat(project_path)
    return applies and own is None


def shared_seat_unrecorded(project_path: str | Path | None) -> bool:
    """True for a clone of a shared practice whose own copy is not in `owners` yet, with or without a map. Writers that
    would record one refuse here and leave it to project-register, which settles it with Cortex (goal c4714d29)."""
    root = _practice_root(project_path) if project_path else None
    if root is None:
        return False
    emp = root / ".empirica"
    tracked = load_yaml_cached(emp / "project.yaml")
    if not is_shared_repo(tracked):
        return False
    tenant = with_person_overlay(tracked, emp).get("tenant_slug")
    owners = tracked.get(OWNERS_KEY)
    if not (tenant and isinstance(owners, dict) and isinstance(owners.get(tenant), str) and owners[tenant]):
        return True
    return list(owners.values()).count(owners[tenant]) > 1  # an entry another member's also names is no record


def set_owner_entry_text(text: str, tenant: str, new_id: str) -> str | None:
    """``text`` (a project.yaml) with ``owners[tenant] = new_id``, edited as text so comments, quoting, unicode and key
    order survive and members' entries merge line by line. None when the file's shape is not one this can edit safely (a
    flow-style map, say); the result is checked by parsing it back."""
    import re

    import yaml

    try:
        before = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(before, dict) or not re.fullmatch(r"[A-Za-z0-9_.-]+", tenant):
        return None
    lines = text.splitlines(keepends=True)
    head = next((i for i, line in enumerate(lines) if re.match(r"^owners\s*:\s*(#.*)?$", line.rstrip("\n"))), None)
    if head is None:
        if re.search(r"(?m)^[\"']?owners[\"']?\s*:", text):
            return None
        nl = "\r\n" if "\r\n" in text else "\n"
        out = text + (nl if text and not text.endswith("\n") else "") + f"owners:{nl}  {tenant}: {new_id}{nl}"
    else:
        end, indent, mine = head + 1, "  ", None
        while end < len(lines) and (not lines[end].strip() or lines[end][:1] in (" ", "\t")):
            child = re.match(r"^(\s+)([^\s:#][^:]*?)\s*:", lines[end])
            if child:
                indent = child.group(1)
                if child.group(2).strip("'\"") == tenant:
                    mine = end
            end += 1
        nl = "\r\n" if lines[head].endswith("\r\n") else "\n"
        entry = f"{indent}{tenant}: {new_id}{nl}"
        if mine is not None:
            lines[mine] = entry
        else:
            # In key order among the entries, so two members adding theirs at once touch different lines more often.
            at = head + 1
            for i in range(head + 1, end):
                child = re.match(r"^(\s+)([^\s:#][^:]*?)\s*:", lines[i])
                if child and child.group(2).strip("'\"") < tenant:
                    at = i + 1
            lines.insert(at, entry)
        out = "".join(lines)
    expected = dict(before)
    owners = before.get(OWNERS_KEY)
    expected[OWNERS_KEY] = {**(owners if isinstance(owners, dict) else {}), tenant: new_id}
    try:
        return out if yaml.safe_load(out) == expected else None
    except yaml.YAMLError:
        return None


def write_text_atomic(path: str | Path, text: str) -> None:
    """Replace ``path`` with ``text`` through a temp file and a rename, so a reader never sees half a file."""
    import os
    import tempfile

    path = Path(path)
    if path.is_symlink():
        path = path.resolve()  # write the file the link points at; the link stays
    mode = path.stat().st_mode & 0o7777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)  # mkstemp makes 0600; keep the file's own mode
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    clear_cache()


UNCLAIMED_HINT = "this clone has no copy of this shared practice yet: `empirica project-register` registers yours"


def clear_cache() -> None:
    """Drop everything. For tests, and for any caller that has reason to distrust
    the stat (a network filesystem with coarse timestamps, say)."""
    with _lock:
        _cache.clear()
