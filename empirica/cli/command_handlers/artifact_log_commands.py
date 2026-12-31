"""
Artifact Log Commands - Noetic artifact logging (findings, unknowns, dead-ends, etc.)

Split from project_commands.py for maintainability.
"""

import json
import logging
import re
import shlex
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from empirica.core.cortex_capability import annotate_unavailable, unavailable_from_error, unavailable_message
from empirica.core.mistake_text import build_mistake_text
from empirica.data.due import DueDateError, due_fields, due_option, stamp_due
from empirica.utils.session_resolver import InstanceResolver as R

from ..cli_utils import handle_cli_error
from .project_commands import get_workspace_db_path


def _suggest_links_safe(project_id: str | None, text: str, exclude_id: str) -> list[dict]:
    """Wrapper that never raises — returns [] on any failure path."""
    if not project_id or not text or not exclude_id:
        return []
    try:
        from empirica.core.bootstrap import suggest_links_for_artifact

        return suggest_links_for_artifact(project_id, text, exclude_id)
    except Exception as e:
        logger.debug(f"_suggest_links_safe: {e}")
        return []


logger = logging.getLogger(__name__)

#: Where an artifact goes when NO resolver could name its project.
#:
#: A fixed, well-known id — deliberately not a hash of anything. Everything that
#: cannot be placed lands in ONE bucket that an operator can list and a repair
#: path can reattach, instead of a per-session collection nobody can find.
#: Losing the artifact would be worse; losing track of where it went is what
#: this constant prevents.
UNRESOLVED_PROJECT_ID = "unresolved-project"

#: Shown with a committal decision: a choice that is costly to reverse is the moment a design is worth stress-testing.
ARCHITECTURE_REVIEW_HINT = (
    "a committal choice: if it sets a system's design, /architecture-review stress-tests it for scale, failure, "
    "security and cost before it hardens"
)


_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_URL_RE = re.compile(r"https?://\S+", re.I)


def _resolve_source_ids(args, ctx, db, config_data=None) -> list[str]:
    """Collect cited source ids for any artifact-logging verb, honouring inline --cite.

    Shared rather than copied per verb, because the per-verb version existed only in
    `finding-log`. The other five verbs ADVERTISED `--source` — argparse accepted it —
    and their handlers never read it, so citations passed to `unknown-log`,
    `mistake-log`, `decision-log`, `deadend-log` and `assumption-log` were silently
    discarded: no error, no warning, no edge. A practitioner following the documented
    flag produced nothing and had no way to notice.

    That is why the graph measured 2 `sourced_from` edges with ZERO active sources
    cited — the affordance looked present and did nothing, which is worse than absent.

    Never raises: a citation problem must not fail the log that carries the knowledge.
    """
    cfg = config_data or {}
    source_ids = list(cfg.get("source_ids") or getattr(args, "source_ids", None) or [])
    new_sid = _create_inline_source(args, ctx, db, cfg)
    if new_sid:
        source_ids.insert(0, new_sid)
    return source_ids


def _create_inline_source(args, ctx, db, cfg: dict) -> str | None:
    """The source an inline --cite / --cite-url creates, or None. --cite-url alone is enough: a web page is fetched once
    for its title and a snapshot of what it said (goal 34b9961d), and registers as shared, since an online page is
    already public (decision a7e2f353); a path takes its file name. Never raises: a citation problem must not fail the
    log that carries the knowledge, but it is said."""
    cite_title = cfg.get("cite_title") or getattr(args, "cite_title", None)
    cite_url = cfg.get("cite_url") or getattr(args, "cite_url", None)
    if not (cite_title or cite_url):
        return None
    try:
        from empirica.core.source_prompt import _db_practice_root
        from empirica.core.web_snapshot import cite_fields, is_public_url

        # Only a public page counts as already public: a private host or a token in the address keeps the artifact's
        # visibility and gets no snapshot (1.18.2 sweep).
        is_web = isinstance(cite_url, str) and is_public_url(cite_url)
        root = _db_practice_root(getattr(db, "conn", None)) if is_web else None
        title, snap = cite_fields(cite_title, cite_url, root)
        visibility = ctx.get("visibility")
        if is_web and visibility not in ("shared", "public"):
            visibility = "shared"
        new_sid = db.breadcrumbs.create_source(
            project_id=ctx.get("project_id"),
            session_id=ctx.get("session_id"),
            title=title or cite_url,
            url=cite_url,
            source_type=cfg.get("cite_type") or getattr(args, "cite_type", None) or "reference",
            visibility=visibility,
            transaction_id=ctx.get("transaction_id"),
        )
        _attach_source_to_goal(db, new_sid, ctx.get("goal_id"))
        if snap:
            _stamp_snapshot(db, new_sid, snap)
        elif is_web:
            print(f"⚠ cited {cite_url} without a snapshot: the page could not be fetched as it is", file=sys.stderr)
        return new_sid
    except Exception as e:
        # The caller ASKED for a citation. At debug level the artifact went
        # out unsourced and the POSTFLIGHT "0 source_refs" nag then read as
        # the practitioner's omission. Non-fatal stays; silent does not.
        logger.warning(f"inline --cite: source was NOT created ({type(e).__name__}: {e}); artifact logged without it")
        return None


def _attach_source_to_goal(db, source_id: str, goal_id: str | None) -> None:
    """Tie a new source to the goal it was added for (goal cbdb24d9): without it, 'unused' could not be told from
    'used for a goal's work'. Same edge an artifact gets (attached_to). Never raises."""
    attach = getattr(getattr(db, "breadcrumbs", None), "_attach_to_goal", None)
    if not (goal_id and attach):
        return
    try:
        attach(source_id, goal_id)
        db.conn.commit()
    except Exception as e:
        logger.warning(f"source {source_id[:8]}: not attached to goal {str(goal_id)[:8]} ({type(e).__name__}: {e})")


def _stamp_snapshot(db, source_id: str, snap: dict) -> None:
    """Record the snapshot as the source's content identity, and when and under what title it was fetched."""
    row = db.conn.execute("SELECT source_metadata FROM epistemic_sources WHERE id = ?", (source_id,)).fetchone()
    try:
        meta = json.loads(row[0]) if row and row[0] else {}
    except (TypeError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    earlier = db.conn.execute(
        "SELECT content_hash, canonical_path FROM epistemic_sources WHERE id = ?", (source_id,)
    ).fetchone()
    if (
        earlier and earlier[0] and earlier[0] != snap["content_hash"]
    ):  # what an earlier citation rested on stays findable
        from empirica.core.sources.identity import log_event

        before = meta.get("snapshot") if isinstance(meta.get("snapshot"), dict) else {}
        gone = {"content_hash": earlier[0], "path": earlier[1], "fetched_at": (before or {}).get("fetched_at")}
        log_event(db.conn, source_id, {"event": "snapshot_replaced", **gone})
    meta["snapshot"] = {"fetched_at": snap["fetched_at"], "title": snap.get("title")}
    db.conn.execute(
        "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, mime_type = ?, canonical_path = ?, "
        "source_metadata = ? WHERE id = ?",
        (
            snap["content_hash"],
            snap["size_bytes"],
            snap["mime_type"],
            snap["canonical_path"],
            json.dumps(meta),
            source_id,
        ),
    )
    db.conn.commit()
    from empirica.core.canonical.empirica_git.due_note import restamp_source

    restamp_source(db.conn, source_id)


def _is_uuid(s: str) -> bool:
    """Check if a string looks like a UUID."""
    return bool(_UUID_RE.match(s))


# ── Source-provenance nudge (content-aware) ──
#
# Prior nudge surfaces (CHECK reminder, POSTFLIGHT retrospective, system prompt)
# all proved ineffective — adoption check on 2026-05-11 returned 0/50 of
# decisions and 0/50 of findings with source_refs populated. The pattern of
# prospective generic nudges fails because the nudge fires far from the
# moment of artifact creation and doesn't cite anything specific.
#
# This nudge fires AT the moment of *-log invocation, when the artifact text
# itself shows external citation (currently: URLs) but no source flag is
# provided. The warning names the detected pattern and suggests the exact
# remediation. Non-blocking — the artifact still gets logged.


def _detect_external_citations(text: str | None) -> list[str]:
    """Return short descriptions of external citations detected in `text`.

    Currently detects HTTP(S) URLs. Returns up to 3 detected patterns;
    returns empty list when text is None/empty or contains nothing flagged.

    URL detection is conservative — only proper protocol prefixes count.
    Cross-repo file path detection is intentionally out of scope for v1
    (too much false-positive noise from stack traces, log paths, etc).
    """
    if not text:
        return []
    found: list[str] = []
    for match in _URL_RE.findall(text)[:3]:
        # Strip common trailing punctuation that's almost never part of a URL
        cleaned = match.rstrip(".,;:)]'\"")
        found.append(f"URL {cleaned}")
    return found


def _has_explicit_source(args, config: dict | None = None) -> bool:
    """True if the artifact names where it came from: --source ids, --cite (an inline source), or --evidence refs.

    --epistemic-source is not provenance: it says HOW the artifact was reached (search, intuition), not WHAT it came
    from. Counting it as provenance silenced the nudge on exactly the search-based artifacts that need a source: 5 of 232
    in 30 days cited one (goal 26056aa1, 2026-12-03)."""
    cfg = config or {}
    return bool(
        getattr(args, "source_ids", None)
        or getattr(args, "cite_title", None)
        or getattr(args, "evidence_refs", None)
        or cfg.get("source_ids")
        or cfg.get("cite_title")
        or cfg.get("evidence_refs")
    )


def _warn_unsourced_citations_if_needed(args, *texts: str | None, config: dict | None = None) -> None:
    """Prompt for a source when an artifact shows it came from something but names none. Non-blocking; the artifact still
    logs (David 2026-12-03: prompt now, check at POSTFLIGHT, never block logging).

    Fires for citation-looking text, and for any artifact tagged --epistemic-source search or mixed. It names this
    conversation's latest reads (recorded by the source-prompt hook) as ready --cite values. Goes to stderr, which the
    model sees, so JSON output stays clean and the prompt still reaches it. EMPIRICA_SUPPRESS_PROVENANCE_NUDGE=1 silences it."""
    import os

    if os.environ.get("EMPIRICA_SUPPRESS_PROVENANCE_NUDGE") or _has_explicit_source(args, config):
        return
    citations: list[str] = []
    for text in texts:
        citations.extend(_detect_external_citations(text))
        if len(citations) >= 3:
            citations = citations[:3]
            break
    # JSON-config input carries the same fields as the flags (second sweep B6: config input was never nudged).
    tagged = (config or {}).get("epistemic_source") or getattr(args, "epistemic_source", None)
    searched = tagged in (
        "search",
        "mixed",
    )
    if not citations and not searched:
        return
    reads: list[str] = []
    try:
        import time

        from empirica.core.source_prompt import recent_reads
        from empirica.utils.session_resolver import get_claude_session_id

        session = get_claude_session_id()
        reads = recent_reads(session, time.time() - 6 * 3600) if session else []
    except Exception:
        reads = []
    why = f"it cites {'; '.join(citations)}" if citations else f"it is tagged --epistemic-source {tagged}"
    lines = [f"⚠ source-provenance: this artifact names no source, yet {why}. Name what it came from:"]
    for ref in reads:
        title = Path(ref).name if not ref.startswith("http") else ref
        lines.append(
            f"   --cite {shlex.quote(title)} --cite-url {shlex.quote(ref)}"
        )  # valid shell for any name (sweep C5)
    if not reads:
        lines.append('   --cite "<title>" --cite-url "<path or url>"   (or `empirica source-add`, then --source <id>)')
    lines.append("   Re-log with one, or set EMPIRICA_SUPPRESS_PROVENANCE_NUDGE=1 when it truly came from no source.")
    print("\n".join(lines), file=sys.stderr)


# ── Edge declaration (inline graph linkage) ──

# Maps artifact type → (refs/notes namespace, sql table, id column, data column)
_ARTIFACT_EDGE_TARGETS = {
    "finding": ("findings", "project_findings", "id", "finding_data"),
    "unknown": ("unknowns", "project_unknowns", "id", "unknown_data"),
    "dead_end": ("dead_ends", "project_dead_ends", "id", "dead_end_data"),
    "mistake": ("mistakes", "mistakes_made", "id", "mistake_data"),
    "assumption": ("assumptions", "assumptions", "id", "data"),
    "decision": ("decisions", "decisions", "id", "data"),
}


def _collect_edges_from_args(args, evidence_relation: str | None = None) -> list[dict]:
    """Build [{to, relation}] from --edge / --related-to / --evidence-from.

    --edge ID:RELATION canonical, --related-to ID defaults relation="related",
    --evidence-from ID (decision-only) defaults relation=evidence_relation.
    """
    edges: list[dict] = []
    for raw in getattr(args, "edges_raw", None) or []:
        raw = str(raw).strip()
        if not raw:
            continue
        if ":" in raw:
            to_id, rel = raw.split(":", 1)
            edges.append({"to": to_id.strip(), "relation": rel.strip() or "related"})
        else:
            edges.append({"to": raw, "relation": "related"})
    for to_id in getattr(args, "related_to_ids", None) or []:
        if to_id:
            edges.append({"to": str(to_id).strip(), "relation": "related"})
    if evidence_relation:
        for to_id in getattr(args, "evidence_from_ids", None) or []:
            if to_id:
                edges.append({"to": str(to_id).strip(), "relation": evidence_relation})
    return edges


def _resolve_edge_target(db, to_id: str) -> tuple[str | None, str | None]:
    """Resolve an edge ``to`` endpoint to a full artifact id, or explain why not.

    Returns ``(resolved_id, None)`` on success; ``(None, reason)`` when the
    endpoint matches no existing artifact (dangling) or a prefix is ambiguous.

    - **Exact** id match against any artifact table (or ``goals``) → use as-is.
    - Otherwise, if ``to_id`` is a hex-ish prefix (≥6 chars), **unique-prefix
      resolve** to the full id — prefixes are the natural paste form, so a short
      id becomes usable rather than a literal dangling row. Ambiguous (>1 match)
      → refuse rather than guess.

    This closes the inline ``--related-to`` / ``--edge`` path's endpoint gap: it
    used to store the raw ``to`` (a prefix or a non-existent UUID) verbatim, the
    same silent-success class #268 fixed on the graph-batch path. Best-effort:
    a query error on one table is skipped.
    """
    if not db.conn or not to_id:
        return None, "empty endpoint"
    cursor = db.conn.cursor()
    lookups = [(t[1], t[2]) for t in _ARTIFACT_EDGE_TARGETS.values()]  # (table, id_col)
    lookups.append(("goals", "id"))

    # 1. Exact match — the common case (AIs paste full UUIDs).
    for table, id_col in lookups:
        try:
            cursor.execute(f"SELECT 1 FROM {table} WHERE {id_col} = ? LIMIT 1", (to_id,))
            if cursor.fetchone():
                return to_id, None
        except Exception:
            continue

    # 2. Unique-prefix resolution — only for hex-ish ids, so junk can't match.
    import re as _re

    if len(to_id) >= 6 and _re.fullmatch(r"[0-9a-fA-F-]{6,}", to_id):
        matches: list[str] = []
        for table, id_col in lookups:
            try:
                cursor.execute(f"SELECT {id_col} FROM {table} WHERE {id_col} LIKE ?", (to_id + "%",))
                matches.extend(r[0] for r in cursor.fetchall())
                if len(matches) > 1:
                    break
            except Exception:
                continue
        if len(matches) == 1:
            return matches[0], None
        if len(matches) > 1:
            return None, f"ambiguous prefix '{to_id}' ({len(matches)}+ artifacts match)"

    return None, f"no artifact matches '{to_id}'"


def _persist_edges(artifact_type: str, artifact_id: str, edges: list[dict]) -> int:
    """Persist edges to SQLite data column AND patch git note JSON. Non-fatal.

    Returns count successfully wired. Order: SQLite first (graph_commands._store_edge),
    then git-note patch via read-modify-write. Idempotent — re-running with the same
    edges is a no-op since they're keyed by (artifact_id, to_id, relation) in JSON.

    Each ``to`` endpoint is resolved via ``_resolve_edge_target`` first: a prefix
    is resolved to its full UUID, and a dangling / ambiguous endpoint is SKIPPED
    (logged, not counted, and not written to either SQLite or the git note) —
    "accepted must mean applied-or-loudly-failed", the inline-flag twin of #268.
    """
    if not edges or artifact_type not in _ARTIFACT_EDGE_TARGETS:
        return 0
    wired = 0
    wired_edges: list[dict] = []  # only successfully-resolved edges reach the git note
    # 1. SQLite
    try:
        from empirica.cli.command_handlers.graph_commands import _store_edge
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            for edge in edges:
                resolved, reason = _resolve_edge_target(db, edge["to"])
                if resolved is None:
                    logger.warning(f"inline edge skipped {artifact_id}->{edge['to']} ({edge['relation']}): {reason}")
                    continue
                try:
                    if not _store_edge(db, artifact_id, resolved, edge["relation"]):
                        continue
                    wired += 1
                    wired_edges.append({"to": resolved, "relation": edge["relation"]})
                except Exception as e:
                    logger.warning(f"SQLite edge persist failed: {e}")
        finally:
            db.close()
    except Exception as e:
        logger.warning(f"_persist_edges SQLite phase failed: {e}")
        return 0
    # 2. Git note: read existing, merge the WIRED edges into <type>_data, rewrite.
    if wired_edges:
        try:
            if not _patch_git_note_with_edges(artifact_type, artifact_id, wired_edges):
                logger.warning(
                    "edges wired in SQLite but NOT in the git note for %s %s — a rebuild from notes will drop them",
                    artifact_type,
                    artifact_id,
                )
        except Exception as e:
            logger.warning(f"_persist_edges git-note phase failed: {e}")
    return wired


def _patch_git_note_with_edges(artifact_type: str, artifact_id: str, edges: list[dict]) -> bool:
    """Read note for artifact, merge edges into <type>_data, write back.

    Uses `git notes` plumbing rather than the per-type Git*Store classes, so this
    is uniform across all artifact types.
    """
    import subprocess

    from empirica.config.path_resolver import get_git_root

    namespace, _table, _id_col, _data_col = _ARTIFACT_EDGE_TARGETS[artifact_type]
    nested_key = f"{artifact_type}_data"
    workspace = get_git_root()
    # These returns mean "there is no note here to patch", which is a different
    # thing from "the rewrite was refused" — only the latter is the divergence
    # the caller warns about, so they report True.
    if not workspace:
        return True
    short_ref = f"empirica/{namespace}/{artifact_id}"

    # 1. Find annotated commit
    list_proc = subprocess.run(
        ["git", "notes", f"--ref={short_ref}", "list"],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=5,
    )
    if list_proc.returncode != 0 or not list_proc.stdout.strip():
        logger.debug("no note to patch for %s", short_ref)
        return True  # e.g. GitFindingStore failed earlier and warned there
    parts = list_proc.stdout.strip().split("\n")[0].split()
    if len(parts) < 2:
        return True
    commit_sha = parts[1]

    # 2. Read note content
    show_proc = subprocess.run(
        ["git", "notes", f"--ref={short_ref}", "show", commit_sha],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=5,
    )
    if show_proc.returncode != 0:
        logger.debug("note unreadable for %s", short_ref)
        return True
    try:
        payload = json.loads(show_proc.stdout)
    except json.JSONDecodeError:
        logger.debug("note is not JSON for %s", short_ref)
        return True

    # 3. Merge edges
    nested = payload.get(nested_key)
    if not isinstance(nested, dict):
        nested = {}
    existing_edges = nested.get("edges") or []
    if not isinstance(existing_edges, list):
        existing_edges = []
    seen = {(e.get("to"), e.get("relation")) for e in existing_edges if isinstance(e, dict)}
    for edge in edges:
        key = (edge["to"], edge["relation"])
        if key not in seen:
            existing_edges.append({"to": edge["to"], "relation": edge["relation"]})
            seen.add(key)
    nested["edges"] = existing_edges
    payload[nested_key] = nested

    # 4. Write note back (-f overwrites)
    new_json = json.dumps(payload, indent=2)
    written = subprocess.run(
        ["git", "notes", f"--ref={short_ref}", "add", "-f", "-F", "-", commit_sha],
        input=new_json,
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=10,
    )
    # The caller reports the edges as wired from SQLite alone. A refused rewrite
    # left the note holding the artifact without its edges and said nothing,
    # which is the sqlite/notes divergence this practice keeps finding.
    if written.returncode != 0:
        logger.warning("edge note rewrite refused for %s: %s", short_ref, written.stderr.strip()[:200])
        return False
    return True


def _parse_config_input(args):
    """Parse config from stdin, file, or None. Shared across all artifact handlers."""
    import os
    import sys

    from empirica.cli.cli_utils import parse_json_safely

    config_data = None
    if hasattr(args, "config") and args.config:
        if args.config == "-":
            config_data = parse_json_safely(sys.stdin.read())
        else:
            if not os.path.exists(args.config):
                print(json.dumps({"ok": False, "error": f"Config file not found: {args.config}"}))
                sys.exit(1)
            with open(args.config) as f:
                config_data = parse_json_safely(f.read())
    return _redact_artifact_inputs(args, config_data)


def _redact_artifact_inputs(args, config_data):
    """Scrub credentials from the free text an artifact verb is about to store.

    Every verb takes its text from flags (``args.finding``) or from a JSON config (``config_data["finding"]``), and the SQLite
    row, the git note and the Qdrant embedding are all derived from those same values, so scrubbing them once here is what keeps a
    pasted key out of all three. ``args`` is changed in place; the config dict is replaced by a scrubbed copy.
    """
    from empirica.core.redaction import ARTIFACT_TEXT_FIELDS, redact_artifact_fields, redact_for_storage

    for name in ARTIFACT_TEXT_FIELDS:
        value = getattr(args, name, None)
        if isinstance(value, str):
            setattr(args, name, redact_for_storage(value))
    return redact_artifact_fields(config_data) if isinstance(config_data, dict) else config_data


def _extract_scalar_fields(config_data, args):
    """Extract common scalar fields from config dict or CLI args.

    Also runs the visibility ladders-into-agreement check (write-time
    advisory). If ``--visibility shared/public`` is requested but the local
    mesh-sharing-agreement mirror has no agreement at the required layer,
    the visibility is downgraded with a stderr warning. Fails-open when the
    mirror is unbootstrapped — cortex enforces authoritatively on the
    consumer side. See ``empirica/core/visibility.py``.
    """
    output_format = "json" if config_data else getattr(args, "output", "json")
    session_id = (config_data or {}).get("session_id") or getattr(args, "session_id", None)
    project_id = (config_data or {}).get("project_id") or getattr(args, "project_id", None)
    goal_id = (config_data or {}).get("goal_id") or getattr(args, "goal_id", None)
    # CLI flag is --task-id (args.task_id); JSON config keeps 'subtask_id' as the
    # internal artifact field name. Both routes land in the same internal variable.
    subtask_id = (config_data or {}).get("subtask_id") or getattr(args, "task_id", None)
    impact = (config_data or {}).get("impact") or getattr(args, "impact", None)
    intended_visibility = (config_data or {}).get("visibility") or getattr(args, "visibility", None)

    from empirica.core.visibility import resolve_visibility_with_agreement

    visibility, warning = resolve_visibility_with_agreement(intended_visibility)
    if warning:
        print(warning, file=sys.stderr)

    return output_format, session_id, project_id, goal_id, subtask_id, impact, visibility


def _resolve_session_for_artifact(session_id, project_id):
    """Auto-derive session_id and detect cross-project writes.

    Returns (session_id, is_cross_project).
    """
    if not session_id:
        session_id = R.session_id()

    is_cross_project = False
    if project_id:
        try:
            current_path = R.project_path()
            current_project_id = R.project_id_from_db(current_path) if current_path else None
            is_cross_project = current_project_id is None or project_id != current_project_id
        except Exception:
            is_cross_project = True

    if not session_id and is_cross_project:
        session_id = "cross-project"

    return session_id, is_cross_project


def _validate_artifact_required_fields(config_data, args, session_id, required_fields):
    """Validate that session_id and all required fields are present.

    Prints an error and exits if validation fails.
    """
    import sys

    if not required_fields:
        return

    missing = [f for f in required_fields if not ((config_data or {}).get(f) or getattr(args, f, None))]
    if not session_id or missing:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"Missing required: {', '.join(['session_id'] + missing) if not session_id else ', '.join(missing)}",
                    "hint": "Either run PREFLIGHT first, or provide --session-id explicitly",
                }
            )
        )
        sys.exit(1)


