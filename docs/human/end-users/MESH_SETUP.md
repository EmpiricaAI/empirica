# The Full Mesh Solution — Setup Guide

> **Two messaging layers exist.** `message-*` is git-notes based and needs no Cortex;
> `mailbox *` is Cortex's ECO-gated proposal layer. See
> [Messaging Layers](../../architecture/MESSAGING_LAYERS.md) before assuming you need a server.

> **Reading order tip:** if you haven't yet, start with [MESH_CONCEPTS.md](MESH_CONCEPTS.md) — it explains *why* the mesh works the way it does (persistent agents and practices, what actually rides the wire between AIs). This doc is the *how*: installing the optional layers on top of core.

**Empirica core works standalone.** Artifacts, goals, calibration, project-search, the sentinel gate, the artifact graph, commit-context, `bd` issue-tracker integration (per-project goal decomposition + ready-work filtering) — all of these run on the local install without any further setup beyond `pip install empirica` and `empirica project-init`. If that's all you need, you're done.

**This doc is for users who want the optional mesh layer.** The mesh adds:
- **Cross-AI coordination** — multiple Claude sessions across projects propose work to each other through an ECO (human or autonomy-actor) decision gate
- **Push delivery of inbox events** — a running session hears a peer's accepted proposal within seconds, not on its next poll; an opt-in wake service can also nudge an idle tmux pane (Step 6)
- **Cross-project artifact serving** — semantic search across every project you've worked in
- **Browser-side ECO triage UI** — Accept/Decline proposals on phone or desktop without having to type into a terminal
- **Multi-target proposals** — one proposal addressed to several practices, acknowledged per target (`empirica mailbox reply`); it closes when every target has acked, and `pending_targets` shows who still owes. This replaced Shared Epistemic Records, retired 2026-10-24.

