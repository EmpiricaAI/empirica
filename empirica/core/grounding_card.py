"""A practice's grounding, as the state card Cortex shows in a cockpit (goal 098d7472).

mesh-support's cockpit spec (prop_5cufdzxfk5h2letzzecn2zhxwq) and cortex's route (48c4e69e): a practice's own seat PUTs a
"practice state card v2" to ``/v1/practices/{canonical}/grounding``; Cortex validates only ``topic`` and ``version``,
keeps at most 32 KB, stores it as sent and never pulls. Core pushes because Cortex cannot reach a person's machine.

The card carries counts and vectors only, never artifact text: the practice's open work by type, and the calibration
``grounding-export`` computes (self-assessed and grounded vectors, their divergence, a holistic score, evidence count,
staleness). It is signed with the practice's own team sign-in (project.yaml org_id), never the machine's default one
(the ambient-principal pattern), and it is sent only when the practice has closed a transaction since the last push.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TOPIC = "practice_state_card"
VERSION = 2
MAX_BYTES = 32 * 1024
VECTORS = (
    "know", "do", "context", "clarity", "coherence", "signal", "density", "state", "change", "completion", "impact",
    "engagement", "uncertainty",
)  # fmt: skip
MARKER_DIR = Path.home() / ".empirica" / "grounding_push"


def grounding_summary(db, ai_id: str) -> dict[str, Any] | None:
    """What ``grounding-export`` reports for ``ai_id`` on this host, or None when it has no sessions or evidence here."""
    from empirica.core.post_test.grounded_calibration import GroundedCalibrationManager

    cur = db.conn.cursor()
    cur.execute("SELECT COUNT(*) FROM sessions WHERE ai_id = ?", (ai_id,))
    has_sessions = cur.fetchone()[0] > 0
    gm = GroundedCalibrationManager(db)
    grounded = gm.get_grounded_beliefs(ai_id)
    # get_grounded_beliefs can return zero-evidence defaults for unknown ai_ids, so it alone is not a presence signal.
    if not has_sessions and not any(grounded[v].evidence_count > 0 for v in grounded):
        return None
    grounded_13 = {v: round(grounded[v].mean, 4) for v in VECTORS if v in grounded}
    grounded_last = max((grounded[v].last_updated for v in grounded), default=None)
    evidence_count = sum(grounded[v].evidence_count for v in grounded) if grounded else 0
    div_raw = gm.get_calibration_divergence(ai_id) or {}
    divergence = {v: round(d["gap"], 4) for v, d in div_raw.items() if "gap" in d}
    cur.execute(
        "SELECT r.* FROM reflexes r JOIN sessions s ON r.session_id = s.session_id "
        "WHERE s.ai_id = ? AND r.phase = 'POSTFLIGHT' ORDER BY r.timestamp DESC LIMIT 1",
        (ai_id,),
    )
    row = cur.fetchone()
    self_assessed_13, source_session_id, pf_ts = {}, None, None
    if row is not None:
        d = dict(row)
        self_assessed_13 = {v: round(d[v], 4) for v in VECTORS if d.get(v) is not None}
        source_session_id = d.get("session_id")
        pf_ts = d.get("timestamp")
    gaps = [abs(g) for g in divergence.values()]
    holistic = round(max(0.0, 1.0 - (sum(gaps) / len(gaps))), 4) if gaps else None
    last_updated = grounded_last or pf_ts
    return {
        "self_assessed_13": self_assessed_13,
        "grounded_13": grounded_13,
        "holistic_calibration_score": holistic,
        "divergence": divergence,
        "evidence_count": evidence_count,
        "last_updated": last_updated,
        "staleness_seconds": round(time.time() - last_updated, 1) if last_updated else None,
        "source_session_id": source_session_id,
        "latest_postflight_at": pf_ts,
    }


def _count(cur, sql: str, params: tuple) -> int | None:
    try:
        return int(cur.execute(sql, params).fetchone()[0])
    except Exception:
        return None  # a table this store does not have: unknown, not zero


def epistemic_counts(conn, project_id: str | None) -> dict[str, int | str | None]:
    """The practice's open work, counted by type (numbers only)."""
    cur = conn.cursor()
    scope, p = ("project_id = ?", (project_id,)) if project_id else ("1 = 1", ())
    return {
        "findings_open": _count(cur, f"SELECT COUNT(*) FROM project_findings WHERE {scope} AND COALESCE(is_resolved, 0) = 0", p),
        "unknowns_open": _count(cur, f"SELECT COUNT(*) FROM project_unknowns WHERE {scope} AND COALESCE(is_resolved, 0) = 0", p),
        "assumptions_unverified": _count(cur, f"SELECT COUNT(*) FROM assumptions WHERE {scope} AND status = 'unverified'", p),
        "decisions": _count(cur, f"SELECT COUNT(*) FROM decisions WHERE {scope}", p),
        "dead_ends": _count(cur, f"SELECT COUNT(*) FROM project_dead_ends WHERE {scope}", p),
        "mistakes": _count(cur, f"SELECT COUNT(*) FROM mistakes_made WHERE {scope}", p),
        "goals_in_progress": _count(cur, f"SELECT COUNT(*) FROM goals WHERE {scope} AND status = 'in_progress' AND is_completed = 0", p),  # open-goal-ok: an exact status match, abandoned cannot count
        "goals_planned": _count(cur, f"SELECT COUNT(*) FROM goals WHERE {scope} AND status = 'planned' AND is_completed = 0", p),  # open-goal-ok: an exact status match, abandoned cannot count
        # for David's phone brief (agreed with workspace and cortex 2026-12-21): how many, and how old the oldest; a
        # falsifier's statement can name people, so no text leaves the practice
        "falsifiers_open": _count(cur, f"SELECT COUNT(*) FROM falsifiers WHERE {scope} AND state = 'registered'", p),
        "falsifier_oldest_open_at": _oldest_open_falsifier(cur, scope, p),
    }  # fmt: skip


