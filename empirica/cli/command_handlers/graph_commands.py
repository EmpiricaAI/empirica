"""
Graph Artifact Commands — batch logging and resolution of connected artifacts.

Implements the Artifact Graph API (spec: empirica-cortex/.empirica/plans/artifact-graph-api.md).
Nodes are typed artifacts, edges are relationships between them.
"""

import json
import logging
import sys
import time
import uuid

from empirica.data.artifact_fields import ARTIFACT_UPDATABLE_FIELDS
from empirica.data.epistemic_source import EPISTEMIC_SOURCES
from empirica.data.id_guard import resolve_id_prefix
from empirica.data.impact_value import require_impact

from ..cli_utils import handle_cli_error

logger = logging.getLogger(__name__)

# Node types and their required fields
NODE_REQUIRED_FIELDS = {
    "finding": ["finding"],
    "unknown": ["unknown"],
    "dead_end": ["approach", "why_failed"],
    "mistake": ["mistake", "why_wrong"],
    "assumption": ["assumption", "confidence"],
    "decision": ["choice", "rationale"],
    "source": ["title"],
}

# Valid edge relation types. The first block are semantic (carry a specific
# meaning); `related` is the generic low-friction anchor written by the
# single-verb path (`*-log --related-to` / `--edge ID` default) and present in the
# DB — it was never admitted here, so the batch verb rejected an edge the single
# verb writes freely (a two-vocabulary drift). Admitted so both paths agree; the
# semantic relations remain preferred where the relationship is known.
VALID_RELATIONS = {
    "evidence",
    "raised_by",
    "grounded_by",
    "resolves",
    "invalidates",
    "sourced_from",
    "caused_by",
    "prevents",
    "attached_to",
    "related",
}

# Creation order — dependencies resolved top-down.
CREATION_ORDER = ["source", "finding", "unknown", "dead_end", "mistake", "assumption", "decision"]


# ─── schemas (printed by --schema, used in error messages) ────────────────

LOG_ARTIFACTS_SCHEMA = {
    "nodes": [
        {
            "ref": "<local-id like 'f1' — referenced from edges>",
            "type": "finding | unknown | dead_end | mistake | assumption | decision | source",
            "data": {
                "finding | unknown | choice | etc.": "<type-specific required fields>",
                "impact": "<float 0-1, optional>",
                "description": "<optional markdown body: the why, constraints, links>",
                "domain": "<assumption and decision only, optional>",
                "subject": "<optional>",
                "visibility": "<public | shared | local — optional, default 'local'>",
                "due": "<unknown and assumption only, optional: YYYY-MM-DD, +7d / +2w, or after:<release tag> — when it comes back up>",
            },
        },
    ],
    "edges": [
        {
            "from": "<ref or UUID>",
            "to": "<ref or UUID>",
            "relation": "evidence | raised_by | grounded_by | resolves | "
            "invalidates | sourced_from | caused_by | prevents | attached_to",
            "metadata": "<optional JSON dict; on an `invalidates` edge, {kind: retracted|superseded|stale, reason: ...} records WHY the target is closed>",
        },
    ],
    "session_id": "<optional, auto-resolved from active context>",
    "project_id": "<optional, auto-resolved from active context>",
}

RESOLVE_ARTIFACTS_SCHEMA = {
    "resolutions": [
        {
            "type": "unknown | assumption | goal | finding | dead_end | mistake | decision | lesson",
            "id": "<UUID of the artifact to resolve>",
            "resolution": "<resolution text or status — semantics depend on type>",
            "verified": "<true/false, optional, for assumption→finding>",
            "status": "<assumption only, optional: expired — nobody checked it before its subject went away (neither verified nor falsified)>",
            "superseded_by": "<finding: optional UUID of the finding that replaced this one. "
            "lesson: REQUIRED id of the lesson that replaces it — the only way a lesson is retired>",
            "resolution_kind": "<finding only, optional closed vocabulary: stale (was true, aged out) | "
            "superseded (replaced by a NAMED newer artifact) | retracted (was FALSE when written) | "
            "mistyped (belongs to another artifact type). Free-text `resolution` cannot be queried and, "
            "more to the point, cannot be OFFERED — reach for `retracted` when a claim was wrong rather "
            "than merely old, or the graph cannot tell this practice's ageing from its errors>",
            "outcome": "<decision ONLY, REQUIRED: upheld | reversed | mixed — what the choice actually produced>",
            "regret": "<decision only, optional 0-1 — SELF-assessed, not derived>",
            "invalidated_by": "<dead_end/mistake only, optional actor>",
            "source_implicated": "<optional: list of source ids (or true) whose CONTENT misled this artifact. "
            "Attribution is DECLARED, never inferred — an artifact can fail because the source was wrong OR "
            "because the reasoning from it was wrong, and only accuracy scoring depends on telling them apart>",
        },
    ],
    "filter": {
        "_doc": "OPTIONAL bulk-by-filter mode (instead of per-id `resolutions`). "
        "Enumerates OPEN artifacts matching the filter and resolves them — the "
        "gardening path, so no per-id enumeration / direct-SQL is needed. DRY-RUN by default.",
        "type": "finding | unknown | dead_end | mistake — findings/unknowns are RESOLVED "
        "(is_resolved); dead_ends/mistakes are INVALIDATED (is_invalidated), which is a "
        "different act: a dead-end is never 'done', it is either still-constraining or wrong",
        "project_id": "<optional — scope to one project_id (default: any in the active DB)>",
        "older_than": "<optional ISO date e.g. 2026-05-01 — only artifacts created before it>",
        "matching": "<optional SQL LIKE pattern on the artifact text, e.g. 'Bash:%' for auto-captured "
        "tool-failure noise, which typically dominates the dead_end table>",
    },
    "resolution": "<resolution text, filter mode>",
    "apply": "<optional bool, default false — false = DRY-RUN (report matched + sample, no mutation); true = resolve>",
}

DELETE_ARTIFACTS_SCHEMA = {
    "deletions": [
        {
            "type": (
                "finding | unknown | dead_end | mistake | assumption | decision | lesson "
                "(lesson: TEST NOISE only — a wrong lesson is superseded via lesson-create --supersedes, never deleted)"
            ),
            "id": "<UUID of the artifact to delete>",
        },
    ],
    "edges": [
        {
            "from": "<from artifact UUID>",
            "to": "<to artifact UUID>",
            "relation": "<optional — omit to delete ALL relations between from and to>",
        },
    ],
    "prune_dangling": "<optional bool — act on every edge whose from_id or to_id matches no existing artifact>",
    "repair": "<optional bool (default true) — with prune_dangling, REWIRE a dangling endpoint that resolves to a real artifact (e.g. a short prefix) instead of deleting it; only truly-unrecoverable edges are pruned. false = pure prune (delete all dangling)>",
    "reflexes": {
        "phantom_checks": (
            "<optional bool — remove the phantom CHECK rows the auto-checkpoint wrote before 46aec0d66: phase CHECK, "
            "no reasoning, reflex_data.auto_checkpoint true. Acts on THIS practice's store only, previews unless "
            "--apply, and names each row (id, session, time). The real vectors live on in git notes and snapshots; "
            "nothing else is touched>"
        ),
    },
    "reason": "<optional human-readable reason — logged as decision>",
}


def _print_schema_and_exit(schema: dict, command: str) -> int:
    """Print the input schema for a batch artifact verb and exit cleanly.

    Mirrors the noetic-batch --schema pattern. Used so AIs hitting these
    verbs can self-discover the input shape without trial-and-error.
    """
    payload = {
        "command": command,
        "schema": schema,
        "valid_node_types": sorted(NODE_REQUIRED_FIELDS.keys()),
        "valid_relations": sorted(VALID_RELATIONS),
        "node_required_fields_by_type": NODE_REQUIRED_FIELDS,
    }
    print(json.dumps(payload, indent=2))
    return 0


# ─── input normalization (forgiving aliases) ──────────────────────────────

# Field aliases AIs commonly use that we accept as drop-in replacements.
# 'id' → 'ref' on nodes is the most common miss because resolve-artifacts
# and delete-artifacts both use 'id' in their input shapes.
# 'type' → 'relation' on edges similarly: AIs reach for 'type' as a
# generic kind-field.
_NODE_REF_ALIASES = ("ref", "id", "node_id")
_EDGE_RELATION_ALIASES = ("relation", "type", "kind")


def _normalize_graph(graph: dict) -> tuple[dict, list[str]]:
    """Apply forgiving aliasing to a graph payload.

    Returns (normalized_graph, deprecation_warnings). The graph is a copy
    with canonical field names so downstream code can rely on 'ref' /
    'relation'. Warnings are surfaced in the response so AIs learn the
    canonical names over time.
    """
    if not isinstance(graph, dict):
        return graph, []

    out = dict(graph)
    warnings: list[str] = []

    nodes = out.get("nodes")
    if isinstance(nodes, list):
        new_nodes = []
        for node in nodes:
            if not isinstance(node, dict):
                new_nodes.append(node)
                continue
            n = dict(node)
            if "ref" not in n:
                for alias in _NODE_REF_ALIASES[1:]:
                    if alias in n:
                        n["ref"] = n[alias]
                        warnings.append(f"node uses '{alias}' (accepted as alias for 'ref' — prefer 'ref')")
                        break
            new_nodes.append(n)
        out["nodes"] = new_nodes

    edges = out.get("edges")
    if isinstance(edges, list):
        new_edges = []
        for edge in edges:
            if not isinstance(edge, dict):
                new_edges.append(edge)
                continue
            e = dict(edge)
            if "relation" not in e:
                for alias in _EDGE_RELATION_ALIASES[1:]:
                    if alias in e:
                        e["relation"] = e[alias]
                        warnings.append(f"edge uses '{alias}' (accepted as alias for 'relation' — prefer 'relation')")
                        break
            new_edges.append(e)
        out["edges"] = new_edges

    # Deduplicate warnings (one entry per alias rather than per node).
    return out, sorted(set(warnings))


def _validate_graph(graph: dict) -> list[str]:
    """Validate graph structure. Returns list of errors (empty = valid)."""
    errors = []
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])

    if not nodes and not edges:
        errors.append("No nodes or edges provided")
        return errors
    # nodes MAY be empty for an edges-only payload (the edge-repair path:
    # wiring/re-wiring edges between artifacts that already exist). With no
    # fresh refs, every endpoint must be a UUID — enforced by the edge loop
    # below (refs is empty, so a non-UUID endpoint fails "not found in nodes")
    # — and endpoint EXISTENCE is validated at wire time by _wire_edges.

    refs = set()
    for i, node in enumerate(nodes):
        ref = node.get("ref")
        ntype = node.get("type")
        data = node.get("data", {})

        if not ref:
            errors.append(f"Node {i}: missing 'ref'")
            continue
        if ref in refs:
            errors.append(f"Node {i}: duplicate ref '{ref}'")
        refs.add(ref)

        if ntype not in NODE_REQUIRED_FIELDS:
            errors.append(f"Node '{ref}': unknown type '{ntype}' (valid: {', '.join(NODE_REQUIRED_FIELDS)})")
            continue

        for field in NODE_REQUIRED_FIELDS[ntype]:
            if field not in data:
                errors.append(f"Node '{ref}' ({ntype}): missing required field '{field}'")

        # Validated UP FRONT with the other shape errors, not at write time: a
        # mid-batch raise leaves half a graph committed and half rejected.
        src = data.get("epistemic_source")
        if src is not None and src not in EPISTEMIC_SOURCES:
            errors.append(
                f"Node '{ref}': invalid epistemic_source '{src}' "
                f"(valid: {', '.join(sorted(EPISTEMIC_SOURCES))}). "
                "`ran`/`read`/`retrieved` are CHECK grounding values, not epistemic sources — "
                "an observation you ran or read is 'search'."
            )

        # A due date, like the single verbs' --due (1.15.0 sweep, D7): only types that carry one, read before any write.
        due_problem = _due_refusal(node)
        if due_problem:
            errors.append(f"Node '{ref}' ({ntype}): {due_problem}")

    for i, edge in enumerate(edges):
        from_ref = edge.get("from")
        to_ref = edge.get("to")
        relation = edge.get("relation")

        if not from_ref or not to_ref:
            errors.append(f"Edge {i}: missing 'from' or 'to'")
            continue
        if relation not in VALID_RELATIONS:
            errors.append(f"Edge {i}: unknown relation '{relation}' (valid: {', '.join(sorted(VALID_RELATIONS))})")

        # Refs must exist in nodes (or be UUIDs for existing artifacts)
        if from_ref not in refs and not _is_uuid(from_ref):
            errors.append(f"Edge {i}: 'from' ref '{from_ref}' not found in nodes")
        if to_ref not in refs and not _is_uuid(to_ref):
            errors.append(f"Edge {i}: 'to' ref '{to_ref}' not found in nodes")

    return errors


