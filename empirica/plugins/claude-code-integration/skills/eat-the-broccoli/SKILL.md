---
name: eat-the-broccoli
description: "Use when the user says '/eat-the-broccoli', 'eat the broccoli', 'full quality sweep', 'pre-release audit', 'run the deep tests', or asks to hunt for gaps / membrane misses / stubs / dead code / silent failures / the bugs that pass tests but are still broken. A tiered quality-and-pattern audit: deterministic tooling (lint, types, tests, deps, dead-code, silent-failure) PLUS a learned-pattern hunt for the hard, judgment-requiring failure classes that tools can't catch. Works in any repo or stack. Levels: quick / standard / deep. Scope: changed / module / repo."
version: 2.16.1
---

<!-- Vendored from https://github.com/EmpiricaAI/broccoli — edit upstream, not here. -->
<!-- VENDOR ADAPTATIONS (re-apply on every sync — upstream does not carry them):
     1. this notice
     2. repo-relative links rewritten to absolute upstream URLs — INTEGRATIONS.md
        resolves in the broccoli repo but NOT here, so a plain sync breaks
        `docs-link-check`. That is how the 2026-07-30 sync landed 1 broken link.
     Diff old-vs-new before overwriting; the notice is not the only adaptation. -->

# Eat the Broccoli 🥦

The thorough quality sweep you run before a release, after a refactor, or when
something just *smells* off. Two halves:

1. **Deterministic tooling** — lint, types, tests, dependency CVEs, dead code,
   silent failures. Catches the *known* categories.
2. **The pattern hunt** — a checklist of the *hard* failure classes that pass
   every test and still ship broken: races, stale caches, silent fallbacks,
   null-masking, deploy-staleness. Tools can't catch these; only a trained eye
   plus a *"is this by design?"* check can.

> **Portable by design.** The deterministic half is tool-agnostic — wire in your
> stack's linter / typechecker / scanner. The pattern hunt needs no tooling at
> all; it's a structured way of looking.

---

## Two dials: depth × scope

| Depth | digs into | Scope | covers |
|---|---|---|---|
| **quick** | lint + fast tests + dep-audit | **changed** | the diff vs your base branch |
| **standard** | + dead-code, silent-failure, contract guards, pattern hunt | **module** | one subsystem / path |
| **deep** | + full pattern hunt, docs/contract accuracy, multi-pass | **repo** | everything |

Pick any combination — `quick × changed` is a pre-commit reflex; `deep × repo`
is a pre-release gate. **State the level + scope you chose, and say what you
skipped** — silent truncation reads as "covered everything."

> **Forks & monorepos:** when most of the tree is upstream/vendored, `repo`
> scope drowns in code you don't own. Default to `changed` or your owned
> packages — here the scope dial is load-bearing, not optional.

---

## Phase 1 — Deterministic tooling

Run your stack's equivalent of each. Skip what you don't have; the sweep still
works.

| Dimension | Tools |
|---|---|
| Lint / style | ruff, eslint, golangci-lint, clippy |
| Types | pyright, tsc, mypy, `cargo check` |
| Tests | pytest, jest, go test, cargo test |
| Dependency CVEs | pip-audit, npm audit, cargo-audit |
| Dead code | vulture, ts-prune, cargo-machete |
| Silent failures | bare `except:` / empty `catch {}` / discarded `Result` |
| Contract guards | your CLI / API contract tests |
| **Test freshness** | mutation testing (mutmut, Stryker, cargo-mutants); or grep for assertion-free tests, tautological asserts, and hand-built fixtures whose schema has drifted from the real one |

**On that last row — coverage does not cover it.** Coverage asks *"was this line
executed?"*; test freshness asks *"could this test have failed?"* Those come apart
badly in fast iterative work, because tests written against yesterday's contract
keep passing against today's code and **actively guard the drift**: a green
assertion that the API returns 422 is indistinguishable from a green assertion that
it should. Fixtures are the sharpest edge — a hand-built schema that has fallen
behind the real one makes fixture and code agree with each other and disagree with
production, so the suite is green precisely where it is blind. *If a defect
survives a green suite, the suite is a suspect, not an alibi.*

### Tooling by language