def _resolve_subject_for_artifact(config_data, args):
    """Resolve artifact subject from config, args, or project config."""
    subject = (config_data or {}).get("subject") or getattr(args, "subject", None)
    if subject is None:
        try:
            from empirica.config.project_config_loader import get_current_subject

            subject = get_current_subject()
        except Exception:
            pass
    return subject


def _resolve_project_id_for_artifact(project_id, session_id, db):
    """Resolve project_id via cascading fallbacks after DB is known.

    Falls back through: session lookup -> R.context() -> project_resolver -> hash.
    """
    if not project_id and session_id:
        try:
            cursor = db.conn.cursor()
            cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
            row = cursor.fetchone()
            if row and row["project_id"]:
                project_id = row["project_id"]
        except Exception:
            pass
        from empirica.utils.yaml_cache import own_copy_for_store

        applies, own = own_copy_for_store(getattr(db, "db_path", None), project_id)
        if applies:
            # A shared practice's store: its own copy, never the id an older session row still names (goal c4714d29).
            return own or UNRESOLVED_PROJECT_ID

    if not project_id:
        try:
            ctx = R.context()
            if ctx and ctx.get("project_id"):
                project_id = ctx["project_id"]
        except Exception:
            pass

    if not project_id:
        try:
            from empirica.cli.utils.project_resolver import resolve_project_id

            project_id = resolve_project_id(project_id, db)
        except Exception:
            pass

    if not project_id and session_id:
        # ONE sentinel, not a per-session hash.
        #
        # This was `md5(f"session-{session_id}")`, which INVENTED a project id.
        # The fallback's purpose is sound — a session with no resolvable project
        # should still be able to log something rather than lose the artifact —
        # but a UNIQUE key per session means N unresolved sessions mint N Qdrant
        # collections (`project_<md5>_eidetic`) that no reader can ever query,
        # because no reader knows those ids. Measured: 6 such collections holding
        # 45 points of real findings and dead-ends, growing from 3 the week
        # before. Each was individually invisible.
        #
        # The harm was the UNIQUENESS, not the fallback. One well-known sentinel
        # keeps the safety property and makes the residue a single queryable
        # bucket an operator can audit and a repair path can reattach.
        project_id = UNRESOLVED_PROJECT_ID
        logger.warning(
            "Artifact has no resolvable project — filing under %r. It is retrievable there, "
            "but will NOT surface in any project's retrieval until reattached.",
            UNRESOLVED_PROJECT_ID,
        )

    _warn_if_cwd_project_differs(project_id)
    return project_id


def _warn_if_cwd_project_differs(project_id: str | None) -> None:
    """Say so when the SESSION's project and the CWD's project disagree.

    A naked `finding-log` run from inside a different registered project writes to the
    session's project, not the directory's — while `get_active_project_path`'s
    stale-mapping guard simultaneously logs *"trusting cwd"*. Two ground truths, and a
    peer got a real foreign-context row in their graph because of it.

    **Which one SHOULD win is a design question** — are artifacts bound to the practice
    or to the directory? — and it is not settled here. What is settled is that the
    divergence stops being silent: a practitioner standing in project B whose row lands
    in project A now learns it at the moment of the write, rather than finding it in
    someone else's graph later.

    The guard's own docstring already records this exact class happening once before,
    between identity and db-path resolution: *"the warning came from the half that
    recovered, the data from the half that did not."* This is a third consumer of the
    same disagreement, so it warns rather than picking a side.
    """
    if not project_id:
        return
    try:
        from empirica.utils.yaml_cache import seat_project_id

        cwd_yaml = Path.cwd() / ".empirica" / "project.yaml"
        if not cwd_yaml.is_file():
            return
        cwd_pid = seat_project_id(Path.cwd())  # the seat's own id, not the tracked file's (goal c4714d29)
        if cwd_pid and str(cwd_pid) != str(project_id):
            logger.warning(
                "artifact project MISMATCH: writing to %s (from the session), but cwd is "
                "project %s. The row will NOT appear in this directory's graph — pass "
                "--project-id explicitly if you meant the directory.",
                str(project_id)[:8],
                str(cwd_pid)[:8],
            )
    except Exception:
        return  # a diagnostic must never break the write it is describing


