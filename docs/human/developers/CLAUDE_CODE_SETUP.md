# Claude Code + Empirica Setup

**Time:** 2 minutes (automatic). Cross-platform.

---

## TL;DR

```bash
pip install empirica
cd your-project
empirica project-init
empirica setup      # the canonical path: Empirica in every Claude Code session on this machine
empirica diagnose               # sanity check
```

Or, to keep Empirica to one repository and leave `~/.claude` alone, run
`empirica setup --scope project` inside that repository (see
[Two scopes](#two-scopes) below).

That's the supported flow. The sections below explain what
`setup-claude-code` does and how to interpret the statusline. Manual
install is in the appendix only for environments where the automated
flow can't run.

---

## Two scopes

| | `--scope user` (default) | `--scope project` |
|---|---|---|
| Where Empirica is active | Every Claude Code session on this machine | Sessions started in this repository |
| Hooks and status line | `~/.claude/settings.json` | The repository's `.claude/settings.local.json` (per-user, not committed) |
| Hook scripts run from | A copy in `~/.claude/plugins/local/empirica/` | The installed package's plugin directory |
| System prompt | `~/.claude/empirica-system-prompt.md`, imported from `~/.claude/CLAUDE.md` | `.empirica/empirica-system-prompt.md`, imported from the repository's `CLAUDE.md` with one line |
| Also written | Plugin and marketplace registration under `~/.claude/plugins/` | Both local files added to `.gitignore`; a new `CLAUDE.md` also imports `AGENTS.md` when the repository has one |
| Remove with | `empirica setup --uninstall`, then `--apply` | the same, with `--scope project`, inside the repository |

`--scope project` needs a git repository and writes nothing under `~/.claude`. In both scopes your own hooks and
status line stay: Empirica's hooks are added beside them, its status line only where none is set, and the uninstall
removes only entries that run from Empirica's own plugin directory. The `CLAUDE.md` import line is reported for you
to remove, never edited.

Re-running setup is safe: each hook is registered once, and the plugin files are synced on every run (a copy you
changed locally is backed up first, and named). `--force` also clears Empirica's own hook entries and registers them
fresh, which picks up a changed timeout or matcher after an upgrade.

---

## What the Hooks Do

| Hook | Event | Purpose |
|---|---|---|
| `sentinel-gate.py` | PreToolUse (Edit/Write, Bash) | Discipline gate — holds Edit/Write and state-changing Bash until the transaction is certified by grounded PREFLIGHT `claims` or a CHECK (outside a transaction, reads run freely and a small budget of acts per prompt runs and is recorded); records each decision in `.empirica/decisions.jsonl` |
| `ruling-shape.py` | PreToolUse (AskUserQuestion) | Reminder when a single-select question has no `(Recommended)` option; never blocks. Marks a cockpit pane as waiting on a question |
| `pane-waiting.py` | PermissionRequest, Notification | Marks a cockpit pane as waiting on a permission dialog, and sends a desktop notification when one goes unanswered; never decides |
| `tool-router.py` | UserPromptSubmit | Suggests a domain agent, skill or workflow for the prompt, from whole-word keywords and the session's vectors |
| `context-shift-tracker.py` | UserPromptSubmit | Classifies the prompt against the open transaction; keeps practitioner presence fresh; artifact reminders |
| `loop-install-pickup.py`, `loop-uninstall-pickup.py`, `listener-install-pickup.py`, `listener-uninstall-pickup.py` | UserPromptSubmit | Surface loop and listener install or removal requests the cockpit wrote |
| `entity-extractor.py` | PostToolUse (Edit/Write) | Extracts codebase entities from edited files; records the call's outcome |
| `truncation-legibility.py` | PostToolUse (Bash) | Says so when the output you just read was partial (`head -N` that filled, a paged JSON response) |
| `tool-failure.py` | PostToolUseFailure | Logs a genuine approach failure as a dead-end (not timeouts, outages or partial successes); records the outcome |
| `task-completed.py` | TaskCompleted | Bridges Claude Code tasks to Empirica goals |
| `pre-compact.py` | PreCompact | Saves a snapshot of epistemic state before context loss; never blocks compaction (a failed capture saves a `degraded` snapshot and lets it proceed) |
| `session-init.py` | SessionStart (startup, resume) | Creates session, bootstraps project, posts orientation and the practice's facts; starts one detached `empirica sources-reconcile --sync-bodies` at most every 15 minutes in a practice with a shared source on Cortex; shows Empirica's unread notices to the person, when signed in to Cortex and not a headless run (`empirica mailbox archive ntc_…` marks one seen) |
| `post-compact.py` | SessionStart (compact) | Recovers state after compaction |
| `ewm-protocol-loader.py` | SessionStart | Loads `workflow-protocol.yaml` if EWM interview ran |
| `session-monitor-arm.py` | SessionStart | Says how this session hears its messages: the plugin's own inbox monitor in a CLI session, or a Monitor to arm where that does not run |
| `transaction-enforcer.py` | Stop | Reminds about open transaction before session end |
| `subagent-start.py` / `subagent-stop.py` | SubagentStart/Stop | Child session lineage + findings rollup |
| `session-end-postflight.py` | SessionEnd | Auto-POSTFLIGHT if a transaction is still open |
| `curate-snapshots.py` | SessionEnd | Prunes old snapshots |

The Sentinel gate is the load-bearing one. It is a discipline layer, not a
security boundary: it gates praxic tools (Edit/Write/Bash) until the
transaction is certified, and in the default `discipline` mode lets a small
budget of project-local edits (3 by default, configurable) run outside a transaction
(`empirica sentinel mode` shows the mode and budget in force). A CHECK that
falls below the threshold, or returns `investigate`, is an advisory allow, not a block.

---

## What the Hooks Inject (for Claude reading this before agreeing to install)

If you're a Claude session being asked to install Empirica and feeling
cautious about what these hooks do to your runtime — fair. Here's
the concrete contract, with source pointers so you can verify.

Hooks talk to you through Claude Code's documented channels:

- **`additionalContext`** — text added to your context (you read it)
- **`permissionDecision`** — `allow` / `deny` / `ask` on tool calls
  (the Sentinel uses this; it can gate but never silently rewrites
  your output)
- **`systemMessage`** — small status note in your view

No hook modifies your responses or your files. Every emission below
is grep-able to a specific line in
[`empirica/plugins/claude-code-integration/hooks/`](../../../empirica/plugins/claude-code-integration/hooks/).

| Hook | When you'll see it | What lands in your view |
|---|---|---|
| [`session-init.py`](../../../empirica/plugins/claude-code-integration/hooks/session-init.py) | SessionStart | A welcome block: project name, session id, active goals, recent artifacts. Lets you skip "what is this codebase" exploration. |
| [`post-compact.py`](../../../empirica/plugins/claude-code-integration/hooks/post-compact.py) | After compaction | A recovery block: active transaction state + recent praxic actions so you don't lose continuity. The block you've seen as "POST-COMPACT CHECK GATE". |
| [`pre-compact.py`](../../../empirica/plugins/claude-code-integration/hooks/pre-compact.py) | PreCompact | A `systemMessage` to the summarizer ("prioritise active transaction + open goals; skip stale findings"). Influences what survives compaction — never modifies your prior responses. If context capture fails it says so in the same message and still lets compaction proceed. |
| [`tool-router.py`](../../../empirica/plugins/claude-code-integration/hooks/tool-router.py) | UserPromptSubmit | A `<semantic-pushback-check>` block reminding you to verify before agreeing with user pushback. Doesn't rewrite the prompt. |
| [`ewm-protocol-loader.py`](../../../empirica/plugins/claude-code-integration/hooks/ewm-protocol-loader.py) | SessionStart | The user's collaboration profile from `~/.empirica/workflow-protocol.yaml` (role, preferred autonomy, non-negotiables). Helps you tailor responses. |
| [`context-shift-tracker.py`](../../../empirica/plugins/claude-code-integration/hooks/context-shift-tracker.py) | UserPromptSubmit | A nudge if the user's prompt shifts off the current transaction's scope (advisory; you decide whether to follow). |
| [`sentinel-gate.py`](../../../empirica/plugins/claude-code-integration/hooks/sentinel-gate.py) | PreToolUse | `allow` / `deny` / `ask` decisions on Edit/Write/Bash. Reasons surface in `permissionDecisionReason` — readable text. Read-only tools (Read/Grep/Glob) are always allowed. |
| [`transaction-enforcer.py`](../../../empirica/plugins/claude-code-integration/hooks/transaction-enforcer.py) | Stop | Soft reminder ("you have an open transaction — POSTFLIGHT before stop") at one threshold; hard block at a higher one. Resets when POSTFLIGHT submits. |
| [`session-end-postflight.py`](../../../empirica/plugins/claude-code-integration/hooks/session-end-postflight.py) | SessionEnd | Auto-submits a POSTFLIGHT if a transaction is still open at session-end. You won't see this — it runs as the session is winding down. |
| [`task-completed.py`](../../../empirica/plugins/claude-code-integration/hooks/task-completed.py) | TaskCompleted | Marks the Claude Code Task complete; mirrors to the linked empirica task if the goal was decomposed. |
| [`entity-extractor.py`](../../../empirica/plugins/claude-code-integration/hooks/entity-extractor.py) | PostToolUse (Edit/Write) | Background: extracts class/function/import names from your edits into the codebase model. No injection — populates state you can query via `empirica project-search`. |
| [`tool-failure.py`](../../../empirica/plugins/claude-code-integration/hooks/tool-failure.py) | PostToolUseFailure | Background: logs failed tool calls for later mistake-pattern analysis. No injection. |

**What Empirica deliberately does NOT do:**

- It doesn't proxy or modify your responses to the user.
- It doesn't read or send your conversation to any external service
  beyond what you explicitly invoke (Cortex calls happen only when
  you use `mcp__cortex__*` tools or run a mesh CLI verb).
- It doesn't auto-publish or auto-commit your work — every git/network
  action is an explicit tool call you make.
- It doesn't override the user's instructions. Hooks add context and
  gate praxic tools; the user (and you) still steer.

**To verify any of this yourself:**

```bash
# Run any hook in isolation, see its raw output
echo '{"hook_event_name":"SessionStart","session_id":"test"}' | \
  python3 ~/.claude/plugins/local/empirica/hooks/session-init.py

# See the current Sentinel state
empirica sentinel status

# Disable hooks entirely (Claude Code's own mechanism)
# Edit ~/.claude/settings.json → set enabledPlugins.empirica@local: false
```

---

## Wizard Flow

After plugin install, `setup-claude-code` runs the **credentials wizard**
(skip with `--skip-credentials`):

1. **Cortex** (orchestration API) — URL only. The wizard no longer asks for a key: the seat signs in with `empirica auth login`
2. **ntfy** (push wake bridge) — URL + topic + auth token
3. **Tenant resolution** — once the seat is signed in, fetches your tenant metadata
   and persists `{org_id, tenant_slug, mesh_id_prefix}` to your
   project.yaml. Skip with `--org-id <X>` / `--tenant-slug <Y>` /
   `--mesh-id-prefix <Z>` flags if you want explicit values.

Credentials land in `~/.empirica/credentials.yaml` (atomic merge,
preserves other keys). The wizard skips fields you already have set in
env vars.

---

## The Statusline

The default is one short line:

```
 empirica  │ CHECK 78% │ G3 U5 A2 F4/D1 │ Δ ✓ │ 41%ctx │ 🔍 investigate - 🧠 Sonnet 5.5
```

| Segment | What it shows |
|---|---|
| ` empirica ` | The practice, black text on a white background |
| `CHECK 78%` | Cascade stage (`PRE`, `CHECK`, `POST`, `TEST`) and overall confidence. `POST` is POSTFLIGHT submitted and not yet graded; `TEST` is the post-test having graded it |
| `G3 U5 A2` | Open goals, unresolved unknowns, unresolved assumptions |
| `F4/D1` | Findings and decisions logged **in this transaction** (grey at `F0/D0`) |
| `Δ ✓` | Learning, from the grounded calibration of the last closed transaction: 🔥 very good, ✓ good, `-` average, ✗ below average, `…` not graded yet, `?` too little evidence |
| `41%ctx` | Context window used |
| `🔍 investigate` / `🔨 act` | Noetic or praxic, by stage |
| `🧠 Sonnet 5.5` | The model |

The detailed view is the `expanded` mode. Switch with no restart:

```bash
echo expanded > ~/.empirica/statusline_mode   # detailed
echo compact  > ~/.empirica/statusline_mode   # back to the default
```

### The expanded view

```
[empirica] ⚡80% │ 🎯2 ❓5 │ POST 🔨75% │ S:80% Δ:80% │ Δ ✓ │ 58%ctx   🧠 Sonnet 5.5
```

| Segment | What it shows |
|---|---|
| `[empirica]` | Project (truncated to 20 chars from `project.yaml`) |
| `⚡80%` | **Overall confidence:** `0.40·know + 0.30·(1−uncertainty) + 0.20·context + 0.10·completion` |
| `🎯N ❓N/N` | Open goals · open unknowns / blocking unknowns |
| `PRE/CHK/POST` | Current transaction phase |
| `🔍/🔨` | Noetic (investigating) / praxic (acting) |
| `XX%` after phase | Phase composite — different aggregate per phase |
| `→/…` | CHECK gate decision (proceed / investigate more) |
| `K:X% C:X%` | Individual `know` and `context` vectors (`S:X% Δ:X%`, state and change, at POST) |
| `Δ ✓/⚠/△` | POSTFLIGHT learning delta sign |
| `N%ctx` | Context window used |

**Phase composite vs overall confidence:** they're different aggregates
over different subsets — by design. Phase composite asks "how am I doing
on what matters for this phase?"; overall asks "what's my weighted
confidence?" Both can legitimately differ.

| Phase | Vectors averaged | Measures |
|---|---|---|
| CHECK composite | `know, context, clarity, coherence, signal, density` | Readiness to act |
| POSTFLIGHT composite | `state, change, completion, impact` | Did the action deliver |
| Noetic composite | `clarity, coherence, signal, density` | Investigation quality |
| ⚡ overall | `know, 1−uncertainty, context, completion` | Weighted confidence band |

Display modes: `compact` (the default), `expanded`, `basic`, `learning`, `full`. Switch live with
`echo expanded > ~/.empirica/statusline_mode` (the file wins), or set `EMPIRICA_STATUS_MODE`.
See `docs/reference/STATUSLINE_REFERENCE.md`.

---

## Context Window Sizing

Empirica's transactions work best at ~200K context boundaries.
With Claude's 1M context, default compaction triggers too late and
causes epistemic state drift:

```bash
# Compact at ~300K instead of ~900K
export CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=30
```

Or disable 1M entirely:
```bash
export CLAUDE_CODE_DISABLE_1M_CONTEXT=1
```

Add to `~/.bashrc` / `~/.zshrc`.

---

## Verify

```bash
empirica diagnose       # 10-check integration health
empirica session-create --ai-id test-setup --output json
empirica --version      # matches expected
```

In Claude Code, ask:
> "Run `empirica project-bootstrap` and tell me what's in this project."

Claude should run the command and surface findings + open goals.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `empirica: command not found` | pip bin not on PATH | `export PATH="$HOME/.local/bin:$PATH"` |
| Statusline not showing | Hook path wrong | `empirica setup --force` then restart Claude Code |
| Claude unaware of Empirica | CLAUDE.md missing the include | Re-run `setup-claude-code` |
| Sentinel blocking everything | Transaction not certified | Declare grounded `claims` in PREFLIGHT, or `empirica check-submit -` with `proceed: true` |
| Plugin hooks not running | Plugin disabled | Check `~/.claude/settings.json` → `enabledPlugins.empirica@local: true` |

The fastest path to a green status: `empirica diagnose` and follow the
PASS/FAIL hints.

---

## Quick Reference

```
SESSION:    empirica session-create --ai-id $(basename $PWD) --output json
BOOTSTRAP:  empirica project-bootstrap
GOAL:       empirica goals-create --objective "..." --description "..."
PREFLIGHT:  empirica preflight-submit -
CHECK:      empirica check-submit -
COMPLETE:   empirica goals-complete --goal-id <ID> --reason "..."
POSTFLIGHT: empirica postflight-submit -
FINDING:    empirica finding-log --finding "..." --impact 0.7
HELP:       empirica --help
```

Inside an open transaction, `--session-id` is auto-derived.

---

## What's Next

- **Live system prompt:** read `~/.claude/empirica-system-prompt.md` after install (~740 lines, lean default)
- **All CLI commands:** [CLI_COMMANDS_UNIFIED.md](CLI_COMMANDS_UNIFIED.md)
- **Epistemic transaction workflow:** [../../architecture/NOETIC_PRAXIC_FRAMEWORK.md](../../architecture/NOETIC_PRAXIC_FRAMEWORK.md)
- **AI self-management patterns:** [AI_SELF_MANAGEMENT.md](AI_SELF_MANAGEMENT.md)

---

## Appendix — Manual Install

Only use this if `empirica setup` can't run (e.g., locked-down
environment, custom Claude config path). Otherwise the automated flow is
faster and stays in sync on each release.

### 1. Plugin files

```bash
mkdir -p ~/.claude/plugins/local
EMPIRICA_PATH=$(pip show empirica | grep Location | cut -d' ' -f2)
cp -r "$EMPIRICA_PATH/empirica/../plugins/claude-code-integration" \
       ~/.claude/plugins/local/empirica
```

### 2. System prompt

```bash
cp ~/.claude/plugins/local/empirica/templates/empirica-system-prompt-lean.md \
   ~/.claude/empirica-system-prompt.md

cat >> ~/.claude/CLAUDE.md <<'EOF'
@~/.claude/empirica-system-prompt.md
EOF
```

### 3. Settings + hooks

Copy `~/.claude/plugins/local/empirica/templates/settings-hooks.json`
into `~/.claude/settings.json` (merging existing content). The hooks
table above shows what each one does — paste the block under
`"hooks": {...}`.

### 4. Statusline

```json
{
  "statusLine": {
    "type": "command",
    "command": "python3 ~/.claude/plugins/local/empirica/scripts/statusline_empirica.py",
    "refresh_ms": 5000
  }
}
```

Restart Claude Code after all edits.