def _is_uuid(s: str) -> bool:
    """Check if string looks like a UUID."""
    import re

    return bool(re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-", s, re.I))


def _session_ai_id(db, session_id: str | None) -> str | None:
    """The practice this session belongs to; the git stores record it on every note."""
    if not session_id:
        return None
    try:
        row = db.conn.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        return row[0] if row else None
    except Exception as exc:
        # The note then records ai_id "unknown"; say why, so a broken lookup does
        # not read like a session that was never created.
        logger.debug("ai_id lookup failed for session %s: %s", session_id[:8], exc)
        return None


def _store_node_git_notes(node: dict, artifact_id: str, context: dict, *, due_at: str | None = None) -> bool:
    """Write a NEW node to its git-notes store, exactly as the single verb does.

    Git notes are the canonical log: a from-notes rebuild imports them back and
    drops what is not there. Every single `*-log` verb writes its artifact to a
    store; this batch path wrote SQLite only, from its birth on 2026-04-23. On
    core that left 2435 of 4981 findings with no note, and 982 resolutions the
    notes never received, since a resolution mirror has nothing to update when
    the artifact was never written. Same defect shape as the eidetic gap fixed
    in 6982a9a6d, one layer down. Non-fatal, and not silent: a failed note write
    is a warning, because a canonical log that quietly stops is the worst case.
    """
    ntype = node["type"]
    data = node["data"]
    common = {
        "project_id": context["project_id"],
        "session_id": context["session_id"],
        "ai_id": context.get("ai_id") or "unknown",
    }
    goal_id = data.get("goal_id") or context.get("goal_id")
    try:
        if ntype == "finding":
            from empirica.core.canonical.empirica_git.finding_store import GitFindingStore

            return bool(
                GitFindingStore().store_finding(
                    finding_id=artifact_id,
                    finding=data["finding"],
                    impact=data.get("impact"),
                    goal_id=goal_id,
                    subtask_id=data.get("subtask_id"),
                    subject=data.get("subject"),
                    **common,
                )
            )
        if ntype == "unknown":
            from empirica.core.canonical.empirica_git.unknown_store import GitUnknownStore

            return bool(
                GitUnknownStore().store_unknown(
                    unknown_id=artifact_id,
                    unknown=data["unknown"],
                    goal_id=goal_id,
                    subtask_id=data.get("subtask_id"),
                    due_at=due_at,
                    **common,
                )
            )
        if ntype == "dead_end":
            from empirica.core.canonical.empirica_git.dead_end_store import GitDeadEndStore

            return bool(
                GitDeadEndStore().store_dead_end(
                    dead_end_id=artifact_id,
                    approach=data["approach"],
                    why_failed=data["why_failed"],
                    goal_id=goal_id,
                    subtask_id=data.get("subtask_id"),
                    **common,
                )
            )
        if ntype == "mistake":
            from empirica.core.canonical.empirica_git.mistake_store import GitMistakeStore

            return bool(
                GitMistakeStore().store_mistake(
                    mistake_id=artifact_id,
                    mistake=data["mistake"],
                    why_wrong=data["why_wrong"],
                    prevention=data.get("prevention"),
                    cost_estimate=data.get("cost_estimate"),
                    root_cause_vector=data.get("root_cause_vector"),
                    goal_id=goal_id,
                    **common,
                )
            )
        if ntype == "assumption":
            from empirica.core.canonical.empirica_git.assumption_store import GitAssumptionStore

            return bool(
                GitAssumptionStore().store_assumption(
                    assumption_id=artifact_id,
                    assumption=data["assumption"],
                    confidence=data.get("confidence", 0.5),
                    domain=data.get("domain"),
                    goal_id=goal_id,
                    due_at=due_at,
                    **common,
                )
            )
        if ntype == "decision":
            from empirica.core.canonical.empirica_git.decision_store import GitDecisionStore

            alternatives = data.get("alternatives")
            return bool(
                GitDecisionStore().store_decision(
                    decision_id=artifact_id,
                    choice=data["choice"],
                    rationale=data.get("rationale", ""),
                    alternatives=json.dumps(alternatives) if isinstance(alternatives, list) else alternatives,
                    confidence=data.get("confidence", 0.7),
                    reversibility=data.get("reversibility") or "exploratory",
                    goal_id=goal_id,
                    **common,
                )
            )
        return False  # sources have their own verb and shape; nothing else has a store
    except Exception as exc:
        logger.warning("git notes not written for %s %s: %s", ntype, artifact_id, exc)
        return False


def _sync_resolution_to_qdrant(db, table: str, artifact_id: str, kind, superseded_by) -> None:
    """Stamp the vector point after a batch resolution; best effort, never raises."""
    try:
        row = db.conn.execute(f"SELECT project_id FROM {table} WHERE id = ?", (artifact_id,)).fetchone()
        if row and row[0]:
            from empirica.core.qdrant.resolution_sync import mark_resolved_in_qdrant

            mark_resolved_in_qdrant(row[0], artifact_id, resolution_kind=kind, superseded_by=superseded_by)
    except Exception as exc:
        logger.debug(f"qdrant resolution sync skipped for {artifact_id[:8]}: {exc}")


def _redact_node(node: dict) -> dict:
    """A copy of ``node`` whose artifact text is scrubbed of credentials. The SQLite row, the git note and the embedding of a batch
    node are all built from ``node['data']``, so it is scrubbed once, at the top of the loop."""
    from empirica.core.redaction import redact_artifact_fields

    if not isinstance(node, dict):
        return node
    return {**node, "data": redact_artifact_fields(node.get("data"))}


#: The node types whose writer in ``_create_node`` passes ``impact`` on. A decision, assumption, mistake or unknown never
#: stores it, so a stray value there harmed nothing before and must not fail the node now.
_TYPES_THAT_STORE_IMPACT = frozenset({"finding", "dead_end"})


def _impact_refusal(node: dict) -> str | None:
    """Why this node's ``impact`` cannot be stored, or None. Said up front: ``_create_node`` swallows a writer's error
    into a bare "Failed to create", which would leave a refused impact looking like any other failure (#415)."""
    if node.get("type") not in _TYPES_THAT_STORE_IMPACT:
        return None
    try:
        require_impact((node.get("data") or {}).get("impact"))
    except ValueError as e:
        return str(e)
    return None


def _due_refusal(node: dict) -> str | None:
    """Why this node's ``due`` cannot be set, or None. Checked before the write on every path: the CLI validates the whole
    graph first, but the daemon's POST /api/v1/artifacts/log calls log_artifacts_graph directly (1.15.0 sweep, D7)."""
    due = (node.get("data") or {}).get("due")
    if due is None:
        return None
    if node.get("type") not in ("unknown", "assumption"):
        return f"only unknown and assumption nodes take 'due' (this is a {node.get('type')})"
    from empirica.data.due import DueDateError, parse_due

    try:
        parse_due(str(due))
    except DueDateError as e:
        return str(e)
    return None


def _impact_if_a_number(data: dict) -> float | None:
    """The impact of an unknown or a mistake. Payloads that put words there were always accepted for these two kinds, which did not
    store it; they still are, without an impact, rather than losing the entry."""
    from empirica.data.impact_value import require_impact

    try:
        return require_impact(data.get("impact"))
    except (TypeError, ValueError, OverflowError):
        return None


def _create_node(db, node: dict, context: dict) -> str | None:
    """Create a single artifact node. Returns the UUID or None on failure."""
    ntype = node["type"]
    data = node["data"]
    session_id = context["session_id"]
    project_id = context["project_id"]
    goal_id = data.get("goal_id") or context.get("goal_id")
    transaction_id = context.get("transaction_id")
    visibility = data.get("visibility")
    epistemic_source = data.get("epistemic_source")
    description = data.get("description")
    try:
        if ntype == "finding":
            return db.log_finding(
                project_id=project_id,
                session_id=session_id,
                finding=data["finding"],
                impact=data.get("impact", 0.5),
                goal_id=goal_id,
                subject=data.get("subject"),
                transaction_id=transaction_id,
                visibility=visibility,
                epistemic_source=epistemic_source,
                description=description,
            )
        elif ntype == "unknown":
            return db.log_unknown(
                project_id=project_id,
                session_id=session_id,
                unknown=data["unknown"],
                impact=_impact_if_a_number(data),
                goal_id=goal_id,
                subject=data.get("subject"),
                transaction_id=transaction_id,
                visibility=visibility,
                epistemic_source=epistemic_source,
                description=description,
            )
        elif ntype == "dead_end":
            return db.log_dead_end(
                project_id=project_id,
                session_id=session_id,
                approach=data["approach"],
                why_failed=data["why_failed"],
                impact=data.get("impact", 0.5),
                goal_id=goal_id,
                subject=data.get("subject"),
                transaction_id=transaction_id,
                visibility=visibility,
                epistemic_source=epistemic_source,
                description=description,
            )
        elif ntype == "mistake":
            return db.log_mistake(
                session_id=session_id,
                mistake=data["mistake"],
                why_wrong=data["why_wrong"],
                impact=_impact_if_a_number(data),
                cost_estimate=data.get("cost_estimate"),
                root_cause_vector=data.get("root_cause_vector"),
                prevention=data.get("prevention"),
                goal_id=goal_id,
                project_id=project_id,
                transaction_id=transaction_id,
                visibility=visibility,
                epistemic_source=epistemic_source,
                description=description,
            )
        elif ntype == "assumption":
            return db.log_assumption(
                project_id=project_id,
                session_id=session_id,
                assumption=data["assumption"],
                confidence=data.get("confidence", 0.5),
                domain=data.get("domain"),
                goal_id=goal_id,
                transaction_id=transaction_id,
                visibility=visibility,
                epistemic_source=epistemic_source,
                description=description,
            )
        elif ntype == "decision":
            return db.log_decision(
                project_id=project_id,
                session_id=session_id,
                choice=data["choice"],
                rationale=data["rationale"],
                alternatives=data.get("alternatives"),
                reversibility=data.get("reversibility", "exploratory"),
                confidence=data.get("confidence", 0.7),
                domain=data.get("domain"),
                goal_id=goal_id,
                transaction_id=transaction_id,
                visibility=visibility,
                epistemic_source=epistemic_source,
                description=description,
            )
        elif ntype == "source":
            # Through the same creation as --cite (pass-1 audit): the node's address is kept and a local file gets its
            # content identity. add_reference_doc stored the TITLE as the path and dropped any url.
            new_source = db.breadcrumbs.create_source(
                project_id=project_id,
                session_id=None,
                title=data.get("title", ""),
                url=data.get("source_url") or data.get("url") or data.get("path"),
                source_type="pointer",  # what the reference-doc readers select on, as add_reference_doc stored (sweep B4)
                description=data.get("description"),
                visibility=visibility,
            )
            db.breadcrumbs._attach_to_goal(new_source, goal_id)  # tied to the goal it was added for (goal cbdb24d9)
            return new_source
    except Exception as e:
        logger.warning(f"Failed to create {ntype} node '{node.get('ref')}': {e}")
    return None


def _artifact_exists(db, artifact_id: str) -> bool:
    """True iff ``artifact_id`` is a known artifact (any type) or goal id.

    Checks every table in the CANONICAL registry — which includes
    ``epistemic_sources``, and that inclusion is the whole point. This predicate
    answers *what exists?*; the deletion policy answers *what may I destroy?* They
    agree everywhere except on archived things, and a private map that answered
    both by omitting `source` made this function return False for every source id.
    A routine prune then judged every `sourced_from` edge dangling and destroyed a
    practice's only two citations while both endpoints sat on disk.

    Best-effort: a missing table degrades to "not found" for that table.
    """
    if not db.conn or not artifact_id:
        return False
    from empirica.data.artifact_fields import ARTIFACT_TABLES

    cursor = db.conn.cursor()
    for table, id_col in ARTIFACT_TABLES.values():
        try:
            cursor.execute(f"SELECT 1 FROM {table} WHERE {id_col} = ? LIMIT 1", (artifact_id,))
            if cursor.fetchone():
                return True
        except Exception as e:
            # SAY IT. This loop now includes `epistemic_sources`, and a False from
            # here makes `prune_dangling` judge an edge dangling and DELETE it —
            # which is the incident documented below. A table erroring on every
            # call would otherwise be indistinguishable from "the id is not there",
            # and the difference is whether a citation survives.
            logger.debug(f"_artifact_exists: {table} unreadable, treating as not-found: {e}")
            continue
    # `epistemic_sources` is in the loop above via the canonical registry, so the
    # hand-written special case that used to live here is gone. An ARCHIVED source
    # still EXISTS — archiving preserves the audit chain by design — and must never
    # read as a missing endpoint.
    return False


def _wire_edges(db, edges: list[dict], ref_map: dict[str, str]) -> tuple[int, list[str]]:
    """Wire edges between artifacts. Returns ``(count_wired, warnings)``.

    Each endpoint must be a freshly-created ref (present in ``ref_map``) OR an
    id that already exists in the DB. A UUID-shaped id matching no artifact is a
    DANGLING edge: it is skipped with a loud warning — never stored, never
    counted. ``_is_uuid`` (the structural validator) only checks the id's SHAPE,
    so a padded/guessed UUID would otherwise pass and land a dangling row that
    silently corrupts weave-gate connectivity and the commit-context walker
    ("accepted must mean applied-or-loudly-failed" applies to graph writes too).
    """
    wired = 0
    warnings: list[str] = []
    created_ids = set(ref_map.values())
    for i, edge in enumerate(edges):
        from_id = ref_map.get(edge["from"], edge["from"])
        to_id = ref_map.get(edge["to"], edge["to"])
        relation = edge["relation"]

        missing = []
        if from_id not in created_ids and not _artifact_exists(db, from_id):
            missing.append(f"from={from_id}")
        if to_id not in created_ids and not _artifact_exists(db, to_id):
            missing.append(f"to={to_id}")
        if missing:
            warnings.append(
                f"edge {i} ({edge['from']}->{edge['to']} {relation}): "
                f"{', '.join(missing)} matches no existing artifact — skipped (not wired)"
            )
            continue

        try:
            if not _store_edge(db, from_id, to_id, relation, edge.get("metadata")):
                warnings.append(f"edge {i} ({edge['from']}->{edge['to']} {relation}): could not be stored — not wired")
                continue
            wired += 1
            if relation == "invalidates":
                note = _supersede_target(db, from_id, to_id, edge.get("metadata"))
                if note:
                    warnings.append(note)
        except Exception as e:
            logger.debug(f"Failed to wire edge {edge}: {e}")
            warnings.append(f"edge {i}: store failed — {e}")

    return wired, warnings


#: What an `invalidates` edge may record about its target. `mistyped` is left
#: out: it says the target was never that type, which an edge cannot establish.
# Every resolution_kind the column accepts. `mistyped` was missing: re-logging a
# finding as the mistake or decision it really was, with an invalidates edge
# saying so, closed the original UNCLASSIFIED (2026-09-22, five of nineteen).
_INVALIDATION_KINDS = frozenset({"retracted", "superseded", "stale", "mistyped"})


def _supersede_target(db, from_id: str, to_id: str, metadata: dict | None = None) -> str | None:
    """An `invalidates` edge DEPRECATES its target. Returns a note, or None.

    Drawing the edge used to be inert: the overturned artifact kept
    `is_resolved = 0`, kept its full retrieval weight, and went on competing
    with the artifact that replaced it. Recording that something is superseded
    and having it still surface as current are contradictory, and only the
    author of the edge knew which was true.

    In fast iterative work this is the common case — artifacts evolve, the old
    one is not merely older but WRONG — and recency decay cannot express that:
    it only knows age. `resolve_finding` already carries the right vocabulary
    (`superseded_by` + `resolution_kind='superseded'`); nothing called it from
    the graph.

    Best-effort by design: failing to deprecate must never fail the log that
    carried the edge, so problems surface as warnings rather than exceptions.
    Only findings are handled — they are the only type with the
    `superseded_by` column today; other types keep the edge without the
    state change, which is reported rather than hidden.
    """
    try:
        cur = db.conn.cursor()
        row = cur.execute("SELECT 1 FROM project_findings WHERE id = ?", (to_id,)).fetchone()
        if not row:
            return (
                f"invalidates {to_id[:8]}: edge stored, but only findings carry `superseded_by` "
                "today — the target keeps its current retrieval weight"
            )
        # The AUTHOR says why, on the edge: metadata {"kind": ..., "reason": ...}.
        # This used to pick `superseded` every time with a bare "Superseded by
        # <id>", so an edge drawn because the target was WRONG was recorded as
        # the target having merely aged (empirica-autonomy: three load-bearing
        # findings closed that way). `invalidates` more often means "this was
        # false" than "this got older", and the vocabulary exists to tell them
        # apart. A hand-written resolution is never overwritten by this path.
        #
        # And when the author states no kind, NONE is recorded. The warning
        # below used to say "closed as superseded" while still storing that
        # guess; three practices then measured that every partly-wrong finding
        # carried `superseded`, and a fleet read of resolution_kind measured
        # house style. NULL renders as "unclassified" everywhere finding-resolve
        # already does, and can be classified later; a guess cannot be told
        # from a judgement once it is in the column.
        meta = metadata if isinstance(metadata, dict) else {}
        kind = str(meta.get("kind") or "").strip().lower()
        reason = str(meta.get("reason") or "").strip()
        stated = kind in _INVALIDATION_KINDS
        db.resolve_finding(
            to_id,
            resolution=(f"{reason} " if reason else "") + f"(invalidated by {from_id})",
            superseded_by=from_id,
            resolution_kind=kind if stated else None,
        )
        if stated and reason:
            return None
        missing = " and ".join(part for part, absent in (("kind", not stated), ("reason", not reason)) if absent)
        return (
            f"invalidates {to_id[:8]}: target closed "
            f"{'as `' + kind + '`' if stated else 'UNCLASSIFIED'} with no {missing} from you. "
            'Say which on the edge: "metadata": {"kind": "retracted", "reason": "..."} '
            f"(kinds: {', '.join(sorted(_INVALIDATION_KINDS))}). A partly wrong target is two artifacts: "
            "re-log the half that holds, then invalidate with kind superseded."
        )
    except Exception as e:  # never fail the log for a side effect
        logger.debug(f"supersede side-effect skipped ({from_id}->{to_id}): {e}")
        return f"invalidates {to_id[:8]}: edge stored but target not deprecated ({type(e).__name__})"


def _store_edge(db, from_id: str, to_id: str, relation: str, metadata: dict | None = None) -> bool:
    """Store an edge relationship; whether the link is in the table afterwards.

    Writes to the canonical `artifact_edges` table (post-migration 041) AND
    keeps the legacy data.edges JSON in the artifact's data column populated
    where one exists. Dual-write is a transitional compat layer — readers
    that haven't migrated to the edge table yet keep working. Once all
    readers use the edge table, the data.edges JSON arm can be removed.

    Edges from `assumptions` and `decisions` (which have no data column)
    used to silently drop here; now they're recorded in the edge table.
    """
    if not db.conn:
        return False

    cursor = db.conn.cursor()

    # Canonical write: artifact_edges table (works for ALL artifact types,
    # including assumptions and decisions which previously dropped edges).
    try:
        meta_json = json.dumps(metadata) if metadata else None
        cursor.execute(
            "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation, metadata) VALUES (?, ?, ?, ?)",
            (from_id, to_id, relation, meta_json),
        )
    except Exception as e:
        logger.warning(f"link {from_id[:8]} {relation} {to_id[:8]} was not stored: {e}")
        return False

    # Legacy compat: also update data.edges JSON for tables that have a data column,
    # so existing readers (e.g. UIs reading directly from finding_data) keep seeing
    # the edge until they migrate to the edge table.
    from empirica.data.artifact_fields import ARTIFACT_EDGE_DATA_COLUMNS, ARTIFACT_TABLES

    for _atype, (table, id_col) in ARTIFACT_TABLES.items():
        data_col = ARTIFACT_EDGE_DATA_COLUMNS.get(_atype)
        if not data_col:
            continue
        cursor.execute(f"SELECT {data_col} FROM {table} WHERE {id_col} = ?", (from_id,))
        row = cursor.fetchone()
        if row is not None:
            existing_data = {}
            if row[0]:
                try:
                    existing_data = json.loads(row[0])
                except (json.JSONDecodeError, TypeError):
                    pass

            edges_list = existing_data.get("edges", [])
            # Dedupe — don't append the same edge twice
            already_present = any(e.get("to") == to_id and e.get("relation") == relation for e in edges_list)
            if not already_present:
                edges_list.append({"to": to_id, "relation": relation})
                existing_data["edges"] = edges_list
                cursor.execute(
                    f"UPDATE {table} SET {data_col} = ? WHERE {id_col} = ?",
                    (json.dumps(existing_data), from_id),
                )
            db.conn.commit()
            return True

    db.conn.commit()
    return True


def _auto_embed_node(node: dict, artifact_id: str, context: dict):
    """Auto-embed a created node to Qdrant (non-fatal)."""
    try:
        from empirica.core.qdrant.memory import embed_single_memory_item

        ntype = node["type"]
        data = node["data"]

        # Build text from type-specific fields
        if ntype == "finding":
            text = data["finding"]
        elif ntype == "unknown":
            text = data["unknown"]
        elif ntype == "dead_end":
            text = f"{data['approach']}: {data['why_failed']}"
        elif ntype == "mistake":
            text = f"{data['mistake']}: {data['why_wrong']}"
        # ONE DESTINATION PER TYPE. Decisions and assumptions route to their
        # TYPED collections here, exactly as the single `decision-log` /
        # `assumption-log` verbs do — not to `memory`.
        #
        # They used to go to `memory` while the single verbs wrote typed, so the
        # destination depended on WHICH VERB a practitioner happened to use. The
        # documented default is this batch path, so the recommended way of
        # logging a decision put it somewhere different from the alternative.
        #
        # Retrieval searches BOTH (`_SEARCH_COLLECTIONS` covers memory and the
        # typed collections) and keys results by collection with no
        # cross-collection dedup — so the split did not lose retrievability, it
        # produced two half-populated buckets and, for anything written both
        # ways, a duplicate. Typed wins because the payload is strictly richer —
        # choice, rationale, alternatives, reversibility, confidence — against a
        # single concatenated `text`, and carries the higher boost.
        if ntype == "assumption":
            from empirica.core.qdrant.intent_layer import embed_assumption

            embed_assumption(
                project_id=context["project_id"],
                assumption_id=artifact_id,
                assumption=data["assumption"],
                confidence=data.get("confidence", 0.5),
                session_id=context["session_id"],
            )
            return
        if ntype == "decision":
            from empirica.core.qdrant.intent_layer import embed_decision

            embed_decision(
                project_id=context["project_id"],
                decision_id=artifact_id,
                choice=data["choice"],
                rationale=data.get("rationale", ""),
                alternatives=data.get("alternatives"),
                reversibility=data.get("reversibility") or "exploratory",
                session_id=context["session_id"],
            )
            return
        if ntype not in ("finding", "unknown", "dead_end", "mistake"):
            return

        embed_single_memory_item(
            project_id=context["project_id"],
            item_id=artifact_id,
            text=text,
            item_type=ntype,
            session_id=context["session_id"],
            impact=data.get("impact"),
        )
        if ntype == "finding":
            _ingest_finding_eidetic_like_the_single_verb(data, artifact_id, context)
    except Exception as exc:
        # Embedding is non-critical, and it is not silent: a store that stops
        # embedding reads as "nothing relevant" to every later retrieval.
        logger.warning("auto-embed of %s %s failed: %s", node.get("type"), artifact_id, exc)


def _ingest_finding_eidetic_like_the_single_verb(data: dict, artifact_id: str, context: dict) -> None:
    """ONE DESTINATION PER TYPE, the same rule as decisions above.

    `finding-log` ingests every finding into the eidetic collection at log time.
    This batch path did not, and it is the documented default: any artifact with
    an edge goes through here. So the more carefully a practice connected its
    findings, the less of them reached the surface PREFLIGHT, CHECK and
    project-bootstrap read. cortex measured it on 2026-09-21: about 40 findings
    logged that day, all batched, none in eidetic.

    The single verb's helper is reused, not copied, so the two cannot drift.
    """
    from empirica.cli.command_handlers.artifact_log_commands import _ingest_finding_eidetic

    _ingest_finding_eidetic(
        context["project_id"],
        artifact_id,
        data["finding"],
        data.get("subject"),
        data.get("impact"),
        context["session_id"],
    )


def _read_graph_input(args) -> dict | None:
    """Read, normalize, and validate graph JSON from stdin or file.

    Tolerates `id`/`node_id` as aliases for `ref` on nodes and
    `type`/`kind` as aliases for `relation` on edges. Surfaces a hint
    to `--schema` on validation failure so AIs can self-correct.
    """
    from empirica.cli.cli_utils import parse_json_safely

    if hasattr(args, "config") and args.config:
        if args.config == "-":
            raw = sys.stdin.read()
        else:
            with open(args.config) as f:
                raw = f.read()
    else:
        raw = sys.stdin.read()

    graph = parse_json_safely(raw)
    if not graph:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "Invalid JSON input",
                    "hint": "Run with --schema to see the expected input shape.",
                }
            )
        )
        return None

    graph, alias_warnings = _normalize_graph(graph)
    errors = _validate_graph(graph)
    if errors:
        print(
            json.dumps(
                {
                    "ok": False,
                    "errors": errors,
                    "hint": "Run `empirica log-artifacts --schema` for the full input shape. "
                    "Common pitfalls: nodes need 'ref' (not 'id'), edges need 'relation' "
                    "(not 'type').",
                }
            )
        )
        return None

    if alias_warnings:
        # Stash warnings on the graph so the handler can include them in
        # its success response.
        graph["_alias_warnings"] = alias_warnings

    return graph


