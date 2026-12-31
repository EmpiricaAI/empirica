# Upgrading to Empirica 1.20

This guide covers the 1.19.x → 1.20 jump. **1.20 changes how a session hears its inbox.** In Claude Code CLI sessions the
plugin now starts the inbox follower itself, so there is nothing to arm and nothing that expires. Everything else is
additive, and nothing has to be migrated by hand.

---

## Quick upgrade

```bash
pip install --upgrade empirica
empirica setup-claude-code --force          # refresh the plugin: it now declares the inbox monitor
empirica doctor                             # green = ready
```

Restart Claude Code sessions after `setup-claude-code --force`: a running session keeps the plugin it started with.

## The session inbox

| Where | Before 1.20 | From 1.20 |
|---|---|---|
| Claude Code CLI | the session-start hook asked the AI to arm a `Monitor` on `tail -F ... \| grep`, which expired after 30 minutes and was re-armed | the plugin starts `empirica mesh tail --here`; no arm, no expiry |
| VS Code, the Agent SDK, `claude -p` | the same Monitor arm | the same Monitor arm, now running `empirica mesh tail <ai_id>` |

Behaviour you may notice:

- **Nothing already in the log is replayed.** The follower starts at the end of `~/.empirica/loop_fires.log`. Events written
  while no follower ran are still caught by `empirica mailbox poll`, which remains the check that does not depend on the
  stream.
- **One follower per practice per Claude process.** A second arm in the same session (the hook's Monitor where the plugin
  monitor already runs, or an arm after `/clear`) finds the lock held and idles quietly.
- **`--here` follows the practice of the session's folder,** and only when it has a wake source (an installed listener
  service or a local server). With nothing to follow it idles rather than exiting, because a plugin
  monitor that exits is reported to the model; from 1.20.4 it starts following when a listener service is installed later.
- **`empirica listener off`** stops the plugin monitor's follower too (from 1.20.4 only when no Monitor armed by hand is on
  record, and it says so).

To stop it in one session, run `empirica listener off`; if it answers with a Monitor to stop, stop that and run it again.

## Practice states

A practice can be declared `active` (the default), `standby` or `dormant`:

```bash
empirica practice state                          # this folder's practice
empirica practice state dormant --until 2027-01-15 --reason "parked over the holidays"
empirica practice state empirica-research active
```

A dormant practice's listener holds its events; they arrive once when it is active again. A headless run (`claude -p`,
a scheduled job) in a dormant practice gets no bootstrap context; opening an interactive session in it makes it active.
States are kept in `~/.empirica/practice-state.yaml`. Reference: [PRACTICE_STATES.md](../reference/PRACTICE_STATES.md).

## The security seat (opt-in)

```bash
empirica security-audit --seat on                # in the practice to protect
empirica security-audit --mcp-pin                # approve the MCP servers registered now
```

With the seat on, installing or running a package the repo does not already depend on asks first, and says what the
registry reports (missing, new, rarely downloaded). A third-party MCP server registered in Claude Code (a connector you
added; Empirica has none of its own) whose registration changed since it was pinned is refused until approved again. `--seat off` removes both hooks; nothing else in the settings file is touched. Reference:
[SECURITY_SEAT.md](../reference/SECURITY_SEAT.md).

## Behaviour a script could notice

**`project-bootstrap` no longer calls Cortex or writes `workspace.db`,** and builds the dependency graph only at
`--depth full`. The mesh-agreement sync it used to run is done by the listener's heartbeat. A script that read the
dependency graph from a default-depth bootstrap must ask for `--depth full`.

**PREFLIGHT's look back at the previous transaction is this conversation's.** The first PREFLIGHT of a new conversation
has none to show.

**Sessions record the host conversation.** `session-create --host-session-id` stores the Claude Code conversation (or
codex thread) id, and the hooks pass it. `empirica sessions-show --host-session <id>` lists that conversation's sessions;
`--current` shows this process's. Sessions created before the hooks passed the id carry none: the answer gives the date
recording began, so absence before it proves nothing.

**POSTFLIGHT's copy into the shared learnings store takes only shared or public, unresolved findings.**

**`mailbox send --output json`** prints `{"ok": false, "error": ...}` on stdout when the send did not happen.

**Each practice's listener sends its grounding card to Cortex** after a new POSTFLIGHT (`grounding-export --push` does it
by hand). The card carries no artifact text; it does carry the `profile` block of `.empirica/project.yaml` if you declare
one. Reference: [GROUNDING_CARD.md](../reference/GROUNDING_CARD.md).

