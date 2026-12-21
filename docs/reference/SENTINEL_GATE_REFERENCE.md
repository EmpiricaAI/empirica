# Sentinel Gate Reference

**Status:** AUTHORITATIVE
**Source:** `empirica/plugins/claude-code-integration/hooks/sentinel-gate.py`
**Audience:** Developers. The agent-facing summary of the gate is the core prompt's NOETIC FIREWALL section; publishing it is allowed (see [Sentinel Constitution](../architecture/SENTINEL_CONSTITUTION.md) Principle II: Observation Integrity)

---

## What it is

The Sentinel Gate is a `PreToolUse` hook. It sorts every tool call it sees into **noetic** (reads, searches, planning: cannot change state) or **praxic** (can change state) and lets praxic calls through only when the current transaction certifies them, or, outside a transaction, when
[discipline mode](#modes-strict-discipline-off) (the default) allows a small edit within its budget. Design principle: default deny for anything that might write, explicit allow for what is known to read.

`empirica setup` registers it twice, with a 10 second timeout, for the matchers `Edit|Write` and `Bash` (`_register_all_hooks` in `empirica/cli/command_handlers/setup_claude_code.py`). A second PreToolUse hook, `ruling-shape.py`, matches `AskUserQuestion` and never blocks. Consequences worth knowing:

- Under Claude Code the gate never sees `Read`, `Grep`, `Glob`, `WebFetch` or MCP calls. The noetic tool sets below matter for harnesses that route more tools to the hook, for the phase counters, and for the closed-loop paths.
- The gate certifies **structure**, not vector values. Nearly everything it denies is "no open transaction", "loop closed", "no CHECK and no grounded claims", "rushed CHECK". A CHECK whose vectors miss the threshold is allowed with an advisory; a CHECK that did not assess `know` or `uncertainty` at all is denied (below).

---

## Decision flow

`main()` runs these steps in order; the first that answers wins.

1. **Count and annotate.** Increment the hook counters (parent sessions only), compute the autonomy and goalless nudges, and look up artifacts that mention an `Edit`/`Write` target. None of this decides anything.
2. **Release-path exemption.** Always allow: the pause/resume toggles; and a Bash call that is fully safe *and* contains a recovery or measurement verb in any pipeline segment (`preflight-submit`, `check-submit`, `postflight-submit`, the `*-log` family, `log-artifacts`, `resolve-artifacts`, `delete-artifacts`, `note`, `source-add`, `unknown-resolve`, `noetic-batch`, goal create/complete/list verbs, `doctor`, `diagnose`, `setup`, `plugin-sync`, `sentinel`, `listener on|off|status|arm`, `loop status|heartbeat|pause|resume|...`). The authoritative list is `_RECOVERY_MEASUREMENT_PREFIXES`. The rule: no gate may block the action that clears it.
3. **Investigation-proportionality budget.** For `Read`, `Grep` and `Glob` only: once `tool-router.py` has armed a budget on a hypothesis-bearing prompt, deny after the limit (default 5) until the next prompt resets it. Armings older than an hour are dropped. Under the default registration these tools never reach the hook, so this applies only where a harness routes them.
4. **Noetic firewall.** Allow a noetic tool, a `monitor` call whose whole input is `{"action": "list"}`, a safe Bash command, or a `Write`/`Edit` of a plan file (`/.claude/plans/` in the resolved path). A praxic remote command (`ssh`/`scp`/`rsync` that writes) is allowed here only if the latest PREFLIGHT or CHECK in the session has `uncertainty <= 0.25` (the ConfidenceGate for remote infra; `know` is not evaluated).
5. **Exemptions.** Allow when the caller is a subagent, when Empirica is paused, or when the Sentinel is disabled.
6. **Authorization pipeline.** Everything praxic that is left:
   - *Can the gate run at all?* If the hook's interpreter cannot import `empirica`, allow and say so (first call per session). If there is no git repo, no env root and no `.empirica/project.yaml` above the working directory, allow ("not applicable"). No resolvable session or no database: allow with a warning.
   - *Transaction file closed* (POSTFLIGHT sets `status` to `closed` and leaves the file): only noetic tools, safe Bash, transition commands and safe `empirica` statements pass; everything else is denied with the closed-loop message.
   - Optional (`EMPIRICA_SENTINEL_REQUIRE_BOOTSTRAP=true`): deny if the session has no `project_id`.
   - *No PREFLIGHT:* allow safe Bash and transition commands, deny the rest with "No open transaction". Calls are counted and nudged at 5 and 10.
   - *Project changed since PREFLIGHT:* deny, re-run PREFLIGHT.
   - *POSTFLIGHT exists after PREFLIGHT* (the same check against the database): same allow-list as the closed file; deny otherwise.
   - *Previous transaction's CHECK said `investigate` and no finding has been logged since this PREFLIGHT:* **ask** (praxic only).
   - *Auto-proceed:* PREFLIGHT `know >= K` and `uncertainty <= U` allows with no CHECK at all (thresholds below).
   - *No CHECK yet:* check-submit and noetic calls pass. Otherwise allow if PREFLIGHT declared at least one **certifying claim**, else deny.
   - *CHECK older than PREFLIGHT:* deny.
   - *Rushed:* CHECK within `EMPIRICA_MIN_NOETIC_DURATION` seconds (default 30) of PREFLIGHT with no finding and no unknown logged since PREFLIGHT: deny. `work_type=remote-ops` is exempt. One artifact clears it; waiting does not.
   - *CHECK decision `investigate`:* noetic work counts toward a cool-down; a `check-submit` before 3 noetic calls have passed since the `investigate` is denied; other praxic calls are allowed with an advisory.
   - Optional expiry (30 minutes) and compaction invalidation: deny.
   - *CHECK thresholds:* allow. A shortfall against the thresholds is surfaced as an `ADVISORY:` message, never a deny.
   - *CHECK that did not assess `know` or `uncertainty`:* deny, naming the missing vector and telling the practitioner to resubmit `check-submit`. There is nothing to be advisory about, and `check-submit` computes `investigate` for the same payload; a null, text or boolean value counts as not assessed. A real `0.0` is an assessment.

### Certifying claims

PREFLIGHT `claims` are stored in `transaction_claims`. Only `grounding: read`, or `ran` with both a non-empty `scope` and a `count`, certify. `retrieved` (our own prior artifact: testimony) and `assumed` do not. The hook cannot import `empirica.core.claims`, so it queries the table directly with the same rule; a test pins the two together. If the lookup itself fails (an old schema), the deny names the failure instead of saying "you declared nothing". An item with none of `claim`/`statement`/`text`, `grounding`, `scope`, `count`, `ref` is listed under `claims.skipped` in the PREFLIGHT output and not stored.

### Thresholds

`K` and `U` come from `_get_dynamic_thresholds`: static fallbacks `0.70` and `0.35`; the base uncertainty can be replaced by `ready_uncertainty` in `calibration.yaml` (practice over global, see [Configuration Reference](CONFIGURATION_REFERENCE.md)); a Brier-score adjustment per `ai_id` (the practitioner's own trajectory once it has enough points) can then **only tighten** them, bounded by the ceilings in `cascade_styles.yaml`. For the auto-proceed test only, `U` is scaled down when the transaction carries a `domain` or `criticality` whose checklist has checks (`max(0.10, U * (1 - coverage_min * 0.6))`). The gate always reads the **raw** vectors the AI submitted; calibration corrections are feedback, never silently applied here, and `EMPIRICA_CALIBRATION_FEEDBACK` does not change that.

---

## Tool classification

### Noetic tools

`NOETIC_TOOLS`: `Read`, `Glob`, `Grep`, `LSP`, `WebFetch`, `WebSearch`, `ToolSearch`, `Task`, `TaskOutput`, `TodoWrite`, `AskUserQuestion`, `Skill`, `KillShell`.

**Cortex MCP (`NOETIC_MCP_CORTEX`).** Membership is a decision, not a claim that every tool is read-only. It holds the pure reads (`investigate`, `search_knowledge`, `get_entity_context`, `cortex_stats`, the `list_*` and inbox/outbox polls, `get_proposal`, `get_skill`, source readers), the epistemic-workflow writes the gate admits by policy (`cortex_*_log`, `cortex_goal_create`, `cortex_log_artifacts`, ingest, the bus family, `cortex_collab`), and two soft flips on your own view (`archive_proposal`, `complete_proposal`). `cortex_propose`, `cortex_publish` and every unlisted tool stay gated; a tool nobody has classified is praxic. A bare `mcp__cortex` namespace is resolved to `mcp__cortex__<op>` from `op`/`operation`/`name`/`tool` in the input before classification.

**CRM MCP (`NOETIC_MCP_CRM_READS`).** `crm_whoami`, `crm_schema`, `crm_get`, `crm_list_*`, `crm_scope_changes`, `crm_consent_state`. Every upsert, delete, link, scope, supersede, transfer and consent-event tool is gated.

**Chrome MCP (`NOETIC_MCP_CHROME`).** Tab listing and creation, `navigate`, `read_page`, `get_page_text`, `find`, console and network reads, `screenshot`, `gif_creator`. `form_input`, `javascript_tool` and `computer` are praxic.

Every site that asks "is this tool noetic" calls `_is_noetic_tool`, so a tool added to a set is noetic everywhere, including after POSTFLIGHT.

### Safe Bash

`is_safe_bash_command` answers "can this command, as written, change state?". Everything it accepts is noetic; the rest is praxic.

- **Prefix list.** `SAFE_BASH_PREFIXES` is the allow-list of read-only programs: file inspection (`cat`, `head`, `ls`, `find`, `fd`, `stat`, `diff`, `bat`, `tokei`), hashes, text tools (`grep`, `rg`, `ast-grep`, `sed`, `awk`, `jq`, `yq`, `sort`, `cut`, `column`, `xxd`), git reads, `gh` reads, environment and process inspection, `tmux` display commands, disk and network inspection (`curl`, `dig`, `ping -c`, `wget -O-`), documentation, `test`, and static analysis (`ruff check`, `pyright`, `mypy`, `vulture`, `radon`).
- **Mutating flags on a safe program are praxic.** `find -delete|-exec|...`, `fd -x`, `sort -o`, `yq -i`, `ast-grep --rewrite|-U`, `sed -i`, an `awk` program that prints to a file or calls `system()`.
- **Chains.** `;`, `&&`, `||`, newline-separated statements and `for`/`while` loops are safe only if every segment is. `ls; pwd` is safe, `ls; rm x` is not. Control-flow keywords, `[ ... ]` tests, `VAR=value` and `exit N` are inert shapes.
- **Command substitution.** `$(...)` and backticks are validated by classifying the inner command. In a chain segment or inside double quotes a substitution with a safe inner command passes (`echo "$(date)"`); a bare unquoted `$(...)` or backtick in a single command does not (`echo $(date)` is praxic).
- **Pipes.** Every stage must be read-only. After the first stage the legacy receivers in `SAFE_PIPE_TARGETS` (`python3 -c`, `xargs echo`, `tee /dev/stderr`, `base64`) are also accepted, never as the first stage.
- **Redirections.** `2>/dev/null`, `2>&1` and `>/dev/null` are fine. `>`, `>>` and `<` outside quotes are praxic. Heredocs are allowed for safe commands, judged twice: the command as written, and the same command with its heredoc operators, bodies, here-string operators and comments removed and no `<<` left. Both must be safe, so a heredoc cannot hide the arguments after its operator or the commands after its terminator line, and a `<<` that is not a heredoc (inside `${...}`, `$[...]`, `((...))`, a comment, a quote) cannot hide the lines after it. A heredoc that feeds an executor (`bash`, `sh`, `python3`, `sqlite3`, `ssh`, `| sh`) stays gated, because the body is the program. An unterminated heredoc gates the whole command.
- **Variables that change what runs.** `env NAME=value cmd` and a bare `NAME=value` assignment are not inert when NAME selects what executes or where it writes: `PATH`, `IFS`, `BASH_ENV`, `HOME`, `PAGER`, `EDITOR`, and the families `LD_*`, `DYLD_*`, `PYTHON*`, `NODE_*`, `GIT_*`, `CARGO_*`, `RIPGREP_*`, `XDG_*` and others. This is a denylist, so a variable nobody has listed yet is the residual risk.
- **`python3 -c`.** A first-stage `python3 -c` is safe unless its text contains a write pattern (`open(`, `.write(`, `shutil.`, `os.remove(`, `subprocess.`, `os.system(`, `requests.post(`, SQL write keywords, `exec(`, `eval(`). That is a text scan, not a sandbox.
- **`sqlite3`.** Reads only: `SELECT`, `WITH`, `PRAGMA`, `EXPLAIN`, `ANALYZE` and display-only dot-commands. Quoted literals and comments are blanked before the write-keyword scan, so a word inside `'...'` is data; an unterminated literal is scanned as code. `-init` and `writefile()`, `load_extension()`, `edit()`, `fts3_tokenizer()` are refused.
- **`ssh`, `scp`, `rsync`.** Classified by the remote command and transfer direction, seeing through `timeout`, `env`, `nice` and similar wrappers: `ssh host ls` and `scp host:/x .` are safe, `ssh host "systemctl restart x"`, `scp x host:/y` and `rsync a b` are not; `rsync -n` is. Under `work_type=remote-ops` any `ssh`/`scp`/`rsync` passes, because local sensors cannot observe the remote box.
- **Platform reads (every work_type).** The macOS and docker read subcommands are in the base allowlist, so they pass in any `work_type` and inside pipes, chains and `$(...)` bodies: `launchctl list|print`, `sw_vers`, `system_profiler`, `scutil --get`, `vm_stat`, `diskutil list|info`, `pmset -g`, `plutil -p|-lint`, `defaults read`, `docker ps|images|inspect|logs|network ls|volume ls`. Their write modes stay praxic: `plutil` with `-o`, `-replace`, `-insert`, `-remove`, `-convert`, `-extract` or `-create`; `pmset` with anything but a `-g` query; every other `launchctl`, `defaults`, `docker` and `diskutil` verb.
- **Work-type expansion.** With `work_type` `infra`, `config` or `debug`, `INFRA_SAFE_PREFIXES` adds system, network and service inspection that stays scoped to those work types (`systemctl status`, `journalctl`, `docker stats`, `ss`, `ip addr`, `kubectl get`, `terraform plan`, all `tmux`). `remote-ops` gets the same list. These apply to a single command with no pipe.

Verified with the real function:

| Command | Safe? |
|---|---|
| `cd /tmp && grep foo file` | yes |
| `grep foo f \| head -5` | yes |
| `for f in a b; do cat $f; done` | yes |
| `echo "$(date)"` | yes |
| `ls; rm x` | no |
| `grep foo f > out.txt` | no |
| `echo $(date)` | no |
| `sed -i s/a/b/ f` | no |
| `find . -delete` | no |
| `git commit -m x` | no (but a transition command) |
| `sqlite3 db 'SELECT 1'` | yes |
| `sqlite3 db 'DELETE FROM t'` | no |
| `systemctl status x` | no; yes with `work_type=infra` |

`git branch -D x` also classifies as safe: the prefix `git branch` is on the list and the flag is not inspected. Treat that as a known gap, not as a policy.

### `empirica` CLI tiers

`is_safe_empirica_statement` accepts one statement (a heredoc counts as one; anything after its terminator is a second statement) whose verb is in:

- **Tier 1, read-only.** `EMPIRICA_TIER1_PREFIXES`: goal and epistemic queries, `project-bootstrap|search|switch|list`, `workspace-*`, `lesson-*` queries, `sentinel-*` queries, `calibration-report`, `compliance-report`, `doctor`, `diagnose`, `status`, `query`, `noetic-batch`, `practice-context`, `mailbox poll|show`, `mesh status|diagnose|tail`, `mesh-agreements list`, `auth status`, plus the `sentinel`, `loop`, `listener` and `instance` control verbs.
- **Tier 1b, by naming convention.** Any verb ending in `-list`, `-show`, `-search`, `-status`, `-stats`, `-report`, `-map`, `-walk`, `-diff`, `-history`, `-explain`, `-context`, `-top`, `-related`, `-get`, `-verify` or `-signatures`. `-check` is deliberately absent: `sources-check` writes review stamps.
- **Tier 2, state-changing but part of the workflow.** `EMPIRICA_TIER2_PREFIXES`: the three transaction verbs, the artifact log verbs (`finding-log`, `unknown-log`, `deadend-log`, `mistake-log`), `note`, `source-add`, the batch artifact verbs, goal lifecycle verbs, `session-create|end`, `project-init|embed`, lesson lifecycle, profile sync/prune, `mailbox reply|archive`, `release`, `setup-claude-code`, `plugin-sync`, `investigate`.
  Prefixes match WHOLE words (1.20.2): `empirica investigate` admits `investigate`, never `investigate-create-branch`.
- **Help and version.** `--help`, `-h` and `--version` as a real argument are inert for any verb. The global flags `--verbose` and `-v` before the verb are stripped before prefix matching.
- **`empirica-workspace`** is a separate binary: only an exact (group, action) table is read-only (`org|contact|engagement list|show`, `engagement materials`, `touchpoint list`, `revenue-event list`, `entity knowledge|recall`, `crm-sync preview`).

Deliberately not Tier 1: `auth token` (can refresh and rewrite stored credentials) and `auth connectors` (rewrites `~/.claude.json` with `--apply`, and argparse accepts abbreviated flags).

---

## Between transactions

After POSTFLIGHT a new cycle must start without a chicken-and-egg. These are allowed while the loop is closed: safe Bash, safe `empirica` statements, the pause/resume toggles, and `TRANSITION_COMMANDS`: `cd `, `empirica session-create`, `project-bootstrap`, `project-init`, `project-switch`, `project-list`, `preflight-submit` (and its alias `preflight`), `git add`, `git commit`.

A multi-statement transition is allowed only if every segment is a transition command or a plain producer (`echo`, `cat`, `printf`), as in `echo '{...}' | empirica preflight-submit -` or `cd /path && empirica preflight-submit - <<'EOF'`. The heredoc must close with nothing after it, and anything on the delimiter line must be inert: `2>&1` and pipes into `head`, `tail`, `wc`, `grep`, `rg`, `cut`, `tr`, `cat`, `jq`. A PREFLIGHT that shares its Bash call with anything else is refused, and the deny says so instead of repeating "run PREFLIGHT". Likewise a command substitution whose inner command is not a read is named as the cause of the refusal.

---

## Anti-gaming

- **Rushed assessment.** See the pipeline. The deny names both halves of its predicate (short gap and zero artifacts) and both remedies (log one artifact, or skip CHECK by declaring grounded claims).
- **INVESTIGATE continuity.** A fresh PREFLIGHT cannot launder an `investigate` into a proceed without logging a finding: praxic calls get an `ask`, noetic calls pass.
- **Raw vectors only.** The gate never applies calibration corrections.
- **Release-path invariant.** Recovery and measurement verbs are evaluated before every other gate, so a deny can always be cleared from inside the session.

---

## Counters and nudges

Every call that reaches the hook in a parent session (one with an `active_work_{claude_session_id}.json`) increments `tool_call_count` in the **hook counters file**, beside the transaction file and named by it (`hook_counters_{suffix}.json`). The transaction file is workflow-owned; the counters are hook-owned, so each file has one writer. POSTFLIGHT reads the counters and deletes the file. The counters are split into `noetic_tool_calls` and `praxic_tool_calls`, and also record edited files and a capped tool trace; the split feeds phase-weighted calibration ([Phase-Aware Calibration](../architecture/PHASE_AWARE_CALIBRATION.md)).

Nudges are informational. They ride `additionalContext` on allowed calls, because Claude Code discards `permissionDecisionReason` on allow.

| Nudge | Trigger |
|---|---|
| Autonomy | Tool count against `avg_turns`, the mean tool-call count of the practice's last 20 POSTFLIGHTs, across sessions since 1.19 (this session's when it has no practice; no nudge until there is history). At 1.0x "past average", at 1.5x "consider POSTFLIGHT soon", at 2.0x "strongly recommended" |
| Goalless work | 5 gated calls in this transaction with no goal in play (a goal created in it, a task created or completed since PREFLIGHT, or a finding logged against a goal); stronger at 10 |
| Work type | PREFLIGHT omitted `work_type`; once per transaction |
| File relevance | An `Edit`/`Write` target is mentioned by existing artifacts |
| Remote-ops | `ssh`/`scp`/`rsync` seen with a `work_type` other than `remote-ops`, `infra` or `config`; once per transaction |
| No transaction | 5 and 10 calls with no PREFLIGHT, counted in `pre_tx_calls{suffix}.json` |

---

## Subagents

A call is a subagent's when `active_work_{claude_session_id}.json` carries `is_subagent: true` (written by the SubagentStart hook). If that file is missing the gate falls back to absence signals: a linked git worktree, or an `active_session` whose session belongs to another `active_work` file. Subagents are allowed; the parent's CHECK already authorized the spawn. The SubagentStop hook adds their tool counts to the parent's `delegated_tool_calls`.

---

## Pause and disable

| Mechanism | How | Scope |
|---|---|---|
| Pause (off-record) | `empirica off` / `empirica on`, or `empirica sentinel pause` / `resume` (`--instance`, `--session`, `--all`, `--global`); the `/empirica` command wraps these | `~/.empirica/sentinel_paused_{instance_id}` per instance, checked first; `~/.empirica/sentinel_paused` for all instances |
| Disable (file) | Write `false` to `~/.empirica/sentinel_enabled` | Read on every call, no restart |
| Disable (env) | `EMPIRICA_SENTINEL_LOOPING=false` | Needs a restart |

The toggle verbs are recognised by `is_toggle_command` (token-exact, so `empirica onboarding` does not match) and pass the release-path exemption, so they work even with the loop closed. The file wins in both directions: the environment variable is consulted only when the file does not exist, so a file holding `true` makes `EMPIRICA_SENTINEL_LOOPING=false` inert. An unattended runner that must not be gated should use a scratch `HOME`, or run with the plugin off. Inside a project the Sentinel keeps refusing unmeasured praxic work for a run nobody opens a transaction for; that is by design.

---

## Instance isolation and project root

Per-instance files: `<project>/.empirica/active_transaction{suffix}.json`, `~/.empirica/sentinel_paused_{instance_id}`, `~/.empirica/pre_tx_calls{suffix}.json`, and the hook counters file. `suffix` is `_` plus the sanitized instance id, or empty with no instance.

Instance id, first match: `EMPIRICA_INSTANCE_ID` or `CLAUDE_INSTANCE_ID`, `TMUX_PANE`, `TERM_SESSION_ID`, `WINDOWID`, the TTY device. When no transaction file matches the current suffix (a hook that did not inherit `TMUX_PANE`, a pane number rotated across compaction), the lookup scans `active_transaction*.json` and prefers the durable `claude_session_id`, then an open transaction, then recency, so a stale closed file at the current suffix cannot mask a live one.

The project root comes from the shared project resolver: `instance_projects/{instance_id}.json`, then `active_work_{claude_session_id}.json`. There is no working-directory fallback, because Claude Code resets the cwd after compaction.

---

## Failure behaviour

- **Fail open by default.** A crash (import error, DB lock, unexpected exception) allows the call and writes `SENTINEL_CRASH` to stderr. `EMPIRICA_SENTINEL_FAIL_CLOSED=1` (also `true`, `yes`) turns a crash into a deny for hardened deployments.
- **Cannot import `empirica`.** The gate allows (a broken install must not lock a session out), says so once per Claude session in the user message and the model's context, and writes `~/.empirica/sentinel_unavailable.json` for `doctor`. The repair text follows `EMPIRICA_HARNESS`: under Claude Code, re-run `empirica setup-claude-code`; elsewhere, make the empirica CLI reachable on `PATH` (for codex, also `empirica diagnose --frontend ecodex`).
- **No project.** With no git repo, no env root and no `.empirica/project.yaml` at or above the working directory (the home directory's own `~/.empirica` does not count) the gate allows with "Sentinel not applicable". That is neither a crash nor a deny under fail-closed. A directory holding `project.yaml` but no git repo is a project whose root could not be resolved: it goes through the crash handler.

---

## Modes: strict, discipline, off

`discipline` is the default since 1.15.0: reads run freely, and small work runs without a transaction, up to a budget per
prompt, and is declared at the next PREFLIGHT. `strict` refuses every change outside a transaction, as described above; `off` allows every call outside a transaction. Inside an
open transaction the usual rules apply in every mode.

In `discipline`, a file edit may run outside a transaction when it is an Edit, Write, MultiEdit or NotebookEdit, or codex's
`apply_patch` for every file the patch names (a patch that deletes or moves a file, or names none it can read, always needs a
transaction; `apply_patch` run through the shell is a command), to a file whose
real path (symlinks followed) is inside the practice, not a hard link to another file, not inside the running empirica
package, not under `.git`, `.claude`, `.claude-plugin`, `.codex`, `.cursor`, `.empirica`, `.vscode`, `.idea`, `.husky`,
`.github`, `.gitlab`, `.circleci`, `.buildkite`, `.devcontainer` or `site-packages` (compared case-folded), and not a file
that runs code, holds secrets or instructs the agent when something else reads it: agent instructions (`CLAUDE.md`,
`CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md`, `.cursorrules` and the like, `.mcp.json`); git and hook configuration
(`.pre-commit-config.yaml`, `.gitattributes`, `.gitmodules`, `.gitignore`, `.envrc`); build, test and package files
(`pyproject.toml`, `setup.py`, `setup.cfg`, `tox.ini`, `noxfile.py`, `pytest.ini`, `conftest.py`, `package.json`, `.npmrc`,
`.pypirc`, `Makefile`, `justfile`, `Taskfile.yml`, `*.pth`, `sitecustomize.py`); CI files (`.gitlab-ci.yml`, `.travis.yml`,
`Jenkinsfile`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `.drone.yml`); container files (`Dockerfile`,
`Containerfile` and their `.<variant>` forms, `docker-compose*.yml`, `compose*.yaml`); and secrets (`.env`, `.env.*`,
`*.env`). `_PROTECTED_PARTS` and `_PROTECTED_NAMES` in `empirica/core/sentinel_discipline.py` are the full list.

A shell command is judged by the effect `decision_record.infer_shell_effects` reads from its text (since 1.17.4). A read
(including an ssh command that only reads) runs and is not counted, and so do this practice's own artifact and workflow
verbs on any line (every `*-log` verb, `note`, `log-artifacts`, `resolve-artifacts`, `update-artifacts`, the three
`*-submit` verbs, `goals-create`, `goals-add-task`, `goals-complete-task`, `goals-complete`, `unknown-resolve`,
`finding-resolve`, `lesson-create`, `source-add`, `mailbox reply` and `mailbox archive`; `DISCIPLINE_FREE_VERBS` in the
gate), unless `--merge-branch`, `--delete-branch` or `--media` makes one do more than record, and not on another host,
where any change is a remote change. A plain local change (a write to practice files, another `empirica` verb,
`git add`/`commit`/`mv`, literal words only, no `cd` or `sudo`) and a command the classifier
cannot read (an unknown program, an interpreter, a substitution it cannot parse) are counted acts. Anything clearly outward
or irreversible (a push, a publish, an install, a recursive delete, a remote command that changes something, a network
send, a write outside the practice or into a protected file) needs a transaction. The Sentinel is discipline, not
security (David, 2026-11-11 and 2026-11-17): the budget, not a list of known programs, keeps out-of-loop work small, and
the classifier aims at few false gates rather than at every way bash can hide a write.

Each counted act is written to an out-of-loop ledger for the instance. The budget counts the acts since the person's last
prompt (the prompt hook records its time; task notifications do not reset it), and once `max-act-without-gate` of them
have run for one prompt the next is refused with what was already changed and a request to PREFLIGHT. The next PREFLIGHT
reports the whole ledger, from every prompt since the last transaction, as `prior_untracked`, keeps it in the transaction
file, and only then clears it. When the call's
practice cannot be found, every write counts as outside it. Planned work gets no budget at all: when the latest prompt
asks for planned work (plan, planning, implement, implementation, spec, specification, decompose, multi-step, "break
this down", "how should I approach"; matched as whole words; Empirica's own vocabulary such as transaction, preflight,
artifact or epistemic does not count), or since that prompt the session entered plan mode, created two or more tasks (TaskCreate), wrote a TodoWrite
of two or more items, or created an empirica goal or task (`empirica goals-create` without `--status planned`, or `goals-add-task`), a change outside a transaction is refused: work on a goal is done inside a transaction with its knowledge logged.

| Setting | Values | Default |
|---|---|---|
| mode | `strict`, `discipline`, `off` | `discipline` (since 1.15.0) |
| `max-act-without-gate` | 0 to 1000 | 6 |

Each setting resolves on its own, highest first: `EMPIRICA_SENTINEL_MODE` / `EMPIRICA_MAX_ACT_WITHOUT_GATE`, the practice's
`.empirica/config.yaml`, the seat's `~/.empirica/config.yaml` (both under `sentinel:` with `mode` and
`max_act_without_gate`), then the default. `empirica sentinel mode` shows what is in force and where it came from;
`empirica sentinel mode discipline --max-act-without-gate 2` writes the practice's file (`--seat` writes the seat's), and
`empirica doctor` reports the same and warns on a value ignored as invalid. The settings are read only when a call outside
a transaction would be refused (about 9 ms then); calls inside a transaction do not read them. Source:
`empirica/core/sentinel_discipline.py`.