def _canonical_goal_id(goal_id: str, db) -> str:
    """The full id of the goal a caller named, by exact id or unique prefix.

    A caller-supplied goal_id was used verbatim, so a short or mistyped id wrote
    an attached_to edge to a goal that does not exist; only a later dangling-edge
    prune noticed. The goal verbs already accept a unique prefix, so this does
    the same, and refuses rather than guess when nothing or several match.
    """
    cursor = db.conn.cursor()
    cursor.execute("SELECT id FROM goals WHERE id = ?", (goal_id,))
    if cursor.fetchone():
        return goal_id
    # Escape LIKE's wildcards: a "%" or "_" typed as a prefix must not match goals it does not spell (1.16.3 sweep).
    escaped = goal_id.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    cursor.execute("SELECT id FROM goals WHERE id LIKE ? ESCAPE '\\' LIMIT 4", (f"{escaped}%",))
    matches = [r["id"] if hasattr(r, "keys") else r[0] for r in cursor.fetchall()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ValueError(f"goal_id '{goal_id}' matches no goal (full id or unique prefix required)")
    raise ValueError(f"goal_id '{goal_id}' is ambiguous: matches {', '.join(m[:13] for m in matches)}")


def _resolve_goal_for_artifact(goal_id, session_id, db, transaction_id=None, project_id=None, bound_goal_ids=None):
    """Auto-link an artifact to the goal that owns the current work.

    Three tiers, most precise first. Session-only resolution was the 53%
    failure autonomy measured (655/1237 findings with a transaction_id had no
    goal_id, prop_764q2pdzgzfo5hzn4v6xxopywm): sessions are compaction
    boundaries, not lifecycle scopes, so a goal created in a PRIOR session —
    the normal shape for multi-session work — never matched the session tier
    and the artifact stayed orphaned.

    1. The open goal bound to the CURRENT transaction (created or activated in
       this window — goals-create/goals-claim stamp transaction_id).
    1b. The first still-open goal PREFLIGHT named in ``goal_ids``: a goal carried
       across transactions (``bound_goal_ids``; read from the transaction file
       when not given). A goal created in the window still comes first.
    2. The session's most recent open goal (original behavior).
    3. The project's most recent open in_progress goal — the cross-session
       tier. Excludes planned (queued, not being worked) and archived goals so
       a stale backlog entry cannot claim unrelated artifacts.
    """
    if goal_id:
        return _canonical_goal_id(goal_id, db)
    tiers = []
    if transaction_id:
        tiers.append(
            (
                "SELECT id FROM goals WHERE transaction_id = ? AND is_completed = 0 AND COALESCE(status, '') != 'abandoned' "
                "ORDER BY created_timestamp DESC LIMIT 1",
                (transaction_id,),
            )
        )
        if bound_goal_ids is None:
            bound_goal_ids = _bound_goal_ids(transaction_id)
        for bound in bound_goal_ids or []:
            tiers.append(
                (
                    "SELECT id FROM goals WHERE id = ? AND is_completed = 0 "
                    "AND COALESCE(status, '') NOT IN ('abandoned', 'completed')",
                    (bound,),
                )
            )
    if session_id:
        tiers.append(
            (
                "SELECT id FROM goals WHERE session_id = ? AND is_completed = 0 AND COALESCE(status, '') != 'abandoned' "
                "ORDER BY created_timestamp DESC LIMIT 1",
                (session_id,),
            )
        )
    if project_id:
        tiers.append(
            (
                "SELECT id FROM goals WHERE project_id = ? AND is_completed = 0 "
                "AND status = 'in_progress' AND COALESCE(archived, 0) = 0 "
                "ORDER BY created_timestamp DESC LIMIT 1",
                (project_id,),
            )
        )
    for query, params in tiers:
        try:
            cursor = db.conn.cursor()
            cursor.execute(query, params)
            row = cursor.fetchone()
            if row:
                return row["id"] if hasattr(row, "keys") else row[0]
        except Exception as e:
            # A tier RAISING is not a tier finding nothing: the artifact ships
            # unattached either way, but only one of those is a defect, and at
            # debug level they were indistinguishable (the 53%-orphaned finding).
            logger.warning(
                f"goal auto-attach: tier query FAILED ({type(e).__name__}: {e}); artifact may log without a goal"
            )
    return None


def _bound_goal_ids(transaction_id) -> list[str]:
    """The goals PREFLIGHT named for this transaction (``goal_ids`` on the transaction file); [] for another window's file."""
    try:
        tx = R.transaction_read() or {}
    except Exception:
        return []
    if tx.get("transaction_id") != transaction_id:
        return []
    return [g for g in tx.get("goal_ids") or [] if isinstance(g, str)]


def _resolve_transaction_id_for_artifact():
    """Resolve the current transaction ID, returning None on failure."""
    try:
        return R.transaction_id()
    except Exception:
        return None


def _resolve_ai_id_for_artifact(session_id, db):
    """Look up ai_id from the session record, defaulting to 'claude-code'."""
    ai_id = "claude-code"
    try:
        cursor = db.conn.cursor()
        cursor.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row:
            val = row["ai_id"] if hasattr(row, "keys") else row[0]
            if val:
                ai_id = val
    except Exception:
        pass
    return ai_id


def _resolve_entity_defaults(entity_type, entity_id, project_id):
    """Apply defaults: entity_type falls back to 'project', entity_id to project_id."""
    resolved_entity_type = entity_type or "project"
    resolved_entity_id = entity_id or (project_id if resolved_entity_type == "project" else None)
    return resolved_entity_type, resolved_entity_id


def _resolve_artifact_context(config_data, args, required_fields=None) -> dict[str, Any]:
    """Resolve common context needed by all artifact handlers.

    Consolidates session resolution, project resolution, entity params,
    transaction ID, goal auto-link, ai_id lookup, and subject detection
    into a single call. Each handler previously did this independently.

    Returns dict with: session_id, project_id, goal_id, transaction_id,
    entity_type, entity_id, via, ai_id, subject, output_format, db.
    Caller is responsible for closing db.
    """
    output_format, session_id, project_id, goal_id, subtask_id, impact, visibility = _extract_scalar_fields(
        config_data, args
    )
    entity_type, entity_id, via = _extract_entity_params(config_data, args)
    session_id, is_cross_project = _resolve_session_for_artifact(session_id, project_id)
    _validate_artifact_required_fields(config_data, args, session_id, required_fields)
    subject = _resolve_subject_for_artifact(config_data, args)
    db, project_id = _resolve_db_for_artifact(project_id)
    project_id = _resolve_project_id_for_artifact(project_id, session_id, db)
    transaction_id = _resolve_transaction_id_for_artifact()
    goal_id = _resolve_goal_for_artifact(goal_id, session_id, db, transaction_id=transaction_id, project_id=project_id)
    ai_id = _resolve_ai_id_for_artifact(session_id, db)
    resolved_entity_type, resolved_entity_id = _resolve_entity_defaults(entity_type, entity_id, project_id)

    return {
        "session_id": session_id,
        "project_id": project_id,
        "goal_id": goal_id,
        "subtask_id": subtask_id,
        "impact": impact,
        "subject": subject,
        "output_format": output_format,
        "entity_type": resolved_entity_type,
        "entity_id": resolved_entity_id,
        "via": via,
        "transaction_id": transaction_id,
        "ai_id": ai_id,
        "db": db,
        "is_cross_project": is_cross_project,
        "visibility": visibility,
    }


class UnresolvableProjectError(Exception):
    """`--project-id <name>` named a project that does not resolve. Never fall back.

    The old behaviour logged *"Could not resolve project X, using local DB"* and then
    wrote the row to the local database **still carrying the unresolved string as its
    project_id**. The message was wrong twice over: it did not use the local project
    (the row landed under a foreign key), and it reported a fallback as though a
    fallback were safe.

    The row is then invisible to every project view — not the caller's, not any
    registered one — and the command exits 0. **A typo in a project name silently
    strands an artifact.**

    Decision-downgraded-across-a-boundary: an inability to resolve is a DENY, and it
    was degrading to a silent ALLOW that wrote somewhere. Reported with a live repro
    by a peer whose side does keyed read-back verification after every cross-project
    write — which is the only reason it was ever seen.
    """


def project_refusal(name: str) -> dict[str, Any]:
    """Refusal payload naming what was asked for and which projects actually exist."""
    available: list[str] = []
    try:
        import sqlite3
        from pathlib import Path as _P

        ws = _P.home() / ".empirica" / "workspace" / "workspace.db"
        if ws.is_file():
            with sqlite3.connect(str(ws)) as conn:
                available = sorted(r[0] for r in conn.execute("SELECT name FROM global_projects") if r[0])
    except Exception:
        available = []
    return {
        "ok": False,
        "error": (
            f"Could not resolve project {name!r} — REFUSING to write. Falling back would strand "
            "the artifact under an unregistered key, invisible to every project view."
        ),
        "requested": name,
        "available_projects": available,
        "hint": (
            f"Registered projects: {', '.join(available) if available else 'none'}. "
            "Use an exact name or a project UUID, or omit --project-id to write locally."
        ),
    }


def _resolve_db_for_artifact(project_id: str | None):
    """Resolve the correct SessionDatabase for artifact writing.

    Routes on a project NAME **or a UUID** — see below. Raises
    UnresolvableProjectError rather than falling back.

    Returns (db, resolved_project_id).
    """
    from empirica.data.session_database import SessionDatabase

    if not project_id:
        return SessionDatabase(), project_id

    # A UUID USED TO SKIP ROUTING ENTIRELY. The guard was `not _is_uuid(project_id)`,
    # so passing a project's canonical UUID — the MOST precise identifier, the one you
    # reach for when you want certainty — fell straight through to the local database
    # with the target's project_id stamped on the row.
    #
    # The write then succeeded, and a caller-side read-back keyed on project_id
    # PASSED, while a session inside the target project read its own sessions.db and
    # never saw the artifact. Reported by a peer whose prevention experiment ran cold
    # because the primed subject was never exposed to the prior they had verified.
    #
    # A name resolves; a UUID resolves; only the exclusion was arbitrary.
    #
    # The local database is opened ONLY on the paths that need it. An earlier draft
    # constructed it up front, which broke every cross-project write launched from a
    # directory with no resolvable local project — a regression the isolated-env run
    # caught before it shipped. Routing to a target must not depend on the caller
    # having a local project at all.
    if _is_uuid(project_id):
        local_db = SessionDatabase()
        if _project_exists_locally(local_db, project_id):
            # The local project's own id. Routing it would be a no-op that could
            # refuse a write which works today on any box whose project has no
            # global_projects row, so this is answered before the registry.
            return local_db, project_id
        local_db.close()

    cross_db = _get_db_for_project(project_id)
    if cross_db is None:
        raise UnresolvableProjectError(project_id)
    resolved = cross_db.resolve_project_id(project_id)
    resolved = _own_copy_in_target(cross_db, resolved)
    if not resolved:
        # The DB opened but the target is not a project in it. Same refusal: a
        # half-resolution is still an unresolved target.
        cross_db.close()
        raise UnresolvableProjectError(project_id)
    logger.info(f"Cross-project write: targeting '{project_id}' → {resolved[:8]}...")
    return cross_db, resolved


def _project_exists_locally(db, project_id: str) -> bool:
    """Is `project_id` the project this database already holds?

    Answered from the local db rather than the registry, because an unregistered
    local project is a normal state and must not become a refusal.
    """
    try:
        cur = db.conn.cursor()
        cur.execute("SELECT 1 FROM projects WHERE id = ? LIMIT 1", (project_id,))
        return cur.fetchone() is not None
    except Exception:
        # Unknown rather than false: if we cannot tell, treat it as local and let the
        # write proceed as it did before this change. A resolution failure must not
        # silently convert into a cross-project route.
        return True


def _own_copy_in_target(db, resolved):
    """In a target that is a clone of a shared practice, its own copy, whatever its store maps the name to: the store
    may still hold another member's id (goal c4714d29)."""
    try:
        from empirica.utils.yaml_cache import shared_seat

        db_path = Path(str(getattr(db, "db_path", "") or ""))
        if db_path.name == "sessions.db" and db_path.parent.name == "sessions":
            applies, own = shared_seat(db_path.parent.parent.parent)
            if applies:
                return own
    except Exception:
        pass
    return resolved


def _get_db_for_project(project_name_or_id: str):
    """Get SessionDatabase for a specific project by name or UUID.

    Resolves project → trajectory_path (from workspace.db) → sessions.db.
    Used for cross-project artifact writing without project-switch.

    Args:
        project_name_or_id: Project name (e.g., "empirica-cortex") or UUID

    Returns:
        SessionDatabase instance connected to the target project's DB,
        or None if the project can't be resolved.
    """
    import sqlite3

    from empirica.data.session_database import SessionDatabase

    workspace_db = get_workspace_db_path()
    if not workspace_db.exists():
        return None

    try:
        conn = sqlite3.connect(str(workspace_db))
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Try by name first, then by UUID
        cursor.execute(
            "SELECT trajectory_path FROM global_projects WHERE name = ? OR id = ?",
            (project_name_or_id, project_name_or_id),
        )
        row = cursor.fetchone()
        conn.close()

        if not row or not row["trajectory_path"]:
            return None

        trajectory_path = row["trajectory_path"]
        # trajectory_path may point to .empirica/ dir or project root
        if trajectory_path.endswith(".empirica"):
            db_path = Path(trajectory_path) / "sessions" / "sessions.db"
        else:
            db_path = Path(trajectory_path) / ".empirica" / "sessions" / "sessions.db"

        if not db_path.exists():
            logger.warning(f"Cross-project DB not found: {db_path}")
            return None

        return SessionDatabase(db_path=str(db_path))

    except Exception as e:
        logger.warning(f"Failed to resolve project DB for '{project_name_or_id}': {e}")
        return None


def _create_entity_artifact_link(
    artifact_type: str,
    artifact_id: str,
    entity_type: str,
    entity_id: str,
    project_path: str | None = None,
    discovered_via: str | None = None,
    transaction_id: str | None = None,
    engagement_id: str | None = None,
):
    """Create cross-reference in workspace.db entity_artifacts table.

    Called after artifact insert when entity_type is not 'project'.
    Links artifacts in sessions.db to entities (org, contact, engagement)
    in workspace.db for cross-entity discovery.
    """
    if not entity_type or entity_type == "project":
        return  # No cross-link needed for project-scoped artifacts

    import time
    import uuid

    workspace_db = get_workspace_db_path()
    if not workspace_db.exists():
        logger.debug("Workspace DB not found, skipping entity_artifacts link")
        return

    # Resolve artifact_source (trajectory_path for this project)
    if not project_path:
        try:
            project_path = R.project_path()
        except Exception:
            pass

    # artifact_source = trajectory_path (.empirica dir), NOT full sessions.db path
    # EntityArtifactStore._populate_content() appends /sessions/sessions.db
    artifact_source = str(Path(project_path) / ".empirica") if project_path else None

    try:
        conn = sqlite3.connect(str(workspace_db))
        conn.execute(
            """
            INSERT OR IGNORE INTO entity_artifacts (
                id, artifact_type, artifact_id, artifact_source,
                entity_type, entity_id, relationship, relevance,
                discovered_via, engagement_id, transaction_id,
                created_at, created_by_ai
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                str(uuid.uuid4()),
                artifact_type,
                artifact_id,
                artifact_source,
                entity_type,
                entity_id,
                "about",  # default relationship
                1.0,
                discovered_via,
                engagement_id,
                transaction_id,
                time.time(),
                "claude-code",
            ),
        )
        conn.commit()
        conn.close()
        logger.info(f"🔗 Entity artifact linked: {artifact_type} → {entity_type}/{entity_id[:8]}...")
    except Exception as e:
        logger.debug(f"Entity artifact link failed (non-fatal): {e}")


def _extract_entity_params(config_data, args):
    """Extract entity_type, entity_id, via from config or CLI args.

    Falls back to active engagement if no entity explicitly specified.
    Returns (entity_type, entity_id, via) tuple.
    """
    if config_data:
        entity_type = config_data.get("entity_type")
        entity_id = config_data.get("entity_id")
        via = config_data.get("via")
    else:
        entity_type = getattr(args, "entity_type", None)
        entity_id = getattr(args, "entity_id", None)
        via = getattr(args, "via", None)

    # Auto-inherit from active engagement if no entity explicitly specified
    if not entity_type or entity_type == "project":
        try:
            active_eng = R.engagement()
            if active_eng:
                entity_type = "engagement"
                entity_id = active_eng
        except Exception:
            pass

    return entity_type, entity_id, via


def handle_engagement_focus_command(args):
    """Handle engagement-focus command — set active engagement for auto-linking."""
    try:
        from empirica.utils.session_resolver import set_active_engagement

        if getattr(args, "clear", False):
            # Clear engagement by setting to None
            tx_data = R.transaction_read()
            if tx_data and tx_data.get("active_engagement"):
                import os
                import tempfile
                from pathlib import Path

                tx_data.pop("active_engagement", None)
                tx_data["updated_at"] = __import__("time").time()

                # Find the transaction file path (same logic as set_active_engagement)
                suffix = R.instance_suffix()
                project_path = R.project_path()
                if project_path:
                    tx_path = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"
                else:
                    tx_path = Path.home() / ".empirica" / f"active_transaction{suffix}.json"

                tmp_fd, tmp_path = tempfile.mkstemp(dir=str(tx_path.parent))
                try:
                    with os.fdopen(tmp_fd, "w") as tmp_f:
                        json.dump(tx_data, tmp_f, indent=2)
                    os.replace(tmp_path, str(tx_path))
                except BaseException:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

                print(json.dumps({"ok": True, "action": "cleared"}))
            else:
                print(json.dumps({"ok": True, "action": "no_engagement_set"}))
            return

        engagement_id = getattr(args, "engagement_id", None)
        if not engagement_id:
            print(json.dumps({"ok": False, "error": "engagement_id required"}))
            return 1

        ok = set_active_engagement(engagement_id)
        if ok:
            print(
                json.dumps(
                    {
                        "ok": True,
                        "engagement_id": engagement_id,
                        "message": f"Engagement focused: {engagement_id}. All artifacts will auto-link.",
                    }
                )
            )
        else:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "No active transaction. Run PREFLIGHT first.",
                    }
                )
            )
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}))


def _store_finding_git_notes(
    finding_id, project_id, session_id, ai_id, finding, impact, goal_id, subtask_id, subject
) -> bool:
    """Store finding in git notes (canonical source). Non-fatal on failure."""
    try:
        from empirica.core.canonical.empirica_git.finding_store import GitFindingStore

        stored = GitFindingStore().store_finding(
            finding_id=finding_id,
            project_id=project_id,
            session_id=session_id,
            ai_id=ai_id,
            finding=finding,
            impact=impact,
            goal_id=goal_id,
            subtask_id=subtask_id,
            subject=subject,
        )
        if stored:
            logger.info(f"✓ Finding {finding_id[:8]} stored in git notes")
        return stored
    except Exception as e:
        logger.warning(f"Git notes storage failed: {e}")
        return False


def _embed_finding_qdrant(project_id, finding_id, finding, session_id, goal_id, subtask_id, subject, impact) -> bool:
    """Auto-embed finding to Qdrant for semantic search. Non-fatal on failure."""
    if not (project_id and finding_id):
        return False
    try:
        from datetime import datetime

        from empirica.core.qdrant.vector_store import embed_single_memory_item

        return embed_single_memory_item(
            project_id=project_id,
            item_id=finding_id,
            text=finding,
            item_type="finding",
            session_id=session_id,
            goal_id=goal_id,
            subtask_id=subtask_id,
            subject=subject,
            impact=impact,
            timestamp=datetime.now().isoformat(),
        )
    except Exception as e:
        logger.warning(f"Auto-embed failed: {e}")
        return False


def _embed_warning(embedded: bool, kind: str, project_id: str | None = None) -> str | None:
    """A line for the operator when Qdrant is in use and the artifact was NOT embedded, else None.

    The embed is deliberately non-fatal, so a failure used to leave only a ``logger.warning`` nobody reads, and the artifact
    was simply missing from semantic search until a rebuild (and a rebuild used to drop old findings too). On a box without
    Qdrant "not embedded" is the configuration, not a fault, so that case stays quiet.
    """
    if embedded:
        return None
    try:
        from empirica.core.qdrant.connection import _check_qdrant_available, semantic_layer_status

        if not _check_qdrant_available():
            return None
        status = semantic_layer_status(
            project_id
        )  # only on this failure path: it asks the server for THIS project's store
    except Exception:
        return None
    if status.get("qdrant") != "reachable":
        # It said "Qdrant is available" here when no server answered: the library was installed, nothing more.
        return (
            f"{kind} stored but not embedded: {status.get('reason')}. `empirica project-embed` adds it once Qdrant runs"
        )
    return f"{kind} stored but not embedded in the search index (Qdrant answered; embedding failed): `empirica project-embed` repairs it"


#: A finding creates a new eidetic fact at logging only at this impact or more; it may always confirm an existing one.
EIDETIC_AT_LOG_MIN_IMPACT = 0.5


def _stored_impact(finding_id) -> float | None:
    """The impact the finding was stored with, or None when it cannot be read."""
    try:
        from empirica.data.impact_value import _as_number
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            row = db.conn.execute("SELECT impact FROM project_findings WHERE id = ?", (finding_id,)).fetchone()
        finally:
            db.close()
        return _as_number(row[0]) if row else None
    except Exception:
        return None


def _ingest_finding_eidetic(project_id, finding_id, finding, subject, impact, session_id):
    """Add finding to eidetic layer for confidence tracking. Returns 'created'|'confirmed'|None."""
    if not (project_id and finding_id):
        return None
    try:
        import hashlib

        from empirica.core.fact_confidence import finding_fact_confidence
        from empirica.core.qdrant.vector_store import confirm_eidetic_fact, embed_eidetic

        content_hash = hashlib.md5(finding.encode()).hexdigest()
        if confirm_eidetic_fact(project_id, content_hash, session_id):
            return "confirmed"
        from empirica.data.impact_value import _as_number

        level = _as_number(impact)
        if level is None:
            level = _stored_impact(finding_id)  # finding-log without --impact stores the CASCADE impact (1.18.5 sweep)
        if level is not None and level < EIDETIC_AT_LOG_MIN_IMPACT:
            return None  # a new fact waits for project-embed's rehydrate at gardening (David 2026-12-10, decision bcd7fe73)
        if embed_eidetic(
            project_id=project_id,
            fact_id=finding_id,
            content=finding,
            fact_type="fact",
            domain=subject,
            confidence=finding_fact_confidence(impact),
            confirmation_count=1,
            source_sessions=[session_id] if session_id else [],
            source_findings=[finding_id],
            tags=[subject] if subject else [],
        ):
            return "created"
    except Exception as e:
        logger.warning(f"Eidetic ingestion failed: {e}")
    return None


def _decay_related_lessons(finding, subject, project_id) -> list:
    """Immune-system glue for finding-log → lesson decay. DISABLED (see below)."""
    # DISABLED 2026-05-28 (converged w/ cortex, decay thread prop_j7y7f4): the
    # underlying LessonStorageManager.decay_related_lessons fires on keyword
    # overlap (>=2 shared keywords), not actual contradiction — so a CONFIRMATORY
    # finding decayed the lesson it confirmed (autoimmune erosion of the knowledge
    # it should reinforce). Stop the erosion now; the machinery in storage.py stays
    # intact.
    #
    # STILL DISABLED, and the reason has changed: the LEXICAL predicate that was
    # supposed to gate the re-enable was built (v1.13.26), measured, and retired
    # (v1.13.27): over this practice's whole corpus — 6,704 artifacts, 9,064,779
    # pairs — it fired ZERO times, and its own motivating example failed its own
    # threshold on English inflection. So the gate is NOT "someone still has to
    # write the predicate"; it is that lexical matching over artifact prose cannot
    # separate agreement from contradiction, which is why the original decay was
    # autoimmune in the first place.
    #
    # The behavioural signal that CAN gate it already exists: a transaction claim
    # adjudicated `refuted` at POSTFLIGHT is a contradiction established by running
    # the thing (empirica/core/claims.py). Re-enabling decay on THAT is a live
    # option; re-enabling it on text similarity is a known dead end.
    return []


def _decay_eidetic_by_finding(project_id, finding, subject) -> int:
    """Immune-system glue for finding-log → eidetic decay. DISABLED (see below)."""
    # DISABLED 2026-05-28 (converged w/ cortex, decay thread prop_j7y7f4):
    # qdrant.decay.decay_eidetic_by_finding decays on cosine similarity >= 0.85
    # with no opposition check — a confirmatory finding decayed the fact it
    # confirmed (inverse of confirm->raise). Stop the erosion now; the machinery
    # in qdrant/decay.py stays intact.
    #
    # STILL DISABLED, same corrected reason as _decay_related_lessons above:
    # the lexical gate was built, measured at zero yield, and retired in v1.13.27.
    # Text similarity cannot separate agreement from contradiction; the behavioural
    # `refuted` verdict in empirica/core/claims.py can.
    return 0


def handle_finding_log_command(args):
    """Handle finding-log command - AI-first with config file support"""
    db = None
    try:
        config_data = _parse_config_input(args)
        ctx = _resolve_artifact_context(config_data, args, required_fields=["finding"])
        db = ctx["db"]

        # Extract finding-specific fields
        finding = (config_data or {}).get("finding") or getattr(args, "finding", None)
        # Optional rich markdown body (renders in extension + skill surfaces)
        description = (config_data or {}).get("description") or getattr(args, "description", None)

        # Show project context (quiet mode)
        if ctx["output_format"] != "json":
            from empirica.cli.cli_utils import print_project_context

            print_project_context(quiet=True)

        # Extract source IDs (from --source flags or config)
        source_ids = list((config_data or {}).get("source_ids") or getattr(args, "source_ids", None) or [])
        # Inline citation: --cite creates the source AND links it in one call (no
        # separate source-add step). Prepend the fresh id so it links like any --source.
        new_sid = _create_inline_source(args, ctx, db, config_data or {})
        if new_sid:
            source_ids.insert(0, new_sid)
        # Source-aware Sentinel substrate: optional intuition|search|mixed tag
        epistemic_source = (config_data or {}).get("epistemic_source") or getattr(args, "epistemic_source", None)

        # Content-aware provenance nudge (non-blocking)
        _warn_unsourced_citations_if_needed(args, finding, config=config_data)

        # Store to SQLite (durable)
        finding_id = db.log_finding(
            project_id=ctx["project_id"],
            session_id=ctx["session_id"],
            finding=finding,
            goal_id=ctx["goal_id"],
            subtask_id=ctx["subtask_id"],
            subject=ctx["subject"],
            impact=ctx["impact"],
            transaction_id=ctx["transaction_id"],
            entity_type=ctx["entity_type"],
            entity_id=ctx["entity_id"],
            source_ids=source_ids,
            visibility=ctx["visibility"],
            epistemic_source=epistemic_source,
            description=description,
        )

        # Entity cross-link
        if ctx["via"] and ctx["entity_type"] != "project" and ctx["entity_id"]:
            _create_entity_artifact_link(
                artifact_type="finding",
                artifact_id=finding_id,
                entity_type=ctx["entity_type"],
                entity_id=ctx["entity_id"],
                discovered_via=ctx["via"],
                transaction_id=ctx["transaction_id"],
            )

        # Aliases for readability in unique logic below
        project_id = ctx["project_id"]
        session_id = ctx["session_id"]
        ai_id = ctx["ai_id"]
        goal_id = ctx["goal_id"]
        subtask_id = ctx["subtask_id"]
        subject = ctx["subject"]
        impact = ctx["impact"]
        output_format = ctx["output_format"]
        entity_type = ctx["entity_type"]
        entity_id = ctx["entity_id"]
        via = ctx["via"]

        db.close()
        db = None  # Prevent double-close in finally

        # Multi-layer storage: git notes → Qdrant → eidetic → immune system
        git_stored = _store_finding_git_notes(
            finding_id, project_id, session_id, ai_id, finding, impact, goal_id, subtask_id, subject
        )
        embedded = _embed_finding_qdrant(
            project_id, finding_id, finding, session_id, goal_id, subtask_id, subject, impact
        )
        embed_warning = _embed_warning(embedded, "finding", project_id)
        if embed_warning:
            print(f"warning: {embed_warning}", file=sys.stderr)
        eidetic_result = _ingest_finding_eidetic(project_id, finding_id, finding, subject, impact, session_id)
        decayed_lessons = _decay_related_lessons(finding, subject, project_id)
        eidetic_decayed = _decay_eidetic_by_finding(project_id, finding, subject)

        # Inline edges (--edge / --related-to)
        edges_declared = _collect_edges_from_args(args)
        edges_wired = _persist_edges("finding", finding_id, edges_declared) if edges_declared else 0

        suggested_links = _suggest_links_safe(project_id, finding, finding_id)

        result = {
            "ok": True,
            "finding_id": finding_id,
            "edges_wired": edges_wired,
            "project_id": project_id if project_id else None,
            "session_id": session_id,
            "entity_type": entity_type or "project",
            "entity_id": entity_id,
            "via": via,
            "source_ids": source_ids,
            "git_stored": git_stored,  # Git notes for sync
            "embedded": embedded,
            "embed_warning": embed_warning,
            "eidetic": eidetic_result,  # "created" | "confirmed" | None
            "immune_decay": decayed_lessons if decayed_lessons else None,  # Lessons affected by this finding
            "eidetic_decayed": eidetic_decayed if eidetic_decayed else None,
            "suggested_links": suggested_links,
            "message": "Finding logged to project scope",
        }
        # A lexical contradiction warning used to be computed here and is retired.
        # It fired ZERO times across 9,064,779 pairs of this practice's 6,704
        # artifacts, and its own docstring's motivating example — "the gate blocks
        # praxic tools" vs "the gate does NOT block praxic tools" — does not fire
        # either, because English inflection ("blocks"/"block") drops the overlap
        # under its own threshold. The replacement is behavioural and already
        # running: a claim adjudicated `refuted` at POSTFLIGHT is a contradiction
        # established by observation, and `claims._refutation` names what it
        # contradicts. Retired in v1.13.27 after measuring ZERO fires over 6,704
        # artifacts / 9,064,779 pairs; the module is gone as of v1.13.28.

        # Format output (AI-first = JSON by default)
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            # Human-readable output (legacy)
            print("✅ Finding logged successfully")
            print(f"   Finding ID: {finding_id}")
            if project_id:
                print(f"   Project: {project_id[:8]}...")
            if git_stored:
                print("   📝 Stored in git notes for sync")
            if embedded:
                print("   🔍 Auto-embedded for semantic search")
            if decayed_lessons:
                print(f"   🛡️ IMMUNE: Decayed {len(decayed_lessons)} related lesson(s)")
                for dl in decayed_lessons:
                    print(f"      - {dl['name']}: {dl['previous_confidence']:.2f} → {dl['new_confidence']:.2f}")

        return 0  # Success

    except UnresolvableProjectError as e:
        # Refuse LOUDLY and legibly rather than through the generic handler: the
        # caller needs the list of projects that DO exist, which a stringified
        # exception cannot carry.
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Finding log", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


def _due_or_refuse(config_data, args, output_format) -> tuple[bool, str | None]:
    """(True, date or None) for a readable ``--due``/``due``; (False, None) after printing the refusal."""
    try:
        return True, due_option(config_data, args)
    except DueDateError as e:
        print(json.dumps({"ok": False, "error": str(e)}) if output_format == "json" else f"❌ {e}")
        return False, None


def handle_unknown_log_command(args):
    """Handle unknown-log command - AI-first with config file support"""
    db = None
    try:
        config_data = _parse_config_input(args)
        ctx = _resolve_artifact_context(config_data, args, required_fields=["unknown"])
        db = ctx["db"]

        # Extract unknown-specific fields
        unknown = (config_data or {}).get("unknown") or getattr(args, "unknown", None)
        description = (config_data or {}).get("description") or getattr(args, "description", None)
        epistemic_source = (config_data or {}).get("epistemic_source") or getattr(args, "epistemic_source", None)

        # Show project context (quiet mode)
        if ctx["output_format"] != "json":
            from empirica.cli.cli_utils import print_project_context

            print_project_context(quiet=True)

        # Content-aware provenance nudge (non-blocking)
        _warn_unsourced_citations_if_needed(args, unknown, config=config_data)
        due_ok, due_at = _due_or_refuse(config_data, args, ctx["output_format"])
        if not due_ok:
            return 1

        # Store to SQLite (durable)
        source_ids = _resolve_source_ids(args, ctx, db, locals().get("config_data"))
        unknown_id = db.log_unknown(
            project_id=ctx["project_id"],
            session_id=ctx["session_id"],
            unknown=unknown,
            goal_id=ctx["goal_id"],
            subtask_id=ctx["subtask_id"],
            subject=ctx["subject"],
            impact=ctx["impact"],
            transaction_id=ctx["transaction_id"],
            entity_type=ctx["entity_type"],
            entity_id=ctx["entity_id"],
            visibility=ctx["visibility"],
            epistemic_source=epistemic_source,
            description=description,
            source_ids=source_ids,
        )
        stamped_due = stamp_due(db.conn, "unknown", unknown_id, due_at)

        # Entity cross-link
        if ctx["via"] and ctx["entity_type"] != "project" and ctx["entity_id"]:
            _create_entity_artifact_link(
                artifact_type="unknown",
                artifact_id=unknown_id,
                entity_type=ctx["entity_type"],
                entity_id=ctx["entity_id"],
                discovered_via=ctx["via"],
                transaction_id=ctx["transaction_id"],
            )

        # Aliases for readability in unique logic below
        project_id = ctx["project_id"]
        session_id = ctx["session_id"]
        ai_id = ctx["ai_id"]
        goal_id = ctx["goal_id"]
        subtask_id = ctx["subtask_id"]
        subject = ctx["subject"]
        impact = ctx["impact"]
        output_format = ctx["output_format"]

        db.close()
        db = None  # Prevent double-close in finally

        # GIT NOTES: Store unknown in git notes for sync (canonical source)
        git_stored = False
        try:
            from empirica.core.canonical.empirica_git.unknown_store import GitUnknownStore

            git_store = GitUnknownStore()

            git_stored = git_store.store_unknown(
                unknown_id=unknown_id,
                project_id=project_id,
                session_id=session_id,
                ai_id=ai_id,
                unknown=unknown,
                goal_id=goal_id,
                subtask_id=subtask_id,
                due_at=stamped_due.get("due_at"),  # what the row carries, not the argument (a closed row takes none)
            )
            if git_stored:
                logger.info(f"✓ Unknown {unknown_id[:8]} stored in git notes")
        except Exception as git_err:
            # Non-fatal - log but continue
            logger.warning(f"Git notes storage failed: {git_err}")

        # AUTO-EMBED: Add unknown to Qdrant for semantic search
        embedded = False
        if project_id and unknown_id:
            try:
                from datetime import datetime

                from empirica.core.qdrant.vector_store import embed_single_memory_item

                embedded = embed_single_memory_item(
                    project_id=project_id,
                    item_id=unknown_id,
                    text=unknown,
                    item_type="unknown",
                    session_id=session_id,
                    goal_id=goal_id,
                    subtask_id=subtask_id,
                    subject=subject,
                    impact=impact,
                    is_resolved=False,
                    timestamp=datetime.now().isoformat(),
                )
            except Exception as embed_err:
                # Non-fatal - log but continue
                logger.warning(f"Auto-embed failed: {embed_err}")

        # Inline edges (--edge / --related-to)
        edges_declared = _collect_edges_from_args(args)
        edges_wired = _persist_edges("unknown", unknown_id, edges_declared) if edges_declared else 0

        suggested_links = _suggest_links_safe(project_id, unknown, unknown_id)

        result = {
            "ok": True,
            "unknown_id": unknown_id,
            "edges_wired": edges_wired,
            "project_id": project_id if project_id else None,
            "session_id": session_id,
            "entity_type": ctx["entity_type"],
            "entity_id": ctx["entity_id"],
            "via": ctx["via"],
            "git_stored": git_stored,  # Git notes for sync
            "embedded": embedded,
            "suggested_links": suggested_links,
            "message": "Unknown logged to project scope",
        }
        result.update(due_fields("unknown", stamped_due, hint=True))

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("✅ Unknown logged successfully")
            print(f"   Unknown ID: {unknown_id}")
            if project_id:
                print(f"   Project: {project_id[:8]}...")
            if git_stored:
                print("   📝 Stored in git notes for sync")
            if embedded:
                print("   🔍 Auto-embedded for semantic search")

        return 0  # Success

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Unknown log", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


def _full_artifact_id(db, table: str, prefix: str) -> str | None:
    """The full id behind a prefix a resolve verb was given, or None when it is not unique. Never raises."""
    try:
        from empirica.data.id_guard import resolve_id_prefix

        full, error = resolve_id_prefix(db.conn.cursor(), table, "id", prefix)
        return None if error else full
    except Exception as exc:
        logger.debug(f"could not expand {prefix!r} in {table}: {exc}")
        return None


def _stamp_resolved_note(namespace: str, artifact_id: str, fields: dict) -> None:
    """Mirror a sqlite resolution into the artifact's ACTIVE git note, as `resolve-artifacts` and the REST routes do.

    Notes are the canonical log and a from-notes rebuild re-creates the row from them, so a resolution left only in sqlite is undone by
    the next rebuild. Best-effort and quiet: no repository, or an artifact with no note, simply has nothing to stamp, and the stamper
    already logs a warning when a note exists that it could not reach.
    """
    try:
        from empirica.cli.command_handlers.graph_commands import _stamp_note_resolution

        _stamp_note_resolution(namespace, artifact_id, fields, None)
    except Exception as exc:
        logger.warning(f"note stamp after resolve failed for {namespace}/{artifact_id}: {exc}")


def handle_unknown_resolve_command(args):
    """Handle unknown-resolve command"""
    try:
        from empirica.data.session_database import SessionDatabase

        unknown_id = getattr(args, "unknown_id", None)
        resolved_by = getattr(args, "resolved_by", None)
        resolution_finding_id = getattr(args, "resolution_finding_id", None)
        output_format = getattr(args, "output", "json")

        if not unknown_id or not resolved_by:
            result = {"ok": False, "error": "unknown_id and resolved_by are required"}
            print(json.dumps(result))
            return 1

        # Resolve the unknown
        db = SessionDatabase()
        full_id = _full_artifact_id(
            db, "project_unknowns", unknown_id
        )  # the note is keyed by the full id; the verb takes a prefix
        resolved = db.resolve_unknown(
            unknown_id=unknown_id,
            resolved_by=resolved_by,
            resolution_finding_id=resolution_finding_id,
        )
        db.close()
        if resolved:
            _stamp_resolved_note(
                "unknowns",
                full_id or unknown_id,
                {"resolved": True, "resolved_by": resolved_by, "resolved_timestamp": time.time()},
            )

        # #390 (FrancisFerrero): this reported "resolved successfully" for ids that
        # match nothing. A resolution that changed no row is not a resolution, and
        # saying otherwise means a typo'd id reads exactly like a real close.
        if not resolved:
            err = {
                "ok": False,
                "unknown_id": unknown_id,
                "error": f"No unknown matched {unknown_id!r} — nothing was resolved",
            }
            if output_format == "json":
                print(json.dumps(err, indent=2))
            else:
                print(f"❌ No unknown matched {unknown_id[:8]}… — nothing was resolved")
            return 1

        # Format output
        result = {
            "ok": True,
            "unknown_id": unknown_id,
            "resolved_by": resolved_by,
            "resolution_finding_id": resolution_finding_id,
            "message": "Unknown resolved successfully",
        }

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("✅ Unknown resolved successfully")
            print(f"   Unknown ID: {unknown_id[:8]}...")
            print(f"   Resolved by: {resolved_by}")
            if resolution_finding_id:
                print(f"   Linked finding: {resolution_finding_id[:8]}...")

        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Unknown resolve", getattr(args, "verbose", False))
        return 1


def _resolve_dependents_safe(db, artifact_id: str) -> list:
    """Artifacts in THIS graph that rest on the one just resolved. Best-effort.

    Resolving a premise used to be terminal: everything built on it kept full
    retrieval weight and went on being served as though nothing had changed.
    Surfacing the dependents at the moment of resolution is the cheapest point
    to catch that — the practitioner still has the reasoning in mind.

    Never fails the resolution. The write already succeeded by the time this
    runs, and a reporting failure must not turn a completed correction into an
    error the caller retries.
    """
    try:
        from empirica.core.derived_confidence import dependents_of

        cursor = db.conn.cursor()
        # `finding-resolve` accepts an 8+ char PREFIX, but artifact_edges stores
        # full ids — looking up the prefix directly would match no edges and
        # report "no dependents" for an artifact that has them. Silent, and
        # exactly the kind of false-clean this whole mechanism exists to stop.
        if len(artifact_id) < 36:
            cursor.execute(
                "SELECT id FROM project_findings WHERE id LIKE ? LIMIT 2",
                (artifact_id + "%",),
            )
            rows = cursor.fetchall()
            if len(rows) != 1:
                return []  # ambiguous or gone; the resolution itself already reported
            artifact_id = rows[0][0]
        return dependents_of(cursor, artifact_id)
    except Exception as e:
        # Logged, not swallowed. A silent [] here is indistinguishable from
        # "this artifact has no dependents" — which is the unfalsifiable-success
        # shape the whole dependent walk exists to prevent.
        logger.debug(f"_resolve_dependents_safe({artifact_id[:8]}): {e}")
        return []


def handle_finding_resolve_command(args):
    """Handle finding-resolve command (#307 — the prune primitive).

    Marks a finding resolved/superseded: kept for history, dropped from live
    retrieval. Findings are the fruit that must be pluckable — recency-decay only
    knows 'old', never 'superseded'.
    """
    try:
        from empirica.data.session_database import SessionDatabase

        finding_id = getattr(args, "finding_id", None)
        resolution = getattr(args, "resolution", None)
        superseded_by = getattr(args, "superseded_by", None)
        resolution_kind = getattr(args, "resolution_kind", None)
        output_format = getattr(args, "output", "json")

        if not finding_id or not resolution:
            print(json.dumps({"ok": False, "error": "finding_id and --resolution are required"}))
            return 1

        from empirica.data.resolution_kind import UnresolvableFindingRef, canonical_finding_id

        db = SessionDatabase()
        try:
            # Expanded here as well as in the repository, so the receipt shows the
            # full id that was stored and not the eight characters that were typed.
            superseded_by = canonical_finding_id(db.conn.execute, superseded_by)
        except UnresolvableFindingRef as e:
            db.close()
            print(
                json.dumps({"ok": False, "error": str(e), "hint": "pass the replacement finding's id, 8+ characters"})
            )
            return 1
        full_id = _full_artifact_id(db, "project_findings", finding_id)
        updated = db.resolve_finding(
            finding_id, resolution, superseded_by=superseded_by, resolution_kind=resolution_kind
        )
        dependents = _resolve_dependents_safe(db, finding_id) if updated else []
        db.close()
        if updated:
            from empirica.data.resolution_kind import normalize_resolution_kind

            _stamp_resolved_note(
                "findings",
                full_id or finding_id,
                {
                    "is_resolved": True,
                    "resolution": resolution,
                    "resolution_kind": normalize_resolution_kind(resolution_kind),
                    "resolved_timestamp": time.time(),
                    "superseded_by": superseded_by,
                },
            )

        if not updated:
            print(json.dumps({"ok": False, "error": f"no finding matched {finding_id!r} (full id or 8+ char prefix)"}))
            return 1

        result = {
            "ok": True,
            "finding_id": finding_id,
            "resolution": resolution,
            "resolution_kind": resolution_kind,
            "superseded_by": superseded_by,
            "message": "Finding resolved (kept for history, dropped from live retrieval)",
        }
        if not resolution_kind:
            # An omitted --kind stores NULL and used to render identically to a
            # classified resolution, so nothing ever surfaced the choice. The
            # cost is measurable: 1344 of 1604 resolutions in this practice carry
            # no kind, and `mistyped` has zero uses across two practices — a
            # vocabulary that shipped without the behaviour.
            #
            # NOT made required (breaks every existing caller) and NOT defaulted
            # (defaulting is how a ledger ends up reading 1267 `stale` to 1
            # `retracted` — the practice looks as though it was never wrong).
            # Named at the one moment the practitioner still holds the judgement.
            result["resolution_kind_note"] = (
                "unclassified — this resolution records THAT it closed, not WHY. "
                "stale: true when written, since aged out · superseded: replaced by a named "
                "newer artifact (--superseded-by) · retracted: was WRONG · mistyped: was never "
                "this artifact type. Re-run with --kind to make it queryable; a ledger that "
                "cannot distinguish its ageing from its errors cannot calibrate on either."
            )
        if dependents:
            result["dependents"] = dependents
            result["dependents_note"] = (
                f"{len(dependents)} artifact(s) in this graph rest on the one you just resolved. "
                "They are NOT automatically wrong — they are now unsupported, which is a different "
                "thing, and only you can tell which of the two each one is. Nothing was changed."
            )
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            kind_note = f" [{resolution_kind}]" if resolution_kind else ""
            print(f"✅ Finding resolved: {finding_id[:8]}...{kind_note} ({resolution})")
            if superseded_by:
                print(f"   superseded by: {superseded_by[:8]}...")
            if dependents:
                print(f"\n⚠  {len(dependents)} artifact(s) rest on this one — unsupported now, not wrong:")
                for d in dependents:
                    print(f"   {d['id'][:8]}  {d['type'] or '?':<10} via {d['relation']:<12} {d['text'] or ''}")
                print("   Nothing was changed. Judge each one.")
        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Finding resolve", getattr(args, "verbose", False))
        return 1


def _resolve_project_id_from_context(cursor, session_id, project_id):
    """Auto-derive project_id from session_id or active context."""
    if project_id:
        return project_id

    if session_id:
        from empirica.utils.yaml_cache import correct_session_row

        bound = correct_session_row(cursor.connection, session_id)  # corrected first in a shared practice (c4714d29)
        if bound:
            return bound

    try:
        context = R.context()
        ctx_session = context.get("empirica_session_id")
        if ctx_session:
            cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (ctx_session,))
            row = cursor.fetchone()
            if row and row[0]:
                return row[0]
    except Exception:
        pass

    return None


def _print_unknowns_pretty(unknowns, status_desc, filter_desc):
    """Print unknowns list in human-readable format."""
    print(f"{'=' * 70}")
    print(f"❓ UNKNOWNS ({status_desc.upper()}) - {len(unknowns)} found [{filter_desc}]")
    print(f"{'=' * 70}")
    print()

    if not unknowns:
        print("   (No unknowns found)")
    else:
        for i, u in enumerate(unknowns, 1):
            status_emoji = "✅" if u["is_resolved"] else "❓"
            impact_str = f" [impact={u['impact']:.1f}]" if u["impact"] else ""
            print(f"{status_emoji} {i}. {u['unknown'][:75]}")
            resolved_info = f" | Resolved: {u['resolved_by'][:30]}" if u["resolved_by"] else ""
            goal_info = f" | Goal: {u['goal_id'][:8]}" if u["goal_id"] else ""
            print(f"   ID: {u['id'][:8]}...{impact_str}{goal_info}{resolved_info}")
            print()


def handle_unknown_list_command(args):
    """Handle unknown-list command - list project unknowns with optional filters.

    Unknowns are PROJECT-SCOPED. Auto-derives project_id from active context.
    """
    try:
        from empirica.data.session_database import SessionDatabase

        session_id = getattr(args, "session_id", None)
        project_id = getattr(args, "project_id", None)
        show_resolved = getattr(args, "resolved", False)
        show_all = getattr(args, "show_all", False)
        all_projects = getattr(args, "all_projects", False)  # cross-project (gardening)
        subject = getattr(args, "subject", None)
        limit = getattr(args, "limit", 30)
        if all_projects and limit == 30:
            limit = 2000  # cross-project sweep shouldn't silently truncate (explicit --limit wins)
        output_format = getattr(args, "output", "human")

        db = SessionDatabase()
        cursor = db.conn.cursor()

        # --all-projects deliberately bypasses the active-project scope so the whole
        # unknown graph is visible (stranded/divergent project_ids included).
        project_id = None if all_projects else _resolve_project_id_from_context(cursor, session_id, project_id)

        # Build query
        query = """
            SELECT id, unknown, is_resolved, resolved_by, impact, subject,
                   created_timestamp, resolved_timestamp, goal_id, project_id
            FROM project_unknowns
            WHERE 1=1
        """
        params = []

        if project_id:
            query += " AND project_id = ?"
            params.append(project_id)

        if not show_all:
            if show_resolved:
                query += " AND is_resolved = 1"
            else:
                query += " AND is_resolved = 0"

        if subject:
            query += " AND subject = ?"
            params.append(subject)

        query += " ORDER BY created_timestamp DESC LIMIT ?"
        params.append(limit)

        cursor.execute(query, params)
        rows = cursor.fetchall()

        unknowns = [
            {
                "id": row[0],
                "unknown": row[1],
                "is_resolved": bool(row[2]),
                "resolved_by": row[3],
                "impact": row[4],
                "subject": row[5],
                "created_at": row[6],
                "resolved_at": row[7],
                "goal_id": row[8],
                "project_id": row[9],
            }
            for row in rows
        ]

        db.close()

        filters_applied = []
        if project_id:
            filters_applied.append(f"project={project_id[:8]}...")
        if subject:
            filters_applied.append(f"subject={subject}")
        filter_desc = "ALL project_ids (cross-project)" if all_projects else (", ".join(filters_applied) or "all")
        status_desc = "all" if show_all else ("resolved" if show_resolved else "open")

        result = {
            "ok": True,
            "unknowns_count": len(unknowns),
            "unknowns": unknowns,
            "filters": {"project_id": project_id, "status": status_desc, "subject": subject},
        }

        if output_format == "json":
            return result

        _print_unknowns_pretty(unknowns, status_desc, filter_desc)
        return None

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Unknown list", getattr(args, "verbose", False))
        return 1


def handle_deadend_log_command(args):
    """Handle deadend-log command - AI-first with config file support"""
    db = None
    try:
        config_data = _parse_config_input(args)
        ctx = _resolve_artifact_context(config_data, args, required_fields=["approach", "why_failed"])
        db = ctx["db"]

        # Extract deadend-specific fields
        approach = (config_data or {}).get("approach") or getattr(args, "approach", None)
        why_failed = (config_data or {}).get("why_failed") or getattr(args, "why_failed", None)
        description = (config_data or {}).get("description") or getattr(args, "description", None)
        epistemic_source = (config_data or {}).get("epistemic_source") or getattr(args, "epistemic_source", None)

        # Content-aware provenance nudge (non-blocking)
        _warn_unsourced_citations_if_needed(args, approach, why_failed, config=config_data)

        # Store to SQLite (durable)
        source_ids = _resolve_source_ids(args, ctx, db, locals().get("config_data"))
        dead_end_id = db.log_dead_end(
            project_id=ctx["project_id"],
            session_id=ctx["session_id"],
            approach=approach,
            why_failed=why_failed,
            goal_id=ctx["goal_id"],
            subtask_id=ctx["subtask_id"],
            subject=ctx["subject"],
            impact=ctx["impact"],
            transaction_id=ctx["transaction_id"],
            entity_type=ctx["entity_type"],
            entity_id=ctx["entity_id"],
            visibility=ctx["visibility"],
            epistemic_source=epistemic_source,
            description=description,
            source_ids=source_ids,
        )

        # Entity cross-link
        if ctx["via"] and ctx["entity_type"] != "project" and ctx["entity_id"]:
            _create_entity_artifact_link(
                artifact_type="dead_end",
                artifact_id=dead_end_id,
                entity_type=ctx["entity_type"],
                entity_id=ctx["entity_id"],
                discovered_via=ctx["via"],
                transaction_id=ctx["transaction_id"],
            )

        # Aliases for readability in unique logic below
        project_id = ctx["project_id"]
        session_id = ctx["session_id"]
        ai_id = ctx["ai_id"]
        goal_id = ctx["goal_id"]
        subtask_id = ctx["subtask_id"]
        output_format = ctx["output_format"]

        db.close()
        db = None  # Prevent double-close in finally

        # GIT NOTES: Store dead end in git notes for sync (canonical source)
        git_stored = False
        try:
            from empirica.core.canonical.empirica_git.dead_end_store import GitDeadEndStore

            git_store = GitDeadEndStore()

            git_stored = git_store.store_dead_end(
                dead_end_id=dead_end_id,
                project_id=project_id,
                session_id=session_id,
                ai_id=ai_id,
                approach=approach,
                why_failed=why_failed,
                goal_id=goal_id,
                subtask_id=subtask_id,
            )
            if git_stored:
                logger.info(f"✓ Dead end {dead_end_id[:8]} stored in git notes")
        except Exception as git_err:
            # Non-fatal - log but continue
            logger.warning(f"Git notes storage failed: {git_err}")

        # AUTO-EMBED: Add dead-end to Qdrant for semantic search
        # Without this, dead-ends are invisible to pattern_retrieval.py at CHECK
        embedded = False
        if project_id and dead_end_id:
            try:
                from datetime import datetime

                from empirica.core.qdrant.vector_store import embed_single_memory_item

                text = f"DEAD END: {approach} — Why failed: {why_failed}"
                embedded = embed_single_memory_item(
                    project_id=project_id,
                    item_id=dead_end_id,
                    text=text,
                    item_type="dead_end",
                    session_id=session_id,
                    goal_id=goal_id,
                    timestamp=datetime.now().isoformat(),
                )
            except Exception as embed_err:
                logger.warning(f"Auto-embed failed: {embed_err}")

        # Inline edges (--edge / --related-to)
        edges_declared = _collect_edges_from_args(args)
        edges_wired = _persist_edges("dead_end", dead_end_id, edges_declared) if edges_declared else 0

        suggested_links = _suggest_links_safe(project_id, f"{approach} — Why failed: {why_failed}", dead_end_id)

        result = {
            "ok": True,
            "dead_end_id": dead_end_id,
            "edges_wired": edges_wired,
            "project_id": project_id if project_id else None,
            "session_id": session_id,
            "entity_type": ctx["entity_type"],
            "entity_id": ctx["entity_id"],
            "via": ctx["via"],
            "git_stored": git_stored,
            "embedded": embedded,
            "suggested_links": suggested_links,
            "message": "Dead end logged to project scope",
        }

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("✅ Dead end logged successfully")
            print(f"   Dead End ID: {dead_end_id[:8]}...")
            if project_id:
                print(f"   Project: {project_id[:8]}...")
            if git_stored:
                print("   📝 Stored in git notes for sync")
            if embedded:
                print("   🔍 Auto-embedded for semantic search")

        return 0  # Success

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Dead end log", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


def handle_assumption_log_command(args):
    """Handle assumption-log command — log unverified assumptions."""
    db = None
    try:
        import time

        config_data = _parse_config_input(args)
        ctx = _resolve_artifact_context(config_data, args, required_fields=["assumption"])
        db = ctx["db"]

        # Extract assumption-specific fields
        assumption = (config_data or {}).get("assumption") or getattr(args, "assumption", None)
        # Use .get's default as the fallback chain (NOT `or`): a truthy default
        # like 0.5 would make `x or args.confidence` short-circuit and silently
        # drop the CLI flag. This form also preserves an explicit 0.0.
        confidence = (config_data or {}).get("confidence", getattr(args, "confidence", 0.5))
        domain = (config_data or {}).get("domain") or getattr(args, "domain", None)
        description = (config_data or {}).get("description") or getattr(args, "description", None)
        epistemic_source = (config_data or {}).get("epistemic_source") or getattr(args, "epistemic_source", None)

        # Content-aware provenance nudge (non-blocking)
        _warn_unsourced_citations_if_needed(args, assumption, config=config_data)
        due_ok, due_at = _due_or_refuse(config_data, args, ctx["output_format"])
        if not due_ok:
            return 1

        # Store to SQLite (durable)
        source_ids = _resolve_source_ids(args, ctx, db, locals().get("config_data"))
        assumption_id = db.log_assumption(
            project_id=ctx["project_id"],
            session_id=ctx["session_id"],
            assumption=assumption,
            confidence=confidence,
            domain=domain,
            goal_id=ctx["goal_id"],
            transaction_id=ctx["transaction_id"],
            entity_type=ctx["entity_type"],
            entity_id=ctx["entity_id"],
            visibility=ctx["visibility"],
            epistemic_source=epistemic_source,
            description=description,
            source_ids=source_ids,
        )
        stamped_due = stamp_due(db.conn, "assumption", assumption_id, due_at)

        # GIT NOTES: Store in git notes for sync
        git_stored = False
        try:
            from empirica.core.canonical.empirica_git.assumption_store import GitAssumptionStore

            git_stored = GitAssumptionStore().store_assumption(
                assumption_id=assumption_id,
                project_id=ctx["project_id"],
                session_id=ctx["session_id"],
                ai_id=ctx["ai_id"],
                assumption=assumption,
                confidence=confidence,
                domain=domain,
                goal_id=ctx["goal_id"],
                due_at=stamped_due.get("due_at"),
            )
        except Exception as e:
            logger.debug(f"Git notes storage failed (non-fatal): {e}")

        # Store to Qdrant (semantic search)
        embedded = False
        try:
            from empirica.core.qdrant.vector_store import _check_qdrant_available, embed_assumption

            if _check_qdrant_available():
                embed_assumption(
                    project_id=ctx["project_id"],
                    assumption_id=assumption_id,
                    assumption=assumption,
                    confidence=confidence,
                    status="unverified",
                    entity_type=ctx["entity_type"],
                    entity_id=ctx["entity_id"],
                    session_id=ctx["session_id"],
                    transaction_id=ctx["transaction_id"],
                    domain=domain,
                    timestamp=time.time(),
                )
                embedded = True
        except Exception as e:
            logger.debug(f"Qdrant embed failed (non-fatal): {e}")

        # Entity cross-link
        if ctx["via"] and ctx["entity_type"] != "project" and ctx["entity_id"]:
            _create_entity_artifact_link(
                artifact_type="assumption",
                artifact_id=assumption_id,
                entity_type=ctx["entity_type"],
                entity_id=ctx["entity_id"],
                discovered_via=ctx["via"],
                transaction_id=ctx["transaction_id"],
            )

        # Inline edges (--edge / --related-to)
        edges_declared = _collect_edges_from_args(args)
        edges_wired = _persist_edges("assumption", assumption_id, edges_declared) if edges_declared else 0

        suggested_links = _suggest_links_safe(ctx["project_id"], assumption, assumption_id)

        result = {
            "ok": True,
            "assumption_id": assumption_id,
            "edges_wired": edges_wired,
            "project_id": ctx["project_id"],
            "entity_type": ctx["entity_type"],
            "entity_id": ctx["entity_id"],
            "assumption": assumption,
            "confidence": confidence,
            "status": "unverified",
            "embedded": embedded,
            "git_stored": git_stored,
            "suggested_links": suggested_links,
            "message": "Assumption logged",
        }
        result.update(due_fields("assumption", stamped_due, hint=False))

        if ctx["output_format"] == "json":
            print(json.dumps(result, indent=2))
        else:
            print(f"Assumption logged: {assumption_id[:8]}...")
            print(f"   Confidence: {confidence}")
            if embedded:
                print("   Stored in Qdrant")

        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Assumption log", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


def _parse_decision_alternatives(value) -> list:
    """Parse the --alternatives flag (JSON list, comma-string, or pre-parsed list)."""
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value:
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return [a.strip() for a in value.split(",") if a.strip()]
    return []


def _decision_persist_git(decision_id, ctx, choice, rationale, alternatives_json, confidence, reversibility) -> bool:
    """Store decision in git notes for sync. Non-fatal on failure."""
    try:
        from empirica.core.canonical.empirica_git.decision_store import GitDecisionStore

        return GitDecisionStore().store_decision(
            decision_id=decision_id,
            project_id=ctx["project_id"],
            session_id=ctx["session_id"],
            ai_id=ctx["ai_id"],
            choice=choice,
            rationale=rationale,
            alternatives=alternatives_json,
            confidence=confidence,
            reversibility=reversibility,
            goal_id=ctx["goal_id"],
        )
    except Exception as e:
        logger.debug(f"Git notes storage failed (non-fatal): {e}")
        return False


def _decision_persist_qdrant(decision_id, ctx, choice, rationale, alternatives_list, confidence, reversibility) -> bool:
    """Embed decision in Qdrant for semantic search. Non-fatal on failure."""
    import time

    try:
        from empirica.core.qdrant.vector_store import _check_qdrant_available, embed_decision

        if not _check_qdrant_available():
            return False
        embed_decision(
            project_id=ctx["project_id"],
            decision_id=decision_id,
            choice=choice,
            alternatives=json.dumps(alternatives_list),
            rationale=rationale,
            confidence_at_decision=confidence,
            reversibility=reversibility,
            entity_type=ctx["entity_type"],
            entity_id=ctx["entity_id"],
            session_id=ctx["session_id"],
            transaction_id=ctx["transaction_id"],
            timestamp=time.time(),
        )
        return True
    except Exception as e:
        logger.debug(f"Qdrant embed failed (non-fatal): {e}")
        return False


def handle_decision_log_command(args):
    """Handle decision-log command — log decisions with alternatives."""
    db = None
    try:
        config_data = _parse_config_input(args)
        ctx = _resolve_artifact_context(config_data, args, required_fields=["choice"])
        db = ctx["db"]

        # Extract decision-specific fields
        cfg = config_data or {}
        choice = cfg.get("choice") or getattr(args, "choice", None)
        rationale = cfg.get("rationale", "") or getattr(args, "rationale", "")
        alternatives_list = _parse_decision_alternatives(
            cfg.get("alternatives", "") or getattr(args, "alternatives", "")
        )
        confidence = cfg.get("confidence", 0.7) if config_data else getattr(args, "confidence", 0.7)
        # No DEFAULT on the first .get(): a truthy default short-circuits the `or` and
        # the flag is never consulted. Reported by outreach 2026-08-18 after a decision
        # logged --reversibility committal stored as exploratory, silently, across 335
        # of their 343 rows. Same shape as `choice` two lines up — default goes LAST.
        reversibility = cfg.get("reversibility") or getattr(args, "reversibility", None) or "exploratory"
        evidence_refs = cfg.get("evidence_refs") or getattr(args, "evidence_refs", None)
        epistemic_source = cfg.get("epistemic_source") or getattr(args, "epistemic_source", None)
        description = cfg.get("description") or getattr(args, "description", None)
        alternatives_json = json.dumps(alternatives_list) if alternatives_list else None

        # Content-aware provenance nudge (non-blocking)
        _warn_unsourced_citations_if_needed(args, choice, rationale, config=config_data)

        # Store to SQLite (durable)
        source_ids = _resolve_source_ids(args, ctx, db, locals().get("config_data"))
        decision_id = db.log_decision(
            project_id=ctx["project_id"],
            session_id=ctx["session_id"],
            choice=choice,
            rationale=rationale,
            alternatives=alternatives_json,
            confidence=confidence,
            reversibility=reversibility,
            goal_id=ctx["goal_id"],
            transaction_id=ctx["transaction_id"],
            entity_type=ctx["entity_type"],
            entity_id=ctx["entity_id"],
            evidence_refs=evidence_refs,
            visibility=ctx["visibility"],
            epistemic_source=epistemic_source,
            description=description,
            source_ids=source_ids,
            domain=cfg.get("domain") or getattr(args, "domain", None),
        )

        git_stored = _decision_persist_git(
            decision_id,
            ctx,
            choice,
            rationale,
            alternatives_json,
            confidence,
            reversibility,
        )
        embedded = _decision_persist_qdrant(
            decision_id,
            ctx,
            choice,
            rationale,
            alternatives_list,
            confidence,
            reversibility,
        )

        # Entity cross-link
        if ctx["via"] and ctx["entity_type"] != "project" and ctx["entity_id"]:
            _create_entity_artifact_link(
                artifact_type="decision",
                artifact_id=decision_id,
                entity_type=ctx["entity_type"],
                entity_id=ctx["entity_id"],
                discovered_via=ctx["via"],
                transaction_id=ctx["transaction_id"],
            )

        # Inline edges (--edge / --related-to / --evidence-from)
        edges_declared = _collect_edges_from_args(args, evidence_relation="evidence")
        edges_wired = _persist_edges("decision", decision_id, edges_declared) if edges_declared else 0

        suggested_links = _suggest_links_safe(ctx["project_id"], f"{choice}. Rationale: {rationale}", decision_id)

        result = {
            "ok": True,
            "decision_id": decision_id,
            "edges_wired": edges_wired,
            "project_id": ctx["project_id"],
            "entity_type": ctx["entity_type"],
            "entity_id": ctx["entity_id"],
            "choice": choice,
            "alternatives": alternatives_list,
            "rationale": rationale,
            "confidence": confidence,
            "reversibility": reversibility,
            "evidence_refs": evidence_refs,
            "embedded": embedded,
            "git_stored": git_stored,
            "suggested_links": suggested_links,
            "message": "Decision logged",
        }
        if reversibility == "committal":
            # Delivered at the moment, not left to be noticed (capability review, David 2026-12-02).
            result["hint"] = ARCHITECTURE_REVIEW_HINT

        if ctx["output_format"] == "json":
            print(json.dumps(result, indent=2))
        else:
            print(f"Decision logged: {decision_id[:8]}...")
            print(f"   Choice: {choice}")
            print(f"   Alternatives: {', '.join(alternatives_list) if alternatives_list else 'none'}")
            print(f"   Reversibility: {reversibility}")
            if embedded:
                print("   Stored in Qdrant")
            if result.get("hint"):
                print(f"   Hint: {result['hint']}")

        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Decision log", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


# handle_refdoc_add_command removed in goal 3d6aeb08 Phase 2.
# The CLI surface is gone; use `empirica source-add` instead.
# The Python API (SessionDatabase.add_reference_doc /
# BreadcrumbRepository.add_reference_doc) is still in place for
# internal callers and routes to epistemic_sources WHERE
# source_type='pointer' since migration 046.


def _source_persist_git_and_qdrant(
    source_id,
    project_id,
    session_id,
    title,
    source_type,
    source_url,
    doc_path,
    description,
    confidence,
    direction,
    place=None,
    root=None,
):
    """Persist source to git notes and Qdrant (both non-fatal). ``root`` is the practice the source was stored in: its repository
    holds the note, wherever the command ran. A store outside a practice names none; then the current folder's does, as before."""
    import time

    git_stored = False
    try:
        from empirica.core.canonical.empirica_git.source_store import GitSourceStore, note_place

        git_stored = GitSourceStore(workspace_root=root).store_source(
            source_id=source_id,
            project_id=project_id,
            session_id=session_id,
            title=title,
            source_type=source_type,
            source_url=source_url,
            doc_path=doc_path,
            description=description,
            confidence=confidence,
            direction=direction,
            extra=note_place(place or {}),
        )
    except Exception as e:
        logger.debug(f"Source git notes failed (non-fatal): {e}")

    embedded = False
    if project_id and source_id:
        try:
            from empirica.core.qdrant.vector_store import embed_single_memory_item

            text = f"SOURCE ({direction}): {title}"
            if description:
                text += f" — {description}"
            if source_url or doc_path:
                text += f" [{source_url or doc_path}]"
            embedded = embed_single_memory_item(
                project_id=project_id,
                item_id=source_id,
                text=text,
                item_type="source",
                session_id=session_id,
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            )
        except Exception as e:
            logger.debug(f"Source Qdrant embed failed (non-fatal): {e}")

    return git_stored, embedded


def _compute_content_identity(doc_path: str | None) -> dict:
    """Best-effort content identity for a file-backed source.

    Returns {canonical_path, content_hash, size_bytes, mime_type} — all
    None when doc_path is absent, unresolvable, or unreadable. Never
    raises: source-add must not fail because the file moved.

    content_hash is algorithm-prefixed ('sha256:<hex>') — the shared
    catalogue dedupe + reconcile key, so the format must match what the
    catalogue stores.
    """
    identity: dict = {
        "canonical_path": None,
        # PORTABLE / NON_PORTABLE / None. Separate from the path so a consumer that
        # ignores it still gets something usable rather than a mangled string.
        "path_portability": None,
        "content_hash": None,
        "size_bytes": None,
        "mime_type": None,
    }
    if not doc_path:
        return identity
    try:
        import hashlib
        import mimetypes
        from pathlib import Path

        from empirica.core.sources.canonical_path import normalise

        # REPO-RELATIVE when the file is inside the project, absolute (and flagged)
        # when it is not. The old line stored `str(p.resolve())` unconditionally,
        # which is why 18 of 20 populated rows named a directory on one laptop —
        # a locator that resolves on exactly one box is not a locator. content_hash
        # remains the identity; this is only where to find it.
        stored, portability = normalise(doc_path)
        identity["canonical_path"] = stored
        identity["path_portability"] = portability

        p = Path(doc_path).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        p = p.resolve()
        if p.is_file():
            data = p.read_bytes()
            identity["content_hash"] = f"sha256:{hashlib.sha256(data).hexdigest()}"
            identity["size_bytes"] = len(data)
            identity["mime_type"] = mimetypes.guess_type(p.name)[0]
    except Exception:
        pass
    return identity


def _record_predicted_importance(db, source_id: str, args) -> None:
    """--importance at registration is the AI's prediction, stored unconfirmed; a person confirms it per folder group
    in the gardening pass (goal 17ef026d). Never raises."""
    level = getattr(args, "importance", None)
    if not level:
        return
    try:
        db.conn.execute(
            "UPDATE epistemic_sources SET importance = ?, importance_confirmed = 0, importance_at = ? WHERE id = ?",
            (level, time.time(), source_id),
        )
        db.conn.commit()
    except Exception as e:
        logger.warning(f"source-add: importance not recorded ({type(e).__name__}: {e})")


def _print_share_refusal(shared_register) -> None:
    """One line when sharing was asked for and Cortex did not register the source (goal 14f6578b)."""
    if isinstance(shared_register, dict) and not shared_register.get("registered"):
        why = shared_register.get("error") or shared_register.get("reason") or "Cortex did not register it"
        print(f"   ⚠ Saved here, but not shared with Cortex: {why}")


def handle_source_add_command(args):
    """Handle source-add command — entity-agnostic epistemic source logging.

    Sources are bidirectional:
      --noetic: evidence IN (source_used — informed knowledge)
      --praxic: output OUT (source_created — produced by action)
    """
    try:
        import time
        import uuid

        from empirica.data.session_database import SessionDatabase

        title = args.title
        description = getattr(args, "description", None)
        from empirica.data.source_types import normalize_source_type

        # a new spelling raises ValueError naming the list; the handler's own error path reports it before anything is written
        source_type = normalize_source_type(getattr(args, "source_type", None))
        # --media is --path plus a cortex blob push (producer half of
        # media-bearing sources). When given, it IS the doc_path (content
        # identity is computed from it), and media_push below uploads the bytes.
        media_path = getattr(args, "media", None)
        doc_path = media_path or getattr(args, "path", None)
        source_url = getattr(args, "url", None)
        confidence = getattr(args, "confidence", 0.7)
        direction = "noetic" if getattr(args, "noetic", False) else "praxic"
        # Normalize visibility once at the CLI boundary so the INSERT carries
        # the canonical tier. None and bogus values become 'local', the default (data/visibility.py), so nothing is
        # promoted by a typo, and a local source's --media file stays on this machine.
        from empirica.data.visibility import normalize_source_visibility

        visibility = normalize_source_visibility(getattr(args, "visibility", None))
        session_id = getattr(args, "session_id", None)
        project_id = getattr(args, "project_id", None)
        output_format = getattr(args, "output", "human")
        entity_type = getattr(args, "entity_type", None)
        entity_id = getattr(args, "entity_id", None)
        via = getattr(args, "via", None)

        if not session_id:
            session_id = R.session_id()
        if not session_id:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "No active transaction and --session-id not provided",
                        "hint": "Either run PREFLIGHT first, or provide --session-id explicitly",
                    }
                )
            )
            return 1

        db = SessionDatabase()

        if not project_id:
            from empirica.utils.yaml_cache import correct_session_row

            # The session's binding, corrected first in a shared practice (goal c4714d29).
            project_id = correct_session_row(db.conn, session_id)

        if not project_id:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "Could not resolve project_id",
                        "hint": "Provide --project-id or ensure active session has a project",
                    }
                )
            )
            db.close()
            return 1

        transaction_id = _open_transaction_id()

        source_id = str(uuid.uuid4())
        metadata = {
            "direction": direction,
            "doc_path": doc_path,
            "source_url": source_url,
            "transaction_id": transaction_id,
        }
        resolved_entity_type = entity_type or "project"
        resolved_entity_id = entity_id or (project_id if resolved_entity_type == "project" else None)
        from empirica.core.sources.identity import is_path, typed_path

        local_url = source_url if is_path(source_url) else None
        if local_url:
            from empirica.core.source_view import _local_path

            local_url = _local_path(local_url)
        named = doc_path or local_url  # a --url naming a local file is a file source too
        identity = _compute_content_identity(typed_path(named) if named else None)

        known = _known_source(db, doc_path or source_url)
        if known:
            return _source_registered_again(
                args, db, known, identity,
                project_id=project_id, session_id=session_id, transaction_id=transaction_id, visibility=visibility,
                media_path=media_path, output_format=output_format,
            )  # fmt: skip

        db.conn.execute(
            """
            INSERT INTO epistemic_sources (
                id, project_id, session_id, source_type, source_url,
                title, description, confidence, epistemic_layer,
                discovered_by_ai, discovered_at, source_metadata,
                entity_type, entity_id, visibility,
                content_hash, size_bytes, canonical_path, mime_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                source_id,
                project_id,
                session_id,
                source_type,
                source_url or doc_path,
                title,
                description,
                confidence,
                direction,
                "claude-code",
                time.time(),
                json.dumps(metadata),
                resolved_entity_type,
                resolved_entity_id,
                visibility,
                identity["content_hash"],
                identity["size_bytes"],
                identity["canonical_path"],
                identity["mime_type"],
            ),
        )
        db.conn.commit()
        _mark_if_shared(
            db.conn, source_id, visibility
        )  # before Cortex is asked: a share made while it is down is retried
        _record_predicted_importance(db, source_id, args)
        try:  # tie it to the goal in play, as an artifact is (goal cbdb24d9)
            in_play = _resolve_goal_for_artifact(
                None, session_id, db, transaction_id=transaction_id, project_id=project_id
            )
        except Exception:
            in_play = None
        _attach_source_to_goal(db, source_id, in_play)

        if entity_type and entity_type != "project" and entity_id:
            _create_entity_artifact_link(
                artifact_type="source",
                artifact_id=source_id,
                entity_type=entity_type,
                entity_id=entity_id,
                discovered_via=via,
                transaction_id=transaction_id,
            )

        # Refdoc back-compat dual-write removed in goal 3d6aeb08 Phase 2.
        # Pre-Phase-1: this wrote a parallel row into project_reference_docs
        # for any source with a doc_path, so legacy refdoc consumers could
        # see it. Post-Phase-1: add_reference_doc routes to epistemic_sources
        # too, which made this a double-insert (one row with the user's
        # source_type, one duplicate with source_type='pointer'). Drop it.

        from empirica.core.canonical.empirica_git.goal_note_state import _project_root

        practice_root = _project_root(db.conn)
        db.close()

        git_stored, embedded = _source_persist_git_and_qdrant(
            source_id,
            project_id,
            session_id,
            title,
            source_type,
            source_url,
            doc_path,
            description,
            confidence,
            direction,
            identity,
            practice_root,
        )

        # Producer half of media-bearing sources: when --media is given, push
        # the blob to cortex (upsert-on-body) so peers can source-get it. The
        # source_id IS adopted as the catalogue uuid, so we stamp cortex_uuid
        # locally to mark the row cortex-registered (daemon resolves id OR
        # cortex_uuid). Best-effort: a push failure leaves the local source
        # intact and reports the error — it never fails the whole add.
        media_push = _upload_media_source(args, media_path, source_id, identity, title, project_id, visibility)
        # Convergence (Option B): a shared/public NON-media source registers in
        # cortex's catalogue so it reaches the one surface the extension +
        # sources-map read (not stranded in local epistemic_sources). --media
        # already registers via the /body upsert, so skip it there.
        shared_register = _register_shared_source_if_applicable(
            args, source_id, project_id, title, source_type, visibility, identity, media_path,
            url=source_url if (source_url or "").startswith(("http://", "https://")) else None,
            description=getattr(args, "description", None), address=source_url,
        )  # fmt: skip
        # --media exists to upload the blob — if that fails, the command failed,
        # even though the local source row was created. Surface it loudly
        # (ok:false + non-zero exit) rather than a silent ok:true footnote.
        media_failed = _media_upload_failed(media_path, media_push)

        if output_format == "json":
            print(
                json.dumps(
                    {
                        "ok": not media_failed,
                        "source_id": source_id,
                        "project_id": project_id,
                        "session_id": session_id,
                        "transaction_id": transaction_id,
                        "direction": direction,
                        "title": title,
                        "visibility": visibility,
                        "git_stored": git_stored,
                        "embedded": embedded,
                        "media_push": media_push,
                        # what Cortex said to sharing it: dropped until 2026-12-10, so a refusal (the local server's 501
                        # for sources.shared, or any error) read as shared (goal 14f6578b)
                        "cortex_register": shared_register,
                        "error": (media_push or {}).get("error") if media_failed else None,
                        "message": (
                            f"Source row created but media upload FAILED: {(media_push or {}).get('error')}"
                            if media_failed
                            else f"Source added ({direction})"
                        ),
                    },
                    indent=2,
                )
            )
        else:
            direction_emoji = "📥" if direction == "noetic" else "📤"
            print(f"{direction_emoji} Source added ({direction})")
            print(f"   Source ID: {source_id[:12]}...")
            print(f"   Title: {title}")
            print(f"   Type: {source_type}")
            print(f"   Direction: {direction} ({'evidence IN' if direction == 'noetic' else 'output OUT'})")
            print(f"   Visibility: {visibility}")
            if doc_path:
                print(f"   Path: {doc_path}")
            if source_url:
                print(f"   URL: {source_url}")
            _print_media_push_status(media_push, visibility)
            _print_share_refusal(shared_register)

        return 1 if media_failed else 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Source add", getattr(args, "verbose", False))
        return 1


def _open_transaction_id() -> str | None:
    try:
        from empirica.utils.session_resolver import read_active_transaction_full

        return (read_active_transaction_full() or {}).get("transaction_id")
    except Exception:
        return None


def _known_source(db, address: str | None) -> dict | None:
    """The source this practice already has for this place (goal e193e39b)."""
    from empirica.core.source_prompt import _db_practice_root
    from empirica.core.sources.identity import find_source, is_path, typed_path

    try:
        if address and is_path(address):
            address = typed_path(address)
        return find_source(db.conn, address, _db_practice_root(db.conn))
    except Exception as e:  # a copy can be merged later; a source that is refused is lost
        logger.warning(f"could not look for an existing source ({type(e).__name__}: {e})")
        return None


def _source_registered_again(
    args,
    db,
    known: dict,
    identity: dict,
    *,
    project_id,
    session_id,
    transaction_id,
    visibility,
    media_path,
    output_format,
) -> int:
    """source-add for a place that is registered already: the same source, brought up to date and tied to this goal too."""
    from empirica.core.canonical.empirica_git.due_note import restamp_source
    from empirica.core.sources.identity import register_again

    source_id = known["id"]
    said = {k: getattr(args, k, None) for k in ("title", "description")}
    said |= {"source_url": getattr(args, "url", None), "praxic": bool(getattr(args, "praxic", False))}
    changed = register_again(db.conn, known, identity=identity, share_as=visibility, said=said, session_id=session_id)
    known["title"] = changed.pop("title")
    if getattr(args, "importance", None) and not known["importance"]:
        _record_predicted_importance(db, source_id, args)
        changed["added"] = [*changed["added"], "importance"]
    told = None
    if changed["widened_to"]:
        _mark_if_shared(db.conn, source_id, visibility)
        if known["cortex_uuid"]:
            from empirica.cli.command_handlers.graph_commands import _source_visibility_to_cortex

            told = _source_visibility_to_cortex(db.conn.cursor(), source_id, visibility)
    try:
        in_play = _resolve_goal_for_artifact(None, session_id, db, transaction_id=transaction_id, project_id=project_id)
    except Exception:
        in_play = None
    _attach_source_to_goal(db, source_id, in_play)
    entity_type, entity_id = getattr(args, "entity_type", None), getattr(args, "entity_id", None)
    if entity_type and entity_type != "project" and entity_id:
        _create_entity_artifact_link(
            artifact_type="source",
            artifact_id=source_id,
            entity_type=entity_type,
            entity_id=entity_id,
            discovered_via=getattr(args, "via", None),
            transaction_id=transaction_id,
        )
    restamp_source(db.conn, source_id)
    row = db.conn.execute("SELECT source_type, visibility FROM epistemic_sources WHERE id = ?", (source_id,)).fetchone()
    db.close()
    media_push = _upload_media_source(
        args, media_path, known["cortex_uuid"] or source_id, identity, known["title"], project_id, visibility
    )
    register = None
    from empirica.data.visibility import source_reaches_cortex

    # Asked to be shared now, and Cortex does not have it: new, or not taken the last time. Without being asked nothing goes: an old
    # source can be marked shared by a former default.
    if source_reaches_cortex(visibility) and not known["cortex_uuid"]:
        address = known["source_url"] or ""
        register = _register_shared_source_if_applicable(
            args, source_id, project_id, known["title"], row[0], row[1], identity, media_path,
            url=address if address.startswith(("http://", "https://")) else None, address=address,
        )  # fmt: skip
    failed = _media_upload_failed(media_path, media_push)
    message = "This is registered already: it is the same source, so its id and citations stay"
    if changed["content_changed"]:
        message += "; its content changed since and was recorded"
    if changed["widened_to"]:
        message += f"; it is now {changed['widened_to']}"
    if changed["added"]:
        message += f"; new: {', '.join(changed['added'])}"
    if changed.get("kept_out"):
        message += f"; {changed['kept_out']}"
    if said["title"] and said["title"] != known["title"]:
        message += f'; its title stays "{known["title"]}"'
    if output_format == "json":
        answer = {
            "ok": not failed,
            "source_id": source_id,
            "already_registered": True,
            "project_id": project_id,
            "session_id": session_id,
            "transaction_id": transaction_id,
            "title": known["title"],
            "visibility": row[1],
            **changed,
            "media_push": media_push,
            "cortex_register": register,
            "cortex_visibility": told,
            "error": (media_push or {}).get("error") if failed else None,
            "message": message,
        }
        print(json.dumps(answer, indent=2))
    else:
        print(f"📎 {message}")
        print(f"   Source ID: {source_id[:12]}...")
        print(f"   Title: {known['title']}")
        print(f"   Visibility: {row[1]}")
        _print_media_push_status(media_push, visibility)
        _print_share_refusal(register)
    return 1 if failed else 0


def _normalize_hash(h: str | None) -> str | None:
    """Strip an optional `algo:` prefix and lowercase, so a cortex-returned
    `content_hash` compares equal regardless of whether it carries the
    `sha256:` prefix empirica's _compute_content_identity uses."""
    if not h:
        return None
    h = h.strip().lower()
    if ":" in h:
        h = h.split(":", 1)[1]
    return h


def _fetch_source_raw(cortex_url: str, api_key: str, source_id: str, timeout: float = 30.0):
    """GET /v1/sources/{id}/raw — the consumer side of media-bearing sources.

    Returns (status_code, body) where body is the parsed JSON dict on 2xx
    (shape: {ok, source_id, content_hash, body_hash, mime, size_bytes,
    encoding:'base64', content, retained_at}) or the parsed error dict on an
    HTTP error. Returns (None, {'error': ...}) on a network/transport failure.
    """
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        f"{cortex_url}/v1/sources/{source_id}/raw",
        method="GET",
        headers={"Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            ctype = (resp.headers.get("Content-Type") or "").lower()
            # The REST /raw endpoint serves the RAW BODY BYTES + an X-Body-Hash
            # header (verified: image/png, 762KB). Only when it hands back an
            # explicit JSON envelope do we parse the base64 {content,...} shape
            # (the MCP-tool serving path). Branch on Content-Type so we never
            # UTF-8/JSON-decode raw bytes (that crashed on the PNG magic 0x89).
            if "application/json" in ctype:
                try:
                    return resp.status, (json.loads(data.decode("utf-8")) if data else {})
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass  # mislabeled — fall through to raw handling
            return resp.status, {
                "raw_bytes": data,
                "mime": resp.headers.get("Content-Type"),
                "body_hash": resp.headers.get("X-Body-Hash") or resp.headers.get("x-body-hash"),
                "size_bytes": len(data),
            }
    except urllib.error.HTTPError as e:
        try:
            body = annotate_unavailable(e.code, json.loads(e.read().decode("utf-8")))
        except Exception:
            body = {"error": f"HTTP {e.code}"}
        return e.code, body
    except (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError) as e:
        return None, {"error": f"{type(e).__name__}: {e}"}


def _title_header(title: str) -> str:
    """A title as an HTTP header value: percent-encoded UTF-8, so any language survives (cortex unquotes it)."""
    from urllib.parse import quote

    return quote(title[:200], safe="")


def _upsert_media_to_cortex(
    cortex_url: str,
    api_key: str,
    source_id: str,
    content: bytes,
    mime: str | None,
    title: str,
    project_id: str | None,
    visibility: str,
    timeout: float = 60.0,
):
    """POST /v1/sources/{id}/body — the producer side of media-bearing sources.

    Cortex upserts-on-missing (commit d76ae9c9): a single atomic call registers
    the source in the catalogue (adopting our local uuid as the catalogue uuid)
    AND retains the blob. Image MIMEs auto-retain. The X-Source-Visibility
    header is load-bearing for cross-tenant reads — it MUST be shared/public or
    cortex's get_raw visibility gate rejects the peer fetch.

    Returns a status dict (never raises). On success: {'pushed': True, ...cortex
    response fields}. On failure: {'pushed': False, 'error': ...}.
    """
    import urllib.error
    import urllib.request

    from empirica.core.sources import outgoing

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": mime or "application/octet-stream",
        "X-Source-Visibility": visibility,
    }
    # HTTP headers are latin-1, so the title is percent-encoded; cortex decodes it (d2aeeaf1). Before, a non-ASCII
    # title was dropped and the row became media-<hash> (pass-2 audit).
    if title:
        headers["X-Source-Title"] = _title_header(outgoing.text(title))
    if project_id:
        headers["X-Project-Id"] = project_id

    req = urllib.request.Request(
        f"{cortex_url}/v1/sources/{source_id}/body",
        data=content,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
            result = {"pushed": True, "status": resp.status}
            if isinstance(body, dict):
                result.update(body)
            return result
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
            err = unavailable_message(e.code, body) or body.get("error", f"HTTP {e.code}")
        except Exception:
            err = f"HTTP {e.code}"
        return {"pushed": False, "status": e.code, "error": err}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"pushed": False, "error": f"{type(e).__name__}: {e}"}


def _mark_if_shared(db_conn, source_id: str, visibility: str) -> None:
    """Mark a source shared at a tier that reaches Cortex (source_metadata.auto_body), before anything is sent: the marker is what
    lets the automatic sync retry an upload that failed, and tells it from the old default-shared backlog."""
    from empirica.data.visibility import source_reaches_cortex

    if source_reaches_cortex(visibility):
        from empirica.cli.command_handlers import sources_reconcile_commands as _sr

        if not _sr.mark_auto_body(db_conn, source_id):
            import logging

            logging.getLogger(__name__).warning(
                "source %s: the auto-sync marker could not be written; a failed upload will not be retried",
                source_id[:8],
            )


def _register_shared_source_if_applicable(
    args,
    source_id,
    project_id,
    title,
    source_type,
    visibility,
    identity,
    media_path,
    url=None,
    description=None,
    address=None,
):
    """Register a shared/public non-media source in cortex + stamp cortex_uuid.

    Best-effort, never raises. No-op for local sources (stay local), for --media
    sources (the /body upsert already registered them), and when cortex isn't
    configured. On success, stamps cortex_uuid=source_id so the row is marked
    cortex-registered (daemon resolves id OR cortex_uuid).
    """
    from empirica.data.visibility import source_reaches_cortex

    if media_path or not source_reaches_cortex(visibility):
        return None
    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    cortex_url, api_key = _resolve_cortex_config(args)
    if not (cortex_url and api_key):
        return None
    try:
        result = _register_source_in_cortex(
            cortex_url, api_key, source_id, project_id, title, source_type, visibility, identity,
            url=url, description=description, ai_generated=bool(getattr(args, "praxic", False)), address=address,
        )  # fmt: skip
        if result.get("registered"):
            from empirica.data.session_database import SessionDatabase

            db = SessionDatabase()
            stamped = _registered_uuid(result, source_id)
            db.conn.execute("UPDATE epistemic_sources SET cortex_uuid = ? WHERE id = ?", (stamped, source_id))
            db.conn.commit()
            # its text goes up too: shared means readable, not a title (David 2026-12-21; workspace measured 426/438)
            from empirica.cli.command_handlers import sources_reconcile_commands as _sr

            _sr.mark_auto_body(
                db.conn, source_id
            )  # shared since bodies travel by themselves: a failed upload is retried
            db.close()

            result["body_push"] = _sr.push_body_now(cortex_url, api_key, source_id, stamped)
        return result
    except Exception as e:
        return {"registered": False, "error": f"{type(e).__name__}: {e}"}


def _registered_uuid(result: dict, source_id: str) -> str:
    """The catalogue id Cortex answered for a register: its own row's id when it matched one (matched_by_hash or by
    url), else ours, which it adopted. Stamping ours on a match pointed cortex_uuid at a row Cortex does not have."""
    return str(result.get("uuid") or source_id)


def _places_of(url: str | None, identity: dict | None) -> list[str]:
    try:
        from empirica.core.sources.canonical_path import resolve
        from empirica.core.sources.place import places

        return places(url, resolve((identity or {}).get("canonical_path")))
    except Exception as e:  # the share itself matters more
        logger.warning(f"place of a shared source not worked out ({type(e).__name__}: {e})")
        return []


def _is_file_here(stored: str | None) -> bool:
    from empirica.core.sources.canonical_path import resolve

    try:
        found = resolve(stored)
        return bool(found and found.is_file())
    except (OSError, ValueError):
        return False


def _register_source_in_cortex(
    cortex_url,
    api_key,
    source_id,
    project_id,
    title,
    source_type,
    visibility,
    identity,
    timeout: float = 30.0,
    url: str | None = None,
    description: str | None = None,
    ai_generated: bool = False,
    address: str | None = None,
):
    """POST /v1/sources/register — mint a shared source in cortex's catalogue.

    The convergence path (SER ser_ad6397b7 Option B): a CLI source with
    visibility=shared/public should reach the SAME cortex catalogue the
    extension reads/writes, so it's discoverable everywhere — not stranded in
    local epistemic_sources. Metadata-only mint (no body); --media uses the
    /body upsert path instead. Cortex adopts our posted uuid.

    Returns a status dict (never raises). On success: {registered:True, uuid,
    adopted_status}. On failure: {registered:False, error}.
    """
    import urllib.error
    import urllib.request

    from empirica.core.sources import outgoing

    payload = {
        "posted_uuid": source_id,
        "project_id": project_id,
        "title": title,
        "source_type": source_type,
        "visibility": visibility,
    }
    # The address and description (audit 2026-12-04): without them a URL source never opened on the phone and Cortex's
    # same-address match never fired. Cortex ignores fields it does not read, so these are safe to send.
    if url:
        payload["url"] = url
    if description:
        payload["description"] = description
    place = _places_of(address or url, identity)
    if place:  # by which Cortex shows one source for the rows of several practices (goal e193e39b)
        payload["place"] = place
    if ai_generated:  # output the AI produced (source-add --praxic); David 2026-12-21, cortex 1c72a7101
        payload["ai_generated"] = True
    for k, col in (
        ("content_hash", "content_hash"),
        ("size_bytes", "size_bytes"),
        ("canonical_path", "canonical_path"),
        ("mime_type", "mime_type"),
    ):
        v = (identity or {}).get(col)
        if k == "canonical_path" and not _is_file_here(v):
            continue  # an address that was read as a path, or a file that is gone: nobody could open it by this
        if k == "canonical_path" and v is not None and Path(str(v)).is_absolute():
            continue  # an absolute path names this machine's folders; only a repo-relative path travels (sweep B2)
        if v is not None:
            payload[k] = v
    req = urllib.request.Request(
        f"{cortex_url}/v1/sources/register",
        data=json.dumps(outgoing.registration(payload)).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8") or "{}")
            src = body.get("source") or {}
            if body.get("archived"):
                # Cortex adopts an archived row like any other (the id exists) but lists nothing and restores nothing, so
                # stamping it registered made 8 shared sources read as 'registered' for two weeks (cortex 1cc63d154)
                return {
                    "registered": False,
                    "archived_on_cortex": True,
                    "status": resp.status,
                    "uuid": src.get("id") or source_id,
                    "archived_at": body.get("archived_at"),
                    "archive_reason": body.get("archive_reason"),
                    "error": body.get("note") or "archived in Cortex: registering it again does not restore it",
                }
            return {
                "registered": True,
                "status": resp.status,
                "uuid": src.get("id") or source_id,
                "adopted_status": body.get("adopted_status"),
            }
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
            err = unavailable_message(e.code, body) or body.get("error", f"HTTP {e.code}")
        except Exception:
            err = f"HTTP {e.code}"
        return {"registered": False, "status": e.code, "error": err}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"registered": False, "error": f"{type(e).__name__}: {e}"}


def _media_upload_failed(media_path, media_push) -> bool:
    """True when --media was requested but the blob upload did not succeed.

    Used to make the failure LOUD (ok:false + non-zero exit) instead of a
    silent ok:true — the whole point of --media is the upload, so a source
    row without its blob is a failed command, not a success with a footnote.
    """
    return bool(media_path) and media_push is not None and not media_push.get("pushed")


def _print_media_push_status(media_push, visibility):
    """Human-readable one-liner for a --media upload result (no-op if None)."""
    if media_push is None:
        return
    if media_push.get("pushed"):
        size = media_push.get("size_bytes", "?")
        print(f"   📤 Media uploaded to cortex ({size} bytes, visibility={visibility})")
    else:
        print(f"   ⚠ Media upload failed: {media_push.get('error', 'unknown')}")


def _upload_media_source(args, media_path, source_id, identity, title, project_id, visibility):
    """Push a --media source's blob to cortex + stamp cortex_uuid locally.

    Returns None when no --media was given. Otherwise best-effort: returns a
    status dict, never raises. A failure here leaves the local source row intact
    (it's already committed) and surfaces the error — the media upload is an
    enrichment, not a precondition for the source. On success, stamps
    cortex_uuid = source_id (cortex adopts our uuid as the catalogue uuid via
    upsert-on-body), so the daemon resolves id OR cortex_uuid.
    """
    if not media_path:
        return None
    if (visibility or "local") == "local":
        # local means not sent to Cortex (David 2026-11-19): the source is recorded here, its file is not uploaded.
        return {
            "pushed": False,
            "kept_local": True,
            "error": "visibility local keeps the file on this machine; add it with --visibility shared to upload it",
        }

    import os

    from empirica.core.sources.canonical_path import resolve
    from empirica.data.session_database import SessionDatabase

    # Stored repo-relative for a file inside the project: resolve it, or this only worked from the repo root.
    located = resolve(identity.get("canonical_path"))
    canonical = str(located) if located is not None else None
    if not (canonical and os.path.isfile(canonical)):
        return {"pushed": False, "error": f"media file unreadable: {media_path}"}

    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    cortex_url, api_key = _resolve_cortex_config(args)
    if not (cortex_url and api_key):
        return {"pushed": False, "error": "cortex not configured (media blob not uploaded)"}

    try:
        with open(canonical, "rb") as fh:
            content = fh.read()
        result = _upsert_media_to_cortex(
            cortex_url, api_key, source_id, content, identity.get("mime_type"), title, project_id, visibility
        )
        if result.get("pushed"):
            mdb = SessionDatabase()
            mdb.conn.execute(
                "UPDATE epistemic_sources SET cortex_uuid = ? WHERE id = ?",
                (source_id, source_id),
            )
            mdb.conn.commit()
            mdb.close()
        return result
    except Exception as e:
        return {"pushed": False, "error": f"{type(e).__name__}: {e}"}


def handle_source_get_command(args):
    """Handle source-get — download a media-bearing source's retained bytes.

    The consumer half of cross-tenant media transfer (SER ser_a92b3a05): fetch
    a source's blob from cortex via GET /v1/sources/{id}/raw, verify the
    SHA-256 content hash, and write the bytes to --out. Cross-tenant fetch is
    permitted by cortex's visibility×tenant/org gate (source visibility must
    allow the caller); a per-fetch access-log entry is written cortex-side.

    Producer counterpart: `source-add --media` (pending a cortex source-
    registration endpoint — POST /body requires the source to pre-exist in the
    catalogue).
    """
    import base64
    import hashlib
    from pathlib import Path

    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    try:
        source_id = args.id
        out_path = args.out
        output_format = getattr(args, "output", "human")

        cortex_url, api_key = _resolve_cortex_config(args)
        if not (cortex_url and api_key):
            msg = {
                "ok": False,
                "error": "Cortex not configured",
                "hint": "Run `empirica auth login` (or pass --cortex-url/--api-key with a bearer)",
            }
            print(json.dumps(msg) if output_format == "json" else f"❌ {msg['error']} — {msg['hint']}")
            return 1

        status, body = _fetch_source_raw(cortex_url, api_key, source_id)
        # Accept either shape: raw-bytes response (REST /raw — the common path)
        # or a base64 JSON envelope (MCP-tool serving path).
        has_payload = isinstance(body, dict) and ("raw_bytes" in body or "content" in body)
        if status != 200 or not has_payload:
            err = (body or {}).get("error", f"HTTP {status}")
            hint = ""
            if err == "not_retained":
                hint = " — source exists but has no retained body (producer must POST /body)"
            elif err == "source_not_found":
                hint = " — no such source, or your tenant/visibility doesn't permit access"
            payload = {"ok": False, "error": err, "source_id": source_id, "status": status}
            print(json.dumps(payload) if output_format == "json" else f"❌ source-get failed: {err}{hint}")
            return 1

        # Decode + verify before writing — a hash mismatch means corruption or
        # a wrong-source response; never write unverified bytes to --out.
        # Prefer body_hash: it is always sha256 of the RAW bytes. content_hash
        # only equals the raw-bytes hash on the media-upsert path — for a
        # text-extracted source it hashes the flattened text, so verifying raw
        # bytes against it would spuriously fail. Fall back to content_hash
        # when body_hash is absent (older serve paths).
        content = body["raw_bytes"] if "raw_bytes" in body else base64.b64decode(body["content"])
        expected = _normalize_hash(body.get("body_hash") or body.get("content_hash"))
        actual = hashlib.sha256(content).hexdigest()
        if expected and expected != actual:
            payload = {
                "ok": False,
                "error": "hash_mismatch",
                "source_id": source_id,
                "expected": expected,
                "actual": actual,
            }
            print(
                json.dumps(payload)
                if output_format == "json"
                else f"❌ hash mismatch — expected {expected[:16]}…, got {actual[:16]}… (not written)"
            )
            return 1

        out = Path(out_path).expanduser()
        if not out.is_absolute():
            out = Path.cwd() / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(content)

        if output_format == "json":
            print(
                json.dumps(
                    {
                        "ok": True,
                        "source_id": source_id,
                        "out": str(out),
                        "size_bytes": len(content),
                        "mime": body.get("mime"),
                        "content_hash": body.get("content_hash"),
                        "hash_verified": bool(expected),
                    },
                    indent=2,
                )
            )
        else:
            verified = "✓ hash verified" if expected else "⚠ no hash to verify against"
            print(f"📥 Source fetched → {out}")
            print(f"   {len(content)} bytes · {body.get('mime') or 'application/octet-stream'} · {verified}")
        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Source get", getattr(args, "verbose", False))
        return 1


def _query_epistemic_sources(
    db, project_id, source_type_filter, direction_filter, include_archived=False, practice_scope=True
):
    """Query epistemic_sources and legacy refdocs, returning combined list.

    include_archived defaults False — archived sources are hidden by default
    in line with SOURCES_LIFECYCLE_SPEC's read-side default. Pass True for
    forensics views that need to surface terminated rows.

    Practice-scoped read (the CLI half of the sources under-read).
    ``13dafd2f7`` fixed this shape in the daemon's ``_list_sources`` and left its
    CLI twin untouched, so ``sources-map`` / ``sources-list`` / ``sources-check``
    kept filtering ``WHERE project_id = ?``. A practice's project_id drifts over
    its life, so its OWN sources end up under several ids: measured here
    2026-08-05, ``sources-map`` reported 29 while the db held 39 unarchived — 10
    sitting under ``3be592bd``, the same stale id named in that commit. On
    mesh-support the drift is total (17 rows, 0 shown), which is what made it
    read as an empty catalogue rather than an unreadable one.

    Safe to read the whole table because ``SessionDatabase()`` resolves to THIS
    project's ``.empirica/sessions/sessions.db`` — the db path IS the practice
    boundary, so every row in it belongs to this practice by construction.

    ``practice_scope=False`` keeps the strict single-id read, and callers MUST
    pass it when the user explicitly named a ``--project-id``: otherwise a
    deliberate cross-project query would silently return the local practice.

    Non-destructive — rows keep their stored project_id and it is surfaced per
    row, so the drift stays visible for gardening to reconcile.
    """
    sources = []
    try:
        # archived/archive_reason/archived_at are LEFT-OUT-protected via
        # COALESCE in case the DB hasn't been migrated past 044 yet (older
        # installs reading newer code).
        query = f"""
            SELECT id, source_type, title, description, confidence,
                   epistemic_layer, source_url, discovered_at, source_metadata,
                   COALESCE(archived, 0) AS archived,
                   archive_reason, archive_target_id, archived_at, project_id
            FROM epistemic_sources
            WHERE {"1=1" if practice_scope else "project_id = ?"}
        """
        params = [] if practice_scope else [project_id]
        if not include_archived:
            query += " AND COALESCE(archived, 0) = 0"
        if source_type_filter:
            query += " AND source_type = ?"
            params.append(source_type_filter)
        if direction_filter != "all":
            query += " AND epistemic_layer = ?"
            params.append(direction_filter)
        query += " ORDER BY discovered_at DESC"

        cursor = db.conn.cursor()
        cursor.execute(query, params)
        for row in cursor.fetchall():
            r = (
                dict(row)
                if hasattr(row, "keys")
                else {
                    "id": row[0],
                    "source_type": row[1],
                    "title": row[2],
                    "description": row[3],
                    "confidence": row[4],
                    "direction": row[5],
                    "url": row[6],
                    "discovered_at": row[7],
                    "metadata": row[8],
                    "archived": bool(row[9]) if len(row) > 9 else False,
                    "archive_reason": row[10] if len(row) > 10 else None,
                    "archive_target_id": row[11] if len(row) > 11 else None,
                    "archived_at": row[12] if len(row) > 12 else None,
                    # Stored project_id, surfaced so drift is visible rather than
                    # silently aggregated away — gardening needs to see which
                    # sources sit under a stale id.
                    "project_id": row[13] if len(row) > 13 else None,
                }
            )
            r["source"] = "epistemic_sources"
            sources.append(r)
    except Exception as e:
        logger.debug(f"epistemic_sources query failed (table may not exist): {e}")

    try:
        refdocs = db.get_project_reference_docs(project_id)
        for rd in refdocs:
            doc_path = rd.get("doc_path", "")
            if any(s.get("url") == doc_path or s.get("source_url") == doc_path for s in sources):
                continue
            sources.append(
                {
                    "id": rd.get("id", ""),
                    "source_type": rd.get("doc_type", "document"),
                    "title": doc_path.split("/")[-1] if doc_path else "unknown",
                    "description": rd.get("description", ""),
                    "confidence": None,
                    "direction": "noetic",
                    "url": doc_path,
                    "discovered_at": None,
                    "source": "refdoc_legacy",
                }
            )
    except Exception as e:
        logger.debug(f"refdoc query failed: {e}")

    return sources


def _print_sources_pretty(sources):
    """Print human-readable sources list."""
    print(f"\n📚 Epistemic Sources ({len(sources)} total)")
    print("=" * 60)
    for s in sources:
        direction = s.get("direction") or s.get("epistemic_layer", "?")
        emoji = "📥" if direction == "noetic" else "📤"
        conf = f" [{s['confidence']:.1f}]" if s.get("confidence") else ""
        source_tag = f" ({s['source']})" if s.get("source") == "refdoc_legacy" else ""
        print(f"  {emoji} {s.get('title', '?')}{conf}{source_tag}")
        print(f"     Type: {s.get('source_type', '?')} | Direction: {direction}")
        url = s.get("url") or s.get("source_url", "")
        if url:
            print(f"     Path: {url}")
        desc = s.get("description", "")
        if desc:
            print(f"     Desc: {desc[:80]}")
        print()


_VALID_ARCHIVE_REASONS = ("user_deleted", "file_missing", "url_unreachable", "superseded")


def _hard_delete_source_chunks(project_id: str, source_id: str) -> int | None:
    """Best-effort hard-delete of Qdrant chunks for an archived source.

    Per SOURCES_LIFECYCLE_SPEC: chunks (layer B) are derived data; safe to
    drop on archive because they're regenerable from the original. Returns
    the number of points deleted — 0 when Qdrant was reached and held none —
    or None when Qdrant could not be reached, so the caller can say the
    delete did not happen rather than report that there was nothing to delete.
    """
    try:
        from empirica.core.qdrant.collections import _docs_collection
        from empirica.core.qdrant.connection import _get_qdrant_client
    except ImportError as e:
        logger.warning(f"source archive: qdrant modules unavailable, chunks not deleted: {e}")
        return None
    client = _get_qdrant_client(project_id=project_id)
    if client is None:
        return None
    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        coll = _docs_collection(project_id)
        if not client.collection_exists(coll):
            return 0
        # Match either source_id payload key directly, or the source's URL
        # if chunks were keyed by url.
        flt = Filter(
            should=[
                FieldCondition(key="source_id", match=MatchValue(value=source_id)),
            ]
        )
        # The delete answers with an operation status and no count, so count first (goal 6f1e9bb6: this read a
        # `deleted` field that is never there and always reported 0).
        matched = client.count(collection_name=coll, count_filter=flt, exact=True).count
        client.delete(collection_name=coll, points_selector=flt)
        return matched
    except Exception as e:
        logger.warning(f"source archive: qdrant chunk delete FAILED: {e}")
        return None


def _hard_delete_source_memory_embed(project_id: str, source_id: str) -> int | None:
    """Best-effort delete of the source's metadata embed from the memory collection.

    A source is embedded at add-time into ``_memory_collection`` as an
    ``item_type='source'`` point (payload ``artifact_id=source_id``, ``type='source'``)
    so it is discoverable via ``sources-map`` / cross-project semantic search. On
    archive that embed must go too — otherwise the archived source stays
    discoverable even though it is soft-deleted. This is DISTINCT from
    ``_hard_delete_source_chunks``, which clears content chunks in
    ``_docs_collection`` (a different collection that CLI-added sources don't
    populate). Returns points deleted (0 if Qdrant unavailable or none found).
    """
    try:
        from empirica.core.qdrant.collections import _memory_collection
        from empirica.core.qdrant.connection import _get_qdrant_client
    except ImportError as e:
        logger.warning(f"source archive: qdrant modules unavailable, discovery embed not deleted: {e}")
        return None
    client = _get_qdrant_client(project_id=project_id)
    if client is None:
        return None
    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        coll = _memory_collection(project_id)
        if not client.collection_exists(coll):
            return 0
        flt = Filter(
            must=[
                FieldCondition(key="artifact_id", match=MatchValue(value=source_id)),
                FieldCondition(key="type", match=MatchValue(value="source")),
            ]
        )
        # The delete answers with an operation status and no count, so count first (goal 6f1e9bb6: this read a
        # `deleted` field that is never there and always reported 0).
        matched = client.count(collection_name=coll, count_filter=flt, exact=True).count
        client.delete(collection_name=coll, points_selector=flt)
        return matched
    except Exception as e:
        logger.warning(f"source archive: qdrant discovery-embed delete FAILED: {e}")
        return None


def _store_root(cur) -> Path | None:
    """The folder of the practice whose store ``cur`` reads, or None (a store elsewhere, or in memory)."""
    row = next((r for r in cur.execute("PRAGMA database_list").fetchall() if r[1] == "main"), None)
    store = Path(row[2]) if row and row[2] else None
    return (
        store.parents[2] if store and store.parent.name == "sessions" and store.parents[1].name == ".empirica" else None
    )


def _archive_own_on_cortex(cur, cortex_id: str, reason: str, target_id: str | None) -> dict | None:
    """Archive a source on Cortex only when it is in the catalogue of the practice this store belongs to.

    An id does not say whose source it is: two practices' stores can hold the same one (an old copy of a store). On 2026-12-08
    one practice tidied 22 such rows away, and eight of another practice's sources went off Cortex with them, in whose store
    nothing said so. None when Cortex is not configured; what was left alone, or not known, is said."""
    from empirica.cli.command_handlers import sources_reconcile_commands as _sr
    from empirica.cli.command_handlers.graph_commands import _cortex_creds

    url, key = _cortex_creds()
    if not (url and key):
        return None
    answer = _sr._catalogue_answer(url, key, root=_store_root(cur))
    shown = answer.get("sources") if isinstance(answer, dict) else answer
    if not isinstance(shown, list):
        why = "this practice's catalogue there could not be read; run the same command again to finish it"
        return {"synced": False, "error": f"not archived on Cortex: {why}"}
    if cortex_id not in {str(r.get("source_id") or r.get("id")) for r in shown if isinstance(r, dict)}:
        if _sr._rows_from_answer(answer) is None:  # part of the list: being in it is proof, not being in it is not
            why = "this practice has more sources there than one answer lists, and this one is not among those"
            return {"synced": False, "error": f"not archived on Cortex: {why}"}
        return {
            "synced": True,
            "kept": True,
            "hint": "nothing archived on Cortex: this practice does not list the source there",
        }
    result = _push_source_archive_to_cortex(cortex_id, reason, target_id)
    # 404: gone since the list was read, so there is nothing to archive there (not a sync failure)
    return None if (result or {}).get("status") == 404 else result


def _archive_on_cortex(cur, full_id: str, reason: str, target_id: str | None) -> dict | None:
    """What archiving a source does on Cortex (1.18.1, sweep leftovers): nothing when it never reached Cortex; when other
    live local sources share its Cortex row (Cortex hash-matches within a practice), the row stays and gets the most
    open tier they hold; otherwise the Cortex row is archived, by the id Cortex knows it under (cortex_uuid, which can
    differ from the local id after a hash match)."""
    try:
        row = cur.execute("SELECT cortex_uuid, visibility FROM epistemic_sources WHERE id = ?", (full_id,)).fetchone()
    except sqlite3.OperationalError:  # a store that predates cortex_uuid: archive by the local id, as before
        return _archive_own_on_cortex(cur, full_id, reason, target_id)
    cuuid = row[0] if row else None
    if not cuuid:
        from empirica.data.visibility import source_reaches_cortex

        # A shared source synced before cortex_uuid was recorded may still be on Cortex under its local id. A local one never
        # reached Cortex (1.18.1 sweep).
        return (
            _archive_own_on_cortex(cur, full_id, reason, target_id) if row and source_reaches_cortex(row[1]) else None
        )
    from empirica.data.visibility import normalize_source_visibility

    siblings = [
        normalize_source_visibility(r[0])
        for r in cur.execute(
            "SELECT visibility FROM epistemic_sources WHERE cortex_uuid = ? AND id != ? AND COALESCE(archived, 0) = 0",
            (cuuid, full_id),
        ).fetchall()
    ]
    if siblings:
        from empirica.cli.command_handlers.graph_commands import _cortex_creds, _patch_json

        rank = {"local": 0, "people": 1, "shared": 2, "public": 3}  # people: named people of the org (1.20.1)
        tier = max(siblings, key=lambda v: rank.get(v, 0))
        url, key = _cortex_creds()
        if not (url and key):
            return {"synced": False, "kept": True, "error": "Cortex is not configured here"}
        status, reply = _patch_json(f"{url.rstrip('/')}/v1/sources/{cuuid}", key, {"visibility": tier})
        note = f"kept on Cortex: {len(siblings)} other local source(s) use the same Cortex row; it shows {tier}"
        if status == 200:
            return {"synced": True, "kept": True, "sent": tier, "hint": note}
        return {"synced": False, "kept": True, "error": reply.get("error") or f"HTTP {status}", "hint": note}
    return _archive_own_on_cortex(cur, cuuid, reason, target_id)


def _push_source_archive_to_cortex(full_id: str, reason: str, target_id: str | None) -> dict | None:
    """Best-effort `DELETE /v1/sources/{id}` to Cortex (Phase 1.5).

    Returns a small status dict that the caller embeds in the JSON response
    so the user can see whether the remote side was notified. Network or HTTP
    failures NEVER fail the local archive — they're logged and reported.

    No-op when Cortex creds (env vars or ~/.empirica/credentials.yaml)
    are unset. Resolved via the centralized CredentialsLoader.
    """
    import urllib.error
    import urllib.request

    from empirica.config.credentials_loader import get_credentials_loader

    # Either credential — gating on api_key meant a source deletion never
    # propagated to cortex from an OAuth seat, returning None indistinguishably
    # from "no cortex configured".
    from empirica.core.auth.cortex_oauth import cortex_bearer

    _resolved = cortex_bearer(get_credentials_loader())
    url = _resolved.get("url")
    key = _resolved.get("bearer")
    if not url or not key:
        return None
    body = json.dumps({"reason": reason, "target_id": target_id}).encode("utf-8")
    req = urllib.request.Request(
        f"{url}/v1/sources/{full_id}",
        data=body,
        method="DELETE",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            return {"synced": True, "status": resp.status}
    except urllib.error.HTTPError as e:
        return {"synced": False, "status": e.code, "error": unavailable_from_error(e) or f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"synced": False, "status": 0, "error": f"{type(e).__name__}: {e}"}


def _print_cortex_outcome(cortex_status: dict | None) -> None:
    """What archiving did on Cortex, a failure first: a row kept there with a tier that could not be set is a failure."""
    if not cortex_status:
        return
    if not cortex_status.get("synced"):
        print(f"   ⚠ Cortex sync failed: {cortex_status.get('error', 'unknown')} (local archive still succeeded)")
    elif cortex_status.get("kept"):
        print(f"   ☁ {cortex_status.get('hint')}")
    else:
        print(f"   ☁ Cortex notified (HTTP {cortex_status.get('status')})")


def _print_source_archived(full_id, title, reason, target_id, chunks_deleted, memory_deleted, cortex_status):
    """Human rendering of a completed source-archive."""
    print(f"✅ Archived source {full_id[:8]}... — {title}")
    print(f"   Reason: {reason}" + (f" → target {target_id[:8]}..." if target_id else ""))
    if chunks_deleted:
        print(f"   Cleared {chunks_deleted} Qdrant chunks (regenerable from original)")
    if memory_deleted is None:
        print("   ⚠ Qdrant unreachable — the source's search embed was NOT removed; it may still")
        print("     appear in sources-map --global and semantic search until Qdrant is back")
    _print_cortex_outcome(cortex_status)
    print("   Edges + citing findings/decisions untouched (audit chain preserved)")


def archive_source(db, row, reason: str, target_id: str | None) -> dict:
    """Archive one live source: the row, its note, its search entries and Cortex. ``row``: id, project_id, title, archived,
    lifecycle_audit_log, ... as handle_source_archive_command selects it."""
    import time

    cur = db.conn.cursor()
    full_id, project_id, title, _archived, audit_log_json = row[:5]

    # Append audit-log event
    existing_log = json.loads(audit_log_json) if audit_log_json else []
    now = time.time()
    existing_log.append(
        {
            "event": "archived",
            "reason": reason,
            "target_id": target_id,
            "timestamp": now,
            "by": "claude-code",  # Could resolve from session.ai_id; keeping simple
        }
    )

    # Mutate in place
    cur.execute(
        "UPDATE epistemic_sources SET "
        "archived = 1, archive_reason = ?, archive_target_id = ?, "
        "archived_at = ?, lifecycle_audit_log = ? "
        "WHERE id = ?",
        (reason, target_id, now, json.dumps(existing_log), full_id),
    )
    db.conn.commit()
    # The note records the archive too, or a rebuild brings the source back live (goal 25f4ab9a).
    from empirica.core.canonical.empirica_git.due_note import restamp_source

    note_updated = restamp_source(db.conn, full_id)

    # Hard-delete chunks (best-effort; non-fatal)
    chunks_deleted = _hard_delete_source_chunks(project_id, full_id)
    # Remove the source's metadata embed from the memory collection too —
    # otherwise the archived source stays discoverable via sources-map / search.
    memory_deleted = _hard_delete_source_memory_embed(project_id, full_id)

    # Optional Cortex sync (Phase 1.5) — no-op when env vars unset
    cortex_status = _archive_on_cortex(cur, full_id, reason, target_id)

    result = {
        "ok": True,
        "source_id": full_id,
        "title": title,
        "archived": True,
        "archive_reason": reason,
        "archive_target_id": target_id,
        "archived_at": now,
        "chunks_deleted": chunks_deleted,
        "memory_embed_deleted": memory_deleted,
        "note_updated": note_updated,
        "audit_log": existing_log,
        "message": "Source archived (soft-delete; edges + citing artifacts preserved)",
    }
    if memory_deleted is None:
        # The archive is committed, but the embed that makes the source
        # discoverable could not be removed: sources-map --global and
        # semantic search keep returning it until Qdrant is reachable.
        result["index_cleanup"] = "incomplete: qdrant unreachable, archived source may still be discoverable"
    if cortex_status is not None:
        result["cortex"] = cortex_status
    return result


def handle_source_archive_command(args):
    """Handle source-archive command — soft-delete a source (lifecycle Phase 1).

    Mutates the local epistemic_sources row in place: sets archived=1 plus
    archive_reason / archive_target_id / archived_at, appends an audit-log
    event. Hard-deletes corresponding Qdrant chunks (regenerable from the
    original if needed). Edges from findings to this source are NEVER
    touched — the audit chain is preserved.

    Per SOURCES_LIFECYCLE_SPEC §8 Empirica-Core CLI parity. Empirica is the
    authoritative store; downstream Cortex projects from this state.

    Phase 1.5 (v1.9.6+): when this seat is signed in to Cortex,
    also `DELETE /v1/sources/{id}` on Cortex so the remote authoritative
    side reflects the same archived state. Best-effort — the local archive
    succeeds regardless of remote outcome.
    """
    db = None
    try:
        from empirica.data.session_database import SessionDatabase

        source_id = args.source_id
        reason = args.reason
        target_id = getattr(args, "target_id", None)
        output_format = getattr(args, "output", "human")

        if reason not in _VALID_ARCHIVE_REASONS:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": (f"Invalid --reason '{reason}'. Must be one of: {', '.join(_VALID_ARCHIVE_REASONS)}"),
                    }
                )
            )
            return 1
        if reason == "superseded" and not target_id:
            print(
                json.dumps(
                    {"ok": False, "error": "--reason superseded requires --target-id (the replacement source UUID)"}
                )
            )
            return 1

        db = SessionDatabase()
        cur = db.conn.cursor()

        # Resolve full source_id from prefix (matches log-artifacts UX)
        cur.execute(
            "SELECT id, project_id, title, archived, lifecycle_audit_log, archive_reason, archive_target_id "
            "FROM epistemic_sources WHERE id = ? OR id LIKE ? LIMIT 2",
            (source_id, f"{source_id}%"),
        )
        rows = cur.fetchall()
        if not rows:
            print(json.dumps({"ok": False, "error": f"Source not found: {source_id}"}))
            return 1
        if len(rows) > 1:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"Source ID '{source_id}' is ambiguous — matches multiple rows. Use full UUID.",
                    }
                )
            )
            return 1

        full_id, _project_id, title, already_archived, audit_log_json, was_reason, was_target = rows[0]

        # Idempotent: re-archive returns 200 with the existing state
        if already_archived:
            existing_log = json.loads(audit_log_json) if audit_log_json else []
            # Finishes one Cortex did not take the first time, with the reason recorded then
            again = _archive_on_cortex(cur, full_id, was_reason or reason, was_target if was_reason else target_id)
            if output_format == "json":
                print(
                    json.dumps(
                        {
                            "ok": True,
                            "source_id": full_id,
                            "archived": True,
                            "already_archived": True,
                            "audit_log": existing_log,
                            "message": "Source already archived (idempotent)",
                            **({"cortex": again} if again is not None else {}),
                        },
                        indent=2,
                    )
                )
            else:
                print(f"⚠ Source {full_id[:8]}... already archived ({len(existing_log)} log entries)")
                _print_cortex_outcome(again)
            return 0

        result = archive_source(db, rows[0], reason, target_id)
        chunks_deleted, memory_deleted = result["chunks_deleted"], result["memory_embed_deleted"]
        cortex_status = result.get("cortex")
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            _print_source_archived(full_id, title, reason, target_id, chunks_deleted, memory_deleted, cortex_status)
        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Source archive", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