## Deprecated: removed in 1.21.0

These print a notice from 1.20.0 and still run; 1.21.0 removes them.

| Deprecated | Use |
|---|---|
| `message-read`, `message-thread`, `message-channels` | `mailbox` |
| `goal-create` (alias) | `goals-create` |
| `assess-compare`, `assess-directory`, `checkpoint-diff`, `checkpoint-list`, `checkpoint-sign`, `checkpoint-signatures`, `checkpoint-verify`, `compact-analysis`, `concept-related`, `concept-stats`, `concept-top`, `daemon-grants-list`, `daemon-list`, `engagement-focus`, `goal-analysis`, `identity-export`, `investigate-checkpoint-branch`, `investigate-create-branch`, `investigate-multi`, `issue-export`, `issue-handoff`, `issue-show`, `issue-stats`, `lesson-embed`, `lesson-recommend`, `lesson-stats`, `memory-report`, `profile-import`, `profile-prune`, `project-handoff`, `qdrant-cleanup`, `rust-docs-assess`, `scan-diff`, `scan-history`, `scan-show`, `sentinel-orchestrate`, `trajectory-project` | nothing replaces them |

To find them in your own scripts:

```bash
rg -n 'empirica (message-(read|thread|channels)|goal-create|checkpoint-|investigate-(multi|create-branch|checkpoint-branch)|issue-(export|handoff|show|stats)|scan-(diff|history|show))' ~/
```

The full list, with each reason, is `empirica/config/deprecated_commands.yaml`.

---

## In 1.20.1

Nothing to run by hand. Visible changes: sources take a `people` visibility (shared with people you name in Cortex);
`goals-ready --workload` shows two practices waiting on each other as one item; `skill-fetch --cortex --install-plugin`
installs Cortex's plugin; MCP pinning refuses a tool that two registered servers both prefix, so rename one of them if you
see that refusal.

---

## In 1.20.2

Nothing to run by hand. Visible changes: a source's text now goes to Cortex when you share it (the older default-shared
backlog stays a reviewed `sources-reconcile --apply --push-bodies` run, whose dry run lists what it would send);
`sources-reconcile` reports what reached Cortex; session times are stored as zoned UTC (a value without a zone is read as
UTC); the workflow protocol schema is 0.5.0 with an optional `cockpit` section, and `provision-practice --from-protocol
--cockpit-profile` builds the cockpit from it. Older 0.3.0 and 0.4.0 protocols stay valid.

---

## In 1.20.3

Nothing to run by hand. Visible changes: a shared source whose file changes has its text on Cortex replaced (and the file's current
hash sent beside it); a share-time upload that failed is retried; at session start `empirica sources-reconcile --sync-bodies`
runs once in the background, at most every 15 minutes, and only in a practice with a shared source on Cortex: it never sends the old
default-shared backlog, which stays a reviewed `--apply --push-bodies` run. Audio is sent up to Cortex's 50 MB cap (only video stays a
link). `source-add --source-type` takes a closed list (`doc` becomes `document`); an unknown spelling is refused with the list.

---

## In 1.20.4

Restart running sessions to pick up the new prompt and the inbox monitor. Visible changes:

- **Fewer messages between practices.** The shared prompt puts a practice's own work first; waiting messages are listed after your request.
- **The session no longer asks to arm a Monitor** in a Claude Code CLI session whose listener runs, even when the plugin's monitor is slow to
  start. It gives a one-line check instead.
- **`empirica listener off`** stops a Monitor armed by hand and leaves the plugin's; run it again to stop that too.
- **Messages from Empirica** appear at session start when you are signed in to Cortex. The session marks one seen with `empirica mailbox archive ntc_…`.
- **Contributors:** run `make install-hooks` for the secret scan. It warns; `EMPIRICA_SECRET_SCAN=block` refuses.
- **Docker:** the images are also at `ghcr.io/empiricaai/empirica`; `nubaeon/empirica` stays.

---

## In 1.20.5

Run `empirica setup-claude-code --force` after the upgrade, as always; nothing else by hand. Visible changes:

- **Sessions without a terminal** (headless, a container) work under the Sentinel: PREFLIGHT and POSTFLIGHT find the practice by the
  conversation Claude Code names.
