# Empirica Serve API Reference

The `empirica serve` daemon is a localhost FastAPI server that provides REST endpoints
for the Empirica Chrome extension. The extension extracts epistemic artifacts client-side
(in TypeScript) and sends them to this daemon for storage in the Empirica database.

**Security model:** Localhost-only by default (`127.0.0.1`). For the same-box extension
case the security boundary is the network interface, not CORS (which is configured to
allow `chrome-extension://` and localhost origins).

Two surfaces change this picture when the daemon is bound **beyond loopback**:

- **`POST /api/v1/entities`** (the contact-mint endpoint) is guarded by an entity-mint
  service token — see [Entity Mint](#post-apiv1entities-entity-mint).
- **`GET /api/v1/listeners`** is guarded by the same token (it exposes listener topic
  names and last-message bodies).

The daemon **refuses to start** (`assert_bind_safe`) when bound to a non-loopback host
with no token configured, so the mint and listener surfaces are never exposed
unauthenticated. Configure the valid-token set via `EMPIRICA_ENTITY_MINT_TOKENS`
(comma-separated `emk_…` tokens). Loopback (same-box) daemons stay auth-free — the guard
is inactive when no token set is configured, so the extension's local reads are unchanged.

**Source:** `empirica/api/serve_app.py`

---

## Starting the Server

```bash
empirica serve
```

### CLI Options

| Flag | Default | Description |
|------|---------|-------------|
| `--port` | `8000` | Port to listen on |
| `--host` | `127.0.0.1` | Host to bind to. Use `0.0.0.0` for network access. |
| `--reload` | off | Enable auto-reload on code changes (development only) |

### Examples

```bash
# Default: localhost:8000
empirica serve

# Custom port
empirica serve --port 9090

# Bind to all interfaces (use with caution)
empirica serve --host 0.0.0.0 --port 8000

# Development mode with auto-reload
empirica serve --reload
```

### Requirements

The server requires `uvicorn` and `fastapi`. Install with the API extras:

```bash
pip install 'empirica[api]'
```

---

## Endpoints

### GET /api/v1/health

Health check endpoint. Reports daemon status, availability of optional integrations
(Ollama, Qdrant), and the daemon's bound active project (v0.5+).

**Response:** `HealthResponse` (200 OK)

The endpoint probes the **configured** Ollama and Qdrant backends with a 2-second timeout
to determine availability. The URLs are resolved the same way embeddings resolves them —
`EMPIRICA_OLLAMA_URL` / `EMPIRICA_QDRANT_URL` env var → `~/.empirica/config.yaml`
(`embeddings.ollama_url`) → `localhost:11434` / `localhost:6333` — so a remote backend is
probed at its real address rather than always reporting localhost.

The active-project fields (`project_id`, `project_path`, `project_name`,
`project_slug`, `repo_url`) are populated from the daemon's project resolution at
startup (see [Active Project Resolution](#active-project-resolution)). All five are
`null` when the daemon was launched outside any project tree.

#### Example

```bash
curl http://localhost:8000/api/v1/health
```

```json
{
  "ok": true,
  "version": "0.1.0",
  "api_version": "v1",
  "ollama": false,
  "claude_mem": false,
  "qdrant": true,
  "project_id": "748a81a2-ac14-45b8-a185-994997b76828",
  "project_path": "/home/user/code/empirica",
  "project_name": "Empirica",
  "project_slug": "empirica",
  "repo_url": "https://github.com/EmpiricaAI/empirica"
}
```

---

### POST /api/v1/entities (Entity Mint)

Idempotently mint a **contact** into the workspace `entity_registry`. Re-minting with the
same identity (email first, then a deterministic name/company slug) returns the existing
`entity_id` with `created=false` — so the same call is a safe no-op on repeat. The returned
id is the canonical `contact_id` that same-box consumers (e.g. a CRM MCP server) carry as
their foreign key.

**Auth:** guarded by an entity-mint service-token bearer **when the daemon binds beyond
loopback** (the hosted deployment). On a loopback daemon the guard is inactive and no bearer
is required. See the [Security model](#empirica-serve-api-reference) above and
`empirica/api/entity_mint_auth.py`.

**Request:** `EntityCreateRequest`

| Field | Type | Notes |
|-------|------|-------|
| `type` | str | Must be `"contact"` (v1 mints contacts only; `422` otherwise) |
| `name` | str | Required, contact display name |
| `email` | str? | Primary identity key for idempotency |
| `phone` | str? | |
| `role` | str? | |
| `company_name` | str? | Part of the fallback identity slug when no email |
| `description` | str? | |
| `metadata` | dict? | Extra fields merged into the registry row |

**Response:** `{ok, entity_id, created, matched_by}` (200) — `created` is `false` on a
verified no-op. `422` for a non-contact type; `400` on mint failure; `401` on
missing/invalid token when the guard is active.

```bash
# Non-loopback (guarded) daemon:
curl -X POST http://host:8000/api/v1/entities \
  -H "Authorization: Bearer emk_…" \
  -H "Content-Type: application/json" \
  -d '{"type":"contact","name":"Ada Lovelace","email":"ada@example.com"}'
```

---

### GET /api/v1/listeners

Registered mesh listeners plus heartbeat freshness, merged from the on-disk listener
registry and per-instance health markers. Lets the extension flag silent receive failures
(a listener that's alive but no longer receiving) without reading `~/.empirica/` directly.
Read-only.

**Auth:** guarded by the same entity-mint service token as `/api/v1/entities` — the rows
carry listener `topic` names (which are ntfy subscribe credentials) and `last_message`
bodies, so a network-exposed daemon must not serve them unauthenticated. The guard is
inactive on a loopback daemon, so the extension's local read is unchanged.

**Response:** `ListenersResponse` → `{ok, listeners: [ListenerRow]}`. Each `ListenerRow`:
`instance_id`, `name`, `description`, `topic`, `wake_count`, `last_wake_at`, `last_message`,
`registered_at`, `health_status` (`ok`|`degraded`|`null`), `health_loop`, `health_ts`.

```bash
curl http://localhost:8000/api/v1/listeners
```

---

### POST /api/v1/artifacts/import

Import pre-extracted artifacts from the Chrome extension into the Empirica database.

Artifacts are stored in the appropriate SQLite tables based on their `type` field.
Deduplication is performed when a `contentHash` is provided in the artifact payload:
the endpoint checks for an existing record with identical content before inserting.

All imported artifacts are assigned `project_id = "extension-import"`.

**Request body:** `ArtifactImportRequest` (JSON)

**Response:** `ArtifactImportResponse` (200 OK, or 500 on failure)

#### Artifact Type to Table Mapping

| Artifact Type | Database Table | Notes |
|---------------|----------------|-------|
| `finding` | `project_findings` | Stored directly |
| `decision` | `project_findings` | Content prefixed with `[decision]` |
| `dead_end` | `project_dead_ends` | Uses `metadata.whyFailed` for the `why_failed` column |
| `mistake` | `mistakes_made` | Uses `metadata.whyFailed` and `metadata.prevention` |
| `unknown` | `project_unknowns` | Stored directly |

#### Example

```bash
curl -X POST http://localhost:8000/api/v1/artifacts/import \
  -H "Content-Type: application/json" \
  -d '{
    "artifacts": [
      {
        "type": "finding",
        "content": "React 19 compiler eliminates the need for useMemo in most cases",
        "confidence": 0.8,
        "metadata": {"impact": 0.7}
      },
      {
        "type": "dead_end",
        "content": "Tried using Web Workers for state management",
        "confidence": 0.9,
        "metadata": {"whyFailed": "Serialization overhead negated any parallelism gains"}
      },
      {
        "type": "unknown",
        "content": "Does the new streaming API support backpressure?",
        "confidence": 0.3
      }
    ]
  }'
```

```json
{
  "ok": true,
  "imported": 3,
  "duplicates_skipped": 0,
  "errors": []
}
```

#### Example with Deduplication

```bash
curl -X POST http://localhost:8000/api/v1/artifacts/import \
  -H "Content-Type: application/json" \
  -d '{
    "artifacts": [
      {
        "type": "finding",
        "content": "React 19 compiler eliminates the need for useMemo in most cases",
        "confidence": 0.8,
        "contentHash": "a1b2c3d4e5f6",
        "metadata": {"impact": 0.7}
      }
    ]
  }'
```

```json
{
  "ok": true,
  "imported": 0,
  "duplicates_skipped": 1,
  "errors": []
}
```

---

### GET /api/v1/profile/status

Retrieve the epistemic profile status, including artifact counts across all database
tables and the timestamp of the last sync.

**Response:** `ProfileStatusResponse` (200 OK, or 500 on failure)

The endpoint queries row counts from: `project_findings`, `project_unknowns`,
`project_dead_ends`, `mistakes_made`, and `goals`.

#### Example

```bash
curl http://localhost:8000/api/v1/profile/status
```

```json
{
  "ok": true,
  "artifact_counts": {
    "findings": 42,
    "unknowns": 7,
    "dead_ends": 12,
    "mistakes": 3,
    "goals": 15
  },
  "total_artifacts": 79,
  "last_sync": null
}
```

---

### POST /api/v1/profile/sync

Trigger a profile sync operation. This invokes `empirica profile-sync --import-only`
as a subprocess, which fetches notes from external sources and imports them into the
local SQLite database. The subprocess has a 60-second timeout.

**Request body:** None

**Response:** `SyncResponse` (200 OK, or 500 on failure)

#### Example

```bash
curl -X POST http://localhost:8000/api/v1/profile/sync
```

```json
{
  "ok": true,
  "message": "Sync complete",
  "fetched": 5,
  "imported": 3
}
```

---

## Active Project Resolution

(v0.5+) The daemon resolves a single active project at startup and serves data
scoped to it. Resolution is layered:

1. **`InstanceResolver.project_path()`** — the canonical chain (instance_projects
   from tmux/X11 isolation → `active_work_{claude_session_id}.json` → headless
   `active_work.json`). Picks up the active CC instance's project automatically
   when the daemon is launched in a tmux pane sibling to a Claude Code session.
2. **CWD walk-up** — if canonical returns nothing, walks up from CWD looking for
   `.empirica/project.yaml`. Handles the case where the daemon is launched in a
   project tree without an active CC instance (fresh terminal, headless launch).
3. **Fail-soft** — if neither resolves, the daemon still starts and serves
   `/health` + `/profile/*`, but every per-project endpoint returns 503 with a
   hint to `cd` into a project tree before running `empirica serve`.

The active project is held for the daemon's process lifetime. To switch projects,
restart the daemon.

**Project ID resolution:** `.empirica/project.yaml.project_id` is often a
human-readable slug (e.g. `empirica`) that maps to `projects.name` in the local
sqlite. The daemon performs a slug→UUID lookup against the `projects` table so
the canonical UUID is what surfaces on `/health.project_id` and what filters
artifact rows internally. If the yaml's `project_id` is already UUID-shaped, it
passes through directly.

**In a team practice** (`seats: per-clone` in the tracked `project.yaml`; see
[Team practices](../CONFIGURATION_REFERENCE.md#team-practices-seats-owners-and-projectlocalyaml)),
the daemon reads `project.yaml` as the clone it runs in sees it: `project_id` is
that clone's own copy (its `owners` entry, else its `own_copy_id`), never the
tracked top-level id or another member's. The folder-name lookup in sessions.db
is skipped there, because the store may still hold another member's id. A clone
with no copy yet binds the daemon to the project with `project_id` null, so the
per-type lists return empty (200) until `empirica project-register` records the
copy and the daemon is restarted. The same applies to `?path=Y` and to
`?project_id=X`: both read the target's `project.yaml` through the same rule.

---

## Per-type Artifact Lists (v0.5+)

Eight read endpoints — one per artifact type plus goals — sharing a common
project-scoping guard and `related_to[]` edge attachment. All scoped to the
daemon's active project.

| Endpoint | Returns | Filters |
|----------|---------|---------|
| `GET /api/v1/findings` | `{findings: [...], project_id}` | `?limit=N` (default 50, max 500) |
| `GET /api/v1/unknowns` | `{unknowns: [...], project_id}` | `?status=open\|resolved\|all` (default `open`), `?limit=N` |
| `GET /api/v1/dead-ends` | `{dead_ends: [...], project_id}` | `?limit=N` |
| `GET /api/v1/mistakes` | `{mistakes: [...], project_id}` | `?limit=N` |
| `GET /api/v1/assumptions` | `{assumptions: [...], project_id}` | `?confidence_min=N`, `?limit=N` |
| `GET /api/v1/decisions` | `{decisions: [...], project_id}` | `?limit=N` |
| `GET /api/v1/sources` | `{sources: [...], project_id}` | `?limit=N`, `?include_archived=true` |
| `GET /api/v1/goals` | `{goals: [...], project_id}` | `?status=active\|completed\|planned\|all`, `?limit=N` |

> **Sources are read practice-scoped, not by a single `project_id`.** A practice's
> `project_id` drifts over its life, so its own sources end up under several ids
> and a `WHERE project_id = ?` read hides them — measured on one practice as 29
> of 39 shown, and on another as 0 of 17, where the total case read as "the
> catalogue is empty" rather than "the read path is broken". The db path IS the
> practice boundary (one sessions.db per project), so the whole table belongs to
> the practice by construction. Each row still reports its **stored** `project_id`
> so the drift stays visible to gardening rather than being aggregated away. The
> CLI (`sources-map`, `source-list`, `sources-check`, `sources-reconcile`) follows
> the same rule, and an explicit `--project-id` there keeps the strict single-id
> read for deliberate cross-project queries.

**Common row shape (varies per type):**

```json
{
  "id": "<uuid>",
  "type": "finding",
  "title": "first 100 chars of finding/objective/choice/...",
  "body": "...",
  "impact": 0.7,
  "epistemic_source": "search | intuition | mixed | null",
  "session_id": "<uuid>",
  "goal_id": "<uuid> | null",
  "transaction_id": "<uuid> | null",
  "created_at": "2026-05-06T14:23:00Z",
  "related_to": [
    {"id": "<other-id>", "type": "decision", "relation": "evidence"}
  ]
}
```

Type-specific fields layer on top: `confidence`/`status`/`resolution_finding_id`
on assumptions; `choice`/`rationale`/`alternatives`/`reversibility`/`outcome`/`regret_score`
on decisions; `approach`/`why_failed` on dead_ends; `why_wrong`/`prevention` on
mistakes; `objective`/`tasks[]`/`is_completed` on goals; `url`/`source_type`/`description`
on sources.

**503 contract:** Every per-type endpoint returns 503 with a hint when the daemon
isn't bound to a project. Empty list (200) when project resolves but `project_id`
is null (local-only project, not registered on Cortex).

#### Example

```bash
curl 'http://localhost:8000/api/v1/findings?limit=5'
curl 'http://localhost:8000/api/v1/unknowns?status=open&limit=10'
curl 'http://localhost:8000/api/v1/assumptions?confidence_min=0.7'
```

---

## Source Content (`GET /api/v1/sources/{source_id}/content`)

Companion to `GET /api/v1/sources` (metadata-only): returns the actual content
behind a single source row, so a UI viewer can render inline. Added to close
the source-viewer gap — the daemon previously served metadata only, so viewers
rendered empty when a user clicked through.

### Response shapes (client branches on `kind`)

**URL source (`source_url` starts with `http://` or `https://`):**

```json
{
  "source_id": "<uuid>",
  "kind": "url",
  "url": "https://example.com/spec",
  "title": "RFC 7519",
  "source_type": "url"
}
```

Client fetches the URL directly. The daemon deliberately does NOT proxy — keeps
CORS-on-localhost simple and avoids streaming arbitrary remote bodies through
the daemon.

**File source (`source_url` is a path):**

```json
{
  "source_id": "<uuid>",
  "kind": "file",
  "path": "docs/spec.md",
  "content": "# Spec\n\n…",
  "size_bytes": 1234,
  "encoding": "utf-8",
  "title": "…",
  "source_type": "doc"
}
```

- `path` is always rendered project-root-relative for display.
- `encoding` is `"utf-8"` for text, `"base64"` for files that don't decode as
  UTF-8 (binary, PDFs, images). Client base64-decodes before rendering.
- Content cap: **10 MB**. Larger files return a truncation marker instead of
  inline content (see below).

### Path resolution

`source_url` may be relative, absolute-inside-tree, or a bare filename. The
endpoint walks fallback prefixes against the project root, first match wins:

1. `""` (bare path, relative to project root)
2. `.empirica/sources/` (well-known sources dir)
3. `docs/`
4. `docs/sources/`

Absolute paths are accepted only when they resolve inside the project tree
(defense-in-depth containment check on every candidate).

### Error contract

| Status | Detail | When |
|--------|--------|------|
| `404` | `"source_id … not found in project …"` | source id absent from `epistemic_sources` for the resolved project |
| `404` | `"file source … not found on disk … tried prefixes …"` | source row found but the path doesn't resolve under any fallback prefix |
| `422` | `"… resolves outside project root …"` | candidate path escapes the project tree (refused even if the target exists — defense in depth against `../` traversal) |
| `503` | `"Daemon not bound to a project …"` | no `?project_id`, no `?path`, no daemon-cached project |

### Truncation marker (oversized file)

```json
{
  "source_id": "<uuid>",
  "kind": "file",
  "path": "docs/big.md",
  "size_bytes": 25000000,
  "truncated": true,
  "content": null,
  "title": "…",
  "source_type": "doc",
  "hint": "file exceeds 10485760 byte cap; open it directly in an editor"
}
```

Lets the viewer branch to "open in editor" UX rather than materialize a 25 MB
JSON response.

### Example

```bash
# URL source — viewer follows the URL directly
curl 'http://localhost:8000/api/v1/sources/d6626173-…/content?path=/home/me/project'

# File source — content returned inline
curl 'http://localhost:8000/api/v1/sources/92145785-…/content?path=/home/me/project' \
  | jq -r .content
```

### Companion: List endpoint

`GET /api/v1/sources` returns the metadata batch (no content). The
content endpoint is the per-source drill-down. List + drill is the intended
UI pattern: list to browse, content for the viewer.

---

## Single-Artifact CRUD (v0.5+)

Four endpoints for one-at-a-time UI actions. Polymorphic ID resolution — the
daemon scans all artifact tables to find which one holds `{id}`.

### GET /api/v1/artifacts/{id}

Fetch one artifact + its full edge neighborhood.

**Response:** 200 OK with `{artifact: {...with related_to populated...}}`,
404 if the id isn't in any artifact table.

### PATCH /api/v1/artifacts/{id}/resolve

Mark an artifact as resolved. Per-type semantics:

| Type | Effect |
|------|--------|
| `unknown` | `is_resolved=1`, `resolved_by=<body.resolved_by>`, `resolved_timestamp=now` |
| `assumption` | `status='verified'`, `resolved_timestamp=now` |
| `goal` | `is_completed=1`, `status='completed'`, `completed_timestamp=now` |
| Other types | 422 — no resolve semantics |

**Body:** `{"resolved_by": "..."}` (optional)

### PATCH /api/v1/artifacts/{id}

Partial update. Each artifact type has a whitelist of editable fields:

| Type | Whitelist |
|------|-----------|
| `finding` | `impact`, `subject`, `epistemic_source` |
| `unknown` | `impact`, `subject`, `epistemic_source` |
| `dead_end` | `impact`, `subject`, `epistemic_source` |
| `mistake` | `prevention`, `epistemic_source` |
| `assumption` | `confidence`, `status`, `epistemic_source` |
| `decision` | `outcome`, `regret_score`, `epistemic_source` |
| `source` | `confidence`, `description` |
| `goal` | `objective`, `status` |

Non-whitelisted fields in the body are silently dropped (defensive against
accidental schema mutation). 422 if no whitelisted fields remain after filtering.

### DELETE /api/v1/artifacts/{id}

Three-layer cleanup: sqlite row + dangling edges in `artifact_edges` + Qdrant
vector point + git note ref at `refs/notes/empirica/{type}/{id}`. The CLI's
`empirica delete-artifacts` was extended in the same v0.5 work to do the same
three-layer cleanup, closing a documented gap.

**Response:** 200 with `{ok, type, id, action: "deleted", edges_removed, git_notes_cleaned}`.

#### Example

```bash
# Get one finding by id
curl http://localhost:8000/api/v1/artifacts/abc-123-...

# Mark a goal as completed
curl -X PATCH http://localhost:8000/api/v1/artifacts/goal-id-here/resolve \
  -H "Content-Type: application/json" \
  -d '{"resolved_by": "shipped"}'

# Update a finding's impact
curl -X PATCH http://localhost:8000/api/v1/artifacts/finding-id-here \
  -H "Content-Type: application/json" \
  -d '{"impact": 0.9}'

# Delete a stale unknown
curl -X DELETE http://localhost:8000/api/v1/artifacts/unknown-id-here
```

---

## Graph Endpoint (v0.5+)

### GET /api/v1/artifacts/graph

Bidirectional BFS over the `artifact_edges` table. Returns a connected component
as nodes + edges.

**Query params:**

| Param | Default | Description |
|-------|---------|-------------|
| `seed_id` | none | Start from this artifact and expand outward |
| `session_id` | none | Seed from all artifacts created in this session |
| `depth` | `2` | BFS depth (0–10) |
| `types` | all | Comma-separated type filter, e.g. `finding,decision` |
| `max_nodes` | `500` | Cap (1–2000) |

If neither `seed_id` nor `session_id` is given, returns a project-wide graph
capped at `max_nodes`.

**Response:**

```json
{
  "nodes": [{"id": "<uuid>", "type": "finding", "title": "..."}, ...],
  "edges": [{"from": "<id>", "to": "<id>", "relation": "evidence"}, ...],
  "project_id": "<uuid>"
}
```

Edges are filtered to only those whose endpoints survive the type filter.

#### Example

```bash
# Project-wide graph (capped 500)
curl 'http://localhost:8000/api/v1/artifacts/graph'

# 2-hop neighborhood from a finding, only findings and decisions
curl 'http://localhost:8000/api/v1/artifacts/graph?seed_id=abc-123&depth=2&types=finding,decision'

# Whole session graph
curl 'http://localhost:8000/api/v1/artifacts/graph?session_id=session-uuid-here'
```

---

## Batch Endpoints (v0.5+)

CLI-parity endpoints for batch artifact operations. Useful when emitting a graph
chunk from the extension or from a content script.

### POST /api/v1/artifacts/log

Batch log nodes + edges in one call. Body matches `empirica log-artifacts` CLI
shape: `{nodes: [...], edges: [...]}`.

**Response:** `{ok, created: {ref: id}, nodes_created, edges_wired, errors: []}`

### POST /api/v1/artifacts/resolve

Batch resolve. Body: `{ids: [...], resolved_by?: "..."}` or `{items: [{id, ...}, ...]}`; an item may carry
the fields the single endpoint takes for its type (`verified` for an assumption; `resolution_kind`,
`superseded_by`, `resolution` for a finding; `reason` for a dead end or mistake). Both endpoints run the same
code (`_apply_resolution`), so findings, dead ends and mistakes resolve here exactly as they do singly. Types
without resolve semantics (decisions, sources) are counted as `skipped`. A caller's mistake in one item
(an unknown `resolution_kind`, a `superseded_by` that names no single finding) is that item's `failed` outcome,
with its `reason`, and the rest of the batch still runs. So is a project database that predates the lifecycle
columns (migrations 057/060/061): that item is `failed` with a `reason` and a `hint` naming the migration, not `skipped`.
An unexpected error on one item (a locked database) is rolled back and reported the same way, as `failed` with
`reason: "<ExceptionType>: <message>"`; a non-string `id` is `failed` too. The batch always answers for every item.

**Response:** `{ok, resolved, skipped, failed, not_found, results: [...]}` (`failed` added 2026-10-26)

### POST /api/v1/artifacts/delete

Batch delete. Body: `{ids: [...]}` or `{items: [{id, type}, ...]}`.
Each delete fans out to the three-layer cleanup (sqlite + Qdrant + git notes).
Each item's row is committed before its Qdrant point and git note are removed,
since those cannot be put back: an item that fails is reported with
`outcome: "failed"` and a `reason`, and the other items stand. A layer that
failed after its row was deleted is named under that item's `layer_errors`
(`qdrant`, `git_notes`).

**Response:** `{ok, deleted, not_found, failed, results: [...]}`

#### Example

```bash
# Batch resolve unknowns
curl -X POST http://localhost:8000/api/v1/artifacts/resolve \
  -H "Content-Type: application/json" \
  -d '{"ids": ["uuid-1", "uuid-2", "uuid-3"], "resolved_by": "investigation"}'
```

---

## Calibration Config (v1.13+)

The settable epistemic **dimension weights** (Foundation / Comprehension /
Execution / Engagement — a sum-to-1 group) and **Sentinel thresholds**
(`engagement_gate`, `uncertainty_trigger`, `confidence_to_proceed`,
`signal_quality_min`). Backed by an overlay resolver
(`empirica/core/calibration_config.py`) that layers
`base → persona preset → global override → practice override`. Overrides are
sparse and stored per-scope in a dedicated `.empirica/calibration.yaml`.

### GET /api/v1/calibration/config

Query: `practice_id` (optional). Returns the effective (global→practice-layered)
config for that practice, plus the field schema, preset names, and the raw
per-scope override blocks.

```jsonc
{
  "ok": true,
  "weights": {"foundation": 0.35, "comprehension": 0.25, "execution": 0.25, "engagement": 0.15},
  "thresholds": {"engagement_gate": 0.6, "uncertainty_trigger": 0.4, "confidence_to_proceed": 0.75, "signal_quality_min": 0.6},
  "preset": null,                                  // effective persona preset, or null
  "sources": {"thresholds.engagement_gate": "default"},  // default | preset:<name> | global | practice
  "overridden": [],                                // keys set above the default
  "schema": [{"key": "engagement_gate", "group": "thresholds", "default": 0.6, "min": 0.0, "max": 1.0, "label": "Engagement gate", "is_gate": true}, ...],
  "presets": ["architecture", "code_review", "performance", "security", "sentinel", "ux"],
  "overrides": {"global": {...}, "practice": {...}} // raw sparse blocks per scope
}
```

### PATCH /api/v1/calibration/config

Query: `scope=global|practice` (default `practice`), `practice_id` (required for
practice scope). Body is a sparse override — any subset of
`{"weights": {...}, "thresholds": {...}, "preset": "<name>|null"}`. Values are
range-clamped; a `null` value **resets** that key to default. Unknown keys /
presets → `422`; practice scope without a resolvable `practice_id` → `400`/`404`.
Returns the new effective config (same shape as GET).

```bash
# Global: raise the engagement gate
curl -X PATCH "$API/api/v1/calibration/config?scope=global" \
  -H 'Content-Type: application/json' -d '{"thresholds": {"engagement_gate": 0.7}}'

# Practice: adopt the 'security' preset, then reset one key to default
curl -X PATCH "$API/api/v1/calibration/config?scope=practice&practice_id=empirica" \
  -H 'Content-Type: application/json' -d '{"preset": "security"}'
curl -X PATCH "$API/api/v1/calibration/config?scope=practice&practice_id=empirica" \
  -H 'Content-Type: application/json' -d '{"thresholds": {"engagement_gate": null}}'
```

> Live enforcement: a `ready_uncertainty` override shifts the CHECK gate and an
> `engagement_gate` override shifts the hook's escalate threshold — both read the
> resolver at enforcement time (fail-safe; the Brier overconfidence-floor still
> tightens on top). `engagement_gate` no longer gates CHECK directly (the live
> gate is uncertainty-only) — it governs the escalate-to-human threshold.

---

## Sentinel Mode

The Sentinel's mode (`strict`, `discipline`, `off`) and its out-of-loop budget (`max_act_without_gate`, 0 to 1000), with
the semantics of `empirica sentinel mode`: both build their answer with `sentinel_discipline.mode_report`. Precedence is
the environment (`EMPIRICA_SENTINEL_MODE`, `EMPIRICA_MAX_ACT_WITHOUT_GATE`), then the practice's `.empirica/config.yaml`,
then `~/.empirica/config.yaml`, then the built-in values.

### GET /api/v1/sentinel/mode

Query: `project` (optional), a practice path or a registered id or ai_id. Without it, the seat and built-in values. A
`project` that is not a practice → `404`.

```jsonc
{
  "ok": true,
  "mode": "discipline", "mode_source": "built-in",
  "max_act_without_gate": 3, "max_act_without_gate_source": "practice /w/core/.empirica/config.yaml",
  "ignored": [],                     // values set somewhere and not understood
  "out_of_loop_acts_pending": null,  // per terminal instance; the daemon has none, so it is not counted here
  "written": null,
  "not_in_force": []
}
```

### PATCH /api/v1/sentinel/mode

Body: `{"mode"?, "max_act_without_gate"?, "scope": "practice"|"seat", "project"?}`. `practice` (the default) writes the
practice's `.empirica/config.yaml` and needs `project`; `seat` writes `~/.empirica/config.yaml`. An unknown mode or a budget
outside 0 to 1000 → `400` with the CLI's message, and nothing is written. Returns the same shape as GET with `written` set;
`not_in_force` names each value just written that a higher-precedence source overrides.

```bash
curl -X PATCH "$API/api/v1/sentinel/mode" -H 'Content-Type: application/json' \
  -d '{"max_act_without_gate": 5, "scope": "practice", "project": "empirica"}'
```

---

## ERM / CRM Surface (Entities + Engagements) (v1.12+)

The daemon serves the workspace **entity registry** (`entity_registry` +
`entity_memberships` + `entity_artifacts` in `~/.empirica/workspace/workspace.db`)
so the extension's CRM / X2-board can render contacts, organizations, engagements,
and their linked artifacts — no filesystem or sqlite access needed. All routes are
FastAPI (`entities.py` / `engagements.py`), share the `verify_mint_bearer` guard
(inactive on a loopback daemon), and are prefixed `/api/v1`.

**Metadata pass-through:** entity and engagement projections pass the **whole**
`entity_registry.metadata` bag through (not a per-key allowlist), so every key a
producing practice writes reaches the extension with zero per-key core changes.
Synthesized/derived fields (`org_display`) layer on top.

### GET /api/v1/entities

The entity-list projection backing the extension's entity browser.

| Query | Default | Description |
|-------|---------|-------------|
| `type` | (all) | Filter by `entity_type` (`contact`, `organization`, `engagement`, `practitioner`, …) |
| `status` | `active` | Status filter; `all` returns every status |
| `parent_org` | — | Scope to **contacts** affiliated with this organization id (active `entity_memberships` edge); unknown org → `[]` |
| `org_id` | — | Additive alias for `parent_org` (`parent_org` wins if both given). Kills the silent-drop footgun where an unknown `?org_id=` returned the full unscoped set. |
| `q` | — | **Semantic** query — ranks entity-row vector points (ERM §6.2) instead of the SQL list. A ranked *alternative*, not a hybrid merge (decision V-4). |
| `limit` | `100` | 1–500 |

Per row: `id`, `type`, `name`, `subtitle` (org→`metadata.domain`, contact→`company_name`/`role`, engagement→`status`), `status`, `health` (`metadata.health`), `linked_artifact_count`, `updated_at`. Type-specific:
- **organization** → `parent_org_id` (umbrella org, null for roots).
- **contact** → `parent_org_id`/`parent_org_name`/`role` (affiliation edge), `email`, `phone`, `title`, `tags`, `notes`, `contact_type`, `lifecycle_stage` (from the `contacts` table), `tier` (`metadata.tier`), `reporting_to_name` (resolved `reports_to` edge → manager display name), and `metadata` (the whole registry bag).

**With `?q=`** the response is the semantically-ranked entity set (`{"ok", "count", "entities", "ranked": true}`); each row carries the identity fields `id`/`type`/`name`/`status` plus a `score`. Full projection (subtitle/health/linked_artifact_count) is hydratable via a plain `GET /entities` or `GET /entities/{id}`. Requires the entity vector index to be populated — run `empirica entity-reindex` once after upgrade (embeds every registry row; hooks keep it current thereafter).

```bash
curl 'http://localhost:8000/api/v1/entities?type=contact'
curl 'http://localhost:8000/api/v1/entities?parent_org=o-nle'   # contacts of an org (org_id= is an alias)
curl 'http://localhost:8000/api/v1/entities?q=onboarding+for+a+foundation+customer&type=engagement'  # semantic (ranked)
```

### GET /api/v1/entities/{id}/artifacts

Scoped artifacts for one entity (canonical-model **Gap B**): the entity's DIRECT
`entity_artifacts` **∪** its one-hop MEMBERS' direct artifacts (container→members,
fan **down**, one hop). Deduped by `(artifact_type, artifact_id)` with direct
winning; each row carries `via` (`null` for direct; the member entity_id for
transitive). Unknown/empty entity → `{artifacts: [], count: 0}` (200, not 404).

Member junction by type: **engagement**→its contacts via `engagement_contacts`; **organization**→its contacts+engagements via `entity_memberships`; **contact**→leaf (no transitive). `?type=` disambiguates; resolved from the registry when omitted.

```bash
curl 'http://localhost:8000/api/v1/entities/eng-…/artifacts'
```
```json
{"ok": true, "entity_id": "eng-…", "entity_type": "engagement", "count": 6,
 "artifacts": [{"artifact_type": "source", "artifact_id": "…", "artifact_source": "…", "via": null}, …]}
```

### GET /api/v1/engagements

The `EngagementMin` feed for the X2 board.

| Query | Default | Description |
|-------|---------|-------------|
| `org` | — | Engagements `ticket_of` this organization id |
| `contact` | — | Engagements this contact actively participates in (`engagement_contacts`); composes (AND) with `org` |
| `domain` | — | By engagement domain (`support`, `sales`, …) |
| `lifecycle` | — | By `lifecycle_state` (`planned`/`open`/`in_progress`/`blocked`/`closed`), or `all` for the full set |
| `include_closed` | `false` | Legacy sugar — adds terminal (`closed`) back. The feed is active-by-default `{open, in_progress, blocked}`; pre-active `planned` + terminal `closed` are excluded unless requested explicitly or via `lifecycle=all`. Ignored when explicit `lifecycle` given |
| `limit` | `100` | 1–500 |

Per row: `id`, `title`, `engagement_type`, `domain`, `stage`, `lifecycle_state`, `status`, `outcome`, `started_at`, `ended_at`, `updated_at`; counts `member_count`/`goal_count`/`linked_artifact_count`; and `metadata` = the whole registry bag + synthesized `org_display` (severity, assignee, `tickets[]`, identifier, tenant, machine_state, … all pass through).

### POST /api/v1/engagements

Create a ticket: the `engagements` sidecar row + the `entity_registry` row (writable metadata bag) + the `ticket_of` org edge, atomically. `title` is synthesized when omitted. Body: `{domain, title?, stage?, lifecycle_state?, engagement_type?, description?, org?, severity?, assignee_display?, assignee_id?}`. Unknown domain/stage/lifecycle → `422`.

### PATCH /api/v1/engagements/{id}

Triage: transition `lifecycle_state`/`stage`/`outcome`/`title`/`description` + merge the metadata bag (`severity`/`assignee_*`). `404` if absent; `422` on invalid transition.

### GET /api/v1/engagements/{id}/tasks

An engagement's tasks from `engagement_tasks` (`task_id`, `title`, `description`, `status`, `assigned_to`, `due_at`, `completed_at`, `blocked_by`, `created_at`), oldest first. Unknown/empty engagement → `{tasks: [], count: 0}` (honest-empty).

### GET /api/v1/engagements/{id}/sources

The sources attached to an engagement, from `entity_artifacts` filtered to
`artifact_type='source'` (findings and other linked artifacts are excluded).
`?limit=` 1–500, default 50, newest first. Unknown/empty engagement →
`{sources: [], count: 0}` (honest-empty, same contract as `/tasks`).

### POST /api/v1/engagements/{id}/sources

Attach a source. Body: `{source_id, relationship?, relevance?, artifact_source?,
discovered_via?}`. `relationship` ∈ `sourced_from` (default) | `produced` |
`cited`; anything else → `422`. `artifact_source` is the owning practice's
trajectory path, defaulted to the active project.

**Idempotent per source, not per relationship.** `entity_artifacts` is unique on
`(artifact_type, artifact_id, entity_type, entity_id)` — the relationship is an
attribute of the single edge, not part of its identity, so an engagement holds a
given source once:

| Re-POST | Result |
|---|---|
| same `source_id`, same `relationship` | `200 {created: false, reason: "already_linked"}` |
| same `source_id`, different `relationship` | `409` naming the relationship already stored |

The `409` is deliberate rather than a silent no-op: the caller asked for
something the schema cannot represent, and should learn that instead of
wondering why nothing changed.

```bash
curl 'http://localhost:8000/api/v1/engagements?org=o-nle'
curl 'http://localhost:8000/api/v1/engagements?contact=c-carly-…'
curl 'http://localhost:8000/api/v1/engagements/eng-…/tasks'
curl 'http://localhost:8000/api/v1/engagements/eng-…/sources'
curl -X POST 'http://localhost:8000/api/v1/engagements/eng-…/sources' \
  -H 'Content-Type: application/json' \
  -d '{"source_id": "src-…", "relationship": "cited"}'
```

---

## Models

### HealthResponse

Response from the health check endpoint.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `ok` | `bool` | No | `true` | Whether the daemon is operational |
| `version` | `str` | No | `"0.1.0"` | Daemon version |
| `api_version` | `str` | No | `"v1"` | API version |
| `ollama` | `bool` | No | `false` | Whether Ollama is reachable at `localhost:11434` |
| `claude_mem` | `bool` | No | `false` | Whether Claude memory integration is available |
| `qdrant` | `bool` | No | `false` | Whether Qdrant is reachable at `localhost:6333` |
| `project_id` | `str` or `null` | No | `null` | (v0.5+) Canonical project UUID resolved from `projects.id`. `null` if no `projects` row matches and yaml had no UUID-shape value (true local-only project) |
| `project_path` | `str` or `null` | No | `null` | (v0.5+) Absolute path to the project root the daemon is bound to |
| `project_name` | `str` or `null` | No | `null` | (v0.5+) Display name (yaml `display_name` → yaml `name` → folder name) |
| `project_slug` | `str` or `null` | No | `null` | (v0.5+) Wire identifier — slugified yaml `project_id` if non-UUID, otherwise slugified project name |
| `repo_url` | `str` or `null` | No | `null` | (v0.5+) `git remote get-url origin` normalized to https form. `null` if no git remote |

---

### ArtifactPayload

A single artifact extracted by the Chrome extension.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `type` | `str` | Yes | -- | Artifact type: `finding`, `decision`, `dead_end`, `mistake`, or `unknown` |
| `content` | `str` | Yes | -- | Artifact content text |
| `confidence` | `float` | No | `0.5` | Confidence score, range `[0.0, 1.0]` |
| `confidenceTier` | `str` or `null` | No | `null` | Optional tier label (e.g., `"high"`, `"medium"`, `"low"`) |
| `contentHash` | `str` or `null` | No | `null` | Hash for deduplication. When provided, the server checks for existing records with identical content before inserting. |
| `metadata` | `dict` | No | `{}` | Type-specific metadata. Keys used by the server: `impact` (float, for findings/decisions), `whyFailed` (str, for dead_ends/mistakes), `prevention` (str, for mistakes). |

---

### ArtifactImportRequest

Request body for the artifact import endpoint.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `artifacts` | `list[ArtifactPayload]` | Yes | -- | List of pre-extracted artifacts from the extension |

---

### ArtifactImportResponse

Response from the artifact import endpoint.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `ok` | `bool` | Yes | -- | Whether the import succeeded |
| `imported` | `int` | No | `0` | Number of artifacts successfully stored |
| `duplicates_skipped` | `int` | No | `0` | Number of artifacts skipped due to deduplication |
| `errors` | `list[str]` | No | `[]` | Error messages for individual artifacts that failed to import |

---

### ProfileStatusResponse

Response from the profile status endpoint.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `ok` | `bool` | No | `true` | Whether the status query succeeded |
| `artifact_counts` | `dict` | No | `{}` | Map of artifact type label to count (keys: `findings`, `unknowns`, `dead_ends`, `mistakes`, `goals`) |
| `total_artifacts` | `int` | No | `0` | Sum of all artifact counts |
| `last_sync` | `str` or `null` | No | `null` | ISO 8601 timestamp of the last profile sync, or `null` if never synced |
| `injection_budget` | `dict` or `null` | No | `null` | The active transaction's 6-field injection measure-view (`injected_per_category`, `injected_total`, `cap_per_category`, `cap_total`, `capped_per_category`, `capped_total`), persisted at PREFLIGHT. The extension's served source for the injection-observability panel; `null` when no active transaction / nothing injected. |

---

### SyncResponse

Response from the profile sync endpoint.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `ok` | `bool` | Yes | -- | Whether the sync succeeded |
| `message` | `str` | No | `""` | Human-readable status message |
| `fetched` | `int` | No | `0` | Number of items fetched from external sources |
| `imported` | `int` | No | `0` | Number of items imported into the local database |

---

## Error Handling

All endpoints return standard HTTP error responses on failure:

- **500 Internal Server Error** -- Returned when an endpoint's internal handler raises an
  exception. The response body contains a JSON `detail` field with the error message.

```json
{
  "detail": "Profile sync failed: command not found"
}
```

The `POST /api/v1/artifacts/import` endpoint handles per-artifact errors gracefully:
individual artifact failures are collected in the `errors` list of the response rather
than causing the entire request to fail. Only unexpected top-level exceptions result in
a 500 response.

---

## CORS Configuration

The daemon enforces security at the network layer (localhost-only by default)
and uses regex-matched origin allowance:

| Setting | Value |
|---------|-------|
| Allowed origin regex | `^(chrome-extension://.*\|http://localhost(:\d+)?\|http://127\.0\.0\.1(:\d+)?)$` |
| Allowed methods | `GET`, `POST`, `PATCH`, `DELETE`, `OPTIONS` |
| Allowed headers | `*` (all) |

(v0.5+ change: previously `allow_origins=["chrome-extension://*", ...]` used
literal-string match — Starlette's `allow_origins` does not glob-expand, so the
intended matching never worked. Now uses `allow_origin_regex` so chrome-extension
preflights actually pass.)