def _print_bibliography(args) -> int:
    """sources-map --bibliography (goal e48f3a0f): the numbered sources of a goal (--goal-id) or a document
    (--document), each with title, address, date read and snapshot hash; markdown, or JSON with --output json."""
    from empirica.core import bibliography as bib
    from empirica.core.source_prompt import _db_practice_root
    from empirica.data.session_database import SessionDatabase

    goal_id, document = getattr(args, "goal_id", None), getattr(args, "document", None)
    if bool(goal_id) == bool(document):
        print("sources-map --bibliography needs exactly one of --goal-id or --document", file=sys.stderr)
        return 2
    db = SessionDatabase()
    try:
        if document:
            path = Path(document)
            if not path.is_file():
                print(f"sources-map --bibliography: no such document: {document}", file=sys.stderr)
                return 1
            entries = bib.for_document(db.conn, path, _db_practice_root(db.conn))
        else:
            entries = bib.for_goal(db.conn, goal_id)
    finally:
        db.close()
    fmt = "json" if getattr(args, "output", "human") == "json" else "markdown"
    if fmt == "json":
        print(json.dumps({"ok": True, "count": len(entries), "entries": entries}, indent=2))
    else:
        print(bib.render(entries) if entries else "No sources cited.")
    return 0


def handle_sources_map_command(args):
    """Handle sources-map command — cross-mesh source discoverability view.

    The Maven-POM-for-knowledge view (goal 74d35435): show me what
    canonical reference material I own + what's discoverable across
    other practices' Qdrant collections. v1 is a read-only assembly
    over existing data — no new schema, no new embedding pipeline,
    no cortex dependency. v2 candidates: incoming-reference graph
    (who cites my sources), citation-weighted-by-calibration ranking,
    cortex-side mesh aggregation endpoint.

    Output structure:
      - owned: sources in MY project's epistemic_sources table
      - discoverable (--global only): sources from OTHER projects'
        per-project Qdrant collections, filtered to item_type='source'
    """
    if getattr(args, "bibliography", False):
        return _print_bibliography(args)
    db = None
    try:
        from empirica.data.session_database import SessionDatabase

        project_id = getattr(args, "project_id", None)
        explicit_project_id = project_id
        include_global = getattr(args, "include_global", False)
        query_text = getattr(args, "query", None) or ""
        source_type_filter = getattr(args, "source_type", None)
        limit = getattr(args, "limit", 20)
        output_format = getattr(args, "output", "human")

        db = SessionDatabase()

        if not project_id:
            try:
                project_path = R.project_path()
                if project_path:
                    project_id = R.project_id_from_db(project_path)
            except Exception:
                pass

        if not project_id:
            print(json.dumps({"ok": False, "error": "Could not resolve project_id"}))
            return 1

        owned_sources = _query_epistemic_sources(
            db,
            project_id,
            source_type_filter,
            "all",
            include_archived=False,
            # An explicit --project-id is a deliberate cross-project query and
            # must keep the strict single-id read; the auto-resolved default is
            # practice-scoped so drifted ids stay visible.
            practice_scope=explicit_project_id is None,
        )

        discoverable_sources: list[dict] = []
        unavailable = None
        if include_global:
            discoverable_sources, unavailable = _query_cross_mesh_sources(
                project_id=project_id,
                query_text=query_text,
                source_type_filter=source_type_filter,
                limit=limit,
            )
        if not include_global:
            scope = "skipped (--global not set)"
        elif unavailable:
            scope = f"unavailable ({unavailable}) — not searched, count is not a result"
        else:
            scope = "cross-mesh"

        payload = {
            "ok": True,
            "project_id": project_id,
            "owned": {
                "count": len(owned_sources),
                "sources": owned_sources,
            },
            "discoverable": {
                "count": None if unavailable else len(discoverable_sources),
                "sources": discoverable_sources,
                "scope": scope,
            },
        }

        if output_format == "json":
            print(json.dumps(payload, indent=2))
        else:
            _print_sources_map_pretty(payload)
        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Sources map", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


