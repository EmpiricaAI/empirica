"""
Global learnings: cross-project knowledge aggregation and dead-end detection.
"""

from __future__ import annotations

from empirica.core.qdrant.collections import (
    _eidetic_collection,
    _episodic_collection,
    _global_learnings_collection,
    _memory_collection,
)
from empirica.core.qdrant.connection import (
    _check_qdrant_available,
    _get_embedding_safe,
    _get_qdrant_client,
    _get_qdrant_imports,
    _get_vector_size,
    logger,
)

#: Metadata key marking a lesson this practice INGESTED rather than authored.
#: Permanent: it is what stops the lesson re-entering the pool under our name.
ORIGIN_KEY = "origin_practice"

#: Preview length for the ranked `text` field. The full string rides in
#: `text_full` whenever it exceeds this — see the inversion note in the payload.
_TEXT_PREVIEW = 500


def _global_point_id(item_id: str) -> int:
    """The numeric Qdrant point id an artifact has in global_learnings: the same artifact always lands on (and is found at) one id."""
    import hashlib

    return int(hashlib.md5(f"global_{item_id}".encode()).hexdigest()[:15], 16)


def embed_to_global(
    item_id: str,
    text: str,
    item_type: str,
    project_id: str,
    session_id: str | None = None,
    impact: float | None = None,
    resolved_by: str | None = None,
    timestamp: str | None = None,
    tags: list[str] | None = None,
    record: dict | None = None,
) -> bool:
    """
    Embed a high-impact item to global learnings collection.
    Use for findings with impact > 0.7, resolved unknowns, and significant dead ends.

    Returns True if successful, False if Qdrant not available.
    """
    if not _check_qdrant_available():
        return False

    try:
        _, Distance, VectorParams, PointStruct = _get_qdrant_imports()
        client = _get_qdrant_client()
        if client is None:
            return False
        coll = _global_learnings_collection()

        # Ensure collection exists
        if not client.collection_exists(coll):
            vector_size = _get_vector_size()
            client.create_collection(coll, vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE))

        vector = _get_embedding_safe(text)
        if vector is None:
            return False

        payload = {
            "type": item_type,
            "text": text[:_TEXT_PREVIEW] if text else None,
            # THE CONDITION WAS INVERTED. `text_full` was set only when the text
            # already fitted in `text` — so it was None in exactly the case it
            # exists for, and the overflow was gone. Measured 2026-08-21: 483 of
            # 991 live points carry a 500-char cut with no full copy, so half this
            # pool is truncated mid-sentence and nothing says so. A peer reading
            # them gets a fragment that looks like a whole thought.
            "text_full": text if text and len(text) > _TEXT_PREVIEW else None,
            # Say when the preview is a preview. Without this a consumer cannot
            # tell a short complete text from a long truncated one — the
            # completeness of a response has to be checkable from the response.
            "truncated": bool(text and len(text) > _TEXT_PREVIEW),
            "project_id": project_id,
            "session_id": session_id,
            "impact": impact,
            "resolved_by": resolved_by,
            "timestamp": timestamp,
            "tags": tags or [],
            # The complete artifact, when the caller has one. Present for lessons
            # so they can be ingested faithfully; absent for findings, which are
            # local descriptions and are not meant to be copied across a practice
            # boundary in the first place.
            "record": record,
        }

        point_id = _global_point_id(item_id)

        point = PointStruct(id=point_id, vector=vector, payload=payload)
        client.upsert(collection_name=coll, points=[point])
        return True
    except Exception as e:
        logger.warning(f"Failed to embed to global: {e}")
        return False


#: The sharing policies that AUTHORISE a lesson to leave the practice.
#: `private` and `project` are deliberate refusals; `licensed` is a commercial
#: decision that needs a rights check this layer cannot make, so it stays out
#: until that check exists rather than being quietly treated as public.
FEDERATED_POLICIES: tuple[str, ...] = ("org", "public")

