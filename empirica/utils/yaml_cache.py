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


def with_person_overlay(data: dict[str, Any], empirica_dir: Path) -> dict[str, Any]:
    """``data`` as this clone sees it: in a shared repo the per-person keys come only from project.local.yaml (string
    values only; anything else there is ignored). A copy: cached dicts are never mutated. Unmarked: ``data`` unchanged."""
    if not is_shared_repo(data):
        return data
    local = load_yaml_cached(Path(empirica_dir) / "project.local.yaml")
    mine = {k: local[k] for k in PERSON_KEYS if isinstance(local, dict) and isinstance(local.get(k), str) and local[k]}
    # `tenant` is the older spelling of tenant_slug: a tracked one is someone's too.
    seen = {k: v for k, v in data.items() if k not in (*PERSON_KEYS, "tenant")}
    owners = data.get(OWNERS_KEY)
    if isinstance(owners, dict) and owners:
        # A copy per member (goal c4714d29): this seat's id is its own entry, never the top-level id or another member's.
        seen.pop("project_id", None)
        own = owners.get(mine.get("tenant_slug")) if mine.get("tenant_slug") else None
        if isinstance(own, str) and own:
            seen["project_id"] = own
    return {**seen, **mine}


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


def unclaimed_shared_seat(project_path: str | Path | None) -> bool:
    """True for a member's clone of a shared practice that lists owners but not this clone (goal c4714d29).

    Its local stores may still carry another member's id from before, so every fallback that would otherwise look the
    practice up by path, name or git remote (workspace.db, sessions.db, Qdrant) must answer nothing here and point at
    `empirica project-register`, which registers this clone's own copy."""
    if not project_path:
        return False
    tracked = load_yaml_cached(Path(project_path) / ".empirica" / "project.yaml")
    owners = tracked.get(OWNERS_KEY) if isinstance(tracked, dict) else None
    return (
        is_shared_repo(tracked) and isinstance(owners, dict) and bool(owners) and seat_project_id(project_path) is None
    )


def shared_seat_unrecorded(project_path: str | Path | None) -> bool:
    """True for a clone of a shared practice whose own copy is not recorded in `owners` yet, with or without a map.
    Writers that would record one refuse here and leave it to project-register, which asks Cortex whose the tracked id
    is (goal c4714d29)."""
    if not project_path:
        return False
    emp = Path(project_path) / ".empirica"
    tracked = load_yaml_cached(emp / "project.yaml")
    if not is_shared_repo(tracked):
        return False
    tenant = with_person_overlay(tracked, emp).get("tenant_slug")
    owners = tracked.get(OWNERS_KEY)
    return not (tenant and isinstance(owners, dict) and isinstance(owners.get(tenant), str) and owners[tenant])


UNCLAIMED_HINT = "this clone has no copy of this shared practice yet: `empirica project-register` registers yours"


def clear_cache() -> None:
    """Drop everything. For tests, and for any caller that has reason to distrust
    the stat (a network filesystem with coarse timestamps, say)."""
    with _lock:
        _cache.clear()