---

## The decision record

Every PreToolUse decision is appended as one JSON line to the practice's `.empirica/decisions.jsonl` (the seat's
`~/.empirica/decisions.jsonl` outside a practice), and the call's outcome as a second line after it. It is the labelled
record a local decision model can learn from, and the audit trail of discipline mode's decisions. Source:
`empirica/core/decision_record.py`.

**The decision line.**

| Field | Meaning |
|---|---|
| `ts`, `vocabulary`, `mode` | When; the vocabulary version (bumped when a field's meaning changes); `mode` is always `strict`: it names the transaction rules, which every mode applies inside a transaction. A decision discipline mode made outside one carries `rule: discipline-budget` |
| `harness`, `permission_mode` | The harness, and its own permission mode as its hook input carries it (null when it does not) |
| `claude_session_id`, `transaction_id`, `tx_status`, `tool_use_id`, `turn_id` | Which session, transaction, call and turn |
| `tool`, `command_class` | The tool, and for a shell call the program it runs (`unparsed` when the text does not name one) |
| `input_sha256` | A SHA-256 of the input. The input itself is never written: a command or a file can hold a secret |
| `decision`, `rule` | What the gate decided, and which stage of the gate decided it (`noetic-firewall`, `pipeline`, ...) |
| `inferred_effect_classes`, `inferred_reliable` | For a shell call, what its text says it will change (`vcs_remote` for `git push`, `delete_recursive` plus where for `rm -rf build`, nothing for an `empirica` verb that only reads), and whether the text can settle it: false for code run by an interpreter, a command substitution or a heredoc |
| `effect_classes` | Always null here: the call has not run yet |
| `sampled` | Whether this call's effects are observed (below) |
| `human_override` | Always null: no hook sees a person's answer at the harness's prompt |

**The post line** (`"event": "post"`), written by the hooks that run after the call (entity-extractor, truncation-legibility,
tool-failure), paired on `tool_use_id`: `outcome` (success, failure or interrupted), and `effect_classes` with `observed`.
For Edit and Write the classes come from where each file is (`project_write`, `outside_write`, `config_write` for harness and
shell configuration, `empirica_state` for `.empirica` and `~/.empirica`). For a shell call they are observed only when it was
sampled; otherwise `observed` is false.

**Inferred and observed are kept apart.** `inferred_effect_classes` is a prediction from the text, not a measurement and not a
label to train or judge a model on. What a sampled call changed is measured: every call whose text cannot settle it, and a
fixed one in ten of the rest (by a hash of the call id), get a snapshot before and after the call: the practice's git status
and refs, and a short list of configuration files. The post line then carries the classes seen and `observation_scope`, which
names that view (`practice_git_status`, `practice_git_refs`, `config_files`), so what it cannot see is explicit: the network,
processes, remote machines and files outside the practice. Before-snapshots are kept in `~/.empirica/decision_snapshots/`
for at most a day.

**Not tamper-proof.** The agent whose calls are recorded can edit or delete the file with its own shell. It is a record for
measurement, not evidence against the agent.

**Permission dialogs are recorded; the answers are inferred.** When Claude Code shows a permission dialog, the
`pane-waiting.py` hook writes a `permission_request` line (tool, input hash, permission mode, turn). No hook sees the
answer, so `infer_overrides` derives it from what followed: `approved` when a successful post line for the same input
came in the same turn, else `denied_or_aborted`, each marked `inferred: true`. Post lines exist only for Edit, Write,
Bash and failed calls, so an approved WebFetch or MCP call is read as `denied_or_aborted`.

**Cost and size.** One append per call, no database and no network. The file rolls over to one backup
(`decisions.jsonl.1`) at 10 MB. `EMPIRICA_DECISION_RECORD=0` turns it off.

---

## Environment variables

| Variable | Default | Effect |
|---|---|---|
| `EMPIRICA_SENTINEL_LOOPING` | `true` | `false` disables the Sentinel; ignored when `~/.empirica/sentinel_enabled` exists |
| `EMPIRICA_SENTINEL_FAIL_CLOSED` | off | `1`/`true`/`yes`: a crash denies instead of allowing |
| `EMPIRICA_SENTINEL_REQUIRE_BOOTSTRAP` | `false` | Require a session `project_id` (from `project-bootstrap`) before praxic actions |
| `EMPIRICA_SENTINEL_CHECK_EXPIRY` | `false` | `true`: a CHECK older than 30 minutes denies |
| `EMPIRICA_SENTINEL_COMPACT_INVALIDATION` | `false` | `true`: a compaction after the CHECK denies. Takes effect only together with `EMPIRICA_SENTINEL_CHECK_EXPIRY=true`: the compaction comparison needs the CHECK time, which is parsed only inside the expiry branch |
| `EMPIRICA_MIN_NOETIC_DURATION` | `30` | Seconds between PREFLIGHT and CHECK below which an artifact-free CHECK is rushed |
| `EMPIRICA_INSTANCE_ID`, `CLAUDE_INSTANCE_ID` | unset | Explicit instance id |
| `EMPIRICA_HARNESS` | `claude-code` | Selects the repair text when the hook cannot import `empirica` |
| `EMPIRICA_DECISION_RECORD` | on | `0`/`false`/`no`/`off`: stop writing the decision record |
| `EMPIRICA_SENTINEL_MODE` | `discipline` | `strict`, `discipline` or `off` (see [Modes](#modes-strict-discipline-off)); overrides the config files. A value it does not know (empirica-autonomy's `controller` or `observer`, say) resolves to `strict` |
| `EMPIRICA_MAX_ACT_WITHOUT_GATE` | `6` | Changes allowed outside a transaction in `discipline` mode before PREFLIGHT is required |

The full list is in [Environment Variables](ENVIRONMENT_VARIABLES.md).

---

## Response format

The hook prints JSON in Claude Code's PreToolUse format:

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "permissionDecision": "allow|ask|deny",
    "permissionDecisionReason": "...",
    "additionalContext": "Sentinel: <nudges>"
  },
  "suppressOutput": true
}
```

`suppressOutput` appears only on an allow with no nudge; `additionalContext` only on an allow with at least one nudge. **Ask** prompts the user and is used only for INVESTIGATE continuity. **Deny** shows the reason and, where a remedy exists, names it.

---

## Related documents

| Document | Relationship |
|---|---|
| [Sentinel Constitution](../architecture/SENTINEL_CONSTITUTION.md) | Governance principles that constrain this code |
| [Sentinel Architecture](../architecture/SENTINEL_ARCHITECTURE.md) | Higher-level architecture (orchestrator, compliance gates) |
| [Phase-Aware Calibration](../architecture/PHASE_AWARE_CALIBRATION.md) | How phase-split tool counts feed calibration |
| [Environment Variables](ENVIRONMENT_VARIABLES.md) | Full env var reference |
| [Configuration Reference](CONFIGURATION_REFERENCE.md) | File-based configuration, thresholds, `calibration.yaml` |
