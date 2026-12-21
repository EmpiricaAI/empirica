# Empirica Configuration Reference

**Status:** Technical reference, checked against the loaders in `empirica/config/`, `empirica/core/calibration_config.py` and the call sites that read each file.

For end-user guides see [Start Here](../human/end-users/01_START_HERE.md), [Installation](../human/end-users/02_INSTALLATION.md), [Troubleshooting](../human/end-users/03_TROUBLESHOOTING.md), [CLI quickstart](../human/end-users/04_QUICKSTART_CLI.md) and [First-time setup](../human/end-users/FIRST_TIME_SETUP.md).

---

## What you can set, and where

Empirica has no single configuration file. Each setting lives with the thing it configures, in one of three places:

| Place | What goes there |
|---|---|
| **Per project**, `<project>/.empirica/` | `project.yaml` (identity, subjects, per-practice policy), `project.local.yaml` (a team practice's per-person keys, untracked), `config.yaml` (store location, database, sync), `calibration.yaml` (thresholds and weights for this practice), `domains.yaml` (completion checklists), `compliance.yaml` (tuning for `empirica compliance-report`) |
| **Per user**, `~/.empirica/` | `credentials.yaml`, `config.yaml` (embeddings), `calibration.yaml` (global thresholds), `domains/*.yaml`, `notify.yaml`, `workflow-protocol.yaml`, and small flag files (`sentinel_enabled`, `statusline_mode`, `sentinel_paused*`, `trusted_hosts`) |
| **Inside the package**, `empirica/config/` | Shipped defaults: `mco/*.yaml`, `investigation_profiles.yaml`, `domains/*.yaml`, `ai_registry.json`. These are not a user override surface; the layers above override them where an override exists |

Environment variables sit on top of all of it. [Environment Variables](ENVIRONMENT_VARIABLES.md) is the complete list; this page names the ones that decide where configuration comes from.

**`empirica config` is a viewer for the shipped MCO files, not a settings store.** `empirica config` prints them (`--section` picks one of `model_profiles`, `personas`, `epistemic_conduct`, `ask_before_investigate`, `protocols`), `empirica config KEY` reads a dotted key, `--init` lists the MCO files and where they live, `--validate` checks them for missing files and incomplete profiles, and `empirica config KEY VALUE` changes nothing: it prints which YAML file you would edit. Nothing it reports comes from `project.yaml`, `config.yaml` or the credentials file.

---

## Finding the store

Which `.empirica` directory and which `sessions.db` a command uses is decided by `empirica/config/path_resolver.py`.

**Empirica root** (`get_empirica_root`), first match wins:

1. `EMPIRICA_WORKSPACE_ROOT`: `<value>/.empirica` (Docker and multi-AI setups)
2. `EMPIRICA_DATA_DIR`: the directory itself
3. the `root` key of `<git root>/.empirica/config.yaml`
4. `<git root>/.empirica`

With none of these (not in a git repo, nothing set) it raises; there is no working-directory fallback, because Claude Code can reset the cwd. The two environment paths are rejected if they point into a system directory (`/etc`, `/usr`, `/bin`, `/root`, `/proc`, and similar).

**Session database** (`get_session_db_path`), first match wins:

1. `EMPIRICA_SESSION_DB`: this file, bypassing instance resolution (tests, CI, Docker)
2. the project of the current instance, resolved from the open transaction, `active_work`, TTY and `instance_projects`. The working directory overrides it when it holds its own `.empirica/project.yaml` and the instance's project has no open transaction of this caller's; `EMPIRICA_CWD_RELIABLE=true` extends that to preferring the git root
3. the workspace registry (`~/.empirica/workspace/workspace.db`), keyed by the git root
4. `<empirica root>/sessions/sessions.db`

If none yields a database the error lists what was tried. Other resolution inputs: `EMPIRICA_PROJECT_PATH` is read by the statusline; `EMPIRICA_INSTANCE_ID` / `CLAUDE_INSTANCE_ID` set the instance id (see [Session Resolver API](SESSION_RESOLVER_API.md)).

```bash
python3 -c "from empirica.config.path_resolver import debug_paths; print(debug_paths())"
```

prints the git root, empirica root, session database, the two override variables and whether a `config.yaml` was loaded.

---

## `project.yaml`: the practice's identity and policy

**File:** `<project>/.empirica/project.yaml`. Created by `empirica project-init`, changed by `empirica project-update`, which merges its changes over the existing file so keys it does not model are kept.

```bash
empirica project-init --non-interactive --type research --domain research
empirica project-update --type research --domain research --add-tag bio/genomics
empirica project-update --add-contact alice --roles reviewer evaluator
empirica project-update --add-edge project/other --relation extends
empirica project-update --migrate        # upgrade a v1.0 file to v2.0
```

### Fields the loader models

`load_project_config` (`project_config_loader.py`) reads these. Every field has a safe default, so a v1.0 file works unchanged. `project_id` is taken from `sessions.db` when it has one; the file's value is only the fallback for a fresh project.

| Field | Values | Default | Notes |
|---|---|---|---|
| `version` | `'1.0'`, `'2.0'` | `'1.0'` when absent | `project-init` writes `'2.0'` |
| `name`, `description` | text | `Unknown Project`, empty | |
| `ai_id` | string | project directory name | The practice's canonical identifier. Sessions, calibration and mesh addressing follow it. Prefix kept: `empirica-cortex` stays `empirica-cortex` |
| `type` | One of the 16 project types listed in [TAXONOMY.md section 4.6](TAXONOMY.md) (`web-app`, `service`, `cli`, `library`, ..., `research`, `operations`, `engagement`) | unclassified | A missing type is unclassified, not a default. A value the code does not recognise is kept as written, with a warning; `project-init` and `project-update` refuse it as input |
| `domain` | The name of a domain file: `default`, `research`, `operations`, `consulting`, `marketing`, `docs`, `cybersec`, `remote-ops`, or one of your own | empty | A transaction that declares no domain starts from it. Free text is refused; text that describes the project goes in `tags`. An older free-text value is moved to `tags` by the next `project-update` |
| `classification` | `open`, `internal`, `restricted` | `internal` | Invalid becomes the default |
| `status` | `active`, `dormant`, `archived` | `active` | |
| `evidence_profile` | `code`, `prose`, `web`, `hybrid`, `auto` | `auto` | Which evidence collectors grade the transaction. `project-init` and `project-update` restrict the choices; the loader does not |
| `languages`, `tags` | lists | `[]` | |
| `created_at`, `created_by`, `repository` | text | none | Provenance |
| `contacts` | `[{id, roles}]` | `[]` | References to people; profiles live in the workspace CRM |
| `engagements` | `[{id, ...}]` | `[]` | References; lifecycle lives in the CRM |
| `edges` | `[{entity, relation}]` | `[]` | Typed links to other entities. `relation` is free text (`related` by default; `parent_of`, `owned_by`, `extends` appear in use) |
| `subjects` | `{name: {paths: [...], description}}` | `{}` | Maps directories to logical subjects |
| `default_subject` | subject name | none | |
| `auto_detect` | `{enabled, method}` | `{enabled: true, method: path_match}` | When enabled, the working directory is matched against subject `paths` to scope `project-bootstrap`. Paths are resolved against the current directory |
| `beads` | `{default_enabled}` | `{}` (off) | Default for the BEADS integration |
| `domain_config` | mapping | `{}` | Domain extension point |

### Test evidence (any language)

For the `code` and `hybrid` profiles POSTFLIGHT grades a **test pass rate** from a report made *inside the transaction*. With `auto`, a change set counts as code when it touches `.py .go .rs .java .kt .kts .scala .swift .c .h .cc .cpp .hpp .cs .rb .php`, or `.js/.ts` family files without any web component file (`.tsx .jsx .astro .vue .svelte .html .mdx`, which make it `web`, or `hybrid` beside real code). Set `evidence_profile` to override.

The collector reads, in order, the first usable of:

1. One report file per runner: `.empirica/test_report.json` (the neutral name) and `.empirica/test_report.<runner>.json`, e.g. `test_report.cargo.json`. The contract: `{"runner": "go", "summary": {"passed": 8, "failed": 2}, "created": <epoch seconds>, "scope": "owned crates: plugin"}`. `total` defaults to `passed + failed` and is raised to it if declared lower (a rate cannot exceed 1); a skipped test belongs in neither count. `summary` may also carry `ignored` and `filtered_out` (cargo prints both): they never move the pass rate, but when either is present the evidence carries `suite` (passed + failed + the two) and the POSTFLIGHT signal reads "Tests passing (104 of 112, ...)", so a run over part of the suite says so. `scope` is optional and says what the run covered; a rerun overwrites its own file, so without it a one-test rerun reads as the suite. Every fresh report is read: counts are summed, the newest report wins when two name the same runner, and a stale or malformed file is skipped alone. With two or more runners the evidence carries `runner` as `cargo+pytest`, a per-runner breakdown under `runners`, and a joined scope; if any runner's scope is `partial:` the whole is partial, so a `tests_pass` criterion skips. The POSTFLIGHT signal names the scope ("Tests passing (62, scope: owned crates: plugin)"). The pytest plugin writes `.empirica/test_report.pytest.json` (`full run` or `partial: <selection>`), so it no longer overwrites another runner's file. Any runner or wrapper script can write its own.
2. Legacy pytest names (read only when no per-runner report exists): `.empirica/pytest_report.json`, `pytest_report.json`, `.pytest_report.json`.
3. JUnit XML, summed over the files found at `junit.xml`, `test-results/**/*.xml`, `target/surefire-reports/TEST-*.xml`, `target/failsafe-reports/TEST-*.xml`, `build/test-results/**/*.xml` and `target/nextest/**/junit.xml` (at most 200 files; a JUnit file records only its last run's filter, so the signal says "scope unknown"). Maven and Gradle write these without configuration; for Go use `gotestsum --junitfile junit.xml`, for Jest `jest-junit`.

**Python needs nothing:** the `empirica` package registers a pytest plugin that writes (1) when a session finishes, and only when the pytest rootdir holds `.empirica/`. On an editable install the entry point appears after `pip install -e . --no-deps`.

**Code quality (any language).** ruff, radon and pyright run on Python files only. For every other language the **practice defines what quality means** and its own tooling writes `.empirica/code_quality.json`; core reads it and runs nothing:

```json
{"runner": "broccoli.sh", "created": 1793030000, "scope": "owned crates: plugin, translator",
 "metrics": {"rustfmt_ok": true, "clippy_warnings": 0}}
```

A metric is a boolean (a check that passed or failed) or a non-negative count (0 is clean); anything else is dropped, at most 50 are read, names are 1-64 characters. Core does not interpret the names: each becomes evidence under `code_quality` with the runner and scope, supporting `clarity` and `coherence` (the lint analogue), and the POSTFLIGHT signal reads "Code quality clean (broccoli.sh: clippy_warnings 0, rustfmt_ok true)" or "Code quality findings (broccoli.sh, scope: ...): clippy_warnings 3". It is read for any transaction graded under the `code` or `hybrid` profile in a praxic or combined phase (not only ones touching `.py`), under the same freshness rule as the test report. Unset means those vectors stay ungraded. Scope it to the code the practice owns: in a fork a repo-wide metric grades upstream's debt, not the transaction. `source_notes` says `no_code_quality_report` or `stale_code_quality_report` when nothing usable was found.

A report older than the transaction (the CHECK time for praxic work, else PREFLIGHT) is ignored. When nothing usable is found the test source is reported empty and `source_notes` in the POSTFLIGHT response says why: `no_test_report`, `stale_test_report`, or `empty_test_report` (a report that ran zero tests). The built-in code-quality tools (ruff, radon, pyright) run on Python files only; for other languages that source stays empty **unless the practice declares `.empirica/code_quality.json`** (below).

**Completeness.** A report that says it covers only part of the work does not count as the work. A `scope` beginning `partial:` (the pytest plugin writes one for `-k`, `-m`, `--deselect`, `--lf` or a named path; the JUnit reader writes `partial: first 200 of more than 200 junit files` when it truncated) makes a `tests_pass` goal criterion **skip** with the did-not-apply reason instead of passing; the pass rate and the POSTFLIGHT signal still carry it, labelled. A declared scope that does not start with `partial:` (for example `owned crates: plugin`) is the practice saying what "the tests" means for it, and counts. The pytest plugin writes nothing for a session that executed no test (`--collect-only`, a selection that matched nothing), so it never replaces a good report with an empty one. A report's `created` more than five minutes ahead of the reading clock (milliseconds from `Date.now()`, a wrong clock) is not believed and the file's modification time is used; counts must be non-negative integers.

**Which transactions read it.** Test and code-quality evidence is collected for the `code` and `hybrid` profiles. A transaction graded `web` (component files such as `.tsx`, `.astro`) or `prose` never reads them; set `evidence_profile: hybrid` in `project.yaml` to include them.

### Keys other code reads

The loader ignores these; the modules named read them from the same file.

| Key | Read by | What it does |
|---|---|---|
| `hygiene_policy` | `config/hygiene_policy.py` | How aggressively this practice's artifact sweeps clean. Fields and defaults: `source_staleness_days: 30`, `unknown_triage_days: 14`, `goal_auto_close: evidence_only` (or `surface_only`), `auto_delete: test_noise_only` (or `off`), `dedup: exact_only` (or `fuzzy`). An invalid value falls back to its default, never raises |
| `artifact_graph` | CHECK gate | `strictness` (default 0.75), `connectivity_floor` (0.34), `patience` (0.80), each clamped to 0-1. Environment overrides: `EMPIRICA_ARTIFACT_GRAPH_STRICTNESS`, `EMPIRICA_ARTIFACT_GRAPH_FLOOR`, `EMPIRICA_ARTIFACT_GRAPH_PATIENCE`. Strictness below 0.05 is silent, below 0.40 reports, below 0.70 warns, at 0.70 and above enforces (CHECK flips `proceed` to `investigate` below the connectivity floor) |
| `calibration_weights` | POSTFLIGHT | Per-phase, per-vector weights (`noetic`, `praxic`, each `vector: weight`), seeded by `project-init` from the project type and backfilled by `project-bootstrap` for older projects |
| `calibration_exclusions` | grounded calibration | Known-bad measurement windows; see [Calibration](#calibration) |
| `org_id`, `tenant_slug`, `mesh_id_prefix`, `canonical_seat` | `setup`, mesh tooling | Tenant and mesh identity written during setup. In a team practice (`seats: per-clone`) the last three come only from `project.local.yaml`, and `org_id` is set by the owner and committed: setup never writes it there |
| `seats` | every `project.yaml` reader | `per-clone` marks a team practice: each member owns their own copy. See [Team practices](#team-practices-seats-owners-and-projectlocalyaml) |
| `owners` | every `project.yaml` reader, `project-register` | In a team practice, each member's own copy: `{<tenant_slug>: <project_id>}`. Written by `project-register` as a one-line edit; commit it |
| `statusline` | the statusline | `counts: practice` (default) counts open goals, unknowns and assumptions for the whole practice; `counts: practitioner` counts only those logged in this practitioner's sessions (this Claude conversation). Any other value counts the practice |
| `sources` | POSTFLIGHT | `citations: held` makes POSTFLIGHT refuse while a finding, unknown, assumption, decision, dead end or mistake tagged `--epistemic-source search` or `mixed`, logged in the transaction, links no source; link one (`--cite`, `--source`, or a `sourced_from` edge via `log-artifacts`) or exempt it with a reason under `source_exemptions`. Absent or any other value: the log command only prompts (the default). `web_candidates: N` (1 to 50, default 3): how many fetched web pages POSTFLIGHT lists as likely sources |
| `subagents` | SubagentStop, POSTFLIGHT | `capture: off \| listed \| held` (default `listed`). Subagent threads run in parallel, so the practitioner who started them manages the graph: the SubagentStop hook registers each transcript as a local source of type `subagent_transcript` instead of writing findings. `listed`: POSTFLIGHT lists the transcripts of the transaction nobody has triaged yet. `held`: POSTFLIGHT refuses until each is triaged (log what you verified, then `source-update --source-id <id> --review valid`) or listed under `source_exemptions` with a reason. `off`: nothing is registered |
| `publish_channels`, `substrate`, `cockpit` | release checks, cockpit, listeners | Practice-specific |

### Team practices: `seats`, `owners` and `project.local.yaml`

A practice repo whose tracked `project.yaml` has `seats: per-clone` is shared by several people, and each of them owns
their own copy. The tracked file then carries:

```yaml
seats: per-clone
project_id: 3f6c...        # the practice's original id (the owner's copy)
org_id: <team org id>      # set by the owner and committed, never inferred
owners:
  alice: 3f6c...
  bob: 9b21...
```

Each clone also has an untracked `.empirica/project.local.yaml` (setup adds it to `.gitignore`):

| Key | Written by | What it holds |
|---|---|---|
| `tenant_slug`, `mesh_id_prefix`, `canonical_seat` | `setup-claude-code`, session start | This person's seat. In a team practice these keys are read only from here, never from the tracked file |
| `own_copy_id` | `project-register` | The copy this clone registered. Kept here so a lost or unmerged `owners` entry cannot lose it |

A git worktree reads the main clone's `project.local.yaml`; if the worktree has an older file of its own, both are read and
the main clone's `own_copy_id` wins. Setup and provisioning write a worktree's keys into the main clone's file.

**Which `project_id` a clone reads.** Its own `owners` entry, otherwise its `own_copy_id` (unless another member's entry
names that id), otherwise nothing. Values in `owners` that are not strings are ignored. A team practice with no `owners`
map and no `own_copy_id` reads its top-level `project_id`, as before. A clone that reads nothing has no copy yet:
`empirica project-register` registers one. A team practice whose `project.yaml` does not parse (merge conflict markers, for
example) reads as nothing until it is fixed. The setup steps are in
[MESH_SETUP.md](../human/end-users/MESH_SETUP.md#team-practices-several-people-one-practice-repo).

---

## `config.yaml`: store, database, sync

**File:** `<project>/.empirica/config.yaml`, created by `project-init` (and by `create_default_config` in a git repo). Its presence is also what `project-init` treats as "already initialised".

```yaml
version: '2.0'
root: /path/to/project/.empirica      # read: step 3 of the root resolution above
paths: {sessions: sessions/sessions.db, identity: identity/, messages: messages/, metrics: metrics/, personas: personas/}
settings: {auto_checkpoint: true, git_integration: true, log_level: info}
env_overrides: [EMPIRICA_DATA_DIR, EMPIRICA_SESSION_DB]
```

Only `root` of those is read back (`paths`, `settings` and `env_overrides` are written as a record and have no reader). Sections that do have readers:

- **`database`** (`database_config.get_database_config`). SQLite is the default and the only supported store: PostgreSQL is not maintained and is refused at start (2026-12-03): its schema is behind SQLite's migrations. The settings it reads, in priority order: `DATABASE_URL` (a `postgresql...` URL), then `EMPIRICA_DB_TYPE=postgresql` with `EMPIRICA_DB_HOST`, `EMPIRICA_DB_PORT` (5432), `EMPIRICA_DB_NAME` (`empirica`), `EMPIRICA_DB_USER` (`empirica`), `EMPIRICA_DB_PASSWORD`, then a `database:` block here with `type: sqlite|postgresql`, `sqlite.path`, `postgresql.{host,port,database,user,password}`; a value written `${VAR}` is replaced from the environment.
- **`sync`** is read and written by the sync commands.
- **`integrations.beads`** configures the BEADS integration.

---

## Thresholds and what "ready" means

Four independent layers decide how much the CHECK gate and the Sentinel ask for. [Sentinel Gate Reference](SENTINEL_GATE_REFERENCE.md) has the decision flow; this is where the numbers come from.

### 1. Cascade profiles (`empirica/config/mco/cascade_styles.yaml`)

Loaded by `ThresholdLoader`. Six profiles: `default`, `exploratory`, `rigorous`, `rapid`, `expert`, `novice`. Each carries `cascade.ready_know_threshold` and `cascade.ready_uncertainty_threshold` (default profile: 0.70 and 0.35), and a `calibration` block with the Brier adjustment bounds (default profile: ceilings 0.90 know and 0.15 uncertainty, `max_inflation` 0.05, `min_transactions` 5, `lookback` 20).

PREFLIGHT picks the profile from `work_context` and `work_type` (`ThresholdLoader.select_profile_for_work`):

| `work_context` | Profile |
|---|---|
| `greenfield`, `investigation` | `exploratory` |
| `iteration`, `refactor`, anything else | `default` |

When the context left `default`, `work_type` can override: `research` and `design` give `exploratory`; `audit` and `release` give `rigorous`. An `investigation` context keeps `exploratory` even for an audit.

### 2. `calibration.yaml`: the settable surface

A sparse override file, one per scope: `~/.empirica/calibration.yaml` (global) and `<project>/.empirica/calibration.yaml` (practice). Resolution is base defaults, then persona preset, then global, then practice; the practice wins. A client of the daemon reads and writes it; there is no CLI verb. Keys:

```yaml
preset: <persona template name>     # optional
stance: <calibration stance name>   # optional
weights:       # foundation, comprehension, execution, engagement (normalised to sum 1)
  execution: 0.30
thresholds:    # each 0-1
  ready_uncertainty: 0.30           # the CHECK gate: proceed when uncertainty <= this (default 0.35)
```

The other threshold keys are `engagement_gate` (0.60), `uncertainty_trigger` (0.40), `confidence_to_proceed` (0.75) and `signal_quality_min` (0.60). Only `ready_uncertainty` and `engagement_gate` are gates; a file that is missing or malformed leaves every default untouched. A value set during an open transaction is queued in `calibration.pending.yaml` and promoted at the next PREFLIGHT, never mid-work. The Brier adjustment still applies on top of the base, and can only tighten.

### 3. Brier adjustment

`compute_dynamic_thresholds` raises the thresholds when the practice's grounded calibration is poor, per `ai_id` and, once there are enough points, per practitioner. It never lowers them below the base and never above the ceilings from the cascade profile.

### 4. Domain checklists (`DomainRegistry`)

A checklist says which deterministic checks must pass for "done" at a `(work_type, domain, criticality)` key, and its `coverage_min` also scales the PREFLIGHT auto-proceed uncertainty threshold. Sources, later wins: shipped `empirica/config/domains/*.yaml` (`default`, `consulting`, `cybersec`, `docs`, `marketing`, `operations`, `remote-ops`, `research`), then `~/.empirica/domains/*.yaml`, then the project's `.empirica/domains.yaml`.

```yaml
# user file: one domain per file
domain: my-domain
description: "..."
applies_to_work_types: []        # empty = all
criticalities:                   # low | medium | high | critical
  medium:
    required_checks: [tests, lint]
    optional_checks: []
    thresholds: {coverage_min: 0.3, check_pass_ratio: 1.0}
    max_iterations: 5
    hints_to_ai: []
```

The project file wraps domains as `{version: "1", domains: {name: {...}}}`. Lookup falls to the next lower criticality, then to the `default` domain, then to an empty checklist. `empirica domain-validate` checks the YAML files.

---

## Calibration

How a transaction's self-assessment is scored against evidence. Four layers, applied in this order:

1. **Evidence relevance** (`core/post_test/mapper.py`, `WORK_TYPE_RELEVANCE`, in code): scales how much each evidence source counts for the transaction's `work_type`. `research` gives git, code quality, test and codebase-model evidence weight 0 and artifact counts 1.5; `infra` cuts code quality and test evidence to 0.3.
2. **Per-vector, per-phase weights**: `calibration_weights` in `project.yaml`, above.
3. **Category weights** (`mco/confidence_weights.yaml`): how much foundation, comprehension, execution and meta vectors matter. Resolution is `work_type_category_weights` (`code`, `research`, `debug`, `docs`, `comms`, `design`, `infra`, `audit`, `data`, `config`, `release`), then `domain_category_weights` (`software`, `consulting`, `research`, `operations`, `default`), then built-in defaults. Code weights execution at 0.40; research weights comprehension at 0.35 and meta at 0.25.
4. **The score**: gaps grouped by category and weighted. Lower is better. `uncertainty` is excluded (it is derived from the same gaps).

`confidence_weights.yaml` also holds tier-confidence weights (`foundation_confidence_weights` and its siblings) used by the dashboard exporter, not by scoring.

### `calibration_exclusions`: known-bad measurement windows

A list in `project.yaml` (a file local to the checkout, not committed) for a period in which a sensor was wrong and has since been fixed.

```yaml
calibration_exclusions:
  - vectors: [do, state, change]     # required, each one of the tracked vectors
    source: git                      # optional grounding source
    from: '2026-08-01'               # optional, inclusive, YYYY-MM-DD UTC
    until: '2026-09-21'              # optional, exclusive
    reason: "git evidence was graded over a window wider than the transaction"
```

An entry needs a `source` or a window. One that has neither, or that cannot be read (an unknown vector name, an empty `source`, a mapping where a list belongs), is dropped with a warning and never read as "exclude everything". Excluded observations are left out when the grounded belief is replayed over `grounded_verifications`; rows are never rewritten. The injected bias block, `grounded_bias_corrections` and `calibration-report` use the replayed value and say what they left out (`excluded` in `.breadcrumbs.yaml`, `exclusions_applied` in the report JSON). A vector with an open calibration dispute is not replayed, because disputes are not recorded per observation.

---

## `compliance.yaml`: tuning the compliance report

**File:** `<project>/.empirica/compliance.yaml`, all keys optional; absent or malformed means built-in defaults.

```yaml
skip_checks: [tech_docs]            # check ids to drop from the report
extra_checks:                       # project-specific checks, run after the built-in suite
  - id: my_docs_coverage
    runner: scripts/check.py        # script path, absolute path or shell command; called with --output json
    description: "..."              # optional
    timeout_seconds: 60             # default 60
    regulatory: {eu_ai_act: {article: "Art. 11", requirement: "..."}}   # optional framework mapping
repo_hygiene:
  license_required: true            # each defaults to true; false skips the sub-check
  changelog_required: true
  release_scripts_required: true
tech_docs:
  tool: docs-assess                 # or docpistemic, rust-docs-assess
```

A runner must print a JSON object with at least `passed` (bool) and `status` (`pass` or `fail`); other fields pass through into the report. A skipped hygiene sub-check counts as neither pass nor fail.

---

## Credentials

**File:** `credentials.yaml` (or `.json`). Found by `CredentialsLoader`, first match:

1. the path in `EMPIRICA_CREDENTIALS_PATH`
2. `.empirica/credentials.yaml|json` two directories above the `empirica` package (the checkout, when running from source)
3. `~/.empirica/credentials.yaml|json`

`${VAR}` in a value is replaced from the environment; an unset variable is left as written, with a warning. With no file, a few legacy dotfiles (`.qwen_api`, `.minimax_key`, `.gemini_api`, `.open_router_api`, ...) are read. The file is rewritten atomically with mode 0600 because it holds refresh tokens.

| Block | Holds | Precedence |
|---|---|---|
| `cortex` | `url`, and `oauth` (`access_token`, `refresh_token`, `expires_at`, `token_endpoint`, `client_id`, `refresh_owner`) written by `empirica auth login`; sign-ins to other orgs under `orgs:` | **The file wins**, per field. `CORTEX_REMOTE_URL` (or `CORTEX_URL`) only sets the url when the file has none, and a disagreeing environment value is ignored with a warning. Since 1.17.19 a `cortex.api_key` in the file or a `CORTEX_API_KEY` variable is ignored: `empirica doctor` warns about a leftover key and says to remove it, and any write of this block drops it. Sign in with `empirica auth login` |
| `ntfy` | `url`, `topic`, `user`, `password`, `token` | **Environment wins**: `ORCHESTRATION_NTFY_URL`, `_TOPIC`, `_USER`, `_PASS`, `_TOKEN`, then this block, then `backends.ntfy` in `~/.empirica/notify.yaml`, then the built-in server and topic |
| `providers` | per-provider `api_key`, `base_url`, `default_model`, `available_models`, `auth_method` | |

`empirica auth status` shows credential state without printing a token (`--org-profile` also reads the org profile Cortex serves). `empirica auth token` prints a valid access token, refreshing it if needed; with several teams signed in and no `--org`, it names on stderr the team it chose and the others (stdout is unchanged).

---

## Embeddings and Qdrant

Semantic search is on when `qdrant-client` is installed, unless `EMPIRICA_ENABLE_EMBEDDINGS=false`.

**Qdrant URL**, first match: an explicit per-request URL; the installed per-project resolver hook; `EMPIRICA_QDRANT_URL`; a probe of `http://localhost:6333`; then the local server's store (`~/.empirica/vectors`, or `EMPIRICA_LOCAL_VECTORS`), when `empirica serve` is running. A local Qdrant on the default port needs no configuration. With none of these, retrieval is skipped.

**Embedding provider** (`core/qdrant/embeddings.py`): environment overrides the file. `EMPIRICA_EMBEDDINGS_PROVIDER` is `openai`, `ollama`, `jina`, `voyage`, `local` or `auto` (default; Ollama when it has an embedding model, else the local server's model when the vectors also go to the local server's store, else a local hash, which is not semantic). The local server's model is not used when a Qdrant is configured (`EMPIRICA_QDRANT_URL`, a server on 6333, or per-organisation routing), because its vectors have other dimensions. When the chosen model fails (a timeout, a refused connection, an error reply), the embed gives no vector rather than a hash: the write is skipped and the search returns nothing. `EMPIRICA_EMBED_TIMEOUT` (default 20 s) bounds one embed and `EMPIRICA_EMBED_BATCH_TIMEOUT` (default 45 s) one batch, and `EMPIRICA_EMBED_BACKOFF` (default 30 s) is how long a process waits before asking a model that timed out or was unreachable again. The local server keeps its model under `~/.empirica/models` (`EMPIRICA_LOCAL_MODELS`). `EMPIRICA_EMBEDDINGS_MODEL` names the model (defaults per provider, for example `text-embedding-3-small`, `qwen3-embedding:0.6b`, `jina-embeddings-v3`, `voyage-3-lite`). `EMPIRICA_OLLAMA_URL` defaults to `http://localhost:11434`. API keys: `OPENAI_API_KEY`, `JINA_API_KEY`, `VOYAGE_API_KEY`. The file form is an `embeddings:` section in `~/.empirica/config.yaml` with `provider`, `model`, `ollama_url`, `jina_api_key`, `voyage_api_key`; the legacy fallback is `~/.empirica/embeddings.conf` (`key=value` lines).

---

## Hooks and the plugin

| Setting | Where |
|---|---|
| Sentinel on/off, pause | `~/.empirica/sentinel_enabled`, `~/.empirica/sentinel_paused*`, `EMPIRICA_SENTINEL_*`; see the [Sentinel Gate Reference](SENTINEL_GATE_REFERENCE.md) |
| Statusline mode | `~/.empirica/statusline_mode`, `EMPIRICA_STATUS_MODE`; see the [Statusline Reference](STATUSLINE_REFERENCE.md) |
| Stop-hook turn limits | `transaction-enforcer.py` warns after 12 turns with an open transaction and blocks stopping after 20. Override in `.empirica-project/PROJECT_CONFIG.yaml` (or `PROJECT_CONFIG.yaml`) in the working directory with `transaction: {soft_reminder_turns: N, max_transaction_turns: N}`, or with `EMPIRICA_TX_SOFT_TURNS` and `EMPIRICA_TX_HARD_TURNS`, which win |
| Workflow protocol | `workflow-protocol.yaml`, searched in the project then `~/.empirica/`; created by `/ewm-interview`, loaded at session start |
| Trusted hosts | `~/.empirica/trusted_hosts`: a remote, container or CI host listed there is annotated trusted in Sentinel messages |
| Hook vintage | `lib/hook_vintage.py` (`HOOK_VINTAGE`) is the core version the hooks were released with, swept with `empirica/__init__.py` at every release. SessionStart warns, in the banner and the injected context, when the installed core is older, since a hook may call code added since (the session-end hook imports `restore_if_swapped`, absent before 1.14.15). A harness that vendors the hooks without that module loses the warning, not the session. Nothing to configure |

---

## Other environment variables

Variables that change behaviour without a file equivalent. The full list is [Environment Variables](ENVIRONMENT_VARIABLES.md).

| Variable | Effect |
|---|---|
| `EMPIRICA_CALIBRATION_FEEDBACK` | `false` removes calibration feedback from PREFLIGHT and CHECK output (default `true`). It does not affect POSTFLIGHT grounding or Sentinel gating, which always use raw vectors |
| `EMPIRICA_AUTOPILOT_MODE` | `true` makes the CHECK decision binding: a submitted decision that differs from the computed one is replaced by it (default `false`) |
| `EMPIRICA_ENFORCE_CASCADE_PHASES` | `true` enforces transaction phase ordering in signed git operations |
| `EMPIRICA_CORTEX_URL` | Cortex server that receives calibration feedback at POSTFLIGHT when the grounded calibration score is below 0.3 (default `http://localhost:8420`) |
| `EMPIRICA_HARNESS` | Which harness `empirica setup` configures and the hooks target (default `claude-code`) |
| `EMPIRICA_AI_ID` | Overrides the practice id the statusline renders |

---

## For developers: the loaders

| Module | Loads | Read by |
|---|---|---|
| `path_resolver.py` | root and database resolution, `config.yaml` `root` | everything |
| `project_config_loader.py` | `project.yaml` into `ProjectConfig` | bootstrap, session create, goals, `project-update`, hooks |
| `threshold_loader.py` | `mco/cascade_styles.yaml` (singleton; profile switching, overrides) | PREFLIGHT, CHECK, dynamic thresholds, Sentinel hooks |
| `mco_loader.py` | `model_profiles`, `personas`, `epistemic_conduct`, `ask_before_investigate`, `protocols`, `confidence_weights` (lazy) | bootstrap, monitor, `empirica config` |
| `profile_loader.py` | `investigation_profiles.yaml` | checkpoint commands |
| `domain_registry.py` | domain checklists | Sentinel hook, compliance loop, `domain-*` commands |
| `credentials_loader.py` | credentials, Cortex and ntfy resolution, OAuth | auth, serve, hooks |
| `database_config.py` | database backend | `SessionDatabase` |
| `hygiene_policy.py` | `hygiene_policy` | sources check |
| `compliance_report_commands.py` (command handler) | `compliance.yaml` | `compliance-report` |
| `core/calibration_config.py` | `calibration.yaml` layers | CHECK, PREFLIGHT, Sentinel, the daemon API |

```python
from pathlib import Path
from empirica.config.project_config_loader import load_project_config
from empirica.config.threshold_loader import ThresholdLoader

config = load_project_config(Path("."))          # None when there is no project.yaml
core_paths = config.get_subject_info("core")["paths"]

loader = ThresholdLoader.get_instance()
uncertainty_high = loader.get("uncertainty.high", 0.70)
```

---

## Troubleshooting

- **Which store is this command using?** Run `debug_paths()` above. If the error says it cannot determine `sessions.db`, its message lists each source it tried; set `EMPIRICA_SESSION_DB` or run from inside the practice directory.
- **A setting seems ignored.** Check the table at the top: `config.yaml` `paths` and `settings` are not read, `empirica config KEY VALUE` writes nothing, and the Sentinel's `EMPIRICA_SENTINEL_LOOPING` is overridden by `~/.empirica/sentinel_enabled`.
- **Cortex calls are not authenticated.** Cortex keys are no longer used (since 1.17.19), so a `CORTEX_API_KEY` variable or a `cortex.api_key` in `credentials.yaml` has no effect. Run `empirica auth login` and check `empirica auth status`; remove the leftover key when `empirica doctor` warns about it.
- **Validate the shipped MCO files.** `empirica config --validate`.

---

## See also

- [Environment Variables](ENVIRONMENT_VARIABLES.md)
- [Sentinel Gate Reference](SENTINEL_GATE_REFERENCE.md)
- [Statusline Reference](STATUSLINE_REFERENCE.md)
- [CLI Commands Reference](../human/developers/CLI_COMMANDS_UNIFIED.md)