#: Visibility tiers that authorize an artifact to be federated to the global pool.
#: 'local' is explicitly excluded; it is machine-local and never shared.
FEDERATED_VISIBILITY: tuple[str, ...] = ("shared", "public")


def _is_ingested(storage, lesson_id: str) -> bool:
    """Was this lesson authored by a peer and pulled in here?

    Errs toward TRUE on an unreadable record. Wrongly withholding one of our own
    lessons costs a peer a pattern they can ask for; wrongly republishing a peer's
    lesson under our name is unrecoverable once it has been retrieved.
    """
    try:
        lesson = storage.get_lesson(lesson_id, layer="warm")
        if lesson is None:
            return False
        # ONLY `origin_practice`. Keying on `created_by` looked equivalent and was
        # not: all 17 federating lessons here set it, so that version withheld
        # every lesson this practice publishes. Caught by running it, not reading it.
        return bool(getattr(lesson, ORIGIN_KEY, None))
    except Exception as e:
        logger.debug(f"origin check failed for {lesson_id}, withholding: {e}")
        return True


def _lesson_record(storage, lesson_id: str) -> dict | None:
    """The full serialised lesson, for a peer to reconstruct rather than paraphrase.

    Read from the WARM layer explicitly: the default `auto` path returns a hot
    cache entry, which is a summary and would publish a partial record while
    looking like a whole one.
    """
    try:
        lesson = storage.get_lesson(lesson_id, layer="warm")
        return lesson.to_dict() if lesson is not None and hasattr(lesson, "to_dict") else None
    except Exception as e:
        logger.debug(f"lesson record unavailable for {lesson_id}: {e}")
        return None


def sync_lessons_to_global(project_id: str, db_path: str | None = None) -> dict:
    """Publish this practice's shareable lessons into the cross-practice pool.

    **The gap this closes.** The vocabulary says a *finding* describes local state
    and a *lesson* transfers a pattern across the practice boundary. Measured
    2026-08-21, `global_learnings` held 954 points — 954 findings and **zero
    lessons**. The only artifact type defined to federate was the only one that
    never did, so `project-search --global` could surface a peer's local
    description and never their transferable pattern.

    **Gated on the AUTHORED policy, not on impact.** The finding sync selects on
    `impact >= 0.7` because impact is the right question about an observation.
    Sharing is not a magnitude, it is a decision the practitioner made — and
    `sharing_policy` was an authored, indexed field that governed nothing: a
    lesson published `public` propagated exactly as far as one marked `private`.

    **Superseded lessons do not propagate.** Federating a retired lesson is worse
    than not federating it: it arrives at a peer with no local supersession edge
    to suppress it, so the one practice that knows it was replaced is the only
    one that stops serving it.

    Returns a BREAKDOWN, never a bare count. `{"synced": 0}` alone cannot
    distinguish "nothing was eligible" from "Qdrant is down" from "every write
    failed", and those need different responses.
    """
    out = {
        "synced": 0,
        "eligible": 0,
        "withheld_superseded": 0,
        "withheld_foreign": 0,
        "failed": 0,
        "skipped_reason": None,
    }
    if not _check_qdrant_available():
        out["skipped_reason"] = "qdrant_unavailable"
        return out

    try:
        import sqlite3

        from empirica.core.lessons.storage import get_lesson_storage

        storage = get_lesson_storage()
        retired = set(storage.superseded_ids())
        conn: sqlite3.Connection = storage._conn
        placeholders = ", ".join("?" for _ in FEDERATED_POLICIES)
        rows = conn.execute(
            f"SELECT id, name, description, domain, sharing_policy, abstraction_level "
            f"FROM lessons WHERE sharing_policy IN ({placeholders})",
            FEDERATED_POLICIES,
        ).fetchall()
    except Exception as e:
        logger.warning(f"lesson global-sync could not read the lesson store: {e}")
        out["skipped_reason"] = f"store_unreadable: {e}"
        return out

    for lid, name, description, domain, policy, level in rows:
        out["eligible"] += 1
        if lid in retired:
            out["withheld_superseded"] += 1
            continue
        # A lesson we INGESTED never goes back out. Republishing it would give it a
        # new author on every hop, and after two hops nobody can say whose pattern
        # it was — provenance does not degrade gracefully, it dissolves. The peer
        # who wrote it is the only one who publishes it.
        if _is_ingested(storage, lid):
            out["withheld_foreign"] += 1
            continue
        # Name AND description: a lesson's name is the pattern's handle and the
        # description is what makes it actionable at the far end. Embedding the
        # description alone would make a peer's search hit a body with no title.
        text = f"{name}\n\n{description or ''}".strip()
        ok = embed_to_global(
            item_id=f"lesson_{lid}",
            text=text,
            item_type="lesson",
            project_id=project_id,
            tags=[t for t in ("lesson", domain or None, level or None, policy) if t],
            # The full record, so a peer can INGEST rather than only read. Without
            # it the pool carries a name and a description — enough to recognise a
            # pattern, never enough to replay one, because the steps and the
            # expected deltas are exactly what is missing.
            record=_lesson_record(storage, lid),
        )
        if ok:
            out["synced"] += 1
        else:
            out["failed"] += 1

    if out["failed"]:
        logger.warning(
            f"lesson global-sync: {out['failed']} of {out['eligible']} eligible lesson(s) failed to embed — "
            "peers will not see them, and nothing else reports this"
        )
    return out