Concrete per-stack tool choices (Python, Rust) live in
[references/stacks.md](https://github.com/EmpiricaAI/broccoli/blob/master/references/stacks.md) — consult it when wiring a stack, not
while hunting. **The pattern hunt below is language-agnostic** and ports verbatim
across any stack.

**Reading silent failures:** a truly-silent swallow (`except: pass`, empty
`catch {}`, `let _ = fallible()`) is the dangerous one. A broad catch that *logs
or re-raises* is often deliberate degradation — flag the **new** ones, and any
with no log and no re-raise, not the absolute count.

---

## Phase 2 — The pattern hunt 🥦 (the part that earns the name)

Tools find known categories. These are the **structural** failures that pass
tests and still ship broken. Each is a place where **broken and by-design look
identical** — so each row carries the disambiguator that tells them apart.

**The one meta-question:** *"This looks intentional — is it actually?"* When you
find a smell, check the intent (a comment, a test, a doc, or ask). When it
resolves to "yes, by design," **record that verdict** (an inline annotation or a
`.broccoli-accept` line — see below) so you don't re-litigate it next sweep.

*Worked example.* You spot a function returning `[]` on a DB timeout
(**fallback-masks-primary**). Check the intent: does it log or raise? It logs
nothing → **❌ broken** — callers can't tell "no rows" from "DB down." If instead
it logged a warning and returned `[]` as a *documented* degraded mode →
**✅ by design**: record it with the reason, move on.

### A. State & timing
| Smell | ✅ by design if | ❌ broken if |
|---|---|---|
| **Race / shared mutable state** — >1 writer to one key/file | single-writer guaranteed, or the key carries the writer's durable id | two writers share a proxy key → last-write-wins clobber |
| **Stale cache** — value resolved once, reused | the value is immutable for that lifetime | it's ephemeral/locational but frozen at init (location, clock, "current X") |
| **Idempotency miss** — a retried / redelivered op | dedup-key / set-semantics make replay harmless | it increments / appends / re-sends on replay |
| **Off-by-one window** — a since/until, threshold, range | inclusive/exclusive matches intent | the event you need lands exactly on the excluded edge |
| **Coupled-lifecycle orphan** — two things that must live/die together | bound, or a reaper cleans orphans | orphans pile up silently (a handle without its resource; a record opened, never closed) |
| **Destroy before record** — a destructive step (delete a file, drop a row, revoke) and the record of why it happened | the record is written first, and the destruction runs only once the record is committed | the thing is destroyed and then the record fails, leaving a gap nobody can explain. A snapshot delete removed the file and then updated the rows; one failed update meant a citation pointing at nothing with no audit entry. *Ask: if the second step fails, what does the next reader find?* |

### B. Failure visibility
| Smell | ✅ by design if | ❌ broken if |
|---|---|---|
| **Empty/null masking** — a field empty because something broke upstream | the empty has a *contract* (declared nullable) | a count no longer matches its list; a `.get(k, default)` ate a missing key |
| **Default masks dropped intent** — a param with a default, *or one the interface accepts and no code reads* | the default is a real sensible value, and every accepted param is consumed somewhere | it silently absorbs a value that *was* supplied but got dropped. Harsher variant: the arg parser advertises a flag the handler never reads — documented, accepted, discarded, no error. *An advertised no-op is worse than a missing feature: the missing one fails loudly and teaches* |
| **Fallback masks primary failure** — a degraded path | it logs/flags that it engaged | "it works" actually means "fallback works, primary silently dead". A changelog `### Highlights` block that yielded no readable bullet fell back to pasting the detail bullets it was written to replace, and printed nothing: the author's input was ignored and the output looked fine |
| **Partial success as success** — a multi-step op, one rollup status | rollup is AND-of-all + per-item surfaced | a mid-step failure is swallowed by the final OK |
| **Unfalsifiable success** — no distinct signal for worked-vs-failed | success and failure produce *different* legible output | both look the same (empty output, silence), or a pipe hands the exit status to its last command (`check \| tail -1 && commit`, `;` between check and commit), so the failure is laundered into success. *Ask: if this failed, could I tell?* |
| **Proxy read as evidence** — a status, version, path or env var taken as proof of a *different* fact | the reading answers the question actually asked — the registry for "did it publish", a digest for "is this content current", the tool's own credential resolution for "can this run" | it answers a narrower neighbouring question and nothing says so. Four in one day: a CI job's `success` read as published (two channels shipped nothing behind six green ticks); `CARGO_REGISTRY_TOKEN`/`CHOCOLATEY_API_KEY` unset read as *no credential exists* while the token sat in `credentials.toml` / `choco apikey`; `gh secret list` empty read as *the secret never existed* when it was simply not shared with that repo; a version header read as content. A linter/formatter configured with `target-version` set to the floor was read as proof the tree parses on the floor: ruff parses with the newest grammar, so it rewrote an escaped quote into syntax only 3.12 accepts and passed. *The proxy USUALLY agrees — that is what makes it attractive and the disagreement invisible. The reading is not noisy, it is precise and about the wrong thing* |
| **Report older than the code it describes** — a claim about what the code does today, sourced from a bug report, a peer's message, a ticket or an earlier artifact of your own | the claim carries the report's date and was re-checked against HEAD (`git log -S<symbol> --since=<report date> -- <path it names>`), or is explicitly scoped to "as of <date>" | it is stated as current. A public forecast said a startup check "assumes a Claude Code install and misreports under Codex", from a peer's report about vendored copies; the repo had skipped that check off Claude Code for three weeks, so half of a prediction was a settled fact written as a forecast. *The report was true when written and is cited with the authority of a measurement. Ask: has the code it names changed since the report, and who would notice if it had?* |
| **Unsatisfiable predicate** — a check whose condition cannot be met on any input the producer actually emits | the check has been observed firing *and* not firing on real data | it matched a shape nobody produces, so it fires on everything (or nothing) forever, and its opposite branch is unreachable code. A "narrow breadth" nudge tested `isinstance(v, (int,float))` against a dict-of-dicts: it warned on every transaction including ones that did the right thing, and its positive branch had never executed once. *A check that cannot pass is training, not feedback — and what it trains is dismissal of every signal printed beside it* |
| **Check aimed at a neighbouring claim** — a test, falsifier, gate or acceptance criterion written to guard a claim | its pass/fail condition is about the same quantity the claim states, and someone who did not write the claim can evaluate it | it tests an adjacent quantity, so the claim can be false while the check passes, or true while it fails. A prediction "the next two releases are mostly fixes" carried the falsifier "fewer than a third of 78 queued defects are fixed": a release can be mostly fixes and fix none of those 78. A claim about memory *growth* was falsified by "above 500 MB after 24 hours", which a listener flat at 600 MB trips. A falsifier that counts internal ids no outsider can see is the same defect from the other side. *Write the claim as the check's own sentence. If you cannot, they are two claims.* |
| **Verification scope recalled, not read** — a check run over a list someone remembered (which crates, which files, which callers, which suites) | the list the check runs over is read from the oracle's own source just before (ci.yml, the nightly's matrix, `rg` over the repo, the lockfile) | it is recalled, so the check passes over a subset: one practice logged 8 such cases in a month, among them a removal that missed `install.sh`, a 'no test depends on X' from a one-crate run, and an advisory called gone without reading `Cargo.lock`. *Ask: where is the oracle's own list, and did I read it or remember it?* |
| **Wrong-domain scan** — an analyzer pointed at a subject it wasn't written for | the tool declares its scope and refuses (or reports NOT APPLICABLE, **counted separately from passes**) when the subject doesn't match | it runs happily and emits specific, plausible, entirely false findings — checks resolving *their own* project's symbols against *another* repo reported 13 dead enum values that don't exist there. *Zero-files-scanned is loud; wrong-tree-scanned is silent, and the silent one is strictly worse* |
| **Verb that always fails** — an operation that errors on every single call | the failure is surfaced where someone acts on it | it fails *loudly* every time and therefore leaves **no trace in the data it was meant to change** — callers quietly fall back to another path, and no audit of the output can find it because nothing was ever written. A batch-resolve targeting a table that never existed was dead for its whole life across two independent installs. *Ask "has this verb ever successfully written anything?" — a zero-success verb and an unused verb are identical in the code and opposite in meaning* |
| **Query result treated as a cohort** — rows returned together, given one diagnosis and one remedy | the query's predicate IS the class — every row needs the same fix *because* of what the predicate selected | the rows share only the predicate, and remediation differs per row. Five identities revoked at `oauth=0` read as five broken migrations; they were three people never onboarded (for whom zero is *correct*), one provisioning artifact, and one machine identity no consent flow can serve. Same shape twice: "three of five keys are floored" — two dormant, needing deletion, and one a machine identity needing a service account. *The fix is not a better query. Ask what each row is FOR, per row, and ask whoever owns that surface* |
| **Negative assertion without a positive control** — a test/check that proves something is *absent* | the same call is shown to return *something* — assert a positive result first, then the absence within it | the channel was dead and absence proved nothing. A filtered-out record "verified absent" by grepping output that was actually a usage error. *An absence observed through an instrument not shown to be live is not evidence* |
| **Vacuous green — control proves the detector, enumerator empty** — a scan whose control/positive case fires (so the machinery is trusted) but the set it actually iterates is empty | the enumerator is shown non-empty on real input — count what it *walked*, not just that the detector *can* fire | the control fires on a fixture while the live enumerator yields zero, so every run is green because nothing was examined. A detector proven on a hand-built positive case sits beside a `for item in items:` where `items` is always empty and never executes once in production — the passing control is exactly what stops anyone looking. *A working detector and an empty enumerator both report success; only counting what was walked tells them apart* |

