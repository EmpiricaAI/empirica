"""Content-aware loop tick body for cortex-mailbox-poll.

Replaces the heartbeat model ("fire every 30s, AI decides whether to act")
with a content-aware model ("poll Cortex, emit only when ECO-decided content
arrived or changed status").

## ECO-gated autonomy property

This module is the security/architecture pivot for canonical loops:

  - The systemd timer fires this poll every N seconds. The timer is
    mechanism — easy to hijack at the OS layer.
  - The poll fetches `/v1/orchestration/inbox?status=accepted,changed,declined`
    — only proposals ECO (David, via phone/extension) has decided on.
  - Diffs against last-seen state. Emits one line per new-or-changed proposal.
  - The AI's wake signal carries a `proposal_id` — the action authorization
    traces back to an ECO decision. Hijacking the timer can't widen the
    AI's authority because any forged event points at a proposal_id whose
    status the AI re-verifies with Cortex (which only returns ECO-decided
    state).

If the timer is silent (no new content), the AI stays idle — zero token
cost. If a malicious actor injects events into the fires log, the AI's
verification step against Cortex catches them.

## State file

`~/.empirica/loop_state/<inst>_<loop>.json`:

    {
      "last_poll_ts": "2026-05-15T20:00:00+00:00",
      "proposals": {
        "prop_xyz": {"status": "accepted", "seen_at": "2026-05-15T19:51:53Z"},
        "prop_abc": {"status": "changed",  "seen_at": "2026-05-15T19:30:00Z"}
      }
    }

## Bootstrap behavior

On first run (state file absent), the listener now emits all proposals
that pass the EMISSION_STATUSES filter — those are already the meaningful
wake events (accepted/changed/declined for inbox; changed/declined/completed
for outbox). The earlier "record without emit" policy was overcautious:
it prevented historical-flood, but also lost wake events for unacked
proposals pending at install time (the test case David hit 2026-05-16
when pressing Events on a fresh instance that had already-accepted
proposals in inbox). The AI's reaction protocol is idempotent
(re-verifies each proposal_id against Cortex) so a one-time emit of
~dozen items at bootstrap is benign.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from empirica.core.loop_scheduler.http_shared import open_url
from empirica.core.mesh_endpoint import acting_as_seat, auth_headers

logger = logging.getLogger(__name__)


class ContentPollUnreachable(Exception):
    """Raised by poll_and_diff(raise_on_unreachable=True) when BOTH the
    inbox and outbox fetches fail — i.e. Cortex is unreachable and no wake
    events can be emitted. The listener opts into this so it can surface a
    fail-heartbeat instead of silently no-op'ing (the 10-day-deaf failure
    mode). Callers that don't pass the flag keep the graceful empty return."""


# Status filters per direction — what counts as a real wake signal.
#
# INBOX: proposals TARGETING this AI. ECO must have decided — that's the
# canonical authorization boundary (David's ECO-gated autonomy property).
# `eco_review` is excluded — AI must never act on ECO-undecided content.
EMISSION_STATUSES_INBOX = ("accepted", "changed", "declined")

# OUTBOX: proposals THIS AI emitted. ECO already decided at emission time;
# downstream state transitions are informational acks rather than auth events.
#  - 'changed'   → ECO sent back for refinement (real wake)
#  - 'declined'  → ECO rejected (real wake — update mental model)
#  - 'completed' → target AI finished the work (real wake — David's AI-to-AI
#                  ack primitive, carries commit_sha in audit_log details)
#  - 'accepted_pending_dispatch' → a publish proposal parked awaiting dispatch.
#                  ACTIONABLE by the EMITTER (source_claude), not the target:
#                  the emitting practice must run the dispatch and close the
#                  loop. Excluded until now, which — with the push relay also
#                  not carrying `platform_dispatch_ready` — closed BOTH delivery
#                  paths by two independent mechanisms. Neither exclusion alone
#                  was fatal; together they were. Root-caused from source by
#                  empirica-cortex, corroborated against 631 real fires where
#                  APD appears zero times.
# 'accepted' on outbox is informational only (ECO approved your emission,
# target will act) — skipping prevents noise. Deliberately still excluded: APD
# is actionable, plain 'accepted' is an ack. The CLI's `mailbox poll --outbox`
# default DOES include plain 'accepted' — reporting and waking are different
# questions.
EMISSION_STATUSES_OUTBOX = ("changed", "declined", "completed", "accepted_pending_dispatch")

