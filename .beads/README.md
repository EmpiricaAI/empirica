# .beads/ — optional bd issue-tracker data

This directory holds the data of [Beads](https://github.com/steveyegge/beads) (`bd`), a
git-native issue tracker. In this repository Beads is **optional**: work is tracked with
Empirica goals and tasks (see `AGENTS.md`), and `bd` issues exist only for goals that were
created with `--use-beads`.

## What is here

| File | What it is |
|---|---|
| `issues.jsonl` | The tracked issue export, one JSON object per line. This is the copy git carries. |
| `config.yaml` | `bd` settings for this repository (all defaults are commented out). |
| `metadata.json` | Tells `bd` which local database and JSONL export to use. |
| `.gitignore` | Keeps the local SQLite database, daemon files and merge temporaries out of git. |

The SQLite database `bd` works from (`beads.db`) is local and untracked.

## How it connects to Empirica

```bash
empirica goals-create --objective "..." --description "..." --use-beads
```

`--use-beads` creates a `bd` issue alongside the goal and stores its id on the goal
(`beads_issue_id`). Without the flag, no issue is created. A project can make it the default
by setting `beads: {default_enabled: true}` in its project config. If the `bd` command is not
installed, the goal is still created and a warning says the issue was not.

## Working with bd directly

```bash
bd list                                   # issues in this repository
bd show <issue-id>
bd create "Title"
bd update <issue-id> --status in_progress
bd close <issue-id>
bd sync                                   # synchronise issues with the git remote
```

`bd --help` and `bd quickstart` cover the rest. The commands above were checked against
`bd` 0.30.0.