#: How many extra lesson CANDIDATES a `--global` search pulls in before ranking.
#: Small on purpose: it buys lessons a place in the candidate set they lose on
#: volume alone (954 findings to 10 lessons the day this landed), and nothing
#: more — the merge re-sorts by score, so an uncompetitive lesson still loses.
_LESSON_SLOTS = 2


def _global_hit(r) -> dict:
    payload = r.payload or {}
    return {
        "score": getattr(r, "score", 0.0) or 0.0,
        "type": payload.get("type"),
        "text": payload.get("text"),
        "text_full": payload.get("text_full"),
        "truncated": bool(payload.get("truncated")),
        "project_id": payload.get("project_id"),
        "session_id": payload.get("session_id"),
        "impact": payload.get("impact"),
        "tags": payload.get("tags", []),
    }


def _reserve_lesson_slots(client, coll, qvec, hits: list[dict], limit: int, base_filter) -> list[dict]:
    """Give lessons a fair shot at the result set. NOT a guarantee — read on.

    Runs a second lesson-restricted query for the shortfall, merges, and re-sorts
    by score. So a lesson that is COMPETITIVE now appears where volume alone would
    have buried it, and a lesson that is not competitive still does not appear.
    Verified both ways on the live pool: two lesson-shaped questions each surfaced
    the right lesson at its true score behind better-matching findings, and a
    release-process question surfaced none.

    Say it precisely because the tempting phrasing — *ensures N lessons appear* —
    would be false, and a docstring that overstates a mechanism is how the next
    reader comes to trust a floor that was never there.

    Fail-open: any error returns the original ranking untouched. A retrieval
    nicety must never be able to empty a result set.
    """
    try:
        already = sum(1 for h in hits if h.get("type") == "lesson")
        shortfall = _LESSON_SLOTS - already
        if shortfall <= 0:
            return hits

        from qdrant_client.models import FieldCondition, Filter, MatchAny

        cond = [FieldCondition(key="type", match=MatchAny(any=["lesson"]))]
        if base_filter is not None and getattr(base_filter, "must", None):
            cond = list(base_filter.must) + cond
        lesson_res = client.query_points(
            collection_name=coll, query=qvec, query_filter=Filter(must=cond), limit=shortfall, with_payload=True
        )
        seen = {(h.get("type"), h.get("text")) for h in hits}
        extra = [_global_hit(r) for r in lesson_res.points]
        extra = [e for e in extra if (e.get("type"), e.get("text")) not in seen]
        if not extra:
            return hits

        keep = [h for h in hits if h.get("type") == "lesson"]
        others = sorted((h for h in hits if h.get("type") != "lesson"), key=lambda h: h["score"], reverse=True)
        merged = keep + extra + others
        return sorted(merged, key=lambda h: h["score"], reverse=True)[:limit]
    except Exception as e:
        logger.debug(f"lesson slot reservation skipped: {e}")
        return hits


