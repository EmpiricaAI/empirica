# .empirica-project/ — using Empirica on Empirica

Empirica is developed with Empirica: contributors (human or AI) open measured transactions,
log what they learn, and track work as goals. This directory holds one file,
`PROJECT_CONFIG.yaml`, and this README says which parts of it anything still reads.

## The workflow

The contributor workflow lives in [`CONTRIBUTING.md`](../CONTRIBUTING.md), under
"Using Empirica to develop Empirica (dogfooding)". In short:

```bash
empirica session-create --output json
empirica preflight-submit -      # open the transaction; JSON on stdin
# investigate, log findings / unknowns / decisions as you go
empirica check-submit -          # gate the move from investigating to changing things
# change things, run tests, commit
empirica postflight-submit -     # close the transaction
```

`empirica preflight-submit --schema` prints the PREFLIGHT payload schema; CONTRIBUTING shows
the shape of all three. Work is tracked with `empirica goals-create` and `goals-add-task`; see [`AGENTS.md`](../AGENTS.md).
For trivial fixes (a typo, a one-line config change), skip the transaction and just commit.

## What reads PROJECT_CONFIG.yaml

Only these parts are live:

| Key | Read by | Effect |
|---|---|---|
| `transaction.soft_reminder_turns` | `transaction-enforcer.py` hook | Turns with an open transaction before a reminder to POSTFLIGHT (default 12; `EMPIRICA_TX_SOFT_TURNS` wins). |
| `transaction.max_transaction_turns` | `transaction-enforcer.py` hook | Turns before stopping is blocked until POSTFLIGHT (default 20; `EMPIRICA_TX_HARD_TURNS` wins). |
| `transaction.log_artifacts_reminder_turns` | `context-shift-tracker.py` hook | Turns without a logged artifact before a reminder (default 15). |
| `project.version` | `scripts/release.py` | Rewritten to the new version on every release. |

Both hooks look for `.empirica-project/PROJECT_CONFIG.yaml` first and `PROJECT_CONFIG.yaml`
second, in the project root. The hooks live in
`empirica/plugins/claude-code-integration/hooks/`.

The other sections (`bootstrap`, `workflow`, `testing`, `collaboration`, `meta_principles`,
`project_goals`) are not read by any code. They date from the 1.0 era (`bootstrap` still
points at `docs/production/`, which no longer exists, and `project_goals` lists "PyPI
publication" as future work). Take current guidance from `CONTRIBUTING.md`, not from them.

## Elsewhere

- `empirica workspace-init` writes a `PROJECT_CONFIG.yaml` with `project` and `bootstrap`
  sections when it initialises other repositories.
- Per-project Empirica settings (identity, subjects, the beads default) live in
  `.empirica/project.yaml`, not here.