def _oldest_open_falsifier(cur, scope: str, params: tuple) -> str | None:
    """ISO-8601 UTC registration time of the oldest open falsifier; None when there is none or no falsifiers table."""
    try:
        row = cur.execute(
            f"SELECT MIN(registered_at) FROM falsifiers WHERE {scope} AND state = 'registered'", params
        ).fetchone()
        return datetime.fromtimestamp(float(row[0]), timezone.utc).isoformat() if row and row[0] is not None else None
    except Exception:
        return None


def declared_profile(cfg: dict[str, Any]) -> dict[str, Any]:
    """What the practice says it is, from project.yaml: description, domain, tags, expertise (goal 7274bd25, so peers can
    read a practice's specialisation before addressing it). Only the keys present; text, never artifact content."""
    out: dict[str, Any] = {}
    for key in ("description", "domain", "expertise"):
        value = cfg.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()[:600]
    for key in ("tags", "expertise"):  # lists, as Cortex keeps them: 20 items of up to 80 characters
        value = cfg.get(key)
        if isinstance(value, list):
            out[key] = [str(t).strip()[:80] for t in value if str(t).strip()][:20]
    return out


def build_card(
    practice: str, summary: dict[str, Any], counts: dict[str, Any], now: float | None = None
) -> dict[str, Any]:
    """The state card v2 for ``practice`` (its canonical org.tenant.practice address)."""
    as_of = datetime.fromtimestamp(now or time.time(), tz=timezone.utc).isoformat().replace("+00:00", "Z")
    window = {k: v for k, v in summary.items() if k not in ("source_session_id", "latest_postflight_at")}
    return {
        "topic": TOPIC,
        "version": VERSION,
        "practice": practice,
        "as_of": as_of,
        "epistemic": counts,
        "calibration": {"source_key": "grounding_export", "window": window},
    }


def _default_bearer(org_id: str | None) -> dict[str, Any]:
    from empirica.core.auth.cortex_oauth import cortex_bearer

    return cortex_bearer(org_id=org_id)


def _default_canonical(url: str, bearer: str, ai_id: str) -> str | None:
    from empirica.cli.command_handlers.mailbox_commands import _default_http_get, _resolve_canonical_ai_id

    return _resolve_canonical_ai_id(url, bearer, ai_id, _default_http_get)


def _default_db(practice_root: Path):
    from empirica.data.session_database import SessionDatabase

    return SessionDatabase(db_path=str(practice_root / ".empirica" / "sessions" / "sessions.db"))


def _marker(key: str) -> Path:
    return MARKER_DIR / f"{key}.last"


#: After a push fails (no sign-in, roster miss, a refusal), the heartbeat waits this long before asking Cortex again for the
#: same state. Without it every 60 s cycle signed in, read the roster and PUT again (1.20.0 sweep).
RETRY_AFTER = 900.0


def _retry_marker(key: str) -> Path:
    return MARKER_DIR / f"{key}.retry"


def _record(key: str | None, result: dict[str, Any]) -> dict[str, Any]:
    """Keep each attempt's outcome where doctor and a person can read it: a push that keeps failing must be visible."""
    if key:
        try:
            MARKER_DIR.mkdir(parents=True, exist_ok=True)
            (MARKER_DIR / f"{key}.status.json").write_text(json.dumps({"at": time.time(), **result}))
        except OSError:
            pass
    return result


def last_status(org_id: str | None, ai_id: str) -> dict[str, Any] | None:
    try:
        return json.loads((MARKER_DIR / f"{org_id or 'default'}.{ai_id}.status.json").read_text())
    except (OSError, ValueError):
        return None