def search_global(
    query_text: str, item_types: list[str] | None = None, min_impact: float | None = None, limit: int = 10
) -> list[dict]:
    """
    Search global learnings across all projects.

    Args:
        query_text: Semantic search query
        item_types: Filter by type (finding, unknown_resolved, dead_end)
        min_impact: Filter by minimum impact score
        limit: Maximum results

    Returns:
        List of matching items with scores and metadata
    """
    if not _check_qdrant_available():
        return []

    qvec = _get_embedding_safe(query_text)
    if qvec is None:
        return []

    try:
        client = _get_qdrant_client()
        if client is None:
            return []
        coll = _global_learnings_collection()

        if not client.collection_exists(coll):
            return []

        # Build filter if needed
        query_filter = None
        if item_types or min_impact:
            from qdrant_client.models import FieldCondition, Filter, MatchAny, Range

            conditions = []
            if item_types:
                conditions.append(FieldCondition(key="type", match=MatchAny(any=item_types)))
            if min_impact:
                conditions.append(FieldCondition(key="impact", range=Range(gte=min_impact)))
            if conditions:
                query_filter = Filter(must=conditions)

        results = client.query_points(
            collection_name=coll, query=qvec, query_filter=query_filter, limit=limit, with_payload=True
        )
        hits = [_global_hit(r) for r in results.points]

        # Reserve slots for LESSONS, unless the caller asked for specific types.
        #
        # Publishing lessons into this pool is not enough on its own: measured the
        # day lessons first landed here, the pool held 954 findings and 10
        # lessons, so pure-cosine ranking returns three findings for a question a
        # lesson answers directly. The pool is 95:1 by volume and a lesson loses
        # on frequency, not on fit — which reproduces the very gap publishing them
        # was meant to close, one layer down.
        #
        # A finding DESCRIBES this practice's local state; a lesson TRANSFERS a
        # pattern. A cross-practice query wants the second kind and can only be
        # served it if the ranking is told so.
        if not item_types and _LESSON_SLOTS:
            hits = _reserve_lesson_slots(client, coll, qvec, hits, limit, query_filter)
        return hits
    except Exception as e:
        logger.debug(f"search_global failed: {e}")
        return []


def search_cross_project(
    query_text: str,
    exclude_project_id: str | None = None,
    collections_to_search: list[str] | None = None,
    limit: int = 5,
    min_points: int = 1,
) -> list[dict]:
    """
    Search across ALL registered projects' Qdrant collections.

    Unlike search_global() which only queries the global_learnings collection,
    this iterates all project_*_{collection} collections in Qdrant and returns
    merged, ranked results.

    Args:
        query_text: Semantic search query
        exclude_project_id: Skip this project (usually the current one)
        collections_to_search: Which collection types to search.
            Default: ["memory", "eidetic", "episodic"]
        limit: Max results per project per collection type
        min_points: Skip collections with fewer points than this
    Returns:
        List of results sorted by score, tagged with source project_id
    """
    if not _check_qdrant_available():
        return []

    qvec = _get_embedding_safe(query_text)
    if qvec is None:
        return []

    client = _get_qdrant_client()
    if client is None:
        return []

    if collections_to_search is None:
        collections_to_search = ["memory", "eidetic", "episodic"]

    # Discover all project IDs from Qdrant collection names
    all_collections = [c.name for c in client.get_collections().collections]
    project_ids = set()
    for cname in all_collections:
        if cname.startswith("project_") and "_" in cname[8:]:
            pid = cname[8 : cname.rindex("_")]
            project_ids.add(pid)

    if exclude_project_id:
        project_ids.discard(exclude_project_id)

    # Collection name builders
    collection_builders = {
        "memory": _memory_collection,
        "eidetic": _eidetic_collection,
        "episodic": _episodic_collection,
    }

    all_results = []

    for pid in project_ids:
        for coll_type in collections_to_search:
            builder = collection_builders.get(coll_type)
            if not builder:
                continue

            coll_name = builder(pid)
            if coll_name not in all_collections:
                continue

            hits = _query_collection_safe(client, coll_name, qvec, limit, min_points)
            for r in hits:
                result = _build_cross_project_result(r, pid, coll_type)
                if coll_type == "eidetic" and result["type"] == "code_api":
                    continue  # module signatures crowd out facts; project-search --type code asks for them
                all_results.append(result)

    deduped = _deduplicate_results(all_results)
    deduped.sort(key=lambda x: x["score"], reverse=True)
    return deduped[: limit * 3]  # Return more results since they span projects


