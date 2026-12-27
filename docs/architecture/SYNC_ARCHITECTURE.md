# Empirica Sync Architecture

How epistemic data moves between devices and clones. **SQLite is the working store. Git notes are the replicated mirror.** Qdrant is derived.

---

## The model

| Layer | Role | Where | Replicated |
|-------|------|-------|------------|
| SQLite (`.empirica/sessions/sessions.db`) | Working store: every verb reads and writes it | Local, gitignored | No |
| Git notes (`refs/notes/...`) | Replicated mirror of the artifacts | In the repo's object store | Yes, by `sync-push` / `sync-pull` |
| Qdrant | Semantic search over artifacts | Derived | Rebuilt from SQLite, not synced |

A clone of the repo has no `.empirica/`, so on its own it has none of the epistemic state. The notes carry it, and `rebuild` restores SQLite from them.

**What the notes do not carry.** Calibration rows (`grounded_beliefs`, `grounded_verifications`, `calibration_trajectory`) live only in SQLite and have no note to restore from. `.breadcrumbs.yaml` is a generated export of calibration for session-start injection; this repo gitignores it. Identity keys and credentials are device-local.

### Write path

A `*-log` verb (`finding-log`, `unknown-log`, `deadend-log`, `mistake-log`, `assumption-log`, `decision-log`, `source-add`) writes the SQLite row and the matching git note. Goals, tasks, handoffs, session-phase vectors, checkpoints and mailbox messages have notes of their own. Embedding into Qdrant happens when it is available. The note is the copy that travels.

### Note layout

Notes live under refs of their own. Most types get one ref per artifact; a few (`checkpoints`, `receipts`) are a single ref whose notes hang off commits:

```
refs/notes/empirica/<type>/<id>                        findings, unknowns, dead_ends, mistakes,
                                                       assumptions, decisions, goals, tasks, sources, ...
refs/notes/empirica/cascades/<session>/<id>
refs/notes/empirica/session/<session>/<PHASE>/<round>  PREFLIGHT / CHECK / POSTFLIGHT vectors
refs/notes/breadcrumbs
refs/notes/empirica-precompact
refs/notes/empirica-archive/<type>/<id>                local only, see below
```

The live set is whatever the repo holds; list it rather than trusting a doc:

```bash
git for-each-ref refs/notes --format='%(refname)'
```

**Archive refs are never pushed.** When `delete-artifacts` or note reconciliation removes an artifact from the active graph, the note moves from `refs/notes/empirica/<type>/<id>` to `refs/notes/empirica-archive/<type>/<id>`, so the journey is kept locally. Resolutions of kept artifacts are stamped into their notes. The push refspecs cover `refs/notes/empirica/*`, `refs/notes/breadcrumbs` and `refs/notes/empirica-precompact`; the archive namespace matches none of them.

---

## Verbs

| Verb | Does |
|------|------|
| `sync-config [key] [value]` | Show or set sync settings. Keys: `enabled`, `remote`, `notes_remote`, `code_remote`, `auto_push_on`, `visibility`, `provider` |
| `sync-push [--remote R] [--dry-run] [--force]` | Push the note namespaces above to the notes remote |
| `sync-pull [--remote R] [--rebuild] [--force]` | Fetch the same namespaces; `--rebuild` then restores SQLite from the notes |
| `sync-status [--remote R] [--local]` | Local note counts, the destinations, and whether the notes actually replicate. `--local` skips the network call |
| `rebuild [--from-notes] [--qdrant] [--qdrant-only] [--reflexes-only [--apply]]` | Restore SQLite from notes, or re-embed Qdrant, or restore reflex rows |
| `doctor --reconcile-notes [--apply]` | Repair notes/SQLite divergence: archive notes whose artifact SQLite deleted, stamp the resolutions SQLite recorded (findings, unknowns, decisions, assumptions) and the invalidations it recorded (dead ends, mistakes). Plan only without `--apply` |

There is no workspace-level sync verb. `workspace-overview` lists projects, and each project syncs with its own `sync-push` / `sync-pull`.

---

## Where notes go

**No remote has a default.** `remote`, `notes_remote` and `code_remote` are unset until a person sets them, and every verb refuses rather than guesses. A wrong guess about a remote is a publication decision made by a default: with `origin` pointing at a public GitHub repo one default published, and with no `origin` another synced nowhere, and neither said which case it was.

- **Notes destination** resolves as: `--remote` flag, then `notes_remote`, then `remote`. If none is set, `sync-push` and `sync-pull` refuse, name the git remotes the repo does have, and print the command to choose one.
- **Code destination** is `code_remote`, used only for the opt-in auto-push below. Unset means refuse.
- **Public hosts are refused for notes.** `sync-push` refuses a remote whose URL is GitHub, GitLab or Bitbucket unless `--force` is given, because notes carry findings, mistakes and mesh messages. `sync-pull` does not apply this check.
- **`auto_push_on`** accepts only `postflight`. When set, a POSTFLIGHT pushes code to `code_remote`, refuses on a dirty tree, and reports whether the remote ref equals local HEAD afterwards. `session_end` is rejected by name because a trigger that fires on a crash fires when state is least trustworthy.

