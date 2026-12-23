#!/usr/bin/env python3
"""
Empirica Session Init Hook - Auto-creates session + bootstrap for new conversations

This hook runs on new/fresh session starts (not compactions) and:
1. Creates a new Empirica session
2. Runs project-bootstrap to load context
3. Prompts the AI to run PREFLIGHT with loaded context

This ensures every conversation starts with proper epistemic baseline.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# Import shared utilities from plugin lib
sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))
from instance_clash import live_claude_pid
from project_resolver import _find_git_root, find_project_root, get_instance_id, has_valid_db


def _proc_create_time(pid: int) -> float | None:
    """Process start time (epoch seconds) for ``pid``, or None if unavailable.

    Captured alongside pid/ppid so cockpit liveness can guard against PID
    reuse: after ``claude --resume`` or a crash the OS may recycle the old
    pid number for an unrelated process, and a bare ``os.kill(pid, 0)`` would
    read that impostor as "alive" (the source of the liveness flapping). A
    stored start time lets the liveness check reject a recycled pid that
    doesn't match. Best-effort — psutil may be absent in a minimal hook env,
    or the process may already have exited.
    """
    try:
        import psutil

        return psutil.Process(pid).create_time()
    except Exception:
        return None


def archive_stale_plans() -> list:
    """
    Archive plan files whose goals are complete.

    Scans ~/.claude/plans/ for .md files, extracts goal_id from content,
    checks if goal is complete, and moves to archive if so.

    Returns list of archived plan names.
    """
    plans_dir = Path.home() / ".claude" / "plans"
    archive_dir = plans_dir / "archive"

    if not plans_dir.exists():
        return []

    archived = []
    goal_id_pattern = re.compile(r"\*\*Goal ID:\*\*\s*`([a-f0-9-]+)`")

    for plan_file in plans_dir.glob("*.md"):
        if plan_file.name.startswith("."):
            continue

        try:
            content = plan_file.read_text()

            # Extract goal_id if present
            match = goal_id_pattern.search(content)
            if not match:
                continue

            goal_id = match.group(1)

            # Check if goal exists and is complete
            result = subprocess.run(
                ["empirica", "goals-progress", "--goal-id", goal_id, "--output", "json"],
                capture_output=True,
                text=True,
                timeout=5,
            )

            if result.returncode == 0:
                try:
                    goal_data = json.loads(result.stdout)
                    status = goal_data.get("status", "")
                    completion_pct = goal_data.get("completion_percentage", 0)

                    # Archive if completed or all subtasks done
                    if status == "completed" or completion_pct >= 100:
                        archive_dir.mkdir(parents=True, exist_ok=True)
                        dest = archive_dir / plan_file.name
                        shutil.move(str(plan_file), str(dest))
                        archived.append(plan_file.name)
                except json.JSONDecodeError:
                    pass
        except Exception:
            continue

    return archived


def _create_empirica_session(
    ai_id: str, env: dict, project_id: str | None = None, host_session_id: str | None = None
) -> tuple:
    """Run session-create CLI command and return (session_id, error).

    When ``project_id`` is a validated canonical UUID it is passed explicitly as
    ``--project-id`` so session-create does NOT re-resolve the project from its
    context-file chain (which can pick a stale global active_work.json and bind
    the session to the wrong project — split-brain persistence). Omitted when
    None, preserving the resolver fallback for unregistered projects.

    Returns (session_id, None) on success, (None, error_msg) on failure.
    """
    cmd = ["empirica", "session-create", "--ai-id", ai_id, "--output", "json"]
    if project_id:
        cmd += ["--project-id", project_id]
    if (
        host_session_id
    ):  # the hook payload's id: codex's thread id has no CLAUDE_CODE_SESSION_ID to be read from (62d369b7)
        cmd += ["--host-session-id", host_session_id]
    create_cmd = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
    )
    if create_cmd.returncode != 0:
        return None, f"session-create failed: {create_cmd.stderr}"
    create_output = json.loads(create_cmd.stdout)
    session_id = create_output.get("session_id")
    if not session_id:
        return None, "session-create returned no session_id"
    return session_id, None


def _run_bootstrap(session_id: str, env: dict) -> tuple:
    """Run project-bootstrap and return (bootstrap_data, project_context).

    Returns parsed bootstrap output and extracted context tuple.
    """
    bootstrap_cmd = subprocess.run(
        ["empirica", "project-bootstrap", "--session-id", session_id, "--output", "json"],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    if bootstrap_cmd.returncode != 0:
        return None, None
    try:
        bootstrap_data = json.loads(bootstrap_cmd.stdout)
        # `project-bootstrap --output json` nests goals, findings and unknowns under `breadcrumbs`
        # (top level: breadcrumbs, ok, project_id, project_name, project_skills). Reading them from the top
        # level always found nothing, so every session start printed "(No context loaded)" (ecodex, David).
        # A payload that really carries them at the top level still reads.
        source = bootstrap_data.get("breadcrumbs")
        if not isinstance(source, dict):
            source = bootstrap_data
        project_context = {
            "goals": (source.get("goals") or [])[:3],
            "findings": (source.get("findings") or [])[:5],
            "unknowns": (source.get("unknowns") or [])[:5],
            "due": source.get("due") or [],
            "workload": source.get("workload") or [],
            # The whole contract, rendered under a token budget by lib/context_render (goal 2e686e79): the three lists
            # above are kept for the context budget and older callers.
            "breadcrumbs": source,
        }
        return bootstrap_data, project_context
    except json.JSONDecodeError:
        return {"raw": bootstrap_cmd.stdout[:500]}, None


def _local_artifact_ids(finding_ids, unknown_ids) -> set:
    """Return the subset of the given artifact ids whose visibility='local'.

    ``local`` is a no-egress tier: its content must never be sent to cortex.
    Reads the project-local sessions.db (cwd is the project root at
    session-init) to classify the breadcrumb ids, which don't carry visibility.

    Fail-CLOSED: if visibility can't be determined (no db, query error), treat
    ALL provided ids as local and withhold them — a leaked local artifact is
    worse than a skipped (redundant, POSTFLIGHT also syncs) session-init push.
    """
    fids = [i for i in (finding_ids or []) if i]
    uids = [i for i in (unknown_ids or []) if i]
    if not fids and not uids:
        return set()
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        local: set = set()
        try:
            for _tbl, _ids in (("project_findings", fids), ("project_unknowns", uids)):
                if not _ids:
                    continue
                _ph = ",".join("?" * len(_ids))
                _rows = db.conn.execute(
                    f"SELECT id FROM {_tbl} WHERE id IN ({_ph}) AND COALESCE(visibility, 'local') = 'local'",
                    tuple(_ids),
                ).fetchall()
                local.update(r[0] for r in _rows)
        finally:
            db.close()
        return local
    except Exception:
        return set(fids) | set(uids)  # fail-closed — withhold rather than leak


def _build_cortex_sync_delta(bootstrap_data) -> dict:
    """Extract sync delta from bootstrap breadcrumbs for Cortex remote sync.

    Excludes visibility=local artifacts — 'local' is a no-egress tier: its
    content never leaves the machine. Default 'shared' + 'public' still sync.
    """
    delta = {}
    if not isinstance(bootstrap_data, dict):
        return delta
    breadcrumbs = bootstrap_data.get("breadcrumbs", {})
    if breadcrumbs:
        _findings = breadcrumbs.get("findings", [])[:10]
        _unknowns = breadcrumbs.get("unknowns", [])[:5]
        _local = _local_artifact_ids(
            [f.get("id") for f in _findings],
            [u.get("id") for u in _unknowns],
        )
        delta["findings"] = [
            {"finding": f.get("finding", ""), "impact": f.get("impact", 0.5)}
            for f in _findings
            if f.get("id") not in _local
        ]
        delta["unknowns"] = [{"unknown": u.get("unknown", "")} for u in _unknowns if u.get("id") not in _local]
    return delta


def _load_user_profile() -> dict:
    """Load user profile from workflow-protocol.yaml for Cortex sync."""
    user_profile = {"name": "unknown", "role": "member", "domains": []}
    try:
        wp_path = Path.cwd() / "workflow-protocol.yaml"
        if not wp_path.exists():
            wp_path = Path.home() / ".empirica" / "workflow-protocol.yaml"
        if wp_path.exists():
            import yaml

            with open(wp_path) as wp_f:
                wp = yaml.safe_load(wp_f)
            if wp:
                up = wp.get("user_profile", {})
                user_profile["name"] = up.get("name", "unknown")
                user_profile["role"] = up.get("role", "member")
                domains = wp.get("domains", {})
                user_profile["domains"] = domains.get("expert", [])[:5]
    except Exception:
        pass
    return user_profile


def _write_cortex_cache(sync_result: dict, sync_project_id: str) -> dict:
    """Write Cortex remote cache and return sync summary dict."""
    import time as _sync_time

    _suffix = ""
    _tmux = os.environ.get("TMUX_PANE")
    if _tmux:
        _suffix = f"_tmux_{_tmux.lstrip('%')}"
    else:
        _term = os.environ.get("TERM_SESSION_ID") or os.environ.get("WINDOWID") or ""
        if _term:
            _suffix = f"_term_{_term.replace('/', '_')}"

    cache_file = Path.home() / ".empirica" / f"cortex_remote_cache{_suffix}.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_file, "w") as cf:
        json.dump(
            {
                "timestamp": _sync_time.time(),
                "project_id": sync_project_id,
                "cross_domain_context": sync_result.get("cross_domain_context", []),
                "synced_artifacts": sync_result.get("synced_artifacts", 0),
            },
            cf,
        )

    return {
        "ok": True,
        "synced": sync_result.get("synced_artifacts", 0),
        "cross_domain": len(sync_result.get("cross_domain_context", [])),
    }


def _resolve_cortex_creds() -> tuple[str, str]:
    """Resolve Cortex (api_key, url) via credentials_loader — the same path
    the listener uses — so credentials.yaml is the single source of truth.

    Was raw os.environ.get before; the 2026-05-28 listener-deaf incident
    showed why env-direct reads are fragile: a revoked CORTEX_API_KEY in
    ~/.bashrc got imported into systemd --user and 401'd every poll for 10
    days. The .bashrc exports were removed in the same change, so with no env
    override get_cortex_config() falls through to the file. (Note:
    get_cortex_config remains env-first by design for fleet escape-hatch; a
    separate goal tracks hardening that precedence / warning on env-vs-file
    mismatch.) Falls back to raw env only if the loader import fails."""
    try:
        from empirica.config.credentials_loader import get_credentials_loader

        # Either credential. An api_key-only read meant this never ran on a seat
        # authenticated by `empirica auth login` — silently, since the caller
        # returns early with no log.
        from empirica.core.auth.cortex_oauth import cortex_bearer

        resolved = cortex_bearer(get_credentials_loader())
        key, url = resolved.get("bearer") or "", resolved.get("url") or ""
        if key and url:
            return key, url
    except Exception:
        pass
    return "", ""  # OAuth only: no raw key fallback (goal 739e47b2)


_SOURCE_SYNC_MIN_INTERVAL = 900  # seconds between two syncs of one practice's shared bodies


def _start_source_sync(project_root, *, now=None, which=shutil.which, popen=subprocess.Popen) -> str:
    """Start the practice's shared-body sync as one detached child, at most every 15 minutes (David 2026-12-21: shared sources
    reach Cortex by themselves, replace-stale, retries and what Cortex asks for, never the old backlog: that is
    `empirica sources-reconcile --sync-bodies`). Cheap and safe on the session's path: a stat, one read-only query, one Popen that
    is never waited for; the stamp is written BEFORE the spawn so two sessions starting together do not both start one. Returns
    why it did or did not (for the tests); never raises."""
    try:
        if not project_root:
            return "no practice"
        root = Path(project_root)
        store = root / ".empirica" / "sessions" / "sessions.db"
        if not store.exists():
            return "no store"
        stamp = root / ".empirica" / "source_sync.stamp"
        moment = time.time() if now is None else now
        if stamp.exists() and moment - stamp.stat().st_mtime < _SOURCE_SYNC_MIN_INTERVAL:
            return "not due"
        import sqlite3

        conn = sqlite3.connect(f"file:{store}?mode=ro", uri=True, timeout=2)
        try:
            shared = conn.execute(
                "SELECT 1 FROM epistemic_sources WHERE cortex_uuid IS NOT NULL AND visibility IN ('shared', 'public', 'people') "
                "AND COALESCE(archived, 0) = 0 LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        if not shared:
            return "no shared sources"
        exe = which("empirica")
        if not exe:
            return "no cli"
        stamp.touch()
        if now is not None:
            os.utime(stamp, (now, now))
        popen(
            [exe, "sources-reconcile", "--sync-bodies", "--output", "json"],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return "started"
    except Exception:
        return "error"


def _cortex_remote_sync(result: dict) -> None:
    """Pull cross-domain context from Cortex at session start.

    Graceful degradation — if Cortex unavailable, session continues normally.
    """
    cortex_api_key, cortex_url = _resolve_cortex_creds()
    if not (cortex_api_key and cortex_url):
        return

    import urllib.request

    bootstrap_data = result.get("bootstrap_output", {})
    delta = _build_cortex_sync_delta(bootstrap_data)

    sync_project_id = ""
    if isinstance(bootstrap_data, dict):
        sync_project_id = bootstrap_data.get("project_id", "")

    user_profile = _load_user_profile()

    payload = json.dumps(
        {
            "project_id": sync_project_id,
            "user_profile_summary": user_profile,
            "delta": delta,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{cortex_url.rstrip('/')}/v1/sync",
        data=payload,
        headers={
            "Authorization": f"Bearer {cortex_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=10) as resp:
        sync_result = json.loads(resp.read())

    if sync_result.get("ok"):
        result["cortex_sync"] = _write_cortex_cache(sync_result, sync_project_id)


_PROJECT_ID_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def _lookup_project_id_by_trajectory(project_root: str | Path | None) -> str | None:
    """Resolve the canonical project UUID from workspace.db global_projects by
    trajectory_path, tolerating BOTH stored forms: ``<root>`` and
    ``<root>/.empirica``.

    workspace.db is populated by paths that disagree on the form: project-init /
    workspace_init store ``<root>/.empirica`` while projects-discover
    (project_commands) stores the bare ``<root>``. Read paths elsewhere already
    normalize both; the session-init healers historically did a single
    exact-match on ``<root>/.empirica`` and silently missed rows stored as
    ``<root>`` — defeating the ghost-project_id heal (split-brain persistence,
    Franci/NLE, verified 2026-07-18). Query both forms.

    Returns the UUID string, or None when the path is not registered.
    """
    if not project_root:
        return None
    try:
        from empirica.utils.yaml_cache import shared_seat

        applies, own = shared_seat(project_root)
        if applies:
            # A shared practice (goal c4714d29): this path's workspace.db row may still be another member's id, so the
            # answer is this clone's own copy, or nothing before it has one.
            return own
    except Exception:
        pass
    try:
        import sqlite3

        ws_db = Path.home() / ".empirica" / "workspace" / "workspace.db"
        if not ws_db.exists():
            return None
        root = Path(project_root)
        candidates = (str(root / ".empirica"), str(root))
        conn = sqlite3.connect(str(ws_db))
        try:
            cursor = conn.execute(
                "SELECT id FROM global_projects WHERE trajectory_path IN (?, ?)",
                candidates,
            )
            row = cursor.fetchone()
        finally:
            conn.close()
        return row[0] if row else None
    except Exception as e:
        print(f"session-init: trajectory lookup skipped ({type(e).__name__}: {e})", file=sys.stderr)
        return None


def _resolve_canonical_project_id_for_root(project_root: str | Path | None) -> str | None:
    """Best-effort canonical project UUID for an already-validated project_root.

    Used to pin the session's project_id EXPLICITLY at creation (session-create
    ``--project-id``) instead of letting session-create re-resolve it — the
    re-resolution path could pick a stale global active_work.json and bind the
    session to the wrong project while the UI showed the right one (split-brain).

    Precedence:
      1. .empirica/project.yaml project_id when UUID-shaped (canonical declared
         identity; project-init heals it to a UUID).
      2. workspace.db global_projects trajectory_path (both forms).

    Returns None when neither yields a UUID — the caller then omits
    ``--project-id`` and session-create falls back to its (now headless-gated)
    resolver chain.
    """
    if not project_root:
        return None
    try:
        import yaml

        project_yaml = Path(project_root) / ".empirica" / "project.yaml"
        if project_yaml.exists():
            from empirica.utils.yaml_cache import with_person_overlay

            cfg = yaml.safe_load(project_yaml.read_text()) or {}
            # This clone's own copy in a shared repo (goal c4714d29): never pin a member's session to another's copy.
            cfg = with_person_overlay(cfg, project_yaml.parent) if isinstance(cfg, dict) else {}
            pid = (cfg.get("project_id") or "").strip()
            if _PROJECT_ID_UUID_RE.match(pid):
                return pid
    except Exception:
        pass
    return _lookup_project_id_by_trajectory(project_root)


def _resolve_ai_id_for_session(project_root: str | Path | None) -> str:
    """Resolve the canonical ai_id at session-init time.

    Resolution precedence (anchor model — see docs/architecture/AI_ID_AS_ANCHOR.md):
      1. EMPIRICA_AI_ID env var (explicit override; preserved for harnesses that
         pass it in their launch config — codex/Kimi/ecodex-lab pattern)
      2. .empirica/project.yaml `ai_id` field (the canonical declared
         practitioner — what every consumer surface already reads)
      3. basename(project_root) (canonical anchor; empirica- prefix KEPT
         per the 1.11.x strict-canonical decision)
      4. 'claude-code' with stderr warning (final fallback — surfaces
         silent identity-misattribution that previously rode unseen)

    Non-CC harnesses (codex, Kimi, ecodex-lab) report as their declared
    practitioner via project.yaml. Prevents the silent 'every non-CC session
    stamped as claude-code' mesh-identity bug (ecodex prop_vwmutw7nu).
    """
    env_override = os.environ.get("EMPIRICA_AI_ID", "").strip()
    if env_override:
        return env_override

    if project_root:
        try:
            import yaml

            proj_yaml = Path(project_root) / ".empirica" / "project.yaml"
            if proj_yaml.exists():
                cfg = yaml.safe_load(proj_yaml.read_text()) or {}
                declared = cfg.get("ai_id")
                if declared:
                    return str(declared)
        except Exception as exc:
            print(
                f"session-init: project.yaml ai_id read failed ({exc}); falling back to basename",
                file=sys.stderr,
            )

        basename = Path(project_root).name
        if basename:
            return basename

    print(
        "session-init: ai_id unresolvable (no EMPIRICA_AI_ID env, no "
        "project.yaml ai_id field, no project basename) — defaulting to "
        "'claude-code'. This will misattribute mesh identity for non-CC "
        "harnesses; set EMPIRICA_AI_ID or run 'empirica project-init'.",
        file=sys.stderr,
    )
    return "claude-code"


def _heal_project_yaml_ai_id_at_init(project_root: str | None) -> None:
    """Validate-and-heal .empirica/project.yaml ai_id at session-init.

    Post-strict-canonical (1.11.x) the canonical ai_id IS the exact
    project basename — the `empirica-` prefix is KEPT. Legacy
    project.yamls written before the strict-canonical decision may
    still carry the stripped form (e.g. `ai_id: extension` instead of
    `ai_id: empirica-extension`). Cortex's strict-canonical addressing
    bounces those as `delivery_failed`.

    Heal rule (conservative):
      - if ai_id matches basename → no-op (already canonical)
      - if ai_id matches basename.removeprefix('empirica-') AND that
        differs from basename → heal to basename (known stripped form)
      - any other value → leave alone (custom provisioned, ecodex
        sandbox identity, etc. — don't second-guess)
      - ai_id absent → leave alone (project-init handles that case)

    Non-fatal — logs to stderr on issue, never blocks session boot.
    Pairs with the (empirica-)? Monitor-grep transition-compat regex
    in cockpit_commands.py; once installed practices migrate, that
    regex can be tightened to exact-match.
    """
    if not project_root:
        return
    try:
        import yaml

        project_yaml = Path(project_root) / ".empirica" / "project.yaml"
        if not project_yaml.exists():
            return
        cfg = yaml.safe_load(project_yaml.read_text()) or {}
        current = cfg.get("ai_id")
        if not current:
            return  # absent — don't auto-introduce, let project-init handle it
        canonical = Path(project_root).name
        if not canonical:
            return  # defensive — empty basename, nothing to heal toward
        if current == canonical:
            return  # already canonical
        stripped = canonical.removeprefix("empirica-")
        if stripped == canonical:
            return  # no prefix to strip — can't be a stripped-legacy value
        if current != stripped:
            return  # not a known legacy form — leave alone (custom provisioner)

        # Heal: stripped → canonical
        cfg["ai_id"] = canonical
        project_yaml.write_text(yaml.safe_dump(cfg, sort_keys=False))
        print(
            f"session-init: healed project.yaml ai_id {current!r} → {canonical!r} (stripped-prefix legacy)",
            file=sys.stderr,
        )
    except Exception as e:
        print(
            f"session-init: project.yaml ai_id heal skipped ({e})",
            file=sys.stderr,
        )


def _heal_project_yaml_project_id_at_init(project_root: str | None) -> None:
    """Validate-and-heal .empirica/project.yaml project_id at session-init.

    Legacy projects init'd before project-init switched to UUIDs have
    project_id=<slug> (e.g. "empirica", "empirica-outreach") instead
    of the canonical workspace.db UUID. This causes mismatches in any
    code that reads project.yaml directly — including doctor's
    check_project_drift (which compares against /v1/users/me/projects
    UUIDs and naturally fails on a slug).

    Heal: look up the canonical UUID via workspace.db
    global_projects.trajectory_path (same key the session-id healer
    uses) and rewrite yaml. Idempotent — no-op when yaml already has
    a UUID-shape value.

    Non-fatal — logs to stderr on issue, never blocks session boot.
    """
    if not project_root:
        return
    try:
        import yaml

        project_yaml = Path(project_root) / ".empirica" / "project.yaml"
        if not project_yaml.exists():
            return
        cfg = yaml.safe_load(project_yaml.read_text()) or {}
        from empirica.utils.yaml_cache import is_shared_repo

        if is_shared_repo(cfg):
            return  # the top-level id may be another member's; each clone records its own copy (goal c4714d29)
        current = cfg.get("project_id", "") or ""
        if _PROJECT_ID_UUID_RE.match(current):
            return  # already UUID-shaped — nothing to do

        # Look up canonical UUID via workspace.db trajectory_path (both forms).
        canonical_uuid = _lookup_project_id_by_trajectory(project_root)
        if not canonical_uuid:
            return  # not registered — leave alone, never guess
        if canonical_uuid == current:
            return  # already matches (defensive — UUID regex should've caught)

        # Atomic rewrite — preserve key order via sort_keys=False
        cfg["project_id"] = canonical_uuid
        project_yaml.write_text(yaml.safe_dump(cfg, sort_keys=False))
        print(
            f"session-init: healed project.yaml project_id {current!r} → {canonical_uuid[:8]}… (slug-shape legacy)",
            file=sys.stderr,
        )
    except Exception as e:
        print(f"session-init: project.yaml heal skipped ({type(e).__name__}: {e})", file=sys.stderr)


def _heal_session_project_id_at_init(session_id: str, project_root: str | None) -> str | None:
    """Validate-and-heal session.project_id at session-init boundary.

    Mirrors post-compact._auto_heal_session's stage 2 — catches the
    ghost-project_id pattern when session-create returned a session
    bound to a stale project (cross-project --resume, ambiguous
    folder_name match, tmux pane reuse). Cwd is reliable here because
    session-init already os.chdir'd to project_root before this runs.

    Returns the heal status ("healed" | "ok" | "missing"), or None when no
    authoritative check could run (no session/root, or unregistered path). A
    "healed" result means the session was bound to the WRONG project at creation
    — the caller elevates that to a loud split-brain signal.

    Non-fatal — logs to stderr on issue, never blocks session boot.
    """
    if not session_id or not project_root:
        return None
    try:
        from empirica.utils.yaml_cache import shared_seat

        if shared_seat(project_root)[0]:
            # A shared practice: the row names this clone's own copy, or nothing before it has one (goal c4714d29).
            from empirica.cli.command_handlers._workflow_shared import correct_session_binding

            correct_session_binding(session_id)
            return None
    except Exception:
        pass
    try:
        expected_project_id = _lookup_project_id_by_trajectory(project_root)
        if not expected_project_id:
            return None  # path not registered — leave alone, never guess

        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            status = db.heal_session_project_id(
                session_id=session_id,
                expected_project_id=expected_project_id,
            )
        finally:
            db.close()
        if status == "healed":
            print(
                f"session-init: healed session {session_id[:8]} project_id "
                f"-> {expected_project_id[:8]} (ghost-project_id pattern)",
                file=sys.stderr,
            )
        return status
    except Exception as e:
        print(f"session-init: project_id heal skipped ({type(e).__name__}: {e})", file=sys.stderr)


def _heal_mesh_metadata_at_init(project_root: str | None) -> None:
    """Backfill mesh tenant metadata into .empirica/project.yaml at session-init.

    Projects init'd before the strict-canonical seat era have an ``ai_id`` but
    none of {org_id, tenant_slug, mesh_id_prefix, canonical_seat}. Without
    ``canonical_seat``, ``cortex_session_init`` cannot pick a seat for a
    multi-practice api_key (returns ``multi_project_no_seat``) and every mesh
    send must hand-compose ``source_claude``. This self-heals it: resolve the
    tenant metadata from cortex's ``/v1/users/me`` and persist it — which also
    composes the strict canonical 3-form seat (``org.tenant.project``) via
    ``compose_canonical_seat``.

    Read-only against cortex (a GET) — it never passes a ``seat`` to
    session_init, so it cannot trip the seat-param anti-spoof path. That
    (passing the composed seat) is the separate, cortex-phased Phase 2.

    Idempotent — the ``canonical_seat`` fast-path returns BEFORE any network
    call or heavy import, so the steady-state cost is a single yaml read.
    Non-fatal — degrades silently when cortex creds are absent (offline /
    un-onboarded) and never blocks session boot.
    """
    if not project_root:
        return
    try:
        import yaml

        project_yaml = Path(project_root) / ".empirica" / "project.yaml"
        if not project_yaml.exists():
            return
        cfg = yaml.safe_load(project_yaml.read_text()) or {}
        if not isinstance(cfg, dict):
            return
        from empirica.utils.yaml_cache import with_person_overlay

        cfg = with_person_overlay(cfg, project_yaml.parent)  # a seat in project.local.yaml (shared repo) counts
        # Idempotent fast-path: already seated → no import, no network.
        if cfg.get("canonical_seat"):
            return
        ai_id = cfg.get("ai_id")
        if not ai_id:
            return  # nothing to compose a seat from — leave alone, never guess

        # Backfill needed — resolve cortex creds.
        # Through the SHARED credential contract: OAuth-first with an api_key
        # fallback, skipping a key already recorded as terminally dead. A direct
        # `cfg["api_key"]` read sees none of that, so an OAuth-only seat looks
        # un-onboarded and this silently no-ops forever.
        from empirica.core.auth import cortex_bearer

        creds = cortex_bearer()
        cortex_url = creds.get("url")
        api_key = creds.get("bearer")
        if not (cortex_url and api_key):
            return  # offline / un-onboarded — silent no-op

        # Reuse setup-claude-code's REST + persist helpers (persist composes
        # canonical_seat). Lazy-imported only on the unhealed path.
        from empirica.cli.command_handlers.setup_claude_code import (
            _fetch_tenant_metadata,
            _persist_tenant_metadata,
        )

        metadata = _fetch_tenant_metadata(cortex_url, api_key)
        if not metadata or not metadata.get("mesh_id_prefix"):
            return  # can't compose a seat without the prefix — leave alone

        wrote = _persist_tenant_metadata(Path(project_root), **metadata)
        if wrote:
            from empirica.config.project_config_loader import compose_canonical_seat

            seat = compose_canonical_seat(
                mesh_id_prefix=metadata["mesh_id_prefix"],
                ai_id=ai_id,
            )
            print(
                f"session-init: backfilled project.yaml mesh metadata (canonical_seat={seat})",
                file=sys.stderr,
            )
    except Exception as e:
        print(f"session-init: mesh metadata backfill skipped ({type(e).__name__}: {e})", file=sys.stderr)


def create_session_and_bootstrap(ai_id: str, project_id: str | None = None, host_session_id: str | None = None) -> dict:
    """Create session + run bootstrap in sequence.

    ``project_id`` (the canonical UUID for the already-validated cwd project_root)
    is passed through to session-create as ``--project-id`` so the session is
    PINNED to the right project at creation instead of being re-resolved from a
    context-file chain that can pick a stale global active_work.json (split-brain
    persistence — Franci/NLE). None → session-create falls back to its resolver.

    Returns dict with session_id, bootstrap_output, error.
    Orchestrates: session creation, bootstrap, and optional Cortex sync.
    """
    result = {"session_id": None, "bootstrap_output": None, "project_context": None, "error": None}

    try:
        # Set EMPIRICA_CWD_RELIABLE=true because session-init already os.chdir'd
        # to the resolved project_root.
        env = {**os.environ, "EMPIRICA_CWD_RELIABLE": "true"}
        project_root = os.environ.get("PWD") or os.getcwd()

        # Step 1: Create session — pinned to the validated project_id when known.
        session_id, error = _create_empirica_session(ai_id, env, project_id, host_session_id)
        if error:
            result["error"] = error
            return result
        result["session_id"] = session_id

        # Step 1b: Heal session.project_id if session-create's resolution
        # bound to a stale project (ghost-project_id pattern). Idempotent.
        # A "healed" status means the session was created with the WRONG
        # project_id — the split-brain we now pin against. With Step-1 pinning
        # this should be "ok"/None in the normal path; a residual "healed" is a
        # fail-LOUD signal that resolver inputs are still contaminating creation.
        heal_status = _heal_session_project_id_at_init(session_id, project_root)
        if heal_status == "healed":
            print(
                f"session-init: ⚠ SPLIT-BRAIN CORRECTED — session {session_id[:8]} was "
                f"bound to the wrong project at creation and healed to the cwd's canonical "
                f"id. Persistence would otherwise have landed in the wrong project. "
                f"Investigate resolver inputs (stale ~/.empirica/active_work.json?).",
                file=sys.stderr,
            )
            result["split_brain_corrected"] = True

        # Step 1c: Heal .empirica/project.yaml project_id if it's a slug-shape
        # legacy value (pre-UUID project-init era). Idempotent.
        _heal_project_yaml_project_id_at_init(project_root)

        # Step 1d: Heal .empirica/project.yaml ai_id if it's a stripped-prefix
        # legacy value (pre-strict-canonical era, 1.11.x). Idempotent.
        _heal_project_yaml_ai_id_at_init(project_root)

        # Step 1e: Backfill mesh tenant metadata (canonical_seat etc.) for
        # ai_id-only project.yamls so cortex_session_init can seat a
        # multi-practice api_key. Idempotent + cortex-read-only (no seat is
        # passed here — that's the cortex-gated Phase 2).
        _heal_mesh_metadata_at_init(project_root)

        # Step 2: Run bootstrap
        bootstrap_data, project_context = _run_bootstrap(session_id, env)
        if bootstrap_data:
            result["bootstrap_output"] = bootstrap_data
        if project_context:
            result["project_context"] = project_context

        # Step 3: Cortex remote sync (optional, graceful degradation)
        try:
            _cortex_remote_sync(result)
        except Exception as e:  # the session continues; the failure is said, not swallowed (goal 4103d1b1)
            result["cortex_sync"] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:160]}"}
            print(f"empirica: Cortex sync at session start did not run ({type(e).__name__})", file=sys.stderr)

        # Step 4: shared sources reach Cortex by themselves (detached, rate-limited; the session never waits for it)
        _start_source_sync(project_root)

    except subprocess.TimeoutExpired:
        result["error"] = "Command timed out"
    except Exception as e:
        result["error"] = str(e)

    return result


def _workload_lines(ctx: dict) -> list[str]:
    """The workload's top actionable items not already under Due (goal 6d62b917); [] when there are none."""
    due_ids = {str(i.get("id")) for i in (ctx.get("due") or []) if isinstance(i, dict)}
    items = [i for i in (ctx.get("workload") or []) if isinstance(i, dict) and str(i.get("id")) not in due_ids][:5]
    if not items:
        return []
    lines = ["**Workload** (top actionable; `empirica goals-ready --workload` lists all, messages included):"]
    for i in items:
        tail = f" ({i.get('reason')})" if i.get("reason") else ""
        lines.append(f"  - {i.get('action')}: {i.get('kind')} {str(i.get('id'))[:8]} {i.get('title')}{tail}")
    return [*lines, ""]


def format_context(ctx: dict) -> str:
    """Format project context for prompt."""
    if not ctx:
        return "  (No context available)"

    parts = []
    due_head: list[str] = []
    if ctx.get("due"):
        try:  # the hook's interpreter can carry an older core than the `empirica` on PATH that produced ctx
            from empirica.data.due import ANSWERS, due_lines

            lines = [f"  - {line}" for line in due_lines(ctx["due"])]  # built first: a raise adds no half section
            parts.append(f"**Due** ({ANSWERS}; raise these before asking what to work on):")
            parts += lines
        except Exception:
            parts.append("**Due:**")
            parts += [
                f"  - {i.get('type')} {str(i.get('id'))[:8]} ({i.get('due_at')})"
                for i in ctx["due"]
                if isinstance(i, dict)
            ]
        parts.append("")
        due_head = list(parts)

    workload = _workload_lines(ctx)
    if workload:
        parts += workload
        due_head = list(parts)

    if isinstance(ctx.get("breadcrumbs"), dict):
        try:  # one renderer for the whole bootstrap contract, under a token budget (goal 2e686e79)
            from context_render import render

            # The Goals section stays beside the workload: it carries the planned, blocked and overflow goals the workload's
            # five places do not (1.18.4 sweep reverted dropping it: 'replaced by its weakest sample' again).
            return render(ctx["breadcrumbs"], head=due_head)
        except Exception:
            pass  # an older lib beside a newer hook: the short form below still reads

    if ctx.get("goals"):
        parts.append("**Active Goals:**")
        for g in ctx["goals"]:
            obj = g.get("objective", g) if isinstance(g, dict) else str(g)
            parts.append(f"  - {obj[:100]}")

    if ctx.get("findings"):
        parts.append("\n**Recent Findings:**")
        for f in ctx["findings"]:
            finding = f.get("finding", f) if isinstance(f, dict) else str(f)
            parts.append(f"  - {finding[:100]}")

    if ctx.get("unknowns"):
        parts.append("\n**Open Unknowns:**")
        for u in ctx["unknowns"]:
            unknown = u.get("unknown", u) if isinstance(u, dict) else str(u)
            parts.append(f"  - {unknown[:100]}")

    # `ctx` is a dict here, so the project resolved and bootstrap ran: empty lists mean there was nothing to
    # retrieve, which is a different statement from "no context" (None, handled above).
    return "\n".join(parts) if parts else "  (Project loaded; nothing retrieved: no goals, findings or unknowns yet)"


#: Set when this SessionStart was refused the instance pointer because another live claude owns it;
#: main() puts it in the context the model sees. A stderr line alone is not seen by the model.
_INSTANCE_CLASH_NOTICE = ""


def _with_clash_notice(context: str) -> str:
    """``context`` with what has to be read first in front of it: the instance-clash notice, when this start was refused the
    pointer, then Empirica's notices for the person.

    main() did this, but the resume and adoption paths build their own context and exit first, and
    `claude --continue` (the remedy the notice itself recommends) goes through the resume path, so the
    refusal reached stderr only and the model never saw it.
    """
    notices = _platform_notices_text()
    context = f"{notices}\n\n{context}" if notices else context
    return f"{_INSTANCE_CLASH_NOTICE}\n\n{context}" if _INSTANCE_CLASH_NOTICE else context


_PLATFORM_NOTICES = None  # the running fetch's result function, once _start_platform_notices has started one
_NOTICES_WAIT_FOR_SIGN_IN = False  # the stored sign-in had expired when this hook started


def _stored_cortex_sign_in() -> tuple[str, str]:
    """(token, url) of the stored sign-in while it is valid, else ("", url). Never renews it: that can take 15 s against a server
    that does not answer, and a renewal cut off when this hook ends would lose the sign-in."""
    from empirica.config.credentials_loader import CredentialsLoader
    from empirica.core.auth.cortex_oauth import preferred_practice_org
    from empirica.core.auth.credential_health import dead_reason

    loader = CredentialsLoader()  # a fresh one: another process may have renewed it since this hook began
    token = loader.cortex_access_token(refresh=None, org_id=preferred_practice_org(loader)) or ""
    return ("" if token and dead_reason(token) else token), loader.get_cortex_config().get("url") or ""


def _start_platform_notices() -> str:
    """Fetch Empirica's unread notices for the person (goal 356f79db) beside the rest of this hook, so the session does not wait
    for them. Not in a headless run: nobody reads it, and the text would end up in a script's output. Returns why it did or did
    not start; never raises."""
    global _PLATFORM_NOTICES, _NOTICES_WAIT_FOR_SIGN_IN
    _PLATFORM_NOTICES, _NOTICES_WAIT_FOR_SIGN_IN = None, False
    try:
        if _headless_run():
            return "headless"
        token, url = _stored_cortex_sign_in()
        if not url:
            return "no Cortex"
        if not token:
            _NOTICES_WAIT_FOR_SIGN_IN = True
            return "no valid sign-in"
        import empirica
        from empirica.core import platform_notices

        _PLATFORM_NOTICES = platform_notices.start(url, token, empirica.__version__)
        return "started"
    except Exception as e:
        return f"error: {type(e).__name__}"


def _platform_notices_text() -> str:
    """What the fetch brought, waiting at most half a second more; a second when it only starts now, because the rest of this hook
    has renewed the sign-in. A failure is one line on stderr, never the session's problem: the notice comes back next time."""
    wait = 0.5
    if _NOTICES_WAIT_FOR_SIGN_IN:
        _start_platform_notices()
        wait = 1.0
        if _PLATFORM_NOTICES is None:
            print(
                "empirica: Empirica's notices were not read at session start (no valid Cortex sign-in)", file=sys.stderr
            )
    if _PLATFORM_NOTICES is None:
        return ""
    text, why = _PLATFORM_NOTICES(wait)
    if why:
        print(f"empirica: Empirica's notices were not read at session start ({why})", file=sys.stderr)
    return text


def _foreign_owner_holds_pointer(
    instance_file: Path, instance_id: object, claude_session_id: str, project_path
) -> bool:
    """True when the pointer at ``instance_file`` belongs to another LIVE claude in another project.

    Records the notice main() shows the model. Never raises (a hook must not fail on this check).
    """
    global _INSTANCE_CLASH_NOTICE
    if not (instance_file.exists() and claude_session_id):
        return False
    try:
        from instance_clash import clash_notice, foreign_live_owner

        owner = foreign_live_owner(json.loads(instance_file.read_text()), claude_session_id, str(project_path))
        if not owner:
            return False
        _INSTANCE_CLASH_NOTICE = clash_notice(str(instance_id), owner, str(project_path))
        print(_INSTANCE_CLASH_NOTICE, file=sys.stderr)
        return True
    except Exception:
        return False


def _dormant_headless_run(ai_id: str | None) -> bool:
    """Practice states (spec v1.0, goal 512d7727). True when ``ai_id`` is dormant and this run is headless (claude -p, the
    SDK, an autonomy or cron run): it gets no bootstrap context. A person opening an interactive session in a dormant
    practice is 'a pane opened by hand', which promotes it to active, recorded with the reason. Never raises: a state that
    cannot be read is active."""
    if not ai_id:
        return False
    try:
        from empirica.core.practice_state import is_dormant, set_state

        if not is_dormant(ai_id):
            return False
        if _headless_run():
            return True
        set_state(ai_id, "active", reason="a session was opened here while it was dormant")
    except Exception:
        return False
    return False


def _headless_run() -> bool:
    """Whether this session is a headless run (`claude -p`, an SDK call) rather than the pane's interactive conversation.

    A headless run started inside a cockpit pane inherits the pane's instance id, and taking the instance pointer made
    `refresh` resume the headless run instead of the pane's conversation (1.14.23 sweep). Claude Code names its entrypoint
    in CLAUDE_CODE_ENTRYPOINT, but only when the variable is not already set, so `claude -p` started from VS Code keeps
    `claude-vscode` and every pane of a tmux server started by an SDK process inherits `sdk-*` (1.15.0 sweep H4). The
    claude process's own arguments decide instead: print mode carries -p/--print, and the SDKs start it with
    --input-format/--output-format, which only print mode takes (goal 92d57ee3). The entrypoint decides only when that
    process cannot be read.
    """
    found = _claude_argv()
    if found is not None:
        argv, exact = found
        at = _claude_index(argv, exact) or 0  # _claude_argv only returns argv with a claude word in it
        flags = argv[at + 1 :]  # after `claude`, or after `node …/claude`
        if not exact:  # ps joins the arguments with spaces: only the leading options are certainly options
            flags = flags[: next((i for i, a in enumerate(flags) if not a.startswith("-")), len(flags))]
        return any(
            a in ("-p", "--print") or a.startswith(("--print=", "--input-format", "--output-format")) for a in flags
        )
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk")


def _proc_args_and_parent(pid: int) -> tuple[list[str], int, bool] | None:
    """(argv, parent pid, exact) of a process: /proc on Linux (exact arguments), ps elsewhere (arguments joined by
    spaces, so not exact; -ww so a long command line is not cut); None when it cannot be read."""
    try:
        if Path("/proc").is_dir():
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").split("\0")
            stat = Path(f"/proc/{pid}/stat").read_text()
            return [a for a in argv if a], int(stat.rsplit(")", 1)[1].split()[1]), True
        out = subprocess.run(
            ["ps", "-ww", "-o", "ppid=", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, timeout=2
        ).stdout.strip()
        if not out:
            return None
        parent, _, args = out.partition(" ")
        return args.split(), int(parent), False
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _is_claude(arg: str) -> bool:
    """A claude executable or script: by path (spaces allowed in it), or by the first word of a renamed process."""
    return Path(arg).name == "claude" or Path(arg.split(" ")[0]).name == "claude" or "claude-code" in arg


def _claude_index(argv: list[str], exact: bool) -> int | None:
    """The index of the last word of the claude executable in argv: 0 for `claude …`, 1 for `node …/claude …`. ps joins
    arguments with spaces, so there a path with a space spans several words (`node /Users/J Doe/…/claude`), rejoined
    up to the first option (goal d6a5f502, third pass)."""
    for i, a in enumerate(argv[:2]):
        if _is_claude(a):
            return i
    if not exact and len(argv) > 2 and Path(argv[0]).name in ("node", "bun", "deno"):  # an interpreter running claude
        end = min(next((i for i, a in enumerate(argv) if i > 0 and a.startswith("-")), len(argv)), 12)
        for k in range(2, end):
            if _is_claude(" ".join(argv[1 : k + 1])):
                return k
    return None


def _claude_argv() -> tuple[list[str], bool] | None:
    """(arguments, exact) of the claude process this hook runs under: the hook's parent, or a few levels up when a shell
    stands between them. None when no ancestor within three levels looks like claude. A process that renamed itself
    (`claude bg-spare`) counts by its first word."""
    pid = os.getppid()
    for _ in range(3):
        found = _proc_args_and_parent(pid)
        if found is None:
            return None
        argv, parent, exact = found
        if _claude_index(argv, exact) is not None:
            return argv, exact
        if parent <= 1:
            return None
        pid = parent
    return None


def _write_instance_projects(project_path: str, claude_session_id: str, empirica_session_id: str) -> bool:
    """
    Write instance isolation files. Establishes linkage between Claude's
    conversation ID and the Empirica session — critical for project-switch,
    statusline, and sentinel to work correctly.

    Works with or without tmux. Falls back to TTY or 'default' instance.
    """
    try:
        instance_id = get_instance_id()
        instance_dir = Path.home() / ".empirica" / "instance_projects"
        instance_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        instance_file = instance_dir / f"{instance_id}.json"

        # Another LIVE claude, in another project, already owns this instance id: do not take its
        # pointer over. The guard below looked for an open transaction in THIS session's project
        # directory, where the owner's transaction cannot be, so it never fired (nle took core's
        # pointer on 2026-09-29, 10-01 and 10-02). Our own session-keyed active_work is still
        # written below; only the shared instance pointer is left alone.
        keep_owner_pointer = (
            _foreign_owner_holds_pointer(instance_file, instance_id, claude_session_id, project_path) or _headless_run()
        )

        # Get TTY key if available
        tty_key = None
        try:
            tty_path = os.ttyname(sys.stdin.fileno())
            tty_key = tty_path.replace("/", "-").lstrip("-")
        except Exception:
            pass

        # Check if another Claude session owns this pane with an open transaction
        # Don't overwrite if they have active work — causes resolver warnings
        if instance_file.exists() and claude_session_id:
            try:
                with open(instance_file) as f:
                    existing = json.load(f)
                existing_claude_id = existing.get("claude_session_id")
                if existing_claude_id and existing_claude_id != claude_session_id:
                    # Different Claude session — check for open transaction
                    from project_resolver import _get_instance_suffix

                    suffix = _get_instance_suffix()
                    tx_file = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"
                    if tx_file.exists():
                        with open(tx_file) as tx_f:
                            tx_data = json.load(tx_f)
                        if tx_data.get("status") == "open" and tx_data.get("session_id") == existing.get(
                            "empirica_session_id"
                        ):
                            print(
                                f"Warning: Pane {instance_id} has open transaction from another session ({existing_claude_id[:8]}). Not overwriting.",
                                file=sys.stderr,
                            )
                            return True  # Don't overwrite, but don't fail
            except Exception:
                pass  # If check fails, proceed with overwrite

        instance_data = {
            "project_path": project_path,
            "tty_key": tty_key,
            "claude_session_id": claude_session_id,
            "empirica_session_id": empirica_session_id,
            "instance_id": instance_id,
            "timestamp": datetime.now().isoformat(),
            # PIDs captured here so `empirica instance kill <id>` can reach
            # non-tmux instances by signal. ppid is the Claude Code parent;
            # pid is this hook process (short-lived, usually dead by query time).
            "pid": os.getpid(),
            "ppid": os.getppid(),
            # Start time of the Claude parent, so liveness can reject a recycled
            # ppid number (the flapping guard). Re-stamped every SessionStart
            # (incl. `--resume`), keeping the captured pid current.
            "ppid_create_time": _proc_create_time(os.getppid()),
        }
        if not keep_owner_pointer:
            with open(instance_file, "w") as f:
                json.dump(instance_data, f, indent=2)
            os.chmod(instance_file, 0o600)

        # Write session-specific active_work file (with claude_session_id suffix)
        folder_name = Path(project_path).name
        active_work_data = {
            "project_path": project_path,
            "folder_name": folder_name,
            "claude_session_id": claude_session_id,
            "empirica_session_id": empirica_session_id,
            "source": "session-init",
            "timestamp": datetime.now().isoformat(),
            "timestamp_epoch": datetime.now().timestamp(),
        }

        if claude_session_id:
            active_work_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
            with open(active_work_file, "w") as f:
                json.dump(active_work_data, f, indent=2)
            os.chmod(active_work_file, 0o600)

        # Generic active_work.json only in headless mode (no terminal identity)
        # In interactive mode, instance_projects + active_work_{uuid} handle everything
        if not instance_id and not claude_session_id:
            generic_file = Path.home() / ".empirica" / "active_work.json"
            with open(generic_file, "w") as f:
                json.dump(active_work_data, f, indent=2)
            os.chmod(generic_file, 0o600)

        # Also write claude_session_id to TTY session file if available.
        # CLI commands (session-create) write TTY session but WITHOUT claude_session_id
        # because they don't have access to it. Hooks DO have it from stdin.
        # Without this, project-switch via Bash tool can't reverse-lookup instance_id.
        if tty_key and claude_session_id:
            tty_sessions_dir = Path.home() / ".empirica" / "tty_sessions"
            tty_sessions_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            tty_session_file = tty_sessions_dir / f"{tty_key}.json"

            # Read existing data (session-create may have written it already)
            tty_data = {}
            if tty_session_file.exists():
                try:
                    with open(tty_session_file) as f:
                        tty_data = json.load(f)
                except Exception:
                    pass

            # Update with claude_session_id and instance_id (preserving other fields)
            tty_data["claude_session_id"] = claude_session_id
            tty_data["instance_id"] = instance_id
            tty_data["project_path"] = project_path
            tty_data["empirica_session_id"] = empirica_session_id
            tty_data["tty_key"] = tty_key
            tty_data["timestamp"] = datetime.now().isoformat()
            tty_data["pid"] = os.getpid()
            tty_data["ppid"] = os.getppid()
            tty_data["ppid_create_time"] = _proc_create_time(os.getppid())

            with open(tty_session_file, "w") as f:
                json.dump(tty_data, f, indent=2)
            os.chmod(tty_session_file, 0o600)

        return True
    except Exception as e:
        print(f"Warning: Failed to write instance_projects: {e}", file=sys.stderr)
        return False


def _session_state_in_store(project_root: Path, session_id: str) -> str | None:
    """'open', 'ended' or 'missing' for ``session_id`` in this practice's store; None when the store cannot be read (the
    caller then keeps the old behaviour, so a locked store never blocks a start). A pointer file can outlive its session:
    a codex thread resumed into a July session of another thread that no store held (goal 62d369b7)."""
    import sqlite3

    db = project_root / ".empirica" / "sessions" / "sessions.db"
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
        try:
            row = conn.execute("SELECT end_time FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if row is None:
        return "missing"
    return "open" if row[0] is None else "ended"


def _check_active_work_file(claude_session_id: str, project_root: Path | None = None) -> dict:
    """Check active_work_{uuid} file for existing session (fastest lookup). Its session must still be in this practice's
    store: a stale binding written by an earlier wrong resume is not followed again."""
    active_work_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
    if not active_work_file.exists():
        return {}
    try:
        with open(active_work_file) as f:
            data = json.load(f)
        session_id = data.get("empirica_session_id")
        if session_id:
            if project_root is not None and _session_state_in_store(project_root, session_id) == "missing":
                print(
                    f"Resume: {active_work_file.name} names {session_id[:8]}, which this practice's store does not hold; not resuming it",
                    file=sys.stderr,
                )
                return {}
            return {"session_id": session_id, "source": "active_work"}
    except Exception:
        pass
    return {}


def _check_active_session_files(project_root: Path, claude_session_id: str | None = None) -> dict:
    """An active_session file for this practice whose session this conversation may resume.

    This conversation's own file first, then this terminal's (Claude Code keys them by tmux pane or tty, not by
    conversation), and only when its session is in this practice's store and open. Any other file is another
    conversation's or another pane's: the first match of any key bound a resumed codex thread to another thread's July
    session that no store held (goal 62d369b7), and a pane to its neighbour's open session (1.20.0 sweep)."""
    home = Path.home() / ".empirica"
    own = home / f"active_session_{claude_session_id}" if claude_session_id else None
    try:
        instance = get_instance_id()
    except Exception:
        instance = None
    terminal = home / f"active_session_{instance}" if instance else None
    candidates = [f for f in (own, terminal) if f is not None and f.exists()]
    for as_file in dict.fromkeys(candidates):
        try:
            with open(as_file) as f:
                data = json.load(f)
            if data.get("project_path") != str(project_root):
                continue
            session_id = data.get("session_id")
            if not session_id:
                continue
            state = _session_state_in_store(project_root, session_id)
            if state in ("missing", "ended"):
                continue
            return {"session_id": session_id, "source": "active_session"}
        except Exception:
            continue
    return {}


def _owner_is_alive(tx_data: dict, own_claude_session_id: str | None) -> bool:
    """Does a RUNNING claude other than this one own this transaction?

    A transaction records the claude session that opened it, and Claude Code keeps a file per running session
    (lib/instance_clash.live_claude_pid). This session's own transaction is not another's, however alive it is
    (a resume); one with no recorded owner, or whose owner is gone, is an orphan. Never raises.
    """
    owner = tx_data.get("claude_session_id")
    if not owner or owner == own_claude_session_id:
        return False
    try:
        return live_claude_pid(owner) is not None
    except Exception:
        return False


def _find_best_orphaned_transaction(empirica_dir: Path, own_claude_session_id: str | None = None) -> tuple:
    """Find the most recent open transaction file in .empirica dir that nobody else is running.

    Returns (tx_file, tx_data) or (None, None) if none found.
    """
    best_tx = None
    best_mtime = 0
    for tx_file in empirica_dir.glob("active_transaction*.json"):
        try:
            mtime = tx_file.stat().st_mtime
            if mtime <= best_mtime:
                continue
            with open(tx_file) as f:
                tx_data = json.load(f)
            if tx_data.get("status") == "open" and not _owner_is_alive(tx_data, own_claude_session_id):
                best_tx = (tx_file, tx_data)
                best_mtime = mtime
        except Exception:
            continue
    if best_tx:
        return best_tx
    return None, None


def _adopt_orphaned_transaction(project_root: Path, own_claude_session_id: str | None = None) -> dict:
    """Check for orphaned open transactions and re-key them to the new instance.

    After machine/terminal/tmux restart, instance-keyed files are stale but
    transaction files survive. Adopt and re-key them. A transaction whose owning
    claude session is still running is a sibling's, not an orphan: it is left where it is.
    """
    empirica_dir = project_root / ".empirica"
    if not empirica_dir.exists():
        return {}

    try:
        from project_resolver import _get_instance_suffix

        new_suffix = _get_instance_suffix()
    except ImportError:
        new_suffix = ""

    tx_file, tx_data = _find_best_orphaned_transaction(empirica_dir, own_claude_session_id)
    if not tx_file or not tx_data:
        return {}

    session_id = tx_data.get("session_id")
    if not session_id:
        return {}

    # Re-key the transaction file to the new instance suffix
    new_tx_file = empirica_dir / f"active_transaction{new_suffix}.json"
    if tx_file != new_tx_file:
        try:
            shutil.copy2(str(tx_file), str(new_tx_file))
            tx_file.unlink()
            print(
                f"Adopted orphaned transaction {tx_data.get('transaction_id', '?')[:8]}... -> new instance",
                file=sys.stderr,
            )
        except Exception as e:
            # Non-fatal, but not silent: the banner above already said
            # "Adopted", and without this line a failed move leaves the
            # transaction under the OLD suffix while the new instance is told
            # it holds one - partial success reported as success. stderr is the
            # channel the human reads at session start.
            print(
                f"  adoption of that transaction FAILED ({type(e).__name__}: {e}) - "
                f"it stays at {tx_file.name}; CHECK/POSTFLIGHT may not find it under this instance",
                file=sys.stderr,
            )
    return {"session_id": session_id, "source": "orphaned_transaction"}


def _detect_existing_session(claude_session_id: str, project_root: Path) -> dict:
    """Check if an Empirica session already exists for this conversation.

    Orchestrates a priority chain of lookups to avoid creating duplicates:
    1. active_work file (fastest)
    2. active_session files (scans all WINDOWIDs)
    3. orphaned transactions (re-keyed from previous instance)

    Returns dict with session_id if found, empty dict if not.
    """
    if not claude_session_id:
        return {}

    found = _check_active_work_file(claude_session_id, project_root)
    if found:
        return found

    found = _check_active_session_files(project_root, claude_session_id)
    if found:
        return found

    found = _adopt_orphaned_transaction(project_root, claude_session_id)
    if found:
        return found

    # There was a fourth step, `empirica session-list` looking for a status "active" it never prints: it matched nothing and
    # cost a CLI start (up to 10 s) on every new conversation, and matching would have bound the newest open session of
    # any conversation (1.20.0 sweep). This conversation's own pointers above are the only safe sources.
    return {}


def _try_cwd_adoption() -> tuple:
    """Attempt CWD-first adoption of an open transaction on startup.

    On startup, if CWD has an open transaction, adopt it. This is the common
    case after tmux restart. Open transactions are authoritative (KNOWN_ISSUES 11.26).

    Returns (project_root, adopted: bool).
    """
    cwd_root = _find_git_root() or Path.cwd()
    if not has_valid_db(cwd_root):
        return None, False
    empirica_dir = cwd_root / ".empirica"
    try:
        for tx_candidate in sorted(
            empirica_dir.glob("active_transaction*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            try:
                with open(tx_candidate) as f:
                    tx_data = json.load(f)
                if tx_data.get("status") == "open":
                    print(f"Adopted open transaction from CWD: {tx_candidate.name}", file=sys.stderr)
                    return cwd_root, True
            except Exception:
                continue
    except Exception:
        pass
    return None, False


def _prefer_cwd_on_startup(project_root, cwd_root, suffix, own_claude_session_id=None):
    """STARTUP EXCEPTION (ARCHITECTURE.md; KNOWN_ISSUES 11.26): on a fresh
    'startup' event the user's CWD is explicit intent and must override a
    stale instance-file binding left by a *different* conversation that
    reused this terminal/pane. Without this, pane reuse silently routes the
    new session into the previous occupant's project (the empirica-autonomy
    -> empirica-extension misroute, 2026-05-28).

    Guard: an OPEN transaction on the resolved project (this instance's
    suffix) is authoritative — a continuing loop or compact-rotation — so CWD
    never wins over it. Only override when CWD is itself a valid Empirica
    project, so launching from a non-project dir keeps the last project.

    Pure decision function (only side effect: reading the resolved project's
    transaction file). Returns the project_root to use. Tested directly by
    tests/test_open_transaction_guard.py.
    """
    try:
        if Path(cwd_root).resolve() == Path(project_root).resolve():
            return project_root  # already aligned — nothing to override
    except Exception:
        return project_root

    tx_file = Path(project_root) / ".empirica" / f"active_transaction{suffix}.json"
    try:
        if tx_file.exists():
            with open(tx_file) as f:
                tx = json.load(f)
            # Authoritative (11.26) means the CONTINUING loop: this session's own transaction. One owned by a
            # DIFFERENT claude session is not ours, alive or not (a brand-new startup cannot be continuing it); it is
            # that practice's to resume or adopt when someone starts there. Honouring it bound this session to the
            # wrong practice and the session row was written into that practice's database (NLE, reproduced in a
            # sandbox). A transaction with no recorded owner, or an unknown caller, keeps the old reading.
            owner = tx.get("claude_session_id")
            foreign = bool(owner and own_claude_session_id and owner != own_claude_session_id)
            if tx.get("status") == "open" and not foreign:
                return project_root
    except Exception:
        pass

    if has_valid_db(Path(cwd_root)):
        print(
            f"session-init: startup CWD intent overrides stale instance "
            f"binding ({Path(project_root).name} -> {Path(cwd_root).name})",
            file=sys.stderr,
        )
        return Path(cwd_root)
    return project_root


def _adopt_caller_identity(claude_session_id: str | None) -> None:
    """Tell every resolver who is calling: this SessionStart payload's claude session id.

    path_resolver lets a foreign-owned open transaction stop pinning a session to its project only when the caller's
    id (CLAUDE_CODE_SESSION_ID) is known, and a SessionStart hook did not carry it, so the stale practice's database
    kept winning and session-create wrote the new session there. The payload is authoritative about who is starting.
    """
    if claude_session_id:
        os.environ["CLAUDE_CODE_SESSION_ID"] = str(claude_session_id)


def _run_stale_cleanup(claude_session_id: str) -> int:
    """Opportunistic cleanup of stale instance_projects for dead tmux panes."""
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        removed = R.cleanup_stale_instances()
        removed += R.cleanup_stale_files(current_claude_session_id=claude_session_id)
        return removed
    except Exception:
        return 0


def _bootstrap_for_existing_session(session_id: str, project_root: Path) -> bool:
    """Run project-bootstrap for an existing/adopted session. Returns success."""
    try:
        bootstrap_cmd = subprocess.run(
            ["empirica", "project-bootstrap", "--session-id", session_id, "--output", "json"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(project_root),
        )
        return bootstrap_cmd.returncode == 0
    except Exception:
        return False


def _write_practitioner_presence(claude_session_id: str, ai_id: str, empirica_session_id: str) -> None:
    """Best-effort presence write/refresh, keyed on the durable claude_session_id.

    Stamps ``session_pid`` = ``os.getppid()`` (the harness parent — this hook is
    spawned by the harness, Claude Code or otherwise; ``getppid`` is already
    harness-agnostic). That pid is the daemon's liveness anchor: both
    ``refresh_live_presence`` and ``list_presence``'s pid-liveness override
    (``kill -0``) key off it to keep an alive-but-quiet session visible. Called on
    BOTH new-session init AND resume — on a harness resume (e.g. ``claude
    --resume``) the OS gives the session a fresh parent, so re-stamping keeps the
    pid current (a stale pid
    would make the resumed session read as dead and vanish from the fleet).
    Never fails session-init on a presence write.
    """
    if not claude_session_id:
        return
    base = [
        "empirica",
        "practitioner",
        "write",
        "--session",
        claude_session_id,
        "--ai-id",
        ai_id,
        "--empirica-session",
        empirica_session_id,
        "--session-pid",
        str(os.getppid()),
        "--output",
        "json",
    ]
    # The session records what IT is running; the daemon forwards it.
    try:
        done = subprocess.run(
            [*base, "--record-build"],
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
        # The plugin is shared and user-global while each practice upgrades its
        # own CLI, so a plugin NEWER than the installed empirica is routine. An
        # older CLI exits 2 on the unknown flag, and with the result unread the
        # whole presence write was lost — taking the liveness anchor with it, so
        # the session would read as dead to the fleet over a build field.
        if done.returncode != 0 and "unrecognized arguments" in (done.stderr or ""):
            done = subprocess.run(base, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            print(f"presence write failed: {(done.stderr or '').strip()[:200]}", file=sys.stderr)
    except Exception as exc:
        print(f"presence write skipped: {type(exc).__name__}: {exc}", file=sys.stderr)


def _handle_resume_path(claude_session_id: str, project_root: Path, ai_id: str) -> bool:
    """Handle resume path: detect existing session, update anchors, exit if found.

    Returns True if session was resumed (and sys.exit was called), False to continue.
    """
    existing = _detect_existing_session(claude_session_id, project_root)
    if not existing.get("session_id"):
        print(f"Resume: no existing session found for {project_root.name}, creating new one", file=sys.stderr)
        return False

    session_id = existing["session_id"]
    _write_instance_projects(str(project_root), claude_session_id, session_id)
    bootstrap_ok = _bootstrap_for_existing_session(session_id, project_root)

    # Re-stamp presence with the RESUMED session's fresh CC-parent pid. A resume
    # runs under a new process, so the pid captured at first launch is now dead;
    # without this re-stamp the pid-liveness readers (part 1) kill -0 a dead pid
    # and mark the resumed session gone, vanishing it from the fleet view.
    _write_practitioner_presence(claude_session_id, ai_id, session_id)

    output = {
        "ok": True,
        "session_id": session_id,
        "resumed": True,
        "bootstrap_complete": bootstrap_ok,
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": _with_clash_notice(
                f"""
## Session Resumed

**Session ID:** `{session_id}` (existing, from {existing.get("source", "unknown")})
**Project:** {project_root}

Anchor files updated for new terminal. Existing session and transaction state preserved.

**Note:** If you need a fresh session, run `empirica session-create --ai-id {ai_id}`.
"""
            ),
        },
    }

    print(
        f"""
Empirica: Session Resumed

Session: {session_id} (anchored to new terminal)
Project: {project_root.name}
""",
        file=sys.stderr,
    )

    print(json.dumps(output))
    sys.exit(0)


def _handle_orphan_adoption(claude_session_id: str, project_root: Path) -> bool:
    """Handle startup path: adopt orphaned transactions from previous instance.

    Returns True if adoption happened (and sys.exit was called), False to continue.
    """
    existing = _detect_existing_session(claude_session_id, project_root)
    if not (existing.get("session_id") and existing.get("source") == "orphaned_transaction"):
        return False

    session_id = existing["session_id"]
    _write_instance_projects(str(project_root), claude_session_id, session_id)
    bootstrap_ok = _bootstrap_for_existing_session(session_id, project_root)

    output = {
        "ok": True,
        "session_id": session_id,
        "adopted": True,
        "bootstrap_complete": bootstrap_ok,
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": _with_clash_notice(
                f"""
## Transaction Adopted After Restart

**Session ID:** `{session_id}` (adopted from orphaned transaction)
**Project:** {project_root}

Found an open transaction from a previous terminal/tmux instance.
Session and transaction state preserved -- anchor files updated for new instance.

**After reviewing context:** Run CHECK or continue your transaction.
"""
            ),
        },
    }

    print(
        f"""
Empirica: Transaction Adopted

Session: {session_id} (from orphaned transaction)
Project: {project_root.name}
Transaction state preserved
""",
        file=sys.stderr,
    )

    print(json.dumps(output))
    sys.exit(0)


def _emit_session_error(error: str, ai_id: str) -> None:
    """Emit session init error output and exit."""
    output = {
        "ok": False,
        "error": error,
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": f"""
## Session Init Failed

Error: {error}

**Manual Setup Required:**

```bash
empirica session-create --ai-id {ai_id} --output json
empirica project-bootstrap --session-id <SESSION_ID> --output json
empirica preflight-submit - << 'EOF'
{{
  "session_id": "<SESSION_ID>",
  "task_context": "<task>",
  "vectors": {{
    "engagement": 0.7, "know": 0.3, "do": 0.5, "context": 0.3, "clarity": 0.5, "coherence": 0.5,
    "signal": 0.5, "density": 0.4, "state": 0.3, "change": 0.0, "completion": 0.0, "impact": 0.5,
    "uncertainty": 0.6
  }},
  "reasoning": "New session baseline"
}}
EOF
```

Report all 13 vectors (only `know` and `uncertainty` are enforced, but a vector you leave out is one you did
not assess). Adjust the numbers to what you actually hold.
""",
        },
    }
    print(json.dumps(output))
    sys.exit(0)


def _budget_db_path(project_root) -> Path | None:
    """The sessions.db to persist budget state into, or None when none is known.

    The practice's own store when the root is known and the file exists. Otherwise an explicit EMPIRICA_SESSION_DB
    (tests, CI, Docker) is a store the resolver would have used, so honour it rather than reporting "root unknown" about
    a run that can persist.
    """
    own = Path(project_root) / ".empirica" / "sessions" / "sessions.db" if project_root else None
    if own is not None and own.exists():
        return own
    override = os.environ.get("EMPIRICA_SESSION_DB")
    return Path(override) if override and Path(override).is_file() else None


def _unpersisted_reason(project_root, hook_input: dict, cwd: str) -> str:
    """Why the budget state cannot be persisted at this SessionStart, in the hook's own words."""
    source = hook_input.get("source") or hook_input.get("type") or "unknown"
    if not project_root:
        return f"budget state not persisted: practice root unknown for this SessionStart (source={source}, cwd={cwd})"
    return (
        f"budget state not persisted: sessions.db not found under {project_root} for this SessionStart "
        f"(source={source}, cwd={cwd})"
    )


def _init_context_budget(session_id: str, project_context: dict, db_path=None, unpersisted_reason=None) -> dict:
    """Initialize Context Budget Manager (bootloader phase).

    Returns budget summary dict, or dict with 'error' key on failure. Without a ``db_path`` the state is NOT persisted:
    persist_state would re-resolve the location from scratch and, at a moment the hook has already failed to find its
    root, make the resolver speak (a "run project-init" line the model reads as a broken install). The summary's
    ``persist`` says what happened instead.
    """
    try:
        from empirica.core.context_budget import (
            ContentType,
            ContextBudgetManager,
            ContextItem,
            InjectionChannel,
            MemoryZone,
            estimate_tokens,
        )

        manager = ContextBudgetManager(
            session_id=session_id,
            auto_subscribe=False,
        )

        # Register anchor zone
        manager.register_item(
            ContextItem(
                id="claude_md",
                zone=MemoryZone.ANCHOR,
                content_type=ContentType.SYSTEM_PROMPT,
                source="CLAUDE.md",
                channel=InjectionChannel.HOOK,
                label="CLAUDE.md system prompt + calibration",
                estimated_tokens=12000,
                epistemic_value=1.0,
                evictable=False,
            )
        )
        manager.register_item(
            ContextItem(
                id="session_state",
                zone=MemoryZone.ANCHOR,
                content_type=ContentType.CALIBRATION,
                source="session-init",
                channel=InjectionChannel.HOOK,
                label=f"Session {session_id[:8]} state",
                estimated_tokens=1000,
                epistemic_value=1.0,
                evictable=False,
            )
        )

        # Register bootstrap context as cache items
        ctx = project_context or {}
        if ctx.get("goals"):
            for i, g in enumerate(ctx["goals"]):
                obj = g.get("objective", str(g)) if isinstance(g, dict) else str(g)
                manager.register_item(
                    ContextItem(
                        id=f"boot_goal_{i}",
                        zone=MemoryZone.WORKING,
                        content_type=ContentType.GOAL,
                        source="project-bootstrap",
                        channel=InjectionChannel.HOOK,
                        label=obj[:80],
                        estimated_tokens=200,
                        epistemic_value=0.8,
                        evictable=False,
                    )
                )
        if ctx.get("findings"):
            for i, f in enumerate(ctx["findings"]):
                text = f.get("finding", str(f)) if isinstance(f, dict) else str(f)
                impact = f.get("impact", 0.5) if isinstance(f, dict) else 0.5
                manager.register_item(
                    ContextItem(
                        id=f"boot_finding_{i}",
                        zone=MemoryZone.CACHE,
                        content_type=ContentType.FINDING,
                        source="project-bootstrap",
                        channel=InjectionChannel.HOOK,
                        label=text[:80],
                        estimated_tokens=estimate_tokens(text),
                        epistemic_value=float(impact) if impact else 0.5,
                    )
                )

        summary = manager.get_inventory_summary()
        if db_path is None:
            summary["persist"] = f"skipped: {unpersisted_reason or 'budget state not persisted: no sessions.db path'}"
        else:
            summary["persist"] = "persisted" if manager.persist_state(db_path=db_path) else "failed: see hook log"
        return summary
    except Exception as e:
        return {"error": str(e)}


def _one_line(text: object, limit: int = 160) -> str:
    """First line of `text`, capped, so a reason cannot break the banner into pieces."""
    first = (str(text).strip().splitlines() or [""])[0]
    return first if len(first) <= limit else first[: limit - 1] + "…"


def _budget_banner_line(summary: dict | None) -> str:
    """The banner's Budget line, saying so when the budget state was not saved or could not be built.

    `_init_context_budget` records `persist` as `persisted`, `skipped: <reason>` or `failed: ...`, and returns `{"error": ...}` when it raised.
    The banner used to print only a clean Budget line, so a skipped or failed save left no trace where a person looks (ecodex, since 1bb10b937).
    A summary with no `persist` key is an older shape, not a failure, and says nothing extra."""
    if not summary:
        return ""
    if "error" in summary:  # key presence, not truthiness: some exceptions have an empty message
        return f"\nBudget: unavailable ({_one_line(summary['error'] or 'no detail', 120)})"
    line = (
        f"\nBudget: {summary.get('tokens_used', 0):,}t used / {summary.get('tokens_available', 0):,}t avail "
        f"({summary.get('utilization_pct', 0)}%)"
    )
    persist = summary.get("persist")
    if persist and persist != "persisted":
        line += f" - not saved ({_one_line(persist)})"
    return line


def _init_dashboard(session_id: str, ai_id: str) -> str | None:
    """Initialize System Dashboard. Returns summary string or None."""
    try:
        from empirica.core.system_dashboard import SystemDashboard

        dashboard = SystemDashboard(
            session_id=session_id,
            node_id=ai_id,
            auto_subscribe=False,
        )
        status = dashboard.get_system_status()
        return status.format_summary()
    except Exception:
        return None


def _build_preflight_prompt(session_id: str, context_text: str) -> str:
    """Build the PREFLIGHT prompt for a new session."""
    return f"""
## New Session Initialized

**Session ID:** `{session_id}`
**Project context loaded via bootstrap**

### Project Context:
{context_text}

### REQUIRED: Run PREFLIGHT (Baseline)

Assess your epistemic state after reviewing the context above:

```bash
empirica preflight-submit - << 'EOF'
{{
  "session_id": "{session_id}",
  "task_context": "<what the user is asking for>",
  "vectors": {{
    "know": <0.0-1.0: How much do you know about this task/codebase?>,
    "uncertainty": <0.0-1.0: How uncertain are you?>,
    "context": <0.0-1.0: How well do you understand the current state?>,
    "engagement": <0.0-1.0: How engaged/aligned are you with the task?>
  }},
  "reasoning": "New session: <explain your starting epistemic state>"
}}
EOF
```

**After PREFLIGHT:** Before any Edit/Write/Bash, run CHECK to validate readiness.

**Operational governance:** Load `/empirica-constitution` (the index) when you are unsure which Empirica skill fits; `--project-id` and remote work are in `/practice-model`.
**Complex work:** Load `/epistemic-transaction` when planning multi-step work, decomposing tasks into goals, or structuring transaction sequences.
*(Both ship with the Cortex bundle, not the open plugin — if a load fails on this box, note it and proceed on the system prompt's operational core rather than guessing the skill's content.)*
**Position-holding:** Load `/epistemic-persistence-protocol` when holding or updating a position under user pushback.
"""


def _write_codex_pane_record(project_root, session_id: str | None) -> bool:
    """For a codex session in a tmux pane, record which session this pane runs, so the cockpit resumes this pane's own
    session (``ecodex resume <id>``) rather than the newest in the directory (``resume --last``), which is wrong when two
    panes share a practice. The reader is ``resume_ids.codex_session_id``; ecodex vendors this hook, so the write lives
    here (ecodex prop_bwg6k4wwprgc3jwtnq4fvw443a). Best effort: never fails the hook. Returns True when written."""
    try:
        if _harness() != "codex" or not session_id:
            return False
        pane = os.environ.get("TMUX_PANE") or ""
        if not re.fullmatch(r"%\d{1,6}", pane):
            return False
        started = subprocess.run(
            ["tmux", "display", "-p", "#{start_time}"], capture_output=True, text=True, timeout=2
        ).stdout.strip()
        if not started:
            return False
        record = {
            "harness": "codex",
            "session_id": session_id,
            "project_path": str(project_root),
            "tmux_server_start": started,  # pane numbers restart with each tmux server: this ties the record to one
        }
        target = Path.home() / ".empirica" / "pane_sessions" / f"{pane[1:]}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(record), encoding="utf-8")
        tmp.replace(target)  # atomic: the launcher may read it while a pane starts
        return True
    except Exception:
        return False


def _harness() -> str:
    """Which harness is hosting this hook.

    Defaults to ``'claude-code'`` — the original behavior. Non-CC harnesses
    (e.g. codex, which injects ``EMPIRICA_HARNESS=codex`` from its plugin
    launcher) set this env var so the hooks skip Claude-Code-specific side
    effects — like ``_auto_sync_plugin``, which heals a plugin path only CC
    loads. Keeping the identity in one env signal (rather than N single-purpose
    opt-outs) is what lets a non-CC harness stop forking hook bodies per
    re-vendor: it sets EMPIRICA_HARNESS once and the guards below read it.
    """
    return (os.environ.get("EMPIRICA_HARNESS") or "claude-code").strip().lower() or "claude-code"


def _core_version_notice() -> str:
    """A line when the installed core is older than these hooks (lib/hook_vintage.py), else "". Never raises."""
    try:
        # Imported here, not at the top: a harness that vendors this hook without the newer lib module must lose the notice, not SessionStart.
        from hook_vintage import startup_notice

        return startup_notice()
    except Exception:
        return ""


def _startup_notices(project_root: Path) -> str:
    """The notices SessionStart shows after the context: hooks newer than the installed core first (it is the more urgent and one line, so
    it is what the banner's first line shows), then the cached deploy-gap verdict. Empty when there is nothing to say."""
    return "\n\n".join(
        part
        for part in (
            _core_version_notice(),
            _classification_notice(project_root),
            _deploy_gap_block(project_root),
            _practice_facts_notice(project_root),  # last: the banner shows only the first line of these notices
        )
        if part
    )


def _classification_notice(project_root: Path) -> str:
    """A line when this project's file holds no type, a legacy type or free text for a domain (core/project_types.py), else "".

    A practice sets its own labels; this is how it learns that it should. Never raises: a core older than these hooks has no such
    function, and that must cost the notice, not SessionStart."""
    try:
        from empirica.core import project_types

        return project_types.classification_note(project_root)
    except Exception:
        return ""


def _practice_facts_notice(project_root: Path) -> str:
    """The practice's generated facts when its CLAUDE.md does not import them yet (core/practice_facts.py), else "".

    Never raises: a core older than these hooks has no such module, and that must cost the notice, not SessionStart."""
    try:
        from empirica.core import practice_facts

        return practice_facts.session_block(project_root)
    except Exception:
        return ""


def _deploy_gap_block(project_root: Path) -> str:
    """The cached deploy-gap verdict for this box, or a line saying why there
    is none. Never runs the detector (2.1 s); reads a cache and spawns a
    detached refresh when it is missing, stale, failed or old. See
    ``lib/deploy_gap_cache.py``.

    An import or read failure is reported, not swallowed: silence is what a
    clean fresh verdict looks like, so a broken reader must not look clean.

    Skipped off Claude Code (``EMPIRICA_HARNESS != 'claude-code'``). The detector
    compares this box's CLI, deployed Claude Code plugin against
    their checkouts, so under another harness it describes a deploy that session
    does not run, and a harness that never vendored the cache module would read
    ``verdict unreadable`` at every start (ecodex, prop_dke2es3rhff4plrgfliiqldf24).
    """
    if _harness() != "claude-code":
        return ""
    try:
        from deploy_gap_cache import session_start_block

        return session_start_block(project_root)
    except Exception as e:
        return f"Deploy gaps: verdict unreadable ({type(e).__name__}: {e}). Run `empirica doctor --deploy-gaps`."


def _auto_sync_plugin():
    """Best-effort: heal a stale installed CC plugin so hook fixes from a pip
    upgrade reach this session. Shells out to `empirica plugin-sync` (a no-op
    when the installed version stamp already matches the running empirica).

    This is what prevents the deploy-staleness deadlock class: without it, a
    hook fix that lands in the package on upgrade doesn't reach
    ~/.claude/plugins/local/empirica/ until a manual setup-claude-code --force,
    so running CC sessions keep loading the stale gate. Never blocks session
    start — short timeout, all failures swallowed.

    Skipped off Claude Code (``EMPIRICA_HARNESS != 'claude-code'``): plugin-sync
    heals ``~/.claude/plugins/local/empirica/``, a path other harnesses never
    load, so it would be pure wasted work each session start. Also honors the
    explicit ``EMPIRICA_NO_AUTOSYNC`` opt-out (parity with the CLI-level
    auto-sync in ``cli_core._maybe_autosync_plugin``) so a CC user who doesn't
    want silent plugin self-heal can turn it off without forking the hook.
    """
    if _harness() != "claude-code":
        return
    if os.environ.get("EMPIRICA_NO_AUTOSYNC"):
        return
    try:
        subprocess.run(
            ["empirica", "plugin-sync", "--quiet"],
            capture_output=True,
            stdin=subprocess.DEVNULL,  # never consume the hook's JSON stdin
            timeout=8,
            check=False,
        )
    except Exception:
        pass


def _calibration_block(project_root) -> str:
    """The calibration bias block for this project, or "" (never raises: a hook must not fail on it)."""
    try:
        from calibration_block import load_calibration_block

        return load_calibration_block([Path(project_root)])
    except Exception:
        return ""


def _session_start_event(hook_input: dict) -> str:
    """'resume' or 'startup', from the SessionStart payload.

    Claude Code sends the discriminator as `source` (startup | resume | clear | compact); main() read `type`, which is absent, so every
    start looked like a startup and `claude --resume` could never reach the resume path. `source` is read first (as in
    _unpersisted_reason), `type` is kept for harnesses that send it. Only an exact 'resume' changes behaviour: clear, compact, an unknown
    value or none all keep the startup handling they always had.
    """
    raw = hook_input.get("source") or hook_input.get("type") or "startup"
    return "resume" if str(raw).strip().lower() == "resume" else "startup"


def main():
    """Main session init logic.

    Orchestrates: input parsing, project resolution, existing session detection
    (resume/adoption), new session creation, budget/dashboard init, and output.
    """
    # Auto-heal a stale installed plugin (deploy-staleness gap) before the
    # session work — so this session's hooks reflect the running empirica.
    _auto_sync_plugin()

    hook_input = {}
    try:
        hook_input = json.loads(sys.stdin.read())
    except Exception:
        pass

    claude_session_id = hook_input.get("session_id")
    _adopt_caller_identity(claude_session_id)
    event_type = _session_start_event(hook_input)
    is_resume = event_type == "resume"

    # CWD-FIRST ADOPTION on startup
    cwd_adopted = False
    if event_type == "startup":
        cwd_root, cwd_adopted = _try_cwd_adoption()
        if cwd_adopted:
            project_root = cwd_root

    if not cwd_adopted:
        project_root = find_project_root(claude_session_id, allow_cwd_fallback=True, allow_git_root=True)
        # STARTUP EXCEPTION (ARCHITECTURE.md; KNOWN_ISSUES 11.26): a fresh
        # startup in a directory must override a stale instance binding left
        # by a different conversation that reused this pane. Open transactions
        # on the resolved project still win (guard lives in the helper).
        if event_type == "startup":
            from project_resolver import _get_instance_suffix

            project_root = _prefer_cwd_on_startup(
                project_root, _find_git_root() or Path.cwd(), _get_instance_suffix(), claude_session_id
            )

    os.chdir(project_root)
    _write_codex_pane_record(project_root, claude_session_id)  # codex panes only; resumes the pane's own session
    ai_id = _resolve_ai_id_for_session(project_root)
    if _dormant_headless_run(ai_id):
        print(
            json.dumps({})
        )  # a dormant practice: a headless run starts with no bootstrap context (spec v1.0, 512d7727)
        sys.exit(0)

    _start_platform_notices()

    # Housekeeping
    _run_stale_cleanup(claude_session_id)
    archived_plans = archive_stale_plans()

    # RESUME PATH
    if is_resume:
        _handle_resume_path(claude_session_id, project_root, ai_id)

    # STARTUP: Orphaned transaction adoption
    if not is_resume:
        _handle_orphan_adoption(claude_session_id, project_root)

    # Create session and bootstrap — pin the session to the cwd-validated
    # project UUID so session-create does NOT re-resolve it from a context-file
    # chain that could pick a stale global active_work.json (split-brain
    # persistence, Franci/NLE, verified 2026-07-18). project_root here is
    # already cwd-first (see _try_cwd_adoption / _prefer_cwd_on_startup above).
    canonical_project_id = _resolve_canonical_project_id_for_root(project_root)
    result = create_session_and_bootstrap(ai_id, project_id=canonical_project_id, host_session_id=claude_session_id)

    if result.get("session_id"):
        _write_instance_projects(str(project_root), claude_session_id, result["session_id"])
        # Register practitioner presence, keyed on the durable claude_session_id
        # (survives compaction; the empirica session_id rotates per compact
        # window). Same call re-stamps the pid on resume — see the helper.
        _write_practitioner_presence(claude_session_id, ai_id, result["session_id"])

    if result.get("error"):
        _emit_session_error(result["error"], ai_id)

    # Initialize subsystems
    session_id = result["session_id"]
    budget_db = _budget_db_path(project_root)
    budget_summary = _init_context_budget(
        session_id,
        result.get("project_context", {}),
        db_path=budget_db,
        unpersisted_reason=_unpersisted_reason(project_root, hook_input, os.getcwd()),
    )
    dashboard_status = _init_dashboard(session_id, ai_id)

    # Build output
    context_text = format_context(result.get("project_context"))
    prompt = _build_preflight_prompt(session_id, context_text)

    # Deploy-gap verdict (cached; the detector never runs on this path). Goes
    # into the injected context so the model sees it, and into the stderr
    # banner so the human does. Empty only when fresh and clean.
    deploy_gap_text = _startup_notices(project_root)
    if deploy_gap_text:
        prompt = f"{prompt}\n\n{deploy_gap_text}\n"

    # The calibration bias profile the system prompt promises "at session start". Nothing here read
    # .breadcrumbs.yaml before, and the post-compact reader returned "" on every real file.
    calibration_text = _calibration_block(project_root)
    if calibration_text:
        prompt = f"{prompt}\n\n{calibration_text}\n"

    # Refused another live claude's instance pointer: say so where the model reads it. Empirica's notices come with it.
    prompt = _with_clash_notice(prompt)

    output = {
        "ok": True,
        "session_id": session_id,
        "bootstrap_complete": result.get("bootstrap_output") is not None,
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": prompt},
    }

    # User-visible message
    archive_msg = f"\nArchived {len(archived_plans)} stale plan(s)" if archived_plans else ""
    budget_msg = _budget_banner_line(budget_summary)
    dash_msg = f"\n{dashboard_status}" if dashboard_status else ""
    # One staleness detector: the deploy-gap block. The VERSION-string compare
    # that used to sit beside it told practitioners to run `setup --force`,
    # which must not run on a shared box (retired 2026-09-18, David's ruling).
    drift_msg = ""
    if deploy_gap_text:
        # First line only on the banner; the full block is in the injected context.
        drift_msg += f"\n{deploy_gap_text.splitlines()[0].lstrip('# ')}"
    print(
        f"""
Empirica: New Session Initialized

Session created: {session_id}
Project context loaded{archive_msg}{budget_msg}{dash_msg}{drift_msg}

Run PREFLIGHT to establish baseline, then CHECK before actions.
""",
        file=sys.stderr,
    )

    print(json.dumps(output))
    sys.exit(0)


if __name__ == "__main__":
    main()