def _query_collection_safe(client, coll_name, qvec, limit, min_points):
    """Query a Qdrant collection, returning empty list on failure."""
    try:
        info = client.get_collection(coll_name)
        if info.points_count < min_points:
            return []

        hits = client.query_points(
            collection_name=coll_name,
            query=qvec,
            limit=limit,
            with_payload=True,
        )
        return hits.points
    except Exception as e:
        logger.debug(f"cross-project search {coll_name} failed: {e}")
        return []


def _build_cross_project_result(r, pid, coll_type):
    """Build a result dict from a Qdrant point for cross-project search."""
    payload = r.payload or {}
    score = getattr(r, "score", 0.0) or 0.0

    result = {
        "score": score,
        "project_id": pid,
        "collection_type": coll_type,
        "type": payload.get("type", coll_type),
    }

    if coll_type == "memory":
        result["text"] = payload.get("text", "")
        result["impact"] = payload.get("impact")
        result["session_id"] = payload.get("session_id")
    elif coll_type == "eidetic":
        result["content"] = payload.get("content", "")
        result["confidence"] = payload.get("confidence")
        result["domain"] = payload.get("domain")
    elif coll_type == "episodic":
        result["narrative"] = payload.get("narrative", "")
        result["outcome"] = payload.get("outcome")

    return result


def _deduplicate_results(all_results):
    """Deduplicate results by content across collection types."""
    seen_content = {}
    deduped = []
    for r in all_results:
        text = r.get("text") or r.get("content") or r.get("narrative") or ""
        key = " ".join(text.strip().lower().split())
        if key and key in seen_content:
            if r["score"] > seen_content[key]["score"]:
                deduped.remove(seen_content[key])
                seen_content[key] = r
                deduped.append(r)
        else:
            if key:
                seen_content[key] = r
            deduped.append(r)
    return deduped