def _resolve_graph_context(graph: dict, args, db, errors: list | None = None) -> dict | None:
    """Resolve session/project/transaction context for graph operations. On failure returns None and, when ``errors`` is
    given, appends why; it prints nothing, so the caller's one response is the only output (1.17.9 sweep: a refused goal id
    printed two JSON documents, the second one wrong)."""
    from empirica.utils.session_resolver import InstanceResolver as R

    session_id = graph.get("session_id") or getattr(args, "session_id", None)
    if not session_id:
        try:
            ctx = R.context()
            session_id = ctx.get("empirica_session_id")
        except Exception:
            pass

    project_id = graph.get("project_id") or getattr(args, "project_id", None)
    if not project_id and session_id:
        session = db.get_session(session_id)
        if session:
            project_id = session.get("project_id")

    if not session_id or not project_id:
        if errors is not None:
            errors.append("Could not resolve session_id or project_id")
        return None

    transaction_id = graph.get("transaction_id")
    if not transaction_id:
        try:
            ctx = R.context()
            transaction_id = ctx.get("transaction_id")
        except Exception:
            pass

    # goal_id was the ONE id this resolver never derived — it read the caller's
    # payload and nothing else, while session/project/transaction all fell back
    # to context. So every artifact logged via `log-artifacts` landed with
    # goal_id NULL, and circle-1 retrieval filters `goal_id IN (<active goals>)`
    # — making them invisible to goal-scoped retrieval entirely. Measured here:
    # 149 findings in 7 days, 0 attached.
    #
    # That matters more since `last_retrieved_at` shipped: an artifact no path
    # can reach accumulates retrieval_count 0, which reads identically to
    # "surfaced and ignored". Pruning on that would delete artifacts that were
    # never offered.
    #
    # Reuses the single-verb resolver rather than adding a second one — the two
    # paths disagreeing about which goal owns an artifact is the drift this
    # repo keeps producing. `log-artifacts` is also the verb the system prompt
    # tells practitioners to PREFER, so the recommended path was the broken one.
    goal_id = graph.get("goal_id")
    if goal_id:
        # A caller-named goal is resolved like a node's (unique prefix to full id, or refused): stored verbatim, a
        # prefix never matched goal-scoped retrieval, which compares full ids (graph-harvest pilot, 2026-11-18).
        from empirica.cli.command_handlers.artifact_log_commands import _canonical_goal_id

        try:
            goal_id = _canonical_goal_id(goal_id, db)
        except ValueError as e:
            if errors is not None:
                errors.append(f"goal_id: {e}")
            return None
    else:
        try:
            from empirica.cli.command_handlers.artifact_log_commands import _resolve_goal_for_artifact

            goal_id = _resolve_goal_for_artifact(
                None, session_id, db, transaction_id=transaction_id, project_id=project_id
            )
        except Exception as e:
            logger.debug(f"goal auto-link skipped: {e}")

    return {
        "session_id": session_id,
        "project_id": project_id,
        "goal_id": goal_id,
        "transaction_id": transaction_id,
        "ai_id": _session_ai_id(db, session_id),
    }


def _create_nodes(db, sorted_nodes: list[dict], context: dict) -> tuple[dict[str, str], list[str], dict[str, dict]]:
    """Create each node in order: ``(ref -> id, errors, ref -> due stamp)``. A node refused up front (an unresolvable goal,
    an impact or due date that cannot be stored) is reported by ref and not written."""
    from empirica.cli.command_handlers.artifact_log_commands import _canonical_goal_id

    ref_map: dict[str, str] = {}
    created_errors: list[str] = []
    due_report: dict[str, dict] = {}
    for node in sorted_nodes:
        node_goal = (node.get("data") or {}).get("goal_id")
        if node_goal:
            try:
                node["data"]["goal_id"] = _canonical_goal_id(node_goal, db)
            except ValueError as e:
                created_errors.append(f"Failed to create {node['type']} '{node['ref']}': {e}")
                continue
        refusal = _impact_refusal(node) or _due_refusal(node)
        if refusal:
            created_errors.append(f"Failed to create {node['type']} '{node['ref']}': {refusal}")
            continue
        artifact_id = _create_node(db, node, context)
        if not artifact_id:
            created_errors.append(f"Failed to create {node['type']} '{node['ref']}'")
            continue
        ref_map[node["ref"]] = artifact_id
        due = (node.get("data") or {}).get("due")
        if due is not None:
            from empirica.data.due import parse_due, stamp_due

            due_report[node["ref"]] = stamp_due(db.conn, node["type"], artifact_id, parse_due(str(due)))
        _store_node_git_notes(node, artifact_id, context, due_at=due_report.get(node["ref"], {}).get("due_at"))
        _auto_embed_node(node, artifact_id, context)
    return ref_map, created_errors, due_report