### C. Boundaries & contracts
| Smell | ✅ by design if | ❌ broken if |
|---|---|---|
| **Classifier blind spot / membrane miss** — a matcher on crossing data | it sees through wrappers / chains / quotes / encodings | a wrapped or chained variant slips a start-anchored match |
| **Near-miss firing** — a keyword, substring, prefix or regex matcher that decides something (a gate, a hint, a router, a classifier) | a test holds the text it must NOT fire on beside its positive case, and that test was shown failing on the old code | only positive cases exist, so it fires on a word containing the keyword, the same flag in another spelling, the keyword quoted in source or prose, or a field of one item read as a field of the whole response. A hand probe of 12 matchers in one codebase found 8 firing on near misses, every one with positive tests only; a truncation notice fired on its own test file. *The mirror of the row above: that one misses what it should catch, this one catches what it should leave. A matcher is tested by what it refuses. Ask for the nearest text that should not match, and keep it beside the case that should. When you FIX a matcher, keep every earlier positive and near miss in one table and run it: two fixes for newly reported near misses each brought back an older one (an IP host skipped the credential check; a trailing slash ended an address too early).* |
| **Encoding / quoting mangle** — data crossing CLI↔shell, JSON↔DB, wire↔local | the boundary escapes / validates explicitly | it assumes clean input (quotes, newlines, unicode, `"0.7"` vs `0.7`) |
| **Schema drift** — code assumes a shape the migration didn't produce | the unused shape is intentionally deprecated-but-kept | the code path is silently dead against the real schema. Vocabulary is part of the shape: a migration moved rows whose verdict was `errored` while the writer had always written `error`, so the rows it existed for stayed put. *Take the values from the writer's code, not from memory* |
| **One predicate, two questions** — a check written for one question reused for a second that *looks* identical | both questions genuinely have the same answer for every state, including the edge ones | they diverge on a state neither caller thought about — "what may I delete?" and "what exists?" agree everywhere except on things that are **archived**, so an existence test borrowed from a deletion allow-list judged every archived referent missing and a routine prune destroyed live links |
| **Trust-the-input** — consuming upstream data unvalidated | validated at the boundary | it assumes well-formed and NoneTypes three calls later |
| **Premise widened past its checks** — a rule justified by a premise ('an online page is already public') applied to every input that looks like the premise | each input is checked against the premise itself | the rule covers inputs the premise is false for. 'Online means public' registered as shared, and snapshotted, a localhost wiki, an intranet name, a link carrying `?token=`, `user:pass@`, `#access_token=`, a carrier-grade NAT address and an IP written as `0x7f.1`. *Write the premise as a predicate and test it on its near misses before the rule relies on it* |
| **Containment tested on content only** — a guard meant to keep something inside a boundary (a path, a pointer, a sandbox) | the test enumerates what the other side controls (content, file type, symlinks, parents, mounts) and tries each | only the content is tried: pointer containment for a writable `.git` was called secure after testing what a pointer said, not that `.git` itself can be a symlink, and shipped in two releases. *Ask: what does the untrusted side control besides the bytes?* |
| **Two-sources-of-truth drift** — a copy of a load-bearing thing | one is generated from the other | both are hand-maintained and have diverged |
| **Ambient principal** — a read or write made *for* one identity (a seat, org, tenant, account, profile, kube context) but authenticated with whatever credential the environment holds by default | the identity is resolved once and the same one both selects what is asked for and signs the request, and the answer is checked to name that identity | the request is signed by the default (`auth token` with no org, `gh` with no `--hostname`/account, the active cloud profile or kube context), so a person with several identities gets a well-formed answer for the wrong one. An updater picked a seat's org prompt from the seat's own sign-in, then fetched the roster to paste into it with the person's default sign-in: a consulting seat shipped another org's address book, and nothing failed. Worse when the answer is copied into a file (a prompt, a config, a cache), because the wrong principal's data then outlives the run. *Ask: which identity is this FOR, which one SIGNS it, and does anything compare the two? Then ask whether the copy is needed at all, or the reader could ask live* |
| **Second constructor** — one type built by more than one path (`Default`, deserialisation, `new`, a rebuild, clone-and-change) | every path sets the same fields, or all go through one builder, and a test diffs what each produces | the paths disagree: a bool whose serde default is true but derived `Default` false switched a check off in every validator built from `Default`; a mid-session rebuild skipped setup the first build applied and dropped a fail-closed requirement. *Ask: list every place this type is built and diff what each sets* |
| **Write with no reader** — a store, file or column the code keeps writing | each write has a named reader, or a declared retention and the person who audits it | nothing reads it, so it grows unseen and its cost is invisible. Checkpoints were written three times (git note, database row, a JSON file); the JSON copy had no reader left, its exporter had no callers, and it had reached 2.7 GB in one practice. *Probe: for each writer, list its readers (grep the path, the table, the key). A store with none is retired or justified, never kept by default.* |
| **Replaced by its weakest sample** — a block, variable, step or component swapped out because one observed output looked thin | every writer and reader of the thing is traced and its purpose named first; the new part is added beside it and measured before anything is removed | it is judged by the one output seen and replaced whole, taking with it what else flowed through it: a compaction block that showed five low-weight items was swapped for a ranked work list, and with it went the bootstrap context another path appended to the same variable and the task-relevant context the block existed to carry. *Ask: what else flows through this, and what is it for? Add beside, measure, then remove.* |
| **Invisible dependency** — coupling that doesn't appear in the import list | dependencies are declared where a reviewer looks for them (imports, manifest, injected params) | the coupling is through *symbols the logic resolves at runtime*, so a portability review by import-list clears it. Three checks were audited for portability by reading imports; only one declared its dependency there, and the other two shipped and produced false findings against a foreign repo. *Reviewing coupling by reading imports finds only the coupling that chose to be visible* |
| **Else-branch mis-route at N+1** — `if A … else B` standing in for an enumerable set | the else is a genuine catch-all whose behaviour is right for anything not-A | it's a correct default for the *two* types that existed and silently mis-files the third. Adding a type to a dispatch map would have written invalidated dead-ends into the *unknowns* store — correct in SQLite, wrong in the canonical log, surfacing only on a rebuild months later. *An `else` covering an enumerable set is a bug scheduled for whenever the set grows* |
| **Projection omits what storage holds** — an object/DTO/serializer mirroring a record | the field is deliberately withheld (secret, internal counter) and that's declared somewhere | the column exists, internal queries read it, and consumers reading it off the object get `AttributeError`/`undefined`. *Tell: every test asserts on the behaviour the field ENABLES, none reads it back off the object*. The same happens on a restore path: a new column the persistence layer (git notes, an export) does not carry is silently dropped by a rebuild, so a person's confirmation is asked for again. *Add the field to the writer, the note and the restore, and test the round trip* |
| **Semantic drift** — one word, different meanings across components | one canonical definition, referenced | each component quietly means its own thing (`id`, `session`, `scope`, "done"). A column meant for a person's judgement filled by a mechanical check is the same defect: `last_reviewed_at` was stamped whenever a file merely existed, so every present source read as reviewed in its derived standing |
| **Confidently wrong name** — an agent or caller acts on a plausible name for a tool, flag, column, payload field, skill or id, from priors (what such things are usually called) or from context lost to compaction | the name was read from its source just before use (`--help`, `--schema`, `PRAGMA table_info`, the catalogue), and a wrong one is refused with the nearest valid names | it is guessed, and the refusal either says only "not found" (so the next guess is another guess) or a near name is accepted and silently misdelivers. One practice logged six in a single session: four guessed SQLite columns, one id completed from memory, one stored payload keyed `tool` where its runner read `tool_name`. A refusal that teaches: a shortened message id answered with the full id it probably meant, drawn only from the sender's own threads. *Fix at the boundary: refusals return the nearest names the caller may see; anything stored to run later is validated against its executor at write time; a registration close to an existing name is refused or confirmed, never accepted silently. Ask of every refusal: does it teach the right name?* |
| **Decision downgraded across a boundary** — a deny/soft decision crossing into a consumer with a *narrower* vocabulary | it degrades to the **floor** (deny / fail-closed) | it silently downgrades to *allow* — the three below |
| ↳ *exit-code / status mismatch* — a host maps a subprocess code to a decision, defaulting on any unrecognized value | the default is the safe one (fail-closed) | unsafe default — a *crashed* gate fails open (e.g. "anything ≠ 2 ⇒ allow") |
| ↳ *reason-less deny dropped* — a consumer drops a deny when a required field (reason/message) is empty | *(never by design)* | an empty-reason deny silently becomes allow |
| ↳ *advisory unsupported downstream* — an upstream soft decision (ask/warn) the consumer can't express | it degrades to the floor (deny) | it silently downgrades to allow (no middle ⇒ must fail safe) |
| **Delimiter-bounded rewrite** — a generator that replaces "everything from marker X to the next delimiter I know of" | the span is bounded by structure (the next heading of the same or higher level, outside code fences) and everything outside it is returned byte for byte | it ends at a delimiter the author happened to anticipate, so an input shape nobody wrote a case for loses what follows or leaves a stale copy beside the new one, and the tool prints success. A README sync ran to the next `## ` or `---`: a `# ` heading, a fenced `## `, a `---` between two sections, and a curly apostrophe each ate or duplicated content. *Test with a sentinel line after the span in every shape you can invent; if the sentinel can vanish, the span is wrong. Make a second section that should be replaced a refusal when it is outside the span, not a duplicate.* |

