# Upgrading to Empirica 1.18

This guide covers the 1.17.x → 1.18 jump. **1.18.0 removes names, it adds no behaviour.** Every command, alias, flag
and skill below printed a deprecation notice for at least one 1.17 release and is now gone. If a script, alias, hook
or prompt of yours still uses one, it fails with an unknown-command or unknown-flag error. The replacement is in the
tables below, and every removed name is recorded so it cannot come back unnoticed.

---

## Quick upgrade

```bash
pip install --upgrade empirica
empirica setup-claude-code --force          # refresh hooks + plugin skills (two skills are gone)
empirica doctor                             # green = ready
```

Then search your own scripts, shell aliases and prompts for the names below:

```bash
rg -n -w -e 'goal-add-task' -e 'goal-complete-task' -e 'goals-refresh' -e 'goals-get-stale' -e 'msg-send' ~/
```

## Removed aliases (use the full command)

| Removed | Use |
|---|---|
| `bootstrap`, `pb` | `project-bootstrap` |
| `sc` | `session-create` |
| `sl` | `sessions-list` |
| `sr`, `session-resume` | `sessions-resume` |
| `session-show` | `sessions-show` |
| `session-export` | `sessions-export` |
| `pre` | `preflight-submit` |
| `post` | `postflight-submit` |
| `fl` | `finding-log` |
| `ul` | `unknown-log` |
| `de` | `deadend-log` |
| `goal-activate`, `goal-add-task`, `goal-archive`, `goal-complete-task`, `goal-list`, `goal-progress`, `goal-reopen` | the `goals-` form: `goals-activate`, `goals-add-task`, `goals-archive`, `goals-complete-task`, `goals-list`, `goals-progress`, `goals-reopen` |
| `mi`, `msg-inbox` | `message-inbox` |
| `mr`, `msg-read` | `message-read` |
| `ms`, `msg-send` | `message-send` |
| `msg-reply` | `message-reply` |
| `tx-adopt` | `transaction-adopt` |

The aliases people actually used (`gc`, `gl`, `goal-create`, `goal-complete`, `preflight`, `postflight`,
`session-list`) stay.

## Removed commands

| Removed | Instead |
|---|---|
| `goals-get-stale` | nothing: the stale goal status was removed in an earlier migration, so it always returned an empty list. Due dates (`goals-create --due`) bring planned work back |
| `goals-refresh` | nothing: it refreshed that removed status and did nothing |
| `mco-load` | nothing: it went unused for 30 days and nothing named it |
| `log-token-saving` | nothing: it went unused for 30 days; it fed only one per-session token report |
| `engagement-walk` | nothing in core: engagements live in empirica-workspace's CRM |

## Removed flags

| Command | Removed flag | Use |
|---|---|---|
| `check` | `--remaining-unknowns` | `--unknowns` |
| `postflight-submit` | `--changes` | `--reasoning` |
| `checkpoint-load` | `--format` | `--output` |
| `delete-artifacts` | `--dry-run` | nothing: a dry run is the default; `--apply` deletes |

`handoff-create --remaining-unknowns` is a different flag and stays.

`efficiency-report --session-id` still works but prints a deprecation notice: its token-savings report has no writer
since 1.18.0, and the flag goes in 1.19.0.

## Removed skills

| Removed | Instead |
|---|---|
| `/message-cleanup` | the `empirica message-cleanup` command; its opt-in loop runs it for you |
| `/services-audit-cron` | `/services-auditor`, which carries its own scheduling |

`empirica setup-claude-code --force` removes them from your plugin directory.

## Removed from the Python API

`empirica.core.epistemic_trajectory.search_trajectories` is gone. From the command line use `empirica project-search`; in Python, `search_epistemics` in `empirica.core.qdrant.epistemics_store`, which it wrapped (its arguments differ: `query_text` and `filters`).

---

## Further back

Older guides (1.14, 1.13, 1.11, 1.10) live in [docs/guides/](./).