def sync_high_impact_to_global(project_id: str, min_impact: float = 0.7) -> int:
    """
    Sync high-impact findings and resolved unknowns from a project to global collection.
    Only syncs shared/public, unresolved artifacts.
    Called during project-embed --global or manually.

    Returns number of items synced.
    """
    if not _check_qdrant_available():
        return 0

    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase()
    try:
        synced = 0
        visibility_placeholders = ", ".join("?" for _ in FEDERATED_VISIBILITY)

        # Get high-impact current findings (not retired) with shared/public visibility
        cursor = db.conn.cursor()
        cursor.execute(
            f"""
            SELECT id, finding, impact, session_id, created_timestamp
            FROM project_findings
            WHERE project_id = ? AND impact >= ? AND COALESCE(visibility,'local') IN ({visibility_placeholders}) AND COALESCE(is_resolved,0) = 0
        """,
            (project_id, min_impact) + FEDERATED_VISIBILITY,
        )

        for row in cursor.fetchall():
            if embed_to_global(
                item_id=row[0],
                text=row[1],
                item_type="finding",
                project_id=project_id,
                session_id=row[3],
                impact=row[2],
                timestamp=str(row[4]),
            ):
                synced += 1

        # Get resolved unknowns (these contain valuable resolution patterns) with shared/public visibility
        cursor.execute(
            f"""
            SELECT id, unknown, resolved_by, session_id, resolved_timestamp
            FROM project_unknowns
            WHERE project_id = ? AND is_resolved = 1 AND resolved_by IS NOT NULL AND COALESCE(visibility,'local') IN ({visibility_placeholders})
        """,
            (project_id,) + FEDERATED_VISIBILITY,
        )

        for row in cursor.fetchall():
            resolution_text = f"Unknown: {row[1]}\nResolved by: {row[2]}"
            if embed_to_global(
                item_id=row[0],
                text=resolution_text,
                item_type="unknown_resolved",
                project_id=project_id,
                session_id=row[3],
                resolved_by=row[2],
                timestamp=str(row[4]) if row[4] else None,
            ):
                synced += 1

        # Get dead ends (anti-patterns to avoid) with shared/public visibility
        cursor.execute(
            f"""
            SELECT id, approach, why_failed, session_id, created_timestamp
            FROM project_dead_ends
            WHERE project_id = ? AND COALESCE(visibility,'local') IN ({visibility_placeholders})
        """,
            (project_id,) + FEDERATED_VISIBILITY,
        )

        for row in cursor.fetchall():
            deadend_text = f"Approach: {row[1]}\nWhy failed: {row[2]}"
            if embed_to_global(
                item_id=row[0],
                text=deadend_text,
                item_type="dead_end",
                project_id=project_id,
                session_id=row[3],
                timestamp=str(row[4]),
            ):
                synced += 1

        return synced
    except Exception as e:
        logger.warning(f"Failed to sync to global: {e}")
        return 0
    finally:
        db.close()


def purge_ineligible_from_global(project_id: str, *, apply: bool = False) -> dict:
    """Remove from global_learnings the points this project's own ineligible artifacts left there.

    `sync_high_impact_to_global` now federates only shared/public, unresolved artifacts. Points written before that stay in the pool
    until something removes them, and the pool is read by peers: a finding that was never authorised to leave (local tier), a
    retracted or otherwise resolved finding, a local dead end or unknown keeps being served by `--global` searches. This finds
    them by recomputing the point id of each such artifact of THIS project and looking only at those ids, so a peer's points are
    never touched. David's ruling 2026-10-06 (filter forward and purge existing).

    DRY-RUN unless `apply=True`: the result says how many ineligible points are present either way. Never raises.
    Returns {ok, applied, candidates, present, deleted, by_type, error?}.
    """
    result: dict = {"ok": False, "applied": bool(apply), "candidates": 0, "present": 0, "deleted": 0, "by_type": {}}
    if not _check_qdrant_available():
        result["error"] = "qdrant unavailable"
        return result
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            marks = ", ".join("?" for _ in FEDERATED_VISIBILITY)
            queries = {
                "finding": f"SELECT id FROM project_findings WHERE project_id = ? AND (COALESCE(visibility,'local') NOT IN ({marks}) OR COALESCE(is_resolved,0) = 1)",
                "unknown": f"SELECT id FROM project_unknowns WHERE project_id = ? AND COALESCE(visibility,'local') NOT IN ({marks})",
                "dead_end": f"SELECT id FROM project_dead_ends WHERE project_id = ? AND COALESCE(visibility,'local') NOT IN ({marks})",
            }
            owners: dict[int, str] = {}
            cursor = db.conn.cursor()
            for kind, sql in queries.items():
                cursor.execute(sql, (project_id, *FEDERATED_VISIBILITY))
                for row in cursor.fetchall():
                    owners[_global_point_id(row[0])] = kind
        finally:
            db.close()
        result["candidates"] = len(owners)
        client = _get_qdrant_client()
        coll = _global_learnings_collection()
        if client is None or not owners or not client.collection_exists(coll):
            result["ok"] = client is not None
            return result
        ids = list(owners)
        present: list[int] = []
        for start in range(0, len(ids), 256):
            present += [
                p.id for p in client.retrieve(collection_name=coll, ids=ids[start : start + 256], with_payload=False)
            ]
        result["present"] = len(present)
        for pid in present:
            result["by_type"][owners[pid]] = result["by_type"].get(owners[pid], 0) + 1  # pyright: ignore[reportIndexIssue]
        if apply and present:
            client.delete(collection_name=coll, points_selector=present)
            result["deleted"] = len(present)
        result["ok"] = True
        return result
    except Exception as e:
        logger.warning(f"Failed to purge ineligible points from global: {e}")
        result["error"] = f"{type(e).__name__}: {e}"
        return result


