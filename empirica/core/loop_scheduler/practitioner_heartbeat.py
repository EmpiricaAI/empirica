"""Practitioner-presence heartbeat emitter — pushes local presence to cortex.

Companion to the listener ``HeartbeatEmitter`` (which posts ai_id/machine-level
liveness to ``/v1/listeners/heartbeat``). This emitter posts the richer
PER-PRACTITIONER presence — one row per live ``claude_session`` — to cortex's
``POST /v1/practitioners/heartbeat`` so the mesh sees per-session liveness plus
gate state (status, pending_question, active_transaction_id).

Source of truth is the LOCAL presence store (``empirica.core.practitioner_presence``
— file-per-practitioner keyed on the durable ``claude_session_id``). The session
hooks write/clear those files (B2b); this emitter forwards the non-stale ones to
cortex on a cadence so cortex's TTL reflects the live practitioners. A session
that ends clears its file → the emitter stops forwarding → cortex's staleness
window marks it offline.

cortex contract (``transport_handlers_practitioners.py``)::

    POST /v1/practitioners/heartbeat
    auth: Bearer api_key — the key's tenant.user_id is the authoritative writer.
    body: {machine, session_id  [both required, non-empty],
           status, location, active_transaction_id, practitioner_id,
           pending_question, blocked_at, blocked_reason}

``ai_id`` is OMITTED deliberately. It's an optional cross-check that cortex
resolves strict-canonically (``<org>.<tenant>.<project>``); a bare basename
returns None → the handler 403s. The field is never stored in the presence row
anyway (it's keyed user_id × machine × session_id), and the api_key already
identifies the writing user — so omitting it is both correct and robust.

mesh_mode-driven cadence (cortex's "30s/60s/120s by
``practitioner_registrations.mesh_mode``") is a cortex-side registration field,
not locally readable — so this emitter uses a fixed default interval (60s, ~3×
margin under cortex's ~180s staleness window). Coupling the cadence to the live
loop band is a follow-on.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from empirica.core.loop_scheduler.http_shared import open_url

logger = logging.getLogger(__name__)

_HEARTBEAT_ENDPOINT_PATH = "/v1/practitioners/heartbeat"
_DEFAULT_INTERVAL_SEC = 60.0
# Above cortex's ~5 s restart queue (it holds its socket under systemd and QUEUES connections during a restart or deploy), and below
# the interval so a hung post cannot run into the next beat. A missed beat is harmless: cortex's TTL is about two minutes.
_DEFAULT_TIMEOUT_SEC = 12.0


def _default_post(url: str, body: bytes, headers: dict, timeout: float) -> int:
    """HTTP POST returning status code (or -1 on network error). Defensive — never raises."""
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with open_url(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        from empirica.core.auth.credential_health import note_http_error

        note_http_error(
            headers.get("Authorization"), e
        )  # a terminal 401 is remembered, so the next beat does not re-present the key
        return e.code
    except Exception:
        return -1


def _say_why_skipped(component: str) -> None:
    """Name the reason a beat was skipped, once per change (a suppressed credential is not an unconfigured one; sweep D2)."""
    try:
        from empirica.core.auth.credential_health import say_suppressed
        from empirica.core.mesh_endpoint import mesh_bearer

        say_suppressed(component, mesh_bearer().get("reason"))
    except Exception as e:  # naming the reason must never break a beat
        logger.debug(f"{component}: could not read the credential reason: {e}")


def _say_usable(component: str) -> None:
    """Credentials are present: clear the remembered suppression reason, with no network call, so a recovery is logged
    and a later death with the same reason is logged again (goal 4c935e3b, sweep C1)."""
    try:
        from empirica.core.auth.credential_health import say_suppressed

        say_suppressed(component, None)
    except Exception as exc:  # bookkeeping only: never fail a beat over it
        logger.debug(f"say_suppressed reset failed: {exc}")


def _default_resolve_creds() -> tuple[str | None, str | None]:
    """Resolve Cortex URL + api_key from credentials_loader. Defensive — returns (None, None) on any failure."""
    try:
        # OAuth (empirica auth login) — the
        # resolver never returns a stale token and never raises past here.
        from empirica.core.mesh_endpoint import mesh_bearer

        creds = mesh_bearer()
        return creds.get("url"), creds.get("bearer")
    except Exception:
        return None, None


def _default_get(url: str, api_key: str, timeout: float) -> dict[str, Any]:
    """HTTP GET → parsed JSON dict. Raises on error (callers wrap defensively)."""
    req = urllib.request.Request(url, method="GET", headers={"Authorization": f"Bearer {api_key}"})
    with open_url(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# Cached slug → canonical-3-form maps, one per credential: ``(cortex url, bearer fingerprint)``. The canonical id is stable
# for the process lifetime (it only changes on an org/tenant/project rename, which needs a restart anyway), but WHICH map
# answers depends on the team: /v1/users/me/projects lists the projects of the bearer's team. One process-wide map, filled
# by whichever team beat first, sent every other team's practices without ai_id (goal 5f3adb52). A rotated OAuth token is a
# new key, so it costs one refetch; the cache is capped so rotations cannot grow it without bound. Only a NON-empty fetch is
# cached, so a transient failure retries on the next heartbeat.
_CANONICAL_MAP: dict[tuple[str, str], dict[str, str]] = {}
_CANONICAL_MAP_MAX = 16


def _reset_canonical_cache() -> None:  # pyright: ignore[reportUnusedFunction]
    """Test seam — clear the cached canonical maps (referenced from tests only)."""
    _CANONICAL_MAP.clear()


def _credential_key(url: str, bearer: str) -> tuple[str, str]:
    """The cache key for one credential: the url and a fingerprint of the bearer (the token itself is never held twice)."""
    import hashlib

    return url.rstrip("/"), hashlib.sha256(bearer.encode("utf-8")).hexdigest()[:16]


def _fetch_canonical_map(
    resolve_creds_fn: Callable[[], tuple],
    get_fn: Callable[[str, str, float], dict],
    timeout: float,
) -> dict[str, str]:
    """slug → ai_id_canonical from cortex's GET /v1/users/me/projects.

    cortex composes ai_id_canonical server-side (the strict-canonical 3-form), so
    the emitter never assembles the string itself. Defensive — {} on any failure.
    """
    url, api_key = resolve_creds_fn()
    if not url or not api_key:
        return {}
    try:
        body = get_fn(f"{url.rstrip('/')}/v1/users/me/projects", api_key, timeout)
        out: dict[str, str] = {}
        for proj in body.get("projects") or []:
            slug, canonical = proj.get("slug"), proj.get("ai_id_canonical")
            if slug and canonical:
                out[slug] = canonical
        return out
    except Exception:
        return {}


def resolve_canonical_ai_id(
    practice_basename: str | None,
    *,
    resolve_creds_fn: Callable[[], tuple] = _default_resolve_creds,
    get_fn: Callable[[str, str, float], dict] = _default_get,
    timeout: float = _DEFAULT_TIMEOUT_SEC,
) -> str | None:
    """Resolve a practice basename (e.g. 'empirica') → its canonical 3-form.

    ai_id is the PRACTICE ANCHOR cortex stores as practice_id; a bare basename
    fails cortex's strict-canonical resolver, so the emitter must send the
    canonical 3-form. Returns None when unresolvable → the emitter omits ai_id
    (graceful NULL practice_id, the back-compat path). The map is the one of the credential in use (each team's own).
    """
    if not practice_basename:
        return None
    url, bearer = resolve_creds_fn()
    if not url or not bearer:
        return None
    key = _credential_key(url, bearer)
    cached = _CANONICAL_MAP.get(key)
    if cached is not None:
        return cached.get(practice_basename)
    # Fetch with the SAME credential the key names (not a second resolve, which could pick another team).
    fetched = _fetch_canonical_map(lambda: (url, bearer), get_fn, timeout)
    if fetched:  # cache only a successful (non-empty) fetch
        while len(_CANONICAL_MAP) >= _CANONICAL_MAP_MAX:
            _CANONICAL_MAP.pop(next(iter(_CANONICAL_MAP)))
        _CANONICAL_MAP[key] = fetched
    return fetched.get(practice_basename)


def _practitioner_body(
    record: dict[str, Any],
    *,
    machine: str,
    canonical_ai_id: str | None = None,
    emitter_id: str | None = None,
) -> dict[str, Any] | None:
    """Map a local presence record → cortex heartbeat body. None if unmappable.

    ``machine`` and ``session_id`` are cortex-required and non-empty; a record
    without a ``claude_session_id`` cannot be emitted and returns None.
    ``ai_id`` is the canonical 3-form (the practice anchor cortex resolves to
    practice_id) — included only when resolvable; omitted otherwise (cortex then
    leaves practice_id NULL, the back-compat path).
    """
    session_id = (record.get("claude_session_id") or "").strip()
    if not session_id or not machine:
        return None
    status = record.get("status") or "active"
    body: dict[str, Any] = {
        "machine": machine,
        "session_id": session_id,
        "status": status,
        "location": record.get("location") or "",
        "active_transaction_id": record.get("active_transaction_id"),
        "practitioner_id": record.get("practitioner_id"),
        "pending_question": record.get("pending_question"),
    }
    if canonical_ai_id:
        body["ai_id"] = canonical_ai_id
    # Forwarded UNCHANGED from the record. This daemon is not the session and
    # usually runs a newer build, so anything it measured here would describe
    # itself; the only honest thing it can do with the session's build is carry
    # it. Absent on records written before this shipped, and omitted rather than
    # sent as null so cortex can tell "not reported" from "reported empty".
    build = record.get("build")
    if isinstance(build, dict) and build:
        body["build"] = build

    # The EMITTER's own build, labelled as its own and never as the session's.
    #
    # Without it, three different states arrive identically — a seat whose
    # session predates the feature, a seat whose CLI is too old so the hook
    # retried without `--record-build`, and a seat with genuinely nothing to
    # report — because core chose to OMIT `build` rather than send null and the
    # retry then produces the same absence (cortex, prop_es62dir4t5gsvkex5ppv43caem).
    #
    # The mark cannot come from a skewed box's own tooling: one install serves
    # both the CLI and this daemon, so a CLI old enough to reject the flag ships
    # a daemon old enough to send nothing new. What CAN discriminate is this
    # field's own presence — an emitter that omits it is pre-1.14.1, an emitter
    # that sends it while `build` is absent is a current emitter whose session
    # had nothing to forward.
    #
    # This is NOT the withdrawn executors patch. That one read the build in the
    # emitter and called it the session's; this one is named for what it
    # measures and sits beside the session's rather than standing in for it.
    try:
        from empirica.core.build_facts import in_process_build

        body["emitter_build"] = in_process_build()
    except Exception as exc:  # never fail a heartbeat over a diagnostic
        logger.debug(f"emitter build unavailable: {exc}")
    if emitter_id:
        # WHO sent this row, as distinct from WHOSE it is.
        #
        # Without it the receiver can only key on session_id, and N listeners
        # posting one session every 60s is indistinguishable from one emitter
        # posting every 60/N. That ambiguity cost a real diagnosis: cortex read an
        # arrival interval of 8.3s as an emission interval and reported an
        # interval defect that did not exist (60/7.3 = 8.2). Additive and
        # optional — an unknown field is ignored by the handler.
        body["emitter_id"] = emitter_id
    # When blocked, surface the reason in cortex's blocked_reason column too.
    if status == "blocked" and record.get("pending_question"):
        body["blocked_reason"] = record["pending_question"]
    return body


def emit_practitioner_heartbeat(
    record: dict[str, Any],
    *,
    machine: str | None = None,
    emitter_id: str | None = None,
    post_fn: Callable[[str, bytes, dict, float], int] = _default_post,
    resolve_creds_fn: Callable[[], tuple] = _default_resolve_creds,
    get_fn: Callable[[str, str, float], dict] = _default_get,
    timeout: float = _DEFAULT_TIMEOUT_SEC,
) -> int:
    """Emit one local presence record to cortex's practitioners/heartbeat.

    Resolves the practice basename → canonical 3-form (so cortex populates
    practice_id) and sends it as ``ai_id``; omits ai_id when unresolvable.

    Returns the HTTP status code: 200 on success, 4xx/5xx on cortex error, -1 on
    network failure, 0 when skipped (cortex creds unconfigured, or the record is
    unmappable — e.g. no claude_session_id).
    """
    url, api_key = resolve_creds_fn()
    if not url or not api_key:
        _say_why_skipped("practitioner_heartbeat")
        return 0  # SKIP — cortex not configured
    _say_usable("practitioner_heartbeat")
    canonical = resolve_canonical_ai_id(
        record.get("practice_ai_id"), resolve_creds_fn=resolve_creds_fn, get_fn=get_fn, timeout=timeout
    )
    body = _practitioner_body(
        record,
        machine=machine or socket.gethostname() or "unknown-host",
        canonical_ai_id=canonical,
        emitter_id=emitter_id,
    )
    if body is None:
        return 0  # SKIP — unmappable record
    endpoint = f"{url.rstrip('/')}{_HEARTBEAT_ENDPOINT_PATH}"
    payload = json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    return post_fn(endpoint, payload, headers, timeout)


class PractitionerHeartbeatEmitter:
    """Background emitter: forwards local practitioner presence → cortex.

    On each tick, reads the LOCAL non-stale presence records (the
    file-per-practitioner store) and posts each to cortex's
    ``/v1/practitioners/heartbeat``. Runs in a daemon thread; never crashes the
    listener on failure (logs warnings + continues), mirroring the listener
    ``HeartbeatEmitter`` lifecycle.

    Lifecycle::

        emitter = PractitionerHeartbeatEmitter()
        emitter.start()           # spawn the daemon thread
        ...                       # listener body runs
        emitter.stop(timeout=2)   # signal + join

    Test injection (all optional, kwargs only):
        _post_fn: replaces HTTP POST — pass a Mock that records calls.
        _resolve_creds_fn: replaces credentials resolution — return (url, key).
        _list_fn: replaces the local-presence read — return a list of records.
        _refresh_fn: replaces the liveness re-stamp — pass a no-op in tests so
            emit_once never touches the real ~/.empirica presence files.
    """

    def __init__(
        self,
        *,
        ai_id: str | None = None,
        machine: str | None = None,
        interval_sec: float = _DEFAULT_INTERVAL_SEC,
        timeout_sec: float = _DEFAULT_TIMEOUT_SEC,
        _post_fn: Callable[[str, bytes, dict, float], int] = _default_post,
        _resolve_creds_fn: Callable[[], tuple] = _default_resolve_creds,
        _get_fn: Callable[[str, str, float], dict] = _default_get,
        _list_fn: Callable[[], list] | None = None,
        _refresh_fn: Callable[[], dict] | None = None,
        _grounding_fn: Callable[[str], dict] | None = None,
        _agreements_fn: Callable[[], object] | None = None,
    ):
        # Which practice's presence records this emitter forwards.
        #
        # The presence store is BOX-GLOBAL (`~/.empirica/practitioner_presence_*.json`),
        # so an unfiltered read returns every practice's live sessions. With one
        # listener per practice and no filter, each listener posted EVERY
        # practitioner on the machine — making the rate `listeners x sessions`
        # rather than `sessions`, and every post but one a duplicate upsert of a row
        # another listener had just written (cortex keys on
        # user_id x machine x session_id).
        #
        # Measured 2026-08-05 by mesh-support: 12,272 req/hr against an expected 540
        # from a 60s interval — a 22.7x gap read as "the interval is not honoured".
        # It was honoured, nine times over.
        #
        # None means "forward every practice on this box", which is the old
        # behaviour and is now an explicit opt-in for box-level aggregation rather
        # than the accidental default.
        self.ai_id = (ai_id or "").strip() or None
        # Stable per-process id for the RECEIVER's arithmetic: `<ai_id>:<pid>`.
        # One listener process is one emitter, so pid is the right grain.
        self.emitter_id = f"{self.ai_id or 'unscoped'}:{os.getpid()}"
        self.machine = machine or socket.gethostname() or "unknown-host"
        self.interval_sec = interval_sec
        self.timeout_sec = timeout_sec
        self._post_fn = _post_fn
        self._resolve_creds_fn = _resolve_creds_fn
        self._get_fn = _get_fn
        self._list_fn = _list_fn or self._default_list
        self._refresh_fn = _refresh_fn or self._default_refresh
        self._grounding_fn = _grounding_fn if _grounding_fn is not None else self._default_grounding
        self._agreements_fn = _agreements_fn if _agreements_fn is not None else self._default_agreements
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _default_list(self) -> list[dict]:
        """Read this practice's non-stale presence records.

        ``list_presence`` has taken a ``practice_ai_id`` scope since it was
        written — the resolver docstring calls it "practice → its active
        practitioner(s)". This emitter simply never passed it, so every listener
        read the whole box-global store and forwarded every practitioner on the
        machine. The capability was there; the caller was the defect.
        """
        from empirica.core.practitioner_presence import list_presence

        return list_presence(self.ai_id, include_stale=False)

    @staticmethod
    def _default_agreements() -> bool:
        from empirica.core.mesh_sharing import sync_agreements_if_due

        return sync_agreements_if_due()

    @staticmethod
    def _default_grounding(ai_id: str) -> dict:
        """Push this practice's grounding card when it has closed a transaction since the last push (goal 098d7472).

        Riding the heartbeat keeps it off the hot path: PREFLIGHT and POSTFLIGHT never wait on Cortex. A cycle with
        nothing new costs one store read (push_card checks locally before any network)."""
        from empirica.core.grounding_card import practice_root_for, push_card

        root = practice_root_for(ai_id)
        if root is None:
            return {"pushed": False, "reason": f"no registered folder for {ai_id}"}
        return push_card(root)

    @staticmethod
    def _default_refresh() -> dict:
        """Re-stamp alive-PID presence so blocked/idle-but-alive sessions stay
        non-stale (the daemon liveness keep-alive). See refresh_live_presence."""
        from empirica.core.practitioner_presence import refresh_live_presence

        return refresh_live_presence()

    def start(self) -> None:
        """Start the emitter thread. Idempotent — no-op if already running."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="practitioner-heartbeat",
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal stop + join. Idempotent."""
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
        self._thread = None

    def emit_once(self) -> dict[str, int]:
        """Emit every local non-stale practitioner once.

        Returns ``{claude_session_id: status_code}`` per emitted practitioner.
        Never raises. A per-record exception records -1 and continues with the next session; a post that gets no answer (-1) stops the cycle.
        """
        results: dict[str, int] = {}
        # Liveness keep-alive FIRST: re-stamp alive-PID sessions so a session
        # that's alive but quiet (blocked on a user question, idling) is fresh
        # when we list/forward below — otherwise it would have gone stale and
        # been dropped, going dark on the mesh despite being alive.
        try:
            self._refresh_fn()
        except Exception as e:
            logger.warning("practitioner-heartbeat: refresh failed: %s: %s", type(e).__name__, e)
        try:
            records = self._list_fn()
        except Exception as e:
            logger.warning("practitioner-heartbeat: list failed: %s: %s", type(e).__name__, e)
            return results
        for rec in records:
            sid = rec.get("claude_session_id") or "?"
            try:
                from empirica.core.mesh_endpoint import acting_for

                # Each session beats with its own practice's team, when several are signed in here.
                with acting_for(rec.get("practice_ai_id") or None):
                    results[sid] = emit_practitioner_heartbeat(
                        rec,
                        machine=self.machine,
                        emitter_id=self.emitter_id,
                        post_fn=self._post_fn,
                        resolve_creds_fn=self._resolve_creds_fn,
                        get_fn=self._get_fn,
                        timeout=self.timeout_sec,
                    )
            except Exception as e:
                # One bad record is not an outage: record it and carry on with the next session, every interval.
                logger.warning("practitioner-heartbeat: emit failed for %s: %s", sid, e)
                results[sid] = -1
                continue
            if results[sid] == -1:
                # The post itself got no answer at all (timeout or refused). One per session would hold the cycle for N x timeout
                # against a cortex that is down or restarting; stop here and retry on the next interval, which is also the
                # backoff. An HTTP status is an answer and does not stop the cycle.
                logger.warning(
                    "practitioner-heartbeat: no answer from cortex; stopping this cycle after %d of %d",
                    len(results),
                    len(records),
                )
                break
        if self.ai_id:  # one listener per practice: push that practice's card; never fails the heartbeat
            try:
                from empirica.core.mesh_endpoint import acting_for

                with acting_for(self.ai_id):
                    outcome = self._grounding_fn(self.ai_id)
                if outcome and outcome.get("reason") and not outcome.get("unchanged"):
                    logger.info("grounding push for %s: %s", self.ai_id, outcome["reason"])
            except Exception as e:
                logger.warning("grounding push for %s failed: %s: %s", self.ai_id, type(e).__name__, e)
        try:  # the mesh-agreement mirror (moved off project-bootstrap in 1.20): box-wide, at most every 15 minutes
            self._agreements_fn()
        except Exception as e:
            logger.warning("mesh-agreement sync failed: %s: %s", type(e).__name__, e)
        return results

    def _loop(self) -> None:
        """Background loop. wait-on-event so stop() interrupts immediately."""
        while not self._stop_event.is_set():
            try:
                self.emit_once()
            except Exception as e:
                logger.warning("practitioner-heartbeat: tick failed: %s: %s", type(e).__name__, e)
            # Interruptible sleep — stop() sets the event and wait returns immediately.
            self._stop_event.wait(self.interval_sec)
