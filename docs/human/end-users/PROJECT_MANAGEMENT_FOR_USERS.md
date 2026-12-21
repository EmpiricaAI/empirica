# Project Management for Empirica Users

> **Deprecated in 1.20.0, removed in 1.21.0:** `daemon-list`. What this page says about it stops applying in 1.21.0; see the [1.20 upgrade guide](../../guides/UPGRADE_TO_1.20.md#deprecated-removed-in-1210).

Empirica is project-centric. Each git repo gets its own project identity,
its own SQLite database, its own epistemic history. This guide covers the
day-to-day commands for living with that model.

---

## Project Identity

Every Empirica project owns:

| Asset | Path | In git? |
|---|---|---|
| Project identity (`project_id`, `ai_id`, `name`, repo URL) | `.empirica/project.yaml` | ✅ committed |
| Per-project SQLite (sessions, transactions, artifacts) | `.empirica/sessions/sessions.db` | ❌ gitignored |
| Per-AI calibration breadcrumbs | `.empirica/breadcrumbs.yaml` | ❌ gitignored |
| Path/runtime config | `.empirica/config.yaml` | ❌ gitignored |
| Git-notes-anchored artifacts | `.git/refs/notes/empirica/*` | ✅ in `.git/`, not pushed by default |

The repo-level `~/.empirica/` directory holds user-tenant config that's
shared across all projects: cortex creds (optional, for mesh layer),
ntfy creds (optional, for push wake), the local-daemon registry, and
the workspace database.

---

## Basic Operations

### Initialize a project

```bash
cd your-project
empirica project-init
```

Writes `.empirica/project.yaml` with:
- `project_id` — UUID
- `name`, `description`, `repository`
- `ai_id` — the exact project basename (e.g. `empirica-cortex`,
  prefix kept). Override with `--ai-id custom-name`. On the wire,
  peers address you by the canonical 3-form
  `<org>.<tenant>.<exact-project-name>` — your local `ai_id` is the
  third component.

It also writes `.empirica/practice-facts.md` (what the project file says, for the AI to read) and, when the
repository has no `CLAUDE.md`, a short one that imports it. See
[A practice's own instructions](PRACTICE_INSTRUCTIONS.md).

You only run this once per repo. Re-running with `--force` re-initialises it: the values already in
`project.yaml` are kept, except the ones you pass as flags (`--type`, `--domain`, the description, tags, languages).

### Switch projects

```bash
cd ../other-project
empirica project-bootstrap
```

That's it. Project context is keyed on the CWD's git root — no explicit
switch is needed. `project-bootstrap` prints the current project's
recent findings, open unknowns, top-confidence artifacts, and active
goals.

### Inspect what's registered

```bash
# Locally-known projects in the daemon registry
empirica projects-list

# What the daemon is currently serving
empirica daemon-list

# Walk the filesystem for projects with .empirica/project.yaml
empirica projects-discover

# Register discovered projects on Cortex via the single-verb pipeline
# (discover + register in one) — optional, only if you want cross-project
# search via the cortex serving layer; requires `empirica auth login`. Empirica
# stays fully usable per-project without this.
empirica projects-sync
```

### Update project metadata

```bash
empirica project-update --type cli --domain research
empirica project-update --add-tag "ai-infra"
```

`--type` is one of the listed project types and `--domain` is the name of a domain file (`empirica project-update
--help` lists both); text that describes the project goes in a tag. `project-update` merges into
`.empirica/project.yaml` atomically and rewrites `.empirica/practice-facts.md` when its text changes.

---

## Auto-Detection vs Explicit `--project-id`

By default, every command resolves the project from the current working
directory's git root. Override with `--project-id <UUID>` when:

- Writing an artifact into a different project's DB from inside this one:
  ```bash
  empirica finding-log --project-id <OTHER_UUID> --finding "..."
  ```
- Running maintenance against a non-CWD project.

Most CLI commands accept `--project-id`. Where it's not yet wired,
`cd` into the target project first.

---

## Database & Migrations

Schema migrations run automatically. When any command opens the SQLite
DB, the migration runner compares the recorded schema version against
the migrations listed in `empirica/data/migrations/migrations.py`,
applies any missing migrations in order, and updates the version. You
don't run migrations by hand.

---

## Cross-Project View (Workspace)

The workspace database at `~/.empirica/workspace/workspace.db` keeps
a registry of every project Empirica has seen plus rollup analytics.

```bash
# Snapshot view
empirica workspace-overview

# Walk a directory tree and register every project found
empirica workspace-init --path ~/projects

# Pull stats from a project's SQLite into workspace.db
empirica workspace-map

# Semantic search across all projects' Qdrant collections
empirica project-search --task "auth flow" --global
```

| Per-project SQLite | Workspace DB |
|---|---|
| Sessions, transactions | Project registry + paths |
| Findings, unknowns, dead-ends | Aggregated stats |
| Goals, tasks | Cross-project patterns |
| Per-AI calibration | Project trajectories |

The workspace layer is what makes "what have I learned about auth
across all 27 projects?" answerable.

---

## Sharing Per-Project Epistemic Data

Artifacts are written to `refs/notes/empirica/*` in your local git, one
ref per artifact, grouped by type. They're **not pushed by default**.

```bash
# Share your team's epistemic trail
git push origin 'refs/notes/empirica/*:refs/notes/empirica/*'

# Pull a teammate's
git fetch origin 'refs/notes/empirica/*:refs/notes/empirica/*'
```

For cross-AI orchestration (proposals, completion handshakes) — an
**optional** layer that empirica core doesn't require — see
`docs/architecture/EVENT_LISTENER.md`. Cortex + ntfy mediate that layer,
not git; both are opt-in when you want peer-AI mesh coordination.

---

## Sessions vs Transactions

| Concept | What it is | Bounded by |
|---|---|---|
| **Session** | A continuous AI working window | Compaction / explicit close |
| **Transaction** | A measurement cycle (PREFLIGHT → POSTFLIGHT) | Your choice — typically one coherent chunk of work |

A session can contain many transactions. A transaction can outlive a
session (POSTFLIGHT after a compaction). Every artifact is linked to
the transaction it was logged within — that's how the calibration
pipeline grounds your beliefs against observable outcomes.

---

## Troubleshooting

**"No project found at $PWD"** — run `empirica project-init`.

**`project-bootstrap` shows empty context** — no artifacts logged yet for
this project. Use `finding-log` / `unknown-log` / `decision-log` and
re-bootstrap.

**Project on disk but not in registry** — `empirica projects-discover --register`.

**Database corruption** — see `03_TROUBLESHOOTING.md`.

---

## See Also

- **First time:** [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md)
- **Multi-project lifecycle (discover / register / sync / prune / unregister):** [REGISTER_AND_MANAGE_PROJECTS.md](REGISTER_AND_MANAGE_PROJECTS.md)
- **CLI basics:** [04_QUICKSTART_CLI.md](04_QUICKSTART_CLI.md)
- **Workflow:** [SESSION_GOAL_WORKFLOW.md](SESSION_GOAL_WORKFLOW.md)
- **Cross-project queries:** `docs/reference/api/CROSS_PROJECT.md`