def _query_cross_mesh_sources(
    project_id: str,
    query_text: str = "",
    source_type_filter: str | None = None,
    limit: int = 20,
) -> tuple[list[dict], str | None]:
    """Walk other projects' Qdrant collections for type='source' items.

    Filters out the current project (you already see those via owned).
    Returns (sources, unavailable) — dicts with project_id provenance, and a
    reason string when the index could not be searched. Discoverability is
    not a hard dependency, but "could not look" and "looked, found none"
    must not render the same: both used to print "0 (cross-mesh)".
    """
    try:
        from empirica.core.qdrant.global_sync import _check_qdrant_available, search_cross_project
    except Exception as e:
        return [], f"qdrant modules unavailable: {e}"
    if not _check_qdrant_available():
        return [], "qdrant unreachable"

    # search_cross_project requires a query — if caller didn't provide
    # one, use a neutral semantic anchor that still produces results.
    # Empty string would fail embedding; a generic anchor surfaces a
    # broad slice ordered by relevance to "source", which is the closest
    # behaviour to "list recent sources" we can get without redesigning
    # the underlying API.
    effective_query = query_text.strip() or "epistemic source"

    try:
        raw = search_cross_project(
            query_text=effective_query,
            exclude_project_id=project_id,
            limit=limit,
        )
    except Exception as e:
        return [], f"cross-project search failed: {e}"

    out: list[dict] = []
    for r in raw:
        payload = r if isinstance(r, dict) else {}
        # search_cross_project may not natively filter by type, so we
        # post-filter on the payload's `type` field that
        # embed_single_memory_item writes.
        if payload.get("type") != "source":
            continue
        if source_type_filter and payload.get("source_type") != source_type_filter:
            continue
        out.append(
            {
                "source_id": payload.get("item_id") or payload.get("id"),
                "project_id": payload.get("project_id"),
                "text": payload.get("text"),
                "score": payload.get("score"),
                "collection_type": payload.get("collection_type"),
            }
        )
    return out, None