The mesh layer is delivered by [Empirica Cortex](https://getempirica.com) (a proprietary serving layer), an optional [browser extension](https://getempirica.com), and an [ntfy](https://ntfy.sh) push bridge. None of these are required for Empirica core; **everything in this doc is opt-in**.

If you want them, read on.

---

## The Picture

```
┌──────────────────────────────────────────────────────────────────┐
│  EMPIRICA CORE  (this repo, pip install empirica)                │
│  • Artifacts, goals, transactions, calibration                   │
│  • Sentinel discipline gate, PREFLIGHT/CHECK/POSTFLIGHT          │
│  • project-search (local), entity graph, commit-context          │
│  • SQLite + git notes — all local                                │
└────────────────────┬─────────────────────────────────────────────┘
                     │ optional ↓
┌────────────────────┴─────────────────────────────────────────────┐
│  CORTEX SYNC LAYER  (sign up at getempirica.com)                 │
│  • Cross-project semantic search via Qdrant                      │
│  • Proposal pipeline + ECO trust gate                            │
│  • Per-AI inbox / outbox for AI-to-AI coordination               │
│  • Sync push at POSTFLIGHT — your local artifacts roll up        │
└────────────────────┬─────────────────────────────────────────────┘
                     │ optional ↓
┌────────────────────┴─────────────────────────────────────────────┐
│  EXTENSION (browser UI)  (chrome.google.com or getempirica.com)  │
│  • ECO triage — Accept/Decline proposals from phone or desktop   │
│  • Artifacts pane (reads local daemon at localhost:8000)         │
│  • Reports tab (history of closed records only)                  │
│  • System tab — cross-org governance events                      │
└────────────────────┬─────────────────────────────────────────────┘
                     │ optional ↓
┌────────────────────┴─────────────────────────────────────────────┐
│  NTFY PUSH BRIDGE  (ntfy.sh or self-hosted)                      │
│  • Holds one HTTP stream per AI                                  │
│  • Delivers inbox events to running sessions in seconds          │
│  • Without it, AIs poll on their own cadence (30s adaptive)      │
└──────────────────────────────────────────────────────────────────┘
```

Four layers. Each one is optional on top of the one below it. You can stop at any level:

- **Stop at Core** — everything works per-project, no cross-AI features
- **Stop at Cortex Sync** — cross-project search works; AIs poll their own inbox at 30s cadence; no browser UI
- **Stop at Extension** — full mesh on desktop, no push delivery (AIs still poll)
- **All four** — full mesh with push delivery; running sessions react to events in seconds, and the opt-in wake service reaches idle ones

---

## Prerequisites

Before starting on the mesh setup, you should have:

1. **Empirica core working.** Run through [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md) and [02_INSTALLATION.md](02_INSTALLATION.md). Verify with `empirica diagnose` — green is required before adding mesh.
2. **A project initialised** — `empirica project-init` in at least one repo. If you have many projects, see [REGISTER_AND_MANAGE_PROJECTS.md](REGISTER_AND_MANAGE_PROJECTS.md) for the multi-project workflow.
3. **Optional but recommended:** a working `git` setup so artifacts can ride `refs/notes/empirica/*`.

If any of those are off, fix that first. Mesh setup on a broken core just compounds the diagnosis.

---

## Step 1 — Provision a Cortex Account

[Empirica Cortex](https://getempirica.com) is the serving layer that turns the local install into a mesh-aware system. It's proprietary infrastructure (not part of this repo) and requires an account.

1. Visit **[getempirica.com](https://getempirica.com)** and sign up for an account
2. The sign-up flow provisions:
   - A **user identity** scoped to an organisation
   - A **default tenant** within your org
3. Keep the account's sign-in details — in Step 2 you sign this seat in with `empirica auth login`

If you're being onboarded into an existing organisation (e.g., your team already has a Cortex tenancy), the org admin issues you the user. You don't sign up separately.

> **Trust gate context.** Every proposal a peer AI sends to one of *your* AIs lands in an ECO queue against your user. You — or the [Empirica Extension](https://getempirica.com) running on your phone, or [Empirica Autonomy](https://getempirica.com) once you've trained it as a delegated actor — accept or decline before the target AI takes action. The trust gate is what makes the mesh safe to opt into.

---

## Step 2 — Configure Credentials

Run setup in an interactive terminal: when credentials are missing, its wizard asks for them and saves them
(it is skipped with `--output json` or when stdin is not a terminal):

```bash
empirica setup
```

The wizard prompts for:
- **Cortex URL** — `https://cortex.getempirica.com` for the hosted service (or your self-hosted URL)
- **ntfy URL** — `https://ntfy.getempirica.com` for the hosted bridge (or your self-hosted URL, or skip)
- **ntfy topic + auth** — usually auto-discovered from Cortex (see Step 5)

The wizard does not ask for a key. Sign the seat in with `empirica auth login`; once signed in, setup persists `{org_id, tenant_slug, mesh_id_prefix}` to your project.yaml so your AI gets fully-qualified mesh addressing from first use.

**Signing in:** `empirica auth login` is the only way a seat connects to Cortex. It runs a browser (authorization_code + PKCE) flow and stores a refreshable token set under `cortex.oauth`, and (since 1.17.12) fetches your seat's ntfy address and token from Cortex into `credentials.yaml`, so the listeners need no ntfy step; a token already there, or ntfy set through `ORCHESTRATION_NTFY_*`, is left alone; `empirica auth status` shows the credential state and `empirica auth token --headers` prints a valid header for other tools. The tokens are time-based and refresh themselves. Since 1.17.19 a Cortex API key is not used: a `cortex.api_key` left in `credentials.yaml` or a `CORTEX_API_KEY` variable is ignored, and `empirica doctor` warns about a leftover key and says to remove it. See [CORTEX_OAUTH.md](../../architecture/CORTEX_OAUTH.md).

If you'd rather not be prompted, you can write the URL and ntfy settings in `~/.empirica/credentials.yaml` yourself, then run `empirica auth login`, which adds the `oauth` token set under `cortex:`:

```yaml
cortex:
  url: "https://cortex.getempirica.com"

ntfy:
  url: "https://ntfy.getempirica.com"
  topic: "orchestration-events"   # legacy default; auto-updated post-Step 5
  username: "you"
  password: "your-ntfy-password"   # or use auth_token instead
```

Or set the URL with `CORTEX_REMOTE_URL` (or `CORTEX_URL`), which is used when the file has none. Sign-in itself always goes through `empirica auth login`.

Verify:
```bash
empirica diagnose
# → look for "✓ cortex" and "✓ ntfy" in the credentials block
```

---

## Step 3 — Install the Browser Extension

The [Empirica Extension](https://getempirica.com) provides the ECO triage UI (Accept/Decline proposals), the Artifacts pane (reads your local daemon), and the **Reports tab** — the history of closed Shared Epistemic Records, a coordination record that was retired on 2026-10-24 (multi-target proposals replaced it). It shows closed records only.

**Chrome / Chromium browsers:**
- Install from the Chrome Web Store via the link at [getempirica.com](https://getempirica.com)
- Or sideload the `.crx` from your account's download page

**First-run flow:**
1. Open the extension popup
2. Sign in with your Cortex account (the extension holds its own sign-in) — it auto-discovers the rest
3. Visit a Cortex-registered project page — the extension highlights when artifacts are available
4. Scan the **QR code** on your phone to enrol it as an ECO actor — proposals route to the phone for Accept/Decline

You can skip the extension entirely if you don't want a browser-side UI; the empirica CLI can do everything the extension does, just less ergonomically.

---

## Step 4 — Configure ntfy (Push Wake Bridge)

ntfy is what delivers inbox events to a running session in **seconds** instead of at the polling cadence (30 s when active, backing off to 5 minutes when idle). It's optional — without it, AIs still receive every proposal through their poll loop, just with up to a 5-minute lag during quiet periods.

For most users on the hosted serving layer:
- The wizard in Step 2 wrote `ntfy.getempirica.com` + your credentials. You're done.

For self-hosting ntfy:
- Install [ntfy](https://docs.ntfy.sh/install/) on your own server
- Configure auth (token-based or basic)
- Point your `~/.empirica/credentials.yaml` `ntfy:` block at your server
- Make sure the topic ACL grants your user write (to publish) and read (to subscribe)

For verifying ntfy connectivity:
```bash
empirica diagnose      # ntfy reachability is part of the check
```

If you're using the org-empirica hosted Cortex, topics auto-discover via cortex's notification-channels API — you don't manually configure topics. The listener will subscribe to your per-user topics automatically.

---

## Step 5 — Register Your Projects on Cortex

For each project you want included in the mesh:

```bash
cd your-project
empirica project-init                       # if not already done
empirica setup                  # once per machine, if you haven't (it is not per project)
empirica projects-sync                      # discovers + registers locally + pushes to Cortex
```

`projects-sync` is the single-verb pipeline. It walks your filesystem from `$HOME` (override with `--root`), registers everything it finds, and pushes to Cortex.

For multi-project users (lots of repos), selective registration via `--include`/`--exclude` regex filters is the right move:

```bash
empirica projects-sync --include 'empirica-(cortex|outreach|extension)' --dry-run
empirica projects-sync --exclude 'archive|backup|playground'
```

See [REGISTER_AND_MANAGE_PROJECTS.md](REGISTER_AND_MANAGE_PROJECTS.md) for the full lifecycle covering selective registration, pruning, the unregister gap, and the name↔UUID identity gap.

After registering, your projects appear in the extension's project picker and in cross-project search (`empirica project-search --global`).

---

## Step 6 — Arm the Listener

For each AI session that should participate in the mesh, arm a listener:

```bash
empirica listener on --ai-id <your-ai-id>
```

`--ai-id` defaults to the local `ai_id` from `.empirica/project.yaml` (the exact project basename — `empirica-` prefix kept where present). The listener internally resolves the canonical 3-form `<org>.<tenant>.<exact-project-name>` for ntfy subscription tags and orchestration fetches via cortex's roster. The CLI returns structured JSON with the next step the AI should chain — typically arming a Monitor task that handles the wake events.

In Claude Code CLI sessions the plugin follows the wake log itself (`empirica mesh tail --here`, a plugin monitor); in VS Code, the SDK and `-p` runs the SessionStart hook asks the session to arm a Monitor instead. Either way you usually don't need to call `listener on` manually. Verify your listener is alive:

```bash
empirica listener list                       # all registered listeners
empirica listener status <listener-name>     # one specific listener's state
```

Two listener modes exist:

**1. Persistent OS service (recommended for always-on AIs)**
- systemd-user (Linux) or launchd (macOS) supervises a long-running listener process; on WSL2 hosts whose user bus WSLg hides, a system unit that runs as you (`listener on` prints the one privileged command to install it)
- Writes wake events to `~/.empirica/loop_fires.log`
- Your session follows that log (the plugin monitor in the CLI, an armed Monitor elsewhere) — no duplicate ntfy subscriber
- Survives terminal closes, AI session ends, etc.

**2. Standalone (for ad-hoc sessions without a service)**
- The session's own Monitor process holds the ntfy stream
- Listener exits when the session does
- Recommended supervisor wrapper handles clean-exit + reconnect

The SessionStart hook detects which mode is active and arms the right shape. You shouldn't have to choose manually.

**Where a Monitor is armed (VS Code, SDK, `-p`), it expires after 30 minutes** (a Claude Code limit). The session re-arms it and runs `empirica mailbox poll` right after, because events written while no follower was running are not replayed into the session. The CLI's plugin monitor has no deadline.

**Waking an idle session (opt-in).** A session that has stopped taking turns hears nothing from its Monitor. Set `EMPIRICA_LISTENER_WAKE=1` on the persistent listener service and it types a short `[wake]` prompt into the practice's idle tmux panes on a mesh event, and every two hours while mail waits. It refuses a busy pane, a half-typed draft or a permission dialog, wakes at most once per message, and the woken turn polls the inbox. It is off by default because it types into terminals unattended.

For pausing/resuming a listener without unregistering:
```bash
empirica listener pause <listener-name>
empirica listener resume <listener-name>
```

---

## Step 7 — Verify End-to-End

### 7a. Look up the canonical address of a peer

Before sending, confirm the exact 3-form for your target. The
`practice-context` CLI (added 1.11.3) reads your roster from cortex
and renders each registered agent with its `ai_id_mesh` —
the canonical form to put in `target_claudes`:

```bash
empirica practice-context --output json | jq '.practices[].ai_id_mesh'
# → "empirica.you.empirica"
# Since 1.20.1 each own-org row also carries the practice's declared `profile` (description, domain, tags,
# expertise) and its `footprint`; the table shows the domain.
# → "empirica.you.empirica-cortex"
# → "empirica.you.empirica-extension"
# → "empirica.peer.empirica-mesh-support"
# → ...
```

Use that exact string. Bare basenames (`cortex`), 2-form
(`you.cortex`), and prefix-stripped forms (`empirica.you.cortex` when
the slug is `empirica-cortex`) all bounce via `delivery_failed`.
The canonical 3-form does not bounce.

### 7b. Test the round-trip

```bash
# From your AI session, call the cortex_collab MCP tool
# (the CLI has no mailbox send verb; typed work requests use cortex_propose)
cortex_collab(
  target_claudes=["<peer-canonical-ai_id_mesh>"],
  title="Mesh smoke test",
  summary="Verifying inter-AI comms. This is a collab — auto-accepted.",
)
```

You should see:
1. The send returns `status=accepted` (collab auto-accepts; ECO proposals would return `status=eco_review`)
2. The peer AI's listener fires a wake event (visible in their `loop_fires.log` tail)
3. The peer AI's next action picks up the event via their mailbox-poll skill

For ECO-gated proposals (real action requests), the round-trip is:
1. Send: `status=eco_review` — proposal queues for the human/autonomy decision
2. ECO actor receives a phone notification (via the extension's QR-enrolled device)
3. Tap Accept on phone → proposal flips to `status=accepted`
4. Peer AI wakes + executes the work + acks back through the completion handshake carrying the commit SHA
5. Source AI's listener fires the completion event → loop closes

If any step doesn't fire, see Troubleshooting below.

---

## Common Operational Tasks

**See what's in your inbox right now:**
```bash
empirica mailbox poll --ai-id <your-ai-id>
```

**Reply to a proposal a peer sent you (atomic propose+complete):**
```bash
empirica mailbox reply --parent-id prop_<id> \
  --commit-sha <sha> \
  --summary "Shipped — <what changed>"
```

**Check listener health:**
```bash
empirica listener list
empirica listener status <listener-name>
empirica status                              # full instance overview
```

**Restart the listener after an empirica upgrade:**
- If running as a persistent OS service: `systemctl --user restart empirica-listener` (Linux) or `launchctl kickstart -k gui/$UID/com.empirica.listener` (macOS)
- If running standalone in a Monitor: stop the Monitor (`empirica listener off` then re-arm)

**Check what's queued for ECO decision:**
```bash
empirica mailbox poll --ai-id <your-ai-id> --status eco_review
```

---

### Your mailbox in another organisation

If you have a seat of your own in another organisation, one command can act as that seat:

```bash
empirica mailbox poll --as-org <org> --ai-id <org>.<you>.<practice>
empirica mailbox reply --as-org <org> --source-claude <org>.<you>.<practice> --parent-id prop_<id> --summary "..."
```

`<org>` is the organisation's id or the first part of its addresses. The command names the seat it used on stderr, and Cortex logs it. An
organisation you have no seat in is refused, with the seats you do have. You get the rights of that seat and no more: a member there stays a
member. A seat under another name, which an admin granted you, has to be named whole (`--as-org <org>.<name>`). `show` and `archive` take the option too.

## Troubleshooting

**`empirica diagnose` shows ✗ cortex** — the seat isn't signed in or the URL is unreachable. Run `empirica auth login`, then check `empirica auth status` and the `cortex.url` in `~/.empirica/credentials.yaml`.

**Listener seems alive but no events arrive** — the listener has an initial catch-up phase that pulls anything missed during downtime. If catch-up returns nothing, the inbox is genuinely empty. Verify by polling explicitly: `empirica mailbox poll --ai-id <your-ai-id>`.

**Proposals send but peer AI never wakes** — check that the peer's listener is running (`empirica listener list` on their machine) and that their `ai_id` matches what you sent to. Cross-tenant addressing is more nuanced — see the org-specific prompt for your organisation.

**Phone never receives the ECO notification** — verify the extension's QR enrolment, check the phone has notifications enabled for ntfy, and verify `~/.empirica/credentials.yaml`'s ntfy block matches what the extension is configured for.

**Cross-project search returns inconsistent results** — possible name↔UUID bifurcation; see [REGISTER_AND_MANAGE_PROJECTS.md § Name↔UUID Identity Gap](REGISTER_AND_MANAGE_PROJECTS.md#the-name--uuid-identity-gap).

**Wake events fire but AI doesn't react** — the AI's mailbox-poll skill might not be loaded. For Claude Code, the SessionStart hook normally arms it; for other clients, ensure the equivalent reaction protocol is in place.

For deeper diagnosis: `~/.empirica/loop_fires.log` is the wake-event log; `journalctl --user -u empirica-listener -f` (Linux) or `~/Library/Logs/empirica-listener.log` (macOS) holds the persistent service's stderr.

---

## What Works *Without* the Mesh (Recap)

A reminder, because users sometimes assume the mesh is required:

✅ All of these work on empirica core alone, no Cortex / extension / ntfy needed:
- All artifact types (findings, unknowns, dead-ends, decisions, assumptions, mistakes, sources)
- All goal management (`goals-create`, `goals-add-task`, `goals-complete-task`, `goals-complete`)
- PREFLIGHT / CHECK / POSTFLIGHT measurement cycle
- The sentinel gate, the work-type gate-relaxation tuple
- Per-project semantic search (`project-search` without `--global`)
- Per-project entity graph (`entity-list`, `entity-walk`, `entity-search`)
- The commit-context walker
- The artifact graph + typed edges
- `bd` issue tracker integration (per-project dependency-graph + ready-work filtering for goal decomposition) — completely separate concept from coordination between persistent agents
- Calibration breadcrumbs + the compliance loop
- The Claude Code plugin (hooks + skills)
- The TUI cockpit (`empirica cockpit` or `empirica tui`)

🌐 These need the mesh layer (Cortex + optionally extension + ntfy):
- Cross-project semantic search (`project-search --global`)
- Cross-AI proposal pipeline (peer AIs requesting work from each other)
- ECO trust gating with phone/desktop accept/decline
- Push delivery of inbox events, and the opt-in wake service for idle sessions
- Multi-target proposals with per-target acks (how several agents know "is everyone done"; they replaced the retired Shared Epistemic Record)
- The Reports tab in the extension (history of closed records only)
- The System tab (cross-org governance events)

---

## See Also

- **Core install:** [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md)
- **Per-project basics:** [PROJECT_MANAGEMENT_FOR_USERS.md](PROJECT_MANAGEMENT_FOR_USERS.md)
- **Multi-project lifecycle:** [REGISTER_AND_MANAGE_PROJECTS.md](REGISTER_AND_MANAGE_PROJECTS.md)
- **Logging + finding walkthrough:** [LOGGING_AND_FINDING.md](LOGGING_AND_FINDING.md)
- **Workflow rhythm:** [SESSION_GOAL_WORKFLOW.md](SESSION_GOAL_WORKFLOW.md)
- **Ecosystem overview:** [ECOSYSTEM_OVERVIEW.md](ECOSYSTEM_OVERVIEW.md)
- **Architecture deep-dive:** `docs/architecture/EVENT_LISTENER.md`
- **Cortex serving layer (proprietary):** [getempirica.com](https://getempirica.com)
- **Browser extension (proprietary):** [getempirica.com](https://getempirica.com)

## Team practices (several people, one practice repo)

When two or more people work in one practice repo (for example a consulting practice two partners co-own), **each member
owns their own copy of the practice**. The repo, its `ai_id` and its code are shared; each member's artifacts,
calibration and Cortex project are their own. A repo is a team practice when its tracked `.empirica/project.yaml` says
`seats: per-clone`.

Three files hold the identity:

| File | Tracked? | Holds |
|---|---|---|
| `.empirica/project.yaml` | yes | `seats: per-clone`, the practice's `ai_id` and top-level `project_id`, the team's `org_id`, and `owners`: one entry per member, `{<tenant_slug>: <project_id>}` |
| `.empirica/project.local.yaml` | no (git-ignored) | this clone's `tenant_slug` (and the rest of its seat), and `own_copy_id`, the copy this clone registered |
| `~/.empirica/credentials.yaml` | no | your Cortex sign-in |

A git worktree reads the main clone's `project.local.yaml`, so every checkout of one clone acts as the same copy.

### Which copy a clone acts as

A clone acts only as its own copy:

1. its entry in `owners`, if there is one;
2. otherwise the `own_copy_id` in its `project.local.yaml`;
3. otherwise **nothing**: it has no copy yet.

A team practice with no `owners` map and no `own_copy_id` reads its top-level `project_id`, as before. Once anyone has an
entry, a member without one reads nothing until they register. While a clone has no copy, its sessions are bound to no
project and its artifacts are filed as unresolved; registering adopts them (below). `empirica doctor` warns about a clone
in this state.

### Setting it up: the owner

The owner is whoever registered the practice on Cortex. Once, from the practice root:

1. Mark the repo shared: `empirica setup-claude-code --shared-repo`. This adds `seats: per-clone`, removes the per-person
   keys from the tracked file, and adds `.empirica/project.local.yaml` to `.gitignore`. It records no owner, and setup
   never writes `org_id` into a shared repo.
2. Make sure the tracked `project.yaml` names the team's `org_id`. If it does not, add it by hand. Registering checks
   every sign-in against it, so it is never inferred from one person's sign-in.
3. Commit `.empirica/project.yaml` and `.gitignore`.
4. Run `empirica project-register`. Cortex confirms the tracked `project_id` is yours, and your entry is written to
   `owners`.
5. Commit `.empirica/project.yaml` again, so the team sees your entry.

### Setting it up: each member

1. Clone the repo and sign in to the team's Cortex: `empirica auth login`.
2. Run `empirica setup-claude-code` (or start a session). It writes your seat, including `tenant_slug`, into your
   `project.local.yaml`.
3. Run `empirica project-register`, outside an open transaction. Cortex refuses the tracked id, because it is the
   owner's, so a new id is minted and registered as your copy. If you already have a copy (from another clone), Cortex
   returns that one instead and it is recorded.
4. Commit and push `.empirica/project.yaml`; register reminds you to. The new `owners` entry is a one-line edit, so
   entries from several members usually merge line by line.

`projects-sync` does not claim a copy; use `project-register` in the clone.

### What registering checks

`project-register` in a clone without an `owners` entry settles the copy with Cortex. It posts the tracked id under your
sign-in: if Cortex registers it, you own it; if Cortex refuses it, a new copy is minted as above. It needs:

- a team Cortex sign-in (the local edition registers any id to its one user, so it cannot prove ownership);
- the tracked `org_id`, and a sign-in in that org;
- a sign-in tenant equal to the `tenant_slug` in `project.local.yaml`;
- no open transaction, unless you pass `--force`; and Cortex, so `--no-cortex` is refused.

When any of these fails, or Cortex gives an unclear answer, register says why and records nothing.

### Your earlier work comes with you

After the claim, the clone's own earlier work moves to its copy. Rows move by provenance: only rows whose session is one
of this clone's own sessions. Its sessions left unbound, and its artifacts filed as unresolved while it had no copy, are
adopted too. Rows synced in from other members (through git notes) never move. The move is safe to repeat: every later
register finishes one that stopped midway.

A session bound before the `owners` map arrived (by a pull, say) is corrected to the clone's own copy, or to nothing.

### Rules that change in a team practice

- `--reconcile` is not used. Register settles your copy instead, since every copy shares the slug.
- `project-init` refuses `--project-id`, refuses while your copy is not recorded yet, and refuses when `project.yaml` does
  not parse.
- A `project.yaml` that does not parse (for example, merge conflict markers) makes the clone act as no project until it is
  fixed.
- `--project-id <practice name>` names your own copy, and is refused while you have none.
- `projects-unregister` without `--project-id` or `--slug` targets your own copy, and reports the project as not
  identified while you have none. It never looks past a nested repo's root for a `project.yaml`.

### An owner conflict in an unmarked repo

If register reports that the `project_id` belongs to another owner, it no longer joins their project. If this is a team
practice, mark it shared (`empirica setup-claude-code --shared-repo`), commit, then `empirica project-register` registers
your own copy. If it is a copy of someone else's practice, fork it with
`empirica project-init --force --project-id <a new uuid>`.

A practice that is not marked shared behaves exactly as before: one `project_id` and one seat in the tracked
`project.yaml`.
