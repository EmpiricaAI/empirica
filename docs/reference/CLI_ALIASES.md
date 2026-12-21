# CLI Command Aliases

> **Deprecated in 1.20.0, removed in 1.21.0:** `goal-create` (use `goals-create`). What this page says about it stops applying in 1.21.0; see the [1.20 upgrade guide](../guides/UPGRADE_TO_1.20.md#deprecated-removed-in-1210).

**Written:** 2026-02-08 (by hand; no script generates it) | **Updated:** 2026-12-06
**Purpose:** Quick shortcuts for common Empirica commands

---

> **Removed in 1.18.0.** The aliases nobody used in a 30-day census (2026-11-20) printed a deprecation notice from 1.17.14
> and were removed in 1.18.0; `empirica/config/removed_names.yaml` lists them. The aliases that were used stay. Use the
> full command names in anything you write down.

## Why Aliases?

Aliases reduce typing for frequently used commands. They're especially useful for AI agents who call these commands programmatically.

---

## Alias Reference

### Epistemic Transactions
| Command | Aliases | Description |
|---------|---------|-------------|
| `preflight-submit` | `preflight` | Submit PREFLIGHT assessment |
| `postflight-submit` | `postflight` | Submit POSTFLIGHT assessment |

### Session Management
| Command | Aliases | Description |
|---------|---------|-------------|
| `session-create` | — | Create new session |
| `sessions-list` | `session-list` | List all sessions |
| `sessions-show` | — | Show session details |
| `sessions-export` | — | Export session to JSON |
| `sessions-resume` | — | Resume previous session |

### Goals
| Command | Aliases | Description |
|---------|---------|-------------|
| `goals-create` | `gc`, `goal-create` | Create new goal |
| `goals-list` | `gl` | List goals |
| `goals-complete` | `goal-complete` | Mark goal complete |
| `goals-progress` | — | Check goal progress |
| `goals-add-task` | — | Add task to goal |
| `goals-complete-task` | — | Complete a task |

### Logging (Breadcrumbs)
| Command | Aliases | Description |
|---------|---------|-------------|
| `finding-log` | — | Log a finding |
| `unknown-log` | — | Log an unknown |
| `deadend-log` | — | Log a dead-end |

### Messaging
| Command | Aliases | Description |
|---------|---------|-------------|
| `message-send` | — | Send message to AI |
| `message-inbox` | — | Check inbox |
| `message-read` | — | Read specific message |
| `message-reply` | — | Reply to message |

### Project
| Command | Aliases | Description |
|---------|---------|-------------|
| `project-bootstrap` | — | Bootstrap project context |
| `project-list` | — | List all projects |
| `project-switch` | — | Switch active project |
| `project-search` | — | Semantic search in project context |
| `project-embed` | — | Embed project artifacts to Qdrant |

### Utilities
| Command | Aliases | Description |
|---------|---------|-------------|
| `qdrant-status` | — | Show Qdrant collection inventory and stats |
| `qdrant-cleanup` | — | Remove empty Qdrant collections (dry-run by default) |

---

## Usage Examples

```bash
# Transactions:
empirica preflight-submit ...
empirica postflight-submit ...

# Quick goal creation:
empirica gc --objective "Fix bug"

# Breadcrumbs:
empirica finding-log --finding "Found root cause" --impact 0.7
empirica unknown-log --unknown "Need to investigate X"
empirica deadend-log --approach "Tried Y" --why-failed "Z"

# Project search (semantic, searches Qdrant — requires --project-id):
empirica project-search --project-id <UUID> --task "isolation bugs"              # Focused: eidetic + episodic
empirica project-search --project-id <UUID> --task "auth middleware" --type all  # Full: all 4 collections
empirica project-search --project-id <UUID> --task "deployment" --global         # Include cross-project learnings

# Project embed (sync artifacts to Qdrant — requires --project-id):
empirica project-embed --project-id <UUID> --output json           # Embed project artifacts
empirica project-embed --project-id <UUID> --global --output json  # Also sync high-impact to global
```

---

## Adding New Aliases

Aliases are defined in two places:
1. **Parser registration:** `empirica/cli/parsers/*.py` - `add_parser(..., aliases=[...])`
2. **Handler mapping:** `empirica/cli/cli_core.py` - `command_handlers` dict

Both must be updated for an alias to work.

---

## See Also

- [CLI Quickstart](../human/end-users/04_QUICKSTART_CLI.md)
- [Full Command Reference](../human/developers/CLI_COMMANDS_UNIFIED.md)