def _print_sources_map_pretty(payload: dict) -> None:
    """Human-readable rendering of the sources-map response."""
    owned = payload.get("owned", {})
    disc = payload.get("discoverable", {})
    print(f"📍 Sources map for project {payload.get('project_id', '?')[:12]}…")
    print()
    print(f"  Owned (locally): {owned.get('count', 0)}")
    for s in owned.get("sources", [])[:10]:
        title = s.get("title") or s.get("text") or "?"
        sid = (s.get("id") or "")[:12]
        stype = s.get("source_type") or ""
        layer = s.get("epistemic_layer") or ""
        print(f"    • {sid}… [{stype}/{layer}] {title[:60]}")
    if owned.get("count", 0) > 10:
        print(f"    … +{owned['count'] - 10} more")
    print()
    disc_count = disc.get("count")
    shown = "not searched" if disc_count is None else disc_count
    print(f"  Discoverable across mesh: {shown} ({disc.get('scope', '')})")
    for s in disc.get("sources", [])[:10]:
        pid = (s.get("project_id") or "?")[:12]
        sid = (s.get("source_id") or "")[:12]
        text = (s.get("text") or "")[:60]
        score = s.get("score")
        print(f"    • {sid}… owned-by={pid}… {text}{f' (score={score:.2f})' if score is not None else ''}")
    if (disc_count or 0) > 10:
        print(f"    … +{disc['count'] - 10} more")


