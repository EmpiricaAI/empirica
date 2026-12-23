# Skills — what ships, when each fires, which are load-bearing

Empirica ships **30 skills** with the Claude Code plugin. They are *lazy*: a
skill does nothing until it is loaded, so knowing when each one fires matters
more than knowing what it contains.

You meet a skill by finding a `/slash-command` in a prompt, or by reading this
page. The README lists the eight most people reach for first.

> **Load-bearing vs situational.** One skill carries most graph upkeep and the
> rest fire on specific triggers. The deep protocol skills for
> transactions and the constitution ship in this plugin; only the mesh mailbox
> skills ship with the Cortex bundle. The system prompt's §TRANSACTION DISCIPLINE
> carries the always-loaded core.

---

## The load-bearing skill

| Skill | Fires when | Why it is load-bearing |
|---|---|---|
| **`/epistemic-gardening`** | Pre-release, periodically, or when retrieval starts surfacing stale artifacts | Resolve / archive / prune so the graph reflects what is live. An epistemic graph that only grows is an archive, and stale artifacts actively mis-steer retrieval |
| **`/graph-harvest`** | Back-filling the graph from material that already exists: documents, past conversations (only where the practice allows its transcripts to be read), code, designs | A reasoning pass, not an extractor: records what the material decided, assumed and left open as typed, linked artifacts with a source, tagged `harvested` so calibration never counts them |

---

## Governance and transaction discipline

Core discipline — shipped in this plugin, not Cortex-gated.

| Skill | Fires when | Why it is load-bearing |
|---|---|---|
| **`/empirica-constitution`** | You are unsure which Empirica skill or mechanism fits | The index: routes a situation to the skill that covers it, by the moment you need it |
| **`/artifact-graph`** | About to log 2+ artifacts, unsure which type something is, or a claim you logged turned out false | Typing and connecting artifacts, split-before-you-log, provenance and visibility, orphan accumulation, the retraction table, the cognitive immune system |
| **`/practice-model`** | Writing to another practice (`--project-id`), remote or client machine, "which project is this" | What a practice is, where a client's identity lives (crm-mcp), when practice differs from working directory |
| **`/source-show`** | "Show me that source", "send it to my phone", "put it in the pane" | Maps the person's words to `empirica source-show --to pane\|browser\|phone\|auto`; local items, a missing pane, no Cortex |
| **`/authoring-guidance`** | Writing or editing a prompt, skill, hook or tool | Which of tool, skill and prompt a piece of guidance should be; the re-typed-twice rule; why a self-noticed trigger fires rarely; the turtle principle |
| **`/epistemic-transaction`** | Work spans 3+ files, 2+ goals, or several noetic→praxic cycles | The transaction discipline itself — PREFLIGHT vectors, goal decomposition, task evidence, wire formats for every submission. About 2,300 words, and the depth is the point |
| **`/pre-action-grounding`** | A task arrives without its *why* or a checkable done-condition — especially unstructured requests from non-devs | Investigate first, ask last (0–2 questions), bank the ungrounded residue as assumptions, and emit a goal whose criteria are typed where an evaluator reaches and honestly prose where none can. Exists because 79% of goals said "done when done" |

---

## Mesh (require Cortex)

These need the Cortex mesh configured. Core is fully functional without them.
The mesh protocol skills — `cortex-mailbox-poll`, `cortex-mailbox-send` — are
distributed with the Cortex bundle, not this plugin: `empirica skill-fetch --cortex
--install-plugin` installs Cortex's plugin with them (1.20.1). (Written without the `/` here deliberately: the
index guard treats backticked slash-commands as claims that this plugin ships
them.) The governance and transaction-discipline skills below are **core** and
ship in this plugin — they are not Cortex-gated.

| Skill | Fires when |
|---|---|
| **`/inbox-listener`** | Arming an event listener — "arm this listener", "subscribe to ntfy topic", "wake me when X arrives" |

---

## Quality and audit

| Skill | Fires when |
|---|---|
| **`/eat-the-broccoli`** | Pre-release, after a refactor, or when something smells off. Deterministic tooling **plus** a pattern hunt for failure classes that pass every test and still ship broken. Vendored from an upstream repo — edit there, not here |
| **`/code-audit`** | "audit this code", "find duplication", "find dead code", "technical debt" |
| **`/code-docs-align`** | "check if docs match code", "verify docstrings", "find stale comments", "audit TODOs" — purely noetic, finds mismatches and fixes nothing |
| **`/architecture-review`** | Stress-testing a proposed or existing architecture — bottlenecks, single points of failure, security and cost gaps |
| **`/services-auditor`** | `empirica scan --explain`, or auditing running AI services from the scanner snapshot |
| **`/epistemic-editing`** | "review this document", "fact-check my draft", "does this hold up", before publishing anything whose claims must survive a reader checking them. Sweeps the claim classes that fail *silently* — universal quantifiers, absence claims, numbers that drift between sections, quotations that are really paraphrase — and renders a galley where each flag carries its grounding and the author decides. Maintained by empirica-paper; edit upstream, not here |