### D. Indistinguishable incompleteness

**An incomplete result that is indistinguishable from a complete one.** Not wrong
answers — incomplete ones that *look* complete. Every instance passes its own
checks; the caller reads a partial truth as the whole one and builds on it. The
class only becomes visible when someone re-derives the total through a different
surface — so hunt it deliberately:

| Smell | ✅ by design if | ❌ broken if |
|---|---|---|
| **Silent truncation** — a bounded read (limit / page size / cap) over a collection | the response carries the *source-side* total (`total`, `points_count`) next to the page, and the caller checks it or pages to exhaustion | the default cap truncates seamlessly — a 201-chunk source at `max=200` joins into a string indistinguishable from complete; a `limit=500` scroll against 3 847 points reads as "not found" |
| **Completeness signal computed from the wrong side** — `has_more` / `is_last` derived after filtering | derived from *source cursor exhaustion* | derived from the filtered page length — heavy filtering drives it false while whole pages go unread |
| **Abbreviated identity on a consumer surface** — an id/hash truncated for display where something downstream keys on it | the abbreviation is display-only, clearly non-canonical, full value adjacent | a consumer parses the rendered form as the identity — exact-match joins silently return 0-of-N. *Never abbreviate an identity value where a consumer reads it* |
| **Absence asserted from a defaulting read** — `.get(k, default)` / optional accessors make *missing key* and *null value* identical | absence claims are made with an explicit key-presence check (`k in row`), after enumerating every candidate field in the schema you already printed | a `.get()` default becomes "present but null"; a capability is declared absent while the sibling field that provides it sits in the same output |
| **Column younger than the rows it is read across** — a NULL / absent field taken as a recorded verdict of *nothing here* | the field is shown to have existed, and to have been writable, across the whole period being read — check the migration date against the rows' timestamps before reading its absence as an answer | the column was added after those rows were written and deliberately not backfilled, so its NULL is a fact about the schema's age and was never measuring them. A `resolution_kind` NULL across 1,267 closed records was read as *closed with no judgement recorded*; every one of them carried a written reason, and the column postdated the lot by a day. *The query is correct, the column is real, and the population is wrong by construction — so the result is precise, reproducible, and about rows the field never saw. Worse, it survived one round of checking: it was produced BY a correction, and a correction carries the authority of having looked. "Not recorded" splits into not-true, not-known and NOT-ASKED — only the third is invisible from the data* |
| **Absence claimed from a truncated enumerator** — an existence/absence conclusion drawn from a capped read (`ls … \| head`, `LIMIT n`, one unpaginated page) | you counted the enumerator against the cap first, or queried the authoritative registry (`list-unit-files`, the index) directly | the cap silently hid the item on the next line — an `ls ~/.config/… \| head` reported a systemd unit *absent* that was there all along, and a whole plan built on "it does not exist." *Absence from a bounded read is unfalsifiable by construction; prove it from a count or the registry, never a truncated view* |
| **Shared-method corroboration** — N independent parties "confirm" a result, each using the same read/tool/query | the verifiers differ in *method* (different endpoint, different field, one reads the store while another runs the code) — agreement across identical methods is one datapoint, not N | three seats independently "verified" non-participation in a shared record; all three had filtered the same response on a key the schema never had. The agreement felt like corroboration and hardened the false conclusion each seat would have questioned alone. *Consensus inherits every defect of the method that produced it — replication is only evidence when the methods are independent* |
| **Green suite pins the defect** — a test asserts the exact (buggy) surface form | tests assert the *contract property* (completeness checkable, identity full-length) | the suite encodes the wrong assumption — the defect stays green until an end-to-end known-answer check catches it. *When a defect survives a green suite, the suite is a suspect, not an alibi* |
| **Expected output captured in a degraded environment** — snapshots, golden files or recorded fixtures regenerated by a tool (`INSTA_UPDATE=always`, `--update-snapshots`) | only what the checker reported is regenerated, in the checker's own environment, and the diff is read for anything else that moved | the environment lacked something (a host process, a stack-size variable, colour), so the 'expected' output records the failure: snapshots that captured 'failed to spawn host', or aborts that buried 22 real failures. *Ask: was this expectation recorded where the check runs?* |
| **Exemption reports clean forever** — a checker/validator that SKIPS a case (unsupported scheme, unknown type, "not our concern") | the exemption is *narrow and named*, and skipped items are reported as **skipped**, not folded into the pass count | the skip is silent, so the case can never fail — a `file://` source exempted from a link-rot check reported clean while pointing at nothing, for as long as the exemption stood. *False negatives from an exemption are invisible by construction: you cannot see what was never checked. A gate that reads one advisory source while another layer suppresses entries is the same shape: it reports clean over what it never saw.* |
| **Lexical matcher over a NATURAL language** — a checker keyed on words or phrases (negation markers, antonym pairs, risk words, "TODO"-alikes) rather than on a grammar | the language is FORMAL — SQL, an AST, an enum, a config schema — where the spec is finite and published, a token's denotation does not drift, and a miss is a findable parser bug | the vocabulary can never be enumerated, so misses are invisible and **zero hits reads as "nothing to find"**. A negation-marker + antonym-pair contradiction detector fired **0 times across 9 064 779 pairs of 6 704 real artifacts** — and its own docstring's motivating example did not fire either, because `blocks` vs `block` is inflection and there was no stemmer. *The tell: "can I enumerate the tokens and be done?" Over a formal grammar yes; over natural language never — and an unfinishable list produces false negatives by construction. Prefer a signal the system already produces from BEHAVIOUR over one you must read text to infer* |
| **Enablement is a catch-up, not a start** — flipping on a scanner/rail with pre-existing scheduled state | enabling re-arms stale `next_run_at` (or drains explicitly, in dependency order) | every overdue row fires at once in table order — cadences execute in *reverse* of how their cron strings read |