- **`empirica doctor`** compares every artifact's visibility with its notes. It names what differs and the command that settles it, and says
  when that command would open something private here.
- **`empirica source-archive`** archives a source on Cortex only when this practice's own catalogue there has it, and says so when it leaves one alone.
- **`/practice-mail`** covers messages between practices on one machine without Cortex.
- **Cortex's skills** come only from Cortex's plugin when that is on; setup drops old copies inside Empirica's plugin.

---

## In 1.20.6

Restart running sessions to pick up the prompt's new wording; nothing else by hand. Visible changes:

- **`--as-org ORG`** on `empirica mailbox poll`, `show`, `reply` and `archive`: act as your own seat in another organisation for that one
  command. See [MESH_SETUP](../human/end-users/MESH_SETUP.md).
- **`provision-practice --forgejo-owner`** fails when the repository does not exist, where it used to report a backup. Create it on
  your server and run it again, or run `empirica forgejo-publish`, which creates one on the server your Cortex uses and pushes to it.
- **"Persistent agent"** is the word people read for the expert that works in a practice. Technical names stay as they are, such as the
  `empirica practitioner` command.

---

## In 1.20.7

Nothing to run by hand. Visible changes:

- **A redirect to another server** gets no credentials. A script of your own that relied on it, through Empirica's Python code, has to sign in there itself.
- **Sessions without a terminal** use the practice of their conversation in every command, with its thresholds. If CHECK or the Sentinel
  decides differently there than before, that is why.
- **`empirica sources-check`** runs in a practice's folder from a plain shell or a scheduled job.

---

## In 1.20.8

- **Update all checkouts of a practice together.** What a person says about an entry now travels in notes that an older version neither reads nor writes. A due date, a confidence or the status of an assumption that an older version corrects afterwards can be set back.
- **Before you run `empirica rebuild` in a practice**, let it finish one transaction with this version, or run `empirica doctor --reconcile-notes --apply`. Until then what was said about its entries is only in its database.
- **The first POSTFLIGHT writes everything once**, in the background: a few seconds for a practice with thousands of entries, and up to 256 more note refs. `sync-push` sends them.
- **Existing dead ends** can show another impact than before: the one the command had worked out, which was stored beside the 0.5 that was shown.

---

## In 1.20.9

- **If a password or token stands in an address you share, or in the address of a git remote**, change it: earlier versions sent it to Cortex. `git remote -v` in a practice shows the remotes; `https://github.com/...` without a name before an `@` is fine. Pushing and fetching with such a remote go on working.
- **Copies of sources**: `empirica sources-check --merge` lists them. Look at the list, then add `--apply`. Copies that are shared differently, or may be two files, are left to you.
- **`goals-claim --run-preflight`** is gone. It never worked: run `preflight-submit` yourself.
- **`goals-create` and `goals-add-task`** refuse `--constraints`, `--metadata` and `--dependencies` that are no JSON. A script that relied on them being dropped has to be corrected.

---

## In 1.20.10

- **Usage data that `onnxruntime` stored** before stays until you remove it: delete `~/.cache/Microsoft/DeveloperTools/.onnxruntime`. Nothing in Empirica needs that folder. Other programs of yours that load `onnxruntime` go on collecting unless you set `ORT_DISABLE_TELEMETRY=1` for them too.
- **A message is refused for a sign-in in an address**: take the key out and send it again. Placeholders such as `name:password`, example hosts and local hosts pass.
- **Sources cited inline before this version** have no note. They are in the database, and a rebuild that starts from the notes alone does not bring them back. The same holds for a source cited before the repository's first commit.
- **Notes of sources hold no sign-in**: a password in an address and the parameters that hold a token are left out of the note. The database keeps the address as you gave it.

---

## In 1.20.11

- **No Cortex, and practices on your machine cannot message each other?** Run `empirica setup` once. If an earlier setup saved an address nobody signed in to, it says so: sign in with `empirica auth login`, or take the `cortex:` block out of `~/.empirica/credentials.yaml`.
- **Scripts that call setup** need no change: `--skip-credentials` is accepted and says that it has no effect, and the JSON output has the same keys. `credentials.issues` is empty now on a machine without Cortex.
- **A refused message** names where the key stands: the title, the summary or the payload. Take it out and send again.
- **Your default practice** is visible to your organisation: where messages from outside reach you, else the one you chose, else your only one.

Full detail: [CHANGELOG](../../CHANGELOG.md), sections 1.20.0 to 1.20.11.