```bash
empirica sync-config                         # show config, destinations, available git remotes
empirica sync-config notes_remote <remote>   # where notes go
empirica sync-config code_remote <remote>    # where code goes, if you opt in
empirica sync-config auto_push_on postflight # opt in; empty is off
```

Settings live under `sync:` in `.empirica/config.yaml`.

### Private notes for a public repo

If the code repo is public, push notes to a different, private remote:

```bash
git remote add notes-private git@host:you/project-notes-private.git
empirica sync-config notes_remote notes-private
empirica sync-push            # notes go to notes-private; code still goes where you push it
```

On a second machine: clone the code repo, add the same remote, set `notes_remote`, then `empirica sync-pull --rebuild`, and check with `empirica sync-status`.

---

## What a push and a pull do

`sync-push` runs `git push <remote>` once per namespace: `refs/notes/empirica/*`, `refs/notes/empirica-details/*`, `refs/notes/breadcrumbs`, `refs/notes/empirica-precompact`. `sync-pull` fetches the same four, and `profile-sync` uses the same functions. They are ordinary git refspecs, so conflicts and non-fast-forward rejections are git's.

**Exit code is not replication.** A refspec that matches nothing exits 0 and pushes nothing. After a push, the verb counts the note refs on the remote and reports `replicated`, `partial` or `not_replicating` from whether the remote moved. `sync-status` makes the same comparison on request: local note refs against `git ls-remote <remote> 'refs/notes/*'`, reported as `replicated`, `behind`, `not_replicating`, `nothing_to_replicate` or `unknown` (remote unreachable). A configured remote does not mean the notes are there, and the status says which it is.

Both counts leave out `refs/notes/empirica-archive/*` (the local count and the `ls-remote` count), because no push carries it. Before 1.14.9 the local count included the archive refs, so a repo with archived notes read `behind` or `partial` permanently even when everything pushable had been pushed.

---

## Rebuild

`rebuild` (the same as `rebuild --from-notes`, and what `sync-pull --rebuild` runs) restores from the notes:

- findings, unknowns (including resolved), dead-ends and mistakes;
- goals, with their lifecycle state (status, completion time and reason, archive) when the goal's note carries it;
- stub `projects` and `sessions` rows the restored artifacts need as foreign keys, and stub goals for goal ids the artifacts reference but no note holds.

Artifacts come back under their own ids and creation times, with a resolved finding's kind and time. A goal note is restamped with the goal's state (and the lifecycle details that have no column: abandon reason and time, activation time, reopen history, completed reason) on every transition (`goals-complete`, `-archive`, `-reopen`, `-activate`, abandon); a note nobody restamped carries no status, so its goal rebuilds as `in_progress` marked `status_unknown`, and `doctor --reconcile-notes --apply` stamps the current SQLite state onto such notes (it also covers the bulk `goals-prune` and `resolve-artifacts` paths, which close goals without restamping).

It also restores decisions, assumptions, sources, a goal's tasks, the links between artifacts, falsifiers and lessons. It does not read the handoff or message notes, and calibration tables and reflex rows are not restored, except by the next mode.