**The counter-move for the whole class:** verify through the surface the
*consumer* actually reads (not the producer's internals, not your test's
mock), and design responses so completeness is checkable *from the response
itself*. A partial read must be self-evidently partial.

### E. Environment & control flow
| Smell | ✅ by design if | ❌ broken if |
|---|---|---|
| **Deploy-staleness** — installed/copied artifact vs source | hash/mtime match, or a single source of truth | the box runs old code while source is "fixed" (the #1 recurring root cause) |
| **Metadata version read as running code** — a staleness call from recorded metadata (pip `dist-info`, lockfile, manifest) rather than the live artifact | the metadata provably tracks the artifact (non-editable install, freshly written) | under an editable/develop install the recorded version lags the loaded code — `pip show` said `1.13.14` while `import` resolved the newer develop tree, and a daemon was declared "frozen" on a version that was never its running code. *Read the import path / process / served endpoint, not the manifest* |
| **Config/env divergence** — behavior depends on env / version / run-context | the dependency is declared + checked with a clear error | assumed present (works interactively, absent in CI / cron / a peer's box) |
| **Authority on the wrong field** — a gate / filter / recipient check | keyed on the source of truth | keyed on a proxy that *usually* agrees |
| **Gate wrong about whether the channel CAN run** — a precondition check that gates on one location for a credential or capability | it consults the same resolution the tool itself uses, or falls through to it | it checks one env var while the tool reads a config file, so a *present* credential reads as absent and the step skips. Hard-failing does NOT fix this one — it converts a silent non-publish into a confident refusal, because the premise was never examined. *Sibling of the row above and strictly worse: that one is keyed on a proxy for the ANSWER, this one on a proxy for the QUESTION* |
| **Inferred evidence as a hard gate** — a refusal based on something inferred (file times, git history, who committed) rather than recorded | the inference is exact for every case the gate sees, or the result is advisory | it refuses on what another session or an old file did. A POSTFLIGHT refusal for 'documents added by shell' inferred arrival from git and mtime, so another session's commit or an old file edited in the window blocked the save; listed after the save instead, it informs without blocking. *Record what you can refuse on; infer what you can only suggest* |
| **Gate gates its own escape** — a guard blocking its own clear-path | the recovery action is always-open *before* the gate | the verb that would clear the deny is itself denied |
| **Unrecoverable gate** — a deny with a "do X first" message | doing X actually satisfies it | the satisfaction window closed before X can run |
| **Dead branch by construction** — a path an earlier check already decided | intentional belt-and-suspenders | genuinely unreachable (shadowed by a prior return), or excluded by a router the code does not see: a hook gained a branch for two new tools while its matcher in the settings template still listed only the old ones, so the branch never ran. *For a new branch, find what decides whether it is called, and change that too* |
| **Cause outside the call graph** — a failure whose root cause is a shared resource (disk, inodes, fds, ports, memory) exhausted by something the failing code never touches | the exhaustion surfaces AS ITSELF — a legible `ENOSPC`/`EMFILE` naming the resource, so the reader looks outside | the runtime translates it into an ordinary-looking failure in innocent code. Test fixtures leaking `mkdtemp()` dirs filled a shared 24G `/tmp`; the symptom was 5 failures + 3 errors in a suite nobody had touched, and an hour went into debugging that suite. Clearing `/tmp` alone turned it green with zero code change. *Every other row here describes a defect reachable from the failing code. This one is not in the call graph at all, so the signal points at the wrong file **by construction** — no amount of reading the named code can find it.* **Check `df` / `ulimit -n` / the port table BEFORE the code whenever failures appear somewhere your change did not reach** |
| **Declared support wider than anything exercises** — a support matrix (`requires-python`, supported OSes, runtime engines, dependency floors) | every declared version has a job that would fail if it broke, or the gap is written down as unverified | the claim says `>=3.10` while CI runs 3.11 and 3.13 and developers run 3.14, so nothing ever executes the floor. A syntax only 3.12 accepts passed lint and format (ruff targets py310 but parses with the newest grammar) and the whole suite, then broke the one older version CI did run, after the push. *Ask: which job fails if the oldest version we claim breaks? `uv run --python <floor> --no-project python -c` over `ast.parse` of the tree closes the syntax half in seconds.* |

> **This table is living.** When a new class of issue bites you, add a row with
> its disambiguator — every incident becomes a permanent future check. Found one
> we're missing? **PR it** (see Contributing).

---

## Phase 3 — Triage, verdict, record

1. **Real issue** → log it (an issue, a TODO, your tracker).
2. **Confirmed by-design** → **record the verdict** (an inline annotation or a `.broccoli-accept` line) so the next sweep skips it.
3. **Rank by blast radius, then cut.** Sort findings by the damage the failure would do, not by how many you found — a sweep with 8 prioritized findings gets acted on; one with 30 gets skimmed and ignored. Calibrate severity to the *stated* context: a missing backup is a 🟢 note for a scratch script and a 🔴 blocker for a billing path. Never grade an MVP against an enterprise checklist — that's noise wearing a badge.
4. **Roll up a verdict:** 🟢 **GREEN** (ship) · 🟡 **YELLOW** (ship + logged follow-ups) · 🔴 **RED** (blockers — name them).
5. Re-runs are idempotent: track counts over time. A *rising* silent-failure / debt count is the signal, not the absolute number.

### Output contract

Every sweep ends with these four blocks, in this order. A finding nobody can act
on is the same as no finding.

```
VERDICT   🟢 GREEN | 🟡 YELLOW | 🔴 RED        — one line, blockers named if RED

FINDINGS  ranked by blast radius, not by discovery order
          <pattern-name> · <file:line> · <why it is broken, not just what it is>
          severity calibrated to the STATED context, not to an absolute bar

COUNTS    silent-failures · accepted (.broccoli-accept) · new-since-last-run
          the trend is the signal; the absolute number is not

NOT COVERED   what this sweep could not check, and why
```

**That last block is not optional, and it is the one people drop.** A sweep that
reports only what it found is indistinguishable from a sweep that found
everything — precisely the failure family in §D, aimed at this skill's own output.
Tooling you don't have, paths you skipped, a scope of `changed` when the risk is
repo-wide, a language the linter doesn't parse: name it. *An audit silent about
its own blind spots converts "unknown" into "clean" in the reader's head.*

### The `.broccoli-accept` file

One confirmed by-design finding per line — a `.gitignore` for false alarms, so
the next sweep stays quiet on what you've already judged:

```
# pattern:location — why it's intentional (and what would reverse it)
fallback-masks-primary:db/cache.py:fetch — logged degraded mode; reverse if callers start trusting []
blind-except:sync/git_notes.py — non-fatal best-effort write; errors visible upstream
```

Keep the *why*. A verdict without a reason is just a mute button — and the next
person (or the next you) can't tell a real judgment from a silenced alarm.

**Fixing what you found:** when the sweep leaves verified findings you intend to fix (more than a handful), `/agent-pipeline`
takes them to verified fixes. A test is written before each fix and must fail on the code as it stands, a skeptic re-checks
every finding, and a cheap agent fixes each one in a sandboxed clone. It is the only path from findings to fixes that checks
each step.

---

## Contributing

The pattern hunt is meant to **grow across languages and harnesses** — that's the
whole point. Hit a failure class that isn't here? Open a PR with a row:

```
| **Name** — the smell | ✅ by design if … | ❌ broken if … |
```

Real war stories make the best rows. The catalog gets sharper every time someone
adds the bug that just bit them.

---

## Why "broccoli"?

Because it's the work you know you should do and skip anyway. This makes it a
single command, gives the boring-but-load-bearing checks a place to live, and —
once a verdict is recorded — means you never chew the same stalk twice. 🥦

---

*Want the deterministic checks bundled into one command, and by-design verdicts
recorded for you so they compound across a team? See
[INTEGRATIONS.md](https://github.com/EmpiricaAI/broccoli/blob/master/INTEGRATIONS.md).*