def handle_source_list_command(args):
    """Handle source-list command — list epistemic sources for a project."""
    db = None
    try:
        from empirica.data.session_database import SessionDatabase

        project_id = getattr(args, "project_id", None)
        explicit_project_id = project_id
        source_type_filter = getattr(args, "source_type", None)
        direction_filter = getattr(args, "direction", "all")
        include_archived = getattr(args, "include_archived", False)
        output_format = getattr(args, "output", "human")

        db = SessionDatabase()

        if not project_id:
            try:
                project_path = R.project_path()
                if project_path:
                    project_id = R.project_id_from_db(project_path)
            except Exception:
                pass

        if not project_id:
            print(json.dumps({"ok": False, "error": "Could not resolve project_id"}))
            return 1

        sources = _query_epistemic_sources(
            db,
            project_id,
            source_type_filter,
            direction_filter,
            include_archived=include_archived,
            practice_scope=explicit_project_id is None,
        )

        if output_format == "json":
            print(
                json.dumps({"ok": True, "project_id": project_id, "count": len(sources), "sources": sources}, indent=2)
            )
        else:
            _print_sources_pretty(sources)

        return 0

    except UnresolvableProjectError as e:
        print(json.dumps(project_refusal(str(e)), indent=2))
        return 1
    except Exception as e:
        handle_cli_error(e, "Source list", getattr(args, "verbose", False))
        return 1
    finally:
        if db is not None:
            db.close()


