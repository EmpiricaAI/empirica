"""
Breadcrumb Repository

Manages knowledge artifacts: findings, unknowns, dead ends, mistakes, and reference docs.
These breadcrumbs enable session continuity and learning transfer across AI agents.
"""

import json
import logging
import time
import uuid
from datetime import datetime

from ...core.redaction import redact_for_storage
from ..epistemic_source import normalize_epistemic_source
from ..impact_value import require_impact
from ..visibility import normalize_visibility
from .base import BaseRepository

logger = logging.getLogger(__name__)


class BreadcrumbRepository(BaseRepository):
    """Repository for knowledge artifact management (breadcrumbs for continuity)"""

    @staticmethod
    def _dedupe_by_content(items: list[dict], content_key: str) -> list[dict]:
        """
        Deduplicate items by content field, keeping the most recent entry.

        Dual-scope logging (scope='both') writes to both session_* and project_* tables.
        UNION queries then return duplicates with different IDs but same content.
        This method removes duplicates by content text, keeping the newest.

        Args:
            items: List of dicts from UNION query
            content_key: Key containing the content to dedupe by (e.g., 'finding', 'unknown')

        Returns:
            Deduplicated list preserving order (newest first)
        """
        seen = set()
        unique = []
        for item in items:
            content = item.get(content_key, "")
            if content not in seen:
                seen.add(content)
                unique.append(item)
        return unique

    def _text_similarity(self, text1: str, text2: str) -> float:
        """Simple word-overlap similarity (Jaccard-like)."""
        words1 = set(text1.lower().split())
        words2 = set(text2.lower().split())
        if not words1 or not words2:
            return 0.0
        intersection = len(words1 & words2)
        union = len(words1 | words2)
        return intersection / union if union > 0 else 0.0

    #: Whether logging an entry with the text of an earlier one returns that one. A rebuild turns it off: two entries with a note
    #: each are two entries, and comparing every restored one with all others took half of its time.
    merge_same_text = True
    #: The id the next finding, unknown, dead end or mistake gets, set by a rebuild, which knows it. Under an id of its own first and
    #: renamed after, an entry was visible for a moment as one that never existed.
    given_id: str | None = None

    def _content_hash(self, text: str) -> str:
        """MD5 hash of normalized text for exact content deduplication."""
        import hashlib

        normalized = " ".join(text.strip().lower().split())
        return hashlib.md5(normalized.encode()).hexdigest()

    def _find_duplicate_finding(self, project_id: str, finding: str) -> str | None:
        """Check if a finding with identical content already exists."""
        content_hash = self._content_hash(finding)
        cursor = self._execute(
            """
            SELECT id, finding FROM project_findings
            WHERE project_id = ?
            ORDER BY created_timestamp DESC
        """,
            (project_id,),
        )

        for row in cursor.fetchall():
            existing_id, existing_text = row
            if self._content_hash(existing_text) == content_hash:
                return existing_id
        return None

    def _find_duplicate_unknown(self, project_id: str, unknown: str) -> str | None:
        """Check if an unknown with identical content already exists."""
        content_hash = self._content_hash(unknown)
        cursor = self._execute(
            """
            SELECT id, unknown FROM project_unknowns
            WHERE project_id = ?
            ORDER BY created_timestamp DESC
        """,
            (project_id,),
        )

        for row in cursor.fetchall():
            existing_id, existing_text = row
            if self._content_hash(existing_text) == content_hash:
                return existing_id
        return None

    def _find_duplicate_dead_end(self, project_id: str, approach: str, why_failed: str) -> str | None:
        """Check if a dead end with identical content already exists.

        Normalizes each field individually before combining to avoid
        whitespace differences around the || separator.
        """

        def _norm(t: str) -> str:
            return " ".join((t or "").strip().lower().split())

        combined = f"{_norm(approach)}||{_norm(why_failed)}"
        target_hash = self._content_hash(combined)
        cursor = self._execute(
            """
            SELECT id, approach, why_failed FROM project_dead_ends
            WHERE project_id = ?
            ORDER BY created_timestamp DESC
        """,
            (project_id,),
        )

        for row in cursor.fetchall():
            existing_id, existing_approach, existing_why = row
            existing_combined = f"{_norm(existing_approach)}||{_norm(existing_why)}"
            if self._content_hash(existing_combined) == target_hash:
                return existing_id
        return None

    def log_finding(
        self,
        project_id: str,
        session_id: str,
        finding: str,
        goal_id: str | None = None,
        subtask_id: str | None = None,
        subject: str | None = None,
        impact: float | None = None,
        transaction_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        source_ids: list[str] | None = None,
        visibility: str | None = None,
        epistemic_source: str | None = None,
        description: str | None = None,
    ) -> str:
        """Log a project finding (what was learned/discovered)

        Args:
            impact: Impact score 0.0-1.0 (importance). If None, defaults to 0.5.
            transaction_id: Optional epistemic transaction ID (auto-derived if not provided).
            entity_type: Entity type (project, organization, contact, engagement). Defaults to 'project'.
            entity_id: Entity UUID. Defaults to project_id if entity_type is 'project'.

        Returns:
            finding_id - new ID if created, existing ID if duplicate found
        """
        # Credentials never enter stored artifact text (cortex prop_2fs3axi5): scrub before dedupe, notes or embeddings.
        finding = redact_for_storage(finding)
        description = redact_for_storage(description)
        impact = require_impact(impact)  # prose never enters the numeric column (#415)
        # Check for duplicate existing finding (full content match)
        existing_id = self._find_duplicate_finding(project_id, finding) if self.merge_same_text else None
        if existing_id:
            logger.info(f"📝 Finding deduplicated (duplicate exists): {finding[:50]}...")
            return existing_id

        finding_id = self.given_id or str(uuid.uuid4())

        if impact is None:
            impact = 0.5

        # Default entity scope to project
        if not entity_type:
            entity_type = "project"
        if not entity_id and entity_type == "project":
            entity_id = project_id

        # Auto-extract source file references from finding text
        source_refs = {}
        try:
            from empirica.utils.finding_refs import parse_doc_references, parse_file_references

            file_refs = parse_file_references(finding)
            doc_refs = parse_doc_references(finding)
            if file_refs:
                source_refs["files"] = file_refs
            if doc_refs:
                source_refs["docs"] = doc_refs
        except Exception:
            pass

        finding_data = {
            "finding": finding,
            "description": description,  # optional rich markdown body
            "goal_id": goal_id,
            "subtask_id": subtask_id,
            "impact": impact,
            "transaction_id": transaction_id,
            "timestamp": time.time(),
            "source_refs": source_refs if source_refs else None,
        }

        # Serialize explicit source IDs (from source-add) as JSON for the column
        source_refs_json = json.dumps(source_ids) if source_ids else None
        visibility_tier = normalize_visibility(visibility)
        source_tag = normalize_epistemic_source(epistemic_source)

        self._execute(
            """
            INSERT INTO project_findings (
                id, project_id, session_id, goal_id, subtask_id,
                finding, created_timestamp, finding_data, subject, impact,
                transaction_id, entity_type, entity_id, source_refs, visibility,
                epistemic_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                finding_id,
                project_id,
                session_id,
                goal_id,
                subtask_id,
                finding,
                time.time(),
                json.dumps(finding_data),
                subject,
                impact,
                transaction_id,
                entity_type,
                entity_id,
                source_refs_json,
                visibility_tier,
                source_tag,
            ),
        )
        self._attach_to_goal(finding_id, goal_id)
        self._attach_sources(finding_id, source_ids)

        self.commit()
        logger.info(f"📝 Finding logged: {finding[:50]}...")

        return finding_id

    def _full_source_id(self, sid: str) -> str:
        """The full id of the one source whose id starts with ``sid`` (8+ characters), else ``sid`` as given: an edge
        stored as a prefix matched no reader that compares full ids (source-show, sources-check, graph prune)."""
        if len(sid) < 8:
            return sid
        try:
            rows = self._execute(
                "SELECT id FROM epistemic_sources WHERE id = ? OR substr(id, 1, ?) = ? LIMIT 2", (sid, len(sid), sid)
            ).fetchall()
        except Exception:
            return sid
        return str(rows[0][0]) if len(rows) == 1 else sid

    def _attach_sources(self, artifact_id: str, source_ids: list[str] | None) -> None:
        """Write `sourced_from` edges (artifact → source) for each linked source.

        `--source` historically only serialized the ids into the `source_refs`
        COLUMN — invisible to the artifact graph (weave-gate, connectivity,
        traversal) and to `sources-map`. So a practice could cite 60 sources and
        still show 0 `sourced_from` edges. Writing the canonical edge here makes a
        citation a real, first-class graph link (the column stays as the ordered
        list). Idempotent via INSERT OR IGNORE; best-effort — never fails a log.

        Called before the log's commit, so entry and links are one save. After it, the write stayed open, and the next step of
        the same command, on a connection of its own, waited 30 s for it (2026-12-27).
        """
        if not source_ids:
            return
        for sid in source_ids:
            sid = str(sid).strip() if sid else ""
            if not sid:
                continue
            sid = self._full_source_id(sid)
            try:
                self._execute(
                    "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'sourced_from')",
                    (artifact_id, sid),
                )
            except Exception as e:
                logger.debug(f"_attach_sources skipped ({artifact_id}→{sid}): {e}")

    def create_source(
        self,
        project_id: str,
        session_id: str | None,
        title: str,
        url: str | None = None,
        source_type: str = "reference",
        description: str | None = None,
        confidence: float = 0.7,
        visibility: str | None = None,
        transaction_id: str | None = None,
    ) -> str:
        """Create a minimal epistemic source row and return its id — the creation
        half behind inline citing (`*-log --cite`).

        A url naming a local file inside a repository also gets its content identity
        (hash/size/path/mime, as `source-add --path` computes); a web address, or a file
        outside any repository, leaves those columns NULL. This exists so an artifact can
        create + link its source in ONE call (the two-step `source-add` → `--source`
        is the friction that kept sources under-logged). Best-effort commit.
        """
        from empirica.core.canonical.empirica_git.due_note import note_new_source

        known = self._registered_source(url, session_id=session_id)
        if known:
            return known
        source_id = str(uuid.uuid4())
        metadata = {"source_url": url, "transaction_id": transaction_id, "inline_cite": True}
        self._execute(
            """
            INSERT INTO epistemic_sources (
                id, project_id, session_id, source_type, source_url,
                title, description, confidence, epistemic_layer,
                discovered_by_ai, discovered_at, source_metadata,
                entity_type, entity_id, visibility
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'noetic', 'claude-code', ?, ?, 'project', ?, ?)
            """,
            (
                source_id,
                project_id,
                session_id,
                source_type,
                url,
                title,
                description,
                confidence,
                time.time(),
                json.dumps(metadata),
                project_id,
                normalize_visibility(visibility),
            ),
        )
        self._stamp_identity(source_id, url)
        self.commit()
        note_new_source(self.conn, source_id)
        logger.info(f"📎 Source created (inline cite): {title[:50]}")
        return source_id

    def _registered_source(self, address: str | None, *, session_id=None) -> str | None:
        """The id of the source this practice already has for this place, brought up to date; None when there is none. It is never
        shared further here: citing it asks for a citation. A failure costs a copy that sources-check --merge finds, never the
        citation."""
        from empirica.cli.command_handlers.artifact_log_commands import _compute_content_identity
        from empirica.core.source_prompt import _db_practice_root
        from empirica.core.sources.identity import find_source, is_path, register_again, typed_path

        try:
            identity: dict = {}
            if address and is_path(address):
                address = typed_path(address)
                identity = _compute_content_identity(address)
            known = find_source(self.conn, address, _db_practice_root(self.conn))
            if not known:
                return None
            register_again(self.conn, known, identity=identity, session_id=session_id)
            logger.info(f"📎 Source is registered already: {known['title'][:50]}")
            return known["id"]
        except Exception as e:
            logger.warning(f"could not look for an existing source ({type(e).__name__}: {e})")
            return None

    def _stamp_identity(self, source_id: str, url: str | None) -> None:
        """Content identity (hash, size, path, type) for a source whose address is a local file, as source-add computes
        for --path: without it the source could not be matched, pushed or deduplicated on Cortex (pass-1 audit)."""
        if not url or str(url).startswith(("http://", "https://")):
            return
        try:
            from empirica.cli.command_handlers.artifact_log_commands import _compute_content_identity
            from empirica.core.sources.identity import typed_path

            identity = _compute_content_identity(typed_path(str(url)))
            from empirica.core.sources.canonical_path import PORTABLE

            if identity.get("path_portability") != PORTABLE:
                # A citation of a file outside any repository: no identity, so its body is never pushed to Cortex
                # (source_view never reads outside the practice either; 1.17.22 sweep B2).
                return
            if identity.get("content_hash"):
                self._execute(
                    "UPDATE epistemic_sources SET content_hash = ?, size_bytes = ?, canonical_path = ?, mime_type = ? "
                    "WHERE id = ?",
                    (
                        identity["content_hash"],
                        identity["size_bytes"],
                        identity["canonical_path"],
                        identity["mime_type"],
                        source_id,
                    ),
                )
        except Exception as e:  # identity is additive: the citation stands without it, and the log says so
            logger.warning(f"source {source_id[:8]}: content identity not recorded ({type(e).__name__}: {e})")

    def _attach_to_goal(self, artifact_id: str, goal_id: str | None) -> None:
        """Materialize the structural `attached_to` edge (artifact → its goal) in
        artifact_edges AT LOG TIME, not only at POSTFLIGHT.

        The weave-gate enforces graph connectivity at CHECK, but the goal
        attachment was historically written only during the POSTFLIGHT/cortex-sync
        pass — so an artifact logged under an active goal read as unconnected at
        CHECK and the gate false-blocked the disciplined goal-per-transaction flow.
        Writing it here makes goal-attachment live in the graph immediately, so the
        gate counts it (real edge, no virtual crediting). Idempotent via INSERT OR
        IGNORE; best-effort — a connectivity bookkeeping write must never fail a log.
        """
        if not goal_id:
            return
        try:
            self._execute(
                "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'attached_to')",
                (artifact_id, goal_id),
            )
        except Exception as e:
            logger.debug(f"_attach_to_goal skipped ({artifact_id}→{goal_id}): {e}")

    # Artifact tables whose rows carry session_id + transaction_id and participate
    # in the weave-gate connectivity count (mirrors _retro_count_edges' by_table).
    _GOAL_ATTACH_TABLES = (
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "assumptions",
        "decisions",
    )

    def backfill_goal_attachment(self, goal_id: str, session_id: str, transaction_id: str | None) -> int:
        """Backward counterpart to `_attach_to_goal`: when a goal is created MID-
        transaction, attach this transaction's already-logged artifacts that don't
        yet carry any `attached_to` edge.

        Log-time forward-attach only fires when the goal exists BEFORE the artifact
        is logged. The other order — log findings, then create the goal for them —
        left those artifacts orphaned (and false-blocked the weave-gate). This wires
        them to the new goal so both orders connect. Only artifacts with NO existing
        `attached_to` edge are touched, so an artifact already bound to another goal
        is left alone. Idempotent + best-effort; returns the count attached.
        """
        if not transaction_id:
            return 0
        attached = 0
        for table in self._GOAL_ATTACH_TABLES:
            try:
                rows = self._execute(
                    f"SELECT id FROM {table} t "
                    "WHERE t.session_id = ? AND t.transaction_id = ? "
                    "AND NOT EXISTS (SELECT 1 FROM artifact_edges e "
                    "WHERE (e.from_id = t.id OR e.to_id = t.id) AND e.relation = 'attached_to')",
                    (session_id, transaction_id),
                ).fetchall()
            except Exception:
                continue  # table absent / no such column on an older DB — skip
            for r in rows:
                aid = r["id"] if hasattr(r, "keys") else r[0]
                try:
                    self._execute(
                        "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, 'attached_to')",
                        (aid, goal_id),
                    )
                    attached += 1
                except Exception as e:
                    logger.debug(f"backfill_goal_attachment skipped ({aid}→{goal_id}): {e}")
        if attached:
            self.commit()
        return attached

    def bind_prevention_subjects(self, goal_id: str, session_id: str, transaction_id: str | None) -> int:
        """Bind this transaction's prevention_events to the goal that just appeared.

        Prevention exposure is **structurally subjectless**: ``wiring.py`` emits at
        PREFLIGHT, before any goal exists, so every row is written with
        ``goal_id`` NULL and ``subject_key`` set to ``f"session:{id}"``. There are
        only two honest architectures for that — invent a subject at emission
        (there is none to invent) or bind one later. This is the later.

        Without it the adjudication predicate has nothing to scope to, and
        ``detection.py`` falls back to *any failure anywhere in the session*,
        which for a practitioner logging mistakes at a normal rate resolves to
        ``failed`` almost every time. Measured before this existed: 215 of 218
        events ``failed``, ``prevented`` recorded zero times ever.

        Binds BOTH columns deliberately. ``goal_id`` is what the detection path
        scopes on; ``subject_key`` is what the oracle joins through. Fixing one
        leaves the other session-wide, and a ``subject_key`` that still holds the
        session makes "scope it to the subject" a rename rather than a fix.

        Only rows still unbound are touched, so a row already bound to another
        goal is left alone. Idempotent, best-effort, returns the count bound.
        """
        if not transaction_id:
            return 0
        try:
            cur = self._execute(
                "UPDATE prevention_events SET goal_id = ?, subject_key = ? "
                "WHERE session_id = ? AND transaction_id = ? AND goal_id IS NULL",
                (goal_id, f"goal:{goal_id}", session_id, transaction_id),
            )
            bound = cur.rowcount or 0
        except Exception as e:
            # Table absent on an older DB, or a column this build does not have.
            logger.debug(f"bind_prevention_subjects skipped ({goal_id}): {e}")
            return 0
        if bound:
            self.commit()
        return bound

    def log_unknown(
        self,
        project_id: str,
        session_id: str,
        unknown: str,
        goal_id: str | None = None,
        subtask_id: str | None = None,
        subject: str | None = None,
        impact: float | None = None,
        transaction_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        visibility: str | None = None,
        epistemic_source: str | None = None,
        description: str | None = None,
        source_ids: list[str] | None = None,
    ) -> str:
        """Log a project unknown (what's still unclear)

        Args:
            impact: Impact score 0.0-1.0 (importance). If None, defaults to 0.5.
            transaction_id: Optional epistemic transaction ID (auto-derived if not provided).
            entity_type: Entity type (project, organization, contact, engagement).
            entity_id: Entity UUID.

        Returns:
            unknown_id - new ID if created, existing ID if duplicate found
        """
        # Credentials never enter stored artifact text (cortex prop_2fs3axi5): scrub before dedupe, notes or embeddings.
        unknown = redact_for_storage(unknown)
        description = redact_for_storage(description)
        impact = require_impact(impact)  # prose never enters the numeric column (#415)
        # Check for duplicate existing unknown (full content match)
        existing_id = self._find_duplicate_unknown(project_id, unknown) if self.merge_same_text else None
        if existing_id:
            logger.info(f"📝 Unknown deduplicated (duplicate exists): {unknown[:50]}...")
            return existing_id

        unknown_id = self.given_id or str(uuid.uuid4())

        if impact is None:
            impact = 0.5

        if not entity_type:
            entity_type = "project"
        if not entity_id and entity_type == "project":
            entity_id = project_id

        # Auto-extract source file references from unknown text
        source_refs = {}
        try:
            from empirica.utils.finding_refs import parse_file_references

            file_refs = parse_file_references(unknown)
            if file_refs:
                source_refs["files"] = file_refs
        except Exception:
            pass

        unknown_data = {
            "unknown": unknown,
            "description": description,  # optional rich markdown body
            "goal_id": goal_id,
            "subtask_id": subtask_id,
            "impact": impact,
            "transaction_id": transaction_id,
            "timestamp": time.time(),
            "source_refs": source_refs if source_refs else None,
        }

        visibility_tier = normalize_visibility(visibility)
        source_tag = normalize_epistemic_source(epistemic_source)

        self._execute(
            """
            INSERT INTO project_unknowns (
                id, project_id, session_id, goal_id, subtask_id,
                unknown, created_timestamp, unknown_data, subject, impact,
                transaction_id, entity_type, entity_id, visibility, epistemic_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                unknown_id,
                project_id,
                session_id,
                goal_id,
                subtask_id,
                unknown,
                time.time(),
                json.dumps(unknown_data),
                subject,
                impact,
                transaction_id,
                entity_type,
                entity_id,
                visibility_tier,
                source_tag,
            ),
        )

        self._attach_to_goal(unknown_id, goal_id)
        self._attach_sources(unknown_id, source_ids)
        self.commit()
        logger.info(f"❓ Unknown logged: {unknown[:50]}...")

        return unknown_id

    def resolve_unknown(self, unknown_id: str, resolved_by: str, resolution_finding_id: str | None = None) -> bool:
        """Mark an unknown as resolved. Returns True only if a row actually changed.

        Args:
            unknown_id: Full or partial UUID (minimum 8 chars)
            resolved_by: Resolution explanation
            resolution_finding_id: Optional finding ID that answered this unknown

        Reported by FrancisFerrero (#390): this used to run the UPDATE, ignore the
        rowcount and return None, so the CLI printed "Unknown resolved successfully"
        for a UUID that does not exist. An UPDATE matching zero rows is not a
        resolution — and a caller cannot tell a real close from a typo'd id.
        """
        # A prefix is accepted, like a git short hash, but it must name ONE row.
        # This used to UPDATE ... WHERE id LIKE prefix% and resolve every unknown
        # sharing the prefix. A refused prefix is reported as not-resolved, the
        # same outcome as a typo, and the message says why.
        from empirica.data.resolution_kind import UnresolvableFindingRef, one_artifact_id

        try:
            unknown_id = one_artifact_id(self._execute, "project_unknowns", unknown_id)
        except UnresolvableFindingRef as exc:
            logger.info(f"unknown-resolve refused: {exc}")
            return False
        cursor = self._execute(
            """
            UPDATE project_unknowns
            SET is_resolved = TRUE, resolved_by = ?, resolved_timestamp = ?,
                resolution_finding_id = ?
            WHERE id = ?
        """,
            (resolved_by, time.time(), resolution_finding_id, unknown_id),
        )

        changed = (cursor.rowcount or 0) > 0 if cursor is not None else False
        if not changed:
            # Nothing matched. Do NOT commit a git note for a resolution that did not
            # happen, and do not log success — that combination is what made the
            # original defect invisible.
            logger.info(f"No unknown matched {unknown_id[:8]}… — nothing resolved")
            return False

        self.commit()
        self._persist_resolution_to_git_notes("unknown", unknown_id, resolved_by)
        self._sync_resolution_to_qdrant("project_unknowns", unknown_id, None, None)
        logger.info(f"✅ Unknown resolved: {unknown_id[:8]}...")
        return True

    def resolve_finding(
        self,
        finding_id: str,
        resolution: str,
        superseded_by: str | None = None,
        resolution_kind: str | None = None,
    ) -> bool:
        """Mark a finding as resolved/superseded — kept for history, dropped from
        live retrieval (#307, the prune primitive). Mirrors resolve_unknown.

        Recency-decay only knows a finding is *old*, never that it's *superseded*;
        this is the explicit lever. Returns True if a row was updated.

        Args:
            finding_id: Full or partial UUID (minimum 8 chars)
            resolution: Why it's resolved/superseded — the free-text account
            superseded_by: Optional finding ID that replaced it (fruit → its replacement)
            resolution_kind: Closed vocabulary (migration 061) — ``stale`` |
                ``superseded`` | ``retracted`` | ``mistyped``. Free text alone
                could not distinguish *aged out* from *was never true*, which is
                why this practice showed 1267 stale resolutions against 1. Invalid
                values normalize to NULL ("not classified") rather than guessing —
                a wrong kind here is precisely the error being measured.
        """
        from empirica.data.resolution_kind import (
            UnresolvableFindingRef,
            canonical_finding_id,
            normalize_resolution_kind,
            one_artifact_id,
        )

        kind = normalize_resolution_kind(resolution_kind)
        # Raises on a value that names no single finding. Stored verbatim, an
        # 8-character id copied from any list view became a dangling pointer.
        superseded_by = canonical_finding_id(self._execute, superseded_by)
        # The TARGET must name one row too. This used to be WHERE id LIKE prefix%
        # with no count, so an ambiguous prefix resolved every finding sharing it.
        try:
            finding_id = one_artifact_id(self._execute, "project_findings", finding_id)
        except UnresolvableFindingRef as exc:
            logger.info(f"finding-resolve refused: {exc}")
            return False
        cur = self._execute(
            """
            UPDATE project_findings
            SET is_resolved = TRUE, resolution = ?, resolved_timestamp = ?, superseded_by = ?,
                resolution_kind = ?
            WHERE id = ?
            """,
            (resolution, time.time(), superseded_by, kind, finding_id),
        )
        self.commit()
        updated = bool(getattr(cur, "rowcount", 0))
        if updated:
            self._persist_resolution_to_git_notes(
                "finding", finding_id, resolution, superseded_by, resolution_kind=kind
            )
            self._sync_resolution_to_qdrant("project_findings", finding_id, kind, superseded_by)
        logger.info(
            f"{'✅' if updated else '⚠️'} Finding resolve {finding_id[:8]}...: {'updated' if updated else 'no match'}"
        )
        return updated

    def _sync_resolution_to_qdrant(self, table: str, artifact_id: str, kind, superseded_by) -> None:
        """Second layer after the read-time reconcile: stamp the vector point too,
        for readers that go to Qdrant directly. Best effort, never raises."""
        try:
            row = self._execute(f"SELECT project_id FROM {table} WHERE id = ?", (artifact_id,)).fetchone()
            if not row or not row[0]:
                return
            from empirica.core.qdrant.resolution_sync import mark_resolved_in_qdrant

            mark_resolved_in_qdrant(row[0], artifact_id, resolution_kind=kind, superseded_by=superseded_by)
        except Exception as exc:
            logger.debug(f"qdrant resolution sync skipped for {artifact_id[:8]}: {exc}")

    def _persist_resolution_to_git_notes(
        self,
        kind: str,
        id_arg: str,
        reason: str,
        superseded_by: str | None = None,
        resolution_kind: str | None = None,
    ) -> None:
        """B2: mirror a SQLite resolution into git notes (the canonical store) so a
        from-notes rebuild / multi-device sync preserves it instead of resurrecting
        the artifact as open. Best-effort + non-fatal (git may be unavailable, e.g.
        in tests). Notes are keyed by FULL id, so resolve any partial-id match to
        full ids first, then re-write each artifact's note via its store."""
        try:
            table = "project_findings" if kind == "finding" else "project_unknowns"
            where = "id LIKE ?" if len(id_arg) < 36 else "id = ?"
            match = f"{id_arg}%" if len(id_arg) < 36 else id_arg
            cur = self._execute(f"SELECT id FROM {table} WHERE {where}", (match,))
            ids = [r[0] for r in cur.fetchall()]
            if not ids:
                return
            if kind == "finding":
                from empirica.core.canonical.empirica_git.finding_store import GitFindingStore

                store = GitFindingStore()
                for fid in ids:
                    store.resolve_finding(fid, reason, superseded_by=superseded_by, resolution_kind=resolution_kind)
            else:
                from empirica.core.canonical.empirica_git.unknown_store import GitUnknownStore

                ustore = GitUnknownStore()
                for uid in ids:
                    ustore.resolve_unknown(uid, reason)
        except Exception as e:
            logger.debug(f"git-notes resolution persist skipped ({kind} {id_arg[:8]}): {e}")

    def log_dead_end(
        self,
        project_id: str,
        session_id: str,
        approach: str,
        why_failed: str,
        goal_id: str | None = None,
        subtask_id: str | None = None,
        subject: str | None = None,
        impact: float = 0.5,
        transaction_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        visibility: str | None = None,
        epistemic_source: str | None = None,
        description: str | None = None,
        source_ids: list[str] | None = None,
    ) -> str:
        """Log a project dead end (what didn't work)

        Args:
            impact: Impact score 0.0-1.0 (importance). Default 0.5 if not provided.
            transaction_id: Optional epistemic transaction ID (auto-derived if not provided).
            entity_type: Entity type (project, organization, contact, engagement).
            entity_id: Entity UUID.

        Returns:
            dead_end_id - new ID if created, existing ID if duplicate found
        """
        # Credentials never enter stored artifact text (cortex prop_2fs3axi5): scrub before dedupe, notes or embeddings.
        approach = redact_for_storage(approach)
        why_failed = redact_for_storage(why_failed)
        description = redact_for_storage(description)
        impact = require_impact(impact)  # prose never enters the numeric column (#415)
        # Check for duplicate existing dead end (full content match)
        existing_id = self._find_duplicate_dead_end(project_id, approach, why_failed) if self.merge_same_text else None
        if existing_id:
            logger.info(f"📝 Dead end deduplicated (duplicate exists): {approach[:50]}...")
            return existing_id

        dead_end_id = self.given_id or str(uuid.uuid4())

        if not entity_type:
            entity_type = "project"
        if not entity_id and entity_type == "project":
            entity_id = project_id

        # Auto-extract source file references from approach/why_failed text
        source_refs = {}
        try:
            from empirica.utils.finding_refs import parse_file_references

            combined_text = f"{approach} {why_failed}"
            file_refs = parse_file_references(combined_text)
            if file_refs:
                source_refs["files"] = file_refs
        except Exception:
            pass

        dead_end_data = {
            "approach": approach,
            "why_failed": why_failed,
            "description": description,  # optional rich markdown body
            "goal_id": goal_id,
            "subtask_id": subtask_id,
            "impact": impact,
            "transaction_id": transaction_id,
            "timestamp": time.time(),
            "source_refs": source_refs if source_refs else None,
        }

        visibility_tier = normalize_visibility(visibility)
        source_tag = normalize_epistemic_source(epistemic_source)

        self._execute(
            """
            INSERT INTO project_dead_ends (
                id, project_id, session_id, goal_id, subtask_id,
                approach, why_failed, created_timestamp, dead_end_data, subject,
                transaction_id, entity_type, entity_id, visibility, epistemic_source, impact
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                dead_end_id,
                project_id,
                session_id,
                goal_id,
                subtask_id,
                approach,
                why_failed,
                time.time(),
                json.dumps(dead_end_data),
                subject,
                transaction_id,
                entity_type,
                entity_id,
                visibility_tier,
                source_tag,
                impact,
            ),
        )

        self._attach_to_goal(dead_end_id, goal_id)
        self._attach_sources(dead_end_id, source_ids)
        self.commit()
        logger.info(f"💀 Dead end logged: {approach[:50]}...")

        return dead_end_id

    def add_reference_doc(
        self,
        project_id: str,
        doc_path: str,
        doc_type: str | None = None,
        description: str | None = None,
        visibility: str | None = None,
    ) -> str:
        """Add a reference document to project.

        Phase 1 of refdocs→sources unification (migration 046): writes
        to `epistemic_sources` with source_type='pointer' instead of the
        legacy `project_reference_docs` table. The reader companion
        (`get_project_reference_docs`) queries the same source-type and
        maps columns back to the legacy refdoc shape, so consumers
        (bootstrap formatter, extension) see no behavior change.
        """
        import os.path

        from empirica.core.canonical.empirica_git.due_note import note_new_source
        from empirica.data.visibility import normalize_visibility

        known = self._registered_source(doc_path)
        if known:
            return known
        doc_id = str(uuid.uuid4())
        basename = os.path.basename(doc_path) if doc_path else ""
        title = basename or doc_path or "refdoc"
        source_metadata = {
            "doc_type": doc_type,
            "original_doc_data": {
                "doc_path": doc_path,
                "doc_type": doc_type,
                "description": description,
            },
        }

        self._execute(
            """
            INSERT INTO epistemic_sources (
                id, project_id, session_id,
                source_type, source_url, title, description,
                confidence, epistemic_layer,
                supports_vectors, related_findings,
                discovered_by_ai, discovered_at,
                source_metadata, visibility
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?)
        """,
            (
                doc_id,
                project_id,
                "pointer",
                doc_path,
                title,
                description,
                0.7,
                "noetic",
                datetime.now(),
                json.dumps(source_metadata),
                # Named, never the column default: migration 049 made that 'shared', so an unnamed source became eligible
                # for Cortex without anyone choosing it (goal 30306836).
                normalize_visibility(visibility),  # as every sibling writer: 'LOCAL' or 'private' is local (sweep 2)
            ),
        )

        self.commit()
        note_new_source(self.conn, doc_id)
        logger.info(f"📄 Reference doc added (as source): {doc_path}")

        return doc_id

    def get_project_findings(
        self,
        project_id: str,
        limit: int | None = None,
        subject: str | None = None,
        depth: str = "moderate",
        uncertainty: float | None = None,
        include_resolved: bool = False,
    ) -> list[dict]:
        """
        Get findings for a project with deprecation filtering.

        Args:
            project_id: Project identifier
            limit: Optional limit on results (applied after filtering)
            subject: Optional subject filter
            depth: Relevance depth ("minimal", "moderate", "full", "complete", "auto")
            uncertainty: Epistemic uncertainty (for auto-depth, 0.0-1.0)
            include_resolved: History view. Resolved, superseded and retracted findings are kept for history and dropped from live
                retrieval by contract (resolve_finding); this read path feeds CHECK, POSTFLIGHT and bootstrap and returned them anyway.

        Returns:
            Filtered list of findings
        """
        if subject:
            query = """
                SELECT id, session_id, goal_id, subtask_id, finding, created_timestamp,
                       finding_data, subject, impact, project_id
                FROM project_findings
                WHERE project_id = ? AND subject = ?{resolved_filter}
                ORDER BY CASE
                    WHEN typeof(created_timestamp) IN ('real', 'integer')
                    THEN CAST(created_timestamp AS REAL)
                    WHEN created_timestamp NOT GLOB '*[^0-9.]*'
                    THEN CAST(created_timestamp AS REAL)
                    ELSE CAST(strftime('%s', created_timestamp) AS REAL)
                END DESC
            """
            params = (project_id, subject)
        else:
            query = """
                SELECT id, session_id, goal_id, subtask_id, finding, created_timestamp,
                       finding_data, subject, impact, project_id
                FROM project_findings
                WHERE project_id = ?{resolved_filter}
                ORDER BY CASE
                    WHEN typeof(created_timestamp) IN ('real', 'integer')
                    THEN CAST(created_timestamp AS REAL)
                    WHEN created_timestamp NOT GLOB '*[^0-9.]*'
                    THEN CAST(created_timestamp AS REAL)
                    ELSE CAST(strftime('%s', created_timestamp) AS REAL)
                END DESC
            """
            params = (project_id,)

        query = query.replace("{resolved_filter}", "" if include_resolved else " AND COALESCE(is_resolved, 0) = 0")
        cursor = self._execute(query, params)
        findings = [dict(row) for row in cursor.fetchall()]

        # Apply deprecation filtering
        from empirica.core.findings_deprecation import FindingsDeprecationEngine

        # Auto-depth based on uncertainty if requested
        if depth == "auto" and uncertainty is not None:
            if uncertainty > 0.5:
                depth = "full"
            elif uncertainty > 0.3:
                depth = "moderate"
            else:
                depth = "minimal"

        # Calculate relevance scores
        relevance_scores = [FindingsDeprecationEngine.calculate_relevance_score(f) for f in findings]

        # Filter by depth
        filtered = FindingsDeprecationEngine.filter_by_depth(
            findings, depth=depth, relevance_scores=relevance_scores, uncertainty=uncertainty or 0.5
        )

        # Apply limit if specified
        if limit:
            filtered = filtered[:limit]

        return filtered

    def get_project_unknowns(
        self, project_id: str, resolved: bool | None = None, subject: str | None = None, limit: int | None = None
    ) -> list[dict]:
        """Get unknowns for a project (project-scoped)."""
        query = """
            SELECT id, session_id, goal_id, subtask_id, unknown, is_resolved, resolved_by,
                   created_timestamp, resolved_timestamp, unknown_data, subject, impact, project_id
            FROM project_unknowns
            WHERE project_id = ?
        """
        params: list = [project_id]

        if subject:
            query += " AND subject = ?"
            params.append(subject)

        if resolved is not None:
            query += " AND is_resolved = ?"
            params.append(resolved)

        query += " ORDER BY created_timestamp DESC"

        if limit:
            query += f" LIMIT {limit}"

        cursor = self._execute(query, tuple(params))
        return [dict(row) for row in cursor.fetchall()]

    def get_project_assumptions(
        self, project_id: str, status: str | None = "unverified", limit: int | None = None
    ) -> list[dict]:
        """Assumptions for a project, newest first. `status=None` returns every status (unverified, verified, falsified)."""
        query = (
            "SELECT id, assumption, confidence, status, created_timestamp, goal_id "
            "FROM assumptions WHERE project_id = ?"
        )
        params: list = [project_id]
        if status is not None:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_timestamp DESC, rowid DESC"
        if limit:
            query += f" LIMIT {int(limit)}"
        cursor = self._execute(query, tuple(params))
        return [dict(row) for row in cursor.fetchall()]

    def get_project_decisions(self, project_id: str, limit: int | None = None) -> list[dict]:
        """Decisions for a project, newest first. SQLite holds them canonically; the vector store is a derived copy that cannot be rebuilt."""
        query = (
            "SELECT id, choice, rationale, reversibility, confidence_at_decision, created_timestamp "
            "FROM decisions WHERE project_id = ? ORDER BY created_timestamp DESC, rowid DESC"
        )
        if limit:
            query += f" LIMIT {int(limit)}"
        cursor = self._execute(query, (project_id,))
        return [dict(row) for row in cursor.fetchall()]

    def count_project_decisions(self, project_id: str) -> int:
        cursor = self._execute("SELECT COUNT(*) FROM decisions WHERE project_id = ?", (project_id,))
        return int(cursor.fetchone()[0])

    #: The relations that say something about two artifacts. `attached_to` is structure (an artifact to its goal, 2,328 of 3,731 edges on one
    #: practice) and `related` says almost nothing, so neither is listed.
    SEMANTIC_RELATIONS = (
        "evidence",
        "grounded_by",
        "caused_by",
        "raised_by",
        "invalidates",
        "resolves",
        "sourced_from",
    )

    def get_semantic_edges(self, ids: list[str]) -> list[dict]:
        """Semantic edges whose BOTH ends are in `ids`, newest first. Queried in chunks: a full-depth load can name thousands of artifacts."""
        wanted = set(ids)
        marks = ",".join("?" * len(self.SEMANTIC_RELATIONS))
        found: list[dict] = []
        ordered = list(wanted)
        for start in range(0, len(ordered), 400):
            chunk = ordered[start : start + 400]
            cursor = self._execute(
                f"SELECT from_id, to_id, relation, created_at FROM artifact_edges "
                f"WHERE from_id IN ({','.join('?' * len(chunk))}) AND relation IN ({marks})",
                (*chunk, *self.SEMANTIC_RELATIONS),
            )
            found.extend(dict(r) for r in cursor.fetchall() if r["to_id"] in wanted)
        found.sort(key=lambda e: (str(e["created_at"]), e["from_id"], e["to_id"], e["relation"]), reverse=True)
        return found

    def get_blindspot_status(self, project_id: str) -> dict:
        """Outcome counts and the time of the newest blindspot event among this project's sessions. Raises if the table is missing."""
        cursor = self._execute(
            "SELECT b.outcome, COUNT(*), MAX(b.created_timestamp) FROM blindspot_events b "
            "JOIN sessions s ON s.session_id = b.session_id WHERE s.project_id = ? GROUP BY b.outcome",
            (project_id,),
        )
        counts: dict[str, int] = {}
        last = None
        for outcome, n, newest in cursor.fetchall():
            counts[outcome] = n
            last = newest if last is None or (newest is not None and newest > last) else last
        return {
            "total": sum(counts.values()),
            "surfaced": counts.get("surfaced", 0),
            "acknowledged": counts.get("acknowledged", 0),
            "dismissed": counts.get("dismissed", 0),
            "regretted": counts.get("regretted", 0),
            "last_event_at": last,
        }

    def get_project_dead_ends(
        self, project_id: str, limit: int | None = None, subject: str | None = None
    ) -> list[dict]:
        """Get all dead ends for a project (project-scoped)."""
        query = """
            SELECT id, session_id, goal_id, subtask_id, approach, why_failed,
                   created_timestamp, dead_end_data, subject, project_id
            FROM project_dead_ends
            WHERE project_id = ?
        """
        params: list = [project_id]

        if subject:
            query += " AND subject = ?"
            params.append(subject)

        query += " ORDER BY created_timestamp DESC"

        if limit:
            query += f" LIMIT {limit}"

        cursor = self._execute(query, tuple(params))
        return [dict(row) for row in cursor.fetchall()]

    def get_project_reference_docs(self, project_id: str) -> list[dict]:
        """Get all reference docs for a project.

        Phase 1 of refdocs→sources unification (migration 046): reads
        from `epistemic_sources` WHERE source_type='pointer' and maps
        columns back to the legacy refdoc shape so existing consumers
        (bootstrap_formatter renders `doc.get('doc_path')` and
        `doc.get('doc_type')`, extension UI, AI bootstrap) see no
        behavior change.

        `doc_data` is reconstructed from `source_metadata.original_doc_data`
        for callers that introspected it. New writes don't preserve a
        meaningful `doc_data` beyond what's already in the other columns.
        """
        cursor = self._execute(
            """
            SELECT id, project_id, source_url, source_metadata,
                   description, discovered_at
            FROM epistemic_sources
            WHERE project_id = ?
              AND source_type = 'pointer'
              AND (archived IS NULL OR archived = 0)
            ORDER BY discovered_at DESC
        """,
            (project_id,),
        )
        rows = []
        for row in cursor.fetchall():
            d = dict(row)
            metadata_raw = d.pop("source_metadata", None)
            metadata = {}
            if isinstance(metadata_raw, str) and metadata_raw:
                try:
                    metadata = json.loads(metadata_raw)
                except (ValueError, TypeError):
                    metadata = {}
            # Project the source row back into the legacy refdoc shape
            # so consumers don't have to know about the migration.
            d["doc_path"] = d.pop("source_url", None)
            d["doc_type"] = metadata.get("doc_type")
            d["doc_data"] = metadata.get("original_doc_data") or {
                "doc_path": d.get("doc_path"),
                "doc_type": d.get("doc_type"),
                "description": d.get("description"),
            }
            # Convert ISO timestamp to epoch for legacy compat
            discovered_at = d.pop("discovered_at", None)
            if discovered_at is not None:
                try:
                    if isinstance(discovered_at, str):
                        # SQLite ISO format: 'YYYY-MM-DD HH:MM:SS[.ffffff]'
                        dt = datetime.fromisoformat(discovered_at.replace(" ", "T"))
                        d["created_timestamp"] = dt.timestamp()
                    elif isinstance(discovered_at, (int, float)):
                        d["created_timestamp"] = float(discovered_at)
                    else:
                        d["created_timestamp"] = 0.0
                except (ValueError, TypeError):
                    d["created_timestamp"] = 0.0
            else:
                d["created_timestamp"] = 0.0
            rows.append(d)
        return rows

    def log_mistake(
        self,
        session_id: str,
        mistake: str,
        why_wrong: str,
        cost_estimate: str | None = None,
        root_cause_vector: str | None = None,
        prevention: str | None = None,
        goal_id: str | None = None,
        project_id: str | None = None,
        transaction_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        visibility: str | None = None,
        epistemic_source: str | None = None,
        description: str | None = None,
        source_ids: list[str] | None = None,
        impact: float | None = None,
    ) -> str:
        """
        Log a mistake for learning and future prevention.

        Args:
            session_id: Session identifier
            mistake: What was done wrong
            why_wrong: Explanation of why it was wrong
            cost_estimate: Estimated time/effort wasted (e.g., "2 hours")
            root_cause_vector: Epistemic vector that caused the mistake (e.g., "KNOW", "CONTEXT")
            prevention: How to prevent this mistake in the future
            goal_id: Optional goal identifier this mistake relates to
            transaction_id: Optional epistemic transaction ID (auto-derived if not provided).
            entity_type: Entity type (project, organization, contact, engagement).
            entity_id: Entity UUID.

        Returns:
            mistake_id: UUID string
        """
        # Credentials never enter stored artifact text (cortex prop_2fs3axi5): scrub before dedupe, notes or embeddings.
        mistake = redact_for_storage(mistake)
        why_wrong = redact_for_storage(why_wrong)
        prevention = redact_for_storage(prevention)
        cost_estimate = redact_for_storage(cost_estimate)
        description = redact_for_storage(description)
        mistake_id = self.given_id or str(uuid.uuid4())

        if not entity_type:
            entity_type = "project"
        if not entity_id and entity_type == "project":
            entity_id = project_id

        # Build mistake_data JSON
        mistake_data = {
            "mistake": mistake,
            "why_wrong": why_wrong,
            "description": description,  # optional rich markdown body
            "cost_estimate": cost_estimate,
            "root_cause_vector": root_cause_vector,
            "prevention": prevention,
            "transaction_id": transaction_id,
        }

        visibility_tier = normalize_visibility(visibility)
        source_tag = normalize_epistemic_source(epistemic_source)

        self._execute(
            """
            INSERT INTO mistakes_made (
                id, session_id, goal_id, project_id, mistake, why_wrong,
                cost_estimate, root_cause_vector, prevention,
                created_timestamp, mistake_data, transaction_id,
                entity_type, entity_id, visibility, epistemic_source, impact
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                mistake_id,
                session_id,
                goal_id,
                project_id,
                mistake,
                why_wrong,
                cost_estimate,
                root_cause_vector,
                prevention,
                time.time(),
                json.dumps(mistake_data),
                transaction_id,
                entity_type,
                entity_id,
                visibility_tier,
                source_tag,
                0.5 if impact is None else require_impact(impact),
            ),
        )

        self._attach_to_goal(mistake_id, goal_id)
        self._attach_sources(mistake_id, source_ids)
        self.commit()
        logger.info(f"📝 Mistake logged: {mistake[:50]}...")

        return mistake_id

    def get_mistakes(self, session_id: str | None = None, goal_id: str | None = None, limit: int = 10) -> list[dict]:
        """
        Retrieve logged mistakes.

        Args:
            session_id: Optional filter by session
            goal_id: Optional filter by goal
            limit: Maximum number of results

        Returns:
            List of mistake dictionaries
        """
        if session_id and goal_id:
            cursor = self._execute(
                """
                SELECT * FROM mistakes_made
                WHERE session_id = ? AND goal_id = ?
                ORDER BY created_timestamp DESC
                LIMIT ?
            """,
                (session_id, goal_id, limit),
            )
        elif session_id:
            cursor = self._execute(
                """
                SELECT * FROM mistakes_made
                WHERE session_id = ?
                ORDER BY created_timestamp DESC
                LIMIT ?
            """,
                (session_id, limit),
            )
        elif goal_id:
            cursor = self._execute(
                """
                SELECT * FROM mistakes_made
                WHERE goal_id = ?
                ORDER BY created_timestamp DESC
                LIMIT ?
            """,
                (goal_id, limit),
            )
        else:
            cursor = self._execute(
                """
                SELECT * FROM mistakes_made
                ORDER BY created_timestamp DESC
                LIMIT ?
            """,
                (limit,),
            )

        return [dict(row) for row in cursor.fetchall()]

    def get_project_mistakes(self, project_id: str, limit: int | None = None) -> list[dict]:
        """Get mistakes for a project (uses direct project_id column)"""
        query = """
            SELECT mistake, prevention, cost_estimate, root_cause_vector, created_timestamp
            FROM mistakes_made
            WHERE project_id = ?
            ORDER BY created_timestamp DESC
        """
        if limit:
            query += f" LIMIT {limit}"

        cursor = self._execute(query, (project_id,))
        return [dict(row) for row in cursor.fetchall()]

    # =========================================================================
    # Assumptions (epistemic intent layer)
    # =========================================================================

    def log_assumption(
        self,
        project_id: str,
        session_id: str,
        assumption: str,
        confidence: float = 0.5,
        domain: str | None = None,
        goal_id: str | None = None,
        transaction_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        visibility: str | None = None,
        epistemic_source: str | None = None,
        description: str | None = None,
        source_ids: list[str] | None = None,
    ) -> str:
        """Log an unverified belief to the assumptions table."""
        # Credentials never enter stored artifact text (cortex prop_2fs3axi5): scrub before dedupe, notes or embeddings.
        assumption = redact_for_storage(assumption)
        description = redact_for_storage(description)
        assumption_id = str(uuid.uuid4())

        if not entity_type:
            entity_type = "project"
        if not entity_id and entity_type == "project":
            entity_id = project_id

        visibility_tier = normalize_visibility(visibility)
        source_tag = normalize_epistemic_source(epistemic_source)

        self._execute(
            """
            INSERT INTO assumptions (
                id, assumption, confidence, status,
                entity_type, entity_id, project_id, session_id,
                transaction_id, goal_id, created_timestamp, visibility, epistemic_source,
                description, domain
            ) VALUES (?, ?, ?, 'unverified', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                assumption_id,
                assumption,
                confidence,
                entity_type,
                entity_id,
                project_id,
                session_id,
                transaction_id,
                goal_id,
                time.time(),
                visibility_tier,
                source_tag,
                description,
                domain,
            ),
        )

        self._attach_to_goal(assumption_id, goal_id)
        self._attach_sources(assumption_id, source_ids)
        self.commit()
        return assumption_id

    # =========================================================================
    # Decisions (epistemic intent layer)
    # =========================================================================

    def log_decision(
        self,
        project_id: str,
        session_id: str,
        choice: str,
        rationale: str,
        alternatives: str | None = None,
        confidence: float = 0.7,
        reversibility: str = "exploratory",
        goal_id: str | None = None,
        transaction_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        evidence_refs: list[str] | None = None,
        visibility: str | None = None,
        epistemic_source: str | None = None,
        description: str | None = None,
        source_ids: list[str] | None = None,
        domain: str | None = None,
    ) -> str:
        """Log a decision choice point to the decisions table."""
        # Credentials never enter stored artifact text (cortex prop_2fs3axi5): scrub before dedupe, notes or embeddings.
        choice = redact_for_storage(choice)
        rationale = redact_for_storage(rationale)
        alternatives = redact_for_storage(alternatives)
        description = redact_for_storage(description)
        decision_id = str(uuid.uuid4())

        if not entity_type:
            entity_type = "project"
        if not entity_id and entity_type == "project":
            entity_id = project_id

        evidence_refs_json = json.dumps(evidence_refs) if evidence_refs else None
        visibility_tier = normalize_visibility(visibility)
        source_tag = normalize_epistemic_source(epistemic_source)

        self._execute(
            """
            INSERT INTO decisions (
                id, choice, alternatives, rationale,
                confidence_at_decision, reversibility,
                entity_type, entity_id, project_id, session_id,
                transaction_id, goal_id, created_timestamp, evidence_refs, visibility,
                epistemic_source, description, domain
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                decision_id,
                choice,
                alternatives,
                rationale,
                confidence,
                reversibility,
                entity_type,
                entity_id,
                project_id,
                session_id,
                transaction_id,
                goal_id,
                time.time(),
                evidence_refs_json,
                visibility_tier,
                source_tag,
                description,
                domain,
            ),
        )

        self._attach_to_goal(decision_id, goal_id)
        self._attach_sources(decision_id, source_ids)
        self.commit()
        return decision_id