# ============================================================================
# DEAD END SPECIFIC - Branch divergence and anti-pattern detection
# ============================================================================


def embed_dead_end_with_branch_context(
    project_id: str,
    dead_end_id: str,
    approach: str,
    why_failed: str,
    session_id: str | None = None,
    branch_id: str | None = None,
    winning_branch_id: str | None = None,
    score_diff: float | None = None,
    preflight_vectors: dict | None = None,
    postflight_vectors: dict | None = None,
    timestamp: str | None = None,
) -> bool:
    """
    Embed a dead end with full branch context for similarity search.
    Use when a branch loses epistemic merge - captures divergence pattern.

    Args:
        project_id: Project ID
        dead_end_id: Unique ID for this dead end
        approach: Description of the approach that failed
        why_failed: Reason for failure
        session_id: Session ID
        branch_id: ID of the losing branch
        winning_branch_id: ID of the winning branch
        score_diff: Epistemic score difference
        preflight_vectors: Initial epistemic vectors
        postflight_vectors: Final epistemic vectors
        timestamp: When this dead end was recorded

    Returns:
        True if successful, False if Qdrant not available
    """
    if not _check_qdrant_available():
        return False

    try:
        _, Distance, VectorParams, PointStruct = _get_qdrant_imports()
        client = _get_qdrant_client()
        if client is None:
            return False
        coll = _memory_collection(project_id)

        # Ensure collection exists
        if not client.collection_exists(coll):
            vector_size = _get_vector_size()
            client.create_collection(coll, vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE))

        # Rich text for embedding - captures what was tried and why it failed
        text = f"Dead end approach: {approach}\nWhy failed: {why_failed}"

        vector = _get_embedding_safe(text)
        if vector is None:
            return False

        # Rich payload for filtering and analysis
        payload = {
            "type": "dead_end",
            "text": text[:500],
            "approach": approach,
            "why_failed": why_failed,
            "session_id": session_id,
            "branch_id": branch_id,
            "winning_branch_id": winning_branch_id,
            "score_diff": score_diff,
            "preflight_vectors": preflight_vectors,
            "postflight_vectors": postflight_vectors,
            "timestamp": timestamp,
            "is_branch_deadend": branch_id is not None,
        }

        # Use hash of dead_end_id for numeric Qdrant point ID
        import hashlib

        point_id = int(hashlib.md5(dead_end_id.encode()).hexdigest()[:15], 16)

        point = PointStruct(id=point_id, vector=vector, payload=payload)
        client.upsert(collection_name=coll, points=[point])
        return True
    except Exception as e:
        logger.warning(f"Failed to embed dead end with branch context: {e}")
        return False


