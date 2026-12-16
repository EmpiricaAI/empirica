# Upgrading to Empirica 1.19

This guide covers the 1.18.x → 1.19 jump. **1.19 changes how lifecycle reads are scoped.** A session is a compaction
boundary, not a unit of work, so the commands that look at "your open work" now reach the practice's work from earlier
sessions. Nothing you have to run by hand: two database migrations apply on first use, and one flag is removed.

---

## Quick upgrade

```bash
pip install --upgrade empirica
empirica setup-claude-code --force          # refresh hooks (pre-compact and the statusline changed)
empirica doctor                             # green = ready
```

The migrations run the first time any command opens a practice's store. They add a table, three triggers and two
indexes; no existing row is changed.

## What reads across sessions now

Before 1.19, these looked only at the current session, so work opened before a context compaction (which starts a new
session) dropped out of view:

| Where | Now reaches |
|---|---|
| Statusline goal bar | the practice's goal in progress |
| PREFLIGHT's look back at the previous transaction, notes, turn average | the practice's previous POSTFLIGHT by this AI |
| POSTFLIGHT goal criteria | the goals in play in the transaction (see below) |
| CHECK's intent gaps, `blindspot-scan`, the snapshot, blindspot outcomes | the practice's goals in progress |
| `project-bootstrap`'s open work | goals created from another project into this practice |

## Behaviour a script could notice

**POSTFLIGHT scores the success criteria of the goals in play.** That is this session's goals plus the practice's goals
in progress that the transaction named in PREFLIGHT's `goal_ids`, created, or worked a task on. A goal carried over
from an earlier session is scored only when the transaction touches it, so name it in `goal_ids` if you want its
criteria evaluated.

**`assess-state --session-id` answers not found for a session that does not exist** (`{"ok": false, ...}`, exit 1).
It used to answer `has_session: true` for any id it was given. A short id or an alias (`latest`) resolves as it does for
`sessions-show`.

**`goals-create --project-id <practice>` records that practice on the goal.** It used to leave the goal's practice
empty, so the practice-wide reads above could not see it. A goal created `planned` or `blocked` now records that as its
first status.

### In 1.19.2

**Legacy project types are no longer types.** `software`, `product`, `application`, `feature` and `documentation` stopped
being accepted or read as types: `workspace-list --type software` is refused, and a leftover value calibrates as `default`. A
store still holding one is retired when next opened (`documentation` becomes `content`, the others unclassified with a
`legacy-type:<name>` tag); a `project.yaml` keeps its value until you set a type with `empirica project-update --type <type>`.

**`auth token` says when it picked a default team.** With several teams signed in and no `--org`, it names on stderr the team
it chose and the others; stdout stays the bare token, and `--output json` gains `other_teams`. Pass `--org` when a request is
for a specific team.

## New

**Goal status history.** Every creation, status change and archive of a goal is recorded in `goal_status_events`,
whoever makes it. When a goal command makes the change (`goals-complete`, `goals-mark-stale`, `goals-activate`,
`goals-reopen`, `goals-create`, `resolve-artifacts`), the row carries that transaction's id. History starts at the
upgrade: none is invented for existing goals.

**`skill-fetch --cortex`** reads the skills and prompt layers Cortex serves this seat, using the `auth login` sign-in,
and writes nothing. A harness can call it from its session-start hook and cache by `sha256` and `version`:

```bash
empirica skill-fetch --cortex --harness <name> --output json     # the catalogue
empirica skill-fetch --cortex --name <skill or layer> --output json
```

Any failure prints `{"ok": false, "error": ...}` and exits 1. Since 1.19.1, a name that is both a skill and a prompt layer
needs `--kind skill` or `--kind prompt`, and `--url`, `--file` and `--tags` are refused with `--cortex` rather than ignored.

## Removed

| Removed | Use |
|---|---|
| `efficiency-report --session-id` (deprecated in 1.18.0; its token-savings report had no writer) | `efficiency-report` is the usage census |

To find it in your own scripts:

```bash
rg -n 'efficiency-report[^|]*--session-id' ~/
```

---

Full detail, with the measurements behind each change: [CHANGELOG](../../CHANGELOG.md), section 1.19.0.