def log_artifacts_graph(
    graph: dict,
    *,
    session_id: str | None = None,
    project_id: str | None = None,
    transaction_id: str | None = None,
    goal_id: str | None = None,
    project_path: str | None = None,
) -> dict:
    """Pure function: log a graph batch (nodes + edges) and return the result dict.

    Daemon's POST /api/v1/artifacts/log calls this directly; CLI's
    handle_log_artifacts_command wraps it to print JSON + return exit code.

    Resolution priority for context: explicit args > graph["session_id"|...] > R.context().
    Returns: {"ok": bool, "created": {ref: id}, "nodes_created": int,
              "edges_wired": int, "errors": [str], "alias_warnings"?: [str]}
    """
    from pathlib import Path

    from empirica.data.session_database import SessionDatabase

    db_path = None
    if project_path:
        db_path = str(Path(project_path) / ".empirica" / "sessions" / "sessions.db")
    db = SessionDatabase(db_path=db_path)
    try:
        # Build a synthetic args-like object for _resolve_graph_context (reuses
        # the existing R.context() chain). Explicit args win over graph fields.
        # _resolve_graph_context reads graph["session_id"|"project_id"|"goal_id"|"transaction_id"]
        # then args fields; merge our overrides into a graph copy so it picks them up.
        from types import SimpleNamespace

        ctx_args = SimpleNamespace(session_id=session_id, project_id=project_id)
        graph_for_ctx = dict(graph)
        if session_id:
            graph_for_ctx["session_id"] = session_id
        if project_id:
            graph_for_ctx["project_id"] = project_id
        if transaction_id:
            graph_for_ctx["transaction_id"] = transaction_id
        if goal_id:
            graph_for_ctx["goal_id"] = goal_id

        context_errors: list = []
        context = _resolve_graph_context(graph_for_ctx, ctx_args, db, context_errors)
        if not context:
            return {
                "ok": False,
                "error": context_errors[0] if context_errors else "Could not resolve session_id or project_id",
            }

        nodes = [_redact_node(n) for n in graph.get("nodes", [])]
        sorted_nodes = sorted(
            nodes,
            key=lambda n: CREATION_ORDER.index(n.get("type", "finding")) if n.get("type") in CREATION_ORDER else 99,
        )

        ref_map, created_errors, due_report = _create_nodes(db, sorted_nodes, context)

        edges = graph.get("edges", [])
        edges_wired, edge_warnings = _wire_edges(db, edges, ref_map) if edges else (0, [])

        # Git notes (non-fatal)
        try:
            import subprocess

            # Receipts go to their own ref. `breadcrumbs` is the per-commit session
            # narrative and the pre-compact hook writes it with `add -f`, which
            # REPLACES — so a receipt appended here was destroyed by the next
            # compaction, and until it was, it left the note as prose with JSON
            # glued on the end: neither valid JSON nor clean text (18 of 771
            # notes on core). Nothing reads receipts from breadcrumbs.
            subprocess.run(
                ["git", "notes", "--ref=empirica/receipts", "append", "-F", "-"],
                input=json.dumps({"batch_log": len(ref_map), "edges": edges_wired}),
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except Exception:
            pass

        result = {
            "ok": True,
            "created": ref_map,
            "nodes_created": len(ref_map),
            "edges_wired": edges_wired,
            "errors": created_errors,
        }
        if due_report:
            result["due"] = due_report  # per ref: {"due_at": ...} or the note stamp_due gives for a closed row
        if edge_warnings:
            # Dangling / unstoreable edges were skipped — surface them loudly so
            # "edges_wired" can't read as silent success when it wasn't.
            result["edge_warnings"] = edge_warnings
        warnings = graph.get("_alias_warnings")
        if warnings:
            result["alias_warnings"] = warnings
        return result
    finally:
        db.close()


def handle_log_artifacts_command(args):
    """Handle log-artifacts command: batch artifact logging with graph format.

    Thin wrapper around log_artifacts_graph() — handles arg parsing, JSON I/O,
    and exit code. Pure logic lives in log_artifacts_graph() so the daemon can
    call it without subprocess overhead.
    """
    if getattr(args, "schema", False):
        return _print_schema_and_exit(LOG_ARTIFACTS_SCHEMA, "log-artifacts")
    try:
        graph = _read_graph_input(args)
        if not graph:
            return 1

        result = log_artifacts_graph(
            graph,
            session_id=getattr(args, "session_id", None),
            project_id=getattr(args, "project_id", None),
        )
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1

    except Exception as e:
        handle_cli_error(e, "Log artifacts", getattr(args, "verbose", False))
        return 1


# B1: filterable bulk resolve — enumerate OPEN artifacts by (type, project_id,
# older_than, matching) so a gardening pass resolves in one call instead of the
# direct-SQL workaround. SQLite-only, matching the per-id resolve path; the
# notes-durability question is separate (tracked as its own goal).
#
# dead_end and mistake were absent until 2026-07-31 even though migration 060 gave
# both `is_invalidated` specifically so they could be falsified. The gap blocked a
# real pass: autonomy needed to clear ~108 tool-noise dead-ends, and with no filter
# support the only route was per-id — while NO verb enumerates artifact UUIDs
# (`epistemics-list` returns vector TRAJECTORIES despite the name). So the bulk
# correction path required an input the CLI never produced. Same incompleteness
# family as the rest of this thread: the mechanism exists, the way in does not.
#
# Third element is the OPEN-state column. findings/unknowns use `is_resolved`;
# dead_ends/mistakes use `is_invalidated`, and migration 060 kept that distinct
# deliberately — a dead-end is never "done", it is either still-constraining or
# wrong. Collapsing the two would let a gardening pass mark constraints "resolved"
# and quietly return dead approaches to the option space.
# Table names are NOT repeated here — they come from the canonical registry via
# `artifact_table()`. What IS here is the pair the registry has no opinion about:
# the text column to match on, and the open-state column, which genuinely differs
# per type for the reason above.
_FILTER_TYPES = {
    "finding": ("finding", "is_resolved"),
    "unknown": ("unknown", "is_resolved"),
    "dead_end": ("approach", "is_invalidated"),
    "mistake": ("mistake", "is_invalidated"),
}


def _filter_spec(artifact_type: str) -> tuple[str, str, str] | None:
    """(table, text column, open-state column) for a filterable type, or None.

    The table comes from the canonical registry; only the two columns this module
    genuinely owns are declared locally. Keeps one name for each table in the
    codebase without flattening a distinction that matters.
    """
    from empirica.data.artifact_fields import artifact_table

    cols = _FILTER_TYPES.get(artifact_type)
    resolved = artifact_table(artifact_type)
    if cols is None or resolved is None:
        return None
    text_col, open_col = cols
    return resolved[0], text_col, open_col


def _resolve_by_filter(db, filt: dict, resolution: str, apply: bool) -> dict:
    """Enumerate OPEN artifacts matching ``filt`` and (optionally) resolve them.

    Dry-run by default (``apply=False``): returns matched count + a 10-row sample
    without mutating — mirrors goals-prune's apply/dry_run safety. ``apply=True``
    resolves via the same ``is_resolved`` flag the per-id path uses.
    """
    import time
    from datetime import datetime

    atype = filt.get("type")
    spec = _filter_spec(atype)
    if spec is None:
        return {"ok": False, "error": f"filter.type must be one of {sorted(_FILTER_TYPES)}"}
    table, textcol, openflag = spec

    where = [f"({openflag} IS NOT 1)"]
    params: list = []
    if filt.get("project_id"):
        where.append("project_id = ?")
        params.append(filt["project_id"])
    if filt.get("older_than"):
        try:
            cutoff = datetime.fromisoformat(str(filt["older_than"])).timestamp()
        except ValueError:
            return {"ok": False, "error": f"filter.older_than must be an ISO date, got {filt['older_than']!r}"}
        where.append("created_timestamp < ?")
        params.append(cutoff)
    if filt.get("matching"):
        where.append(f"{textcol} LIKE ?")
        params.append(str(filt["matching"]))
    clause = " AND ".join(where)

    cur = db.conn.cursor()
    cur.execute(
        f"SELECT id, substr({textcol}, 1, 80) FROM {table} WHERE {clause} ORDER BY created_timestamp LIMIT 5000",
        params,
    )
    rows = cur.fetchall()
    sample = [{"id": r[0], "text": r[1]} for r in rows[:10]]

    if not apply:
        return {
            "ok": True,
            "dry_run": True,
            "matched": len(rows),
            "sample": sample,
            "hint": 'dry-run — add "apply": true to resolve these',
        }

    now = time.time()
    if atype == "finding":
        cur.execute(
            f"UPDATE {table} SET is_resolved = 1, resolution = ?, resolved_timestamp = ? WHERE {clause}",
            [resolution, now, *params],
        )
    elif atype == "unknown":
        cur.execute(
            f"UPDATE {table} SET is_resolved = 1, resolved_by = ?, resolved_timestamp = ? WHERE {clause}",
            [resolution, now, *params],
        )
    else:  # dead_end | mistake — invalidation, not resolution (migration 060)
        cur.execute(
            f"UPDATE {table} SET is_invalidated = 1, invalidation_reason = ?, invalidated_at = ? WHERE {clause}",
            [resolution, now, *params],
        )
    db.conn.commit()
    # B2: persist resolution to git notes (canonical store) so a bulk garden
    # resolve survives a from-notes rebuild / multi-device sync. Full ids come
    # from the SELECT above. Best-effort + non-fatal (git may be unavailable).
    _persist_filter_resolution_to_notes(atype, [r[0] for r in rows], resolution)
    return {"ok": True, "dry_run": False, "resolved": cur.rowcount, "sample": sample}


def _persist_filter_resolution_to_notes(atype: str, ids: list, resolution: str) -> None:
    """B2: mirror a filter-mode bulk resolve into git notes, one note per id.

    Dispatch is EXPLICIT per type. The previous shape was ``if finding: ... else:
    unknown``, which was correct only while those were the sole two filter types —
    adding dead_end/mistake to _FILTER_TYPES would silently have written every
    invalidated dead-end into the UNKNOWN store, corrupting the canonical notes
    with artifacts of the wrong type. The bug would have been invisible in SQLite
    (which updates correctly) and would only have surfaced on a from-notes rebuild,
    long after the fact.

    dead_end/mistake are INVALIDATED, not resolved: their note gets a stamp
    (``_stamp_invalidation``) rather than a write into the unknown store, which
    was the mis-filing this dispatch exists to prevent.
    """
    if not ids:
        return
    try:
        if atype == "finding":
            from empirica.core.canonical.empirica_git.finding_store import GitFindingStore

            store = GitFindingStore()
            for fid in ids:
                store.resolve_finding(fid, resolution)
        elif atype == "unknown":
            from empirica.core.canonical.empirica_git.unknown_store import GitUnknownStore

            ustore = GitUnknownStore()
            for uid in ids:
                ustore.resolve_unknown(uid, resolution)
        else:  # dead_end | mistake: invalidation is a stamp on the existing note, not a resolution store
            now = time.time()
            for aid in ids:
                _stamp_invalidation(atype, aid, resolution, now)
    except Exception as e:
        logger.debug(f"git-notes bulk-resolution persist skipped ({atype}, {len(ids)} ids): {e}")


def _record_source_outcomes(db, artifact_id: str, artifact_type: str, outcome: str, item: dict | None = None) -> int:
    """Append a ``source_outcome`` event to every source this artifact cites.

    This is the feedback channel that makes source quality measurable: a source's
    relevance / accuracy / stability is evidenced by what happened to the artifacts
    citing it (spec §5, decision f5c59ec8). Without it a source can only ever be
    "registered", never "borne out".

    ATTRIBUTION IS DECLARED, NEVER INFERRED. An artifact can fail because its SOURCE
    was wrong or because the REASONING from it was wrong, and those are not
    distinguishable after the fact. Inferring blame from invalidation would
    systematically slander good sources, so ``implicated`` is only ever true when the
    caller names the source explicitly (``source_implicated``: a list of ids, or
    ``true`` to implicate every cited source). Undeclared outcomes still count toward
    relevance and stability — just not accuracy.

    Events are appended to ``epistemic_sources.lifecycle_audit_log`` (the same log
    that already carries ``repointed`` and archive events), because metrics are
    DERIVED on read, never stored: a stored score drifts from its evidence, which is
    the exact failure empirica exists to prevent.

    Fail-open: a bookkeeping write must never break the resolution that triggered it.
    Returns the number of sources annotated.
    """
    import json as _json
    import time as _time

    try:
        cursor = db.conn.cursor()
        cursor.execute(
            "SELECT to_id FROM artifact_edges WHERE from_id = ? AND relation = 'sourced_from'",
            (artifact_id,),
        )
        source_ids = [r[0] for r in cursor.fetchall()]
        if not source_ids:
            return 0

        declared = (item or {}).get("source_implicated")
        if declared is True:
            implicated_ids = set(source_ids)
        elif isinstance(declared, (list, tuple)):
            implicated_ids = {str(x) for x in declared}
        elif isinstance(declared, str):
            implicated_ids = {declared}
        else:
            implicated_ids = set()

        now = _time.time()
        annotated = 0
        for sid in source_ids:
            cursor.execute("SELECT lifecycle_audit_log FROM epistemic_sources WHERE id = ?", (sid,))
            row = cursor.fetchone()
            if not row:
                continue  # edge points at a source this DB does not hold
            try:
                log = _json.loads(row[0]) if row[0] else []
                if not isinstance(log, list):
                    log = []
            except (TypeError, ValueError):
                log = []
            log.append(
                {
                    "event": "source_outcome",
                    "at": now,
                    "artifact_id": artifact_id,
                    "artifact_type": artifact_type,
                    "outcome": outcome,
                    "implicated": sid in implicated_ids or any(sid.startswith(i) for i in implicated_ids),
                }
            )
            cursor.execute(
                "UPDATE epistemic_sources SET lifecycle_audit_log = ? WHERE id = ?",
                (_json.dumps(log), sid),
            )
            annotated += 1
        return annotated
    except Exception:
        return 0  # fail-open by design


def _dependents_safe(db, artifact_id: str) -> list:
    """Artifacts in THIS graph resting on ``artifact_id``. Best-effort, read-only.

    Batch sibling of the single-verb path in ``artifact_log_commands``. The
    batch already holds full ids (it resolves prefixes upstream), so no prefix
    expansion is needed here. Never raises: the resolution has already been
    written by the time this runs, and a reporting failure must not turn a
    completed correction into an error.
    """
    try:
        from empirica.core.derived_confidence import dependents_of

        return dependents_of(db.conn.cursor(), artifact_id)
    except Exception as e:
        # See the sibling in artifact_log_commands: a silent [] reads as
        # "no dependents", which is the exact false-clean this reports against.
        logger.debug(f"_dependents_safe({artifact_id[:8]}): {e}")
        return []


def handle_resolve_artifacts_command(args):  # noqa: C901 — batch dispatcher fan-out
    """Handle resolve-artifacts command: batch resolution of open artifacts."""
    if getattr(args, "schema", False):
        return _print_schema_and_exit(RESOLVE_ARTIFACTS_SCHEMA, "resolve-artifacts")
    try:
        from empirica.cli.cli_utils import parse_json_safely
        from empirica.data.session_database import SessionDatabase

        # Parse input
        if hasattr(args, "config") and args.config:
            if args.config == "-":
                raw = sys.stdin.read()
            else:
                with open(args.config) as f:
                    raw = f.read()
        else:
            raw = sys.stdin.read()

        resolutions = parse_json_safely(raw)
        if not resolutions:
            print(json.dumps({"ok": False, "error": "Invalid JSON input"}))
            return 1

        # Reject unrecognised top-level keys rather than no-op'ing under them.
        # A payload keyed `unknowns` instead of `resolutions` used to perform
        # nothing and return ok:true, resolved:0, errors:[] — a success receipt
        # for a no-op (GH #402). Same defect class as lesson-create's silently
        # discarded fields (7b7227a6b): the caller has no signal the call did
        # nothing, and the error message is the only surface that can teach the
        # schema, since a wrong key produces no rejection anywhere else.
        _KNOWN_TOP_KEYS = {"resolutions", "items", "filter", "resolution", "resolved_by", "apply"}
        _unknown_keys = sorted(set(resolutions) - _KNOWN_TOP_KEYS)
        if _unknown_keys and not resolutions.get("resolutions") and not resolutions.get("items"):
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": (
                            f"Unrecognised top-level key(s): {', '.join(_unknown_keys)}. "
                            f"Expected `resolutions` (per-id list) or `filter` (bulk mode). "
                            f"Accepted keys: {', '.join(sorted(_KNOWN_TOP_KEYS))}."
                        ),
                        "unknown_keys": _unknown_keys,
                    }
                )
            )
            return 1

        db = SessionDatabase()
        if not db.conn:
            print(json.dumps({"ok": False, "error": "No database connection"}))
            return 1

        # B1: filter-based bulk resolve (instead of per-id `resolutions`).
        # Enumerates OPEN artifacts matching the filter and resolves them;
        # dry-run by default. Replaces the direct-SQL a garden falls back to.
        filt = resolutions.get("filter")
        if filt:
            fres = _resolve_by_filter(
                db,
                filt,
                resolutions.get("resolution", resolutions.get("resolved_by", "bulk resolve by filter")),
                bool(resolutions.get("apply", False)),
            )
            db.close()
            print(json.dumps(fres, indent=2))
            return 0 if fres.get("ok") else 1

        resolved_count = 0
        resolved_goal_ids: list[str] = []
        # Artifacts in THIS graph resting on what the batch resolves. Collected
        # per resolved id and REPORTED, never marked — an artifact whose premise
        # was retracted is unsupported, not false, and resolution is one-way.
        dependents_seen: dict[str, list] = {}
        resolution_errors: list[str] = []
        items = resolutions.get("resolutions", resolutions.get("items", []))

        for item in items:
            artifact_type = item.get("type")
            artifact_id = item.get("id")
            resolution = item.get("resolution", item.get("resolved_by", ""))

            if not artifact_id or not artifact_type:
                resolution_errors.append("Missing 'id' or 'type' in resolution item")
                continue

            # Resolve the prefix to exactly ONE full id before any mutation.
            # Every branch below used to issue `UPDATE ... WHERE id LIKE ?` with
            # no LIMIT, so a short id resolved every matching artifact while
            # `resolved_count += 1` reported a single one. Addressing rows by
            # exact id makes each branch single-row by construction, which fixes
            # the mass-mutation and the undercount together.
            from empirica.data.artifact_fields import artifact_table as _artifact_table

            _resolved_tbl = _artifact_table(artifact_type)
            if _resolved_tbl is not None:
                _table, _id_col, _ = _resolved_tbl
                artifact_id, _id_error = resolve_id_prefix(db.conn.cursor(), _table, _id_col, artifact_id)
                if _id_error:
                    resolution_errors.append(f"{artifact_type}: {_id_error}")
                    continue

            try:
                if artifact_type == "unknown":
                    cursor = db.conn.cursor()
                    cursor.execute(
                        # Epoch seconds like every other writer: datetime('now') is a TEXT string, which SQLite orders above every
                        # REAL, so a text row satisfied `resolved_timestamp >= scope_start` in every window (migration 076).
                        "UPDATE project_unknowns SET is_resolved = 1, resolved_by = ?, resolved_timestamp = ? WHERE id = ?",
                        (resolution, time.time(), artifact_id),
                    )
                    if cursor.rowcount > 0:
                        resolved_count += 1
                        _sync_resolution_to_qdrant(db, "project_unknowns", artifact_id, None, None)
                    else:
                        resolution_errors.append(f"Unknown '{artifact_id}' not found")

                elif artifact_type == "finding":
                    # #307: resolve/supersede a finding — keep for history, drop
                    # from live retrieval. superseded_by optionally links the replacement.
                    import time as _tf

                    from empirica.data.resolution_kind import (
                        canonical_finding_id,
                        is_retraction,
                        require_resolution_kind,
                    )

                    # Refuses an unknown kind into this item's error: the single-id verb is guarded by argparse choices, the batch
                    # form was not, and a typo was stored as NULL while the batch reported success.
                    _kind = require_resolution_kind(item.get("resolution_kind"))
                    # Raises into this item's error, so one bad pointer refuses
                    # one resolution and the rest of the batch still applies.
                    _superseded_by = canonical_finding_id(db.conn.execute, item.get("superseded_by"))
                    cursor = db.conn.cursor()
                    cursor.execute(
                        "UPDATE project_findings SET is_resolved = 1, resolution = ?, "
                        "resolved_timestamp = ?, superseded_by = ?, resolution_kind = ? WHERE id = ?",
                        (resolution, _tf.time(), _superseded_by, _kind, artifact_id),
                    )
                    if cursor.rowcount > 0:
                        resolved_count += 1
                        _sync_resolution_to_qdrant(db, "project_findings", artifact_id, _kind, _superseded_by)
                        # STAMP the note; it stays ACTIVE.
                        #
                        # Resolution reached sqlite and nothing else — measured
                        # 2026-09-06, zero note references in the single or batch
                        # resolve handlers. Since `rebuild --qdrant` imports notes
                        # back INTO sqlite, an unstamped note is not a stale copy,
                        # it is a pending revert of the resolution.
                        #
                        # NOT archived, deliberately: sqlite KEEPS resolved rows,
                        # so the active ref must too. Archiving here would drop
                        # every resolved artifact out of the active graph — a
                        # second divergence in the opposite direction, and the
                        # obvious-looking mistake.
                        _stamp_note_resolution(
                            "findings",
                            artifact_id,
                            {
                                "is_resolved": True,
                                "resolution": resolution,
                                "resolution_kind": _kind,
                                "resolved_timestamp": _tf.time(),
                                "superseded_by": _superseded_by,
                            },
                        )
                        _deps = _dependents_safe(db, artifact_id)
                        if _deps:
                            dependents_seen[artifact_id] = _deps
                        # Findings already had a lifecycle; nothing ever fed it back to
                        # the sources they cite. A superseded finding says something
                        # different about its source than a confirmed one.
                        #
                        # The no-superseded_by branch used to fall through to
                        # "confirmed", which was harmless while every resolution meant
                        # "stale" — but a RETRACTED finding was never true, and telling
                        # its sources they were CONFIRMED inverts the signal exactly
                        # where it matters most. Attribution stays declared, not
                        # inferred (see this function's docstring): "retracted" records
                        # what happened to the artifact, and still leaves `implicated`
                        # for the caller to name.
                        if _kind == "mistyped":
                            # Filed under the wrong TYPE, not wrong about the world: the sources it cites were not misleading,
                            # so it must not score as a retraction against them (the artifact still moved, which sanctify
                            # counts for stability).
                            _outcome = "mistyped"
                        elif is_retraction(_kind):
                            _outcome = "retracted"
                        elif item.get("superseded_by"):
                            _outcome = "superseded"
                        else:
                            _outcome = "confirmed"
                        _record_source_outcomes(db, artifact_id, "finding", _outcome, item)
                    else:
                        resolution_errors.append(f"Finding '{artifact_id}' not found")

                elif artifact_type == "assumption":
                    # This branch targeted `project_assumptions.assumption_id` with
                    # `is_verified`/`verified_by` — a table, a key and two columns that
                    # have never existed. The real table is `assumptions(id)` and it
                    # carries a three-valued `status` CHECK'd to
                    # unverified|verified|falsified. So assumptions were unresolvable
                    # through the batch path for its whole life: every call raised
                    # "no such table". Loud rather than silent, which is why it survived
                    # unnoticed — nothing in the graph looked wrong, the verb just
                    # always failed.
                    #
                    # `verified` is the load-bearing distinction here, and it is the
                    # same one migration 061 adds for findings: an assumption that was
                    # BORNE OUT and one that was FALSIFIED are opposite epistemic
                    # events, and collapsing them loses exactly the signal assumptions
                    # exist to provide. Absent an explicit `verified`, default to
                    # falsified: a resolved-but-unstated assumption is far more often
                    # one that did not hold, and silently recording it as verified
                    # would manufacture confirmation.
                    import time as _ta

                    _verified = item.get("verified")
                    _status = "verified" if _verified is True else "falsified"
                    if item.get("status") is not None and item.get("status") != "expired":
                        # Only expired is read from `status`; anything else used to fall through to falsified, recording the
                        # opposite of a `"status": "verified"` (1.16.1 sweep). verified/falsified come from `verified`.
                        resolution_errors.append(
                            f"Assumption '{artifact_id}': status {item.get('status')!r} is not accepted; use "
                            '"verified": true/false, or "status": "expired"'
                        )
                        continue
                    if item.get("status") == "expired":
                        # Nobody checked it before its subject went away: neither borne out nor refuted (goal 148d3199).
                        _status = "expired"
                    cursor = db.conn.cursor()
                    cursor.execute(
                        "UPDATE assumptions SET status = ?, resolution_finding_id = ?, "
                        "resolved_timestamp = ? WHERE id = ?",
                        (
                            _status,
                            item.get("resolution_finding_id") or item.get("superseded_by"),
                            _ta.time(),
                            artifact_id,
                        ),
                    )
                    if cursor.rowcount > 0:
                        resolved_count += 1
                        # The note records the outcome too, or a rebuild cannot tell it from an open one (1e885685).
                        from empirica.core.canonical.empirica_git.due_note import restamp_assumption

                        restamp_assumption(db.conn, artifact_id)
                    else:
                        resolution_errors.append(f"Assumption '{artifact_id}' not found")

                elif artifact_type == "goal":
                    reason = item.get("reason", resolution)
                    cursor = db.conn.cursor()
                    # Goals table: 'goals' with primary key 'id'.
                    # Set both is_completed (canonical) and status (text), and
                    # record completed_timestamp + completion reason in goal_data.
                    import time as _time

                    cursor.execute(
                        "SELECT goal_data FROM goals WHERE id = ?",
                        (artifact_id,),
                    )
                    row = cursor.fetchone()
                    if not row:
                        resolution_errors.append(f"Goal '{artifact_id}' not found")
                    else:
                        try:
                            gd = json.loads(row[0]) if row[0] else {}
                        except (json.JSONDecodeError, TypeError):
                            gd = {}
                        gd["completed_reason"] = reason
                        from empirica.data import goal_status_events as _gse

                        _mark = _gse.event_mark(cursor.connection)
                        cursor.execute(
                            "UPDATE goals SET is_completed = 1, status = 'completed', "
                            "completed_timestamp = ?, goal_data = ? WHERE id = ?",
                            (_time.time(), json.dumps(gd), artifact_id),
                        )
                        if cursor.rowcount > 0:
                            resolved_count += 1
                            resolved_goal_ids.append(artifact_id)
                            # The transaction onto the completion the trigger recorded (migration 087); committed with
                            # the batch.
                            _gse.stamp(cursor.connection, artifact_id, _mark, to_status="completed")
                        else:
                            resolution_errors.append(f"Goal '{artifact_id}' update failed")

                elif artifact_type in ("dead_end", "mistake"):
                    # Invalidate a permanent-constraint artifact — the transition that
                    # did not exist before migration 060. A dead-end says "approach X
                    # failed" and a mistake says "prevention Z"; both steer future
                    # sessions away from something, and nothing ever retries them, so
                    # a wrong one was previously unfalsifiable by construction.
                    #
                    # ONE shape for both: "the prevention no longer applies" and "it
                    # was wrong" both mean NOT ACTIONABLE (spec §8.3). Re-derive
                    # afterwards if the constraint is still pertinent.
                    import time as _time

                    table = "project_dead_ends" if artifact_type == "dead_end" else "mistakes_made"
                    actor = item.get("invalidated_by") or item.get("resolved_by") or "resolve-artifacts"
                    ts = _time.time()
                    cursor = db.conn.cursor()
                    cursor.execute(
                        f"UPDATE {table} SET is_invalidated = 1, invalidated_at = ?, "
                        f"invalidated_by = ?, invalidation_reason = ?, last_revisited_at = ? WHERE id = ?",
                        (ts, actor, resolution or "invalidated", ts, artifact_id),
                    )
                    if cursor.rowcount > 0:
                        resolved_count += 1
                        # The note learns it too, or a from-notes rebuild re-creates the row valid.
                        _stamp_invalidation(artifact_type, artifact_id, resolution or "invalidated", ts, actor)
                        _record_source_outcomes(db, artifact_id, artifact_type, "invalidated", item)
                    else:
                        resolution_errors.append(f"{artifact_type} '{artifact_id}' not found")

                elif artifact_type == "decision":
                    # Assess a decision against what actually happened. The columns
                    # have existed since the schema was designed and NOTHING wrote
                    # them — 0 of 486 decisions had ever been assessed. Reversibility
                    # was recorded at decision time; consequence never was.
                    import time as _time

                    outcome = item.get("outcome")
                    if outcome not in ("upheld", "reversed", "mixed"):
                        resolution_errors.append(
                            f"Decision '{artifact_id}' needs outcome=upheld|reversed|mixed (got {outcome!r})"
                        )
                    else:
                        # regret is SELF-ASSESSED 0-1 (spec §8.2) — deriving it from
                        # outcome x reversibility would be an asserted number wearing
                        # the costume of a measurement.
                        regret = item.get("regret", item.get("regret_score"))
                        try:
                            regret = None if regret is None else max(0.0, min(1.0, float(regret)))
                        except (TypeError, ValueError):
                            regret = None
                        cursor = db.conn.cursor()
                        cursor.execute(
                            "UPDATE decisions SET outcome = ?, outcome_assessed_at = ?, "
                            "regret_score = COALESCE(?, regret_score) WHERE id = ?",
                            (outcome, _time.time(), regret, artifact_id),
                        )
                        if cursor.rowcount > 0:
                            resolved_count += 1
                            # The note records the assessment too, or a rebuild cannot tell it from an open one (25f4ab9a).
                            from empirica.core.canonical.empirica_git.due_note import restamp_decision

                            restamp_decision(db.conn, artifact_id)
                            _record_source_outcomes(
                                db,
                                artifact_id,
                                "decision",
                                "confirmed" if outcome == "upheld" else "invalidated",
                                item,
                            )
                        else:
                            resolution_errors.append(f"Decision '{artifact_id}' not found")

                elif artifact_type == "lesson":
                    # A lesson has ONE resolution: superseded by a named successor.
                    # `lesson-create --supersedes` writes that edge, but only at
                    # create time and for one id, so a revision published before the
                    # flag existed could never be retired afterwards (cortex,
                    # prop_6cfjxruyona7ndpcksdvdsiyrm: v1.0 served beside v3.0).
                    # Same edge, same writer; no `stale`/`retracted` here, because a
                    # lesson that is wrong is replaced, never closed without one.
                    successor = str(item.get("superseded_by") or "").strip()
                    if not successor:
                        resolution_errors.append(
                            f"Lesson '{artifact_id}' needs superseded_by=<id of the lesson that replaces it> "
                            "— a lesson is retired only by a named successor"
                        )
                    else:
                        from empirica.cli.command_handlers.lesson_commands import _wire_supersession
                        from empirica.core.lessons import get_lesson_storage

                        storage = get_lesson_storage()
                        if storage.get_lesson(successor) is None:
                            resolution_errors.append(
                                f"Lesson '{artifact_id}': no successor lesson with id {successor!r} — no edge written"
                            )
                        else:
                            written, err = _wire_supersession(storage, successor, str(artifact_id))
                            if written:
                                resolved_count += 1
                            else:
                                resolution_errors.append(f"Lesson '{artifact_id}': {err}")

                else:
                    resolution_errors.append(f"Unsupported resolution type: '{artifact_type}'")

            except Exception as e:
                resolution_errors.append(f"Error resolving {artifact_type} '{artifact_id}': {e}")

        db.conn.commit()
        # A goal closed here must reach its git note too, or a from-notes rebuild brings it back open.
        from empirica.core.canonical.empirica_git.goal_note_state import restamp_goal_note

        for goal_id in resolved_goal_ids:
            restamp_goal_note(db.conn, goal_id, "completed")
        db.close()

        result = {
            "ok": True,
            "resolved": resolved_count,
            "errors": resolution_errors,
        }
        if dependents_seen:
            result["dependents"] = dependents_seen
            result["dependents_note"] = (
                f"{sum(len(v) for v in dependents_seen.values())} artifact(s) in this graph rest on "
                "what you just resolved. They are NOT automatically wrong — they are now unsupported, "
                "which is a different thing, and only you can tell which each one is. Nothing was changed."
            )
        print(json.dumps(result, indent=2))
        return 0

    except Exception as e:
        handle_cli_error(e, "Resolve artifacts", getattr(args, "verbose", False))
        return 1