**What an entry's own note does not hold has notes of its own.** The logging commands write each entry's text and state to its own note. The rest was only in SQLite: description, impact, subject, domain, origin (`epistemic_source`), transaction, entity, references, and in older notes often how the entry was closed. POSTFLIGHT writes it, whichever command put it there, to `refs/notes/empirica-details/<writer>/<first two characters of the id>`. A finding, unknown, dead end, mistake, decision or assumption that has no note of its own (findings recorded from a subagent's work, and what `log-artifacts` stored before 2026-09) travels there whole. Left out are entries of another practice, archived ones, and copies that say the same as another entry.

The writer is the one the visibility notes use, and each checkout pushes only its own part, so two machines never write the same note. They are outside `refs/notes/empirica/` because an older Empirica pushes and pulls everything under that. Every field carries the time it was said, and the latest wins field by field, by the clocks of the machines. The store keeps in its table `noted_fields` which version of each field it holds, so:

- only a field changed here since is written as new, and clearing one counts as a change. It is dated when `update-artifacts` or the API changed it, otherwise at the POSTFLIGHT that finds it;
- a field another machine changed later is taken at the next rebuild;
- a value the rebuild had to fill in, because nothing was noted, is remembered as not said and is never written;
- how an entry was closed is one field with the date of the closing. The entry's own note says it too, and an older Empirica writes it only there, so a rebuild takes the later of the two, also for an entry that is in the store, and completes an old note that says nothing;
- a store that remembers nothing (the first run, or one an older Empirica rebuilt) cannot date its values: they lose to every change, and among themselves the store in which the entry was logged wins. Two such stores that differ stay different until someone changes the value again;
- a field or kind of entry this version does not know is left as it is.

A rebuild makes no second copy of an entry that is in the store, and changes one only where the notes hold something later. It restores two notes with the same text as two entries; only a note without an id is matched by its text. When the detail notes cannot be read, it restores the entries without them, says so, and completes them the next time. Known limits: a due date, a confidence or the status of an assumption that an Empirica before 1.20.8 corrects after this one wrote it is set back when a store is rebuilt from nothing, because its note does not say when; update all checkouts of a practice together. Deleting an entry that has a note of its own is not carried to another machine; an entry that travels whole is marked as deleted, and a row another machine already made of it stays there.

**Visibility comes back from its own notes, when they are written.** They are written by default; `EMPIRICA_VISIBILITY_NOTES=0` turns them off. Each checkout writes only its own namespace, `empirica/visibility/<writer>/<first two characters of the id>`, where the writer id is made once per checkout and kept in `.empirica/visibility_writer.json` (two clones on one host are two writers; renaming the machine changes nothing). Each checkout also keeps a baseline, `.empirica/visibility_baseline.json`: what it last learned the notes say, written by every rebuild and every export. Every shared or public tag is recorded with the time it was set: a tag that matches the baseline keeps the baseline's time (so a tag copied from another writer, a withdrawal included, keeps that writer's time), and only a tag changed here since is stamped now; a tag moved back to `local` is recorded as `local`. A rebuild leaves a row alone when its tag differs from the baseline, because that change was made here and not yet exported. `sync-push` sends only this writer's visibility notes; `sync-pull` fetches the visibility notes into a scratch namespace and takes each only where that is a fast-forward, never its own and never one that is ahead here (a worktree sharing the ref store), so neither is refused. The writer id is bound to its writer file, so moving the checkout keeps it and a copy gets a new one. A rebuild marks itself under way, and an export skips visibility until it finishes; without a baseline file the rebuild falls back to this checkout's own entries. On a tie, a withdrawal wins. The baseline is also the floor: when the notes that can be read say something older than it, or nothing, a note was lost or is damaged, and the rebuild uses the baseline's entry (a checkout that lost both has nothing left to go by). A damaged note costs only itself; `doctor` counts the unreadable ones and names what brings them back. Known limit: entries 1.17.15 and 1.17.16 wrote (opt-in) carry the time they were exported, so a share withdrawn before upgrading can come back once. The rebuild reads every writer's notes and the latest entry per artifact wins; a time that is not finite, or more than a day ahead, counts as oldest. The 1.17.14 flat layout, and the hostname namespace 1.17.15 and 1.17.16 wrote, read as this checkout's older entries: its first export overrides them for shares it has since withdrawn, and never overrides another writer's. A rebuild applies what the notes say, so a tag changed after this machine's last POSTFLIGHT comes back as the notes have it. Lessons keep their sharing policy.

- **`rebuild --qdrant`**: rebuild SQLite from notes first, then re-embed Qdrant.
- **`rebuild --qdrant-only`**: re-embed Qdrant from the current SQLite and skip the notes import. This is the safe resync after direct SQL or bulk changes not yet persisted to notes; the default path would revert them, because notes win.
- **`rebuild --reflexes-only [--apply]`**: restore only the reflex rows (PREFLIGHT, CHECK, POSTFLIGHT vectors) from the session-phase notes, and nothing else. It previews unless `--apply`. Identity is `(session_id, phase, round)`, encoded in the ref name `refs/notes/empirica/session/<session_id>/<PHASE>/<round>`, so an existing row is never replaced and the mode is idempotent. It keeps each note's own timestamp, transaction id and reasoning, and only the vectors the note carries: the rest stay NULL, not 0.5. It skips and counts: sessions with no `sessions` row (named in the output), notes with no vectors, notes that disagree with their ref name, and the all-0.5 phantom CHECK rows that `delete-artifacts` purged on purpose. A ref can hold several notes because the writer reuses `<PHASE>/<round>` across transactions: notes under a ref that is not present are restored, but when the identity is already present the other notes under it are not looked at (`multi_note_refs` counts them).

Because notes are the source for a rebuild, a note that disagrees with SQLite is a pending revert, not a stale copy. That is why gardening writes through to the notes (archive on delete, stamp on resolve or invalidate, and a rebuild re-applies the stamp to the row it re-creates) and why `doctor --reconcile-notes` exists for divergence that predates it.

---

## Not built

- **Workspace orchestration.** A single verb that syncs several projects in dependency order does not exist. Nothing reads a `.empirica-workspace` sync policy.
- **Note signing.** Notes are not cryptographically signed; trust is whatever git transport and remote access control give.
- **Qdrant replication.** Embeddings are rebuilt from SQLite, never synced.
- **Merge policy for concurrent writers.** Pushes and fetches are plain git refspecs; no custom note-merge strategy is applied.

---

## Source files

- `empirica/cli/command_handlers/sync_commands.py` - `sync-*` and `rebuild`, refspecs, replication verdict
- `empirica/core/sync_remotes.py` - remote resolution and the refusal payload
- `empirica/core/auto_push.py` - opt-in code push on POSTFLIGHT
- `empirica/core/canonical/empirica_git/` - one store per artifact type (`finding_store.py`, `unknown_store.py`, `goal_store.py`, ...), `note_lifecycle.py` (archive and stamp), `note_reconcile.py`
- `empirica/core/canonical/reflex_import.py` - `rebuild --reflexes-only`