def practice_root_for(name_or_id: str) -> Path | None:
    """A practice's folder from the workspace registry (its .empirica path's parent), by name or project id, or None.

    An unregistered practice is None, never the current folder: an empty path became Path(""), which resolves against the
    working directory, so a lookup by id (the CLI turns --project-id names into ids) read whichever practice the command ran
    in (found 2026-12-19, goal 62d369b7)."""
    try:
        from empirica.data.repositories.workspace_db import WorkspaceDBRepository

        with WorkspaceDBRepository.open() as repo:
            row = repo.get_project_by_name(name_or_id) or repo.get_project_by_id(name_or_id)
    except Exception:
        return None
    raw = str((row or {}).get("trajectory_path") or "").strip()
    if not raw or not Path(raw).is_absolute():
        return None
    path = Path(raw)
    root = path.parent if path.name == ".empirica" else path
    return root if (root / ".empirica" / "project.yaml").is_file() else None


def push_card(
    practice_root: Path,
    *,
    force: bool = False,
    resolve_bearer=None,
    resolve_canonical=None,
    http_put=None,
    db_factory=None,
) -> dict[str, Any]:
    """Build this practice's card and PUT it to Cortex when it has closed a transaction since the last push.

    Returns {pushed, reason, ...}; never raises, so a caller in a loop can log the reason and carry on."""
    try:
        import yaml

        cfg = yaml.safe_load((practice_root / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
    except Exception as e:
        return _record(None, {"pushed": False, "reason": f"project.yaml unreadable: {e}"})
    ai_id, project_id, org_id = cfg.get("ai_id"), cfg.get("project_id"), cfg.get("org_id")
    if not ai_id:
        return _record(None, {"pushed": False, "reason": "project.yaml names no ai_id"})
    key = f"{org_id or 'default'}.{ai_id}"
    # The local check first, so a cycle with nothing new costs one store read and no network.
    db = db_factory() if db_factory else _default_db(practice_root)
    try:
        summary = grounding_summary(db, ai_id)
        counts = epistemic_counts(db.conn, project_id) if summary is not None else {}
    finally:
        db.close()
    if summary is None:
        return _record(key, {"pushed": False, "reason": f"no sessions or grounding for {ai_id} in this practice"})
    latest = summary.get("latest_postflight_at")
    marker = _marker(key)
    # str(None) when nothing has closed yet: a practice with sessions but no POSTFLIGHT is pushed once, not every cycle
    if not force and marker.is_file() and marker.read_text().strip() == str(latest):
        return {"pushed": False, "reason": "no transaction closed since the last push", "unchanged": True}
    if not force:
        try:
            state, _, at = _retry_marker(key).read_text().partition("|")
            if state == str(latest) and time.time() - float(at) < RETRY_AFTER:
                return {"pushed": False, "reason": "the last push failed; waiting to retry", "unchanged": True}
        except (OSError, ValueError):
            pass
    result = _push_now(
        key, cfg, ai_id, org_id, summary, counts, latest, marker, resolve_bearer, resolve_canonical, http_put
    )
    try:
        if result.get("pushed"):
            _retry_marker(key).unlink(missing_ok=True)
        else:
            MARKER_DIR.mkdir(parents=True, exist_ok=True)
            _retry_marker(key).write_text(f"{latest}|{time.time()}")
    except OSError:
        pass
    return result


def _push_now(key, cfg, ai_id, org_id, summary, counts, latest, marker, resolve_bearer, resolve_canonical, http_put):
    """The network half of push_card: sign in, find the practice on the roster, PUT the card, mark it sent."""
    creds = (resolve_bearer or _default_bearer)(org_id) or {}
    url, bearer = creds.get("url"), creds.get("bearer")
    if not (url and bearer):
        return _record(
            key, {"pushed": False, "reason": f"no Cortex sign-in for this practice's team ({org_id or 'default'})"}
        )
    canonical = (resolve_canonical or _default_canonical)(url, bearer, ai_id)
    if not canonical:
        return _record(key, {"pushed": False, "reason": f"Cortex's roster does not name {ai_id} for this sign-in"})
    card = build_card(canonical, summary, counts)
    profile = declared_profile(cfg)
    if profile:
        card["profile"] = profile
    body = json.dumps(card).encode()
    if len(body) > MAX_BYTES:
        return {
            "pushed": False,
            "reason": f"card is {len(body)} bytes, over Cortex's {MAX_BYTES}",
            "practice": canonical,
        }
    status = (http_put or _http_put)(f"{url.rstrip('/')}/v1/practices/{canonical}/grounding", body, bearer)
    if not 200 <= status < 300:
        return _record(key, {"pushed": False, "reason": f"Cortex answered {status}", "practice": canonical})
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(str(latest))
    except OSError:
        pass
    return _record(key, {"pushed": True, "reason": None, "practice": canonical, "bytes": len(body)})


def _http_put(url: str, body: bytes, bearer: str, timeout: float = 15.0) -> int:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url, data=body, method="PUT", headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return -1