# Back-compat alias (T6 code referenced EMISSION_STATUSES for inbox).
EMISSION_STATUSES = EMISSION_STATUSES_INBOX


@dataclass
class ProposalEvent:
    """One content event emitted to the fires log. AI consumes via Monitor."""

    instance_id: str
    loop_name: str
    proposal_id: str
    proposal_title: str
    status: str
    action_category: str | None
    eco_actor: str | None
    new_or_changed: str  # "new" | "status_changed"
    direction: str = "inbox"  # "inbox" | "outbox" — tells AI which reaction
    commit_sha: str | None = None  # populated when status='completed'

    def to_log_line(self) -> str:
        """JSON line for ~/.empirica/loop_fires.log."""
        now = _dt.datetime.now(_dt.timezone.utc).isoformat()
        return json.dumps(
            {
                "ts": now,
                "instance_id": self.instance_id,
                "loop": self.loop_name,
                "event_type": "proposal_event",
                "direction": self.direction,
                "proposal_id": self.proposal_id,
                "proposal_title": self.proposal_title,
                "status": self.status,
                "action_category": self.action_category,
                "eco_actor": self.eco_actor,
                "change_kind": self.new_or_changed,
                "commit_sha": self.commit_sha,
            }
        )


def _state_path(instance_id: str, loop_name: str) -> Path:
    """`~/.empirica/loop_state/<inst>_<loop>.json` — per-loop seen state."""
    safe_inst = "".join(c if c.isalnum() or c in "-_" else "-" for c in instance_id)
    safe_loop = "".join(c if c.isalnum() or c in "-_" else "-" for c in loop_name)
    base = Path.home() / ".empirica" / "loop_state"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{safe_inst}_{safe_loop}.json"


def load_state(state_path: Path) -> dict:
    """Read the per-loop state file. Returns {} if absent or unreadable."""
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.debug(f"content_poll state read failed at {state_path}: {e}")
        return {}