# =============================================================================
# Mistake Commands (consolidated from mistake_commands.py)
# =============================================================================


def _mistake_persist_git_and_qdrant(
    mistake_id, project_id, session_id, ai_id, mistake, why_wrong, prevention, cost_estimate, root_cause_vector, goal_id
):
    """Persist mistake to git notes and Qdrant (both non-fatal)."""
    git_stored = False
    try:
        from empirica.core.canonical.empirica_git.mistake_store import GitMistakeStore

        git_stored = GitMistakeStore().store_mistake(
            mistake_id=mistake_id,
            project_id=project_id,
            session_id=session_id,
            ai_id=ai_id,
            mistake=mistake,
            why_wrong=why_wrong,
            prevention=prevention,
            cost_estimate=cost_estimate,
            root_cause_vector=root_cause_vector,
            goal_id=goal_id,
        )
    except Exception:
        pass

    embedded = False
    if project_id and mistake_id:
        try:
            from datetime import datetime

            from empirica.core.qdrant.vector_store import embed_single_memory_item

            # Same point identity as the bulk re-embed path (GH #405). The point
            # id is md5 of THIS string, so live writing bare `<uuid>` while
            # rebuild wrote `mistake_<uuid>` meant an upsert from one path never
            # replaced the other's point — every rebuild added a second copy of
            # every live-logged mistake, and the texts differed too (live added
            # a `MISTAKE: ` prefix bulk did not), so the copies did not even
            # dedupe by content. Both halves converge on the bulk convention
            # because rebuild is the mass writer: prefixed id, unprefixed text.
            embedded = embed_single_memory_item(
                project_id=project_id,
                item_id=f"mistake_{mistake_id}",
                text=build_mistake_text(mistake, prevention),
                item_type="mistake",
                session_id=session_id,
                goal_id=goal_id,
                timestamp=datetime.now().isoformat(),
            )
        except Exception:
            pass

    return git_stored, embedded


def handle_mistake_log_command(args):
    """Handle mistake-log command"""
    try:
        from empirica.data.session_database import SessionDatabase

        _redact_artifact_inputs(args, None)  # mistake-log does not go through _parse_config_input
        project_id = getattr(args, "project_id", None)
        session_id = getattr(args, "session_id", None)
        mistake = args.mistake
        why_wrong = args.why_wrong
        cost_estimate = getattr(args, "cost_estimate", None)
        root_cause_vector = getattr(args, "root_cause_vector", None)
        prevention = getattr(args, "prevention", None)
        description = getattr(args, "description", None)
        goal_id = getattr(args, "goal_id", None)
        output_format = getattr(args, "output", "json")
        entity_type = getattr(args, "entity_type", None)
        entity_id = getattr(args, "entity_id", None)
        via = getattr(args, "via", None)
        visibility = getattr(args, "visibility", None)
        epistemic_source = getattr(args, "epistemic_source", None)

        # Content-aware provenance nudge (non-blocking)
        _warn_unsourced_citations_if_needed(args, mistake, why_wrong, prevention)

        if not session_id:
            session_id = R.session_id()
        if not session_id:
            print(json.dumps({"ok": False, "error": "No active transaction and --session-id not provided"}))
            return 1

        db = SessionDatabase()
        if not project_id and session_id:
            from empirica.utils.yaml_cache import correct_session_row

            # The session's binding, corrected first in a shared practice (goal c4714d29).
            project_id = correct_session_row(db.conn, session_id)

        transaction_id = None
        try:
            transaction_id = R.transaction_id()
        except Exception:
            pass

        # This handler predates the ctx-dict pattern the others use, so build the
        # minimal shape the resolver needs rather than reshaping the whole function.
        source_ids = _resolve_source_ids(
            args,
            {
                "project_id": project_id,
                "session_id": session_id,
                "visibility": visibility,
                "transaction_id": transaction_id,
            },
            db,
        )
        mistake_id = db.log_mistake(
            session_id=session_id,
            mistake=mistake,
            why_wrong=why_wrong,
            cost_estimate=cost_estimate,
            root_cause_vector=root_cause_vector,
            prevention=prevention,
            goal_id=goal_id,
            project_id=project_id,
            transaction_id=transaction_id,
            entity_type=entity_type,
            entity_id=entity_id,
            visibility=visibility,
            epistemic_source=epistemic_source,
            description=description,
            source_ids=source_ids,
        )

        if entity_type and entity_type != "project" and entity_id:
            try:
                _create_entity_artifact_link(
                    artifact_type="mistake",
                    artifact_id=mistake_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    discovered_via=via,
                    transaction_id=transaction_id,
                )
            except Exception:
                pass

        ai_id = "claude-code"
        try:
            cursor = db.conn.cursor()
            cursor.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,))
            row = cursor.fetchone()
            if row and row["ai_id"]:
                ai_id = row["ai_id"]
        except Exception:
            pass

        db.close()

        git_stored, embedded = _mistake_persist_git_and_qdrant(
            mistake_id,
            project_id,
            session_id,
            ai_id,
            mistake,
            why_wrong,
            prevention,
            cost_estimate,
            root_cause_vector,
            goal_id,
        )

        # Inline edges (--edge / --related-to)
        edges_declared = _collect_edges_from_args(args)
        edges_wired = _persist_edges("mistake", mistake_id, edges_declared) if edges_declared else 0

        suggested_links = _suggest_links_safe(project_id, f"{mistake} — {why_wrong}", mistake_id)

        result = {
            "ok": True,
            "mistake_id": mistake_id,
            "session_id": session_id,
            "project_id": project_id,
            "git_stored": git_stored,
            "embedded": embedded,
            "edges_wired": edges_wired,
            "suggested_links": suggested_links,
            "message": "Mistake logged to project scope",
        }

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("✅ Mistake logged successfully")
            print(f"   Mistake ID: {mistake_id[:8]}...")
            print(f"   Session: {session_id[:8]}...")
            if project_id:
                print(f"   Project: {project_id[:8]}...")
            if git_stored:
                print("   📝 Stored in git notes for sync")
            if embedded:
                print("   🔍 Auto-embedded for semantic search")

        return None
    except Exception as e:
        from ..cli_utils import handle_cli_error

        handle_cli_error(e, "Mistake log", getattr(args, "verbose", False))
        return 1
