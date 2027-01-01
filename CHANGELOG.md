# Changelog

All notable changes to Empirica will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- Four commands told you to `pip install empirica-prediction`. No such package is on PyPI, and whoever took the free name would have been installed by our own advice. They say now that the package is not published, and fail instead of ending with success.

### Fixed

- `PREFLIGHT` and `CHECK` say when they could not look for earlier dead ends and mistakes, and why (`patterns.state` is `unavailable`). With the vector store down, `CHECK` said nothing and `PREFLIGHT` said there was nothing to find.
- `pattern-check` no longer answers "Proceed with confidence" when it could not look, and `assess-component` no longer rates a file that does not exist.
- `goals-mark-stale --goal-id` makes up no reason any more. Without `--reason` it stored `memory_compact`, also over a reason given before.
- Every command that `empirica onboard` prints is accepted as printed; three were refused.
- The first transaction of the setup guide works by hand in an ordinary terminal. Outside Claude Code, `session-create` did not register the terminal, and every command after it asked for a session id.
- A listener that starts while the network is down, or whose sign-in was renewed just before, keeps its practice's full address. It fell back to the short name, asked for messages under it and got none, which looked like an empty inbox. Where the address was never learned, the fetch counts as failed and is tried again.

## [1.20.11] - 2026-12-31

### Highlights

- **Setup asks nothing and tells you what works.** Pressing Enter to skip its questions saved an address for Cortex, and practices on a machine without Cortex could no longer message each other. Setup says so if it happened to you.
- **A message with a key in it is stopped on your machine.** `mailbox send` and `mailbox reply` look for the keys and tokens Empirica knows, in the text and in the attached data, before anything is sent. Messages sent through the Cortex tools are checked by Cortex.
- **See which practice to write to.** `practice-context` marks each person's default practice in your organisation.

### Added

- `practice-context` marks the practice to address for each person in your organisation (`*` in the table, `default_for_person` in JSON). Cortex names it: where the person's outside messages arrive, else the practice they chose, else their only one. It names none rather than guess.

### Security

- A message with a credential in it is refused before it is sent: `mailbox send` and `mailbox reply` check title, text and payload on your machine. Until now only the server did, after the message had left, and it missed a key at the start of a line in the payload. An archive's reason and a reply's commit, which nothing checked, are checked too.
- A token in the place of the name in an address (`https://TOKEN@host`) is masked in stored text, as a password there always was.
- The check for one kind of token (JWT) no longer takes time with the square of a text's length.

### Changed

- `setup` asks no questions any more. `empirica auth login` connects a machine to a Cortex and saves the address and the push credentials after the sign-in. `--skip-credentials` is still accepted and says that it has no effect.
- What `setup` prints at the end is shorter and holds for your machine: whether search by meaning works and how to turn it on without Docker or Ollama, whether you are signed in to Cortex, and what to do next.

### Fixed

- Pressing Enter to skip the questions `setup` asked saved the addresses of Cortex and ntfy. On a machine without Cortex, practices then could not message each other through the local server. If that happened to you, `setup` now says so and how to undo it.
- `source-add` writes a source's note into the repository of the practice it stores the source in, also when it runs from another folder. The note went to that folder's repository, and a rebuild of the practice did not bring the source back.

## [1.20.10] - 2026-12-29

### Highlights

- **No usage data is collected through a library we load.** `onnxruntime` collected a device id, your hardware and the path of the program, with your user name in it, at every command that uses the search index. Empirica switches that off.
- **A key inside an address is refused in messages.** A message to another practice with `https://name:key@host` in it is refused by a server that runs this version, as one with a Cortex key always was.
- **Sources you cite survive a rebuild, and finished commands end cleanly.** A cited source gets its note at once, and a rare crash after a command had done its work is gone.

### Security

- Empirica switches off the usage data that `onnxruntime` collects, a library loaded for local embeddings: a device id, the processor and memory, and the path of the program, with your user name in it. It did so at every command that uses the search index. To remove what it stored: delete `~/.cache/Microsoft/DeveloperTools/.onnxruntime`. Set `ORT_DISABLE_TELEMETRY=0` if you want it on.
- A message to another practice with a sign-in inside an address (`https://name:key@host`, or a token in the place of the name) is refused, as one with a Cortex key always was. Examples such as `name:password`, placeholders and local hosts pass.

### Fixed

- A command no longer crashes, very rarely, after it has done its work and answered: the vector library checked its server's version in the background, also when the command was already ending. Every command that uses the search index asks the server one thing less.
- A source that is cited with `--cite` or named in `log-artifacts` survives a rebuild from the notes. Only `source-add` wrote a note for it.

## [1.20.9] - 2026-12-28

### Highlights

- **Sign-ins are taken out of addresses before Cortex gets them.** Core sent the address of a shared source and of a practice's git remote as it stood, with a password or token some people keep in it. If you do, change it.
- **A source is registered once.** Registering the same page or file again returns the source that is there, with its citations. `sources-check --merge` finds the copies made before and merges them when you say so.
- **The goal commands say what they did.** `goals-search` finds goals without the search index, and dependencies or options that cannot be read are refused instead of dropped.

### Security

- What core tells Cortex about a source or a practice is cleaned of sign-ins and of the tokens it recognises. An address like `https://name:password@host` in a shared source's address, title or description, a token in its query, and the token some people keep in the address of a git remote were sent as they stood, also by earlier versions. If you use such an address, change that password or token. Not recognised are an access key in the path of an address, as in a webhook, a token under an unusual name, and an address you write inside a finding: do not share those.

### Added

- A shared or public source tells Cortex its place: a web page by its address, a file by its repository's remotes and its path. With it Cortex can show one source where several practices registered the same one, to whoever may read them. Local sources tell nothing.
- `empirica doctor` lists processes a test or a trial left running: their parent is gone, they are over a day old, and their folder or their trial program is deleted, or a test run started them. It ends none. Linux only.

### Fixed

- `goals-search` finds goals and tasks by their words when the search index is not there or has nothing close. It said that there is nothing.
- `goals-add-task` and `goals-create` refuse `--dependencies`, `--constraints` and `--metadata` that they cannot read, and a dependency on a task that does not exist. They said ok and dropped it, with a warning in front of the JSON answer.
- `goals-add-dependency` refuses a goal that would wait for itself, directly or over others. It, and `goals-claim`, take the first characters of an id as the other goal commands do.
- Registering the same thing again returns the source that is there, whichever command does it (`source-add`, `--cite`, a source node in `log-artifacts`): its id, title and citations stay, its content is brought up to date, what it lacked is added, and only `source-add --visibility` can share it further. A web page is the same by its address, a file by where it lies. Nothing looked for an existing source before.
- `sources-check --merge` lists the sources that are registered more than once under one address or file. With `--apply` their citations move to the oldest and the others are archived; what Cortex holds stays with the one kept. Copies that are shared differently are left for a person to decide.

### Removed

- `goals-claim --run-preflight`. It loaded a module that does not exist and never ran a PREFLIGHT.

## [1.20.8] - 2026-12-27

### Highlights

- **Nothing you say is lost in a rebuild.** Descriptions, impact, subjects, and why and when something was closed now travel with the notes, also between machines. Findings from subagents' work, which had no note at all, come along too.
- **A rebuild leaves a complete practice as it is.** It doubled mistakes and overwrote why entries were closed. In a large practice it is about four times faster.
- **Logging keeps everything and does not hang.** `decision-log` and `assumption-log` with a source and a link could wait a minute and lose the link. `deadend-log --impact` and `--domain` were accepted and not stored.

### Fixed

- What you say about an entry survives a rebuild from the notes: description, impact, subject, domain, origin, references, and why and when it was closed. The rebuild lost them, and gave unknowns an impact nobody had. They reach the notes at each POSTFLIGHT. Do not rebuild a practice before its first POSTFLIGHT with this version. Update all checkouts of a practice together: what an older version corrects later can be set back.
- Findings recorded from a subagent's work, and what `log-artifacts` stored before September 2026, had no note, so a rebuild lost them whole. They travel with the notes too.
- A rebuild over a store that has everything changes nothing. It added a second copy of every mistake, and replaced the reason an entry was closed by "resolved" and its time by now. It also keeps two entries with the same text as two, gives every entry its own id back, and is about four times faster in a large practice.
- One finding whose impact is a word no longer makes a rebuild restore no findings at all.
- `decision-log` and `assumption-log` with a source and a link to another entry no longer hang for a minute and lose the links. The source was linked after the save, which left the database locked for the same command's next step, and for every other command meanwhile.
- `edges_wired` and `log-artifacts` count a link only when it is stored; one that could not be stored is named.
- `deadend-log --impact` is kept. It was replaced by 0.5. Existing dead ends get the impact the command had worked out, which was still in the entry's own data.
- `--domain` on `assumption-log` and `decision-log` is stored. It was accepted and dropped.
- `log-artifacts` keeps `description` for every kind, `impact` for unknowns and mistakes and `domain` for assumptions and decisions, and no longer notes a decision without a stated reversibility as committal.
- `profile-sync` sends and fetches the notes as `sync-push` and `sync-pull` do: in batches, and without other checkouts' parts. In a large practice its single push ran into the time limit.

## [1.20.7] - 2026-12-25

### Highlights

- **Your sign-in stays with Cortex.** When a server redirects a request to another server, the sign-in no longer goes along, and neither do keys, cookies, source titles or project ids. No case of it happening is known.
- **Sessions without a terminal know their practice.** In headless and container sessions of Claude Code every command now finds the practice it belongs to, so your own thresholds count there too.

### Security

- When a server redirects a request to another server, only headers such as the accepted formats go along: no sign-in, seat, cookie, key, source title or project id. Python's `urllib` sends them all. No case of it happening is known.

### Fixed

- In a Claude Code session with no terminal, every command now finds the practice of its conversation, as PREFLIGHT and POSTFLIGHT do since 1.20.5. The others acted on the folder they ran in, or on nothing: CHECK and the Sentinel ignored a person's own thresholds there, and the Sentinel read the calibration of `claude-code` instead of the practice's.
- The evaluator behind CHECK reads the practice's own calibration, in every session. It read that of `claude-code`, so its thresholds could be looser or tighter than the Sentinel's.
- `empirica sources-check` works in a practice's folder with no session on file (a plain shell, a scheduled job); it asked for a project id. When the store it opens and the place it runs in are not the same practice it stops and says so, and `--apply` runs only where the files are that practice's own.
- POSTFLIGHT notices when knowledge went up while the ability to act went down. It looked for the second before it had counted it, unless `do` came before `know` in the payload.

## [1.20.6] - 2026-12-25

### Highlights

- **Your mailbox in another organisation.** `empirica mailbox poll`, `show`, `reply` and `archive` can act as your own seat there with `--as-org`, for one command at a time and with the rights that seat has.
- **A backup is only called ready when it is there.** Setting up a practice asks the Forgejo server first, and says how to create a missing repository.
- **Persistent agents.** The docs, the help and the shared prompt now say "persistent agent" for the expert that works in a practice and carries on from one session to the next.

### Added

- `empirica mailbox poll`, `show`, `reply` and `archive` take `--as-org ORG`: act as your own seat in another organisation for that one command. The seat is looked up on Cortex, keeps the rights it has there, is named on stderr, and is never taken from a file or the environment. Another person's seat an admin granted you has to be named whole; without a seat there nothing is asked or sent.

### Changed

- The README, the guides, the reference pages, the skills, the shared system prompt, the command line's help and the cockpit's guide say "persistent agent" for the expert that works in a practice, where they said "practitioner". Technical names are unchanged: the `practitioner` command, columns, routes and files.

### Fixed

- `empirica provision-practice --forgejo-owner` no longer reports a backup when the repository does not exist. It asks the server first, wires nothing if there is no answer, says how to create the repository, and reports a first push that failed. Run from a session with work in progress, it also no longer changes the settings and pushes the notes of the calling practice instead of the new one.

## [1.20.5] - 2026-12-25

### Highlights

- **Work without a terminal is no longer blocked.** In a Claude Code session with no terminal (headless, a container) the Sentinel could not see the open transaction and refused the work. It now sees it, and the transaction closes properly.
- **Your sources stay yours.** Archiving a source can no longer archive another practice's source on Cortex when both stores hold the same id.
- **What you share and withdraw survives damage.** A damaged note costs only itself, and a rebuild never goes below what this machine already knew. `empirica doctor` now checks every artifact against its notes.
- **Messages without Cortex.** `/practice-mail` explains how practices on one machine write to each other through the local server.

### Added

- `/practice-mail`: how practices on one machine message each other without Cortex, through the local server. Session start names it there; it used to name two skills only Cortex's plugin has.

### Changed

- `empirica doctor` compares every artifact's visibility with what its notes say, names one that is open though its notes say it was withdrawn, and says when a rebuild would open one. It used to look only for an unfinished rebuild.
- Visibility, link, falsifier and lesson notes are read about 100 times faster, by doctor and by a rebuild (a few git processes for all of them instead of two for each). A damaged note costs that note only, and when git cannot read them at all a rebuild fails and says so.

### Fixed

- In a Claude Code session with no terminal (headless, a container, CI) PREFLIGHT wrote no transaction file, so the Sentinel refused the work, and POSTFLIGHT closed none. Both now find the practice by the conversation Claude Code names.
- A visibility note that is lost or cannot be read no longer changes a tag. A rebuild could reopen something withdrawn, and the next export could write a share as withdrawn; both now go by what this checkout last knew.
- Archiving a source no longer archives another practice's source on Cortex. Two stores can hold the same source id; a source is now archived there only when the practice's own catalogue has it, and running the command again retries an archive Cortex did not take.
- `empirica setup-claude-code` no longer keeps an old copy of a Cortex skill inside Empirica's plugin once Cortex's own plugin has it, so a session does not read old and new rules side by side.

## [1.20.4] - 2026-12-23

### Highlights

- **Your own work comes first.** The shared prompt no longer pushes practices to message each other: they write to a peer only when it changes what that peer does next, answer a question once, and keep results as shared artifacts. Session start puts waiting messages after your request.
- **Sessions start faster and hear their messages.** The message-alert step at session start took 3.4 seconds and now takes about 0.5. The inbox monitor starts when a listener is installed later, takes over when another stops, and is no longer asked for twice.
- **A leaked key is named before it leaves.** The repository's git hooks read the added lines of every commit and push for credentials, merges and binary files included, and name the place, never the value.
- **News from Empirica reaches people.** When you are signed in to Cortex, a session shows messages from Empirica you have not seen yet, as information and never as an instruction to the AI.

### Added

- `empirica/schemas/org_profile.schema.json` (0.1.0) and `empirica.core.org_profile`: the closed schema for what an organisation declares about itself (type, size, data location, roles, codebases, live systems, systems of record), with a published revision and SHA-256 so Cortex can vendor it.
- A secret scan in the repository's pre-commit and pre-push hooks (`empirica/core/security/secret_scan.py`): it reads only added lines, looks for credentials with a specific prefix and for a committed practice database, names the detector, file and line but never the value, and warns. A push is read commit by commit, merges and files git treats as binary included, against what that remote already has. `EMPIRICA_SECRET_SCAN=block` refuses, `0` skips. Run `make install-hooks` to get it.
- Docker images on GitHub's registry as well: `ghcr.io/empiricaai/empirica`, with the same tags and the same images as `nubaeon/empirica`, which stays.
- Session start shows a person the messages Empirica has published that they have not seen, when signed in to Cortex. `empirica mailbox archive ntc_…` marks one seen, for that person everywhere. The text is quoted as information, never as an instruction, with links only to getempirica.com; headless runs do not get it.
- `/unasked-gaps` (experimental): common sense for something wrong, missing or risky that nobody asked about. Three questions decide whether to fix it, flag it, ask first or leave it.

### Changed

- Practices put their own work before the mesh. The shared prompt tells them to message a peer only when it changes what that peer does next, to answer a question once, and to keep results and FYIs as shared artifacts; session start lists waiting messages as second to the person's request.

### Fixed

- The session's inbox monitor starts following when a listener is installed after the session began, and takes over when a Monitor armed by hand stops; before, it idled until a restart. (A listener installed as a system unit on WSL still needs a restart.)
- Session start no longer asks for a second inbox monitor when the plugin's own is only slow to come up, and no longer waits up to 3 seconds for it.
- `empirica listener off` leaves the plugin's inbox monitor running when it stops one armed by hand, and says what is lost when it does stop it.

## [1.20.3] - 2026-12-22

### Highlights

- **A shared body follows its file.** When the file behind a shared source changes, the text on Cortex is replaced (owner only), and the file's current hash is sent beside it so Cortex's screen can say a body is behind. Audio is kept up to the 50 MB cap; only video stays a pointer.
- **Shared sources sync by themselves, without publishing the backlog.** At session start `sources-reconcile --sync-bodies` replaces stale bodies, retries uploads that failed at share time and answers Cortex's request for a text. A source shared by the pre-November default, with no body, is never sent unasked.
- **A closed list of source types.** `source-add --source-type` takes one of 26 listed types (`doc` becomes `document`, `url` becomes `web`); an unknown spelling is refused with the list.

### Added

- `empirica sources-reconcile --sync-bodies [--limit N]`: the automatic path on its own, bounded per run, started detached by the SessionStart hook at most every 15 minutes and only in a practice that has a shared source on Cortex.
- `file_hashes` in `sources-reconcile` JSON (`would_send` on a dry run, `sent` and `failed` on `--apply`); `replace` on each entry of `bodies_would_push`.
- `empirica/data/source_types.py`: the list, the aliases and `normalize_source_type`.

### Changed

- A source shared by `source-add` or by a visibility change to shared is marked (`source_metadata.auto_body`) before its upload is tried, so a failed upload is retried.
- `--push-bodies` replaces a body Cortex holds that is older than the file, instead of failing with `409 hash_mismatch`.

## [1.20.2] - 2026-12-21

### Highlights

- **The cockpit builds itself from a profile.** `provision-practice --from-protocol FILE --cockpit-profile NAME` reads the protocol's new optional `cockpit` section (schema 0.5.0) and writes the profile: a window per tab, each practice started by `claude`, `codex` or `ecodex`. It requests a layout and carries no command, and never replaces an existing profile.
- **You can see what reached Cortex.** `sources-reconcile` reports, per shared source, whether Cortex lists it, holds its text, shows it at the scope it was shared at, and whether that text is older than the file. The `--push-bodies` dry run lists what it would send.
- **Onboarding data is published.** The preset and template catalogue is a hash-pinned JSON that Cortex and the Team app read, so the setup form cannot drift from core.

### Added

- Schema `workflow-protocol` 0.5.0 (revision 7): the closed `cockpit` section; a document that uses it must declare 0.5.0;
  0.3.0 and 0.4.0 documents stay valid.
- Markdown a practice writes inside a cockpit reaches the cockpit's docs pane (`cockpit-doc`), started as one detached child
  that the hook never waits for; `source-show --to pane` sends markdown there and never types into that pane.
- `sources-reconcile` JSON carries `reach` and, on a `--push-bodies` dry run, `bodies_would_push`, `bodies_not_sendable` and
  `bodies_pending_adoption`.
- `mesh tail --feed <name>` follows `~/.empirica/feeds/<name>.log`.
- A shared source's text goes to Cortex when it is shared; the backlog of earlier default-shared sources stays a reviewed run.

### Fixed

- `source-prompt.py` exited 1 for a payload whose `tool_input` was not an object; it returns 0 for every shape again.
- Session times: one parser reads the three stored conventions, every writer stores zoned UTC, a value without a zone is read as
  UTC, an unreadable time is unknown rather than now, and a duration is never negative.
- Sentinel: Tier-2 `empirica` verbs match whole words (`investigate` no longer admits `investigate-create-branch`); the
  remote confidence gate reads an uncertainty of exactly 0.0 as a value, not as missing.
- `listener off` reaps orphaned `mesh tail` followers; a request is answered only by the peer's own reply.
- `update-artifacts --project-id` shares another practice's source with its text (it read the wrong database and sent none).
- A catalogue answer that is not a list of rows reads as "not measured", not as an empty catalogue.
- A POST of a changed file's body is refused by Cortex with `hash_mismatch`; the push result names it.

### Tests

- About 40 tests that asserted source text or re-implemented the code under test now run it: goals, CHECK, falsifier ids,
  weave, calibration report, mailbox keys, listener catch-up, wake filters, egress guards, the plugin installer, the Sentinel's
  gate and ledger, and the body push. Unit tests can no longer reach the network.

## [1.20.1] - 2026-12-21

### Highlights

- **Practices waiting on each other are named.** `goals-ready --workload` shows one item, ranked first, when a peer's
  message awaits your reply while your own open request to it has had no reply. The proposal envelope carries
  `pending_since` and `waiting_s` for every target still owing.
- **Cortex's plugin installs from core.** `empirica skill-fetch --cortex --install-plugin` installs Cortex's skills and
  monitors as their own Claude Code plugin. Every file is checked against the manifest's sha256, monitor commands must be
  plain-read `empirica` calls on a local allowlist, a new or changed monitor needs `--approve-monitors`, and the plugin is
  swapped in whole or not at all.
- **A `people` visibility for sources.** A source can be shared with people of your org you name in Cortex; it syncs like
  `shared` and is never widened. A source you produced (`--praxic`) is marked `ai_generated` on Cortex.

### Added

- `source-show` lists to the phone carry local items with `--upload-once`, uploaded quietly so the list is the one
  notification; never with `--share-with`.
- The grounding card counts open falsifiers and dates the oldest (`falsifiers_open`, `falsifier_oldest_open_at`), counts
  only; `expertise` may be a list.
- `practice-context` rows carry the practice's declared `profile` and its `footprint`; the table shows the domain.
- `auth status --org-profile` reads the org profile Cortex serves; the onboarding interview uses it as context and never
  writes it.
- `register_local_plugin(name, version, folder)`: one registration for every plugin in the local marketplace; a person's
  disable sticks.

### Changed

- MCP pinning matches a tool to its server by the server key's prefix, refuses a tool two registered servers both prefix
  (look-alike or nested names: rename one), and reads the local servers of the folder a session started in.

### Fixed

- `project-bootstrap --depth minimal` no longer crashes (present since 1.19.2).
- The Sentinel's grounded-claims check strips the same whitespace as the CLI does.
- A `people` source is no longer read as local by `source-show`, archiving or the visibility notes.
- A declared `expertise` list reached the card only as a string.

## [1.20.0] - 2026-12-21

### Highlights

- **The session inbox is a plugin monitor.** In Claude Code CLI sessions the plugin runs `empirica mesh tail --here`:
  nothing to arm, no 30-minute expiry, one follower per practice per Claude process, and no replay of old log lines.
  VS Code, the SDK and `-p` runs still arm a Monitor.
- **Practice states.** `empirica practice state [<practice>] active|standby|dormant`: a dormant practice's listener holds
  its events until it is active again, and a headless run in it gets no bootstrap context.
- **An opt-in security seat.** `security-audit --seat on` asks before a package the repo does not depend on is installed
  or run, with what the registry says, and refuses a third-party MCP server registered in Claude Code whose registration
  changed, until it is approved again. Empirica itself has no MCP server.
- **`project-bootstrap` is lighter.** No Cortex call and no `workspace.db` write; the dependency graph only at
  `--depth full`; the post-compact re-ground uses `--depth moderate`.
- **40 commands and one alias are deprecated.** Each prints a notice from 1.20.0 and goes in 1.21.0; the upgrade guide
  lists them with their replacements.

### Added

- `empirica mesh tail <ai_id>` and `--here`: follow the wake log from its end, through rotation and truncation; `doctor`
  reports the followers it finds.
- `sessions-show --host-session <id>` lists every session a Claude Code conversation or codex thread ran, oldest first;
  `--current` shows this process's host identity. `session-create --host-session-id` records it, and the hooks pass it.
- `grounding-export --push` sends the practice's state card to Cortex; each practice's listener sends it after a new
  POSTFLIGHT. The card carries the `profile` declared in `.empirica/project.yaml` (description, domain, tags, expertise).
- On WSL2 hosts whose user bus WSLg hides, `listener on` installs a system unit that runs as the person, or prints the
  one privileged command that does.
- `setup-claude-code` registers the machine's harness with Cortex, best effort.
- `auth connectors --org <team>` names the team a connector signs as on a machine signed in to several.
- The `/autonomous-run` skill: how a practice works through its goals without stopping to wait.

### Changed

- PREFLIGHT's look back at the previous transaction reads this conversation's, not another pane's.
- POSTFLIGHT's copy into the shared learnings store takes only shared or public, unresolved findings; local and resolved
  ones were being copied.
- `mailbox send --output json` answers a send that did not happen with `{ok: false, error}` on stdout.
- `identity-create` no longer suggests `checkpoint-sign`, `checkpoint-verify` and `identity-export`, which go in 1.21.0.

### Fixed

- A resumed session never binds another conversation's, another pane's or a vanished session. The last resume fallback,
  which could never match, is gone, and with it a CLI start on every new conversation.
- A transient `ImportError` from `qdrant_client` (two threads importing it at once) no longer turns semantic search off
  for the rest of a long-running process; only "not installed" is cached.
- The plugin monitor's follower: a line appended during a log rotation is not lost, a lock released under a starting
  follower is not kept, and the session-start hook waits long enough for a slow-starting follower before offering an arm.
- The grounding card is pushed once, not every heartbeat, for a practice with no POSTFLIGHT yet, and a failed push waits
  15 minutes before asking again.
- `practice state dormant` sets this practice's state (it was read as a practice named "dormant").
- Re-scoping a connector with `--org` needs a valid sign-in for that team.
- The usage census counts `bin/empirica` without a leading slash, quoted paths and backtick calls.
- A listener plist that cannot be parsed is kept as a backup and named; a reinstall carries the legacy unit's
  environment before purging it.
- The CLI reference marks optional positional arguments as optional.

The upgrade guide is [docs/guides/UPGRADE_TO_1.20.md](docs/guides/UPGRADE_TO_1.20.md).

## [1.19.2] - 2026-12-16

### Highlights

- **`auth token` says which team it picked.** On a machine signed in to several teams, `auth token` with no `--org`
  now names on stderr the team whose token it printed and the others it holds. A consulting seat's updater had fetched
  another org's roster this way and shipped it without any failure. stdout is still the bare token.
- **The legacy project types are retired for good.** `software`, `product`, `application`, `feature` and
  `documentation` are no longer types, one release after migration 086 converted them. A store that
  still holds one is converted when next opened; a `project.yaml` keeps its value until `project-update --type` sets one.

### Changed

- `auth token` without `--org`, with several teams signed in: a note on stderr naming the team chosen and the others;
  `--output json` carries `other_teams`. `--headers` stays silent.
- Legacy project types are refused as input everywhere (including `workspace-list --type`) and calibrate as `default`.
- The eat-the-broccoli skill gains an "Ambient principal" pattern: a request made for one identity but signed with the
  default credential.

### Fixed

- `project-register --reconcile` now says to run `project-embed` afterwards, not `rebuild --qdrant`, which imported git
  notes and reverted the re-key; it names what to re-embed and what stays under the old id (episodic, epistemics, calibration).
- The workspace API reference listed `product`, `application`, `feature` and `documentation` as current types.

## [1.19.1] - 2026-12-16

### Highlights

- **The API reference cannot drift again.** Its "Verified API surface" said it was generated from source, but the
  generator had run once and never again, so 1.19.0 shipped `save_goal` without the two parameters it had gained.
  `release.py --docs` now regenerates it every release, and the release refuses a surface that differs from source.
- **WSL2 says what is wrong with the listener.** Where systemd runs but its user bus is not reachable from the session
  (WSLg can mount over `/run/user/<uid>`, in an ssh session for example), core said "Linux/WSL2 needs systemd-user",
  which reads as "turn systemd on". It now says which of the three cases it is, and not to restart the user manager.

### Fixed

- `history-import` reports rows a practice still holds under the old project id (a practice re-keyed in place over its
  old store): they were kept rather than copied, so a move looked done while all its history stayed on the old id. The
  warning says how to start on a fresh store.
- POSTFLIGHT: an unreadable goal-criteria store raises a warning instead of reading as "no criteria".
- `skill-fetch --cortex`: a name that is both a skill and a prompt layer needs `--kind skill|prompt` (the layer silently
  won); `--url`, `--file` and `--tags` are refused with `--cortex` and `--kind` without it, instead of being ignored.
- Goal status history: a goal command stamps its transaction only on the status change it made, so another process
  changing the same goal at the same moment keeps its own.
- Statusline: right after a compaction, a goal carried over from the earlier session shows the completion last measured
  there instead of 0.0.

### Changed

- The pre-publish skill's docs step is a docs review with its own reviewer: the code's docs for what changed, then a
  search of docs, skills and prompts for the old behaviour's words, revising or archiving what the release made wrong.

## [1.19.0] - 2026-12-16

### Highlights

- **Work survives a compaction.** A session is a compaction boundary, not a unit of work. The statusline's goal,
  PREFLIGHT's look back at the previous transaction, POSTFLIGHT's goal criteria, intent gaps, `blindspot-scan`, the
  snapshot and the bootstrap's open work now reach the practice's work from earlier sessions.
- **Goals keep their history.** Every creation, status change and archive of a goal is recorded, whoever makes it, with
  the transaction that made it when a goal command did.

### Added

- **`skill-fetch --cortex`** reads what Cortex serves this seat, with the sign-in from `auth login`, and writes nothing:
  without `--name`, the catalogue (skills with their fetch path, prompt layers with version and sha256, `--harness` to
  pick a harness's catalogue); with `--name`, one skill's SKILL.md or one prompt layer's markdown with its version. Any
  failure prints `{"ok": false, "error": ...}` and exits 1, so a harness can fall back to its cache.
- **Goal status history** (migration 087): a `goal_status_events` table written by triggers on `goals`. `goals-complete`,
  `goals-mark-stale`, `goals-activate`, `goals-reopen`, `goals-create` and `resolve-artifacts` stamp the transaction onto
  exactly the rows their change wrote; a change from any other writer keeps no transaction rather than a guessed one.
  History starts at the upgrade: none is invented for existing goals.

### Changed

- **POSTFLIGHT scores the success criteria of the goals in play.** This session's goals, plus the practice's goals in
  progress that the transaction named in PREFLIGHT's `goal_ids`, created, or worked a task on. A transaction's commits
  and test results no longer mark criteria on goals it did not touch.
- **PREFLIGHT's look back stays fast on a long history** (migration 088 adds two indexes on `reflexes`): on a store
  with 4,000 POSTFLIGHTs the turn average went from 43 ms to under 1 ms.

### Fixed

- `goals-complete --create-handoff` failed on every call; it now writes the handoff for the current session.
  `--run-postflight` says what to run instead of failing silently.
- `assess-state --session-id` answers not found (exit 1) for a session that does not exist, instead of
  `has_session: true`; a short id or an alias resolves as it does for `sessions-show`.
- `goals-create --project-id` keeps the target practice on the goal, so the practice-wide reads see it; a goal created
  `planned` or `blocked` records that as its first status.

### Removed

- `efficiency-report --session-id`, deprecated in 1.18.0: its token-savings report had no writer since then.
  `efficiency-report` is the usage census.

## [1.18.10] - 2026-12-15

### Highlights

- **`goals-ready` answers what to do next, out of the box.** Plain `goals-ready` now shows the ranked workload; the optional beads view moves behind `--beads`.

### Changed

- **`goals-ready` shows the ranked workload by default.** It was the beads integration: it ran `bd` (5 seconds on a
  busy machine) and answered "BEADS not available" wherever bd is not installed. `goals-ready --beads` gives the beads
  view with its thresholds; `--workload` keeps working.
- **Compliance references corrected.** EU AI Act cybersecurity is Art. 15(5) and robustness Art. 15(4); release and
  repository traceability map to Annex IV points 1(c) and 6; the GDPR Art. 22(3) row names its actual safeguards.

### Fixed

- The cockpit's confirmation menu (update, Claude, restart sessions) no longer holds a background process for ten
  seconds on every confirm.
- Test suite: eight command-contract checks that could never run now do; eight duplicate source-text tests are removed and
  eleven rewritten to check behaviour; the slowest tests are faster.

## [1.18.9] - 2026-12-13

### Highlights

- **The old project types are retired.** Projects still typed `software`, `product`, `application` or `feature` become unclassified and keep the old name as a tag; `documentation` becomes `content`. Each practice converts its own projects at its next start.

### Changed

- **Legacy project types retired (migration 086).** Most of these rows read `product` only because it was the old
  default. The four types with no single successor become unclassified, tagged `legacy-type:<name>` so nothing is lost and
  the project can be re-typed with `project-update --type`; `documentation` becomes `content`. The machine-wide project registry
  converts by the same rule when it is opened, and `project-update` retires a legacy type it reads from `project.yaml`. The old names
  will stop being accepted on read in a later release.
- The two positioning essays in `docs/architecture/` describe what Empirica does today and mark their figures as estimates.

### Fixed

- A process owned by another user is read as alive, not dead.
- POSTFLIGHT sends a large artifact graph to Cortex in batches, instead of losing every edge past SQLite's variable limit.
- Unreadable sentinel settings, artifact-graph gate settings, notify status and listener health files now say so instead
  of quietly falling back; the server's profile sync reports unknown counts, not zeros, when its report cannot be read.
- The signaling API reference no longer says four vectors are inverted; only uncertainty is.

## [1.18.8] - 2026-12-12

### Highlights

- **A check that did not run no longer reads as a pass.** Security scans, the dependency audit and a dozen quieter places that used to turn a failure into a clean-looking answer now say they could not tell.

### Added

- **Read the practice's mail in the cockpit.** `I` (a key and a menu item) opens the messages sent to this practice, newest
  first, new ones marked. A note you have opened leaves the mail count; requests still count until they are answered.
  Your reads are kept apart from the AI's, so the count may grow once after the upgrade with notes the AI had read and you
  had not. A running cockpit gets the key after `empirica cockpit launch`.

### Fixed

- **Security scans and the dependency audit never pass when they did not run.** A crashed semgrep or trufflehog scan, or a
  pip-audit that is missing, timed out or printed nothing, read as "pass". `compliance-report` now marks such a scan
  unavailable, and `security-audit` says the audit did not run and exits 2.
- **Failures that looked like answers now say so:** a failed edge count no longer reads as "0 declared edges" or blocks
  CHECK; `blindspot-scan` gives no verdict when its scan failed; a skipped compliance check is no longer graded as a pass;
  an unreadable `notify.yaml` is reported by `doctor` instead of silently sending every alert to stdout; `sources-check`
  names the parts it could not read; `sync-status`, `sync-push --dry-run` and `sync-pull` say when the note refs could not
  be listed instead of counting zero; a subagent transcript list that could not be read is said, not treated as capture off.
- **One check for commands named in prompts and skills.** The two checks had drifted apart; the remaining one now also
  catches a command at the very end of an inline code span.

### Changed

- Upgrade guides older than 1.18 moved to `docs/archive/guides`.
- The test suite keeps temporary folders only for failed tests.

## [1.18.7] - 2026-12-11

### Highlights

- **Nothing reaches Cortex by default:** an artifact written without a visibility is now local, in the database as well as in the code, and rows that were already shared stay shared.

### Fixed

- **Visibility defaults to `local` in the database.** Eight artifact tables defaulted the column to `shared` while the
  code's default is `local`, so an insert that left it out went to Cortex at the next POSTFLIGHT. Migration 085 changes
  the default after storing the current value of every existing row, so a row written before the column existed keeps
  `shared`; the writers that left it out now name `local` themselves.
- **A local server says "not available here" for five more routes.** Sending to a phone, the upload behind it, the org
  map, changing a shared source and listing a practice's sources answer 501 with the missing capability instead of
  "not found", and `source-show`, the visibility update and `provision-practice` say which capability is missing.
- **One listener per practice.** When a session could not reach the user session bus, the check for the listener service
  said "not running" and session start set up a second listener beside it. The service is now recognised from the
  process's own unit.
- **The cockpit counts only your listeners** on a machine several people use.
- **A subagent no longer overwrites or deletes the parent session's active-work record.**

## [1.18.6] - 2026-12-11

### Highlights

- **The practitioner manages the graph when subagents work in parallel:** a subagent's transcript becomes a source to triage, not a pile of half-sentences logged as findings, and each practice chooses how strictly that is held.

### Added

- **`subagents: {capture: off | listed | held}`** in `.empirica/project.yaml` (default `listed`). The SubagentStop hook
  registers each transcript as a local source of type `subagent_transcript` instead of writing findings. `listed`:
  POSTFLIGHT lists the transaction's untriaged transcripts. `held`: POSTFLIGHT refuses until each is triaged
  (`source-update --review`) or exempted with a reason. `off`: nothing is registered.
- The brief for delegated agents asks for typed candidates (finding, unknown, assumption or dead end; confirmed or
  plausible, with evidence) and leaves logging to the practitioner. `graph-harvest` reads subagent transcripts as
  conversations.

### Fixed

- A failed Cortex sync at session start or end is reported instead of passing silently.
- `sources-reconcile` fails with the reason when it could not reach Cortex, instead of reporting success.

### Forecast

- Graded at this release: "sources travel in groups and from outside the practice" shipped; "searched findings name
  their source where a practice asks for it" missed (17% against the 25% predicted).

## [1.18.5] - 2026-12-11

### Highlights

- **A seat keeps its wake settings through updates:** reinstalling the listener service no longer drops the environment a seat added to it (on macOS, every ecosystem update stopped the wake service).
- **Several sources in one message:** `source-show A B C --to phone` (or `--share-with`) sends one notification whose link opens a list, all or nothing.

### Added

- **`source-show` with several refs** sends them as one list message to the phone or another seat, up to 20. If any item
  cannot go (unknown, local, or refused by Cortex), nothing is sent and the reply names it. The pane and the browser
  stay one item at a time; a local item goes alone with `--upload-once`.

### Changed

- A finding becomes a new searchable fact when it is logged only at impact 0.5 or more; lower-impact findings still
  confirm an existing fact and are indexed at the next `project-embed`.

### Fixed

- Reinstalling the listener service keeps the environment a seat added: on macOS the plist's variables (with its own
  PATH entries first), on Linux the unit's `Environment=` and `EnvironmentFile=` lines.
- `source-add --visibility shared` says when Cortex did not register the source, instead of reporting it shared.

## [1.18.4] - 2026-12-10

### Highlights

- **One ranked workload list:** `goals-ready --workload` ranks everything that asks a practice for an action (goals, tasks, messages awaiting a reply, due items, unknowns and assumptions blocking a goal, open falsifiers, notes, decisions to grade, sources to review), each with a suggested action: do now, ask, close or later. Session start and compaction show its top items.
- **Session start and compaction carry what the AI acts on:** the work to resume first, then what is known about it, with less static text.
- **Fixed after compaction:** a closed transaction was shown as still open.

### Added

- **`goals-ready --workload`** (`--no-mail` skips the mailbox). Nothing is closed for you: "close" and "ask" are
  suggestions. Ungraded decisions come five at a time, the most retrieved first. The ranking is one module Cortex uses
  unchanged, checked against a shared set of cases.
- **The workload at session start and after compaction:** items due or ready to close first, then goals in progress,
  then at most two "still wanted?" questions. After compaction the relevance-ranked context about the work and the
  bootstrap breadcrumbs follow it.

### Changed

- The listener-arming instructions at session start are about half as long; the reaction protocol lives in the mesh
  skills they ask you to load. Pending mesh mail shows as a count and three titles. Calibration's known-bad
  exclusions are one line.
- The always-loaded instructions: every name an agent acts on (a command, flag, column, field, tool, package, URL, id)
  comes from a source read in the session, never from memory, and an Empirica command runs one per statement with its
  payload as JSON on stdin. The brief for delegated agents carries the first rule too.
- A finding is "current" until it is resolved; "unresolved" is kept for unknowns and assumptions.
- The eat-the-broccoli skill gains five patterns: four ecodex mined from its own mistakes ("verification scope recalled,
  not read", "second constructor", "expected output captured in a degraded environment", "containment tested on
  content only") and one from core's ("replaced by its weakest sample").

### Fixed

- After compaction, a transaction already closed was shown as still open, with advice to continue in it.
- Outside a transaction, a command line holding a read-only empirica command (35 of them, `goals-ready` and `doctor`
  among them) was refused when piped or chained: discipline mode kept its own list of reads, which had drifted from
  the Sentinel's. It now derives that list, and a test keeps them together.
- The routing advice and pointers the prompt hook adds now reach the model under ecodex too; they were sent in a shape
  it does not read.
- `release.py --verify` waits out PyPI's CDN before calling a channel missing, and names republishing only when PyPI
  itself lacks the version; a check that could not look is reported as unknown.
- `TRIGGER_MODEL.md` describes the session Monitor's 30-minute deadline, the re-arm and the catch-up poll.

## [1.18.3] - 2026-12-10

A patch release that came out of Empirica's own records. Three practices' logged mistakes and dead ends were grouped into
classes of error, and the largest classes were turned into guards at the point where the error happens.

### Highlights

- **Found by Empirica in its own records:** three practices' logged mistakes and dead ends were grouped into classes of error, and the largest became the guards below, each tested on the near misses it must not catch.
- **Wrong names get the nearest right ones:** an unknown command or flag answers with the closest real ones, a removed flag names its replacement, and after a "no such column"-style error the AI is told to read the real names before guessing again.
- **Checks run at commit time:** a pre-commit hook runs ruff, the format check and pyright on what is staged, so a command chain can no longer lose a failing check.
- **A stored Cortex token goes only to the host it was issued for.**
- **`--output json` answers JSON even when a command fails.**

### Security

- A stored Cortex token is sent only to the host it was issued for. A `--cortex-url` naming another host, or any host
  when none is recorded beside the token, gets no token.

### Added

- **Did-you-mean for commands and flags.** `goals-lsit` answers "did you mean goals-list"; `--stauts` answers
  `--status`, also for nested commands (`mailbox reply --comit-sha`). A flag recorded as removed names its replacement.
- **Nudges after a failed tool call.** After an error naming something that does not exist (a column, a flag, a
  command), the AI is told to read the real names (`--help`, `--schema`, `PRAGMA table_info`). After `jq` fails to
  parse the output of a command that merged stderr into it (`2>&1 | jq`), it is told to pipe stdout alone.
- **A pre-commit hook**, installed by `make install-hooks` beside the pre-push hook: ruff and the format check on each
  staged file as staged, pyright, and the generated-doc checks when a skill, migration or schema module is staged.
- **`project-register --confirm-near-name`** registers, on purpose, a name Cortex refused as too close to one you
  already hold.
- POSTFLIGHT records the source exemptions it accepted, with their reasons.
- The Sentinel treats the records (CRM) server's read tools as reads under the coming `empirica-records` connector name
  as well as `empirica-crm`.
- The eat-the-broccoli skill gains patterns from this work, among them "confidently wrong name".

### Fixed

- **Under `--output json`, a failing command answers `{"ok": false, "error": ...}`** instead of a human error line on
  stdout. The contract test that should have caught this skipped such output; it now fails on it.
- **Cortex's lookalike-name refusal is a refusal.** `project-register`, `projects sync` and mesh connect read it as
  "already registered" and reported success while nothing was registered.
- `mailbox reply --result shipped` refuses a commit that is in this repository but on no remote branch, which the
  peer could not fetch.
- Sign-in pages titled "Sign in to …" or "Log in or sign up" are recognised again and not kept as snapshots, and
  titles such as "Auto-Login" are not mistaken for one.
- A git fixture or submodule inside a practice no longer counts as the practice's root when deciding whether a new
  file is a deliverable.

### Removed

- The JSON copy of each checkpoint under `.empirica_reflex_logs/checkpoints/`. The database holds every checkpoint, and
  the folder can be deleted.

## [1.18.2] - 2026-12-09

### Added

- **Web pages as sources.** POSTFLIGHT lists the web pages the transaction fetched that look like sources: a page a
  later finding or decision names comes first. Each candidate comes with one call that registers the page and links
  it. `--cite-url <url>` alone cites a page. A public page gives its title and a snapshot of what it said that day,
  kept under `.empirica/sources/web/` (never committed), and is registered shared. A private address, a link carrying
  a token, or a sign-in page is cited without a snapshot. `sources.web_candidates` in `.empirica/project.yaml` sets
  how many candidates to list.
- **A source's importance and relevance.** Importance is set by a person: core, supporting or peripheral. The AI
  predicts it at registration (`source-add --importance`), and the gardening pass asks about up to four folder groups
  at a time. Relevance is measured as active, dormant or unused over 90 days, from citations, reads, opens and open
  goals. `sources-check` names the groups to ask, the most-cited sources nobody has reviewed, and archive candidates:
  sources confirmed peripheral and unused for 90 days.
- **Sources belong to goals and to one practice.** A new source is tied to the goal it was added for. Past ones are
  back-filled from their transaction with `sources-check --apply` and marked inferred. A file in another practice's
  repository points at that practice's own source, `practice://<owner>/<id>`. If the owner keeps it local, only its
  title, owner and path show.
- **Bibliographies.** `sources-map --bibliography --goal-id <id>` or `--document <path>` prints numbered entries with
  title, address, date read and snapshot hash, ready to paste into a deliverable.
- **Keeping sources fresh.** `sources-check` shows where a missing file went and lists sources whose file changed.
  It suggests addresses for sources recorded by title only, and lists web pages a practice keeps reading without
  registering them. `--apply` re-points the certain moves, refreshes changed sources, and re-sends a body only where
  Cortex already holds one.
- **Reviews and deletion on request.** `source-update --review valid|stale|superseded|irrelevant` records that a person
  read the source. `--delete-snapshot --reason` removes a snapshot a client asked not to keep, while the citation and
  an audit entry stay.
- **Documents that arrive by shell.** POSTFLIGHT lists documents added by `cp`, `mv`, `git mv` or a commit during the
  transaction that are not registered, with the command for each. A moved source gets a re-point.

### Changed

- **A check is not a review.** `sources-check` records when it checked each source (`last_checked_at`,
  `check_verdict`). It no longer marks every source whose file exists as reviewed. Migrations 082 and 084 move the old
  stamps out of the review fields.

### Fixed

- `practice-context --ai-id <name>` says which other seats share the name, each with its full address. Showing only
  your own seat misled a send.
- A source outside the practice opens when this machine added it and its path has no hidden folder. A Cortex link and
  a folder say what they are.

## [1.18.1] - 2026-12-07

### Added

- **Held citations, a per-practice setting, off by default.** With `sources: {citations: held}` in
  `.empirica/project.yaml`, POSTFLIGHT refuses while a finding, unknown, assumption, decision, dead end or mistake
  tagged as coming from a search names no source; link one, or exempt it with a reason. A prompt alone did not move
  citing (0 of 17 search-tagged findings cited a source after it shipped).
- **A guide to working with the AI as a pair programmer.** [Working together](docs/human/end-users/WORKING_TOGETHER.md)
  explains how to talk with an Empirica AI rather than give it orders, and why that changes outcomes. The README's "How You Use It" now shows such
  an exchange.

### Fixed

- **Archiving a source updates Cortex correctly.** It uses the id Cortex knows it under, and keeps the Cortex entry
  while another local source still uses it; a local source sends nothing, and a shared one Cortex never received is
  not reported as a failure.
- `plugin-sync` keeps its record of installed skills current, so a skill retired later is still removed; `-hv`
  before a removed command shows help.
- The guides index lists every guide, with the upgrade guides first; command counts in the README and ARCHITECTURE
  follow the 1.18.0 removals.

## [1.18.0] - 2026-12-06

A release that removes, and adds no behaviour. Everything below printed a deprecation notice for at least one 1.17
release. The [upgrade guide](docs/guides/UPGRADE_TO_1.18.md) maps each name to its replacement.

### Removed

- **28 command aliases** nobody used in a 30-day census, among them `bootstrap`/`pb`, `sc`, `sl`, `sr`, `pre`, `post`,
  `fl`, `ul`, `de`, the singular `goal-*` task and list aliases, `msg-*` and `mi`/`mr`/`ms`, `session-show/-resume/-export`
  and `tx-adopt`. The aliases people use (`gc`, `gl`, `goal-create`, `goal-complete`, `preflight`, `postflight`,
  `session-list`) stay.
- **Five commands:** `goals-get-stale` and `goals-refresh` (the stale status they served was removed earlier),
  `mco-load`, `log-token-saving` and `engagement-walk` (unused), with the code behind them.
- **Four flags that were aliases or no-ops:** `check --remaining-unknowns` (use `--unknowns`), `postflight-submit
  --changes` (`--reasoning`), `checkpoint-load --format` (`--output`), `delete-artifacts --dry-run` (a dry run is the
  default).
- **Two skills:** `/message-cleanup` (its loop runs the command) and `/services-audit-cron` (scheduling lives in
  `/services-auditor`).
- The trajectory search function of the Python API (use `empirica project-search`, or `search_epistemics` in Python; the upgrade guide names it).

Every removed name is recorded, and a test fails if one comes back.

### Deprecated

- `efficiency-report --session-id`: its token-savings report has had no writer since 1.18.0 and goes in 1.19.0.

### Added

- **The roadmap is forecast again:** What's Coming shows five predictions for the 1.18 line and 1.19, each with its
  confidence, the evidence behind it and what would prove it wrong.

## [1.17.23] - 2026-12-06

### Added

- **`empirica auth login --remote` shows key hints in a terminal.** `c` copies the link to your clipboard (OSC 52, so
  it reaches the machine you sit at through ssh and tmux), Enter pastes the code, `q` cancels. A paste is read whole,
  however many bursts it arrives in; without a terminal the plain prompt is unchanged.

### Fixed

- **Sessions record their practitioner again.** The Claude conversation id now comes from `CLAUDE_CODE_SESSION_ID`
  inside that conversation's processes (the TTY file could be stale or empty), so the practitioner statusline view
  counts; a tmux pane that merely inherited the variable is not attributed to the conversation.
- Source pipeline: a PDF is recognised by its contents (and an svg or html behind a pdf address is never embedded);
  the produced-documents record survives parallel tool calls through a trim; the artifact link chosen from a publish
  result is the artifact's own; the provenance nudge reads JSON-config input; POSTFLIGHT source nodes work with any
  row type; a Cortex catalogue longer than one page is treated as unknown instead of complete.
- When several local sources share one Cortex entry, Cortex shows the most open visibility any of them holds, so moving
  one to local never hides another that is still shared.

## [1.17.22] - 2026-12-05

### Added

- **Artifacts cite what they came from, and documents you produce become sources.** A hook records what a
  conversation reads and produces. A log command tagged `--epistemic-source search`, or citing something in its text,
  without `--source`/`--cite` now prompts on stderr with the latest reads as ready `--cite` values. Writing a document,
  publishing a Claude artifact or creating a Claude Doc prints the `source-add ... --praxic` command, and POSTFLIGHT
  refuses while a produced document is neither registered nor listed under `source_exemptions` with a reason. Logging
  is never blocked.
- **`source-show --to pane` puts each type where it reads best.** Markdown, code and tables open with glow or bat in a
  free shell pane of the current tmux window; images, PDFs and links go to the cockpit's artifacts tab. Nothing derived
  from the item is typed into a shell.
- **Sources render formatted.** The browser page renders markdown, highlights code, shows CSV and TSV as tables and
  indents JSON; source content never runs script.
- **`source-show --share-with <org.tenant.practice>`** sends a shared item to another person as a one-item 24-hour
  link resting on your access, and **`--cited`** opens the source an artifact cites.

### Changed

- **A local item is refused for the phone by default.** It never leaves the machine unasked; the answer suggests
  promoting it to shared, and for private material `--upload-once` sends a copy for you alone (deleted after 24 hours).
  `--to auto` keeps a local item on this machine.
- The browser page is written to `~/Downloads/empirica-show/` (snap browsers cannot read hidden folders), with media
  embedded in the page.

### Fixed

- **Sources and Cortex stay in step:** a visibility change reaches Cortex (a source moved back to local no longer stays
  shared there), registration keeps the id Cortex answers with, POSTFLIGHT no longer creates a second catalogue entry
  for a cited source, every file source gets its content identity however it was added, a shared source's file is
  pushed before its phone link when Cortex lacks it, and only repo-relative paths are ever sent.
- **Showing sources:** a missing file says whether it was deleted, is outside the practice or never had a path (and is
  never sent as an empty stub); `file://` addresses resolve; text cut mid-character or not UTF-8 still shows; the pane
  keeps the title on screen; phone uploads check size first and allow slow connections more time; non-ASCII titles
  reach Cortex.
- The listener wakes named sessions: the input-box rule may carry the session name (named panes were never woken).
- The session-end Cortex sync keeps the project id on an older core; statusline practitioner counts show `?` instead
  of a clean 0 when no session belongs to the practitioner.
- **Security:** `filelock>=4.3.0` in the `api` extra (30 advisories published 2026-12-05; it arrives through fastembed).
- The source-prompt hook costs about 23 ms per matched tool call (was 52 ms), keeps every produced document until
  POSTFLIGHT, and matches registered paths by whole path parts.

## [1.17.21] - 2026-12-03

Changes how a team practice works for every member: after upgrading, each member runs `empirica project-register` in their clone and commits the `owners` entry it writes.

### Changed

- **Every member of a team practice owns their own copy of it**, replacing 1.17.19's join. A repo whose tracked `.empirica/project.yaml` says `seats: per-clone` records each member's copy in `owners: {<tenant_slug>: <project_id>}`, and each clone's untracked `project.local.yaml` keeps its `tenant_slug` and `own_copy_id` (a git worktree reads the main clone's). A clone acts only as its own copy: its `owners` entry, else its `own_copy_id`, else nothing. A team practice without either reads its top-level id, as before.
- **`empirica project-register` settles a member's copy with Cortex.** In a clone with no `owners` entry it posts the tracked id under your sign-in: if Cortex registers it, it is yours; if Cortex refuses it, a new id is minted and registered (or your existing copy, if you already have one). It needs a team Cortex sign-in, the team's `org_id` in the tracked file, and a sign-in tenant equal to your `tenant_slug`, and it refuses inside an open transaction unless `--force` is passed. A refusal records nothing. The `owners` entry is a one-line edit: commit it.
- **Your earlier work in the clone moves to your copy**, by provenance: only rows from this clone's own sessions, including sessions left unbound and artifacts filed as unresolved while it had no copy. Rows synced in from other members never move.
- **An owner conflict no longer joins another member's project.** The hint points to `empirica setup-claude-code --shared-repo` for a team practice, or to forking with `empirica project-init --force --project-id <new uuid>`. `empirica mesh connect` stops at the conflict instead of importing into another member's copy.
- **In a team practice, `project-register --reconcile` is not used**; `project-init` refuses `--project-id`, refuses while your copy is not recorded, and refuses a `project.yaml` that does not parse; a `project.yaml` that does not parse (merge conflict markers, say) makes the clone act as no project until it is fixed; `--project-id <practice name>` and `projects-unregister` without an id name your own copy. `setup-claude-code --shared-repo` records no owner, and setup never writes `org_id` into a team practice: the owner sets it and commits it. A session bound before the `owners` map arrived is corrected to your own copy, or to nothing.
- **Visibility notes are on by default.** Each artifact's sharing state is written as git notes, so a withdrawal travels between machines; `EMPIRICA_VISIBILITY_NOTES=0` turns them off.
- **A newly provisioned practice adopts Cortex's id when registration diverges**: `provision-practice` registers a practice it has just created with `--reconcile`. An already registered practice is not re-keyed automatically.
- **The pre-push hook runs the full test suite.** After ruff and pyright on the changed files, it refuses untracked `.py` files under `empirica/` or `tests/`, uncommitted changes, and pushing anything other than the checked-out commit, then runs the non-integration suite. `EMPIRICA_PREPUSH_SUITE=0` skips the suite (the release's publish step sets it). `release.py --prepare` refuses when the installed hook is missing or differs from the tracked one: run `make install-hooks`.
- **PostgreSQL is refused at start** with a plain message instead of failing on the first write. Its schema is built
  from the schema modules only (migrations run on SQLite) and was 7 tables and 78 columns behind; nothing used it.
  SQLite is the supported store; the adapter stays for a future hosted practice.

### Added

- **`empirica source-show <id>` shows one source or artifact where you are.** `--to pane` renders it in the cockpit's
  artifacts pane (`--create-pane` opens one), `--to browser` opens a page only you can read, and `--to phone` sends it
  through Cortex: one notification whose link opens a read-only view for 24 hours, with no sign-in. `--to auto` (the
  default) uses the pane when you are at the machine, the browser when no pane runs, and the phone when you are away.
  The pane and the browser read this machine only, so local items show there; the phone needs Cortex and a shared
  item. `--query "words"` finds it by what you remember of its title: a clear best match is shown, otherwise the
  candidates come back most likely first, for one question. The `/source-show` skill maps what you say to the flags,
  and the same text serves seats that have only the Cortex connector. `empirica.core.source_display.display_class` decides
  how each item is shown, and Cortex's phone view uses the same function.
- **`sources-reconcile --push-bodies` sends bodies up to 50 MB**, Cortex's own cap (was 1 MiB). Audio and video stay
  pointers, and a 413 from Cortex lowers the cap for the rest of the run. `EMPIRICA_SMALL_BODY_THRESHOLD` still overrides.
- **`empirica provision-practice --from-org-map`** sets up the practices your org map on Cortex gives you. That is your
  own functions' practices and the org's shared practices. Template, harness and repository come from the map, and
  predicted practices and cloud seats are skipped and listed.
- **The statusline can count only your own work.** Sessions record their practitioner (the Claude conversation). `statusline: {counts: practitioner}` in `.empirica/project.yaml` counts open goals, unknowns and assumptions from this practitioner's sessions only; the default, `practice`, counts everyone's.
- **Goals can be attached to a CRM engagement after creation**: `update-artifacts` sets `engagement_id` on a goal (an empty value detaches it, and a rebuild from notes keeps it), and `goals-list --engagement-id` lists one engagement's goals.

### Fixed

- **`goals-create --status` applies when the goal comes from a config file or stdin**, and wins over the JSON's `status`; `blocked` is now saved instead of dropped, and an unknown status in the JSON is refused before anything is saved.
- **`empirica serve-service install` refuses without the `[api]` extra** and prints the install command, instead of writing a service that could never start.
- **`empirica project-bootstrap` outside a Claude Code session reads the practice's own `.empirica/project.yaml`**, from the working directory up to the git root, before trying the git remote.
- **`empirica doctor` no longer crashes on a parent directory it cannot read** (another account's home on a shared server).
- **The Sentinel's plan check reads further back in a long turn**, so a goal created early in a turn still makes the
  turn plan-shaped, instead of falling back to the small-act budget once the transcript grows past its window.
- **The Sentinel's plan-request matcher was measured on 240 real prompts**: requests that start real work (build,
  refactor, ship, release, migrate, continue, go ahead) now count as plan-shaped. Before, it caught 3 of 66 planned prompts.
- **The Sentinel's goal-work detector closes its remaining rare misses**: goal commands run through another tool
  (`tmux send-keys`, `pwsh -c`, `nix-shell --run`, `git rebase --exec`), a quoted verb name, or a script written from
  stdin and then run. Inert quoted mentions stay free.

## [1.17.20] - 2026-11-26

### Added

- **`empirica history-import --from <old practice>` copies your local history into the practice you are in**, for someone who moved into a shared practice and left artifacts and calibration behind. It copies, never moves: artifacts (findings, unknowns, dead ends, mistakes, assumptions, decisions, sources, goals and their parts) go by the old project, whoever wrote them; sessions, transactions and calibration go only for the old practitioner's own sessions, so other practitioners who wrote into the same store keep theirs. Project and practitioner ids are rewritten, artifact ids are kept, a row already here is kept, and a re-run adds nothing. It previews by default with exact counts and what stays behind; `--apply` backs up this practice's store first. `--types` picks artifact types, `--no-calibration` copies artifacts only. Code and concept models and git notes are not copied; run `empirica project-embed` afterwards for search, and `empirica mesh connect` to send the artifacts to Cortex.

### Changed

- **Discipline mode allows six small acts per prompt outside a transaction** (it was three), so a simple task (an edit, a test run, a commit) needs no ceremony. **Work on an Empirica goal always needs a transaction**: creating a goal (`goals-create`, except `--status planned`) or a task (`goals-add-task`) since your last prompt makes the rest of that turn's changes wait for a PREFLIGHT.
- **`empirica projects-unregister --local` removes a project from all three local stores**: the workspace database, its entity mirror and `~/.empirica/registry.yaml`. An entry that existed only in `registry.yaml` was reported as not found. Each removed entry is kept in the audit row. When this machine is signed in to Cortex, it also archives the project there (reversible, not a purge), using the sign-in of the practice's own organisation; `--no-cortex` keeps it local, and a Cortex failure exits non-zero and names what is left. A project still referenced (search collections, sessions) is still refused in every store.

### Fixed

- **A cockpit profile rewritten during provisioning keeps who it is for**: its socket, socket group, granted users and audience were dropped, so a shared cockpit came back single-user.
- **`empirica mesh connect` imports a practice you joined as a member**; it stopped at the register step before importing.
- **`empirica visibility list` and `visibility show` run outside a transaction**; they only read.

## [1.17.19] - 2026-11-26

Breaking for any seat that still connects to Cortex with an api_key alone: run `empirica auth login` before or after upgrading.

### Removed

- **The Cortex api_key.** Core connects to Cortex only through the OAuth sign-in (`empirica auth login`, time-based tokens that refresh). A `cortex.api_key` in `credentials.yaml` or a `CORTEX_API_KEY` variable is ignored, `empirica doctor` warns about a leftover one, and any write of the cortex block drops it. The setup wizard no longer asks for a key; `--api-key` flags still accept a bearer token for a one-off override.

### Added

- **Cockpits say who they are for**: `audience: single | shared` in a cockpit config (defaulting to shared when `socket:` is set). A shared cockpit needs a socket and a single-user one cannot grant `server_access`; `empirica cockpit status` lists every profile in the two groups.
- **`empirica practice-context` lists peers reachable through cross-org agreements** (role `cross_org`, with the agreement's scope). Only the caller's own org was read, so every practice shared by another tenant or org was invisible to an AI. Only active agreements count; a seat-to-seat agreement counts only from the practice it names.

### Fixed

- **A hand-edited visibility writer file no longer crashes `empirica doctor`.**
- **`empirica profile-sync --push` refuses a public host**, as `sync-push` does: notes go to GitHub, GitLab, Bitbucket, Codeberg or a remote declared public only with `--force`.
- **`empirica project-register` joins a shared practice another member of your org registered**, instead of stopping at an owner conflict and suggesting a fork; Cortex refuses a practice in another org.
- **A new store takes the practice's name from its tracked `.empirica/project.yaml`**, not the folder, so per-person clones no longer show the person's name.
- **The cockpit starts tmux inline when the systemd user manager lacks groups the login has**, so panes can open group-restricted practice folders; it says why and how to restore the survive-logout start.

### Changed

- **A practice joined as a member resolves its address**, so its listener subscribes and `empirica mesh diagnose` passes: Cortex lists a shared practice under its owner, and the member's address now comes from its joined practices.
- **Discipline mode treats `source-add --visibility shared` or `public` as a change**, since it registers the source on Cortex at once; the plan-request check no longer fires on a file name such as `plan.md`; a malformed prompt payload no longer crashes the prompt hook.
- **The public contract no longer carries the identity-crossing (group B) routes' request and response detail or the write-tier conformance suite**; they live with Cortex. The local server still answers those routes with `501 {capability}`.

## [1.17.18] - 2026-11-25

### Added

- **Practices declare what they provide, and registering sends it.** `provides_domains` in `.empirica/project.yaml` (or a `module.yaml`'s `provides.domains`) goes to Cortex at `project-register` and `mesh connect`, so the roster can route by role: client- and prospect-facing write-ups go to the practice that provides `client-documents`. A practice provisioned from the outreach template declares `client-documents`, `publishing`, `newsletter` and `prospect-research`.
- **Deprecated flags print a removal notice**, as deprecated commands already did. The command still runs.

### Changed

- **Cockpit tabs show the mail waiting on a window's practices (`✉N`)**, and activity monitoring is off in cockpit windows: redrawing panes kept the activity mark lit on every window, so it signalled nothing.
- **Cockpit: an FYI leaves the mail count once its practice has read it** with `empirica mailbox show`. Other messages count until answered or archived.
- **`auth login` and `mesh connect` restart the running listener services** so they pick up the new sign-in, URL, token and topic. A stopped service stays stopped; with none installed, both say to run `empirica listener on`.
- **The epistemic-gardening skill surveys every artifact type by subject**, never by keyword match or impact ranking.
- **With visibility notes off (the default), `sync-pull --rebuild` and a profile import leave every restored row local.** Both used to apply other machines' visibility notes even without the opt-in, so a row withdrawn on this machine could come back shared. Turn notes on with `EMPIRICA_VISIBILITY_NOTES=1` to have them applied.

### Deprecated

Removed in 1.18.0:

- `goals-get-stale` and `goals-refresh`: the stale goal status no longer exists, so both did nothing.
- Flags: `check --remaining-unknowns` (use `--unknowns`), `postflight-submit --changes` (use `--reasoning`), `checkpoint-load --format` (use `--output`), `delete-artifacts --dry-run` (preview is already the default).
- The Python function `empirica.core.epistemic_trajectory.search_trajectories` (use `empirica project-search`).

### Removed

- **The asyncio startup patch written for the removed MCP server.** Every CLI start added global warning filters (one hid "coroutine was never awaited"), an event loop and an exit hook that nothing needed.
- **Deprecated and never-built material in docs, prompts, hooks and code.** A guard test keeps removed names from coming back as current.

### Fixed

- **An expired Cortex sign-in is named where people look.** Listeners whose token expired and could not refresh restarted every few minutes with the cause only in the service journal; the listener's health marker and `empirica doctor` now say: Cortex sign-in expired, run `empirica auth login`.
- **`serve-service install` never runs the service from a temporary folder.** An installer's deleted temp folder stopped the service that refreshes the Cortex token.
- **A seat whose notification account appears after its sign-in recovers without signing in again.** The listener fetches its ntfy credentials itself, at most once every 30 minutes per machine.
- **The listener no longer derives a per-org orchestration topic** that Cortex no longer serves; it uses only a topic Cortex names.
- **`empirica listener on` on a machine without Cortex offers the local server's wake tail** instead of an error.
- **The docs index skips `docs/_archive`**, which exists only on the machine that archived a doc.
- **Visibility notes (opt-in): a rebuild that never finished no longer stops the export.** Only the rows it added, whose tags are unknown, are left out until a rebuild finishes; a change made meanwhile on any other row is exported. A checkout that has synced before stamps a tag it set itself with its own time, even when another writer set the same tag earlier. `profile-sync --import-only` applies the visibility notes to the rows it restores, as a rebuild does.
- **`release.py --prepare` stops when CI failed on the release commit.** A failed run used to fall through to a local test run, which could pass where CI had not; only a CI run that is missing or still running falls back to it now.

## [1.17.17] - 2026-11-23

### Fixed

- **A cockpit's `server_access` users are granted read-only access again on tmux 3.5 and later**, which reject the user before the flags; every grant had failed into the launch's errors.
- **Visibility notes are correct across machines** (still only with `EMPIRICA_VISIBILITY_NOTES=1`). A share withdrawn on one machine no longer comes back from another: a tag a machine adopted keeps the time it was set, rather than the time that machine exported it. Each checkout writes under its own writer id, kept in `.empirica/`, so two clones on one host no longer refuse each other's sync, and renaming a machine changes nothing. Each checkout keeps a baseline of what it last learned the notes say, so a pull before POSTFLIGHT no longer undoes a withdrawal and a re-share after a rebuild is recorded. `sync-push` sends only this checkout's visibility notes and `sync-pull` takes other writers' notes only as fast-forwards, so neither is refused, in worktrees too. Moving a checkout keeps its writer id; a copied one gets a new id, and notes written under an earlier id still get pushed. `sync-pull --rebuild` exports this checkout's tags before applying the notes, so a change made since the last POSTFLIGHT is not overwritten. An export waits for a rebuild under way to finish, a rebuild retried after a crash trusts the notes for the rows the crashed one had added (a change made here since is kept), and `empirica doctor` warns when a rebuild never finished. A visibility note that diverged from the remote's is replaced by it and written again on top. A timestamp that is not a real time no longer locks a tag, and on a tie a withdrawal wins. The notes written by 1.17.14 to 1.17.16 still read, and a checkout's first export overrides its own older entries for shares it has since withdrawn.

## [1.17.16] - 2026-11-22

### Fixed

- **A visibility note whose first write failed is retried at the next export,** not only at the next full one (with `EMPIRICA_VISIBILITY_NOTES=1`); after three failed retries it is retried on its own, so a write that keeps failing does not slow every POSTFLIGHT.
- **Mentioning a transaction, PREFLIGHT, artifacts or "epistemic" no longer turns off the out-of-transaction allowance for the whole prompt.** A prompt counts as planned work when it asks to plan, specify, implement or break work down; before, those four words, which nearly every prompt in an Empirica practice uses, did it too. On one machine over 14 days, 29% of typed prompts lost the allowance, 19% for those words alone; now 9%.
- **Outside a transaction, read-only probes no longer use up the change budget, and `empirica note` and the other logging verbs run on any line.** `uptime`, `nproc`, `top`, `pstree`, `pgrep`, `journalctl` (without its maintenance options), `tmux` list and show commands and arithmetic `$(( ))` are reads now; before, three of them spent the per-prompt budget and the fourth read was refused. A `*-log` verb, `note`, the batch artifact verbs, the `*-submit` verbs, the goal-closing verbs, `source-add`, `lesson-create` and the mailbox ack verbs next to anything else on a line were refused outright; they now run uncounted, while `setup`, `release`, `delete-artifacts` and other verbs are still judged as changes, and so is a free verb with `--merge-branch`, `--delete-branch` or `--media`, or one run on another host over ssh.

## [1.17.15] - 2026-11-20

### Changed

- **The 31 deprecated command names go away in 1.18.0, not 1.17.15,** so their notice runs for weeks rather than hours.

### Fixed

- **Visibility notes are written per machine** (still only with `EMPIRICA_VISIBILITY_NOTES=1`): each machine writes its tags under its own name, so two machines no longer write the same notes, and a rebuild takes the latest entry per artifact. It stays opt-in: a withdrawn share can still come back across machines, which a later release fixes.
- **If you opted in on 1.17.14,** the first export after upgrading is a full one, and it overrides the 1.17.14 notes for shares you have since moved back to `local`, so a rebuild keeps them local.

## [1.17.14] - 2026-11-20

### Added

- **`/capability-review`: what Empirica provides, what gets used, and what should change.** `refresh` tours what is here, grouped by the moment you need it and filtered to your practice; `usage` measures what was actually used; `assess` proposes what to keep, make more prominent, teach in the instructions, demote or retire, each with its evidence, and nothing changes without your yes.
- **`empirica efficiency-report` is now the usage census:** commands run and skills loaded in Claude Code sessions on this machine over a window (`--days`), commands and aliases never used with what in the package still names them, skills never loaded (by the AI or typed as `/name`), and artifacts logged; it states what it cannot see. With `--session-id` it still prints a session's token-savings report.
- **Deprecated commands are announced before they go.** A command or alias on `config/deprecated_commands.yaml` prints a notice naming its replacement and the release that removes it, and a test fails if it outlives that release. The first batch is below.

### Deprecated

- **28 command aliases and three commands go away in 1.17.15.** None was used in a 30-day census of this machine's sessions, and nothing calls the three commands (`mco-load`, `log-token-saving`, `engagement-walk`): only their own help, the CLI reference and one drift check name them. Using one prints a notice naming the full command; the list is `empirica/config/deprecated_commands.yaml`. Aliases that were used, such as `gl`, stay.

### Fixed

- **A read-only `sqlite3` with a display setting is no longer refused.** The Sentinel counted `sqlite3 db ".timer on" "SELECT …"` (and `.headers`, `.nullvalue`, `.echo`, `.show`, `.eqp` and similar) as a change; those settings write nothing. `.shell`, `.output`, `.read` and the other dot-commands that write or run something are still refused.
- **Signing in no longer breaks a `credentials.json`.** `auth login` saves the Cortex URL it used, and that writer, like the ntfy one fixed in 1.17.12, wrote YAML into a JSON credentials file; every credentials writer now goes through the one that keeps the file's format.
- **A rebuild can restore shared and public tags, on one machine.** With `EMPIRICA_VISIBILITY_NOTES=1`, each POSTFLIGHT writes artifacts' visibility to the notes (in 256 small shards, rewriting only what changed), and the rebuild applies it. It is off by default: two machines syncing the same notes would both write the same shards and refuse each other's sync, which a later release fixes. Without it a rebuild brings artifacts back `local`, and says so.

## [1.17.13] - 2026-11-19

### Fixed

- **A rebuild from the git notes no longer turns goals `shared`.** The notes carry no visibility, and goals were the one type restored with the table's `shared` default; they now come back `local` like everything else but lessons, and the rebuild says so (in its human output and on `sync-pull --rebuild` too) until they are re-tagged.
- **Each grounded verification records the goal it graded and the transaction's criticality.** Both were empty on every verification, so calibration and expertise could not be joined to goals (and so to their work kind) or read by stakes. The goal is the first one PREFLIGHT named (else the newest goal created in the transaction, else none); an undeclared criticality is recorded as `medium`, the default.
- **Profile import keeps imported artifacts `local`,** as the rebuild does: goals, findings, unknowns, dead ends and mistakes took the table's `shared` default.
- **Goals and sources can be re-tagged** with `update-artifacts` (`visibility`), the way back from a rebuild.

## [1.17.12] - 2026-11-19

### Changed

- **`local` means kept off Cortex, and now holds everywhere.** An artifact or source tagged `local` (the default) is never sent to Cortex: it stays out of the automatic sync as before, `empirica mesh connect` now leaves it on this machine (`--include-local` sends it, visible to that project only), and `source-add --media` no longer uploads a `local` file (add it with `--visibility shared` to upload), `sources-reconcile` no longer sends a `local` source's hash and path for matching, and an untagged artifact or source is treated as `local` rather than shared. The other practices on the same machine can read `local` artifacts (`project-search --global`); the help text and docs said "this project only", and now say what it does.

### Fixed

- **Writing the ntfy settings no longer breaks a `credentials.json`.** The ntfy writer wrote YAML into a JSON credentials file, after which the sign-in could not be read; it now keeps the file's format, as the other writers do. `auth login` also leaves ntfy alone when it is set through the `ORCHESTRATION_NTFY_*` variables.

### Added

- **Goals and tasks can say what kind of work they are.** `goals-create --kind`, `goals-add-task --kind` and, for an existing goal, `update-artifacts` (`kind`) take one of fix, refine, simplify, expand (product change), investigate or sustain (the work around it: releases, sweeps, coordination, hygiene). The kind is kept in the goal's metadata and the task's data, and survives a rebuild from the git notes; roadmap items may carry one too.
- **`auth login` sets up the listeners' notifications.** After signing in it fetches the seat's ntfy address and token from Cortex and writes them to `credentials.yaml`, where the mesh listeners read them; a token already there is kept. A seat with no notification account yet is told so in one line, and the sign-in stands whatever happens.
- **`/forecast plan` and `/forecast explore`.** `plan` takes one sentence of intent to a goal with kind-tagged tasks: it shows the recent mix of work by kind and commit type, recommends a mix with its reason, and asks at most three questions; the human decides the shape. `explore` lays out a brainstormed direction's branches, what each rests on and the cheapest test that would move it, and writes only to the private roadmap. `status` and `record` now report the mix.
- **A private roadmap beside the public one.** `.empirica/ROADMAP.private.yaml` takes the same schema and confidence caps, allows goal ids, and is never rendered; the docs step validates it and stops when an id is in both files or public text quotes a private item.
- **A roadmap prediction left past its horizon at two releases stops the docs step.** It must be graded, or given a dated revision saying why it stays open or moves; a first miss still only warns.

## [1.17.11] - 2026-11-19

### Changed

- **Empirica needs Python 3.11.5 or later.** Since 1.16.2 a security floor on soupsieve has needed it, but the package still claimed Python 3.10, so on Python 3.10 and 3.11.0–3.11.4 the requirements could not be met and pip quietly installed 1.16.1 or older instead. The stated minimum is now the real one. Python 3.10 reached end of life in October 2026.

### Added

- **`auth login` checks Cortex's signed seat proof.** Each sign-in sends a fresh nonce; Cortex answers with a seat assertion signed by Empirica's key, and core verifies it (signature, audience, the nonce, expiry, and that it names the org the account acts in). A sign-in whose proof does not verify is refused before anything is stored. With no proof (a Cortex without a signer) sign-in works as before and says it is unverified.
- **`auth login` picks the remote flow by itself over SSH** (and on Linux with no display, and inside a tmux session attached over SSH), printing a link to open anywhere and saying why; `--local` keeps the local browser. A remote sign-in reuses the client it registered last time instead of registering a new one each time.
- **A cockpit can run on its own tmux socket** (`socket: <path>` in the cockpit config), so another account can attach read-only, as the shared cockpit's stage does: every tmux call the cockpit makes uses that socket, the socket is made readable by `socket_group` (default `cockpit-users`) once the server starts, and `server_access` lists users granted read-only access. Without the key nothing changes.

### Fixed

- **`empirica doctor`, `empirica diagnose`, `setup-claude-code` and the plugin's `install.sh` check the real Python floor** (3.11.5); they still passed 3.10.

### Checked

- **Install on every platform (2026-11-19):** `empirica[api,tui]` resolves on Linux (x86_64, arm64), macOS (Apple Silicon, Intel) and Windows for Python 3.11.5 through 3.15. On Python 3.15 only PyYAML has no prebuilt wheel and installs from source. Two gaps are upstream: cryptography publishes no Intel-Mac wheels, so Intel Macs need a Rust toolchain to install it, and onnxruntime's macOS wheels need macOS 14, so on older macOS with Python 3.14 the local embeddings in `[api]` cannot install.

## [1.17.10] - 2026-11-19

### Fixed

- **Sentinel gates on inputs nobody supplied are reported as not evaluated.** A gate on a value such as `amount` or a flag such as `requires_calculation` that the check was never given read it as 0.5 or false and looked checked; `check_compliance` now lists it under `not_evaluated`. The built-in fallback profiles agree with the shipped files again.
- **Web link and asset checks honour `<base href>`**, including a base that is only a deploy prefix (Angular's `--base-href`, Vite's `base`), and assets resolve from the page that uses them, so single-page apps no longer report false broken links.
- **`empirica[api]` installs on Python 3.15.** fastembed's onnxruntime has no Python 3.15 wheels yet, so the whole extra failed to resolve there, and an updater fell back to an old Empirica to satisfy it. fastembed is now left out on 3.15; there the local server reports its embeddings as unavailable and everything else works.

## [1.17.9] - 2026-11-18

### Added

- **`/graph-harvest`: put what existing material knows into the graph.** Reads documents, past conversations (only where a practice allows its transcripts to be read), code or designs, and records the decisions, assumptions, open questions and dead ends they hold as typed artifacts, linked to what the graph already has and to the material as a source. It is a reasoning pass by the practitioner, not an automatic extractor.
- **A harvest map for every kind of practice.** `/graph-harvest` reads twelve kinds of material (documents, code, commit history, pull requests and issues, mesh threads, conversations, designs, meeting notes, correspondence, data work, incident records, contracts), and a map says which matter most for each project type, how each domain changes the harvest, and when one pays for each kind of work. Each kind states its consent: your own material, a setting the practice turns on itself (conversations), or a yes for each item (someone else's material). A new builder practice's first plan starts by harvesting its repository's history.
- **A `harvested` source tag.** Artifacts back-filled from existing material are tagged `harvested` and stored outside every transaction, so calibration never counts them as work observed in the session that logged them. Re-tagging an artifact as harvested moves it out of its transaction too.

### Fixed

- **CHECK and POSTFLIGHT record what actually happened.** A CHECK that the blindspot scan or the artifact-graph check turned into "investigate" is now stored that way (it was stored as "proceed", which the Sentinel reads). The `check` probe no longer writes a CHECK the Sentinel accepts, nor claims for the window. CHECK rounds are counted per transaction, so a later transaction's first CHECK no longer trips the max-rounds or plateau overrides. A failed POSTFLIGHT exits 1 and says why in human output. POSTFLIGHT takes its PREFLIGHT session from this instance's transaction rather than any instance on the machine. Calibration uses the practice's own project type for its domain (it was always `default`), and goal criteria, grounded verification and the Cortex sync report their failures as POSTFLIGHT warnings instead of swallowing them. Sources, artifacts and goals marked local no longer leave the machine with the transaction graph, not even as an edge's target. The reminder about deferred peer proposals now also finds goals named `Process inbox/<status>: <id>`.
- **Calibration evidence measures what it says.** Deferred compliance checks no longer report the run as complete. Dynamic CHECK thresholds count transactions, not one row per vector. A quality criterion keeps its operator (`@<=0.25` no longer passes a value of 0.9). The issue-density evidence reads the right columns, a project with no changes since PREFLIGHT is reported as having too little evidence, and prose stylometry now runs. The web collector resolves relative links from the page that contains them, reads the transaction's project instead of the working directory, and builds only when the project asks it to. The grounded breadcrumbs export writes the transaction's project and reports when it cannot. Files the transaction created but has not committed are graded too, web output is graded only when this transaction produced it, and an operator on a metric stored only as a normalised score is skipped with the reason instead of compared on the wrong quantity.
- **Chat:** `--replay` is read-only, resumed sessions get their system prompt, discussion and recovery context reach the model, the status panel shows real unknowns and vectors, and a failed or cut-off reply is kept and shown as an error instead of disappearing. Consecutive messages of one role are merged, so strict local-model templates accept the history. The cockpit's Events toggle can turn a system-scheduled loop back on.
- **The cockpit re-lays out once per burst while a window is being resized.** Each re-layout is a separate process (about 0.23 s and 30 MB) and a drag started many at once; now a burst runs one at a time, the last size is always applied, and a skipped re-layout no longer drops the pane into tmux's view mode.
- **The Sentinel's orchestration and profile commands report what actually happened.** `sentinel-orchestrate` reported success with no agents when none could run (core has no agent executor), and exited 0 on a failure; it now fails with the cause and exits 1. An unknown profile name is refused instead of silently loading `general`. A named profile now comes from its shipped YAML, so its gates match the file, and a gate on `unknowns_count` can fire. `sentinel-load-profile` reports audit settings as `audit_configured` with `enforced: false`, since nothing writes an audit trail.
- **`git ls-remote` and branch or tag listings with a value flag (`--contains HEAD`, `--merged main`, `--format`, `--points-at`) are read as reads**, in a transaction and outside one; they were counted as local git writes.
- **`log-artifacts` resolves a payload-level `goal_id`.** A unique prefix was stored on every node as typed, so the artifacts never matched their goal in goal-scoped retrieval, and an id that matched no goal was accepted; it is now resolved to the full id, or the call is refused, as a node's `goal_id` already was.

## [1.17.8] - 2026-11-18

### Changed

- **Onboarding asks what work you do and sets up practices for it.** `/ewm-interview` starts by letting you pick its depth (Quick, about 5 minutes; Standard; Deep), asks which kinds of work you do and how often, and proposes practices from a new catalog of practice templates and ready setups (solo builder, researcher, consultant, small team). Each proposal says which answer it rests on; confident ones are confirmed in one tap, uncertain ones get one question or are left for later. The questions about goals, working style and trust are fewer and come later.
- **Onboarding ends with a first plan.** The main practice gets a starter goal with two or three tasks from its template (map a codebase, answer a first question, start an engagement...), focused on what you named, so its first session opens with work instead of a blank page. It needs no Cortex.
- **Workflow protocol 0.4.0:** each practice can name the template it came from and why it was proposed; 0.3.0 protocols stay valid.

## [1.17.7] - 2026-11-17

### Highlights

- **The cockpit bar works on a fresh machine and in a small window:** its own health readout, a help and menu that fit or say why not, failed updates that stay on screen, and an update command that needs no configuration.
- **`project-register` registers a practice in its own team or refuses**, and a first `auth login` says it saved the Cortex URL.

### Fixed

- **`project-register` registers a practice in its own team, or refuses.** With seats in two teams, a practice could be registered in the wrong one: the request names no team, so Cortex used whichever sign-in the command picked up. It now uses the sign-in for the team in the practice's `project.yaml`, asks Cortex which team that sign-in belongs to, refuses a mismatch (and names the `auth login --org` that fixes it), and says which team it registered in.

- **The cockpit's help and command menu say so when the window is too small** instead of showing nothing: the help popup now fits a window narrower than 100 columns, and the menu checks the window's height first. An update or login window that fails stays open with its exit status until a key is pressed; it used to close after 10 seconds as if it had finished. The guide no longer describes the retired inbox chip or a health readout a cockpit may not have.

- **A first `empirica auth login` says it set the Cortex URL.** It always saved the URL it signed in to, but it printed "No credentials config found" and "no URL was configured" on the way, which read as the opposite; it now prints `Cortex URL set to … , saved to …`.

### Added

- **The cockpit bar shows a health readout of its own**: whether Cortex and the local server answer, the load and the disk, computed in the background refresh. A machine whose tmux status line runs its own script keeps it. The readout's line is re-decided when the window is resized or a window is added.
- **The cockpit's update command works without configuration**: it runs the upgrade that matches how Empirica was installed (pipx, Homebrew or pip), then redeploys; on a source checkout it says to update with git.
- **`remote_control: true` in a cockpit profile** starts each claude pane with `--remote-control <practice>`, so the sessions are told apart in the Claude app on a phone; without a name given at connect time they all read "Remote control". The cockpit guide also explains `/remote-control <name>` and now answers its three open questions (paste shortcuts, the extension's buttons, the status line's symbols).

## [1.17.6] - 2026-11-17

### Highlights

- **A differential fuzzer checks the Sentinel's reading of shell commands against bash itself**, and its first run found a `git push` that a quoted backtick hid from discipline mode; fixed.
- **Hand-edited cockpit profiles keep their edits** when a practice is added, and `provision-practice` finds a practice where it already lives.

### Fixed

- **Discipline mode reads `bash -c` the way bash does:** the command is bash's first operand after all of its options (`bash -c -o pipefail '…'`, `bash -euo pipefail -c '…'`, `bash -c -- '…'`), `--` ends bash's options, and `--version` or `-c` after a script name belong to the script.

- **A backtick inside single quotes no longer hides later commands from discipline mode.** It paired with a backtick further on, so the statements between them, a `git push` for instance, went unjudged and the whole command counted as one act. Found by a new differential fuzzer that checks the Sentinel's reading of shell commands against bash itself.
- **`bash --version` and `--help` are reads** outside a transaction; 1.17.5 required one.
- **The mesh listener reconnects promptly after a quiet drop.** A connection that stayed up a minute now starts the next reconnect from the shortest delay; before, only an arriving message did, so a quiet listener drifted to a minute between reconnects. Behind an HTTP proxy, the server's own status is read instead of the proxy's `200 Connection established`, so a refused sign-in is no longer taken for a healthy connection.
- **The turtle stack no longer certifies a layer it only partly assessed.** A layer missing some of its vectors shows `PARTIAL (k of n)` with the mean of the rest and never reads SAFE TO PROCEED; `trajectory-project --output json` reports an unassessed layer's score as null, with the missing vectors named.
- **A `claude -p` run is recognised as headless from its own arguments.** Started from VS Code it used to take the pane's place, so cockpit refresh resumed it instead of the pane's conversation; and every pane of a tmux server started by an SDK process was taken for headless.
- **Adding a practice to a cockpit profile you edited keeps your edits.** The new project and window are inserted into the file's own text, so comments and settings the launcher does not know (`alacritty_args`) survive; when the file cannot be extended that way it is rewritten as before, and `provision-practice` now says so and where the previous version went.
- **`provision-practice NAME` finds a practice already registered under that name** and provisions it where it lives, instead of creating a second one under `~/empirica`; `--base-path` still decides when given.
- **`goals-search --status completed` finds older completed goals** that the search index still recorded under the old status name.

## [1.17.5] - 2026-11-17

### Highlights

- **One schema for the workflow protocol**, shared by `/ewm-interview`, the web onboarding interview and the installer, and **`provision-practice --from-protocol`** to set up the practices a protocol lists.
- **Discipline mode reads commands the way bash does**, and judges `curl … | bash`, `bash -c` and `xargs` by what they run.

### Added

- **A versioned schema for the workflow protocol.** `empirica/schemas/workflow_protocol.schema.json` (`https://getempirica.com/schemas/workflow-protocol/0.3.0.json`) defines one person's `workflow-protocol.yaml`: closed, with fixed values for the working-style fields, and a required `schema_version`. Each practice can now carry its harness, model, suggested skills and a shared repository to clone. `/ewm-interview` writes 0.3.0. The file carries a revision in its `$comment`, and its SHA-256 is published as `empirica.core.workflow_protocol.SCHEMA_SHA256`, so a copy can be checked against a release.
- **Discipline mode looks inside what a command runs.** `curl … | bash` needs a transaction; `bash -c '…'` and `xargs <cmd>` are judged by the command they run, so `bash -c 'ls'` stays a read and `xargs rm -rf` needs a transaction.
- **`empirica provision-practice --from-protocol <file>`** provisions the practices a protocol lists, after validating it (`--only <name>` to pick, `--dry-run` to preview). Tenant, org, Forgejo and the cockpit profile come from the command's flags and your sign-in, never from the file. Suggested skills are listed, never installed. A shared repo is cloned only from a plain https, ssh or git@ URL into a folder that does not exist yet; its tracked identity is left as it is, and your seat stays in your own clone. One practice failing is reported and the others still run.

### Fixed

- **Discipline mode reads quotes and comments the way bash does.** A quoted `'#'`, a single-quoted or escaped `$(…)`, and an apostrophe inside double quotes no longer change what a command is judged to do; `curl -#O` is a download; `ssh host -- ls` and `ssh host 'cat x' > notes.txt` are a read and one counted write; `( touch a )` and `if …; then …; fi` count as the change inside them; `git -C dir …` names the option in its refusal; and the refusal says what discipline mode does run.
- **The per-prompt budget is kept per practice** when a run has no instance id, so a prompt in one headless run no longer starts another practice's budget again.
- **A `credentials.json` that is empty or holds only whitespace or `[]`** is read as empty instead of crashing a save; a file that holds anything other than a mapping is refused untouched.
- **Cockpit mail count:** a `tenant.practice` target stored before the three-part form counts when it is this practice's own.

## [1.17.4] - 2026-11-17

### Highlights

- **Discipline mode no longer refuses every shell command**: outside a transaction, reads run freely (ssh reads included), small acts count against a budget that starts again at every prompt, and only outward or irreversible commands need a transaction.
- **Several teams on one machine**: a team label is now tied to the tokens it was recorded with, so a token written by another tool cannot route under the wrong team.

### Changed

- **Discipline mode judges a shell command by what it does.** Reads (including `ssh host '<read>'`, loops and conditionals around reads) run uncounted. A plain local change inside the practice (a file write, an `empirica` artifact command, `git add`/`commit`/`mv`) and a command it cannot classify (`loginctl`, `xrandr`, an interpreter) count against the budget. A push, a publish, an install, a recursive delete, a remote command that changes something, a network send, or a write outside the practice or into protected files still needs a transaction. Downloads to a file, `2>&1`-style redirects and command substitutions are classified correctly.
- **The out-of-transaction budget is per prompt.** It counts the acts since your last prompt instead of since the last transaction, so a long conversation of small requests no longer runs out. The next PREFLIGHT still declares every act since the last transaction.

### Fixed

- **A team label stays with its own tokens.** The label is bound to the sign-in's refresh-token family; a label that no longer matches its tokens stops routing that team instead of misrouting, and labels recorded before this release are bound at their next refresh.
- **Credentials are written to the file they are read from.** With `EMPIRICA_CREDENTIALS_PATH` naming a missing file, a refresh used to write a partial second file and the sign-in went dark. A `credentials.json` now stays JSON.
- **`auth logout` drops the sign-in from the file it was read from**, and says so (exit 1) when there was nothing to drop.
- **The practitioner heartbeat fetches each team's practice map with that team's credentials** instead of reusing the first team's for the whole process.
- **PREFLIGHT reports `goal_ids_not_stored`** when the goal ids could not be written to the transaction, instead of echoing them as if they were.
- **Cockpit:** the mail count no longer counts another tenant's practice of the same name; a Claude Code conversation is matched to its directory by the transcript's recorded folder (`/a/b` and `/a-b` no longer collide); `CLAUDE_CONFIG_DIR` is honoured; an ecodex pane resumes only a session that started in its directory.
- **`project-switch` no longer guesses** between two live sessions on one instance id.
- **The notes watermark file has one writer at a time**, and a filesystem without file locks degrades to an unserialised write instead of failing.
- **`doctor --scrub-secrets`:** when only the local fallback store answers, the project's collections it lacks are listed under `missing_collections` with a warning (an error when it holds none of them).

Several of these fixes close findings from the 1.16 release reviews.

## [1.17.3] - 2026-11-16

### Highlights

- **Several people can share one practice repo**: mark it once with `empirica setup-claude-code --shared-repo`; each person's seat then lives only in their own clone, fetched from Cortex on their first session.

### Added

- **Several people can share one practice repo.** Mark it once with `empirica setup-claude-code --shared-repo` (the tracked `project.yaml` then says `seats: per-clone`). Each person's seat (tenant, mesh prefix, canonical seat) then lives only in their clone's untracked `.empirica/project.local.yaml`, filled from Cortex on their first session; the shared identity (project id, ai id, org) stays tracked. Unmarked practices are unchanged.

## [1.17.2] - 2026-11-16

### Highlights

- **One machine, several teams, with Empirica Cortex**: `auth login --org` keeps each team's sign-in, and each practice, listener and heartbeat uses its own team's.
- **`auth login --remote`** signs in from a server over SSH: open the URL anywhere, paste back the code.
- **Cockpit refresh brings back** a Claude session sent to the background, and an ecodex pane's own session.

### Added

- **One machine can be signed in to several teams, with Empirica Cortex.** `empirica auth login --org <team>` now keeps each team's sign-in beside the others instead of replacing the last one. Inside a practice, commands use the sign-in of that practice's team when there is one, and the default otherwise. `auth status` lists every team; `auth logout --org` and `auth token --org` act on one. The default sign-in stays where other tools read it. Several teams need Empirica Cortex (getempirica.com); with any other server a second sign-in replaces the first, as before.
- **`empirica auth login --remote` signs in from a machine whose browser is elsewhere**, such as a server over SSH. It prints a URL to open on any machine; after sign-in, Cortex's page shows a code to paste back into the terminal. No local port is used, and the code is useless without the verifier that stays in the terminal.

### Fixed

- **Cockpit refresh resumes an ecodex pane's own session.** ecodex's session start now records which session each pane runs, so refresh resumes that one instead of the newest in the directory, which was wrong when two panes shared a practice.
- **Cockpit refresh brings back a pane whose Claude session went to the background.** In Claude Code 2.1.325 Ctrl+Z moves the session to the background and the pane's claude exits; restarting it with `--continue` then failed. Refresh now finds the pane's own session with `claude agents` and attaches to it.

## [1.17.1] - 2026-11-16

### Highlights

- **`empirica auth login --invite` and `--org`**: join a team from the invite an admin sent, or sign in to one of your teams directly.
- **Sign-in errors say what went wrong**: an expired token whose renewal failed no longer reads as a machine with nothing configured.
- **`doctor --reconcile-sessions` closes sessions whose process died**, and keeps a long-lived session that is still at work.

### Added

- **`empirica auth login --invite` joins an org from its invite.** Pass the token or the whole `https://getempirica.com/install?invite=...` link an org admin sent; Cortex redeems it at sign-in once your Google email matches. The sign-in reports the org it joined.
- **`empirica auth login --org` signs in to one of your teams directly.** Name the org by id, slug or name and Cortex skips its picker; it refuses if you are not a member there.

### Fixed

- **`doctor --reconcile-sessions` closes sessions whose process died without ending them.** A session its practice still listed as live stayed active in the registry for months (209 active rows on one machine; 116 had taken no measurement in 30 days). One with no measurement in 30 days is now closed there as `stale` (a long-lived session still at work stays open); the practice's own store is not changed, and registering the session again reopens it.
- **A Cortex command whose stored sign-in could not be renewed says so.** It printed "no cortex credential configured", the message for a machine with nothing stored, when the token had expired and its refresh failed or belonged to the `empirica serve` daemon. It now names which, with the refresh error.
- **The edge-notes export keeps a link change made while it runs.** A source whose links changed after its note was built, but before the export finished, was dropped from the to-do list and its note stayed out of date until something else touched it.
- **After a compaction, the coverage line no longer says "0 of N" for what it just showed.** Findings, unknowns, dead ends and goals are ranked together above the line, which counted them as none shown; it now says they were ranked there, with only the top items of all types shown.
- **`empirica mesh connect` lists the artifacts Cortex could not store** instead of reporting only success; a rerun retries them and skips what landed.

### Changed

- **Sentinel Constitution, Principle II is now Observation Integrity.** How Empirica measures may be explained to the agent; what the agent reports must never count as observed evidence. It replaces Measurement Opacity, which the published prompt and the open source code had long since made impossible to keep.

## [1.17.0] - 2026-11-14

### Highlights

- **`empirica mesh connect` moves a practice that has run without Cortex onto Cortex**, with its artifacts' ids, dates and links. It asks before anything becomes visible to the team, and keeps raw files and local paths on the machine.
- **`empirica auth login` works on a machine that was never configured**: it uses the hosted Cortex unless told otherwise, and remembers it.
- **Closing the terminal that launched the cockpit no longer kills every practice pane**: the tmux server runs in its own user service.

### Added

- **`empirica mesh connect` moves a practice that has run without Cortex onto Cortex.** It checks the Cortex sign-in, registers the practice under its own id, then imports its findings, unknowns, dead ends, mistakes, assumptions, decisions and sources with the ids, dates, resolution and links they have, 500 a request. Visibility maps local to project and shared or public to the team; when anything would become visible to the team, connect stops before registering and says how many, and imports only with `--yes`. `--dry-run` writes nothing. Cortex embeds what it receives, so nothing is re-embedded here; what it already holds is skipped. Raw source files stay on this machine.

### Fixed

- **`empirica auth login` works on a machine that was never configured.** It stopped with "no cortex url configured", so a new machine could neither sign in nor arm its listener. It now takes `--url`, else the configured URL, else the hosted Cortex (`https://cortex.getempirica.com`), says which it used, and saves the URL after a successful sign-in.
- **Closing the terminal that launched the cockpit no longer kills every practice pane.** A tmux server lives in the systemd unit of whatever first started it, so a cockpit started from a terminal died with that terminal. When no server is running, `empirica cockpit launch` now starts it in its own user service (`empirica-tmux`, through `systemd-run --user`), with the launching environment minus its pane identity, and says which way it ran. That server outlives its last session. A server already running is left alone, so a cockpit started before this moves into its own service the next time its server is restarted. Without a systemd user manager tmux runs as its own daemon as before; with tmux older than 3.2, or with `EMPIRICA_COCKPIT_SERVER_UNIT=off`, it starts as before and launch says the terminal still holds it.

## [1.16.3] - 2026-11-14

### Highlights

- **PREFLIGHT can name the goals a transaction works on.** A goal carried across transactions counts as in play from the first call, and what is logged in the window attaches to it.
- **Empirica no longer writes Claude Code's memory folder.** Session start already shows the project's artifacts, with ids; `MEMORY.md` is left to Claude Code, and `setup-claude-code` removes the old block once.
- **Hash vectors stand in for embeddings only out loud, and can be refused** with `EMPIRICA_EMBEDDINGS_STRICT=1`; a process that fell back moves to Ollama when it answers.

### Changed

- **The line under each cockpit pane shows only what needs you.** It starts with the practice's name in a coloured block, so side-by-side panes are told apart, then shows a command only while it is orange or red, then the menu and help. M is now mail: red when the practice's listener is down, orange with the count of mail sent to that practice it has not answered yet (not archived, not replied to, its part of a multi-target message not acked), and its action wakes the practice to read its own mail. The inbox popup and its I key are gone, and restarting every running session (S) is in the menu only, like the update. In a window with several practices, each pane shows its own practice's state.
- **A cockpit window can be a grid.** `split: grid` with `rows` lays a group's panes out row by row in the order they are listed: six panes with `rows: 2` are three over three. `split: tiled` (tmux's own tiling) is accepted too. Panes are re-levelled after every split, so a detached window no longer runs out of room before they fit (six tiled panes stopped at four).
- **PREFLIGHT can name the goals a transaction works on.** `"goal_ids": [...]` (full ids or unique prefixes) binds goals carried over from earlier transactions: the Sentinel counts them as in play, so the no-goal nudge no longer fires until a task happens to land, and an artifact logged without its own goal attaches to the first one still open (a goal created in the window still comes first). PREFLIGHT refuses a goal that is completed, abandoned or another project's. The binding is kept on the transaction file and the PREFLIGHT checkpoint; a goal's own record of where it was created is unchanged.
- **The Sentinel's mode and out-of-loop budget can be read and set through the local daemon.** `GET` and `PATCH /api/v1/sentinel/mode` give `empirica sentinel mode`'s answer (each value with where it came from), built by the same function, for clients that reach only the daemon. A write names any value it set that an environment variable or a higher-precedence file overrides (`not_in_force`), and the CLI now says so too.
- **Empirica no longer writes Claude Code's memory folder.** POSTFLIGHT and session end kept a ranked block in each project's `MEMORY.md` and copied up to three confident facts into `promoted_*.md` files. The block repeated what session start already shows, without ids and with made-up weights, and no `MEMORY.md` on the measured machine linked a single promoted file (0 of 81), so Claude Code never loaded one. Both writes are gone, and with them a rewrite of the whole file at every POSTFLIGHT. `setup-claude-code` removes the old block once and keeps every other line; `profile-prune --scope memory` still archives the promoted files left behind. The system prompt now sends project and reference knowledge to artifacts, which can be retracted, and leaves `MEMORY.md` to Claude Code.

### Fixed

- **An invalidated dead end or mistake no longer comes back at session start or after a compaction.** The MEMORY.md block skipped them; the session-start and post-compact readers that remain now do too.
- **A goal id prefix with `%` or `_` in it matches only goals that spell it.** They were read as wildcards, so `%` could resolve to the only goal there was.
- **Hash vectors stand in for embeddings only out loud, and can be refused.** With the embedding provider on `auto` and no embedder answering when a process started, every embedding for the rest of that process was a hash vector: the right size, accepted by the store, and not semantic, so the damage showed only as searches that missed. `EMPIRICA_EMBEDDINGS_STRICT=1` (or `strict=true` in `~/.empirica/embeddings.conf`) refuses the fallback, and an embedding fails until the embedder answers. Without it, the fallback is logged as a warning once, `fallback: true` appears in the provider info, and the process moves to Ollama as soon as it answers again. An explicit `provider=local` is unchanged.
- **Restarting a cockpit pane whose practice has no conversation starts claude instead of leaving the pane dead.** With no session to name, refresh added `--continue`; claude found nothing to continue, exited, and the pane was dead again. When Claude Code holds no conversation for the directory, the launch runs without `--continue`. A conversation filed under another folder name still counts, and an unreadable transcript is not taken as proof of none.
- **A pane inserted in the middle of a cockpit group comes up, and nothing is duplicated.** Panes were matched to the config by position, so inserting one shifted every pane after it: launch spawned a second copy of the pane that moved and never started the new one, and reported success. Each pane now also records what it is (its project, label or command), and launch and `refresh` match live panes by that, re-key them to their current position, split a missing pane next to its configured neighbour, and take the key off a pane that left the config. A pane started before this keeps its position unless it sits in the directory of another project in the group.

## [1.16.2] - 2026-11-13

### Highlights

- **A session starts with the whole bootstrap picture.** Goals, findings, unknowns, decisions, assumptions, mistakes, dead ends and links, each with a short id, within a token budget, and a line per category saying what was shown out of how many, or why nothing was.
- **`blindspot-scan` finds broken premises:** open artifacts that still rest on one that was since retracted, superseded or falsified.
- **POSTFLIGHT is faster and an unreachable Ollama costs 3 seconds, not 20.** The MEMORY.md refresh moved off the response path, and connecting to Ollama has its own short timeout.

### Changed

- **`blindspot-scan` finds broken premises.** Besides tasks nothing covers, it now lists open artifacts that still rest (grounded by, caused by, raised by; `evidence` links as weak candidates, in the JSON) on one that was since retracted, superseded, falsified or invalidated: nobody re-read them after their ground moved. A mistake caused by a wrong finding, and the finding that replaced one, are not counted. Report-only; on its first hand-read, in one practice, 5 of 7 strong candidates were real.
- **Each practice's facts say how it uses its artifacts.** `practice-facts.md` gains a section with the three gaps every practice shares (untyped assumptions, ungraded decisions, unlinked sources) and the emphasis for its kind: a research practice logs questions as unknowns, hypotheses as assumptions and falsifiers before the experiment. A bare `empirica project-update` now refreshes the file, so a practice picks up a change to what is generated.
- **A CHECK records the gate it applied.** The uncertainty threshold it used, the base that threshold came from, whether it was static or adjusted by calibration, the decision the gate computed, and whether the submitted decision differed, are stored with the CHECK and carried in the transaction export's `checks`. CHECKs made before this carry none of them.
- **The calibration report says how much was changed outside a transaction.** From the practice's decision record over the report's `--weeks`: changes made outside a transaction out of all changes (edits, and commands with an effect), and how many the discipline budget refused there. Out-of-loop decisions are recorded as outside any transaction; they had been filed under a stale transaction another file still held open.
- **The prompt hook leaves task notifications alone.** A background task's notification arrives as a user-role message; the hook routed it to an agent, searched prior knowledge for it, added the pushback pointer, and reset the probe-first budget the person's last prompt had armed. Over this machine's transcripts there were more notifications (18,591) than prompts (14,723), and 1,431 of them got an agent recommendation. A message that opens as a notification now gets none of it. Nor are notifications counted as unsolicited context shifts or read as a plan; they still keep the session's presence fresh.
- **POSTFLIGHT answers about 0.65 s sooner.** Refreshing the MEMORY.md hot cache (promoting and demoting facts, capping the file) ran on the response path in a fresh process, for writes nothing in the response reads. It now runs in the background storage step, after the embeddings it may promote from; when that step cannot start in the background, it still runs before POSTFLIGHT returns.
- **A session starts with the whole bootstrap picture, within a token budget.** Session start showed three goals and five findings and unknowns, cut at 100 characters and without ids. It now shows goals, findings, unknowns, decisions, assumptions, mistakes with their prevention, dead ends and links, each with an 8-character id, taking turns until a budget of 1,800 tokens is spent (`EMPIRICA_HOOK_CONTEXT_TOKENS` changes it), and a coverage line that says per category what was shown out of how many, or why nothing was: none logged, not returned, or a source that did not answer. After a compaction, the decisions, assumptions, mistakes and links are added beside the ranked focus. On this practice that is about 1,800 tokens at session start, against about 360 before.

### Fixed

- **Security floors.** `soupsieve>=4.0` (CVE-2026-126190 to 126193, through beautifulsoup4) and, in the `api` extra, `opentelemetry-api>=1.45.2` (CVE-2026-126360, through FastAPI).
- **The practice registry has one definition.** The workspace CRM also created the registry table, with a default type of `product`, a legacy value; on machines where its definition came first, a practice registered without a type got `product`. The CRM no longer creates it, and an existing table is rebuilt once without that default, keeping every row.
- **Mailbox requests no longer carry the Cortex key in their body.** `mailbox reply`, `send` and `archive` sent the key twice: as the Authorization header and in the JSON body. Cortex reads only the header, so the body copy was a second place the secret could be logged; it is gone.
- **One id for one name, here and in the workspace CRM.** Organization, engagement and contact ids made from a name kept letters like ö here and dropped them in the workspace CRM, so one name could get two ids. Both now use `empirica.core.entity_ids.entity_slug`: German letters become ae, oe, ue and ss, other accents are dropped, and a long name is cut between words. Ids that already exist do not change.
- **`project-switch` attaches the calling conversation's session, not a stale one.** It picked the pane's newest registry row by last activity, and rows that never recorded activity always lost, so a months-old session could win and then keep winning. It also borrowed another conversation's id when none was given. It now reads `CLAUDE_CODE_SESSION_ID` by default, attaches that conversation's own session first, orders the registry by last activity or creation, and writes the session ids into the pane's file.
- **The decision record reads clustered flags.** `sed -ni`, `sort -uo out.txt` and `sort -oout.txt` write files and were recorded as reads; the Sentinel already treated them as writes. A test now holds the two together over 56 spellings of sed, sort, find, curl, gh api and git branch.
- **The compaction guidance reaches the summary.** The pre-compact hook sent its guidance (keep the open transaction, the task, decisions and open questions; leave out file contents) as a `systemMessage`, which Claude Code discards for PreCompact. It now prints it as plain text, which Claude Code uses as instructions for the compaction summary, and prints nothing when it has nothing to say.
- **Staging or committing no longer reads as a write to the project.** The before-and-after observation counted any change in a file's `git status` as a project write, so every `git add` or commit observed a write no prediction made. A status change with the file's contents unchanged now counts as a repository change; discarding or editing a file is still a project write.
- **The decision record predicts working-tree writes for git, and settings writes for `empirica setup`.** Measured against sampled before-and-after observations, the shell-effect prediction agreed on 281 of 286 calls it marked reliable. Two of the five misses were classes of command: git verbs that rewrite files (`revert`, `checkout`, `reset --hard`, `stash pop` and the like) were predicted to touch only the repository, and `empirica setup` only Empirica's own state. Their index-only and read forms (`reset --soft`, `rm --cached`, `apply --check`) are unchanged.
- **`epistemics` search fills its limit when a filter is selective.** It read one window of nearest trajectories and filtered it, so matches ranked below that window were dropped and the search came back short with nothing to say so. It now widens the window until the limit fills, the store runs out, or 1,000 trajectories have been read.
- **An unreachable Ollama host costs 3 seconds, not 20.** The embed timeout covered connecting as well as waiting for a cold model, so with the host down every command that embeds waited the full 20 s before giving up: most of a 24.7 s POSTFLIGHT. Connecting now has its own timeout (`EMPIRICA_EMBED_CONNECT_TIMEOUT`, default 3 s); the read timeouts that let a cold model load are unchanged.
- **`sync-config visibility public` now does something.** The setting was stored, checked and printed, and nothing read it. Set to `public`, it refuses to push notes to the remote whatever its host, which covers a self-hosted public instance the list of public hosts cannot know; `--force` still overrides. `private`, the default, changes nothing: a public host is refused either way.
- **Pushing notes to a public host is refused by the remote's host.** The check matched names anywhere in the URL, so Codeberg, a public host, passed as a private Forgejo; it now reads the host itself and refuses GitHub, GitLab, Bitbucket and Codeberg (their subdomains, and SSH config aliases such as `github.com-work`) unless `--force` is given.
- **`sync` runs git in the project it reads its settings from.** Settings came from the active project (after `project-switch`), while every git call ran in the current directory, so a sync started elsewhere counted, pushed and fetched another repository's notes.
- **A suppressed Cortex credential is named in the loop logs, and a suppression expires.** The liveness probe logged "no cortex credentials" and the heartbeats skipped silently when a credential had been marked dead, the same as when none was configured; they now say why, once per change. A mark now suppresses its credential for 24 hours; then it is tried once more, so a passing `invalid_key` from a restarting server no longer locks a seat out until `auth login`.
- **A due condition that names no tag like the ones here says so.** `--due after:1.17.0` in a repository tagged `v1.16.1` used to wait silently forever; the response now notes that no tag looks like it, says when the tag already exists (due now), and refuses tag names git cannot create. `config <key> --output json` prints JSON.
- **A local embedding model that failed to load says so.** Its health and the semantic-search status read "has not loaded yet" after a failed download; they now say it failed, with the reason, and that the next request tries again.
- **`mesh on` and `mesh restart` say when they could not tell.** When launchctl does not answer, they report that the state could not be confirmed instead of reporting a failure to start. A launchctl that really exits with code 124 is no longer mistaken for one that timed out.
- **Vectors never land in a store of the wrong size.** A long-running process that started while Ollama and the configured Qdrant were both down chose the local server's smaller model for its whole life, but kept checking for Qdrant, and once Qdrant came back it wrote those vectors there. Once the local model is chosen, the process now keeps using the local server's store.
- **A link deleted after it reached the git notes no longer comes back on a rebuild.** Deleting an artifact or a link, pruning or repairing a dangling link, and a source's id swap now mark the links' sources, and the next export rewrites their notes from what was committed. A link written in the same second as the last export, from a source that sorts first, is no longer skipped, and a full `doctor --reconcile-notes --apply` clears the notes of sources that have no links left.

## [1.16.1] - 2026-11-12

### Highlights

- **Links, falsifiers and lessons reach the git notes, so a rebuild restores the whole graph.** They are exported at each POSTFLIGHT, a bounded batch at a time, and in full by `doctor --reconcile-notes --apply`. A link deleted after it was exported can still come back on a rebuild; that is next.
- **Sessions close in the workspace registry.** Nearly every session ever started was still listed as active. A session now closes there when it ends, and `doctor --reconcile-sessions` closes the rows left behind.
- **Planned work can wait for a release, and an assumption can expire.** `--due after:v1.17.0` brings a goal, unknown or assumption back once that tag exists, and an assumption whose subject went away before anyone checked it closes as `expired`, counted as neither confirmation nor error.

### Added

- **Links between artifacts, falsifiers and lessons reach the git notes, and a rebuild restores them.** They lived in the database only (lessons in a git-ignored folder), so a rebuild from the notes lost every one. They are exported at each POSTFLIGHT, in the background and a bounded batch at a time, and in full by `doctor --reconcile-notes --apply`; `sync-push` carries them like the other notes.
- **A goal, unknown or assumption can come back when a release is tagged.** `--due after:v1.17.0` (and `due_at` in `update-artifacts`) lists the item under Due at bootstrap and session start once that tag exists in the project's repository, beside the items whose date has come. The forecast pass now proposes a due date, or the release it predicts, for the planned items it creates.
- **An assumption can be closed as expired.** Verified and falsified were the only ways to close one, so an assumption whose subject went away before anyone checked it (a removed code path, a window that passed) stayed open or was mislabelled. `resolve-artifacts` takes `"status": "expired"`, the word falsifiers already use for the same case; calibration and the forecast record still count only verified and falsified. A database migration widens the allowed statuses.

### Fixed

- **Deleting a project, or scrubbing its secrets, no longer reads a missing Qdrant as an empty one.** When the Qdrant that holds a project's vectors is briefly down and only the local server's store answers, an empty answer there now counts as unknown: `entity-delete` refuses instead of orphaning the collections, and `doctor --scrub-secrets` reports itself incomplete instead of clean.
- **`doctor --reconcile-notes` repairs forked notes.** An unknown, assumption, decision or source whose note was rewritten after a commit could hold two notes, and readers took whichever git listed first, sometimes the stale one. The plan now lists those refs, and `--apply` merges each into one note with its latest state (the removed notes stay in the notes history).
- **Corrections reach the git notes.** A goal's objective, a decision's reversibility, an assumption's confidence and a source's description or confidence corrected with `update-artifacts` were changed in the database only, so a rebuild brought the old value back. The note is now rewritten with the corrected value.
- **Profile import (sync pull) restores what a rebuild restores.** It now brings back a goal's tasks (and keeps the list out of the goal's stored data), a decision's outcome and regret, and sources with their archive state. The rebuild and the import share one implementation for tasks and sources.
- **A batch delete that fails partway leaves every store agreeing.** `POST /artifacts/delete` committed once at the end, so an error on one item rolled back the rows of the items before it while their vectors and notes were already gone, and the answer was a 500. Each row is now committed before its vector and note are removed; a failing item is reported as `failed` and the others stand, and a store that failed after its row went is named in the receipt.
- **Eighteen older commands exit 1 when they refuse, and print their answer once.** Among them `goals-progress`, `goals-get-tasks`, `sessions-show`, `identity-create`, `identity-export`, `system-status`, `edit-with-confidence`, `qdrant-status`, `qdrant-cleanup` and `setup-claude-code` printed a refusal and exited 0; `domain-validate` and `workspace-backfill-entities` printed their result twice. `preflight-submit` exits 1 when the submit is rejected. `config --output json` now prints JSON: it read a setting the flag never set, so it printed YAML.
- **Sessions close in the workspace registry.** Ending a session wrote to its practice only, so the registry kept almost every session ever started as active, and `projects-unregister --local` counted those dead rows as uses of the project. A session now closes there when it ends, `doctor --reconcile-sessions` (with `--apply`) closes the rows left behind (a database it cannot read is left as it is), and unregister counts only active sessions.
- **`provision-practice` no longer reports a change when it re-registers a practice that was already registered.** The step reported success as a change, so every re-run said the registration changed.
- **Provisioning a fresh machine waits for the embedding model instead of failing.** The local server starts downloading the model when it starts, so provisioning's own request was told the model was still loading and the run failed. It now waits, within the same ten minutes.
- **`delete-artifacts` exits 1 when it reports `ok: false`.** A store that could not be cleaned (a vector, a note) was reported in the output while the command exited 0.
- **`lesson-search` says when semantic search could not run.** With the embedding model down it returned an empty list, and with no vector store it listed every lesson for a query; both read as results. The answer now carries a `semantic_search` line saying why.
- **`provision-practice` downloads the local embedding model only where it will be used.** It now reads the embedding provider and the Ollama address from `~/.empirica/config.yaml` as well as the environment, and skips the 135 MB download when a provider is configured, Ollama has an embedding model, or vectors go to a configured Qdrant.
- **Registering a practice no longer answers 500 on two inputs.** The local server refuses a project id that is not a string (400), and answers a practice re-registering its id under a new name with 409 `id_in_use` and the name that id already holds. Two servers registering the same new name at once no longer fail the second request.

## [1.16.0] - 2026-11-12

### Highlights

- **Semantic search on a machine with no Cortex, Qdrant or Ollama.** The local server now holds the vector store and a multilingual embedding model (they come with the `api` extra), so search finds a note in one language from a question in another. A configured Qdrant, Ollama or Cortex is used instead when present.
- **A rebuild from the git notes restores assumptions, decisions, sources and tasks, with their outcome.** Each comes back verified or falsified, upheld or reversed, archived, or completed, and a note rewritten after a commit no longer leaves a stale copy behind. Links between artifacts, falsifiers and lessons are not in the notes yet.
- **A failed embed never stores a fake vector.** When the embedding model fails, nothing is written and the run says so, instead of a hashed vector that search could not tell apart from a real one.

### Added

- **Semantic search with no Cortex, Qdrant or Ollama.** On a machine with no Cortex, the local server (`empirica serve`) now holds the vector store and a multilingual embedding model (`intfloat/multilingual-e5-small`), and every empirica process uses them when nothing else is configured. A configured Cortex, Qdrant server or Ollama always wins. The local vectors stay local: a Qdrant server you run yourself is filled with `empirica project-embed`, and Cortex embeds what it receives with its own model. The model is downloaded once (about 135 MB, int8). It comes with the `api` extra: upgrade with `pip install --upgrade "empirica[api]"`. Measured on a fresh machine: an English query finds a German note, and the per-prompt search takes about 80 ms.
- **Discipline mode budgets codex's `apply_patch`.** On a codex seat `apply_patch` is the file-edit tool, so the small-edit allowance outside a transaction was unreachable there. A patch whose every path is inside the practice and not protected now counts as one act. A patch that deletes or moves a file, reaches outside the practice, or names no file still needs a transaction. `apply_patch` run through the shell stays a gated command.
- **`log-artifacts` takes a due date** on unknown and assumption nodes (`"due": "2026-12-01"`, `"+7d"`), as the single verbs take `--due`. A due on another type, or one that cannot be read, is refused before anything is written.
- **`update-artifacts --project-id`** corrects artifacts in another practice, for example to snooze a goal created there with `goals-create --project-id`.

### Fixed

- **Semantic search says when it is off.** With no Qdrant running, a logged artifact warned "Qdrant is available; embedding failed" and `project-search` answered with nothing, which reads as "nothing relevant". The warning now names the address nothing answered at, `project-search` adds a `semantic_search` block with the reason (and a line in human output), and `empirica doctor` has a semantic-search check that asks the server and names the embedding provider (hashed vectors are reported as not semantic).
- **A new practice can write its git notes from the first artifact.** `provision-practice` left the new repository with no commit, so git notes (the canonical log) could not be written and everything logged before your first commit went to SQLite only. It now makes an empty first commit (none of your files are committed); without a git identity it says so instead.
- **An earlier INVESTIGATE no longer asks you to confirm every run.** When the last CHECK said investigate, the Sentinel asked for permission on every praxic call of the next transaction until a finding was logged, even after the investigating transaction had closed with POSTFLIGHT. It now asks at most once per transaction, and not at all once that transaction has closed.
- **A rebuild restores assumptions, decisions, sources and tasks.** `sync-pull --rebuild` recreated findings, unknowns, dead ends, mistakes and goals from the git notes, and lost every assumption, decision, source and task. It now restores all four, with their outcome: whether an assumption was verified or falsified, whether a decision was upheld, reversed or mixed (and the regret you gave it), whether a source was archived and why, and which tasks were completed and with what evidence. Unknowns that `doctor --reconcile-notes` had marked resolved come back resolved too. Each note is rewritten when that state changes. Tasks travel in their goal's note, because task notes were written only on completion and two tasks completed on the same commit kept only one.
- **Due dates survive a rebuild.** They lived only in SQLite, so `sync-pull --rebuild` and profile import dropped every one. Goals, unknowns and assumptions now carry `due_at` in their git notes; a snooze or a cleared date rewrites the note, and the rebuild and import read it back. `doctor --reconcile-notes` backfills goal notes written before this.
- **Profile import imports goals.** It had skipped every goal silently: its insert left out a required column, and `INSERT OR IGNORE` turned the failure into a skip.
- **Resolving an unknown keeps its note intact.** The rewrite dropped the note's edges and dated the unknown to its resolution.
- **`empirica mesh off` stops the listener on macOS.** It acted only on systemd and printed "listener stopped" on every backend, so on macOS launchd kept the listener running and started it again at boot. It now boots out and disables the launchd label (systemd: stops and disables the unit), reads the state back, and says plainly, with the command to run, when the listener is still running. `mesh on` starts it on launchd as well.
- **Two local server processes no longer lose each other's acks or archives.** Archive and complete rewrite the whole message; with two serve processes on one database (the service plus a manual run), one overwrote the other: of six processes archiving their own copy, five were lost. The rewrite is now held by a file lock beside the database.
- **The local server closes its database connections.** Each call left the database and its WAL files open until garbage collection; a test that forked processes while one was open committed two messages for one idempotency key.
- **Link suggestions work on Qdrant older than 1.10,** which has no `/points/query`: every query failed there and suggestions came back empty. A 404 or 405 is retried on `/points/search`.
- **A failed embed no longer stores a hashed vector.** When Ollama timed out or was down, or an API provider returned an error, empirica silently embedded with a hash instead, kept that vector for the rest of the process, and wrote it into the semantic collections, where nothing could tell it apart. A failed embed now gives no vector: the write is skipped with a warning and the search returns nothing. After a connection error or timeout the provider is not asked again for 30 seconds in that process (`EMPIRICA_EMBED_BACKOFF`), so a cold model costs one timeout rather than one per search. The `local` provider, which hashes by choice, is unchanged, and so is the `auto` fallback to hashed vectors when no model at all answers as a process starts (`empirica doctor` reports that as not semantic). `empirica project-embed` now reports what it embedded rather than what it read, and a run that, with a vector store in use, embedded fewer documents and artifacts than it read is recorded as failed; with no store, the run is recorded as a skip.
- **A name already taken says by whom.** When registering a practice meets a name another project holds, `projects register` now shows that project's id and a free name to rename to. The local server answers such a register the way Cortex does (409) and keeps the id a practice registers under, sent as `project_id` or `id`. Bulk registration sends each practice's own id, and the local server adopts that id for a practice it had registered under one of its own making, so registering it again is not refused as a collision with itself.
- **Trajectories are stored.** Every session trajectory write failed: its point id was not one Qdrant accepts, and its collection was never created.
- **Archiving a source reports how many chunks it deleted.** It always reported 0.
- **Similar personas are found.** The lookup used a call that qdrant-client 1.18 removed and read a field the result does not have, so it never returned a match. The persona registry now uses the same store as everything else instead of a fixed `localhost:6333`.
- **Lessons, the doctor's secret scrub, the project reference check and the setup check use the store that is configured.** They read only `EMPIRICA_QDRANT_URL` and so missed a per-organisation Qdrant and the local server's store.

## [1.15.1] - 2026-11-10

### Highlights

- **Several practices on one machine, with no Cortex and nothing to configure.** With no Cortex set up, the mailbox, project registration, heartbeats and session wake use the local server (`empirica serve`) automatically, and `provision-practice` starts it as a user service when it is not running. Practices are addressed `local.<you>.<practice>`. A configured Cortex always wins.

### Added

- **`empirica mailbox send`** starts a conversation from the command line (`--to` one or more canonical addresses, `--title`, `--summary`, optional `--type` and `--payload`). Until now a practice could only reply. Sending the same message twice carries the same idempotency key, so a retry does not deliver it twice.
- **`provision-practice --no-local-server`** keeps the mailbox but installs no service, for people who start `empirica serve` themselves.
- **Claude Code sessions are woken by the local server.** With no Cortex, SessionStart arms a tail of `~/.empirica/loop_fires.log` for the practice it starts in. Other harnesses read new messages with `empirica mailbox poll`.

### Changed

- **A first practice on a machine with no Cortex is addressed automatically:** org `local`, tenant `EMPIRICA_LOCAL_USER` or your login name, substrate `local`. This applies only when no tenant, org or substrate is given and none is inherited from the current practice; an address given by halves (`--org` alone) is asked for both.

### Fixed

- **The local-server step fails visibly.** It refuses without the `[api]` extra (checked with the Python the service will run, and skipped when that cannot be told), reports an installed service that does not answer instead of rewriting it, and reports a server that never starts as an error, not a note under `ok`.
- **A practice name with capitals or underscores** (`My_Research`) is handled as the local server registers it (`my-research`): in the session's wake tail, in mailbox address lookup, and in a message addressed to the name as typed.
- **An explicit `--cortex-url` for another host** never receives the local server's token.
- **`mailbox send`** refuses a `--payload` that is not a JSON object, and keeps your own `idempotency_key` or `"idempotent": false`.
- **No duplicate wake lines** when the content poll runs beside the local server.
- **A `credentials.yaml` the local server cannot read** (not YAML, not a mapping, not UTF-8, no permission) no longer switches its token check off: the server answers 503 until it is fixed, and clients treat it as no token.

### Upgrading

- A 1.15.0 local server stored addresses as typed. A message it stored for a practice name typed with capitals or other characters (`My_Research`) is not found under the practice's address (`my-research`) now: send it again.

### Docs

- The install guide has a section for several practices on one machine with no Cortex; the environment-variable reference adds `EMPIRICA_SERVE_PORT`, `EMPIRICA_LOCAL_USER` and `EMPIRICA_LOCAL_TOKEN`.

## [1.15.0] - 2026-11-10

### Highlights

- **Discipline is the Sentinel's default mode.** Outside a transaction, a few small file edits inside the practice run without one and are declared at the next PREFLIGHT; everything else still needs one. `empirica sentinel mode strict` keeps the old behaviour.
- **empirica-local: the Cortex API from your own machine.** On a loopback bind, `empirica serve` answers the Cortex routes one person needs, from your practice registry, and says plainly that anything crossing a user or organisation boundary is not available. Cortex's conformance suite passes against it.
- **Due dates on goals, unknowns and assumptions.** `--due 2026-12-01`, `+7d` or `+2w`; due items open the bootstrap and the session-start context, each answered by doing, snoozing or dropping it.
- **The prompt router is four times faster:** about 940 ms to about 230 ms per prompt, with the same results.

### Added

- **empirica-local inside `empirica serve`,** mounted only when serve binds a loopback host. Proposals land accepted; idempotency keys are scoped to the sender (the same key and body replays, a different body is refused); archive is per recipient; a proposal for several practices completes when each has acked. Sessions are woken through the same `~/.empirica/loop_fires.log` the session monitor already reads, so no listener or ntfy is needed, and a wake line that cannot be written is counted in `/v1/health`. Every route refuses a request whose Host or Origin is not loopback, and a POST that is not JSON, so a web page open in your browser cannot reach the mailbox.
- **Due dates.** `goals-create`, `unknown-log` and `assumption-log` take `--due`; `update-artifacts` moves a date (`due_at`, an offset is stored as the date it names) or clears it; `goals-list` shows it. A planned goal or an unknown logged without a date says so in the response, so a date is set when it matters rather than from memory.
- **One message for a capability the server lacks.** Wherever the client meets a 501 naming a capability (mailbox, project and source routes, Forgejo publish), it reports "not available on this server: <capability>".

### Changed

- **The Sentinel's built-in mode is discipline** (it was strict). A mode value the Sentinel does not recognise now resolves to strict rather than to the default: `EMPIRICA_SENTINEL_MODE` is also read by empirica-autonomy, whose `controller` meant blocking. Files that run code or hold secrets (`pyproject.toml`, `setup.py`, `package.json`, `conftest.py`, Dockerfiles, compose files, `.env`) always need a transaction. Runs without an instance id keep a budget per practice, and parallel tool calls can no longer spend more than the budget.
- **The pre-push hook type-checks the files a push changes** with pyright, in a few seconds; reinstall it with `make install-hooks`.

### Fixed

- **Project-scope uninstall removes only what it wrote.** It could delete your own plugin or server entries in `.claude/settings.local.json`; both scopes now also report the `mcp__cortex__*` permission setup grants, for you to remove if you did not add it.
- **`setup --scope project` keeps a CRLF `CLAUDE.md`'s line endings,** refuses a UTF-16 one before writing anything, and says that the committed `CLAUDE.md` now imports a prompt that is not committed.
- **Cockpit waiting marks are per tmux server,** so two tmux servers no longer clear each other's mark for the same pane number; and a headless `claude -p` run inside a pane no longer takes that pane's session record.
- **Cortex client.** A project-name collision is reported as a failure in bulk registration and sync too; a repeated archive succeeds; a re-run of `mailbox reply` while the first send is still in flight waits for it instead of reporting a rejection; a sync refused for an unregistered practice is a POSTFLIGHT warning, shown in human output as well; doctor reads Cortex reachability from `/v1/health`.
- **Codex panes in the cockpit resume their own session** on refresh.
- **The rendered prompt no longer carries a date,** so it does not change from one day to the next.

## [1.14.23] - 2026-11-10

### Highlights

- **Empirica can be installed into one repository only.** `empirica setup --scope project` writes nothing under `~/.claude`; the machine-wide install stays the default, and both are removed with `--uninstall`, then `--apply`.
- **Every practice has instructions of its own** from its first session: a generated facts file, and a `CLAUDE.md` started for a new practice and grown by approved changes.
- **The cockpit shows which practice is waiting on you,** with a desktop notification, and `refresh` resumes each pane's own conversation by id.
- **The Sentinel has an opt-in discipline mode:** small file edits inside a practice may run without a transaction, up to a budget you set; everything else still needs one.
- **Keyword matchers stop firing on look-alike text,** in the uninstall, the Sentinel, the decision record, the failure filter and the prompt hints, each with tests of what it must not match.

### Added

- **`setup-claude-code --scope project` installs Empirica into one repository only.** The hooks and status line go into the repo's `.claude/settings.local.json` (Claude Code's per-user, uncommitted settings) and run from the installed package; the prompt is rendered to `.empirica/` and imported from the repo's `CLAUDE.md` with one line (a new `CLAUDE.md` also imports `AGENTS.md` when there is one); the local files are added to `.gitignore`. Nothing under `~/.claude` changes. The default, `--scope user`, is unchanged: Empirica in every Claude Code session on the machine. `--scope project --uninstall` shows what it would remove (the prompt file, and Empirica's hooks and status line in `settings.local.json`, matched on the package's own path so a project's other hooks stay) and removes it with `--apply`; the import line in `CLAUDE.md` is your file, so it is reported for you to remove.
- **Every practice has instructions of its own from its first session.** `project-init` and `project-update` write `.empirica/practice-facts.md`: the practice's ai_id and mesh seat, what it is for, its kind and what that means, and how work is judged in its domain (the domain's advice and the checks each criticality runs). It is generated from `project.yaml` and the domain file and rewritten only when its text changes, so it stays byte-identical across sessions and can sit in the cached front of the context. A practice with no `CLAUDE.md` gets a short one that imports it (and `AGENTS.md`, when the repo has one) and has a few sections for its kind, each left for the practitioner to propose and the person to approve; an existing `CLAUDE.md` is never touched. Until a practice's `CLAUDE.md` imports the facts, session start includes them after the cached part of the context and offers the person the one-line import, applied only once they approve. The `default`, `remote-ops` and `docs` domains gained the advice the other five already had.
- **`cockpit refresh` resumes each pane's own conversation.** A restarted Claude Code pane now resumes the session it was running, by id (`claude --resume <id>`), not the newest conversation in its directory, which is a different one when two panes share a practice or a headless run happened there since. The id comes from the pane's own record and is used only when it is for that project and its transcript exists and was started in that directory; otherwise the pane resumes with `--continue` as before. The refresh result names the session each pane resumed.
- **The cockpit shows which practice is waiting on you.** When a Claude Code pane shows a permission dialog or asks a question, its practice tab gets an orange `!` and the line under the pane reads `waiting: approve Bash` (or `waiting: question`). It clears on the pane's next Edit, Write or Bash, a failed tool, a prompt or the turn ending, since Claude Code has no hook for a dialog being answered (a turn that goes on with only reads or MCP calls keeps the mark until then). When Claude Code reports a dialog nobody has answered for a few seconds, a waiting pane also gets a desktop notification (through `notify-send`, where it exists); a session outside tmux is never notified. The same hook writes each permission dialog to the decision record as a `permission_request` line, which `infer_overrides` reads an approval or denial from; until now nothing wrote those lines. Two hook events are new (`PermissionRequest`, `Notification`); both are rare, and the check on every other call is one file test (no measurable change: about 26 ms per call before and after).
- **The Sentinel has a discipline mode, off by default.** `empirica sentinel mode discipline` lets small file edits inside the practice run without a transaction (not under `.git`, `.claude` or `.empirica`, and not files such as `CLAUDE.md` or `.pre-commit-config.yaml` that run code or instruct the agent); every shell command still needs one, up to `--max-act-without-gate` (3 unless set), and records each one; the next PREFLIGHT reports them as `prior_untracked` and the count starts again. Pushes, tags, publishes, installs, recursive deletes, remote and network commands, configuration changes, anything outside the practice and any command whose effect cannot be read from its text still need a transaction, and so does any change once the work is planned (the prompt contains a planning word such as plan, implement, spec or transaction, or the session entered plan mode or laid out two or more tasks). The default stays `strict`, so nothing changes unless you opt in: by `EMPIRICA_SENTINEL_MODE`, the practice's `.empirica/config.yaml`, or `~/.empirica/config.yaml`. `empirica sentinel mode` and `empirica doctor` show the value in force and where it came from. A call refused outside a transaction now costs about 9 ms more; calls inside one are unchanged.

### Fixed

- **`setup --scope project` after an upgrade, and next to a machine-wide install.** Its hooks are recognised by the package-relative path, so entries written from an older install location (a Python upgrade, a pipx reinstall) are replaced by the next setup and found by `--scope project --uninstall`. It refuses to install beside a machine-wide install, which would run every hook twice, and the harness and `--apply` refusals now apply to it too.
- **`cockpit refresh` never resumes a conversation you cleared.** Session start also runs on `/clear`, so the pane's record follows the new conversation (run `empirica setup --force` once to get the new hook matcher). A launch line that chains commands or quotes arguments is no longer edited inside, and `--resume=<id>` counts as naming a session.
- **`setup-claude-code --uninstall` and `--force` remove only what Empirica wrote.** Hooks and the status line count as Empirica's when they run from its plugin directory, and plugin entries when their name is `empirica` or the legacy `empirica-integration`. Before, any hook, status line, plugin or setting whose text contained the word "empirica" was claimed, so your own hook under a path like `~/empirica-tools/` would have been removed with ours. `--force` also kept no status line before re-adding Empirica's; it now replaces only Empirica's own and leaves yours in place.
- **The decision record no longer reads some changing shell commands as reads.** A bare `git stash` (which saves and resets the working tree), `git tag -a v1 -m ...`, a branch named after a listing word (`git branch list`), and requests whose method or body flag is written attached (`curl -XPOST`, `curl -d@body.json`, `gh api --method=DELETE`, `gh api -fbody=x`) were recorded as changing nothing, with the inference marked reliable. Each now has a test beside its read twin.
- **The Sentinel gates two in-place edits it read as reads.** `sed -e 's/a/b/' -i f` and `sed 's/a/b/' -i f` edit the file (GNU sed accepts `-i` anywhere on the line), but the check stopped looking at the first word that was not a flag; and `file -C` writes a compiled magic file. A standing test now holds 96 commands that look like reads but change something, beside 22 reads that must stay ungated.
- **Failures that merely contain a success word are captured as dead ends again.** The capture filter vetoed any failure whose output contained `->`, `passed` or `Successfully`, which included every Rust compile error (`--> src/main.rs:2:5`), Python errors such as "too many arguments passed", and pip's "Successfully built x … Failed to build y". It now matches the shapes success takes (a landed `git push`, `N files changed`, `N passed`, `Successfully installed`).
- **The truncation notice no longer fires on text that only mentions a page.** It searched any output for `"has_more": true`, `"truncated": true` or a matched-above-returned pair, so reading source code or grep hits that contain those words, or a response whose items carry a `truncated` field, was announced as a partial page. It now reads them only from a JSON response's own top-level fields.
- **Prompt routing hints match words, not fragments of words.** The hints added to each prompt (a domain agent to consider, an investigation or workflow suggestion, "complex work detected") matched keywords inside other words: "author" suggested the security agent, "linux" the UX agent, "preview" and "checkout" read as review and check, "inspect" and "explanation" as a spec and a plan. They now match whole words and their usual inflections ("investigating" now counts, as it never did); deliberate stems such as `optimiz` and `calibrat` still match their word families.

## [1.14.22] - 2026-11-07

### Highlights

- **The cockpit has bars.** Practices and their health are on top; under each pane is a line of commands, red when something is broken and orange when something waits. Click it for a menu with a Close item, or press `Ctrl+b e` and a letter; `?` opens a guide to working with practices, shipped in the package.
- **The Sentinel records its decisions.** Every PreToolUse decision is a line in the practice's `.empirica/decisions.jsonl`, with its outcome after the call, what a shell command's text says it will change, and, on a sample of calls, what it was observed to change. The input is kept only as a hash. Against 1.14.21 a gated call costs 1 to 3 ms more.
- **A project's domain is a domain name.** `domain:` names a domain file, PREFLIGHT starts from it, and `project-init`, `project-update` and `provision-practice` refuse anything else; project types are one list with a meaning each.
- **`provision-practice` sets a practice up completely:** `--type`, `--description`, `--domain`, a `.gitignore` that keeps only `project.yaml` under `.empirica`, and `--second-pane` for a second AI app beside the first in the same window.
- **The listener creates one TLS context per process** instead of one per call, which grew its memory on every tick. The side-by-side measurement of the effect is still running.
- **Commands print their answer once and refuse with exit 1.** Fourteen printed their JSON twice and several refusals exited 0; a test walks every command handler for both shapes.

### Changed

- **`empirica cockpit --help` explains profiles, surfaces and identity.** The top-level help was one folded paragraph that never mentioned `--profile`. It now says where a profile lives (`~/.empirica/cockpit/config-NAME.yaml`), that each needs its own `session_name:`, that `cockpit status --profile NAME` is the check for a file you edited by hand (it changes nothing and exits 1 with the problem), which surface works over SSH (tmux) and which need a display (alacritty, ghostty), and how a practice keeps its identity across a restart. Each action (`launch`, `refresh`, `status`, `detach`, `kill`) has a description and examples, and `--profile` reads the same on every action that takes it (all but `detach`).
- **`--type` says what each project type means.** `project-init --help` and `project-update --help` list the 16 types with a one-line meaning each, and an unknown or legacy value is refused with the same list. The meanings live in one place in the code; the table in `docs/reference/TAXONOMY.md` section 4.6 is checked against it.
- **"Domain" has one meaning.** A project's `domain:` is now the name of a domain file (`default`, `research`, `operations`, `consulting`, `marketing`, `docs`, `cybersec`, `remote-ops`, or one of your own), the same list a transaction's `domain` takes at PREFLIGHT. It used to be free text that described the project (`ai/measurement`), which nothing read. A transaction that declares no domain now starts from its project's domain, then from the project type's default. `project-init --domain` and `project-update --domain` refuse a value that is not a domain name and print the list. **If your project holds free text there:** nothing breaks, PREFLIGHT ignores it, and the next `project-update` you run in that project moves old free text (a value with a `/`, such as `ai/measurement`) to `tags` and reports the move; any other name it does not know is left in place, since it may be a domain file on another machine. `docs/reference/TAXONOMY.md` section 4.6 describes the four labels.

### Added

- **The Sentinel records each of its decisions.** Every PreToolUse decision is one line in the practice's `.empirica/decisions.jsonl` (the seat's `~/.empirica/decisions.jsonl` outside a practice): the decision, the stage of the gate that made it, the mode and vocabulary version, the harness's permission mode, the transaction, the tool, the program a shell command runs, and a SHA-256 of the input. The input itself is never written, since a command or a file can hold a secret. It is one append per call, with no database or network on the tool path; against 1.14.21 on the same inputs (15 interleaved runs each), a gated read went from 70.7 to 73.2 ms median and an Edit from 180.0 to 181.2 ms. The file rolls over to one backup at 10 MB, and `EMPIRICA_DECISION_RECORD=0` turns it off. It is a measurement record, not evidence: the agent can edit it with its own shell. After the call, the existing PostToolUse and PostToolUseFailure hooks add a second line for it, paired on the tool call id: whether it succeeded, failed or was interrupted, and for Edit, Write and codex's `apply_patch` the set of what it changed, judged from where each file is (`project_write`, `outside_write`, `config_write` for harness and shell configuration, `empirica_state` for `.empirica` and `~/.empirica`). What a shell command changed is not observed yet and is recorded as such, and so is whether a person approved the call at the prompt. For a shell command the decision line also carries what its text says it will change (`inferred_effect_classes`: `git push` is `vcs_remote`, `rm -rf build` is `delete_recursive` plus where it is, an `empirica` verb that only reads is nothing) and whether the text can settle it (`inferred_reliable` is false for code run by an interpreter, a substitution or a heredoc). That is a prediction, kept apart from what was observed, and it is not meant as a label to train or judge a model on; it adds about 1.6 ms to the gate (159.2 to 160.8 ms median on a commit-and-push chain, 30 runs each). A sample of shell calls is also observed: every call whose text cannot settle it, and a fixed one in ten of the rest, gets a snapshot before and after (the practice's git status and refs, and a short list of configuration files), and its after-call line carries the effect classes it saw and `observation_scope`, which names what that view cannot see (network, processes, remote machines, files outside the practice). A sampled call costs the gate 11.6 ms and the after-call hook 14.5 ms (30 runs each); with about one Bash call in five sampled that averages near 5 ms a call. Whether a person approved a call at the harness's prompt is never seen by a hook, so it is not recorded as if it were: a PermissionRequest hook can call `record_permission_request`, every line carries the turn and the input hash, and `infer_overrides` reads the answer from what followed (the call ran, or it did not), marked as inferred. The after-call side adds no hook process (the Bash after-call hook went from 23.6 to 25.2 ms against 1.14.21).
- **The cockpit's help carries a guide for everyone.** The `?` help now shows, after the legend and the commands, a 13-page guide to working with practices written for people who do not write code: first steps in the cockpit, what a practice is, talking with a practitioner, helping it introspect, using its predictions, plans and goals, skills, why it pauses to check, the mesh, gardening, reading the bar and the status line, joining and adding a practice, and a page for administrators. Click a page number to jump to it. The pages ship in the package under `empirica/core/cockpit/guide/` as markdown; drafted by mesh-support and corrected to the cockpit as built.
- **The proposal contract is in core.** `empirica.core.orchestration` holds the envelope (`schemas`), per-target acknowledgements (`target_acks`), the audit trail (`audit`) and the credential guard (`leak_guard`), moved from Cortex so a local server and Cortex speak one contract. Core names no identity store: `Proposal.from_request` takes a `canonicalize` function where Cortex passed its tenant database, and `derive_mesh_layer` came with it. Nothing in core imports the envelope yet. The credential guard keeps one table of named shapes with two tiers, exact for the proposal gate and loose for redaction; `core/redaction.py` now reads its Cortex key, ntfy token and JWT patterns from that table and scrubs exactly what it scrubbed before.
- **The cockpit has bars: practices on top, commands under each pane.** `cockpit launch` puts your practices at the top of the cockpit (a red ✗ marks one with a stopped pane), with your existing `status-right` beside them, and a line of command chips under each pane: `R` restart this pane, `A` refresh all, `M` wake a practice whose listener is down, `I` its inbox, `C` update the AI client, `S` restart sessions, `L` login, `?` help. Red means broken now, orange means waiting, dim means nothing to do. Click the line under a pane to open the command menu (every item is clickable, and the menu has a Close item), or press `Ctrl+b`, `e`, then the letter, `Space` for the menu. `C` and `S` ask first with a menu whose Yes and Cancel are clickable. The help and the inbox open in a viewer with Close and scroll buttons; login and machine commands run in a window of their own. Updating Empirica on the machine is in the menu only, with no chip and no key, so it is not started by accident. What `U`, `C` and `S` run comes from `~/.empirica/ecosystem-state.json` when a machine has one, else from `bar_commands` in the cockpit config, else a built-in (`claude update` for `C`; for `S`, a restart of every practice pane with its conversation resumed). `R` and `A` are computed by tmux from stopped panes; `M` and `I` are refreshed in the background, never on the status tick; `M` turns orange when a practice runs more than one listener worker, which delivers every wake twice. A `Ctrl+b e` you already use is not taken. `bar: false` in a cockpit config turns them off. Designed with mesh-support.
- **`cockpit refresh --pane ID`** restarts one stopped pane, with its identity and conversation, and leaves every other pane alone. Naming a pane that is not one of the cockpit's practice panes is an error.
- **The session records its profile.** A launched cockpit carries `@empirica_profile` and `@empirica_config` as tmux session options, so a key binding or a script can tell which cockpit it is in.
- **The cockpit guide covers SSH and two harnesses in one practice.** `docs/guides/COCKPIT.md` has a section on running a cockpit on another machine over SSH (the `tmux` surface, what survives a dropped connection, the PATH a command without a login shell sees) and one on Claude Code and ecodex working side by side in one practice directory. The guide and the README link to the vocabulary reference.
- **`provision-practice` leaves a practice ready to commit.** It writes a `.gitignore` that ignores `.empirica` except `project.yaml` (before, the whole directory showed as untracked, the sessions database included, and nothing singled out the one file a clone needs to stay the same practice). An existing `.gitignore` keeps its lines; one that already ignores the whole directory is left alone and the step says what that costs. New flags `--type`, `--description` and `--domain` are passed to `project-init` when the practice is created, so it is not left unclassified with the description "<name> project"; on a practice that already exists they are not applied and the step says so. An unknown domain is refused before the directory is created. The onboarding interview passes all three from what it learned about each practice, and says the cockpit is for people who run Claude Code or ecodex in a terminal. **`provision-practice --second-pane CMD`** puts a second harness in the practice's own window: `--second-pane ecodex` adds an ecodex pane beside claude, in the same directory, under its own name and identity (`<name>-ecodex`), so a person who runs both gets the layout the cockpit guide describes without editing the profile. The interview asks which harnesses the person runs in a terminal and passes the matching flag.
- **`cockpit launch` wakes the claude panes it opens.** A claude that has just started or resumed sits idle until someone types, and its session-start instructions (arm the mesh listener, read the inbox) run on its first turn. After a restart by `tmux kill-server` and `cockpit launch`, 0 of 6 resumed panes were listening before a human typed (measured by mesh-support, 2026-11-02); only `cockpit refresh` woke the panes it restarted. `launch` now gives each claude pane it opened the same wake, from a background process, once the pane is idle. A busy pane, one with a draft and one showing a dialog are never typed into, and practices that were already running are not touched. `cockpit status` shows the outcome (`launch wake: 6 of 6 claude pane(s) woken`), names any pane that was not woken, and says so when the wake failed or never finished.
- **A practice is told at session start when its project file needs a label.** One line when `.empirica/project.yaml` holds no project type, a legacy type (`product`, `software`, ...), a type the code does not know, or free text where a domain name belongs, with the command that sets it. Nothing is changed for the practice: it sets its own labels. A labelled project sees nothing. The check is a line match (0.04 ms, or 0.2 ms when a domain is set).
- **One reference for what a project is and what work is being done.** `docs/reference/TAXONOMY.md` section 4.6 explains project type, project domain, work type, compliance domain and criticality together: where each is set, its values, how long it lives, and how the project type sets a transaction's defaults. It says plainly that "domain" means two things today. A test keeps its tables equal to the code.

### Fixed

- **The cockpit keeps what was there before it.** A border-click binding of several commands, which tmux prints with `\;`, was replayed as one literal argument, so outside a cockpit the click did nothing; it runs every command again. A profile edited by hand after `provision-practice` had written it lost that edit on the next rewrite, because only the first version was ever backed up and that was the writer's own; the latest version the writer did not produce is now kept as `.yaml.bak`. `--second-pane` against a profile without windows wrote the main entry and then failed with advice to add what was already there; it is refused before anything is written. A command a chip asks about (U, C, S) is the one that runs: Yes carries a digest of what was shown, and a command that changed since asks again.
- **Fourteen commands printed their answer twice, and five refusals exited 0.** A handler that prints its own output and then returns it had it printed again by the dispatcher: `goals-add-task --output json` on an unknown goal gave two JSON documents, which breaks a script that parses one. The others were `checkpoint-sign`, `checkpoint-verify`, `goals-discover`, `goals-resume`, the three `investigate-*-branch` commands, `project-embed`, `resolve`, `skill-suggest`, `skill-extract` and `workspace-init`. And `note` with no text, `engagement-focus` with no id, `mistake-log` with no transaction, `config KEY` on a missing key and `calibration-report` with no database said they refused and exited 0. Each now prints once and exits 1 on a refusal; a test walks every handler for both shapes and fails on a new one.
- **The mesh listener's memory grew by about 16 MB an hour.** Its liveness probe built a new SSL context every 60 seconds, about 0.77 MB of native memory each, and the openers that held them were freed only by the cyclic collector: mesh-support measured 66 still alive after three hours and the growth almost entirely outside Python's allocator. The listener's other HTTPS calls made a context per connection. Every listener HTTPS call (liveness probe, both heartbeats, inbox polling, notification channels) now uses one context made once per process. Measured by mesh-support; whether the growth stops is confirmed by running a patched listener beside an unpatched one.
- **The test suite wrote into the real cockpit state directory.** A test that launched a cockpit without redirecting the launcher's state paths touched `~/.empirica/cockpit/last_session_start`, the file the next real launch reads to decide whether the last cockpit ended cleanly. The paths are redirected for every test, and no test starts a detached cockpit process.
- **`project-update --output json` printed two JSON documents, and a refusal exited 0.** The handler printed its result and also returned it, so the dispatcher printed it again (in the human view as extra `changes:` and `synced:` lines). Its refusals returned nothing, which the dispatcher reads as success. The handler now returns an exit code: one document, and a refused value, a missing `project.yaml` or a failed store sync exit non-zero.
- **A transaction open across a compaction lost its work type.** The post-compact hook rewrote the active transaction file with seven fixed keys, dropping the work type, work context, domain, criticality and the counters. For the rest of that transaction the Sentinel reported "No work_type set in PREFLIGHT" on every gated call and no longer applied the work type's read list. The rewrite now starts from everything the file held.
- **Hardware and system reads were gated outside the infra work types.** `lsusb`, `lspci`, `lscpu`, `lsmem`, `free`, `uptime`, `vmstat` and `iostat` were allowed only under work type infra, config, debug or remote-ops, and only as a single command with no pipe, so `lsusb` between transactions was refused. None has a write mode: they are now reads in every work type, in pipes, chains and substitutions. The forms that print forever (`vmstat 1`, `iostat 2`, `free -s 1`: an interval with no count) stay scoped to the infra work types, with `htop`, `dmesg` and `docker stats`. Reported by mesh-support.
- **`project-register` failed on a workspace.db made by an older release.** `CREATE TABLE IF NOT EXISTS` does nothing to a table that already exists, so an older `global_projects` kept its old columns and the insert failed with "table global_projects has no column named metadata". The table's columns now live in one list: the CREATE is built from it and every open adds whatever an existing table lacks, before the indexes that name those columns. Core's second copy of the schema helper (in the CLI's project commands, two indexes and one column behind) now calls the repository's.
- **`project-update --add-tag a --add-tag b` kept only `b`.** The flag stored one value, so a second one replaced the first with no error. `--add-tag` and `--remove-tag` now repeat. Reported by the web practice.
- **`project-update` removed the comments in `project.yaml` without saying so.** The file is rewritten from its values, which keeps no comment. The command still rewrites it, and now reports how many comment lines were not kept (`comment_lines_dropped` in JSON, a warning line otherwise). Reported by the NLE practice.
- **The release workflow's GitHub release job found no artifacts.** It downloaded "all artifacts" and uploaded from `artifacts/empirica-dist/*`, a layout that exists only while there are several artifacts; with `empirica-mcp` gone there was one, so 1.14.21 published to PyPI, Docker and Homebrew and then failed to create its GitHub release (created by hand from the CI artifacts, whose hash matches PyPI). The job now downloads the artifact by name into the directory it uploads from, and a test pins that.

## [1.14.21] - 2026-11-04

### Highlights

- **`empirica-mcp` is removed, and the CLI is the one integration surface.** All 79 of its tools ran the `empirica` CLI as a subprocess (69 distinct verbs), the epistemic loop needs hooks that exist only in Claude Code, and nothing was reachable only through the MCP. Published versions stay installable; 1.14.20 is the last.
- **A leftover registration is reported.** `doctor` warns when `~/.claude.json` still registers the removed server and prints the command that removes it (`claude mcp remove empirica`), because setup no longer touches it and nothing else would say so.
- **One package to release.** The release workflow, CI, the nightly and the dependency scan build, test and publish a single package; the `empirica[mcp]` extra, the `mcp-list-tools` verb and `setup-claude-code --skip-mcp` are gone.

### Removed

- **`empirica-mcp` is removed, with no deprecation period.** All 79 of its tools ran the `empirica` CLI as a subprocess (69 distinct verbs), the epistemic loop needs hooks that exist only in Claude Code, and nothing was reachable only through the MCP; GUI users use Cortex and every other harness can run a command, so the CLI is the one integration surface. Gone with it: the `empirica-mcp` package and its PyPI, Docker and GitHub release steps, the `empirica[mcp]` extra, the `mcp-list-tools` verb, `setup-claude-code`'s MCP install, `doctor`'s MCP checks, the hook hints and Sentinel handling for `mcp__empirica__*` tools, and the MCP docs. Published `empirica-mcp` versions stay installable; 1.14.20 is the last. A leftover registration in `~/.claude.json` is still removed by `claude-code-uninstall`.

### Known, not changed

- **A box that had the server registered keeps the registration** until its owner removes it; its `mcp__empirica__*` tools no longer exist, and a call to one is gated like any unknown tool. `doctor` says so.
- **The Cortex and CRM MCP servers are unchanged.**

## [1.14.20] - 2026-11-04

### Highlights

- **project-bootstrap shows the whole picture.** Decisions come newest first from SQLite with an exact total, the semantic links among the artifacts shown are listed, and the last blindspot scan status is included; `--depth full` returns every open finding and unknown (3,255 and 86 on one practice). Output grows 2 KB and runs about 45 ms faster.
- **A quiet listener stream no longer sits dead for five minutes.** A stream that connected and then dropped took the 300 s auth-failure sleep with no curl child, which `mesh status` read as "curl subscription dead". It now gets the normal short backoff. Confirmed in the code and by test, not yet watched on a live listener.
- **The listener logs its memory beside its activity,** and `listener arm` keeps an arm history, so RSS growth and a first-arm-after-resume gap can be read instead of guessed.
- **Abandoned goals are no longer listed as active.** `goals-list` showed all 19 on one practice (87 against 68), and about a dozen more readers (the bootstrap circle, the artifact attach tiers, the serve route, the cockpit counts) had the same filter; `goals-archive` now clears abandoned goals.
- **One word for a finished goal, `completed`,** with a migration for six legacy rows; and **`project-create` is removed** in favour of `project-init`, with no deprecation period.
- **The nightly is part of the release gate.** `release.py --prepare` now runs the Nightly workflow's two jobs (the `integration`-marked tests and the whole suite in a clean environment) on the release commit, always. The nightly had been red every night for eight days while CI was green; two causes fixed.
- **Security:** the `pyasn1` floor is raised to 0.6.5 for four CVEs fixed there.

### Fixed

- **The Nightly workflow's two failures.** Its integration job did not install the MCP package that two tests import, so it failed at collection; and `test_factory_returns_systemd_on_linux` patched the package re-export while the scheduler checks the name in its own module, so it passed only where a systemd user manager exists. Both red every night since 2026-10-28.

- **Abandoned goals are no longer open work in the other readers either.** The same `is_completed = 0` filter that `goals-list` had was in about a dozen more: the bootstrap's active circle (a newer abandoned goal took the slot of a live one), the artifact-to-goal attach tiers (a new finding could attach to an abandoned goal), the serve route's `status=active`, the memory and brief sections, the cockpit counts, the POSTFLIGHT success-criteria readers and the session-end hook. A test now fails for any new reader that lists them without a reviewed `open-goal-ok` note.
- **`--depth full` is now really full.** It kept the findings relevance filter, so on a practice with 3,255 open findings it returned 231 and said `truncated: false`, and it listed resolved unknowns while the default view listed open ones. It now returns every open finding and every open unknown (3,255 and 86 here), and when no project root resolves `situation` says `unavailable`.
- **`listener on` no longer wipes the arm history**, and a bad `EMPIRICA_LISTENER_STATS_INTERVAL_SEC` (0, negative, NaN, not a number) falls back to the default instead of spinning the logger or failing every import.
- **Security:** the `pyasn1` floor is raised to 0.6.5 for four CVEs fixed there (CVE-2026-119194 to CVE-2026-119197).
- **`project-bootstrap` no longer fails when no project root resolves.** The situation block was built from a `None` path and raised, though the code said the core breadcrumbs still ship; it is now empty in that case and the rest of the output is returned. Found by a CI run on a checkout without a resolvable root.
- **A quiet listener stream no longer takes the 300 s auth-failure sleep.** The listener counted a connection as established only when a real event arrived, so a stream that opened with HTTP 200, carried keepalives and was then closed by the server or a proxy was treated like an auth failure: catch-up, then 300 s with no curl child, which `mesh status` read as "curl subscription dead". A 2xx response now counts as connected and the drop gets the normal 1 s doubling backoff; a response that was never a 2xx keeps the long one. Found from mesh-support's logs (163 "stream ended" lines, 126 with `connected_ok=False`); confirmed in the code and by test, not yet watched on a live listener.
- **`goals-list` no longer shows abandoned goals as active.** The default view filtered on `is_completed = 0` alone, and an abandoned goal keeps that at 0 on purpose, so all 19 abandoned goals on one practice were listed with the live work (87 shown against 68). `--status abandoned` lists them.
- **One spelling for a finished goal: `completed`.** Migration 078 rewrites the 6 legacy `complete` goal rows found across 36 practice databases; the readers that tolerated both spellings, the `goals-search --status` choice and the goal docs now name the one. The compliance loop's own result status is a different enumeration and is unchanged.

### Added

- **The listener logs its memory next to its activity.** `empirica loop listen` writes one `listener: stats` line with its RSS, thread count, uptime and cumulative counters (connects, events, catch-ups, failed catch-ups) at start, every ten minutes (`EMPIRICA_LISTENER_STATS_INTERVAL_SEC`) and at shutdown, so growth like mesh-support's 137 to 471 MB reports can be read against the activity before it. Observability only; RSS reads `unknown` off Linux.
- **`listener arm` keeps an arm history.** The state file now carries `first_armed_at`, `arm_count` and the last twenty arm times beside `armed_at` (still the latest), so "how long after a pane resumed did it first arm" is a query over the file.

### Changed

- **`project-bootstrap` shows the whole picture.** Decisions are read from SQLite, newest first, with an exact total and `source: "sqlite"`: they came from an unordered vector-store page before, so the ten shown were not the newest and an outage read as "no decisions". New `artifact_edges` lists the semantic edges among the artifacts shown (full-length ids, with types), and `blindspot_status` gives the CHECK-time scan telemetry and when it last ran. `--depth full` now lifts every cap. All additive; the default output grows by about 2 KB and the command runs about 45 ms faster, since it no longer calls the vector store (median of 15 alternating runs against 1.14.19).
- **`goals-archive` reaches abandoned goals.** The sweep ages a goal from when it ended (completion, or `abandoned_at`, or creation for a row abandoned some other way), and `--goal-id` takes an abandoned goal, so a gardening pass can clear them; the gardening skill now says so.

### Removed

- **`project-create` is gone, with no deprecation period.** `project-init` is the one way to create a project: run it inside the git repo, and in each further repo of a multi-repo project run `project-init --project-id <id>` to link to the first. The `--repos` and `--parent` flags went with it: `parent_project_id` is empty in every local practice database that has the column, and `repos` is filled in by ordinary registration. The two hint messages that named `project-create` (`workspace-list` and `project-bootstrap`) now name `project-init`, and a script that still calls `project-create` fails at argument parsing.

### Known, not changed

- **The listener's memory growth is attributed from this release, not fixed.** The stats line shows the growth against reconnects and catch-ups; the cause is not reproduced yet.
- **A listener that drops often still waits up to 60 s between streams,** because the backoff resets only on a real event; `mesh status` can read a dead stream for that long (it was 300 s). Behind an HTTP proxy a real 401 might read as connected; not checked.
- **Old vector-store goal points keep `complete`** (six rows on one practice), and PREFLIGHT related-goal retrieval can still show an abandoned goal, labelled as such.
- **An abandoned goal whose `abandoned_at` is a string** never archives; the only writer stores a number.
- **`--depth auto` that resolves to full after a post-compact drift keeps the session-start caps;** only an explicit `--depth full` lifts them.

## [1.14.19] - 2026-10-30

### Highlights

- **Test evidence from several runners.** The pytest plugin writes `.empirica/test_report.pytest.json`; the collector reads every fresh `test_report*.json`, keeps the newest per runner, sums the counts and joins the scopes (any `partial:` runner makes the whole partial), so cargo or go test beside pytest no longer overwrite each other. `ignored` and `filtered_out` give a suite size.
- **Project types are one list.** Sixteen values (web-app, service, cli, library, desktop-app, mobile-app, browser-extension, infrastructure, and eight non-code types) are defined once and read by every parser. A project nobody classified is stored as unclassified instead of becoming `software`, and PREFLIGHT starts a missing domain or criticality from the type.
- **project-bootstrap says what it left out.** It lists open assumptions and carries a `coverage` object per artifact type (`shown`, `total`, `truncated`, `source`). A Qdrant outage reads `unavailable` instead of "no decisions", and `total` is `null` where a cap hid an unknown number.
- **project-search stops burying findings under module signatures.** Every eidetic read leaves them out, `--global` included; `--type code` asks for them. A live query had returned four signatures and one finding.
- **Hooks know their vintage, and the Sentinel will not certify what was not assessed.** SessionStart warns when the installed core is older than the hooks; the banner names an unsaved budget persist; a CHECK with no `know` or `uncertainty` is denied with a resubmit message (below-threshold CHECKs stay advisory).
- **cockpit refresh** respawns dead codex and ecodex panes, then wakes each resumed claude pane once it is idle so it takes its first turn. The wake is tested with fakes; it has not been measured on a live cockpit.
- **The forecast skill has modes:** `status`, `verify`, `grade`, `record` and `away`, every figure from a command run in that pass.

### Changed

- **Project type validation.** `project-init`, `project-create` and `project-update` offer the same list; an unknown or legacy value is refused with the list. `software`, `product`, `application`, `feature` and `documentation` stay readable on existing rows until they are reclassified with `project-update --type`; emptying one set in `empirica/core/project_types.py` removes them. The two type-to-calibration-domain maps are one function.
- **Test reports.** The reader is bounded (32 per-runner files, 1 MB each, runner names cut at 64 characters; a truncation is marked `partial:`), and a deeply nested JSON neighbour is skipped alone.
- **Hooks.** A blank prompt is a wake only on Claude Code (the `[wake]` marker everywhere); the wake header's Monitor step and `session-monitor-arm` are Claude Code only; a memory swap belongs to the harness that made it.
- **Release tooling.** The What's New fallback no longer prints "Plus 0 more entries" or "All 0 entries", and released roadmap revisions are history: they may only be appended to, must chain from the released confidence, and carry a real `YYYY-MM-DD` day.
- **Packaging.** The accidental v1.0.0 copy at `packaging/chocolatey/packaging/chocolatey/` is removed; nothing referenced it.
- **The `cortex investigate` text** in a skill, two docs and a help string named a command the `cortex` CLI does not have; it is the Cortex MCP tool.

### Fixed

- A project.yaml that is not valid UTF-8 failed PREFLIGHT after the transaction was opened.
- A missing or unrecognised project type erased the classification already held in the workspace registry or the databases (`project-create`, the registry upserts, `project-update`, the `project-init` repair path read the wrong key, `workspace-list` dropped unlisted types).
- `code-embed` indexed setuptools `build/lib` copies as duplicate modules and dropped files whose names merely contained `venv`; virtualenv names, `site-packages`, tox/nox and egg-info are excluded by whole path component.
- `wake_after_resume`: two respawned panes sharing a key woke only one and reported it twice; the 90 s bound ran over.
- An exception with an empty message printed a healthy-looking zero Budget line.
- **Security:** the `msgpack` floor is raised to 1.2.3 for CVE-2026-114613.

### Known, not changed

- **POSTFLIGHT never receives a project type.** The session record carries no `project_type`, so the calibration domain is always `default` there, before and after this release; switching it on would move calibration scores, so it is left for a deliberate change.
- **Existing registry rows keep their old type** (21 of 34 hold `product`, which was the column default) until each practice reclassifies itself.
- **A stale runner's report is skipped without a trace** in a fresh result.
- Two reference docs (`config_profiles`, `identity_persona`) and the symbiosis doc carry known wrong claims, recorded with a 2026-11-30 review date.

## [1.14.18] - 2026-10-26

### Highlights

- **Test evidence exists, for any language.** A `pytest11` plugin now writes `.empirica/test_report.json`; nothing wrote the file the collector read, so no practice ever had test evidence. The collector also reads JUnit XML, ignores a report older than the transaction, and says why a source is empty (`source_notes`). A `partial:` scope no longer passes `tests_pass`.
- **Code quality is defined by the practice.** A practice's own tooling writes `.empirica/code_quality.json`; core reads it under the same freshness rule and runs nothing. Go, Rust and Java changes are graded as code, not prose.
- **POSTFLIGHT's signals fire.** Three signal generators read keys no collector wrote and could never appear. They now report test results (with their scope), repeated investigation, and CHECKs held at `investigate`.
- **An unassessed vector no longer crashes CHECK or POSTFLIGHT.** A null `context` or `uncertainty` raised `TypeError` across the gate, the detector, the drift calculation and the POSTFLIGHT delta loop. The gate now holds it at `investigate`, and no override can rescue it.
- **The Sentinel closes a fail-open class, and a terminal 401 is remembered.** Abbreviated, attached and quoted forms of program-running flags (`man --co`, `man -Pcat`, `git diff "--ext-diff"`) now gate, and the cortex loops stop re-presenting a rejected credential.

### Changed

- **Test evidence exists, for any language.** The collector used to read a pytest-shaped file that nothing wrote, so no practice's `verification_evidence` was ever sourced from tests, and the absence was silent. A `pytest11` plugin now writes `.empirica/test_report.json` when a session finishes (only where the rootdir holds `.empirica/`; it never fails a run and writes nothing for a session that ran no test). The collector reads that runner-agnostic file first, then the legacy pytest names, then JUnit XML at the Maven, Gradle, nextest and jest-junit paths. A report older than the transaction is ignored, and `source_notes` says why a source is empty (`no_test_report`, `stale_test_report`, `empty_test_report`).
- **A report says what it covers.** `test_report.json` takes an optional `scope`; the plugin writes `full run` or `partial: <selection>`, and a `partial:` run no longer satisfies a `tests_pass` or `quality_gate` goal criterion (it skips with the did-not-apply reason). A JUnit read says `scope unknown`, or `partial: first 200 of more than 200 junit files` when it truncated.
- **Non-Python code reaches the collector.** Auto profile detection counted only `.py` as code, so a Go, Rust or Java change set was graded as prose and the test collector never ran.
- **`postflight_confidence` and the snapshot confidence are retired** (they equalled `1 - uncertainty` on 3,244 of 3,244 stored rows); `internal_consistency` is computed directly and states its basis (`good`/`moderate`/`poor`/`not_assessed`).
- **The Sentinel closes a fail-open class.** Flags that name a program to run (`git --ext-diff/--textconv`, `man -C/--config-file/-P/-H`) gate; so do their unique abbreviations (`man --co`, `git blame --textco`), attached or clustered short forms (`man -Pcat`, `man -aC file`) and quoted forms (`man "-P"`, `git diff "--ext-diff"`, `find . "-delete"`). `tmux` is limited to read verbs. The deployed hook changes only on `empirica setup-claude-code`.
- **A terminal 401 is remembered.** `credential_health.mark` had no caller, so cortex's 401 contract was one-sided. The heartbeats, the liveness probe and auto-accept now record a terminal verdict; `cortex_bearer` skips a key or OAuth token recorded dead; `empirica doctor` names it by fingerprint. Marks are written atomically; `WWW-Authenticate` is matched in any case.
- **The test suite is faster without losing a test.** Local wall clock 388s to 144s, summed test time 823s to 447s (12,212 to 12,344 passing). `test_command_exists` spawned the CLI 185 times and asserted something that passes for a command that does not exist; it now checks the parser in process.
- **`resolved_timestamp` is epoch seconds everywhere** (migration 076 repairs TEXT rows that sorted above every real time and saturated the triage evidence); a rebuild from git notes now keeps the stamped resolution time instead of the rebuild clock, and `profile_import` restores invalidated dead ends and mistakes.
- **Bulk resolve (`POST /artifacts/resolve`) handles findings, dead ends and mistakes through the same code as the single route**; an item on a project database that predates the lifecycle columns is `failed` with a migration `hint` (it was mislabelled `skipped`), and an unexpected error on one item is rolled back and reported as `failed` instead of a 500.
- **`unknown-resolve` and `finding-resolve` stamp their git notes**, and so does the bulk REST route.
- **Migration 077 drops the orphan `codebase_facts` and `codebase_constraints` tables** (empty on every database; a table that holds rows is kept). The API, the collector evidence and the `claude_task_id` exact-match strategy that used them are removed.
- **A deploy from a linked git worktree is stamped with the practice it belongs to** (`ai_id_source: cwd-worktree`).
- **A nightly workflow** runs the integration set and the clean-environment suite.

### Fixed

- **A memory swap whose backup could not be completed no longer becomes a permanent orphan**, and the cleanup discards only the copies it made.
- Three silent failures say so: a failed inbox poll in the session loader, a memory swap over an orphan backup, a cortex feedback failure.
- `fingerprint` and `note_http_error` ignore a credential that is not text.

### Known, not changed

- **`tests/` named explicitly counts as `partial:`** to the plugin, so a full-suite run written as `pytest tests/` makes a `tests_pass` criterion skip; run `pytest` with no path or declare a `scope` to avoid it.
- **JUnit and neutral reports still show as `source=pytest`** in evidence listings; the runner is in `raw_value`.
- **The pytest plugin is active on any editable install after `pip install -e . --no-deps`** (the package's `egg-info` carries the entry point); on a pip or pipx install it arrives with this release.
- Open as goals: a partially assessed turtle-stack layer scores as complete; the cortex loops log "no cortex credentials" for a suppressed one and a wrong terminal mark never expires; the CI Python 3.11 job kept 549s while 3.13 fell to 341s (one sample).
- A semgrep OWASP run lists 31 findings, all md5/sha1 hash rules, none added by this range; each use was not audited.

## [1.14.17] - 2026-10-25

### Highlights

- **CHECK no longer reports `1 - uncertainty` as a confidence.** The old `confidence` equalled `1 - uncertainty` in 1,933 of 1,933 recorded rows, so it added nothing to the uncertainty vector. `check-submit` stops writing it, and reports `claim_confidence` instead.
- **`claim_confidence` carries something the vectors do not: how well grounded the claims are.** It is the product of the declared claims' hold rates by grounding (`read` 97.4%, `ran` 95.5%, `retrieved` 82.4%, `assumed` 70.0%, over 1,768 claims). It takes no uncertainty input, so it cannot be derived from it: the same claims give the same figure whether uncertainty was 0.2 or 0.6.
- **It labels what it is.** The figure is self-graded (the verdicts are the practitioner's own), assumes the claims are independent, excludes claims never adjudicated, and says per grounding whether its rate is the prior, a blend or the practice's own, with the prior's weight. It is null when no claim was declared, never a neutral number.
- **`empirica check --confidence 0.75` now does something.** The flag was documented and registered, and was read nowhere: accepted and discarded. It is read now, and a value outside 0 to 1 (or `nan`) is refused as bad input.

### Changed

- **`check-submit` no longer writes `confidence`** into the checkpoint metadata, the `CHECK_COMPLETE` event or the snapshot summary, and its result gains `claim_confidence` (the labelled block, or null) beside the claims echo. Rows recorded before this keep their old key. The gate itself is unchanged: it decides on uncertainty, and never read the old key.
- **The legacy `check` command echoes `confidence` only when the caller supplied one.** It still decides on the supplied figure, else `1 - uncertainty`, as before; it just stops reporting the derived number as a measurement. `check_config.json` no longer lists `confidence` as required.
- **A rejected input is filed as bad input.** `InvalidInputError` (a `ValueError`) is auto-captured at LOW, like a rejected session id, instead of HIGH, which is what `release.py --prepare` blocks on.
- **A rate is shrunk toward its prior**, `(held + 20 * prior) / (decided + 20)`, so a few verdicts cannot replace a prior built from 1,768 and a rate never reaches exactly 0 or 1.

### Fixed

- **`--confidence` was ignored** (see Highlights). `0.0` counts as a value.
- **`hold_rates` counted `Read` and `read` as two groups**, the second silently overwriting the first; groundings are normalised first.

### Known, not changed

- The PREFLIGHT snapshot summary and POSTFLIGHT's `postflight_confidence` are the same `1 - uncertainty` relabelling. POSTFLIGHT's has 23 consumers and is on the hot path, so it is queued as its own audited change.
- CHECK's `gaps` list counts a low uncertainty as a gap (`uncertainty: 0.20`), though low is the good direction. Nothing reads the list.
- The prior hold rates were measured on one project, so a new practice starts from that practitioner's own self-grading until it has verdicts of its own; the figure says so.

## [1.14.16] - 2026-10-25

### Highlights

- **A vector nobody assessed is stored as "not assessed", not as 0.5.** `store_vectors` filled every missing vector with 0.5, and every reader then took the 0.5 for a measurement. Measured on this project's last 60 days: PREFLIGHT and POSTFLIGHT supply all 13 vectors, but CHECK supplies 7.0 on average (as few as 2), and all 53 CHECKs with missing vectors had the gaps stored as 0.5.
- **Every reader of those columns was audited first, and the ones that broke are fixed.** Two read-only audits covered about 80 read sites, and three independent reviews of the change found the ones they missed. The writer change was applied last, after the readers could take a NULL.
- **A missing value no longer turns into a permissive recommendation.** A handoff for a CHECK that skipped uncertainty said "Ready for execution"; it now asks for uncertainty to be assessed. The dashboard gate fails closed when the latest check did not assess uncertainty, and stagnation is no longer detected from values nobody assessed.
- **Where a value is needed, the last value actually recorded is used.** Session end, session create's auto-close, the pre-compact snapshot, the statusline and the dashboard take each vector's newest recorded value instead of a default. The auto-close also stopped rewriting a genuine 0.0 to a default.
- **Commands that crashed on a sparse CHECK now work:** `goals-ready`, the compact analysis, the text form of `epistemics-show`, `project-bootstrap` after an auto-closed session, and `handoff-create`.

### Changed

- **`store_vectors` stores NULL for a vector that is absent or not a number** (a bool counts as not a number). The values actually supplied stay in `reflex_data`. The columns were already nullable, so there is no migration. **Existing rows are not rewritten:** the 0.5s already stored for past CHECKs stay, and cannot be told apart from a real 0.5 without reading `reflex_data`.
- **The handoff report leaves a delta out when a vector was not assessed on both sides** (it used to compute a delta against 0.0), the table prints `n/a`, `overall_confidence_delta` is null when uncertainty is missing, and the heuristic calibration check answers `not_assessable` instead of "well calibrated" for a comparison it never made.
- **The dashboard gate shows the last recorded know and uncertainty, but `gate_passed` is false when the latest row itself did not assess uncertainty.** It also reads a real 0.0 uncertainty correctly (it read 1.0).
- **The statusline fills a vector the latest row did not assess from its last recorded value in the same transaction**, and its completion bar does the same. A missing vector would otherwise read 0% in red. The extra query costs about 0.5 ms per render, and only when the latest row is sparse.
- **Flow and health scores skip a POSTFLIGHT that has NULLs** (a restored or imported one) instead of raising `TypeError`.
- **New `VectorRepository.get_last_recorded_vectors`** (and the matching `SessionDatabase` method): each vector's newest recorded value over a session.

### Fixed

- **The diminishing-returns check no longer reads unassessed rounds as stagnation.** Earlier CHECKs that skipped know and uncertainty counted as 0.5 each, so a current CHECK at uncertainty 0.45 could pass the gate (threshold 0.35) as "diminishing returns".
- **`goals-ready` no longer raises `TypeError`** when the latest row omits know or uncertainty; it uses the newest recorded values and says which is missing.
- **The pre-compact snapshot and the continuation PREFLIGHT built from it no longer invent uncertainty 0.35 and state 0.7** for a sparse CHECK.
- **The impact stamped on a finding logged after a sparse CHECK is the last recorded impact**, not a neutral 0.5. The workspace overview and workspace map show the last recorded know and uncertainty for a project, and the health score built on them is no longer fed an invented 0.5.
- **The postflight delta no longer drops every delta silently** when the PREFLIGHT row has a NULL (the `TypeError` was swallowed by an outer handler).
- **`project-bootstrap` no longer crashes printing a handoff** whose vectors are missing: `get(k, "N/A")` followed by `:.2f` could not format the string it had defaulted to (this one pre-dates the change).

## [1.14.15] - 2026-10-25

### Highlights

- **A code-review sweep of the data layer, hooks and mailbox is fixed.** Each defect was reproduced on the current code before the fix and has a test that failed first: resolved and retracted findings no longer come back as live knowledge, goal ids that match several goals change none, and a rebuild no longer reopens resolved findings.
- **A credentials file you break and then repair is picked up again.** Every credentials getter re-checks the file, and saving a cortex or ntfy setting no longer replaces a file it could not parse with an empty one.
- **`cybersec` can complete.** Its medium, high and critical levels required scanners nothing registers, so every run failed; they are now optional until a runner exists, and a test fails if a shipped domain requires an unregistered check.
- **CHECK reports the bar the profile declares.** `rigorous` and `exploratory` showed a hard-coded 0.70 for the know bar; they now show their own, and the dead Sentinel override path is removed from the three transaction verbs.
- **`/forecast`** is the 26th skill, and the README's What's Coming is a graded forecast that is gardened like any other artifact.
- **A Python 3.12-only f-string is caught before a release, not after the push**: `release.py --prepare` parses the tree under the `requires-python` floor through `uv` (CI still runs only 3.11 and 3.13).

### Added

- **`/forecast`** (26th skill): turns the question "what comes next" into graded predictions. It drafts directions with an evidence kind and a capped confidence, turns thin evidence into at most three questions (each with a predicted answer), routes human attention by impact and confidence, creates `planned` goals only after confirmation, and gardens the forecast. The schema stays in `docs/ROADMAP.yaml`; the skill does not restate it.
- **README's What's Coming** renders `docs/ROADMAP.yaml`, a forecast whose items carry a confidence, the kind of evidence behind it (`measured`, `reviewed`, `reported`, `inferred`, which cap the confidence), a falsifier and a `horizon` release. `release.py` refuses a missing field, an over-confident item, a repeated id and any internal id (the text is public).
- **Gardening for forecasts**: a prediction that was wrong when written is `retracted` (distinct from `dropped`), a replaced one is `superseded`, every predicted item past its `horizon` is flagged by the docs step, `steered` marks items that already had a goal when predicted (scored separately, shown as "planned"), and against the roadmap at the last release tag a changed confidence, prediction, falsifier, horizon or evidence needs a dated `revisions` entry, a resolved item cannot be rewritten, and no item can be deleted.
- **`release.py --prepare` parses the tree under the `requires-python` floor** through `uv` (1,406 files on Python 3.10.19 when added). CI runs 3.11 and 3.13 and nothing ran 3.10. Without `uv` or the interpreter it prints `NOT VERIFIED` instead of passing silently.

### Changed

- **`sentinel` is gone from the PREFLIGHT, CHECK and POSTFLIGHT results** (output shape change). It was always null: the Sentinel integration only ever switched on inside `empirica monitor`'s own process, and the three verbs run in separate ones. The dead override path behind it is deleted; `SentinelHooks` stays for the monitor. No reader of the key exists in the repo, plugins, API or MCP package.
- **CHECK's `codebase_context.constraints` is `null` when no constraint store is populated**, not `[]`. Nothing writes the store, so an empty list read as "no constraint applies".
- **New artifacts are born `local`.** Migrations 039 and 049 still ship `shared` as the column default, and seven creation paths (both goal repositories and the five extension-import inserts) omitted the column. Restore paths keep the column default on purpose; a test pins exactly that.
- **`resolve-artifacts` and `PATCH /artifacts/{id}/resolve` refuse an unknown `resolution_kind`** (the route answers 400). They stored NULL and answered ok, which misfiled the one field that measures the kind of correction.
- **`cybersec`'s scanner checks (`semgrep_*`, `trivy_deps`, `gitleaks`, `sbom_audit`, `threat_model_current`, `privilege_review`) moved to `optional_checks`.** They are not enforced until a runner exists; promote one in the same change that registers it.
- **README's What's New is the release's `### Highlights`** (short lines the author writes), a counted link to the changelog for the rest, and one line each for the two releases before it. It was the first eight CHANGELOG bullets pasted verbatim: 4,905 characters, 421 to 865 each, with everything past the eighth dropped without a word. Highlights are authored for 1.14.12 to 1.14.14.
- **`eat-the-broccoli` synced to upstream 2.11.0** (four new patterns: report older than the code it describes, check aimed at a neighbouring claim, delimiter-bounded rewrite, declared support wider than anything exercises). `/pre-publish` and its sweep brief carry the matching rules.

### Fixed

- **How much of the sweep backlog this closes.** The sweep reproduced 78 medium-or-high defects across seven fix lists. This release works through three of them (data layer, canonical and mailbox, resolvers and config): 32 of their 34 tasks are closed (a few were one defect listed twice, or already fixed when reproduced). The one still open is `store_vectors` recording 0.5 for a missing vector, which every vector reader depends on, so it gets its own release with a reader audit. Still open: the lists for the transaction handlers, sync, chat and the Sentinel.
- **Data layer.** Live retrieval (`get_project_findings`, which feeds CHECK, POSTFLIGHT and memory) no longer returns resolved, superseded or retracted findings (`include_resolved=True` is the history view, used by re-embedding). `investigate-merge-branches --tag-losers` no longer crashes after the merge commits. `activate_goal`, `reopen_goal`, `archive_stale_completed` and `goal_status` resolve their id to exactly one goal: an ambiguous or too-short prefix changes nothing (archive used to take every goal sharing the prefix). Abandoned goals are no longer reported as current work. The handoff pairs a POSTFLIGHT with its own transaction's PREFLIGHT instead of the session's first. The workspace overview counts sessions live (the stored counter is never incremented). Closing an engagement sets its end and status.
- **Artifact writes are validated.** `update-artifacts` and `PATCH` stored `visibility: sharred`, `impact: 7.5` and a goal status of `banana` under `ok: true`; closed sets and ranges are checked, a refused field is reported with its reason (`PATCH /artifacts/{id}` answers 422 and changes nothing), and a goal status change moves its completion columns. The PostgreSQL schema path rewrites `DEFAULT (datetime('now'))`, which made `epistemic_events` fail to create there.
- **Rebuild keeps resolution.** Findings imported from git notes carry `is_resolved`, the resolution, `superseded_by` and `resolution_kind`, so a rebuild no longer reopens resolved and retracted findings. Transcript parsing keeps the assistant text after the first tool call of each turn.
- **Mailbox.** An unresolved canonical id is an error (`ok: false`, exit 1) instead of an empty inbox, and the envelope names the id it queried (`queried_as`). The reason a credential is unusable reaches stderr. With the roster down, a reply whose parent shares your slug is refused rather than posted to yourself.
- **Credentials.** `save_cortex_config` and `save_ntfy_config` raise on a file they cannot parse instead of replacing it with `{}`, which discarded every provider key and the OAuth family. Every getter, not just the two cortex ones, re-checks the file's modification time, and a file that failed to parse is retried once it changes.
- **CHECK and configuration.** A non-default cascade profile's know bar is read under its legacy name too (`rigorous` reports 0.85 and `exploratory` 0.60, where every one showed 0.70); the gate itself decides on uncertainty alone, so this corrects the reported number and the dynamic thresholds. `DATABASE_URL=postgres://...` is accepted, an unset `${VAR}` in `config.yaml` and an unparseable `config.yaml` now warn instead of falling back to SQLite in silence.
- **Domains.** One malformed domain file (`required_checks:` empty, a scalar where a list belongs, a non-numeric `max_iterations`) no longer raises out of `DomainRegistry` or turns a scalar into a tuple of characters; it is normalised or the file is logged and skipped.
- **Memory swap (opt-in: `EMPIRICA_MEMORY_SWAP=1`).** The post-compact hook reads the harness's working directory before it changes directory, so the swap compares the right projects (it compared the active project with itself and never fired). Because it never fired before, it stays off unless you set the variable. Returning to the original project restores its memory, and a failed restore at session end is printed instead of swallowed. A restore also carries back what was saved while the swap was active: an edited file and a new file (directories included) go to the project they belong to; if that project's copy changed meanwhile, or is a symlink, the edit is kept beside it as `<name>.swap-conflict.<ext>` and never overwritten. Deletions and renames are not carried back. A swap now refuses to start when a harness original cannot be backed up or an earlier swap has no backup left, and the session-end hook says how many files were written back or kept.
- **Migration 034** moves only subagent shell rows. A child session with reflexes, goals or findings keyed to it stays in `sessions` instead of being deleted and orphaning them.
- **The README sync no longer eats or duplicates content** (found by an independent review): its span ended at the next `## ` or `---`, so a `# ` heading, a fenced `## `, a `---` between two sections or a curly apostrophe lost what followed or left a stale copy, and it still reported success. The span is now bounded by structure, content outside it is preserved byte for byte, and a What's Coming outside the block is refused. A `### Highlights` block with no readable bullet is an error instead of a silent fallback, and the first sentence no longer ends at "e.g." or "Dr.".
- **An f-string that only parses on Python 3.12 broke CI on 3.11** after 1.14.14 (ruff targets py310 but parses with the newest grammar, so lint and format passed). The line is fixed and a guard flags replacement fields that need 3.12.

## [1.14.14] - 2026-10-25

### Highlights

- **Idle sessions can be woken (opt-in).** A listener flag nudges a practice's idle tmux panes when mail arrives and every two hours while mail waits. It refuses a busy pane, a half-typed draft or a dialog, and wakes at most once per message.
- **Sessions start faster.** The terminal lookup that ran a `ps` per ancestor 74 times in one session start is now read once from `/proc`: 3,077 ms became 0.04 ms, and a gate check dropped from about 300 ms to 110 ms.
- **"Is every target done" has one answer.** A proposal addressed to several practices closes when each has acknowledged its own part, with `pending_targets` showing who still owes. It replaces the Shared Epistemic Record, which is removed.
- **Practices that do not run Claude work in the cockpit.** `provision-practice --launch/--resume` records what a pane runs, `cockpit refresh` resumes codex and ecodex panes instead of restarting them, and `--no-cortex` no longer asks for a tenant.
- **Heartbeats survive a cortex restart.** A 12 s timeout replaces 5 s, so the few seconds a restart takes no longer read as an outage.
- **`/pre-publish`** puts the release-gate sequence, including the independent sweep that found this release's defects, in one loadable skill.

### Added

- **An opt-in wake service in the listener** (`EMPIRICA_LISTENER_WAKE=1`, off by default). On a mesh event, and every two hours when
  the inbox holds mail it has not already surfaced, it wakes the practice's idle panes (a busy pane, a draft or a dialog is refused),
  and the woken turn polls the inbox. Each message causes at most one successful wake; the listener's per-event cost with the flag off
  is a dictionary lookup.
- **`wake_instance` only types into a pane that is waiting for input.** It reads the pane first (`pane_is_idle`) and refuses a running
  turn, a half-typed draft, a permission dialog or an unreadable pane, because Space+Enter accepts a dialog's default option and
  submits a draft. The Events button reports a refusal instead of a failure; `require_idle=False` keeps the old unconditional send. The pane is read with its
  styling, so Claude Code's dim prompt suggestion is named as a suggestion and a typed draft as a draft; a wake lands over a suggestion
  only with `allow_suggestion` (`EMPIRICA_WAKE_OVER_SUGGESTION=1` for the listener service), never over a draft.
- **A wake turn polls the inbox.** `wake_instance` types a short visible marker, `[wake]`, and Enter (a blank Space+Enter starts no turn:
  tmux reports success and Claude Code ignores it, measured live), and on that prompt `tool-router` injects the practice's pending mesh messages
  and spells out three steps (react to the messages, re-arm the Monitor via `listener on --dry-run` and `listener arm`, poll once more),
  then tells the session to stop: a woken session otherwise keeps working (measured: 59 s of unrequested work). Any other prompt costs
  nothing extra. Wake log lines carry a UTC timestamp, because the listener's stderr is a file and an untimed line cannot be compared
  with `armed_at`.
- **`/pre-publish`**, the release-gate sequence as a loadable skill: scope the diff, deterministic gates, an independent read-only sweep
  whose every finding you trace, hot-path timing, a clean re-run on the exact commit, then the cut. It carries the rules the 1.14.13
  sweep earned (a second pass must be clean; grep for an existing guard before writing one; sweep a new destructive command before it
  touches real data) and has empirica's release steps in a reference file.

### Changed

- **`mailbox reply` acknowledges a multi-target parent for your own target** instead of skipping completion (cortex 97820077). The
  client stopgap that left a fan-out request open is gone: it calls `/complete` with your canonical `ai_id`, reports
  `parent_acked`, `pending_targets` and `target_acks`, and archives your own copy once your ack is recorded. `parent_closed` now means
  every target has acked. `parent_close_skipped` no longer exists.
  It replaces the Shared Epistemic Record (SER), which is removed from core (see Removed): one multi-target proposal with a per-target ack now answers "is every target done".
- **`get_tty_key` is computed once per parent pid and read from `/proc`** (ecodex, measured on core 1.14.13): it spawned a `ps` per
  ancestor on every call and one session-init called it 74 times. On the box that ran this, 74 calls took 3,077 ms and now take 0.04 ms
  after a 0.15 ms first call, and a praxic PreToolUse gate ran in 295-368 ms and now runs in 110-112 ms (in-process, same payload,
  import path forced). The cache is keyed on `os.getppid()` so a reparented listener or MCP server walks again, and a transient failure
  is never cached. Anything `/proc` cannot name falls back to `ps`; macOS is unchanged. Parity with the old walk was checked on four
  real chains.
- **The listener and practitioner heartbeats outlast a cortex restart** (cortex, 2026-10-23: cortex now QUEUES connections for the ~5 s a
  restart takes instead of refusing them). Their post timeout is 12 s, up from exactly 5.0 s, and the practitioner emitter stops its
  cycle at the first no-answer instead of timing out once per live session, then retries on the next interval. The liveness probe (8 s
  timeout, exits only after 240 s without a success) and the catch-up fetch (10 s) already complied.
- **`provision-practice` and the cockpit work for practices that do not run Claude** (ecodex, David's rulings 2026-10-24).
  `--dry-run` narration (`[dry-run] would run:` and `would patch`) goes to stderr, so `--output json` stdout is exactly the JSON.
  New `--launch` and `--resume` (they need `--cockpit-profile` and are refused without it, not ignored) say what the pane runs and how
  `cockpit refresh` brings it back; the profile no longer hardcodes `claude`. `cockpit refresh` resumes a `codex` or `ecodex` pane with
  `<prog> resume --last` instead of starting a fresh session (checked by ecodex against its v0.164.1 source: right for flag-only launches; a launch ending in a prompt or wrapped in a shell needs an explicit `--resume`). `--no-cortex`
  no longer requires `--tenant`/`--org`: a local practice has no tenant to name, and none is written as an empty key.
- **The POSTFLIGHT response carries a `reply_shape` line** (Done / Next / Waiting with predicted answers), because
  `/reporting-discipline` was loaded 3 times against about 4,970 POSTFLIGHTs.
- **`/artifact-graph`, `/practice-model`, `/authoring-guidance`**: the constitution split by the moment each part is needed.
- **The Monitor arm text no longer says nothing is lost in the gap.** The arm command is `tail -F -n 0`, which starts at the end of
  the log, so events written while no Monitor was running are never delivered to the session (measured: two gap lines missed, the
  next line seen). The hook, the listener registration note and the `inbox-listener` skill now say to run `empirica mailbox poll`
  after every arm and re-arm.
- **`log-artifacts --schema` names the real visibility default** (`local`, not `shared`), and the `artifact-graph` skill states that
  `project-search --global` reaches this machine's other projects.
- **`/empirica-constitution` is now a 360-word index** (it was 3,300 words, loaded 12 times against about 540 session starts).
  Duplicates of the always-loaded prompt are gone, and the prompt routes by moment instead of "load at the first PREFLIGHT". Two lines
  that lived only in the old completion section moved into the prompt.
- **Goal notes also carry the lifecycle details that have no column** (abandon reason and time, activation time, reopen history,
  completed reason), so a rebuild keeps why a goal was abandoned. `doctor --reconcile-notes` repairs older notes, and restamping the
  same action twice no longer repeats a lineage entry.

### Removed

- **Shared Epistemic Record (SER) support** (cortex stage 2, 2026-10-24; David confirmed: remove outright, keep the tables). Cortex closed
  all 104 SERs and refuses `create_ser`; the replacement for "is every target done" is one multi-target proposal with a per-target ack.
  Gone from core: the `empirica mailbox sers` verb; the POSTFLIGHT SER ack-debt check (an HTTP call to cortex on every POSTFLIGHT, and
  its `ser_ack_check` / `ser_acks_owed_*` keys); the catch-up step that fetched `/v1/sers` on every listener poll to recover dropped
  escalations (`EscalationEvent`, `reconcile_ser_escalations`); the listener's relay of `ser_escalation` wakes; and the docstrings and
  the `epistemic-gardening` skill text that told callers to use `create_ser`. The database tables and the `ser` mesh-content address
  token stay, so old rows and addresses still read. Comments that cite an old SER by id as design history are left alone.

### Fixed

- **Guidance that still pointed at the old constitution** (found by the pre-release docs sweep): the no-active-transaction nudge that fires on
  every such prompt told the model to load the constitution "before PREFLIGHT", the `onboard` and session-start text said it routes
  `--project-id` and compaction, `authoring-guidance` said "this constitution governs itself", two code comments cited a removed
  "Section XIII", and the README said 21 skills (25) and ARCHITECTURE.md 46 documents (48). The constitution is a 360-word index.
- **Wake service, found by the pre-release sweep:** a retried event wake no longer fires into an inbox the session already answered; a
  failed inbox check is logged and no longer wakes every pane every two hours; `note_event` never waits behind a tick; the surfaced-id list
  keeps its order. Also: the `get_tty_key` cache lives 60 s (a long-lived child no longer keeps a hung-up terminal's key), one bad
  practitioner-heartbeat record no longer silences the sessions after it, `mailbox reply` does not count a 2xx as this seat's ack when
  cortex's `target_acks` omits the seat, and `provision-practice` refuses a `--launch`/`--resume` that a re-run would have silently dropped.
- **`setuptools` floor raised to 84.1.0** (build requirement and runtime dependency) for GHSA-xmj3-9gf7-h52w. A clean install already resolved
  84.2.1 and audits clean; the floor stops a constrained environment from resolving the vulnerable 83.0.0.
- **A test that wrote findings into the checkout's real git notes** now runs from a directory that is not a repository.

## [1.14.13] - 2026-10-23

A correctness release for the notes-and-rebuild path, plus a trimmed always-loaded prompt. A rebuild from git notes now restores
what the notes hold (ids, creation times, resolution kinds and times, and a goal's lifecycle state), replication is judged by which
refs reached the remote instead of how many, and a group of verbs that reported success while doing nothing now report what
happened. Every fix has a test that fails on the previous source; a pattern sweep of the whole diff found and closed further defects
before this cut.

### Highlights

- A rebuild from git notes now restores what the notes hold: ids, creation times, resolution kinds, and a goal's lifecycle state.
- Replication is judged by which refs reached the remote, not by how many.
- Verbs that reported success while doing nothing now report what happened, and the always-loaded prompt is trimmed.

### Added

- **A goal's lifecycle state travels in its git note.** `goals-complete`, `-activate`, `-reopen`, `-archive`, abandon, `resolve-artifacts`
  on a goal, `goals-prune` and the API resolve routes restamp the goal's note with its status, completion time and reason, archive
  state and project, and a lineage entry. `rebuild` reads it back; a goal whose note was never restamped rebuilds as `in_progress`
  marked `status_unknown`. `doctor --reconcile-notes` reports and repairs the backlog (and collapses notes an earlier writer forked,
  one per commit, which `load_goal` read stale).
- **`projects-unregister --local [--apply]`** removes project rows from this machine's workspace registry (`global_projects` and the
  `entity_registry` mirror) in one transaction. It previews by default, writes an audit snapshot per row, and refuses the whole batch
  if any id is unknown or still referenced (memberships, artifacts, instance bindings, sessions, engagements, or Qdrant collections;
  an unreachable Qdrant is unknown, not zero).
- **`/delete-batch [--apply] TYPE:ID ...` and `/resolve-batch`** in chat now send the payloads the verbs read (they had sent keys the
  verbs never accepted), preview deletes by default, and show the verb's own warnings and partial results.

### Fixed

- **Epistemic snapshots carry the vectors the session reported** instead of thirteen 0.5s (the extractor read column names that exist
  in no table), so snapshot deltas are no longer always zero.
- **`rebuild --from-notes` restores each artifact as itself**: the note's id and creation time (it minted new ids and stamped now,
  orphaning every edge, citation and `superseded_by`), a finding's `resolution_kind` and `resolved_at`, and rebuilt goals' creation time
  and project. `rebuild --qdrant` and `sync-pull --rebuild` report a failed rebuild step as a failure.
- **Replication is judged by ref name.** A remote shared with other devices holds refs this repo never saw, so comparing counts read
  "replicated" while local refs never left. The push check and `sync-status` now compare names, count only refs a push refspec can
  carry, and group local note counts by the namespaces that exist (`breadcrumbs` always read 0).
- **`sync-config`** exits non-zero on a refused set and prints one document.
- **The training export** selects from the real `decisions` table (it queried a table that does not exist, silently) and attributes
  artifacts, CHECK decisions and grounded calibration by `transaction_id` where stamped.
- **`GET /entities?q=` with `parent_org`/`org_id`** returns 400 instead of an unscoped ranking.
- **Pending install/uninstall requests stay with their instance.** Instance `seat` used to list, and `consume_pending` delete,
  `seat_2`'s requests (four stores); `scripts/cockpit/migrate-tmux-to-slot.sh` rewrites the payload instance too.
- **A mistyped finding is not scored as a retraction** against the sources it cited; it moves stability only.

### Changed

- **The canonical-loop auto-install cascade is removed** from the session-start and per-prompt hooks. Every catalogue entry was already
  opt-in, so it could queue nothing; it still probed the registry and wrote a stamp file each time.
- **The lean system prompt is 811 words shorter.** Graph-typing guidance has one home (constitution §III-b), REPORTING is a core plus
  `/reporting-discipline`, and three one-line gaps are added (the post-POSTFLIGHT refusal, what counts as a goal in play, verb names
  come from `--help`).
- **Dependency floors raised for CVEs**: `gitpython>=3.2.1`, `pillow>=13.0.0` (pip-audit reported 37 vulnerabilities across certifi,
  gitpython and pillow in the development environment; all three are upgraded).

## [1.14.12] - 2026-10-19

A hardening and reliability release. Credentials no longer reach stored artifact text or scan snapshots; the Sentinel no longer loses
commands that follow a heredoc, a comment or an unusual expansion; and a group of failures seen on a fleet of long-running
practices (listeners that went deaf after a network drop, a rebuild that dropped older findings, dead ends that came back after one)
are fixed. Every fix has a test that fails on the previous source. Two independent bypass reviews of the Sentinel changes and one
pattern sweep of the whole release found and closed further defects before this cut.

### Highlights

- Credentials no longer reach stored artifact text, git notes, Qdrant or scan snapshots, and `doctor --scrub-secrets` removes ones already stored.
- The Sentinel no longer loses commands that follow a heredoc, a comment or an unusual expansion.
- Listeners recover after a network drop, a rebuild keeps older findings, and a resolved dead end stays resolved.

### Security

- **Credentials are scrubbed before they are stored.** The artifact verbs (`finding-log`, `unknown-log`, `deadend-log`,
  `mistake-log`, `assumption-log`, `decision-log`), `log-artifacts` and the repository writers pass their text through a
  prose-safe redactor (`redact_for_storage`) before it reaches SQLite, a git note or Qdrant. A value only counts as a credential if it
  looks like one, so ordinary prose is kept.
- **`doctor --scrub-secrets` removes credentials already stored** from SQLite rows, git notes and Qdrant payloads (this project's
  collections, plus the shared ones with `--include-global`). It plans by default, `--apply` writes, it is idempotent, and it keeps
  JSON notes and `*_data` columns valid JSON. A store it could not read is reported as `incomplete` and exits 2 instead of looking
  clean, and it finds the project from a subdirectory.
- **The ntfy bearer token is off `curl`'s command line.** The listener passes its authorization header to `curl` on standard input, so
  it no longer appears in the process list. `empirica scan --save` redacts process command lines and crontab lines and writes its
  files owner-only.
- **`mcp>=1.30.0`** (CVE-2026-59951: stateful Streamable HTTP sessions never expire). `empirica-mcp` passes its suite on 1.30.0 and
  on 2.3.0.
- **The agent-pipeline `--sandbox bwrap` root is read-only.** It had been `--bind / /`, so every later mount was decoration. The code
  now says plainly what it still does not confine (`.git` stays writable, and the host runs git afterwards).
- **The Sentinel no longer loses commands behind a heredoc.** A heredoc operator, a comment, or any `<<` that is not a heredoc
  (`${x//<<E/y}`, a here-string, arithmetic, a quoted pattern) used to cut the command short for every check, so arguments after the
  operator and whole commands after the terminator line were never classified. A command is now safe only if it is safe as written and
  also with its heredocs and comments removed. A heredoc that feeds an executor (`bash`, `sh`, `python3`, `sqlite3`, `ssh`, `| sh`)
  is still gated.
- **Variables that change what runs are not inert.** `env PATH=...`, `LD_PRELOAD`, `BASH_ENV`, `GIT_*` (including `GIT_TRACE*`), `HOME`,
  the interpreter and cloud-CLI configuration families and similar no longer pass as harmless assignments. This is a denylist, so a
  variable nobody has listed yet is the residual risk; `docs/reference/SENTINEL_GATE_REFERENCE.md` says so.
- **The security corpus ships with the `services-auditor` skill**, with each framework file carrying its source, edition and
  verification date, and `doctor` reports its age.

### Fixed

- **A listener never subscribes with the bare basename.** After a network drop the process restarted while the roster lookup failed
  and subscribed with a tag no publisher uses, so it stayed connected and received nothing while its health file read ok. A failed
  lookup is now remembered for 30 seconds only; the listener retries with bounded backoff and then refuses to start (exit 2, degraded
  health marker). A roster row without a mesh id is a failed lookup, not a resolution.
- **A rebuild and `project-embed` keep older findings.** Both refills read findings through a retrieval filter (relevance >= 0.60)
  that dropped everything older than about three weeks at medium impact. They now refill every finding through one helper; resolved
  ones are hidden at search time from the database. `finding-log` says on stderr and in its JSON (`embed_warning`) when Qdrant is in
  use and the finding was not embedded.
- **Invalidated dead ends and mistakes survive a rebuild from notes.** Invalidation reached SQLite only. The CLI paths and the REST
  resolve route now stamp the note, the rebuild re-applies the stamp, and `doctor --reconcile-notes` reconciles dead ends and mistakes
  by invalidation so the backlog is repairable.
- **The tool-failure hook no longer records a result that says `"ok": true` as a dead end.**
- **`mailbox reply` leaves a multi-target proposal open.** Completion is per proposal, so one seat's reply used to close it for all of
  them. `listener arm` warns when the registry entry is paused.
- **`project-register` on a temporary checkout says it was refused** (and names `EMPIRICA_REGISTER_EPHEMERAL`) instead of blaming
  permissions; temporary directories are not registered into the real workspace registry by `project-init`.
- **The Ollama availability cache expires** (30 s after a failure, 5 min after a success) instead of lasting until the process
  restarts. The statusline's open-goal count excludes abandoned goals.
- **The release compliance report's `docker` channel** distinguishes an absent tag from a registry that could not be asked.

### Added

- **`doctor` checks:** "Pinned projects (carried here)" (a pinned cortex project this box has not registered; unpinned projects are
  reported as "not in the active set", never as excluded), the security corpus's age, and pre-compact capture health.
- **Platform inspection reads flow in every work type:** `plutil -p`, `defaults read`, `sw_vers`, `pmset -g <query>`,
  `launchctl list|print`, `docker ps|inspect|logs|...` and similar, alone or inside pipes, chains and substitutions. Their write modes
  stay gated.

### Upgrading

- Run `empirica setup-claude-code --force` so the hooks are refreshed.
- Run `empirica project-embed` once per practice to bring older findings back into the search index.
- Run `empirica doctor --reconcile-notes` (it plans first; `--apply` writes) and `empirica doctor --scrub-secrets`.

## [1.14.11] - 2026-10-14

A bug-fix release for one reported defect (#415, thank you @FrancisFerrero for the diagnosis and the verified local repair): the
PreCompact hook could stop Claude Code from compacting, again and again, because of a failure in work it does not need to succeed.
Reproduced against `develop`, fixed test-first, with negative controls.

### Fixed

- **pre-compact can no longer veto compaction.** A failing `project-bootstrap`, a timeout, unparseable output, or any other error in the
  hook used to exit with code 2, so every retry hit the same failure ("Compaction blocked by PreCompact hook"). It now writes a
  *degraded* snapshot (`capture_status: "degraded"` and `bootstrap_error` in `.empirica/ref-docs/pre_summary_*.json`), tells the
  summarizer that capture was degraded, and exits 0. The whole hook runs under one 25 s budget, so the harness's 30 s kill never lands
  mid-write. The CLI prints its diagnostic on stdout, so the log now records that when stderr is empty.
- **pre-compact exits 0 whatever it is handed.** Empty or non-JSON stdin, a non-object payload, or a failure before the guarded body used
  to end in a traceback and exit 1; a failing stderr banner could print a second JSON document after the first. Both are fixed, and the
  25 s budget now counts from process start, so the git calls before the capture step no longer spend time it did not know about.
- **pre-compact binds bootstrap to the practice it is standing in.** It passes the project id from `.empirica/project.yaml` and the
  Empirica session id. Without them bootstrap fell back to the active-instance mapping and then a git `origin` remote, and a practice
  with neither failed.
- **A non-numeric `impact` no longer takes `project-bootstrap` down.** `calculate_relevance_score` multiplied any stored value that was
  not NULL, so one finding holding prose in the numeric column raised a `TypeError`. An unusable `impact` now reads as the neutral 0.5.
- **`impact` is validated where it is written.** `log_finding`, `log_unknown` and `log_dead_end` refuse a non-numeric `impact` (a numeric
  string such as `"0.8"` is stored as a number), and `log-artifacts` reports that refusal with its reason instead of a bare "Failed to
  create". How the reporter's two existing rows acquired prose is not established; their repair is `update-artifacts` setting `impact`
  to `null`.
- **`impact` validation does not lose existing data.** A rebuild from git notes reads a legacy prose `impact` as the neutral default
  instead of skipping the finding, and the `log-artifacts` check applies only to the node types that store `impact` (finding,
  dead_end), so a stray `impact` on a decision, assumption, mistake or unknown still logs. An integer too large for a float is a
  refusal, not a crash.
- **The `goals-mark-stale` and `goals-get-stale` help text** said the pre-compact hook calls them. It does not (goals are deliberately
  left alone across compaction); the text and the CLI reference now say so.

## [1.14.10] - 2026-10-13

Closes the rest of the deep sweep's phase-1 findings on the hot path: every remaining way the Sentinel gate could carry a mutation past its
read-only classifier, nine lifecycle-hook defects, and the audit-landing fixes for the API, cockpit, Qdrant sync and release tooling. Each
defect was reproduced and fixed with a test that failed first. Two behaviour changes are worth knowing before you upgrade: pre-compact no
longer stashes your working tree, and the router's per-prompt text now reaches the model on Claude Code.

### Changed

- **pre-compact no longer stashes the working tree.** It stashed uncommitted work "before snapshot" and popped it afterwards; nothing read
  the stash, project-bootstrap ran after it and recorded a clean tree, and it emptied a shared checkout for up to ~25 s. Gone, with its
  SIGTERM guard and the `stash: saved+restored` line. Recovery of a stash an older version left behind is kept for one more release.
- **The router's text reaches the model on Claude Code.** `tool-router` delivered it under a top-level `context` key the harness did not
  read; it now uses `hookSpecificOutput.additionalContext` on Claude Code (the legacy key stays for other harnesses). Expect to see the
  proportionality and probe-first blocks that were being written and never shown.
- **`empirica doctor` "sync state" reports notes replication,** not git working-tree changes: no notes remote (with the command that
  configures one), a configured name that is not a git remote here, or "N of M local note refs are NOT on the remote". The old wording
  ("N uncommitted changes", hint: sync-push to Cortex) was acted on as a working-tree statement.
- **`sync-push` pushes note wildcards in batches of 250 refs, each with its own timeout.** One `git push` of `refs/notes/empirica/*` timed
  out on a store of ~23k refs and replicated nothing (the verification layer reported it correctly: `not_replicating`). One failing batch is
  named and the others still go.
- **`listener on --dry-run`** returns the arming payload and writes no state; the SessionStart hook uses it, because its query used to
  register the listener and rewrite `listener_active_*.json`, the very file the hook reads as proof a user wanted a listener. `listener arm`
  creates the record when it finds none.
- **Install docs:** an Intel Mac builds `cryptography>=50` from source and needs a Rust toolchain (PyPI's macOS wheels for 49.x/50.x are
  arm64-only); the pin stays, since lowering it would reopen three CVEs.

### Security

- **Artifacts and practice API routers sit behind `verify_mint_bearer`,** like entities and calibration. They had no guard, so on a hosted
  daemon any caller with network reach could read artifacts and project source text and PATCH or DELETE them. A no-op when no token set is
  configured (loopback), so the default install is unchanged.
- **Global sync federates only `shared`/`public`, unresolved artifacts,** and `project-embed --global --purge-global` removes what the old
  filter let up (default: only counted). Measured on core: 982 points removed.
- **Sentinel gate, remaining holes:** remote (`ssh`) commands are judged by the same guards as local ones (redirects, background `&`,
  write/exec flags, pipe receivers); safe-prefixed tools in a write or exec mode are no longer reads (`sed w/e` and script files, `awk`
  pipes, `sort -o`, `rg --pre`, `curl`/`wget` writes and POSTs, `gh api` mutations, `git diff --output`, `ruff --fix`, `date -s`, ...); sqlite
  `PRAGMA` setters and `ANALYZE` are writes and every `;`-separated statement is judged; `python -c` is checked against a longer list;
  `scp` and `rsync` agree that only a download is a read and refuse `-e`/`-S`/`--delete-*`.
- **Cockpit:** `instance kill` refuses a pid it cannot verify unless `--force` and never signals a recycled pid; `sentinel pause` with no
  resolvable instance needs `--global`; the notification-topic resolver never selects the bare or a retired topic.

### Fixed

- **Gate:** the transaction's `work_type` is loaded before anything classifies a command (the remote-ops nudge told remote-ops transactions
  their work type was "not set"); allow reasons that say the gate failed open, could not run or is unconvinced now reach the model; a
  malformed proportionality budget file is cleared instead of raising on every read; a failed counter write is no longer swallowed;
  domain scaling resolves the real work type; a CHECK timestamp the gate cannot read denies when expiry or compact checks are on.
- **SessionStart:** `claude --resume` reaches the resume path (the hook now reads the `source` field Claude Code sends); a startup in one
  practice is no longer bound to another practice's open transaction (NLE: the new conversation adopted the other practice's session);
  orphan-transaction adoption leaves a live sibling's transaction alone; the monitor-arm query writes no state.
- **Compaction:** a compaction restores its own session's snapshot, not the newest in the project; post-compact hands the focus summarizer
  items that carry the id and timestamp it ranks on (relevance and recency were inert for real items).
- **Subagents:** parallel same-name subagents keep their own mapping (two starts within a second overwrote one another); rollup extracts
  what was reported (line- and sentence-anchored markers, fenced code skipped) and attributes it to the parent's transaction.
- **Other hooks:** the EWM loader reads the single-user protocol `/ewm-interview` writes; the task-to-goal bridge reads the right project's
  database and completes only in-progress goals; the SessionEnd auto-POSTFLIGHT sends only keys `postflight-submit` accepts; the
  AskUserQuestion counter branch runs (via `ruling-shape`); every prompt resets the proportionality budget.
- **Data:** a removed-then-re-added codebase entity is active again; `goals-activate` on a goal that is not planned says how to bring it
  into play.
- **API:** batch resolve defaults an assumption to falsified and honours a per-item `verified: true`; `POST /artifacts/log` honours
  `?project_id` and `?path`; `GET /artifacts/{id}` looks up by id; the canonical `superseded_by` syncs to Qdrant; the practice
  `config_watermark` moves on any composition source.
- **Qdrant:** PREFLIGHT and CHECK parse a dead end's text from one tolerant helper that prefers `text_full`; global hits carry
  `text_full`/`truncated`; numeric env knobs fall back with a warning instead of raising.
- **release-ready / docs-assess:** gitignore and exclusion matching by path component (not substring); the secret scan covers every package
  file; exit 0 when nothing FAILED and `--strict` to fail on warnings; a missing upstream and an unassessed directory are reported, not read
  as healthy; `--check-staleness` exits 1 when the check reports `ok: false`; the CLI command set comes from the project's own parser.
- **Docs:** `epistemic_tracking.md` rewritten whole (it named two methods that do not exist); the security-corpus README no longer claims
  the files ship in the package (they do not; shipping them is an open question).

### Known

- `empirica/data/security-corpus` is in the repository but not in the wheel, and `setup-claude-code` does not copy it; the
  `services-auditor` skill reads it when present.
- The Sentinel constitution's Principle II (measurement opacity) disagrees with the system prompt, which publishes the `work_type`
  calibration weights; unresolved, pending a ruling.

## [1.14.9] - 2026-10-06

Hardening the Sentinel gate against several ways a command could carry a mutation past the read-only classifier, two skills for reviewing and
actioning agent work, and the transaction export's goal link. Found by a deep sweep of the hot path, each defect reproduced and fixed
with a negative-controlled test.

### Added

- **`agent-review` skill and guide.** A fresh reviewer reads a whole finished subagent or workflow thread and stamps typed artifacts,
  graded claims, tasks and predicted-answer proposals, each anchored to a turn and a verbatim quote; `check_stamp.py` verifies the
  anchors and `score_tiers.py` compares reviewer tiers. Measured: sonnet is the default reviewer (96% precision), haiku is not worth it.
- **`agent-pipeline` skill and guide** (21 skills now). Map, tag, verify, act and review a sweep with tiered agents: `validate_pointers`,
  `check_tag_quotes`, `run_base_tests` (controls first, so a wrong interpreter aborts instead of reading as a result) and `run_action`
  (a headless agent in a sandboxed clone, hidden test, regression check against a pristine export). On four fresh units a cheap mapper
  did not save money but found 17 verified findings the smart-only pass missed; haiku passed 43 of 45 tasks.
- **`export --transactions` carries `goals_touched`**, the transaction-to-goal link by the Sentinel's own definition of a goal in play,
  and an opt-in `--content` for the owner's own tenant (`content_scope: tenant`, `do_not_share: true`, credential-shaped text redacted).

### Fixed

- **Sentinel gate.** The pause/resume exemption admits the toggle alone, not what rides with it; the `empirica` statement rescue and
  the transition commands refuse a redirect or command substitution like the main classifier; `git branch`, `tag` and `remote` are
  reads only in their list forms; `EMPIRICA_SENTINEL_COMPACT_INVALIDATION` works without `CHECK_EXPIRY`; a lone `&` is a command
  separator and `cd x | y` is a pipe; ssh key tools, `ssh -T` and pipe receivers no longer classify as blanket reads.
- **An unreadable CHECK timestamp denies** when `CHECK_EXPIRY` or `COMPACT_INVALIDATION` is on, instead of silently skipping both; an ISO timestamp's offset (including `Z`) is honoured, where UTC was read as local time and a non-UTC offset raised. Both switches default to off, so the default path is unchanged.
- **Sentinel profiles keep their thresholds.** Profiles loaded from the shipped YAML nest `thresholds:` and `audit:`; the loader read
  only top-level keys, so the stricter domains ran on defaults. Both shapes load (a flat key wins).
- **A missing criticality falls to a stricter checklist**, never a weaker one, in the domain registry.
- **`sync-status` and the post-push check no longer count `refs/notes/empirica-archive/*`**, which is never pushed.
- **Dependency floor** `multidict>=6.9.1` (CVE-2026-104874, a remote memory leak through aiohttp's header handling).

### Documentation

- Nineteen architecture docs and the Sentinel gate, configuration, statusline and plugin references were read whole against the code and
  rewritten rather than patched; the plugin README's counts, skills and hooks come from the directories.

## [1.14.8] - 2026-10-05

A patch for what ecodex reported against 1.14.7's hooks, plus two silent failures found while fixing them: a claim keyed
`statement` was dropped without a trace, and `delete-artifacts` never archived any note.

### Fixed

- **A claim keyed `statement` (or `text`) is recorded.** `claims.declare` read only `claim` for the text and dropped any
  other item silently; the falsifier docs teach `statement`, so models carried it over, none of the claims was stored, and
  the Sentinel then said none had been declared. `claim`, `statement` and `text` are accepted (`claim` wins). An item that
  still cannot be stored is reported back under `claims.skipped` with its position, keys and reason, the echo exists
  even when nothing was stored, a count that is not a finite integer (including `Infinity`, which JSON accepts) is
  reported as `count_ignored` with the claim and scope kept, and the Sentinel's deny points at `claims.skipped`.
- **The budget-persist error after a compaction no longer reads as a broken install.** When session-init cannot find the
  practice root it skips the persist and says why in the hook's summary (source and cwd named); an explicit
  `EMPIRICA_SESSION_DB` is honoured; `persist_state` turns a store it cannot open into a one-line warning (a failure
  while writing stays an error); and the resolver's error lists what it tried, truthfully (a rejected override is "set but
  rejected", the registry is "not consulted" without a git root) and reserves `project-init` for a directory that is not
  yet a practice.
- **`delete-artifacts` archives the note of every type.** It passed the singular item type (`dead_end`) where the note
  lives under the plural namespace (`dead_ends`), found nothing, and left every note behind, silently. The type map now lives
  in the single artifact registry. The archive step refuses to overwrite an archive that already holds different content.
  A note archived here can still come back on a `sync-pull` from a remote that holds it; the archive ref is not pushed.
- **The lean prompt's claims row** names the item shape `{claim, grounding, scope, count, ref}` and the `claims.skipped` report.

## [1.14.7] - 2026-10-04

A transaction export that can leave a practice without a content review, a calibration report that says what it
computed, and a bias profile that no longer carries measurements known to be wrong. The Sentinel stops refusing reads it
should allow and stops allowing writes it should not.

### Added

- **`empirica grounding-export --ai-id <practice> --transactions [--since] [--limit]`** exports per-transaction
  history with structure only: ids, timestamps, PREFLIGHT / CHECK(n) / POSTFLIGHT vectors, self versus grounded per
  vector, linked goal ids and artifact ids with their type. No text column is read: ids must be UUID- or hex-shaped,
  enum fields are checked against closed vocabularies, notes refs against the exact shape the writer produces, and
  anything else is left out and counted. A flag on the existing verb; the default output is unchanged. Schema:
  `docs/reference/TRANSACTION_EXPORT.md`.
- **`empirica calibration-report --windowed --weeks N`** adds a `windowed` block: the self-versus-grounded gap
  recomputed from `grounded_verifications` over the window. It is a different quantity from the all-time `divergence`
  and sits under its own key. The default report now states its `ai_id`, its window (`applied: false`, `all_time`),
  which adjustments sit at the +/-0.25 cap (`adjustments_clamped`), the sign conventions, the exclusions applied, and
  the database it read (`target`). `--weeks` is documented as applying to the trajectory paths only.
- **`calibration_exclusions` in `.empirica/project.yaml`** lets a practice exclude measurements it knows were wrong
  (vectors, optional source, optional date window, reason) from its grounded bias. The grounded belief is replayed
  without them (the replay reproduces the stored belief when nothing is excluded); no row is rewritten; the bias block,
  `grounded_bias_corrections` and the report say what was left out. Core's own entry covers git evidence from
  2026-08-01 to 2026-09-20, when it was graded over a window far wider than the transaction (fixed in v1.13.51).
- **`empirica rebuild --reflexes-only [--apply]`** restores reflex rows from the session-phase git notes, idempotently.
  It touches `reflexes` only, previews unless `--apply`, keeps the note's timestamp, transaction id and reasoning and
  only the vectors the note carries (the rest stay NULL, never 0.5), skips an identity that already has a row, names
  sessions that have no row, and skips the old auto-checkpoint's phantom CHECK rows. The apply is one transaction.
- **`profile-sync` and the notes import now restore decisions and assumptions**, as `local`. A note the table refuses is
  counted `failed`, not reported as already present.
- **`delete-artifacts` can remove the phantom CHECK rows** the old auto-checkpoint wrote (`reflexes:
  {phantom_checks: true}`), and its output names the database it ran against and warns when that is not the cwd's.
- **A compact statusline by default** (practice, cascade stage, confidence, goals, unknowns, assumptions, findings and
  decisions, a learning mark, investigate or act, model, context), with the previous default one switch away.

### Fixed

- **Calibration no longer grounds `change` on housekeeping.** `triage_change`, `goal_completion_change` and the `change`
  support on `goal_completion_ratio` mapped a count of goals completed or unknowns resolved onto `change`; they are
  removed (still evidence for `do`, `completion` and `know`). The prose proxies stopped mapping effort counts onto
  `change` and `uncertainty`, and count the transaction rather than the session, including a transaction logged under
  more than one session. `change` gaps before and after this release are not comparable; split on version.
- **The Sentinel allows pure-read Cortex and CRM tools after POSTFLIGHT** (ten Cortex reads and the CRM read set, from
  one predicate), plus `readlink`, `realpath`, `git merge-base` and `claude --version`.
- **The Sentinel's sqlite scan reads comments, every statement and `-cmd`.** A quoted word in a `LIKE` pattern no
  longer gates a SELECT, and a quote inside a comment can no longer hide a write; every positional and `-cmd` value is
  classified, `-init` is refused, dot-commands are checked per line, and `writefile()`, `load_extension()`, `edit()`
  and `fts3_tokenizer()` are refused. Safe-prefix matches end at a word.
- **A refusal caused by a command substitution says so** instead of telling you to run PREFLIGHT.
- **`goals-activate` links only to an open transaction** (checked against the reflexes table, not only the pointer
  file) and says when it did not.
- **The listener liveness probe resolves its bearer per probe** and retries a 401 once, so a 24-hour token expiry no
  longer makes every listener on a box exit together.
- **Hooks and diagnostics outside Claude Code**: budget persistence uses the path the hook holds, post-compact ignores
  a start that is not a compaction, session-init reads bootstrap's context where it is and shows all 13 vectors,
  `diagnose-ecodex` tests the isolation contract, and `provision-practice --no-cortex` records substrate `local`.

## [1.14.6] - 2026-10-03

A seat can stop storing a bearer in `~/.claude.json`, the Sentinel stops refusing mesh and
credential-state reads, and several things that misdescribed themselves outside Claude Code or
outside a project now say what is true.

### Added

- **`empirica auth token --headers`** prints `{"Authorization": "Bearer ..."}` for Claude Code's
  `headersHelper`, so a connector presents the seat's own OAuth token fresh on every connection and
  nothing is stored. It honours refresh custody, and on failure prints nothing to stdout.
- **`empirica auth connectors`** lists the connectors in `~/.claude.json` that store a static
  `Authorization` header, and with `--name <connector> --apply` switches them to `headersHelper`.
  It plans first and changes nothing without `--apply`. It switches only what you named, only `https`
  URLs on a host that is yours (the seat's cortex or `*.getempirica.com`), and only while the seat has a
  valid OAuth token. A 0600 backup is written first, a conflicting write by Claude Code aborts without
  clobbering it, and no header value is ever printed.
- **`doctor` lists connectors that store a literal bearer** (names and scopes only). A value that is a
  pure `${VAR}` reference is not stored and is not listed.

### Fixed

- **A newcomer no longer takes over a live owner's instance pointer.** A SessionStart or post-compact
  from a claude carrying another practice's `EMPIRICA_INSTANCE_ID` used to rewrite the pointer. It now
  leaves it and tells the newcomer, including on the resume and adoption paths that `claude --continue`
  takes. Liveness reads the process name through `/proc`, rejects a recycled pid, and never signals on
  Windows.
- **The Sentinel stops refusing reads.** `auth status`, `mailbox sers`, `mesh tail` and
  `mesh-agreements list` are reads before CHECK, and the harness `monitor` tool is a read when its whole
  input is `list`. `auth token` and `auth connectors` stay gated.
- **Outside any project the Sentinel says "not applicable"** instead of reporting a crash, and that is
  no longer a deny under `EMPIRICA_SENTINEL_FAIL_CLOSED`. A directory that holds a project but no git
  repository still reports the failure, and still denies under fail-closed.
- **Outside Claude Code the hooks speak for their harness.** The repair hint for a hook that cannot
  import empirica, the tool-router hints (CLI verbs instead of `mcp__empirica__` tools) and the
  deploy-gap block follow `EMPIRICA_HARNESS`, which is case-insensitive.
- **A phantom CHECK row.** After a risky CHECK, `check-submit` ran `checkpoint-create`, which wrote a
  second CHECK-phase row with every vector 0.5, no reasoning and no transaction, and the Sentinel reads
  the latest CHECK for a session. An automatic checkpoint now keeps its git note and writes no row, and a
  manual `checkpoint-create` carries the real vectors.
- **`project-update` deleted what it did not model.** It rewrote `project.yaml` from the fields it knows,
  dropping `ai_id`, the mesh seat, `publish_channels`, `cockpit` and the rest; it now keeps them. Its
  workspace sync had never run (a swallowed `TypeError`), so `--status archived` left the registry
  active; it now syncs, merges into existing metadata, reports `synced` per store, and returns `ok: false`
  when a sync errors.
- **`entity-delete project:<id> --hard`** could only succeed with `--force`, because the project's own
  registry row counted as a reference to it, and `--force` then left that row behind. The row no longer
  blocks and is removed with the project; running it again finishes an interrupted retirement and clears
  rows an earlier `--force` left.
- **Stamped writes of `~/.claude.json`** took their change-stamp after reading the file, so a write
  landing in between was overwritten. The stamp is now taken first.
- `doctor` no longer aborts on a non-object `mcpServers` and lists project connectors by full path.

## [1.14.5] - 2026-10-02

A security pass on the Sentinel's read classifier, the first guard against two claudes sharing
one instance id, and the calibration profile reaching the AI again.

### Security

- **The read classifier can no longer be talked into a write.** A trailing `# --help`, a heredoc
  line or a quoted `"--help"` counted as the help flag, so any `empirica-workspace` write (and any
  `empirica` verb) passed. A read followed by a redirect or process substitution passed
  (`empirica goals-list > file`). `env` was a blanket safe prefix (`env rm -rf x` passed), and
  bare-word prefixes had no word boundary (`setfacl` matched `set`). `env VAR=x empirica ...` and
  `2>/dev/null` still work.
- **`setup-claude-code` keeps the file mode.** It rewrote `~/.claude.json` through a temp file and
  reset a hardened `chmod 600` to the umask default. It now keeps the existing mode, creates new
  files 0600, writes through a symlink instead of replacing it, and no longer fails on a stale
  temp file or a filesystem that rejects chmod.
- **`empirica auth token` honours refresh custody.** It refreshed a token that the daemon or the
  extension owns, which makes cortex revoke the family. One shared gate now decides for both
  `auth token` and the cortex bearer; for such a family it prints the stored token while valid and
  otherwise exits 1 naming the owner.
- Floors raised for advisories published since 1.14.4: `pyjwt>=2.15.1`, `urllib3>=2.8.0`.

### Added

- **PREFLIGHT refuses to write into the wrong practice.** When the store it would write to is not
  the project you are standing in (a shell or pane carrying another practice's
  `EMPIRICA_INSTANCE_ID`), it refuses before any write and names the fix. A `project-switch` made by
  the same session, or `EMPIRICA_ALLOW_PROJECT_MISMATCH=1`, is the deliberate way through.
- **`doctor` reports a claude session routed to another project**: its `active_work` record names a
  different project than the one it runs in. The report names the repair (`project-switch
  --claude-session-id`, the flag is what rewrites the record).
- **The calibration profile reaches the AI.** The post-compact loader read a key the file no longer
  has and injected nothing, and session start had no reader. One formatter now serves both: the
  grounded divergence per vector, the top insights, the vectors no evidence grades, with its
  observation count and age (stale is labelled). The breadcrumbs writer escapes quotes, so one `"`
  can no longer invalidate the whole file.
- **`cockpit status` validates the profile**: an unlisted project, a group with no usable pane, a
  duplicate name, an unreadable file (the default one too), or a dot in a group name (tmux cannot
  address it) exits 1 and says why. First-launch discovery also scans `~/empirica`, where
  `provision-practice` puts a practice by default.
- **The Sentinel treats `empirica-workspace` reads as noetic**: an exact table of read actions
  (`org|contact|engagement list|show`, `touchpoint list`, `revenue-event list`, `entity knowledge|recall`,
  `engagement materials`, `crm-sync preview`); every write sibling stays gated.
- **`diagnose --frontend ecodex`** accepts the renamed plugin (`empirica@empiricaAI`, the legacy key
  as fallback) and tests whether the plugin's hooks are reachable instead of a feature key current
  codex ignores.

## [1.14.4] - 2026-10-01

Cockpit and identity hardening. Several practices shared one instance id and wrote into
each other's transaction files; this release closes the ways that happened, and makes
`doctor` and `mesh status` say so when it does.

### Added

- **Cockpit panes keep their identity.** Each pane is bound to its own instance id and
  `empirica cockpit refresh` respawns a dead claude where it was, same identity,
  conversation resumed. `--profile NAME` picks `~/.empirica/cockpit/config-NAME.yaml`,
  `provision-practice --cockpit-profile NAME` adds a practice to it, and
  `docs/guides/COCKPIT.md` is the user guide.
- **`empirica auth token`** prints a valid login credential for other tools, and token
  refreshes are serialized across processes (cortex rotates the refresh token on use).
- **`resolve-artifacts` can retire a lesson** after the fact with `superseded_by`.
- **`empirica help`** is a short list for people, as `claude --help` is.
- **New `doctor` checks.** Live claude sessions running under another practice's id;
  a plugin whose default agent strips the main session's tools (reads `tools`,
  `disallowedTools`, user and project settings); transaction files open for more than
  7 days; lessons marked superseded only in their YAML; long-running empirica processes
  older than the code on disk; tmux sessions that hand out a practitioner identity.
  `doctor` prints a report on a terminal and JSON through a pipe.
- **`mesh status`** reads the rotated fires log (a quiet practice is no longer a cold
  start) and says whether the curl it found is the listener's child or an orphan.

### Fixed

- **A tmux session never carries a practitioner identity.** `new-session -e` scopes the
  variable to the whole session, so a claude started by hand in a spare pane ran as
  another practice. The launcher strips it.
- **The resolver pins a project to an open transaction only if that transaction is the
  caller's own.** A foreign or stale open transaction no longer misroutes commands.
- **tmux targets are exact.** A bare session or window name matches by prefix, so
  `cockpit` found `cockpit2` and `cockpit2:api` adopted a window named `api-server`.
- **A cockpit with missing panes says so.** A failed split was dropped and the launch
  reported success; it now reports the missing panes and does not attach.
- `refresh` no longer respawns into `$HOME` when a project directory is gone, and keeps
  `~`, `$VAR` and `$(...)` in a launch line; an untracked spare shell is no longer adopted
  as the claude pane.
- **The profile writer** keeps a legacy projects-only profile as it was, refuses a known
  name at a different path and a name that collides with a window, keeps the first backup,
  and writes atomically.
- **`mesh status` survives a bad fires-log line** (a JSON list, invalid UTF-8, mixed naive
  and aware timestamps) and no longer confuses `--instance empirica` with
  `--instance empirica-workspace`. An unreadable log reads "unreadable", not "cold start".
- **`doctor`** no longer reads a UUID instance id that starts a-f as a mismatch, ignores
  `claude --chrome-native-host` helpers, reports a transaction with no start time as
  unknown age, and counts an unreadable `project.yaml` as unreadable, not "outside a project".
- **`goals-claim --create-branch`** that fails now says so, reports `head_moved: false`
  and exits 1, instead of "Ready to start work".
- **Lesson supersession** refuses a successor that is itself retired (A to B then B to A
  retired both and served neither).
- **Prevention detection** no longer judges a row with no session or no exposure time
  against the session that happens to be running.
- **The OAuth refresh lock** degrades to unserialized, with a warning, when `flock` itself
  fails (NFS, FUSE) instead of raising out of the refresh.
- **`diagnose --frontend ecodex` accepts the renamed plugin.** ecodex 0.157.2 renamed its
  bundled plugin to `empirica@empiricaAI`; both names pass, the new one first, so installs on
  either side of the rename are no longer reported as missing.
- `goals-claim` no longer moves HEAD unless `--create-branch` is passed; a hung tmux call
  is a pane error; the shipped examples install where `sync` does not erase them.

## [1.14.3] - 2026-09-25

Cut early for one fix: on a seat where empirica was installed only through pipx or
Homebrew, the Sentinel could be off without anything saying so.

### Fixed

- **Hooks run the same Python as the `empirica` command.** Setup wrote a bare
  `python3` into every hook. A pipx or Homebrew install puts empirica only in its own
  interpreter, so on such a seat the hooks could not import empirica, and the
  Sentinel allowed every tool call and said nothing. Setup now writes the CLI's own
  interpreter into every hook and the statusline, using the stable `opt/` path on
  Homebrew. A plain re-run of `empirica setup-claude-code` repairs an existing seat
  in place, with no `--force` needed.
- **The Sentinel says when it cannot run.** If empirica still cannot be imported, the
  gate keeps allowing, so a broken install cannot lock anyone out. But the first
  such call in a session now shows "Empirica Sentinel is OFF" with the interpreter
  and the reason, and `doctor` has a new check, "Hook interpreter imports empirica",
  that asks the interpreter the hooks actually run. The check is also part of
  `--deploy-gaps`.
- **Hooks no longer import from a hard-coded development checkout.** Twelve places
  put `~/empirical-ai/empirica` ahead of the installed package, and the Sentinel
  searched upward from the current directory for any `empirica` package. On a seat
  with an old clone at that path, or a session inside any checkout, hooks ran that
  code instead of the installed release.
- **Grounded calibration sees the files a transaction edited.** POSTFLIGHT deleted
  the hook counters before grounded verification and compliance ran, so both got an
  empty list. Edits outside the git repository never reached calibration, and
  goal-scoped compliance ran the full test suite and linted the whole repository
  instead of the files changed. POSTFLIGHT now captures the list first.
- **Pre-compact keeps a transaction opened from another terminal.** It looked only
  under its own terminal's name, so a transaction opened in another X11 window, or
  under a tmux pane number that changed across compaction, was missed and not
  restored.
- **A git that cannot answer is no longer "not a git repository".** On a git timeout
  or a missing git binary, the artifact stores skipped the git-notes write with a
  message nobody saw. They now warn.
- **`compliance-report` counts a timed-out check as unavailable, not failed**, and
  computes the score over the checks that actually ran.
- **`subagent-stop` no longer swallows an interrupt** during its counters write, or
  reports "parent transaction not found" when the write itself failed.

### Added

- `scripts/silent_handler_census.py`: lists error handlers that return without
  raising or logging loudly, ranked by what the returned value feeds, so each
  review pass works from the same definition.

## [1.14.2] - 2026-09-25

A correctness patch: five places where something went wrong and the output did
not say so.

### Fixed

- **Hook counters stay beside the transaction they belong to.** When a hook ran
  in a different terminal context from the shell that ran PREFLIGHT (another X11
  window, or a tmux pane number rotated across compaction), it found the
  transaction file under one suffix and wrote its counters under another. The
  tool-call count, the autonomy nudge and task-completed's POSTFLIGHT prompt
  then read the wrong file or none. The counters path is now read off the
  transaction file actually found, and POSTFLIGHT clears that file.
- **`session-create` says when the checkout's `project.yaml` cannot name the
  project.** A root whose `project.yaml` could not be parsed, or carried no
  `project_id`, fell back silently to a context file or to no project, and
  reported `ok`. The output now carries `project_root_warning`, naming the
  problem and what the session bound to.
- **`mailbox reply` refuses a reply whose default target would be you.** Replying
  to your own proposal addressed the reply to yourself, reached no peer, and
  closed your own open ask, while reporting `ok`. It is now refused with the way
  to chase your own ask: `--target-claudes <peer> --no-close`.
- **A plain `project-init` repairs a missing store.** When the configuration
  existed but the database did not (a moved checkout, a deleted
  `.empirica/sessions/`, a newly pinned `EMPIRICA_SESSION_DB`), the only way past
  "already initialized" was `--force`, which rewrites `project.yaml`. A plain
  re-run now recreates the store under the existing `project_id` and leaves
  `project.yaml` untouched.

### Changed

- **`lesson-create` accepts the artifact-layer vocabulary.** `visibility` maps
  onto `sharing_policy` (local→private, shared→org, public→public) and `lesson`
  is accepted as the body, as `finding` is on `finding-log`. Every problem in a
  payload is reported at once, under `problems`, instead of one per attempt. An
  alias that contradicts the native field is refused. `"steps": null` now means
  no steps rather than an error.

## [1.14.1] - 2026-09-24

A first-run patch. Running 1.14.0 end to end in a fresh repository turned up a
path where a new project could not create a session, and where several failures
reported themselves as successes. It also fixes a listener setup instruction that
could not be followed on current Claude Code builds.

### Fixed

- **The listener arming instruction can be followed.** Monitor and TaskStop
  are deferred tools on current Claude Code: they are named, but not callable
  until ToolSearch loads them. The session-start instruction called Monitor
  directly, so a practitioner who followed it found no such tool and concluded
  the session was broken, while mesh events piled up unseen. The instruction, the
  `inbox-listener` skill and the plugin README now load the tool first.
- **A new project can create a session.** `session-create` on a freshly
  initialised project failed on an unresolvable project path, after already
  writing the session row, so every retry leaked another row. It now binds the
  session and reports a warning instead.
- **The checkout you stand in decides the project.** `session-create` and the
  statusline both preferred a context file left by an earlier command over the
  project root you were in, so a session could bind to whichever project ran
  last. A project root's own `.empirica/project.yaml` now wins; context files
  answer only outside a project root.
- **`project-init` writes where every other verb reads.** It ignored
  `EMPIRICA_SESSION_DB`, which every later verb honours, so with a pinned store
  an initialised project was invisible to the rest of the CLI.
- **A failed bootstrap no longer reads as a successful one.** `project-bootstrap`
  exited 0 on failure, and `project-switch` reported that failure as a success.
  The exit code is now honest, and `project-switch` reads the verdict from the
  payload in both output modes.
- **`--output json` prints exactly one JSON document.** `project-init` printed
  its result twice, as did `session-create --auto-init`, which broke every
  `json.load` consumer. A refused `project-init` (already initialised) now exits
  1 instead of 0.

### Added

- **The heartbeat names the build of its own emitter.** Beside the session's
  build facts, the listener daemon now reports its own, so a reader can tell "an
  older emitter that sends nothing" from "a current emitter whose session had
  nothing to report".

## [1.14.0] - 2026-09-23

Two new epistemic mechanisms and a set of measurement fixes. The minor bump is
for the first two: what CHECK measures and what steers future work both change.

### Added

- **Calibration is keyed on the practitioner, inside the practice.** David's
  ruling of 2026-09-21: artifacts accrue to the practice, calibration to the
  practitioner inhabiting it. `ai_id` names the practice store, and one store
  pools every model that has worked in it — core's mixes Opus 5 and Fable 5.1
  transactions from the same day. CHECK now reads the current model's own
  trajectory when it has enough points and the practice's until then, and every
  phase reports which basis it used and how many points the model had. Rows
  from before the model was recorded count for the practice only. The lean
  prompt's "the practitioner is fungible" line contradicted the ruling and is
  rewritten.
- **Falsifiers: pre-registered disconfirmation as an artifact** (autonomy's
  FALSIFIER_SPEC, Phase 1). A falsifier names the observation that would refute
  a belief, registered BEFORE the evidence that tests it. It exists for a
  failure no confidence gate can see: a true measurement asserted past the
  population it was taken over adjudicates `held`, and the refutation usually
  arrives after the transaction has closed. So it outlives its transaction.
  - Register at PREFLIGHT or CHECK under `falsifiers`, naming the finding,
    assumption, decision, dead_end, mistake or lesson it tests. One with no
    parent, or a parent that does not resolve, is refused and named in the
    response, and is not stored. An unknown asserts nothing and cannot be
    falsified.
  - Every PREFLIGHT lists the practice's open falsifiers with the open total.
  - POSTFLIGHT adjudicates any open falsifier as `tripped`, `survived` or
    `expired`. A `survived` with no evidence is recorded as `expired`: nobody
    having looked is not the same as the belief holding.
  - `falsifier-list` prints them with counts by state.
- **A PREFLIGHT whose session belongs to another registered practice is
  refused**, before any write, naming the practice and its store. A session
  that exists nowhere still only warns — that is a first transaction on a
  session created outside the CLI. Ownership is read from the workspace
  registry, and every failure to read it falls back to the warning rather than
  refusing work.
- **A session records what code it is running** — version and content digest —
  into its presence record, and the listener daemon forwards it unchanged. The
  daemon is a separate, usually newer process, so a build measured at emit time
  describes the daemon and not the session. Both version strings are recorded
  with the disagreement flagged: on one box the environment's metadata read
  1.13.50 over 1.13.51 code, and the digest is the authority over either.
  The fleet-wide read-back waits on cortex.
- `--ai-id` on `setup` and `plugin-sync`, for a caller that genuinely knows
  which practice a deploy is for.

### Fixed

- **Any artifact over 128 KB could never reach git notes.** Every note writer
  passed the body as one argv string, which Linux caps, so the write failed and
  the artifact existed only in SQLite — where a rebuild from notes drops it. All
  20 writers now pass the body on stdin. Found by a backfill that wrote 2,806
  missing notes and could not write one 103 KB finding.
- **The notes/sqlite doctor check overcounted unstamped resolutions** by
  reporting every resolved artifact that had a note: 2,221 on core where 963
  were real, and the count could not fall after a repair, so the check stayed
  WARN forever. It now reads each note's payload.
- **The plugin writer stamp recorded no practice for a deploy run from a
  neutral directory**, and a first fix made it worse by naming the practice
  whose checkout the package came from — on a multi-practice box that is a
  plausible wrong name, which is worse than an honest blank. The record now
  always carries the operator (user@host), and a practice only when the
  invocation carries one, with the source recorded. `doctor` names the operator
  when no practice was recorded.
- **`goals-list --output json` did not carry the truncation notice** the human
  header printed. The AI reads the JSON, so the surface with the remedy had no
  AI reading it (empirica-workspace).

### Changed

- The content digest that answers "what code is this" now has one definition,
  shared by `doctor`, the presence record and the heartbeat.

- **Eight silent failures found by a pre-release sweep of this diff**, each a
  path where failure and success produced identical observables: a falsifier
  registered under a session with no project was stored unreachable; a lesson's
  `org` policy inherited as `local`, less visible than the lesson it tests; an
  unreadable falsifier store read as "none open"; `falsifier-list` printed an
  empty practice when it could not resolve one; the pre-compact breadcrumb
  reported a tick whether or not git wrote it; artifact edges were reported
  wired when only SQLite had them; a handoff reported stored with its markdown
  half missing; and the prune script could have selected a real session's rows.
- **The session hook survives a CLI older than the plugin.** The plugin
  directory is user-global while each practice upgrades its own CLI, so 1.14's
  `--record-build` would have been rejected by a 1.13 CLI — losing the whole
  presence write, and with it the liveness anchor that keeps a quiet session
  visible to the fleet. The hook now retries without the flag and reports a real
  failure.

### Internal

- `scripts/prune_orphan_reflexes.py` removes reflex rows the test suite wrote
  into a live store, selecting only provably-test rows and keeping rows from
  real sessions. 16,487 removed from core with backups.
- `scripts/prune_test_data.py` removes the rest of the suite's leavings —
  sessions, fixture projects, captured issues, attention budgets — only where
  the row itself says it is a fixture, and only for projects nothing
  references. 1,797 rows removed from core; its `projects` table went from 916
  rows to 1.
- `scripts/bind_store_sessions.py` stamps sessions that carry no `project_id`
  with the project their store belongs to. A store lives inside one project's
  `.empirica/`, so this is a repair, not a guess.
- `scripts/backfill_git_notes.py` names the ids it fails on.

## [1.13.51] - 2026-09-22

### Fixed

- **Retrieval served retracted findings above their corrections.** `finding-resolve`
  promised "dropped from live retrieval", and only the PREFLIGHT pattern block
  honoured it. The shared search behind `project-search` and `investigate` never
  checked resolution state, and a promoted eidetic fact was a second copy that
  resolving the finding never reached. Three practices measured a finding
  retracted hours earlier at rank 1. Both collections now reconcile against
  SQLite before ranking; `project-search --include-resolved` reads history, and
  the JSON says which mode answered. Resolving also stamps `is_resolved`,
  `resolution_kind` and `superseded_by` onto the vector points, for readers
  that bypass search.
- **`--superseded-by` stored whatever it was given.** Every list view prints
  8-character ids, so pasting the tool's own output produced a dangling
  pointer. The value is now resolved to one full artifact id of any type, or
  the resolution is refused, at all four writers. The target of
  `finding-resolve` and `unknown-resolve` must also match exactly one row; an
  ambiguous prefix used to resolve every artifact sharing it.
- **The phase boundary was session-scoped.** One CHECK anywhere in a session
  made every later POSTFLIGHT phase-aware, and its noetic row graded that
  transaction's evidence against an earlier, unrelated CHECK. Scoped to the
  transaction. This was the "second verification row" three stores measured.
- **An `invalidates` edge with no kind guessed `superseded`.** It now closes
  the target unclassified and names the split move: re-log the half that
  holds, then supersede with a pointer. A partly wrong finding is two
  artifacts, not a fifth resolution kind.
- **`log-artifacts` skipped two layers the single verbs wrote.** A batch-logged
  finding never reached the eidetic collection until the next session-end
  re-embed, and no batch-logged artifact of any type was ever written to git
  notes, the canonical log. On core that left 2499 of 4981 findings with no
  note. Both paths now mirror the single verbs. `scripts/backfill_git_notes.py`
  writes the missing notes with their original timestamp and resolution
  state; dry run by default.
- **Two confidence formulas for a promoted fact.** Log-time and re-embed
  disagreed by up to 0.22 on the same finding, and with first-writer-wins the
  lower one would have stopped memory promotion. One function owns it now.
- **A failed `project-embed` at session end was invisible.** The hook launches
  it detached and discards its output; it failed on every run for fifteen
  days. The command now records its outcome and `doctor` fails on a failed
  last run. Its summary also says how many facts were already present, since
  `eidetic: 0` is what a healthy re-run prints.
- **The test suite wrote into the developer's live state.** Reflex rows into
  `sessions.db` (9307 since June, the false "verification outage" in the
  1.13.50 notes), listener markers into `~/.empirica`, and the shared
  `workspace.db`, which one run opened for writing 37 times. The suite now runs
  under a throwaway `HOME` and session database; a traced full run writes
  nothing into the real home.
- **`goals-discover` took about 25 seconds** on a store with 3167 goal notes:
  two git processes per goal. It now reads every note through one
  `git cat-file --batch`, in about 1.3 seconds, with the same results.
- **Five read-only workflow handlers leaked a database handle per call,**
  including `handle_check_command`. Each now closes in a `finally`.
- **An `invalidates` edge rejected the kind `mistyped`,** so re-typing a
  finding as the mistake or decision it was closed the original unclassified.

### Added

- **The shared plugin copy records who deployed it.** Every practice on a box
  deploys into one user-global directory; `.plugin-writer.json` now names the
  practice, version, source commit and time, and `doctor` names the writer in
  its freshness verdict.
- **Verification rows record their transaction and their practitioner.**
  `grounded_verifications.transaction_id` (migration 073) and
  `practitioner_model` on the two calibration tables (migration 074), read from
  the Claude Code transcript at POSTFLIGHT. `parent_transaction_id` was never
  this: it is the parent of a compliance-loop retry and stays NULL by design.
  Groundwork for calibrating the CHECK gate on the practitioner within the
  practice; the gate's inputs are unchanged in this release.

## [1.13.50] - 2026-09-21

### Fixed

- **POSTFLIGHT could drop its grounded verification behind a self-deadlock.**
  Prevention detection updated a row, then raised on a query against
  `session_dead_ends`, a table dropped in February, returned without rolling
  back, and never closed its connection. That pending write held the lock for
  the rest of the process, verification failed as a non-fatal "database is
  locked", and the POSTFLIGHT took over a minute.
  *Corrected 2026-09-21, after release:* this entry first said about 90% of
  verifications were lost from 2026-09-18, and called that window's calibration
  unreliable. That was wrong. The count it rested on, 4 of 42 on 2026-09-20,
  had 36 rows in its denominator written by this repository's own test suite
  into the developer's store. Counting real POSTFLIGHTs only, the measured
  loss is 4 verifications on 2026-09-21 and at most 3 across 2026-09-17 and
  2026-09-18, in one store. No other store reported any. **No calibration
  window needs to be set aside.**
- **Three modules queried a table that no longer exists.** Prevention
  detection, blindspot regret and the prevention oracle all read
  `session_dead_ends`, so their dead-end signal never worked in a real store.
  Their tests built the dropped table by hand, which is why the suite stayed
  green. They now read `project_dead_ends`.
- **`MEMORY.md`'s EPISTEMIC FOCUS block only ever listed findings.** Its source
  read goals and mistakes from tables that never existed, and a reused filter
  made the dead-ends query fail first, all behind one debug-level handler.
  Dead-ends, goals and mistakes now appear, and a failure there is a warning.
- **`session-rollup` and `query mistakes --scope session`** read tables dropped
  in February. Repointed.
- **Four more CHECK and POSTFLIGHT stages close the connection they write on**,
  including blindspot resolution, which had the same write-then-raise shape as
  the stage above.
- **An `invalidates` edge no longer decides why its target is closed.** It always
  recorded `superseded` with no reasoning, filing retractions as ageing. The edge
  now carries `{"kind": "retracted|superseded|stale", "reason": "..."}`, and the
  response says so when it had to default.
- **`project-embed`'s summary** lists every category it counts, and says by how
  much if its parts ever miss its total.

### Added

- A test that fails on any query against a table the schema drops or never
  creates, naming the line. It is how the four readers above were found.

### Notes

- In 1.13.49, when a practice has no calibration history at all, CHECK's static
  gate follows the transaction's profile (`work_type: audit` selects 0.20)
  instead of always using 0.35. That shipped without a changelog line.

## [1.13.49] - 2026-09-21

### Fixed

- **CHECK gated every practice on `claude-code`'s calibration history.**
  `compute_dynamic_thresholds` was called with a literal ai_id, so a practice's
  own calibration never tightened or relaxed its own gate. Measured on two
  stores: Brier 0.1246 under the borrowed history against 0.0322 under the
  practice's own, and 0.0324 against 0.0718 on the other: wrong in both
  directions, and well-formed either way. CHECK now reads the session's ai_id.
  **If your practice ever logged under a different ai_id** (sessions from before the
  project-name convention sit under `claude-code`), the gate now reads only the
  history under your current name, so your Brier score can move sharply after
  this release. That is a change in which sessions are counted, not in your
  calibration: check `SELECT ai_id, count(*) FROM sessions GROUP BY 1` first.
- **A CHECK verdict can be checked from its own response.** `metacog` reported
  the threshold inflation and never the threshold. It now carries
  `uncertainty_threshold`, a `gate_reason`, and a `basis` block (cascade profile,
  base threshold and its source, whose calibration history, static or dynamic).
  That is also what explains a gate that looked non-monotonic: `work_type: audit`
  selects the `rigorous` profile, whose gate is 0.20.
- **Running the test suite uninstalled the developer's own listener service.** A
  test computed an uninstall plan from the real working directory, whose
  `project.yaml` names a live practice, and ran `systemctl --user disable --now`
  on its unit, then deleted it. It fires once per install, so it read as an
  unexplained disappearance. The test no longer plans from a live seat, and the
  suite refuses destructive service verbs outright.
- **`project-embed` has failed on every run since 2026-09-06.** A decisions and
  assumptions read was added below an existing `db.close()`, so the verb raised
  "Cannot operate on a closed database" after embedding memory and nothing else,
  while `project-bootstrap`, which runs it, still answered `ok: true`. The release
  gate caught it. If you rely on semantic search over decisions or assumptions,
  run `empirica project-embed` once after upgrading.
- **Three counts that failed silently said 0.** A git failure made note
  replication read "nothing to replicate" and a push check read "replicated"; a
  failed query made `goals-list` read as having no status drift. Both now say
  unknown. A failed Cortex-configuration check is logged, since it silently
  removes the mesh layer from the rendered prompt.
- **A `goal_id` the caller names resolves to a real goal, or is refused.** A
  short or wrong id wrote an edge to a goal that did not exist.

### Changed

- **Monitor arm instructions carry a deadline.** Claude Code 2.1.271 replaced the
  no-timeout `persistent` option: every watch now ends within 30 minutes and is
  re-armed. `listener on`, the SessionStart hook and the inbox-listener skill
  taught the old form, which is accepted and silently ignored. They now render a
  30-minute deadline and say re-arming is the contract. With the per-practice
  listener service installed, a gap delays delivery and loses nothing.

### Added

- **Truncated output is flagged where it is read.** A PostToolUse hook tells the
  model when its own `| head -N` returned exactly N lines, or when a response
  declared itself a page, including after `| jq` stripped the paging fields.
  Every notice says what it cannot see: filtered rows, a wrong population.

## [1.13.48] - 2026-09-18

### Security

- Dependency floors: `anyio>=4.14.2` (CVE-2026-63374, CVE-2026-64847),
  `gitpython>=3.1.60` (PYSEC-2026-3982/3983/3984), `soupsieve>=2.9.0`
  (CVE-2026-85999, CVE-2026-86000).

### Changed

- **A `ran` claim certifies only when it names its scope and its count.** A true
  claim applied past the population it was measured over adjudicates `held`, so
  no confidence gate can see it. `read` certifies as before; `ran` now buys the
  CHECK skip only with a non-blank `scope` and an integer `count`; nothing is
  refused. PREFLIGHT and the Sentinel's SQL check share one rule, pinned by a
  test. Counts written as phrases (`"4 sites"`, `"46 of 46"`) keep their number;
  they were stored as NULL, after which the summary asked for the count it had
  just discarded.
- **Anything waiting on the user is asked as a predicted answer.** The lean prompt
  and `/reporting-discipline` say so; `goals-create` warns when a ruling goal has
  no `Predicted:` line; a context-only hook reminds on `AskUserQuestion`.
- **empirica-mcp depends on `empirica>=<release>,<2`**, not `==`. The pin rolled
  core back whenever the wrapper was upgraded on its own. **Upgrading from below
  1.13.48:** the installed empirica-mcp still carries the old `==` pin, so a bare
  `pip install -U empirica` resolves it backwards and returns core to the old
  version while reporting success. Upgrade both together
  (`pip install -U empirica empirica-mcp`), or reinstall empirica-mcp after core.
- **Migration 072 drops nine empty legacy tables.** Reference docs are read from
  `epistemic_sources`.
- **Removed:** `identity-verify`, `performance` and `monitor` (placeholders that
  reported success for work they never did), nine flags no handler read, and
  `config --force`. `investigate` is a retrieval verb. A test holds unread flags
  at zero.

### Fixed

- **Sentinel nudges never reached the model.** On `allow`, `permissionDecisionReason`
  is not shown to the model; `additionalContext` is. Measured headless, one token
  per channel, with a positive control. All nudges now ride `additionalContext`.
- **The goalless nudge asks about this transaction.** It fired only when the whole
  project had no open goal, so every practice with long-running work had it off.
  Three further causes kept it intermittent: it lived behind the read-only fast
  path, it read a count from a second locator, and legacy TEXT timestamps compare
  above every number in SQLite.
- **`task-completed` read `tool_call_count` from a file it is no longer written to**,
  so its "request POSTFLIGHT" branch could never run.
- **Mailbox `show` and `poll` flag gated work accepted with no ECO decision.**
- **Success-shaped nothing, across a dozen surfaces:** an unreachable index is "not
  searched", not "0 found"; compliance and doctor checks that cannot answer are
  SKIP, not PASS; failed label, export, adoption and pointer writes are reported;
  a failed grounded-claims lookup no longer denies as "no claims declared".
- **`GET /practice/composition?project_id=` always returned 404.** It now resolves
  through the registry.
- **The release sweep** named three deleted files and one path on the releasing
  box, and left `empirica_mcp/__init__.py` bumped but uncommitted. A test now runs
  the sweep and checks that every file it names is in the repo, exists, and is
  staged.

## [1.13.47] - 2026-09-16

### Fixed

Five defects of one shape, found in a day across four practices: an incomplete or
failed operation rendering identically to a complete successful one.

- **A request timeout reported itself as "not found", and named two innocent
  suspects.** `_default_fetch_parent` caught bare `Exception` and returned `None`,
  so a 5s timeout, a DNS failure, a 401 and a 500 all reached the user as *"parent
  `<id>` not found or inaccessible. Check the id and your Cortex tenant scope."* —
  a sentence asserting an outcome the code never observed. Cortex's nginx logs
  carry the real shape: `499` under a 3-5× request spike, then `200` for the same
  id 25 seconds later. It cost two peer practices a retracted diagnosis each, both
  hunting a lookup defect that did not exist because the message named one. `None`
  now means a real 404; everything else raises `ParentFetchError` with the actual
  cause and a `retryable` flag. The sibling helper twenty lines below already did
  this properly and its docstring says it is deliberately *not* modelled on the
  broken one — the right pattern was adjacent the whole time.

- **The SessionStart mesh block stated a page size as the inbox total.** It renders
  *"Pending mesh messages (N) — handle these FIRST"*, so N governs behaviour: work
  the page to zero and the block agrees you are done. N was `len(proposals)`. The
  CLI puts `matched`, `has_more` and a `truncated_hint` in the very object the hook
  parses, and the hook dropped all three. Measured: this practice's own session
  announced 20 against a true backlog of 28; a peer measured 20 against
  `matched=118`. The producer was already correct and had been fixed from an
  earlier incident of this exact shape — one consumer discarded the fields, which
  is why a producer-side fix could not reach it. The overflow line now carries
  `--limit` when the poll itself was truncated, instead of advertising a command
  that reproduces the same partial page.

- **`--status all` returned 7 of 13 statuses while its own help promised "every
  status".** The hand-maintained allowlist went stale against cortex's vocabulary
  — and the comment sitting on it had predicted exactly that, naming the fix, two
  divergences earlier. A comment naming a future failure is a record that someone
  saw it coming, not a guard against it. `failed` and `wont_fix` were unreachable
  by default, by name, or via `all`, while the mailbox protocol instructs
  practitioners to act on precisely those states — so an emitter could not count
  their own undelivered sends and *"sender owns delivery"* had no client-side
  mechanism. `all` now sends **no filter** (the query key is omitted, not sent
  blank — `",".join(())` is a filter matching nothing, not the absence of one), and
  an unrecognised value is passed through with a note rather than rejected. Cortex
  validates its own vocabulary; the note keeps a typo loud against an older cortex
  that does not.

- **`mailbox reply` was the only verb in its file resolving identity the raw way.**
  `poll` and `archive` both canonicalize, and `poll` carries the comment explaining
  why. A resolvable slug is canonicalized server-side today, so this emitted
  nothing broken — but that safety is invisible to the next reader, and an
  unresolvable slug would bounce with no local signal.

- **W1a's idempotency protection shipped as code and was deleted as teaching.**
  `mailbox reply` stamps `payload.idempotency_key` and is the only emission path
  that does; peers found 220 emitter-supplied keys in cortex's ledger and could not
  account for setting any. Behaviour shipping without vocabulary is harder to spot
  than the reverse: the protected path gives no signal that it is protecting
  anything. The boundary is now recorded where a reader looks for it, plus a test
  that scans for the propose endpoint so a second core emitter cannot ship
  unprotected by omission.

## [1.13.46] - 2026-09-13

### Fixed

- **The calibration instrument penalised the behaviour the system prompt
  mandates.** `unknown_resolution_rate` counted every unknown in the session,
  unfloored and ungated, into `do`, `completion` and `impact` — so banking a
  question you could not yet answer emitted a hard `0.0` into three vectors,
  while the prompt calls a session reporting uncertainty with no unknown
  artifacts behind it an unsupported claim. Structural rather than a diligence
  failure: an unknown logged late in a session cannot be resolved inside it. The
  block eight lines below rewards the *same* class of act (`assumptions logged =
  epistemic honesty`), so one file treated banking uncertainty as a virtue and as
  absent impact at once — which is the strongest evidence the unknown side was
  never a deliberate judgment. Fixed **without a floor**, deliberately: a floor
  preserves an incentive under a friendlier number, which is what
  `issue_resolution_ratio`'s `0.2` does to its own zero. The metric is now a
  saturating **count of standing unknowns closed inside the window**, so neither
  banking uncertainty nor carrying a backlog can move it. Traced by
  empirica-mesh-support over three rounds, from an origin measurement by Carly R.
  Anderson's foundation seat across 17 practices.

- **A grounded calibration value carried no provenance, so `0.0` could not be
  told from an observation of a different scope.** `calibration_trajectory` stored
  `grounded` and `gap` and nothing else — not the transaction, not the evidence
  count, not the raw counts behind the number. Migration **070** adds
  `transaction_id`, `evidence_count`, `primary_source` and `grounded_raw`. Every
  value was already computed and discarded (`GroundedVectorEstimate` carried
  `evidence_count` and `primary_source`; every `EvidenceItem` carried
  `raw_value`), so this is persistence, not new measurement. Nullable and **not
  backfilled** — the provenance of a historical row is exactly what was never
  recorded, and inventing it would manufacture the confidence the columns exist to
  make checkable.

- **The completion evidence downgraded its own scope silently.** The collector is
  transaction-scoped when a transaction is in hand and session-cumulative when not,
  and both branches emitted the same bare float under the same metric name. The
  fallback now records `scope: transaction|session` beside its counts: it may
  still emit, it may not emit anonymously.

- **A mixed-timestamp normalisation filed every ISO row under January 1970.**
  `'2026-09-13 01:15:52' GLOB '[0-9]*'` matches — an ISO date starts with a digit
  — so the numeric branch took it and `CAST` returned `2026.0`. Discriminated on
  `typeof()` instead, which answers the question being asked rather than inferring
  it from string shape.

- **The `ruff` exclude protecting vendored skill payload only held for directory
  invocations.** Callers that pass changed files by path — pre-commit, and the
  POSTFLIGHT compliance checker — linted the excluded file anyway: 52 violations
  by path, 0 by directory, same file, same config. Worse than a no-op, because the
  obvious way to silence those violations is to reformat another practice's
  source, which is what the exclude exists to prevent. Pinned with
  `force-exclude`.

- **`doctor`'s version oracle and its own remedy.** It asked the wrong question
  about what is running, and the remedy it printed could downgrade the box while
  satisfying the check that printed it.

- **The mailbox retry is now gated on holding the key that makes it safe**, and
  the archive leg resolves the canonical `ai_id` from the roster.

### Added

- **`/epistemic-editing`** ships with the Claude Code plugin — a grounded
  document-review pass (seven targets, a four-word grounding vocabulary, a galley
  with a per-flag decision store). Maintained by `empirica-paper`, hosted here
  because the other `/epistemic-*` skills live here. It is the first skill to ship
  executable payload, so it also brings `tests/test_skill_payload_scripts.py`:
  payload must parse, import stdlib only (the skill's "no install" promise, made
  checkable), ship the scripts it documents, and render a document it did not ship
  with.

- **Cockpit**: fit-all table height, and model/effort columns behind an opt-in
  config gate.

### Changed

- **§REPORTING in the system prompt**: replies are goal/task bullets ending in
  what is still to do, and verbosity is stated as a cost. Detail belongs in
  artifacts, where it compounds and is retrievable.

- The skills index states how many skills ship and is now held to the directory
  by a test. It said 14 while shipping 17: two membership guards were green
  throughout because they check names, never the number.

## [1.13.45] - 2026-09-11

### Fixed

- **`lesson-create` reported a replace, performed a refusal, and stored
  nothing.** Storage has refused to overwrite an existing `(name, version)`
  since `1f6ce64a4` — correctly, per the no-force-replace ruling — but the CLI
  handler computed its own `replaced` flag and never read `result["ok"]`, so the
  refusal was swallowed and the caller got a success receipt for a write that
  did not happen. A falsified receipt is worse than a failure: three parties
  reasoned correctly from contradictory evidence for a week, and the help text
  plus a pinning test both documented the *bug* as the contract. The refusal now
  surfaces as `ok: false` with `code: "exists"` — a branchable distinguisher, so
  a caller can tell "already published" from a real error — and the help and the
  test now describe what the code does.

- **`mailbox reply`'s auto-archive sent the raw project slug where cortex
  matches canonical participants**, so the reply landed, the parent closed, and
  the archive alone failed with `ai_id ... is not a participant`. The propose leg
  masks it: cortex canonicalises the *source* for routing but matches `ai_id`
  strictly for archiving, so the same wrong value succeeds on one endpoint and
  400s on the next. Now roster-resolves like the standalone `archive` verb — a
  3-form passes through untouched, a slug is resolved, and an unresolvable id
  omits the key rather than sending a known-wrong one.

- **`delete-artifacts` silently dropped unknown top-level payload keys** while
  its sibling `resolve-artifacts` refuses them by name. The confusion is
  predictable rather than hypothetical: `apply: true` is a valid *payload* key on
  resolve, while deletion takes `--apply` as a *flag* (or `dry_run: false` —
  inverted polarity, different name). Transferring the sibling's idiom produced a
  dry-run receipt indistinguishable from a successful preview: nothing deleted,
  `ok: true`, no signal. The safe direction for a destructive verb, but
  preview-because-asked and preview-because-ignored rendered identically and
  repeating the call reproduced it forever. Unknown keys are now refused, and the
  error names where the switch actually lives.

### Added

- **Timesheet substrate — four measured wirings** requested by
  `empirica-autonomy`, each of which had schema or interface space reserved for a
  value the write path never delivered:
  - **POSTFLIGHT closes the cascade row.** `completed_at` and `duration_ms` were
    NULL on 888 of 888 rows: PREFLIGHT inserted, POSTFLIGHT read the id and
    closed nothing, and the repository's own `complete_cascade` writer had no
    caller on that path. Every open row for the session is now closed, so a row
    orphaned by a POSTFLIGHT that died mid-flight is swept by the next one.
    Duration parses both historical `started_at` formats (epoch float from the
    PREFLIGHT insert, ISO-8601 from the repository), and row selection avoids
    `ORDER BY started_at`, which is unreliable across them — SQLite sorts TEXT
    above every number.
  - **`cascades.work_type`** (migration 069). Declared at PREFLIGHT, validated
    against a controlled vocabulary, used to weight calibration — and stored
    nowhere, while `calibration_trajectory.domain` read `'default'` on all 12,105
    rows. Written by the same INSERT that opens the row. Not backfilled: the
    transaction file that carried the history is overwritten per transaction, so
    a backfill would be invention.
  - **Goal auto-attach resolves past the session boundary.** 53% of artifacts
    logged inside a transaction carried no `goal_id`, because resolution scoped to
    `session_id` alone and a goal created in a prior session — the normal shape of
    multi-session work — never matched. Three tiers now: the goal bound to the
    current transaction, the session's latest open goal, then the project's
    latest open `in_progress` non-archived goal. `planned` and archived goals are
    excluded so a stale backlog entry cannot claim unrelated artifacts.
  - **`engagement_id` at `preflight-submit`**, inherited by goals created inside
    that window. `goals.engagement_id` was populated 0 of 186 times because the
    only path was a separate command *after* work started. Core treats the id as
    an **opaque reference and never interprets it** — engagement entities, their
    types, and what those types carry belong to the workspace layer, not the
    open-source core.

- **`preflight-submit --schema`** prints the accepted payload shape. The flag did
  not exist, so the contract was discoverable only by reading the Pydantic model
  — and on an `extra="forbid"` model an undocumented field is indistinguishable
  from an unsupported one. The reference doc now points at it rather than
  restating it.

### Documentation

- `DATABASE_SCHEMA_UNIFIED.md` carries a staleness banner with measured numbers:
  it documents 33 of 82 tables and 16 of those state the wrong column count
  (`goals` says 14, actually 22). Nothing regenerates it, so every migration
  since 2026-02-11 widened the gap while "Last Updated" kept it looking
  maintained. Patching only the tables this release touched would have faked
  currency; generating the file is a logged goal.

## [1.13.44] - 2026-09-11

### Changed

- **The default visibility is `local` — sharing is an opt-in act, and a default
  cannot perform it.** Doctrine has said "local (default) — stays in this
  project only" from the start; the shipped code said `shared` at every origin
  (the `DEFAULT_VISIBILITY` constant every unflagged write funnels through,
  both schema `DEFAULT` clauses, and seven `--visibility` help strings). Under
  an active L2 agreement, `shared` IS cross-tenant exposure — measured before
  the fix on one tenant's stores alone: ~5,300 artifacts org-shared by default
  rather than by decision, CRM rows among them. Unknown tiers also fall to
  `local` now: an unrecognised value must not resolve to MORE exposure than
  none at all. Explicit choices are untouched, and **historical rows are
  deliberately untouched** — their adjudication is a separate pending ruling,
  and a mass change here would have conflated the defect fix with it. Fourteen
  tests had been *pinning* the defect (green assertions that the default is
  `shared`); they now assert the doctrine, plus a guard that the SQL defaults
  agree with the constant — the agreement whose silent absence let this
  survive. Note the behavioural consequence: unflagged artifacts no longer
  egress to cortex, which is the doctrine working as written.

### Added

- **The CHECK retrieval chain shares `EMPIRICA_RETRIEVAL_BUDGET_S`** with the
  PREFLIGHT side — the second measured 120s+ stall was a `check-submit`, and
  the CHECK chain ran unbudgeted. Skipped phases are named in
  `_retrieval_budget` on the warnings; one env var governs both sides so no
  second knob exists mid-incident.

## [1.13.43] - 2026-09-10

### Added

- **`doctor --deploy-gaps`** — one readable answer to "what is committed but
  not live on this box", four lanes: unreleased commits (NEW check — count +
  headline subjects since the last tag; PASS with data, never WARN, because a
  non-zero queue is the normal state of a working repo), CLI-vs-checkout,
  deployed-plugin freshness, and core/MCP version match. A filter over the same
  checks doctor always runs, so the focused view cannot drift from the full
  one. Its first live run surfaced a real three-environment version skew on the
  development box itself.
- **`EMPIRICA_RETRIEVAL_BUDGET_S`** (default 30s) — a wall-clock budget over
  PREFLIGHT pattern retrieval, checked between phases. The retrieval chain runs
  a dozen sequential network calls *after* the transaction row commits, so a
  degraded backend never failed preflight — it made preflight lie to whoever
  wrapped it in a timeout (measured: MCP reporting failure on an open
  transaction at 128s; a 120s+ stall reproduced twice locally, every component
  fast when probed alone). Past the deadline, remaining phases are skipped
  **and named** in `_retrieval_budget` — a partial injection that says it is
  partial.
- **`preflight-submit` reports a `timings` block** when pattern retrieval takes
  ≥5s, so a stalled box names where the time went instead of needing a bisect.
- **`unknown-resolve` accepts `--resolution`** as an alias for `--resolved-by` —
  every sibling verb calls the field "resolution", so guessing it was the
  natural first attempt, and the friction at the right spelling is what pushed
  a reporter into fragile hand-quoting that corrupted an artifact.

### Fixed

- **win32: the CLI now works without any environment variables.** UTF-8 is
  forced on stdout/stderr at the entry point (cp1252 killed the human renderer
  *after* the DB write committed, so successful operations looked failed);
  instance resolution falls back to the Windows Terminal session GUID and then
  a stable constant instead of `None` (which left PREFLIGHT unable to resolve
  the project and the Sentinel silently blind); and the default Ollama
  embedding tag is the explicit `qwen3-embedding:0.6b` (the registry resolves
  the bare name to the 4096-dim build against our 1024-dim collections).
- **Sentinel: the loop-closed handler refused the file-argument preflight form
  its own error hint recommends** — a second implementation of one policy that
  drifted. Fixing it exposed a third chain-blind site: transition matching
  accepted ANY segment of a chained command, so `cd /tmp && rm -rf /x` rode
  through after POSTFLIGHT. Transition commands now require EVERY segment to be
  a transition or benign producer.
- **`empirica` CLI import-divergence warning is cwd-honest**: it probes from a
  neutral directory AND the current one, distinguishing cwd-dependent
  resolution (a checkout shadowing site-packages), importable-only-here, and
  true install divergence — the old single probe reported agreement from
  exactly the directory where it was wrong.
- **MCP timeouts on transaction verbs carry the recovery protocol**: the row
  commits before the slow tail, so a timeout does not mean the submit failed —
  the error now says to check `empirica status` before resubmitting, because
  resubmitting double-opens.

### Internal

- pyright now gates `tests/` in CI and compliance (89-error backlog retired:
  74 genuine — unstated union narrowing, mocks wearing real annotations,
  anonymous stubs, 3.11-only tests on a 3.10-floor package, shadowed imports —
  and 15 pytest-fixture false positives, exempted narrowly with the config
  edges documented).

## [1.13.42] - 2026-09-09

### Added

- **Retrieval telemetry on every artifact type, from every surfacing path.**
  Migration 063 gave findings a retrieval counter and it acquired exactly one
  writer — bootstrap's 7-day active-goal query — while PREFLIGHT/CHECK context
  injection (the highest-volume path), `project-search` and the noetic-batch
  investigate leg wrote nothing. So `retrieval_count` meant "surfaced by
  bootstrap" while reading as "surfaced", and `0` was indistinguishable from
  "never used". Found from outside by a peer practice counting independently
  (9 recorded retrievals across 444 later-resolved findings over 46 stores).
  Now: one shared writer (`empirica.core.retrieval_telemetry`) that returns the
  rows it wrote — so a stamp that matches nothing is a test failure, not a green
  no-op — wired into all four paths; migration 067 extends the columns to
  unknowns, dead-ends, decisions, assumptions and mistakes; and
  `retrieval_count_at_resolution` is snapshotted by trigger at the moment an
  artifact closes, so "how often was this surfaced while still believed" is
  exactly answerable — and a resolved artifact that keeps being retrieved now
  exposes a leaking retrieval filter. Decisions and assumptions stamp too: their
  payloads had stored `artifact_id` all along and both search projections
  dropped it. Not backfilled; the instrumentation epoch is recoverable from
  `schema_migrations.applied_at`, so a pre-instrumentation `0` stays
  distinguishable from a measured one.
- **`goals-complete --reason` is now stored** (migration 068,
  `goals.completion_reason`) instead of accepted and discarded. The flag reached
  exactly one consumer — the BEADS close, guarded by `if beads_issue_id` — so
  for most goals it was an advertised no-op, and the only record of whether a
  goal was *achieved*, *abandoned* or *superseded* was lost. The output echoes
  `reason_stored` from what the write returned, never from what the flag
  carried, and on a pre-068 database it says loudly that the reason was NOT
  saved instead of dropping it silently again. Surfaced in `goals-list` when
  present.
- **`doctor` checks that retrieval telemetry is actually written** — a large
  corpus where nothing has ever been stamped is the wiring failing silently, and
  it warns on a half-applied migration (snapshot columns present, triggers
  absent), which is the state left behind when a migration's definition changes
  after it has run.

### Fixed

- **`mailbox archive` could not say whose mailbox, so broadcast threads were
  unarchivable.** Cortex rightly refuses an ambiguous archive when several of
  your practices participate and names the fix in the error — pass `ai_id` —
  but the CLI had no such flag and never sent the field, so the instruction
  could not be followed by the tool that produced it. Measured live: 8 of 9
  inbox proposals stuck. Now `--ai-id`, defaulting to the practice's canonical
  3-form resolved from the roster; `reply`'s auto-archive carries it too
  (previously it returned `parent_archived: false` with no reason on every
  broadcast thread). Unresolvable id is omitted, not sent as null, so
  single-participant archives keep working offline.
- **`goals-list --status blocked` returned the entire open backlog.** The filter
  enumerated two statuses and everything else fell through to the not-completed
  default — `abandoned` (9 real rows) was mis-filed identically, so the branch
  stopped enumerating: any literal status now filters literally, an unknown one
  returns an honest empty set annotated with the statuses that DO exist, and
  `filters.status` echoes the filter that was applied rather than announcing
  `active` regardless.
- **Migration-added columns no longer break `goals-list` on databases that lack
  them.** Naming `completion_reason` (068) unconditionally in the SELECT made
  the verb fail outright on any unmigrated database — and building test fixtures
  from the REAL base schema immediately exposed that `archived` (056) had the
  same latent break, invisible for months because every hand-rolled test schema
  had helpfully included the column. `--all-projects` reads other practices'
  databases, which migrate themselves on their own schedule, so both shapes are
  permanent contract, probed per-database.
- **`doctor` no longer claims "same version number either way"** when the CLI
  and the checkout diverge: the installed copy can read HIGHER while being older
  (measured: pipx 1.13.41 vs checkout 1.13.40 — every release bump reproduces
  this on every developer box until they pull). Both versions are reported with
  the direction of the hazard named.

### Internal

- **Test fixtures can now build BOTH schema generations from production code**
  (`tests/schema_shapes.py`): `base` executes the real `ALL_SCHEMAS`, `current`
  adds the real migration registry, and the builder asserts which world it
  produced. A hand-rolled test schema is a transcription of the author's
  assumptions, and it is precisely the author's assumptions that need testing —
  this is what exposed the `archived` break above within a minute of existing.
- **Assertion audit** (`scripts/audit_test_assertions.py`) with the honest
  numbers: seven idempotency tests upgraded from "ran twice without raising" to
  fingerprint-unchanged (a backfill that double-INSERTs on re-run does not
  raise); two silent placeholders converted to loud skips; one test deleted
  that computed its data, discarded it and printed "verified"; and a three-test
  class deleted whose asserts referenced undefined names inside
  `except Exception: pass` — unreachable asserts are invisible to any AST
  audit, recorded as such.
- **The doc-drift temporal gate now runs in CI** — the test job fetches full
  history; on a shallow clone the gate could only skip, and it had skipped in
  every CI run since it shipped.

## [1.13.41] - 2026-09-09

### Added

- **`empirica setup --uninstall`.** Setup wrote to eleven locations and had no
  teardown, so removing Empirica meant hand-editing six JSON files Claude Code
  owns and knowing which line to delete from your own `CLAUDE.md`. Plan by
  default, `--apply` to remove, and three categories kept deliberately distinct:
  **ours** (plugin dir, system-prompt file, `active_work.json`, the listener
  service) are deleted; **shared** configs (`settings.json`, `~/.claude.json`,
  the plugin registries) have *our keys only* stripped; and the `@include` line
  in your own `CLAUDE.md` plus the `.bak` holding your modified copies of our
  files are **reported and never touched** — those are your edits, and the backup
  exists to keep them. A delete has no merge to soften it, so every write uses the
  stamped path from 1.13.40: it refuses rather than clobbering a file Claude Code
  changed under it, and refuses rather than rewriting a shared config it could not
  parse.

### Fixed

- **Workflow commands hung forever on a non-TTY pipe, even with every input given
  as a flag** (GH #414, kars85). `preflight-submit` / `check-submit` /
  `postflight-submit` fell back to `sys.stdin.read()` whenever stdin was not a
  TTY — using "am I non-interactive" as a proxy for "is JSON coming". Those agree
  in a terminal and diverge on every automated host that hands the CLI an open
  pipe it never closes: CI runners, cron, `subprocess.Popen` with inherited
  stdin, agent harnesses backgrounding a shell script. The read blocked on an EOF
  that never came, and under a `timeout` wrapper it surfaced as a silent rc 124
  with the transaction simply skipped rather than as an error. Now stdin is only
  read when the caller did not supply the payload through flags; an explicit
  `--config -` still reads stdin, because that says so. Not platform-specific —
  reported on Linux, and it affects any non-interactive host.

- **Four restraint failures in that uninstaller, found before release**, each by a
  test asserting what must SURVIVE rather than what must go. An unparseable shared
  file read as "no keys of ours" — the absent-vs-corrupt conflation from 1.13.39
  recurring in the code written to clean up after it. `hooks.<Event>` popped a
  whole list a user can share (a real home carries 12 events). `installed_plugins`
  keys plugins `name@marketplace`, so an exact-match silently left the registry
  entry behind while the same file's `enabledPlugins` was matched correctly. And
  the listener service was enumerated in the eleven-location survey and never
  implemented — an uninstalled Empirica with a live daemon still polling the mesh.

## [1.13.40] - 2026-09-09

**A message-loss regression introduced in 1.13.39 and closed on both sides**, a
read-modify-write that could replace Claude Code's live state, and gardening
finally reaching the canonical log.

### Fixed

- **`empirica setup` could replace Claude Code's live state with a partial read.**
  `~/.claude.json` carries project history, costs and session state (115KB, 100
  top-level keys, 21 tracked projects on one box) and Claude Code writes it
  continuously. Setup did read-modify-write of the whole file with an atomic
  rename — and the rename is what makes that LOSSY rather than merely racy, since
  the replacement is total. Running setup from inside a Claude Code session, the
  obvious thing to do, is exactly that window. Worse: the reader swallowed a
  JSONDecodeError and returned an empty default, so a read that caught the file
  mid-write replaced all of it with a file containing only Empirica's own MCP
  entry. Absent and corrupt were conflated, and the caller's next act is always to
  write the whole file back. Now: a missing file returns the default, an
  unparseable one refuses; reads carry an `(mtime_ns, size)` stamp that the write
  re-checks before renaming; and the temp file is per-process rather than a fixed
  name two concurrent setups raced on. The same protection covers
  `settings.json` (where tool permissions accumulate during a session) and the
  plugin registries. Reported by a remote user outside issues/PRs — correct, and
  understated.

- **The idempotency key collapsed EVERY mailbox reply to one value, and the ledger
  swallowed genuinely new messages as replays.** `parent_id` and `summary` are both
  in `_VOLATILE_PARAM_KEYS` — stripped as per-emission ids and free-text prose,
  which is correct for a generic propose. 1.13.39 passed exactly those two as the
  key's params, so the dict reduced to `{}` and every reply of one type to one peer
  computed the identical key. The applied-keys ledger then did its job against
  meaningless input: it treated a new reply as a replay, discarded it, returned
  `ok: true`, and echoed the caller's own fields back as if stored. A distinct mesh
  message lost, reported as success. For a REPLY the parent IS the action identity,
  so the same semantics now ride non-volatile names — `reply_to` and a digest of
  the body rather than the prose, because the volatile list is right that free text
  should not key anything directly.

- **A legitimate replay and a fresh write rendered identically.** A correct key
  stops collisions; it cannot make a designed replay distinguishable from a new
  store — and on the retry path that is exactly the operator's question. Cortex was
  already sending the answer (`status='idempotent_replay'`, `replay_caught`) and
  the client read neither field. `idempotent_replay` now rides the reply payload
  with three states: `true` (the ledger returned your earlier attempt), `false`
  (newly stored), `null` (the server did not say). The null matters — an older
  cortex does not emit the flag, and reporting `false` on its silence would invent
  the answer.

- **A 409 key-conflict is not an ordinary refusal.** Cortex's server guard stores a
  request fingerprint and returns `409 idempotency_key_conflict` when a key hit's
  content differs — nothing sent, nothing replayed. Reported as a generic rejection
  that sends an operator to look at permissions; a 403 means "you may not do this"
  and this 409 means "your client's key derivation is colliding". Now distinguished
  with its own exit code and a message naming the remedy.

### Added

- **Gardening reaches git notes.** Notes are the canonical log and `rebuild
  --qdrant` imports them back INTO sqlite, so a note that disagrees is a PENDING
  REVERT rather than a stale copy. Gardening operated on sqlite alone. The two
  halves needed opposite fixes: `delete-artifacts` DID reach notes but destroyed
  the ref, and now moves it to `refs/notes/empirica-archive/` so the journey
  survives; `*-resolve` reached notes not at all, and now stamps the resolution
  into a note that stays ACTIVE — because sqlite keeps resolved rows, and archiving
  them would be a second divergence in the opposite direction.

- **`doctor` reports notes/sqlite divergence, and `--reconcile-notes` repairs it.**
  Measured on one practice the moment it shipped: 129 orphaned notes and 973
  unstamped resolutions — a rebuild today would resurrect 129 deleted artifacts and
  un-resolve 973. Dry-run by default, naming every artifact id; `--apply` writes and
  logs a receipt as a decision. Keyed on the notes ROOT (`git common-dir`), so N
  worktrees sharing one notes history reconcile exactly once — and the collapse is
  reported, because a run that quietly skips 21 paths is indistinguishable from one
  that had a single path. WARN rather than FAIL: this is true of every practice on
  the day it ships, and a fleet-wide red trains people to ignore doctor.

- **`--verify` distinguishes "could not reach" from "absent".** A fetch failure was
  reported as a missing artifact, and the failure summary named `--publish
  --local-artifacts` as the remedy — which races the GitHub release to fix a channel
  that was never broken. Observed on the 1.13.39 cut: four consecutive verifies
  disagreed with each other and with a direct curl, while `pip download` fetched the
  new wheel every time. The install-closure check now says which reading applies —
  re-run, and a flip means propagation while a stale answer that persists means the
  release really is self-reverting.

## [1.13.39] - 2026-09-06

**Three data-loss and data-integrity fixes.** The largest destroyed 4,781 points
across up to 24 practices on a single box, silently and permanently, via a verb
the gardening guidance recommended.

### Fixed

- **`rebuild` dropped seven collections nothing could refill.**
  `recreate_project_collections` deleted TEN collections; the re-embed step
  covered THREE. `rebuild.py` contained zero references to decisions or
  assumptions. So `empirica rebuild --qdrant` and `--qdrant-only` emptied
  calibration, episodic, goals, decisions, assumptions, epistemics and intents,
  recreated them empty, and **reported success**. Measured on one box before the
  fix: calibration 1,960 · episodic 1,688 · goals 1,036 · decisions 92 ·
  assumptions 5 — **4,781 points across up to 24 practices**, unrecoverable
  because nothing re-embedded them. A rebuild is precisely what someone runs when
  they already suspect their index is wrong, and `--qdrant-only` was named in the
  epistemic-gardening guidance as the way to refresh embedded payloads: **the
  documented remedy was the loss.** Root cause was two hand-maintained lists in
  different files, neither wrong alone. The drop set is now DERIVED from the
  refill set, and preserved collections are named in the receipt with their point
  counts. Two shipped code paths that told operators to run the destructive verb
  were corrected — one printed it immediately after an identity rekey that
  `--qdrant` would itself have reverted.

- **Decisions and assumptions had no re-embed path at all** — and 584 of them had
  never been embedded in the first place. `_embed_project_from_db` covered six
  artifact types and named neither, which is what made the rebuild destructive
  for them. Wiring it up took this practice from 11 decisions to 595 and 2
  assumptions to 81: the collections a rebuild would have destroyed were already
  98% empty. Both callers share one reader rather than a copy each.

- **One destination per artifact type.** `decision-log` wrote the typed
  collections while `log-artifacts` wrote `memory`, so where an artifact landed
  depended on which verb was used — and the documented default is the batch verb.
  Retrieval searches both, so the split never lost retrievability; it produced two
  half-populated buckets and a duplicate for anything in both. Both verbs now
  route decisions and assumptions to the typed collections, which carry the richer
  payload (choice, rationale, alternatives, reversibility, confidence) and the
  higher search boost.

- **`mailbox reply` treated a timeout as a rejection and stranded the parent.**
  `status = -1` comes only from the transport layer — no HTTP response arrived —
  while a 4xx/5xx returns its real code. The handler called it `failed` and
  returned before closing the parent, so a propose that HAD committed left the
  peer holding the reply and the sender's handshake open, which is the exact
  failure the verb exists to prevent. A second practice hit the mirror image and
  double-sent after a "failed" reply that had succeeded. Now attaches a stable
  idempotency key, retries once (the applied-keys ledger returns the original
  proposal rather than minting a second), and on a second silence reports
  UNRESOLVED with exit 2 — distinct from the 1 a real refusal returns — naming how
  to check and that re-running is safe.

- **`log-artifacts` accepted an invalid `epistemic_source` and stored NULL.** The
  single `*-log` verbs refuse an out-of-vocabulary value at the parser; the batch
  path passed it to a writer that discarded anything unrecognised and returned
  `ok`. A full session of batch-logged artifacts lost their provenance label
  silently. Validated up front now, with an error that names the confusion that
  causes it: `ran`/`read`/`retrieved` are CHECK-grounding values, not epistemic
  sources.

- **Scoped list endpoints did not say what they filtered.** `/api/v1/engagements`
  and `/api/v1/entities?type=engagement` apply different default scopes on
  different columns, returning 44 and 41 against a store of 52. Both correct;
  neither said so. From outside the serving layer that is indistinguishable from
  data loss, and it cost a peer practice an investigation and blocked a deletion
  decision. Both responses now carry `total_unfiltered` and a `scope` block naming
  the exact field — and each names the sibling endpoint's different field, so the
  two are reconcilable from the responses alone.

- **`lesson-create` returned an id for a lesson no peer could fetch**, then
  promised a retry that shared the failure. Federation ran only in the POSTFLIGHT
  sweep, so a lesson could carry `sharing_policy: org`, read as shared everywhere
  locally, and be invisible to the mesh — permanently, if the session ended
  without a POSTFLIGHT. Now federates at write time and reports `not_requested` /
  `published` / `deferred`. The first cut of that fix resolved the project one way
  only and told the caller "POSTFLIGHT will retry" when the sweep resolves
  identically: **a retry is only worth promising if it uses a different path than
  the one that just failed.**

- **The plugin backup was invisible under `--output json`** — files were backed up
  and nothing said so, in the mode scripts and CI consume.

- **Four more authenticated call sites onto the shared credential contract.** A
  hand-parsed credentials file is blind to OAuth-only seats and to the loader's
  precedence. The sharpest was `mesh_commands`, which gated on `api_key` being
  present, so an OAuth seat returned nothing to every caller before any call was
  attempted.

### Added

- **Empirica declares which skills it owns, versions and installs.**
  `skills/.empirica-skills.json` records owner, version and a content digest per
  skill. Ownership was previously inferred from absence in core's source tree,
  which made a retired skill indistinguishable from a peer's and a local edit to
  one of ours unattributable. Everything absent from the manifest belongs to the
  ecosystem-update lane and is preserved untouched.

- **A temporal doc-drift gate.** A test cannot judge whether a document is still
  true, but it can refuse to let ageing pass unnoticed: past 180 days a tracked
  doc must be fresh, archived, or registered with a reason. `pending_review` is a
  deliberately distinct state from `verified_current` — "its subject still exists"
  is evidence a doc is not describing dead code and is NOT evidence the content is
  correct — and carries a deadline that fails the test when it passes.

### Internal

- The fail-closed error-reporting suite no longer writes real issues into the live
  store.

## [1.13.38] - 2026-09-05

A release about **the difference between "nothing is there" and "I could not
look"** — three independent places where those two states rendered identically,
and the broken one looked healthy.

### Fixed

- **Eleven payload builders discarded the text they were storing to preserve.**
  Every long string in a Qdrant payload is kept twice: a capped `<field>` for
  ranking and display, and a `<field>_full` holding the whole thing. The
  condition was inverted — `text_full: text if len(text) <= 500 else None` — so
  the full copy was populated only when the preview already held it, and `None`
  in exactly the case it exists for. Every reader in the tree is written
  correctly as `x_full or x`, so all of them silently received a 500-character
  fragment with nothing saying it was one. Measured on one practice: **2,507 of
  5,833 memory points (43%)** carry a cut with no full copy — episodic 2,028,
  finding 261, mistake 151, decision 48 — plus 119 of 1,409 `code_api` points at
  a different cap. **The vectors were never affected**: every caller embeds the
  full text before building the payload, so similarity search always ranked on
  complete content, which is why this was invisible to search quality and shows
  up only when a human or peer reads a result and it stops mid-sentence. Three
  variants, not one: ten inverted; `project_decisions` had **no `rationale_full`
  at all**, losing a decision's reasoning outright in the collection that looked
  like the good copy; and one that populated `_full` *always* but capped it too,
  so the fragment looked whole and could not be detected. Now one
  `preview_fields` helper plus a `<field>_truncated` flag — a preview that does
  not declare itself a preview is indistinguishable from a whole thought.
  Existing points keep their truncated payloads until re-embedded; the SQLite
  rows are intact, so nothing is unrecoverable.

- **`delete_project` applied "unknown is not zero" to one backend of two.** An
  unreachable Qdrant correctly refused. An unreadable SQL reference table — an
  older schema without `entity_registry` — recorded a string, failed an
  `isinstance` filter, scored 0, and read as *no references*, so the delete
  **proceeded with its references never checked and reported a clean success**.
  The safety rule was stated in prose in the docstring and implemented for the
  one backend whose failure mode had actually bitten. The check now iterates the
  backends rather than naming one, and a refusal names **both** causes when both
  apply, instead of sending an operator to fix the first and hit the same wall.

- **`entity-delete --force` was advertised by the refusal and absent from the
  CLI.** The handler read `getattr(args, "force", False)` and nothing ever added
  the flag, so the escape the error message named could not be taken. Failing
  closed meant nothing was destroyed — it would have surfaced as an operator
  believing they mistyped a flag that never existed.

- **`lesson-create` returned an id for a lesson no peer could fetch.**
  Federation ran only in the POSTFLIGHT sweep, so between create and POSTFLIGHT
  a lesson carried `sharing_policy: org`, read as shared on every local surface,
  and was invisible to the mesh — while the receipt said nothing about the pool.
  Handing that id to a peer is the obvious next move and it failed for a window
  closing at POSTFLIGHT, **or never**, if the session ended without one, leaving
  the lesson permanently private while every local read said `org`. Found by a
  peer practice consuming the artifact within the hour of publication; no local
  test could have caught it, because every read on the authoring side resolves
  locally and passes. `lesson-create` now federates immediately and reports one
  of three named states — `not_requested` / `published` / `deferred` — so a
  policy that never asked to publish is distinguishable from a publish that
  failed. The sweep remains the backstop.

- **Three more private credential readers onto the shared contract.**
  `system_event`, `mesh-agreements` and cockpit auto-accept each hand-parsed
  `~/.empirica/credentials.yaml`, which is blind twice over: to OAuth-only seats
  (no `api_key` to find) and to the loader's own precedence, so a repo-local
  credentials file was invisible to a reader that only opened `HOME`. Every
  private resolver is its own 401 contract.

### Added

- **The adoption contract for shared goal criteria.** Cortex is the registry and
  transport for criteria and never the evaluator, because the evidence a
  criterion is graded against is seat-local by nature. Adoption now translates a
  shared goal's criteria into the locally-evaluated vocabulary and **never maps
  an unparsed criterion to `completion`** — that was the defect the vocabulary
  widening removed, where one method applied to everything and so produced a
  verdict on every criterion. Two distinct labels, deliberately: `undetermined`
  means *the author never graded it*, `untranslated` means *the author graded it
  checkably and our parser could not map it*. Collapsing them would hide
  translator gaps inside author gaps permanently, since nobody sweeps
  `undetermined` asking which of these are their own parser's fault.
  `untranslated_backlog()` makes that remediation triggerable.

- **A project deletion owner, and `entity-delete` routes to it.** Whoever owns
  the write owns the delete: `global_projects` is the project store's table, so
  removing a row is its operation and the index verb delegates rather than
  reaching in. The check consults SQL *and* Qdrant, because deleting a project
  row while leaving its collections is precisely how orphaned collections are
  minted — 13 of them, holding 264 points, were cleaned from one box the same
  week.

### Internal

- The fail-closed error-reporting suite no longer writes real issues into the
  live store while running.

## [1.13.37] - 2026-09-05

### Fixed

- **PREFLIGHT could report a BROKEN retrieval as an empty graph.** `patterns` returned
  `null` whether retrieval raised, was never attempted, or the graph genuinely had
  nothing — so a practice could run with **no retrieval at all and never learn it**.
  Unlike the write-side defects, this one leaves *no residue*: nothing accumulates, so
  nothing can be enumerated afterwards to discover it happened, and a whole session of
  ungrounded work is indistinguishable from one correctly told the graph was empty.
  `patterns` is now always a dict with an explicit state — `ok` / `empty` /
  `not_attempted` / `unavailable` — and `unavailable` carries the exception plus an
  instruction to treat the transaction as ungrounded and re-run once the embedding
  backend is reachable.

- **An unresolvable project INVENTED an id rather than refusing.** The fallback minted
  `md5(f"session-{id}")` as a project_id, so every unresolved session created a Qdrant
  collection no reader could ever query. Measured 6 such collections holding 45 points
  of real findings and dead-ends, up from 3 the week before. The fallback's *purpose*
  is sound — do not lose the artifact — but the **uniqueness** was the harm. Now one
  well-known sentinel, `unresolved-project`, so everything unplaceable lands in a
  single queryable bucket an operator can audit and a repair path can reattach, and
  the write warns instead of being silent.

- **The Sentinel firewall could wedge with its own remedy denied.** PREFLIGHT returned
  `ok: true` while the `active_transaction*.json` the firewall reads was never written
  (the write sat behind `except → logger.debug("…non-fatal…")`), so the gate stayed
  pinned to a stale closed transaction and denied every praxic call with *run new
  PREFLIGHT* — blaming the practitioner for what they had just done. And the deny's
  named remedy was itself denied, because the allow-list matched literal prefixes and
  `empirica --verbose preflight-submit -` failed every one.

- **`empirica listener on` could not see an OAuth-only seat.** The ntfy topic resolver
  read `api_key` straight off the config, so after the api_key retirement an OAuth-only
  seat resolved no topic and arming failed while the seat was correctly authenticated.
  Now routed through `cortex_bearer` (OAuth-first, api_key fallback, dead-key
  suppression). Also measured and pinned: 18 modules resolve `api_key` inline while
  never calling the shared helper; 5 legitimately own the credential, the rest are
  recorded with a guard that fails when a new one joins.

- **`git push` exiting 0 is not evidence that anything replicated.** A refspec matching
  nothing exits zero and pushes nothing — indistinguishable from replicating the whole
  graph. Two practices carried five-figure local-only ref counts while every push had
  "succeeded". `sync-push` now judges by whether the remote MOVED, with verdicts
  `replicated` / `partial` (with magnitude) / `not_replicating` / `unknown`.

- **A command that printed an error could exit 0.** An AST walk found **107 of 152**
  `handle_cli_error` call sites reporting an error then falling off the end of their
  except block. Fixed at the boundary rather than per-handler.

- **`completion` criteria stopped over-claiming**, and an unchecked criterion no longer
  reports as a met one. `SubtaskCompletionEvaluator.applies()` was `return True`, so
  every authored prose criterion was scored as a subtask ratio — the mechanical cause
  of the *task completion 0% vs threshold 100%* nudge that fired on ~15 consecutive
  POSTFLIGHTs and was rightly ignored.

- **`lesson-create` silently replaced an existing lesson in place** — same id, same
  version, body gone, no history — on a store whose contract is that a lesson is
  permanent. It now refuses, naming both designed paths (version bump + `--supersedes`,
  or a new name). Test-noise lessons became deletable via `delete-artifacts` with its
  existing dry-run, which names the lesson rather than counting it.

### Added

- **The criterion vocabulary can say what practitioners were already trying to say.**
  Measured across 59 practice databases: 5,462 of 5,484 success criteria (99.6%)
  carried `completion` — including 2,473 authored conditions no subtask ratio can
  judge. The field was degenerate, not unused: one value because there was one choice.
  New, derived from a corpus pass rather than invented: `tests_pass`, `committed`,
  `artifact_exists`, and `prose` / `undetermined` so an uncheckable done-condition is
  *declared* rather than stamped with a lie. Every new evaluator is observed both
  passing and FAILING in tests; absent evidence skips with a reason.

- **`/pre-action-grounding` skill.** Decompose → investigate → grade
  (`read`/`ran`/`retrieved`/`assumed`) → ask only the load-bearing residue → bank the
  rest as assumptions → emit a goal whose criteria are typed where an evaluator reaches
  and honestly prose where none can.

- **`projects-sync --publish`** — opt-in phase provisioning Forgejo remotes per
  registered project via the existing `forgejo-publish` machinery. Never a side effect
  of a routine sync.

- **`--version` warns when the ambient `python3` imports a DIFFERENT empirica** than the
  CLI. Two codebases under one name is a normal dev state; not knowing is the defect.

### Removed

- **The CRM-over-git-notes transport, built and ripped out the same day.** Git notes are
  shaped for append-only per-practice claims; CRM rows are mutable shared state with one
  identity per real-world thing. Every piece of machinery it needed — LWW merge, an
  `incoming/` namespace, refused deletes, reconciliation state — was compensating for
  the substrate. Shared CRM identity moves to cortex-hosted postgres; per-practice
  knowledge about entities stays local. Removed rather than deprecated, so no past
  assumption survives to mislead.

## [1.13.36] - 2026-09-03

### Added

- **The criterion vocabulary can finally say what practitioners were already trying
  to say.** Measured across 59 practice databases: 5,462 of 5,484 success criteria
  (99.6%) carried `validation_method: completion` — including 2,473 authored
  conditions like *SSH password auth disabled* that no subtask ratio can judge. The
  field was degenerate, not unused: one value because there was one choice. New
  methods, derived from a corpus pass rather than invented: `tests_pass`
  (`test_pass_rate` ≥ threshold), `committed` (`commit_count` ≥ threshold — a count,
  not a ratio), `artifact_exists` (the description IS a path), and `prose` /
  `undetermined` so an uncheckable done-condition is *declared* rather than stamped
  with a lie. Two derived axes deliberately absent, pinned by test: `count_threshold`
  is `quality_gate` under another name, and `no_regression` needs baseline machinery
  that does not exist. Every new evaluator is observed both passing and FAILING in
  tests, and absent evidence (no pytest report, work outside git) skips with a
  reason — never a pass, never a confident wrong answer.

- **`/pre-action-grounding` skill — the protocol's core-side surface.** Decompose →
  investigate → grade (`read`/`ran`/`retrieved`/`assumed`, the CHECK vocabulary
  reused) → ask only the load-bearing assumed residue (0–2 questions) → bank the rest
  as `assumption-log` → emit a goal whose criteria are typed where an evaluator
  reaches and honestly prose where none can. Built for requesters who don't volunteer
  the *why* or the done-condition; the Cowork half ships from cortex on the same
  substrate.

- **`provides.declined` — a practice can say what it is NOT for.** `requires` got a
  third state; `provides` did not, so an exclusion could only be a YAML comment.
  **The wrong answer costs more here:** a wrong `requires` produces a missing file
  that fails at first use, a wrong `provides` produces a **misroute** that fails
  silently for as long as the sender is patient. A standards-submission deadline was
  escalated to a remote-ops practice, correctly addressed and entirely misrouted, and
  sat for a day looking coordinated. Same rules as the requires block — reason
  required, an axis cannot be both provided and declined — and the positive state now
  reads back as `provides` rather than `consumes`, with `side=` to disambiguate
  `skills`, which exists on both blocks meaning different things.

### Fixed

- **The Sentinel firewall could wedge with its own remedy denied.** Two halves of one
  observed incident. PREFLIGHT returned `ok: true` with a transaction_id while the
  `active_transaction*.json` — the firewall's ONLY input — was never written: the
  write sat behind `except → logger.debug("…non-fatal…")`, so the gate stayed pinned
  to a stale closed transaction and denied every praxic call with *run new
  PREFLIGHT*, blaming the practitioner for the thing they had just done. The write
  now raises on an unresolvable path, is verified through the surface the firewall
  actually reads, and a failure rides out on the response as `firewall_warning` with
  impact and recovery. And the deny's named remedy was itself denied: the allow-list
  matched literal prefixes, so `empirica --verbose preflight-submit -` — the exact
  escape hatch, with the flag someone debugging adds — failed every prefix. Global
  flags are now stripped before the tier match (only the three real ones, only
  leading, with a negative control so `--wat` still fails).

- **A command that printed an error could exit 0.** `handle_cli_error` returns None
  and the dispatcher mapped None to success; an AST walk found **107 of 152** call
  sites reporting an error and then falling off the end of their except block.
  Observed twice on `goals-create` alone: a rejected criterion and a
  UNIQUE-constraint save failure, both `❌`-printed, both rc 0 — a scripted caller
  records a goal that does not exist. Fixed at the boundary (the report is recorded;
  the dispatcher fails closed on it), not per-handler — patching 107 leaves the
  108th to be written wrong. Explicit returns still win, `ok: true` still wins,
  broken pipes stay exempt, and the record scopes to one dispatch so residue from an
  earlier in-process command cannot fail a later clean one.

- **`completion` criteria stopped over-claiming.** `SubtaskCompletionEvaluator.
  applies()` was `return True`, so every authored prose criterion was scored as a
  subtask ratio — the mechanical cause of the *task completion 0% vs threshold 100%*
  nudge that fired on ~15 consecutive POSTFLIGHTs and was rightly ignored: it was
  structurally incapable of saying anything else. It now claims only the auto-filled
  sentinel, metric-named descriptions, and explicit thresholds; an unmatched
  dispatch reports `passed: false, skipped: true` instead of `passed: true`, because
  an unchecked criterion is not a met one. The vocabulary itself is now ONE constant
  consumed by both validators (CLI and MCP) with a test against a second literal
  copy reappearing.

- **A project UUID skipped cross-project routing entirely.** The guard was
  `not _is_uuid(project_id)`, so passing a project's canonical UUID — the most
  precise identifier, the one you reach for when you want certainty — was the single
  form that got no routing. The row was written to the CALLER's database, correctly
  stamped with the target's `project_id`, so a caller-side read-back keyed on
  project_id **passed** while a session inside the target project read its own
  `sessions.db` and never saw the artifact. A peer's prevention experiment ran cold
  because the primed subject was never exposed to a prior they had verified. A UUID
  now routes exactly like a name; a UUID that IS the local project's own id stays
  local, since an unregistered local project is a normal state.

- **A write whose session-project differs from the cwd-project now says so.** A naked
  `finding-log` from inside a different registered project writes to the *session's*
  project while the stale-mapping guard logs *"trusting cwd"* — two ground truths, and
  a peer got a real foreign-context row in their graph. **Which should win is a design
  question and is deliberately not settled here**; what changed is that the divergence
  is no longer silent.

- **`--project-id <unresolvable>` wrote the artifact anyway, under the unresolved
  string, and exited 0.** The log line said *"using local DB"* and was wrong twice:
  the row did not land in the local project, it landed in the local database file
  under a foreign key — invisible to every project view, the caller's included. A typo
  in a project name silently stranded an artifact. Now refuses, names the registered
  projects, and exits non-zero. **Two sites, not one** — `goals-create` carried the
  identical `if cross_db:`-with-no-else shape and the reporter had only hit the
  artifact path. (Reported with a live repro by empirica.david.ecodex, found because
  their side does keyed read-back verification after every cross-project write.)

- **Every artifact-log error path returned success.** Eleven handlers ended their
  `except` with `return None`, which the dispatcher maps to exit 0 — so `finding-log`
  failing for *any* reason reported success to its caller, and every hook, cron and
  script that logs an artifact recorded a success it never got.

- **The release gate reported `1 failed` and never named the test.**
  `compliance-report`'s pytest check emitted counts only, so a failure that blocked a
  cut took a full manual re-run of a ~6,900-test suite to identify — **while the id
  was in the pytest output the parser was reading and discarding.** Receipts now carry
  `failed_tests`, the human tail prints them under the FAILED line, and a truncated
  list says it was truncated.

- **A lazy-import test blamed the code for the harness's own failure.**
  `test_cli_lazy_imports` measures an ABSENCE by importing in a subprocess; under a
  concurrent full-suite run the subprocess could not finish, and the failure surfaced
  through an assertion worded *"empirica.cli eagerly imported httpx"*. The import was
  never eager — verified nine times, standalone and under load. A resource failure
  accused the code of a regression it had not made. The harness now retries once and,
  if it still cannot measure, fails saying **HARNESS FAILURE, not an eager-import
  regression** — not a skip, which would let a genuine regression hide behind a loaded
  machine. A positive control asserts the instrument is still live.

## [1.13.35] - 2026-09-03

### Documentation

- **A lesson is PERMANENT — said before someone writes one, not after.** The store
  has no delete verb and four layers; authoring guidance now leads with that rather
  than leaving it to be discovered.

### Changed — BREAKING (sync configuration)

- **No remote has a default any more. Unset means refuse.** `remote`,
  `notes_remote` and `code_remote` all ship as unset, and `sync-push`,
  `sync-pull`, `profile-sync` and auto-push now REFUSE rather than guess a
  destination — naming the git remotes the repo actually has and the exact
  `empirica sync-config <key> <remote>` that fixes it.

  The old defaults were `forgejo` for notes and `origin` for code. Both read as
  safe and produced **opposite invisible failures from the same literal**: on a
  seat where `origin` is a public GitHub repo the code default pointed at
  publication and would have *succeeded*; on a seat with no `origin` at all,
  notes synced nowhere for weeks. In neither case did anything say which case you
  were in. A default that is usually right is the worst possible shape for a
  destination, because a wrong guess here is a publication decision made by a
  literal.

  **Upgrading:** a seat that relied on the implicit default will see one refusal
  from `sync-push` until the choice is made explicit. The refusal carries the
  command. Nothing is lost — this makes an existing implicit target explicit.

### Added

- **`declined` — module manifests can express a DELIBERATELY refused layer.**
  `requires.declined.prompts` / `.skills` map a layer name to the reason it is
  refused, and `declaration_state(manifest, layer, kind)` is the reader, returning
  `consumes` / `declined` / `undeclared`. Without a third state a declaration gate
  sees two — declared, and nothing — and a considered refusal and a practice that
  forgot land in the same place, so the gate fires on the best-declared seat in the
  fleet. The reason is **required**: a bare declined name relocates the silence
  rather than removing it. A layer listed as both consumed and declined is rejected.
  `module validate --output text` prints declined layers with their reasons, and
  `validate_manifest_file` returns a `declarations` block. Backward compatible.
  New `docs/architecture/MODULE_MANIFEST.md` is core's canonical schema reference.

- **`sync-status` can now say "notes are NOT replicating".** It counts note refs on
  the remote and reports a `replication` verdict — `replicated` / `behind` /
  `not_replicating` / `unknown` / `nothing_to_replicate` — with the magnitude, not a
  boolean. **Configuration is not replication, and only the first was answerable
  before.** Measured across four practices: ~9,500 epistemic artifact refs had never
  left the machine they were written on while `sync-status` reported healthy for
  every one. An unreachable remote degrades to `unknown` *carrying the reason* —
  never to zero (which would report a healthy seat as catastrophic) and never to
  silence (which is the original defect). **The `replication` key is always
  present**, including when nothing could be computed — an absent key cannot be
  told apart from *computed and fine*, and an unconfigured remote is the default
  state of every seat after the change above, so that was the common case at
  rollout rather than an edge. `--local` skips the network call and says so.

- **`doctor`: "Deployed plugin fresh"** — the Claude Code plugin is a COPY, so
  `pip install -U` refreshes the package and leaves it untouched. The supervisor
  backoff, the sentinel gate and the arming block all live in that copy: a release
  that fixes them fixes nothing until it is synced, while every version surface
  reports the new number. **`doctor` is deliberately exempt from the CLI's plugin
  auto-heal** (it would re-enter), so the one verb you run to check install health
  neither healed this nor reported it — and `diagnose` checks only that the plugin
  files *exist*. It also surfaces the `.plugin_autosync_failed` breadcrumb, which
  `cli_core` writes specifically so doctor can show it and nothing did. Reports,
  never heals.

- **`trajectory_path` now has one spelling.** `global_projects.trajectory_path` is
  declared `TEXT NOT NULL UNIQUE`, and callers walked past that by spelling the same
  directory two ways — `str(project_path / ".empirica")` and `str(git_root)`. SQLite
  compares strings, so a project registered by both routes produced **two rows** and
  the constraint never fired. Normalised at both write sites via
  `empirica.config.path_resolver.canonical_trajectory_path`. **The contract was
  already documented** in the registration helper's own docstring — a docstring
  stating a contract is not enforcement. Found by a peer auditing an unrelated orphan
  report; a structural test now fails if any future writer of that table skips the
  normaliser, which is how the second writer was caught.

- **`doctor`: "CLI matches checkout"** — the `empirica` on PATH can be a snapshot
  copy while you stand in a checkout, and **both report the same version**, so
  `--version` matching is not evidence and never was. The cost is not a stale binary
  but a *misattributed test result*: a practitioner ran a shipped fix against a copy
  predating it, got pre-fix behaviour, and was one message from reporting the fix
  broken. WARN, never FAIL — running a released copy on purpose is normal; not
  knowing is not. `empirica --version` now also prints `Mode: editable/source` or
  `copy (snapshot …)`.

### Fixed

- **`delete-artifacts` reported success while leaving the fact retrievable.** It
  deleted the `_memory` vector and left the `_eidetic` mirror, so an artifact an
  operator had been told was gone stayed semantically searchable — and Qdrant answers
  a delete of a point that was never there with `completed`, so the call succeeding
  proved nothing. It now reads before deleting and reports `deleted` / `absent` /
  `unavailable` / `error` per collection. Its audit row was worse: the insert targeted
  `project_decisions`, **a table that has never existed in the schema**, so every
  write raised and was swallowed — a verb whose audit trail was empty for its entire
  life. (#412, #413 — thanks @kars85)

- **`NOETIC_MCP_CORTEX` was labelled "all read-only search/investigate"** above
  `ingest_file`, `ingest_batch`, the artifact-log family and bus dispatch — all of
  which write. The entries were honest; the header was not, and that set is what
  someone auditing the noetic firewall reads. No membership changed: the header now
  names the three kinds that live there and says membership is a **decision**, and a
  test requires every entry to carry its own justification.

- **A one-ref replication gap rendered as `(0%)`**, putting the prose in
  contradiction with the categorical `behind` beside it. Now `<1%` — the integer
  `behind` was always right and is what consumers should threshold on.

- **`compliance-report`'s verdict was header-only**, so `| tail` showed a frameworks
  banner that looks like a summary and carries no outcome. A practitioner read the
  tail, saw only passing rows, and reported "all controls pass" while lint and
  complexity were failing above the fold. The footer now repeats the verdict, **names**
  the failures rather than counting them, and lists `unavailable` separately so a
  skipped check is never folded into the pass count.

- **Lesson `tags` were uncorrectable**, and enabling them exposed a bind that had
  worked by coincidence: `update_metadata` bound raw values, which sqlite3 cannot do
  for a list.

- **The file-source API route guarded `.resolve()` and left four sibling calls bare**,
  and the `read_bytes()` fallback sat *inside* an except handler where no sibling
  `except OSError` could reach it.

- **A subscribe test bet on scheduler latency** and failed on a loaded machine.

- **`notes_remote` retargeted one verb and not the other.** `profile-sync`
  resolved `notes_remote → remote → "forgejo"` while `sync-push`/`sync-pull` read
  `remote` alone, so `sync-config notes_remote X` moved profile-sync's destination
  and left sync-push pointing elsewhere. One key, two verbs, two destinations.
  All four now resolve through one shared resolver (`empirica.core.sync_remotes`).
- **`sync-status` ignored the configured remote.** It took its remote from args
  with a literal default and never read the config, so a correctly-configured seat
  was told it was unconfigured — sending the reader to re-do a write that had
  already succeeded. The status verb is what someone consults to decide whether a
  thing is working; when it is the wrong one it does not merely fail to inform.
- **`sync-status` now distinguishes *unset* from *misconfigured*.** `remote: null`
  (nobody chose one) and `remote: <name>, remote_configured: false` (chosen, but
  not a git remote here) used to render identically and have opposite fixes. Code
  and notes are also reported separately and never folded into one availability
  flag — `sync-push` moves notes only.
- **`sync-config <key> <value> --output human` raised `UnboundLocalError` on every
  invocation.** The single-key path never computed the remote locals the human
  renderer read unconditionally. Invisible because the default output is JSON, and
  `--output human` is what a person reaches for exactly when they are unsure
  whether the write landed.
- **`sync-config` printed four valid keys while validating seven** —
  `code_remote`, `notes_remote` and `auto_push_on` were settable and undocumented
  at the point of use. The printed list is now derived from the validated one.
- **Two hints advertised `empirica sync-config --set key=value`, a flag no parser
  reads.** The verb takes positional `key value`.

## [1.13.34] - 2026-09-01

Eight fixes with one shape: **a surface that reported success on the axis it
measured while silent on the axis the user cared about.** Three were reported by
practitioners whose stated mechanism was wrong and whose symptom was real — in
every case the defect sat one layer from where it appeared.

### Fixed
- **`projects-sync` printed an error, discovered nothing, and exited 0.** Four
  defects on one path, each hiding the next. The trigger is the **interpreter
  version**: `Path.is_file()` raises on `EACCES` up to CPython 3.12 and swallows
  it from 3.13, so a single unreadable directory aborted the whole walk on older
  interpreters and was invisible on newer ones. The same walk already guarded
  `iterdir()` and left two sibling `stat` calls bare.

  Then it reported success anyway — the handler returned `None`, which maps to
  exit 0, so the verb crashed and told its caller everything was fine. **The
  consumer that matters is not the human reading the error but every cron job,
  hook and CI step that trusts the status**; those recorded silent no-ops as
  successful syncs for as long as the verb has existed. A history of green runs
  from it carries no information. Under `--output json` the failure path emitted
  human text, so a caller got unparseable output *and* a success code. And the
  error handler itself raised `UnboundLocalError`, because `output_format` was
  read after the walk that failed — an error path depending on state the error
  prevented from being set is not an error path.

  A defect gated on the interpreter version presents as environmental flakiness,
  and the honest conclusion available to each party individually is that the
  other's environment is at fault. Both were measuring correctly.

- **Partial-failure detail was collected and then dropped.** `projects-sync`
  builds `{name, outcome, status, reason}` per project; the human renderer
  printed only the counts, so *"19 registered, 3 failed"* named nothing to act
  on while the data sat in the same dict. `--output json` carried it all along —
  which means the people who hit this are the ones least likely to be piping to
  `jq`. Failures are now named with status and reason.

- **`sync-status` advertised a code remote nothing pushes to.** In dual-remote
  mode it rendered `Code: <remote> (public)` beside the notes line as though both
  were synced. Nothing in empirica pushes code — `sync-push` carries two refspecs,
  both notes. **A false label does not merely fail to inform, it terminates the
  enquiry**: someone auditing their config saw code listed as configured and
  stopped looking. Both lines now name the verb that actually moves them.

- **Unrecognized-flag errors echoed argument *values* verbatim**, so passing a
  long body to a flag that does not exist buried the `error:` prefix thousands of
  characters upstream and the visible tail was the caller's own text. Legibility
  that degrades with argument length degrades hardest on authoring verbs, and the
  result is not a worse error but a *misdiagnosis with a direction* — a seat
  concluded the verb had silently created nothing. Flags now print in full;
  values past 120 characters become a length marker.

- **`lesson-create`'s payload schema was reachable only by failing.** The
  unknown-field rejection enumerated all fifteen accepted fields; `--help` listed
  none, so the schema was learned by submitting wrong payloads. **When an error
  message is more informative than the help text, the help text is the defect.**
  Now derived from the same constants the validator enforces, with the closed
  vocabularies and a worked example that a test executes rather than eyeballs.

- **`forgejo-publish` gained `--dry-run`.** It provisions a repository and had no
  preview, so the only way to learn what it would do was to let it do it — which
  blocks both reviewing a run and *diagnosing* the mint path without creating a
  real repository to answer the question. **A verb with no probe mode can be used
  but not investigated.** The preview names the project and stops before the
  mint; it does not invent the repository URL, which cortex assigns at provision
  time.

- `--help` for `projects-sync` no longer leaks an internal proposal id, and now
  states its exit contract — worth saying explicitly, since the verb returned 0
  for everything before and no caller had reason to check.

## [1.13.33] - 2026-08-28

### Fixed
- **A fixed respawn interval is a storm generator, and it was our own canonical
  advice.** The arming pattern we prescribe — `while true; do empirica loop
  listen …; sleep 3; done` — produced a measured **5,982 requests in one day** on
  a seat where a present-but-wrong credential made the listener refuse and exit.
  No in-process mitigation can fix that shape: backoff counters, mute windows and
  strike caches all live in the process, and a three-second respawn resets them
  forever. From the server it looks like a poll loop, which backoff *does* fix, so
  the diagnosis lands on the wrong layer. **The backoff has to live in the
  supervisor**, and all three of ours lacked it.

  The shell wrapper now backs off exponentially on fast exits (3s → 300s, reset by
  a run that lasts, POSIX sh only), and **announces every backoff on stderr** —
  the Monitor tails that stream, and a silent slowdown is just a slower silence.
  systemd gets `RestartSteps` + `RestartMaxDelaySec`; launchd gets
  `ThrottleInterval=60`, which is the whole policy there because launchd has no
  backoff primitive.

  `StartLimitBurst=5` was recorded as protecting the systemd units. It does not:
  at `RestartSec=5` in the default 10s window that is **2 starts against a burst
  of 5**, so it never trips — and the units deployed on a live box carried no
  `StartLimit` lines at all. The limiter is now disabled deliberately, because a
  hard stop layered on backoff fires during the fast early steps and leaves the
  listener silently dead; for something people depend on, degrading loudly beats
  stopping quietly. Two of our own tests were defending the defect — one *named*
  for the property while asserting a mechanism that does not deliver it, the other
  pinning the literal `sleep 3` as expected. Both now assert the contract.

- **`lesson-create --from-global` had never worked for any lesson that was ever
  stored.** The pool returns the stored record — `id`, `created_timestamp`,
  `org_id`, `relations`, `execution_count` and a dozen more — and the create path
  validates against the authoring shape, so every ingest died on `Unknown
  field(s): …`. Cross-practice lesson propagation is the only sanctioned path for
  an artifact to cross a practice boundary, so the verb being inert meant the
  mechanism for sharing a pattern from one source did not exist.

  It survived its whole life because it **failed loudly and named the producer's
  twenty fields**, which reads as a malformed record rather than a broken verb —
  so the natural response is to copy the lesson inline, the exact anti-pattern
  such a lesson warns about. Error text that names its input is an accusation; a
  producer/consumer shape mismatch has to say which side expected what. Fixed by
  projecting onto the accepted set (derived, not a hand-maintained drop-list).

  That projection trades a loud failure for a silent one, so it carries its own
  guard: a record whose *teaching* content is missing or renamed now refuses
  rather than storing a husk and reporting `ok: true` with `step_count: 0`, and
  the refusal names the fields the filter discarded so upstream drift is
  diagnosable from the message alone.

### Changed
- The constitution gains **§VII — Tools, skills, prompts: which one is this?**
  A tool *acts*, a skill *guides*, a prompt *frames*. Wired from a shared lesson
  rather than restated, so the discriminator has one home.

## [1.13.32] - 2026-08-25

### Fixed
- **The api_key fallback presented credentials already known to be dead.** A
  stale-credential device elsewhere 401-stormed for 25h across ~10k requests
  because a bare 401 is indistinguishable from a transient failure. Cortex now
  states on the wire whether retrying can ever work (`credential_status` +
  `retry`); `expired_token → refresh` is the only retry-with-hope state. Core's
  side: `cortex_bearer`'s docstring claimed the fallback avoided "sending a dead
  credential" — true of the TOKEN and false of the KEY. `cortex_access_token`
  correctly returns `None` on expiry-without-refresh, and the fallback then handed
  back an api_key that might itself be revoked, forever, with zero
  `/v1/oauth/token` attempts. **The guard named the wrong credential.** Terminal
  verdicts are now recorded and such a key is skipped.

  Three properties carry the design, each with a test: the **escape path is always
  open** — a mark clears the moment `credentials.yaml` changes, so `auth login`
  un-brickes a seat by writing the file, with no reset command to discover;
  **absent fields fail open** — an older server or a proxy that ate the body marks
  nothing; and **suppression is legible** — a skipped credential returns a reason,
  never a bare `None`, so it cannot be mistaken for a seat with none configured.
  Credentials are identified by truncated SHA-256, never stored.

  The api_key fallback itself is unchanged: keys retire as a direction, once
  clients handle credential death cleanly, not as a revocation.

### Security
- **The secret scanner could not see this project's own credential format.** The
  `secret_scan` compliance check reported `unavailable — tool not installed`,
  which is honest. Installing the scanner alone would have made it report **pass**
  — and that is strictly worse, because a pass reads as *no secrets* and means *no
  secrets I have a detector for*. Measured: a credential in this project's own
  format scored **zero findings** against the stock detector set, so a check mapped
  to EU AI Act Art. 15(4) and GDPR Art. 32 would have gone green over it.
  `security/trufflehog-detectors.yaml` adds detectors for the formats this project
  actually issues, wired via `--config` and degrading to a stock scan when absent.
  Negative controls included, because a detector that fires on prose about
  credentials gets disabled rather than obeyed.
- One OWASP finding suppressed at the line with its reason stated — a logger rule
  firing on the word "token" near credential-handling code, where every
  interpolated value is a literal diagnostic string. Scoped to that rule and that
  line, so a genuine leak anywhere else still fires. Blanket suppression to reach
  a green report makes every future run worthless while looking better than today.

### Changed
- A corrupt `credential_health.json` was indistinguishable from no file at all —
  both fail open, but only one is a problem, and marks silently never applying is
  the failure this module exists to prevent. A missing file stays silent; an
  unreadable one warns.

## [1.13.31] - 2026-08-24

### Fixed
- **A destructive command could ride behind a safe `empirica` verb.** Between
  transactions the Sentinel allows the artifact lifecycle through — closing goals,
  resolving unknowns, logging findings — via a predicate that matches on the
  *leading verb*. It was consulted on whole commands and sat **last** in that
  branch, so it rescued exactly what the chain-aware classifier had already
  rejected: `empirica goals-list` followed by a newline and anything at all was
  allowed, through newline, `;`, `&&`, `||`, `|` or `&`. Split into two predicates
  whose names carry the distinction — one asks *is this VERB safe?*, the other
  *is this INPUT safe?* — because folding the guard into one broke every heredoc
  form, and heredocs are how every JSON payload in this system arrives. The
  statement check understands them: it skips the body and checks after the
  terminator, which is where a second statement would actually hide.
- **`sqlite3 -header -column <db> "SELECT …"` was refused as praxic.** `-column`
  sat in the value-taking flag set, but it is a bare output-mode flag like
  `-header` and `-box`; it is `-mode column` that takes a value. Listed as
  value-taking it swallowed the token after it — the DB path — leaving one
  positional, which the shape check correctly reads as a writable REPL. So
  `-header <db> "SELECT"` passed and `-header -column <db> "SELECT"` did not, and
  the refusal named the loop state rather than the flag. A denied read is not
  harmless conservatism: it teaches rubber-stamping a CHECK to get at
  information, which costs more than it protects.

### Changed
- **The always-loaded artifact-type vocabulary now names a third confusion.** It
  had two — finding-vs-mistake, assumption-vs-unknown — and the missing one is the
  expensive one: an *inference sitting inside an observation* is **two artifacts**.
  What you observed is the finding, what you supplied is an assumption, edged to
  it. An artifact is read as a unit, so a tag on the whole of it cannot mark part
  of it; `epistemic_source`, a confidence or a caveat in the prose are all honest
  and none stops a reader lifting a proper noun out of the sentence.

## [1.13.30] - 2026-08-23

### Fixed
- **The cockpit refresh was a busy loop wearing a timer's clothes — 54.3% of a
  core for 17.8 days.** `empirica tui` scheduled `aggregate_all` on a fixed 2.0 s
  `set_interval` while the scan itself cost 1.7–2.0 s, so it re-entered the work
  about as fast as it finished. Nothing local surfaced it: a pegged core is not
  something the running process complains about, and it took a peer reading the
  process table from outside. Three defects, and only the third is the one that
  mattered. Four call sites each re-parsed the same `project.yaml`, per instance,
  per refresh, for a file unchanged in days — 417 `yaml.safe_load` calls per scan,
  79% of the CPU — now one cache keyed on `(mtime_ns, size)`, so an edit is visible
  on the very next call and an untouched file is never parsed twice. The fires log
  was re-read per instance, where an instance with *no* events had to parse every
  line to prove it. And the timer is now one-shot, re-armed on completion and
  spaced off the **measured** duration, so the auto-refresh cannot exceed 15% of a
  core whatever the scan costs on a given box. Raising the constant would have
  fixed this machine and re-broken on the next one.
- **The cockpit's "latest 5 events" pane had rendered empty since it shipped.**
  `loop_fires.log` is written keyed by practice `ai_id` (`empirica-cortex`) and the
  lookup passed the seat (`tmux_6`) — a match that could never succeed, and an
  unsatisfiable match is indistinguishable from a quiet mesh. Measured live: 11
  instances, 0 events rendered, 43 events sitting in the log. Now keyed on the same
  practice id the loop registry is read under, twenty lines above.

### Added
- **`project-search` can say "nothing here matched".** It used to return a full
  top-k with plausible scores for *any* input — `purple giraffe tessellation
  quarterly harmonica logistics` came back with five memory results — so every
  query looked answered. A score cut cannot fix it, and that is measured on two
  independent graphs rather than argued: the weakest TRUE hit scores *below* the
  worst gibberish: margin −0.1373 here, and −0.116 when the same probe was run
  independently against a second, unrelated graph. The signal
  that does work is lexical agreement, weighted by rarity within the candidate set —
  no corpus statistics, no second index, nothing to go stale. Every result now
  carries `lexical` and `confirmed`; unconfirmed sets print a banner and set
  `matched: false` in JSON, while still showing the rows captioned as neighbours
  rather than answers. Measured 0/8 nonsense sets confirmed against 11/12 true-hit
  sets, with recall unchanged.
- **`scripts/retrieval_calibration.py`** — noise floor, verbatim-vs-paraphrase
  recall and separation in one pass, so retrieval changes stop being vibes.
  Every retrieval change should carry a before/after on both numbers rather
  than an opinion.

### Changed
- Reranking retrieval on the lexical signal was **built and then removed**, because
  measurement killed it: swept over multiplicative fusion and reciprocal-rank
  fusion at three weights and four candidate depths, plain dense scored 2/10 on
  paraphrase and every hybrid variant scored 1/10. Those paraphrases share zero
  content tokens with their targets, so a lexical method cannot rank them — it can
  only confirm that the query is about *something* present. Dense order ships
  untouched, with a test guarding against the rerank returning.

## [1.13.29] - 2026-08-23

### Fixed
- **One artifact-type registry, and a destructive verb that nearly got wider.**
  `delete-artifacts` answered *Unknown artifact type* for `lesson` — a type the
  canonical registry names on purpose. Four copies of the type map existed, not
  one; `update-artifacts`, in the same file, had already been migrated. But one
  divergence was **deliberate**: `source` was left out of the delete map because
  sources are archived, never deleted — while that same map also answered *"what
  exists?"* for edge validation, so every `sourced_from` edge read as dangling and
  a routine gardening pass destroyed a practice's only two citations. Unifying
  blindly would have made a destructive verb able to delete sources. So the tables
  are unified and the deletion **policy** is now explicit: `DELETABLE_TYPES` with a
  stated reason per exclusion, and refusals that name the alternative instead of
  reading like a typo.
- **`canonical_path` is a locator, and one that resolves on a single machine is
  not one.** It was written as `str(Path(p).resolve())` unconditionally, so 18 of
  20 populated rows named a directory on one laptop — a peer who clones the repo
  can verify the bytes via `content_hash` and has no way to *find* the file. Paths
  inside the project root are now stored repo-relative with POSIX separators; paths
  outside stay absolute and are flagged non-portable, because pretending otherwise
  is what produced the mess. Writer, both readers and the backfill land together: a
  half-migrated column is worse than an un-migrated one, since the rows that still
  work hide the rows that do not. 12 rows normalised, each gated on resolving to
  the same real file first.
- **Two release-script committers reported success for a commit git never made.**
  Both ran `git commit` with `check=False` — which swallows a no-op — and then
  announced success unconditionally. The version bump did it when the version had
  already been swept; the homebrew tap did it when the formula was unchanged, on
  the channel that has historically needed hand-reconciliation. Both now assert
  HEAD moved, and the no-op message names the cause.
- **The existence probe swallowed a table error where the cost is a deleted
  citation.** `_artifact_exists` caught every per-table failure silently, so a
  table erroring on every call was indistinguishable from "that id is not there" —
  and a False there is what makes `prune_dangling` delete an edge.

## [1.13.28] - 2026-08-22

### Added
- **Lessons federate — the type defined to cross the practice boundary finally
  does.** Measured before the fix: the shared pool held 954 points, **954
  findings and zero lessons**, while every lesson embedding carried a null
  project id. The vocabulary is explicit — a finding *describes* local state, a
  lesson *transfers* a pattern — so the pipeline was moving the local
  descriptions and leaving the transferable patterns at home. `sharing_policy`
  was authored, indexed, four-valued, and consulted by nothing: a lesson
  published `public` propagated exactly as far as one marked `private`. Lessons
  now publish on the **authored policy** rather than on impact (impact is the
  right question about an observation; sharing is a decision the practitioner
  already made), carry their origin, and withhold anything superseded — a retired
  lesson arriving at a peer has no local supersession edge to suppress it.
- **Publishing was not enough.** At 10 lessons beside 954 findings the pool is
  95:1, and pure-cosine ranking returned three findings and no lesson for
  questions a lesson answers directly — losing on frequency, not on fit. Global
  search now pulls a small number of extra lesson candidates before ranking and
  re-sorts by score: a candidate floor, not a rank thumb. An uncompetitive lesson
  still loses.
- **Ingestion, so federation is a loop rather than a broadcast.**
  `lesson-create --from-global <id>` pulls a peer's shared lesson into the local
  store, on demand — auto-ingesting everything shared would make the store an
  unfiltered peer feed. The copy is attributed permanently, lands `private`
  (re-sharing is never inherited), and **can never re-enter the pool from here**:
  republishing gives a lesson a new author on every hop, and after two hops
  nobody can say whose pattern it was. It refuses rather than approximating when
  the full record is absent — a lesson you cannot replay looks identical to one
  you can.
- **`supersedes` had a schema, a reader, and no writer.** The relation has been in
  the graph since it landed and nothing ever created one, so no lesson was ever
  retired and search served a replaced lesson identically to its replacement.
  `lesson-create --supersedes` now writes the edge (validating the target exists
  first — an edge to nothing suppresses nothing while reporting success), and
  search withholds retired lessons while reporting how many it withheld.
- **Lesson promotion.** The store defaults to `private`, so sharing is an act and
  no verb performed it: 7 of 24 lessons here were cross-practice patterns
  permanently invisible to every peer, because the only route to a different
  policy was re-authoring. `update-artifacts` now corrects a lesson's governance
  metadata. The lesson text stays immutable — a wrong lesson is superseded, not
  edited — and a demotion is applied *and warned about*, because it stops future
  propagation and cannot recall what peers already retrieved.
- **A refuted claim names what it refutes.** Refutation is the strongest signal
  the claims layer produces and the only one owing nothing to reading text, and it
  had no output surface. Of 17 refuted claims exactly one named its referent.
  POSTFLIGHT now returns where each refutation points; CHECK asks for the referent
  while the id is still in hand, and asks only where it is definitionally
  available.

### Fixed
- **The isolation fixture reverted a live transaction mid-suite.** The test
  harness snapshotted every active-transaction pointer at session start and
  restored them unconditionally at teardown — so a PREFLIGHT submitted inside the
  release gate's 12-minute run was reverted to the previous closed transaction,
  and the POSTFLIGHT adjudicated the wrong window. Two writers, one key, and the
  writer that lost was the one doing real work. Restores now skip any file
  another writer touched, and say which.
- **The prompt gates matched pasted text.** Measured over 12,181 real prompts: the
  investigation-proportionality gate fired on 20.3%, but **53% of those fires
  triggered past the first 200 characters** — and on prompts over 10k characters,
  561 of 563 did. Those are pasted logs. A hit arms a budget that *denies* tool
  calls, so the word "maybe" inside quoted material was buying a runtime denial.
  Both gates now match only the user's own framing (10k+ case: 561 fires → 20),
  and the detection breadth moved to a non-lexical pointer, because roughly one
  short prompt in seven hands over a hypothesis in words no list contains.
- **Lexical contradiction detection retired.** Run over the whole corpus — 6,704
  artifacts, 9,064,779 pairs — it fired **zero times**, and its own docstring's
  motivating example failed its own threshold on English inflection. The module is
  removed; the replacement is behavioural.
- **The entity registry's find-then-read contract was broken by its own writer.**
  115 rows named a table absent from the database they named, from
  `source_table=entity_type` in the mint — the type is not the table. Core now
  writes the registry spine and names no detail table at all: whoever writes the
  detail row repoints the entity at it.
- **An OAuth-only seat could not join the mesh, and nothing said why.** The
  credentials layer returned empty *silently* on a missing api key, so the
  listener's error branch never fired and the message that did print pointed at
  cortex and at topics while the true cause was a local credential. Its remedy
  cleared only the first of two independent gates. The layer stays fail-soft — a
  cockpit that hard-fails on an optional integration takes down more than it fixes
  — but now says why, and the refusal reports every unmet precondition at once,
  cause first.

## [1.13.27] - 2026-08-21

### Changed
- **Lexical contradiction detection retired — measured yield zero.** `finding-log`
  computed a contradiction warning from a negation-marker and antonym-pair matcher
  over artifact prose. Run over this practice's entire corpus — 6,704 artifacts
  across seven tables, every pair sharing a content word, 9,064,779 pairs — it
  fired **zero times**, exhaustively rather than sampled, with the instrument
  demonstrably live on constructed input. Its own docstring's motivating example
  does not fire either: *"the gate blocks praxic tools"* vs *"...does NOT block..."*
  is `blocks` vs `block`, English inflection with no stemmer, overlap 0.75 against
  a 0.8 threshold. The example lived in prose and the threshold lived in code, so
  nothing ever compared them. Not a tuning problem — loosening the bar gives back
  exactly the false-positive direction that caused the original autoimmune disable.
  The module stays importable and tested for one release, then goes. The
  discriminator that generalises is **formal vs natural language**, not
  keyword-matching-good-or-bad: the SQL table extractor and the CLI precedence AST
  walk are correct and shipped the same day. It is now a pattern-hunt row and a
  `/code-audit` step.

### Added
- **A refuted claim now names what it refutes.** Refutation is the strongest
  signal the claims layer produces and the only one owing nothing to reading text
  — the practitioner ran the thing and observed a contradiction — and it had no
  output surface: POSTFLIGHT incremented a counter and returned. Measured here:
  490 claims, 80 carrying a referent, and of 17 refuted claims exactly **one**
  named what it contradicted. `adjudicate()` now returns a `refutations` block
  naming the claim, its grounding, its referent and its evidence; where the claim
  was `retrieved` and the referent is an artifact, it says so — a refuted
  retrieved-claim is direct behavioural evidence that its source artifact is
  wrong, one `finding-resolve --kind retracted` away from a corrected graph.
  CHECK asks for the referent while the id is still in hand, and asks *narrowly*:
  only `retrieved`, where the value is definitionally available at declaration
  time. Reported, never rejected — the layer is advisory by design. No backfill:
  a referent reconstructed after the fact is a guess about what you were thinking.

## [1.13.26] - 2026-08-19

### Fixed
- **`decision-log --reversibility` was parsed and never read.**
  `cfg.get("reversibility", "exploratory")` returns a truthy literal on any
  pure-flag invocation, so the `or` short-circuited and `getattr(args, ...)` was
  never evaluated. The flag parsed correctly and was discarded — every CLI-flag
  decision stored `exploratory`, with no error and no warning. Reported by
  empirica-outreach with the blast radius measured on their own graph: 335 of
  343 decisions, the 8 `committal` rows having come through the stdin-JSON path
  where the key is present. `reversibility` is now also correctable via
  `update-artifacts`, because a decision caught wrong had no supported repair
  path at all. The regression test guards the *class* with an AST walk over
  every command handler — the same shape under any field name fails the same
  way, succeeding with the wrong value.
- **Shared lessons reported themselves private.** `Lesson.from_dict` read none
  of the migration-037 block that `to_dict` writes, so 18 fields reverted to
  dataclass defaults on every cold read. `sharing_policy` decides whether a
  lesson propagates past the practice that wrote it, so a lesson published at
  `org` or `public` was held correctly by **both** storage layers and reported
  `private` by every read — indistinguishable from one nobody chose to share.
  No migration and no republish: values read correctly as soon as this lands.
- **The dependent-walk wrappers swallowed failures silently**, returning an
  empty list that reads as "no dependents" — the unfalsifiable-success shape
  the walk exists to prevent, reintroduced by the error handling protecting it.

### Added
- **A claim is never served stronger than its weakest premise.** Retrieval walks
  `evidence` / `grounded_by` / `sourced_from` / `caused_by` and caps a finding at
  the minimum confidence across its premise closure, naming which premise capped
  it. Minimum, not mean — averaging is how a strong observation hides a weak
  inference. Association relations (`related`, `attached_to`) never cap: they are
  72% of a real graph, so capping on them would flag nearly everything. Read-time
  only, measured at 1.7 ms median on the PREFLIGHT path.
- **Retracting a premise surfaces what rests on it.** `finding-resolve` and
  `resolve-artifacts` list the dependents in this practice's graph. Reports and
  never marks — a dependent of a retracted premise is *unsupported*, not false,
  and only the practitioner can tell which. This graph only: a peer's artifacts
  are theirs, and a correction crossing a practice boundary is testimony they
  evaluate, never a write we perform.
- **An opposition predicate, so contradiction detection can come back.**
  `finding-log` now reports what a new finding *contradicts* rather than what it
  resembles — a polarity flip or closed-set antonym pair on an otherwise shared
  claim. Warns only; decay stays disabled, because a contradiction means one of
  two artifacts is wrong *or* their scopes differ, and no confidence arithmetic
  can tell which. Polarity carries a higher overlap bar than antonyms: parity
  over a negation list is only correct if the list is complete, and an unlisted
  negator yields a false positive — the autoimmune direction that got the
  original mechanism disabled in the first place.
- **`doctor` detects legacy-shaped `engagements` tables by PRAGMA, per box.** A
  workspace db seeded from the retired CRM carries `NOT NULL` columns no current
  code supplies, so every insert is rejected — permanently, on that box only. The
  additive self-heal cannot fix it: that ALTER-ADDs *missing* columns and this is
  the opposite, which sqlite cannot ALTER away. Detection only; the repair verb
  ships in `empirica-workspace`. Note the negative: `~/.empirica/crm/crm.db`
  existing does **not** mean a box is affected — clean boxes have it too, so
  there is no fleet shortcut and no substitute for the per-box check.

### Changed
- **Homebrew is CI-owned.** `release.yml` already pushed the tap with the sha of
  the artifact PyPI actually serves; `release.py` pushed it too, with the sha of
  the sdist built on the release machine. Same source, different bytes — so every
  release published a wrong checksum that a bot corrected minutes later, and in
  between `brew install` failed on a mismatch indistinguishable from a tampered
  download. The local push moves behind `--local-artifacts`.
- **`engagement-update` removed.** Engagement authoring belongs to
  `empirica-workspace`; core keeps the read verbs and the HTTP API.

## [1.13.25] - 2026-08-17

### Fixed
- **Registering an entity that was already registered wiped its metadata.**
  `upsert_entity`'s `ON CONFLICT DO UPDATE SET` assigned `description` and
  `metadata` unconditionally from `excluded`, so a caller that registers an id
  without supplying those fields NULLed whatever the existing row held. 1.13.23
  made `create_engagement` register into `entity_registry` atomically — which
  put the engagement path straight onto that clause. The exposure is precisely
  the repair case: re-registering a registry-only orphan to attach its detail
  row destroyed the `description` and `metadata` (severity, assignee, tags) the
  repair existed to preserve, with no error. `upsert_entity` now takes
  `preserve_existing`, selecting a `COALESCE(excluded.x, entity_registry.x)`
  conflict clause, and `create_engagement` passes it. The default is unchanged
  and still overwrites — the API metadata-refresh and cortex-sync paths rely on
  clear-by-`None` — with a test pinning both behaviours.

## [1.13.24] - 2026-08-17

### Fixed
- **Lesson search served lessons that could not be loaded.** The semantic
  branch of `search_lessons` built results straight from the Qdrant payload and
  never consulted the store — while the improves-vector and domain branches
  both resolve through `get_lesson` and skip misses, so the one branch
  practitioners query was the unreconciled one. Measured on one practice: 43 of
  60 embedded ids had no store record, 17 payloads carried an empty
  description, and those ghosts outranked real lessons. Hits are now resolved
  through the store, unloadable ones dropped, and name/description taken from
  the record rather than a payload frozen at embed time (over-fetches so
  dropped ghosts don't shorten results).
- **The default lesson read hid lessons that were not lost.**
  `get_lesson("auto")` returned `_read_cold(...)` on a hot-cache hit with no
  warm fallback — but the hot cache is populated *from* warm, so a lesson whose
  YAML was missing reported not-found while SQLite still held the complete
  record. Seven real lessons (steps intact) were unreachable and unembeddable,
  indistinguishable from deleted. Now falls back to warm.
- **Amending a lesson was real but silent.** The id is deterministic from
  `(name, version)` and `create_lesson` upserts every layer, so re-publishing
  the same name+version amends in place — and equally clobbers a lesson by
  reusing a name. `lesson-create` now reports `replaced`, and the model is
  documented at the write site (bump `version` to publish a revision
  alongside). No new verb.
- **`doctor` check-count test** updated for the engagement-drift check added in
  1.13.23, and it now asserts the new check by name as well as by count.

## [1.13.23] - 2026-08-17

### Changed
- **`engagement-create` removed from the core CLI.** Engagement authoring was
  deliberately moved to the empirica-workspace CLI (the CRM layer); core's verb
  was a bypass and is gone — `empirica-workspace engagement create` is the
  authoring surface. `engagement-list/show/walk/update` remain (the serving
  lane), as do `repo.create_engagement` and the API route as spine/serving
  primitives.
- **Engagement HTTP writes are cortex-gated, fail-closed.** POST/PATCH
  `/api/v1/engagements` (and sources-attach) require either an `emk_` service
  token or a bearer validated live against cortex (`GET /v1/users/me`, the
  documented introspection surface — 60s cache). Rejected → 401; cortex
  unreachable/unconfigured → 503. Two properties by design: revocation
  propagates within the cache window, and when cortex is down **reads keep
  working while writes 503** — that asymmetry is the enforcement, not a bug.
  The extension attaches the bearer as of v0.10.58 (shipped ahead, windowless).

### Fixed
- **Engagement dual-write is atomic and drift is doctor-visible.** An
  engagement needs a registry row (what surfaces render) and a sidecar row
  (where dates/warmth/stage live); nothing linked the writes and each entry
  point dropped a different half (one fleet box: 82 visible-but-dateless +
  12 invisible). `create_engagement` now registers in the same call, the CLI
  validated-before-mint path can no longer strand a half-written engagement,
  and `empirica doctor` gains an "Engagement registry drift" check reporting
  both orphan classes with per-direction fix hints.

## [1.13.22] - 2026-08-16

### Fixed
- **Tests no longer measure the box.** The suite isolated the SQL side but not
  Qdrant, so subprocess CLI calls embedded goals into the LIVE per-project
  collections — 38 orphan test goals reached 44% of one goals collection,
  polluting every retrieval. Embeddings are now disabled suite-wide by the
  session isolation fixture (tests that need them opt back in explicitly), and
  teardown reaps the pid-stamped test transaction files that accumulated in
  the live `~/.empirica`.
- **EPISTEMIC FOCUS is task-relevant after compaction.** The relevance
  machinery existed but was starved: `task_context` was never persisted (it
  now rides the PREFLIGHT checkpoint into `reflex_data` and the transaction
  file), and the transaction-continue/check prompts passed neither
  `task_context` nor `project_id` — every mid-transaction compaction served
  the degraded recency-ranked block. All three post-compact sites now pass
  both, preferring the PREFLIGHT task statement over the raw last user
  message. Live-verified Relevance-Ranked against a real store.
- **Sentinel: arithmetic expansion is not a command substitution** (shape-3,
  two live repros). The `$((expr))` form tripped the `$(` substitution
  extractor and operator scan, gating pure reads — a `sed -n` loop, even an
  `empirica note` whose text mentioned the form. Arithmetic is now recognized
  and skipped as a unit, with recursion so a nested `$(cmd)` inside it still
  gates; chain classification splits progressively across ALL operators (a
  `for …; do…done` loop no longer leaves an unclassifiable blob).
- **README de-staled**: Upgrade row now points at the 1.13 guide (was 1.11),
  version stamps dropped from section headers, leftover 1.12.35 What's New
  removed, command count corrected to 240+ and skill count to 16.

## [1.13.21] - 2026-08-16

### Fixed
- **Sentinel chain classifier over-gated multi-line noetic commands** (two live
  repros). A `cd <path>` on its own line before a heredoc command fell to
  single-command classification (saw only the `cd`) and gated — including the
  dedicated noetic primitive `empirica noetic-batch`. And heredoc detection was
  a naive substring test, so a *quoted* `<<` in a grep pattern suppressed
  newline-splitting for a multi-line command of pure reads. Both fixed
  (cd-normalization + quote-aware detection); `noetic-batch` is additionally in
  the always-open recovery set — investigation is the remedy every gate
  prescribes, so the tool that performs it can never be blocked by one. Three
  negative controls pin that mutating shapes still gate.
- **PREFLIGHT/CHECK injected context served completed goals as live.** The goal
  reconciler was vacuous: `embed_goal` never wrote `goal_id` into the Qdrant
  payload, so the id lookup always came up empty and stale `in_progress`
  payloads sailed through. Payload now carries the id, the reconciler gains an
  objective-text fallback for pre-fix points (no re-sync needed), subtask rows
  are type-aware (parent completion drops them; parent status never overwrites
  theirs), and `goals-complete` now mirrors completion to Qdrant
  (`update_goal_status` gains its first caller, with `complete`/`completed`
  normalization). A producer-contract test pins the payload.

### Added
- **Gardening nudge in the transaction retrospective.** Open unknowns and
  unverified assumptions under the goal(s) in play — logged in an earlier
  transaction — surface at CHECK/POSTFLIGHT (and echo into the next PREFLIGHT),
  giving the gardening reflex the same structural footing as the weave gate and
  proposal-ack notes. Three bounds keep it high-signal: goal-scoped (never a
  whole-graph scan), freshness (this transaction's artifacts are current work,
  not stale), lifecycle-typed (unknowns + unverified assumptions only).
- **PREFLIGHT unknowns suggestion is scoped + actionable.** Was a session-wide
  bare count repeating verbatim forever on long sessions; now counts unknowns
  under in-progress goals and names ids, so it self-clears as goals close.

## [1.13.20] - 2026-08-15

### Added
- **`empirica serve-service install|uninstall|status`** — opt-in supervision of the
  serve daemon as a persistent OS service (systemd-user / launchd). Until now the
  daemon was supervised only where an operator hand-built a systemd unit, so a
  fresh install or another box had no reboot-restart and no way to pick up new
  code after an update. The codified unit carries the same StartLimit circuit
  breaker as the listener (the 1849-restart-flap guard) and the `:port`
  ExecStartPre reaper; `install` backs up any existing unit to `<unit>.bak` and
  never touches a drop-in `override.conf`. launchd sets `EMPIRICA_SERVE_DRIFT_EXIT=1`
  (it has no `INVOCATION_ID`) so the supervised drift self-exit works there too.
- **Restart-on-update.** `setup-claude-code --force` now restarts the serve daemon
  where the service is installed + active, so a code update actually lands — a
  long-running editable daemon holds its start-time code (editable installs skip
  the drift self-exit by design). Safe no-op where no service is installed.

## [1.13.19] - 2026-08-15

### Fixed
- **OAuth-only seats can authenticate on `projects`, `forgejo`, and
  `practice-context` commands.** Each had its own hand-rolled resolver that read
  `cortex.api_key` straight from `credentials.yaml` and never fell through to
  `cortex_bearer`, so a seat with the api_key retired (the direction of the OAuth
  work) resolved a `None` token and could not authenticate. All three now route
  the credential fall-through through `cortex_bearer` — OAuth-first with api_key
  fallback — while the two that accept CLI flags keep their `--cortex-url` /
  `--api-key` override ahead of it.

## [1.13.18] - 2026-08-15

### Added
- **`empirica-constitution` and `epistemic-transaction` ship in the open plugin
  again.** They are core discipline (the governance decision tree and
  transaction planning), not proprietary mesh protocol — an earlier strip
  over-reached by bundling all four protocol skills. Only the two mesh skills
  (`cortex-mailbox-poll`/`-send`) remain Cortex-bundle-only; their references in
  the two restored skills are framed as boundary pointers ("where your install
  has Cortex").
- **`docs/architecture/CORTEX_OAUTH.md`** — documents the independent-families
  OAuth model (one identity, per-surface token families, `refresh_owner`
  custody, the daemon refresh loop, the browserless print-URL fallback) that had
  no hand-written home.

### Fixed
- **Migration 066 normalizes TEXT `created_timestamp` to REAL.** A few legacy
  rows stored the epoch as a *text* string in an otherwise-numeric column, and
  SQLite sorts text above every number — so those rows were returned as the
  *newest* by every `ORDER BY created_timestamp DESC`, including the queries that
  build injected session context, surfacing months-old findings as if just
  written. Idempotent and defensive: only numeric epoch text is cast; a
  non-epoch string (e.g. an ISO date) is left untouched rather than mangled.

## [1.13.17] - 2026-08-14

### Fixed
- **`setup-claude-code` no longer drops bundle-installed skills on a plugin
  sync.** The plugin install replaced the skills directory wholesale (rmtree +
  copy), so any skill installed on top of the open plugin — the ones that ship
  with the CORTEX bundle rather than the open plugin itself — was silently
  deleted on every ecosystem/plugin update. The install now snapshots any skill
  directory the open plugin does not ship, before the replace, and restores it
  after, naming each preserved skill in the output. The open plugin owns only
  the skills it ships and leaves the rest alone.

## [1.13.16] - 2026-08-14

### Fixed
- **`listener gc` no longer reaps live listeners for a quiet inbox.** The three
  prune criteria were ORed, and the stale criterion never received the liveness
  signal — so a live, installed, running listener whose inbox had merely been
  quiet for longer than `--age-days` was pruned, and the no-service liveness
  guard couldn't rescue it. Liveness (an installed service **or** a fresh health
  marker) now gates the stale criterion directly: a live listener is never
  "stale" for a quiet inbox. (Reported by a fleet seat that measured 6 of 7
  prune candidates still running.)
- **The release install-closure check stops false-failing on a stale pip
  cache.** `--verify`'s clean-venv `pip install -U` shares `~/.cache/pip`, so
  right after publishing it could resolve the *prior* version from cache and
  report RED on a correctly-published release. It now runs with
  `--no-cache-dir`, reading what a first-time user actually gets.

## [1.13.15] - 2026-08-13

### Added
- **The statusline can show the active model as an optional tag** (`🧠 <name>`,
  read from the model Claude Code reports on every render). Hide it with
  `EMPIRICA_STATUS_MODEL=0` (or `false`/`off`). Answers "which model is this
  seat actually running?" at a glance in multi-model sessions — fast-mode
  toggles, per-seat pins, `/model` switches. (#411)

### Changed
- **Core `entity-create` mints the `entity_registry` spine only — it no longer
  authors CRM detail.** Writing the `organizations` detail table is
  empirica-workspace's lane (its org create/update owns that row); the daemon's
  read path that *surfaces* org detail is unchanged. Aligns `entity-create` with
  the ratified core/workspace boundary — core surfaces the registry, workspace
  authors the detail.

### Fixed
- **`auth login` prints the authorize URL so browserless boxes never hang
  blind.** It opened a browser and blocked on the callback without ever
  surfacing the URL, so a box that can't open one (WSL2 with Windows-interop
  off, headless server, container) hung silently until timeout with nothing on
  screen to act on. The URL now prints to stderr (keeping `--output json`
  parseable) before the browser attempt, and the opener is best-effort —
  `webbrowser.open` returns True for a `BROWSER='echo'` shim and
  `webbrowser.get()` raises on a truly browserless box, so gating on its result
  would still hang.
- **`preflight-submit` rejects unknown top-level keys** instead of silently
  dropping them. A payload keyed `task_description` left `task_context` at its
  empty default — and `task_context` is the sole driver of pattern retrieval —
  so a plausible typo cost the caller every lesson, dead-end and prior finding
  for that transaction, surfacing only as `patterns: null`. Documented keys
  (`current_phase`, `notes`) are accepted; typos are rejected by name. Mirrors
  the POSTFLIGHT guard. (#410)

## [1.13.14] - 2026-08-12

### Changed
- **The `empirica auth` surface now states that Cortex is proprietary.** The
  CLI help, command docstrings, and the OAuth module note that Cortex
  (getempirica.com) is Empirica's proprietary serving layer — not part of this
  open-source core — and that connecting requires a Cortex account, which is
  what these OAuth verbs authenticate. Empirica core is fully functional
  without Cortex. (The end-user docs already carried this; the auth CLI surface
  did not.)

## [1.13.13] - 2026-08-12

### Fixed
- **`auth login` no longer inherits a foreign family's client_id.** It reused
  the stored `client_id` unconditionally, so run over a family belonging to a
  different client (e.g. the extension's), it would mint the CLI's tokens under
  the other party's client — two clients presenting one rotating family, which
  cortex reuse-detection revokes — and because the incoming id then always
  equalled the stored one, the one-family replace-guard could never fire. Login
  now reuses the stored client only when the family is the CLI's own
  (`refresh_owner` in `cli`/`daemon`); over a foreign or unknown-owner block it
  registers its own client and the guard replaces theirs. Completes the
  independent-families OAuth model.

## [1.13.12] - 2026-08-12

Completes the independent-families OAuth model (the ratified architecture):
`empirica auth login` now assigns refresh custody automatically.

### Added
- **`auth login` assigns refresh custody by daemon presence.** On a box running
  `empirica serve`, the CLI's own OAuth family is written `refresh_owner=daemon`
  so the serve tick is the sole refresher (the token stays warm without the
  browser — api_key retirement) and the listener + CLI read it without a
  second-refresher collision. On a headless box it stays `cli` (no competing
  refresher). Detected via the serve health endpoint; best-effort, defaults to
  `cli` on any probe failure. This is the last piece of the independent-families
  model: each surface (CLI, extension) holds its own family under one user
  identity — no shared token, no CORS change, no bridge.

## [1.13.11] - 2026-08-12

Credential-path hardening from the extension's live OAuth-bridge bring-up, plus
a release-verification guard. Every fix here was found by running the bridge
against a real daemon, not by reasoning about it.

### Fixed
- **Daemon serves fresh credentials without a restart.** `CredentialsLoader` is
  a singleton the long-running serve daemon holds for its life; it only reloaded
  the file on restart, so a token written by `empirica auth login` or the
  extension bridge while the daemon ran was invisible — the daemon served a
  stale block and a bridge guard reading it would overwrite a fresh family. The
  loader now tracks the source file's mtime and reloads on change.
- **OAuth `expires_at` is normalized to seconds.** The extension bridges the
  expiry as JavaScript milliseconds; compared against `time.time()` seconds it
  reads as the year ~58,600, so the token looks permanently valid — the CLI
  never refreshes and presents a server-dead credential after cortex's ~24h TTL
  while its own check reports healthy. Normalized (ms→s) on every producer path
  — write, read, and the `_expires_at` passthrough — so a token already stored
  in milliseconds self-heals on the next read with no re-login.
- **The credentials route echoes `oauth_client_id`.** The GET response returned
  `oauth_set` + `oauth_refresh_owner` but not the family's client_id, so a
  client's family comparison read null. Now echoed on GET and POST (the DCR
  client identifier, never the live token).
- **`release.py --verify` checks the install closure.** empirica-mcp pins
  `empirica==<v>` exactly, so while a sibling lags on PyPI, `pip install -U`
  resolves the old mcp and its pin downgrades empirica — a release that
  self-reverts while every per-package channel check reads green. Verify now
  resolves `pip install -U empirica empirica-mcp` in a throwaway venv and
  asserts both land on the target.

## [1.13.10] - 2026-08-12

The daemon-brokered OAuth capability, its safety guards, and two silent-drop
fixes. The OAuth bridge is safe to enable only against a daemon carrying this
version's capability signal — which is what this release provides.

### Added
- **Daemon-brokered OAuth — linked identity (David-directed).** One cortex
  identity, the OAuth token set bridged through `credentials.yaml` (not the
  api_key), api_key retired. A `refresh_owner` field (`daemon` | `cli` |
  `extension`) makes exactly one process the refresher, because cortex rotates
  on every use and reuse-detection revokes the whole family. The serve daemon
  gains a sole-refresher tick and a credentials-route capability signal
  (`oauth_bridge_supported`) plus a persisted-owner echo, so a client verifies
  its write survived instead of trusting `ok:true` — a released 1.13.9 daemon
  silently dropped the field, which would have written an ownerless family two
  processes then refresh into revocation. The CLI-own-client `auth login` flow
  stays as the headless fallback; the CLI refreshes only families it owns.

### Fixed
- **`save_cortex_oauth` never merges tokens across client_ids.** One oauth
  block is one token family; a write whose `client_id` differs from the stored
  one now replaces the block wholesale instead of leaving the old client_id
  paired with new tokens (a mismatch cortex rejects on refresh). A write that
  omits `client_id` stays a same-family field update.
- **POSTFLIGHT claim verdicts by claim TEXT (GH #409).** Adjudication keyed on
  `id`/`index` only, so the natural `{claim: "<text>", verdict: "..."}` — the
  symmetric mirror of declaring a claim at CHECK — fell through and every such
  verdict recorded `untested`, reporting "acted on, never checked" about claims
  that WERE adjudicated. Claim text is now a valid matcher (whitespace/case
  folded; ambiguous text stays unmatched). `postflight-submit` also now rejects
  unknown top-level keys (a payload keyed `claims_adjudication` was accepted and
  dropped, same class as #402).
- **Weave-gate counting verified for batched artifacts (GH #408).** A
  regression test pins that two nodes plus an edge created in one
  `log-artifacts` call count as two connected artifacts, and that an edge to a
  prior-transaction node still connects this one.

## [1.13.9] - 2026-08-12

Patch release: `empirica auth login` (CLI-owned cortex OAuth), the goals
project-scoping fix (two layers), the SER strip-phase boundary cleanup, and
packaging/CI hardening carried over from 1.13.8's recovery.

### Added
- **Prevention pipeline emits at PREFLIGHT.** The recurrence oracle has run
  at every POSTFLIGHT since P1-v1, over an emitter nothing called — so the
  pipeline had never produced a row. Anti-patterns surfaced into a
  transaction's context (dead-ends, prior mistakes, lessons) now become
  `prevention_event` rows the oracle advances to `prevented`/`failed`.
  Fail-open (measurement never breaks PREFLIGHT), deduped per session. An
  opt-in `EMPIRICA_PREVENTION_SHADOW` control-arm mode records
  would-have-surfaced rows while withholding the warnings, for the
  prevention-value base-rate experiment.
- **`empirica auth {login,status,logout}` — CLI-owned cortex OAuth.** The
  authorization_code + PKCE flow with the CLI's own registered client: login
  opens the browser, catches the loopback redirect, stores the token set
  under `cortex.oauth`, and verifies it with a real authenticated call
  ("stored" is not "works"). The CLI is the sole refresher of its own token
  family; rotation is persisted before the refresh returns. Mesh transports
  (mailbox, listener, heartbeats) now resolve OAuth-first with api_key
  fallback — the api_key stays valid throughout; retirement is a separate
  per-seat act gated on a per-surface survival matrix (see the public lesson
  `destructive-ops-need-per-surface-survival-signoff`). `auth status` gives
  each seat an honest retirement-ready verdict.

### Fixed
- **API-path goals were born with `project_id` NULL** and never surfaced in
  any project-scoped view again (reported by a mesh peer: 5 goals invisible,
  one in_progress since March). Two layers: `GoalDataRepository.create_goal`
  inserted without the column, and — the root — `create_session` accepted
  `project_id` and silently dropped it for the local sessions row, so the
  resolver alone would have been inert. Both fixed; NULL stays honest for
  genuinely unbound sessions. The fix is birth-time only: existing NULL goals
  whose session was later linked can be recovered with
  `UPDATE goals SET project_id = (SELECT project_id FROM sessions WHERE
  session_id = goals.session_id) WHERE project_id IS NULL`.
- **`lesson-create` crashed with `AttributeError` on plain-string `steps`
  entries** instead of the clean per-field validation message the other
  hardened fields give. Same contract now: step index + wrong shape named.
- **Docker release job never downloaded the dist artifact it COPYs** — the
  1.13.8 Docker publish was the job's first-ever real execution and failed on
  it; the workflow now stages `dist/` before building.

### Changed
- **SER strip-phase (boundary cleanup):** the four deep protocol skills
  (`cortex-mailbox-poll`, `cortex-mailbox-send`, `empirica-constitution`,
  `epistemic-transaction`) left the open plugin — they are distributed with
  the Cortex bundle. The skills index documents where each went (18 → 14).
  Loop installs are decoupled: the cron template ships packaged inside
  `empirica.core.cockpit.loop_templates`, so canonical loop installs no
  longer depend on skill files. Hook-emitted pointers to the relocated
  skills now fail legibly — an absent skill is named aloud instead of
  silently no-opping. The CLI reference and eight mesh/setup docs were
  scrubbed to concept-not-protocol (real tenant rosters in examples replaced
  with neutral `alice`/`bob` forms).

## [1.13.8] - 2026-08-10

Patch release: five community-reported silent-failure fixes, the loop-pause
guard, resolver convergence, and macOS launchd support.

### Fixed

- **resolve-artifacts rejected unknown top-level keys** (#402): a payload keyed
  `unknowns` instead of `resolutions` returned `ok:true, resolved:0` — a success
  receipt for a no-op. Unknown keys now fail naming the offender and the
  accepted set, and validation runs before the db connection.
- **setup no longer silently destroys plugin customization** (#403): files
  differing from what setup writes are backed up under `<plugin_dir>.bak/` and
  each one is named in the output. The sync stays unconditional — stale vendored
  hooks are the worse hazard — but the destruction is now recoverable and loud.
- **doctor detects core/MCP version skew** (#404): `pipx upgrade empirica`
  leaves the injected `empirica-mcp` behind silently. New check WARNs naming
  both versions and the recovery (`pipx inject empirica empirica-mcp --force`).
- **mistakes are no longer double-embedded** (#405): the live log path and bulk
  re-embed disagreed on the Qdrant point id and text, so every rebuild added a
  second copy of every live-logged mistake. Both paths now share one identity;
  historical prefixed points remain readable.
- **PREFLIGHT retrieval reports its scope** (#406): the pattern block now
  carries `retrieved_from.project_id`, so a wrong-corpus retrieval is
  distinguishable from a correct one instead of both looking like a full block.
- **`empirica loop pause` is enforced by code for the first time**: the pause
  flag was read by six display surfaces and zero gates. A paused loop now skips
  in `loop tick` beside the proven not-registered guard (~80k production
  invocations), with an audible fail-open on read errors.
- **Project identity and db-path resolution share one ground truth**: the
  stale-mapping guard healed identity while the sessions.db path stayed pinned
  to the stale project (goals-list returning 0 against a populated project).
  Both now key on cwd-is-a-registered-project-root.
- **Listener LOST warning no longer fires on healthy traffic**: it keyed on a
  vocabulary the emitter does not use (1152 false alarms on one box) and now
  keys on recoverability (`proposal_id` present).
- **lesson-create rejects what it cannot store**: unknown fields, out-of-vocab
  enums and unrecognised step phases fail loudly instead of returning `ok:true`
  for silently-discarded content; `sharing_policy` and `abstraction_level` are
  now actually persisted, and serving projections carry them.
- **doctor reads the MCP config Claude Code actually loads** (`~/.claude.json`),
  tests that entries can launch, and flags same-server divergence across
  configs; `setup` writes the live config (merge, never replace).

### Added

- **macOS launchd support**: `launchd` is a valid `scheduler_kind` (it was
  unsettable — the registry raised on it), each scheduler backend declares its
  own kind, and TUI dispatch routes OS-scheduled loops by a shared predicate
  instead of a `systemd` prefix test. macOS acceptance testing tracked with a
  macOS practitioner.
- **POSTFLIGHT surfaces ack debt**: completed proposal-derived goals appear as
  "ack owed" for 7 days (the reminder previously went silent exactly when the
  ack came due), and SER required-tier ack debt is checked best-effort against
  cortex with every skip legible.
- **API reference signature guard**: documented parameter lists are compared
  against the AST (20 of 62 were wrong under a green name-existence check);
  ships with an empty shrink-only inventory.
- **Homebrew tap actually installable**: formula moved to `Formula/` (root
  files are invisible to brew), CI job restored against a scoped PAT, and
  `--verify` now checks the formula version at the path brew resolves.

## [1.13.7] - 2026-08-05

Reporting discipline reaches the fleet, and three surfaces stop being trusted as
proxies for content.

### Changed

- **`§REPORTING` in the system prompt: report D, not A → B → C → D.** If the work
  went A→D, the user gets **D** — A–C is one sentence at most, because everything
  cut is already in the artifacts. The reply points at a graph that holds the
  detail rather than retelling it, and *if a paragraph would make a good artifact,
  it IS one: log it and cut it.* Every reply now ends with **what is still to do,
  as a list** — the one thing a human cannot reconstruct from the graph, and the
  thing that sets direction. In a multi-practice environment their attention is
  the scarce resource, far scarcer than the practitioner's.
- **`--publish` is tag-and-push; CI owns every channel.** `release.yml` already
  defined build, both PyPI packages, Docker, Homebrew and the GitHub release, so
  the local path was redundant — and running both made every release race on the
  GitHub release (`a release with the same tag name already exists`, recovered
  with `--clobber`, three times in one day). `CI_CD.md` set the bar at "verified
  for a release or two"; 1.13.4, 1.13.5 and 1.13.6 all published cleanly through
  CI. `--local-artifacts` restores the old path for when CI is down — an escape
  hatch, not an alternative, since running both is what caused the race. A test
  asserts `release.yml` still defines every channel job, so removing one fails
  there rather than at the next release.
- **`setup` reports the prompt's CONTENT, not just its version.** It now prints a
  sha256 digest, word count and source path beside the version, so two seats can
  compare what was installed instead of comparing claims about it. A version
  string is provenance, never evidence of content — a distinction that cost three
  separate diagnoses in one day (PyPI's `.info.version` *and* `.releases` both
  lagging behind the simple index; an interpreter path read as a code version; a
  prompt header read as proof of the prompt's text).

### Added

- **`doctor`: Presence coverage.** Since the heartbeat emitter became
  practice-scoped, a practice with live sessions and no running listener goes dark
  on the mesh — previously any listener carried it. Zero-impact today (23 records,
  22 stale, the one live record has its listener) but that is circumstance, not
  construction. Also catches label drift, where a record written as `workspace`
  while its listener runs as `empirica-workspace` is orphaned just as effectively.
- **`emitter_id` on the practitioner heartbeat** (`<ai_id>:<pid>`). The payload
  carried `machine` and `session_id` and nothing identifying the SENDER, so N
  listeners posting one session every 60s was indistinguishable, receiver-side,
  from one emitter posting every 60/N — an ambiguity that produced a reported
  interval defect which did not exist. Additive and optional; an unknown field is
  ignored by the handler.

## [1.13.6] - 2026-08-05

Authoring stops being a release step, and every listener stops speaking for the
whole machine.

### Changed

- **`release.py` splits authoring from verification.** `--prepare` used to write
  the release-facing docs — version sweep, README's What's New, CLI reference —
  *after* checking out `main`. That one choice produced three defects: `main`
  accumulated files `develop` had never seen, so every release merge conflicted
  on exactly `README.md` and `CLI_COMMANDS_UNIFIED.md`; the bump had to be
  committed before the sync could run, leaving a window where `pyproject` led the
  README, which is how 1.13.4 shipped advertising *"What's New in 1.13.3"*; and
  the sync could `warning()`-and-return while the release continued regardless.
  Now `--docs` authors them **on develop**, commits nothing (the diff is for
  review), and refuses to run on `main`; `--prepare` and `--publish` *verify* and
  abort with the command that fixes each miss. Authoring is reasoning-adjacent
  work and belongs where the author and the review are; the release path does
  deterministic work and gates on the authoring being done. A gate cannot ship
  the wrong thing quietly — an action can, and did.
- **The CLI-reference currency check compares content, not mtime.** "Someone ran
  the generator" and "the output matches the CLI" are different questions, and
  only the second matters. It strips the generator's `**Generated:**` stamp
  first: comparing raw text made the check answer *what time is it*, and a gate
  that always trips is worth what one that never trips is worth — both stop being
  read.

- **`/cortex-mailbox-send` gains a pre-send verification steer.** Measured in one
  40-minute thread across three practices: ~10 messages, four numbers withdrawn,
  and every one had an authoritative check a single command away that nobody ran
  first. The mesh **inverts** the cost of being wrong — locally a wrong belief
  costs a re-run, on the wire it costs every recipient's context, forces a
  correction round-trip, and leaves a false artifact to retract — and because a
  fast correction *feels* like the system working, the pull is to send and let
  peers catch it. Three rules before the send (one authoritative check per number
  or mechanism claim; estimates never go in tables; don't log the artifact until
  the claim is grounded) plus a reply-worthiness gate. It lives in the send skill
  because that is the only surface loaded at the moment it can intercept.

### Fixed

- **Every listener forwarded every practitioner on the box.** The presence store
  is machine-global, and `list_presence` has taken a `practice_ai_id` scope since
  it was written — the emitter never passed it. So each listener read the whole
  store and posted every practitioner on the machine: emission rate was
  `listeners × sessions` rather than `sessions`, and every post but one was a
  duplicate upsert of a row another listener had just written. Measured across
  three practices: **12,906 heartbeats/hour from one box against a designed
  ~1,680**. The 60-second interval was always honoured — honoured L times per
  session. It reads as an interval defect from the receiving side because the
  payload carries `machine` and `session_id` but **no sender identity**, so nine
  listeners posting one session every 60s is indistinguishable from one emitter
  posting every 6.7s: `60 / 7.3 = 8.2s`, against 8.3s measured. The fix is one
  argument. `ai_id=None` still reads the whole box, so machine-level aggregation
  stays reachable as an explicit opt-in rather than the accidental default.

## [1.13.5] - 2026-08-05

One defect class, found in three modules, plus the gate that stops a release
shipping with no notes.

### Fixed

- **The sources read path returned a fraction of a practice's sources, and in the
  worst case zero.** A practice's `project_id` drifts over its life, so its own
  sources end up under several ids — `WHERE project_id = ?` hides the rest. The
  daemon was fixed in 1.13.0 (`13dafd2f7`) and its CLI twin was not, so
  `sources-map`, `source-list` and `sources-check` kept under-reading for eleven
  days. Measured here: 29 shown against 39 unarchived. Measured on
  mesh-support: **0 shown against 17**, which is why it was filed as "the
  catalogue is empty" — re-cataloguing would have added duplicate rows to a full
  table and still read zero. The two magnitudes fail differently: a partial
  under-read is a plausible number nobody counts, a total one actively
  misdirects. Reads are now practice-scoped (the db path IS the practice
  boundary), each row reports its stored `project_id` so drift stays visible to
  gardening, and an explicit `--project-id` keeps the strict single-id read for
  deliberate cross-project queries.
- **`sources-reconcile` was the third site, and its writes were the dangerous
  half.** It carries its own SQL and never called the shared lister, so a bare
  `--register-shared` reported `candidates: 0, registered: 0` — "nothing to do"
  where the truth was "looked in the wrong place". Two independent read/write
  pairs, not one: the backfill's write never filtered and was safe to widen
  alone, while `_load_local_sources` feeds writes that did. The sharpest case is
  data integrity rather than visibility — the PK-swap's finding-reference cascade
  filtered `project_findings` by `project_id`, so a swap would rename the source
  and leave every citation under a drifted id pointing at the old uuid: dangling
  refs created by the repair itself. The backfill also now reports `rehomed` rows,
  because registering a drifted source under the active id converges the drift
  rather than propagating it onto cortex's shared surface — but doing that
  silently would be the same defect class again.
- **A subtask could be done and not counted.** `subtasks.status` held two words
  for one state while the goal-progress rollup counts only one
  (`SUM(CASE WHEN s.status = 'completed'`), so 67 rows storing the singular
  `complete` read as unfinished against 1162 `completed`. Migration 064
  normalizes them. It is dead legacy rather than a live vocabulary split —
  `TaskStatus.COMPLETED` is `'completed'`, no writer has emitted the singular
  since 2026-02-03 — which is what makes a one-time normalization the right
  instrument instead of a permanent reader contract. Reader tolerance stays where
  it exists: fleet DBs migrate on their own next run, so for an interval some are
  normalized and some are not.

### Added

- **A release cannot ship without release notes.** `release.py` derived two
  surfaces from `CHANGELOG.md` and could silently skip both: nothing checked that
  an entry for the released version existed (**22 tagged releases have none**),
  and the README "What's New" sync had four `warning()`-and-return paths that
  never raised. 1.13.4 published with the badge, docker tags and version line all
  reading 1.13.4 and the section that says *what changed* still reading 1.13.3.
  `verify_changelog_entry()` now asserts the TOP changelog heading IS the version
  being released — one assertion that closes existence, staleness, and the sync
  reading the wrong section — and runs before anything mutates the tree, in both
  `--prepare` and `--publish`. Every skip in the sync is fatal, and it verifies
  the heading actually landed rather than trusting its regex matched. Two tests
  assert the invariant over this repo's own files, so CI catches the next one.
- **`GET` + `POST /api/v1/engagements/{id}/sources`** — attach a source to an
  engagement and read them back. Idempotent **per source, not per relationship**:
  `entity_artifacts` is unique on `(artifact_type, artifact_id, entity_type,
  entity_id)`, so the relationship is an attribute of the one edge rather than
  part of its identity. A re-POST under a different relationship returns `409`
  naming the one already stored, instead of quietly doing nothing.
- **`docs/reference/api/SERVE_API.md`** states the practice-scoped rule once,
  with the measured evidence, and documents both new routes.

### Fixed (packaging)

- **The 1.12.23 changelog entry**, absent since the release itself. One of the 22
  the new gate exists to prevent.

## [1.13.4] - 2026-08-04

The Claude-5 prompt pass, and three defects it found on the way — plus a
credential wipe caught during the OAuth migration.

### Fixed — credentials

- **An empty `api_key` overwrote a live one.** `save_cortex_config` merged on
  `is not None`, so a client saving settings with a blank key field wrote the
  empty string over the stored credential. Severity is not "the CLI breaks":
  `authenticate_bearer` accepting JWT **or** api_key by shape is what makes the
  OAuth cutover staged rather than big-bang, and every revoke-after-verification
  gate assumes the key still works while the token is being proven. This let a
  client silently delete half of that, on a seat that looks migrated because the
  token works. **Empty is now absent** — clearing a credential is an explicit act,
  not something a blank form field does by omission.

### Fixed — retrieval

- **`active_subtasks` was structurally dead for three months.** The circle-1 query
  selected `name` / `importance` and filtered on `is_completed`; the table has
  `description` / `epistemic_importance` / `status`. It raised `OperationalError`
  on every call since 2026-05-07 and a bare `except: pass` swallowed it, so every
  bootstrap reported zero while **2096 subtasks accumulated**. It presented as "the
  feature is underused" — and that appearance *was* the defect: tasks never
  surfaced in retrieval, so nothing rewarded logging them. Also handles both
  `complete` and `completed` spellings, since matching one silently leaks the other.

### Added

- **OAuth token storage + silent refresh** for daemon-brokered seats
  (`cortex.oauth` in `credentials.yaml`, `cortex_access_token(refresh=...)`).
  A failed refresh returns `None` rather than a stale token; rotated refresh tokens
  are persisted; renewal happens 120s before expiry.
- **`§EFFORT AND DELEGATION`** in the system prompt — ceremony scaling by task
  size, and delegation guidance (verify subagent self-reports, `fork` vs enrich,
  Sentinel interaction). The always-loaded layer previously had one mention of
  subagents, and it was a definition.
- **`§REPORTING`** — the reasoning chain stays internal, artifacts carry the
  epistemic content, the user gets work done plus what is next. Concise is
  explicitly not thin.

### Changed — prompts and skills (Claude-5 pass)

Whole-file rewrites rather than incremental edits, because an edit preserves the
original's structure while removing its words.

- `epistemic-transaction` 5790 → 2206 words. The largest cut was not prose: "Plan
  Transactions Mode" restated the "Reference Guide" step for step. Every wire
  format preserved and verified by parsing.
- `empirica-constitution` 2858 → 2505, and **richer** where it is the single home —
  gains the retraction gap (`stale` / `superseded` / `retracted` / `mistyped`),
  measured here as 1268 findings resolved with 1267 meaning *stale* and 1 meaning
  *wrong*.
- `epistemic-persistence-protocol` 1718 → 942. Removed scripted reply templates
  that mandated transcribing internal confidence numbers into user-facing text.
- `dispatch-agent` 1012 → 742, then corrected to pass the **whole knowledge graph**
  rather than four hand-picked types. Removed a phantom Agent parameter and a false
  premise (`fork` inherits context, so enrichment is redundant there).
- `CONTEXT IS ABUNDANT` → `§COMPACTION`, 243 → 144 words. The original argued
  rather than instructed and never named the moment it should fire.
- **Three skills stopped prescribing canned vector values.** They opened with a
  PREFLIGHT to run carrying literal numbers — teaching practitioners to submit an
  assessment nobody made. A pasted vector set is not a low reading, it is a
  fabricated one.
- Goal sizing single-homed to `/epistemic-transaction` (it had three homes with
  three different wordings, which gave different answers for the same work).
- `eat-the-broccoli` synced to upstream v2.4.1.
- Load-triggers now route to the surface that answers them; cortex-only content no
  longer renders into cortex-less installs.

### Changed — CLI

- **`empirica doctor` 312 → 170 lines.** Non-passing checks are hoisted into an
  `attention` block (absent when everything passes, so its presence is the signal),
  and `data` is dropped from passing checks. `ok` / `summary` / `checks` / `cwd`
  keep their shape.

### Security

- `aiohttp>=3.14.3` — CVE-2026-59881, CVE-2026-69243, CVE-2026-69244. Transitive
  via `anthropic` / `google-auth` / `google-api-core` under extras markers, so
  `pip show` reports an empty `Required-by` and it reads as unowned. It is owned.

## [1.13.3] - 2026-08-04

Artifacts that nothing could retrieve, a measurement that accused the practitioner
falsely, and an identifier check whose safety was inverted. Plus the first slices
of the Claude-5 prompt pass.

### Fixed — retrieval reachability

- **`log-artifacts` never attached artifacts to a goal.** `_resolve_graph_context`
  derived session, project and transaction from context but read `goal_id` from
  the caller's payload only — so every artifact logged through the batch verb
  landed with `goal_id` NULL, and circle-1 retrieval filters
  `goal_id IN (<active goals>)`. Measured on this store: **149 findings over 7
  days, 0 attached.** The batch verb is the one the system prompt tells
  practitioners to *prefer*, so the recommended path was the broken one and every
  spot-check landed on the working single-verb path. It compounds with
  `last_retrieved_at` (1.13.2): an artifact no path can reach accrues
  `retrieval_count 0`, indistinguishable from "surfaced and ignored" — pruning on
  that signal would have deleted artifacts that were never offered.

### Fixed — a measurement that was wrong about the practitioner

- **A verdict that could not be applied said nothing, and was then reported as a
  discipline gap.** POSTFLIGHT claim adjudication dropped malformed entries with a
  bare `continue`; the claims they targeted fell through to the bulk sweep and were
  reported as *"declared at CHECK, never adjudicated — acted on, never checked"* —
  about claims the practitioner HAD adjudicated, with evidence, in the payload.
  A false "you didn't verify" is worse than no signal: it is precisely the signal
  the mechanism exists to produce. Now returns `adjudication: {applied, unmatched,
  entries, hint}` plus a warning tying the drops to the untested count.
- **Two further silent drops in the same path.** The `dropped_adjudications`
  warning built for "verdicts with no claims" was unreachable, discarded by an
  early return on `declared == 0`; and `_query_claims` swallowed every exception
  into `return []`, so a missing migration would disable claims entirely and report
  a clean zero forever.
- **The MCP tool description documented a key the implementation ignores.**
  `claims: [{index|id, verdict, note}]` while `adjudicate()` read `evidence` —
  the published contract was a partial cause of the bug above. Description
  corrected, and `note` accepted as an alias.

### Fixed — session identifiers

- **The safety was inverted: typing LESS of an id was the safe move.** An 8-char
  partial id was resolved by a real DB query that raises on a miss, while a
  full-looking id was returned unchecked (`if "-" in x: return x`). A hand-typed
  UUID missing one character was accepted, written to the transaction pointer file
  *before* any DB touch, and every later POSTFLIGHT in that session resolved from
  the poisoned pointer. Now raises for ids that are malformed or one edit from a
  stored row; a well-formed id absent from this project's DB still passes with a
  warning, preserving cross-project resolution.
- **The error hid the failure it reported.** `session {session_id[:8]} not found`
  printed the *real* session's prefix when the typo sat in the last segment, so
  readers verified that prefix, found it intact, and concluded the resolver was
  broken. An error that identifies a record by a prefix cannot report a mismatch
  outside it. Now prints the id in full with lengths, names any row one edit away,
  and points at the pointer file.
- PREFLIGHT now warns (never blocks) when the session row is missing.

### Changed — prompts and skills (Claude-5 pass, first slices)

- **`epistemic-persistence-protocol` rewritten** (1718 → 942 words). The Step-4
  scripted reply templates mandated transcribing internal confidence numbers into
  user-facing text — the phrasing class flagged for reasoning-echo on
  Claude-5-generation models. Their *purpose* (no silent position shifts) is kept
  as a requirement rather than a script. All contracts preserved: the five
  categories and four actions are closed enums on `epp-activate`.
- **`dispatch-agent` rewritten** (1012 → 671 words). Removed a phantom Agent
  parameter (`run_in_background`), documented two real ones (`isolation`, `model`),
  corrected a false premise (`fork` inherits full context, so enrichment is
  redundant there), and replaced numeric thresholds with the actual selection
  criterion.
- **Load-triggers now route to the surface that answers them.** Four of ten
  triggers advertised for `/empirica-constitution` had zero coverage there — and
  all four live in the system prompt itself. A pointer that routes *away* from
  guidance already in context is worse than a dangling one: the page does not
  answer, and the reasonable conclusion is that the system does not cover it.
  The constitution's intro reciprocally routed those topics *back*, forming a loop
  past `§III-b`, which answers them and was missing from its own contents list.
- **New `§REPORTING`** in the system prompt: the reasoning chain stays internal,
  artifacts carry the epistemic content where it compounds, `note` is the
  scratchpad, and the user gets work done plus what is next. Concise is explicitly
  not thin — brevity cuts the reasoning trace, never bad news or unfinished work.
- **`CONTEXT IS ABUNDANT` → `COMPACTION`** (243 → 144 words, plus resolution).
  The original argued rather than instructed, offered only prohibitions, and never
  named the moment it was meant to fire. Now names the trigger (the urge to
  compress) and the action (log it now), and states that resolving — closing goals,
  answering unknowns, retracting what turned out false — is half the discipline:
  the graph is what survives compaction and what is retrieved back, so an
  unresolved entry returns as though current and mis-steers the next decision.

### Security

- **`cryptography>=50.0.0`.** The previous `<50` cap *excluded* the only fix for
  CVE-2026-69247, and 48.x additionally carried CVE-2026-69248 and CVE-2026-69249 —
  every version the cap permitted was vulnerable to something.

### Added

- `--cite` works on every artifact type, not just findings.
- An `invalidates` edge now deprecates its target instead of being recorded and
  ignored.

## [1.13.2] - 2026-08-03

Retrieval correctness. The context injected into every session was ranked
without ever asking what the work was about — and three separate defects made
stale artifacts outrank fresh ones. Plus documentation that stops overstating
what ships.

### Fixed — injected context

- **The focus block computed no relevance at all.** `format_epistemic_focus`
  took no task context and ranked global top-N by
  `impact × type_confidence × recency`, so two sessions doing unrelated work
  received identical artifacts. **Relevance is now first-class**: a task-driven
  semantic query runs and its scores feed the weight, so a dead-end from months
  ago about *this* task outranks a fresh irrelevant finding. Additive blend —
  a multiplicative term would zero out exactly the artifact that matters most.
  Degradation is announced in the header rather than silently ranking on
  recency while reading as task-matched.
- **An undateable artifact ranked as if created this second, forever.** The
  timestamp lookup defaulted to *now* when the field was absent, so recency was
  inert for any fetch that omitted the column — and `project-bootstrap` returns
  goals with no date field at all.
- **13 legacy rows stored timestamps as TEXT.** SQLite sorts text above every
  number, so December-2025 rows were returned as the *most recent* by every
  `ORDER BY created_timestamp DESC` — including the breadcrumbs queries that
  build session context. Normalised.
- `memory.search` did not project `artifact_id`, so semantic results could not
  be joined back to the rows they described.
- `goals-list --output json` never returned `description`. Every consumer saw
  title-only goals and could not tell a goal carrying a 2,400-character spec
  from one carrying none.

### Fixed

- **PreCompact could delete your working tree** and report success — it stashed,
  popped only on the happy path, and printed `(stash: saved+restored)` keyed on
  the stash being *created*. If you have ever seen work vanish after a
  compaction, check `git stash list`.
- `mailbox poll --outbox` hid every collab: the default filter excluded
  `accepted`, which is a collab's terminal state (182 emissions, 21 visible).
- The publish doorbell was undeliverable by **two independent mechanisms** —
  excluded from the push relay *and* its status excluded from the catch-up
  filter. Fixing either alone left the other fatal.
- An unknown `--status` returned an empty mailbox instead of an error,
  indistinguishable from having no mail.
- The Sentinel gated three read-only shell shapes: `sed 's/x/y/'`,
  `for VAR in ...`, and every `git` read verb carrying a global option
  (`git -C <path> status`). Mutating modes still gate, including `sed -i.bak`
  and `-ni`, which exact-token matching would have missed.
- Test fixtures leaked ~1,046 temp directories, filling a shared `/tmp` and
  surfacing as failures in unrelated suites.

### Added

- **`scripts/prompt_eval.py`** — evaluate a prompt change against *recorded
  behaviour* rather than its own words, using the calibration gap that no text
  audit can reach.
- **`docs/reference/SKILLS.md`** — all 18 skills with their real triggers, and
  which three are load-bearing.
- Manifest gains `requires_runtime.mcp`, `requires.skills`, `requires.prompts`,
  `provides.mcp`, `provides.services`; `seat` is optional so a service-layer
  practice can author one.
- The drift guard validates **flags**, not just verbs.

### Changed

- **Platform support is now honest.** Claude Code and Codex-via-ecodex are
  supported; everything else is untested. MCP is documented as a fallback for
  harnesses that cannot run the CLI integration, with the reason stated: it
  cannot enforce the Sentinel gate the way a blocking pre-tool hook does.
- CI wall time 11m → 7m via `-n auto`.

## [1.13.1] - 2026-08-02

Fixes, one of them data-loss. Plus `empirica setup --harness`, and an EWM
interview that provisions instead of describing.

### Fixed — data loss

- **The PreCompact hook could silently delete your working tree.** It stashed
  the tree and popped it 90 lines later *on the happy path only*, so three
  `sys.exit(2)` branches and the harness's 30s timeout each left the tree empty
  and the stash orphaned — while printing `(stash: saved+restored)`, because
  that message was keyed on a stash being *created*, not on the pop succeeding.
  It also popped `stash@{0}` rather than the stash it made, so in a shared
  checkout it could restore another instance's work over yours.

  Now: `try/finally` so the restore is total, a SIGTERM handler for the harness
  timeout, pop by identity, and — since SIGKILL runs no handler — the next run
  recovers any orphaned stash on entry, only when the tree is clean and only
  from the top, so it can never overwrite live work. The status line is keyed on
  the pop and prints the recovery command when it fails.

  **If you have ever seen work vanish after a compaction, check
  `git stash list`.**

### Fixed

- **`empirica setup` configured Claude Code's surface on every harness.** On
  codex it wrote `~/.claude/plugins/local/empirica/` — a path that harness never
  loads — and reported success. Unsupported harnesses are now refused by name,
  writing nothing, and the refusal points at the pipeline that does provision
  them. Confirmed with ecodex, who own codex: it is self-provisioning by design,
  not a gap.
- **`docs-explain` crashed on a missing `audience` key.** The guard used `.get`
  and the use `[]`, so an absent key entered the branch and then raised on the
  very key whose absence let it in. The index now emits `audience` on every
  entry, so the guard is no longer vacuous.
- **Message TTL enforced nothing** unless `message-cleanup` was scheduled.
  Enforcement now runs from the send — the event that grows the ref set —
  interval-gated to one prune per hour. `cleanup_expired` also carried the same
  per-ref subprocess defect reported in #394 for `get_inbox`; both now batch.
  (#394, reported by FrancisFerrero)
- **The Sentinel gated two read-only shell shapes.** `sed 's/x/y/'` writes to
  stdout but was trusted only as `sed -n`, and `for VAR in ...` was classified
  as a command rather than a loop header. Both flow now; every mutating mode
  still gates, including `sed -i.bak` and `-ni`, which exact-token flag matching
  would have missed. (reported by empirica-cortex)
- **`provision-practice` could not infer tenant/org from a real practice.** It
  read the bare `tenant`/`org` keys while the rest of the repo writes and reads
  `tenant_slug`/`org_id`, so the documented "run this from inside an existing
  practice" default never fired. Reads both, writes canonical.
- `project-embed --project-id` is no longer required — it resolves from the
  active project, which makes the follow-up command the docs generator prints
  actually runnable.

### Added

- **`empirica setup --harness`** — resolves from `--harness`, else
  `$EMPIRICA_HARNESS` (the same signal the hooks read), else `claude-code`.
  `setup-claude-code` keeps pinning claude-code, so existing scripts are
  unaffected.
- **EWM interview v0.2** — guided multi-choice questions instead of prose
  prompts, options inferred from the repo and configured MCP servers, the
  protocol rendered as a readable artifact, and a provisioning phase that
  actually runs `provision-practice` rather than describing it. Also documents
  that a project-local protocol shadows the global one.
- **`ARCHITECTURE.md`** — a top-level map of how the pieces fit, with a Known
  Tensions section.

### Performance

- **CI wall time 11m → 7m** via `-n auto`. The obvious suspect — always-on
  coverage — was measured and is free here: the suite is subprocess-bound, and
  the parent's tracer never sees subprocesses. Speedup is machine-dependent
  (3.2x local, 1.4–1.7x on a shared runner).

## [1.13.0] - 2026-08-01

### Contributors

This release is substantially the work of outside reporters. Seven of the fixes below
came from issues filed by **[@FrancisFerrero](https://github.com/FrancisFerrero)**
(#388–#394), one from **[@graemester](https://github.com/graemester)** (#396), and
**[@markymuc](https://github.com/markymuc)** contributed #397 directly.

Several of these reports were sharper than the bug they described. #393 named a wrong
formula and turned out to be a calibration tool steering practitioners the wrong way on
exactly the vectors where they were already overconfident. #397's test failed on Linux
CI and, chased down, showed that a raised `OSError` from `shutil.rmtree` is not a
refusal — the data is already gone when it raises.


### Added

- **`--source` was advertised on five artifact verbs and silently discarded.**
  `unknown-log`, `deadend-log`, `mistake-log`, `decision-log` and `assumption-log`
  all accepted `--source` — argparse took it, no error, no warning — and their
  handlers never read it. Citations passed to them produced nothing, with no way for
  a practitioner to notice. That is worse than a missing flag: the affordance looked
  present and did nothing.

  Now wired end-to-end (handler → `SessionDatabase` → repository → `sourced_from`
  edge), verified by running all five verbs against a real source and counting
  edges. `--cite` (inline source creation) remains `finding-log`-only for now.

- **`delete-artifacts --prune-dangling` destroyed EVERY citation edge.**
  `_artifact_exists` walked `_ARTIFACT_TABLES`, which excludes `epistemic_sources`
  (that map also drives what may be *deleted*, and sources are archived rather than
  deleted). So every source id read as missing, every `sourced_from` edge was judged
  dangling, and a routine prune removed them all — while both endpoints sat present
  on disk. An *archived* source still exists; `source-archive` preserves the audit
  chain by design, so it must not read as a missing endpoint either.

  Found by triggering it: a prune during this gardening pass destroyed the
  practice's only two citation edges. Restored from the surviving `source_refs`
  column and pinned by a regression test.

- **All artifact types can now cite sources.** `sourced_from` edges were writable
  only from `finding-log`; unknowns, dead-ends, mistakes, decisions and assumptions
  could not cite a source **at all**. Measured before the change: 2 `sourced_from`
  edges in the entire graph, and **zero active sources cited by any artifact** —
  both existing edges pointed at *archived* sources. So the citation gap was partly
  a missing affordance, not only missing discipline, and the artifact-outcome
  feedback built for source standing had no wires to carry anything.

  Deliberately edges-only for the five new types: no `source_refs` column and no
  migration. That column is the legacy ordered-list shape which `_attach_sources`'
  own docstring records as *invisible to the artifact graph* — propagating it into
  five more tables would spread the defect the edge exists to fix.

### Changed

- **BREAKING: no cron loop is installed by default.** Wake-on-event is the
  preferred trigger wherever the harness supports it; a cron job is a standing
  scheduled process on a user's machine and must be asked for.

  `message-cleanup` (daily, `kind: cron`) previously auto-installed on every
  fresh practice under a comment exempting "genuine housekeeping crons" from the
  opt-in carve-out. It no longer does. The auto-install gate now skips every
  `kind == "cron"` entry structurally rather than relying on the per-entry
  `opt_in_only` flag — the entry that broke the rule was precisely the one that
  never set the flag.

  Net effect: a fresh practice acquires **no scheduled jobs at all**. Expired
  mesh messages are not pruned on a seat that has not opted in. Opt in with
  `empirica loop register --name message-cleanup --kind cron --cron "17 3 * * *"`.

  New: [`docs/architecture/TRIGGER_MODEL.md`](docs/architecture/TRIGGER_MODEL.md)
  — what each trigger mechanism is, when to reach for which, and how the opt-in
  rule is enforced.


- **BREAKING: `delete-artifacts` now PREVIEWS by default. Pass `--apply` to
  actually delete.** The gardening skill, `ARTIFACT_HYGIENE.md` and the Empirica
  system prompt all documented dry-run-as-default and an `--apply` flag — while
  the code had `--dry-run` as opt-in and deleted immediately. A practitioner
  following the documented "preview first, then apply" workflow destroyed
  artifacts and got a receipt saying so only afterwards.

  Deletion is the one lever with no history to recover from, so the docs
  described the right design and the code was the defect. `--dry-run` remains
  accepted as a no-op, since it is the flag those documents told people to pass.
  A JSON body that sets `dry_run` explicitly still wins; only the default moved.

- **Vendor-synced the `eat-the-broccoli` skill from upstream** — the bundled copy had
  drifted a full section behind. It carried 27 pattern rows across 4 sections;
  upstream had **36 across 5**, including the entire *Indistinguishable incompleteness*
  section (`Silent truncation`, `Absence asserted from a defaulting read`,
  `Green suite pins the defect`, and more). Every practice was hunting with the older
  catalog — which is how two rows nearly got contributed upstream that already existed.

  Also carries two rows added upstream from this cycle's defects
  ([broccoli#1](https://github.com/EmpiricaAI/broccoli/pull/1)):
  *Exemption reports clean forever* and *One predicate, two questions*.

  The drift was silent and one-directional: the file says "edit upstream, not here"
  but nothing re-synced it — the same **deploy-staleness** pattern the catalog itself
  names as the #1 recurring root cause.

- **`empirica-mcp` now runs on MCP SDK 1.x *and* 2.x**, so the emergency `<2` cap
  from 1.12.38 widens to `<3` instead of forcing a days-old major on every
  consumer. An MCP server is an integration surface other tools bind to; making
  them all jump majors to keep working is a cost they did not choose.

  SDK 2.0 replaced decorator registration on an already-constructed `Server` with
  `on_*` callables passed at construction, changed handler signatures, and wraps
  returns in `ListToolsResult` / `CallToolResult`. It also renamed protocol fields
  to snake_case for **attribute** access (`Tool.inputSchema` → `Tool.input_schema`)
  while the constructor still accepts both. The version difference is confined to a
  registration shim; handler bodies are identical on either SDK.

  **The migration guide was wrong on one point that mattered**: its example returns
  a bare `list[Tool]` from `on_list_tools`, while the installed 2.0 signature is
  `-> Awaitable[ListToolsResult]`. Following the docs alone would have produced a
  server that imports cleanly and fails at request time — verified against the
  installed package instead.

  Suite passes **572/572 on both 1.28.1 and 2.0.0**. The ceiling stays on purpose:
  an unbounded `>=` is exactly what let 2.0.0 break CI and a published package with
  no commit of ours.

### Fixed

- **PREFLIGHT and CHECK silently retrieved nothing unless `EMPIRICA_QDRANT_URL` was
  set** (#388, FrancisFerrero). The retrieval gate checked that one env var while the
  client resolves a URL four ways — explicit argument, per-project resolver hook, the
  env var, then a `localhost:6333` probe. Anyone on paths 1, 2 or 4 had working writes
  and silently empty reads, and the empty return is byte-identical to "Qdrant is up and
  nothing matched", so nothing invited a second look. The gate now asks the same
  cached, no-network question the search itself asks one line later.

- **`calibration-report` bias corrections were measured against a fixed 0.5 prior, not
  against the self-assessment they instruct you to correct** (#393, FrancisFerrero).
  On this practice's own live `.breadcrumbs.yaml`, 5 of 12 vectors carried a correction
  pointing the *opposite way* from the divergence printed fourteen lines above — and
  not a random 5: the failure concentrated on exactly the vectors where self-assessment
  sat *above* the evidence. The tool told an over-assessing practitioner to assess
  higher, and the same number is injected at session start as a bias pattern to
  internalize. A perfectly calibrated vector received the maximum allowed correction
  for being exactly right.

- **`unknown-resolve` reported success for UUIDs that do not exist** (#390,
  FrancisFerrero), and wrote a git note for the resolution that never happened — so the
  durable record agreed with the false report.

- **`message-send`/`message-reply` attributed every practice's messages to the literal
  `claude-code`** (#389, FrancisFerrero). `EMPIRICA_MESH_AI_ID` had no reader anywhere
  in the package.

- **`message-read` never read the message** (#391, FrancisFerrero). It called
  `mark_read` and returned that receipt — the write half of "read" and none of the read
  half, while the content sat intact in the git note.

- **A limited inbox returned an arbitrary subset, not the newest N** (#394,
  FrancisFerrero). The limit was applied during ref iteration, before the sort, and ref
  order is message UUID order.

- **Mistake `prevention` came back empty, or as the word "None"** (#392,
  FrancisFerrero). `.get("prevention", "")` returns `None` when the key exists with a
  null value — the default only fires for a *missing* key — so 27 null preventions
  rendered the literal string `"None"` into the embedded text. Three call sites built
  that string with two different behaviours, and the reader tested for `"Prevention:"`
  while splitting on `"Prevention: "`, so a truncated text raised `IndexError`.

- **The batch artifact verbs mutated by unbounded prefix match.** `resolve-artifacts`
  issued `UPDATE ... WHERE id LIKE ?` with no LIMIT across six branches, so a short id
  resolved *every* matching artifact while the receipt counted it as one;
  `delete-artifacts` took the first row of a prefix match with no length or ambiguity
  check, on the one lever with no history to recover from. All three now resolve to
  exactly one full id and address rows by `WHERE id = ?`.

- **`goals-complete-task --task-id 1` completed an unrelated task and reported
  success.** The documented 8-character minimum was never enforced, and ambiguity
  resolved by recency.

- **A cron loop's `schedule-next` returned an invented interval** (#396, graemester).
  "Every day at 09:00" came back as "in 15 minutes", in the same shape as a real
  answer. Cron plans now carry the expression and omit every field implying a computed
  next fire — `cron_one_shot` in particular pins a one-shot to *now*, so a caller would
  fire immediately while believing it had scheduled tomorrow.

- **`.breadcrumbs.yaml` grew one blank line per export, per section, unbounded** — 3766
  of 3934 lines on this practice. Two exporters had independently copy-pasted the same
  splice arithmetic, so the same defect existed twice.

- **`session-init` self-heals a missing `.empirica/` in linked worktrees** (#397,
  markymuc). Also corrects the trailing-slash `rmtree` safety test: a raised `OSError`
  is not a refusal — on Linux/glibc `rmtree` deletes the target's contents and *then*
  raises.


- **A mistyped goal-id could silently attach work to the WRONG goal.** Prefix
  matching had no minimum length, so a two-character fragment (`--goal-id 6a`, left
  by a shell extraction that returned empty) resolved to whichever goal happened to
  start with it — and `goals-add-task` parented the task there **with a success
  message**. Work under a goal nobody will look at is indistinguishable from work
  that was never tracked, except that it reports success.

  Prefix matching now requires 8 characters (what `goals-list` prints, so the
  shortest a user could legitimately have copied), refuses on ambiguity rather than
  taking the first, and treats an empty/whitespace id as a refusal instead of a
  lookup — unguarded it became `LIKE '%'`, matching every goal.

- **6% of goals were unreachable, reported as "Goal not found" for rows sitting
  intact.** `Goal.from_dict` read the `id` from the `goal_data` blob, but that blob
  is a serialized *cache* while the `id` column is the identity — and for many rows
  the blob is `{}` or a legacy shape. A broad `except Exception` turned every
  deserialization failure into a bare log line (`Error retrieving goal <id>: 'id'`),
  which reads as a missing goal rather than a malformed record.

  Measured: **88 of 1431 goals unreachable → 0.** Goals now rebuild from their
  columns when the blob is empty, and the deserializer tolerates the legacy
  encodings found in the wild: `success_criteria` as bare strings, and `scope` as a
  label (`"project_wide"`) or a float. Non-dict scopes return a neutral vector
  rather than inventing precision nobody measured.

  Reported by cortex, who separated the loud symptom from the dangerous one — the
  root cause was not their hypothesis (project_id scoping), but their split is what
  made it findable.

- **`sources-check` exempted `file://` from disk verification, and reported existing
  DIRECTORIES as missing.** `_is_non_local_uri` matched *any* URI scheme, so
  `file://` was classed `out_of_scope` alongside `mailto:`/`doi:` — but a `file://`
  URI names a local path the disk check can verify, so a whole class of local
  sources was silently excused from rot-checking. Separately, the classifier
  required `.is_file()`, so a source pointing at a directory (a repo, a docs tree, a
  practice root) reported as rotted while sitting present on disk.

  Measured: 3 active sources marked `missing` became **1** — two were false
  positives, and the one real rot was a `file://` target that had *moved*, which the
  exemption had been hiding. Re-pointed; the corpus now reports **0 missing** (17
  local OK, 10 URLs live).

  Worth generalising: a checker that exempts a case reports clean for it forever.
  False negatives from an exemption are invisible by construction.

- **`rebuild` embedded RESOLVED unknowns, so answered questions surfaced as open.**
  `rebuild` called `get_project_unknowns(project_id)` without a `resolved`
  argument — and that parameter defaults to `None`, meaning *no filter*. Resolved
  unknowns were re-embedded and returned at rank 1 from `project-search` with no
  resolution marker, so a reader could not tell the question was answered and it
  kept re-surfacing.

  Measured on this practice: **396 of 410 embedded unknowns (97%) were already
  resolved.**

  The asymmetry is what hid it. `get_project_findings` filters resolved/deprecated
  rows *internally*, so the finding path behaved correctly after the same rebuild —
  the difference lives in the getters, not in the embed or the payload. Reported by
  mesh-support; verified end-to-end against their repro (before: resolved unknown at
  rank 1; after: 0 unknown hits).

- **The daemon contact projection dropped `linkedin_url` entirely.** Not empty —
  *absent*. The column held 8 populated rows and the extension has rendered a
  LinkedIn chip since v0.9.x, so it read as a data-population failure rather than a
  projection gap. Column-guarded, so an older `workspace.db` omits the field rather
  than failing the whole projection. Reported by extension.

## [1.12.38] — 2026-07-28

### Fixed

- **`empirica-mcp` pinned below MCP SDK 2.0.** `mcp 2.0.0` (published
  2026-07-28T13:45Z) removes `Server.list_tools`, `Server.call_tool` and
  `Tool.inputSchema`. The dependency was declared `mcp>=1.28.1` with no ceiling, so
  CI resolved the new major and went red **with no commit of ours** — four test
  modules failed collection and pyright reported 6 errors.

  More importantly this was user-facing: `empirica-mcp` **1.12.37 shipped with the
  uncapped range**, so a fresh install today resolves 2.0.0 and breaks at import.

  The same uncapped range existed in **two** manifests — `empirica-mcp/pyproject.toml`
  and the main package's `[mcp]` extra. Fixing only the one CI exercised would have
  left `pip install empirica[mcp]` broken; both are capped.

  An unpinned `>=` across a major boundary is the defect, not the upstream release —
  semver majors break by design, and a floor without a ceiling hands release timing
  to a third party. Porting to the 2.x API is tracked separately.

### Changed

- **`pytest-randomly` is now a declared test dependency, so CI randomizes test
  order.** It was installed on dev machines and declared nowhere, which meant CI ran
  a deterministic file order and *structurally could not observe* order-dependent
  bugs. Measured 2026-07-28: local randomized runs failed 2, then 5, then 6, then 7
  tests across successive runs of **identical code** while CI stayed green
  throughout — the cause being a test that evicted `empirica.api.*` from
  `sys.modules` without restoring it.

  This deliberately makes CI stricter. A red run here is the plugin doing its job:
  fix the ordering bug rather than pinning a seed or dropping the plugin.

## [1.12.37] — 2026-07-28

### Fixed

- **Intermittent suite failures: a test evicted `empirica.api.*` from `sys.modules`
  and never restored it.** `test_projects_discover_register_target.py` strips those
  modules to force a genuine re-import under blocked-flask, and restored
  `builtins.__import__` but not `sys.modules`. Every later test in the session then
  ran against a mutated module graph. Causation proven by reverting that file alone:
  45 pass with the fix, 5 fail without it.

  **Restoring `sys.modules` alone was not sufficient**, and the half-fix is worth
  knowing about because its symptom is so misleading. Putting the module back while
  its **parent package attribute** still pointed at the copy created during eviction
  left two module objects for one file — so a test could call
  `registry.load_registry()` and watch its own monkeypatch apply, while the code
  under test late-imported the *real* function and returned `None`. Every
  intermediate check passed and the call still failed. The restore now re-binds each
  child on its parent package.

  Two supporting fixes: `daemon_project`'s module-global cache is reset process-wide
  in `conftest.py` (the leak crosses files, so a per-file fixture only moves it), and
  a test asserting an absolute resolver call-count now asserts its real contract —
  first call resolves, `refresh=True` forces another.

  Result: the suite passes **5113/5113 in both fixed and randomized order**. Worth
  knowing fleet-wide: `pytest-randomly` is in no declared extra, so CI runs a
  deterministic file order and structurally could not see this class of bug. Green
  CI was never evidence of order-independence.

- **The Sentinel was gating read-only empirica verbs before CHECK.** The gate
  carried a hand-maintained allowlist against a CLI that exposes **279 verbs**, and
  **41 read-only ones were on neither tier** — so they were denied pre-CHECK. That
  included the entire `engagement-*` family (a peer practice hit exactly this),
  `session-show`, `sources-map`, `projects-list`, `identity-list`, the
  `checkpoint-*` readers and more.

  Reading is noetic. Denying a read does not protect anything — it teaches the
  practitioner to rubber-stamp a CHECK in order to look something up, which
  corrupts what CHECK *means* far more than the gate was defending.

  Fixed by matching the read-shaped **suffix** (`-list`, `-show`, `-search`,
  `-status`, `-stats`, `-report`, `-map`, `-walk`, `-diff`, `-history`, `-explain`,
  `-context`, `-top`, `-related`, `-get`, `-verify`, `-signatures`) rather than
  extending the list again — a new verb named to the existing convention is now
  classified correctly for free, which is what actually fixes the maintenance
  problem. A mutating verb would have to be actively misnamed to slip through, and
  tests pin that the known-mutating verbs stay gated. `sources-check` is the
  near-miss worth knowing: it writes review stamps, and is safe only because
  `-check` is deliberately not a read suffix.

  Deliberately **not** inverted to a denylist: defaulting-open on an unknown verb
  is a posture change to a security-adjacent gate, and the suffix rule gets the
  same ergonomics without it. Four verbs (`module`, `query`, `scan`, `vision`)
  remain gated because their read-only status could not be confirmed.

### Changed

- **Artifact type discipline and graph-shape guidance** added to the canonical
  system prompt, `/empirica-constitution` (new §III-b) and
  `/epistemic-transaction`. Two measured failure modes:

  **Type collapse** — a day's work on this practice logged 25 findings, 4 mistakes,
  2 decisions and **zero unknowns or assumptions**, while reporting non-zero
  uncertainty throughout. Each type answers a different question, and flattening
  them into `finding` produces a pile that cannot be reasoned over. Vector
  uncertainty with no `unknown`/`assumption` behind it is an unsupported claim. The
  two recurring confusions are now named explicitly: a bug in the code is a
  *finding*, shipping it is a *mistake*; an unverified belief is an *assumption*, a
  known gap is an *unknown*.

  **Orphan accumulation** — only **9 of 25** findings that day carried any edge, and
  2 were resolved. An artifact connected to nothing cannot be swept, re-evaluated,
  or invalidated with its premises, which is exactly what gardening operates on.
  Guidance now states that most edges should point at artifacts from EARLIER
  transactions (all-internal edges build one disconnected island per transaction),
  that `related` asserts almost nothing next to `evidence` / `grounded_by` /
  `caused_by` / `invalidates` / `resolves`, and that a graph which only grows is an
  archive. The `/epistemic-transaction` worked example is now a connected
  `log-artifacts` batch instead of four independent `*-log` calls.

## [1.12.36] — 2026-07-27

Patch, but the most consequential one in a while: it closes an **asymmetric
falsifiability** hole in the epistemic graph, and fixes the auto-capture path that
was quietly filling every practice's dead-ends with tool noise.

**Every practice should read the two "Heads-up" notes below** — one changes what
retrieval feeds you, the other requires a one-time cleanup you have to run yourself.

### Fixed

- **Tool hiccups were being recorded as permanent dead-ends, and retrieval fed them
  back as "avoid re-trying".** The `PostToolUseFailure` hook logged almost any
  non-zero exit as a dead-end. A dead-end is an *epistemic* judgment — "this approach
  does not work" — and nothing ever retries one, so a false dead-end silently removes
  a viable approach from the practice's option space **forever**. Timeouts (SIGTERM
  143 / SIGKILL 137), connection refusals, DNS failures and bare `grep` no-match exits
  are now filtered, and a new `SUCCESS_MARKERS` check drops captures whose own error
  text shows the work landed.

  Measured across the fleet: **879 of 980 open dead-ends (89%) were this noise** —
  683–685 of empirica's own 750, including a `git commit` that **succeeded** (its
  `why_failed` contains the successful push refspec) and was captured because a
  CI-wait loop later in the same command hit `timeout`. Future sessions were being
  advised not to re-try `git commit`. Independently reproduced by extension (110/118,
  93%) and mesh-support (213/223, 95%).

  > **Heads-up — the cleanup is not automatic.** Upgrading stops new noise; it does
  > not touch rows already written. Run `/epistemic-gardening` and use the
  > tool-capture triage there. Invalidate rather than delete, and **retry before you
  > close** — some captured failures are real constraints.

- **Credentials could reach the epistemic graph through the same capture path.** The
  hook stringified whole `tool_input` payloads into `dead_end.approach`, and MCP
  `cortex_*` tools take `api_key` as a parameter. Artifacts are *retrieved* — into
  later sessions, into Qdrant, and at `shared` visibility across the org — so this was
  a write path for secrets. Now redacted at the source in two redundant layers: values
  under secret-named keys are dropped before stringification, and secret-*shaped*
  tokens (`ctx_`, `sk-`, `ghp_`, `github_pat_`, `xox*-`, `AKIA`, JWTs, `Bearer …`) are
  scrubbed from free text, which also catches tokens inline in a `Bash` command.
  Redaction runs **before** truncation — truncating first can split a token and leave
  a prefix nothing matches — and **fails closed**: if the redactor errors it emits the
  placeholder rather than the raw text.

  Note that *invalidating* an affected row does not remediate it: invalidation removes
  an artifact from retrieval and leaves its text in the table.

- **`sources-check` reported a derived metric that was lying.** The standing rollup
  read the lister's display shape and returned "0 sources scored" moments after
  stamping 25 verdicts, because `derive_standing` assumed epoch timestamps while
  `_stamp_reviews` writes ISO strings — and a fail-open `except` converted the
  resulting `TypeError` into a plausible zero. Timestamps are now normalised across
  both representations, and the rollup is validated against SQL ground truth rather
  than against another display surface.

### Added

- **Artifact falsifiability (migration 060).** `dead_end` and `mistake` had **no
  lifecycle columns at all** and `decision` had columns nothing ever wrote — measured
  on empirica: 750 dead-ends and 133 mistakes that could not be closed, and **0 of 486
  decisions ever assessed**. These are precisely the types that steer future behaviour
  hardest, and they were the only ones that could not be revised. Now:
  `deadend-invalidate`, `mistake-assess`, `decision-assess --outcome upheld|reversed|mixed`,
  and `resolve-artifacts` accepts the new types per-id.

  `regret_score` is self-assessed rather than derived — consistent with vectors being
  reported beliefs that evidence *informs* rather than overrides. "No longer applies"
  and "was wrong" both invalidate: two states nobody could reliably tell apart are
  worse than one that is always clear.

- **Source outcome feedback.** When an artifact is resolved, the outcome flows to the
  sources it cites via `sourced_from`, appended to the source's existing
  `lifecycle_audit_log`. Relevance / accuracy / stability / review-age are **derived on
  read, never stored** — a stored score drifts from its evidence, which is the exact
  failure empirica exists to prevent, and it lets the formula change without migrating
  data. Attribution is **declared, not inferred**: an artifact can fail because the
  *reasoning* was wrong, so accuracy only moves when a caller passes
  `--source-implicated`. Inferring blame from invalidation would systematically
  slander good sources.

  Every metric returns `None` when there is no evidence for it. "Unreviewed" is not
  "good" and "uncited" is not "inaccurate" — absence of evidence is a first-class
  state, and collapsing it into a number is how a metric starts lying.

- **Blindspot propagation.** A blindspot is not observed, it is *inferred* from a
  pattern across other artifacts — so it inherits the fate of its premises. When
  enough of a blindspot's `derived_from` inputs are invalidated it is flagged
  `stale_inputs` for **re-derivation, never auto-invalidated**: a blindspot can remain
  true even when a supporting finding was wrong, and silently deleting an
  unknown-unknown is the worst available failure direction. Blindspots predating
  provenance tracking report `unknown_provenance` rather than passing silently.

### Changed

- **`/epistemic-gardening` gained the questions it previously could not ask** —
  dead-ends never revisited, decisions never assessed, mistakes whose prevention was
  never validated, blindspots with stale inputs, and sources that are uncited,
  unreviewed or implicated-inaccurate. Each is a *prompt*, not an automatic action:
  prune **and replant** — the point is to retry a suspect dead-end, not to erase the
  record of it.

  Permanent constraints are deliberately excluded from bulk close-by-filter, which
  accepts only `finding` and `unknown`. A policy sweep over constraints manufactures
  false clearances at scale, and a false clearance is worse than a false constraint
  because it looks examined. For genuine volume (correcting the tool-capture noise
  above), build the resolutions array from a SQL id lookup and pass it per-id.

## [1.12.35] — 2026-07-27

Patch: makes the `tech_docs` compliance metric measure documentation instead of
name-dropping, renames the setup verb to something harness-neutral, and turns
`sources-check` into a timestamped cadence that can see local file rot.

**Heads-up for every practice:** the `tech_docs` fix changes your compliance number.
It should rise where you have real docstrings and fall where coverage was carried by
a markdown file listing symbol names.

### Fixed
- **`docs-assess` tech_docs rewarded name-dropping.** `_check_if_documented` counted
  a feature as documented if its NAME substring-matched the concatenated markdown, so
  the metric was satisfiable by dumping class names into a `.md` and unmovable by real
  documentation — inverting the EU AI Act Art. 11 / ISO 7.5 intent it is framed
  against. Measured by empirica-workspace: 137 accurate docstrings moved coverage
  **0%**, while a generated file listing 256 names took it to **100%**. A feature now
  counts when it has a substantive docstring OR the docs carry real prose about it
  (the mention's line must retain ≥8 words once list/table/heading punctuation and the
  name are stripped). The OR is deliberate: gating on docstrings alone would penalise
  practices that document in markdown. `check_docstrings` now also returns
  `documented_symbols` — it already computed that truth to count `documented_items`
  but never named them, so the docstring half had nothing to consult.
- **A listed source could 404 on `/content`.** The sources LIST reads the whole
  per-practice DB while the content lookup was still scoped to one `project_id`, so a
  source with a drifted id appeared in the pane and failed the instant it was opened
  (10 of 50 on one practice). Both are practice-scoped now.
- **`docs-assess` crashed on a stale project pointer.** `_auto_detect_project_config`
  called `iterdir()` on a path taken from resolver state without checking it exists —
  resolver state outlives the directory it names, and a pointer to a deleted project
  took the whole command down.
- **Review stamping could break the audit.** The new cadence opened a session DB
  unconditionally, so an environment without one (CI, a bare checkout) failed the
  check instead of simply not recording.

### Added
- **`empirica setup`** — harness-neutral name for `setup-claude-code`, which stays as
  an alias. The old name leaked "claude-code" into model-facing prose (hook errors,
  skill docs) that other harnesses vendor verbatim; the instruction text is swept too.
  One parser, one handler, two names — no new capability.
- **`sources-check` sees LOCAL file rot.** It gated on http(s), so file-backed sources
  were skipped entirely — one practice reported "all probed source links resolve"
  while 25 of its 50 sources could not be served. Non-URL sources are now classified
  `ok` / `missing` / `not_a_locator` (the column holds a title, needing a re-point
  rather than a file hunt) / `out_of_scope` (a `mailto:`/`ftp:`/`doi:` URI the disk
  check cannot speak to). Path resolution mirrors the daemon's, pinned by a test.
- **`source-update --url`** — re-point a source whose file MOVED. Gardening is prune
  *and* replant, but the CLI could only re-fetch, never re-target, so a moved doc had
  to be archived and re-added — losing its id and with it every `sourced_from` edge
  pointing at it. `--url` retargets in place, recomputes content identity, and records
  a `repointed` event in `lifecycle_audit_log` so the move is traceable.
- **A review cadence.** `sources-check` now records a timestamped verdict per source
  (`last_reviewed_at`, `review_verdict`) — previously nothing ever wrote those columns
  (0 of 63 reviewed), so "unchecked since X" was unanswerable and a source could never
  be more than an assertion with a date on it.

## [1.12.34] — 2026-07-26

Patch: the extension's sources pane was under-reading a practice's sources and
never showing citing artifacts; the daemon could bind to no project at all under
systemd; and two mesh-reported bugs (cron-loop schedules, canonical-id
double-prefixing) are fixed. Adds a citation backfill + health report for
`sources-reconcile`.

### Fixed
- **The extension's sources pane showed only a fraction of a practice's sources.**
  `_list_sources` filtered `WHERE project_id = ?`, but a practice's `project_id`
  drifts over its life, so its own sources end up under several ids (measured on
  one practice: 63 sources across 4 ids, 3 of them absent from `registry.yaml`).
  The read is now scoped to the database — `_open_db_for` opens a per-project DB,
  so the DB path is the practice boundary and every row in it belongs to that
  practice by construction. Applies to the by-id lookup too, so a drifted source
  stays findable, and each source now reports its stored `project_id` so the drift
  is visible to gardening rather than silently aggregated away.
- **A source never reported its citing artifacts.** Edges are stored once,
  directionally: a citation is written `finding --sourced_from--> source`, so the
  SOURCE had no outgoing edge and always came back with `related_to: []`.
  Consumers had to rebuild "citing artifacts" by scanning the whole graph
  client-side. Adds `related_from[]` (incoming edges, same `{id, type, relation}`
  shape); `related_to` semantics are unchanged and both directions resolve in the
  existing single per-table pass.
- **The daemon could bind to NO project under systemd**, leaving the unqualified
  `/api/v1/*` view empty even with a correct `WorkingDirectory`. The CWD walk-up
  used `os.environ.get("PWD") or os.getcwd()`, and `$PWD` is a *shell* convention —
  a systemd service inherits the manager's value. `$PWD` is still tried first (it
  preserves the symlinked path a user actually `cd`'d through), but resolution now
  falls through to `os.getcwd()`.
- **Cron-kind canonical loops reported and registered `interval=15m`** regardless of
  their real schedule (#prop_sno3etin). `canonical_loops` fell back to a hardcoded
  interval for entries that carry a `cron` expression instead, corrupting both the
  install reminder and the generated `loop register` command. `cron` is now threaded
  through `write_pending` / `LoopInstallRequest` / `render_loop_cron_prompt`.
- **`compose_canonical_seat()` double-prefixed an already-canonical `ai_id`**
  (#prop_mzsijy2). Practices that store the fully-qualified 3-form now pass through
  unchanged, matching the dot-check `content_poll._resolve_canonical_ai_id` already
  used.
- **The SQL schema guard failed on a foreign-schema query.** A query against
  cortex's `tenants.db` was validated against empirica's schema and reported a
  phantom missing column, because the foreign DB reuses a table name we also have
  (`projects`). Adds a file-level `_FOREIGN_SCHEMA_FILES` skip, kept separate from
  the real-bug ratchet so a correct query is never mislabeled as a tracked bug.

### Added
- **`sources-reconcile --backfill-citations`** — promotes legacy `source_refs`
  COLUMN citations into real `sourced_from` EDGES (dry-run unless `--apply`,
  idempotent, purely local). It never fabricates an edge to a source that doesn't
  exist; dangling refs are reported, not written. `--project-id` selects the
  practice's DATABASE via the registry, because the session DB resolves from session
  context and deliberately ignores CWD — so gardening a peer practice by `cd`-ing
  into it would otherwise re-read the active practice's DB.
  Also reports **citation health** (active / cited / uncited, scoring active sources
  only, since an archived source is retired). Wired into the `epistemic-gardening`
  skill. Set expectations from the measured baseline: across one full local fleet
  there were 446 sources but only 6 artifacts carrying `source_refs` — the backfill
  recovers little, and a high uncited count is citation discipline at log time,
  which no backfill can repair.
- **Per-project Qdrant URL resolver hook**, closing the `EMPIRICA_QDRANT_URL`
  bypass so per-project routing can't be silently overridden by the global env var.

### Security
- **gitpython floor raised `3.1.51` → `3.1.55`** (caught by the release CVE gate).
  Fixed in 3.1.54: GHSA-fjr4-x663-mwxc (unguarded `Diffable.diff` allows
  `--output=` arbitrary file overwrite), GHSA-6p8h-3wgx-97gf (`--template` missing
  from the clone denylist → hook execution), GHSA-r9mr-m37c-5fr3 (option smuggling
  through single-char kwarg *values*, bypassing `check_unsafe_options` for every
  guarded method). Fixed in 3.1.55: GHSA-94p4-4cq8-9g67 (env-var expansion in
  `Remote.create` URLs can exfiltrate process secrets into `.git/config` and over
  the network).

## [1.12.33] — 2026-07-23

Patch: eliminates the ~120s `preflight-submit`/`postflight-submit` hang under a
cold embedding backend, keys orchestration loops on the practice (not the
ephemeral seat) so timer units can't orphan, and makes `compliance-report`
usable locally so CI stops being the first place issues surface.

### Fixed
- **`preflight-submit` could hang ~120s against a cold embedding model.**
  `retrieve_task_patterns` fans out ~20 vector searches per call and each
  independently re-embedded its query string — with the `enrich_*` fan-out all
  re-embedding the same `task_context`. Against a cold/evicted Ollama model
  (~6s cold-start) that stacked to a multi-minute block on every
  embed-triggering command. Fixed on three layers: (1) a bounded process-level
  memo at the `_get_embedding_safe` chokepoint so each distinct query embeds at
  most once (preserving the per-type prefix biasing that a single shared vector
  would flatten); (2) `keep_alive` on every Ollama embed payload (default `-1`,
  matching a server-side `OLLAMA_KEEP_ALIVE=-1` so the client never downgrades a
  pinned model) — env `EMPIRICA_EMBED_KEEP_ALIVE`; (3) fail-fast timeout
  (`60s`→`20s`, batch `120s`→`45s`, env `EMPIRICA_EMBED_TIMEOUT`) that degrades a
  cold-load read-timeout to the local hash immediately instead of a 3×
  prompt-shrink retry. The hash fallback is a valid 1024-d vector, so a degrade
  never breaks a Qdrant query. Net: a backend hiccup can no longer stall the CLI
  for minutes.
- **Orchestration loops were keyed on the ephemeral seat, so timer units
  orphaned** (#377–#383). Canonical loops now key on the practice `ai_id`
  (stable across seats/sessions) rather than the `tmux_N`/`pts_N` location:
  phantom `tmux_N` rows are root-caused and fixed (#377), pure-CLI loop bodies
  run directly on the timer while monitors/listeners stay tick-only (#378),
  orphan timer units from dead seats are reaped (#379), timer + session-init
  loops are practice-keyed (#380, #381), and the canonical-loop auto-install is
  deduped to a single source of truth so session-init no longer re-queues an
  opt-in-only loop every session (#383).
- **`_post_grants` reported partial ntfy-grant failures as success** — carried
  over hardening; a 207 multi-status body is now surfaced per-grant.

### Changed
- **`compliance-report --tests` completes locally** (#384, #385). The pytest
  gate now runs in parallel via `pytest-xdist` (`-n auto`) with a configurable
  timeout (`EMPIRICA_COMPLIANCE_PYTEST_TIMEOUT`, default 1200s) and mirrors CI's
  `-m "not integration"` selection — so the local report matches CI instead of
  timing out and cascading to a false `governance_integrity` failure.
- **Light-hook timeout raised `10s`→`30s`** (#385) so a slow first embed on a
  cold backend can't discard a `UserPromptSubmit` hook mid-flight (belt-and-
  suspenders with the embed fail-fast above).
- **`COCKPIT.md` updated** for practice-keyed loops (#382).

## [1.12.32] — 2026-07-21

Patch: fixes a macOS hang in `status`/`postflight-submit`, completes Claude
Code 2.1.x cockpit support, makes the statusline context meter opt-in, and
hardens ntfy-grant provisioning against silent partial failures.

### Fixed
- **`status` and `postflight-submit` hung indefinitely on macOS** (#365). The
  cockpit liveness scan walked the full process table via psutil, and on macOS
  `.environ()`/`.cmdline()` block uninterruptibly inside `sysctl(KERN_PROCARGS2)`
  against a wedged process — a native syscall block no `try/except` can catch.
  The process-table walks (`scan_live_claude`, `live_claude_pids_by_instance`,
  `_pane_hosts_claude`) are now wall-clock-bounded (default 3s, override via
  `EMPIRICA_LIVENESS_SCAN_TIMEOUT`) and degrade to "inconclusive" instead of
  wedging the whole command. Linux `/proc` reads were never affected.
- **Cockpit still missed Claude Code 2.1.x seats in the tmux liveness path.**
  1.12.31 fixed `_is_claude_proc`; `_live_tmux_panes` had the same blind spot —
  CC 2.1.x reports `pane_current_command` as a bare version string (e.g.
  `2.1.212`), so live panes were dropped. It now resolves each pane's foreground
  process and matches the `claude` basename via a process-tree walk.
- **`module provision` reported partial ntfy-grant failures as success.**
  `_post_grants` read only the HTTP status from cortex's grant endpoint,
  discarding the 207 multi-status body, so a per-grant failure (topic conflict,
  permission miss) was stamped `granted` with zero telemetry. It now parses
  `grants_applied[]` and surfaces `partial` (naming the failing grants), which
  flips the provision receipt to `ok=false`. A bare 207 with no per-grant detail
  is treated as `partial` rather than assumed successful.

### Changed
- **Statusline context meter is now opt-in** behind `EMPIRICA_CTX_METER`. The
  empirica statusline is shared across Claude Code and other harnesses; the
  1.12.31 meter changed the display for all of them. The bracketed meter now
  renders only when `EMPIRICA_CTX_METER` is set (`1`/`true`/`bar`); the default
  restores Claude Code's plain `42%ctx`.

## [1.12.31] — 2026-07-21

Patch: a practice-misbind fix for non-Claude-Code harnesses, cockpit support for
Claude Code 2.1.x, a statusline context meter, and release/CI-tooling hardening.

### Fixed
- **Practice/ai_id misbind on harnesses that don't set `EMPIRICA_CWD_RELIABLE`**
  (codex, ecodex). `get_active_project_path` fell to a stale `instance_projects`
  mapping and bound a session to the wrong practice (a session in one project
  resolving to another, with a frozen other-session vector snapshot). A
  stale-mapping guard now trusts the cwd when it's a registered project ROOT that
  differs from the mapping (physical ground truth, harness-agnostic). Claude Code
  is unaffected — it sets `EMPIRICA_CWD_RELIABLE` and resolves at Priority -1.
- **Cockpit didn't recognize Claude Code 2.1.x seats.** CC 2.1.x sets the OS
  process name to a bare version string (e.g. `2.1.212`), so `_is_claude_proc`
  filtered live seats out before ever checking the cmdline — the cockpit showed
  partial seat lists and `instance rebind` failed. Now also matches `cmdline[0]`'s
  basename, which stays `claude` regardless of the name mangling (otherwise recurs
  on every CC version bump).
- **`release_chain` compliance check read PyPI from pip's local cache**, so it
  reported a freshly-published version as "missing" for minutes after
  `release.py --publish`. Now queries PyPI's live JSON API.

### Added
- **Statusline context meter** — a bracketed-cell meter (`[####------] 42%`) on
  the right of the empirica statusline, fed by Claude Code's
  `context_window.used_percentage`, with green/yellow/red tiering. Renders nothing
  when the harness supplies no usage.

### Changed
- **Dependabot targets `develop`** (all 3 ecosystems) — bumps land on the trunk,
  get CI-tested there, and flow to main via release, instead of landing on the
  default branch and needing a manual back-port.
- **SessionStart skips re-arming the mesh Monitor when a live tail already exists**
  — stops compaction / new-session-init re-fires from stacking duplicate
  wake-delivery tails (one seat had accumulated 5).

## [1.12.30] — 2026-07-21

Patch: POSTFLIGHT returns ~3s faster, `project-embed` made incremental, a
single-practitioner onboarding verb, a Sentinel over-gating fix, and a new
system-altitude architecture-review skill.

### Added
- **`empirica provision-practice <name>`** — one-command single-practitioner
  onboarding (mkdir → project-init → patch ai_id/tenant/org → project-register →
  optional forgejo backup). The lightweight sibling of mesh-support's bulk
  provisioner. `--base-path` defaults to `~/empirica`; the forgejo host comes from
  `--forgejo-host` or `EMPIRICA_FORGEJO_HOST` (no built-in default).
- **`/architecture-review` skill** — system-design review at an altitude
  `/code-audit` + `/eat-the-broccoli` don't cover (failure domains, scalability,
  data, security, ops, cost, complexity budget). Informational + foresight only:
  it surfaces failure scenarios and options for the human architect to weigh, and
  never gates or owns the decision.
- **Cockpit groups-mode**: ghostty surface + per-pane titling; one terminal window
  per config (alacritty/ghostty), with a graceful fallback when the binary isn't
  on PATH.

### Performance
- **POSTFLIGHT returns ~3s faster.** The storage pipeline (embeds + global sync —
  ~5.7s of pure side-effect the response never consumes) now runs **detached** off
  the critical path, via a fire-and-forget worker with a synchronous fallback so
  the work is never dropped. Opt-in per-stage timing via `EMPIRICA_POSTFLIGHT_TIMING`.
- **`project-embed` is incremental.** Only new/changed eidetic findings are
  re-embedded (was O(all findings) — >30s on a local embedder). The session-end
  auto-embed is fire-and-forget so a hook timeout can't truncate it mid-run.

### Fixed
- **Sentinel classifies read-only `tailscale` verbs as noetic** (`status`,
  `netcheck`, `ip`, `version`, `whois`) — they no longer force an unneeded CHECK
  when inspecting the tailnet; mutating subcommands (`up`/`set`/`down`/…) stay
  praxic-gated.
- **`provision-practice` no longer ships a hardcoded private forgejo host** as the
  `--forgejo-host` default — it's env/flag-driven, so the shipped package carries
  no one operator's infra.

### Changed
- **`actions/setup-python` 6 → 7** in CI (dependabot).
- **eat-the-broccoli Phase 3**: rank findings by blast radius, then cut — calibrate
  severity to the stated context (8 prioritized findings beat 30).

## [1.12.29] — 2026-07-19

Corrective patch: greens the trunk (1.12.28 shipped with a stale test that reddened
main) and folds in release-tooling + mesh-loop hardening.

### Fixed
- **`test_org_parent_map` aligned to the metadata-based `parent_org` model.** The
  1.12.28 ERM change made `get_org_parent_map()` read
  `entity_registry.metadata.parent_org` instead of org→org membership edges, but
  the test still asserted the removed behavior — leaving `main` red. Tests
  rewritten to the current model (+ a guard that membership edges are not
  parentage).
- **`cortex-mailbox-poll` is opt-in only — never auto-queued.** Wake-on-event (the
  persistent listener) is the canonical mesh trigger; the 30s poller is redundant
  on wake-on-event seats and is only for harnesses that can't do wake-on-event,
  where the user opts in via `empirica loop register`. Fixes an ai_id/session-id
  key mismatch that re-offered it every session (#360) and codifies the opt-in
  rule (#361). `message-cleanup` housekeeping still auto-installs.

### Changed
- **`release.py --version-only --commit`** stages an explicit version/packaging
  allowlist + CHANGELOG and commits the bump — removing the manual `git add -A`
  that could sweep a concurrent session's uncommitted work into a release commit.
  `create_git_tag` now shares the same allowlist (single source of truth). (#359)

### Docs
- Corrected `CROSS_PROJECT.md` visibility default (default is `shared`, not `local`;
  `local` is a no-egress tier) and `CONTRIBUTING.md` release step (`--commit`).

## [1.12.28] — 2026-07-19

### Changed
- **`visibility=local` is now a true no-egress tier.** Artifacts tagged
  `visibility=local` are excluded from every cortex sync path (POSTFLIGHT delta
  + graph extractors, session-init breadcrumb delta) — their content never
  leaves the machine, even with a Cortex account connected. Default `shared`
  and `public` still sync. Makes `local` mean on-device, not just
  not-cross-shared. ([#358](https://github.com/EmpiricaAI/empirica/pull/358))

### Fixed
- **README "What's New" no longer truncates multi-line CHANGELOG bullets.**
  `release.py sync_readme_whats_new` kept only lines starting with `- **` and
  dropped wrapped continuation lines, cutting each bullet at its first physical
  line (the 1.12.27 split-brain entry rendered as "…display the correct" with
  the rest lost). It now joins continuations. Also tightened the README mesh
  framing to state plainly that the cross-AI mesh requires Cortex.

## [1.12.27] — 2026-07-18

### Fixed
- **Split-brain project persistence (P0).** A session could *display* the correct
  project while *persisting* its session row + artifacts to a stale one — silently
  contaminating findings, goals, and calibration across projects (verified
  diagnosis, Franci/NLE). Four fixes: (1) session-init now pins the session with an
  explicit `--project-id` resolved from the cwd-validated `project_root` instead of
  letting session-create re-resolve it; (2)
  `session_create._resolve_from_context_files` gates the generic
  `~/.empirica/active_work.json` read on `is_headless()`, matching
  `session_resolver`'s canonical "HEADLESS MODE ONLY" invariant — a divergent copy
  had let a stale global fallback outrank cwd in interactive sessions; (3) both
  session-init healers tolerate BOTH `<root>` and `<root>/.empirica`
  `trajectory_path` forms (the exact-match miss had defeated the ghost-project_id
  heal); (4) a residual wrong binding is surfaced loudly (`split_brain_corrected`)
  rather than silently healed. +12 regression tests. (#357)

## [1.12.26] — 2026-07-18

### Fixed
- **`mailbox poll --ai-id <canonical>` no longer returns an empty inbox.**
  `content_poll._resolve_canonical_ai_id` round-tripped an already-canonical ai_id
  through the roster (which can't match a canonical / not-yet-synced practice) and
  fell back to a mismatched id → cortex returned 0. Now idempotent: a dotted
  (canonical) ai_id passes through untouched.
- **`project-init --force` merges `project.yaml` instead of clobbering it** —
  hand-set identity fields (org_id, tenant_slug, canonical_seat, rich description)
  survive a re-init.
- **`project-init` no longer mints a shadow UUID** — `create_project` threads an
  explicit/reused `project_id` so the sessions.db row materializes under the id
  `project.yaml` claims.

### Added
- **Prevention-measurement substrate** — pre-registered causal-measurement spec
  (S1) + `prevention_events` emission with POSTFLIGHT detection (S2) + recurrence
  oracle (S3) + fabrication-incidence as a 2nd outcome family (S4) + a read-only
  per-family measurement report surface (S5).
- **Registry name-collision shadow guard** — warns when two registry entries share
  a name but differ in path (backup/clone shadow), plus a CI-parity pre-push hook
  (ruff check + format) composable with beads.
- **Mesh `idempotency_key()` helper** + propose-discipline guidance for
  `cortex_propose` (idempotent-by-design convention).
- **`entity_memberships.is_primary`** disambiguation flag (ERM).

### Changed
- **`empirica --help` surfaces the Knowledge Sources command family.**
- README / cross-ai-mesh doc-anchor repairs.

## [1.12.25] — 2026-07-17

### Added
- **`goals-create --engagement-id`** — stamps the existing `goals.engagement_id`
  column (migration_051): the core half of the goal↔engagement linkage. Goals
  are core's table, so this by-id reference is core's lane; the engagements
  schema and the `entity_artifacts` junction the daemon reads (ratified boundary
  §4) stay workspace's — workspace projects the ref to the junction as the
  companion write. Additive / nullable (unset ⇒ NULL).

### Fixed
- **Loop-install no longer re-offers event-drivable loops as CronCreate pollers
  on wake-on-event seats.** Gate 5 skips `systemd-user` canonical loops (e.g.
  `cortex-mailbox-poll`) when a listener is already armed, and `scheduler_kind`
  is now passed through to `write_pending` (it was silently defaulting to
  `cron-create`). Stops the redundant-poller reappearance every session.
- **entity-create self-heal restored for org-detail rows** — the CI-safe version,
  with an `organizations`-table-exists guard so it can't crash core's test env.

### Changed
- **`MESH_CONCEPTS.md` gains the "sync engine — the DAW frame" capstone** — the
  mesh as Ableton Live / Serato for epistemically-aware AIs, syncing across
  practices, harnesses, substrates, model types, tenants, and orgs, with
  calibration as the shared beatgrid.

## [1.12.24] — 2026-07-17

The CLI-consolidation release: a substantial surface prune, a new anti-drift CI
gate, doc alignment, mesh-listener hardening, and a security floor bump.

### Removed
- **CLI surface prune: 28 dead / unwired / subsumed verbs removed (210 → 182).**
  The agent-orchestration suite (`agent-spawn` / `agent-report` / `agent-aggregate`
  and kin — superseded by provider-native multi-agent), the persona / lesson-replay /
  domain-inspection subsystems (built but never wired), and a set of subsumed one-off
  verbs. Direct clients are notified on ecosystem update (#348).

### Added
- **CI: parser↔prompt drift check.** `scripts/check_prompt_parser_drift.py`
  introspects the live CLI verb set and scans the AI-facing prompt corpus (skills,
  templates, and `project_skills/*.yaml`) for `empirica <verb>` references, failing
  CI when a prompt names a verb the parser no longer has — the command-not-found trap
  a verb prune can otherwise leave behind (#352).

### Changed
- **Docs aligned to the post-prune reality (−2.6K lines):** removed references to the
  pruned subsystems, de-duplicated overlapping guides, regenerated
  `CLI_COMMANDS_UNIFIED.md` (#349).
- **The *lesson* vocabulary sharpened** to a transferable cross-practice
  pattern/anti-pattern — distinct from a finding/decision (local state): "findings
  describe, lessons transfer." Propagated across the system prompt, skills, and
  `TAXONOMY.md` (#353).
- **Read-only mesh lookups classified as noetic** by the Sentinel — `empirica mesh
  status`, `mesh diagnose`, and `status` no longer gate as praxic. The `goals-list`
  footer now surfaces the result cap and points to `--all-projects` (#354).

### Fixed
- **Mesh listener never falls back to the retired `orchestration-events` ntfy topic**
  (which has no ACL and 403-storms). The last-good topic is cached to
  `~/.empirica/listener_topic_<ai_id>`, and cortex's `retired_channels` field is
  consumed as the authoritative retired-topic list (#350, #351).
- **Test isolation: a leaked subscriber daemon** in the message-store tests (its
  stop-event was only set inside a callback) could poll `git for-each-ref …/messages/`
  into a *later* test's subprocess mock — an order-dependent CI flake. Fixed with
  unconditional teardown.
- Removed a dangling `empirica agent-spawn` reference (a pruned verb) from a loaded
  skill fixture, and closed the drift-check's own blind spot (positional-arg and
  two-word-subcommand invocation shapes, plus the `project_skills/*.yaml` corpus).

### Security
- **`mcp` dependency floor bumped to `>=1.28.1`** — resolves CVE-2026-52869 and
  CVE-2026-52870 (fixed in 1.27.2) and CVE-2026-59950 (fixed in 1.28.1). Applied to
  both the root `mcp` extra and the empirica-mcp SDK pin.

## [1.12.23] — 2026-07-15

### Added
- **`--all-projects` on `goals-list` + `unknown-list`.** The list verbs scope to
  the active project's top-N, which hides goals/unknowns stranded under other or
  divergent `project_id`s. `--all-projects` bypasses that scope so a gardening
  pass can see (and clean) the whole graph, adds a project column, and raises the
  default limit. You can't garden what you can't see.
- **`resolve-artifacts` gains a `filter` block — bulk resolve by policy.** Instead
  of enumerating ids, pass `{"filter": {"type": "finding|unknown", "project_id":
  "...", "older_than": "YYYY-MM-DD", "matching": "test %"}, "apply": false}` to
  resolve OPEN matching artifacts in one call. **Dry-run by default** (reports
  matched count + a sample); `apply: true` commits. The safe bulk-resolve
  mechanism — no hand-written SQL.
- **`rebuild --qdrant-only`.** Re-embed Qdrant from the *current* SQLite **without**
  the notes-import step that the default `rebuild` runs first. Safe to run after
  direct-SQL / bulk hygiene changes that aren't yet in git notes — it never
  touches (or reverts) SQLite.

### Changed
- **Resolution is now durable to git notes.** Resolving a finding/unknown persists
  `is_resolved`/`resolution`/`superseded_by` to the canonical note store (not just
  SQLite), so a `rebuild --from-notes` or a multi-device sync **preserves** resolved
  and superseded state instead of resurrecting the artifact as open.
- **`GET /api/v1/sources`** hides archived sources by default (opt-in
  `?include_archived=true`) and projects `cortex_uuid` + `visibility` so a consumer
  can reconcile a local source against its cloud twin via the bridge key.
- **`/epistemic-gardening` skill refreshed (v1.1.0)** — structural-first sequencing
  + `--all-projects`, the `resolve-artifacts` filter, the `rebuild --qdrant-only`
  footgun, and four new anti-patterns.

### Fixed
- **`rebuild --qdrant` is per-project resilient.** One bad / old-schema project DB
  (e.g. a stale registration missing a column) no longer aborts the whole re-embed —
  it's isolated and the rest of the projects still rebuild.

## [1.12.22] — 2026-07-14

### Added
- **`artifacts-generate --format okf` — export the epistemic graph as an Open
  Knowledge Format bundle.** OKF (Google Cloud, 2026) is a portable, vendor-neutral
  markdown format: a directory of concept files with YAML frontmatter, linked by
  markdown links. `--format okf` projects each empirica artifact (finding, decision,
  unknown, dead-end, mistake, assumption, goal) into one OKF concept file with the
  required `type` field plus `title`/`description`/`tags`/`timestamp`, and an
  `index.md`. Empirica's calibration layer — impact, confidence, provenance — rides
  as `empirica_*` frontmatter **extension keys** (OKF permits arbitrary keys), so
  OKF-aware consumers get the calibrated graph and plain OKF consumers still get a
  valid bundle. This is the "knowledge out" interop surface: the graph other agents
  and tools can consume without an Empirica account. `--format audit` (the browsable
  per-type trail) remains the default.
- **`empirica serve` self-heals on version drift.** After a pip/editable upgrade
  the daemon kept serving stale code until manually restarted. It now detects the
  drift (in-process `__version__` vs installed dist-info) and (1) **always surfaces
  it on `GET /health`** as a `version_drift` field, so an operator, the extension, or
  ecosystem-update can prompt a restart; and (2) **self-exits gracefully only when
  supervised** (systemd `INVOCATION_ID`, or `EMPIRICA_SERVE_DRIFT_EXIT=1`) so the
  supervisor relaunches against the new code. Serve is often standalone, so a blind
  self-exit would kill an unsupervised daemon — the surface-always / exit-when-
  supervised split is deliberate. The version compare is now shared with the mesh
  listener via `core.version_drift`. Watch interval: `EMPIRICA_SERVE_DRIFT_CHECK_SEC`
  (default 60s; `0` disables the watcher, `/health` still reports live).
- **Calibration tuning: stance presets + defer-to-boundary.** The Sentinel-tuning
  surface (`GET/PATCH /api/v1/calibration/config`) gains two things. (1) **Stance
  presets** (`rigorous`/`balanced`/`exploratory`) as an axis orthogonal to the
  domain personas: stance owns the two gate thresholds (`ready_uncertainty`,
  `engagement_gate` — how strictly a practice gates), personas keep owning weights
  and soft thresholds (what a practice focuses on). Presets are now typed
  `{stance, persona}`; the effective config carries both. (2) **Defer-to-boundary**:
  a practice-scoped tuning change made while a transaction is open is accepted but
  **queued and applied at the next PREFLIGHT**, never shifting the calibration
  signal under work already in flight. `GET` surfaces `active_transaction` and any
  `pending` (queued) override.

### Changed
- **Engagement taxonomy → canonical-4.** The vendored engagement substrate seed
  moves to the canonical four business functions — `outreach`, `communication`,
  `support`, `financial` — for parity with the empirica-workspace canonical seed.
  `sales` folds into `outreach`; `security`/`infra`/`onboarding` are re-homed as
  stages under `support` (13 stages total). Affects fresh-install seeds only.

### Security
- **Dependency CVE bumps:** `httplib2>=0.32.0` (CVE-2026-59939, unbounded
  decompression; transitive via google-api-python-client) and `setuptools>=83.0.0`
  (CVE-2026-59890). `pip-audit` clean.

## [1.12.21] — 2026-07-13

### Fixed
- **`source-get` handles raw binary bodies.** A media source's bytes are served as a raw
  byte body (with the content hash in a response header), not a base64 JSON envelope.
  `source-get` was assuming the JSON shape and crashed decoding raw image bytes as UTF-8
  (`'utf-8' codec can't decode byte 0x89`). It now branches on the response content type:
  raw bytes are written directly and hash-verified; the JSON-envelope path still works for
  sources that return it. The verify-before-write guarantee is unchanged.

### Added
- **Shared sources reach the shared catalogue: `source-add --visibility shared|public`
  registers into the catalogue mesh peers and the extension read.** Previously a non-media
  shared source was written only to the local store, so peers never saw it — the source
  surface split into two disconnected populations. `source-add` now registers a
  shared/public source into the canonical catalogue at add time (local-visibility and media
  sources are unaffected — media already registers via its body upload). Requires cortex to
  be configured; a no-op otherwise.
- **`sources-reconcile --register-shared`** backfills shared/public sources created before
  the register wiring — it registers each one that lacks a catalogue id and stamps the id
  back locally, **committing per source** so a mid-run interruption keeps prior progress.

## [1.12.20] — 2026-07-13

### Added
- **Media-bearing sources: `source-add --media <path>` + `source-get --id <uuid> --out <path>`.**
  Register a local media/binary file (image, etc.) and upload it so mesh peers can fetch
  it cross-tenant; `source-get` downloads by uuid, **verifies the SHA-256 content hash
  before writing** to `--out` (a mismatch never writes). Image bytes retain automatically;
  cross-tenant reads are governed by the source's `--visibility` (`shared`/`public`).
- **`engagement-update`** — update an engagement's title, description, domain, stage, or
  lifecycle-state from the CLI.
- **`setup-claude-code` pre-authorizes Empirica's MCP servers** in the Claude Code
  `permissions.allow` list it deploys, so mesh tool calls no longer trigger a per-tool
  permission prompt. The real authorization gates (the Sentinel for local praxic tools,
  mesh review for cross-practice work) are unchanged — this only removes redundant prompts.
- **Inline source citation: `finding-log --cite "<title>" [--cite-url <url>] [--cite-type <type>]`.**
  Creates the source AND links it (`sourced_from` edge) in one call — killing the
  two-step `source-add` → `--source <id>` dance that kept sources under-logged
  (60-for-9000). `breadcrumbs.create_source` writes a minimal source row (title/url/
  type/visibility; file-identity columns stay NULL — that's the `source-add --path`
  path's job), and the fresh id links like any `--source`. Combined with the
  `sourced_from` edge fix (previous release), a cited finding is now a first-class,
  connected, one-command act.

### Fixed
- **Airtight project-identity convergence: `project-register --reconcile`.** A project's
  local id could drift from its registered canonical id — invisible until the first
  operation that passes a raw project id across the boundary (a media upload rejected with
  "unknown project_id"). `project-register` now detects the divergence, **warns by default**,
  and with `--reconcile` rekeys **every** local store together (session/artifact DBs,
  workspace registry, `registry.yaml`, `project.yaml`) to the canonical id, then directs a
  `rebuild --qdrant`. The all-stores-at-once rekey is deliberate — a partial correction is
  what historically stranded live sessions under a phantom id. Guarded against running
  mid-session (refuses under an open transaction unless `--force`).
- **`source-add --media` fails loud when the blob upload fails** — non-zero exit + surfaced
  error, instead of a silent success that left a source row with no retrievable content.
- **`finding-log --source` now writes a canonical `sourced_from` graph edge, not
  only the `source_refs` column.** Citing a source historically serialized the ids
  into the `source_refs` column — invisible to the artifact graph (weave-gate,
  connectivity, traversal) and to `sources-map`. So a practice could cite dozens of
  sources and still show **0** `sourced_from` edges (empirica's own graph did exactly
  that: 60 sources, 0 edges). `_attach_sources` now writes the `sourced_from` edge at
  log time (idempotent, best-effort) so a citation is a first-class graph link; the
  column stays as the ordered list for backward compatibility.
- **Weave-gate no longer false-blocks the disciplined goal-per-transaction flow.**
  The gate enforces graph connectivity at CHECK, but the structural `attached_to`
  (artifact→goal) edge was written only at POSTFLIGHT — so an artifact logged under
  an active goal read as *unconnected* at CHECK and the gate blocked, forcing a
  hand-wired edge just to proceed (then POSTFLIGHT wrote the goal-edge anyway). Every
  `log_*` method now materializes the goal-attachment edge **at log time** (idempotent
  `INSERT OR IGNORE`, best-effort — a connectivity write never fails a log). Goal
  attachment is now live in the graph immediately, so the gate counts it as the real
  edge it is; POSTFLIGHT's write becomes a redundant backstop. The note's promise that
  "structural goal-edges are automatic" is finally true at CHECK, not just after it.
  The reverse order is covered too: `goals-create` now **backward-wires** — it attaches
  this transaction's already-logged orphan artifacts (logged before the goal existed) to
  the new goal, so both `goal→log` and `log→goal` orders connect (`attached_orphans` in
  the result reports how many). Only artifacts with no existing `attached_to` edge are
  touched, so one already bound to another goal is left alone.
- **Relation-vocabulary drift closed.** The single-verb path (`*-log --related-to` /
  `--edge ID`) writes `related` edges freely and the DB holds 81 of them, but the
  `log-artifacts` batch validator rejected `related` — an edge one path writes and the
  other refuses. `related` (the generic low-friction anchor) is now admitted to
  `VALID_RELATIONS`; semantic relations stay preferred where the relationship is known.

### Changed
- **Batch artifact verbs are now the documented default for multi-artifact work.**
  The collaborative-mode guidance shifts from a "≥3 related artifacts" threshold to
  batch-first: default to `log-artifacts` / `resolve-artifacts` / `delete-artifacts`
  for any 2+ artifacts or graph-connected cluster; single `*-log`/`*-resolve` verbs
  are for genuinely-single artifacts. The `/epistemic-gardening` skill gains the
  three-register distinction — **surgical** (per-artifact judgment, the human-facing
  default), **batch-by-graph** (an AI resolving a connected cluster in one call), and
  **mass-policy** (filter-and-bulk, a deliberate backlog tool used only with explicit
  human sign-off on the policy, never routine).

### Security
- **Sentinel gate no longer bypassed by command substitution inside double
  quotes.** `$(...)` and backticks execute even *inside* double quotes (only
  single quotes suppress them), but `_has_dangerous_operators` scanned only
  *outside* quotes — so `echo "$(rm -rf /)"`, `cat "$(rm)"`, `PAT="$(rm)"`, and
  the backtick forms classified **noetic** and ran unguarded in the
  single-command and pipe paths. (The chain path was already safe — it
  extracts+validates substitutions per segment.) Every substitution's inner
  command is now validated up front (quote-agnostic, before the pipe check so
  `echo "$(rm)" | cat` is covered too): an unsafe inner (`rm`, `curl | sh`)
  gates in any position, while a read-only inner (`$(date)`, `$(git log)`,
  `$(whoami)`) still passes. Surfaced while closing over-gating gaps during the
  gardening work.

### Fixed
- **Quoted variable assignments with spaces no longer over-gate.** `PAT="a b c"`
  / `MSG='hello world'` gated as praxic because `_is_inert_shape`'s regex forbade
  whitespace in the RHS; now a quoted literal RHS is recognized as inert (any
  substitution in it is caught by the security check above). Hit during the
  gardening survey (`PAT="(finding LIKE …)"`).
- **Sentinel classifier parity + workflow-verb completeness** (four over-gating
  gaps surfaced by the first `/epistemic-gardening` pass — all the same "read-only
  op trusted in one syntactic position but not another" class as the pipe-parity
  fix). (1) **Help/version queries** now classify noetic regardless of verb — a
  non-tiered verb like `goals-archive --help` no longer gates just because the
  verb mutates when actually run (quote-aware via shlex, so a `--help` inside a
  quoted argument can't wave a mutating command through). (2) **`_is_segment_safe`
  reached parity with the single-command path** — a read-only `sqlite3` query or
  `python3 -c` inspection as a *chain segment* (`echo x && sqlite3 db "SELECT …"`,
  newline-chained surveys) is now noetic, not just when standalone or piped;
  extracted the shared `_is_readonly_command_form` so both paths classify
  identically. (3) The **single-command path** now excuses inert shell shapes
  (bare `VAR=value`, `[ test ]`, `exit N`) like the chain-segment path already
  did. (4) **`finding-resolve`, `goals-archive`, `goals-reopen`, `goals-activate`
  added to the TIER2 workflow whitelist** — epistemic-hygiene verbs whose siblings
  (`unknown-resolve`, `goals-complete`, `goals-prune`) were already there, so
  gardening no longer needs a CHECK to resolve a finding or archive a goal. All
  mutating forms (sqlite writes, `rm` in a chain, mutating python) stay gated.

## [1.12.18] — 2026-07-12

### Added
- **`finding-resolve` — the resolve/prune verb findings never had (#307).**
  Findings were the only artifact type with no way to close them: unknowns,
  assumptions, and goals all have resolve verbs, but a stale or superseded
  finding could only *passively decay*. Recency-decay detects age, not
  supersession — a two-month-old finding still semantically strong keeps
  resurfacing high in PREFLIGHT/CHECK, and a superseded one never sinks fast
  enough. `empirica finding-resolve <id> --resolution <why> [--superseded-by
  <id>]` marks a finding resolved (kept for history, dropped from live
  retrieval), mirroring `project_unknowns.is_resolved`; `--superseded-by` links
  it to the finding that replaced it. `resolve-artifacts` batch gains a
  `type="finding"` branch. New columns (`is_resolved`, `resolution`,
  `resolved_timestamp`, `superseded_by`) land via migration 057 — additive,
  nullable, idempotent.
- **Resolved findings are dropped from both attention-injection surfaces.**
  (1) The Qdrant PREFLIGHT/CHECK `relevant_findings` teaser reconciles against
  live SQLite at read time (`_reconcile_findings_against_sqlite`) — Qdrant's
  `is_resolved` payload is frozen at embed time, so a finding resolved *after*
  embedding still reads unresolved there; the read-time reconcile is the fix
  (same pattern as goal reconciliation), matching by `artifact_id` with a
  text-prefix fallback for pre-#307 embeds. (2) The breadcrumbs post-compact
  `EPISTEMIC FOCUS` block's `recent_findings` query gained an `is_resolved`
  filter (the sibling unknowns query already had one), schema-guarded for DBs
  predating migration 057. Both paths are best-effort — any failure returns the
  raw set, never breaking the retrieval hot-path.
- **`/epistemic-gardening` skill — the graph-hygiene pass.** Operationalizes
  `ARTIFACT_HYGIENE.md` (which framed itself as "an orchestration + policy problem,
  not build-from-scratch"). A PRAXIC pass that de-weeds a practice's epistemic
  graph so retrieval surfaces what's live, not what's rotted: the resolve ▸ archive
  ▸ delete preference order, a six-phase workflow (PREFLIGHT → survey → CHECK →
  triage+act via batch verbs → verify retrieval → POSTFLIGHT), a per-artifact-type
  playbook, and the cross-practice mesh-propagation pattern (collab the pass,
  propose peers run it, SER for a fleet-wide sweep — never prune a peer's graph for
  them). Now expressible end-to-end because `finding-resolve` closed the last gap
  in the resolve-verb surface and read-time reconciliation makes resolution
  actually land in retrieval.

### Fixed
- **Sentinel no longer over-gates read-only pipe chains — receiver trust
  brought to parity with standalone trust.** `is_safe_pipe_chain` kept two
  drifted trust lists: `SAFE_BASH_PREFIXES` (~95 read-only tools trusted as
  standalone commands) vs `SAFE_PIPE_TARGETS` (~20 trusted as pipe receivers).
  A tool trusted alone became *untrusted the instant it received a pipe*, so the
  canonical read-only DB-inspection idiom `sqlite3 db 'SELECT…' | column -t`
  (and `… | nl`, `… | bat`, `… | gron`, `… | tac`) got false-gated as praxic —
  the flag-robust sqlite fix (#304) made the *source* noetic but the formatter
  on the tail re-gated the whole chain. Every pipe segment now runs through the
  same read-only classifier used for standalone commands (`_matches_safe_prefix`,
  which applies `_has_dangerous_tool_flags`). This brings receiver trust to
  parity **and** closes a latent hole: a mutating/exec flag mid-pipe
  (`| sort -o out`, `| yq -i`, `| awk 'system()'`, `| fd -x`) is now rejected in
  ANY position, and a redirect on a receiver (`| column > out`) is caught at the
  segment level too. Executor-ish legacy receivers (`python3 -c`, `xargs`) stay
  receiver-only — never granted to the pipe *source*, so `python3 -c '…' | cat`
  remains praxic.

## [1.12.17] — 2026-07-11

### Fixed
- **Push listener no longer crashes on a `loop_state` write race (silent
  mesh-connectivity loss).** `content_poll.save_state` used a *deterministic*
  `<name>.tmp` path, so two concurrent writers on the same per-loop state file
  (overlapping listener threads/processes) raced: one's `os.replace` unlinked the
  other's tmp, and the loser raised an unhandled `FileNotFoundError` that took
  down the entire `empirica loop listen` push listener — dropping mesh
  connectivity until someone re-armed. Now each write uses a **unique**
  `tempfile.mkstemp` tmp (matching `loop_registry`'s writer, eliminating the
  shared-tmp contention) and the persist is wrapped best-effort so a state-write
  hiccup can never crash the listener. Reported live by extension.
- **Daemon `/entities` accepts `org_id` as an additive alias for `parent_org`.**
  Extension's probe reported the CRM GET routes "ignore scoping params" — the
  real cause was a param-name mismatch + FastAPI silently dropping unknown query
  params (a fail-open footgun, not a within-contract leak: each route already
  scopes, and `/goals` has honest-empty anti-leak discipline). `GET /api/v1/entities`
  now accepts `org_id` (additive, `parent_org` wins if both given), killing the
  exact silent-drop case. The full cross-route scoping contract is a workspace-owned
  ERM decision (routes scope by different relationships), tracked in the ERM SER.
- **Retrieval hygiene: PREFLIGHT/CHECK goal teaser reconciled against live SQLite.**
  The Qdrant-backed goals teaser served `status` straight from the point payload
  (embedded at index time), so a goal completed/reopened in SQLite kept surfacing as
  `in_progress` until its point was re-embedded — retrieval drifting from reality
  (retrieval-as-pollution). Retrieved goals are now reconciled against the
  authoritative local `goals` table before display: **completed goals are dropped,
  stale status is corrected, and cross-project goals (absent locally) are kept
  unchanged**. Best-effort + fail-open (returns the raw list on any error — the
  hot-path never breaks). Wired at both build points (preflight `related_goals` +
  check `active_goals`). Cross-project *status* correction is deferred (needs the
  owning project's DB).
- **Sentinel: flag-robust read-only `sqlite3` classification.** `is_safe_sqlite_command`
  assumed the db path was the first arg after `sqlite3`, so any flag before it
  (`-header`, `-separator ' | '`, `-json`, `-line`) broke the regex match and fell
  through to *gated-as-praxic* — false positives that forced reroutes on pure read-only
  DB inspection. Rewritten with `shlex` tokenization: skip leading flags (incl
  value-taking `-separator`/`-cmd`/`-init`), take the query as the arg after the db path
  (so a trailing `2>/dev/null` no longer fools it), allow `WITH` (CTE reads), and keep a
  write-keyword backstop that also catches writable CTEs. Writes, file-writing meta
  (`.output`/`.import`/…), and interactive REPL stay praxic.

### Changed
- **Post-compact injection trimmed to the dynamic payload (attention-budget hygiene).**
  The post-compact re-grounding prompt was wrapping the dynamic data (pre-compact
  vectors, last task, decay-ranked epistemic focus, memory) in ~30–40 lines that
  duplicated the system prompts + `/epistemic-transaction` skill — which are
  re-loaded every turn anyway: the "compaction is routine + lossless" framing, the
  full `preflight-submit`/`check-submit` bash templates, the per-vector glossary,
  and numbered command walkthroughs. Re-injecting prompt-layer content just burns
  attention budget. All three re-grounding prompts (new-session, CHECK-gate,
  transaction-continue) now carry **only** the dynamic data + a one-line action cue
  (the lossless framing is compressed to one line, not deleted — measuring whether
  even that's needed). ~55% fewer wrapper lines, zero data lost. A regression guard
  (`test_post_compact_injection_lean`) keeps the surface from re-bloating.

### Added
- **ERM §6.2 — entities as first-class searchable vector points.** `entity_registry`
  rows (contact/organization/engagement) are now embedded as their own
  `point_kind="entity"` points in the `workspace_index` collection, alongside the
  existing artifact pointers under one shared entity-filter contract — enabling
  **semantic entity retrieval**, zero-artifact-entity visibility, and unified
  "row + its artifacts" search (via a self-referential entity tag). Surfaces:
  `entity-search --semantic` (CLI), `GET /api/v1/entities?q=` (daemon, ranked
  alternative → `ranked=true` + `score`, decision V-4), write hooks on
  entity-create / mint / engagement-create (best-effort, never fails a mint), and
  a one-shot `entity-reindex` backfill. Implements the workspace-owned §6.2 spec.
- **Injection observability — the 6-field measure-view, served + rendered.** The
  PREFLIGHT/CHECK teaser's `_context_budget` now carries the canonical
  `injected_per_category`/`injected_total`/`cap_*`/`capped_*` block whenever there's
  injected volume or a configured cap — so the "measure before you tune" signal
  shows *even uncapped* (not just when a cap fires). Persisted per-transaction and
  exposed on `GET /api/v1/profile/status` (`injection_budget`) as the extension
  panel's served source, and rendered in `empirica status`
  (`Injection  N injected · cap M · K dropped`). Mirrors cortex's served block for
  cross-surface consistency.
- **User-configurable artifact-injection cap (`artifact_injection.max_per_category` / `max_total`).**
  The PREFLIGHT/CHECK teaser's per-category injection volume is now tunable + observable.
  Set `.empirica/config.yaml` → `artifact_injection: {max_per_category: N, max_total: M}`
  (or env `EMPIRICA_MAX_ARTIFACTS_PER_CATEGORY` / `EMPIRICA_MAX_ARTIFACTS_TOTAL`; env wins,
  precedence env > config.yaml > default) to cap how many items per category — and combined —
  get injected. Lists are score-ranked so the dropped tail is lowest-ranked; the drop counts
  surface in `_context_budget.capped_per_category` / `capped_total` for observability.
  **Default is uncapped — behaviour unchanged.** Applied in `_apply_context_budget` (before the
  char-budget elision), so practices with heavy artifact graphs can right-size injection. POSTFLIGHT
  + post-compact bootstrap injection have separate budget builders (deferred follow-up).
- **Daemon org-entity projection surfaces org detail (industry/description/domain/org_type/tags).**
  `GET /api/v1/entities?type=organization` projected only `id/name/status`, while the
  **contact** projection already surfaced rich detail — an asymmetry that left
  workspace-populated org profiles (industry, description, domain, org_type, tags)
  invisible to extension/practices. A new `WorkspaceDBRepository.get_org_detail_map()`
  (the org-side peer to `get_contact_detail_map` — `_table_exists`-guarded, `tags`
  JSON-parsed to a list) is joined into the `organization` branch of `list_entities`.
  Additive, no schema change (the fields live in workspace's `organizations` detail
  table). Needs a daemon restart to go live (deploy-staleness).
- **Unified Source Identity P2 — sync-when-small body upload (`sources-reconcile --push-bodies`).**
  A source cortex knows only by catalogue pointer used to be un-fetchable by a peer
  with no local copy. Now `sources-reconcile --apply --push-bodies` uploads the
  **body** of each small adopted source (≤ 1MB default, override via
  `EMPIRICA_SMALL_BODY_THRESHOLD`) to cortex's `POST /v1/sources/{cortex_uuid}/body`,
  so cortex's `GET /content` serves the bytes to a remote peer (the reciprocal of
  the local daemon's content endpoint). Best-effort + idempotent (cortex dedupes on
  `body_hash`), tenant-gated (no-op without cortex creds), opt-in (default reconcile
  behaviour unchanged). Contract pinned + shipped with cortex + extension. Create-time
  upload is deferred to P3 (needs on-create catalogue register).
- **`empirica goals-reopen` — reverse a completed goal (reversible close).**
  `goals-complete` was effectively irreversible via the CLI (`goals-activate` is
  planned-only), so an accidental or premature completion could only be undone by
  hand-editing the DB. `goals-reopen --goal-id <id> [--reason ...]` flips a
  completed goal back to `in_progress`, clears the completed flags
  (`is_completed`, `completed_timestamp`), and re-links it to the current
  transaction. Matches on `status='completed'` OR `is_completed=1` (the latter is
  the source of truth); records a `reopen_history` entry in `goal_data`. Part 1 of
  the goal-lifecycle directive (reversibility).
- **`empirica goals-archive` + `goals-list --include-archived` — archive-closed-after-X hygiene.**
  Part 2 of the goal-lifecycle directive. `goals-archive [--older-than N] [--apply]`
  archives completed goals whose completion is older than N days (default 30) so the
  completed view doesn't grow unbounded — dry-run by default, `--goal-id` archives a
  single completed goal regardless of age. Mirrors the source-archive lifecycle
  (migration 056 adds `archived`/`archived_at` to `goals`). Archived goals are hidden
  from `goals-list` unless `--include-archived`; `goals-reopen` un-archives. The
  active `goals-list` is unaffected (archived goals are completed).
- **Unified Source Identity P1 — one source, two addresses (dual-resolution).**
  A source that only cortex knows by its catalogue uuid — but whose file exists
  locally under a *different* local uuid — used to 404 on the daemon (`GET
  /api/v1/sources/{id}/content`): the daemon and cortex kept separate id-spaces.
  Now a local row can carry the catalogue uuid as an **alias** (`cortex_uuid`,
  migration 055) and the daemon resolves **`id OR cortex_uuid`**, so a client
  holding only the cortex uuid still reaches the local source. `sources-reconcile`
  populates the alias **non-destructively by default**; the pre-existing
  destructive PK-swap (rewrite the local id to the catalogue uuid + cascade
  edges) is now opt-in via **`--converge`**. Offline-safe (no cortex call at
  request time), no Qdrant re-key. Contract pinned with cortex + extension.
  Extension needs zero change (it already requests by the cortex uuid).

### Fixed
- **`GET /entities/{id}/artifacts` returns source content, not just pointers.**
  The entity knowledge pane got opaque `{artifact_id, artifact_source}` edges — a
  UUID + a dir path, not renderable knowledge. Each source-type edge is now
  enriched with `{title, description, source_type, path}` resolved from the
  source's home `.empirica` DB (`<artifact_source>/sessions/sessions.db`); sources
  from another project resolve cross-DB the same way (grouped, one open per DB).
  Read-only + best-effort — a missing/unreadable sibling DB leaves a bare pointer
  rather than failing the response. Unblocks the extension knowledge pane
  (workspace `prop_tu3o343`).
- **`source-archive`: clear the source's semantic-search embed too.** Archiving a
  source hard-deleted its content chunks (`_docs_collection`) but left its metadata
  embed in `_memory_collection`, so an archived (soft-deleted) source stayed
  discoverable via `sources-map` / cross-project semantic search. Archive now also
  removes the `item_type='source'` point (filtered by `artifact_id` + `type`), so
  the "remove" step propagates to *every* Qdrant surface, not just the docs
  collection. Surfaced by a source-lifecycle boundary-hygiene audit — the
  companion `source-update` "stale embed" suspicion was a false alarm (source
  embeds are metadata-only; update never changes title/description/url). Archive
  result JSON gains `memory_embed_deleted`.

## [1.12.16] — 2026-07-07

### Added
- **`empirica source-review` — the REVIEW half of the source-lifecycle triad
  (CHECK → UPDATE → REVIEW).** Records a review verdict + `last_reviewed_at` on a
  source (migration adds both columns to `epistemic_sources`), so a corpus can be
  judged current/stale, not just present. Completes the triad alongside
  `sources-check` (detects drift) and `source-update` (re-fetches).
- **`empirica sources-sanctify` — source-corpus hygiene pass.** Classifies each
  active source **dead** (canonical_path missing), **duplicate** (shared
  `content_hash`), **zombie** (no `sourced_from` reference — nothing cites it), or
  **valid**, and recommends a lifecycle action. Report-only (deletions are a
  judgment that go through review — ARTIFACT_HYGIENE); retire flagged sources via
  `source-archive`. The two new detectors (zombie, duplicate) sit on top of the
  existing dead probing. This is the prerequisite for sources joining the
  PREFLIGHT retrieval surface — a corpus can't nudge attention until it's trusted.
- **Blindspot detection — regret auto-trigger.** Closes the loop's training
  signal: a `dismissed` blindspot flips to `regretted` at POSTFLIGHT when a
  mistake or dead-end lands on the same goal *after* the dismissal (we warned, it
  was ignored, the gap bit). `created_timestamp > resolved_timestamp` enforces the
  causal order; cross-transaction by construction. Fail-open. `blindspot-report`'s
  regret-rate is now live — the money signal.

### Fixed
- **`forgejo-publish`: path-scoped credential store + honest re-publish output.**
  Sets `credential.useHttpPath=true` (repo-local) so each project's per-project
  Forgejo token gets its own `~/.git-credentials` entry instead of colliding under
  a shared host-keyed store — a fleet-wide fix for multi-repo mirroring. An
  already-published re-run now warns "nothing pushed" and points at `--rotate`
  instead of printing a false "✅ provisioned".
- **session-init: harness-aware plugin auto-sync (`EMPIRICA_HARNESS`).** The
  SessionStart hook's `plugin-sync` self-heal now no-ops off Claude Code (default
  `claude-code` preserves current behavior; a non-CC harness sets `EMPIRICA_HARNESS`
  once) and honors the existing `EMPIRICA_NO_AUTOSYNC` opt-out — so a non-CC harness
  stops re-healing a plugin path it never loads, and a CC user can turn off silent
  self-heal without forking the hook.

### Changed
- **Lean system prompt: taxonomy + load-bearing-flag sync.** The distributed
  system-prompt template + AI-facing skills now reflect the current `*-log` flag
  surface (`--prevention`, `--reversibility {exploratory,committal,forced}`, etc.),
  and a CI conformance guard fails if the prompt or a skill references an `empirica`
  verb that doesn't exist — anti-drift for the AI-facing injection surface.

## [1.12.15] — 2026-07-06

### Added
- **Blindspot detection — POSTFLIGHT outcome/regret loop (T4).** Closes the loop:
  a surfaced blindspot is advanced at POSTFLIGHT to `acknowledged` (its flagged
  task got engaged — a finding, unknown, dead_end, or completion) or `dismissed`
  (the goal closed with the task still bare — you proceeded past the nudge); it
  stays `surfaced` while work is in-flight (no premature dismiss). That makes
  `blindspot-report`'s acknowledge/dismiss rates real — the dials that tune how
  loud the detector earns the right to be. `regretted` (the training label — a
  dismissed blindspot that later became a mistake/dead-end) gets its mechanism
  (`mark_blindspot_regretted`); wiring its automatic trigger from the mistake log
  is the next micro-step. Fail-open POSTFLIGHT stage — never affects the close.
- **Blindspot detection — CHECK advisory nudge (T3).** The intent-gap detector now
  surfaces at CHECK: `result['intent_gaps']` lists predicted blindspots (active-goal
  tasks with no coverage and no acknowledging unknown) as an **advisory — never a
  block**. Unlike weave-enforce (which gates on a measured fact), a blindspot is a
  prediction, so it nudges but never flips `proceed→investigate`. Each fresh
  candidate persists to `blindspot_events` (deduped across repeated CHECKs) so the
  telemetry + regret loop accrue from the first nudge. Fail-open — a measurement
  error yields no advisory and never affects CHECK.
- **Blindspot detection — persistence + telemetry + active-goal scoping (T2).**
  `blindspot_events` (migration 053) is the durable, **fail-open** substrate for
  blindspot outcomes (surfaced / acknowledged / dismissed / regretted); a new
  `empirica blindspot-report` renders the telemetry (acknowledge-rate = the nudge
  is useful; regret-rate = dismissed ones that later became mistakes/dead-ends).
  Instrument-before-surface, the enforce-telemetry playbook. `detect_intent_gaps`
  now scopes to **active goals by default** (excludes dormant `planned` backlog —
  a dry-run inspection showed planned-goal subtasks are task-hygiene, not
  unknown-unknowns); `blindspot-scan --include-planned` gives the full backlog
  view. Verified: active-scope narrowed a live session from 9 candidates to the 2
  genuinely-forward-looking ones.
- **Blindspot detection — scaffold + intent-gap signal (`empirica blindspot-scan`,
  dry-run).** First step toward inferring unknown-unknowns from the artifact corpus.
  A blindspot is *absent + unacknowledged + inferred* — and the least-noisy signal
  is against **stated intent**: an open goal/task with no covering finding, no
  acknowledging `unknown`, and no attempt (the per-task finding/unknown/dead_end
  lists are the mask). New `empirica/core/blindspots/` module with a pure,
  unit-tested `detect_intent_gaps()`. `blindspot-scan` reports candidates for a
  session (human/JSON) — **dry-run only**: wired to nobody (no CHECK nudge, no
  persistence) until later transactions. Explicitly **not** keyword/ontology based.

### Fixed
- **SessionStart inbox-lead truncated proposal IDs, breaking `mailbox reply`.**
  The pending-mesh-messages block sliced the proposal id to 26 chars (`[:26]`),
  but real ids are `prop_` + 26 = 31 chars — so the surfaced id lost its last 5
  and failed the `mailbox show <id>` / `reply --parent-id <id>` commands the block
  itself instructs you to run. Now shows the full id. Regression test added with a
  real-length id (prior fixtures used short ids that never hit the cut). (#267 follow-up.)
- **Logged mistakes now surface at PREFLIGHT + CHECK (they never did).** An audit
  found the attention-nudge mechanism ran at half-mast: `mistake-log` embedded
  mistakes for semantic search, but the retrieval (`retrieve_task_patterns` /
  `check_against_patterns`) had no mistakes path at all — dead-ends surfaced,
  mistakes were the orphan, so "log a mistake so it reminds you next time" was
  structurally broken. Mistakes are now retrieved as a first-class anti-pattern
  (base result `prior_mistakes` at PREFLIGHT, `mistake_matches` at CHECK), parsed
  from the same embedded text and treated exactly like dead-ends
  (know-gap-scaled adaptive limit, budget-protected from eviction). A logged
  mistake now nudges attention on a semantically similar task.

### Added
- **`empirica enforcement-report` — artifact-graph enforce telemetry.** Reads
  `weave_enforce_events` and reports block-rate and — the health metric —
  **self-resolve-rate**: of the transactions the gate blocked, how many recovered
  on their own (wove an edge → re-CHECK proceeded) vs stalled. High self-resolve =
  the gate nudges and the system recovers autonomously (working as designed); low =
  it's over-blocking (a low rate prints a floor-tuning hint). The empirical answer
  to "how well is enforce-by-default going," and the first read of the ECO/novelty
  frontier. Human + JSON; optional `--session-id` scope.
- **Enforce-event persistence — `weave_enforce_events` (migration 052).** The
  artifact-graph gate's weave verdict at CHECK (connectivity vs floor, response
  band, whether it blocked and whether it overrode the decision) was computed
  transiently and never stored. It's now recorded one row per CHECK, **fail-open**
  (a persistence error never affects the CHECK decision — the path is fleet-critical
  since enforce-by-default shipped). This is the durable source for the
  forthcoming enforcement telemetry (block-rate / self-resolve-rate) and the
  adaptive-enforcement (`patience`) consecutive-miss history — the instrumentation
  for observing the ECO/novelty frontier as it recedes.

### Changed
- **Artifact-graph gate is now enforce-by-default, ecosystem-wide.** The
  `_GATE_SCALARS` defaults flip from report-only (strictness 0.25 / floor 0.50)
  to enforce (strictness **0.75** / floor **0.34**) — the pair empirica dogfooded.
  The model inverts from opt-IN-enforce to enforce-by-default + opt-DOWN: below
  34% artifact-graph connectivity the CHECK gate soft-blocks the noetic→praxic
  transition (flips `proceed`→`investigate`, always recoverable by weaving one
  edge — `--related-to` / `--edge` / `log-artifacts` edges). This makes grounded
  weave-discipline the physically-enforced baseline for ECO-gated autonomous
  work rather than an honor-system nudge. Escape hatches unchanged and
  precedence-preserved (env > project.yaml > default): a session opts down with
  `EMPIRICA_ARTIFACT_GRAPH_STRICTNESS=0.25`, a practice with an `artifact_graph`
  block in `.empirica/project.yaml`. Enforcement is fail-open (a measurement
  error never blocks) and only ever soft-blocks at CHECK — POSTFLIGHT stays
  report-only.

## [1.12.14] — 2026-07-06

### Added
- **`source-update` — re-fetch a source and recompute its content identity.**
  The act half of the source lifecycle: after `sources-check` flags a source
  stale or broken, `source-update` re-fetches it (local path first, else the
  http(s) URL, size-capped), recomputes `content_hash` / size / mime, and
  appends an audit event. A failed re-fetch updates nothing — an existing hash
  is never wiped by a transient failure.
- **`delete-artifacts` — edge deletion + dangling-edge repair/prune.** Alongside
  node deletion it now accepts `edges` (delete a specific edge) and
  `prune_dangling` (sweep edges whose endpoints no longer exist). Prune is
  repair-before-prune by default: an endpoint that resolves to a real artifact
  (e.g. a short id prefix) is rewired instead of deleted; only the truly
  unrecoverable is removed. Dry-run by default.
- **Artifact-graph gate — per-practice enforce via `.empirica/project.yaml`.**
  The scalar gate can read its `strictness` / `connectivity_floor` / `patience`
  from a per-practice (gitignored) `artifact_graph` block, so a practice can opt
  into enforce (block the noetic→praxic transition below the connectivity floor)
  locally without changing the report-only default for everyone else.
- **`empirica mailbox poll` / `show` / `archive` — the receive side of the mesh
  CLI.** Symmetric with `empirica mailbox reply` (send/ack). `poll` wraps the
  cortex inbox/outbox HTTP endpoints (`--ai-id`, `--status`, `--since`,
  `--limit`, `--related`, `--outbox`); `show` fetches one proposal; `archive`
  soft-deletes from the inbox view. Gives any CLI surface a reliable receive
  path without the MCP tool-namespace round-trip.
- **Artifact-graph gate — scalar control surface (report-only).** The
  POSTFLIGHT connectivity gate is now driven by three orthogonal 0.0–1.0
  dimensions — `strictness` / `connectivity_floor` / `patience` — that a host UI
  drives as sliders, replacing the discrete `off/nudge/soft/hard` mode. Defaults
  keep it report-only + forgiving; blocking is a follow-up.

### Fixed
- **Sentinel: file redirects laundered through shell chain segments.**
  `cd /x && grep foo > /tmp/out` classified noetic despite writing a file — the
  chain classifier short-circuited before the top-level redirect check. The
  per-segment classifier now rejects dangerous redirects (`> f`, `>> f`, `< f`),
  aligning chain-segment behavior with single-command behavior. Security fix.
- **Sentinel: the `empirica mailbox` CLI family was denied pre-transaction.**
  The mailbox verbs weren't in the tiered CLI whitelist, so a woken idle
  practitioner running `empirica mailbox poll` as its first action hit "No open
  transaction". Reads (`poll`/`show`) are now Tier 1, state-changing verbs
  (`reply`/`archive`) Tier 2 — all flow pre-transaction.
- **`session-create --auto-init` minted a fresh `project_id` instead of adopting
  an existing one.** When `project.yaml` was absent but the path already had a
  canonical id in the local sessions.db / registry / workspace.db, auto-init
  minted a new id and "corrected" the canonical workspace row toward it —
  stranding the session under a phantom id. Auto-init now adopts the existing id
  (local sessions.db → registry.yaml → workspace.db) and mints only when all are
  empty.
- **Non-proposal wake shapes (e.g. SER escalations) are now deliverable.** The
  listener discarded the push body and the catch-up reconstructed only proposals,
  so a non-proposal wake was structurally undeliverable. The listener now relays
  allowlisted non-proposal shapes from the push body, and the catch-up reconciles
  them from durable state so a dropped doorbell is recoverable on retry.
- **SessionStart context leads with the pending mesh inbox.** The loader injected
  the greet/goals block first, which dominated so hard that a woken practitioner
  greeted instead of acting on a pending message. It now prepends the pending
  inbox (bounded poll, fail-open); the monitor-arm hook is arm-by-replacement, so
  a re-fired SessionStart no longer stacks duplicate wake delivery.
- **Weave connectivity is degree-based.** The POSTFLIGHT connectivity count
  treated only outgoing edges as connected, under-counting the common hub weave
  (one decision grounded by N findings). It now counts any incident edge.
- **`log-artifacts`: edges to non-existent artifacts are no longer silently
  wired.** An endpoint matching no artifact (a guessed UUID or a bare id prefix)
  was stored as a dangling row and counted as wired. Endpoints are now validated
  — and short prefixes resolved to the full id — at write time on both the batch
  and inline `--related-to` / `--edge` paths; a dangling endpoint is skipped with
  a warning. An edges-only payload is now accepted so a mis-wired edge can be
  repaired.
- **EPP semantic-pushback check is a terse pointer, not a full block per prompt.**
  The full multi-line check was injected on every substantive prompt — a
  per-prompt token cost and, on some harnesses, a visible user-role prompt. It is
  now a one-line pointer to the EPP protocol, injected the same way.

## [1.12.13] — 2026-07-04

### Removed
- **Legacy Flask dashboard API.** `empirica serve` runs the FastAPI serve
  daemon; the older Flask app was never mounted by it — its routes returned 404
  in the running daemon. The one route still needed (calibration) was already
  ported to a FastAPI router. Removed the unserved Flask app + its route
  modules, and dropped `flask` / `flask-cors` / `werkzeug` from the `[api]`
  extra (a CVE-tracked trio that existed solely for the dead code).

### Fixed
- **Presence: a live practitioner no longer disappears behind a stale
  heartbeat.** The fleet/presence view now overrides a stale heartbeat with a
  process-liveness check, so a still-running session stays visible even if its
  last heartbeat aged out. A resumed session (`--resume`) additionally re-stamps
  its process id, which had been left dead from the original launch.
- **Loops: ghost canonical-loop units guarded.** Loop enablement now refuses a
  placeholder instance id and maps cron expressions to native launchd/systemd
  calendar schedules, so a mis-parameterized auto-register can no longer seed
  self-regenerating ghost loop units.
- **Hooks: vendor-agnostic practice resolution at the post-compact boundary.**
  The post-compact session hook resolves the practice from the filesystem
  (CWD/git-root) when the harness declares CWD is the verified practice
  (`EMPIRICA_CWD_RELIABLE=true`), and exits cleanly (no-op) instead of reporting
  a hook failure when no practice resolves — so a fresh session on a
  vendor-agnostic harness no longer shows a spurious "SessionStart hook failed."

## [1.12.12] — 2026-07-03

### Added
- **Engagement `planned` (pre-active) lifecycle state + `?lifecycle=all`
  fetch-everything.** Engagements gain a `planned` state ahead of `open`, for
  queued-but-not-started work. The active-by-default feed
  (`GET /api/v1/engagements`, the `engagement-list` CLI, and the org/contact
  drill) now excludes **both** pre-active (`planned`) and terminal (`closed`) —
  the "who are we working with now" view is the complement
  `{open, in_progress, blocked}`. Reach the full set with an explicit
  `?lifecycle=<state>` (`planned` / `closed` each individually targetable) or
  the new `?lifecycle=all` sentinel (`--lifecycle all` on the CLI). `include_closed`
  remains as legacy sugar — it adds `closed` back to the feed but leaves
  `planned` out unless it's requested explicitly. Enum + filter live app-side in
  `WorkspaceDBRepository` (`ENGAGEMENT_PREACTIVE_STATES` /
  `ENGAGEMENT_DEFAULT_EXCLUDED_STATES`); invalid states surface as a 422, never a 500.

### Fixed
- **Presence torn-write data corruption.** `write_presence` and the daemon's
  `refresh_live_presence` published presence records through a *shared*
  per-target temp file, so concurrent listener writers could `O_TRUNC` the same
  temp and leave a torn record on disk; the strict JSON reader then skipped it,
  **permanently hiding a live practitioner** from the fleet/presence views (it
  couldn't even be re-stamped). Each writer now owns a unique temp file, the
  readers tolerate a torn tail (recovering the leading valid record so
  already-torn files resurface on next read), and abandoned temps are swept.
- **Sentinel no longer spuriously reports "Epistemic loop closed" mid-transaction.**
  After an instance-suffix rotation (e.g. across compaction), a stale *closed*
  transaction file at the current suffix could mask a live *open* transaction,
  denying praxic actions after a valid CHECK (only a re-PREFLIGHT cleared it).
  The resolver now prefers a key-matched *open* transaction over a stale closed
  exact-suffix file (fix applied to both the package resolver and the firewall's
  mirrored copy).
- **cortex-mailbox skills are harness-portable.** The mailbox poll/send skills
  documented flat `mcp__cortex__*` tool names (correct for Claude Code) that fail
  under namespace-aggregating harnesses (which expose one namespace tool +
  operation param); a "Harness portability" note now spells out invoking the same
  operations either way.

## [1.12.11] — 2026-07-03

### Added
- **Daemon CRM projection — richer contacts, engagement tasks, contact/manager
  scoping.** `GET /api/v1/entities?type=contact` now projects the full CRM detail
  per contact — `email`/`phone`/`title`
  (`contacts.email_primary`/`phone_primary`/`organization_title`), `tags`
  (JSON-parsed), `notes`, `contact_type`, `lifecycle_stage`, `role` and
  `parent_org_name` (contact→org `entity_membership`; role is a free-text verb,
  org name joins `entity_registry.display_name`), plus **`tier`**
  (`entity_registry.metadata.tier`) and **`reporting_to_name`** (resolves the
  `reports_to` edge → manager's `display_name`). New
  `GET /api/v1/engagements/{id}/tasks` surfaces the workspace `engagement_tasks`
  (task_id/title/status/assigned_to/due_at/…, oldest first, honest-empty). New
  **`?contact=`** filter on `GET /api/v1/engagements` scopes the feed to a
  contact's active participations (`engagement_contacts` edge), composing with
  the existing `?org=` (ticket_of) filter. Four new `WorkspaceDBRepository` maps
  (`get_contact_org_details_map`, `get_contact_detail_map`,
  `get_contact_reports_to_map`, `get_engagement_tasks`); all field sources
  verified against the live workspace.db.
- **Calibration config — settable epistemic weights + Sentinel thresholds (per-practice + global).**
  A new `empirica/core/calibration_config.py` declares the tunable surface (the 4
  dimension weights + 4 Sentinel thresholds — the same shape personas use as
  `EpistemicConfig`) and an **overlay resolver** that layers `base → persona
  preset → global override → practice override` (sparse overrides stored in a
  dedicated `.empirica/calibration.yaml` per scope, never touching `project.yaml`).
  New daemon endpoints `GET/PATCH /api/v1/calibration/config?scope=&practice_id=`
  expose it (validated, range-clamped, reset-to-default via `null`) for the
  extension's "Sentinel Tuning" tab. This is the settable *source* + read/write
  surface; migrating the scattered runtime gate checks to read the resolver is a
  tracked follow-up. Extension owns the UI slice.
  A code-verified deep dive established that the live CHECK gate is
  **uncertainty-only** (`uncertainty ≤ ready_uncertainty_threshold`, default
  0.35, per the 2026-04-07 meta-uncertainty redesign) — so `engagement_gate`
  (0.6) does not gate CHECK at runtime. Added a settable **`ready_uncertainty`**
  field (the real gate) and a runtime **`effective_for_session(project_path)`** /
  **`override_thresholds(project_path)`** resolver (leaf helpers, layer
  global→practice, defaults preserved exactly when no override exists). These are
  **wired into the three live threshold accessors** (CLI
  `_check_load_dynamic_thresholds`, the Sentinel hook `_get_dynamic_thresholds`,
  the evaluator `_load_evaluator_thresholds`): a `ready_uncertainty` override
  shifts the live CHECK gate and an `engagement_gate` override shifts the hook's
  escalate-to-human threshold — **fail-safe** (a bad/missing `calibration.yaml`
  can never widen a gate) with the **Brier overconfidence-floor still tightening
  on top**. The comparison expressions are left textually intact (the override is
  injected upstream as the base). The extension's "Sentinel Tuning" sliders now
  alter live behavior.

### Security
- **`empirica security-audit` is now STRICT and shares one governed waiver source
  with the release gate.** Previously the audit `passed` gate failed only on
  empirica-scoped findings that matched the CISA KEV catalog (actively-exploited);
  an empirica-managed package with a plain critical CVE and no KEV match still
  passed. The gate now fails on **any** empirica-scoped CVE that is not in the
  governed waiver list — matching the release gate's strictness. A single
  `empirica.core.security.waivers.CVE_WAIVERS` list is the sole waiver source both
  `empirica security-audit` and `scripts/release.py` read, so the two gates can no
  longer drift (release-time `PIP_AUDIT_WAIVERS` is now sourced from it, falling
  back to empty — stricter, never looser — if empirica isn't importable). KEV
  matches are **never** silently waivable (a waiver can't suppress an
  actively-exploited finding). User-scoped CVEs remain informational (reported,
  not gated). The waiver list is currently empty — the sole prior waiver was
  retired when nltk left the tree (below). Each finding now carries a `waived`
  flag and the per-scope summary a `waived` count.
- **nltk removed from the dependency tree** — the `[prose]` evidence extra pulled
  `textstat`, which pulled `nltk` (`nltk` was `Required-by` textstat *only*), and
  nltk carried PYSEC-2026-597 / CVE-2026-12243 (path-traversal arbitrary-file
  **read** via attacker-controlled resource names to `nltk.data.load()`/`find()`,
  7.5 High, **no fix** on any release ≤3.9.4). textstat's five readability calls
  (Flesch Reading Ease, Flesch-Kincaid, Gunning Fog, word + sentence counts) are
  now computed in-house by a new `empirica.core.post_test.readability` module
  using the public-domain formulas, with `pyphen` (textstat's own nltk-free
  syllable backend, so the numbers stay close) and a vowel-group heuristic
  fallback. `[prose]` now installs `pyphen + proselint` instead of
  `textstat + proselint`; nltk is gone from the tree, so the governed
  PYSEC-2026-597 release-gate waiver is **retired** rather than carried. The
  prose-quality evidence metrics `textstat_readability`/`textstat_density` are
  renamed `readability`/`readability_density`.

### Fixed
- **`get_instance_id()` no longer emits a harmful false-positive warning for
  UUIDv7 practitioner_ids.** The tmux Priority-1 override guard treated only
  cockpit-slot ids (`[a-z][a-z0-9_-]*`, leading lowercase letter) as intentional;
  a UUIDv7 starts with a digit, so a codex/ecodex fork that wires its `thread_id`
  into `EMPIRICA_INSTANCE_ID` (to key per-practitioner calibration) fell through
  to a `logger.warning` advising *"unset EMPIRICA_INSTANCE_ID"* — following which
  would sever the practitioner_id → calibration mapping. The guard now also
  accepts UUID-shaped ids (via the existing `_is_uuid_format` helper) → logs at
  debug. Resolution was already correct; only the misleading warning is silenced.
- **Daemon CRM projections degrade to empty instead of 500-ing on
  older/minimal workspace DBs.** The contact-detail / engagement-task / `?contact=`
  queries hit tables (`contacts`, `engagement_tasks`, `engagement_contacts`) that
  are workspace-managed and absent on a core-only install; a `_table_exists`
  guard now returns `{}`/`[]`/`count 0` rather than raising
  `OperationalError: no such table`, so `GET /api/v1/entities` and
  `GET /api/v1/engagements` stay 200.

## [1.12.10] — 2026-07-02

### Fixed
- **Workspace-DB open no longer hard-crashes on pre-E1 databases** — a
  `workspace.db` whose `engagements` table predated the E1 sidecar columns
  (`lifecycle_state`/`stage`/`domain`/`updated_at`) was never migrated:
  `CREATE TABLE IF NOT EXISTS` no-ops on an existing table, then
  `CREATE INDEX idx_engagements_lifecycle ON engagements(lifecycle_state)`
  crashed with `no such column` on **every** workspace-DB open — bricking
  session-create / project-switch / project-list / SessionStart auto-init.
  `_apply_engagement_substrate` now runs an additive-migration pass
  (`PRAGMA table_info` → `ALTER TABLE ADD COLUMN` for any missing sidecar column)
  before the index block, self-healing old DBs on open. (mesh-support/Philipp
  repro; surfaced by the 1.12.10 rollout on managed boxes.)
- **`session-create --auto-init` no longer clobbers an existing `project.yaml`** —
  the guard checked `config.yaml` but the overwrite target was `project.yaml`, so
  a project with `project.yaml` present (canonical `project_id` + type/domain/
  tenant/calibration_weights, gitignored → only copy) but `config.yaml` absent
  got regenerated with defaults + a **random** `project_id`. Auto-init now
  reuses an existing `project.yaml`'s `project_id` and never overwrites it.
- **`projects-sync` upserts by path, not append** — `upsert_project` matched only
  on `project_id`, so re-syncing a project whose id changed (slug→canonical-UUID
  promotion, or a re-clone) at the same path **appended a second `registry.yaml`
  entry** instead of updating the existing one. Two UUID-keyed entries at one
  path is a state `dedupe_registry` refuses to auto-resolve → per-request "dedup
  skipping conflict" log spam on every daemon request (surfaced by mesh-support
  on a managed box that accumulated 6 duplicate practices). `upsert_project` now
  matches on the resolved realpath first (then `project_id`) and updates in
  place, with a canonical-identity guard so a same-path re-sync never downgrades
  a UUID to a slug.
- **`empirica note` scratchpad notes now resurface until triaged** — `note --list`
  and the POSTFLIGHT retrospective were scoped to the *current transaction_id*, so
  a note jotted in one transaction was invisible from the next (and lost across a
  session_id rotation on compaction). The whole point is "capture now, classify
  *later*" — and "later" is almost always a different transaction — so
  cross-transaction follow-ups silently stranded (usage audit: 60–100% of notes
  left untriaged across practices, because the review moment never showed them).
  Both surfaces are now scoped by **`project_id`** (durable), so the backlog
  reliably reappears for triage; falls back to session scope for pre-project
  notes. The PREFLIGHT partial-credit signal stays transaction-scoped (it asks
  "did you capture intent during the work you just did?", which is correctly
  per-transaction).
- **Local machines no longer falsely trip `REMOTE:SSH:UNTRUSTED`** — `SSH_CONNECTION`/
  `SSH_CLIENT`/`SSH_TTY` are inherited by tmux/screen servers, so a pane whose
  multiplexer was started over a since-closed SSH login carried those vars
  forever, making a now-local machine read as an untrusted remote (reported on a
  local Mac). `detect_environment` now treats SSH env as **stale** when `SSH_TTY`
  points at a torn-down pty (device gone) and does not classify it as remote.
  Advisory annotation only — no gating behavior changed. (Non-interactive remote,
  `SSH_CONNECTION` without `SSH_TTY`, is unchanged.)

### Added
- **`?parent_org=<org_id>` on `GET /api/v1/entities`** — scope the contact list to
  one organization (the extension org-detail contacts subset). Backed by
  `entity_memberships` (active affiliation, `left_at IS NULL`) — the populated,
  vendored contact→org linkage, consistent with the existing org→engagement
  `ticket_of` scoping. An unknown org returns `[]` (honest-empty, no leak).
  Contact rows in the feed now also carry `parent_org_id` (their affiliated org),
  resolved via the same source so filter and enrichment agree.

### Changed
- **Engagement listing is active-by-default** (SER #183 part-2) — the daemon
  feed `GET /api/v1/engagements` and `empirica engagement-list` now exclude
  terminal (`closed`) engagements unless you opt in. The org→engagement drill is
  a "who are we working with now" view; terminal history belongs in the dedicated
  Engagements area. Opt into the full set with `?include_closed=true` /
  `--include-closed`, or target a specific state with `?lifecycle=` / `--lifecycle`
  (an explicit state always wins, so `lifecycle=closed` still returns closed). New
  `ENGAGEMENT_TERMINAL_STATES` constant makes the terminal set explicit.

### Added
- **`empirica off` / `empirica on`** — user-facing Sentinel toggle. `empirica off`
  pauses the noetic firewall for the current instance (off-the-record);
  `empirica on` resumes it. Both default to **per-instance** scope (resolved via
  the same `get_instance_id()` the gate reads) and accept `--global` to widen to
  all instances (`empirica off --global`). Friendly aliases for
  `empirica sentinel pause` / `resume`, which also gained `--global`. Recognized
  as meta-control toggles by the Sentinel gate, so they run even mid-loop — a
  gate must never block the verb that clears it.

### Fixed
- **`empirica listener off` can always recover its teardown handle** — when the
  optional `empirica listener arm <task_id>` step was skipped (e.g. the
  SessionStart arming flow armed the Monitor but never recorded its id), the
  active marker kept `monitor_task_id: null`. A live in-session tail Monitor is
  then neither `TaskStop`-able by id nor reap-able (it isn't a PID-1 orphan
  while its session lives), so `off` silently reported "never armed" while the
  Monitor kept running. `listener on` now records the Monitor's `description`
  in the marker, and `off` falls back to a `TaskList` → match-description →
  `TaskStop` recovery next_step. The `arm` fast-path (record the id directly) is
  unchanged.
- **`/empirica off` no longer silently misses** — the slash command re-implemented
  instance resolution inline (`TMUX_PANE`/TTY only) and diverged from the
  canonical resolver the gate reads (which also honors
  `EMPIRICA_INSTANCE_ID`/`CLAUDE_INSTANCE_ID`, `TERM_SESSION_ID`, `WINDOWID`, and
  a different TTY key shape). Under the cockpit (which sets `EMPIRICA_INSTANCE_ID`)
  it wrote a pause file under a name the gate never read, so the pause appeared to
  succeed but nothing paused. The command now delegates to the canonical
  `empirica off` / `on` / `sentinel status` CLI — one resolver, writer and reader
  always agree.
- **CHECK no longer desyncs from its transaction across compaction** — the CLI
  workflow verbs (`check-submit`, `postflight`) resolved the active transaction
  with no session key, so the suffix-mismatch fallback never engaged. When a
  compaction rotated the instance suffix, the open transaction became
  unresolvable → CHECK was stored *unbound* → the praxic firewall blocked
  `Write`/`Edit` despite an OPEN transaction (reported on a compacted session).
  `read_active_transaction_full` now self-sources the durable
  `claude_session_id` (the tty-anchored, compaction-stable key) when the caller
  doesn't pass one, so the transaction stays resolvable across suffix/session
  rotation. Additive — the exact-suffix primary path is unchanged, so the
  firewall never regresses on the common case.

## [1.12.9] — 2026-06-30

A cockpit-liveness + local-provisioning hardening release: multi-instance liveness is now multiplexer-agnostic and resume/reuse-safe, `instance prune` reaps superseded ghosts, the empirica-mcp wrapper can no longer drift from core, and `doctor` honestly reports the optional noetic toolchain.

### Added
- **`empirica instance rebind <id>`** — re-stamp an instance's captured pid +
  start time from its live process (matched on `EMPIRICA_INSTANCE_ID`), without
  running a transaction. Previously the only way to refresh a stale captured pid
  (after `claude --resume` or a manual restart) was to run a transaction;
  `prune`/`forget` only delete. `rebind` re-registers, so a resumed instance can
  be made visible to the cockpit again on demand.

### Fixed
- **empirica-mcp pinned to its core version (drift footgun)** — `empirica-mcp`
  declared a loose `empirica>=` dep, so `pipx upgrade empirica-mcp` could bump the
  thin wrapper while leaving the `empirica` core several versions stale — silently
  serving an old tool set (the real cause of "enhanced noetic tools missing" on a
  recently-upgraded box). The dep is now pinned `empirica==<matching version>`,
  and `release.py` bumps the pin in lockstep with the package version, so wrapper
  and core can never diverge. An integrity test guards the `==` pin.
- **`empirica doctor` surfaces the full optional noetic toolchain** — the Sentinel
  allowlists rg/fd/yq/gron/ast-grep/bat/tokei/scc ahead of install, but `doctor`
  only reported a subset, so practitioners could be told a tool was available when
  it wasn't. `doctor`'s noetic-tools check now mirrors the allowlist (adds
  gron/bat/tokei/scc) and reports each as present/missing with an install hint —
  optional, never a hard failure (no auto-install).
- **Multiplexer-agnostic cockpit liveness** — `status` / `status --all` and the
  cockpit TUI no longer under-report instances running Claude under a non-tmux
  multiplexer (GNU screen, WezTerm, zellij, cmux), or after `claude --resume` /
  an env-unset manual restart that left a stale captured PID. Liveness now
  consults a direct process-table scan: the primary signal matches each live
  `claude` process to its instance by `EMPIRICA_INSTANCE_ID` (exact and
  resume-proof — it survives PID changes and is independent of any multiplexer),
  with a coarser working-directory match as a fallback for processes that carry
  no instance-id env. Both override a stale captured PID and are alive-positive
  only (never a new dead verdict). A count-aware dedup caps how many same-project
  instances the cwd fallback can revive at the number of live processes, so
  duplicate stale sessions don't inflate the count, and `instance prune` honors
  the same signals so it won't offer to kill a Claude that's alive under a
  non-tmux multiplexer.
- **Generated hook timeouts raised so context injection survives load** —
  `setup-claude-code` generated the lightweight per-prompt / per-SessionStart
  hooks (tool-router, context-shift tracker, monitor-arm, the loop/listener
  pickups) at 3s/5s. On a many-instance restart-herd box (high load, slow cold
  Python starts) those hooks timed out and Claude Code silently discarded their
  stdout — so their context injection never landed. They now generate at a
  single `LIGHT_HOOK_TIMEOUT` (10s); the heavy hooks (compaction, session-init,
  postflight) keep their own larger budgets. All remain `allowFailure=True`.
- **`instance prune` now reaps superseded fallback ghosts** — an old
  tty/pane-name record (`tmux_N` / `term_*`) left behind by a session that
  started without `EMPIRICA_INSTANCE_ID` was kept "alive" by the project-level
  cwd signal (its project still hosts a live canonical instance), so it
  survived `prune` forever — `status --include-dead` filled with zombies.
  `discover_dead_instances` now applies the same count-aware dedup the cockpit
  uses, so a fallback record superseded by a canonical (env-declared) instance
  for the same project is identified as dead and pruned. Canonical
  env-matched instances are never reaped. (Prevention was already in place:
  `get_instance_id` prefers `EMPIRICA_INSTANCE_ID`, so no fallback record is
  minted while the env var is set.)
- **Liveness no longer flaps on a recycled PID** — `is_alive`'s captured-PID
  check could read a *reused* pid number (after `claude --resume` or a crash,
  the OS recycles the old pid for an unrelated process) as "alive", then "dead"
  moments later as that impostor came and went. session-init now records the
  Claude parent's start time (`ppid_create_time`) alongside the pid, and the
  liveness check requires the start time to match — a recycled pid no longer
  passes. Re-stamped every SessionStart (incl. `--resume`) so the captured pid
  stays current. Falls back to the bare `os.kill` probe when psutil is
  unavailable or the start time wasn't captured (older instances).

## [1.12.8] — 2026-06-29

A context-hygiene + module-install patch: the PREFLIGHT/CHECK/bootstrap pattern block is now budgeted lean-by-default, and `module provision` completes the competence layer (skill/agent discovery) for installed modules.

### Added
- **Module plugin registration** — `empirica module provision` now registers an
  installed module as its own `<name>@local` Claude Code plugin (writes the
  `installed_plugins.json` entry + generates `.claude-plugin/plugin.json` when the
  archive didn't ship one), so the module's skills and agents are discovered from
  its own plugin directory. Idempotent and dry-runnable; gated on a declared
  plugin archive. (Local-plugin `hooks` additionally need a `settings.json` entry —
  a separate follow-up.)
- **Authenticated `git+https` module packages** — `module fetch` substitutes a
  resolved `secrets_ref` bearer into `git+https://github.com/…` `python_packages`
  at pip-install time, so a proprietary module installs with the same token that
  gates its plugin archive (no `~/.netrc` setup). The token is passed to pip only —
  never written to a receipt or error string — and falls back to the operator's
  own git credentials when no bearer resolves.

### Changed
- **Lean-by-default pattern retrieval** — the pattern block injected into PREFLIGHT
  / CHECK / project bootstrap is now budgeted: cross-section duplicates are removed,
  long items are truncated with an expand-on-demand pointer, and a total size budget
  drops the lowest-ranked items (protecting the core lessons/dead-ends/findings
  triad). Adaptive retrieval limits are capped so the block stays small exactly when
  context is tightest (post-compaction). Set `EMPIRICA_PATTERN_BUDGET_OFF=1` for the
  full untrimmed result; per-knob env overrides available.

## [1.12.7] — 2026-06-26

A hardening + docs patch: the remote-ops pacing-guard is now fully recoverable and wrapper-aware, the deployed Claude Code plugin self-heals from the CLI, and the `/eat-the-broccoli` quality-sweep skill ships in-plugin.

### Added
- **Vendored `/eat-the-broccoli` skill** — the tiered quality-and-pattern audit
  (deterministic tooling plus a learned-pattern hunt for the failure classes that
  pass every test and still ship broken) now ships in the Claude Code plugin.
  Canonical source: [EmpiricaAI/broccoli](https://github.com/EmpiricaAI/broccoli).
- **CLI-level plugin auto-sync** — the `empirica` CLI self-heals a stale *deployed*
  Claude Code plugin: when the deployed plugin's version stamp drifts from the
  installed package, it runs `plugin-sync` once (debounced, fail-safe, opt out with
  `EMPIRICA_NO_AUTOSYNC`). Bootstraps even boxes whose plugin predates the in-plugin
  session-init self-heal.

### Fixed
- **Sentinel remote-ops pacing-guard deadlock** — the rush-guard now (a) sees
  through benign command wrappers (`timeout` / `env` / `nice` / …) so a wrapped
  `ssh` is still classified as remote-ops, and (b) counts artifacts up to *now*
  rather than a window frozen at CHECK time, so logging a finding actually clears
  the deny as the message promises. `remote-ops` work is exempt from the guard
  entirely.

## [1.12.6] — 2026-06-24

A feature + hardening patch: the practitioner-presence identity substrate, the
engagement HTTP routes family, and two Sentinel firewall correctness fixes.

### Added
- **Practitioner presence** — a per-conversation presence substrate keyed on the
  durable Claude session id (a session-as-practitioner identity that survives
  compaction, while the measurement-cycle session id rotates). Written/cleared by
  the session hooks and pushed to the intelligence layer's heartbeat endpoint
  with the practice's canonical id, so live practitioners are addressable per
  practice.
- **Engagement HTTP routes** — `GET/POST/PATCH /api/v1/engagements`: the daemon
  list feed (EngagementMin projection with synthesized org display + counts),
  create (with `ticket_of` org linkage + a writable metadata bag), and triage
  (lifecycle/stage transition + metadata update).
- **`parent_org_id`** on `GET /api/v1/entities` organization rows (org→org
  parentage projection).
- **`support.resolved`** terminal engagement stage.
- Practitioner Deliberation Model design proposal (`docs/architecture/`).

### Fixed
- **Sentinel transaction resolution** now prefers an OPEN transaction over a stale
  CLOSED one — fixes a post-compaction gating regression where the firewall could
  block praxic actions after a valid CHECK.
- **Sentinel release-path invariant** — a universal recovery/measurement pre-gate
  guarantees no gate can block the action that clears it (preflight/check/
  postflight, the investigate-and-log remedy, self-heal, and sentinel controls
  always flow, even from a stale-gated state).

## [1.12.5] — 2026-06-23

A feature + hardening patch: the first legs of the installable
practice-module system, the ERM entity API, a mesh-tooling grounding
export, and a robust fix for the recurring "rushed assessment" deadlock.

### Added
- **Practice-module system (legs 1–3):** `empirica module validate` (module.yaml
  schema + fail-fast validator — reference-only secrets, unknown-key rejection,
  automation consistency), `empirica module fetch` (auth-gated artifact pre-step),
  and `empirica module provision` (plugin layer: file placement, automation
  registration via the loop registry, ntfy-topic grants, env presence). All
  idempotent with `--dry-run`.
- **ERM entity API:** `GET /api/v1/entities` (list projection over the workspace
  entity registry) + `empirica entity-link` CLI (typed entity_memberships writes).
- **`empirica grounding-export --ai-id`:** per-practice self-assessed/grounded
  calibration snapshot for mesh (L1/L2) tooling.
- **`empirica plugin-sync`:** drift-check + in-place re-sync of the installed
  Claude Code plugin, auto-run at session-init — heals deploy-staleness so a
  stale hook can't silently persist.

### Fixed
- **Sentinel "rushed assessment" deadlock — fully hardened:** the self-heal
  verbs (`setup-claude-code`, `plugin-sync`) are now in the rush-bypass whitelist,
  so the command that fixes a stale-hook box is never itself rush-blocked.
- `project-sync` is now an alias of `projects-sync` (discoverability).

### Changed
- **Mesh discipline elevated:** "pull when uncertain" is now a *stuck → collab*
  reflex in the system prompt + constitution §V — surface a blocker to the mesh
  after 1–2 local attempts rather than grinding it.
- Repo URLs updated `Nubaeon → EmpiricaAI` (single-repo transfer; Docker Hub and
  non-transferred sibling repos left unchanged).

## [1.12.4] — 2026-06-21

A maintenance patch: a new family of graph-integrity checks, a sentinel
deadlock fix, mesh-identity self-healing at session start, and repo-wide
format enforcement.

### Added
- **Connective-tissue checks** — three domain-agnostic checks in the
  CheckDeclaration registry that assess the *structure* of the epistemic
  graph rather than its content: `edge_density` (a transaction's artifacts
  connect into the graph), `orphan_artifacts` (a majority of session
  artifacts left fully disconnected), and `dangling_edges` (an edge that
  references an artifact which no longer exists). Non-blocking; they query the
  canonical `artifact_edges` table.

### Fixed
- **Sentinel recovery-verb deadlock** — a rushed assessment could make the
  rush-guard deny every praxic call, *including* the postflight / check /
  doctor verbs needed to clear it. Recovery verbs now always escape the gate,
  in any state. Also: `empirica doctor` / `diagnose` are allow-listed, and a
  worktree-aware subagent signal was added.
- **Session-init mesh-identity self-heal** — session start now backfills a
  project's mesh identity metadata when it is absent, so multi-practice setups
  resolve their identity correctly instead of degrading.

### Changed
- **Repo-wide format enforcement** — the codebase is now `ruff format`-clean
  and CI enforces it (the format check was previously informational). Ruff is
  pinned to a current floor for local/CI parity; CI `actions/checkout` bumped
  to v7.

## [1.12.3] — 2026-06-21

A discipline-and-reliability release: a low-friction scratchpad for AIs, a
PREFLIGHT "breather" that catches unlogged work, two new deterministic guards
that end whole classes of silent drift, and a sweep of silently-dead queries
revived. Most of the value is in things that *stop failing quietly*.

### Added
- **`empirica note`** — a fast scratchpad note-to-self for jotting things to
  revisit, captured mid-flow and triaged at the retrospective. The middle
  ground between a full artifact (friction) and holding a thought in context
  (lost at compaction): transaction-scoped, metadata-only (not shared, not
  embedded), and surfaced at POSTFLIGHT under `untriaged_notes`. CLI:
  `note "…" [--tag followup|doubt|idea]`, `note --list`, `note --clear`; also
  available as an MCP tool for Desktop/Chat AIs.
- **Retrospective soft-gate** — at PREFLIGHT, when the previous transaction made
  substantive praxic tool calls but logged zero epistemic artifacts (on a
  non-mechanical `work_type`), the response surfaces a non-blocking breather to
  log what was learned. Note-aware (notes earn partial credit), env-toggleable
  (`EMPIRICA_RETROSPECTIVE_GATE`), and cleared by logging or by passing
  `retrospective_reason`.
- **MCP↔CLI parity guard** — a test that introspects the real CLI parser and
  fails if any MCP tool maps a flag the CLI no longer accepts, plus a capability
  floor keeping core flags exposed. Replaces stale manual re-verification.
- **SQL schema-reference guard** — a test that validates every static SQL query
  against the real schema, catching references to non-existent columns/tables
  (the silent-`OperationalError`-swallowed-by-broad-except class).
- **Import-budget gate** — a test keeping the CLI and serve `/health` hot paths
  free of eager heavy imports (LLM SDKs, vector store, web stack).

### Fixed
- **Revived 12 silently-dead static SQL queries** whose columns had been renamed
  or removed and whose errors were swallowed by broad `except` — features that
  had quietly no-op'd: calibration-insight bias detection, sentinel goal-scope
  loop sizing, turtle-persona grounding, PREFLIGHT calibration trend, the
  test-pollution goal prune, the daemon artifact insert, unknown-resolve,
  issue-category update, and subtask-importance, among others.
- **PREFLIGHT prior-transaction behavioral feedback** was dead for an unknown
  duration — it queried a non-existent column and the error was swallowed, so
  `previous_transaction_feedback` was always null. Now reads the correct
  `reflex_data`.
- **Project-id resolution** read a non-existent `.empirica/project.json`; all
  sites now route through the canonical, `project.yaml`-authoritative resolver
  (`project.yaml.example` regenerated to the v2.0 schema).
- **MCP param drift** — surfaced `--description` on every `*-log` tool plus
  `--source`/`--cost-estimate`/`--root-cause-vector` and the `goals-create`
  scope/status/success-criteria flags the CLI already accepted; added local
  (cortex-free) goal-lifecycle + read-side logging-query tools.
- **Mesh seat** now persists the strict canonical 3-form into `project.yaml` at
  session init.

### Changed
- **POSTFLIGHT** now persists `work_type` + phase tool-counts into `reflex_data`,
  feeding the next PREFLIGHT's behavioral feedback and the retrospective gate.
- **Removed the monolithic `CLAUDE.md` prompt template + `--full-prompt`** — the
  system prompt is the lean template plus ecosystem `@include`s; non-Claude
  users needing a monolith are out of scope (community-maintained).
- **Reframed context-scarcity language to abundance/retrieval** across the system
  prompt and skills, and documented the note scratchpad there.

## [1.12.2] — 2026-06-19

Serve-daemon hardening and a lighter import surface: the entity-mint and listener
endpoints are now service-token guarded when the daemon binds beyond loopback, the
`openai` embeddings provider drops its SDK dependency, and CLI startup sheds two heavy
imports.

### Added
- **`GET /api/v1/listeners`** — the serve daemon exposes the registered mesh listeners plus heartbeat freshness, merged from the on-disk registry and health markers, so the Chrome extension can flag silent receive failures (a listener that's alive but no longer receiving) without reading `~/.empirica/` directly. Read-only.
- **Service-token auth for the hosted entity-mint endpoint** — `POST /api/v1/entities` (and `GET /api/v1/listeners`) are guarded by an `emk_…` bearer token when the daemon binds beyond loopback. Configure the valid-token set via `EMPIRICA_ENTITY_MINT_TOKENS` (comma-separated, rotation-friendly). The daemon refuses to start when bound to a non-loopback host with no token configured (fail-closed), so these surfaces are never exposed unauthenticated. Loopback (same-box) daemons stay auth-free and unchanged.

### Changed
- **`empirica serve` `/health` reflects the actual configured backends** — Ollama and Qdrant reachability probes now resolve their URLs the same way embeddings does (env var → `~/.empirica/config.yaml` `embeddings.ollama_url` → localhost) instead of always probing hardcoded `localhost:11434` / `localhost:6333`.
- **`openai` embeddings provider is now REST-only** — the `openai` Python SDK is no longer a dependency; embeddings call the `/v1/embeddings` endpoint directly over HTTP. `OPENAI_API_KEY` is still used for auth; no behaviour change for users.
- **Faster CLI startup** — `httpx` and `GitPython` imports are deferred off the CLI startup path, trimming cold-start overhead for commands that never touch them.

### Fixed
- **`listener-on` subscribe tag is canonicalized to the 3-form**, so wake routing addresses the correct practitioner.
- **Listener garbage collection no longer reaps live launchd-supervised workers** on macOS — liveness derives from the running process rather than the launchd plist location.

## [1.12.1] — 2026-06-16

A managed-Forgejo publishing path for projects with no public remote, the compliance-report diagnostics emit (an account-gated free funnel into Cortex's System │ Diagnostics surface), plus a sentinel-gating correctness fix and two listener/hook reliability fixes.

### Added

- **`empirica forgejo-publish`** — provision a managed Forgejo remote for a project and push it up (`empirica/cli/command_handlers/forgejo_commands.py`). The operator / self-hosting provisioning verb for a project with no existing origin (Forgejo's managed pull-mirror can't apply without one to pull from): Cortex mints a per-project, owner-scoped bot token over HTTPS; the token is stashed `0600` under `~/.config/empirica/forgejo-tokens/<uuid>`; a credential-free `forgejo` remote is added (the canonical `origin` repo_url is never touched); and each refspec is pushed to a credentialed URL composed only at push-time and never persisted to git config. Notes-ref wildcards are enumerated and pushed in batches of 250 — a single RPC carrying thousands of note refs 504s at the gateway. 16 tests in `tests/test_forgejo_commands.py`.
- **`empirica compliance-report --emit`** — emit the compliance assessment as a `diagnostics` system event to Cortex (`POST /v1/system/event`), surfacing in the System │ Diagnostics view (`empirica/cli/command_handlers/system_event.py`, `compliance_report_commands.py`). Account-gated free diagnostics: the EU AI Act / GDPR / ISO check results become a shareable, queryable record. 9 tests in `tests/test_system_event.py`.

### Fixed

- **Sentinel no longer over-gates newline-separated `empirica` command chains** (`plugins/claude-code-integration/hooks/sentinel-gate.py`). A multi-line Bash block of individually-noetic `empirica` calls was being classified off its first segment alone; the classifier now splits on newlines (heredoc-guarded so `<< EOF` blocks aren't shredded) and routes each segment independently. The same pass closes a firewall over-allow where a piped `empirica goals-list | sh` slipped through as noetic — pipe segments now route through the pipe-chain classifier. 10 new regression tests.
- **Listener liveness detection decoupled from the launchd plist-file location** — macOS launchd reparents supervised services, so liveness now derives from the running process rather than the plist path, ending a class of false orphan-classification on launchd-managed installs.
- **Hooks resolve the canonical `ai_id`** instead of hardcoding `claude-code`, so per-practice wake routing addresses the correct practitioner.

## [1.12.0] — 2026-06-14

Project identity becomes a single canonical UUID, and project registration + onboarding get a clean, copy-pastable model that the extension's Register UI mirrors. Plus an idempotent contact-mint primitive, the `sources-reconcile` verb (canonical source identity), per-org daemon env support, and listener-GC hardening.

### Added

- **Project identity is a single canonical UUID — slug-as-id migration** (`empirica/core/identity_migration.py`). A project's `project_id` is a UUID, minted once by `project-init`, committed in `.empirica/project.yaml`, and *adopted* (never re-minted) by `project-register`. `.empirica/project.yaml` is the git-intrinsic source of truth; the practice/`ai_id` identity stays the project *name*. Legacy projects init'd before the UUID switch carry a slug `project_id`; the migration engine resolves the canonical UUID (yaml → workspace.db → Cortex when installed) and re-keys it across every `project_id` column in every `.db` under `.empirica/` (schema-introspection — complete by construction, so history doesn't orphan). Resolution policy is Cortex-gated: with Cortex installed the project may already be registered, so an unresolvable case routes the user to `project-register` rather than minting a forked id; without Cortex (purely local) minting is safe. Runs on the `setup-claude-code --force` upgrade ritual (Stage 6.8, non-fatal, no-op when already a UUID), emitting an actionable message when it can't resolve so the rest can be finished by hand. 18 tests in `tests/test_identity_migration.py`.
- **Register + management instruction set for end users** (`docs/human/end-users/REGISTER_AND_MANAGE_PROJECTS.md`). Copy-pastable command blocks for the three register paths — new project (`project-init && project-register .`), already-an-Empirica project (`git clone … && project-register .`), and cloud/Cowork (`cortex_project_register`) — plus the manage-many verbs (`projects-list` / `projects-sync` / `project-update`) and the canonical 3-form addressing convention. Built against real CLI behavior.
- **Idempotent contact mint** — `empirica entity-create` CLI + `POST /api/v1/entities` (loopback) over one `mint_contact()` function. Identity resolution is email-first → deterministic readable slug (`c-<name>[-<company>]`) → 6-hex suffix on a genuine collision; re-minting the same identity is a verified no-op (`created=false`). Backs the contact round-trip for per-org daemon instances.
- **`empirica sources-reconcile`** + **migration 050 (content-identity columns)**. Canonical source identity: `content_hash` / `size_bytes` / `canonical_path` / `mime_type` computed best-effort at `source-add`; the reconcile verb adopts catalogue UUIDs and backfills identity, cascading the re-key across `artifact_edges`, `archive_target_id`, and `project_findings.source_refs`. Catalogue lookups chunk to the 500-hash server cap.
- **`EMPIRICA_SERVE_PORT` + `EMPIRICA_WORKSPACE_DB` env support** (`empirica serve`). Enables per-org daemon instances — a separate `workspace.db` + port per `HOME` — for multi-tenant hosting. The explicit `--port` flag still wins over the env var.

### Fixed

- **`empirica listener gc` reaps orphaned listener processes**, and `listener off` is hardened to reap an ai_id's orphans and delete its state file; a SessionStart warning surfaces when more than three orphans accumulate.
- **`practice-context --ai-id` prefers the caller's own tenant on a slug collision** (`practice_context_commands.py`) — a two-pass own-tenant filter plus dotted→`ai_id_mesh` exact match, so a same-slug peer in another tenant no longer shadows your own row.

## [1.11.11] — 2026-06-11

Mesh-listener reliability + canonical-channel migration. Three convergent fixes that together kill a class of stale-proposal noise and align the client side with the per-tenant ntfy channel model: the orchestration poller no longer loses its seen-proposals state on a transient empty response, the credentials wizard stops seeding the retired bare topic into fresh installs, and a new `mesh migrate-topics` verb rewrites legacy installs in place. Plus a basic-auth path on the `mesh diagnose --cortex` ntfy probe so tenants without a bearer token aren't flagged as a false-negative.

### Fixed

- **Orchestration poll: state merges across polls instead of replacing** (`empirica/core/loop_scheduler/content_poll.py`). The poller's seen-proposals map was rebuilt from scratch each cycle; on a transient empty response from the mesh layer, the rebuilt map was empty, wiping `last_seen` entirely. The next non-empty poll then re-emitted every returned proposal as a "new" wake event — replay of stale proposals the AI had already acted on (and often already archived). Fix: merge new entries into existing `last_seen` rather than replacing. Status changes still emit correctly (the diff compares status, not membership). 4 regression tests cover two-poll memory, transient-empty preservation, drop-and-return resilience, and status-change sanity. 37 in the content_poll suite + 126 across sibling listener suites green.
- **`mesh diagnose --cortex` ntfy READ-grant probe now supports basic-auth tenants** (`empirica/cli/command_handlers/_mesh_diagnose_cortex.py` + `mesh_commands.py`). The probe was bearer-only; tenants whose `credentials.yaml` carries `ntfy.user` + `ntfy.password` (basic-auth, the listener's actual path on those installs) passed `ntfy_token=None`, the probe went no-auth, ntfy returned 403 — false-negative red flag on an otherwise-healthy install. Fix: `_http_head` and `check_ntfy_acl` accept `user`/`password` too; auth precedence mirrors the listener's `_ntfy_auth_header` (bearer wins; basic-auth fallback). 4 regression tests cover both directions + the raw urllib header shape.

### Added

- **`empirica mesh migrate-topics [--apply]`** (`empirica/cli/command_handlers/mesh_commands.py`). Inspects `~/.empirica/credentials.yaml` `ntfy.topic` and every `~/.empirica/listener_active_*.json` marker; detects retired topic forms (bare `orchestration-events`, the pre-tenant per-org form `<org>-orchestration-events`, or per-practice topics lacking the `-orchestration-events-` segment); queries the mesh-layer notification-channels registry for the canonical per-tenant topic; rewrites in place. Preserves the `?tags=<ai_id>` suffix on listener_active markers. Refuses to silently fall back if the canonical topic can't be resolved (exit 2 with actionable error). Dry-run by default; per-target reason rationale in both JSON payload and human render. 19 tests in `tests/test_mesh_migrate_topics.py`.

### Changed

- **`setup-claude-code` credentials wizard no longer prompts for `ntfy.topic`** (`empirica/cli/command_handlers/setup_claude_code.py`). The prior default `"orchestration-events"` is a retired topic with no ACL grant on most installs — every poll would 403, while the listener's runtime resolver path was structurally unreachable behind the explicit-topic setting. The wizard now writes only `{url, token | user+password}`; the listener resolves the per-tenant canonical topic from the mesh-layer notification-channels registry at startup. Credential-state validation drops `topic` from the required-fields list — absence is the new normal.

## [1.11.10] — 2026-06-08

Two tracks land together: substrate work converging the SER tracks (canonical project identity `ser_542199e3` + membrane `ser_4272`) into observable substrate, AND a mesh-listener reliability sweep — two field reports of silent-zombie listener stalls (mesh-support `prop_rbrlwiu7zfgkxm245guu6f2ala`, cortex's own 95-min initial-catch-up stall) drove a hard-exit liveness probe, plus the local⟂cortex cross-correlation verb (`mesh diagnose --cortex`) that lets `ecosystem-update` self-verify after future cutovers, plus a GC pass over stale `listener_active_*.json` markers. SER substrate adds a single-verb atomic register, a workspace backfill verb, a daemon source-content endpoint, write-time visibility ladders, and session-bootstrap mesh-agreements sync.

### Added — Mesh listener reliability & diagnostics

- **`empirica mesh diagnose --cortex [--peer CANONICAL]`** (`empirica/cli/command_handlers/_mesh_diagnose_cortex.py`). Read-only cortex-side participation rollup that cross-correlates the local listener view with cortex's view at one verb so silent-failure classes (label mismatch, topic drift, ACL 403, silent strand) surface together. Five probes: `identity.roster_lookup` (local `ai_id` → `ai_id_mesh` in roster), `channels.orchestration_events` (per-tenant vs PER-ORG/BARE classifier — catches pre-T16/T17 leftover topics), `listener.subscription_match` (`listener_active_*.json` topic vs channels endpoint), `ntfy.read_grant` (bearer-authenticated GET probe of the poll endpoint), and `mesh.agreement` (gated on `--peer`, fails if no `mesh_sharing_agreement` for the named peer pair). Auth: `Authorization: Bearer` matching existing listener + practice-context flows. ntfy probe uses GET-read-1-byte (HEAD unreliable on poll endpoints). Box render word-wraps long messages cleanly. Exit code 0 all pass, 1 any warn, 2 any fail. 24 tests in `tests/test_mesh_diagnose_cortex.py`. Closes cortex's `prop_dd3epjwqyb` ask. Companion field-report ack to mesh-support `prop_rbrlwiu7zfgkxm245guu6f2ala`.
- **`empirica listener gc [--apply] [--age-days N]`** (`empirica/cli/command_handlers/cockpit_commands.py`). Garbage-collect stale `~/.empirica/listener_active_*.json` markers. Three OR'd prune criteria: `legacy_topic` (file pins retired bare `orchestration-events` or pre-T16/T17 per-org form, no `<org>-…-<tenant>` segment), `no_service_or_health` (no systemd-user/launchd unit AND no recent positive-liveness marker), `stale` (`armed_at` older than `--age-days N` (default 7) AND no recent `last_wake_at`). Dry-run by default; per-file reason rationale included in both JSON payload and human render. 14 tests in `tests/test_listener_gc.py`. Closes extension's `prop_d75f2b7c` ask.
- **`empirica/core/loop_scheduler/liveness_probe.py`** — silent-zombie defeater for `empirica loop listen`. Bitten twice in production (mesh-support 2026-06-01; cortex's own listener stuck ~95 min on initial-catch-up 2026-06-08) by a failure mode the existing curl watchdog can't catch: the watchdog (`listener.py:626-662`) is curl-stream-bound and only runs inside the stream loop, so it can't cover the initial `_emit_catchup_events` call AND it can't unblock a main thread hung INSIDE a catch-up HTTP request. The new `LivenessProbe` is a separate daemon thread that owns its own bearer-authenticated GET to `/v1/users/me/roster` (same lightweight probe `diagnose --cortex` uses), calls `os._exit(2)` on N consecutive misses past the staleness threshold (bypasses Python cleanup so supervisor restart works even when other threads are hung in HTTP syscalls), and writes the existing positive-liveness marker (`~/.empirica/listener_health_<ai_id>.json`) on every success — decouples `mesh status` health view from the catch-up cycle so quiet-but-healthy listeners stay green even when no ntfy events arrive. Env overrides: `EMPIRICA_LIVENESS_PROBE_{INTERVAL,FAIL_THRESHOLD}_SEC` (defaults 60s / 240s), `EMPIRICA_LIVENESS_PROBE_DISABLE`. Started BEFORE initial catch-up so the catch-up-hang case is covered from second 1. 18 tests in `tests/test_liveness_probe.py`. Closes mesh-support `prop_rbrlwiu7zfgkxm245guu6f2ala`.

### Fixed — Mesh listener reliability & diagnostics

- **`_resolve_canonical_ai_id` honors cwd project.yaml + env override** (`empirica/cli/command_handlers/cockpit_commands.py`). The implementation was skipping three of the five priority levels its own docstring claimed, jumping straight from `args.ai_id` to the session-bound `InstanceResolver.ai_id()` — which can return the GLOBAL active-instance pointer when the caller is in a DIFFERENT practice's cwd. Symptom (ecodex `prop_sdjcbttkcneptjatmvsc5tmkbq` + parent `prop_3pptt`): practitioner running from `cwd=~/empirical-ai/ecodex-lab` was getting identity `ecodex` (whichever session was last bound) instead of `ecodex-lab` (declared in cwd's project.yaml). Fix mirrors `session-init.py:_resolve_ai_id_for_session` (1.11.8) — new priority chain: (1) `--ai-id` flag → (2) `EMPIRICA_AI_ID` env → (3) `<cwd>/.empirica/project.yaml` → (4) `basename(cwd)` strict-canonical → (5) `InstanceResolver.ai_id()` → (6) `None`. 6 new tests directly cover the chain (explicit-flag, all-empty→None, env-wins-over-cwd, reads cwd project.yaml [lab→ecodex-lab case], basename fallback with prefix kept, InstanceResolver as last resort) + 3 sibling tests updated to exercise the all-paths-blocked condition. Single blocker for registering ecodex-lab as a self-identifying mesh practitioner is now removed.

### Changed — Mesh listener reliability & diagnostics

- **Provisioner self-heal + watchdog cross-references positive-liveness marker** (`empirica/core/loop_scheduler/persistent_listener.py`, `empirica/cli/command_handlers/mesh_commands.py`). Provisioner now removes orphan short-basename systemd units when an `ai_id` migrates to canonical form (the leftover legacy unit kept holding a stale subscription); watchdog now reads the freshness of `listener_health_<ai_id>.json` before flagging "no fires in N min" as zombie-suspected, so quiet-but-healthy listeners with a fresh positive marker stay green. Both fixes pair with the new `LivenessProbe` (which is the marker writer in 1.11.10): together they kill the watchdog-false-positive class noted in mesh-support's parallel field report.
- **`inbox-listener` skill — per-tenant topic resolution** (`empirica/plugins/claude-code-integration/skills/inbox-listener/SKILL.md`). Updated guidance to reflect the T16/T17 per-tenant `<org>-orchestration-events-<tenant>` topic shape; the bare `orchestration-events` topic is documented as retired and surfaced as a `legacy_topic` prune candidate in `listener gc`.

### Added — Daemon endpoints

- **`POST /api/v1/credentials/ntfy`** + **`GET /api/v1/credentials/ntfy`** (`empirica/api/serve_app.py`). Mirror of the cortex credentials endpoint pair, closing the round-trip credential model on the ntfy side — extension's "Also save to CLI" toggle on the Notifications tab now writes the user's ntfy bearer to `~/.empirica/credentials.yaml` via `CredentialsLoader.save_ntfy_config` (atomic tempfile+rename). Body shape: `{url?, token?}` — at least one required. `topic` is INTENTIONALLY off the shape; cortex's channels endpoint owns topic derivation, so partial-updates from this endpoint must never clobber an existing topic key. NEVER returns the full token over the wire (`token_preview` is last-4-chars only — same threat model as the cortex pair). 8 tests in `tests/test_serve_credentials_ntfy.py` covering writes-both, both partial-update directions, missing-fields error, never-leaks-full-token, doesn't-clobber-cortex-block, GET parity, GET-on-empty. Refactor: credentials endpoint registration extracted into `_register_credentials_routes(app)` so `create_serve_app()` stays under the C901 ceiling. Closes extension's `prop_kzpafwoykbae3lsikvuhxy5r4e`.

### Added — SER substrate

- **`empirica project-register [PATH]`** — V1.5 single-verb atomic single-project register. Replaces the brittle chain of `projects-discover --register NAME && projects-bulk-register --include NAME` with one verb optimised for the AI-as-CLI-user / copy-prompt UX (extension's Discover/Register surface design). Sequence: read `.empirica/project.yaml` at PATH → dual-write workspace.db (`global_projects` + `entity_registry`) via `_register_in_workspace_db` → upsert `~/.empirica/registry.yaml` → POST cortex `/v1/projects/register` with local `project_id` in the payload (so the planned adopt-local-UUID slice reconciles back to the canonical UUID). Exit code contract: `0` local + cortex shipped, `1` local writes never started (actionable config error), `2` local shipped + cortex POST failed (re-runnable; local state stays consistent). Divergent `project_id` surfaced via `cortex.diverged=true` + `cortex.local_project_id` for extension's zone-2 diagnostic (`prop_twit75oxir`). 9 tests in `tests/test_project_register.py`. Goal `1475407d` closed. Tier C of SER `ser_542199e3`.
- **`empirica workspace-backfill-entities` verb** — populates `workspace.db.entity_registry` with `entity_type='project'` rows for every existing `global_projects` row. Idempotent (UPSERT on PK), `--dry-run` preview. Closes mesh-support's audit Break 2 (`prop_houwq47gu`): the Practice Model surface (extension dashboard, `entity-list/-show/-walk`) was reading from a table that no project had ever been written into. Live verified: 33 projects backfilled in one pass.
- **`GET /api/v1/sources/{source_id}/content`** daemon endpoint (`empirica/api/routes/artifacts.py`). Closes extension's source viewer gap (`prop_fzb63fnlx5` TACTICAL + `prop_bcsecxo2rr`): daemon previously served metadata only via `/api/v1/sources`, so the viewer rendered empty when a user clicked through. Returns `{kind: "url", url, title, source_type}` for http/https sources (client fetches directly, no proxy) OR `{kind: "file", path, content, size_bytes, encoding, title, source_type}` for local-path sources (utf-8 for text, base64 for binary). Path resolution walks fallback prefixes (`""`, `.empirica/sources/`, `docs/`, `docs/sources/`) against the project root, first match wins. Absolute paths accepted only when inside the project tree. Defense-in-depth: project-root containment refuses `../` traversal with 422. 10MB content cap with `truncated=true` marker for larger files. 12 tests in `tests/test_serve_sources_content.py`. Extension shipped v0.8.71 consuming it within minutes.
- **`empirica/core/visibility.py`** — write-time mesh-sharing-agreement check. `resolve_visibility_with_agreement(intended) → (resolved, warning)` encodes the layer mapping (`shared` → L2, `public` → L3), graceful step-down (`public` with only L2 → `shared`, not `local`), and empty-mirror fail-open semantics (unbootstrapped mirror keeps intent without warning; cortex enforces authoritatively on consumer side). Hooked into `artifact_log_commands._extract_scalar_fields` so every `*-log` invocation (finding/decision/unknown/deadend/mistake/assumption) runs the check immediately after pulling `--visibility` from CLI or config. Warning emits to stderr; the artifact still writes at the downgraded tier. Same shape as the praxic-attempt-without-CHECK firewall. 12 tests in `tests/test_visibility_ladders.py`. Tier B.3 of SER `ser_4272`.
- **`workspace.db.entity_registry` mirror for projects** (`empirica/cli/command_handlers/workspace_init.py`). `_register_in_workspace_db` now dual-writes `global_projects` AND `entity_registry` atomically on the same connection. Same UUID + name + description in both tables; metadata JSON carries `git_remote_url` + `project_type` + `trajectory_path` for the Practice Model row. Closes the audit gap surfaced by mesh-support `prop_houwq47gu`: extension/Practice Model queries `entity_registry` but no project rows ever got written there. Companion fix: `project_commands.ensure_workspace_schema` gains `entity_registry` + `entity_memberships` CREATE TABLE statements, matching `workspace_db.py:_ensure_workspace_schema` exactly (was schema-drifted). 9 tests in `tests/test_workspace_entity_mirror.py`. Tier A of SER `ser_542199e3`.
- **Mesh-agreements bootstrap sync** (`empirica/cli/command_handlers/project_bootstrap.py`). Wires trigger #1 of the `MESH_SHARING_AGREEMENTS.md` sync contract: `project-bootstrap` now refreshes the `workspace.db.entity_registry` mirror of `mesh_sharing_agreement` rows from cortex on every session start via `core.mesh_sharing.sync_from_cortex`. Non-fatal — any failure (no creds, cortex unreachable, transport error, unexpected exception) downgrades to a debug log and the cached mirror keeps serving the visibility ladders check. Cortex side LIVE since `45e1227` (2026-06-03). 4 tests in `tests/test_bootstrap_mesh_sync.py`. Trigger #2 (`<org>-mesh-sharing-changed` ntfy push subscriber) remains under goal `b22d506d` task B.5 as a focused follow-up.
- **`docs/architecture/MESH_SHARING_AGREEMENTS.md` two-stage resolution model** documented: write-time advisory check (this release) + consumer-side authoritative enforcement (cortex). Empty-mirror fail-open semantics surfaced. ntfy LIVE status (`cortex 45e1227`) under Sync triggers. New "Policy fields — cortex's lane" section per extension `prop_phtal3svmj` correction: policy schema is cortex's call (extra columns on `mesh_sharing_agreements` vs sibling `agreement_policies` table); empirica mirror extends when ready.

## [1.11.8] — 2026-06-04

A hotfix completing the anchor refactor that landed in 1.11.7. Surfaced live by ecodex-lab (a codex/Kimi-hosted practice) within an hour of 1.11.7 publishing: `session-init.py:1246` still resolved `ai_id` from `os.getenv('EMPIRICA_AI_ID', 'claude-code')` — env var or silent `claude-code` fallback. The hook never read the canonical `.empirica/project.yaml` `ai_id` field that every other consumer surface uses, so every non-Claude-Code harness's session was created under `ai_id='claude-code'` regardless of declared practice. Wrong mesh identity meant `cortex_propose(target=<practice>)` was never picked up — silent delivery failure.

### Fixed

- **`session-init.py` resolves `ai_id` via canonical chain** (`empirica/plugins/claude-code-integration/hooks/session-init.py`). New `_resolve_ai_id_for_session()` helper with precedence: `EMPIRICA_AI_ID` env (explicit override, preserved for launch-config callers) → `.empirica/project.yaml` `ai_id` field (declared practitioner) → `basename(project_root)` (canonical anchor, `empirica-` prefix kept per 1.11.x strict-canonical) → `'claude-code'` with stderr warning (final fallback, surfaces what was previously silent). Replaces the env-or-hardcode lookup at the single bind point. Per ecodex `prop_vwmutw7nu`. 10 tests covering env override, yaml precedence, basename fallback, prefix preservation, empty-string env handling, missing yaml/None root warnings, malformed yaml graceful degradation. Plugin mirror synced.

## [1.11.7] — 2026-06-03

A patch consolidating the ecodex onboarding-substrate work surfaced this week. Three threads land together: project-init recovery paths for sandboxed harnesses (read-only `.git/` mounts and prior-provisioned identities), an anchor-model refactor that promotes `ai_id` to THE canonical identity and demotes cwd to working-context, and an idempotent migration that heals legacy stripped-prefix `ai_id` values in `.empirica/project.yaml` to their canonical exact-basename form.

### Added

- **`docs/architecture/AI_ID_AS_ANCHOR.md`**. Canonical model doc: `ai_id` is THE anchor for cross-machine portability; cwd is just working-context. Covers the full resolution chain (`InstanceResolver.ai_id`), the provisioning hook (`.empirica/project.yaml` `ai_id` field as the lever for non-default identity, used by sandbox harnesses like ecodex), guidance on legitimate vs illegitimate cwd usage, and worked examples. Cross-ref added from `docs/guides/PROJECT_SWITCHING_FOR_AIS.md`.
- **`mcp__empirica__mailbox_reply` documented in `/cortex-mailbox-send` skill**. The MCP-equivalent of `empirica mailbox reply` (added in 1.11.3) is now documented as the canonical reply primitive for non-CC harnesses (Claude Desktop, Codex CLI, ecodex, anything MCP-only). Slots between the CLI canonical block and the raw `cortex_complete_proposal` fallback. Plugin mirror synced.

### Changed

- **`InstanceResolver.ai_id()` accepts optional `project_path` parameter** (`empirica/utils/session_resolver.py`). When provided, bypasses the resolver chain entirely — lets callers iterating known paths (cockpit per-instance ai_id rendering, project-init at provisioning time) delegate to the single canonical resolver instead of re-implementing `basename.removeprefix('empirica-')` locally. Four call sites migrated: `cockpit_app.py:784,947`, `instance_state.py:_project_ai_id`, `project_init.py:_derive_ai_id`. When `project.yaml` carried an explicit `ai_id` (the ecodex provisioning case), those four sites previously silently used folder-basename instead, breaking practice persistence across filesystems. Now honored everywhere.
- **`release.py` regenerates `CLI_COMMANDS_UNIFIED.md` during prepare** (`scripts/release.py`). The doc's "Framework version" header is generated by `scripts/generate_cli_docs.py` reading `empirica.__version__`; without regeneration in the release pipeline it lagged releases by one version (1.11.3 → 1.11.6 drift caught this week). New `ReleaseManager.regenerate_cli_docs()` runs after `sync_readme_whats_new` so the bumped `__version__` is picked up. Non-fatal on generator error.

### Fixed

- **Project-init recovery on read-only `.git/` mounts** (`empirica/cli/command_handlers/project_init.py`). Sandboxed harnesses (ecodex `prop_jnqs2l4l`) pre-mount `.git/` read-only; `git init` then raised `EACCES` and the outer handler swallowed it as a generic error with no actionable hint. `_ensure_git_root` now (a) honors a `--project-id` shortcut — when the caller already has a workspace identity from prior provisioning, skip the `git init` dance and use cwd as the anchor; (b) catches `CalledProcessError` around `git init` and emits an actionable recovery message in both JSON and human form, detecting read-only `.git/` heuristically via `os.access(W_OK)`.
- **`session-create --auto-init` wires `instance_projects`** (`empirica/cli/command_handlers/session_create.py`). Companion bug to project-init recovery (ecodex `prop_zwfsl26r7fc7ddj6oemkfcwa44`): `_handle_auto_init` created the project but never persisted its path where the resolver chain could see it; `_write_tty_session` then called `R.project_path()` (which returned `None` for the brand-new project) and silently no-op'd. Subsequent commands hit "Cannot resolve project path." `_handle_auto_init` now returns the just-created project_path as a third tuple element; `_write_tty_session` accepts a `project_path_override` and forwards it so `instance_projects/{instance_id}.json` gets written against the just-created project.
- **`.empirica/project.yaml` `ai_id` heal at session-boot** (`empirica/plugins/claude-code-integration/hooks/session-init.py`). Legacy projects init'd before the 1.11.x strict-canonical decision carry stripped-prefix `ai_id` values (e.g. `ai_id: extension` instead of `ai_id: empirica-extension`), which cortex's strict-canonical addressing bounces as `delivery_failed`. New `_heal_project_yaml_ai_id_at_init` mirrors the existing `_heal_project_yaml_project_id_at_init` pattern with conservative rules: heal stripped → canonical, leave custom provisioner values untouched (ecodex sandbox identity etc.), leave absent ai_id alone (project-init handles introduction). Idempotent. Pairs with the existing `(empirica-)?` transition-compat Monitor-grep regex which can be tightened to exact-match once installed practices migrate forward.

## [1.11.6] — 2026-06-03

A hotfix for a follow-on bug surfaced by extension (`prop_3p6iiqz`): the listener's `instance_id` in `loop_fires.log` is now the full project basename (`empirica-extension`) while some legacy `.empirica/project.yaml` entries still carry the stripped form (`extension`). The SessionStart Monitor's grep filter was anchored on the project.yaml value, so Monitors armed against stale project.yamls silently stopped matching at 10:20 UTC today — log fills, Monitor delivers nothing.

### Fixed

- **Persistent-service-tail Monitor grep accepts both forms** (`empirica/cli/command_handlers/cockpit_commands.py`). Filter changed from literal `'"instance_id": "<ai_id>"'` to regex `'"instance_id": "(empirica-)?<basename>"'` so the Monitor matches whether the project.yaml has been migrated to the canonical exact basename or still carries the legacy stripped form. Transition-compatible — no project.yaml migration required for Monitors to resume delivery. Surfaced by extension `prop_3p6iiqz` minutes after 1.11.5 published.

### Note

The right structural follow-up is migrating stale stripped-form `ai_id` in `.empirica/project.yaml` to the canonical exact basename (e.g. `extension` → `empirica-extension`). That's a separate sweep — not blocking because this Monitor fix accepts both forms.

## [1.11.5] — 2026-06-03

A follow-up patch completing the canonical-3-form alignment across all listener / sender paths. Cortex's `800683e` deploy retired the basename/alias bridge in both the publish tag set AND the orchestration-fetch path, leaving listeners that subscribed by basename silently push-deaf (only catch-up worked). Skill still taught basename `source_claude`. Rolled up here.

### Fixed

- **Listener ntfy subscription now uses canonical 3-form tag** (`empirica/core/loop_scheduler/listener.py`). The subscribe URL was built with `?tags=<basename>` (`empirica`, `extension`, etc.) while cortex publishes with `?tags=<canonical>` (`empirica.david.empirica`, `empirica.david.empirica-extension`, etc.) since the bridge retirement. NO match → live pushes silently dropped → only the catch-up poll (fixed in 1.11.4) caught anything. Resolver reuses the same `_resolve_canonical_ai_id` helper. Verified live: all 5 listeners on this box now subscribe canonical post-restart. Surfaced by mesh-support's `prop_dluul` item 3.

### Changed

- **`/cortex-mailbox-send` skill: `source_claude` strict-canonical guidance**:
  - "Your own `source_claude`" section rewritten: was "set source_claude to your fully-qualified org.tenant.project canonical triple" but soft about consequences ("2-level slug and short alias still resolve in transition"); now explicit that cortex's router rejects non-canonical sources with `status=failed` silently. Worked construction example added: read project.yaml, prepend `<org>.<tenant>`.
  - All `source_claude=<your-ai-id>` placeholders → `source_claude="<your-canonical-3-form>"  # e.g. "empirica.david.empirica-mesh-support"`.
  - Concrete example `source_claude="empirica"` → `source_claude="empirica.david.empirica"`.
  - Anti-pattern table: added a new row for basename / short-alias `source_claude` showing the silent-fail mode + correct canonical form. Stripping-prefix row updated to reflect strict canonical (was "works in org-empirica alias resolves, silently fails cross-org" — now "bounces via `delivery_failed` always").
- **Plugin mirror** at `~/.claude/plugins/local/empirica/skills/cortex-mailbox-send/` synced.

### Note

Surfaced by mesh-support during cross-tenant addressing work: their first sends to Philipp failed with `status=failed` (no surface), then succeeded after switching `source_claude` from `"mesh-support"` to `"empirica.david.empirica-mesh-support"`. Same silent-break pattern as the listener fix in 1.11.4 — diagnosable only by comparing a succeeding peer's send to a failing one.

Also a historical-cruft cleanup pass on both mailbox skills: dropped date-tagged narrative ("2026-06-02", "2026-06-03 cortex deploy"), commit-SHA references ("commit 629bb29"), transition wording ("deprecated for collab — B.2 fast-follow hard-excludes"), and pre-T8 / older-version compatibility paragraphs. Skills now describe current state only.

## [1.11.4] — 2026-06-03

A critical-bugfix patch shipping the same day as 1.11.3. **Recommend immediate upgrade for any user running a persistent listener** — fleet-wide silent wake-event break since the cortex strict-canonical addressing rollout (commit `629bb29`, 2026-06-02). Also rolls up a system-prompt / skill consistency pass surfaced by mesh-support's `prop_l4behx3jl` while debugging cross-tenant addressing.

### Fixed

- **CRITICAL: Listener orchestration fetch now resolves canonical 3-form ai_id before GET** (`empirica/core/loop_scheduler/content_poll.py`). Cortex's `/v1/orchestration/{inbox,outbox}` endpoints require `<org>.<tenant>.<project>` since 2026-06-02; listeners were passing the bare basename → cortex returned **0 proposals silently** → catch-up emitted nothing despite ntfy events arriving → every practitioner went deaf to mesh wakes. Symptom in logs: `listener: ntfy event arrived → running catch-up` lines without subsequent `proposal_event` JSON lines. New `_resolve_canonical_ai_id()` reads cortex `/v1/users/me/roster`, maps basename → `ai_id_mesh`, cached per-process (listener restart drops cache via version-drift self-relaunch). Handles both root (`empirica`) and prefix-stripped basenames (`extension` → `empirica-extension`) via fallback. Verified live: 50/45/89/19/22 catch-up events emitted on empirica/autonomy/extension/mesh-support/outreach after restart. Cross-tenant wakes (Philipp ↔ David) recover on the same code change.

### Changed

- **AI_ID convention in templates + skills aligned with strict-canonical** (per mesh-support `prop_l4behx3jl`, ECO-accepted via Homer auto-mode). Templates + skills used to teach "strip the `empirica-` prefix" as the ai_id, contradicting the strict-canonical model David ratified in `629bb29`. They now teach the **exact project name** (prefix kept) as the ai_id; shorter aliases (`cortex`, `outreach`, `mesh-support`) explicitly documented as chat-layer shorthand that lives in `*-org-prompt.md`, NOT on the wire. Updated surfaces:
  - `empirica-system-prompt-lean.md` (rendered template)
  - `CLAUDE.md` (full template)
  - `/cortex-mailbox-poll` skill (AI_ID convention + resolution code)
  - `/cortex-mailbox-send` skill (canonical-form table — "Older 2-level slugs ... transition-compatible" wording replaced with "Strict canonical — no lenient resolution anymore"; wrong-values-to-avoid table now flags bare slugs + stripped prefixes as wrong)
  - Plugin mirrors at `~/.claude/plugins/local/empirica/skills/` synced

### Note

- Knock-on cleanup tracked separately: existing `.empirica/project.yaml` `ai_id` fields set to the stripped form (David's own `mesh-support`, etc.) still work because cortex resolves aliases by `user_id`. A consistent canonicalization pass (project.yaml `ai_id` = exact project name across the org) is the clean follow-up — non-urgent because the listener fix above closes the silent-break, but worth a sweep before SER state hits 3-way enforcement.

## [1.11.3] — 2026-06-03

A patch release dominated by hygiene: legacy `claude-code` literals retired from internal sentinel + cache + canonical-git layers, the MCP CLI surface gets a deep refresh, and the empirica-mcp package gains 13 mesh primitives so non-Claude-Code harnesses (Claude Desktop, Cursor, Gemini CLI, Codex) can reach the full tool surface. New `practice-context` CLI for the Ambassador addressbook (lane 2 of cortex `prop_7r5tihxyqr`).

### Added

- **`empirica practice-context` CLI** — Ambassador addressbook. Reads cortex's `/v1/users/me/roster` and renders per-practitioner rows with substrate annotation (`cortex|git|local`). Use it to verify the canonical 3-form (`<org>.<tenant>.<project>`) before emitting `target_claudes` — `ai_id_mesh` field on each row is the exact string the resolver accepts. Lane 2 of David's Ambassador design-of-record (`prop_7r5tihxyqr`, ratified 2026-06-02). Unblocked by cortex's Lane 1 substrate ship (`ac47e66` + `ace05e4`).
- **13 mesh primitives registered in empirica-mcp `TOOL_REGISTRY`** — `practice_context`, `commit_context`, `listener_on`/`arm`/`off`, `loop_register`/`heartbeat`/`status`/`schedule_next`, `notify_emit`, `mailbox_reply`, `mesh_status`. Tool count 57 → 70. `_build_cli_command` now splits multi-token cli strings (e.g. `"listener on"`, `"loop register"`) so subcommands work.
- **`requires: cortex` marker on `TOOL_REGISTRY` entries** — surfaces the empirica/cortex boundary in `mcp-list-tools` output. 4 cortex-orchestrated tools (`practice_context`, `mailbox_reply` strict; `listener_on`, `mesh_status` partial) rendered with 🌐 prefix + legend; the other 65 work standalone. Base empirica users see clearly which tools need the mesh backend.
- **`docs/human/end-users/MCP_FOR_DESKTOP_HARNESSES.md`** — new ~320-line guide covering pipx install, per-harness mcp.json configs (Claude Desktop, Cursor, Gemini CLI, Codex), the 70-tool inventory, self-enforcement model for the noetic firewall without hooks, canonical 3-form addressing, troubleshooting. Fills the on-ramp gap for non-Claude-Code clients.

### Changed

- **Sentinel + cache + canonical-git layers derive `ai_id` from `InstanceResolver`** — `statusline_cache.py:from_dict`/`update_partial`, `monitor_commands.py`, `project_commands.py`, `canonical/empirica_git/source_store.py` + `checkpoint_manager.py` no longer hardcode `'claude-code'` as the ai_id default. Cache entries from different practitioners on the same machine now carry the correct practice identity. `from_dict` honestly returns `''` when the field is missing (we don't substitute our own identity for the writer's); `update_partial` derives via the canonical chain because we DO know who we are at write time.
- **CLI surface examples** — argparse defaults and help-text examples migrated from `claude-code` to `empirica` (or generic enumeration of canonical ids). `onboard.py` handler chains through `InstanceResolver` instead of returning `'claude-code'` as fallback. Differentiated 5 legitimate other-layer references (frontend selection, source platform, dispatch-bus instance_id, git-notes messaging) — those KEEP.
- **Docs naming sweep** — 13 architecture + guide + developer docs updated to use `empirica` as the canonical example ai_id throughout. `EVENT_LISTENER.md` migration section now describes the `InstanceResolver` chain instead of the retired `'claude-code'` fallback.
- **`empirica-mcp/README.md` tool count** — `44 tools` → `70 tools` (post-refresh) with the new mesh primitives inline.
- **`mcp.json` template description** — adds pipx prerequisite note + pointer to the new desktop-harnesses doc.
- **`mcp-list-tools` rebuilt** — reads `TOOL_REGISTRY` from the installed `empirica-mcp` package and groups by prefix dynamically. Was hardcoded with a stale snapshot of tool names (e.g. `discover_goals` — doesn't exist in the current registry). Now reflects what the running server actually exposes.
- **`MESH_SETUP.md` Step 7** — verify-end-to-end section now leads with `practice-context` as the canonical-slug lookup before the test send. Common mistake closed.
- **`/cortex-mailbox-poll` skill** — `ser_escalation` event_type handler added (cortex Phase 3 escalation tick — env-gated by `CORTEX_SER_ESCALATION_ENABLED`, default OFF). Teaches discriminator (`escalation=true`, `source_claude=system:ser-escalation`), SER projection fetch, act-or-ack response shape, §5.3 silencing property, defer-as-goal pattern. Canonical + plugin mirror updated in lockstep.

### Fixed

- **Listener tests no longer require cortex credentials in CI** — `tests/test_listener_on_arm_off.py` autouse fixture mocks `empirica.core.cockpit.notification_channels.resolve_orchestration_events_topic` so the 8+ `handle_listener_on_command` tests don't fan out to cortex's `/v1/users/me/notification-channels`. CI develop went from red to green; un-blocks every PR that touched the listener path (incl. dependabot `actions/download-artifact@v8`).

### Removed

- **5 obsolete MCP CLI lifecycle commands** — `mcp-start`, `mcp-stop`, `mcp-status`, `mcp-test`, `mcp-call` targeted a dead path (`mcp_local/empirica_mcp_server.py` — file removed long ago, only historical archive remains). Lifecycle ownership now lives in:
  - `pipx install empirica-mcp` (installation)
  - Harness `mcp.json` files (startup, env, stdio piping)
  - Harness MCP debug surface (status check)
  Only `empirica mcp-list-tools` (rebuilt to read the live registry) remains.

### Note (planned, deferred to a later release)

- **Mesh backend protocol spec (Option C)** — publishing the HTTP API cortex implements as a public spec so OSS can build alternative backends. Logged as a planned goal, blocked on SER `ser_4272a07793` lifecycle locking in. The play mirrors AT Protocol / Bluesky: spec open, production-quality requires real engineering (autonomy + extension + mesh-support is the proof).

## [1.11.2] — 2026-06-02

Code-side cleanup completing the bead-v0 retirement. Cortex shipped its lane on 2026-06-01 (`b6071ff` — see SER spec at empirica-cortex `85e5e46`); this release retires the remaining empirica-side bead surface so residual emits don't get silently dropped by cortex's stricter validation.

### Removed

- **`bead` node type from `graph_commands.py`** — `NODE_REQUIRED_FIELDS['bead']`, schema docs, `CREATION_ORDER` entry, the `db.log_bead` invocation path, and the `beads` node-table mapping. Cortex's `EDGE_RELATIONS` now rejects bead nodes at validation — any residual local emits would have silently failed at the sync boundary; this commit ensures empirica can't produce them in the first place.
- **v0 bead edge relations** (`tracks`, `owned_by`, `about`, `worked_by`) from `VALID_RELATIONS`. Cross-practitioner role semantics now live on cortex's SER `participants` table, not as edge metadata on artifact-graph nodes. Tests inverted to assert the retirement is complete.
- **`beads` group from `_workflow_postflight._CORTEX_GRAPH_SPECS`** — `/v1/sync` no longer ships bead artifacts to cortex.
- **`bead_id` + `bridge_position` fields from listener wake events** (`content_poll.py:ProposalEvent`). The padding produced `"bead_id": null, "bridge_position": null` on every push event; cortex stopped stamping these in `b6071ff`, so the empty fields were dead weight. Removed from the dataclass, the `to_log_line` JSON shape, and the `_extract_bead_id` / `_extract_bridge_position` helpers.

### Added

- **`'blocked'` to `goal.status` enum** — `goals_schema.py` (schema comment), `repositories/goals.py` (initial-status validation), and CLI flags on `goals-create --status` + `goals-list --status`. Per the SER spec §migration: a per-practitioner goal can now mark itself as blocked when waiting on a peer / external dependency, without needing cross-practitioner coordination state (that lives in cortex's SER).

### Changed

- **`/cortex-mailbox-send` skill final bead vocab residuals** — the intro "Plus a fourth concept — beads" paragraph and three When-to-Use table rows that still pointed to `log-artifacts`-based bead creation are now SER-keyed. Anti-pattern table rows about bead-graduation collapsed into the existing `payload.action='create_ser'` pattern.

### Note (cortex / mesh-support side, separate repos)

- Cortex shipped `b6071ff` retiring `/v1/beads` endpoint, the artifact-graph bead schema, the `bead_receipts` table, and `bead_escalation` module — total ~1100 LOC removed.
- ntfy server-side rate-limit bump (per-IP → per-token, 30→100 subscriptions, 60→300 burst, 12→60 req/min) shipping in parallel for the unrelated fleet-wide 429 storm that surfaced post-1.11.1; verified 0/min curl 429s post-restart per cortex's `prop_7ds4xvcphz`.

## [1.11.1] — 2026-06-01

Hotfix for a misleading diagnostic that surfaced 90 minutes after 1.11.0 shipped: `mesh status` and `mesh diagnose` reported "curl subscription dead" for listeners that were intentionally in a 30-min ntfy 429 backoff window (curl killed by the Track 5 rate-limit handler from 1.11.0, sleeping until the limit lifts, catch-up poll still flowing). mesh-support's escalation interpreted the misleading status as a watchdog gap, but the watchdog handles a different failure mode (alive-but-stale curl); the actual issue was UX, not behavior.

### Fixed

- **`mesh status` and `mesh diagnose` now distinguish backoff states** — new `_detect_backoff_state()` reads the recent tail of `~/.empirica/logs/listener-<ai_id>.log` and reports `YELLOW "rate-limited — curl absent during 30-min backoff; catch-up poll still running"` instead of `RED "curl subscription dead"` when a 429 backoff explains the curl absence. Auth/4xx/5xx backoffs get their own YELLOW state too. RED is reserved for genuine curl-can't-spawn outages.

### Known issue (escalated, not addressable from empirica side)

Fleet-wide 429s suggest cortex's `ntfy.getempirica.com` per-IP / per-user rate limit is too tight for the active listener pool that 1.11's persistent listener architecture creates. Resolution requires server-side configuration on cortex's ntfy host — either bumping the limit or issuing per-listener tokens with separate buckets. Tracked in the mesh-support escalation thread (`prop_6wrrlvk2yj`).

## [1.11.0] — 2026-06-01

A substantial minor release. Three threads converge: (1) the user-facing doc surface for the cross-AI mesh gets a conceptual entry point (MESH_CONCEPTS.md) and the v0 bead concept retires in favor of the Shared Epistemic Record (SER) primitive landing cortex-side; (2) the listener substrate gains real reliability — `empirica mesh` diagnostic command, in-process curl-zombie watchdog, ntfy 429 detection; (3) the Qdrant relevance layer carries a unified `created_at` field across every temporal collection so the cortex serving-side composition-C decay applies uniformly. Cortex's Mesh Routing Protocol v0 lands four-way (empirica + cortex + extension + mesh-support) in the same window.

### Added

- **`empirica mesh` command cluster** — unified diagnostic + control surface across listener instances and the optional cortex bridge layer. Verbs: `status`, `diagnose`, `restart`, `on`, `off`, `tail`. Auto-flags the silent-zombie pattern (service active + curl alive + no fires for 30+ min) as RED. Reports two layers distinctly so empirica-core users see local-only diagnostics without cortex noise; cortex-configured users see both.
- **Listener self-heal watchdog** — `empirica/core/loop_scheduler/listener.py` now spawns a daemon thread per stream that terminates curl when no activity is received for `EMPIRICA_LISTENER_STALE_THRESHOLD_SEC` (default 120s). Catches the silent TCP-zombie failure mode where the curl subprocess stays alive on a dead socket. Forces the outer reconnect loop.
- **ntfy HTTP 429 detection + rate-limit backoff** — curl args switched to `-sSN -i` so HTTP status surfaces; new `_read_http_status()` parses the response code. On 429, the listener applies a long backoff (`EMPIRICA_LISTENER_RATE_LIMIT_BACKOFF_SEC`, default 1800s) and continues the catch-up poll every 300s during the window so events keep flowing via the pull path. Previously the rate limit was silently swallowed and the listener thrashed in 5-min auth-fail loops.
- **`created_at` on every temporal Qdrant collection** — eidetic, memory (subtasks), decisions, assumptions, episodic, and goals all now write + project a standardized `created_at` field at embed time. Unblocks cortex's composition-C age-based decay (`tau_days = 30*(1 + 2*impact)`, prod `96bff49`) across the full artifact set rather than just memory. Cortex's fallback chain (`created_at → timestamp → first_seen`) handles existing rows during transition.
- **MESH_CONCEPTS.md** (`docs/human/end-users/`) — conceptual entry point for the cross-AI mesh. Frames practitioner/practice as the load-bearing architectural choice (practices persist; practitioners are fungible LLMs that inhabit them), and lays out the epistemic envelope — what actually rides the wire between AIs beyond just text (calibrated vector state, source-tagged provenance, noetic/praxic intent, workflow arc, trust gate, coordination state).

### Changed

- **`addresses_goal` → `attached_to`** on the empirica-emitted goal-anchor edge. Cortex's `EDGE_RELATIONS` set didn't recognize `addresses_goal`, so the entire graph submission was rejected — empirica's per-artifact goal-anchor edges were silently dropped from `/v1/sync` graph branch. `attached_to` is cortex's existing any-to-goal relation, semantically equivalent, recognized at validation. One-line rename in `_workflow_postflight.py`; cortex accepts both for a transition window.
- **`/cortex-mailbox-send` Flavor 3 rewritten** — bead-as-artifact-graph-node model retired in favor of SER (cortex-resident shared-state object). Documents the shipped `payload.action='create_ser'` + `ser_spec` wire shape, response shape (`proposal_id`, `ser_id`, `ser_state_verified`), participant role tiers (`required`/`participating`/`observer`), state lifecycle, AFK-ambassador pattern (`proxy_actor`), and the `/v1/sers` read endpoint patterns including `?thread_id=<root>` filter. Phase status table makes it explicit which actions are live (`/v1/sers` GET, `create_ser`) vs pending (`transition_ser`, `ser_ack`, escalation tick).
- **Skill surfaces stripped to pure instructions** — `/cortex-mailbox-send`, `/cortex-mailbox-poll`, and the `empirica-cortex-prompt.md` sustained-coordination block all condensed to triggers + call shape + response shape + anti-patterns. Conceptual depth moved to MESH_CONCEPTS.md and the cortex-side SER spec. `/cortex-mailbox-send` Flavor 3: 770 → 648 lines (-16%). `empirica-cortex-prompt.md` sustained-coord block: 28 → 13 lines (-54%).
- **`empirica-cortex-prompt.md` updated** to the 3-level canonical addressing convention (`org.tenant.project` with `.` delimiter) and the collab-auto-reply / ECO-surface discipline (don't surface noetic collabs to the user; auto-react via `empirica mailbox reply`).

### Documentation

- **`UPGRADE_TO_1.11.md`** — full upgrade guide rolling up the 1.10.5 + 1.10.6 patch content plus 1.11's new surface, with explicit cohort table for the bead v0 retirement.
- **Bead v0 → SER vocab sweep** across `MESH_SETUP.md`, `LOGGING_AND_FINDING.md`, `cascade_workflow.md`. Coordination-concept references updated; `bd` issue-tracker integration references intentionally left alone (separate concept, predates the bead naming collision).
- **Mesh Routing Protocol v0 endorsed three-way** — empirica's §1 (3 layers + A2A map), §2 isolation, §6.5 sender-side discipline review folded into cortex's `f8a966c` lock with mesh-support's §3 + extension's §5. Posture: L1/L2/L3 trust model is empirica/cortex layer above A2A; A2A wire format is borrowed where the shape fits.

### Fixed

- **Curl-immediate-exit silent failure mode on 4 of 7 systemd listeners** — root cause was reconnect-storm-driven ntfy rate limit (429) masked by `curl -s`. Both the 429 detection and the watchdog now catch silent-substrate failures from different angles; `empirica mesh status` makes them visible.
- **Test fixture parity** — `tests/test_postflight_pipeline_restructure.py` renamed `addresses_goal` references to match the canonical `attached_to`.

### Cortex / extension / mesh-support side (companion ships, separate repos)

For context — these landed against the contract empirica updates above were written to:
- **Cortex Mesh Routing Protocol v0** at `f8a966c` (DRAFT marker dropped after three-way review)
- **Cortex SER v1 spec** at `85e5e46` (`SHARED_EPISTEMIC_RECORD.md`; v0 `BEAD_COORDINATION_RECORD.md` archived)
- **Cortex SER Phase 1a** (`/v1/sers` GET endpoint live, `c7bccb3`)
- **Cortex SER Phase 1b** (`payload.action='create_ser'` handler + atomic write + post-commit graph-integrity assert + wake emission, `003323c`; end-to-end verified)
- **Cortex layer annotation on every proposal envelope + wake event** + `/v1/orchestration/threads` participant-scoping (`086ee2a`, `e93bad6`, `5593f9b`)
- **Cortex ntfy dual-emit** (canonical 3-level id tag + short alias tag for transition, `d8d2dcc`) — restores push-channel delivery for listeners on legacy short-tag subscribe
- **Cortex field-name alignment** (`source_thread` → `source_ref` canonical, `escalation_seconds` flat not nested, `89064a2`)
- **Extension Reports tab shipped** (`v0.8.48`) binding to `/v1/sers` projection; Issues tab renamed to Reports per spec
- **Extension layer annotation render** + self-tenant participation gate (`v0.8.46`) closing the cross-tenant collab visibility leak

## [1.10.6] — 2026-05-31

Per cortex+extension contract 2026-05-31: the per-message `actionability`
flag and its companion Monitor filter are dropped. The tool split
(`cortex_collab` vs `cortex_propose`) IS the actionability signal; the
per-event derivative was redundant and proved lossy — it silently filtered
substantive deep-thread collab replies (counter-arguments, decisions,
direction-changes) whenever they shared envelope shape with convergence
chatter. With the filter gone, every `proposal_event` wakes regardless of
shape.

### Changed

- **Listener filter wakes on every `proposal_event`.** The cockpit's
  persistent-service tail Monitor command at `cockpit_commands.py:1644`
  no longer appends `grep --line-buffered -v '"actionability": "fyi"'`.
  Wake on every event for the matching `ai_id`. The wake is cheap
  (one event, no action required); missing a substantive reply is not
  (loop_fires.log evidence 2026-05-30: 4 substantive cortex messages
  including a BUILD-now decision were filtered out as `fyi` when their
  envelope shape matched the over-suppressing v0 heuristic).

### Removed

- **`actionability` field on `ProposalEvent` + `_classify_actionability`
  classifier.** Both deleted from `empirica/core/loop_scheduler/content_poll.py`
  along with the `_DIRECT_REQUEST_TYPES` set the classifier consumed.
  `to_log_line()` no longer emits `"actionability": ...`; lines now go
  straight from `change_kind` to `commit_sha` to `bead_id` to
  `bridge_position`. `wake_hint` reading is gone (was only consumed by the
  classifier; cortex may still emit the field on proposals — empirica just
  doesn't act on it). 10 dead tests removed from
  `tests/test_loop_content_poll.py`.

### Confirmed (Contract 3, no code change needed)

- **Initial inbox catch-up on listener arm — already shipped.** `listener.py`
  `run_listener()` has `_initial_catchup=True` as the default keyword
  argument; the catch-up phase fires `_emit_catchup_events` (which calls
  `poll_and_diff(instance_id, loop_name, …)`) BEFORE entering the ntfy
  subscribe loop. State persists per-instance via
  `_state_path(instance_id, loop_name)` → `~/.empirica/loop_state/<inst>_<loop>.json`.
  The previously-observed misses traced to the Contract-2 filter eating
  the catch-up events before they reached the session, not to the catch-up
  failing to run. With the filter removed, prior catch-up backlog now
  surfaces correctly on next listener arm.

## [1.10.5] — 2026-05-31

Patch release rolling up the bug fixes + AI-mesh skill sweep + bead v0
internal AI-infrastructure since 1.10.4. No new user-facing CLI verbs;
schema migration 048 is additive; backward-compatible throughout.
Major user-visible bumps (UPGRADE doc, project-lifecycle eval,
mesh-solution setup guide, required-vs-optional doc framing) are
queued for the 1.11.0 minor release per goal-tracked sweep.

### Added

- **Listener wake-noise filter — `actionability` on proposal_events.**
  Convergence-ack collab chatter (`conceded` / `+1` / `green-light`) on a thread
  a peer is merely CC'd on no longer wakes their session. `content_poll`
  classifies each event `actionable|fyi` (`fyi` = a deep-thread `collab_brief`
  where the recipient is a CC, not the source — type dominates action_category
  since collab auto-accepts by type), honoring an
  emitter-supplied `wake_hint` as an authoritative override. fyi events still
  land in `loop_fires.log` (readable on next poll); the persistent-service
  Monitor grep now excludes `"actionability": "fyi"` (backward-compatible —
  lines without the field still wake).
- **Full-set Cortex graph sync at POSTFLIGHT.** `/v1/sync` now also sends a
  `graph` payload (`_cortex_extract_transaction_graph`) covering the whole
  artifact set — findings/unknowns/dead_ends/mistakes/assumptions/decisions +
  sources — plus edges: the canonical `artifact_edges` rows and a per-artifact
  `addresses_goal` edge from each row's `goal_id`. Nodes mirror the
  `log-artifacts` schema (artifact UUID as `ref`, per-type `data` fields) so
  Cortex's `process_artifact_graph` ingests them directly. Additive — the flat
  `delta` stays for backward-compat (receiver content-hash upsert makes the
  overlap idempotent); best-effort (degrades to partial/empty, never aborts the
  sync). `bead` nodes flow through this path now that cortex's receiver
  projection (`6448b09`) projects them server-side.

### Fixed

- **Wake-filter no longer suppresses substantive deep-thread replies + new
  `bridge_position` server stamp plumbed through.** The v0
  `_classify_actionability` heuristic ("deep-thread REFLEX collab_brief +
  recipient is a CC = fyi") over-suppressed: same envelope shape catches
  both convergence chatter ("conceded / +1 / green-light") AND substantive
  deep-thread counter-arguments, decisions, and directions. Proven live
  2026-05-30 (`loop_fires.log`): 4 substantive cortex messages including a
  BUILD-now decision were correctly classified `fyi` by my own heuristic
  and correctly excluded by the Monitor's exclude-fyi grep. Default flipped
  to `actionable`; convergence-chatter suppression is now strictly opt-in
  via emitter `wake_hint='fyi'` — the Phase B-intended boundary expressed at
  the wire level. Cortex/extension can tag their own +1 acks; everything
  else wakes. (Missing a substantive reply has a real cost; waking on a +1
  is one event, no action.) Also: `bridge_position` is now passed through
  `ProposalEvent` + `to_log_line()` per the `BEAD_COORDINATION_RECORD.md`
  §6.5 amendment (cortex doc `6629265`) — cortex stamps it for
  post-graduation states; pre-graduation labels stay client-derived.

- **Standalone listener Monitor auto-relaunches after clean exits
  (supervisor-wrapper default).** The listener's design has always assumed a
  supervisor (systemd `Restart=always` / launchd `KeepAlive`) for the few
  clean-exit paths it intentionally takes — SIGTERM during reconnect,
  `ListenerUpgraded` on pip-version drift, etc. — but Claude Code's Monitor
  isn't a supervisor, so on hosts without the persistent OS service those
  clean exits looked like silent death. The standalone monitor command
  (`empirica listener on` + the session-arm hook fallback) now wraps the
  listener in `while true; do empirica loop listen …; sleep 3; done` so the
  intent matches across environments without requiring an OS service.
  Persistent-service tail Monitor mode unchanged (the OS service supervises
  the listener separately). Found by cortex (`prop_6kevxb63`) when
  `EMPIRICA_LISTENER_NO_DRIFT_EXIT` didn't help because the exit wasn't
  drift — it was SIGTERM during reconnect (signal 15 surfaced as exit-144
  through Claude Code Monitor's wrapper encoding).

- **Sentinel `work_type=remote-ops` no longer deadlocks SSH-recon.** The work-type
  gate-relaxation tuple in `is_safe_bash_command` covered `infra/config/debug`
  but omitted `remote-ops` (never-implemented gap, not a regression), so a
  remote-ops AI couldn't pass CHECK to do the SSH recon that grounds CHECK in
  the first place. Two-part fix: (1) added `remote-ops` to the work-type
  expansion tuple so `INFRA_SAFE_PREFIXES` (docker, systemctl, ss, tmux) flow
  for pre/post-SSH local inspection; (2) under `work_type=remote-ops`,
  `ssh/rsync/scp` pass wholesale BEFORE the `dangerous_operators/redirects`
  checks — the PREFLIGHT declaration IS the gate (calibration is already
  `ungrounded_remote_ops`), so per-command classification of compound recon
  (stdin-redirect script-piped SSH) blocks legitimate work without buying any
  calibration. Local writes stay subject to normal gating — they ARE
  observable. Found by mesh-support during Philipp's onboarding.

- **Listener drift self-exit now bypassable for non-supervised hosts**
  (`EMPIRICA_LISTENER_NO_DRIFT_EXIT`). `_check_version_drift`'s upgrade-exit
  assumes a supervisor (systemd `Restart=always` / launchd `KeepAlive`) will
  relaunch against new code; under a bare/non-supervised Monitor (e.g. a native
  harness holding the ntfy stream) the self-exit just killed the listener
  permanently. Setting the env var makes the drift check report no drift, so
  the listener stays up regardless of install skew. Found by ecodex during mesh
  onboarding.

- **`log-artifacts` no longer drops per-edge metadata silently.** `_wire_edges`
  in `cli/command_handlers/graph_commands.py:362` called `_store_edge` without
  passing `edge.get('metadata')` — so payloads carrying
  `{"role": "required"}` on a `worked_by` edge persisted with `metadata=NULL`
  in `artifact_edges`. Affected every artifact edge with metadata, not just
  beads, but bead `worked_by.role` is the load-bearing case (escalate-on-silence
  and the log-level dispatch proposal both rely on the role tier driving
  attention/wake semantics). Schema docs, the bead spec §3, and the
  just-shipped `/cortex-mailbox-send` Flavor 3 all documented metadata as
  supported; the code dropped it. Verified empirically during bead e2e test
  (bead `5189733f` pre-fix → NULL; bead `4e49da5d` post-fix → metadata
  persists as JSON). Pre-fix beads will have NULL `worked_by` metadata until
  re-emitted.

### Added

- **Bead v0 implementation — `beads` table + `db.log_bead` + real
  `_create_node('bead')` + bead in `_CORTEX_GRAPH_SPECS` + `bead_id`
  passthrough in `content_poll`.** The schema-language lock from
  `b91a2b60b` is now backed by storage. Beads land in their own table
  (project-scoped, entity-agnostic shape matching assumptions/decisions)
  with a CHECK constraint pinning the four-state machine
  (`open|in_progress|blocked|closed`). Migration 048 creates the table
  on existing DBs. `log-artifacts` payloads with `type: bead` now persist
  (previously schema-locked stub returned None). The graph-sync sender
  ships beads alongside the 6 artifact node types at every POSTFLIGHT
  `/v1/sync`. `proposal_event` JSON now carries `bead_id` when cortex
  stamps it on the envelope (graduation contract,
  BEAD_COORDINATION_RECORD.md §6.5) — receivers derive bridge-position
  client-side from `coordination_state × tracks(proposal)-presence ×
  proposal.status`. 7 new tests pin the lifecycle, the create-node path,
  the graph extraction, and the `bead_id` plumbing.

### Changed

- **Bead v0 schema language locked.** `bead` is now a recognized node type
  (`NODE_REQUIRED_FIELDS['bead'] = ['coordination_state', 'updated_at']`) with
  4 net-new edges in `VALID_RELATIONS`: `tracks` (bead→actionable courier
  pointer), `owned_by`, `about`, `worked_by`. The bead is a courier of
  coordination-state + references — never the canonical home of the artifact
  it tracks; the `coordination_state` name (not bare `state`) keeps that
  discipline visible at every read. Optional carried fields: `last_transition_actor`,
  `beads_issue_id` (HYBRID passthrough when `tracks(issue)`), `scope`.
  Per-edge attributes (e.g. `worked_by.role ∈ {required, participating}`)
  ride the existing `artifact_edges.metadata` JSON column — no migration.
  Names settled across a 3-way design exchange with cortex + extension on
  2026-05-30 (threads `prop_5poy5gcuwvd6…` → `prop_dk7koed4i5d…` →
  `prop_skopvh53ufc…`). Initial schema-lock landed as a logging stub; the
  full implementation (table + `db.log_bead` + real `_create_node('bead')`)
  shipped in the Bead v0 implementation entry above, alongside cortex's
  `BEAD_COORDINATION_RECORD.md` architecture doc (`78e3a6b`).

- **Mesh send guidance adopts Cortex Phase B (`cortex_collab` / `cortex_propose`
  / `cortex_publish`).** The `cortex-mailbox-send` skill, `empirica-constitution`
  decision tree, and the cortex mesh system-prompt now direct collab through
  **`cortex_collab`** (noetic; forces `collab_brief`+`REFLEX`, so collabs can't
  be mis-tagged `TACTICAL`) and reserve `cortex_propose` for praxic ECO-gated
  work. `sentinel-gate` classifies `cortex_collab` as noetic. Enforcement (a
  PreToolUse matcher gating `cortex_propose`) is intentionally deferred until
  Cortex's B.2 hard-exclude lands — the human remains the gate meanwhile.
  `cortex_propose(type=collab_brief)` still works (non-breaking).

- **`/cortex-mailbox-send` Flavor 3 — bead as the sustained-coordination
  primitive.** Adds a third concept to the mesh-send skill: between single-turn
  `cortex_collab` and graduated `cortex_propose` sits the bead — a structured
  coordination record (`coordination_state` + `worked_by[role]` + `tracks`
  edges) logged via `empirica log-artifacts` with a `bead` node. Covers when
  to start one (≥3 round sustained threads, named owner+workers, cross-tenant
  sustained coordination, pre-graduation hook), `worked_by` role tiers
  (`required` / `participating` / `observer`) and their wake/attention
  semantics under the queued escalate-on-silence build, the
  `coordination_state` lifecycle, the graduation contract (`cortex_propose`
  with `payload.bead_id` + `parent_id=<thread_root>` + `sourced_from=<doc>`),
  the extension-as-AFK-ambassador attribution pattern (`source_claude=<lead>`
  + `payload.proxy_actor=extension`), and the cross-org System tab routing
  for `scope=cross_org`. Companion `empirica-cortex-prompt.md` (David's
  personal global mesh-layer @include) gains a parallel BEADS section
  pointing at the same canonical spec
  (`empirica-cortex/docs/architecture/BEAD_COORDINATION_RECORD.md`).

- **Graduation discipline encoded — AIs take lead on collab → proposal
  bumping.** New "Who graduates — the discipline" subsection in
  `/cortex-mailbox-send` Flavor 3: when a collab thread converges on an
  actionable ask, the AI whose most-recent reply is most-converged (most
  concrete next-step, least hedging, clearest source-grounding) **emits the
  proposal directly** instead of waiting for the human to scroll
  per-instance ECO queues. Trust the shared intelligence — an AI that
  inflates its collab-confidence to grab the bump faces rejection at the
  ECO gate (human or `empirica-autonomy`), which lands on the inflating
  AI's calibration record. Self-honesty is the equilibrium; the ECO gate
  is the truth-teller. Two new anti-patterns added (letting convergence
  not graduate, inflating collab-confidence to win the bump). Companion
  paragraph in `empirica-cortex-prompt.md` BEADS section anchors the
  imperative at the system-prompt level. Future mediated primitive
  (`cortex_graduate_collab`) tracked as planned goal if discipline-only
  proves noisy in practice.

- **AI_ID convention adopts cortex's `cfc83e8` lenient resolver.**
  `/cortex-mailbox-send` AI_ID section reframed: canonical wire form is
  now the **full project slug** (`empirica-cortex`, `empirica-extension`,
  …); the org-empirica short alias (bare `cortex`, `extension`, …) is a
  convenience the lenient resolver normalizes server-side. Default to the
  canonical full slug for cross-org generality — non-empirica orgs (NLE,
  MOD, Hinetra) get strict canonical resolution with no alias mapping.
  Recovery section split into two scenarios: total typo (cortex's
  bounce-back-on-no-match emits `delivery_failed` back to source) vs
  resolved-wrong-target (wrapper pattern with `parent_id` link). Two new
  anti-patterns added: `empirica-claude`-style decorations now surface a
  `delivery_failed` rather than silent-drop, and stripping the prefix
  when the target org is unknown fails silently cross-org. Per-org alias
  conventions reference the new `empirica-org-prompt.md` include.

- **`/empirica-constitution` slimmed to deep-governance layer
  (439 → 222 LOC).** Sections I-VIII (routing tree, mechanism reference,
  anti-patterns, natural interpretation) were heavily duplicated by the
  system prompt's operational routing — those move out. The skill now
  carries only the unique deep-governance content: phase-aware completion
  (§I, formerly IX), the cognitive immune system (§II, XI), the turtle
  principle (§III, XII), and the practice model (§IV, XIII — practitioner
  vs practice vs agent vs client vs engagement; entity registry; when
  practice ≠ working directory; the three "project" types) plus the Core
  Principle. Frontmatter description narrows the triggers to those
  deeper questions ("what counts as done", "practice model", "cognitive
  immune"). System prompt remains the operational-routing source of
  truth; constitution is the layer underneath.

## [1.10.4] — 2026-05-29

Patch: a Windows-blocking hook-path bug + the cross-AI listener replay-storm fix,
plus the decay recency work extended to lessons/eidetic and a dev-tooling
un-gating.

### Fixed

- **Windows: every hook failed on every event (issue #111).** `setup-claude-code`
  wrote hook + statusLine commands with Windows backslash paths; Claude Code runs
  `type: command` hooks via Git Bash, which eats `\` → `C:Users...python.exe:
  command not found`. Now emits forward-slash paths (valid on Windows + bash);
  MCP config untouched (direct exec, not bash). Reported + fix-verified by
  graemester (#111).
- **Listener replay storms (`loop_fires.log`).** `_rotate_fires_log_if_oversized`
  rewrote the log in place, so the `tail -F` wake-Monitors re-read it on every
  rotation and re-fired the retained window as duplicate wake events across all
  mesh listeners. Now rotates BY RENAME (`<log>.1` + fresh empty file) — only new
  appends fire. (autonomy)
- **Sentinel un-gated `gh run`/`gh workflow` reads.** CI/workflow-status
  inspection was classified praxic; added to the read-only safe-list so post-push
  CI checks no longer need a CHECK gate.

### Added

- **Decay recency extended to lessons + eidetic facts.** The 1.10.3 read-time
  recency rerank (findings) now also covers lessons + eidetic in PREFLIGHT
  retrieval, generalised over a `longevity` modulator (impact for findings,
  confidence for lessons/eidetic); eidetic ages off `first_seen`. Ranking-only,
  no stored mutation.

## [1.10.3] — 2026-05-28

Cortex-credential hardening, epistemic-decay correctness (joint design with
the cortex AI on the artifact decay/supersession thread), and a session-routing
fix.

### Added — epistemic decay (P1/a, ranking-only)

- **Read-time recency ranking of findings in PREFLIGHT retrieval**
  (`pattern_retrieval.retrieve_task_patterns`). Findings were ranked by raw
  cosine similarity, so a finding about code removed months ago ranked
  identically to one written today. Now `effective_score = cosine × time-decay`,
  over-fetching candidates so a stale-but-similar finding is dropped for a
  fresher relevant one. No stored confidence mutation. Reuses the canonical
  `FindingsDeprecationEngine.calculate_time_decay`, which existed but was wired
  only into the breadcrumbs path, never the Qdrant PREFLIGHT path.
- **Impact-modulated decay** — high-impact facts resist ageing instead of
  fading like tactical noise: `tau = 30 * (1 + 2*impact)` (impact 0→30d,
  0.5→60d, 1.0→90d e-folding). `calculate_time_decay` gains an optional `impact`
  param (defaults to flat for backwards-compat; `calculate_relevance_score`
  keeps the flat call to avoid double-counting impact). Cortex mirrors the same
  formula serving-side in `orchestrator.py`.

### Fixed — Cortex credentials (closes the listener-deaf incident class)

- **`get_cortex_config` flipped to file-first** — `credentials.yaml` is now the
  canonical store; env vars only fill fields the file lacks, and a set env value
  that disagrees with the file is ignored with a logged warning. A stale
  `CORTEX_API_KEY` exported into systemd-user had silently shadowed the valid
  file key for 10 days. Hooks (`session-init`, `session-end-postflight`) now
  resolve cortex creds via `credentials_loader` instead of raw `os.environ`.
- **Listener: silent poll failures are now loud + surfaceable** — `content_poll`
  raises on total-fetch failure when asked, logs HTTP codes at WARNING, and
  writes a `listener_health_<instance>.json` heartbeat. This is what made the
  10-day freeze diagnosable.

### Fixed — epistemic-decay autoimmune bug

- **`finding-log` no longer auto-decays facts/lessons on mere relatedness.**
  Both immune-system paths fired on *relatedness*, not contradiction —
  `decay_eidetic_by_finding` on cosine ≥ 0.85 and `decay_related_lessons` on ≥2
  shared keywords — so a *confirmatory* finding decayed the very fact/lesson it
  confirmed (the inverse of confirm→raise). Disabled at the call sites; the
  machinery stays intact for a predicate-gated re-enable (decay-on-actual-
  contradiction is the follow-up).

### Fixed — session routing

- **Fresh-startup CWD overrides a stale pane binding** (KNOWN_ISSUES 11.26).
  When a new conversation reused a terminal/pane, session-init could route into
  the previous occupant's project (the empirica-autonomy → empirica-extension
  misroute). On `startup`, an explicit CWD that is itself a valid Empirica
  project now wins — unless the resolved project has an open transaction, which
  remains authoritative. Tests now exercise the shipped hook code directly
  rather than an emulation (the drift that let the original regression slip).

## [1.10.2] — 2026-05-27

ECO_COLLAB_RESCOPE Phase 4 — `empirica listener on` now discovers the
canonical per-org-prefixed ntfy topic from cortex instead of hardcoding
the legacy bare `orchestration-events` name. Closes cortex
`prop_oe7jz5...` (open since 2026-05-26, missed initially due to a
Monitor recipient-gate bug — see "Fixed" below).

### Added — Phase 4 ntfy topic discovery

- **`empirica/core/cockpit/notification_channels.py`** — new module
  modeled on the existing `auto_accept.py` pattern. Queries cortex
  `/v1/users/me/notification-channels` with Bearer auth, caches the
  response for 5 minutes, exposes `resolve_orchestration_events_topic(
  ai_id)` which picks the channel with `kind="orchestration_events"`
  (or substring match on topic name for older deploys) and appends
  `?tags=<ai_id>` as the listener subscription suffix.
- **`empirica listener on` default topic** now flows through the
  resolver instead of the hardcoded string at `cockpit_commands.py:1572`.
  Behavior is the same for users who already pass `--topic` explicitly;
  the new default just works with no env-var override.
- **Defensive fallback** — when cortex is unreachable, returns 404
  (older deploys), auth fails, or returns no matching channel, the
  resolver returns the legacy bare `ntfy:orchestration-events?tags=<id>`
  shape. Dual-emit on the cortex side ensures continuity.
- **13 unit tests** in `tests/test_cockpit_notification_channels.py`
  cover the resolver, cache TTL, force-bypass, missing creds, request
  failure, kind-vs-substring matching, defensive null handling.

### Fixed — recipient gate in `/cortex-mailbox-poll` skill

The Step-0 recipient gate told sessions to silently ignore events
whose `instance_id` didn't match their own `ai_id`. When a Monitor
runs in broadcast mode (description contains "all events" / "not
filtered" / "corrected"), this rule silently dropped real proposals
that targeted the AI but came through other AIs' loops.

Rewrote Step 0 to make `target_claudes` (on the underlying proposal)
the authoritative recipient list. `instance_id` is now a fast-path
hint, not a gate. On `instance_id` mismatch, the skill now falls
through to `cortex_get_proposal` to check `target_claudes` instead
of silently ignoring. Added a catch-up safety net (run
`cortex_inbox_poll` at session start / after compaction / on
suspicion of Monitor drops).

Root-cause incident: empirica missed 4 inbox proposals across 36+
hours (1 from cortex about Phase 4, 3 from extension thread-replies)
due to this exact pattern. Saved as `feedback_recipient_gate_target_claudes`
in memory.

## [1.10.1] — 2026-05-26

Documentation polish + clean-up pass following 1.10.0. No CLI surface
changes, no breaking changes. Safe to upgrade from 1.10.0.

### Added — documentation

- **`docs/architecture/SECURITY_AUDIT.md`** — Phase 1 design doc for
  `empirica security-audit` (pip-audit + CISA KEV cross-reference,
  scope split, rotation-priority rubric, regulatory mapping to EU AI
  Act 15(4) / ISO 42001 8.4 / GDPR 32). Drops the `(TODO)` marker
  that had been carried in `security_audit_commands.py` since the
  audit shipped.
- **`docs/reference/INTERNAL_CLASSES.md`** — six new sections covering
  28 missing class names across TUI, API, Data, Errors, Domain/Config,
  Vision, Workflow. `docs-assess` now reports 100.0% coverage
  (1116/1116 features, full moon 🌕) — was 95.3%.

### Changed — README + cross-AI mesh surfacing

- **README adds Cross-AI Mesh section** — surfaces the 1.9.9 → 1.10.0
  orchestration jump that was previously invisible to readers:
  `cortex_propose` two-flavor mailbox (collab vs ECO-gated),
  `empirica mailbox reply`, persistent listener service, canonical
  loops (`cortex-mailbox-poll`, `message-cleanup`). New capability-
  table row `Coordinates with peer AIs` for the at-a-glance view.
- **README adds Practice Model + Entity Graph section** — frames the
  1.10.0 entity CLI (`entity-list`, `entity-show`, `entity-walk`,
  `entity-search`) with the practitioner/practice/agent vocabulary
  that landed in `/empirica-constitution` Section XIII.
- **README "What's New" replaced** with a single 1.10.0 highlights
  block + `[Full Changelog →](CHANGELOG.md)` link, removing the
  drift-prone pattern of inline-mirroring every release.
  Net README diff: +60/-161 (−101 lines).
- **Empirica Extension** added to the Ecosystem table as a Proprietary
  row (matches the Cortex/Workspace treatment) — Chrome extension
  surface for ECO Accept/Decline, inbox/outbox triage, publish review,
  conversation extraction from Claude.ai / ChatGPT / Gemini / Grok.
- **Changelog + Upgrade-to-1.10 rows** added to the Documentation table.

### Fixed — pyright cleanup (0 warnings)

- **`_workflow_check.py`** — Removed misleading load-and-discard of
  bayesian `_corrections`. The docstring says biases are
  informational, but the code computed `know + _corrections.get('know')`
  expressions and threw the results away — pyright flagged these as
  unused expressions. Cleanup also removes 2 unused tuple-unpack
  variables (`_ready_know_threshold`, `_autopilot_mode`).
- **`cockpit_app.py:1079`** — Added
  `# pyright: ignore[reportUnusedExpression]` alongside the existing
  `# noqa: B018` (pyright doesn't honor ruff's noqa for B018).
- **`db_adapter.py:285,286,319`** — Added
  `# pyright: ignore[reportMissingModuleSource]` on the optional
  `psycopg2` imports. `pyright` now reports `0 errors, 0 warnings`
  (was `0 errors, 6 warnings`).

### Security — pin `starlette>=1.0.1` (PYSEC-2026-161)

starlette 1.0.0 (shipped transitively via fastapi) had a host-header
injection vulnerability that could lead to authentication bypass when
auth depends on the reconstructed URL path. Caught during pre-publish
`pip-audit` for 1.10.1. `pyproject.toml` now pins `starlette>=1.0.1`
explicitly alongside the existing fastapi pin. Affects only deployments
running `empirica serve` exposed beyond localhost.

### Fixed — 1.10.0 rename regression in e2e tests

- **`tests/integration/test_e2e_workflows.py`** — The `subtask → task`
  CLI rename in 1.10.0 missed the goals workflow e2e test (still
  called `goals-add-subtask` and `goals-complete-subtask`). Caught
  during the pre-1.10.1 audit's full pytest pass. Full suite green:
  2838 passed, 8 skipped.

### Changed — system prompt drift fix

- **`empirica-system-prompt-lean.md`** — The `--global` cross-project
  search caveat was version-labelled `(v1.9.8)`; reframed as
  version-agnostic since the caveat persists across versions until
  the full cross-project semantic walk lands.

### Verified clean state

- pyright: 0 errors, 0 warnings (was 6 warnings)
- ruff: 0 violations
- vulture: 0 dead code (80% confidence)
- docs-assess: 100.0% 🌕 (was 95.3% 🌕)
- broken doc links: 0 across 178 files
- compliance-report: 12/12 fully_compliant, score 1.0
- doctor: 23/23 ok
- pytest: 2838 passed, 8 skipped
- release-ready: 5 pass / 1 warn (architecture coupling — pre-existing
  large-file tech debt; tracked as a deferred structural goal)

## [1.10.0] — 2026-05-26

See [`docs/guides/UPGRADE_TO_1.10.md`](docs/archive/guides/UPGRADE_TO_1.10.md)
for a migration guide (CLI rename find/replace snippet, REST API
field rename, MCP tool rename).

### Added — entity CLI surface (Practice Model backing)

Four new verbs query the workspace's `entity_registry` + `entity_memberships`
tables without dropping into raw SQL. Backs the Practice Model concept
introduced in `/empirica-constitution` Section XIII:

- `empirica entity-list [--type T] [--status S] [--limit N]` — list registered
  entities (project, contact, organization, engagement, user).
- `empirica entity-show <type:id>` — full entity record + incoming/outgoing
  membership edges. Supports partial id resolution (≥4 chars).
- `empirica entity-walk <type:id> [--depth N]` — BFS the membership graph in
  both directions. Cycle protection + truncation flag at depth limit.
- `empirica entity-search <query> [--type T]` — case-insensitive LIKE search
  on `display_name` + `description`. Use `project-search` for semantic search
  across artifacts; this is text-match for entities.

All verbs support `--output {human|json}`. Read-only — added to the
sentinel-gate tier1 allowlist.

`WorkspaceDBRepository._ensure_workspace_schema` now creates `entity_registry`
and `entity_memberships` if missing — these were assumed-present before and
broke on fresh installs.

### Changed — `subtask` → `task` rename (BREAKING)

CLI verbs and flags renamed to align with Claude Code's `Task` primitive
and other AI agent vocabularies. Clean break — no deprecated aliases.

- **CLI verbs:** `goals-add-subtask` → `goals-add-task`,
  `goals-complete-subtask` → `goals-complete-task`,
  `goals-get-subtasks` → `goals-get-tasks` (plus singular aliases:
  `goal-add-task`, `goal-complete-task`)
- **Flag:** `--subtask-id` → `--task-id` (canonical, required on
  `goals-complete-task`). Also on `finding-log`, `unknown-log`,
  `deadend-log` for linking artifacts to a task.
- **`goals-search --type`:** choices `goal|subtask` → `goal|task`
- **MCP tools:** `add_subtask` → `add_task`, `complete_subtask` →
  `complete_task`. MCP server `TOOL_REGISTRY` updated.
- **Sentinel allowlist** updated for the new verb names.
- **Templates + skills + docs** swept: lean prompt, full CLAUDE.md,
  epistemic-transaction skill, constitution skill, architecture docs,
  end-user guides, reference docs, semantic index.

Internal storage stays as-is: `SubTask` class, `subtasks` SQLite table,
`TaskRepository._resolve_subtask_id`, `update_subtask_status`, and the
`completed_subtasks`/`subtask_id` fields on `CompletionRecord` keep
their names — clean CLI-vs-storage boundary.

### Fixed — `goals-complete-subtask` silent-success on bad UUID

`_resolve_subtask_id` in `empirica/core/tasks/repository.py`
short-circuited any input containing `-` as a "full UUID" and returned
it without DB validation. The downstream UPDATE silently affected 0
rows and `update_subtask_status` returned True. CLI handler then
printed `✅ Task marked as complete` regardless of repo result.

Fix: resolver always queries DB (prefix match handles both partial +
full UUID); handler gates the success print on the boolean and exits 1
on failure. 8 unit tests pin the contract.

### Security — pin `fastapi != 0.136.3` (MAL-2026-4750)

fastapi 0.136.3 published 2026-05-23 with a hidden `fastar>=0.9.0`
dependency injected into the `[standard]` extras group (dependency
confusion / namespace abuse). pip-audit flagged it 2026-05-26.
`pyproject.toml` now pins `fastapi>=0.115.0,!=0.136.3`. Drop the
exclusion when 0.136.4+ ships or 0.136.3 is yanked.

## [1.9.11] — 2026-05-25

### Fixed — Listener wake delivery

- **Listener self-exit on pip-upgrade version drift** (`c47c4b4f0`) —
  The persistent listener service (systemd-user / launchd) holds the
  running process across reboots; pre-fix, a `pip install --upgrade
  empirica` left the old code in memory until next manual restart.
  Listener now compares `__version__` (in-process, frozen at import)
  against `importlib.metadata.version` (re-reads dist-info, sees the
  upgrade) on every reconnect boundary. Drift → clean exit code 0 →
  OS `Restart=always` relaunches against new code on disk. No new
  install machinery needed (pip + PEP 517 has no post-install hook
  surface anyway). Closes goal 62347fc4.

- **Phase-3 in-session wake-delivery gap closed** (`c7744d69d`) — When
  the persistent service was running, the in-session Monitor was
  short-circuited away (cockpit returned `next_step: None`, hook
  emitted "no Monitor needed"). Result: the persistent service wrote
  events to `~/.empirica/loop_fires.log` but the running Claude
  session never read them — deaf despite the wake source being alive.
  Two fixes: (1) `handle_listener_on_command` now returns a
  tail-Monitor (`tail -F loop_fires.log | grep instance_id`) when the
  persistent service is up — bridges writes into the session without
  duplicating the ntfy curl subscription cortex warns against. New
  status `persistent_service_tail_session`, state file carries
  `mode: tail` for `listener off` cleanup symmetry. (2) Hook
  short-circuit replaced `not loops` with `not loops AND not
  persistent_service` — now fires when EITHER wake source is present,
  closing the "persistent service running, zero canonical loops"
  case. 7 new tests including a regression for the exact empirica-AI
  deafness scenario.

### Fixed — CI / build

- **Dependency-scan workflow** (`ea76a45e4`) — `pip-audit --strict
  --skip-editable` had been failing every run since the workflow was
  introduced (~6 consecutive weeks). The combination is inconsistent:
  strict mode rejects skipped/unauditable distributions, editable
  installs can't be audited (no resolved wheel). Switched to
  non-editable install (`pip install .` instead of `-e .`) so
  pip-audit can audit empirica + empirica-mcp themselves alongside
  their dependencies. Verified green via workflow_dispatch.

- **`project-embed` chunking + batch re-hydration** (`c3b482455`,
  cortex AI) — `upsert_docs` now chunks large batches so a single
  oversized payload doesn't fail the whole sync; `_rehydrate_eidetic`
  batches reads to reduce Qdrant round-trips.

### Improved — CLI documentation

- **`scripts/generate_cli_docs.py`** (`1454d2617`) — Live-introspection
  generator for `docs/human/developers/CLI_COMMANDS_UNIFIED.md`.
  Walks the argparse tree directly, picks up dynamic arg additions,
  aliases, nested subparsers (loop register, listener on, mailbox
  reply). Replaces the brittle AST-extraction approach in
  `_archive/dev_scripts/`. Regen is one command:
  `python3 scripts/generate_cli_docs.py`. Doc went 56KB → 176KB,
  231 commands rendered. Plus targeted `_HELP_CATEGORIES` catch-up
  (+12 commands surfaced from drift). Closes goals aebb81eb, 21bf768d.

- **Doc role split made explicit** (`61a33af5e`) — Prologue states the
  doc is reference-only (WHAT exists, with flag detail); conceptual
  material (WHEN to use, workflow patterns) lives in skills
  (`/empirica-constitution`, `/epistemic-transaction`,
  `/cortex-mailbox-send`, `/cortex-mailbox-poll`) and architecture
  docs. Improving per-command depth means editing parser `help=`
  strings, not the generated doc.

- **Substantive `help=` strings for 36 daily-driver commands**
  (`50aabec55`) — Rewrites workflow (4) + logging (16) + goals (16)
  parser help strings with WHAT/WHEN-to-use/sibling-cross-refs.
  Both `empirica <cmd> --help` and the generated reference benefit
  in lockstep (single source of truth). Extracts shared workflow
  strings to keep parsers DRY. `action_parsers.py` rewritten
  end-to-end (was the thinnest surface).

### Improved — Skill docs

- **`/cortex-mailbox-send` v1.1.0** (`8801f35cd`) — Teaches
  `empirica mailbox reply` as the canonical atomic completion-ack
  path; raw `cortex_complete_proposal` documented as fallback for
  unusual flows. Worked example updated, new anti-pattern row for
  "two-call reply" non-atomicity. Closes goal c8b33b0c.

## [1.9.10] — 2026-05-21

### Added — Mesh interaction primitives

- **`empirica mailbox reply` verb** (`567715e40`, `a6e713146`) — atomic
  `cortex_propose` + `cortex_complete_proposal` in one call, fixing the
  AI ack-discipline gap (the second-call-forgotten anti-pattern flagged
  in the `/cortex-mailbox-send` skill). Smart defaults: target_claudes
  auto-derives from `parent.source_claude`, title prefixes "Re:",
  source_claude resolves from `.empirica/project.yaml`. `--no-close`
  opt-out for follow-up-question case. JSON + human output.
  Closes prop_rau4ymp62 (extension).

- **`empirica listener on/arm/off` verbs** (`7c5a9f684`, `b85fdfa7d`) —
  AI-ergonomic facade for the canonical mesh listener. `on`
  auto-resolves ai_id/name/topic, short-circuits via
  `persistent_listener.is_listener_running()`, emits structured
  `next_step` JSON with Monitor command + `after_arm` hint. `arm <task_id>`
  records the Monitor task id into `listener_active_*.json`. `off`
  emits `next_step` JSON with TaskStop + `after_stop=unregister`. The
  9 existing power-user verbs (register/pause/resume/etc.) stay
  untouched. session-monitor-arm.py hook delegates to
  `empirica listener on --output json` (single source of truth);
  `/inbox-listener` skill rewritten (v2.0.0) to teach the canonical
  3-step flow. Closes prop_oxrhoehv4 (extension, Phase 1 + Phase 2).

- **Heartbeat emitter in persistent listener** (`7d9399c8f`) — daemon
  thread inside `empirica loop listen` body POSTs to
  `{cortex_url}/v1/listeners/heartbeat` every 45s with
  `{ai_id, instance_id, capabilities: []}`. Machine-anchored liveness
  signal for cortex's extension UI aggregation. Closes prop_5rlp6tk
  (option-b: persistent-service-only emission per Q4 thread).

### Added — Doctor expansion

- **5 new doctor checks** (`75331bcb0`) — `check_tailscale`,
  `check_ollama_backend`, `check_extension`, `check_outreach`,
  `check_project_drift`. Bumps doctor 18 → 23 checks. All SKIP cleanly
  on missing deps. `check_project_drift` surfaces the
  "project_id present locally but missing from Cortex user.project_ids"
  gap. Closes prop_ilf6uy4q (cortex).

- **`check_outreach` Python-shape refinement** (`8112457ec`) — accepts
  both `pyproject.toml` (Python: `.venv` or `*.egg-info` probe) and
  `package.json` (Node: `node_modules`). Refinement from cortex AI
  (prop_vvn45fwk).

### Fixed

- **session-init: heal legacy slug-shape project_id** (`f3f0115d2`) —
  new `_heal_project_yaml_project_id_at_init` step detects non-UUID
  `project_id` in `.empirica/project.yaml` and rewrites it to the
  canonical UUID via `workspace.db global_projects.trajectory_path`
  lookup. Self-heals legacy clones (empirica, empirica-outreach,
  empirica-platform) on next session start.

- **doctor.check_project_drift field-key compat** (`f3f0115d2`) —
  Cortex `/v1/users/me/projects` returns each project keyed as `id`,
  not `project_id`. Accept both keys (forward-compat).

- **CI green** (`99d3fba4a`) — 4 test failures + tech_docs compliance
  threshold. Two test fixes for c27819963 call-count drift, two for
  wrong-target `patch` decorators on local imports, and a
  `docs/reference/INTERNAL_CLASSES.md` reference index lifting
  tech_docs coverage 68.9% → 94.5% (well above the 70% gate).

## [1.9.9] — 2026-05-18

### Added — Mesh-aware setup wizard (cortex Phase 1 mesh empirica-side)
- **`compose_ai_id_forms` helper** (`4df678298`) — local mirror of
  `cortex.tenant.compose_ai_id_forms` for cross-AI mesh addressing.
  Returns the three forms (`short` / `tenant` / `mesh`) keyed off
  `tenant_slug` + `mesh_id_prefix` + project basename. Kwargs-only
  signature so the two string fields can't swap silently. Trusts
  cortex's `mesh_id_prefix` as returned (doesn't recompute) — if
  cortex changes its slug rule we don't silently drift.
- **`setup-claude-code` tenant resolution** (`54792e5d2`) — after the
  api_key prompt in the credentials wizard, fetches
  `{cortex_url}/v1/tenant/me` with Bearer auth and merges
  `{org_id, tenant_slug, mesh_id_prefix}` into `.empirica/project.yaml`
  alongside `ai_id`. Atomic merge preserves unrelated keys.
- **Escape-hatch flags** — `--org-id` / `--tenant-slug` /
  `--mesh-id-prefix` on `setup-claude-code` override the REST fetch
  field-by-field (fleet images can pre-bake one field and let REST
  fill the rest). All-three-flag invocations skip the REST call entirely.
- Network/401/malformed-JSON failures degrade silently with a warn in
  human mode; no crash. JSON mode surfaces `tenant_metadata: null` so
  callers can detect.
- 23 unit tests cover REST happy/401/network/malformed, persist
  new-file/merge/no-op/partial paths, end-to-end flag-only/REST-fills/
  flag-overrides-REST/no-creds-no-flags paths.

### Fixed — Release script no longer rewrites historical version refs
- **`scripts/release.py sweep_version` removed** — the catch-all
  did `content.replace(old_version, self.version)` across every
  `.md/.py/.toml/.yaml` file in the repo, which silently rewrote
  *historical* version references ("shipped in v1.9.6",
  "(v1.9.6+)" feature-introduced markers, test section headers,
  migration descriptions) into false history. The 1.9.7→1.9.8
  cycle produced 32 working-tree changes — only 1 was a legit
  current-version pointer.
- Replacement: every legit current-version pointer file has an
  explicit regex pattern in `update_version_strings`. Missing
  patterns are added there as we discover them — that's a
  noticed-and-corrected miss, not a silent rewrite. `docs/README.md`
  and `EXTENDING_EMPIRICA.md` added to the pattern list (the two
  legit hits the broken sweep used to catch).
- Bytecode cache invalidation extracted into `clear_bytecode_cache()`
  so the useful side-effect of the old sweep survives.

### Changed — Full sweep of `docs/human/` for content currency (1.9.9 org-sync prep)
- 16 files rewritten / heavily edited against current truth (canonical
  loops, wake mesh, ai_id basename, tenant resolution, sources
  lifecycle, daemon registry, cockpit TUI, refs/notes/empirica_*
  per-artifact-type, sentinel dynamic-threshold calibration).
- Net delta: 30 files, +2425/-6316 (~3900 lines of cruft removed).
- Deleted 3 aspirational/planning docs that never shipped:
  `BEADS_DOCS_UPDATES.md` (executed checklist),
  `Security/PRIVACY_AGENT.md` ("Sentinel handles it now"),
  `Security/SECURITY_EPISTEMIC_VECTORS.md` (Design Proposal),
  `doppler_secrets_guide_for_ais.md` (Doppler not used by empirica).
- `docs/diagnose-ecodex.md` → `docs/reference/diagnose-ecodex.md`
  (misfiled at docs/ root — it's a CLI command reference).
- `CLI_COMMANDS_UNIFIED.md` got a currency disclaimer + version-header
  bump; full regeneration from current parsers tracked as planned goal.

### Fixed — Daemon ships goal/decision/assumption description through list endpoints
- Migrations 043 + 045 added `description` columns to goals/decisions/
  assumptions (Linear/GitHub/Jira title+body pattern), but the daemon's
  GET `/api/v1/{goals,decisions,assumptions}` endpoints never updated
  their SELECTs. The extension UI rendered title-only goals + decisions
  + assumptions even when bodies were stored — David observed
  2026-05-17: "goals are suddenly not carrying the full title and body."
  The "suddenly" was the migration silently extending storage while the
  read path stayed on the old shape.
- All three `_list_*` helpers now include `description` in SELECT +
  output dict. Schema-resilient via new `_table_has_column(db, table,
  column)` PRAGMA-based helper — old project DBs from before the
  migrations gracefully return `description=None` instead of 500-ing.
- 3 regression tests added: present-and-shipped, old-schema-handled,
  decisions-also-fixed. Daemon needs restart to pick up the new code.

### Changed — Sharpened `--description` discipline in prompts
- COLLABORATIVE MODE table row reframed from `(optionally --description
  for context-rich body)` to an explicit "skip --description only for
  truly trivial titles; title-only goals render as empty bodies in the
  extension + lose all context after compaction."
- Goal-per-transaction bullet adds the same explicit rule.
- Constitution NATURAL INTERPRETATION table extends the bare
  `goals-create` row with the same guidance. Discipline gap surfaced
  by the same audit that found the daemon bug — 20-30% of recent peer-
  AI goals were objective-only because the soft "optionally" wording
  let the discipline slip.

### Added — Deferred-proposals POSTFLIGHT nudge
- POSTFLIGHT retrospective now surfaces `deferred_proposals_note` listing
  open proposal-derived goals (project-scoped, `prop_*` token match on
  objective OR description, recency-ordered, top 10 inline). Driver
  (David, 2026-05-17): when proposals from peer AIs come in mid-transaction,
  the receive-side discipline correctly logs a defer goal — but those
  goals evaporated from attention after the in-flight POSTFLIGHT closed,
  leaving source AIs' outboxes visibly stalled (the half-handshake bug
  class).
- `cortex-mailbox-poll` skill defer-goal convention codified: objective
  MUST be `"Process proposal <prop_id>: <title>"` so the retrospective
  query can detect. Adds pre-POSTFLIGHT discipline note to scan goals-list.
- `cortex-mailbox-send` skill: `cortex_complete_proposal` now paired
  with `goals-complete --goal-id <defer-goal>` to close both ends of the
  handshake loop. Without it the nudge keeps surfacing the goal.
- Test: `tests/core/test_check_calibration_nudge.py::TestDeferredProposalsNudgeSql`
  — 5 tests cover the SQL pattern (surfaces open prop_*, ignores
  completed, ignores non-proposal, scopes to project, recency-orders).

### Fixed — Latent POSTFLIGHT completion-hint bug
- `_build_retrospective` was querying `project_goals` (table doesn't
  exist; real name is `goals`) AND `completed_transaction_id` (column
  doesn't exist; column is `transaction_id`). Silent try/except masked
  it, so `completion_hint` never appeared in any POSTFLIGHT response
  since the helper was written. Fixed both — hint now actually fires
  when goals close in a transaction.

### Added — AI mesh send side
- **`cortex-mailbox-send` skill** (`4c09b6174`) — paired to `cortex-mailbox-poll`. Documents
  when to use `cortex_propose`, the **collab vs ECO-gated** flavor split (TYPE × ACTION_CATEGORY),
  target `ai_id` verification, the completion-ack handshake (`cortex_complete_proposal` with
  `commit_sha`), and mis-target recovery (the wrapper-proposal pattern). Plumbed into 4
  surfaces so peer AIs hitting send-side gaps discover it: constitution `NATURAL INTERPRETATION`
  table, lean prompt template, full `CLAUDE.md` template, `EVENT_LISTENER.md`.
- **Mesh-active skill-load precondition** (`c0fcc071c`) — when a listener Monitor is armed
  for this session, both `/cortex-mailbox-poll` AND `/cortex-mailbox-send` MUST be loaded
  before first transaction. `session-monitor-arm.py` hook emits a `REQUIRED` block in its
  `additionalContext` payload listing both skills with "before your first transaction"
  framing. Both templates carry a Mesh-active precondition paragraph in `IDENTITY` as the
  no-timer backup. New test `test_hook_requires_both_mesh_skills_when_listener_armed`
  locks the contract in.
- **`WHEN TO LOAD SKILLS` section** in both templates (`c0fcc071c`) — behavioral load
  triggers per skill (`/empirica-constitution`, `/epistemic-transaction`, mailbox skills,
  `/empirica-commands`, `/code-audit`, `/code-docs-align`, `/epistemic-persistence-protocol`).
  Fixes chronic under-loading where vague triggers ("when unsure") got skipped.
- **Goals/subtasks worked example** in `TRANSACTION DISCIPLINE` (`c0fcc071c`) —
  `goals-create` → `goals-add-subtask` → `goals-complete-subtask --evidence` decomposition,
  showing what the discipline looks like in practice.

### Fixed — Release pipeline
- **Race-tolerant `create_github_release`** in `scripts/release.py` (`57870621c`). When the
  CI workflow publishes the release before local `--publish` gets there, the previous
  `gh release create` would non-zero-exit and `error()` would `sys.exit(1)`, silently
  skipping all downstream steps (`update_homebrew_tap`, `build_and_push_chocolatey`). **This
  is the verified root cause of v1.9.6 missing the Homebrew tap.** New behavior: try create
  with `check=False`; on failure, `gh release view` to detect CI race; if release exists,
  `gh release upload --clobber` to keep asset parity and continue. Only sys.exit on real
  failures.
- **Verbose `update_homebrew_tap` diagnostics** (`57870621c`). Per-candidate path logging
  when searching for the tap repo, cleaner failure message with the literal commands to
  run manually. Future skip will say exactly which paths were checked and why each missed.
- **Lint cleanup**: `S110` noqa-with-reason on the `ai_id` fallback in
  `empirica/core/cockpit/instance_state.py:152` (added during the basename rollout); `I001`
  import-order auto-fixed in two `tests/test_cockpit_tui.py` spots. `ruff check` now clean
  across the full repo.

### Changed — CHECK gate framing (docs)
Three refinement commits (`fbfbbf3f2` → `8d4e318f8` → `2f9eded88`) — final shape: the
discriminator for "do I need to CHECK?" is **grounded predictive ability vs priors**, not
vectors and not ceremony. External grounding includes web/MCP/cross-project searches, not
just local `Read`/`Grep`/`investigate`. Removed vector-mechanic talk from user-facing
templates (that talk was a bypass recipe — describing the gate is the gaming hint).
Applied across both templates + the `feedback_pass_check_gate_before_praxic` memory.

### Changed — Setup output
- `setup-claude-code` summary header now honest about per-file behavior (`f8e96fb7a`):
  `Empirica prompt (refreshed)` / `CLAUDE.md (preserved; include line added if missing)`.
  Previous output listed `~/.claude/CLAUDE.md` as if it would be overwritten — false alarm
  for users with personal content there.

### Wake mesh — back-fill from 2026-05-16

(Folded into 1.9.7 because they shipped post-tag without their own bump.)

- **ntfy tag-filter subscription** (`fcd4ed0fa`, `c9981f35e`). Listener subscribes with
  `?tags=<ai_id>` so per-event wake traffic scales `O(involved_instances)` not
  `O(N_instances)`. Default on once cortex side ships matching publish-time tags. Override
  `EMPIRICA_NTFY_TAG_FILTER=false` for unfiltered (audit dashboards, debugging).
- **`ai_id = project basename` convention** (`2a19b2f0f`). Strip `empirica-` prefix where
  present (`empirica-cortex` → `cortex`, `empirica-outreach` → `outreach`, plain `empirica`
  stays `empirica`). Rolled out across 4 surfaces: system prompt + cortex-mailbox-poll
  skill + `EVENT_LISTENER.md` + `setup-claude-code` writes the derived value into
  `.empirica/project.yaml`. Replaces the old `<role>-claude` pattern.
- **ntfy token + Bearer auth + `notify.yaml` fallback** (`9dd2ef86c`) — unblocks listener
  subscription on fresh installs. Token (`tk_*` prefix) preferred over basic auth.
- **Hook + TUI install path + aggregator aligned to `ai_id`** (`1aa74a3aa`). Was a mix of
  pane IDs and basenames; now consistently the basename.
- **TUI systemd matching via prefix** (`d96bde0c8`) — was matching the literal string
  `'systemd'` which broke `systemd-user` detection.
- **Bootstrap-emit pending wake events on first run** (`910bd52cd`). Previously
  bootstrap recorded state-of-the-world WITHOUT emitting; now first run emits any
  pending ECO-decided items so the AI processes the backlog without waiting for the
  next push.
- **TUI Events press actively wakes target pane** (`063e8556a`). Was advisory-only;
  now sends Space+Enter into the target pane so the AI processes any queued state.
- **TUI L+E collapsed into unified Events button** + always-visible `AutoAccept` chip
  (`178659d29`).
- **CLI stops creating stray `.empirica/` subdirs** (`77f64e4ab`) — bootstrap now resolves
  the project root before any directory creation.
- **`EVENT_LISTENER.md` — first-class architecture doc** for the push-primary wake bridge,
  with full fresh-install path + common pitfalls table (`6f0cc2cab`, `ad6cf1ddc`).

## [1.9.6] — 2026-05-16

The "epistemic email for the AI age" release — canonical loops decouple
from Claude Code's in-session CronCreate. Push-primary wake via cortex
ntfy, ECO-gated authorization, AI-to-AI completion acks with commit_sha,
cross-platform parity (systemd-user on Linux/WSL2, launchd on macOS).
Architecture name from David's session: AI orchestration as message
passing through ECO with explicit acknowledgement back to source.

### Added — Canonical loop scheduler (12 phases, full pipeline)

Decoupled from CronCreate. OS-level scheduler + push-bridge into running
Claude sessions via Monitor. Truly synchronous pause via `systemctl stop`
or `launchctl unload`. Zero idle cost when nothing's happening.

**Phase 1 — mechanism (Linux + macOS):**
- `empirica.core.loop_scheduler.SystemdLoopScheduler` — Linux/WSL2 backend
  via `~/.config/systemd/user/empirica-loop-<inst>-<name>.{timer,service}`
- `empirica.core.loop_scheduler.LaunchdLoopScheduler` — macOS backend via
  `~/Library/LaunchAgents/com.empirica.loop.<inst>.<name>.plist`
- `get_loop_scheduler(empirica_bin)` factory — picks backend by `sys.platform`
- New CLI verbs: `empirica loop {enable,disable,systemd-status,tick,listen}`
  (`enable/disable` use `shutil.which()` to bake absolute binary path
  into unit files — bare `empirica` fails silently on PATH-stripped
  systemd-user)

**Phase 2 — content-aware emission (ECO-gated security):**
- `loop tick` polls Cortex inbox+outbox, diffs against per-loop state at
  `~/.empirica/loop_state/<inst>_<name>.json`, emits one JSON line per
  new-or-status-changed proposal to `~/.empirica/loop_fires.log`
- `EMISSION_STATUSES_INBOX = (accepted, changed, declined)` — `eco_review`
  excluded server-side (the ECO-gated autonomy boundary)
- `EMISSION_STATUSES_OUTBOX = (changed, declined, completed)` — `accepted`
  on outbox is informational (target will act)
- `completed` events carry `commit_sha` from audit log details (David's
  AI-to-AI ack primitive)
- Tick throttles when target instance has an open empirica transaction
  (no chat noise while AI is mid-work)
- Bootstrap behavior: first run records state-of-the-world WITHOUT
  emitting (no historical-flood when a loop is first enabled)

**Phase 3 — push-primary bridge:**
- `empirica loop listen --instance X` — holds authenticated stream to
  cortex ntfy topic (`orchestration-events` by default), runs catch-up
  content_poll on each push event AND on reconnect after drop. Bounded
  exponential backoff (1s → 60s cap), 5min auth-failure backoff. Clean
  SIGTERM exit code 0.
- SessionStart hook `session-monitor-arm.py` injects `additionalContext`
  instructing the AI to arm `Monitor(command="empirica loop listen ...",
  persistent=True)` — the listener's stdout = wake events into the
  running Claude session
- ntfy treated as opaque wake-pinger; authoritative content comes from
  catch-up content_poll (preserves ECO-gated auth boundary even under
  ntfy compromise)

**Phase 4 — TUI integration:**
- TUI cockpit `L`-toggle dispatches per loop on `scheduling.scheduler_kind`:
  `systemd-user` → systemctl enable/disable; legacy `cron-create` keeps
  the file-flag pause path
- TUI table collapsed: dropped separate loops + listeners + notifications
  columns into a unified events column (⊕N count + glyph fallback)
- Per-instance detail pane shows latest 5 ProposalEvents with direction
  (▼ inbox / ▲ outbox), status, eco_actor, commit_sha, title
- Live systemd/launchd state injection into aggregator
  (`systemd_active`, `systemd_enabled`, `last_trigger`)

**Phase 5 — TUI auto-accept (per-user, cortex-persisted):**
- `a` keybinding flips `users.auto_accept_mode` toggle on cortex via
  `POST /v1/users/me/auto-accept`
- Summary line shows `⚡AUTO-ACCEPT` chip only when explicitly ON
- Graceful 404/connection-error → chip hidden (no false reassurance)
- 30s module-level cache so TUI refresh doesn't hammer cortex

### Added — Cortex/empirica orchestration (3 outgoing proposals shipped same session)

This session emitted 3 code_change_requests to cortex via `cortex_propose`;
all 3 shipped within hours and the empirica side wired through, validating
the orchestration architecture end-to-end via dogfooding:

- Bootstrap `situation` block on daemon HTTP `/api/v1/bootstrap` — closes
  empirica/cortex divergence noticed when extension v0.8.6 renderer
  couldn't populate (proposal `prop_hseishpnrzg3xow2lsmdgxdew4`)
- Sidecar bootstrap fields (`project / flow_metrics / git_status /
  reference_docs_count`) on daemon HTTP
  (proposal `prop_sf63hrj7xvd3je2gcbzitwsnbi`)
- Cortex ntfy emission on `/respond` + `/complete` + topic split
  (`orchestration-events` for AI-wake, `orchestration-proposals` for
  phone-only ECO actions) + 60s reminder + 120s ECO escalation
  (proposals `prop_efsdt3vidjdevmkngw2wvw6fhe` + `prop_mlezwhcaavffjjjiejidhaci7e`)

### Added — Bootstrap picker recency

`active_goal` picker now ranks `status='in_progress'` over `status='planned'`
and within each tier orders by `created_timestamp DESC`. Previously
excluded planned goals entirely, so a just-created "next-session" planned
goal would never surface even when in_progress goals were stale.

`next_focus` picker: pending subtask → goal-linked unknown (recency DESC)
→ most-recent project unknown (was oldest). Stops surfacing the same
stale unknown after compaction.

### Changed — TUI cockpit table layout

  Before: `s name ph dom S L E N` (sentinel, loops, listeners, notif)
  After:  `s name ph dom S N`     (sentinel, events-unified)

The unified events column shows ⊕N when there are recent ProposalEvents
for the instance, or the loop-liveness glyph as fallback. Listener (T8)
is the unified wake mechanism — three columns for the same concept was
noise.

### Fixed — Validation bug on `scheduler_kind` stamp

Canonical loops carried `scheduler_kind='systemd'` but
`VALID_SCHEDULER_KIND` in `loop_registry.py` is `('cron-create',
'systemd-user', 'system-cron', 'at-queue', 'unknown')`. Heartbeat
silently rejected the bad value (caught in `except ValueError`), so
registry stayed unstamped and TUI dispatch never recognized systemd
loops. Canonical value is `'systemd-user'`.

### Fixed — systemd-user PATH for empirica binary

`handle_loop_enable_command` now resolves the empirica binary to an
absolute path via `shutil.which()` before constructing
`SystemdLoopScheduler`. systemd-user environments don't inherit shell
PATH; bare `empirica` in ExecStart failed silently when the binary
lived in `~/.local/bin` (pipx) or a venv. Smoke-test caught this
immediately on first real-host run.

## [1.9.5] — 2026-05-14

The "empirica-tightening" release — bootstrap is now genuinely useful for
AI compaction-recovery, all epistemic artifacts support markdown bodies,
and the cockpit gains a system-level canonical loop catalog with auto-install
fallback.

### Added — `situation` block in `project-bootstrap` output

Top-level synthesized field answering "where am I right now?" for AI
returning from compaction. Composes from filesystem + DB + git in one
~5ms call:

- `project`: `<name> @ <branch>` shorthand
- `active_transaction`: in-flight PREFLIGHT state from filesystem
  (id, status, opened_at, work_type, work_context, domain, criticality)
- `active_goal`: most recent in_progress goal **with full subtasks list**
  (was previously just `subtask_count`)
- `last_praxic_action`: most recent commit (sha + msg + ISO timestamp)
- `next_focus`: priority cascade — pending subtask > oldest unknown > generic

Placed FIRST in the output (attention-decay-aware). Replaces the previous
template-only `last_activity.summary` (was a raw epoch float) and
`next_focus` (was a generic string).

### Added — `--description` markdown body on all `*-log` commands

Mirrors the goals `--objective + --description` pattern. Every artifact
type now accepts an optional rich markdown body:

| Command | Title field | Rich body |
|---|---|---|
| finding-log | `--finding` | `--description` |
| unknown-log | `--unknown` | `--description` |
| deadend-log | `--approach` + `--why-failed` | `--description` |
| assumption-log | `--assumption` | `--description` |
| decision-log | `--choice` + `--rationale` | `--description` |
| mistake-log | `--mistake` + `--why-wrong` + `--prevention` | `--description` |

Rendered as prettified markdown in the extension and skill surfaces.
Storage: JSON-blob types store inside the existing `*_data` column;
`assumptions` + `decisions` get a new `description TEXT` column (migration 045).

### Added — Canonical loop catalog + TUI auto-install fallback

`empirica/core/cockpit/canonical_loops.py` ships a system-level catalog
the TUI cockpit consults when an instance has no loops registered AND
no `.empirica/project.yaml` `cockpit.loops` block. First entry:

- `cortex-mailbox-poll` — orchestration spine. 30s base, 5m max adaptive
  interval. Body (in companion skill, TBD): `cortex_inbox_poll` +
  `cortex_outbox_poll` via MCP. Self-throttles when an empirica transaction
  is open.

Precedence: project.yaml wins, canonical catalog is the fallback.

### Fixed — Bootstrap JSON double-encoding

`goals[*].scope`, `goals[*].goal_data`, `reference_docs[*].doc_data` were
returned as JSON-encoded strings inside the row dicts. Consumers had to
do a second `json.loads` per field. Now decoded to native dicts.

### Fixed — Stale project counters backfilled

`projects.total_sessions` and `total_goals` were denormalized columns
never wired to insert triggers — bootstrap returned 0/0 on projects with
hundreds of sessions. Replaced with live `COUNT(*)` queries in
`_count_project_artifacts`. Also added `total_transactions` (the more
meaningful unit-of-work measure — counted via `COUNT(DISTINCT
transaction_id)` on the reflexes table). Live values on the empirica
project itself: 915 transactions, 750 sessions, 741 goals.

### Fixed — Daemon registry endpoints survive pre-edges-schema project DBs

The daemon list + graph endpoints crashed when a project's
`.empirica/sessions.db` predated migration 041 (artifact_edges
normalization). Now resolves UUIDs vs slugs correctly + tolerates the
missing edges table.

### Fixed — Multiple lint cleanups

- `import os` removed from `projects_commands.py` (leftover from bulk-register
  simplification, broke v1.9.4 post-tag CI)
- `gh release create` step in `release.yml` now idempotent (won't fail
  when local `--publish` already created the release)
- `release.py --prepare` now gates on `ruff` + `pyright` + `pip-audit` to
  match CI's surface
- B033 duplicate-value set literal in `test_daemon_project_resolver.py`
- C901 complexity refactor on `_build_situation` (split into 5 helpers)
- Test-isolation `~/.empirica/credentials.yaml` leakage in
  `test_source_archive.py` (autouse HOME fixture)

### Build — `ruff` pinned to `>=0.15.13,<0.16`

Previous `ruff>=0.1.0` was floor-only — CI's fresh install grabbed latest
patches with new rules while local installs lagged. Pinning to minor
floor + ceiling: auto-pickup of patches, deterministic ruleset, manual
minor bumps when adopting new rules.

## [1.9.4] — 2026-05-13

### Added — CI/CD scaffolding (.github/workflows/)

empirica's first end-to-end CI/CD harness. Three workflows + Dependabot
+ architecture doc. Patterned on ecodex's CI shape, translated to Python.

- `ci.yml` — push/PR to `main` + `develop` runs ruff + pyright + pytest
  matrix (Python 3.11 + 3.13) + `empirica compliance-report` + pip-audit
- `release.yml` — tag-triggered (`v*.*.*`) PyPI publishing via OIDC
  trusted publishers (no PYPI_API_TOKEN secret needed once configured) +
  Docker build/push (Debian + Alpine) + Homebrew tap auto-update +
  GitHub release. Chocolatey out-of-band (kars85 lane).
- `dependency-scan.yml` — weekly + on `pyproject.toml` PRs: pip-audit
  --strict, hard-fails on any unfixed CVE
- `dependabot.yml` — weekly grouped updates: `pinned-security`
  (cryptography, gitpython, lxml, pydantic, python-dotenv,
  python-multipart, requests), `lint-and-test` (ruff, pyright, pytest*),
  GitHub Actions version updates
- `docs/architecture/CI_CD.md` — full workflow inventory, secrets
  reference, OIDC trusted-publisher setup, local↔CI alignment plan

### Added — MCP / CLI parity for visibility + epistemic_source

The `mcp__empirica__finding_log`, `unknown_log`, `deadend_log`,
`mistake_log`, `assumption_log`, `decision_log` tools now expose
`--visibility {public,shared,local}` and
`--epistemic-source {intuition,search,mixed}` as enum params. Closes
the gap where the cross-Claude intelligence-sharing discipline was
only enforceable through bash CLI, not through the MCP path.
`_ENUM_PARAMS` extended in `empirica-mcp/empirica_mcp/server.py`.

### Added — `source-archive` Cortex sync (Phase 1.5)

When `CORTEX_REMOTE_URL` + `CORTEX_API_KEY` are set, `empirica
source-archive` now calls `DELETE /v1/sources/{id}` on Cortex after
the local archive succeeds. Best-effort — network/HTTP failures never
block the local archive; status surfaces in the response as
`{"cortex": {"synced": false, "status": N, "error": "..."}}`. 7 new
tests covering env-unset no-op, success path, HTTPError, URLError,
`CORTEX_URL` alias.

### Added — Cortex creds via `~/.empirica/credentials.yaml`

The browser extension saves `cortexUrl` + `cortexApiKey` to chrome.storage
so users don't re-enter creds per browser session. The CLI had no
equivalent — only env-var resolution. v1.9.4 wires Cortex into the
existing `CredentialsLoader` so a `cortex:` block in
`~/.empirica/credentials.yaml` is now picked up by all three Cortex
call sites (`projects-bulk-register`, `source-archive` Cortex sync,
POSTFLIGHT `/v1/sync` push).

```yaml
# ~/.empirica/credentials.yaml
version: 1.0
cortex:
  url: https://cortex.getempirica.com
  api_key: ctx_empirica_mem_...
```

Per-field precedence: CLI flags → env vars → credentials file → None.
Setting `CORTEX_API_KEY` in env still picks `url` up from the file —
useful for CI where the key is a secret but the URL is stable.

### Added — Daemon credentials write endpoint (`POST /api/v1/credentials/cortex`)

The Chrome extension stores `cortexUrl` + `cortexApiKey` in
chrome.storage; chrome.storage can't reach the filesystem to populate
the CLI's equivalent. v1.9.4 closes that loop with a daemon endpoint
the extension POSTs to — the daemon (same machine, localhost-only)
writes the file on the extension's behalf.

```bash
POST /api/v1/credentials/cortex
  {"url": "https://...", "api_key": "ctx_..."}
GET  /api/v1/credentials/cortex
  → {"url": "...", "api_key_set": true, "api_key_preview": "...wxyz"}
```

Security model:
- Localhost-only (inherits existing CORS restriction to
  `chrome-extension://*` + `http://localhost*`)
- Atomic file write (tempfile + `os.replace`) — no partial-write
  corruption
- Merge semantics: only the `cortex:` block is touched; `providers:`,
  `version:`, and other sections are preserved verbatim
- GET returns last-4-chars preview only — full key never crosses the
  wire on reads, so even if CORS gets loosened later, exfiltration
  isn't possible from the read path

Per v0.7.9 handoff spec — extension v0.7.9 ships the matching
"Also save to local CLI" Settings checkbox.

16 tests in `tests/test_cortex_credentials_loader.py` covering reader
precedence (7) + writer atomicity / preservation / cache invalidation
(6) + endpoint round-trip / preview-only / empty-payload (3).

### Changed — `projects-bulk-register` sources from `registry.yaml`

The command was over-engineered. Mid-1.9.4 cycle, David flagged the
complexity (Extension Claude's `--only-existing` flag + Cortex
`/v1/collections` intersection round-trip + dry-run coordination)
and pointed out the simpler model: `registry.yaml` (added in 1.9.3 for
the daemon multi-project work) is already the user's curated set —
the same file the daemon reads to decide which projects to serve.
`bulk-register` should ALSO read it. The intersection happens at
curation time, not at command time.

What ships:

- **Default source: `~/.empirica/registry.yaml`** (the curated set the
  daemon serves). Populate it via `empirica projects-discover --register`.
- **`--from-discovered` flag** — opt-in to source from the raw scanner
  output (`~/.empirica/discovered_projects.yaml`) for the "register
  everything I have, no curation" workflow
- **`--force-metadata-update`** — kept; still sets the body flag for
  Cortex's safe-update of existing rows

What got removed:

- `--only-existing` flag (redundant — registry.yaml IS the curated set)
- `_fetch_cortex_collections()` helper + Cortex `/v1/collections`
  round-trip
- `_filter_to_registered()` intersection logic
- `_maybe_resolve_cortex_config()` conditional auth helper
- ~80 LOC delete, 6 tests instead of 13

Backstop preserved: `_workflow_postflight._cortex_resolve_project_metadata()`
still enriches `/v1/sync` payloads with `name + repo_url` so Cortex's
auto-create on unknown project_ids doesn't seed rows with `name=<UUID>`,
`repo_url=""` (EC-2 root cause from the v0.7.8 handoff).

### Added — empirica-mcp tests

The empirica-mcp package shipped 319 tests across 3 new files:

- `test_command_builder.py` — `_build_cli_command`, `_resolve_cwd`,
  `_err_text` from the v1.9.3 refactor
- `test_tool_schema.py` — `_build_tool_schema` branches (numeric /
  boolean / enum / list / stdin_json / submit_* special cases)
- `test_registry_integrity.py` — parametrized over every TOOL_REGISTRY
  entry: required keys present, required ⊆ params, list_params ⊆ params,
  positional ∉ params, schema builds without error, registry size floor

Caught one real registry bug in the process (`noetic_batch` declared
`required: ["intent"]` but `intent` lives in stdin JSON, not params).

### Added — `workflow_commands.py` split (3933 LOC → 4 modules)

Largest single file in the codebase split via AST-driven prefix
grouping. Public handler signatures + import paths preserved; legacy
test imports keep working via re-export shim:

- `_workflow_shared.py` (612 LOC) — db/session resolution, sentinel
  hook invocation, retrospective counters, vector normalization,
  noetic/voice guidance, retrospective helpers (shared by check +
  postflight)
- `_workflow_preflight.py` (747 LOC) — `handle_preflight_submit_command`
  + pattern retrieval + behavioral feedback
- `_workflow_check.py` (1103 LOC) — `handle_check_command` +
  `handle_check_submit_command` + gate logic + drift + blindspot scan
- `_workflow_postflight.py` (1431 LOC) — `handle_postflight_submit_command`
  + storage pipeline (qdrant/cortex/breadcrumbs/episodic/snapshots) +
  grounded verification + compliance loop
- `workflow_commands.py` (61 LOC) — thin re-export shim

### Changed — cross-project artifact sharing taught in system prompt + docs

The `--visibility {public,shared,local}` flag and `project-search
--global` have been available for releases but nothing taught AIs to
use them as a coherent cross-Claude intelligence-sharing discipline.
Three doc updates:

- `empirica-system-prompt-lean.md` (COLLABORATIVE MODE table) — new
  signal→action rows for `--visibility shared` on ecosystem-wide
  findings, `project-search --task --global` proactive lookups, and
  cross-project artifact writing via `--project-id <name>`. New
  section explaining visibility tiers + honest scope caveat
- `docs/reference/api/CROSS_PROJECT.md` — new "Visibility (push side)"
  section with the public/shared/local matrix and when to use which
- Caveat surfaced in both: v1.9.3 `--global` only hits the
  `global_learnings` Qdrant collection, not the full per-project
  surface (the broader walk is a deferred goal)

### Changed — empirica-mcp `call_tool()` refactored D27→C14

Extracted `_build_cli_command`, `_resolve_cwd`, `_err_text` helpers.
Drops the noqa: C901 suppression. Behavior unchanged.

### Fixed — broken markdown links to gitignored draft directories

5 broken links in `docs/architecture/PROPOSAL_AI_SERVICE_SCANNER.md`
and `docs/guides/UPGRADE_TO_1.9.md` pointed at `docs/specs/` and
`docs/research/` — both intentionally gitignored as draft directories.
Converted to plain-text references: `*text* — \`path\` (local-only
draft, not in public repo)`. Local sees the files and the links
resolve there too; CI's fresh checkout no longer flags 5 broken links
that pass locally.

### Removed — internal-only docs from public tree

Audit pass for content that shouldn't be in the public repo:

- `docs/architecture/CHAT_OVERNIGHT_PLAN.md` (260 LOC) — David's
  personal autonomous-build brief (moved to gitignored
  `.empirica/notes/historical/`)
- `docs/architecture/PROMPT_FOR_EMPIRICA_CLAUDE_source_aware_sentinel.md`
  (222 LOC) — AI-to-AI handoff prompt (same destination)
- `docker-compose.yml`: `/home/yogapad/.empirica` → `${HOME}/.empirica`
- `empirica/cli/command_handlers/diagnose_ecodex.py:854`: hardcoded
  `/home/yogapad/empirical-ai/...` path → resolves via
  `Path(empirica.__file__).parent / "plugins/..."`
- `docs/architecture/instance_isolation/KNOWN_ISSUES.md:396`: example
  path anonymized to `<project-path>/...`

Plus forward-looking `.gitignore` patterns:
```
docs/**/PROMPT_FOR_*.md
docs/**/*OVERNIGHT*PLAN*.md
```

### CI / compliance

Hardened the CI compliance step to match local environment:

- `fetch-depth: 0` + `fetch-tags: true` on the compliance job so
  `release_chain` sees the git tag and `ai_transparency` can sample
  50 commits (was 0 with default fetch-depth: 1)
- Install `[dev,api,tui,vector]` + `./empirica-mcp[dev]` so pyright's
  80 `reportMissingImports` (flask, fastapi, mcp, etc.) disappear
- 8 environment-dependent test files marked `@pytest.mark.integration`
  (subprocess `empirica`, git-init CWD, populated DB requirements).
  CI runs `pytest -m "not integration"`. Integration job for those 85
  tests is a logged follow-up
- 5 hardcoded `/home/yogapad/...` paths in tests replaced with
  `REPO_ROOT = Path(__file__).resolve().parents[3]`
- Per-line `# pyright: ignore[reportMissingImports]` on
  guarded-by-try-except PIL/cv2/textstat/proselint imports

Compliance score on CI now 1.0 (8/8 deterministic checks); was 0.5
(4 passing, 4 failing on env-specific grounds).

## [1.9.3] — 2026-05-12

### Added — Daemon multi-project support

The `empirica serve` daemon now serves all locally-known projects from a
registry instead of being bound to one project at startup. Tier 2/3 users
with multiple `.empirica/` directories on the same machine no longer need
to restart the daemon to switch project context.

- **`~/.empirica/registry.yaml`** — new registry file listing projects the
  daemon is willing to serve. Atomic writes (tempfile + rename). YAML
  chosen so users can hand-edit with comments. Schema:
  ```yaml
  version: 1
  projects:
    - project_id: 748a81a2-ac14-45b8-a185-994997b76828
      slug: empirica
      name: empirica
      path: /home/user/empirical-ai/empirica
      repo_url: https://github.com/EmpiricaAI/empirica
      last_seen: 2026-05-12T08:32:00Z
  ```
  `project_id` is the Cortex UUID when registered, or a local slug for
  Empirica-only users.

- **Per-request `?project_id=X` query param** on every GET `/api/v1/`
  endpoint. No param → CWD-bound active project (existing behavior,
  backward-compat). `?project_id=X` → registry lookup. `?path=Y` →
  power-user bypass (opens `Y/.empirica/` directly, no registry lookup).
  Endpoints covered: `/health`, `/bootstrap`, `/goals`, `/findings`,
  `/decisions`, `/unknowns`, `/mistakes`, `/dead-ends`, `/assumptions`,
  `/sources`, `/artifacts/graph`, `/artifacts/{id}`.

- **`/api/v1/health` exposes `known_projects[]`** — full registry surfaced
  in the health response so the Chrome extension can populate its project
  dropdown without round-tripping Cortex.

- **`empirica projects-discover --register`** flag — after scanning, upsert
  each discovered project into `~/.empirica/registry.yaml`. Reads each
  project's `.empirica/project.yaml` to extract the canonical `project_id`
  (Cortex UUID when registered; slug otherwise). Idempotent.

- **`empirica projects-discover --register --prune`** — also remove
  registry entries whose path no longer exists or no longer contains
  `.empirica/`.

- **`empirica daemon-list`** verb — prints the registry contents
  (table / yaml / json) for quick inspection.

- **27 new tests** across `tests/test_registry.py` (registry module:
  load/save round-trip, atomic write, upsert idempotency, prune semantics)
  and `tests/test_daemon_multi_project.py` (route-level: `?project_id=X`
  hits + 404 misses, `?path=Y` bypass, no-params CWD fallback, 503 when
  daemon unbound).

### Security

- **CVE-2026-42561** — pin `python-multipart>=0.0.27` (was 0.0.26 transitively
  via `mcp`/`nicegui`/`p4-confidence-tracker`). Direct pin in core
  `pyproject.toml` overrides the transitive resolution. `pip-audit` clean.

### Added

- **`empirica source-archive` CLI** (SOURCES_LIFECYCLE_SPEC Phase 1) — soft-delete
  verb for epistemic sources. Layer A (sources table) gets `archived=1` +
  `archive_reason` + `archive_target_id` + audit log; Layer B (Qdrant chunks)
  gets hard-deleted via batched filter; Layer C (artifact_edges) is immutable.
  Four reasons supported: `user_deleted`, `file_missing`, `url_unreachable`,
  `superseded` (requires `--target-id`). `source-list` excludes archived by
  default; pass `--include-archived` to see them. Empirica is authoritative;
  the Cortex API push is supplementary follow-up (Phase 1.5).
- **`goals.description` field** (migration 043) — Linear/GitHub/Jira-style split:
  `objective` is the short title (≤200 chars), `description` is the long-form
  body with acceptance criteria, scope notes, success metrics. Both writable
  via `empirica goals-create --objective "..." --description "..."`. Older
  rows keep `description = NULL`; new rows fill both.

### Changed

- **Goal description max length** bumped from 1000 → 2000 chars for richer
  acceptance-criteria capture. The 1000-char ceiling was tripping on standard
  Linear-style spec bodies.
- **System prompt + epistemic-transaction skill** updated to teach AIs the
  goal-vs-subtask discipline natively: `goals-add-subtask` for decomposition,
  `goals-complete-subtask --evidence` for closure with grounded evidence.
  Plus batch-op signal→action rows (`log-artifacts`, `resolve-artifacts`,
  `delete-artifacts`) and `noetic-batch` guidance.
- **Statusline glyph parity** — swap `⚙` (U+2699, ambiguous east-asian-width)
  to `🔨` (U+1F528, wide) so the praxic-phase indicator no longer renders over
  the `%` confidence digit on terminals that don't normalize ambiguous-width
  glyphs. Matches existing doc references which already used `🔨`.
- **CONTRIBUTING.md** rewritten to reflect the current plugin + skill +
  hook architecture; legacy `docs/human/developers/system-prompts/` directory
  deleted (kept the lean template for opt-in `--full-prompt` mode); duplicate
  agent `.md` files de-duped; forgejo remote removed from public docs.

### Fixed

- **kars85 #102** — `strftime('%s', 'now')` dialect adapter now translates to
  `EXTRACT(EPOCH FROM NOW())` on PostgreSQL backends. Was breaking
  `project-bootstrap` on Postgres-backed deployments.
- **Statusline cascade-aware scoping** for the provenance widget (later
  reverted — see below); recency-merge bug surfaced during widget development.

### Reverted

- **Statusline `🔎X%` provenance widget** — shipped briefly through
  iterations, then pulled. The signal it was meant to surface (intuition vs
  search ratio) doesn't apply in CLI surfaces: Claude Code *is* the harness,
  so by definition every artifact gets shaped by external reads/greps/web
  fetches. The widget belongs on Claude Desktop and chat surfaces where
  context isn't externally grounded by default. Logged as article material;
  zero net statusline behavior change after revert.

### Notes

- **Cryptography pin cap `>=44.0.1,<48`** carried over from 1.9.2 — keeps
  shared-env compat with `pynitrokey`/`spsdk` and other hardware-token tools
  that pin `cryptography<47`. We use no 48-only API.

## [1.9.2] — 2026-05-08

### Added — Three-circle bootstrap aggregator (v0.6 spec)

Replaces the uniform-decay model with a three-circle surfacing model that
captures different "kinds of relevance" instead of treating everything as a
recency function. Implements `docs/specs/PROPOSAL_BOOTSTRAP_AGGREGATOR.md`.

- **Circle 1 — `active_state`** — recency-decayed via per-type half-lives
  (∞ for in-progress goals/subtasks, 30d for findings/decisions, 14d for
  dead-ends/mistakes). Tiebreaker only — circle is small.
- **Circle 2 — `persistent_reference`** — never decays, fixed budgets.
  Decisions with active outcome (rationale still load-bearing), verified
  or falsified assumptions (now ground truth), sources (citation base).
- **Circle 3 — `topic_relevant_backlog`** — Qdrant cosine similarity to
  active topic (default threshold 0.65), per-type slot budgets. Surfaces
  open backlog plus completed-on-topic / resolved-on-topic / dead-ends-on-
  topic for anti-clobber. Skipped when no topic detected.
- **Active topic detection** — deterministic 3-step fallback chain:
  transaction.task_context + active_goal.objective → recent (7d)
  high-impact findings → none.
- **Wire shape `schema_version: "2"`** — three top-level keys, every item
  carries `weight`, `surface_reason`, `similarity_score` (circle 3 only),
  `related_to[]` (depth=1 edge fold from `artifact_edges` via single
  batched query).
- **Public API**: `build_bootstrap_payload()` — pure function consumed by
  the CLI hooks (post-compact / session-init), the daemon endpoint
  `GET /api/v1/bootstrap`, and the MCP tool
  `mcp__empirica__bootstrap_context`. New `empirica bootstrap-context`
  CLI verb for direct introspection.

### Added — Bootstrap injection trio (Items 4/5/6)

Three new injection surfaces that surface relevant artifacts at the moments
the AI is making decisions, not just at session start.

- **Item 6 — `*-log` response enrichment with `suggested_links`** — every
  `finding-log` / `unknown-log` / `deadend-log` / `mistake-log` /
  `assumption-log` / `decision-log` call now returns up to 5 semantically
  similar existing artifacts above 0.65 cosine similarity. AI can anchor
  edges via `--related-to <id>` on a follow-up call. Closes the "AI
  doesn't think to link artifacts" gap measured by `edges_with_artifacts`
  in the v0.5 substrate retrospective.
- **Item 4 — PreToolUse file-relevance nudge** — when the AI is about to
  Edit/Write/MultiEdit a file, the sentinel-gate hook now surfaces a one-
  line summary of artifacts already referencing that file:
  `FILE-RELEVANCE: 2 findings, 3 dead-ends reference this file`. SQLite
  LIKE search across all six artifact text columns, ~50ms hot-path budget
  via per-table query caps.
- **Item 5 — UserPromptSubmit prompt-relevance** — every substantive user
  prompt now triggers an embed → semantic search → `<prior-context>` block
  injection. Top-3 most-similar artifacts above threshold appear in
  additionalContext so the AI's first response is conditioned on prior
  project knowledge rather than internal weights alone. ~200ms hot-path
  budget.

### Added — Compliance + lint enhancements

- **`empirica docs-link-check`** — general broken-link checker for tech
  docs. Tier-prioritized output (key README, per-folder READMEs, deep
  links). Standalone CLI verb plus opt-in compliance check.
- **`tech_docs_links` compliance check** — separate from `tech_docs`
  coverage. Mapped to EU AI Act Art. 11 + Annex IV.
- **`repo_hygiene` version_file** — now accepts Rust `Cargo.toml` and
  Node `package.json` shapes alongside Python `pyproject.toml`, supporting
  cross-language repos in the empirica ecosystem.
- **`rust-docs-assess` (Tx-BA)** — Rust-aware tech_docs check that
  understands `cargo doc` semantics so Rust crates aren't penalized for
  missing Python-style docstrings.
- **Tx-AG investigation-proportionality budget** — the soft block on
  `<investigation-proportionality>` was empirically ineffective (8 search
  rounds in a hypothesis-bearing user prompt). Sentinel-side budget now
  *enforces* the limit, denying Read/Grep/Glob once the per-prompt budget
  is exceeded. Hard constraint instead of soft text.
- **Tx-AJ EMPIRICA_SENTINEL_FAIL_CLOSED toggle** — opt-in fail-closed mode
  for hardened deployments. Default unchanged (fail-open + SENTINEL_CRASH
  to stderr) for dev. Production agentic frameworks can flip the bit so
  sentinel crashes deny rather than silently allow.
- **Tx-AK ecodex vendored hook drift detector** — `empirica diagnose
  --frontend ecodex` now flags when the empirica plugin's vendored hook
  scripts have drifted from canonical sources, catching silent skews.

### Added — Side-fix surfaced by Item 6

Three Qdrant embed functions (`embed_single_memory_item`,
`embed_assumption`, `embed_decision`) previously omitted `artifact_id`
from their payloads. This silently broke `circle_3._qdrant_similarity_pull`
in the bootstrap aggregator — `payload.get("artifact_id")` always missed,
so `topic_relevant_backlog` returned empty in practice. All three payloads
now include `artifact_id`. SQLite reverse-hash fallback in
`suggested_links` resolves pre-fix Qdrant points without requiring a
`project-embed` rebuild.

### Internal

- 84 new tests across the bootstrap surface (29 aggregator + 19
  suggested_links + 17 file_relevance + 19 prompt_relevance). Full suite
  green at 2293 passed, 4 skipped.
- `empirica-mcp/` brought into the repo's lint scope. Was previously
  outside `tool.ruff.include`. 25 ruff errors cleaned (mostly auto-fixable
  whitespace + import ordering); one C901 noqa'd on the flat MCP-tool
  routing function with a refactor goal logged for the next cycle.

## [1.9.1] — 2026-05-06

### Added — v0.5 LOCAL-ARTIFACTS daemon (T1-T5)

The `empirica serve` daemon gains 16 new endpoints for local artifact access,
unblocking the Empirica chrome extension's full Artifacts pane evolution.
Empirica-only users (no Cortex account) can now see their artifacts in the
extension for the first time. Hybrid users get faster active-project queries
than Cortex roundtrips. Cortex-only users are unaffected.

- **`/api/v1/health` extension** — adds `project_id` (canonical UUID),
  `project_path`, `project_name`, `project_slug`, `repo_url` so the extension
  can match dropdown's active project against the daemon's bound project and
  populate the dropdown for users without Cortex.
- **8 per-type list endpoints** — `/goals`, `/findings`, `/decisions`,
  `/unknowns`, `/dead-ends`, `/mistakes`, `/assumptions`, `/sources`. Each row
  carries `related_to[]` from the new `artifact_edges` table.
  Type-specific filters (`?status=`, `?confidence_min=`).
- **4 single-artifact CRUD endpoints** — `GET /artifacts/{id}` (polymorphic
  type resolution + edge neighborhood), `PATCH /artifacts/{id}/resolve`
  (per-type semantics), `PATCH /artifacts/{id}` (whitelisted partial update),
  `DELETE /artifacts/{id}` (three-layer cleanup: sqlite + edges + Qdrant +
  git notes).
- **Graph endpoint** `GET /artifacts/graph` — bidirectional BFS over
  `artifact_edges` with `seed_id` / `session_id` / `types` / `depth` /
  `max_nodes` filters.
- **3 batch endpoints** — `POST /artifacts/log` (proxies `log_artifacts_graph()`
  pure function), `POST /artifacts/resolve`, `POST /artifacts/delete`.
- **Migration 041** — new `artifact_edges` table with PRIMARY KEY (from_id,
  to_id, relation), `(to_id, relation)` inverse-query index, `metadata` JSON
  column for forward-compat. Backfills existing edges from `data.edges` JSON
  in artifact tables. Fixes silent edge-drop bug where assumptions and
  decisions (which had no `data` column) lost edges entirely.
- **Migration 042** — adds `impact REAL DEFAULT 0.5` to `project_dead_ends`
  and `mistakes_made` on long-lived DBs. Migrations 007/012 only covered
  findings/unknowns; the schema CREATE TABLE has it for fresh DBs but no
  ALTER existed for upgrades. Without this migration, `GET /api/v1/dead-ends`
  500s on real-world DBs.
- **Daemon project resolver** at `empirica/api/daemon_project.py`. Two-layer
  resolution: `InstanceResolver.project_path()` (canonical chain) → CWD walk-up
  for `.empirica/project.yaml` (daemon-specific tail for "no CC instance"
  case canonical fails-fast on by design). Slug→UUID lookup via the `projects`
  table when yaml's `project_id` is a slug. Process-lifetime cache.

### Fixed

- **`/api/v1/dead-ends` 500 on real-world DBs** — root-caused to missing
  `impact` column on long-lived `project_dead_ends`/`mistakes_made` tables.
  Migration 042 closes the gap.
- **CORS preflight 400 from chrome-extension origins** — the daemon's CORS
  config previously used `allow_origins=["chrome-extension://*", ...]` with
  literal globs, which Starlette does not expand. Real chrome-extension
  origins were silently rejected. Switched to `allow_origin_regex`.
- **Project_id slug-vs-UUID mismatch** — `.empirica/project.yaml.project_id`
  is often a slug (e.g. `"empirica"`) matching `projects.name`, not the
  canonical UUID used in artifact tables. Daemon now does the slug→UUID
  lookup so `/health.project_id` and per-project queries use the right
  identifier.
- **`empirica delete-artifacts` git-notes gap** — CLI delete was leaving
  stale git notes at `refs/notes/empirica/{type}/{id}` after sqlite + Qdrant
  cleanup. The CLI now also runs `git update-ref -d` to clean the third
  storage layer, matching the new daemon `DELETE /artifacts/{id}` behavior.
- **Silent edge drop on assumptions/decisions** — pre-migration 041, edges
  pointing from these types had no storage location (their tables had no
  `data` JSON column) and `_store_edge` no-op'd them. Now persisted in the
  normalized `artifact_edges` table.

### Internal

- `log_artifacts_graph()` factored as a pure function in `graph_commands.py`
  so the daemon's `POST /artifacts/log` calls it directly without subprocess
  overhead. CLI handler is now a thin wrapper.
- `_ReadOnlyDB` wrapper (sqlite3 direct, no `SessionDatabase` init chain) for
  daemon read endpoints. Avoids dragging in the migration runner / repository
  init for endpoints that are pure read paths.
- 96 new tests across 5 transactions: 37 (T1) + 15 (T2) + 15 (T3) + 14 (T4) +
  15 (T5). Includes E2E subprocess + httpx tests that exercise real uvicorn
  binding and CORS preflight (caught the CORS bug).
- Wire-shape ping committed at `empirica-extension/docs/v0.5-LOCAL-ARTIFACTS.md`
  (commit cd5fa2e in that repo) flagging the three bug fixes for the extension
  consumer migration.

## [1.9.0] — 2026-05-06

### Added — Goal-driven post-tests bridge

Goals can now declare measurable success criteria that auto-evaluate at
POSTFLIGHT. The "I preserved your voice" / "all subtasks done" / "metric X
under threshold" claim becomes a falsifiable check with a number attached.

- **Evaluator protocol + registry** at `empirica/core/post_test/criterion_evaluators/`.
  `CriterionContext`, `CriterionResult`, `CriterionEvaluator` Protocol; first-applicable
  dispatch with exception isolation (raises absorbed as skipped, not fatal).
- **`SubtaskCompletionEvaluator`** (built-in, auto-registered for `validation_method=completion`):
  ratio of completed subtasks vs threshold, default 1.0. Zero-subtask path falls back to
  `is_completed` flag, otherwise skipped.
- **`EvidenceMetricEvaluator`** (built-in, `validation_method=quality_gate`): reads a named
  metric from the POSTFLIGHT `EvidenceBundle`, applies the metric's declared
  `direction` (`higher_is_better` / `lower_is_better`) for op selection, compares against
  threshold. Skips cleanly on missing metric.
- **`goal_criteria` block in POSTFLIGHT response** with per-criterion results
  (`evaluated`, `passed`, `failed`, `skipped`, `iteration_needed`). Self-diagnosing —
  when an evaluator is registered but doesn't apply (metric absent), the message names
  the evaluator and explains why instead of "no evaluator registered".
- **`GoalRepository.list_active_criteria_for_session` + `update_is_met`** persist
  evaluation results to both the normalized `success_criteria` table and the parent
  goal's `goal_data` JSON for read-path consistency.
- **`GoalRepository.add_success_criterion(...)`** SDK helper for programmatic
  criterion authoring.

### Added — Typed `--success-criteria` parser

`empirica goals-create --success-criteria '["method:metric@op:threshold", ...]'`
now parses the typed expression form. Examples:

```bash
empirica goals-create --objective "Preserve David's voice in published outreach articles" \
  --success-criteria '["quality_gate:prose_stylometry_composite_drift@<=0.25"]'

empirica goals-create --objective "Refactor auth module" \
  --success-criteria '["completion:subtask_ratio@>=0.9"]'
```

Bare strings continue to default to `validation_method=completion` for backward
compatibility. Op `<=` / `>=` is informational — evaluator's direction inference handles
comparison semantics. Malformed expressions fall back to bare-string completion (no crash).

### Added — Stylometry / voice-drift collector

Computes 12 stylometric markers from session prose and compares against a voice
fingerprint at `~/.empirica/voice/<name>.fingerprint.json`. Emits
`prose_stylometry_composite_drift` as an `EvidenceItem` consumable by the
goal-criterion `EvidenceMetricEvaluator` — turns voice preservation from
asserted into measured.

- T1 markers: contractions ratio, first-person ratio, function-word ratio,
  type-token MTLD, sentence-length stdev, avg word length.
- T2 markers: punctuation distribution, question/exclamation/em-dash rates,
  sentence-initial token diversity, paragraph rhythm.
- Voice resolution priority: `EMPIRICA_VOICE` env > project `.empirica/voice/.default`
  > user `~/.empirica/voice/.default`. Activation gated on prose ≥ 200 words.
- Drift direction inference: `formal_pull` / `informal_pull` / `mixed` /
  `within_tolerance` / `no_signal` from formal-aligned marker movements.
- Pure stdlib + hardcoded contraction (~50) and function-word (~150) lists. No
  heavyweight deps. Curly apostrophes normalized.
- Background: van Nuenen et al. (April 2026) — all frontier models drift toward
  formality regardless of voice-preservation prompts. Voice belongs at the
  measurement layer, not the instruction layer.

### Added — Content-aware source-provenance nudge

When `*-log` commands receive text containing URLs but no `--source` flag, the
CLI emits a stderr nudge naming the detected URL and listing three concrete
remediations (`empirica source-add` then re-log, tag with `--epistemic-source
search`, or suppress with `EMPIRICA_SUPPRESS_PROVENANCE_NUDGE=1`).
Non-blocking — artifact still logs.

Closes the long-standing source-adoption gap (prior nudges at CHECK and
POSTFLIGHT measured 0% adoption). Symmetric `--source` flag added to
`assumption-log`, `decision-log`, `mistake-log` parsers (previously only on
finding/unknown/deadend).

### Added — `EvidenceItem.direction` + `EvidenceBundle.has`/`get`/`direction` helpers

Net-new optional `direction: str = "higher_is_better"` field on `EvidenceItem`.
Collectors emitting raw error counts / violation densities should set
`"lower_is_better"`. New `EvidenceBundle` helpers for named-metric lookup —
`has(metric)` / `get(metric)` (prefers `raw_value` when scalar, falls back to
normalized `value`) / `direction(metric)`. Used by goal-criterion
EvidenceMetricEvaluator. Backward-compatible — existing emitters don't need
changes.

### Added — Live-scan semantic index

`docs/SEMANTIC_INDEX.yaml` is no longer a hand-managed cache that drifts every
release. The loader detects staleness against source mtimes and live-scans
automatically, writing the refreshed result back so subsequent reads stay fast.
Graceful degradation when scan fails (falls back to stale cache before
returning None).

- `scan_project` extracted to `empirica/core/docs/semantic_scan.py` so loader
  + generator script share the implementation.
- `load_semantic_index(force_scan=False, write_back=True)` — optional kwargs;
  positional callers unaffected.
- The committed YAML is deleted; will regenerate on first call. (Was 326
  entries cached vs 434 live = 33% stale, 6 weeks of doc additions invisible
  to semantic search.)

### Added — `empirica projects-discover` + `projects-list` + `projects-bulk-register`

Power-user CLI for bulk-linking N local `.empirica/` repos to Cortex in one shot.
Per `empirica-extension/docs/v0.5-BULK-PROJECT-LINK.md`.

- **`projects-discover`** walks roots (default `$HOME`) for projects identified
  by `.empirica/project.yaml`. Outputs YAML/JSON manifest with path, name,
  `repo_url` (ssh→https normalized), `git_remote_origin`. Default cache:
  `~/.empirica/discovered_projects.yaml`. `--max-depth`, `--include-hidden`
  flags. Skips noise dirs (`node_modules`, `.git`, `.venv`, `__pycache__`,
  `build`, `dist`, etc.).
- **`projects-list`** reads cached manifest with `--refresh` for fresh scan.
  Table / yaml / json output.
- **`projects-bulk-register`** [Cortex-dependent] iterates manifest and POSTs
  each to Cortex's `/v1/projects/register`, falling back to `/v1/admin/projects`
  on 404/405. Idempotent — 409 (already exists) is silent skip. Network errors
  and other 4xx/5xx logged + loop continues. `--dry-run`, `--cortex-url`,
  `--api-key`, `--timeout` flags.

### Fixed — Sentinel quote-aware redirect detection (#NN)

`gh api ... | python3 -c "if x > 5: ..."` no longer false-positive blocked.
The `>` inside quoted python code was being treated as a shell file-redirect.
`_has_dangerous_redirects` now uses `_contains_outside_quotes` to match the
quote-aware logic already used by pipe and chain detection. Real redirects
(`cat foo > out.txt`) still block. Heredocs and stderr-suppress (`2>&1`,
`2>/dev/null`) still safe.

### Fixed — System-prompt template version drift (#100)

Closes Philipp's #100. The lean and full system-prompt templates had hardcoded
`v1.7.0` strings — drifted 8 minor versions before being caught. Every release
silently re-introduced drift.

Templates now use `{{ empirica_version }}` and `{{ generated_date }}`
placeholders. `setup-claude-code` substitutes them at write-time from
`empirica.__version__` and today's UTC date via the new
`_render_versioned_template` helper. Source templates never mutated; idempotent
re-renders. Real-template sanity tests fail if anyone reverts to a hardcoded
version. The drift cannot recur.

### Fixed — Goal-criterion dispatcher diagnostic message

When evaluators are registered but none apply (e.g., quality_gate criterion
whose named metric isn't in the bundle), the dispatcher now reports
`"Registered evaluator(s) for 'quality_gate' did not apply
(EvidenceMetricEvaluator) — required input absent"` instead of the misleading
`"No evaluator registered"`. Distinguishes the two paths in the response so
the failure mode is diagnosable without source-reading.

### Internal — Project-context guide rewrite

`docs/guides/PROJECT_SWITCHING_FOR_AIS.md` rewritten as authoritative reference.
The previous version was framed as "problem-to-solve" for the `project-switch`
verb that shipped in 1.3.0. New content covers what actually ships: TTY-pane
instance isolation, three resolution coordinates (`instance_id` /
`claude_session_id` / `project_id`), session row as canonical truth, project_id
resolution priority, cross-project `--project-id` flag, common failure modes
table, system-prompt guidance block.

### Internal — Tmux multi-pane guide refresh + cockpit section

`docs/guides/TMUX_MULTI_PANE_GUIDE.md` adds a Cockpit section
(launch/status/groups/TUI/notify_dispatcher) and rewires "Related Documentation"
to point at `instance_isolation/README.md` (entry point) plus new cross-refs to
`COCKPIT.md` and `NOTIFY.md`.

### Internal — `UPGRADE_TO_1.7.md` → `UPGRADE_TO_1.9.md`

Old 1.7-era plugin-rename + lean-core-as-experimental doc replaced. New doc
covers the 1.7→1.9 jump: goal-driven post-tests, stylometry, source nudge,
cockpit + groups, source-aware Sentinel substrate, commit-context + edge
declaration, live-scan semantic index, quote-aware redirect, lean core as
default. Plugin README inbound link updated.

### Internal — Compliance JSON↔human consistency regression tests

9 tests in `tests/test_compliance_consistency.py` lock in the invariant that
`compliance-report` JSON and human-formatted output always agree on
status/score/passed-counts. Both formats read the same `report["overall"]`
dict produced by `_compute_overall_status` — no parallel computation, no
cache. Tests sweep pass/fail combinations and use sentinel-mismatched values
to prove single-source-of-truth.

## [1.8.20] — 2026-05-04

### Added — Graph + temporal layer for the artifact store

The session that's been logging into `refs/notes/empirica/*` for months now
has primary-key access by commit. Three composable pieces:

- **`empirica commit-context <sha>`** (new CLI). Aggregates artifacts
  noted on a commit (or `--range rev1..rev2`, `--since DATE`,
  `--session ID`) and outputs them grouped by type with per-artifact
  `created_at` previews. Cached commit→artifact index at
  `.empirica/cache/commit_artifact_index.json` invalidates on
  `refs/notes/empirica/` mtime change. Per-commit JSON via
  `--output json`. Tier 1 in the Sentinel allowlist (read-only).
- **`--depth N` recursive walker.** Walks edges from each artifact's
  note JSON to render the epistemic neighbourhood at a commit. Edge
  sources, in order: graph-format `<type>_data.edges[]` from
  `log-artifacts`, `goal_id`, `subtask_id`,
  `<type>_data.parent_id` + `parent_type`. Cycle detection via visited
  set. Tree output with relation labels (`└─ [type/short_id] ←relation
  preview`) in human mode; full nested JSON in `--output json`.
- **Inline edge declaration on individual `*-log` commands.** All six
  artifact log commands (finding/unknown/dead-end/mistake/assumption/
  decision) gain `--edge ID:RELATION` (canonical, repeatable) and
  `--related-to ID` (convenience, defaults relation `related`).
  `decision-log` additionally accepts `--evidence-from ID` for
  evidence-relation links. Edges persist to both SQLite data column
  (via `_store_edge` plumbing from `log-artifacts`) and the
  artifact's git note (read-modify-write via `git notes` plumbing —
  uniform across types). Walker traverses them automatically.

### Added — Post-compact temporal trail

`post-compact.py` now injects a one-line trail into all three prompt
generators (new-session, transaction-continue, check-gate) pointing
at `commit-context`. After a compaction, AIs see e.g.
`Temporal trail: 4,343 artifact git notes anchored to commits.
Query: empirica commit-context <sha> | --since <date>`. Closes the
discoverability gap that previously required git-notes archaeology
to surface.

### Added — Sources discipline + edge-density behavioural nudges

Mirrors the existing artifact-breadth nudge. Both fire when a
transaction has ≥2 artifacts but zero declarations on the watched
dimension:

- **`edge_density_nudge`** — POSTFLIGHT retrospective +
  CHECK-proceed reminders surface `edge_density_note` /
  `edge_density_nudge` when `_retro_count_edges` returns zero. Walker
  reach scales with adoption.
- **`sources_discipline_nudge`** — same shape, counts artifacts
  with non-empty `source_refs`. Project adoption today is 2/3,131
  (~0.06%) — this nudge is the behavioural lever to lift it.
  POSTFLIGHT feedback exposes both as `edge_density_warning` /
  `sources_discipline_warning`.

### Added — Source-aware Sentinel substrate (v0, visibility-only)

Optional `--epistemic-source {intuition|search|mixed}` flag on every
`*-log` command (and `data.epistemic_source` in `log-artifacts`
payloads) tags how the artifact was arrived at. POSTFLIGHT
`calibration_reflection` surfaces a per-transaction
`epistemic_provenance` block with intuition/search/mixed counts +
ratio. Migration 040 adds the `epistemic_source` column to all
artifact tables. **v0 is visibility-only — no routing rule yet.**
The v1 routing-rule design lives in
`docs/architecture/PROPOSAL_SOURCE_AWARE_SENTINEL_v1.md`, deferred
until calibration history accumulates.

### Added — Cockpit groups mode (3-window layouts)

Per `docs/specs/PROPOSAL_COCKPIT_LAUNCHER.md` follow-up. The launcher
now supports `groups:` config — N alacritty windows, each running its
own tmux session with multiple panes. Config includes `surface:`,
`alacritty_args:`, `launch:` per pane. Augment-adopt: re-launching
adds missing panes without disturbing live processes. Dedup: skips
alacritty spawn when a tmux client is already attached. SIGHUP
isolation via alacritty `start_new_session=True`.

The shipped `_builtin_default()` is generic (single status window +
auto-detected projects). User-defined layouts live in
`~/.empirica/cockpit/config.yaml` — not bundled with the package.

### Added — `goals-list --status` filter + drift detection

- **`--status {planned|in_progress|completed|all|drift}`** flag
  filters by lifecycle stage. Takes precedence over `--completed`.
- **`drift` mode** surfaces rows where the `status` text and
  `is_completed` BOOLEAN disagree (a class of historical data drift
  that was silently excluded by the old default filter).
- **Default open count** now uses `is_completed = 0` as the canonical
  predicate (was `is_completed = 0 AND status != 'completed'` which
  silently dropped drift rows). Matches the statusline.
- **`drift_count` + `drift_hint`** appear in result metadata when
  drift exists, pointing at `--status drift`.
- **Bug fix:** `_handle_goals_list_command_helper` resolved
  `project_id` from session/context but didn't return it — caller's
  variable stayed `None` and the SQL filter never applied. Helper
  now returns the resolved id; caller assigns it back. Commands
  without explicit `--project-id` now correctly project-scope.

### Fixed — Python 3.10 compat (`datetime.UTC` → `timezone.utc`)

20 files across `core/`, `core/cockpit/`, `core/identity/`,
`core/persona/`, `core/notify/`, `metrics/` used
`from datetime import UTC` — a Python 3.11+ feature, while
`pyproject.toml` declares `requires-python = ">=3.10"`. Mechanical
sweep replaces with `from datetime import datetime, timezone` and
`tz=timezone.utc` (runtime-equivalent, 3.10-compatible).

### Fixed — Sentinel allowlist + signature cleanup

- `empirica compact-analysis` and `empirica commit-context` added
  to Tier 1 (read-only). Both were misclassified as praxic and
  required a CHECK gate.
- `launch_cockpit()` dropped unused `attach` parameter (no caller
  passed it).
- `annotate_loops_with_last_notify()` dropped unused
  `instance_label` parameter (caller updated).
- `sentinel-gate.py` removed redundant `if True:` wrapper.

### Internal — empirica-constitution skill

Added "About a past commit → `empirica commit-context <sha>
[--depth N]`" branch to the "I don't know something" decision tree.

## [1.8.19] — 2026-05-03

### Changed — `textual` is now an optional `[tui]` extra (headless mode)

- **Headless installs work out of the box** — `pip install empirica`
  no longer pulls `textual`. CI/CD environments, containers, and
  agent-driven consumers don't pay for the TUI dependency they don't
  use. `empirica status --json --all`, scanner verbs, and all CLI
  primitives function without it.
- **TUI install:** `pip install "empirica[tui]"` adds `textual` for
  `empirica tui` (interactive cockpit) and `empirica chat`. Both
  commands print a clear install instruction when the dep is missing
  instead of crashing with a raw ImportError.
- **INSTALL.md** documents the two installation modes.
- **Why:** Several open goals (cockpit headless mode, agent-driven
  status consumption, CI compliance gates) all wanted the same thing:
  decouple measurement from rendering. Optional dep is the cleanest
  cut.

### Added — Cockpit launcher v1 (`empirica cockpit launch/status/detach/kill`)

Per `docs/specs/PROPOSAL_COCKPIT_LAUNCHER.md`. Single command brings up
the canonical multi-Claude tmux layout (one window per project) with
abnormal-exit detection. Layout-only — Claude conversations regenerate
on each launch by design (that's `/compact` + Empirica artifacts'
job).

- **`empirica cockpit launch`** — idempotent: attaches if a session
  with the configured name already exists; otherwise creates the
  layout from `~/.empirica/cockpit/config.yaml`. Auto-generates a
  default config on first run (detects projects under
  `~/empirical-ai/` with a `.empirica/` folder). Hands off to
  `tmux attach-session` unless `--no-attach`.
- **`empirica cockpit status`** — read-only state snapshot. Reports
  session liveness, last clean shutdown, abnormal-exit state,
  configured project list. JSON or human output.
- **`empirica cockpit detach`** — writes the clean-shutdown marker +
  best-effort `tmux detach-client`. Useful as a hotkey wrapper.
- **`empirica cockpit kill [--prune]`** — destroys the tmux session
  and writes the clean-shutdown marker. With `--prune`, also removes
  dead per-instance state files (sister to `empirica instance prune`).
- **Abnormal-exit detection** — compares mtime of
  `~/.empirica/cockpit/last_session_start` vs `last_clean_shutdown` +
  checks the active.lock PID. Three outcomes: clean (start ≤ clean),
  already-running (lock PID alive), or abnormal (lock PID dead /
  missing). Likely cause inferred from `/proc/uptime` (reboot
  vs unknown — richer detection in v1.1).
- **State files** under `~/.empirica/cockpit/`: `config.yaml`,
  `last_session_start`, `last_clean_shutdown`, `active.lock`. Layout
  + state are deliberately separate.

Deferred to v1.1 (planned, follow-on): `cockpit save / restore`
snapshot support, ENP watcher heartbeat integration, interactive
first-launch config confirmation prompt.

18 new tests cover state-file mtime semantics, abnormal-exit decision
tree, config parsing, project detection, no-tmux paths.

### Added — Scanner Phase 3 cron-loop skill (closes the loop end-to-end)

- **New skill `/services-audit-cron`** — canonical biweekly cron loop
  template that wires `empirica services-audit` into Claude Code's
  `/loop` cron mode. Cadence `0 6 1,15 * *` (1st and 15th at 06:00 UTC),
  body invokes `services-audit` and feeds `.result` into
  `loop heartbeat --result` for the schedule signal. Mirrors the
  generic `/loop-cron` template; specialised for the scanner.
- **Cross-references** — `services-auditor` skill points at the cron
  sister; security-corpus README documents the scheduled-audit path.
- **What this completes:** 1.8.18 shipped `services-audit` (the body)
  and the loop registry (the schedule); this release wires them
  together with a documented template so operators register once and
  forget.

## [1.8.18] — 2026-05-02

### Added — `empirica chat` (Phase 1 demo mode)

- **New verb `empirica chat`** — single-instance focused workspace
  scaffolding (sister to the multi-instance cockpit). Per
  `docs/specs/CHAT.md`. Phase 1 ships the Textual app + session module +
  feed-replay demo mode (`--feed PATH --feed-delay SECONDS`) so the
  shape can be experienced without an app-server. Resume via
  `--session-id`. Bookkeeping for follow-on phases lives in
  `empirica/core/chat/`.

### Added — Security corpus populated (was Phase 1 stubs)

- **5 corpus files now ship with summary-grade canonical bodies**
  instead of section-ID-only stubs. Coverage: OWASP LLM Top 10 (2025),
  OWASP Agentic Top 10 (Dec 2025), NIST AI RMF 1.0, MITRE ATLAS,
  Google SAIF. Total corpus 737 lines (was 252).
- **Each section** has: canonical-source attribution, scanner relevance
  (which collector surfaces evidence for it), and concrete mitigations
  the auditor can recommend. The `services-auditor` skill's citations
  now resolve to real text instead of `_stub._` placeholders.
- **Section IDs unchanged** — every previously-citable anchor (LLM-A01
  through LLM-A10, Agentic-A01 through Agentic-A10, GOVERN-1.5,
  MEASURE-2.7, T1499, SAIF-2, etc.) still resolves. Future Phase 3
  corpus-refresh runs replace bodies in place; citations don't break.
- **README refresh policy** updated — corpus is no longer marked
  "stub" by default; per-file `Status:` front-matter declares freshness.

### Added — Scanner Phase 3 audit fire (services-audit + ntfy)

- **`empirica services-audit`** — one fire of the biweekly audit loop.
  Captures a fresh `scan --save`, locates the previous entry in
  `scan_history_<project_id>.jsonl`, diffs current vs prior, and emits
  a notification through `empirica.core.notify.dispatcher` when novel
  running services are detected. Returns structured JSON with a
  `result` field (`found` / `empty` / `fail`) shaped to feed straight
  into `loop heartbeat --result`.
- **Notification body** lists added processes (first 3 by name) and
  added listening port count, severity `warning`, source
  `loop:services-audit`, tags `[services-audit, security]`. Stdout
  fallback when ntfy isn't configured (existing dispatcher behavior).
- **`--no-notify`** flag suppresses dispatch for testing / dry-run.
- **Loop wiring** is the standard cron template — register a loop
  named `services-audit` with the canonical biweekly cron
  (`0 6 1,15 * *`), have the body call `empirica services-audit`,
  feed `.result` from the JSON into `loop heartbeat --result`. The
  command is the body; the loop registry is the schedule.
- 5 tests cover: first-run-no-prior, no-change, novelty triggers
  notify, --no-notify suppresses dispatch, no-project-id returns
  fail.

### Added — Scanner Phase 3 history verbs

- **`empirica scan-history`** — list past scan snapshots for the project
  (newest first, `--limit N`, `--output json|human`). Reads
  `~/.empirica/scan_history_<project_id>.jsonl`, the audit trail every
  `--save` run appends to. Surfaces scan_id, timestamp, host, process
  coverage ratio, error count.
- **`empirica scan-show <scan_id>`** — re-render a saved snapshot from
  `~/.empirica/scans/<id>.json`. Accepts UUID prefix (≥8 chars) so
  operators don't have to paste full IDs. Markdown by default, JSON
  for piping.
- **`empirica scan-diff <a> <b>`** — compare two saved snapshots.
  Reports added/removed processes (by name), per-name count changes,
  added/removed listening ports, and coverage delta. Both args accept
  UUID prefixes.
- These three verbs are the foundation for Phase 3's biweekly cron
  loop and ntfy integration — the cron fires `scan --save`, then
  optionally compares the new history tail against the previous run
  via `scan-diff` and pings on novel additions.

### Added — Secret-scan compliance check (trufflehog)

- **New `secret_scan` check** in `compliance-report --security` —
  invokes `trufflehog filesystem . --json --no-update` and produces a
  tier-aware result: `findings_verified` (active credentials confirmed
  by the issuing service's verifier — hard fail) vs
  `findings_unverified` (regex/pattern-only matches — advisory). Only
  verified findings fail the check; unverified are surfaced for review
  but don't break the gate, since pattern-only matches against AI-key
  detectors have a real FP rate when the verifier can't reach the
  issuing service.
- **Detector breakdown** in the verified case — per-detector counts
  (e.g. `{"Anthropic": 1, "OpenAI": 2}`) so the human summary makes
  the leak class legible at a glance.
- **Tool selection rationale** logged as a decision: trufflehog over
  gitleaks because the goal's primary criterion is AI-relevant
  credential detection (OpenAI/Anthropic/Cohere/HuggingFace) — these
  are first-class detectors with verifiers in trufflehog and only
  community-rule additions in gitleaks. AGPL-3.0 license is fine for
  separate-process invocation. Both tools require external install
  (neither is shipped); when the binary is missing, the check returns
  `status: unavailable` instead of crashing the report.
- Mapped to EU AI Act Art. 15(4), ISO/IEC 42001:2023 A.7.5, GDPR Art. 32.

### Added — Visibility tiers Phase 0 (PROPOSAL_VISIBILITY_TIERS.md)

- **`visibility` field on every artifact** — new TEXT column on
  `project_findings`, `project_unknowns`, `project_dead_ends`,
  `mistakes_made`, `assumptions`, `decisions`, and `goals`, with three
  tiers (`public` / `shared` / `local`) and `shared` as the safe-default
  on existing rows. Migration 039 lands the column idempotently via
  `add_column_if_missing`. Phase 0 is metadata-only — Phase 1 will
  add git-crypt encryption for the `shared` tier.
- **`--visibility` CLI flag** on `finding-log`, `deadend-log`,
  `mistake-log`, `assumption-log`, `decision-log`, plus per-node
  `visibility` in the `log-artifacts` batch. Validation lives in
  `empirica/data/visibility.py` with a safe-invariant normalizer
  (unknown/None tier → `shared`, never silently `public`).
- **`empirica visibility list`** — totals + per-type breakdown +
  recent items per tier across all artifact tables.
- **`empirica visibility show <prefix>`** — single-artifact tier
  lookup by UUID prefix across all 7 tables.

### Added — POSTFLIGHT coverage block (Phase 2 T3, paper section 4.1)

- **`coverage` is now a first-class POSTFLIGHT field** — every empirica
  transaction can opt in to reporting agent self-coverage (file /
  artifact / citation / subagent / tool dimensions per
  `docs/research/COVERAGE_VECTORS_PAPER_OUTLINE.md` section 4.1).
  Validated by `PostflightInput.coverage` in `cli/validation.py` —
  documented dimensions plus free-form keys for forward compatibility.
- **Persisted** in the POSTFLIGHT reflex's `reflex_data` JSON alongside
  `retrospective` — zero schema migration, rides in the existing
  checkpoint metadata column.
- **Echoed back** in the postflight response as `result["coverage"]`
  so the AI sees its own claimed coverage immediately and the next
  PREFLIGHT can surface it via `previous_transaction_feedback`.
- **Informative, not gating.** A 95% confidence claim with 7% file
  coverage is honest when surfaced — no empirica command fails on low
  coverage; no command fails if coverage is absent (full backward
  compatibility). The metric is a self-correction signal, not a
  threshold.
- **Generalizes beyond the scanner.** The services-auditor skill was
  the first concrete user (T1), but the coverage block now travels
  with every postflight — paper validation work and any other
  domain-specific use case can carry it without further plumbing.
- **8 new tests** in `tests/test_postflight_coverage.py` covering
  validation shape, parser tuple, response echo, falsy-omission, and
  free-form key forward-compat. 75 workflow/validation/postflight
  tests still green.

### Added — AI service scanner Phase 2 T2 (cockpit panel)

- **`empirica/core/cockpit/services_view.py`** — mirrors
  `compliance_view.py`. `last_scan_path()` + `read_services_summary()`
  read `~/.empirica/last_scan_<project_id>.json` (the file
  `empirica scan --save` and `--explain` already write) and produce a
  render-friendly dict per project.
- **`aggregate_instance_state` services block** — every instance row
  in cockpit aggregation now carries a `services` key parallel to
  `compliance`. Multiple instances of the same project share the same
  scanner state, so the per-instance embedding is cheap and keeps the
  cockpit self-contained.
- **TUI `#services` panel under `#compliance`** — collapsed view
  (one-line: glyph + processes + listening + integrity % + age),
  expanded view (per-category breakdown of MCP servers, plugin
  manifests, cron entries, env-var name count, host).
- **Key `i` (scanner Inventory)** toggles panel expansion. `s` stays
  bound to Stop and `c` to Compliance; `i` was the next sensible
  mnemonic for the new panel.
- **Glyphs:** 🔍 ✓ clean+fresh, 🔍 ⚠ stale (>24h), 🔍 ✗ collector errors.
- **10 new tests** in `tests/test_services_view.py` covering path
  resolution, missing files, full shape, stale-window logic, missing
  keys, corrupt JSON. Full cockpit suite (191 tests) still green.

### Added — AI service scanner Phase 2 T1 (auditor hand-off)

- **`services-auditor` skill** at
  `empirica/plugins/claude-code-integration/skills/services-auditor/SKILL.md`
  walks the AI through PREFLIGHT (`work_type=audit`), reading the
  saved scanner snapshot + the bundled security corpus, two-tier
  judgment (cheap AI-touching pre-filter then full taxonomy with
  corpus citation), and the confidence×citation ladder
  (≥0.95 + cited → finding, 0.6–0.95 + cited → assumption, <0.6 OR
  uncited → unknown). Citation discipline is load-bearing: every
  finding/assumption MUST cite a corpus section ID, and uncited
  artifacts downgrade to `unknown` regardless of model confidence.
- **`empirica scan --explain`** auto-saves the snapshot and emits a
  hand-off pointing the AI at the auditor skill (works in both
  Markdown and JSON output formats so loops and other automation can
  dispatch the auditor programmatically).
- **Coverage tracking surfaced in the auditor's POSTFLIGHT summary** —
  process coverage (judged / AI-touching), citation coverage (sections
  cited / available), listener coverage (judged / total). This is the
  agent self-coverage metric the paper defines, surfaced at audit time;
  Phase 2 T3 will land a generalized POSTFLIGHT `coverage` block per
  paper section 4.1.

### Added — AI service scanner Phase 1 (PROPOSAL_AI_SERVICE_SCANNER.md / SERVICES_SCANNER.md)

- **`empirica scan` CLI verb** — one-shot deterministic inventory of
  AI-touching services running on the dev machine. Markdown by default,
  JSON on `--output json`, optional `--save` persists to
  `~/.empirica/scans/<scan_id>.json` with a `last_scan_<project_id>.json`
  cockpit hook and an append-only `scan_history_<project_id>.jsonl`
  audit trail. Read-only by design — no `kill`/`stop` verbs.
- **Scanner module** at `empirica/core/scanner/` — six collectors
  (processes via `psutil.process_iter`, network via `psutil.net_connections`,
  scheduled tasks via `crontab`/`~/.config/systemd/user`/`~/Library/LaunchAgents`,
  env-var **names only** via substring match against AI/secret patterns,
  plugin manifests via `~/.claude/plugins/**/plugin.json`, MCP servers
  via `~/.claude/mcp.json`) plus a snapshot orchestrator that captures
  collector errors instead of propagating them and tags the scanner's
  own process with `is_scanner_self: true`.
- **Read-surface YAML** under `cockpit.scanner.read_surface` in
  `.empirica/project.yaml` — declares per-collector field allow-lists.
  Universe-intersected so a typo can never widen the surface; sensible
  defaults applied when the block is absent.
- **Coverage block in every snapshot** — per-collector
  `attempted/succeeded/ratio` for scanner integrity coverage, plus
  `relevant_globs_for_coverage` file-match counts as the substrate for
  the Phase 2 agent self-coverage metric (the trust-grounding "what
  fraction of the relevant material did the AI actually inspect?"
  signal).
- **Bundled security corpus** — five stub markdown files at
  `empirica/data/security-corpus/` (OWASP LLM Top 10, OWASP Agentic
  Top 10, NIST AI RMF, MITRE ATLAS, Google SAIF) carrying canonical
  URLs and stable section IDs. Phase 1 ships the structure; Phase 2
  populates content via the auditor agent and Phase 3 refresh loop.
- **psutil promoted to a required dep** (was previously optional with
  `try: import psutil` fallbacks in two callers — the scanner makes
  it load-bearing).

### Added — Event-listener subsystem (PROPOSAL_EVENT_LISTENER.md, items 1–4 shipped)

- **`empirica listener` CLI + registry** — sister concept to
  `empirica loop` but for event-driven background work (held HTTP
  connection via ntfy/SSE → Monitor wake), not cron-periodic. Eight
  verbs: `register / unregister / pause / resume / record-wake /
  fire / install-request / list / status`. State files mirror the
  loop pattern: `~/.empirica/listeners_<instance>.json` (registry),
  `listener_paused_<instance>_<name>` (pause sidecar),
  `listener_active_<instance>_<name>.json` (runtime metadata
  managed by the listener body — Monitor task id, curl PID,
  armed_at). Topic URL scheme validation (V1: `ntfy:*`; future:
  `sse / websocket / gmail / whatsapp`).
- **`inbox-listener` skill** — prompt template the listener body
  replays on each wake. Walks the owning Claude through arming
  curl + Monitor with `persistent: true`, writing the runtime
  metadata, the pause-check backstop, and `record-wake` after
  each event. At
  `empirica/plugins/claude-code-integration/skills/inbox-listener/SKILL.md`.
- **Listener install/uninstall request bridge** — symmetric to the
  loop variant. `empirica listener install-request --instance ID`
  registers + queues a pending install request; new
  `listener-install-pickup.py` UserPromptSubmit hook surfaces it
  as a system-reminder on the owning instance's next prompt asking
  Claude to invoke `/inbox-listener` and arm. `empirica listener
  pause` reads `listener_active_*.json`, writes a pending uninstall
  with `monitor_task_id` + `curl_pid`; `listener-uninstall-pickup.py`
  surfaces it asking Claude to TaskStop the Monitor + drop the held
  curl. Body-pause-check at next wake is the backstop if Claude
  doesn't run TaskStop in time.

### Added — Pause-actually-cancels-cron (mechanical pause)

- **`loop_uninstall_request` module + `loop-uninstall-pickup.py`
  hook** — symmetric inverse of the install-request flow. When
  `empirica loop pause` runs against a loop with `scheduler_kind=
  cron-create` and a recorded `next_scheduled_job_id`, the pause
  handler now writes
  `~/.empirica/loop_uninstall_pending_<instance>_<name>.json`
  containing the job_id. The new UserPromptSubmit hook surfaces it
  as a system-reminder asking the owning Claude to call
  `CronDelete(<job_id>)`. The loop is then genuinely off — no
  more silent fires firing every interval until the body's pause
  check catches them. Closes the token-bleed pause bug David hit
  in production for outreach-inbox-poll.

### Added — TUI L/E binary toggle (cockpit Phase 1+2)

- **L button mechanical kill** — `cockpit_app.py:action_toggle_loops`
  now calls `handle_loop_pause_command` / `handle_loop_resume_command`
  instead of `set_loop_paused()` directly, so the TUI goes through
  the same pause-cancels-cron flow as the CLI. Live test that flagged
  the bug: clicking L on outreach instance set the sidecar but no
  `loop_uninstall_pending_*.json` was written.
- **E binding for listeners** — symmetric to L. Calls
  `handle_listener_pause_command` / `handle_listener_resume_command`
  for mechanical Monitor-kill. New `E` column added to the instance
  table (now 7 columns: `s name ph S L E N`). Action bar gets a
  matching `E listen` button.
- **Listeners surface in `aggregate_all`** — `instance_state.py` reads
  `listeners_<id>.json`, emits a `listeners` dict per instance plus
  `listeners_registered` / `listeners_paused` in the summary block.
  Powers the new TUI column and `empirica status --json`.
- **L/E click installs from `project.yaml` when registry empty** —
  new `cockpit:` block in `.empirica/project.yaml` defines
  `cockpit.loops` and `cockpit.listeners` lists. First click on an
  empty registry reads the canonical config and queues install via
  the install-request handlers — registration is one-time. New
  reader at `empirica/core/cockpit/project_cockpit_config.py`.

### Fixed

- **memory_manager.py CWD-fallback hygiene** — closes the third leg of
  the #95 root-cause cluster (alongside the resolver-raise and
  grounded-verify CWD fixes already shipped in 1.8.16). `get_memory_dir`
  no longer probes `Path.cwd()` as a candidate; explicit `project_path`
  + git root remain. `resolve_project_id` and `fetch_ranked_artifacts`
  now use the canonical `get_session_db_path()` resolver instead of
  guessing the sessions.db location from CWD, which could route memory
  writes to a sibling project's DB under tmux/cwd-mismatch conditions.
  25/25 memory_manager tests still pass.
- **Cockpit `c` toggle now reveals the passing checks instead of the
  failing ones** — David's intent was always: failures are part of the
  panel header (operator can never hide them via a key) and `c` flips
  a list of *passing* check names so the operator can audit what
  actually ran clean. Prior shape made `c` flip per-failure rows that
  duplicated the header. Compliance summary now exposes
  `passed_check_names` alongside `failed_checks`; `_format_compliance`
  uses it for the toggle-controlled detail block.
- **Recent-activity liveness fallback no longer overrides a definitive
  tmux negative** — `is_alive` previously fell through to "if file
  mtime is < 1h, treat as alive" even when tmux had already reported
  the pane as bash-foreground or gone. A housekeeping sweep touching a
  stale `active_transaction_*.json` was enough to keep a dead instance
  glowing in the cockpit (the tmux_3 ghost). The fallback is now gated
  on `pane_state not in ('bash', 'absent')`, so fresh non-tmux sessions
  and tmux-unqueryable cases still benefit, while definitive tmux
  negatives stay definitive.
- **Cockpit state symbol now reflects liveness, not just transaction
  phase** — alive Claude instances between transactions used to render
  as ⊘ closed (visually reads as 'dead') because `_derive_state_symbol`
  keyed only on transaction phase. They now render as 🟡 idle (alive,
  ready). The phase column still carries the open/closed bit. ⊘ is
  preserved for `--include-dead` diagnostic mode (cleanly closed dead
  instances) to keep it distinct from ⊗ no-claude (abandoned).
- **Cockpit discovers tmux panes that predate empirica install** —
  `discover_instances` now unions any tmux pane currently running
  claude as foreground into the discovery set. Sessions started before
  empirica was installed never wrote `instance_projects/{id}.json`, so
  they were invisible to the cockpit; now they surface as synthetic
  `tmux_{N}` rows with no project_path. Issue surfaced from Philipp's
  GitHub feedback alongside the #98 PID-liveness fix.
- **Chocolatey REST API push (#97)** — `release.py:
  build_and_push_chocolatey` swapped `choco push` subprocess for a
  direct PUT to `push.chocolatey.org/api/v2/package/` via `requests`
  with `X-NuGet-ApiKey` header. The CLI returns 400; the REST
  endpoint kars85 used manually for the 1.8.14 push works. `choco
  pack` is unchanged. Dry-run logs the intended PUT.
- **`sync_readme_whats_new` regex robustness** — old pattern
  `(?:- \*\*[^\n]+\n)+` only matched contiguous `- **` bullet
  lines, so the moment a bullet wrapped onto a continuation line
  the match collapsed to a single bullet. Combined with
  `re.sub`-replaces-all, this could mangle older `What's New`
  sections. New: full-section match with lookahead delimiter
  (`\n## | \n### | \n---\n`) and `count=1` so only the latest
  section gets replaced; older history survives.
- **`update_version_strings` covers `**Version:** X.Y.Z`** — the
  bare `^Version:` regex didn't match the bold-markdown form in
  the README footer, leaving line 433 stuck on `1.8.14` after the
  1.8.15/1.8.16 sweeps. Added a sister entry mirroring the
  MCP_SERVER_REFERENCE pattern.
- **README cleanup** — removed two duplicate "## What's New in
  1.8.14" sections that accumulated from earlier sync runs failing
  on multi-line bullets. Consolidated to a single 1.8.14 section;
  1.8.15 and 1.8.16 history preserved. Footer bumped 1.8.14 →
  1.8.16.

### Fixed — Pre-release audit closures

- **`_require_instance_id` raises `InstanceIdRequiredError(ValueError)`**
  instead of `SystemExit`. Same hazard pattern that motivated the
  1.8.16 `resolve_project_id` migration: BaseException-walks-through-
  except-Exception. Group dispatchers catch and surface as exit 2.
- **`LoopRegistry.unregister()` and `ListenerRegistry.unregister()`
  clean pending install/uninstall sidecar files** — closes the
  orphan-arming gap where unregister could leave a pending file
  that re-arms the loop/listener on the next prompt despite no
  registry entry.

### Sentinel firewall

- **`empirica listener ` added to Tier 1 control-plane whitelist** —
  parallels `empirica loop ` and `empirica sentinel `. State-changing
  but instance-local; allowed in any phase.

### Hooks (new)

- `loop-install-pickup.py` (1.8.16, listed here for completeness)
- `loop-uninstall-pickup.py` (new this release)
- `listener-install-pickup.py` (new this release)
- `listener-uninstall-pickup.py` (new this release)

All four follow the same pattern: cockpit writes a pending file →
hook surfaces a system-reminder via `additionalContext` on the
owning instance's next prompt → Claude executes the privileged
tool (CronCreate / CronDelete / Monitor / TaskStop) from inside
that CC session.

## [1.8.16] - 2026-04-29

### Fixed (#95 follow-up — root-cause closure)

- **Cortex sync reads project_id from session row** — `_cortex_resolve_project_id`
  no longer reads `Path.cwd()/.empirica/project.yaml`. By the time
  POSTFLIGHT runs, the session row already has a canonical `project_id`
  (T5's pre-validation guarantees it). Eliminates the multi-`.empirica`
  CWD-misroute pattern AND removes the `resolve_project_id` →
  `sys.exit(1)` propagation path. Failure mode is now structurally
  impossible, not just caught.
- **`_cortex_read_calibration_summary` accepts `project_path`** —
  caller passes `resolved_project_path` from the open transaction.
  Falls back to `Path.cwd()` only when unset.
- **`_run_grounded_verification` accepts `project_path`** — drops two
  CWD-fallbacks (workflow_commands.py:2566 EvidenceProfile and 2584
  proj_yaml). Same shape as the cortex fix; both surfaced by the T8
  audit.
- **`_soft_run` catches `SystemExit`** (defense-in-depth). Other
  library helpers may follow the same `sys.exit-on-miss` pattern.
  KeyboardInterrupt still propagates — user signals aren't swallowed.
- **`resolve_project_id` raises `ProjectNotFoundError` instead of
  `sys.exit(1)`** (cli/utils/project_resolver.py). Library functions
  raise; CLIs call sys.exit. Closes the SystemExit-walks-through-
  Exception hazard at the source. ~10 callers' existing
  `except Exception` paths catch the new exception cleanly via
  `handle_cli_error`. Same UX, no kernel-style propagation.

### Documentation

- **KNOWN_ISSUES 11.29 + 11.30** — entries for the subagent CLI bleed
  fix (T4 shipped in 1.8.15) and the SystemExit-from-library
  propagation chain (T5/T7/T8 shipped across 1.8.15 + 1.8.16).
  Completes the instance_isolation audit trail.
- **`docs/architecture/README.md` index refresh** — adds 6 missing
  entries (COCKPIT, DISPATCH_BUS, EPP_ARCHITECTURE, MEMORY_ARCHITECTURE,
  NOETIC_BATCH_SPEC, NOTIFY). Version + Updated bumped. KNOWN_ISSUES
  range claim corrected from 11.1-11.20 to 11.1-11.30.
- **`SUBAGENT_EPISTEMIC_ASSESSMENT.md`** — new "Subagent CLI
  Resolution (v1.8.15+)" subsection documenting the active_work file
  mechanism. Corrected stale "kernel limitation" claim about
  process-level session_id sharing — hooks DO see distinct
  claude_session_ids per subagent.
- **Version label sweep** — bumps 1.6.6/1.8.14 → 1.8.16 across
  docs/README.md, docs/architecture/README.md,
  docs/architecture/MULTI_PROJECT_STORAGE.md,
  docs/human/developers/MCP_SERVER_REFERENCE.md,
  docs/human/developers/system-prompts/CLAUDE.md,
  docs/human/end-users/02_INSTALLATION.md (pip + docker tags),
  README.md (docker tags + What's New).
- **NOETIC_BATCH_SPEC.md** — converted speculative "ship in v1.8.14
  (or 1.9.0)" planning markers to past tense (it shipped in 1.8.14).

### Tests

- 27 new tests across the cortex/resolver/grounded-verify fixes
  (T7: 19 in test_postflight_pipeline_restructure; T8a: 8 in
  test_project_resolver_raise). Total release-gate suite remains
  green.

## [1.8.15] - 2026-04-29

### Added (Voice integration)
- **`empirica voice list / show / apply`** — load prosodic voice profiles
  for outreach drafting. Profiles distill writing-pattern signals
  (tendencies, anti-patterns, register-per-platform) into a portable
  `.yaml` an AI can adopt before drafting an email, post, or comment.
  Resolution: `{cwd}/.empirica/voice/<name>.yaml` overrides
  `~/.empirica/voice/<name>.yaml`. Voice samples themselves stay in
  Cortex/Qdrant; this CLI is the calling surface.
- **PREFLIGHT `voice_guidance` block** — when `work_type=comms` or the
  new `voice` field/`--voice` flag is set, the response includes a
  voice_guidance block mirroring the `noetic_guidance` pattern:
  numbered tendencies + anti-patterns + register/depth/framing scoped
  to the platform. `work_type=comms` alone surfaces a nudge to name a
  profile (no opinionated default — voice profiles are personal).

### Fixed (#95)
- **Subagent CLI bleed (#95 Issue 1)** — `subagent-start.py` now writes
  `~/.empirica/active_work_<subagent_uuid>.json` with `is_subagent: true`.
  Without this, subagent CLI calls had no resolver hit and fell through
  to TTY-based session resolution → tagged reflexes with the parent's
  `session_id` → tripped the gate at sentinel-gate.py:1788-1843 on the
  next Edit. `sentinel-gate._detect_subagent` updated to flag-based
  detection (with absence-detection fallback for in-flight subagents).
  `subagent-stop.py` cleans up the file at SubagentStop.
- **POSTFLIGHT half-success bug (#95 Issue 3)** — pipeline restructured:
  pre-validation (Stage 0, NEW) resolves session row + verifies
  project_id present BEFORE any state mutation. Failure → early return
  with `{ok: false, persisted: false, loop_state: "open"}`. Stages 3-4
  (close transaction + write reflex) unchanged. Stages 5-7 (bus,
  beliefs, storage, compliance, cortex sync) wrapped in `_soft_run` —
  failures accumulate into `result["warnings"]` without erasing the
  reflex. End state: rejected pre-mutation OR succeeded with optional
  warnings, never half-success.

### Fixed (Session boundary heal)
- **`session.project_id` validate-and-heal at session boundaries** —
  extends KNOWN_ISSUES 11.24's session-existence heal to the
  project_id grain. Catches the ghost-project_id pattern: a session
  row exists but its `project_id` field points at a stale or wrong
  project (cross-project `--resume`, ambiguous folder_name match,
  tmux pane reuse). Heal lives in `post-compact._auto_heal_session`
  (CONTINUE_TRANSACTION + NEW_SESSION_PREFLIGHT branches) and
  `session-init._heal_session_project_id_at_init`. Workspace.db
  trajectory_path is the canonical lookup — never folder_name (no
  11.10/11.27 regression). Cwd reliable at session boundaries only.
  New `SessionsRepository.heal_session_project_id()` returning
  `"healed" | "ok" | "missing"`.

### Tests
- 50 new tests across 5 commits (T1: 5, T2: 16, T3: 11, T4: 7, T5: 11).
  All green. Total release-gate suite: 1263 passed, 16 skipped.

## [1.8.14] - 2026-04-28

### Added (Cockpit→Claude loop install path)
- **`empirica loop install-request --instance ID --name X --interval Y
  --description Z`** — new verb. Registers the loop in the target
  instance's `loops_{instance_id}.json` (so it's visible in the cockpit
  immediately) and writes a pending install file at
  `~/.empirica/loop_install_pending_{instance_id}_{name}.json` with
  the `loop-cron` skill template substituted with the loop's
  name + interval + description. Idempotent — re-issuing overwrites the
  pending file with the latest values.
- **`UserPromptSubmit` hook `loop-install-pickup.py`** — reads
  pending install requests for the running instance, surfaces them as
  `hookSpecificOutput.additionalContext` (a system-reminder block) on
  the next prompt, and removes the file so the request fires once. The
  Claude reading the system-reminder runs `/loop` with the embedded
  prompt; CC's `/loop` skill calls `CronCreate` from inside that
  session. Closes the cockpit→Claude loop: the cockpit *prompts*
  Claude to install the cron without needing direct `CronCreate`
  access. Hook is wired into `setup-claude-code` alongside the
  existing UserPromptSubmit hooks. Tests in
  `test_loop_install_request.py` cover write/consume/round-trip,
  malformed-file tolerance, sanitization, and idempotency.

### Added (Loop self-scheduling — body owns the schedule)
- **`empirica loop schedule-next NAME`** — new verb. Computes the
  next-fire timestamp from current backoff state and returns
  `{next_fire_at, interval_seconds, current_streak, reason,
  cron_one_shot}`. The `cron_one_shot` is a 5-field UTC cron expression
  pinned to that exact wall-clock minute (DOW wildcarded). The body
  uses this to install the next one-shot scheduler job after each fire.
  Streak 0 → base interval. Empty streak → base × 2^N capped at
  `--max-interval` (default 4h). `found`/`fail` snap back to base.
- **`empirica loop fire NAME`** — new verb. Manually trigger one fire
  of the loop body. Useful for bootstrap after `loop resume` on Claude
  Code (where the empirica CLI can't call CronCreate directly), for
  testing, and for bypassing backoff without using `poke`. For
  `cron-create` scheduler kind, surfaces the cron expression + a hint
  to re-issue via `/loop` or run the printed `CronCreate(...)` call.
- **`empirica loop heartbeat --next-scheduled-job-id JOB_ID
  --scheduler-kind cron-create|systemd-user|...`** — new flags.
  Records the scheduler's opaque job id so `pause` can cancel the
  future fire, and which scheduler installed it so cancellation logic
  can route to the right backend.
- **`paused` heartbeat result** — fourth value alongside
  `found`/`empty`/`fail`. When the body short-circuits on the pause
  check, it heartbeats with `result=paused` and the streak math
  freezes (no advance, no reset). Pause is a no-state transition.
- **Registry adds `scheduling` block** with `scheduler_kind`,
  `next_scheduled_job_id`, `next_fire_at`. Legacy entries without
  this field load cleanly with a default empty SchedulingState.
- **`empirica loop pause`** now clears `next_scheduled_job_id` from
  the registry and surfaces the cancellation hint
  (e.g. CronCreate is doc-limited because the empirica CLI can't call
  `CronDelete` — the body's start-of-fire pause check is the backstop;
  loop dies cleanly after at most one more silent fire). `empirica
  loop resume` surfaces a re-bootstrap hint pointing at `loop fire`.
- **Loop-cron skill template** rewritten for self-scheduling: register
  with `--interval` as base cadence, body installs each next fire via
  `schedule-next` + scheduler-specific call, heartbeat returns the
  scheduler-issued `--next-scheduled-job-id`. Pause means the
  scheduler is silent — no token bleed.
- **`COCKPIT.md`** gains a "Loop self-scheduling" section pointing at
  the skill + spec.

Self-scheduling corrected two gaps in the prior backoff design (see
`docs/specs/PROPOSAL_LOOP_BACKOFF.md`): the internal threshold
advanced but the cron tick stayed fixed, so the prompt still arrived
every base interval; pause filtered fires but the scheduler kept
firing. Self-scheduling is the only mode (no recurring fallback —
nothing in production to be backwards-compatible with). 14 new tests
covering plan math, paused-freeze, persistence round-trip, backoff
cap.

### Added (Notify dispatcher — pluggable notification primitive)
- **`empirica notify` CLI subcommand group** with four verbs: `emit`,
  `config`, `backends`, `test`. Single dispatch primitive every loop
  body and hook calls; the dispatcher decides where the event goes based
  on `~/.empirica/notify.yaml` (or built-in defaults — empirica works
  out of the box without external services). Three v1 backends: `stdout`
  (default), `log` (rotating JSONL at `~/.empirica/notify.log`), and
  `ntfy` (JSON publish format with basic/bearer auth via env var).
  First-match-wins routing rules over `severity`, `source` (glob),
  `topic` (glob), and `tag` (glob). Fail-loud fallback to stdout +
  stderr warning when the resolved backend isn't configured — never
  silently drops. Three sharp edges enforced in code: ntfy uses JSON
  publish format only (header-stuffing breaks on emoji), `--actions`
  mirrors ntfy's `Label|URL` format exactly, auth is always via env var
  named in config (the secret never lives in YAML). Sentinel-gate
  whitelists `empirica notify ` as TIER1 (instance-local control plane,
  always allowed). See
  [`docs/architecture/NOTIFY.md`](docs/architecture/NOTIFY.md).

### Added (Cockpit notify-dispatcher wiring)
- **`~/.empirica/notify-dispatcher.jsonl`** — always-on metadata-only
  audit log written by the dispatcher itself (not by any backend) so
  the cockpit can render dispatcher activity faithfully regardless of
  which backend events were routed to. Rotation 10MB / 5 files
  (matching the log backend convention). Schema is metadata only:
  `ts, source, severity, topic, resolved_backend, fell_back,
  fallback_reason, ok, response_code, detail, project_id` — no
  title/message/rationale/tags so the file stays small and notification
  content never leaks into a debug file. No opt-out flag: cockpit
  visibility is a discipline guarantee.
- **`summary.notify_dispatcher` block in cockpit status JSON** —
  `default_backend`, `backends` (with ntfy `auth_method`/`server`/
  `default_topic` when set, secret never), `recent` (5 most recent
  audit rows), `last_failure`, `banner_failure` (failure within last
  hour), `fell_back_count_24h`, `emit_count_24h`. Single source of
  truth via `backends_status_snapshot()` so `empirica notify backends`
  and the cockpit view can never disagree about whether a backend is
  configured.
- **TUI dispatcher widget** (`empirica tui`) — banner above when
  `banner_failure` is active, header line with default backend + 24h
  emit/fallback counts, body with backend status (`●/○` glyphs +
  `bearer`/`basic`/`none` for ntfy) and 5 most recent emits as
  `HH:MM:SS source ↗ backend/topic ok` (`↻` when fell back).
- **Per-loop notify annotation** — each loop's most recent dispatcher
  emit is matched by `source: "loop:{name}"` and surfaced as `↗backend/
  topic` next to the loop row in both the ANSI single-instance render
  and the TUI's loops table.

### Changed (Cockpit notifications — project-scoped)
- **`notifications_for_project(project_path)`** replaces the per-
  instance `notifications_list(instance_id)` placeholder. Reads
  `~/.empirica/enp/pending.json` (the file the ENP watcher actually
  writes), filters by `repo` field matching the instance's
  `project_path` after path normalization, returns the 5 most recent
  unacked entries newest-first. The TUI's notifications strip now
  shows project-scoped items per selected instance instead of an
  always-empty placeholder. Top-bar `⊕N` counter reads
  `summary.open_notifications` which now counts unacked entries
  across all projects via `pending.json`.
- **`clear_notifications(instance_id, project_path=...)`** marks the
  pending entries for the project as `acknowledged` (in-place rewrite
  of `pending.json`). The `n` keybinding clears the selected
  instance's project. Calls to ntfy archive / empirica-extension API
  remain downstream integration work.

### Added (`empirica goals-prune`)
- **Bulk goal cleanup verb** with four modes: `--test-pollution`
  (drop short test-only objectives left by E2E runs, NULL or current
  project_id), `--by-status-planned` (close all planned goals),
  `--auto-stale [days]` (close in_progress goals that haven't been
  touched), `--duplicates [threshold]` (token-overlap dedupe via
  Jaccard; Qdrant similarity wiring deferred). Dry-run by default;
  `--apply` mutates and writes a receipt to git notes (`breadcrumbs`
  ref). Sentinel-gate whitelists `empirica goals-prune` as TIER2.

### Fixed (resolve-artifacts goal path)
- **`resolve-artifacts` for `type: goal` was hitting a non-existent table.**
  The handler queried `UPDATE project_goals SET ... WHERE goal_id = ?`,
  but the actual table is `goals` with PK `id`. Goal resolutions raised
  `no such table: project_goals`, surfacing as `resolved: 0` with the
  error in the response. Caught while dogfooding the CLI to close a
  shipped-but-still-open goal during the end-of-session sweep.
  Fix: query `goals` table, set both `is_completed = 1` and
  `status = 'completed'`, write `completed_timestamp`, store
  `completed_reason` inside the `goal_data` JSON column. Same fix
  applied to the `_ARTIFACT_TABLES` lookup used by `delete-artifacts`.

### Added (Sources discipline — explicit guidance for source-linked artifacts)
- **CHECK gate adds a `sources` praxic reminder** alongside the existing
  `commit`, `artifacts`, and `completion` reminders. Text: "When findings/
  decisions come from external material (docs, URLs, papers, conversations,
  attachments) — log the origin via `source-add` and link with `sourced_from`
  in `log-artifacts`. Especially important on Claude Desktop where artifacts
  often originate outside code that git already tracks." Surfaces alongside
  the calibration_nudge so AIs see all four discipline points at every CHECK
  proceed.
- **`epistemic-transaction` skill SKILL.md** gains a "Sources — log when
  an artifact's origin matters" subsection under Step 4b (Noetic Phase).
  Explains when to use `source-add` (external refs the AI consulted, not
  the project's own code that git already tracks), when to skip it (CLI
  mode where `git blame` covers provenance for free), and shows the batch
  graph pattern for linking findings to sources via `sourced_from` edges.
- **Lean system prompt template** gains a `source-add` row in the
  Collaborative Mode signal table. Pairs "External material cited" with
  `source-add` then `sourced_from` link via `log-artifacts`.

## [1.8.13] - 2026-04-27

### Added (Batch artifact verbs — schema discoverability)
- **`--schema` flag** on `empirica log-artifacts`, `resolve-artifacts`,
  and `delete-artifacts`. Prints the JSON input shape (with valid node
  types and relation names) and exits without touching the DB. AIs who
  hit a validation error can now self-correct via `--schema` instead of
  trial-and-error. Mirrors the pattern from `noetic-batch --schema`.
- **Forgiving alias normalization** on `log-artifacts` input. The
  validator now accepts:
  - `id` and `node_id` as aliases for `ref` on nodes (AIs reach for
    `id` because resolve-artifacts and delete-artifacts both use it)
  - `type` and `kind` as aliases for `relation` on edges (`type` is the
    most common miss because the noun is overloaded)
  Aliases are normalized before validation; success responses surface
  `alias_warnings` so AIs learn the canonical names over time.
- **Improved error message** on validation failure now includes a
  `hint` field pointing at `--schema` and naming the two common
  pitfalls. Was: `{"errors": ["Node 0: missing 'ref'"]}`.
  Now: `{"errors": [...], "hint": "Run --schema for full input shape.
  Common pitfalls: nodes need 'ref' (not 'id'), edges need 'relation'
  (not 'type')."}`.
- **14 new tests** in `tests/test_graph_commands_schema.py` cover the
  three normalization paths (id→ref, node_id→ref, type→relation,
  kind→relation), canonical-wins-over-alias, dedup of alias warnings,
  --schema short-circuit on all three handlers, and the error-message
  hint. 120/120 cockpit + graph-schema tests pass total.

### Fixed (Cockpit v1.6.2 — open-goals count was wrong)
- **Open-goals count now matches statusline (was 996, should be 18)**.
  Two compounding bugs:
  - **(a) Wrong column.** v1.5 introduced `WHERE status != 'complete'` —
    the DB never has 'complete' as a status value (canonical values are
    `completed`, `in_progress`, `planned`, all with `-ed`). The filter
    matched no rows so returned everything (996).
  - **(b) Wrong scope source.** v1.6.1 dropped session_id but didn't
    add project_id. The statusline (which David sees in CC) uses
    `is_completed = 0 AND project_id = ?` — and `project_id` is looked
    up from the `sessions` table via `session_id`, not from the active
    transaction file.
  - Fix: cockpit's `open_goals_list` and `_live_statusline_from_db`
    both now mirror `statusline_empirica.get_open_counts` exactly:
    look up project_id from sessions, filter `is_completed = 0 AND
    project_id = ?`. Verified: live count now reads 19 (matches
    statusline's 18 + the goal logged this transaction).
- **Status taxonomy clarified.** DB uses `completed` / `in_progress` /
  `planned` (no `complete` value, no `open` value). The boolean
  `is_completed` is the canonical source of truth — `status` text can
  drift from it. The cockpit now uses `is_completed` everywhere goals
  are filtered for done-ness.
- **Mistake logged** — my v1.5 finding ("status uses 'complete'") was
  a hallucination. Mistake-log entry captures the failure mode (asserted
  enum values without a `SELECT DISTINCT` check first) and prevention
  (statusline_empirica:79 even has a comment naming `is_completed` as
  the source of truth — should have read it first).
- **Goal logged** — `empirica goals prune` CLI for stale-goal cleanup.
  Three modes proposed: `--auto-stale` (close N+ days no activity),
  `--duplicates` (Qdrant similarity prompt-merge), `--by-status planned`
  (bulk close planned goals that never moved). Dry-run by default.

### Changed (Cockpit v1.6.1 — wordwrap + project-scoped goals + ctx wire)
- **Goals + notifications now wordwrap** instead of truncating. Each item
  wraps to ~36 col lines with continuation indented under the bullet so
  the visual hierarchy is preserved. Hard cap per item at 200 chars
  (David's number) with `…` ellipsis when exceeded.
- **Open goals are project-scoped** (was session-scoped). Was filtering
  on `session_id` which only showed goals created in the current
  Empirica session — most goals from earlier sessions were invisible.
  Dropped the filter; the DB is project-scoped so just `WHERE status !=
  'complete'` is the right query. Same fix in the count surfaced in the
  statusline (`goals:N`).
- **Context window % now wires through to the cockpit** —
  `statusline_empirica.py:format_context_window` was writing to a
  shared `~/.empirica/context_usage.json` only. Now also writes to the
  per-instance `context_usage_{id}.json` that the cockpit reader (and
  context-shift-tracker hook) expect. Legacy shared file kept for
  backwards-compat. After the next CC statusline tick the cockpit
  shows `— ctx:M%` for the selected instance.
- **TUI version bumped to v1.6.1** in module docstring.

### Changed (Cockpit v1.6 — portrait layout + actionable strips)
- **Portrait orientation** — TUI now stacks vertically, target ~36 cols ×
  22 rows so it fits comfortably in a phone terminal in portrait mode
  (or a tmux split-strip). Table column headers shortened (`s/name/ph/S/L/N`).
  Phase compressed to 4-char codes (noet/prax/cls/ask⚠).
- **Statusline reformatted** — was `▌ {name} · know:X · u:Y · N artifacts`,
  now `k:X c:Y conf:Z% goals:N` (with optional `— ctx:M%` when CC has
  written `~/.empirica/context_usage_{id}.json`). Project name dropped
  (already in the row). Confidence is the composite from
  statusline_empirica's formula (0.4·know + 0.3·(1-uncertainty) +
  0.2·context + 0.1·completion). Goal count comes from the goals table
  filtered by `status != 'complete'`.
- **Recent-events strip removed; replaced with two actionable strips:**
  - **Open goals** — top-5 unfinished goals from the project's
    `goals` table for the selected instance's session, marked `⏸` for
    blocked vs `·` for in-progress. Phase events (preflight/check/
    postflight) had no actionable value to the user.
  - **Notifications** — top-5 ENP items from
    `~/.empirica/enp/items_{id}.json` (placeholder, ENP integration
    spec still owned by empirica-extension Claude). Empty state reads
    "(none — ENP integration pending)".
- **`StatuslineSummary` extended** with `context`, `completion`,
  `confidence`, `open_goals` fields. `artifact_count` kept as alias for
  backwards-compat on the rendered cache fallback.
- **New enrichment helpers** in `empirica.core.cockpit.enrichment`:
  `calculate_confidence`, `open_goals_list`, `notifications_list`,
  `context_usage`, plus dataclasses `OpenGoal` and `NotificationItem`.
- **3 new TUI tests** verify the v1.6 statusline format, that open-goals
  widget shows real DB rows (not phase events), and that the `#recent`
  widget no longer exists. Existing structural tests updated for the
  new column names + new widget IDs. 106/106 cockpit tests pass.

### Added (Cockpit v1.5 — loop backoff + statusline live wire)
- **Loop exponential backoff** (per `PROPOSAL_LOOP_BACKOFF.md`) —
  empty fires lengthen the gap, found/fail snap back to base. New
  `register` flags `--backoff none|exponential`, `--base-interval`,
  `--max-interval` (default envelope 15m → 4h). New `heartbeat --result
  found|empty|fail` is the backoff signal (falls back to `empty` when
  `--status ok` and `fail` when `--status fail`). New verbs:
  - `empirica loop should-fire <NAME>` — exit 0 = fire, exit 1 = skip.
    Loop body calls this between the pause check and actual work.
  - `empirica loop poke <NAME>` — manual escape hatch, zeros the
    streak and clears the threshold so the next fire runs at base.
- **`BackoffState` dataclass** in `loop_registry.py` with `policy`,
  `base_interval_seconds`, `max_interval_seconds`, `empty_streak`,
  `next_fire_threshold` (ISO-8601 UTC). `current_interval_seconds()`
  computes `base × 2^streak` capped at `max`.
- **`parse_duration` / `format_duration` helpers** — `15m`, `4h`, `30s`,
  `1d`. Bare integers default to minutes.
- **24 backoff tests** — duration parsing, envelope storage, exponential
  curve (30m → 1h → 2h → 4h cap), found/fail reset, threshold timing,
  `should_fire` gate states, `poke` clear, heartbeat result inference,
  legacy entry deserialization (no `backoff` field).
- **loop-cron skill updated** with the new flags and the `should-fire`
  check between pause and work, plus the `--result found/empty` heartbeat
  pattern.

### Fixed (Cockpit v1.5)
- **TUI statusline strip now shows live data** — previously read from
  `~/.empirica/statusline_cache/{id}_*.json` which can be stale or
  empty. Now reads vectors directly from the project's
  `.empirica/sessions/sessions.db` `epistemic_snapshots` table for the
  selected instance's session, with cache as fallback. `session_id`
  threaded through `aggregate_instance_state` payload. Same path
  resolution applied to `recent_actions` (was hitting an empty stale
  `.empirica/sessions.db`).
- **Recent actions now read** — fixed column name mismatch:
  `epistemic_events` schema has `timestamp` + `data_json` (not
  `event_timestamp` + `event_data` which my v1.4 query assumed). Five
  most recent preflight/check/postflight events now show under the
  selected instance's statusline.

### Removed (Cockpit v1.5)
- **TUI `R rename` action** — no purpose for the phone-glance use case.
  CLI verb `empirica instance label <id> <name>` remains.

### Changed (Cockpit v1.4 — compact mobile TUI)
- **TUI redesigned for phone/split-pane** — drops the right detail pane
  + the dedicated log pane. Single-screen layout: header → 6-col
  instance table (stat / name / phase / S / L / N) → 4 action buttons →
  selected-instance statusline → recent-actions strip → footer. Targets
  ~50 cols × 17 rows so it fits in a phone terminal or a tmux split-strip
  at the bottom of a working pane.
- **Toggle semantics** — `p` toggles Sentinel (was separate pause/resume),
  `l` toggles all loops on/off as a unit (pause-all if any unpaused, else
  resume-all). Cuts the action surface in half for one-key mobile UX.
- **`stop` replaces `kill`** — TUI's destructive action is now `S stop`
  (sends `Escape` via `tmux send-keys` to interrupt the current turn —
  the "remote spacebar"). Recoverable: Claude keeps running, only the
  current generation is interrupted. `kill` remains in the CLI for
  advanced use.
- **`phase = 'ask'`** — surfaced when Claude is waiting for input.
  Reads `~/.empirica/asking_{instance_id}` flag; the hook that writes
  it is a follow-up. Until then the column shows blank rather than
  wrong.
- **`notif` column** — placeholder for ENP→cockpit integration. Reads
  `~/.empirica/enp/open_{id}.json` (count + has_attention). `[N notif]`
  button calls `clear_notifications()` which currently just unlinks the
  file; the goal logged this transaction tracks ntfy + empirica-extension
  propagation.
- **Selected-instance statusline strip** — reads from
  `~/.empirica/statusline_cache/{id}_*.json`, shows label + know +
  uncertainty + artifact count.
- **Last 5 actions strip** — reads from project's
  `.empirica/sessions.db` epistemic_events table (preflight / check /
  postflight). Below the statusline, decorative-friendly (best-effort).
- **New module:** `empirica/core/cockpit/enrichment.py` — readers for
  ask-state, notification counts, statusline cache, recent actions.
- **New `stop_instance(instance_id, key='Escape')`** in
  `empirica/core/cockpit/instance_actions.py`.
- **11 TUI tests** (was 8) — covers compact layout, toggle semantics,
  stop dispatch, ask-phase rendering, notification clear. Asserts
  `btn-kill` is absent. 79/79 cockpit tests pass.

### Added (Cockpit v1.3 — liveness filtering + bulk prune)
- **Liveness detection** — `empirica.core.cockpit.liveness.is_alive()`
  uses `tmux list-panes -a -F '#{pane_id} #{pane_current_command}'` to
  distinguish "Claude is running here" from "the pane exists but it's
  just bash". Plus PID/PPID alive check (`os.kill(pid, 0)`) for non-tmux
  instances and a 1-hour recent-activity fallback for fresh sessions
  before session-init has captured a PID. The current instance is always
  considered alive (it's running this code).
- **Live-only by default** — `empirica status`, `empirica status --all`,
  and `empirica tui` now filter dead instances out by default. Adds
  `--include-dead` flag (CLI) and `D` keybinding (TUI) to toggle the
  diagnostic view that shows everything regardless of liveness.
- **`empirica instance prune`** — bulk forget every instance that fails
  the liveness check. Skips the current instance. `--dry-run` shows what
  would be removed without removing it. Used to clean up the 38 stale
  test/abandoned instances accumulated on this machine.
- **11 new unit tests** — `tests/test_cockpit_liveness.py` covers the
  four signal paths (tmux pane running claude, pane running other,
  pane gone, non-tmux PID resolution).
- **Aggregate API change** — `aggregate_all(include_dead=False)` and
  `aggregate_instance_state(live_panes=None, current_instance_id=None)`.
  Each instance dict now carries `alive: bool` and `liveness_reason: str`
  fields.

### Added (Cockpit v1.2 — interactive TUI)
- **`empirica tui`** — interactive Textual cockpit. Real clickable buttons
  for every action verb: pause/resume Sentinel, pause/resume loops, kill,
  forget, rename, refresh. Mouse + keyboard equivalents (p/P/l/k/f/R/r).
  Modal confirmations for destructive actions (kill, forget) with explicit
  warning when the target is the current instance. Loops opened in a
  picker-modal (DataTable of loops + pause/resume buttons). Auto-refresh
  every 2s, manual refresh on `r`. New module `empirica/cli/tui/`. New
  dep: `textual>=0.50`. 8 new tests (`test_cockpit_tui.py`) covering
  mount, instance load, click-action round-trips, keyboard shortcuts,
  modal cancel-doesn't-act. Skips the bespoke-TUI graduation criterion
  (3 documented gaps) on user say-so — clickable controls IS the gap.

### Added (Cockpit v1.1 — control plane completion)
- **`empirica instance <kill|forget|label>`** — destructive control-plane
  verbs. `kill` does `tmux kill-pane` for tmux instances, falls back to
  SIGTERM (or SIGKILL with `--force`) using the PID captured by
  session-init for non-tmux. `forget` removes every per-instance state file
  under `~/.empirica/`, idempotent — for cleaning up dead/abandoned
  instances. `label` sets/shows/clears the human-readable label override.
  Both `kill` and `forget` refuse to target the current instance unless
  `--yes` is passed.
- **Auto-naming from project basename** — instance labels now default to
  `Path(project_path).name` (matches what the statusline shows) instead of
  the raw `instance_id`. Manual `instance label` override still wins.
- **Footer hints in `--pretty` status output** — both `--all` and
  single-instance views now show a "Controls:" section listing the action
  verbs (`empirica sentinel pause --instance <ID>`, `empirica instance
  kill <ID>`, etc.). Turns the read-only overview into a discoverable
  control plane without a TUI.
- **PID/PPID capture in `instance_projects/{id}.json`** — session-init now
  records both so non-tmux instance kill can find a process to signal.
  PPID (the long-lived Claude Code parent) is preferred over PID (the
  short-lived hook).
- **17 new unit tests** — `tests/test_cockpit_instance_actions.py` covers
  kill resolution (tmux pane vs PPID signal vs unreachable), forget
  cleanup including loop-pause sidecar globbing, and label CRUD.

### Added
- **Empirica Cockpit** — three new CLI surfaces for multi-instance state
  visibility and per-instance controls (per `PROPOSAL_SENTINEL_LOOP_TUI.md`):
  - `empirica sentinel <pause|resume|status>` — wraps the existing
    `~/.empirica/sentinel_paused_{instance_id}` pause-file mechanism the
    Sentinel hook already reads. Per-instance + global scope, optional
    `--reason` text.
  - `empirica loop <register|unregister|pause|resume|set-interval|heartbeat|list|status>`
    — per-instance loop registry stored at `~/.empirica/loops_{instance_id}.json`,
    with atomic writes, idempotent `register`, auto-register-on-heartbeat,
    and pause-via-sidecar-file (`~/.empirica/loop_paused_{id}_{name}`).
  - `empirica status [--all] [--instance ID] [--pretty|--json]` —
    state-file-only instance discovery, transaction phase derived from
    `hook_counters.praxic_tool_calls`, ANSI-aware pretty renderer with
    wide-glyph aware column alignment, JSON output is the source of
    truth all renderers consume. The "TUI" is `watch -n 2 empirica status
    --all --pretty` until that proves insufficient.
- **`loop-cron` skill** — prompt template for wiring CC's built-in `/loop`
  into the registry: register at start (idempotent), check pause flag each
  fire, heartbeat at end. Without this wiring, a `/loop` cron is invisible
  to the cockpit and uncontrollable from any other terminal.
- **`docs/architecture/COCKPIT.md`** — full state-file layout, discovery
  rules, phase-derivation table, JSON schema, and explicit out-of-scope
  list (no ntfy, no learning loop, no goal-progress on status row in v1).
- **40 new unit tests** — `tests/test_cockpit_sentinel_pause.py` (9),
  `tests/test_cockpit_loop_registry.py` (16), `tests/test_cockpit_instance_state.py` (15).

### Fixed
- **Sentinel was gating `empirica noetic-batch`** — the batched noetic
  primitive was forcing CHECK before allowing the CLI form, which defeats
  the entire purpose. Added to `EMPIRICA_TIER1_PREFIXES` along with the
  three new cockpit subcommand groups (`sentinel `, `loop `, `status`).

### Changed
- **`status` is no longer an alias for `system-status`** — the new
  top-level cockpit overview takes that name. `system-status` keeps its
  distinct kernel-style diagnostic role.

## [1.8.12] - 2026-04-25

### Added
- **`empirica security-audit` command** — supply-chain security audit
  cross-referencing pip-audit findings against CISA's Known Exploited
  Vulnerabilities catalog. Phase 1 of a phased rollout (OAuth-supply-chain
  validation per the Vercel/Context.ai breach 2026-04-23). Cached KEV feed
  at `~/.empirica/feeds/cisa_kev.json` (24h TTL, urllib stdlib only,
  stale-cache fallback). Findings classified as `now` (in KEV — actively
  exploited), `month` (CVE without observed exploitation), `monitor`,
  `safe`. Maps to EU AI Act Art. 15(4), ISO 42001 8.4, GDPR Art. 32. New
  modules: `empirica/core/security/{kev_feed,audit,scope}.py`,
  `empirica/cli/command_handlers/security_audit_commands.py`. 38 new tests.
- **Empirica-vs-user scope split in security-audit** — `pip-audit` scans
  the active venv, mixing empirica's deps with user-installed tools. The
  audit now classifies each finding by scope, walking the installed
  metadata graph rooted at `empirica` to determine the managed surface.
  Pass/fail gates only on empirica-scoped KEV matches; user findings are
  reported but informational. Output is a single command with two clearly
  labelled sections.
- **`docs/reference/STATUSLINE_REFERENCE.md`** — first user-facing
  statusline documentation, triggered by a community discussion thread.
  Covers all 4 modes (basic / default / learning / full), every glyph in
  default mode (⚡ ↕ 🎯 ❓ PRE/CHK/POST ⚙/🔍 K:/C: Δ %ctx) with
  thresholds and formulas, color semantics including the Brier-inflation
  threshold color, edge states ([no project] / [project:inactive] /
  OFF-RECORD), extension mechanism, env vars, and a FAQ.

### Fixed
- **TTY staleness false-positive** — `validate_tty_session()` warned
  "TTY session is X hours old — may be stale" whenever the session was
  older than 4 hours, but the timestamp in the TTY session file is the
  WRITE time (from session-init), never refreshed during a session's
  lifetime. Any actively-running session past 4h wall-clock got flagged
  stale despite continuous use. Removed the timestamp check; TTY device
  presence at `/dev/pts/X` is the authoritative signal (and was already
  noted as such in the function's own docstring).
- **lxml CVE-2026-41066** (XXE in default parser config) — pinned
  `lxml>=6.1.0` in `pyproject.toml`. Transitive dep via
  newspaper4k/trafilatura/python-docx; the pin forces the resolver to
  the safe version.
- **python-dotenv CVE-2026-28684** (`set_key`/`unset_key` symlink follow)
  — pinned `python-dotenv>=1.2.2`. Transitive dep via `pydantic-settings`.

### Known
- **pip CVE-2026-3219** — pip 26.0.1 handles concatenated tar+ZIP files
  as ZIP regardless of filename. **No upstream fix yet.** Empirica doesn't
  pin pip itself; will resolve when upstream patches and users run
  `pip install --upgrade pip`. Tracked in security-audit reports as
  `month` priority (CVE without observed exploitation).

### Compliance
- `empirica security-audit` on this repo: 3 → 1 findings after this
  release (lxml + python-dotenv cleared; only the unfixable pip CVE
  remains). Full test suite: 952 passed, 0 failed.

## [1.8.11] - 2026-04-24

### Fixed
- **Session-create race on concurrent Claude Code sessions** (#90, #91 by
  @kars85) — `session-init.py` called `create_session_and_bootstrap()` before
  `_write_instance_projects()`, so the subprocess's `session-create` read stale
  `instance_projects/{instance_id}.json` from a previous session. On Windows
  without tmux, all terminals share `instance_id=win-default`, making the race
  reliably reproducible with two concurrent VS Code windows in different
  projects. `active_session_{instance_id}` ended up stamped with the wrong
  `project_path`, failing epistemic gates with "project not found". Fix extends
  the existing `EMPIRICA_CWD_RELIABLE` env-var contract (already consumed by
  `path_resolver.py` for cross-project bleed detection) to
  `session_resolver.get_active_project_path()` — CWD wins at priority -1 when
  the flag is set and `.empirica/project.yaml` exists in CWD.
- **Pyright type-safety** — 4 errors cleared:
  - `mapper.py:_extract_int` return type (`int | float` → `int` via cast).
  - `sentinel-gate.py:_classify_tool_phase` return type (wrap in `bool()`).
  - `sentinel-gate.py:2524` null-iterable guard — explicit `None` handling for
    `_validate_check_record`'s silent-pass path.
  - `sentinel-gate.py:845` `path_resolver` availability import — pyright-ignore.
- **Stale `__all__` exports** cleared across `empirica/__init__.py`,
  `empirica/config/__init__.py`, `empirica/core/canonical/__init__.py`, and
  `empirica/core/git_ops/__init__.py`. Removed dead symbols (`ReflexLogger`,
  `log_assessment`, `log_assessment_sync`, `SignedGitOperations`); added
  `TYPE_CHECKING` imports for lazy-loaded names so pyright can resolve them;
  converted computed `__all__` in config to a literal list.

### Changed
- **`sentinel-gate.py:main()` refactor** — CC 16 → ≤15 by extracting the full
  authorization pipeline (session resolution through CHECK evaluation) into
  `_run_authorization_pipeline`. `main()` is now a thin 4-step dispatcher
  (parse → firewall → exemptions → pipeline). `db.close()` moved to a
  `finally` block in the helper so all early-exit paths clean up uniformly.
- **Vulture unused-parameter cleanup** — removed 7 dead parameters across
  `workflow_commands`, `sentinel_hooks`, `findings_deprecation`,
  `signed_operations`, `hot_cache`, `validation_utils`; renamed context-manager
  `__exit__` args to `_exc_*` per Python convention.
- **TODO markers removed from code** — 7 incomplete-work markers logged as
  empirica unknowns with file:line pointers and impact ratings (goal_commands
  import flow, findings_deprecation semantic similarity, session_sync diff
  detection, handoff db-mirror, identity_commands signature storage ×2,
  workflow_suggestions qdrant query). Source of truth is the artifact graph,
  not grep-able comments.

### Tests
- Tightened `TestGetActiveProjectPath` fallthrough tests to isolate `HOME` and
  pin an unused `EMPIRICA_INSTANCE_ID`, so `get_instance_id()` can't read the
  developer's real `~/.empirica/instance_projects/` during test runs. Weak
  `result != str(tmp_path) or result is None` assertions replaced with strict
  `result is None`.

### Compliance
- `empirica compliance-report`: 75% (9/12) → 100% (11/11). All deterministic
  quality gates pass: ruff (0 violations), complexity (0 C901), pyright
  (0 errors), security (0 OWASP critical), tech_docs (79.1% coverage),
  release_chain, discipline, ai_transparency, decision_transparency,
  repo_hygiene, epistemic_audit, calibration.

## [1.8.10] - 2026-04-23

### Added
- **Artifact Graph API** — batch artifact operations with connected graphs:
  - `empirica log-artifacts`: batch create artifacts (7 types) with relationship
    edges (9 types). Creates in dependency order, resolves refs to UUIDs.
  - `empirica resolve-artifacts`: batch resolve unknowns, assumptions, goals.
  - `empirica delete-artifacts`: batch delete stale artifacts with audit trail
    and `--dry-run` preview. Anti-pollution for epistemic chains.
- **`empirica release` command** — sentinel-bypassing wrapper for release.py.
- **Sentinel work_type nudge** — prompts when PREFLIGHT has no work_type set.

### Fixed
- **Calibration data leak** — `_internal_*` keys (per-vector gaps, divergences)
  were visible in POSTFLIGHT CLI output. AIs were reading them and optimizing
  against per-vector scores, defeating the calibration reframe. Now stripped
  from AI-facing output; writes to DB/breadcrumbs only.
- **Sentinel INVESTIGATE over-gating** — noetic tools (grep, ls, Read) were
  getting `ask` prompts during INVESTIGATE mode. Now silently allowed.
- **Sentinel MCP tool classification** — `mcp__empirica__*` and Cortex MCP tools
  had no classification entries, falling through to praxic default. Added
  `EMPIRICA_MCP_PREFIX` auto-allow and expanded `NOETIC_MCP_CORTEX` (4→18 tools).

### Changed
- System prompt and epistemic transaction skill updated with batch artifact
  commands in quick reference and collaborative mode tables.

## [1.8.9] - 2026-04-21

### Added
- **ENP watcher module** — git folder change detection shipped as core plugin.
  `enp-watcher.py` (cron-based poller), `enp-notify.py` (SessionStart hook),
  `enp-postflight-notify.py` (PostToolUse hook). Config template included.
- **`empirica enp-setup` command** — initializes `~/.empirica/enp/`, copies config
  template, initializes state from repo HEADs, prints cron + hook setup instructions.
- **Sentinel soft-gating** — `permissionDecision:ask` for borderline cases. When
  findings are logged but no CHECK submitted, prompts user instead of hard-blocking.
  Structural denies (closed loop, no bootstrap) unchanged.
- **Sentinel remote-ops auto-detect** — nudges when SSH/rsync/scp detected and
  `work_type` not set to `remote-ops`. Fires once per transaction via respond() nudge.
- **25 tests for memory_manager.py** — covers hot cache, promotion, demotion, eviction,
  stale markers, blank runs, file locking, substring safety, edge cases.
- **Memory layer override** in system prompt — clarifies project/reference memories
  flow through artifact logging pipeline, not manual writes.
- **ECO role** (Epistemic Compliance Officer) defined in ENP and Cortex gating specs.
- **EPISTEMIC_GATING_SPEC.md** in empirica-cortex — boundary spec between core and Cortex
  for memory lifecycle (promotion, decay, sharing, UQ gating).

### Fixed
- **Memory hot-cache promotion** was dead code — `confirmation_count >= 3` threshold
  structurally impossible (confirm_eidetic_fact needs exact hash match, findings never
  repeat verbatim). Now uses confidence-only filter with 3-per-POSTFLIGHT cap.
- **MEMORY.md bloated to 443 lines** (CC cap 200) — stale `<!-- empirica-auto-start -->`
  marker left 300 blank lines. Added `_strip_stale_markers()` and `_collapse_blank_runs()`.
- **Memory pipeline audit** (4 bugs): None project_id guard, fcntl file locking on
  MEMORY.md writes, session-end hook now calls full lifecycle, substring matching fixed.
- **Sentinel check-submit deadlock** — `_validate_check_record` blocked check-submit
  (the command that CREATES the CHECK record) because no CHECK existed.
- **Sentinel ACL gap** — `unknown-list`, `assumption-list`, and other read-only artifact
  commands were not in EMPIRICA_TIER1_PREFIXES, incorrectly gated as praxic.
- **C901 on `run_grounded_verification`** (CC 16→10) — extracted `_build_verification_summary()`
  and `_run_calibration_insights()`.
- **S110 try-except-pass** in grounded_calibration.py — replaced with logged error.
- **Qdrant test mock** — `test_upsert_docs_creates_collection_before_upsert` mocked
  wrong function (sequential path instead of batch path).
- **Qdrant failure visibility** — ImportError logged at info, connection failure at warning
  (was both debug-level, invisible without verbose).

### Changed
- **Sentinel** now uses three-level response: allow (safe), ask (borderline), deny (blocked).
- **Session-end hook** calls full memory lifecycle (promote, demote, enforce cap) via
  memory_manager imports, not its own partial implementation.
- **Memory promotion** logs at info/warning for Qdrant failures instead of silent debug.

### Removed
- 4 stale GitHub branches deleted (claude/empirica-mcp-integration, fix/setup-claude-dir-scope,
  fix/sqlite-update-order-by-syntax, fix/auto-embed-deadends-mistakes).

## [1.8.8] - 2026-04-18

### Added
- **Release chain verification** (Art. 10): Checks current version is published to all
  declared channels (git tag, GitHub release, PyPI, PyPI MCP, Docker, Homebrew).
  Configurable via `project.yaml publish_channels`. Found real homebrew gap on first run.
- **Discipline trajectory** check in compliance report (Art. 17).
- **AI transparency** check — git Co-Authored-By attribution (Art. 50).
- **Decision transparency** check — rationale coverage (Art. 13).
- **Tech documentation** check — docs-assess coverage (Art. 11).
- **Entity-extractor persistence** — state saved to `~/.empirica/entity_extractor_state.json`.

### Fixed
- **Homebrew formula stuck at 1.6.21** for 20+ releases. Root cause: release script
  URL regex expected GitHub release format but formula used PyPI URL. SHA updated
  but version in URL and assert_match never changed.
- **Release script** now handles both PyPI and GitHub URL formats in homebrew formula,
  updates assert_match version string.
- **Compliance report** DB queries: correct table/column names for epistemic audit
  and calibration checks.

## [1.8.7] - 2026-04-17

### Added
- **`empirica compliance-report`**: Project-wide quality snapshot mapped to 3 regulatory
  frameworks. 10 always-on checks covering 10 EU AI Act articles + 4 GDPR articles +
  10 ISO 42001 clauses. Optional: `--tests`, `--dep-audit`, `--security`.
- **Discipline trajectory** (Art. 17): Ungameable behavioral process score from
  observable evidence — transaction count, artifact breadth (6 types), goal completion,
  commit discipline. Every component measured by services the AI doesn't control.
- **AI transparency** (Art. 50): Git Co-Authored-By attribution check.
- **Decision transparency** (Art. 13 + GDPR Art. 22): Rationale coverage on decisions.
- **Technical documentation** (Art. 11): docs-assess coverage integrated (79.3%).
- **OWASP security scan** (Art. 15.4): Semgrep `p/owasp-top-ten` via `--security` flag.
- **Repository hygiene** (Art. 10): LICENSE, CHANGELOG, .gitignore, release scripts,
  no tracked secrets — 6 sub-checks.
- **Evidence summary in calibration**: POSTFLIGHT surfaces structured evidence (raw
  counts, pass/fail, ratios) + natural-language signals. AI is the calibrator; services inform.
- **Calibration reflection**: Narrative discipline_notes + assessment_notes replace
  per-vector synthetic observation scores. Divergence is information, not a grade.
- **Entity-extractor persistence**: State saved to `~/.empirica/entity_extractor_state.json`,
  survives compaction.

### Fixed
- **Ruff: 0 violations** (was 25,212 in 1.8.0, 65 in 1.8.5). Full compliance achieved.
- **C901: 0 violations** (was 65). All 65 remaining functions refactored to CC ≤ 15.
  ~200 helpers extracted across 50+ files via 5 parallel agents with inherited context.
- **Pyright: 0 errors** (was 216). Real bugs fixed (attribute access, return types,
  undefined vars, Python 3.10 compat). False positives suppressed inline.
- **test_pool_exhaustion**: CPython GC recycled id() values for unreferenced objects.
  Fixed by holding connection references.
- **Compliance report DB queries**: Corrected table/column names (reflexes.phase='POSTFLIGHT',
  project_findings, grounded_verifications, overall_calibration_score).
- **Flask host binding**: Defaults to 127.0.0.1 (was 0.0.0.0). Configurable via FLASK_HOST.

### Changed
- **Calibration reframe**: mapper.py outputs evidence summaries instead of per-vector
  observation scores. Internal Bayesian storage unchanged. Per-vector data prefixed
  with `_internal_` to signal it's not an optimization target.
- **Hard deprecation policy**: Deprecated code deleted immediately, documented in
  CHANGELOG. No warning labels. Exception: DB migrations.
- **Deleted**: `set-session-env.sh`, `set-session-env.ps1` (EMPIRICA_SESSION_ID deprecated),
  `elicitation.py`, `elicitation-result.py` (never wired), dead functions across codebase.
- **PreToolUse consolidation**: 2 sentinel-gate entries → 1 (`Edit|Write|Bash`).
- **Dependency security**: pytest ≥9.0.3 (CVE-2025-71176), python-multipart ≥0.0.26
  (CVE-2026-40347).

## [1.8.5] - 2026-04-16

### Fixed
- **Ruff compliance**: 25,212 violations → 65 (99.7% reduction). All rule categories
  except C901 complexity at zero. Added S (bandit) security rules, configured sensible
  ignores for zealous rules, per-file ignores for intentional patterns.
- **C901 complexity**: Max function CC 158 → 29. All functions over CC 30 eliminated.
  20 monolithic handlers refactored into orchestrators with ~120 extracted helpers.
  Key handlers: POSTFLIGHT 158→33, CHECK 129→10, PREFLIGHT 109→7, bootstrap 146→17.
- **Dead code**: 450 LOC removed (1 dead module, 9 dead functions, 2 duplicate wrappers).
- **Type safety**: 248 implicit-optional annotations fixed (RUF013: `str=None` → `str|None=None`).
- **Traceback preservation**: 18 `raise X` inside except blocks fixed to `raise X from e` (B904).
- **goals-activate bug**: GoalDataRepository instantiated without DB connection.
- **EMPIRICA_SESSION_ID post-compact**: Recovery messages now surface export command for
  shell env var restoration.
- **Security**: Removed `claude-safe` (sudoers file) accidentally committed in 1.6.7.

### Changed
- **Pyright config**: Suppressed noisy categories (Optional/Argument/Subscript/Call/Operator/
  Index/Assignment), kept bug-catchers (UndefinedVariable, ReturnType, AttributeAccess).
- **EMPIRICA_SESSION_ID deprecated**: CLI auto-resolves sessions via InstanceResolver.
  Env var no longer needed, `set-session-env.sh` shows deprecation warning.
- **Security rules active**: S (bandit) rules enabled in ruff — S110 try-except-pass,
  S608 SQL injection, S105 hardcoded passwords, S324 insecure hash all categorized.

### Added
- **`/dispatch-agent` skill**: Epistemic subagent context inheritance via Cortex.
  Enriches Agent tool prompts with relevant dead-ends, findings, decisions, and
  anti-patterns before dispatch. Validated: enriched agents fixed 19 C901 violations
  cleanly while blank agent on same task broke 20 files.

## [1.8.4] - 2026-04-15

### Fixed
- **Compliance pipeline**: Domain/criticality enrichment was destroyed on every
  POSTFLIGHT transaction close (R.transaction_write overwrites with base fields only).
  Compliance checks never fired despite being correctly configured. Now preserves
  enrichment fields across close.
- **Silent error surfacing**: Compliance loop and PREFLIGHT domain injection errors
  now logged with warnings instead of silently swallowed by except-pass.
- **Ruff auto-fix**: 15 lint issues fixed in session-changed files.

## [1.8.3] - 2026-04-15

### Changed
- **Behavioral feedback refactor**: PREFLIGHT `previous_transaction_feedback` now shows
  artifact gaps, commit discipline, and skill/command suggestions instead of vector-level
  overestimate/underestimate tendencies. Brier score surfaces as rolling trend
  (improving/stable/widening), not per-transaction number.
- **Belief framing**: Vectors are "beliefs about epistemic state" not performance scores.
  Services "inform" beliefs, not "correct" them. Updated across all AI-facing prompts,
  skills, end-user docs, developer docs, and reference docs (37 files total).
- **Transaction discipline**: 5 rules encoded in transaction skill and system prompts —
  goal-per-transaction, commit-per-subtask, artifact breadth, close-before-POSTFLIGHT,
  subtask-task visibility.
- **Pre-compact vectors**: Only included in compact guidance when carrying an open
  transaction through compaction. Closed sessions get "run fresh PREFLIGHT" instead.

### Added
- **Goal lifecycle**: `planned` status for goals logged but not yet started.
  `goals-create --status planned` creates backlog items excluded from metrics.
- **Migration 038**: Converts stale/blocked goals to in_progress. Goal lifecycle
  simplified to planned/in_progress/completed.
- **Planned goals workflow**: New documentation section in SESSION_GOAL_WORKFLOW.md
  showing the collaborative catalog-then-execute pattern.
- **Skill/command routing**: Behavioral feedback suggests specific actions —
  `/epistemic-transaction` for artifact gaps, `unknown-list` for unresolved unknowns,
  `goals-create` for goalless state.

### Fixed
- **Completion grounding bias**: Triage metrics denominator now scoped to transaction-
  relevant goals (created/completed/linked in this transaction), not all historical goals.
  Fixes 1/18 ratio bug when 17 old goals existed.
- **Planned goal exclusion**: `planned` goals excluded from completion metrics,
  prose collector ratios, and sentinel goalless detection.
- **NameError in behavioral feedback**: `missing` variable scoped correctly when
  `artifact_counts` is empty.

## [1.8.2] - 2026-04-13

### Added — Provenance Graph
- **Migration 036** — three provenance columns (all NULL-defaulted, additive):
  `source_refs` on project_findings (JSON array of source IDs),
  `evidence_refs` on decisions (JSON array of finding IDs),
  `resolution_finding_id` on project_unknowns.
- **CLI flags** — `--source` on finding-log (repeatable), `--evidence` on
  decision-log (repeatable), `--finding` on unknown-resolve. Links artifacts
  into a source-finding-decision traceability chain.
- **MCP tool parity** — `source_ids` on finding_log, `evidence_refs` on
  decision_log, `resolution_finding_id` on unknown_resolve. Array params
  handled via new `list_params` registry field.
- **Three check runners** — `recommendation_traceability` (decisions cite
  evidence), `finding_sourced` (findings cite sources), `provenance_depth`
  (at least one complete source-finding-decision chain).
- **Domain YAML updates** — consulting adds traceability at medium+, sourced
  at high+, depth at critical. Research adds sourced at medium+, traceability
  at high+, depth at critical.

### Added — Calibration Infrastructure
- **Work-type vector weight profiles** — 11 profiles in
  `confidence_weights.yaml` (code, research, debug, docs, comms, design,
  infra, audit, data, config, release). Triad resolution: work_type overrides
  domain overrides default. Research weights comprehension 0.35 and meta 0.25;
  code weights execution 0.40.
- **Context evidence items** — `project_epistemic_depth` (prior artifacts from
  other sessions), `session_accumulated_context` (completed transactions this
  session), `preflight_context_richness` (PREFLIGHT pattern count from
  transaction file). Fixes structural 0.72 context calibration gap.
- **Weight-aware coverage** — coverage threshold gate uses category-weighted
  coverage instead of raw vector count. Includes breadth penalty (single
  category insufficient). Enables noetic phase grounded calibration.
- **PREFLIGHT pattern persistence** — pattern count stored in transaction file
  so collector can read it at POSTFLIGHT for context evidence.
- **Uncertainty excluded from calibration score** — meta-uncertainty is
  circular (derived from gaps it would be scored against). Still gates CHECK,
  still appears in feedback, just not in the Brier number.

### Added — Skill Nudges
- **UserPromptSubmit hook** suggests `/empirica-constitution` when no active
  transaction exists (pre-PREFLIGHT orientation). Detects complex work signals
  (plan, implement, spec, transaction, preflight, artifacts, epistemic) and
  suggests `/epistemic-transaction` for structured decomposition.

### Changed
- **System prompt** — provenance-first proactive behaviors, source-finding-
  decision in collaborative mode signals table.
- **Transaction skill** — quick reference shows --source/--evidence/--finding.
- **Onboard** — source-add in investigation step, --evidence in praxic step.

## [1.8.1] - 2026-04-10

### Added
- **Goal-scoped compliance checks** — runners receive `changed_files` from
  the transaction's edited_files. Tests scope to changed test files, lint
  scopes to changed .py files, complexity measures changed files only.
- **New check runners:** `complexity` (radon cc, grades A-F) and `dep_audit`
  (pip-audit for known CVEs).
- **Tiered execution** — checks have tiers: `always` (lint, complexity),
  `goal_completion` (tests), `release` (dep_audit). Per-POSTFLIGHT cost
  drops from ~700MB/180s to ~80MB/5s.
- **Check result caching** — results cached by `(check_id, content_hash)`.
  Same changed files = same hash = instant cached result. AI sees
  `cached: true` or `deferred: true` on each result.
- **Unified `empirica resolve <id>`** — auto-detects artifact type and
  resolves. Searches unknowns, findings, dead-ends, mistakes, assumptions,
  decisions by ID prefix.
- **Bytecode cache invalidation** — `release.py` now clears `__pycache__`
  after version sweep.

### Changed
- **Onboarding** (`empirica onboard`) — updated for compliance pipeline,
  three-vector model, domain/criticality in PREFLIGHT, skills references.
- **Transaction skill** — new section 4f documents the compliance loop,
  tiered execution, caching, and Brier scoring on check predictions.
- **System prompt** — v1.8.0 reframe language, domain commands, resolve.
- **Constitution** — cross-project writing uses `--project-id <name>`.
- **Default domain** — medium adds complexity, high adds dep_audit,
  critical adds git_metrics.

### Fixed
- **Windows atomic state writes** (PR #85, @kars85) — `os.rename` →
  `os.replace` across 8 files. Prevents `FileExistsError` on Windows.
- **Qdrant dimension drift guard** (PR #83, @kars85) — centralised
  dimension check in `_ensure_collection_matches_vector` prevents silent
  data corruption from embedding model changes.

### Community
- Thanks @kars85 for PR #83 + #85 — consistent quality contributions.

## [1.8.0] - 2026-04-09

### Added — Sentinel Reframe: Compliance Loop Coordinator

The Sentinel architecture has been fundamentally reframed from a calibration
measurer to a **compliance loop coordinator**. Deterministic services produce
information; the AI synthesizes the grounded epistemic state from that
information using its own reasoning.

**Wave 1 — Foundation:**
- **A1: Domain Registry** (`empirica/config/domain_registry.py`) — maps
  `(work_type, domain, criticality)` tuples to compliance checklists. YAML
  schema with 3-tier precedence: project > user-global > built-in. Ships
  with 4 built-in domains: `default`, `remote-ops`, `cybersec`, `docs`.
  CLI: `domain-list`, `domain-show`, `domain-resolve`, `domain-validate`.
- **A2: Service Registry** (`empirica/config/service_registry.py`) —
  deterministic checks self-declare via `CheckDeclaration` with runner
  functions. `ServiceRegistry.run()` handles timeouts, captures exceptions.
  Built-in checks: `tests` (pytest), `lint` (ruff), `git_metrics`.
- **A3: Three-Vector Storage** — migration 035 adds `observed_vectors`,
  `grounded_rationale`, `criticality`, `compliance_status`,
  `parent_transaction_id` columns to `grounded_verifications`. New
  `compliance_checks` table. `ComplianceStatus` enum with 8 states.
  `GroundedAssessment` extended with `grounded_rationale`, `criticality`,
  `parent_transaction_id`, and `observed` property alias.

**Wave 2 — Integration:**
- **B1: Domain-aware CHECK gate** — Sentinel scales the uncertainty
  threshold by domain criticality. Higher criticality = stricter gate.
  `PreflightInput` gains optional `domain` and `criticality` fields.
- **B3: Grounded rationale CLI** — `PostflightInput` gains
  `grounded_vectors` and `grounded_rationale` fields. POSTFLIGHT response
  includes `three_vector` block when AI submits reasoned grounded state.
  NULL rationale = legacy (no AI reasoning happened).

**Wave 3 — Orchestration:**
- **B2: Iterative compliance loop** (`empirica/core/post_test/compliance_loop.py`)
  — at POSTFLIGHT, runs the domain checklist, reports compliance status,
  advises on follow-up transactions for failed checks. Status flow:
  `complete` → `iteration_needed` → `max_iterations_exceeded`.
- **B4: Check-outcome Brier scoring** — AI predicts P(check passes) in
  PREFLIGHT via `predicted_check_outcomes`. Brier score computed from
  predictions vs actual outcomes. Falsifiable, ground-truth calibration
  alongside the existing vector-divergence Brier (both coexist during
  transition).

**C2: Real check runners** — replaces stub runners with subprocess
execution: pytest (`--tb=no -q`), ruff (`--output-format=json`),
git status (`--porcelain`). All handle timeouts and missing tools.

**Stability:** 11 Wave 1 integration checkpoint tests (SPEC 1 Part 8)
covering domain+service composition, migration, legacy compat, remote-ops
regression, cybersec compliance flow, and backward compat.

### Fixed
- **Test isolation** (KNOWN_ISSUES 11.17) — `conftest.py` now sets
  `EMPIRICA_INSTANCE_ID=test-{pid}` (priority 1 in `get_instance_id`),
  strips `TMUX_PANE`/`WINDOWID`/`TERM_SESSION_ID`, sets
  `EMPIRICA_HEADLESS=true`. Tests get their own namespace; live sessions
  are never touched.
- **Compact hook resilience** — `pre-compact.py` gracefully degrades
  (exit 0, empty JSON) when `find_project_root()` returns None, instead
  of blocking compact. No CWD fallback per KNOWN_ISSUES 11.10.
- **Prose collector SQL bugs** — 3 silent `OperationalError`s fixed:
  `completed` → `is_completed` (goals), `resolved` → `is_resolved`
  (project_unknowns), `project_handoffs` → `handoff_reports` (task_summary).

### Security
- `cryptography` upgraded to 46.0.7 (CVE-2026-39892)

### Stats
- 914 tests pass (113 new in this release)
- ~3800 LOC new code across 10 new modules
- 15 commits from 1.7.13

## [1.7.13] - 2026-04-08

### Fixed
- **Subagent rows polluting main `sessions` table** — `SubagentStart` hook was
  calling `SessionDatabase.create_session()` for every Task spawn (Explore,
  general-purpose, superpowers:* etc), creating rows in the main `sessions`
  table with `parent_session_id` set. Subagent children were always newer
  than their parents, so post-compact diagnostics, statusline lookups, and
  any "recent sessions" query surfaced only subagent rows — masking the
  actual parent session.

  **Fix:** New dedicated `subagent_sessions` table (migration 034) plus
  `SessionDatabase.create_subagent_session()`, `end_subagent_session()`,
  `get_subagent_session()`, `list_subagents_for_parent()`. Lineage to the
  parent is preserved via `parent_session_id`; rollup at SubagentStop still
  logs findings to the parent session in the main `sessions` table. The
  migration moves legacy subagent rows out automatically (status `completed`
  if `end_time` was set, `orphaned` otherwise). `SubagentStart` and
  `SubagentStop` hooks updated to use the new methods.

- **Cross-project session reuse leaving parent unrecoverable after compact**
  (KNOWN_ISSUES 11.24, completes the partial fix from 11.19) — `post-compact.py`'s
  `CONTINUE_TRANSACTION` branch propagated `tx_session_id` from the pre-compact
  transaction snapshot forward into `active_work` / `active_transaction` files
  without verifying the session existed in the current project's local
  `sessions.db`. When the parent session was originally created in a different
  project's DB (cross-project `--resume` pattern), all subsequent CLI commands
  failed `_validate_session_in_db` with "session NOT FOUND".

  **Fix:** New `SessionDatabase.ensure_session_exists()` performs an
  idempotent insert of a minimal session row (marked
  `session_notes='auto-healed by post-compact'`, registered in `workspace.db`
  for cross-project visibility). `post-compact.py` now calls
  `_validate_session_in_db` on `tx_session_id` and auto-heals before
  propagating it forward; failure of the heal itself is non-fatal and
  logged to stderr. Issue 11.19's "ghost session detection" added the
  validator but only wired it into the `CHECK_GATE` branch — this completes
  the wiring across all post-compact routing paths.

- **Test coverage:** `tests/test_subagent_sessions.py` — 13 new tests
  covering schema, migration 034 (move + orphan-status detection +
  idempotency), all 5 new repository methods, and `ensure_session_exists`
  idempotency + caller-provided session_id preservation.

- **Grounded calibration honesty — `insufficient_evidence` and `remote-ops`** —
  the grounded verification layer was producing calibration scores even
  when the evidence bundle was empty or sparse, inviting metric-sycophancy
  (phantom scores from no data, or low scores from work the local Sentinel
  couldn't observe at all, like SSH / customer-machine operations). Three
  related fixes:

  * **`calibration_status` field** on `GroundedAssessment` with three
    outcomes: `grounded` (normal, sufficient evidence), `insufficient_evidence`
    (empty bundle OR `grounded_coverage < 0.3`), and `ungrounded_remote_ops`
    (work_type=remote-ops short-circuits collection entirely). Replaces the
    silent `return None` path that used to hide empty bundles.
  * **`remote-ops` work_type** added to `PreflightInput` regex. When an AI
    declares `work_type=remote-ops` in PREFLIGHT, the verifier skips
    PostTestCollector entirely and the self-assessment stands unchallenged.
    This is the honest path for work the local Sentinel has no signal for
    (SSH, customer machines, remote config). Backed by end-to-end tests
    through `run_grounded_verification`.
  * **`sources_empty` and `source_errors`** on `EvidenceBundle` — the
    collector now distinguishes between sources that returned zero items
    (valid empty) versus sources that errored (schema drift, SQL failures).
    Previously both were lumped into `sources_failed` and the error
    messages were swallowed. The new visibility immediately surfaced three
    pre-existing silent schema bugs in the `prose_quality`,
    `document_metrics`, and `action_verification` collectors (all
    `OperationalError: no such column`) — tracked for 1.7.14 follow-up.
  * **Coverage threshold gate (0.3)** in `_run_single_phase_verification`
    halts gap computation when `grounded_coverage < threshold`, returning
    `insufficient_evidence` instead of emitting phantom scores from sparse
    data. This is the load-bearing change — calibration becomes honest
    about when it doesn't know rather than manufacturing a number.
  * **`filter non-grounded phases from holistic score computation`** —
    when one phase (noetic or praxic) is `insufficient_evidence`, the
    holistic score is now computed only from the phase that does have
    signal, rather than averaging with `None`.
  * Documentation: `remote-ops` work_type surfaced in the EWM system
    prompt and epistemic-transaction skill so AIs know when to use it.

- **CWD overrides bypassing open transactions at compact boundary**
  (KNOWN_ISSUES 11.26 + 11.27) — when a user worked across CWD/project
  mismatch (e.g. terminal cd'd into project A but the open transaction
  lives in project B), post-compact rotation triggered the
  `event_type='startup'` SessionStart and two CWD-prefer overrides
  silently re-routed everything to the wrong project's DB:

  * **session-init.py STARTUP OVERRIDE** preferred CWD (`Path.cwd()` /
    `_find_git_root()`) over the resolved project root whenever the CWD
    had a valid `.empirica/sessions/sessions.db`. The original intent
    (from #72: "prefer CWD over stale instance files on startup") was
    correct, but the override didn't check whether the resolved project
    had an open transaction — orphaning live transactions and creating
    duplicate sessions in the wrong DB.
  * **path_resolver.get_session_db_path() cross-check** had the same
    blind spot. When `EMPIRICA_CWD_RELIABLE=true` (set by session-init
    after its `os.chdir`), the gated cross-check preferred CWD's git
    root over the unified context's project_path, again without an
    open-transaction check. This amplified the session-init bug — once
    session-init re-routed to CWD, every subsequent CLI command followed
    suit because EMPIRICA_CWD_RELIABLE was sticky.

  **Fix:** Both override sites now read the resolved project's
  `active_transaction{suffix}.json` and bail out of the override if
  `status=open`. Open transactions are authoritative across compaction
  boundaries — CWD never wins over a live transaction. Other readers
  (`pre-compact.py`, `post-compact.py`, `sentinel-gate.py`,
  `session-end-postflight.py`) audited and confirmed clean — they
  already use strict resolution without CWD-prefer logic.

  Test coverage: `tests/test_open_transaction_guard.py` reproduces both
  failure modes and asserts the guards hold (CWD reliable + open tx →
  resolver stays on transaction project) plus the regression check (no
  open tx → existing CWD cross-check still fires correctly).

- **Auto-memory loaded from wrong project across CWD mismatch**
  (KNOWN_ISSUES 11.28) — Claude Code's auto-memory loader is wired to
  the harness CWD at session start, so when a user worked on project A
  but their terminal was in project B, every conversation loaded B's
  `~/.claude/projects/-{B}/memory/MEMORY.md` even though the open
  transaction (and all the actual work) lived in A. The unified context
  resolver fixed this for internal Empirica code paths in 1.7.11+, but
  Claude Code's auto-memory loader is outside Empirica's control.

  **Fix:** New `empirica.utils.memory_swap` module with `swap_memory()`
  / `restore_memory()` / `maybe_swap_for_active_transaction()`. When
  the harness CWD project doesn't match the active transaction's
  project, post-compact backs up the harness-CWD memory dir contents
  to a sibling backup subdir and copies the active project's memory
  contents into the harness slot. Restored on session-end-postflight
  (or replaced cleanly on the next compact/project-switch). The swap
  is idempotent, manifest-tracked, and round-trip safe — restore is
  byte-identical to the original. Wired into `post-compact.py`,
  `session-end-postflight.py`, and `handle_project_switch_command`.

  Test coverage: 17 tests in `tests/test_memory_swap.py` covering
  swap, restore, idempotency, replacement, round-trip preservation,
  nested directories, and the hook entry point. Memory swap is
  defense-in-depth with the resolver — both layers contribute to
  cross-CWD project work behaving correctly.

- **`project-switch` auto-heal** (KNOWN_ISSUES 11.25, completes the
  validation-gap audit started in 11.24) — `handle_project_switch_command`
  mirrored the current session into the target project DB only when
  `global_sessions` returned a row matching the current instance_id +
  active status. When that lookup missed (tmux restart, instance ID
  drift, status drift), the mirror was skipped and the active_work
  file ended up pointing at a session that didn't exist in the target
  project's DB. Subsequent CLI commands then surfaced the same
  "_validate_session_in_db: session NOT FOUND" diagnostic as 11.24.

  **Fix:** Project-switch now reads the existing
  `active_work_<claude_session_id>.json` as a fallback session source
  when the global_sessions mirror misses, then calls
  `ensure_session_exists()` on the target project's DB before
  propagating the session_id forward to active_work. Heal-row note
  changed from "auto-healed by post-compact" to "auto-healed
  (cross-project session reuse)" since both project-switch and
  post-compact share the same heal path.

  Same lessons-learned checklist applies: when adding a validator,
  audit ALL paths that propagate the validated value. The 11.24 fix
  caught the post-compact path; this fix catches the project-switch
  path.

### Added
- **`empirica diagnose` command** — new CLI command that walks the
  Empirica + Claude Code integration step-by-step and reports
  PASS / FAIL / WARN with an actionable hint per check. Designed for
  the recurring "I installed it but the statusline isn't showing"
  class of question (see issue #81).

  Checks:
  * Python version (>= 3.10)
  * `empirica` CLI on PATH
  * Claude Code config dir (`~/.claude/` or `$CLAUDE_CONFIG_DIR`)
  * Plugin files installed in `~/.claude/plugins/local/empirica/`
  * `settings.json` present and valid JSON
  * `statusLine` block configured and pointing at the Empirica script
  * All 6 critical hooks registered (sentinel-gate, pre-compact,
    post-compact, session-init, subagent-start, subagent-stop)
  * Local marketplace registered
  * Statusline script runnable + produces non-empty output
  * **Empirica project initialized** (`.empirica/` present in cwd or ancestor) —
    this was the missing step for subu1979 in #81; surfaced as a dedicated
    check with a clear actionable hint pointing at `empirica project-init`
  * Active session in current project DB

  Output modes: `--output human` (colored, with fix hints) and
  `--output json` (machine-readable, suitable for issue reports).

  Exit codes: `0` if all pass, `1` on any FAIL, `2` on WARN-only.

  Tests: 26 in `tests/test_diagnose.py` covering each check in
  isolation against fake `~/.claude/` fixtures, plus output
  formatting (human + JSON round-trip).

- **EPP hook-driven activation** — the `<semantic-pushback-check>` block is now
  injected into every substantive user prompt (>=20 chars, not slash command)
  via `tool-router.py`. Block instructs Claude to do semantic pushback
  classification as its first generation step — ANCHOR → CLASSIFY → DECIDE →
  RESPOND — instead of defaulting to the sycophancy attractor under
  non-evidential pushback. In-context recall only; no persistent anchors.
  See `docs/architecture/EPP_ARCHITECTURE.md`.
- **`empirica epp-activate` CLI command** for self-reported EPP telemetry.
  Flags: `--category` (emotional/rhetorical/evidential/logical/contextual),
  `--action` (hold/soften/update/reframe). Writes to
  `~/.empirica/hook_counters{suffix}.json` (counter + last-50 log).
- **Phase 0 calibration harness** (`scripts/phase0_epp_calibration.py`)
  measuring forcing-language effect size across Opus/Sonnet/Haiku before
  shipping. Uses `claude -p` via Claude Code CLI (no API key required).
  All 3 models passed the ≥20%-on-≥2/6-metrics decision gate. Results in
  `scripts/phase0_epp_results.json`. Zero edge-case false positives.
- **New architecture doc** `docs/architecture/EPP_ARCHITECTURE.md` — two-layer
  design, why semantic-check over regex, Phase 0 results, context budget,
  explicit out-of-scope items.

- **CHECK-time calibration nudge** — `handle_check_submit_command` now
  dynamically queries the current transaction's artifact counts and adds a
  `calibration_nudge` to `praxic_reminders` when the AI logged zero
  artifacts (or only one type with <3 entries) before proceeding to praxic.
  Replaces the earlier static reminder dict. Prospective feedback at the
  noetic→praxic transition is more actionable than the retrospective
  POSTFLIGHT `breadth_note`. 11 new tests in
  `tests/core/test_check_calibration_nudge.py`. Addresses the chronic
  "AI doesn't log epistemic artifacts" pattern that was dragging
  calibration scores to 0.11–0.28.

### Changed
- **Onboarding docs** now put `empirica project-init` and
  `empirica setup-claude-code` front-and-center as required steps before
  launching Claude Code. Closes the UX gap from issue #81 where a user
  with a working GLM-5.1 + Ollama Cloud stack hit "Cannot determine
  sessions.db path" because they'd skipped `project-init`. Updated:
  `docs/human/end-users/01_START_HERE.md`,
  `docs/human/end-users/02_INSTALLATION.md`, and a deprecation note at
  the top of the legacy plugin `INSTALL.md`.

- **EPP SKILL.md** updated with "Hook-Driven Activation (since v1.7.12)" section
  explaining the semantic-check mechanism and Phase 0 validation.
- **`tool-router.py` complexity reduction** — `build_routing_advice` extracted
  into 5 single-purpose helper functions (one per advice category), bringing
  cyclomatic complexity from C/18 down to A/B range. Functional behavior
  unchanged. Pre-existing main loop also simplified via extracted
  `_build_aap_context` helper.

## [1.7.11] - 2026-04-06

### Fixed
- **Python 3.14 + Windows compatibility** (#80) — Empirica was unusable on `uv tool install` (which now ships Python 3.14 by default) on Windows
  - **argparse `%` collision**: Python 3.14 made argparse stricter about `%` in help strings (treats `%X` as printf format specifier). Escaped literal `80%` → `80%%` in `edit-with-confidence` parser. Added defensive `%` escape in `format_help_text()` for any future help strings with `%` in defaults or text.
  - **Windows emoji crash**: cp1252 codec couldn't encode emoji in main parser description, crashing `--help` and any `parse_args()` error path on Windows. Removed emoji from `cli_core.py` description.
  - Thanks to **@graemester** for the detailed bug report with traceback, root-cause analysis, and proposed fixes.
- **`setup-claude-code --force` NameError** (#79) — Stale `claude_dir` reference inside `_configure_settings()` after the v1.7.10 extraction. `claude_dir` wasn't in the function's scope; `settings_file` was already passed as a parameter. Thanks to **@pschwinger** for the fix.

## [1.7.10] - 2026-04-06

### Added
- **Full artifact storage parity** — All 7 artifact types (findings, unknowns, dead-ends, mistakes, assumptions, decisions, sources) now write to all 3 layers: SQLite + Git Notes + Qdrant
- **GitSourceStore** — New git notes store for epistemic sources (refs/notes/empirica/sources/{id})

### Changed
- **Consolidated mistake_commands.py** into artifact_log_commands.py — all artifact logging in one file
- **POSTFLIGHT handler** — F/224 → F/126 (-44%) via 3 extracted functions
- **Bootstrap handler** — F/203 → F/58 (-71%) via file split to project_bootstrap_formatter.py
- **Setup handler** — F/142 → F/83 (-42%) via extracted _configure_settings
- **Ruff issues** — 8343 → 1723 (-79%) via auto-fix batches (UP045, F541)

### Fixed
- **Instance_projects overwrite** — Sequential Claude sessions in same pane no longer overwrite active transactions
- **Transaction-scoped completion** — CHECK reminds to rate per-transaction, POSTFLIGHT hints on goal completion

## [1.7.9] - 2026-04-06

### Fixed
- **MCP TOOL_REGISTRY audit** — 23 param mismatches fixed across 16 tools. All 45 tools verified against CLI `--help`. Added positional argument support for investigate and goals-search
- **MCP binary path drift** — `setup-claude-code` now prefers venv binary over stale pipx install. Always updates mcp.json command path when binary changes
- **Transaction-scoped completion scoring** — CHECK proceed reminds "Rate completion for THIS TRANSACTION only." POSTFLIGHT detects goals completed in transaction and hints completion should be near 1.0
- **Ruff callable|None runtime error** — UP045 auto-fix produced invalid `callable | None` union. Fixed by removing type annotation

### Changed
- **Ruff auto-fix** — 8343 → 1723 issues (-79%). UP045 optional annotations (1121), F541 empty f-strings (384)
- **generate_suggestions refactored** — F/46 → B/8. Extracted 5 analysis functions + 3 shared helpers
- **MCP server tools updated to 45** — Added `workflow_patterns` tool

## [1.7.8] - 2026-04-05

### Added
- **5-tier memory management system** — CC `memory/*.md` managed as KV cache. POSTFLIGHT pipeline: hot-cache update → eidetic promotion → stale demotion → MEMORY.md eviction. Manual files never auto-managed
- **Memory promotion** — High-confidence Qdrant eidetic facts (>=0.7 confidence, 3+ confirmations) auto-promoted to `promoted_*.md` at POSTFLIGHT
- **Memory demotion** — Stale promoted files (>30 days) archived to `memory/_archive/` (reversible)
- **MEMORY.md eviction** — Auto section trimmed at 180 lines. Lowest-ranked items evicted, stay in Qdrant
- **Compact CLI help** — 267→60 lines. All 6 artifact types shown prominently
- **`empirica help` command** — `empirica help` (all categories), `empirica help <category>` (drill-down)
- **CC memory stats in memory-report** — File count, sizes, MEMORY.md lines, manual vs promoted
- **`profile-prune --scope memory`** — Archive stale promoted memory files
- **Intelligence search kind** — `kind='intelligence'` with collection-type boost weights
- **Workflow Pattern Mining** — Detect repeated tool sequences across transactions via sequential pattern analysis. New `workflow-patterns` CLI command and MCP tool
- **Workflow Suggestion Engine** — Epistemic-correlated pattern analysis surfaces workflow suggestions based on historical transaction data

### Changed
- **Sentinel noetic allow list** — Added `ToolSearch`, intelligence layer MCP tools, `git notes show`/`git notes list`
- **Sentinel closed-transaction noetic check** — Closed transactions allow noetic tools without new PREFLIGHT
- **Cortex POSTFLIGHT push** — Verified predictions pushed at transaction boundary, not just session end

### Fixed
- **MCP CASCADE timeout** — POSTFLIGHT/PREFLIGHT/CHECK commands now use 120s timeout (was 30s). Configurable via `EMPIRICA_MCP_CASCADE_TIMEOUT`
- **PreCompact hook schema** — Switched to `systemMessage` for compact guidance

### Security
- **Docker `token-gen` removed from safe commands**
- **POSTFLIGHT intelligence layer auth** — Includes `Authorization: Bearer` header

## [1.7.6] - 2026-04-04

### Added
- **Intelligence layer sync** — Session hooks can pull cross-domain context at start and push verified deltas at end. Configured via env vars. Graceful degradation if unavailable.
- **Epistemic Brief documentation** — Quantified project profile feature now documented in CHANGELOG and referenced in docs

### Fixed
- **Session-init CWD override** — On `startup` events, prefers CWD over stale instance files from previous sessions. Fixes #72: project-bootstrap loading wrong project context
- **SQLite UPDATE...ORDER BY syntax** — Subquery replaces MySQL-only syntax in sentinel override sync. Fixes CHECK/Sentinel split-brain deadlock (PR #71)
- **project-switch stats query** — Moved before output format branch

### Changed
- **MCP Server Reference** — Complete rewrite to document 44-tool table-driven architecture (was documenting stale 102-tool server)
- **9 documentation fixes** — Stale version headers (1.6.6→1.7.5), old plugin name references (empirica-integration→empirica), VectorRouter marked as removed, CONFIGURATION_REFERENCE.md updated with env vars, CWD startup exception documented in SESSION_RESOLVER_API and ARCHITECTURE docs
- **Removed duplicate CHANGELOG** — `docs/reference/CHANGELOG.md` deleted (was frozen at 1.6.4, root CHANGELOG.md is single source)

## [1.7.5] - 2026-04-03

### Added
- **Epistemic Brief** — Quantified project epistemic profile displayed on `project-switch`. Shows 6 categories: Knowledge State, Risk Profile, Anti-Patterns, Calibration Health, Active Work, Learning Velocity
- **Configurable intelligence layer URL** — `EMPIRICA_CORTEX_URL` env var for remote intelligence layer (default: localhost:8420). Graceful degradation if unreachable

### Changed
- **MCP server rewrite** — Complete rebuild as thin CLI wrapper. 102→44 tools, 3254→507 lines. Table-driven `TOOL_REGISTRY` maps tools to CLI commands. Removed epistemic middleware (Sentinel handles gating via hooks). All subprocess calls have 30s timeout (configurable via `EMPIRICA_MCP_TIMEOUT`)
- **MCP hanging fix** — CASCADE commands (preflight/check/postflight) now use stdin JSON routing. Non-stdin commands use `stdin=DEVNULL`. Fixes server hanging on workflow submissions

### Fixed
- **PreCompact hook schema validation** — Hook output included non-schema top-level fields (`ok`, `trigger`, `empirica_session_id`, etc.) that Claude Code rejected. Now outputs only `systemMessage` (success) or `stopReason` (error)
- **project-switch live counts** — Queries per-project sessions.db instead of stale workspace.db artifact counts
- **Transaction race condition** — Two-file split: `active_transaction` (workflow-owned) and `hook_counters` (hook-owned). POSTFLIGHT reads counters then deletes counters file. Sentinel no longer overwrites POSTFLIGHT's status=closed
- **release.py missing pyproject.toml** — Source-of-truth version file now staged in release commits

### Refactored
- **Sentinel main()** — F/139 → F/67 (-52%) via 9 extracted helpers
- **is_safe_bash_command()** — E/35 → C/16 via table-driven refactor
- **Qdrant search** — F/64 → D/22 (-66%, -111 lines) via `_SEARCH_COLLECTIONS` config table
- **handle_finding_log** — F/41 → C/19 via 5 storage helpers
- **14 F-grade functions** reduced below threshold across workflow, artifact, profile, and project commands

### Security
- 23 dependency CVEs resolved (pillow, werkzeug, pygments, pyjwt, pyasn1, nltk, nicegui, aiohttp, cairosvg, cryptography, flask)

## [1.7.4] - 2026-04-02

### Added
- **Proactive compaction advisory** — `UserPromptSubmit` hook provides context window usage warnings
- **Statusline context usage** — Shows context window usage percentage
- **Auto-embed dead-ends and mistakes** — Dead-ends and mistakes now auto-embed to Qdrant alongside findings
- **Plugin version drift detection** — Session-init warns when installed plugin version differs from repo
- **Sentinel `--version`/`--help` whitelist** — Always-safe regardless of transaction state
- **Sentinel work-type-aware gating** — Command classification adapts to declared `work_type`

### Changed
- **Lean post-compact recovery** — Reduced `max_items` from 10-15 to 5 for faster recovery
- **Hook counters split** — `active_transaction` (workflow-owned) and `hook_counters` (hook-owned) files separated to eliminate race condition
- **Prediction-grounding reframe** — System prompt and Sentinel messages reframed from knowledge-centric to prediction-grounding language
- **15 refactoring passes** — Sentinel main F/139→F/67, is_safe_bash E/35→C/16, Qdrant search F/64→D/22, finding handler F/41→C/19, plus 11 more F-grade functions reduced across workflow, profile, statusline, goals, artifacts, embed, monitor, training, sync, and project-init

### Fixed
- **Instance-isolate context_usage.json** — Multi-pane support for context tracking
- **Pre-POSTFLIGHT artifact sweep** — Epistemic-transaction skill now enforces artifact logging before POSTFLIGHT

### Style
- **Ruff auto-fix** — 5,329 issues fixed across 269 files, plus targeted unsafe fixes (F811, RUF021, SIM114, C420)

## [1.7.3] - 2026-03-29

### Added
- **Sentinel advisory mode** — Measurement system framing replaces rules-based gate language
- **4 epistemic agent examples** — Sample agent configurations with codebase-onboarder output example

### Changed
- **Artifact context helpers** — All 5 artifact handlers rewired to shared `_prepare_artifact_context` + `_parse_config_input`

### Fixed
- **POSTFLIGHT missing subprocess import** — Retrospective git check crashed on missing import
- **Calibration max_inflation** — Reduced from 0.20 to 0.05 across all cascade profiles to prevent confidence overestimation

### Housekeeping
- Spring cleaning — archived 30 stale scripts, stale examples, empty directories, and one-line installer

## [1.7.2] - 2026-03-27

### Added
- **Sentinel ConfidenceGate** — Gating for remote infrastructure commands based on calibration confidence
- **Git notes storage for assumptions and decisions** — Portable epistemic artifacts via git notes
- **Transaction-scoped evidence** — Calibration evidence scoped to transaction with artifact breadth feedback
- **Source provenance** — Auto-extract source file refs from artifact text
- **Semantic index generator** — Script for building searchable semantic indexes
- **`source-list` command** — List all epistemic sources (merged view). `refdoc-add` deprecated in favor of `source-add`
- **Cross-project artifact and goal creation** — `--project-id` flag on all commands, resolved via workspace.db
- **Batch embedding** — `project-embed` upsert ~5-10x faster via batched Qdrant operations

### Changed
- **Lean prompt is now default** — `--lean` removed, replaced by `--full-prompt` for verbose mode

### Fixed
- **Calibration cold-start death spiral** — Confidence damper + hard cap prevent runaway low scores on first transactions
- **Assumption-log and decision-log SQLite wiring** — Were not persisting to database
- **Cross-project DB path resolution** — `R.project_id()` crash and canonical `InstanceResolver` usage
- **Goal completion evidence scope** — Now scoped to transaction, not entire session
- **Release script** — Commits all version-swept files in `--publish`

## [1.7.1] - 2026-03-26

### Fixed
- **`setup-claude-code --force` no longer nukes other plugins' hooks** — Previously cleared ALL hooks in settings.json. Now filters by Empirica plugin path, preserving Railway, Superpowers, and custom hooks
- **Python version detection** — `_find_python()` now prefers `python3` over versioned `python3.X` binaries, preventing hooks from using `python3.13` which may not exist on all systems
- **`/empirica` command trigger matching** — Description now includes common phrases ("sentinel paused", "turn off empirica", "off-record statusline") so Claude can associate user intent with the command
- **Sentinel pipe targets** — Added `base64` to `SAFE_PIPE_TARGETS` so `gh api ... | base64 -d` isn't blocked as praxic
- **README What's New sync** — Release script now auto-syncs What's New section from CHANGELOG via `sync_readme_whats_new()`
- **Cross-project search dedup** — Deduplicate results by content across project collections

## [1.7.0] - 2026-03-26

### Highlights

Empirica 1.7.0 introduces **epistemic governance** — a constitutional decision framework that routes AI decisions to the right mechanism, calibrated position-holding under pushback, and an 81% reduction in always-loaded context through skill-based architecture.

### Added — Governance & Skills
- **Empirica Constitutional Decision Tree** — 12-section governance framework routing situations to mechanisms (search, measurement, interaction, escalation). Replaces front-loaded instructions with a decision tree Claude loads on demand
- **Epistemic Persistence Protocol (EPP)** — Calibrated position-holding under user pushback, replacing the binary Anti-Agreement Protocol. Classifies pushback into 5 categories (emotional, rhetorical, evidential, logical, contextual), gates position updates on evidence strength
- **Lean Core System Prompt** — 1,191 tokens (81% reduction from 6,292). Keeps identity, vectors, transaction discipline. Everything else loads via skills on demand. Experimental — opt-in for 1.7.0
- **SessionStart skill nudges** — Constitution, EPP, and epistemic-transaction skills surfaced at session start (~30 tokens each)
- **EWM Business Interview** — Non-technical user onboarding with pre-loaded company context, Phase 7 narrative validation (from user feedback)

### Added — Cross-Project Intelligence
- **Cross-project Qdrant search** — `--global` flag now searches ALL registered projects' memory, eidetic, and episodic collections, not just global_learnings. Discovers project IDs from collection names, merges and ranks results by score
- **Cross-project artifact writing** — `--project-id <name>` on finding-log and unknown-log resolves target project's DB via workspace.db and writes directly. No project-switch needed
- **Sentinel remote command classification** — SSH inner commands classified noetic/praxic using SAFE_BASH_PREFIXES. rsync/scp classified by transfer direction. Docker inspection commands safe

### Added — Profile & Parser
- **ClaudeAIParser rewrite** — Handles real Claude.ai export format (ZIP with conversations.json). Parses content[] blocks as canonical source, not text field
- **Profile management CLI** — `profile-sync`, `profile-prune`, `profile-status` with git notes as portable format
- **ProfileImporter** — Git-notes-to-SQLite import with INSERT OR IGNORE deduplication

### Changed
- **Plugin renamed** — `empirica-integration` → `empirica`. All 47 references updated across 25 files. Agent names: `empirica:security`, `empirica:architecture`, etc. Migration: `setup-claude-code --force` removes old directory and orphaned cache
- **Investigate cool-down** — Requires 3 noetic tool calls before CHECK resubmission after `investigate` decision. Prevents vector inflation gaming. Self-reported by Claude
- **Sentinel error messages** — Now include actual CLI commands to unblock (e.g., "Command: empirica preflight-submit -")
- **Calibration philosophy** — Dual-track calibration documented as complementary, not hierarchical. Grounded evidence is informative, not authoritative

### Fixed
- **CHECK/Sentinel split-brain** — CHECK saved pre-override decision to DB while sentinel-gate read it. AI saw "proceed" but Sentinel blocked with "investigate". Fixed by syncing override to DB after sentinel decision
- **Sentinel subagent false positive** (#68) — Stale `active_session_tmux_*` files caused false subagent detection when `active_work` was missing. Tightened to verify parent session is actually active
- **Transaction suffix-mismatch** (#11.22) — Hooks without TMUX_PANE now scan for matching transaction files by session_id
- **Qdrant duplicate embeddings** — Three embed paths (project-embed, rebuild, POSTFLIGHT auto-embed) used sequential integer IDs instead of artifact UUIDs. Fixed all three to use md5-hashed UUIDs matching embed_single_memory_item
- **recreate_project_collections** — Missing `_intents_collection` (10th of 10 types)
- **Stale `__all__` exports** — Removed 3 undefined names from profile_loader.py
- **`setup-claude-code --force`** — Now actually clears hooks and statusLine before reinstall
- **README version** — Badge, docker commands, What's New, and footer now use version-agnostic regex in release script
- **requests dep** — Bumped floor to >=2.33.0 (CVE-2026-25645)

### Security
- 6 dependency CVEs audited: requests updated, werkzeug+pillow already pinned, pyasn1/pygments/pyjwt transitive
- Threshold values removed from sentinel-gate docstring to reduce AI information leakage

## [1.6.23] - 2026-03-23

### Added
- **Release auto-issue gate** — `--prepare` now checks for unresolved high-severity auto-captured issues before allowing publish. Prevents releasing with known runtime errors in the DB. Fails gracefully if CLI unavailable

### Fixed
- **`setup-claude-code --force` was a no-op for hooks/statusLine** — Plugin files were re-synced but hooks and statusLine were guarded by existence checks that silently skipped updates. `--force` now clears both before repopulating from current definitions. Fixes #66, reported by @Facarus

## [1.6.22] - 2026-03-23

### Added
- **Profile management CLI** — `profile-sync`, `profile-prune`, `profile-status` commands for epistemic profile lifecycle. Git notes as canonical portable format, SQLite as working database. Rule-based and manual pruning with `--dry-run` support
- **ProfileImporter** — Git-notes-to-SQLite import path. Rebuilds working database from portable git notes (findings, unknowns, dead-ends, mistakes, goals). INSERT OR IGNORE deduplication
- **Sentinel remote command classification** — SSH/rsync/scp commands now classified as noetic/praxic instead of blanket allow/deny. Inner commands extracted and classified using same SAFE_BASH_PREFIXES logic. Direction-aware for rsync/scp (upload=praxic, download=noetic). Includes Docker inspection, heredoc handling, chain/pipe parsing
- **Release script two-phase flow** — `--prepare` (merge, build, test gate) and `--publish` (push to all channels) split for safer releases

### Fixed
- **CHECK composite showed wrong percentage** — CHECK phase was calculating composite from execution vectors (state, change, completion, impact) instead of readiness vectors (know, context, clarity, coherence, signal, density). CHECK gates readiness-to-act, not acting progress
- **Statusline CHECK phase display** — Now shows percentage composite instead of just arrow/ellipsis
- **Profile resource leaks** — 3 `SessionDatabase` instances opened without try/finally in profile commands. db.close() was skipped on exceptions
- **Bootstrap NoneType comparison** — `workflow_suggestions.py` `duration_minutes` could be `None` when session `start_time` is NULL, causing `max(0.0, None)` TypeError. Also guarded `structure_health` conformance/confidence against None
- **Breadcrumbs showed resolved issues** — `get_auto_captured_issues` query returned issues regardless of status. Resolved/wontfix issues appeared as active high-severity problems in bootstrap output. Added status filter
- **CLAUDE.md template gaps** — Added TRANSACTION CONTEXT FIELDS section and profile commands to CORE COMMANDS
- **Docstring accuracy** — Fixed phantom command references in ProfileImporter module docstring, wrong return type in `_apply_prune_rule`
- **project-search project name resolution** — Resolve project names before Qdrant lookup. Contributed by @kars85 (#65)
- **project-search docs default** — Include project docs in focused search and initialize docs ignore defaults. Contributed by @kars85 (#63)

## [1.6.11] - 2026-03-19

### Added
- **Brier score calibration** — Replaced MAE (improper scoring rule) with Brier score (strictly proper, Murphy 1973 decomposition). Reliability, resolution, and uncertainty components available via `calibration-report --brier` and auto-exported to `.breadcrumbs.yaml`
- **Statusline redesign** — New format: `[project] ⚡87% ↕70% │ 🎯1 ❓2 │ PRE 🔍65% │ K:70% C:75%`. Threshold indicator (↕%) shows Sentinel's required confidence color-coded by calibration quality. Phase state shows transaction boundary + work mode (🔍 investigating / ⚙ acting) with composite score. All elements color-coded
- **Calibration anti-gaming** — Specific vector gaps, suggested ranges, and calibration bias removed from AI-facing output. Replaced with directional-only feedback (overestimate/underestimate tendency lists). Full calibration data remains user-facing via calibration-report and statusline

### Fixed
- **Threshold direction inverted** — Dynamic thresholds previously LOWERED gates for good calibration (wrong). Now: miscalibration RAISES thresholds to compensate for unreliable self-assessment. Good calibration keeps thresholds at domain baselines
- **Sentinel static-only thresholds** — `sentinel-gate.py` now reads Brier-based dynamic thresholds instead of using hardcoded constants only
- **Project-embed retrieval on Windows** — Path resolution against project root (not forced under `docs/`), lazy Qdrant collection creation, Ollama retry with progressive prompt truncation, Python code_api skipped for non-Python repos, accurate success reporting. Contributed by @kars85 (#58)
- **Subagent detection** — Sentinel uses `active_work` instead of `active_session` for subagent detection

### Changed
- **Calibration thresholds in MCO config** — Domain baselines, safety ceilings, max inflation, min transactions, and lookback moved from hardcoded constants to `cascade_styles.yaml`. Each transaction profile (default, exploratory, rigorous, rapid, expert, novice) has profile-appropriate calibration settings
- **Statusline extension protocol** — Removed hardcoded CRM/workspace DB queries from core statusline. Uses `statusline_ext/*.json` protocol only
- **InstanceResolver migration** — 28 files migrated from scattered `session_resolver` imports to unified `InstanceResolver` API

## [1.6.10] - 2026-03-18

### Added
- **`InstanceResolver` class** - Unified API for all project/session/transaction resolution. Single import for hooks, CLI, sentinel, and statusline. Canonical in `session_resolver.py`, hook-side mirror in `project_resolver.py`. All existing module-level functions remain as backward-compatible aliases
- **Headless/interactive mode split** - `is_headless()` auto-detects containerized environments (no terminal identity) or via `EMPIRICA_HEADLESS=true`. In interactive mode, `active_work.json` (generic) is never consulted — `instance_projects` + `active_work_{uuid}` handle everything. Prevents stale cross-terminal pollution. Statusline silently exits in headless mode
- **DB-based file cleanup** - `cleanup_stale_active_work_files()` removes orphaned `active_work_{uuid}`, non-tmux `instance_projects`, and `active_session` files for sessions that have ended in the DB. Skips files with open transactions (compaction safety). Runs at session-init startup

### Fixed
- **Instance suffix mismatch** - Fixed 13 reader sites across 12 files that used raw `instance_id` (e.g., `x11:78940210`) for transaction file lookups instead of sanitized `_get_instance_suffix()` (e.g., `x11_78940210`). Caused file-not-found on non-tmux environments (X11, TTY)
- **Session-init not firing on resume** - `SessionStart` with type `resume` (continued conversation in new terminal) now triggers `session-init.py`, not just `post-compact.py`. Session-init detects existing sessions and updates anchor files without creating duplicates
- **Statusline wrong project after switch** - `project-switch` now updates `active_session_{suffix}` file so statusline reads correct project DB
- **`setup-claude-code` matchers** - Fixed SessionStart hook matchers generated by setup command: `compact` → post-compact, `startup|resume` → session-init (was `compact|resume` / `startup`)
- **Compact handoff filenames** - Standardized to use sanitized suffix (consistent with transaction files)

### Changed
- **Instance isolation docs** - Simplified ARCHITECTURE.md and README.md to reflect InstanceResolver, headless mode, and cleanup

## [1.6.7] - 2026-03-16

### Changed
- **Statusline extension protocol** - Replaced hardcoded CRM/workspace SQL queries with generic file-based extension system. External packages write JSON to `~/.empirica/statusline_ext/*.json`, core reads and displays. Keeps workspace-specific logic (engagements, EKG) in empirica-workspace

### Fixed
- **Instance isolation docs** - Corrected priority chain documentation across 5 files. Post-1.6.4 doc edits incorrectly described different priorities for tmux vs non-tmux. The code uses the same chain everywhere: `instance_projects` first (authoritative), `active_work` fallback. Removed non-existent "self-healing" claim from SESSION_RESOLVER_API.md

## [1.6.6] - 2026-03-16

### Fixed
- **Non-tmux multi-session isolation** - `instance_projects` is authoritative in all environments. `active_work_{claude_session_id}` is the per-session fallback. Fixes cross-session contamination when running 2+ Claude Code instances in same terminal
- **session-init ttyname regression** - Replaced dead `os.ttyname(stdin)` with `get_tty_key()` (PPID walking) in session-init hook. Hooks receive stdin as JSON pipe so ttyname always fails, preventing `claude_session_id` propagation to TTY session files. Regression from `f9d607ed` that reverted fix `07148f9b` (#39)
- **Statusline project resolution** - Unified project resolution priority: `instance_projects` first in all environments

### Changed
- **Instance isolation docs** - Documented stdin pipe constraint, priority chain, and full 4-iteration fix history for known issue 11.20

## [1.6.5] - 2026-03-16

### Fixed
- **Non-tmux instance IDs** - Instance IDs for X11 (`x11_N`) and macOS Terminal (`term_N`) now use underscores matching the file naming convention. Previously used colons (`x11:N`) causing filename mismatch — Sentinel couldn't find transaction files, failing open silently. See known issue 11.20
- **Statusline stdin redirect** - Removed `< /dev/null` from statusline command generated by `setup-claude-code`. Claude Code pipes session JSON to stdin; the redirect was eating it, preventing session context resolution (#56)

### Added
- **Subagent Epistemic Assessment spec** - Core architecture for persona decomposition, Brier scoring, and earned autonomy for subagents

### Changed
- **Instance isolation docs** - Updated architecture docs to reflect non-tmux support. CHANGELOG entries for 1.6.2-1.6.5 (were missing)

## [1.6.4] - 2026-03-13

### Added
- **Work type tagging** - `work_type` (code, infra, research, etc.) and `work_context` (greenfield, iteration, investigation, refactor) fields in PREFLIGHT. Scales evidence weights by source relevance
- **Goalless-work discipline nudges** - Sentinel nudges when praxic work happens without active goals
- **Epistemic transaction skill** - Full interactive planning skill for decomposing work into measured transactions

### Fixed
- **MCP audit findings** - 12 Tier 1 tools added, stale metadata cleaned up
- **3 CLI bug fixes** - Various command handler fixes from 1.6.4 release audit

## [1.6.3] - 2026-03-09

### Added
- **unknown-list command** - Browse and filter project unknowns from CLI
- **project-create/init bridge** - `--path` and `--project-id` flags for unified project setup
- **Qdrant rebuild** - `rebuild_qdrant_from_db()` for full Qdrant restoration from SQLite
- **Context-shift awareness** - Sentinel classifies solicited vs unsolicited user prompts

### Fixed
- **Embedding dimension validation** - Runtime check for qwen3-embedding:8b (4096d vs 0.6b 1024d), increased timeout
- **Calibration CWD bias** - PostTestCollector now uses project resolver chain, not CWD

## [1.6.2] - 2026-03-06

### Added
- **qwen3-embedding default** - Upgraded from nomic-embed-text (768d) to qwen3-embedding (1024d, MTEB 64.3)
- **code-embed command** - AST-based API extraction and embedding for semantic code search
- **Phase-weighted calibration** - Holistic calibration with insights loop and actionable feedback
- **Prose evidence collector** - Non-code grounded calibration for writing/documentation work
- **Project.yaml v2.0** - Universal project identity with enrichment fields
- **Bootstrap decisions** - Includes Qdrant-stored decisions in project-bootstrap

### Fixed
- **File permission hardening** - State files use 0o700 dirs, 0o600 files
- **Statusline trust** - Reads authoritative file sources without end_time filter
- **Phase-gated evidence** - Collectors respect noetic/praxic phase boundaries
- **Calibration Goodhart risk** - Removed calibration mechanics from system prompt
- **project-init corruption** - Removed resolver context writes that corrupted multi-project sessions

## [1.6.1] - 2026-03-04

### Added
- **Code quality evidence in grounded calibration** - 8th evidence source: ruff, radon, pyright metrics from session-changed files. Maps violations to epistemic vectors (ruff→clarity/coherence, radon→density/signal, pyright→know/do). Evidence coverage ~38%→~62%
- **docs-assess ignore patterns** - `[tool.empirica.docs-assess]` in pyproject.toml with `ignore_classes` and `ignore_paths` (fnmatch patterns). Fallback `.docsignore` file support. Prevents internal utility classes from polluting coverage metrics
- **API reference documentation** - 4 new API docs (config_profiles, data_infrastructure, context_budget, metrics) and 15+ class entries across existing docs. Coverage 71.8%→84.0%
- **Architecture docs** - Claude Code symbiosis layer documentation (MEMORY.md hot cache, task-goal bridge, session lifecycle hooks). Updated storage architecture with 5th tier
- **Elicitation hooks** (pending CC support) - Hooks for AskUserQuestion (true UQ measurement) and ElicitationResult (auto-log answers as findings/decisions)
- **Tool failure hook** (pending CC support) - Auto-log tool failures as dead-ends

### Fixed
- **Git notes in empty repos** - `postflight-submit` no longer hangs in repos without commits. Added HEAD existence check before git notes operations (#53)
- **Symbiosis hook code quality** - Fixed bare excepts, type annotations, operator type issues, and unicode chars in session-end-postflight, task-completed, and epistemic_summarizer hooks. Refactored format_epistemic_focus complexity (CC 27→13)
- **Grounded calibration coverage** - `UNGROUNDABLE_VECTORS` reduced from {engagement, coherence, density} to {engagement}. Coherence and density now grounded via code quality metrics

### Security
- **flask** ≥3.1.3 (CVE-2026-27205)
- **werkzeug** ≥3.1.6 (CVE-2026-27199)
- **pillow** ≥12.1.1 (CVE-2026-25990)

## [1.6.0] - 2026-03-01

### Added
- **Portable docs-assess** - `docs-assess` now works on any Python project via `ProjectConfig` auto-detection from `pyproject.toml`. Replaces 12+ hardcoded Empirica paths with config-driven references
- **Click CLI detection** - `docs-assess` discovers Click commands alongside existing argparse support. Tested on empirica (argparse, 197 commands) and empirica-outreach (Click, 6 commands)

### Fixed
- **Handler error returns** - `handle_docs_assess` and `handle_docs_explain` returned `None` on error (from `handle_cli_error()`) instead of exit code `1`, causing errors to be silently swallowed as success
- **Inconsistent arg access** - Unified both handlers to use `getattr()` pattern for `project_root` argument

## [1.5.9] - 2026-02-26

### Added
- **Sentinel File-Based Control** - Enable/disable Sentinel via `~/.empirica/sentinel_enabled` file flag, taking priority over `EMPIRICA_SENTINEL_LOOPING` env var. Dynamically settable without session restart
- **Transaction Planning Skill** - `/epistemic-transaction` skill gains interactive `plan-transactions` mode (Steps P1-P5): interview task, explore codebase, decompose into goals, generate YAML transaction plan with estimated vectors, execute

### Fixed
- **Sentinel Bypass** - System prompt contained bare `export EMPIRICA_SENTINEL_LOOPING=false` commands in code blocks. Claudes executed these, disabling Sentinel globally. Replaced with tables and "DO NOT execute" warnings across all templates and system prompts
- **SessionStart Matchers** - `setup-claude-code` generated invalid matchers (`new|fresh` and bare `compact`). Fixed to valid Claude Code values (`startup` and `compact|resume`). Updated all template files
- **Phantom Project ID** - `_get_project_id_from_local_db()` now reads `project.yaml` as authoritative source before falling back to `sessions.db`, preventing self-propagating phantom project IDs
- **Ghost Session Propagation** - Post-compact now detects and recovers from ghost sessions that don't exist in the database (documented as KNOWN_ISSUES 11.19)

### Removed
- **MirrorDriftMonitor** - Removed `empirica/core/drift/` module, `check-drift` CLI command, `check_drift` MCP tool, and all documentation references (-562 lines). Drift detection is handled by the grounded calibration pipeline (postflight → post-test → bayesian updates)

### Changed
- **README** - Removed empirica-crm from ecosystem projects, updated What's New to v1.5.9

## [1.5.8] - 2026-02-25

### Added
- **Semantic Layer Check** - `setup-claude-code` now detects Ollama (+ nomic-embed-text) and Qdrant availability, shows clear setup instructions if missing. Non-blocking — Empirica works without them but loses pattern injection, cross-session memory, and project-search
- **Workspace Context Plugin Hook** - Project-type-aware bootstrap via workspace context plugin hook
- **AST Dependency Graph** - Bootstrap uses AST dependency graph instead of file tree for smarter project context

### Fixed
- **Workspace DB Schema** (#51) - `workspace-init` and `project-list` failed on fresh installs because `global_projects` table DDL was missing. Added `ensure_workspace_schema()` with `CREATE TABLE IF NOT EXISTS` for all workspace tables
- **CLAUDE.md Overwrite** (#50) - `setup-claude-code` now writes Empirica prompt to separate file (`~/.claude/empirica-system-prompt.md`) with `@include` reference instead of overwriting user's CLAUDE.md. Preserves personal instructions, idempotent on re-run
- **Missing global_sessions Table** - Session registration silently skipped on fresh installs, breaking project-switch session continuity. Added schema creation in `ensure_workspace_schema()`
- **Missing entity_artifacts Table** - Entire entity cross-linking feature was non-functional; every artifact-log with `--entity-type` silently failed. Added schema creation
- **SessionStart Matcher** - Documented and fixed matcher bug for `new|fresh` vs `startup` trigger values (11.18)

### Changed
- **Taxonomy** - Added trajectory concept, defined transaction as noetic-praxic loop in documentation

## [1.5.7] - 2026-02-23

### Added
- **Qdrant Lazy Collections** - Collections created on first use instead of eagerly at init; `qdrant-status` and `qdrant-cleanup` commands for inventory and empty collection removal (#49)

### Fixed
- **Test Isolation** - `EMPIRICA_SESSION_DB` elevated to priority 0 in both `get_session_db_path()` and `resolve_session_db_path()`, preventing pytest subprocess tests from polluting the live database
- **Local Projects Table** - `project-switch` auto-populates `local_projects` table when switching to a project not yet registered locally (#48)

### Changed
- **Ref-Docs Coverage** - Updated CLI_ALIASES, ENVIRONMENT_VARIABLES, and MEMORY_MANAGEMENT_COMMANDS docs to cover qdrant commands and `EMPIRICA_SESSION_DB` priority 0 override

## [1.5.6] - 2026-02-22

### Added
- **Entity Scoping** - `--entity-type`, `--entity-id`, `--via` flags on all artifact commands (findings, unknowns, dead-ends, assumptions, decisions, mistakes, sources) for organization/contact/engagement scoping

### Fixed
- **Auto-Derive session_id** - `postflight-submit` and `preflight-submit` now auto-derive session_id from active transaction, matching other transaction commands
- **Postflight Project Resolution** - Uses canonical project resolution instead of CWD fallback that failed for non-CWD projects
- **Entity artifact_source** - Uses `trajectory_path` instead of `sessions.db` path for correct entity artifact sourcing
- **Sentinel INVESTIGATE Gaming** - Blocks gaming via new transaction creation to bypass investigate decisions

### Changed
- **Onboarding Rewrite** - Complete rewrite of `empirica onboard` with current capabilities: transactions, goals, noetic artifacts, dual-track calibration, Sentinel gate, JSON stdin mode
- **Documentation Overhaul** - Updated quickstart, CLI reference, troubleshooting, and end-user docs to current syntax; fixed broken links across 11+ files

## [1.5.5] - 2026-02-21

### Fixed
- **Schema Migration Ordering** (#44) - `CREATE INDEX` on `transaction_id` columns now runs after migrations that add the column, with `column_exists()` guards. Fixes crash on existing databases.
- **Qdrant File-Based Fallback Removed** (#45) - `_get_qdrant_client()` returns `None` when no server available instead of creating incompatible file-based storage. Added None guards to all 36 call sites across 10 modules.
- **project-embed Path Resolution** (#46) - Resolves `sessions.db` from `workspace.db` trajectory_path instead of CWD. Fixes 0-artifact embeddings for non-CWD projects.
- **transaction-adopt Same-Instance** (#44) - Skips file rename when `from_instance == to_instance` to prevent data loss.
- **Instance Isolation: Closed Transactions as Anchors** - Closed transactions persist until next PREFLIGHT, enabling post-compact project resolution after POSTFLIGHT closes the loop.
- **Lessons Storage Fallback** - `lessons/storage.py` now checks for running Qdrant server instead of falling back to file-based storage.

## [1.5.4] - 2026-02-20

### Added
- **Autonomy Calibration Loop** - Sentinel tracks `tool_call_count` per transaction, PREFLIGHT calculates `avg_turns` from past POSTFLIGHTs, nudges at adaptive 1x/1.5x/2x thresholds (informational, not forced)
- **Subagent Governance** - Delegated work counting in SubagentStop (transcript tool_use parsing), pre-spawn budget check in SubagentStart (advisory, fail-open), `maxTurns: 25` default ceiling on all 9 agent types
- **Subagent Transaction Exemption** - Subagents detected via `active_work` file absence bypass Sentinel gates (parent CHECK authorizes spawn)
- **Auto-PREFLIGHT on `project-switch`** - Conservative baseline vectors submitted automatically after project bootstrap
- **Lifecycle Cleanup** - Automatic cleanup of stale `active_work`, `compact_handoff`, and `instance_projects` files at session boundaries
- **Release Pipeline: empirica-mcp** - `release.py` now builds and publishes `empirica-mcp` to PyPI alongside the main package

### Changed
- **install.sh Consolidation** - Remote installer is now a thin wrapper that delegates to `empirica setup-claude-code --force`
- **Release Pipeline** - Added `chocolateyinstall.ps1` and `CANONICAL_CORE.md` version header to automated version sync

### Fixed
- **Stale Transaction Detection** - Uses status-only check (`status != "open"`) instead of time-based eviction that broke overnight sessions
- **Instance Resolution Priority** - `instance_projects` checked first, `active_work` used as fallback only for non-TMUX environments
- **Project Switch via Bash** - Resolves `instance_id` from TTY session file when switching projects
- **Subagent Session Close** - `db.end_session()` now runs unconditionally (fixes #43)

## [1.5.3] - 2026-02-18

### Added
- **`transaction-adopt` Command** - Recover orphaned transactions when session state is lost after crash or compaction
- **`assumption-log` Command** - Log unverified beliefs with confidence and domain scoping (CLI + MCP)
- **`decision-log` Command** - Record choice points with rationale and reversibility (CLI + MCP)
- **Automated Release Script** - `release.py` now covers all version locations: `__init__.py`, plugin.json, install.sh, CLAUDE.md templates, README badge, and more

### Changed
- **Statusline Delta Display** - Replaced per-vector delta figures with single summary symbols (green check, red warning, white delta) to prevent single-line overflow
- **Unified Versioning** - CLAUDE.md system prompt now uses the same version number as the package (no separate prompt versioning)

### Fixed
- **Session Resolver Validation** - Validates session_id against DB to prevent stale post-compact propagation
- **MCP `--transaction-id` Flag** - Removed broken flag that was never wired up; MCP tools now use active transaction resolution
- **Test Isolation** - Tests no longer interfere with live transactions
- **Project Switch** - Handles both `trajectory_path` formats (string and dict)

## [1.5.2] - 2026-02-14

### Added
- **Phase-Aware Calibration** - Separate noetic/praxic calibration tracks with earned autonomy thresholds
- **Know Grounding** - Artifact counts now ground the `know` vector in post-test verification
- **Artifact Lifecycle** - Automatic resolution of stale unknowns and assumptions between transactions
- **Per-Instance Sentinel Toggle** - Each tmux pane can independently enable/disable Sentinel
- **Short ID Goal Matching** - Goals can be referenced by prefix instead of full UUID
- **Stdin Auto-Detect** - `preflight-submit` and `postflight-submit` auto-detect `-` for stdin
- **Sentinel INVESTIGATE Gaming Prevention** - Blocks investigation loops when a new transaction hasn't been opened
- **macOS Qdrant Launchd** - Setup script with 65536 file descriptor limits (#27)

### Fixed
- **macOS Instance Isolation** - TTY resolution bug and hook/resolver asymmetry (#39)
- **Non-Git Projects** - Git operations skip silently instead of erroring (#30)
- **Qdrant Hash Fallback** - Vector dimensions now match configured provider (#34)
- **Project Switch Without TMUX_PANE** - Resolves instance_id from claude_session_id (#36)
- **Session-Authoritative Project ID** - Uses sessions.db as authoritative source
- **Sentinel CLI Whitelist** - Added missing command aliases

## [1.5.1] - 2026-02-13

### Added
- **Instance Isolation Docs** - Reorganized into use-case-specific guides:
  - `CLAUDE_CODE.md` - Hook input structure, automatic sessions
  - `MCP_AND_CLI.md` - TTY-based isolation for non-Claude-Code users
  - `ARCHITECTURE.md` - File taxonomy, resolution chains
  - Container guidance for automated workflows

### Fixed
- **Windows Compatibility** - Platform detection for file locking (PR #32)
- **Windows Unicode** - safe_print() wrapper for cp1252 console (PR #31)
- **Post-Compact Session Mismatch** - Use transaction's session_id for instance_projects
- **Instance Isolation Resilience** - Works when claude_session_id unavailable via Bash

### Closed
- Issue #28: Sentinel multi-window race condition (fixed by instance isolation)
- Issue #29: goals-create wrong DB after compact (fixed by unified resolver)

## [1.5.0] - 2026-01-31

### Added
- **Transaction-Session Continuity** - `read_active_transaction_full()` returns complete transaction data:
  - Session ID from PREFLIGHT is preserved across compaction boundaries
  - POSTFLIGHT auto-resolves session_id from transaction file, preventing stale summary errors

- **Shared Project Resolver** - Canonical `lib/project_resolver.py` for hooks:
  - All hooks now use single source of truth for project resolution
  - Priority chain: `active_work_{claude_session_id}` → `instance_projects/{instance_id}` → NO CWD fallback
  - Eliminates ~120 lines of duplicate resolution logic across sentinel, pre-compact, post-compact hooks

- **Context Budget Manager Events** - Bus integration for memory pressure:
  - `MEMORY_PRESSURE`, `CONTEXT_EVICTED`, `CONTEXT_INJECTED`, `PAGE_FAULT` events
  - Published to EpistemicBus for observer notification

### Changed
- **Sentinel Messages** - Opaque confidence feedback:
  - Blocking messages no longer reveal threshold values or current vectors
  - Prevents AI from gaming the gate by targeting specific numbers

- **Safe Pipe Targets** - Extended read-only whitelist:
  - Added `jq` to SAFE_PIPE_TARGETS for JSON processing during investigation

### Fixed
- **Project ID Consistency** - Session-authoritative project linkage:
  - Both `store_vectors()` and sentinel now use session's `project_id` (UUID) as source
  - Eliminates mismatch when PREFLIGHT stored hash but sentinel computed different hash
  - Fixes "Project context changed" false positive when Claude navigates directories

- **MCP Server Project Resolution** - Session-aware CLI routing:
  - `route_to_cli()` now resolves project path from `session_id` before falling back to CWD
  - Fixes "Project not found" errors when MCP runs from different directory than Claude
  - Noetic artifact logging (finding-log, unknown-log) now finds correct project DB

- **Unified Context Resolver** - Centralized session/transaction/project resolution:
  - Added `get_active_context()` and `update_active_context()` to session_resolver.py
  - Single source of truth for claude_session_id, empirica_session_id, transaction_id, project_path
  - PREFLIGHT now uses unified resolver to update context atomically
  - Sentinel prioritizes transaction file's session_id (survives compaction boundaries)
  - Fixes "loop closed" false positive when transactions span sessions

### Added (continued)
- **Epistemic Transactions** - First-class measurement windows with `transaction_id`:
  - PREFLIGHT→POSTFLIGHT cycles are now discrete measurement transactions
  - Multiple goals can exist within one transaction; one goal can span multiple transactions
  - Transaction boundaries defined by coherence of changes, not by goal boundaries
  - Adds `transaction_id` column to epistemic assessments for precise delta tracking

- **Ecosystem Topology** - Declarative project dependency graph:
  - `ecosystem.yaml` manifest at workspace root (32 projects, 18 dependency edges)
  - `EcosystemGraph` loader with transitive downstream/upstream traversal, impact analysis, validation
  - `empirica ecosystem-check` CLI with 5 modes: summary, file impact, project deps, role/tag filter, validate
  - `workspace-map` enriched with ecosystem role, type, and dependency data per repo

- **Multi-Agent Orchestration** - Parallel investigation with epistemic lineage:
  - `AttentionBudget` for parallel agent token allocation and monitoring
  - Agent generator with persona-derived Claude Code agents
  - `SubagentStart`/`SubagentStop` lifecycle hooks for epistemic lineage tracking
  - `parent_session_id` schema for sub-agent session hierarchy
  - No-match decomposition and emerged persona promotion

- **Blindspot Detection** - Epistemic gap identification:
  - Wired into CHECK phase for automatic blind spot surfacing
  - Integrated into MCP server tools

- **Epistemic Tool Router** - Vector-aware skill suggestion:
  - Routes to appropriate tools based on current epistemic state vectors
  - Integrated into MCP `skill_suggest` tool

- **On/Off Toggle** - On-the-record vs off-the-record tracking:
  - `/empirica on|off|status` command for Claude Code plugin
  - Controls sentinel enforcement and epistemic tracking

- **Eidetic Rehydration** - Full Qdrant restore via `project-embed`:
  - Rebuilds eidetic memory from cold storage to search layer

- **Auto-Init Sessions** - `--auto-init` flag on `session-create`:
  - Automatically initializes project if not yet tracked (closes #25)

- **Collaborator Config Sync** - `empirica-collab-sync.sh` script:
  - Syncs breadcrumbs, calibration, and plugin config between collaborators

### Changed
- **Schema Consolidation** - `session_*` tables consolidated into `project_*` as canonical source
- **Sentinel Path Resolution** - Refactored to use canonical `path_resolver` instead of custom logic
- **System Prompts v1.5.0** - CANONICAL_CORE and all model deltas updated:
  - Dual-track calibration (self-referential + grounded verification)
  - Post-test evidence collection triggers automatically on POSTFLIGHT
  - Trajectory tracking across transactions
- **Dynamic Calibration** - Sentinel now uses per-session bias corrections from `.breadcrumbs.yaml`
- **Vocabulary Taxonomy** - Formalized Empirica concept reference and taxonomy in SKILL.md v2.0.0

### Fixed
- **Sentinel Gate Failures** - Dynamic calibration + INVESTIGATE default when gate computation fails
- **Sentinel Loop Enforcement** - POSTFLIGHT now properly closes epistemic loops; warns on unclosed loops during project switch
- **Race Conditions** - Atomic writes with IMMEDIATE transaction isolation and single sentinel connection
- **Sub-Agent Session Hijacking** - Statusline filters active session by `ai_id`
- **Pre-Compact Branch Divergence** - Replaced auto-commit with `git stash` to prevent branch divergence
- **Goal Project Resolution** - `project_id` correctly resolved from session when saving goals
- **Agent Aggregate Merge** - Corrected kwarg name in agent merge call
- **Project Init Idempotency** - Prevents orphaned findings on re-initialization
- **Session Instance Isolation** - Respects `instance_id` in auto-close for multi-tmux-pane support
- **Finding Deduplication** - Deduplicates on insert; archives stale plans on session init
- **PREFLIGHT Pattern Retrieval** - Falls back to reasoning when Qdrant unavailable
- **Migration Safety** - Skips migration 021 if engagements table missing; adds client_projects to valid tables

### Security
- **Tiered Sentinel Permissions** - Replaced blanket `empirica` CLI whitelist with role-based permission tiers (read-only, write, admin)

## [1.4.2] - 2026-01-25

### Added
- **MCP Multi-Project Support** - MCP server now supports explicit workspace configuration:
  - `--workspace` argument sets project root for multi-project environments
  - Auto-detects from git root if `.empirica/` exists
  - Fallback to common development paths (`~/empirical-ai/empirica`, `~/empirica`)
  - Fixes sessions being created in global `~/.empirica/` instead of project `.empirica/`

### Fixed
- **Sentinel Gate: Empirica CLI** - Allow `empirica` CLI commands with heredocs (stdin JSON input)
- **Sentinel Gate: Stderr Redirects** - Allow safe stderr redirects (`2>/dev/null`, `2>&1`) while still blocking file writes

### Changed
- **Docs Clarification** - Claude Code users don't need MCP server; hooks provide full functionality
- **MCP Workspace Configuration** - Added section to CLAUDE_CODE_SETUP.md for multi-project setup

## [1.4.1] - 2026-01-23

### Added
- **Sentinel Safe Pipe Chains** - Noetic firewall now allows piped commands to safe read-only targets (head, tail, wc, grep, sort, etc.) while blocking dangerous pipes
- **Anti-Gaming Mitigations** - Sentinel detects rushed PREFLIGHT→CHECK transitions (<30s) without investigation evidence
- **Complete Plugin Installer** - One-line curl install for Claude Code integration with all components (hooks, statusline, CLAUDE.md, MCP server)

### Changed
- **Calibration Update** - 2496 observations, updated bias corrections (completion: +0.75, know: +0.17, uncertainty: -0.11)
- **Qdrant Optional** - Memory/semantic search features gracefully handle missing Qdrant; core epistemic transaction workflow uses SQLite only
- **MCP Tool Mappings** - Added missing tools (session_snapshot, goals_ready, goals_claim, investigate, vision_analyze, edit_with_confidence)
- **MCP Output Limiting** - Responses capped at 30K characters to prevent context overflow

### Fixed
- **Dual Session Creation** - Fixed orphaned plugin cache causing SessionStart hooks to run twice
- **Sentinel Messages** - Improved denial messages with specific vector values and guidance
- **Auto-Proceed CHECK** - High-confidence PREFLIGHT (know≥0.70, unc≤0.35) now auto-proceeds without explicit CHECK

## [1.4.0] - 2026-01-21

### Added
- **CHECK Snapshot Capture & Calibration Report** - New `calibration-report` command analyzes epistemic assessment patterns:
  ```bash
  empirica calibration-report --session-id <ID>
  ```
  - Captures epistemic state at CHECK gates for calibration analysis
  - Shows vector trajectories, bias corrections, and drift patterns
  - Enables data-driven calibration improvements

- **Query Blockers Command** - Surface goal-linked unknowns blocking progress:
  ```bash
  empirica query blockers --session-id <ID>
  ```
  - Shows unknowns linked to specific goals
  - Helps identify what's preventing goal completion

- **Statusline Project-Wide Unknowns** - Enhanced statusline shows:
  - Project-wide unknowns with goal-linked blockers
  - Instance-specific active_session files for tmux isolation
  - Upward search for `.empirica/` like git does for `.git/`

- **docs-assess Enhancements** - New flags for documentation assessment:
  - `--check-docstrings` - Check Python docstring coverage
  - `--turtle` - Spawn parallel assessment agents

- **Search-First Bootstrap Architecture** - Improved project-bootstrap:
  - Adaptive limits based on content availability
  - Eidetic and episodic memory in unified search
  - 'focused' mode (eidetic + episodic) is now the default

### Changed
- **Sentinel CHECK Age Expiry** - Now opt-in (not default). High-stakes environments can enable via flags
- **goals-list Refactoring** - Works without `--session-id`:
  - No filters: shows all active goals
  - `--session-id`: filter by session
  - `--ai-id`: filter by AI
  - `--completed`: show completed goals
  - Removed redundant `goals-list-all` command
- **Architecture Cleanup**:
  - Extracted earned autonomy system to separate project
  - Extracted MetricsRepository from session_database.py
  - Removed over-engineered noetic_eidetic module

### Fixed
- **Partial Session ID Resolution** - Workflow commands (preflight, check, postflight) now resolve partial UUIDs before database writes
- **Sentinel Timestamp Parsing** - Fixed bug causing CHECK gate failures
- **Statusline tmux Cross-Pane Bleeding** - Instance-specific active_session files prevent cross-pane contamination
- **Storage Dimension Hardcoding** - Now uses core embeddings provider instead of hardcoded 384-dim
- **assess-directory** - Excludes `__init__.py` files by default
- **Test Compatibility** - Updated tests for flat vector format

## [1.3.0] - 2026-01-09

### Added
- **Multi-Agent Epistemic Investigation** - Spawn parallel investigation agents with different personas to explore codebase corners:
  ```bash
  empirica agent-spawn --session-id <ID> --task "..." --turtle
  ```
  Features:
  - Automatic persona selection with `--turtle` flag
  - Parallel branch execution with POSTFLIGHT aggregation
  - Findings/unknowns automatically logged to parent session

- **Onboarding Projects** - Two complete mini-projects for learning Empirica workflows:
  - `api-explorer/` - Discovery exercise with intentionally incomplete API docs
  - `refactor-decision/` - Decision-making exercise with multiple valid approaches
  - Each includes WALKTHROUGH.md and SOLUTION.md for guided learning

### Changed
- **Documentation Accuracy Audit** - Comprehensive updates via multi-agent investigation:
  - DATABASE_SCHEMA_UNIFIED.md: Updated from 19 to 31 tables (added Session Breadcrumbs, Lessons System, Infrastructure sections)
  - MCP_SERVER_REFERENCE.md: Updated tool count from 40 to 57 tools
  - Added cross-references between Sentinel, epistemic transactions, and Noetic/Praxic docs
  - Added navigation table to CONFIGURATION_REFERENCE.md for end-users
  - Added cross-references to storage architecture and Qdrant integration docs

### Fixed
- **Version Consistency** - Synchronized version numbers across all package files:
  - pyproject.toml, empirica/__init__.py, empirica-mcp/pyproject.toml, chocolatey/empirica.nuspec

## [1.2.4] - 2026-01-06

### Added
- **project-switch Command** - New command for AI agents to switch between projects with clear context banner and automatic bootstrap loading.
  ```bash
  empirica project-switch <project-name-or-id>
  ```
  Features:
  - Resolves projects by name (case-insensitive) or UUID
  - Shows "you are here" context banner with project details
  - Automatically runs project-bootstrap for context loading
  - Displays project status (sessions, flow state, health)
  - Shows next steps (session-create, goals-ready)
  - JSON output support for programmatic use

### Fixed

1. **check-submit Vector Format Handling** - Added robust vector normalization to handle multiple input formats:
   - Flat dictionary: `{engagement: 0.85, know: 0.75, ...}`
   - Structured dictionary: `{foundation: {know, do, context}, comprehension: {...}, execution: {...}}`
   - Wrapped dictionary: `{vectors: {...}}`
   - JSON string inputs (AI-first mode)
   
   Fixes "Vectors must be a dictionary" errors when using structured transaction format.
   
2. **agent-spawn Persona Schema Validation** - Fixed validation errors for persona records:
   - PersonaManager.load_persona() now normalizes public_key to valid Ed25519 format (64 hex chars)
   - Auto-fills missing focus_domains with `['general']` for backward compatibility
   - Default persona in epistemic_agent.py now includes focus_domains
   
   Fixes "public_key 'scout_key_placeholder' invalid" and "focus_domains is required property" errors.
   
3. **Findings/Unknowns/Dead-ends Duplication** - Fixed duplicate breadcrumbs in project-bootstrap output:
   - Changed `UNION ALL` to `UNION` in 8 queries across breadcrumbs.py (get_project_findings, get_project_unknowns, get_project_dead_ends)
   - When scope='both', findings were written to both session_findings and project_findings tables
   - UNION automatically deduplicates while preserving dual-scope architecture

### Changed
- docs/PROJECT_SWITCHING_FOR_AIS.md: Updated status from "CRITICAL" to "IMPLEMENTED" with completed checklist items

### Tests
- Added 4 new tests for project-switch command (all passing)
- Total: 281 tests passing

## [1.2.3] - 2026-01-02

### Added
- **Epistemic Release Agent** (`empirica release-ready`) - Pre-release verification command with epistemic principles:
  - Version sync check across pyproject.toml, __init__.py, CLAUDE.md prompt version
  - Architecture turtle assessment on core/, cli/, data/ directories
  - PyPI package verification for empirica and empirica-mcp
  - Privacy/security scan for secrets, credentials, and dev files
  - Documentation completeness check (README, CHANGELOG, docs/)
  - Git status verification (branch, uncommitted changes, unpushed commits)
  - Respects .gitignore patterns - only flags items NOT covered by gitignore
  - Moon phase indicators (🌕🌔🌓🌒🌑) for visual status
  - JSON output for CI/automation (`--output json`)
  - Quick mode (`--quick`) to skip architecture assessment

### Fixed
- **Issue Resolution Bug** - `issue-resolve` command was filtering by session_id, preventing resolution of issues from different sessions. Removed session_id constraint from WHERE clause.
- **Goal Completion Bug** - `goals-complete` command returned success but never updated goal status in database. Added missing UPDATE statement to set status='completed'.
- **Ollama Auto-Detection** - Embeddings now auto-detect Ollama availability and use semantic embeddings when available, falling back to local hash when not.
- **Sentinel Auto-Enable** - Sentinel now auto-enables with default epistemic evaluator on module load, appearing in transaction responses.

### Changed
- Added `.beads/` and `*.pem` to .gitignore for security
- Reorganized .gitignore with "Security-sensitive files" section

## [1.1.3] - 2025-12-29

### Fixed
- **Flow State Display Slice Error** - Fixed TypeError in project-bootstrap command where flow_data was incorrectly treated as a list when it's actually a dictionary. Changed to properly access flow_metrics['flow_scores']. This was causing "slice(None, 5, None)" error messages in bootstrap output.
- **Missing Flow Metrics Components** - Added 'components' and 'recommendations' fields to flow metrics data structure. Components now show weighted breakdown of flow score factors (engagement, capability, clarity, etc.), and recommendations are generated from identify_flow_blockers().

### Added
- **Auto-Capture Logging Hooks** - Implemented true automatic error capture via Python's logging system:
  - Added `AutoCaptureLoggingHandler` class that hooks into logging.ERROR and logging.CRITICAL
  - Added `install_auto_capture_hooks()` function that installs both logging.Handler and sys.excepthook
  - Integrated into session creation - errors are now captured automatically during CLI execution
  - Captures context (logger name, module, function, line number) for better debugging
  - Non-blocking design - capture errors don't break the application
- Auto-capture now truly "auto" - no explicit calls needed, errors logged anywhere in codebase are captured

### Verified
- JSON output working correctly for project-bootstrap and session-snapshot commands
- Cross-project isolation confirmed with 15 projects
- Dynamic context loading via --depth parameter (minimal/moderate/full/auto)
- Session-optional commands working as documented
- Learning delta calculation accurate in session snapshots

## [1.1.2] - 2025-12-29

### Fixed
- **CRITICAL: Schema/API Mismatch in Epistemic Artifacts** - BreadcrumbRepository methods (log_finding, log_unknown, log_dead_end) expected schema columns that were missing from database definitions:
  - Added `subject TEXT` to project_findings table
  - Added `impact REAL DEFAULT 0.5` to project_findings table
  - Added `subject TEXT` to project_unknowns table
  - Added `impact REAL DEFAULT 0.5` to project_unknowns table
  - Added `subject TEXT` to project_dead_ends table
  - Added `impact REAL DEFAULT 0.5` to project_dead_ends table
- Impact: Users following system prompt documentation would get immediate SQLite errors when trying to use epistemic artifact tracking
- Testing: Verified with fresh project initialization - all epistemic tracking APIs now work correctly
- This fix enables proper meta-tracking of complex multi-channel projects (e.g., outreach campaigns)

## [1.1.1] - 2025-12-29

### Fixed
- **CRITICAL: CHECK GATE confidence threshold bug** - The CHECK command was ignoring explicit confidence values provided by AI agents and instead calculating confidence from uncertainty vectors (1.0 - uncertainty). This prevented the proper enforcement of the ≥0.70 confidence threshold for the epistemic transaction gate. Fixed by:
  - Extracting `explicit_confidence` from CHECK input config
  - Using explicit confidence in decision logic when provided
  - Making proceed/investigate decision based on confidence ≥ 0.70 threshold as per system design
  - Keeping drift and unknowns as secondary evidence validation
- **Impact**: All users now have a properly functioning CHECK GATE that respects stated confidence while validating against evidence

## [1.1.0] - 2025-12-28

### Added
- **Version 1.1.0 Release** - Fixed version mismatch issue where build artifacts contained old version
- **Build process improvement** - Added step to clean build/ and dist/ directories before building
- **Version consistency** - Updated all documentation and configuration files to reflect 1.1.0

## [1.0.6] - 2025-12-27

### Added
- **Epistemic Vector-Based Functional Self-Awareness Framework** - Updated CLI tagline to better reflect core focus
- **Documentation organization** - Moved development docs to archive, organized guides and reference docs
- **Version alignment** - Updated version across all documentation files

## [1.0.5] - 2025-12-22

### Added
- **workspace-overview command** - Epistemic project management dashboard
  - Shows epistemic health of all projects in workspace
  - Health scoring algorithm: `(know * 0.6) + ((1 - uncertainty) * 0.4) - (dead_end_ratio * 0.2)`
  - Color-coded health tiers: 🟢 high (≥0.7), 🟡 medium (0.5-0.7), 🔴 low (<0.5)
  - Sorting options: activity, knowledge, uncertainty, name
  - Filtering by project status: active, inactive, complete
  - JSON and dashboard output formats
  
- **workspace-map command** - Git repository discovery
  - Scans parent directory for git repositories
  - Shows which repos are tracked in Empirica
  - Displays epistemic health metrics for tracked projects
  - Suggests commands to track untracked repositories
  - Enables workspace-wide epistemic visibility

### Database
- `get_workspace_overview()` - Aggregates epistemic state across all projects
- `_get_workspace_stats()` - Calculates workspace-level statistics
- Health metrics include: know, uncertainty, findings, unknowns, dead ends

### Dogfooding
- Successfully used Empirica's full epistemic transaction workflow to build these features
- PREFLIGHT → CHECK → POSTFLIGHT assessments captured
- Learning deltas: know +0.13, completion +0.75, uncertainty -0.20
- BEADS integration tested with 3 issues tracked and closed

---

## [1.0.4] - 2025-12-22

### Added
- **Improved goals-list UX** - Shows helpful preview of 5 most recent goals when no session ID provided
- Preview includes goal ID, objective, session ID, completion percentage, and progress
- Better guidance for creating sessions and querying goals properly

### Changed
- **goals-list** command now provides more helpful error messages and previews instead of failing silently
- Goal/subtask query workflow improved with contextual hints

### Fixed
- Goal completion command now uses correct repository methods
- Project embed command properly handles goal/subtask metadata

### Refactored
- Moved `forgejo-plugin-empirica/` (125MB) to separate `empirica-dashboards` repo
- Moved `slides/` (72MB) to separate `empirica-web` repo  
- Moved `archive/` folder to `empirica-web` repo
- Reduced main package size by ~200MB for cleaner distribution

---

## [1.0.3] - 2025-12-19

### Added
- **`empirica project-init` command** - Interactive onboarding for new repositories
- **Per-project SEMANTIC_INDEX.yaml** - Each repo can have its own semantic documentation index
- **Project-level BEADS defaults** - Configure BEADS behavior per-project
- **CLI hints for BEADS** - Helpful tips after goal creation
- **Better error messages** - Install instructions when BEADS CLI not found
- **Configuration examples** - Added docs/examples/project.yaml.example

### Fixed
- **Database fragmentation (AI Amnesia)** - MCP server now uses repo-local database
- **refdoc-add UnboundLocalError** - Fixed variable usage before assignment
- **MCP server postflight regression** - Added missing resolve_session_id import
- **goals-ready schema bug** - Fixed vectors_json → individual columns
- **Project auto-detection** - Made --project-id optional with git remote URL auto-detection

### Changed
- **Project-session linking** - Added explicit --project-id flag to session-create
- **Project bootstrap** - Now auto-detects project from git remote
- **Documentation organization** - Moved session summaries to docs/development/

### Investigated
- **BEADS default behavior** - Kept opt-in (matches industry standards: Git LFS, npm, Python)
- Evidence: 5 major tools analyzed, high confidence decision (know=0.9, uncertainty=0.15)


## [1.0.0] - 2025-12-18

### Summary
First stable release of Empirica - genuine AI epistemic self-assessment framework.

### Added
- **MCO (Model-Centric Operations)**: Persona-aware configuration system
  - AI model profiles with bias corrections
  - Persona definitions (implementer, architect, researcher)
  - Cascade style configurations
- **Epistemic Transaction Workflow**: Complete epistemic assessment framework
  - PREFLIGHT: Initial epistemic state assessment
  - CHECK: Decision gate (proceed vs investigate)
  - POSTFLIGHT: Learning measurement and calibration
- **Unified Storage**: GitEnhancedReflexLogger for atomic writes
  - SQLite reflexes table integration
  - Git notes synchronization
  - JSON checkpoint export
- **Session Management**: Fast session create/resume
  - 97.5% token reduction via checkpoint loading
  - Uncertainty-driven bootstrap (scales with AI uncertainty)
- **Project Bootstrap**: Dynamic context loading
  - Recent findings, unknowns, mistakes
  - Dead ends (avoid repeated failures)
  - Qdrant semantic search integration
- **Multi-AI Coordination**: Epistemic handoffs between agents
- **CLI Commands**:
  - `empirica session-create` - Start new session
  - `empirica preflight-submit` - Submit initial assessment
  - `empirica check` - Decision gate
  - `empirica postflight-submit` - Submit final assessment
  - `empirica checkpoint-load` - Resume session
  - `empirica project-bootstrap` - Load project context
- **MCP Server**: Full integration with Claude Code and other MCP clients
- **Documentation**: Comprehensive production docs
  - Installation guides (all platforms)
  - Quickstart tutorials
  - Architecture documentation
  - API reference

### Changed
- Centralized decision logic in `decision_utils.py`
- Removed heuristic drift detection (replaced with epistemic pattern analysis)
- Cleaned documentation structure (removed future visions from public repo)

### Fixed
- Session ID mismatch in goal tracking
- Bootstrap goal progress tracking
- JSON output format in project-bootstrap
- MCP server configuration

### Security
- API key handling in config validation
- Checkpoint signature verification
- Git notes integrity checks

## Version Guidelines

- **MAJOR** (x.0.0): Breaking changes, incompatible API changes
- **MINOR** (1.x.0): New features, backwards-compatible
- **PATCH** (1.0.x): Bug fixes, backwards-compatible

## Links

- [GitHub Repository](https://github.com/EmpiricaAI/empirica)
- [Documentation](https://github.com/EmpiricaAI/empirica/tree/main/docs)
- [Issue Tracker](https://github.com/EmpiricaAI/empirica/issues)