# The type map lives in `empirica/data/artifact_fields.py` and nowhere else.
#
# A private seven-entry copy stood here — missing `source`, which the canonical
# registry has carried for as long as the verb has existed — while
# `update-artifacts`, IN THIS FILE, already imported the canonical one. So
# `delete-artifacts` refused `source` outright and answered *Unknown artifact
# type* for `lesson`, a type the registry names on purpose. Reported by
# mesh-support, measured on installed 1.13.27; David's read is the right frame:
# a knowledge graph should already know its types.


def _delete_from_qdrant(artifact_id: str, project_id: str) -> dict[str, str]:
    """Remove an artifact's vector from every collection that mirrors it.

    Returns a per-collection report — ``deleted``, ``absent``, ``unavailable``
    or ``error: ...`` — so a failure degrades the caller's receipt instead of
    disappearing. It used to return nothing and swallow everything, which is how
    a delete that removed no vector at all still reported success (#412).

    An artifact is mirrored in BOTH ``_memory`` and ``_eidetic``; deleting only
    the former left the fact semantically retrievable after the operator had
    been told it was gone.
    """
    try:
        from empirica.core.qdrant.collections import _eidetic_collection, _memory_collection
        from empirica.core.qdrant.connection import _get_qdrant_client
        from empirica.core.qdrant.point_ids import artifact_point_id
    except ImportError as e:
        return {"memory": f"error: {e}", "eidetic": f"error: {e}"}

    mirrors = {
        "memory": _memory_collection(project_id),
        "eidetic": _eidetic_collection(project_id),
    }

    client = _get_qdrant_client()
    if not client:
        return dict.fromkeys(mirrors, "unavailable")

    point_id = artifact_point_id(artifact_id)
    report: dict[str, str] = {}

    for label, collection in mirrors.items():
        # Qdrant answers a delete of a point that was never there with
        # `status: completed`, so "the call succeeded" proves nothing. Read
        # first and report `absent` honestly — that distinction is the whole
        # reason the original defect was invisible.
        try:
            existing = client.retrieve(collection_name=collection, ids=[point_id])
        except Exception as e:
            logger.warning(f"_delete_from_qdrant: retrieve failed for {collection}: {e}")
            report[label] = f"error: {e}"
            continue

        if not existing:
            report[label] = "absent"
            continue

        try:
            client.delete(collection_name=collection, points_selector=[point_id])
            report[label] = "deleted"
        except Exception as e:
            logger.warning(f"_delete_from_qdrant: delete failed for {collection}: {e}")
            report[label] = f"error: {e}"

    return report