def save_state(state_path: Path, state: dict) -> None:
    """Atomic write — write to a UNIQUE temp file + rename, so a half-written
    file never poisons the next poll.

    The tmp name MUST be unique per writer (via ``tempfile.mkstemp``, mirroring
    ``loop_registry``'s writer): a deterministic ``<name>.tmp`` let two briefly
    overlapping listeners on the same state file race — one's ``os.replace``
    would unlink the other's tmp, and the loser raised an unhandled
    ``FileNotFoundError`` that took down the whole push listener (silent
    mesh-connectivity loss). Best-effort: state persistence is a cache, so ANY
    failure here is logged and swallowed — a persist hiccup must never crash the
    listener.
    """
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=state_path.name + ".", suffix=".tmp", dir=str(state_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            os.replace(tmp, state_path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception as e:
        logger.warning(f"content_poll save_state failed (non-fatal) at {state_path}: {e}")


# Per-listener resolved canonical id cache.
# Maps (cortex_url, api_key, basename) → canonical ai_id_mesh.
# Cortex's orchestration endpoints now require the canonical 3-form
# (`<org>.<tenant>.<project>`) — the bare basename returns 0 proposals.
# Resolving on every poll would add a roster fetch per call; cache by tuple
# scoped per-process. Refresh implicit on listener restart (version drift
# triggers self-relaunch, dropping the cache).
_CANONICAL_AI_ID_CACHE: dict[tuple[str, str, str], str] = {}
#: A failed or empty roster lookup is remembered only briefly. It used to be cached for the life of the process, so one
#: lookup during a network drop made every later call in that listener return the bare basename for good (the deaf-listener
#: outages, prop_bxjntibm defect 1). Long enough that the poll paths do not hammer an unreachable roster.
_CANONICAL_FAILURE_TTL_S = 30.0
_CANONICAL_FAILED_AT: dict[tuple[str, str, str], float] = {}
#: Those of them where the roster gave no answer at all, as opposed to one without this practice.
_ROSTER_SILENT: set[tuple[str, str, str]] = set()


class AddressUnresolved(ConnectionError):
    """The roster did not answer and this machine never learned the practice's address. A fetch under the bare name returns nothing,
    which read as an empty inbox (mesh-support prop_gyy346yd, 2026-12-31); this is a fetch that failed."""


def reset_canonical_cache() -> None:
    """Forget every resolved and every failed canonical lookup, on disk too (tests; a caller that changed credentials)."""
    _CANONICAL_AI_ID_CACHE.clear()
    _CANONICAL_FAILED_AT.clear()
    _ROSTER_SILENT.clear()
    for known in _addresses_dir().glob("*.json"):
        known.unlink(missing_ok=True)


def _addresses_dir() -> Path:
    return Path.home() / ".empirica" / "addresses"


def _address_file(cortex_url: str, basename: str) -> Path:
    """One file per Cortex, seat and practice: listeners restart together and would overwrite each other's lines in a shared one.
    No credential is in the name or the file; the bearer changes and would lose the address each time."""
    import hashlib

    which = hashlib.sha256(f"{cortex_url.rstrip('/')}|{acting_as_seat() or ''}|{basename}".encode()).hexdigest()[:16]
    return _addresses_dir() / f"{which}.json"


def _remember_address(cortex_url: str, basename: str, canonical: str) -> None:
    """Keep what the roster said for a start while the network is down. Written only when it changed."""
    if _remembered_address(cortex_url, basename) != canonical:
        save_state(
            _address_file(cortex_url, basename), {"practice": basename, "cortex": cortex_url, "address": canonical}
        )


def _remembered_address(cortex_url: str, basename: str) -> str | None:
    """The address the roster last gave for this practice, or None. For when the roster does not answer, never instead of it."""
    known = load_state(_address_file(cortex_url, basename))
    address = known.get("address") if isinstance(known, dict) else None
    parts = address.split(".", 2) if isinstance(address, str) else []
    return address if len(parts) == 3 and all(parts) and parts[2] == basename else None


def joined_practice_canonical(cortex_url: str, api_key: str, basename: str, *, timeout: float = 10.0) -> str | None:
    """The address of a practice the caller joined as a member, or None.

    The roster lists a project only under its owner; a member who joined it (POST /v1/users/me/projects) finds its
    address as ``ai_id_canonical`` on GET /v1/users/me/projects, the owner's 3-form (cortex f578439c). Without this a
    joined member's listener never subscribed and `mesh diagnose` said it was not in the roster (mesh-support
    prop_rq6jmex2). Only a 3-form value is taken.
    """
    req = urllib.request.Request(
        f"{cortex_url.rstrip('/')}/v1/users/me/projects",
        method="GET",
        headers={"Accept": "application/json", **auth_headers(api_key)},
    )
    try:
        with open_url(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
    except Exception as e:
        logger.debug("content_poll: joined-practice lookup failed for %s: %s", basename, e)
        return None
    found = {
        proj.get("ai_id_canonical")
        for proj in ((body.get("projects") or []) if isinstance(body, dict) else [])
        if isinstance(proj, dict) and proj.get("slug") == basename
    }
    found = {c for c in found if isinstance(c, str) and len(c.split(".")) == 3 and all(c.split("."))}
    # Two practices with this slug (two tenants' joined practices) is not an answer: a slug alone cannot pick one.
    return found.pop() if len(found) == 1 else None


def _resolve_canonical_ai_id(
    cortex_url: str,
    api_key: str,
    basename: str,
    *,
    timeout: float = 10.0,
    fresh: bool = False,
) -> str:
    """Look up the canonical 3-form (org.tenant.project) for a basename.

    Reads cortex's `/v1/users/me/roster` once per (cortex_url, api_key,
    basename) tuple, finds the row in the caller's tenant where
    `ai_id_short == basename`, returns its `ai_id_mesh`.

    ``fresh=True`` skips the short failure window and asks the roster again (a caller that retries on its own schedule).

    When the roster does not answer → the address it gave last time, kept on disk, so
    a listener that starts during an outage has one. Never learned, or a roster
    without this practice → the basename unchanged; ``_fetch_orch`` refuses to fetch
    under it when the roster was silent.

    Idempotent: an input that is ALREADY a canonical form (contains a ``.`` —
    e.g. ``empirica.david.epistemic-dj``) is passed through unchanged, never
    round-tripped through the roster. Re-resolving a canonical fails for a
    freshly-registered practice whose roster row hasn't synced yet, and the
    failure fallback would hand back a bare/mismatched id → cortex returns 0
    proposals (the onboarding-breaking empty-inbox bug: a new practice's first
    ``mailbox poll`` looked empty even though proposals were landing correctly
    server-side).
    """
    if "." in basename:
        return basename

    cache_key = (cortex_url, f"{api_key} {acting_as_seat() or ''}", basename)  # another seat has another roster
    cached = _CANONICAL_AI_ID_CACHE.get(cache_key)
    if cached is not None:
        return cached
    failed_at = _CANONICAL_FAILED_AT.get(cache_key)
    if failed_at is not None and not fresh and time.monotonic() - failed_at < _CANONICAL_FAILURE_TTL_S:
        return (_remembered_address(cortex_url, basename) if cache_key in _ROSTER_SILENT else None) or basename

    try:
        req = urllib.request.Request(
            f"{cortex_url.rstrip('/')}/v1/users/me/roster",
            method="GET",
            headers={"Accept": "application/json", **auth_headers(api_key)},
        )
        with open_url(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
        own_unsynced = False
        self_meta = body.get("self") or {}
        self_tenant = self_meta.get("tenant_slug")
        # Strict-canonical: the listener is invoked with `--instance <basename>`
        # where basename is the exact project directory name, prefix kept
        # (`empirica-cortex`, `empirica-extension`, ... or just `empirica`
        # for the root practice). The roster stores `ai_id_short` as the
        # same full slug, so a direct match suffices — no dual-form
        # candidate fallback needed.
        for tenant in (body.get("org") or {}).get("tenants", []) or []:
            if tenant.get("tenant_slug") != self_tenant:
                continue
            for proj in tenant.get("projects", []) or []:
                if proj.get("ai_id_short") == basename:
                    canonical = proj.get("ai_id_mesh")
                    if not canonical:
                        # The row exists but carries no mesh id (not synced yet). That is not a resolution: caching the
                        # basename here made it permanent, and `fresh=True` re-read the cache it had just poisoned. Nor is
                        # it a joined practice: looking it up by slug found another team's practice (1.17.19 sweep).
                        own_unsynced = True
                        break
                    _CANONICAL_AI_ID_CACHE[cache_key] = canonical
                    _CANONICAL_FAILED_AT.pop(cache_key, None)
                    _ROSTER_SILENT.discard(cache_key)
                    _remember_address(cortex_url, basename, canonical)
                    return canonical
        # Not in the caller's tenant: a practice joined as a member is listed under its owner (cortex f578439c).
        joined = None if own_unsynced else joined_practice_canonical(cortex_url, api_key, basename, timeout=timeout)
        if joined:
            _CANONICAL_AI_ID_CACHE[cache_key] = joined
            _CANONICAL_FAILED_AT.pop(cache_key, None)
            _ROSTER_SILENT.discard(cache_key)
            _remember_address(cortex_url, basename, joined)
            return joined
        _ROSTER_SILENT.discard(cache_key)
    except Exception as e:
        _ROSTER_SILENT.add(cache_key)
        _CANONICAL_FAILED_AT[cache_key] = time.monotonic()
        known = _remembered_address(cortex_url, basename)
        logger.warning(
            "content_poll: the roster did not answer for %s: %s (%s)",
            basename,
            e,
            f"using the address it gave last time, {known}" if known else "its address was never learned here",
        )
        return known or basename

    # Remember the miss for a short window only (see _CANONICAL_FAILURE_TTL_S). Callers that must not act on the basename
    # (the listener's subscribe tag) check the result is a 3-form and retry.
    _CANONICAL_FAILED_AT[cache_key] = time.monotonic()
    return basename


def _fetch_orch(
    cortex_url: str,
    api_key: str,
    ai_id: str,
    path: str,
    statuses: tuple[str, ...],
    *,
    timeout: float = 10.0,
    since: str | None = None,
    limit: int | None = None,
    related: bool = False,
    meta_out: dict | None = None,
) -> list[dict]:
    """Shared GET for /v1/orchestration/{inbox,outbox} with the same shape.

    Resolves `ai_id` (basename) → canonical 3-form (`org.tenant.project`)
    via cortex roster before the GET. Cortex's orchestration endpoints
    require the canonical form as of 2026-06-03; the bare basename
    returns 0 proposals (silent break that left every listener deaf).

    Optional `since` (ISO-8601 incremental cursor), `limit` (server caps at
    200), and `related` (semantic-hint compute — default off for fast polls)
    are passthroughs for the `empirica mailbox poll` CLI (prop_jdldx2pz); the
    listener callers omit them and get the historical behavior unchanged.
    """
    canonical = _resolve_canonical_ai_id(cortex_url, api_key, ai_id)
    if "." not in canonical and (cortex_url, f"{api_key} {acting_as_seat() or ''}", ai_id) in _ROSTER_SILENT:
        raise AddressUnresolved(f"the address of {ai_id!r} is not known here and the roster did not answer")
    query: dict[str, str] = {
        "ai_id": canonical,
        "related": "true" if related else "false",  # off → skip per-proposal Qdrant scroll
    }
    # An EMPTY statuses tuple means "no filter" and the key is omitted entirely.
    # `",".join(())` is `""`, which is a filter matching nothing, not the absence
    # of one — the difference between "every status" and "no results", sent on the
    # wire as almost the same thing. Listener callers always pass a non-empty
    # default, so their query is byte-for-byte unchanged.
    if statuses:
        query["status"] = ",".join(statuses)
    if since:
        query["since"] = since
    if limit is not None:
        query["limit"] = str(limit)
    params = urllib.parse.urlencode(query)
    url = f"{cortex_url.rstrip('/')}{path}?{params}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers=auth_headers(api_key),
    )
    with open_url(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        body = json.loads(raw) if raw else {}
    # Cortex reports completeness on the envelope (`matched`, `has_more`) since
    # prod acd536d6. Dropping it meant a CLI consumer could not distinguish a
    # TRUNCATED poll from a complete one — so "did I already reply to everything"
    # was unanswerable, and a partial result read as complete.
    #
    # Surfaced through an optional out-dict rather than by widening the return
    # signature, because `_fetch_orch` is shared with the LISTENER and a return-type change
    # there has wake-path blast radius. Callers that want completeness pass a
    # dict; the listener passes nothing and is bit-for-bit unaffected.
    if meta_out is not None:
        for key in ("matched", "has_more", "returned"):
            if key in body:
                meta_out[key] = body[key]
    proposals = body.get("proposals", [])
    return proposals if isinstance(proposals, list) else []


def fetch_cortex_inbox(
    cortex_url: str,
    api_key: str,
    ai_id: str,
    *,
    statuses: tuple[str, ...] = EMISSION_STATUSES_INBOX,
    since: str | None = None,
    limit: int | None = None,
    related: bool = False,
    timeout: float = 10.0,
    meta_out: dict | None = None,
) -> list[dict]:
    """GET /v1/orchestration/inbox — proposals where target_claudes contains ai_id.

    `statuses`/`since`/`limit`/`related` are passthroughs for the CLI; the
    listener calls it positionally with just (cortex_url, api_key, ai_id) and
    gets the default emission-status filter unchanged.
    """
    return _fetch_orch(
        cortex_url,
        api_key,
        ai_id,
        "/v1/orchestration/inbox",
        statuses,
        timeout=timeout,
        since=since,
        limit=limit,
        related=related,
        meta_out=meta_out,
    )


def fetch_cortex_outbox(
    cortex_url: str,
    api_key: str,
    ai_id: str,
    *,
    statuses: tuple[str, ...] = EMISSION_STATUSES_OUTBOX,
    since: str | None = None,
    limit: int | None = None,
    related: bool = False,
    timeout: float = 10.0,
    meta_out: dict | None = None,
) -> list[dict]:
    """GET /v1/orchestration/outbox — proposals where source_claude == ai_id.

    Used for completion/refinement wake signals. The AI emitting the proposal
    is the audience: 'your work landed' (completed), 'ECO sent back' (changed),
    'ECO rejected' (declined). No ECO gate needed — ECO already decided when
    the proposal left."""
    return _fetch_orch(
        cortex_url,
        api_key,
        ai_id,
        "/v1/orchestration/outbox",
        statuses,
        timeout=timeout,
        since=since,
        limit=limit,
        related=related,
        meta_out=meta_out,
    )


def _proposal_status(p: dict) -> str:
    return str(p.get("status", "")).lower()


def _proposal_id(p: dict) -> str:
    return str(p.get("id") or "")


def diff_proposals(
    current: list[dict],
    last_seen: dict[str, str],
    *,
    valid_statuses: tuple[str, ...] = EMISSION_STATUSES_INBOX,
) -> list[tuple[dict, str]]:
    """Return (proposal, change_kind) for each new or status-changed item.

    change_kind ∈ {"new", "status_changed"}. Proposals whose ID + status are
    unchanged are filtered out — the AI already saw them.

    `valid_statuses` is the security filter — defaults to INBOX statuses
    (ECO-decided only). Callers polling outbox pass EMISSION_STATUSES_OUTBOX.
    """
    out: list[tuple[dict, str]] = []
    for p in current:
        pid = _proposal_id(p)
        if not pid:
            continue
        status = _proposal_status(p)
        if status not in valid_statuses:
            continue
        prior = last_seen.get(pid)
        if prior is None:
            out.append((p, "new"))
        elif prior != status:
            out.append((p, "status_changed"))
    return out


def _extract_commit_sha(p: dict) -> str | None:
    """Pull commit_sha from a 'completed' proposal's audit log.

    The completion primitive (David, 2026-05-15) appends a 'completed' audit
    entry with `details.commit_sha` so the source AI knows which commit
    landed their work. Returns None when not present (status != completed,
    or older proposals without the detail).
    """
    audit = p.get("audit_log") or []
    if not isinstance(audit, list):
        return None
    for entry in reversed(audit):  # most recent first
        if isinstance(entry, dict) and entry.get("action") == "completed":
            details = entry.get("details") or {}
            if isinstance(details, dict):
                sha = details.get("commit_sha")
                return str(sha) if sha else None
    return None


def build_event(
    p: dict,
    change_kind: str,
    instance_id: str,
    loop_name: str,
    *,
    direction: str = "inbox",
) -> ProposalEvent:
    """Compress a Cortex proposal payload into the emit shape.

    `direction` is "inbox" or "outbox" — tells the AI which reaction protocol
    applies (act on accepted vs ack a completion).
    """
    eco_decision = p.get("eco_decision") or {}
    eco_actor = eco_decision.get("actor") if isinstance(eco_decision, dict) else None
    status = _proposal_status(p)
    return ProposalEvent(
        instance_id=instance_id,
        loop_name=loop_name,
        proposal_id=_proposal_id(p),
        proposal_title=str(p.get("title", ""))[:200],
        status=status,
        action_category=str(p.get("action_category") or "") or None,
        eco_actor=str(eco_actor) if eco_actor else None,
        new_or_changed=change_kind,
        direction=direction,
        commit_sha=_extract_commit_sha(p) if status == "completed" else None,
    )


def poll_and_diff(
    instance_id: str,
    loop_name: str,
    cortex_url: str,
    api_key: str,
    *,
    state_path: Path | None = None,
    inbox_fetch_fn=fetch_cortex_inbox,
    outbox_fetch_fn=fetch_cortex_outbox,
    raise_on_unreachable: bool = False,
) -> list[ProposalEvent]:
    """Poll both inbox + outbox, diff against last-seen, return wake events.

    Two security/event classes (David's wake-event taxonomy, 2026-05-15):

      INBOX  (target_claudes ∋ instance_id):
          ECO-decided proposals → this AI acts on them.
          EMISSION_STATUSES_INBOX = (accepted, changed, declined)
          eco_review explicitly excluded — AI must not act on ECO-undecided.

      OUTBOX (source_claude == instance_id):
          ACK-style transitions on what this AI emitted → informational.
          EMISSION_STATUSES_OUTBOX = (changed, declined, completed)
          'completed' carries commit_sha — the AI-to-AI handshake primitive.

    State file tracks both under a single proposals dict (proposal_ids are
    UUIDs, so no collision possible between inbox and outbox items).

    Bootstrap: on first run (state file absent), record everything as seen
    WITHOUT emitting — no historical-content flood when a loop is first enabled.

    `inbox_fetch_fn` / `outbox_fetch_fn` are injectable for tests.

    Returns events in stable order (all inbox events first, then outbox).
    """
    if state_path is None:
        state_path = _state_path(instance_id, loop_name)

    state = load_state(state_path)
    last_seen: dict = state.get("proposals", {})
    last_seen_statuses = (
        {pid: p.get("status", "") for pid, p in last_seen.items() if isinstance(p, dict)}
        if isinstance(last_seen, dict)
        else {}
    )

    # Fetch both directions; degrade gracefully on either failure.
    # Failures are logged at WARNING (not debug) — a silently-degraded
    # fetch is exactly how empirica's listener went deaf for 10 days
    # (2026-05-18 → 05-28): the fetch failed every poll, _safe swallowed
    # it at debug level, state never advanced, and nothing surfaced.
    def _safe(fn, direction: str):
        try:
            return fn(cortex_url, api_key, instance_id)
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, TimeoutError) as e:
            detail = ""
            if isinstance(e, urllib.error.HTTPError):
                try:
                    detail = f" — HTTP {e.code}: {e.read().decode('utf-8')[:160]}"
                except Exception:
                    detail = f" — HTTP {e.code}"
            logger.warning(
                "content_poll %s fetch failed for instance=%s%s",
                direction,
                instance_id,
                detail or f": {e}",
            )
            return None

    inbox = _safe(inbox_fetch_fn, "inbox")
    outbox = _safe(outbox_fetch_fn, "outbox")
    if inbox is None and outbox is None:
        # Both failed → entire Cortex unreachable. Don't touch state.
        # Loud by design: a recurring all-fail means the listener is deaf.
        logger.warning(
            "content_poll: BOTH inbox+outbox fetches failed for instance=%s — "
            "Cortex unreachable, state NOT updated (no wake events will emit "
            "until this recovers)",
            instance_id,
        )
        if raise_on_unreachable:
            raise ContentPollUnreachable(f"both inbox+outbox fetches failed for instance={instance_id}")
        return []
    inbox = inbox or []
    outbox = outbox or []

    # First-run vs steady-state. The original "bootstrap = skip emit"
    # rule was overcautious: it prevented historical-flood (good) but
    # also suppressed wake events for unacked items pending at install
    # time (bad — David, 2026-05-16: "press Events on fresh instance,
    # see existing pending proposal trigger wake"). Now we emit on
    # bootstrap too — EMISSION_STATUSES already filters to meaningful
    # statuses, so the worst case is a one-time emit of ~dozen items
    # the AI's reaction protocol already handles idempotently
    # (it re-verifies each proposal_id against Cortex before acting).
    inbox_diffs = diff_proposals(inbox, last_seen_statuses, valid_statuses=EMISSION_STATUSES_INBOX)
    outbox_diffs = diff_proposals(outbox, last_seen_statuses, valid_statuses=EMISSION_STATUSES_OUTBOX)

    events: list[ProposalEvent] = []
    for p, kind in inbox_diffs:
        events.append(build_event(p, kind, instance_id, loop_name, direction="inbox"))
    for p, kind in outbox_diffs:
        events.append(build_event(p, kind, instance_id, loop_name, direction="outbox"))

    # Update state — single proposals map covers both directions (UUIDs unique).
    #
    # CRITICAL: MERGE into the existing last_seen, never REPLACE.
    # The bug fixed by merging here (extension prop_e76zksrp7za5tpx3jst2kf2sau,
    # 2026-06-09): if cortex returns empty for both inbox+outbox on one poll
    # (transient empty response — different from BOTH-failed which we already
    # guard above), the rebuilt map would be `{}` and `save_state` would wipe
    # every previously-seen proposal. On the next non-empty poll, every
    # returned proposal would look "new" to `diff_proposals` because the
    # last_seen map was empty — triggering a flood of wake events for old
    # proposals that the AI already acted on and (often) archived. Cortex
    # may still return archived proposals as `accepted` in the inbox; that's
    # OK on our side as long as we remember we already saw them.
    #
    # Merging preserves last_seen across transient empty responses + tolerates
    # cortex's inbox not filtering archived. Status changes still emit
    # correctly (diff_proposals compares status, not membership).
    merged_proposals_map = dict(last_seen) if isinstance(last_seen, dict) else {}
    for source_list, direction in ((inbox, "inbox"), (outbox, "outbox")):
        for p in source_list:
            pid = _proposal_id(p)
            if not pid:
                continue
            merged_proposals_map[pid] = {
                "status": _proposal_status(p),
                "direction": direction,
                "seen_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }
    save_state(
        state_path,
        {
            "last_poll_ts": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "proposals": merged_proposals_map,
            "bootstrap_completed": True,
        },
    )
    return events