---

## Interaction and setup

| Skill | Fires when |
|---|---|
| **`/reporting-discipline`** | Before writing a reply that reports finished work, a correction, a release or a mesh outcome — *not* after the user says it was too long. Converts a finished chunk into done/next bullets keyed to goal ids, and names the four ways replies grow back: narrated reasoning, narrated self-correction, narrated artifacts, and the per-notification status reply |
| **`/pre-publish`** | About to push, tag, release or publish code other people will run. The ordered gate sequence: scope the diff, deterministic gates, an independent read-only sweep whose every finding you trace, docs and code gaps, hot-path timing, a clean re-run on the exact commit, then the cut. Carries the traps green CI hides; empirica's release steps are in its references |
| **`/capability-review`** | Someone has lost track of what Empirica provides, or the question is what to keep, teach or retire; monthly and before a minor release. `refresh` tours what is here by the moment it is used, filtered to the practice; `usage` runs the census (`empirica efficiency-report`); `assess` proposes keep, more prominent, demote or retire with evidence, and nothing changes without the human's yes. Retired commands go through `config/deprecated_commands.yaml` |
| **`/autonomous-run`** | The person says to work autonomously or keep going. Works through every open goal without stopping to report after each chunk; routes high uncertainty to investigation, then the peer practice that owns it, then the person as batched predicted-answer questions; keeps every gate; evidence per item; stops only when done, blocked on a person, or uncertain |
| **`/practice-mail`** | On a machine without Cortex: a message from another practice arrives, or you need to ask one, hand it work or report back. The `empirica mailbox` commands through the local server, and what no review gate means. With Cortex, its own two mailbox skills take this place. |
| **`/unasked-gaps`** | You noticed something wrong, missing or risky that nobody asked about. Three questions decide whether to fix it, flag it, ask first or leave it, with a stop rule for second opinions and a page on how each step is recorded in Empirica. Experimental: the page says what was tested. |
| **`/forecast`** | Deciding what comes next, preparing a release or quarter, or grading earlier predictions. Drafts directions as predictions with an evidence kind and a capped confidence, turns thin evidence into at most three questions with predicted answers, routes human attention by impact and confidence, creates planned goals only after confirmation, and gardens the forecast (retraction, horizon, planned vs unplanned, no silent edits). `plan` takes a sentence of intent to a goal with kind-tagged tasks; `explore` works a brainstormed direction in the private roadmap. The schema lives in `docs/ROADMAP.yaml` |
| **`/epistemic-persistence-protocol`** | The user pushes back on a position. Load it **before** responding, to classify the pushback type. Its five-way vocabulary is contracted on by the `UserPromptSubmit` hook — it is not decorative |
| **`/ewm-interview`** | "set up my workflow", "create workflow protocol". Guided multi-choice interview producing `workflow-protocol.yaml`, and it provisions the practices the answers imply rather than describing them |
| **`/dispatch-agent`** | Spawning subagents that would benefit from inherited findings and dead-ends |
| **`/agent-review`** | After agents finish work you will act on: a fresh reviewer reads each whole thread, stamps typed artifacts, graded claims and predicted-answer proposals anchored to turns, and a script checks the anchors. Opt-in; method in `docs/guides/AGENT_REVIEW.md` |
| **`/agent-pipeline`** | A sweep whose findings you intend to fix: a mapper points, a smart agent tags findings with predicted steps and a test written before any action, a skeptic verifies, a cheap agent acts in a sandbox, and `agent-review` reads the chain. Opt-in and costly (about $90 for four units); method and numbers in `docs/guides/AGENT_PIPELINE.md` |
| **`/render`** | "render this", "generate SVG", markdown with diagrams |

---

## Scheduled loops

| Skill | Fires when |
|---|---|
| **`/loop-cron`** | Registering periodic background work — the template other cron loops build on |

The opt-in `message-cleanup` loop needs no skill: its timer runs `empirica message-cleanup` itself. Scheduling an
unattended services audit is a section of `/services-auditor`.

> **Cron is opt-in and never installed by default.** A scheduled loop exists
> only because someone registered it. Wake-on-event is preferred wherever the
> event exists.

---

## Reading this page as an AI

- **A skill you do not load does nothing.** The triggers above are the whole
  interface; a skill's content cannot help you if the trigger never fires.
- **Load before acting, not after.** The common failure is recognising a
  trigger, acting from memory, and loading the skill afterwards to check. Skill
  content evolves; memory of it does not.
- **Descriptions are trigger surface.** The phrases in each skill's
  `description:` are what cause it to load. They are not a table of contents,
  and trimming them makes the skill load less often.

## Adding a skill

`empirica/plugins/claude-code-integration/skills/<name>/SKILL.md`, with
front-matter carrying `name` and `description`. The description is the load
trigger — write it as the situations that should summon the skill, not as a
summary of its contents. Then add a row here: a skill absent from this page is
one nobody will find.
