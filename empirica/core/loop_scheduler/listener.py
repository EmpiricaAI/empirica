"""ntfy listener — push-primary wake mechanism for canonical loops.

Holds an authenticated HTTP stream to cortex's ntfy topic. Each message
arrival is a wake signal — the listener doesn't TRUST the message content
itself (defense in depth + ECO-gated autonomy property). Instead, on every
ntfy event arrival the listener triggers a catch-up content_poll which
fetches the authoritative ECO-decided state from Cortex via the existing
T6/T7 path and emits content events.

Why this shape:

  1. **Push-primary**: zero idle cost when nothing's happening; ~100ms
     wake latency when a real event lands. No periodic timer firing in
     the background ("nag not nudge" — David, 2026-05-15).

  2. **Reconnect-triggers-catch-up**: when the held connection drops
     (network blip, laptop sleep, server restart, ntfy bug), the
     listener reconnects and immediately runs ONE catch-up poll. Any
     events missed during the drop window are captured by the poll's
     diff-against-last-seen logic. No events leak.

  3. **ntfy as wake-pinger, not content source**: the listener treats
     ntfy messages as opaque wake signals. Authoritative content comes
     from the Cortex inbox/outbox catch-up. This means even if ntfy is
     compromised, the AI's reaction is bounded by what Cortex actually
     returns — preserving the ECO-gated authorization boundary.

Each event line written to stdout is one Monitor event in the running
Claude session (the SessionStart hook arms Monitor on this command's
stdout). Lines are JSON, matching ProposalEvent's wire shape so the
existing reaction protocol handles them uniformly.

Failure modes handled:

  - Connection drop / network blip → reconnect with exponential backoff
    (1s → 2s → 4s → 8s → max 60s). Catch-up poll on every reconnect.
  - Auth failure (401/403) → log error to stderr, sleep 5min, retry
    (creds may rotate; don't pin to a permanent failure).
  - ntfy keepalive messages → silently ignored (they're proof-of-life,
    not content).
  - SIGTERM / SIGINT → exit cleanly so systemd / Monitor lifecycle
    knows the listener stopped intentionally.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import signal
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

from empirica.core.loop_scheduler.listener_stats import ListenerStats, StatsLogger

logger = logging.getLogger(__name__)


# Backoff caps — bounded reconnect storm protection.
_RECONNECT_BASE_SEC = 1.0
_RECONNECT_MAX_SEC = 60.0
_AUTH_FAIL_BACKOFF_SEC = 300.0  # 5 min — auth issues rarely self-fix in seconds

# ntfy rate-limit (HTTP 429) backoff. Hammering ntfy with reconnects when
# already rate-limited just re-trips the limit indefinitely. Apply a long
# backoff so the limit window expires before we retry. Catch-up poll
# (which hits cortex's HTTP inbox, not ntfy) continues at its own cadence
# during this window — events still flow, just via the pull path.
_RATE_LIMIT_BACKOFF_SEC = float(
    os.environ.get("EMPIRICA_LISTENER_RATE_LIMIT_BACKOFF_SEC", "1800")  # 30 min
)
# Within the rate-limit backoff, run catch-up poll at this cadence so
# events keep flowing via the pull path.
_RATE_LIMIT_CATCHUP_INTERVAL_SEC = 300.0  # 5 min

# Curl-zombie watchdog. ntfy sends 'keepalive' frames every ~45s by default;
# any longer silence means the held TCP connection is dead. The curl
# subprocess can't tell — it's blocked in a read() syscall on a socket the
# OS hasn't reaped yet. We force-terminate it so the outer reconnect loop
# kicks in. Default threshold (120s) is well above ntfy's keepalive cadence
# but short enough that "no fires in N minutes" doesn't compound. Override
# with EMPIRICA_LISTENER_STALE_THRESHOLD_SEC.
_STALE_THRESHOLD_SEC = float(os.environ.get("EMPIRICA_LISTENER_STALE_THRESHOLD_SEC", "120"))
_WATCHDOG_CHECK_INTERVAL_SEC = 15.0


class ListenerStopped(Exception):
    """Raised on SIGTERM/SIGINT so the main loop can exit cleanly."""


class ListenerUpgraded(Exception):
    """Raised when in-process empirica version differs from the installed
    dist-info — pip upgrade landed under a running listener. Caller exits
    cleanly with code 0 so systemd Restart=always / launchd KeepAlive=true
    relaunches the service against the new code on disk."""


def _check_version_drift() -> tuple[str, str] | None:
    """Return (in_process_version, installed_version) on drift, None otherwise.

    The pure compare lives in ``empirica.core.version_drift`` (shared with the
    serve daemon). This wrapper layers the listener's self-heal policy on top.

    Opt-out via EMPIRICA_LISTENER_NO_DRIFT_EXIT: the upgrade-exit assumes a
    supervisor (systemd Restart=always / launchd KeepAlive) will relaunch
    against the new code. Under a bare/non-supervised Monitor (e.g. a native
    harness holding the stream, no relauncher) the self-exit just kills the
    listener permanently, so honor the bypass and report no drift.
    """
    if os.environ.get("EMPIRICA_LISTENER_NO_DRIFT_EXIT"):
        return None
    from empirica.core.version_drift import version_drift

    return version_drift()


def _install_signal_handlers() -> None:
    def _stop(signum, _frame):
        raise ListenerStopped(f"signal {signum}")

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)


def _build_subscribe_url(
    ntfy_url: str,
    topic: str,
    tag_filter: str | None = None,
) -> str:
    """ntfy's JSON-stream endpoint — one message per stdout line.

    When `tag_filter` is set, append `?tags=<filter>` so ntfy only delivers
    messages tagged with that value. This relies on cortex publishing with
    `X-Tags: <source_claude>,<target_claudes...>` (proposed as cortex commit
    pending 2026-05-16 — until shipped, callers should leave this None or
    set EMPIRICA_NTFY_TAG_FILTER=false to avoid filtering out every event).

    Server-side filtering shrinks per-event wake traffic from "every
    listener wakes" to "only relevant listeners wake."
    """
    safe_topic = urllib.parse.quote(topic, safe="")
    base = f"{ntfy_url.rstrip('/')}/{safe_topic}/json"
    if tag_filter:
        return f"{base}?tags={urllib.parse.quote(tag_filter, safe=',')}"
    return base


def _is_three_form(tag) -> bool:
    parts = tag.split(".") if isinstance(tag, str) else []
    return len(parts) == 3 and all(parts)


_last_tag_refusal: str | None = None
SIGNIN_EXPIRED_LINE = (
    "Cortex sign-in expired: run `empirica auth login` (the listener retries and recovers on its own after it)"
)


def last_tag_refusal() -> str | None:
    """Why the last ``resolve_tag_filter`` refused, so the health marker can carry the cause (goal 20e5ff77)."""
    return _last_tag_refusal


def is_signin_expired(reason: str | None) -> bool:
    """Whether a credential reason says the Cortex sign-in expired (cortex_oauth._no_token_reason's wording). Not any
    'expired': a TLS 'certificate has expired' needs a different fix than `auth login` (1.17.18 sweep)."""
    import re

    return bool(reason and re.search(r"\btoken expired\b", reason, re.IGNORECASE))


def _refuse(err_stream, reason: str) -> None:
    global _last_tag_refusal
    _last_tag_refusal = reason
    if is_signin_expired(reason):  # the one line a person reads first; the detail follows (prop_bgchkdc6)
        err_stream.write(f"listener: {SIGNIN_EXPIRED_LINE}\n")


def resolve_tag_filter(instance_id: str, err_stream, *, sleep=time.sleep, attempts: int = 8) -> str | None:
    """The canonical 3-form to subscribe with, or None to REFUSE. Never the bare basename.

    Extracted so it can be tested. It was inline, and the only tests anyone could
    write against it reconstructed the logic in the test — which passes whether or
    not the code is right. The seam is the point.

    **A basename subscription is an outage that looks like a quiet inbox.** Cortex
    addresses live pushes to the canonical 3-form; subscribing as the bare basename
    is accepted, matches nothing, and leaves the health file reading ok while
    catch-up polling keeps the seat looking functional. Philipp's fleet lost nine
    seats this way (prop_bxjntibm): the process restarted while DNS was down, the
    roster lookup failed, and the old fallback subscribed with the basename for the
    life of the process. So a failed lookup is retried with bounded backoff, and
    when it still fails the caller exits 2 (loud, supervisor restarts) rather than
    subscribing blind. A missing credential is configuration, not a transient
    failure, so it refuses without retrying.
    """
    global _last_tag_refusal
    _last_tag_refusal = None
    try:
        from empirica.config.credentials_loader import get_credentials_loader as _gc
        from empirica.core.loop_scheduler.content_poll import _resolve_canonical_ai_id
        from empirica.core.mesh_endpoint import mesh_bearer

        # RESOLVE a credential, do not test for one: `get_cortex_config` has no
        # OAuth path, so `url and api_key` reads an authenticated seat as bare.
        resolved = mesh_bearer(_gc(), instance=instance_id)  # its practice's team, when signed in here
        url, key = resolved.get("url"), resolved.get("bearer")
        if not (url and key):
            _refuse(err_stream, resolved.get("reason") or "no cortex credential configured")
            err_stream.write(
                f"listener: no cortex credential "
                f"({resolved.get('reason') or 'none configured'}); "
                f"refusing to subscribe as the basename {instance_id!r} — live "
                f"pushes would be silently dropped\n"
            )
            return None
    except Exception as e:
        _refuse(err_stream, f"cortex credential lookup failed ({e})")
        err_stream.write(
            f"listener: cortex credential lookup failed ({e}); "
            f"refusing to subscribe as the basename {instance_id!r} — live "
            f"pushes would be silently dropped\n"
        )
        return None

    delay = 2.0
    last_error = "the roster returned no row for this seat"
    for attempt in range(1, attempts + 1):
        try:
            tag = _resolve_canonical_ai_id(url, key, instance_id, fresh=True)
            if _is_three_form(tag):
                return tag
        except Exception as e:
            last_error = str(e)
        if attempt == attempts:
            break
        err_stream.write(
            f"listener: canonical ai_id for {instance_id!r} not resolved (attempt {attempt}/{attempts}: {last_error}); "
            f"retrying in {delay:.0f}s\n"
        )
        err_stream.flush()
        sleep(delay)
        delay = min(delay * 2, _RECONNECT_MAX_SEC)
    err_stream.write(
        f"listener: canonical ai_id for {instance_id!r} still unresolved after {attempts} attempts; "
        f"refusing to subscribe as the basename — live pushes would be silently dropped\n"
    )
    _last_tag_refusal = f"the Cortex roster did not resolve this seat ({last_error})"
    return None


def _unmet_preconditions(ntfy: dict, creds_error: str | None) -> list[str]:
    """Every precondition this listener needs and does not have, in one list.

    The two gates are INDEPENDENT — cortex credentials decide whether a per-org
    topic can be resolved, ntfy credentials decide whether the subscription can
    authenticate — and reporting them serially is what makes the failure feel like
    a moving target. An operator who clears the first and hits a different message
    at the second reasonably concludes the tool does not know what is wrong.

    Ordered cause-first: the credential comes before the topic, because on an
    OAuth-only seat the missing api_key is what produced the topic symptom.
    """
    unmet = []
    if creds_error:
        unmet.append(
            f"cortex: {creds_error} — this is the CAUSE of the unresolved topic above, not a separate problem. "
            "Run `empirica auth login`."
        )
    if not (ntfy.get("user") and ntfy.get("password")) and not ntfy.get("token"):
        unmet.append(
            "ntfy: no credentials configured (token, or user+password). This gate is INDEPENDENT of the topic — "
            "setting ORCHESTRATION_NTFY_TOPIC will not clear it."
        )
    if not unmet:
        unmet.append(
            "no missing credentials detected — the topic itself is the problem; set ORCHESTRATION_NTFY_TOPIC to override."
        )
    return unmet


def _ntfy_auth_header(
    user: str | None,
    password: str | None,
    token: str | None,
) -> dict[str, str]:
    """Resolve ntfy auth header by precedence: token (Bearer) > basic (user/pass).

    ntfy access tokens are prefixed `tk_` and use Bearer auth. The empirica
    extension obtains them when registering with the user's ntfy server +
    sets them on cortex. Basic auth (user + password) is the legacy path
    for username/password ntfy deployments. Either works; tokens are
    preferred because they're revocable + don't expose the account password.
    """
    # A token pasted through a YAML block scalar or an env value carries a trailing newline, which `_curl_header_config` refuses
    # (a line break in a header value could add a header). Whitespace around a token is never part of it.
    token = token.strip() if token else token
    if token:
        return {"Authorization": f"Bearer {token}"}
    if not user and not password:
        return {}
    encoded = base64.b64encode(f"{user or ''}:{password or ''}".encode()).decode("ascii")
    return {"Authorization": f"Basic {encoded}"}


# Back-compat alias for the old name (callers / tests may still reference it).
_basic_auth_header = _ntfy_auth_header


def _open_stream(
    url: str,
    headers: dict[str, str],
) -> subprocess.Popen:
    """Spawn curl in held-connection mode. Returns the Popen so the caller
    can iterate stdout + terminate on shutdown.

    `-sS` keeps progress silent but surfaces errors on stderr (ntfy rate
    limits return HTTP 429 — without -S they were silently swallowed,
    making the broken listener look indistinguishable from a quiet
    healthy one). `-i` includes response headers on stdout for the FIRST
    response so the caller can read the HTTP status line; the listener
    body skips header lines until the empty-line separator.
    """
    config = _curl_header_config(headers)
    # --suppress-connect-headers: behind a proxy, curl -i would print the proxy's CONNECT reply before the server's
    # (1.14.20 sweep C7); _read_http_status also skips one, whatever its wording.
    args = ["curl", "-sSN", "-i", "--suppress-connect-headers", "--no-buffer", "--keepalive-time", "30"]
    if config:
        # Headers go through curl's config channel (stdin), never argv: the bearer token would otherwise sit on the command
        # line of a process that lives for days, readable through ps and /proc/<pid>/cmdline by any local user.
        args += ["-K", "-"]
    args.append(url)
    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE if config else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,  # line-buffered
    )
    if config and proc.stdin is not None:
        try:
            proc.stdin.write(config)
        finally:
            proc.stdin.close()
    return proc


def _curl_header_config(headers: dict[str, str]) -> str:
    """The ``header = "k: v"`` lines of a curl config for ``headers``. Raises ValueError for a name or value that could add a
    header or break the quoting (CR, LF, NUL, or a colon in a name)."""
    lines = []
    for name, value in headers.items():
        if not name or any(c in name for c in "\r\n\0:") or any(c in str(value) for c in "\r\n\0"):
            raise ValueError(f"header {name!r} has a line break, NUL or ':' where none is allowed")
        text = f"{name}: {value}".replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'header = "{text}"')
    return "\n".join(lines) + "\n" if lines else ""


def _read_http_status(proc: subprocess.Popen) -> int | None:
    """Read curl's first response headers from stdout until the empty-line
    separator. Returns the HTTP status code (200, 401, 429, etc.) or None
    if the header block was malformed / stream ended before headers.

    With ``curl -i``, every response begins with ``HTTP/1.1 <code> <reason>``.
    Once we see the blank line, header parsing is done and the body
    (JSON stream) follows.
    """
    if proc.stdout is None:
        return None
    status: int | None = None
    interim = False  # the block read so far is a proxy's CONNECT reply or a 1xx, not the server's answer
    while True:
        line = proc.stdout.readline()
        if not line:
            return None if interim else status  # a proxy's or a 1xx reply and then nothing: never connected
        line = line.rstrip("\r\n")
        if not line:
            if interim:  # behind an HTTP proxy curl -i prints its "200 Connection established" first (1.14.20 sweep C7)
                status, interim = None, False
                continue
            return status  # blank line = end of headers
        if status is None and line.startswith("HTTP/"):
            parts = line.split(None, 2)
            if len(parts) >= 2 and parts[1].isdigit():
                status = int(parts[1])
                reason = parts[2].lower() if len(parts) > 2 else ""
                interim = 100 <= status < 200 or (status == 200 and reason.startswith("connection established"))


def _is_real_event(ntfy_message: dict[str, Any]) -> bool:
    """Filter out ntfy housekeeping (keepalive, open, poll_request).

    The 'message' event type is the only one that carries content. Cortex
    also occasionally sends 'open' on subscribe — informational only.
    """
    return ntfy_message.get("event") == "message"


# Non-proposal wake shapes relayed directly from the push body. These have NO
# proposal-store row, so the proposal-only catch-up (content_poll) can never
# reconstruct them — the doorbell body is the only possible LIVE delivery.
# Extensible allowlist: each shape added here also needs a durable store the
# catch-up can reconcile from on a dropped doorbell. (The one shape that lacked such a store, the SER
# escalation, was retired with SERs on 2026-10-24.)
# `platform_dispatch_ready` is an entry that DOES have a proposal
# row, so it is not unrecoverable without this relay —
# with `accepted_pending_dispatch` now in EMISSION_STATUSES_OUTBOX the catch-up
# reconstructs it. This entry is the LATENCY path, and the status filter is the
# RECOVERY path; the bug needed both because it had neither.
#
# Reaction protocol (owned by the emitting practice, per cortex): dispatch the
# accepted platform, then close the loop. Two properties the consumer must hold,
# stated here because an allowlist entry asserts we know what happens on
# receipt: it is PER-PLATFORM (a three-platform article fires three times, each
# dispatching only its own), and it MUST be idempotent on
# `platform_decisions[X].dispatch_id` — a double-delivered doorbell plus an
# unconditional dispatch is a duplicate live social post, which is unrecoverable
# in a way a missed one is not. Delivered-twice-and-suppressed beats exactly-once.
_NON_PROPOSAL_WAKE_SHAPES = frozenset({"platform_dispatch_ready"})


def _relay_non_proposal_wake(msg: dict, instance_id: str, loop_name: str, canonical, output_stream, err_stream) -> bool:
    """Relay an allowlisted non-proposal wake shape from the ntfy push body.

    Returns True if a fires line was written. Recipient gating is already done by
    the ntfy tag-filter subscription (``?tags=<canonical>``); we additionally
    honor an explicit ``target_claudes`` in the body when present. The AI's
    documented reaction protocol re-pulls the durable state
    before acting, so relaying the doorbell body is a wake TRIGGER, not authority
    — the ECO-gated-autonomy property is preserved.
    """
    import datetime as _dt

    try:
        raw = msg.get("message")
        body = json.loads(raw) if isinstance(raw, str) and raw.lstrip().startswith("{") else None
    except (json.JSONDecodeError, TypeError):
        body = None
    if not isinstance(body, dict):
        return False
    shape_name = body.get("event")
    if shape_name not in _NON_PROPOSAL_WAKE_SHAPES:
        # An allowlist over ANOTHER system's vocabulary drifts the moment that
        # system adds a shape, and this one dropped the unknown silently — no
        # log, no counter, nothing. So a new cortex wake shape would simply not
        # arrive, and the only symptom is an AI that never reacts to something
        # nobody can see was sent.
        #
        # Not widened to relay unknown shapes: relaying an unrecognised body
        # would emit an event whose reaction protocol we do not know. Making the
        # drop AUDIBLE is the correct half — it converts an invisible gap into a
        # line someone can grep, without inventing behaviour for an unknown.
        #
        # Warn only when the catch-up genuinely CANNOT recover the body — that
        # is, when there is no proposal-store row to reconstruct from. Presence
        # of `proposal_id` is that property, and it is exactly what the warning
        # text below already claims to be testing.
        #
        # The previous condition excluded the single literal "proposal_event",
        # on the assumption that cortex puts a wake-shape name in `event`. On a
        # normal proposal push it puts the STATUS there. So the exclusion tested
        # a vocabulary the emitter does not use, and the line fired on healthy
        # traffic: 1152 times on this box, 152 across 10 practices on Philipp's,
        # carrying the words "so it is LOST" while nothing was lost — every one
        # preceded in the log by "ntfy event arrived → running catch-up".
        #
        # That is worse than a cosmetic nit, because it destroys the property
        # the line was added for. Among those 1152 sat a single
        # `ser_auto_blocked` — plausibly a real unrecognised shape, and entry
        # 1153 in a stream everyone had learned to skip. A detector that fires
        # on the healthy case cannot discriminate the case it exists for.
        #
        # Keying on an emitter's vocabulary was the mistake; key on the property
        # that makes the claim true.
        if not body.get("proposal_id"):
            # Both remaining cases are genuinely unrecoverable — no store row, so
            # the catch-up has nothing to reconstruct from. They differ only in
            # how much the sender told us, which decides what the line can say.
            #
            # An earlier version made the shape warning conditional on `event`
            # being present — the very field whose absence it needed to report —
            # so a body with `event` missing or null vanished in total silence.
            # Found by cortex 2026-08-06 while tracing why zero events of one
            # relayed shape had ever arrived: 819 audible drops across 9 listeners,
            # not one naming that shape. An audible-drop mechanism that cannot
            # report a MISSING key leaves exactly one hypothesis untestable, and
            # it was the live one.
            if shape_name:
                err_stream.write(
                    f"listener: UNHANDLED non-proposal wake shape '{shape_name}' — not relayed, "
                    f"and it carries no proposal_id, so the catch-up cannot reconstruct it. LOST. "
                    f"Known shapes: {sorted(_NON_PROPOSAL_WAKE_SHAPES)}\n"
                )
            else:
                # Keys are surfaced because the shape is unidentifiable without
                # them — "a body arrived with no event key" is not actionable;
                # "…and it had <these keys>" names the
                # sender's intent.
                err_stream.write(
                    f"listener: DROPPED a wake body with no 'event' key and no proposal_id — "
                    f"not relayed, and nothing for the catch-up to reconstruct from. "
                    f"Body keys: {sorted(body.keys())}\n"
                )
        return False
    targets = body.get("target_claudes")
    if isinstance(targets, list) and canonical and canonical not in targets:
        return False  # defense-in-depth: body names targets and we're not one
    shape = shape_name
    line = json.dumps(
        {
            "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "instance_id": instance_id,
            "loop": loop_name,
            "event_type": shape,
            **{k: v for k, v in body.items() if k != "event"},
            "via": "push_relay",  # symmetric with catch-up's via='catchup_reconcile' (audit discriminator)
        }
    )
    try:
        output_stream.write(line + "\n")
        output_stream.flush()
    except Exception:
        return False
    err_stream.write(f"listener: relayed non-proposal wake '{shape}' from push body\n")
    return True


def _listener_health_path(instance_id: str) -> Path:
    return Path.home() / ".empirica" / f"listener_health_{instance_id}.json"


# The bare `orchestration-events` ntfy topic was retired (T16/T17 per-tenant
# cutover): it has no ACL grant for non-admin users, so subscribing to it 403s
# on every poll (autonomy prop_6v3v4iob: 12-13/15 fleet seats wedged, multiple
# times/day). Cortex is the authority on retired topics via the `retired_channels`
# field on /v1/users/me/notification-channels, which the listener consumes live.
# This hardcoded name is the OFFLINE FALLBACK: when cortex is unreachable the
# field is unavailable too, so we still recognise the one known-bad topic. It
# can't be dropped entirely for that reason — but cortex-added retirements need
# no code change here (they arrive via retired_channels).
_RETIRED_BARE_TOPIC = "orchestration-events"


def _last_good_topic_path(instance_id: str) -> Path:
    return Path.home() / ".empirica" / f"listener_topic_{instance_id}"


def _read_last_good_topic(instance_id: str) -> str | None:
    """Last successfully-resolved org-prefixed topic, or None. Never returns
    the retired bare topic (a stale/hand-edited file can't reintroduce it)."""
    try:
        topic = _last_good_topic_path(instance_id).read_text().strip()
    except OSError:
        return None
    return topic if topic and topic != _RETIRED_BARE_TOPIC else None


def _persist_last_good_topic(instance_id: str, topic: str) -> None:
    """Cache a good resolution so a later cortex-unreachable start still has a
    valid topic. Best-effort; never raises. Refuses to cache the bare topic."""
    if not topic or topic == _RETIRED_BARE_TOPIC:
        return
    try:
        path = _last_good_topic_path(instance_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(topic)
    except OSError:
        pass


def _ntfy_after_refetch(err_stream, *, refetch=None, reload=None) -> dict | None:
    """The ntfy config after fetching it from Cortex, or None (with the reason written) when nothing new was stored."""
    try:
        if refetch is None:
            from empirica.core.auth.cortex_oauth import refetch_ntfy_credentials as refetch
        out = refetch() or {}
    except Exception as e:
        err_stream.write(f"listener: ntfy credentials re-fetch errored: {e}\n")
        return None
    if not out.get("written"):
        err_stream.write(f"listener: ntfy credentials not fetched: {out.get('reason')}\n")
        return None
    try:
        if reload is None:
            from empirica.config.credentials_loader import get_credentials_loader

            return get_credentials_loader().get_ntfy_config()
        return reload()
    except Exception as e:
        err_stream.write(f"listener: ntfy config reload failed after the fetch: {e}\n")
        return None


def _emit_fail_heartbeat(instance_id: str, loop_name: str, *, reason: str) -> None:
    """Surface a listener-poll failure so it shows up in `empirica status`
    + cockpit instead of silently degrading (the 10-day-deaf failure mode).
    Writes a `degraded` health marker. Best-effort — never raises."""
    import datetime as _dt

    logger.error(
        "listener poll DEGRADED — instance=%s loop=%s reason=%s",
        instance_id,
        loop_name,
        reason,
    )
    try:
        _listener_health_path(instance_id).write_text(
            json.dumps(
                {
                    "instance_id": instance_id,
                    "loop": loop_name,
                    "status": "degraded",
                    "reason": reason,
                    "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError as e:
        logger.debug(f"listener health marker write failed (non-fatal): {e}")


def _clear_fail_heartbeat(instance_id: str, loop_name: str) -> None:
    """Mark the listener healthy after a successful poll. Best-effort."""
    import datetime as _dt

    try:
        _listener_health_path(instance_id).write_text(
            json.dumps(
                {
                    "instance_id": instance_id,
                    "loop": loop_name,
                    "status": "ok",
                    "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError as e:
        logger.debug(f"listener health marker clear failed (non-fatal): {e}")


def _paused_listener_names(instance_id: str) -> list[str]:
    """Names of this instance's registered listeners that carry a pause sidecar.

    `empirica listener pause` writes the sidecar and its docstring promises a
    "body pause check at next wake" as the backstop when the Monitor is not
    torn down in time. Until this function existed there was no such check:
    every `is_listener_paused` call site read the flag into a display, and a
    paused listener kept waking its session — the same shape as `loop pause`
    before 1761911a7. The registry keys listeners by their own name (e.g.
    `empirica-inbox`), not by the loop this process serves, so pause is
    resolved per instance: any paused registered listener pauses the wake.

    Fail-open, and LOUD about it: an unreadable registry reads as not paused
    (a transient error must not silence a healthy listener), but at WARNING so
    a persistent failure is visible in the journal instead of looking, from
    outside, exactly like "not paused" while `listener list` says paused=True.
    """
    try:
        from empirica.core.cockpit.listener_registry import ListenerRegistry, is_listener_paused

        return [
            e.name for e in ListenerRegistry(instance_id).list_listeners() if is_listener_paused(instance_id, e.name)
        ]
    except Exception as e:
        logger.warning(f"pause check failed (treating as NOT paused): {type(e).__name__}: {e}")
        return []


# Wake services by practice (ai_id): the listener tells the one for its practice about every emitted event. The service is opt-in
# (EMPIRICA_LISTENER_WAKE) and is looked up here rather than passed down because every event path returns through
# _emit_catchup_events.
_WAKE_SERVICES: dict[str, Any] = {}


def _notify_wake(instance_id: str) -> None:
    """Tell the practice's wake service an event was emitted. Best-effort: a failure here must never reach the event path."""
    service = _WAKE_SERVICES.get(instance_id)
    if service is None:
        return
    try:
        service.note_event()
    except Exception as e:
        logger.debug(f"wake service notify failed (non-fatal): {e}")


def _emit_catchup_events(
    instance_id: str,
    loop_name: str,
    output_stream=sys.stdout,
) -> int:
    """Run a content-poll catch-up. Each returned event becomes a stdout
    line — one Monitor event into the running Claude session.

    Reuses the T6/T7 poll_and_diff path: ECO-gated emission, dual-direction
    (inbox + outbox), bootstrap-aware on first run.

    Returns count of events emitted (useful for stderr-side telemetry —
    callers shouldn't depend on the value for control flow).
    """
    # The pause check runs BEFORE the poll so the poll cursor does not advance:
    # events that arrive while paused are delivered on unpause, not dropped.
    paused = _paused_listener_names(instance_id)
    try:  # a dormant practice is paused too, read from its declaration, never copied into a pause file (spec v1.0, 512d7727)
        from empirica.core.practice_state import is_dormant

        if is_dormant(instance_id):
            paused = [*paused, "practice dormant"]
    except Exception as e:
        logger.warning(f"practice state unreadable (treating as active): {type(e).__name__}: {e}")
    if paused:
        logger.info(f"catch-up skipped — listener paused ({', '.join(paused)}); events wait for unpause")
        return 0

    try:
        from empirica.core.loop_scheduler.content_poll import (
            ContentPollUnreachable,
            poll_and_diff,
        )
    except Exception as e:
        logger.warning(f"catch-up disabled — content_poll import failed: {e}")
        return 0

    try:
        # OAuth (empirica auth login).
        from empirica.core.mesh_endpoint import mesh_bearer

        creds = mesh_bearer(instance=instance_id)  # its practice's team, when signed in here
    except Exception as e:
        logger.warning(f"catch-up disabled — cortex creds unreadable: {e}")
        return 0

    url, key = creds.get("url"), creds.get("bearer")
    if not url or not key:
        logger.debug("catch-up skipped — cortex creds missing")
        return 0

    # raise_on_unreachable=True: a total fetch failure must NOT be a silent
    # no-op (that's the 10-day-deaf bug). Surface it as a fail-heartbeat so
    # `empirica status` + cortex's listener aggregation see the degradation
    # immediately, and re-raise so run_listener logs it loudly to stderr/journal.
    try:
        events = poll_and_diff(
            instance_id,
            loop_name,
            url,
            key,
            raise_on_unreachable=True,
        )
    except ContentPollUnreachable:
        _emit_fail_heartbeat(instance_id, loop_name, reason="cortex_unreachable")
        raise
    # Tee target — cockpit TUI's `_read_recent_events_for_instance` tails
    # ~/.empirica/loop_fires.log to render the "N" events column + the
    # notifications detail pane. Post-T8 the listener streamed only to
    # stdout (for Monitor consumption), which left the cockpit reading a
    # stale log and showing "(no events yet — listener silent or not armed)"
    # even when listeners were actively firing (David, 2026-05-17).
    # Tee is best-effort: any write failure is logged + ignored so the
    # primary Monitor stream stays unaffected.
    log_path = Path.home() / ".empirica" / "loop_fires.log"
    # Rotate before append — cap unbounded growth at MAX_LINES with
    # hysteresis (keep last KEEP_LINES when over cap).
    _rotate_fires_log_if_oversized(log_path)
    for ev in events:
        line = ev.to_log_line()
        output_stream.write(line + "\n")
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError as e:
            logger.debug(f"loop_fires.log tee failed (non-fatal): {e}")
    output_stream.flush()
    # Poll succeeded (fetch returned, state written) — mark healthy so a
    # prior `degraded` marker clears and recovery is visible.
    _clear_fail_heartbeat(instance_id, loop_name)
    if events:
        _notify_wake(instance_id)
    return len(events)


# Size cap on the shared fires log. The file is append-only from many
# writers (one per ai_id's listener process) — left unbounded it causes
# disk bloat over weeks + slow `tail -F` start in fresh Monitor arms.
#
# Rotation is BY RENAME (current -> .1, then a fresh empty file at the
# watched path), NEVER an in-place rewrite. The wake-delivery Monitors
# `tail -F` this file; `tail -F` re-reads from offset 0 whenever the
# watched path's inode changes or the file shrinks. The previous
# rewrite-in-place (keep last N lines at the same path) therefore made
# every rotation re-emit the retained window as DUPLICATE wake events —
# a replay storm across every mesh listener's session (David, 2026-05-29).
# Renaming hands tail a fresh empty inode, so only new appends emit; the
# old lines live in `<log>.1` for cockpit/history readers. A fresh empty
# file is self-hysteretic — it won't rotate again until it regrows past
# the cap, so there's no thrash and no keep-N tuning to maintain.
_FIRES_LOG_MAX_LINES = 2000


def _rotate_fires_log_if_oversized(log_path: Path) -> None:
    """Rotate the fires log by RENAME when it exceeds _FIRES_LOG_MAX_LINES.

    Moves the current log to `<log>.1` (overwriting any previous `.1`) and
    leaves a fresh empty file at `log_path`. MUST NOT keep the retained
    tail at the watched path — `tail -F` Monitors would re-read it and
    re-fire every retained event as a duplicate wake (see module note).

    Best-effort — any failure is logged and ignored so the primary tee
    path stays unaffected. The line count is computed by streaming (not
    slurping the whole file) since rotation runs once per catch-up cycle.
    """
    try:
        if not log_path.exists():
            return
        with open(log_path, encoding="utf-8") as f:
            line_count = sum(1 for _ in f)
        if line_count <= _FIRES_LOG_MAX_LINES:
            return
        import os

        rotated = log_path.with_name(log_path.name + ".1")
        # Atomic rename: current -> .1 (replaces any prior .1). If this
        # raises, the live log is untouched (no partial state).
        os.replace(log_path, rotated)
        # Fresh empty file at the watched path so tail -F follows a clean
        # inode and subsequent appends start from zero.
        log_path.touch()
        logger.debug(
            f"loop_fires.log rotated by rename: moved {line_count} lines to {rotated.name}, fresh empty log started"
        )
    except OSError as e:
        logger.debug(f"loop_fires.log rotation failed (non-fatal): {e}")


def run_listener(instance_id: str, *args, **kwargs):
    """Run the listener for ``instance_id`` (see `_run_listener_body`). Every credential lookup inside, including the
    notification-channel and roster calls, uses this practice's team when several are signed in here; the unit has no
    working directory of its own (1.17.2 sweep)."""
    from empirica.core.mesh_endpoint import acting_for

    with acting_for(instance_id):
        return _run_listener_body(instance_id, *args, **kwargs)


def _run_listener_body(  # noqa: C901 — held-connection loop; clarity beats decomposition here
    instance_id: str,
    loop_name: str = "cortex-mailbox-poll",
    output_stream=sys.stdout,
    err_stream=sys.stderr,
    *,
    _stream_factory=_open_stream,
    _sleep=time.sleep,
    _initial_catchup: bool = True,
    _monotonic=time.monotonic,
) -> int:
    """Held-ntfy-connection main loop. Runs forever (or until SIGTERM).

    Each iteration:
      1. (Re-)open the ntfy stream with basic auth from credentials.
      2. Run a catch-up content_poll — emits any events missed during
         the previous disconnect window.
      3. Read messages from the held stream. For each 'message' event,
         run a catch-up (the ntfy message is the wake-ping; the catch-up
         is the authoritative content fetch).
      4. On stream EOF/error → backoff + reconnect (back to step 1).

    Returns 0 on clean SIGTERM exit (so systemd doesn't treat it as a
    crash), nonzero on configuration errors (so systemd surfaces them).

    Test injection points:
      _stream_factory: replaces curl spawn — pass a fixture that yields
                       controlled stdout lines.
      _sleep: skip real sleeps in tests.
      _initial_catchup: set False in tests that want pure-stream behavior.
    """
    _install_signal_handlers()
    try:
        from empirica.config.credentials_loader import get_credentials_loader
    except Exception as e:
        err_stream.write(f"listener: credentials_loader import failed: {e}\n")
        return 2

    try:
        ntfy = get_credentials_loader().get_ntfy_config()
    except Exception as e:
        err_stream.write(f"listener: ntfy config load failed: {e}\n")
        return 2

    # Tag-filter subscription. Cortex publishes events with
    # `X-Tags: zap,orchestration_event,<source_canonical>,<target_canonicals...>`
    # where each canonical is the full 3-form `<org>.<tenant>.<project>`.
    # Listeners subscribe `?tags=<their_canonical>` so they only receive
    # events touching their instance — reduces per-event wake traffic
    # from O(N_instances) to O(involved_instances). The basename /
    # alias-stripped publish bridge is retired; subscribing with the
    # basename matches NOTHING (live pushes silently dropped, only
    # catch-up poll catches up).
    #
    # Override: set `EMPIRICA_NTFY_TAG_FILTER=false` to disable and
    # receive every event on the topic. Useful for debugging or for
    # listeners that need cross-instance visibility (e.g., audit
    # dashboards).
    import os as _os

    if _os.getenv("EMPIRICA_NTFY_TAG_FILTER", "true").lower() == "false":
        tag_filter = None
    else:
        global _last_tag_refusal
        _last_tag_refusal = None  # a reason left by an earlier attempt in this process is not this one's
        tag_filter = resolve_tag_filter(instance_id, err_stream, sleep=_sleep)
        if tag_filter is None:
            why = last_tag_refusal()
            reason = f"canonical_tag_unresolved: {why}" if why else "canonical_tag_unresolved"
            _emit_fail_heartbeat(instance_id, loop_name, reason=reason)
            return 2
    # Per-tenant wake topic. The credentials_loader default is the retired
    # bare `orchestration-events` topic, which has no ntfy ACL grant for
    # non-admin users → every poll 403s. Resolve the canonical org-prefixed
    # topic from cortex's notification-channels registry instead. On a
    # resolution miss the listener must NEVER fall back to the bare topic
    # (that is the fleet-wedging 403 storm, autonomy prop_6v3v4iob) — it uses
    # the last-resolved-good cache, then refuses. Transient misses (the ~30-60s
    # cortex deploy window) are covered by the supervisor's restart cadence,
    # which re-runs resolution — a per-process retry can't span that anyway.
    base_topic = ntfy["topic"]
    if _os.getenv("ORCHESTRATION_NTFY_TOPIC"):
        # Explicit override wins even if it is a retired topic — the operator
        # asked for it (debug / custom deployments).
        pass
    else:
        resolved = None
        # Topics cortex has retired (they 403 on every poll). Cortex is the
        # authority via the `retired_channels` field; _RETIRED_BARE_TOPIC is the
        # offline fallback for when cortex is unreachable and the field is
        # unavailable (which is exactly the refuse path below).
        retired = {_RETIRED_BARE_TOPIC}
        creds_error: str | None = None
        try:
            from empirica.core.cockpit.notification_channels import (
                _resolve_base_topic,
                fetch_notification_channels,
                retired_topic_names,
            )

            body = fetch_notification_channels()
            resolved = _resolve_base_topic(body)
            retired |= retired_topic_names(body)
            if body is None:
                # `fetch_notification_channels` is fail-soft and returns None
                # WITHOUT raising, so this except never fired and nothing was ever
                # printed. That silence is what sent an OAuth-only seat chasing a
                # topic problem that was really a missing local credential.
                from empirica.core.cockpit.notification_channels import last_credentials_error

                creds_error = last_credentials_error()
                if creds_error:
                    err_stream.write(f"listener: per-org topic resolve unavailable: {creds_error}\n")
        except Exception as e:
            err_stream.write(f"listener: per-org topic resolve errored: {e}\n")

        if resolved and resolved not in retired:
            base_topic = resolved
            _persist_last_good_topic(instance_id, resolved)
        else:
            # Resolution missed (or resolved to a since-retired topic). Prefer
            # the last-resolved-good cache — but reject it if cortex has since
            # retired that topic (cache invalidation via retired_channels).
            cached = _read_last_good_topic(instance_id)
            if cached and cached not in retired:
                base_topic = cached
                err_stream.write(f"listener: per-org topic unresolved; using last-resolved-good {cached!r}\n")
            elif base_topic in retired:
                # No usable cache and the only candidate is a retired topic.
                # Refuse to subscribe (a 403 storm is worse than an exit) and
                # return non-zero so the supervisor retries when cortex is back.
                # Report EVERY unmet precondition, not just this one. The old
                # message named a single remedy (`ORCHESTRATION_NTFY_TOPIC`) that
                # clears this gate and dies at the independent ntfy-credentials
                # gate below with a different message — walking an operator one
                # gate at a time toward a cause neither message states. Measured
                # on a real client box: both gates were unmet and the true cause
                # (no api_key on an OAuth-only seat) was named by neither.
                err_stream.write(
                    "listener: per-org topic unresolved and no usable last-good cache; "
                    f"REFUSING to subscribe to retired topic {base_topic!r} "
                    "(no ACL → 403 storm). Exiting for supervisor retry.\n"
                )
                for line in _unmet_preconditions(ntfy, creds_error):
                    err_stream.write(f"listener:   {line}\n")
                _emit_fail_heartbeat(instance_id, loop_name, reason="topic_unresolved_403_guard")
                return 2
            else:
                # Configured default is a custom (non-retired) topic — honour it.
                err_stream.write(f"listener: per-org topic unresolved; using configured {base_topic!r}\n")
    url = _build_subscribe_url(ntfy["url"], base_topic, tag_filter=tag_filter)
    headers = _ntfy_auth_header(
        ntfy.get("user"),
        ntfy.get("password"),
        ntfy.get("token"),
    )
    if not headers:
        # A seat whose notification account appeared after its sign-in: fetch now rather than restart forever (#5).
        refetched = _ntfy_after_refetch(err_stream)
        if refetched:
            ntfy = refetched
            url = _build_subscribe_url(ntfy["url"], base_topic, tag_filter=tag_filter)
            headers = _ntfy_auth_header(ntfy.get("user"), ntfy.get("password"), ntfy.get("token"))
    if not headers:
        # Same rule as the topic gate: name the full set. Reached alone, this is
        # the only unmet precondition; reached after an operator cleared the topic
        # gate, it is the second of two and saying so is what stops the
        # one-gate-at-a-time march.
        err_stream.write(
            "listener: no ntfy credentials configured. Add an `ntfy:` block to "
            "~/.empirica/credentials.yaml with one of:\n"
            "  token: tk_...    # ntfy access token (Bearer auth, preferred)\n"
            "  user: ...        # basic auth user + password (legacy)\n"
            "  password: ...\n"
            "Or set ORCHESTRATION_NTFY_USER / _PASS / _TOKEN env vars.\n"
        )
        # The health marker says so too: without it doctor and status read the previous run's state (1.17.18 sweep).
        _emit_fail_heartbeat(instance_id, loop_name, reason="no_ntfy_credentials")
        return 2

    err_stream.write(f"listener: subscribing to {url} as {ntfy.get('user')}\n")
    err_stream.flush()

    backoff = _RECONNECT_BASE_SEC

    # Memory next to activity: one stats line at start, every ten minutes and at shutdown (listener_stats.py). Observability only.
    stats = ListenerStats()
    stats_logger = StatsLogger(stats, err_stream)
    stats_logger.emit("start")
    stats_logger.start()

    def _catchup() -> int:
        stats.bump("catchups")
        try:
            return _emit_catchup_events(instance_id, loop_name, output_stream)
        except Exception:
            stats.bump("catchup_failures")
            raise

    # Start the liveness probe BEFORE initial catch-up so even an
    # initial-catch-up hang triggers a hard exit + supervisor restart.
    # Probe is decoupled from curl + catch-up — it runs its own
    # bearer-authenticated GET on a periodic cadence, writes the positive
    # liveness marker on success, and os._exit(2)s on N consecutive misses
    # past the staleness threshold. Defeats the silent-zombie failure mode
    # where the held curl stream silently drops AND the catch-up HTTP call
    # hangs without ever returning (cortex's reported 95-min stall —
    # 2026-06-08 field report by mesh-support, prop_rbrlwiu7zfgkxm245guu6f2ala).
    probe = None
    try:
        from empirica.core.loop_scheduler.liveness_probe import LivenessProbe

        probe = LivenessProbe(
            ai_id=instance_id,
            loop_name=loop_name,
            _err_stream=err_stream,
        )
        probe.start()
    except Exception as e:
        err_stream.write(f"listener: liveness probe start failed (non-fatal): {e}\n")

    # The wake service (opt-in) must be registered BEFORE the initial catch-up, so mail that piled up while the listener was down
    # wakes the practice's panes too.
    wake_service = None
    try:
        from empirica.core.cockpit.wake_service import build_wake_service

        wake_service = build_wake_service(instance_id, err_stream=err_stream)
        if wake_service is not None:
            _WAKE_SERVICES[instance_id] = wake_service
            wake_service.start()
            err_stream.write(f"listener: wake service started for ai_id={instance_id} (EMPIRICA_LISTENER_WAKE)\n")
    except Exception as e:
        err_stream.write(f"listener: wake service start failed (non-fatal): {e}\n")

    if _initial_catchup:
        # Catch-up on listener startup. Handles the gap between systemd
        # service start and the first ntfy message.
        try:
            n = _catchup()
            if n:
                err_stream.write(f"listener: initial catch-up emitted {n} event(s)\n")
        except Exception as e:
            err_stream.write(f"listener: initial catch-up failed: {e}\n")

    # Start the heartbeat thread (prop_5rlp6tk). Reports liveness to
    # Cortex's /v1/listeners/heartbeat so the extension's GET /v1/listeners
    # aggregation sees this ai_id as alive while the persistent service
    # is up. Failures are non-fatal — heartbeat never crashes the listener.
    heartbeat = None
    try:
        from empirica.core.loop_scheduler.heartbeat import HeartbeatEmitter

        heartbeat = HeartbeatEmitter(ai_id=instance_id)
        heartbeat.start()
        err_stream.write(f"listener: heartbeat emitter started for ai_id={instance_id}\n")
    except Exception as e:
        err_stream.write(f"listener: heartbeat start failed (non-fatal): {e}\n")

    # Start the practitioner-presence emitter. Forwards the LOCAL per-session
    # presence store (one row per live claude_session) to cortex's
    # /v1/practitioners/heartbeat so the mesh sees per-practitioner liveness +
    # gate state. Machine-anchored like the listener heartbeat above. Failures
    # are non-fatal — the emitter never crashes the listener.
    practitioner_heartbeat = None
    try:
        from empirica.core.loop_scheduler.practitioner_heartbeat import (
            PractitionerHeartbeatEmitter,
        )

        # Scoped to THIS practice. Without ai_id the emitter forwards every
        # practitioner on the box (the store is box-global), so N listeners each
        # posted all M sessions — `listeners x sessions` instead of `sessions`,
        # with every post but one a duplicate upsert.
        practitioner_heartbeat = PractitionerHeartbeatEmitter(ai_id=instance_id)
        practitioner_heartbeat.start()
        err_stream.write("listener: practitioner-presence emitter started\n")
    except Exception as e:
        err_stream.write(f"listener: practitioner emitter start failed (non-fatal): {e}\n")

    try:
        while True:
            opened_at = _monotonic()
            proc = _stream_factory(url, headers)
            stats.bump("connects")
            if proc.stdout is None:
                err_stream.write("listener: stream factory returned no stdout — aborting\n")
                return 1

            # With `curl -i`, the first response carries HTTP headers on
            # stdout. Parse them so we can detect 429 (ntfy rate limit)
            # explicitly instead of treating it as a generic connect failure.
            http_status = _read_http_status(proc)
            if http_status is not None and http_status >= 400:
                err_stream.write(f"listener: ntfy returned HTTP {http_status}; draining + applying error backoff\n")
                err_stream.flush()
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except (subprocess.TimeoutExpired, Exception):
                    try:
                        proc.kill()
                    except Exception as kill_err:
                        # Cleanup path — process is being torn down; logging
                        # the kill failure is informational, not actionable.
                        err_stream.write(f"listener: curl kill failed in 4xx/5xx cleanup: {kill_err}\n")

                if http_status == 429:
                    # Rate-limited. Long backoff with periodic catch-up so
                    # events keep flowing via the cortex inbox HTTP path
                    # (which is rate-limited separately, if at all).
                    err_stream.write(
                        f"listener: ntfy rate limit (429). Backing off "
                        f"{_RATE_LIMIT_BACKOFF_SEC:.0f}s with catch-up every "
                        f"{_RATE_LIMIT_CATCHUP_INTERVAL_SEC:.0f}s.\n"
                    )
                    err_stream.flush()
                    elapsed = 0.0
                    while elapsed < _RATE_LIMIT_BACKOFF_SEC:
                        try:
                            _catchup()
                        except Exception as e:
                            err_stream.write(f"listener: rate-limit-window catch-up failed: {e}\n")
                        sleep_for = min(
                            _RATE_LIMIT_CATCHUP_INTERVAL_SEC,
                            _RATE_LIMIT_BACKOFF_SEC - elapsed,
                        )
                        _sleep(sleep_for)
                        elapsed += sleep_for
                    backoff = _RECONNECT_BASE_SEC
                    continue
                # Other 4xx/5xx — treat as auth-fail-style backoff.
                _sleep(_AUTH_FAIL_BACKOFF_SEC)
                backoff = _RECONNECT_BASE_SEC
                continue

            # A 2xx response means the connection was established. Only a stream that never produced one (no headers, curl could not connect)
            # is a failed connect. Setting this only on a `message` event made every quiet-but-healthy drop (keepalives, then the server or a
            # proxy closes the stream) take the 300 s auth-failure sleep with no curl child, which mesh status paints as "curl subscription
            # dead" while the parent is fine. 4xx/5xx never reach here: they continue above.
            connected_ok = http_status is not None and http_status < 300
            # Watchdog state — guards against silent TCP-dead-curl-alive zombies.
            # Shared with the watchdog thread; protected by GIL (single-int
            # writes/reads are atomic in CPython).
            import threading as _threading

            last_activity_at: list[float] = [time.time()]
            watchdog_stop = _threading.Event()

            def _watchdog(
                # Bind loop variables at function-definition time so the
                # thread closure captures THIS iteration's values, not
                # whatever they become in the next outer-loop iteration.
                _stop_evt: _threading.Event = watchdog_stop,
                _activity_ref: list[float] = last_activity_at,
                _watched_proc: subprocess.Popen = proc,
            ) -> None:
                while not _stop_evt.wait(_WATCHDOG_CHECK_INTERVAL_SEC):
                    idle = time.time() - _activity_ref[0]
                    if idle > _STALE_THRESHOLD_SEC:
                        err_stream.write(
                            f"listener: stream stale for {idle:.0f}s "
                            f"(>{_STALE_THRESHOLD_SEC:.0f}s threshold). "
                            f"Terminating curl to force reconnect.\n"
                        )
                        err_stream.flush()
                        try:
                            _watched_proc.terminate()
                        except Exception as term_err:
                            # Watchdog terminate is best-effort; the outer
                            # loop will retry the reconnect path regardless.
                            err_stream.write(f"listener: watchdog terminate failed: {term_err}\n")
                        return  # one-shot — outer loop handles reconnect

            watchdog_thread = _threading.Thread(
                target=_watchdog,
                name=f"listener-watchdog-{instance_id}",
                daemon=True,
            )
            watchdog_thread.start()

            try:
                for line in proc.stdout:
                    last_activity_at[0] = time.time()  # ANY line resets staleness
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        err_stream.write(f"listener: skipping non-JSON line: {line[:80]}\n")
                        continue
                    if not _is_real_event(msg):
                        continue
                    connected_ok = True
                    backoff = _RECONNECT_BASE_SEC  # reset on successful message
                    stats.bump("events")
                    err_stream.write(
                        f"listener: ntfy event arrived (id={msg.get('id', '?')[:12]}) → running catch-up\n"
                    )
                    # Relay allowlisted non-proposal wake shapes
                    # from the push body FIRST — they have no proposal-store row,
                    # so the proposal-only catch-up below can't reconstruct them.
                    _relay_non_proposal_wake(msg, instance_id, loop_name, tag_filter, output_stream, err_stream)
                    _catchup()
                    # Catch-up can take a few seconds; refresh activity stamp
                    # so the watchdog doesn't fire on a slow-but-healthy poll.
                    last_activity_at[0] = time.time()
            finally:
                watchdog_stop.set()
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()

            # Stream ended. If the response was never a 2xx (connected_ok False) this is a failed connect, possibly auth — backoff
            # harder. A stream that connected and then dropped, quietly or not, is a normal drop — reconnect with exponential backoff.
            # Always catch up first.
            err_stream.write(f"listener: stream ended (connected_ok={connected_ok}), reconnecting\n")
            try:
                _catchup()
            except Exception as e:
                err_stream.write(f"listener: post-drop catch-up failed: {e}\n")

            # Reconnect is the natural restart boundary — check if a pip
            # upgrade landed under us. Self-exit with code 0 lets
            # systemd Restart=always / launchd KeepAlive=true relaunch
            # the service against the new code on disk. Without this, the
            # listener pins to the pre-upgrade version until next reboot.
            drift = _check_version_drift()
            if drift is not None:
                in_proc, installed = drift
                err_stream.write(
                    f"listener: version drift detected — in-process v{in_proc}, "
                    f"installed v{installed}. Exiting for clean relaunch.\n"
                )
                raise ListenerUpgraded(f"{in_proc} != {installed}")

            if not connected_ok:
                _sleep(_AUTH_FAIL_BACKOFF_SEC)
                backoff = _RECONNECT_BASE_SEC
            else:
                if _monotonic() - opened_at >= _RECONNECT_MAX_SEC:
                    # A connection that stayed up a minute proves the path works: start again from the base. Resetting only on
                    # a message let a quiet but healthy listener drift to the maximum between drops (1.14.20 sweep C5).
                    backoff = _RECONNECT_BASE_SEC
                _sleep(backoff)
                backoff = min(backoff * 2, _RECONNECT_MAX_SEC)
    except ListenerStopped as e:
        err_stream.write(f"listener: stopped by {e}\n")
        return 0
    except ListenerUpgraded as e:
        err_stream.write(f"listener: upgraded ({e}) — exiting for relaunch\n")
        return 0
    except Exception as e:
        err_stream.write(f"listener: unexpected exit: {type(e).__name__}: {e}\n")
        return 1
    finally:
        stats_logger.emit("stop")
        stats_logger.stop()
        if wake_service is not None:
            _WAKE_SERVICES.pop(instance_id, None)
            try:
                wake_service.stop(timeout=2.0)
            except Exception as e:
                err_stream.write(f"listener: wake service stop failed (non-fatal): {e}\n")
        if heartbeat is not None:
            try:
                heartbeat.stop(timeout=2.0)
            except Exception as e:
                err_stream.write(f"listener: heartbeat stop failed (non-fatal): {e}\n")
        if practitioner_heartbeat is not None:
            try:
                practitioner_heartbeat.stop(timeout=2.0)
            except Exception as e:
                err_stream.write(f"listener: practitioner emitter stop failed (non-fatal): {e}\n")
        if probe is not None:
            try:
                probe.stop(timeout=2.0)
            except Exception as e:
                err_stream.write(f"listener: liveness probe stop failed (non-fatal): {e}\n")
