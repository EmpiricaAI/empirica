# Memory Management Commands

> **Deprecated in 1.20.0, removed in 1.21.0:** `memory-report`, `qdrant-cleanup`. What this page says about them stops applying in 1.21.0; see the [1.20 upgrade guide](../guides/UPGRADE_TO_1.20.md#deprecated-removed-in-1210).

Eight commands expose Empirica's attention-budget, context-budget, retrieval and Qdrant
maintenance code directly. They are low-level: the normal workflow (PREFLIGHT retrieval,
`project-search`, CHECK's pattern check) calls the same code for you, and none of these is
needed for everyday work.

| Command | What it does | Handler |
|---|---|---|
| `memory-prime` | Splits a findings budget across investigation domains | `memory_commands.py` |
| `memory-scope` | Lists items in the in-process context budget, by zone | `memory_commands.py` |
| `memory-value` | Ranks a project's findings and open unknowns by value per token | `memory_commands.py` |
| `pattern-check` | Checks an approach against logged dead ends and a risky vector pattern | `memory_commands.py` |
| `session-rollup` | Scores, de-duplicates and gates findings from child sessions | `memory_commands.py` |
| `memory-report` | Reports the in-process context budget, plus Claude Code memory-folder stats | `memory_commands.py` |
| `qdrant-status` | Lists Qdrant collections and point counts | `utility_commands.py` |
| `qdrant-cleanup` | Deletes empty Qdrant collections (dry run by default) | `utility_commands.py` |

Handlers live in `empirica/cli/command_handlers/`. Every command takes
`--output {human,json}`; the default is `human`.

---

## memory-prime

Allocates a budget of findings across domains, before splitting an investigation between
several agents.

```bash
empirica memory-prime --session-id <ID> \
  --domains '["security", "performance", "architecture"]' \
  --budget 20 --know 0.5 --uncertainty 0.5 \
  --prior-findings '{"security": 3}' --dead-ends '{"architecture": 1}' \
  --persist
```

| Flag | Default | Meaning |
|---|---|---|
| `--session-id` | required | Session the budget belongs to |
| `--domains` | required | JSON array of domain names |
| `--budget` | `20` | Total findings to allocate |
| `--know`, `--uncertainty` | `0.5` | Current vectors, used in the gain estimate |
| `--prior-findings` | `{}` | JSON object: findings already logged per domain |
| `--dead-ends` | `{}` | JSON object: dead ends already logged per domain |
| `--persist` | off | Write the budget to the `attention_budgets` table |

Each domain gets an estimated information gain that falls as its prior findings and dead ends
grow (`empirica/core/attention_budget.py`). The budget is split in proportion to the gains,
every domain gets at least one, and the rounding remainder goes to the highest-gain domain.
Output (human):

```
🎯 Attention Budget Allocated (total: 20)
============================================================
  performance          [████████████████░░░░░░░░░░░░░░] 11 (gain: 0.50)
  architecture         [███████░░░░░░░░░░░░░░░░░░░░░░░]  5 (gain: 0.25)
  security             [██████░░░░░░░░░░░░░░░░░░░░░░░░]  4 (gain: 0.20)
============================================================
Budget ID: <uuid>
```

`--persist` adds a `✓ Persisted to database` line. The Claude Code `subagent-start` hook reads
the parent session's latest persisted budget when a subagent starts, and records the
allocation for the domain matching the agent's name (the part after `:`, so
`empirica:security` gets the `security` allocation) in the subagent's start record. When no
budget exists it creates a default one of 20, and when the budget's remaining count is zero its
hook message carries a warning. The allocation is not injected into the subagent's context;
put it in the prompt if the subagent should respect it.

---

## memory-scope and memory-report

Both read the **context budget manager** (`empirica/core/context_budget.py`), which tracks
items in three zones:

| Zone | Holds | Default limit |
|---|---|---|
| ANCHOR | Things that should never be evicted (goals, constraints) | 15,000 tokens |
| WORKING | The active task's context | 150,000 tokens (a target, not a cap) |
| CACHE | Recently used, evictable under pressure | 35,000 tokens |

The total capacity is 200,000 tokens. Limits come from `load_thresholds_from_config()`.

**Limitation:** the manager's inventory lives in the memory of one process and is not saved.
Each `empirica` command is a new process, so from the CLI these two commands start from an
empty inventory and report zero items. They show real contents only inside a long-running
process that has been feeding the manager.

```bash
empirica memory-scope --session-id <ID> [--scope-breadth 0.5] [--scope-duration 0.5] \
  [--zone {anchor,working,cache,all}] [--content-type finding] [--min-priority 0.0]

empirica memory-report --session-id <ID>
```

`memory-scope` filters the inventory by zone, content type and minimum priority, then sorts
by priority, boosting WORKING items by `--scope-breadth` and every item by
`--scope-duration × epistemic value`. Content types: `calibration`, `protocol`, `finding`,
`unknown`, `dead_end`, `goal`, `code`, `conversation`, `skill`, `bootstrap`, `system_prompt`.

`memory-report` prints total utilisation, each zone's use against its limit, and, when
present, a memory-pressure warning and the number of eviction candidates. In human output it
then adds a **Claude Code Memory Layer** section: the memory folder, its file count and size,
`MEMORY.md` line count, and counts of manual and `promoted_` files. The JSON output does not
include that section.

---

## memory-value

Ranks the project's findings and open unknowns by estimated value per token, and returns as
many as fit a token budget.

```bash
empirica memory-value --session-id <ID> --query "authentication" --budget 5000 --min-gain 0.1
```

| Flag | Default | Meaning |
|---|---|---|
| `--session-id` | required | Used to find the project when `--project-id` is not given |
| `--query` | required | Echoed in the output. **It does not filter or rank anything.** |
| `--budget` | `5000` | Token budget for the selection |
| `--project-id` | the session's project | Project to read |
| `--min-gain` | `0.1` | Drop items whose estimated gain is below this |
| `--include-eidetic`, `--include-episodic` | off | Accepted, but currently ignored |

Each item's value is `gain × novelty / tokens × 1000`. Novelty compares the item with those
scored before it; unknowns get a 1.2× gain bonus. Items are sorted by value and taken in that
order while they fit the budget. For retrieval that actually matches a query, use
`empirica project-search --task "<query>"`.

---

## pattern-check

Checks a described approach against the project's logged dead ends, and flags the
high-uncertainty, low-knowledge vector pattern.

```bash
empirica pattern-check --session-id <ID> --approach "Use Redis for session storage" \
  --know 0.6 --uncertainty 0.4 [--threshold 0.7] [--project-id <ID>]
```

It calls `check_against_patterns` (`empirica/core/qdrant/pattern_retrieval.py`), the same check
CHECK runs. Dead-end matching is a semantic search, so it needs the retrieval backend
(Qdrant); without it no dead ends can match. The risk level is:

- **high** when any dead end matches at `--threshold` or above;
- **medium** when `--uncertainty` is 0.5 or more and `--know` is 0.4 or less (the output then
  shows `Mistake risk: 50%`);
- **low** otherwise.

Mistake matches that `check_against_patterns` also finds are not shown by this command.

---

## session-rollup

Collects the findings logged in the child sessions of a parent, scores them, removes near-duplicates and keeps
the best within a budget.

```bash
empirica session-rollup --parent-session-id <ID> \
  [--budget 20] [--min-score 0.3] [--jaccard-threshold 0.7] \
  [--semantic-dedup] [--project-id <ID>] [--log-decisions]
```

| Flag | Default | Meaning |
|---|---|---|
| `--budget` | `20` | Most findings to accept |
| `--min-score` | `0.3` | Lowest score accepted |
| `--jaccard-threshold` | `0.7` | Word-overlap similarity treated as a duplicate |
| `--semantic-dedup` | off | Also de-duplicate by Qdrant similarity (uses the project) |
| `--log-decisions` | off | Record the accept/reject decisions in the database |

Child sessions are sessions whose `parent_session_id` is the parent: the `subagent-start`
hook creates one for each Claude Code subagent, and `session-create --parent-session-id
<parent>` creates one by hand. A finding's score uses its `impact` as the confidence input. The human output shows child
session count, totals before and after de-duplication, the acceptance rate, the top five
accepted findings with their agent and score, and the rejected count. The command reports
results; it does not copy accepted findings into the parent session.

---

## qdrant-status and qdrant-cleanup

```bash
empirica qdrant-status                 # collections, points, empty collections
empirica qdrant-cleanup                # list empty collections (dry run)
empirica qdrant-cleanup --execute      # delete them
```

Both print an error and exit non-zero when Qdrant cannot be used (`qdrant-status` suggests
setting `EMPIRICA_QDRANT_URL`). Collections are
created lazily, on a project's first write of each type (`init_collections` in
`empirica/core/qdrant/collections.py` only checks availability). Installations from before that
change may still carry empty collections, which `qdrant-cleanup` removes.

---

## Related

- [Sentinel Architecture](../architecture/SENTINEL_ARCHITECTURE.md)
- [Multi-Session Learning](../human/developers/MULTI_SESSION_LEARNING.md)
- [Environment Variables](./ENVIRONMENT_VARIABLES.md)