def search_similar_dead_ends(
    project_id: str, query_approach: str, include_branch_deadends: bool = True, limit: int = 5
) -> list[dict]:
    """
    Search for similar past dead ends before starting a new approach.
    Use this in NOETIC phase to avoid repeating known failures.

    Args:
        project_id: Project ID
        query_approach: Description of the approach you're considering
        include_branch_deadends: Include dead ends from branch divergence
        limit: Maximum results

    Returns:
        List of similar dead ends with scores and context
    """
    if not _check_qdrant_available():
        return []

    qvec = _get_embedding_safe(f"Dead end approach: {query_approach}")
    if qvec is None:
        return []

    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        client = _get_qdrant_client()
        if client is None:
            return []
        coll = _memory_collection(project_id)

        if not client.collection_exists(coll):
            return []

        # Filter for dead_end type only
        conditions = [FieldCondition(key="type", match=MatchValue(value="dead_end"))]

        # Optionally filter out branch dead ends
        if not include_branch_deadends:
            conditions.append(FieldCondition(key="is_branch_deadend", match=MatchValue(value=False)))

        query_filter = Filter(must=conditions)

        results = client.query_points(
            collection_name=coll, query=qvec, query_filter=query_filter, limit=limit, with_payload=True
        )

        return [
            {
                "score": getattr(r, "score", 0.0) or 0.0,
                "approach": (r.payload or {}).get("approach"),
                "why_failed": (r.payload or {}).get("why_failed"),
                "session_id": (r.payload or {}).get("session_id"),
                "branch_id": (r.payload or {}).get("branch_id"),
                "score_diff": (r.payload or {}).get("score_diff"),
                "is_branch_deadend": (r.payload or {}).get("is_branch_deadend", False),
            }
            for r in results.points
        ]
    except Exception as e:
        logger.debug(f"search_similar_dead_ends failed: {e}")
        return []


def search_global_dead_ends(query_approach: str, limit: int = 5) -> list[dict]:
    """
    Search for similar dead ends across ALL projects (global learnings).
    Use to avoid repeating mistakes made in other projects.

    Args:
        query_approach: Description of the approach you're considering
        limit: Maximum results

    Returns:
        List of similar dead ends from any project
    """
    if not _check_qdrant_available():
        return []

    return search_global(query_text=f"Dead end approach: {query_approach}", item_types=["dead_end"], limit=limit)


def fetch_global_lesson(lesson_id: str) -> dict | None:
    """The full record for one shared lesson, by its id, for ingestion.

    Ingestion is ON DEMAND — the practitioner asks for a specific lesson they saw
    in a cross-practice search. Auto-ingesting everything shared would turn the
    local store into an unfiltered peer feed, and the store should hold what its
    practitioner chose to hold.

    Returns None when the point is absent or carries no named record. That is the
    whole of the check HERE — it deliberately does not judge whether the record is
    replayable, because "has steps" has to be decided against the AUTHORING shape
    and this layer does not know it. `_ingest_from_global` applies that filter and
    refuses a stepless record there; do not re-derive the rule in this function, or
    the two copies will disagree about what a usable lesson is.

    The refusal matters because an ingestion built from `text` alone reconstructs a
    name and a description and silently drops the steps and expected deltas — the
    difference between a lesson you can replay and a paraphrase you cannot.
    """
    if not _check_qdrant_available():
        return None
    try:
        client = _get_qdrant_client()
        if client is None:
            return None
        coll = _global_learnings_collection()
        if not client.collection_exists(coll):
            return None

        import hashlib

        point_id = int(hashlib.md5(f"global_lesson_{lesson_id}".encode()).hexdigest()[:15], 16)
        points = client.retrieve(collection_name=coll, ids=[point_id], with_payload=True)
        if not points:
            return None
        payload = points[0].payload or {}
        record = payload.get("record")
        if not isinstance(record, dict) or not record.get("name"):
            return None
        return {"record": record, "origin_project_id": payload.get("project_id"), "tags": payload.get("tags") or []}
    except Exception as e:
        logger.debug(f"fetch_global_lesson({lesson_id}) failed: {e}")
        return None