def _log_deletion_decision(cursor, project_id: str, session_id: str, choice: str, rationale: str) -> str:
    """Write the audit row `delete-artifacts` has always promised.

    The previous statement inserted into ``project_decisions`` — a table name
    that appears nowhere else in the schema — using a ``decision_id`` column and
    a ``datetime('now')`` string. The real table is ``decisions`` (``id``,
    ``created_timestamp REAL``), so every insert raised and was swallowed.

    Returns ``recorded`` or ``error: ...``; never raises.
    """
    try:
        decision_id = str(uuid.uuid4())
        cursor.execute(
            "INSERT INTO decisions "
            "(id, project_id, session_id, choice, rationale, reversibility, created_timestamp, visibility) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                decision_id,
                project_id,
                session_id,
                choice,
                rationale,
                "committal",
                time.time(),
                "local",
            ),
        )
        # Its note too, or a rebuild drops the receipt of the very deletion it audits (1.16.x, goal a34eef6d).
        try:
            from empirica.core.canonical.empirica_git.decision_store import GitDecisionStore
            from empirica.core.canonical.empirica_git.goal_note_state import _project_root

            root = _project_root(cursor.connection)
            if not root:  # a database outside any project: never fall back to the cwd's repo
                return "recorded"
            GitDecisionStore(workspace_root=root).store_decision(
                decision_id=decision_id,
                project_id=project_id or "",
                session_id=session_id or "",
                ai_id="delete-artifacts",
                choice=choice,
                rationale=rationale,
                reversibility="committal",
            )
        except Exception as e:
            logger.warning(f"_log_deletion_decision: audit note not written: {e}")
        return "recorded"
    except Exception as e:
        logger.warning(f"_log_deletion_decision: audit row not written: {e}")
        return f"error: {e}"


_REFLEX_KEYS = {"phantom_checks"}

#: A phantom CHECK row: the auto-checkpoint's, not a CHECK someone submitted. `auto_checkpoint` is only ever written
#: into reflex_data by that path, and the real CHECK it shadowed carries reasoning, so the three conditions together
#: name it. json_valid guards the extract: json_extract raises on malformed JSON, and one bad row must not fail the
#: whole purge (SQLite does not promise to evaluate an AND left to right, hence the CASE).
_PHANTOM_CHECK_WHERE = (
    "phase = 'CHECK' AND (reasoning IS NULL OR reasoning = '') "
    "AND CASE WHEN json_valid(reflex_data) THEN json_extract(reflex_data, '$.auto_checkpoint') END = 1"
)


def _process_reflex_deletions(cursor, spec: object, dry_run: bool) -> tuple[int, list[dict], list[str]]:
    """Remove (or preview removing) phantom CHECK rows from this practice's reflexes table.

    Returns ``(removed, items, errors)``. Only `phantom_checks` exists; an unknown key is an error, since a switch
    the verb silently ignored reads exactly like a successful preview. The caller commits.
    """
    if not isinstance(spec, dict):
        return 0, [], ['`reflexes` must be an object, e.g. {"phantom_checks": true}']
    unknown = sorted(set(spec) - _REFLEX_KEYS)
    if unknown:
        return (
            0,
            [],
            [f"Unrecognised key(s) in `reflexes`: {', '.join(unknown)}. Accepted: {', '.join(sorted(_REFLEX_KEYS))}."],
        )
    if not spec.get("phantom_checks"):
        return 0, [], []
    try:
        rows = cursor.execute(
            f"SELECT id, session_id, timestamp FROM reflexes WHERE {_PHANTOM_CHECK_WHERE} ORDER BY timestamp"
        ).fetchall()
    except Exception as e:
        return 0, [], [f"phantom_checks query failed: {e}"]
    from datetime import datetime

    items = []
    for rid, session_id, ts in rows:
        try:
            at = datetime.fromtimestamp(float(ts)).isoformat(timespec="seconds")
        except (TypeError, ValueError, OverflowError, OSError):
            at = str(ts)
        items.append(
            {
                "type": "reflex",
                "id": rid,
                "session_id": session_id,
                "at": at,
                "action": "would_delete" if dry_run else "deleted",
            }
        )
    if dry_run or not rows:
        return 0, items, []
    ids = [r[0] for r in rows]
    cursor.execute(f"DELETE FROM reflexes WHERE id IN ({','.join('?' * len(ids))})", ids)
    return cursor.rowcount, items, []


def _read_deletion_input(args) -> dict | None:
    """Read and validate deletion JSON from stdin or file."""
    from empirica.cli.cli_utils import parse_json_safely

    if hasattr(args, "config") and args.config:
        if args.config == "-":
            raw = sys.stdin.read()
        else:
            with open(args.config) as f:
                raw = f.read()
    else:
        raw = sys.stdin.read()

    data = parse_json_safely(raw)
    if not data:
        print(json.dumps({"ok": False, "error": "Invalid JSON input"}))
        return None

    items = data.get("deletions", data.get("items", []))
    if not items and not data.get("edges") and not data.get("prune_dangling") and not data.get("reflexes"):
        print(json.dumps({"ok": False, "error": "No deletions, edges, prune_dangling or reflexes specified"}))
        return None

    return data


def _stamp_note_resolution(
    artifact_type: str, artifact_id: str, resolution: dict, project_path: str | None = None
) -> bool:
    """Mirror a sqlite resolution into the ACTIVE note. Non-fatal, but LOUD on failure.

    The counterpart to `_delete_artifact_git_notes`: delete archives, resolve
    stamps. Both exist because notes are the canonical log and `rebuild --qdrant`
    imports them back into sqlite — so a note that disagrees with sqlite is a
    pending revert, not a stale copy.
    """
    from empirica.core.canonical.empirica_git.note_lifecycle import stamp_resolution

    out = stamp_resolution(artifact_type, artifact_id, resolution, project_path)
    if not out["stamped"] and out["reason"] != "not_present":
        logger.warning(
            f"note resolution stamp failed for {artifact_type}/{artifact_id}: {out['reason']} — "
            "sqlite and notes now DISAGREE for this artifact; a rebuild would revert it"
        )
    return bool(out["stamped"])


def _stamp_invalidation(
    artifact_type: str,
    artifact_id: str,
    reason: str,
    invalidated_at: float,
    actor: str | None = None,
    project_path: str | None = None,
) -> bool:
    """Mirror a dead-end or mistake INVALIDATION into its ACTIVE note.

    Invalidation set ``is_invalidated`` in sqlite and nothing else, so a from-notes rebuild re-created the row valid
    (prop_bxjntibm defect 4): the practice was steered away from an approach it had already found wrong. The note keeps its
    claim text and stays active, exactly as a resolved finding's does; ``_rebuild_apply_resolution`` reads the stamp back.
    """
    from empirica.data.artifact_fields import ARTIFACT_NOTE_NAMESPACES

    namespace = ARTIFACT_NOTE_NAMESPACES.get(artifact_type, artifact_type)
    return _stamp_note_resolution(
        namespace,
        artifact_id,
        {
            "is_invalidated": True,
            "invalidation_reason": reason,
            "invalidated_at": invalidated_at,
            "invalidated_by": actor,
        },
        project_path,
    )


def _delete_artifact_git_notes(artifact_type: str, artifact_id: str, project_path: str | None = None) -> bool:
    """ARCHIVE the artifact's git note — move it out of the active namespace.

    Closes the documented delete-git-notes gap: previously only sqlite + Qdrant
    were cleaned on artifact delete, leaving stale notes that re-surfaced in
    cross-session searches and `commit-context` output. That fix DESTROYED the
    note; this one moves it to refs/notes/empirica-archive/ so the active ref
    mirrors sqlite while the journey survives.

    project_path: optional project root to run git inside. Falls back to CWD.
    Returns True on success, False on any failure (non-fatal).
    """
    # ARCHIVE, do not destroy. `git update-ref -d` removed the note outright,
    # which cleared the active graph correctly and took the journey with it.
    # David's requirement (2026-09-06): the active ref must read correct while
    # the journey is never lost. The note moves to refs/notes/empirica-archive/…
    # instead, copy-then-delete with the copy checked first.
    from empirica.core.canonical.empirica_git.note_lifecycle import archive_note
    from empirica.data.artifact_fields import ARTIFACT_NOTE_NAMESPACES

    # The note lives under the PLURAL namespace (refs/notes/empirica/dead_ends/<id>) and the verb's item type is singular
    # (`dead_end`). The singular was passed straight through, so the lookup read a ref that never exists, reported
    # `not_present`, and every delete left its note behind, silently. (Found 2026-10-05 when nine deleted rows still had
    # notes holding a credential.)
    result = archive_note(ARTIFACT_NOTE_NAMESPACES.get(artifact_type, artifact_type), artifact_id, project_path)
    if not result["archived"] and result["reason"] != "not_present":
        # Say so. A silent False here is what let notes and sqlite drift.
        logger.warning(f"note archive failed for {artifact_type}/{artifact_id}: {result['reason']}")
    return bool(result["archived"])


def _delete_artifact_edges(cursor, artifact_id: str) -> int:
    """Remove all edges (incoming and outgoing) for an artifact from artifact_edges.

    Cascade-on-delete: when an artifact is deleted, dangling edges that reference
    it become invalid. Clean them up at the same point (DELETE handler).
    Returns the number of edge rows removed.
    """
    try:
        from empirica.core.canonical.empirica_git.graph_note_export import edge_sources_touching, mark_edges_dirty

        touched = edge_sources_touching(cursor.connection, artifact_id)
        cursor.execute(
            "DELETE FROM artifact_edges WHERE from_id = ? OR to_id = ?",
            (artifact_id, artifact_id),
        )
        removed = cursor.rowcount
        if removed:
            mark_edges_dirty(cursor.connection, touched)  # their notes are rewritten at the next export (goal b29f37b0)
        return removed
    except Exception as e:
        logger.debug(f"_delete_artifact_edges: failed for {artifact_id}: {e}")
        return 0


def _delete_foreign_lesson(lesson_id: str, dry_run: bool) -> dict:
    """Delete one lesson through its own store, honoring dry-run.

    The store's `delete_lesson` reads each layer before deleting and reports
    deleted / absent / unavailable per layer — a delete of nothing cannot report
    as a cleanup (#413's lesson, applied to lessons themselves).
    """
    try:
        from empirica.core.lessons import get_lesson_storage

        storage = get_lesson_storage()
        existing = storage.get_lesson(lesson_id, layer="warm")
        if existing is None:
            return {"error": f"lesson: no lesson with id {lesson_id!r} in the warm layer"}
        name = getattr(existing, "name", None) or "<unnamed>"
        if dry_run:
            return {"type": "lesson", "id": lesson_id, "action": "would_delete", "name": name}
        result = storage.delete_lesson(lesson_id)
        return {"type": "lesson", "id": lesson_id, "action": "deleted", "name": name, "layers": result["layers"]}
    except Exception as e:
        return {"error": f"lesson {lesson_id[:8]}: {e}"}


def _delete_single_artifact(
    cursor, item: dict, project_id: str | None, dry_run: bool, project_path: str | None = None
) -> dict | None:
    """Delete a single artifact across all three storage layers.

    sqlite (artifact row) + sqlite (artifact_edges cascade) + Qdrant (vector point)
    + git notes (breadcrumb ref). Returns result dict or None on error.

    project_path is used to scope git-notes cleanup; falls back to CWD if None.
    """
    artifact_type = item.get("type")
    artifact_id = item.get("id")

    if not artifact_id or not artifact_type:
        return {"error": "Missing 'id' or 'type' in deletion item"}

    from empirica.data.artifact_fields import (
        ARTIFACT_TABLES,
        DELETABLE_TYPES,
        FOREIGN_STORE_TYPES,
        NON_DELETABLE_REASON,
        artifact_table,
    )

    if artifact_type in ARTIFACT_TABLES and artifact_type not in DELETABLE_TYPES:
        # Known, stored here, and deliberately not destroyable. The old code
        # expressed this by leaving the type out of a private map, which made the
        # refusal indistinguishable from a typo — and made the same map answer
        # "what exists?" wrongly, which cost a practice its citation edges.
        return {"error": f"'{artifact_type}' cannot be deleted: {NON_DELETABLE_REASON[artifact_type]}"}

    resolved = artifact_table(artifact_type)
    if resolved is None:
        # Distinguish "we do not keep that here" from "we have never heard of
        # it". Answering the first with the second is what sent a practitioner
        # looking for a typo in a type the registry declares.
        if artifact_type in FOREIGN_STORE_TYPES:
            # `lesson` routes to the lesson store — for TEST NOISE only (David's
            # ruling 2026-09-04: rows that never carried a claim may be deleted).
            # A lesson that is WRONG is still SUPERSEDED, never deleted —
            # `lesson-create --supersedes <id>` retires it while keeping the
            # record — and the dry-run receipt is where an operator makes that
            # judgment, same safety model as every other delete.
            if artifact_type == "lesson":
                return _delete_foreign_lesson(artifact_id, dry_run)
            return {"error": (f"'{artifact_type}' is not stored in this database and no deleter is wired for it.")}
        return {
            "error": (
                f"Unknown artifact type: '{artifact_type}'. Known: {', '.join(sorted(ARTIFACT_TABLES))}"
                f"; stored elsewhere: {', '.join(sorted(FOREIGN_STORE_TYPES))}"
            )
        }

    table, id_col, _data_col = resolved

    # Deletion is the one lever with no history to recover from, so an ambiguous
    # or too-short prefix must refuse rather than take whichever row came first.
    full_id, id_error = resolve_id_prefix(cursor, table, id_col, artifact_id)
    if id_error:
        return {"error": f"{artifact_type}: {id_error}"}

    if dry_run:
        return {"type": artifact_type, "id": full_id, "action": "would_delete"}

    # Layer 1: sqlite — artifact row
    cursor.execute(f"DELETE FROM {table} WHERE {id_col} = ?", (full_id,))
    # Layer 1b: sqlite — cascade-clean dangling edges in artifact_edges
    edges_removed = _delete_artifact_edges(cursor, full_id)
    # Committed before the layers below, which cannot be undone: with one commit at the end of a batch, a failure on a
    # later item rolled this row back while its vector point and note were already gone (1.16.x, goal 7a8677da).
    cursor.connection.commit()

    layer_errors: dict[str, str] = {}
    # Layer 2: Qdrant — vector points (memory + eidetic mirrors)
    try:
        qdrant_report = _delete_from_qdrant(full_id, project_id) if project_id else {}
    except Exception as e:  # the row is gone either way: name the layer that failed rather than abandon the batch
        qdrant_report = {}
        layer_errors["qdrant"] = f"{type(e).__name__}: {e}"
    # Layer 3: git notes — breadcrumb ref (closes the documented gap)
    try:
        git_notes_cleaned = _delete_artifact_git_notes(artifact_type, full_id, project_path)
    except Exception as e:
        git_notes_cleaned = False
        layer_errors["git_notes"] = f"{type(e).__name__}: {e}"

    out = {
        "type": artifact_type,
        "id": full_id,
        "action": "deleted",
        "edges_removed": edges_removed,
        "git_notes_cleaned": git_notes_cleaned,
        # Per-collection outcome. The receipt used to claim a three-layer delete
        # while reporting only on the sqlite one (#412).
        "qdrant": qdrant_report,
    }
    if layer_errors:
        out["layer_errors"] = layer_errors
    return out


def _resolve_dangling_endpoints(db, frm, to, frm_ok, to_ok, resolver):
    """Resolve a dangling edge's missing endpoints. Returns (new_frm, new_to, recoverable).

    ``recoverable`` is True only when a resolver is available AND every missing
    endpoint resolved to a real artifact id. An endpoint already present (``*_ok``)
    is kept as-is.
    """
    new_frm, new_to, recoverable = frm, to, bool(resolver)
    if resolver:
        if not frm_ok:
            r, _ = resolver(db, frm)
            new_frm = r if r else frm
            recoverable = recoverable and bool(r)
        if not to_ok:
            r, _ = resolver(db, to)
            new_to = r if r else to
            recoverable = recoverable and bool(r)
    return new_frm, new_to, recoverable


def _sweep_dangling_edges(db, cursor, repair: bool, dry_run: bool) -> tuple[int, int, list[dict], list[str]]:
    """Repair-before-prune sweep of ``artifact_edges``. Returns (removed, repaired, items, errors).

    Reuses the inline path's resolver (#269) via lazy import — both cross-module
    imports are lazy, so there's no circular import at load, and it keeps ONE
    prefix resolver rather than a second, drift-prone copy.
    """
    removed = repaired = 0
    items: list[dict] = []
    errors: list[str] = []
    resolver = None
    if repair:
        try:
            from empirica.cli.command_handlers.artifact_log_commands import _resolve_edge_target as resolver
        except Exception:
            resolver = None
    try:
        cursor.execute("SELECT DISTINCT from_id, to_id, relation FROM artifact_edges")
        for frm, to, rel in cursor.fetchall():
            frm_ok, to_ok = _artifact_exists(db, frm), _artifact_exists(db, to)
            if frm_ok and to_ok:
                continue
            missing = ([f"from={frm}"] if not frm_ok else []) + ([f"to={to}"] if not to_ok else [])
            new_frm, new_to, recoverable = _resolve_dangling_endpoints(db, frm, to, frm_ok, to_ok, resolver)

            if recoverable and (new_frm != frm or new_to != to):
                if dry_run:
                    items.append(
                        {
                            "action": "would_repair_dangling",
                            "from": frm,
                            "to": to,
                            "relation": rel,
                            "rewire_to": {"from": new_frm, "to": new_to},
                        }
                    )
                else:
                    cursor.execute(
                        "DELETE FROM artifact_edges WHERE from_id = ? AND to_id = ? AND relation = ?", (frm, to, rel)
                    )
                    cursor.execute(
                        "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, ?)",
                        (new_frm, new_to, rel),
                    )
                    from empirica.core.canonical.empirica_git.graph_note_export import mark_edges_dirty

                    mark_edges_dirty(cursor.connection, [frm, new_frm])
                    repaired += 1
                    items.append(
                        {
                            "action": "repaired_dangling",
                            "from": frm,
                            "to": to,
                            "relation": rel,
                            "rewired_to": {"from": new_frm, "to": new_to},
                        }
                    )
                continue

            if dry_run:
                items.append(
                    {"action": "would_prune_dangling", "from": frm, "to": to, "relation": rel, "missing": missing}
                )
            else:
                cursor.execute(
                    "DELETE FROM artifact_edges WHERE from_id = ? AND to_id = ? AND relation = ?", (frm, to, rel)
                )
                removed += cursor.rowcount
                from empirica.core.canonical.empirica_git.graph_note_export import mark_edges_dirty

                mark_edges_dirty(cursor.connection, [frm])
                items.append({"action": "pruned_dangling", "from": frm, "to": to, "relation": rel, "missing": missing})
    except Exception as e:
        errors.append(f"prune_dangling failed: {e}")
    return removed, repaired, items, errors


def _process_edge_deletions(db, data: dict, dry_run: bool) -> tuple[int, int, list[dict], list[str]]:
    """Delete specific edges and/or prune/repair dangling edges.

    Returns ``(removed, repaired, items, errors)``.

    - ``data["edges"]`` — ``[{from, to, relation?}]``. A specific edge delete;
      omit ``relation`` to remove ALL relations between ``from`` and ``to``.
    - ``data["prune_dangling"]`` — when truthy, act on every ``artifact_edges``
      row whose ``from_id`` OR ``to_id`` matches no existing artifact. Default is
      REPAIR-BEFORE-PRUNE: a dangling endpoint that resolves to a real artifact
      (e.g. a short prefix) is REWIRED to the full id; only the truly
      unrecoverable is deleted. Pass ``data["repair"] = false`` to force pure
      prune (delete every dangling row — the raw #270 behavior).

    ``dry_run`` reports would-* rows without mutating (delete-artifacts is
    dry-run by default). The caller commits.
    """
    removed = 0
    repaired = 0
    items: list[dict] = []
    errors: list[str] = []
    if not db.conn:
        return 0, 0, items, ["No database connection"]
    cursor = db.conn.cursor()

    # 1. Specific edge deletions.
    for spec in data.get("edges") or []:
        frm, to, rel = spec.get("from"), spec.get("to"), spec.get("relation")
        if not frm or not to:
            errors.append(f"edge spec missing 'from' or 'to': {spec}")
            continue
        where, params = "from_id = ? AND to_id = ?", [frm, to]
        if rel:
            where += " AND relation = ?"
            params.append(rel)
        try:
            cursor.execute(f"SELECT COUNT(*) FROM artifact_edges WHERE {where}", params)
            match = cursor.fetchone()[0]
            if match == 0:
                errors.append(f"no edge matches {frm}->{to}" + (f" ({rel})" if rel else ""))
                continue
            if dry_run:
                items.append({"action": "would_delete_edge", "from": frm, "to": to, "relation": rel, "count": match})
            else:
                cursor.execute(f"DELETE FROM artifact_edges WHERE {where}", params)
                removed += cursor.rowcount
                from empirica.core.canonical.empirica_git.graph_note_export import mark_edges_dirty

                mark_edges_dirty(cursor.connection, [frm])
                items.append(
                    {"action": "deleted_edge", "from": frm, "to": to, "relation": rel, "count": cursor.rowcount}
                )
        except Exception as e:
            errors.append(f"edge delete failed {frm}->{to}: {e}")

    # 2. Dangling sweep — repair-before-prune (safe default).
    if data.get("prune_dangling"):
        d_removed, d_repaired, d_items, d_errors = _sweep_dangling_edges(db, cursor, data.get("repair", True), dry_run)
        removed += d_removed
        repaired += d_repaired
        items.extend(d_items)
        errors.extend(d_errors)

    return removed, repaired, items, errors


def handle_delete_artifacts_command(args):  # noqa: C901 — batch dispatcher fan-out
    """Handle delete-artifacts command: batch deletion of stale/non-pertinent artifacts."""
    if getattr(args, "schema", False):
        return _print_schema_and_exit(DELETE_ARTIFACTS_SCHEMA, "delete-artifacts")
    try:
        from empirica.data.session_database import SessionDatabase

        data = _read_deletion_input(args)
        if not data:
            return 1

        # Unknown top-level keys are REFUSED, as in resolve-artifacts. Without
        # this the sibling verbs disagree on their own safety switch and the
        # disagreement is silent: `resolve-artifacts` takes `apply: true` in the
        # PAYLOAD, while deletion takes `--apply` as a FLAG (or `dry_run: false`
        # — inverted polarity, different name). A practitioner who learned the
        # resolve payload writes `"apply": true` here, the key is dropped, and
        # the receipt is a dry-run that reads exactly like a successful preview.
        # Nothing was deleted and nothing said so. Observed 2026-09-11 during a
        # gardening pass; the safe direction of a destructive verb, but the
        # caller cannot tell preview-because-I-asked from preview-because-you-
        # ignored-me, and repeating the call reproduces it forever.
        _KNOWN_TOP_KEYS = {
            "deletions",
            "items",
            "edges",
            "prune_dangling",
            "repair",
            "reflexes",
            "reason",
            "dry_run",
            "project_id",
        }
        _unknown_keys = sorted(set(data) - _KNOWN_TOP_KEYS)
        if _unknown_keys:
            _hint = (
                "To actually delete, pass the --apply FLAG (or `dry_run: false` in the body). "
                "`apply` is a payload key on resolve-artifacts, NOT here."
                if "apply" in _unknown_keys
                else ""
            )
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": (
                            f"Unrecognised top-level key(s): {', '.join(_unknown_keys)}. "
                            f"Accepted keys: {', '.join(sorted(_KNOWN_TOP_KEYS))}."
                        ),
                        "unknown_keys": _unknown_keys,
                        **({"hint": _hint} if _hint else {}),
                    }
                )
            )
            return 1

        items = data.get("deletions", data.get("items", []))
        reason = data.get("reason", "Batch deletion — non-pertinent")
        # Preview unless --apply. The JSON body still wins when it says so
        # explicitly, so a payload carrying dry_run:false with --apply behaves as
        # before; what changed is the DEFAULT, which used to be "delete".
        # --dry-run is accepted and ignored: it was the flag three documents told
        # people to pass, and preview is now what happens with or without it.
        dry_run = data.get("dry_run")
        if dry_run is None:
            dry_run = not getattr(args, "apply", False)

        db = SessionDatabase()
        if not db.conn:
            print(json.dumps({"ok": False, "error": "No database connection"}))
            return 1

        cursor = db.conn.cursor()
        audit_status = "not_applicable"
        deleted_count = 0
        delete_errors: list[str] = []
        deleted_items: list[dict] = []

        # Resolve project_id for Qdrant cleanup
        project_id = data.get("project_id")
        if not project_id:
            try:
                from empirica.utils.session_resolver import InstanceResolver as R

                ctx = R.context()
                sid = ctx.get("empirica_session_id")
                if sid:
                    session = db.get_session(sid)
                    if session:
                        project_id = session.get("project_id")
            except Exception:
                pass

        # Resolve project_path for git-notes cleanup (CWD by default — CLI
        # is run from the project root)
        project_path = None
        try:
            from empirica.utils.session_resolver import InstanceResolver as R

            project_path = R.project_path()
        except Exception:
            pass

        for item in items:
            result_item = _delete_single_artifact(cursor, item, project_id, dry_run, project_path=project_path)
            if not result_item:
                continue
            if "error" in result_item:
                delete_errors.append(result_item["error"])
            else:
                deleted_items.append(result_item)
                deleted_count += 1

        # Edge deletions: specific edges + dangling repair/prune (same cursor/transaction).
        edge_removed, edge_repaired, edge_items, edge_errors = _process_edge_deletions(db, data, dry_run)
        deleted_items.extend(edge_items)
        delete_errors.extend(edge_errors)

        # Phantom CHECK rows (the old auto-checkpoint's), this practice's store only.
        reflexes_removed, reflex_items, reflex_errors = 0, [], []
        if "reflexes" in data:
            reflexes_removed, reflex_items, reflex_errors = _process_reflex_deletions(cursor, data["reflexes"], dry_run)
            deleted_items.extend(reflex_items)
            delete_errors.extend(reflex_errors)
            if reflex_errors and not reflex_items and not reflexes_removed and not (items or edge_items):
                db.close()
                print(json.dumps({"ok": False, "error": "; ".join(reflex_errors), "errors": reflex_errors}))
                return 1

        if not dry_run:
            db.conn.commit()

            # Log the deletion as a decision (audit trail)
            if deleted_count > 0 or edge_removed > 0 or edge_repaired > 0 or reflexes_removed > 0:
                sid = None
                try:
                    from empirica.utils.session_resolver import InstanceResolver as R

                    sid = R.context().get("empirica_session_id")
                except Exception as e:
                    logger.warning(f"delete-artifacts: session resolution failed for audit row: {e}")

                if sid and project_id:
                    audit_status = _log_deletion_decision(
                        cursor,
                        project_id=project_id,
                        session_id=sid,
                        choice=(
                            f"Deleted {deleted_count} artifact(s) + {edge_removed} edge(s) + repaired {edge_repaired}"
                            + (f" + {reflexes_removed} phantom CHECK reflex row(s)" if reflexes_removed else "")
                        ),
                        rationale=reason,
                    )
                    if audit_status == "recorded":
                        db.conn.commit()
                else:
                    audit_status = "skipped: no session or project context"

        target = _target_report(db)
        db.close()

        # A vector left behind or an unwritten audit row is a real failure of the
        # documented contract, so it belongs in `errors` where callers already
        # look — not hidden behind a bare `ok: true` (#412).
        #
        # `ok` turns on CONTRACT failures only. Per-item validation errors
        # (unknown type, ambiguous prefix) have always reported `ok: true` with
        # a populated `errors` list; changing that is a separate call for the
        # maintainers, not a side effect of this fix.
        contract_failures: list[str] = []
        for it in deleted_items:
            for label, status in (it.get("qdrant") or {}).items():
                if status.startswith(("error:", "unavailable")):
                    contract_failures.append(f"{it.get('id')}: qdrant {label}: {status}")
            for layer, err in (it.get("layer_errors") or {}).items():  # raised after the row was deleted (32ba82cd0)
                contract_failures.append(f"{it.get('id')}: {layer}: {err}")
        if audit_status.startswith("error:"):
            contract_failures.append(f"audit decision not recorded: {audit_status}")
        delete_errors.extend(contract_failures)

        result = {
            "ok": not contract_failures,
            "deleted": deleted_count,
            "edges_removed": edge_removed,
            "edges_repaired": edge_repaired,
            "reflexes_removed": reflexes_removed,
            "dry_run": dry_run,
            "items": deleted_items,
            "audit": audit_status,
            "errors": delete_errors,
            "target": target,
        }
        if target.get("matches_cwd") is False:
            result["warning"] = (
                f"ran against {target['db_path']}, which is not the current directory's project "
                f"({target.get('cwd_project')}): the instance's active project or an open transaction selects the "
                "project, not the cwd, and this verb has no --project-id. Counts above are that project's."
            )
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1  # a store that could not be cleaned is a failure, not a 0 (1.16.1 sweep)

    except Exception as e:
        handle_cli_error(e, "Delete artifacts", getattr(args, "verbose", False))
        return 1


def _target_report(db) -> dict:
    """Which database a destructive verb ran against, and whether it is the cwd's project.

    The project is selected by the instance's active context, not the cwd, so a loop over practice directories ran
    every time against one practice and each preview read as that directory's (ecodex, 2026-10-03). Naming the
    database makes the silent case legible; `matches_cwd` is None when it cannot be told.
    """
    from pathlib import Path

    db_path = getattr(db, "db_path", None)
    report: dict = {"db_path": str(db_path) if db_path else None, "matches_cwd": None, "cwd_project": None}
    try:
        from empirica.config.path_resolver import get_git_root

        root = get_git_root()
        if root and db_path:
            report["cwd_project"] = str(root)
            p = Path(db_path).resolve()
            report["matches_cwd"] = Path(root).resolve() in p.parents
    except Exception:
        pass
    return report


UPDATE_ARTIFACTS_SCHEMA = {
    "updates": [
        {
            "type": "finding | unknown | dead_end | mistake | assumption | decision | source | goal",
            "id": "<UUID or 8+ char prefix>",
            "<field>": "<new value — see per-type correctable fields below>",
        }
    ],
    # Generated from the field map the writer enforces: the hand-written copy had drifted (no reversibility, no lesson).
    "_fields": {kind: ", ".join(sorted(fields)) for kind, fields in ARTIFACT_UPDATABLE_FIELDS.items()},
    "_not_updatable": (
        "The CLAIM TEXT itself (finding/unknown/approach/mistake/choice) is immutable. "
        "Silently rewriting what an artifact SAID would make the record unfalsifiable — a "
        "reader could not tell 'this was always the claim' from 'someone edited it after it "
        "was contradicted'. A claim that turns out wrong takes `finding-resolve --kind "
        "retracted`, which preserves the original wording and records that it failed. "
        "Correct the METADATA; retract the CLAIM."
    ),
    "_when": (
        "The gardening verb for a field that is WRONG rather than a row that is DONE. "
        "resolve-artifacts closes what is finished; delete-artifacts removes what was never "
        "knowledge; this fixes an artifact that is real and correctly typed but carries a "
        "bad impact score, a stale visibility, or — most often — a provenance tag that says "
        "`search` when a peer actually supplied it."
    ),
}


def _read_update_input(args) -> dict | None:
    """Read update JSON from stdin or a file. Mirrors _read_deletion_input."""
    from empirica.cli.cli_utils import parse_json_safely

    if getattr(args, "config", None):
        if args.config == "-":
            raw = sys.stdin.read()
        else:
            with open(args.config) as f:
                raw = f.read()
    else:
        raw = sys.stdin.read()

    data = parse_json_safely(raw)
    if not data:
        print(json.dumps({"ok": False, "error": "Invalid JSON input"}))
        return None
    return data


def _update_foreign_artifact(atype: str, aid: str, item: dict) -> tuple[int, list[str], dict | None]:
    """Correct metadata on an artifact whose row is not in `sessions.db`.

    Today that is `lesson`, and `sharing_policy` is why: the lesson store defaults
    to `private`, so a lesson has to be actively promoted, and there was no verb
    that promoted one. 7 of this practice's 24 lessons were cross-practice patterns
    permanently invisible to every peer because the only route was re-authoring.

    Same contract as the sessions.db path — rejected field names are REPORTED, and
    the store's own warnings (a demotion that cannot recall what peers already
    retrieved) are surfaced as errors rather than swallowed, because a promotion
    that reports success while changing nothing is what this whole verb exists to
    end.
    """
    from empirica.data.artifact_fields import filter_updates

    body = {k: v for k, v in item.items() if k not in ("type", "id")}
    updates, rejected = filter_updates(atype, body)
    rejected_entry = {"id": aid, "type": atype, "rejected": rejected} if rejected else None
    if not updates:
        return 0, [f"{atype} {aid[:8]}: no correctable fields in request"], rejected_entry
    if atype != "lesson":
        return 0, [f"{atype}: declared foreign-store but no writer is wired"], rejected_entry

    try:
        from empirica.core.lessons import get_lesson_storage

        result = get_lesson_storage().update_metadata(aid, updates)
    except Exception as e:
        return 0, [f"{atype} {aid[:8]}: {e}"], rejected_entry

    errs = [f"{atype} {aid[:8]}: {w}" for w in result.get("warnings", [])]
    return (1 if result.get("updated") else 0), errs, rejected_entry


def _restamp_goal_extras(cursor, aid: str, extras: dict, errors: list) -> None:
    """Rewrite the goal's note for each goal_data field set outside the columns it reconciles (kind, engagement), so a
    rebuild from notes keeps them; a failed rewrite is reported, never silent."""
    from empirica.core.canonical.empirica_git.goal_note_state import restamp_goal_note

    for action, extra in extras.items():
        if extra is not None and not restamp_goal_note(cursor.connection, aid, action, extra=extra):
            errors.append(f"goal {aid[:8]}: {action} set, but its git note was not rewritten (a rebuild would lose it)")


def _set_goal_engagement(cursor, aid: str, updates: dict) -> bool:
    """Put the engagement in goal_data too (Goal.to_dict carries it, and the goal's note is built from goal_data): column and
    body move together, or a rebuild from notes brings back the old value. False when the goal does not exist."""
    if "goal_data" in updates:
        data = json.loads(updates["goal_data"])
    else:
        row = cursor.execute("SELECT goal_data FROM goals WHERE id = ?", (aid,)).fetchone()
        if not row:
            return False
        try:
            data = json.loads(row[0]) if row[0] else {}
        except (TypeError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
    updates["engagement_id"] = updates["engagement_id"] or None  # empty detaches
    updates["goal_data"] = json.dumps({**data, "engagement_id": updates["engagement_id"]})
    return True


def _apply_session_row(cursor, atype: str, aid: str, item: dict, errors: list, rejected_report: list) -> int:
    """Correct one row in sessions.db. Mirror of `_apply_foreign` for the local store."""
    import time as _time

    from empirica.data.artifact_fields import ARTIFACT_TABLES, filter_updates, sibling_updates, value_problems

    body = {k: v for k, v in item.items() if k not in ("type", "id")}
    updates, rejected = filter_updates(atype, body)
    if rejected:
        entry = {"id": aid, "type": atype, "rejected": rejected}
        reasons = value_problems(atype, body)
        if reasons:
            entry["reasons"] = reasons
            errors.extend(f"{atype} {aid[:8]}: {field} {why}" for field, why in reasons.items())
        rejected_report.append(entry)
    updates = {**updates, **sibling_updates(atype, updates, _time.time())}
    if not updates:
        errors.append(f"{atype} {aid[:8]}: no correctable fields in request")
        return 0

    kind_set = atype == "goal" and "kind" in updates
    if kind_set:
        # Not a column: the kind is goal_data.metadata.kind, as goals-create --kind stores it (goal 1dfb9911).
        kind = updates.pop("kind")
        row = cursor.execute("SELECT goal_data FROM goals WHERE id = ?", (aid,)).fetchone()
        if not row:
            errors.append(f"goal {aid[:8]}: not found")
            return 0
        try:
            data = json.loads(row[0]) if row[0] else {}
        except (TypeError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        meta = {k: v for k, v in meta.items() if k != "kind"} | ({"kind": kind} if kind else {})
        updates["goal_data"] = json.dumps({**data, "metadata": meta})

    engagement_set = atype == "goal" and "engagement_id" in updates
    if engagement_set and not _set_goal_engagement(cursor, aid, updates):
        errors.append(f"goal {aid[:8]}: not found")
        return 0

    table, id_col = ARTIFACT_TABLES[atype]
    sets = ", ".join(f"{k} = ?" for k in updates)
    try:
        cursor.execute(f"UPDATE {table} SET {sets} WHERE {id_col} = ?", [*updates.values(), aid])
    except Exception as e:
        errors.append(f"{atype} {aid[:8]}: {e}")
        return 0
    if cursor.rowcount > 0:
        changed = cursor.rowcount
        from empirica.core.canonical.empirica_git.detail_notes import said_now
        from empirica.core.canonical.empirica_git.due_note import note_needs_restamp, restamp_note

        extras = {
            "kind": {"metadata": meta} if kind_set else None,
            "engagement": {"engagement_id": updates.get("engagement_id")} if engagement_set else None,
        }
        said_now(cursor.connection, atype, aid, updates)
        _restamp_goal_extras(cursor, aid, extras, errors)
        if note_needs_restamp(atype, updates):
            # A snooze, a cleared date, an assumption's outcome or a decision's assessment reaches the note, or a
            # rebuild brings back the old value.
            if not restamp_note(cursor.connection, atype, aid):
                errors.append(
                    f"{atype} {aid[:8]}: {', '.join(sorted(updates))} set, but its git note was not rewritten (a rebuild "
                    "would restore the old value)"
                )
        return changed
    errors.append(f"{atype} {aid[:8]}: not found")
    return 0


def _cortex_creds() -> tuple[str | None, str | None]:
    from types import SimpleNamespace

    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    return _resolve_cortex_config(SimpleNamespace())


def _patch_json(url: str, key: str, body: dict, timeout: float = 20.0) -> tuple[int, dict]:
    """PATCH a JSON body; (status, json reply), never raises."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="PATCH",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        from empirica.core.cortex_capability import annotate_unavailable

        try:  # a 501 names its capability under 'error', so callers that print it say what is missing, not "HTTP 501"
            return e.code, annotate_unavailable(e.code, json.loads(e.read().decode("utf-8") or "{}"))
        except Exception:
            return e.code, {"error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return 0, {"error": f"{type(e).__name__}: {e}"}


def _source_visibility_to_cortex(cursor, sid: str, visibility: str) -> dict | None:
    """Tell Cortex a source's new visibility (pass-2 audit 2026-12-04: a source moved from shared to local stayed shared
    on Cortex). None when there is nothing to tell (Cortex never had it and it stays off Cortex); else what happened,
    so a change Cortex did not take is said, never hidden."""
    archived = cursor.execute("SELECT COALESCE(archived, 0) FROM epistemic_sources WHERE id = ?", (sid,)).fetchone()
    if archived and archived[0]:
        return (
            None  # an archived source is off Cortex (or held open by a live sibling); its visibility edit stays local
        )
    # sources take 'people' too; imported once, so a row with no stored tier cannot leave the name unbound below
    from empirica.data.visibility import normalize_source_visibility as normalize_visibility

    row = cursor.execute("SELECT cortex_uuid, visibility FROM epistemic_sources WHERE id = ?", (sid,)).fetchone()
    cuuid = row[0] if row else None
    if row and row[1]:
        # What the local row holds after the commit, never the request's value: a value update-artifacts rejected
        # ('Shared') would otherwise still reach Cortex (1.17.22 sweep B1).
        visibility = normalize_visibility(row[1])
    own = visibility  # this row's own tier after the commit
    if own in (
        "shared",
        "public",
        "people",
    ):  # marked BEFORE Cortex is asked: a PATCH that fails is retried by the sync
        from empirica.cli.command_handlers import sources_reconcile_commands as _mark

        _mark.mark_auto_body(cursor.connection, sid)
    if cuuid:
        # Several local rows can share one Cortex row (Cortex hash-matches within a practice, 8e8a260b): Cortex shows
        # the most open tier any of them holds, so one row moving to local never hides a sibling still shared (B3).
        rank = {"local": 0, "people": 1, "shared": 2, "public": 3}
        tiers = [visibility] + [
            normalize_visibility(r[0])
            for r in cursor.execute(
                "SELECT visibility FROM epistemic_sources WHERE cortex_uuid = ? AND id != ? AND COALESCE(archived, 0) = 0",
                (cuuid, sid),
            ).fetchall()
        ]
        visibility = max(tiers, key=lambda v: rank.get(v, 0))
    if not cuuid:
        if visibility in ("shared", "public", "people"):
            return {
                "cortex": "not_registered",
                "hint": "Cortex does not have this source yet: `empirica sources-reconcile --register-shared` sends it",
            }
        return None
    url, key = _cortex_creds()
    if not (url and key):
        return {
            "cortex": "not_told",
            "hint": f"Cortex is not configured here, so it still has the old visibility for {cuuid}",
        }
    status, reply = _patch_json(f"{url.rstrip('/')}/v1/sources/{cuuid}", key, {"visibility": visibility})
    if status == 200:
        out = {"cortex": "updated", "cortex_uuid": cuuid, "sent": visibility}
        if own in ("shared", "public", "people"):  # shared from now on: its text goes up too (David 2026-12-21)
            from empirica.cli.command_handlers import sources_reconcile_commands as _sr

            out["body_push"] = _sr.push_body_now(url, key, sid, cuuid, conn=cursor.connection)
        if visibility != own:  # only a sibling raises the tier above this row's own (a rejected request is not one)
            out["hint"] = (
                f"Cortex keeps {visibility}: another local source on the same Cortex row is still {visibility}"
            )
        return out
    error = reply.get("error") or f"HTTP {status}"
    return {"cortex": "failed", "error": error, "hint": f"Cortex still has the old visibility for {cuuid}: {error}"}


def _prior_source_tier(cursor, atype: str, aid: str) -> str | None:
    """A source's tier before an update, for telling a real change from a re-assertion; None for anything else."""
    if atype != "source":
        return None
    from empirica.data.visibility import normalize_source_visibility

    row = cursor.execute("SELECT visibility FROM epistemic_sources WHERE id = ?", (aid,)).fetchone()
    return normalize_source_visibility(row[0]) if row and row[0] else None


def _source_tier_changed(changed, atype: str, item: dict, prior: str | None) -> bool:
    """True when this update moved a source to a different tier. Re-asserting the tier it already has is not a share: it would mark
    an old default-shared source for automatic upload, and the old backlog stays a reviewed run (David 2026-12-21)."""
    if not (changed and atype == "source" and item.get("visibility")):
        return False
    from empirica.data.visibility import normalize_source_visibility

    return normalize_source_visibility(item["visibility"]) != prior


def _tell_cortex_visibility(cursor, changes: list[tuple[str, str]], errors: list) -> list[dict]:
    """Each changed source's visibility, told to Cortex; a change Cortex did not take is also an error line."""
    from empirica.data.visibility import normalize_source_visibility as normalize_visibility

    out = []
    for sid, vis in changes:
        told = _source_visibility_to_cortex(cursor, sid, normalize_visibility(vis))
        if told:
            out.append({"source": sid, **told})
            if told["cortex"] != "updated":
                errors.append(f"source {sid[:8]}: {told['hint']}")
    return out


def _apply_foreign(atype: str, aid: str, item: dict, errors: list, rejected_report: list) -> int:
    """Route one entry to a store outside sessions.db and fold its result in.

    Dispatched on the declared FOREIGN_STORE_TYPES set rather than on a hardcoded
    name, so adding a second foreign store is a data change and not a new branch
    in the main loop.
    """
    n, errs, rej = _update_foreign_artifact(atype, aid, item)
    errors.extend(errs)
    if rej:
        rejected_report.append(rej)
    return n


def _update_target_db(target: str):
    """Another practice's database, resolved as goals-create --project-id resolves it (1.15.0 sweep, D6), or None after
    printing the shared refusal. Never falls back to this practice: the refusal names what exists."""
    from empirica.cli.command_handlers.artifact_log_commands import (
        UnresolvableProjectError,
        _get_db_for_project,
        project_refusal,
    )

    try:
        db = _get_db_for_project(target)
        if db is None:
            raise UnresolvableProjectError(target)
    except UnresolvableProjectError:
        print(json.dumps(project_refusal(target)))
        return None
    return db


def handle_update_artifacts_command(args):
    """Correct FIELDS on existing artifacts — the gardening verb that was missing.

    `log-artifacts` creates, `resolve-artifacts` closes, `delete-artifacts` removes.
    None of them can change a field, so an artifact that is real and correctly typed
    but carries a wrong impact score or a contaminated `epistemic_source` had no
    correction path at all in the CLI. The daemon has had `PATCH /artifacts/{id}`
    since v0.5; this closes the asymmetry from the side David calls the real toolset.

    Rejected field names are REPORTED, not silently dropped — a correction that says
    success while changing nothing is the failure this whole surface exists to end.
    """
    from empirica.data.artifact_fields import ARTIFACT_TABLES, FOREIGN_STORE_TYPES
    from empirica.data.session_database import SessionDatabase

    try:
        if getattr(args, "schema", False):
            print(json.dumps(UPDATE_ARTIFACTS_SCHEMA, indent=2))
            return 0

        data = _read_update_input(args)
        if data is None:
            return 1

        items = data.get("updates") or []
        if not isinstance(items, list) or not items:
            print(json.dumps({"ok": False, "error": "Body must include a non-empty 'updates' array"}))
            return 1

        target = getattr(args, "project_id", None)
        db = _update_target_db(target) if target else SessionDatabase()
        if db is None:
            return 1
        updated, errors, rejected_report = 0, [], []
        vis_changes: list[tuple[str, str]] = []  # sources whose visibility changed: told to Cortex after the commit
        cortex_sync: list[dict] = []
        try:
            cursor = db.conn.cursor()
            for item in items:
                if not isinstance(item, dict):
                    errors.append("update entry is not an object")
                    continue
                atype = item.get("type")
                aid = str(item.get("id") or "").strip()
                if atype in FOREIGN_STORE_TYPES and target:
                    errors.append(f"{atype} {aid[:8]}: not with --project-id (it lives outside a practice's database)")
                    continue
                if atype in FOREIGN_STORE_TYPES:
                    updated += _apply_foreign(atype, aid, item, errors, rejected_report)
                    continue
                if atype not in ARTIFACT_TABLES:
                    errors.append(f"unknown type {atype!r} (expected one of {sorted(ARTIFACT_TABLES)})")
                    continue
                # Same floor as goal-id resolution: a short prefix that happens to
                # be unique is not safe, it is lucky. The shared resolver also
                # refuses ambiguity, which the bare length check did not — the
                # UPDATE below carried no LIMIT, so two matches meant two writes.
                _table_for_id, _id_col_for_id = ARTIFACT_TABLES[atype]
                aid, id_error = resolve_id_prefix(cursor, _table_for_id, _id_col_for_id, aid)
                if id_error:
                    errors.append(f"{atype}: {id_error}")
                    continue

                prior_tier = _prior_source_tier(cursor, atype, aid)
                changed = _apply_session_row(cursor, atype, aid, item, errors, rejected_report)
                updated += changed
                vis_changes += [(aid, item.get("visibility"))] * _source_tier_changed(changed, atype, item, prior_tier)
            db.conn.commit()
            cortex_sync = _tell_cortex_visibility(
                cursor, vis_changes, errors
            )  # after the commit: the local change stands
        finally:
            db.close()

        result = {"ok": True, "updated": updated}
        if cortex_sync:
            result["cortex_sync"] = cortex_sync
        if rejected_report:
            result["rejected_fields"] = rejected_report
            result["hint"] = "Rejected names are not correctable for that type — run --schema for the per-type list"
        if errors:
            result["errors"] = errors
        print(json.dumps(result, indent=2))
        return 0

    except Exception as e:
        handle_cli_error(e, "Update artifacts", getattr(args, "verbose", False))
        return 1
