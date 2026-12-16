---
name: pre-publish
description: "Use when about to push, tag, release or publish code other people will run — 'ready to release', 'cut a release', 'before I push', 'pre-publish', 'is this safe to ship'. The ordered gate sequence: scope the diff, deterministic gates, an independent read-only sweep with every finding traced, docs and code gaps, hot-path timing, a clean re-run on the exact commit, then the cut. Carries the traps that green CI hides."
version: 1.0.0
---

# Pre-publish

Load this **before** you push a release or publish, not after something ships wrong.

Deterministic gates catch what someone thought to check. An independent sweep catches what nobody did. On 1.14.13, CI was green on the
exact commit and the compliance report passed 15 of 16 checks; three read-only reviewers then flagged 23 candidates and 9 held up
under tracing, including a new destructive command whose reference check was missing a whole store. No test could have failed on
that, because the defect was an absence.

## The sequence (the order matters)

1. **Scope.** `git diff <last-tag>..HEAD --stat`. Group the changed files into 3 to 5 areas. Note whether any hook, or the
   PREFLIGHT/CHECK/POSTFLIGHT path, changed: that decides step 5.
2. **Deterministic tier: a tool's job, not yours.** Lint, types, full tests, dependency CVE audit, secret scan, docs drift. Fix
   failures; do not waive them. A CVE with a published fix is a floor bump, not a note. In empirica this is
   `empirica compliance-report --dep-audit --security` plus `release.py --prepare`
   (`references/empirica-release.md`). **Tests, CI and the nightly are one gate:** CI green on the exact commit, and the Nightly
   workflow's two jobs (the `integration`-marked tests and the whole suite in a clean environment), which `--prepare` runs locally
   and always. Per-push CI excludes both, so a green CI is not a green nightly.
3. **Independent sweep.** One read-only reviewer per area, in parallel, each with the brief in `references/sweep-brief.md`. They do
   not edit, apply, or run anything that mutates. The pattern table they apply is eat-the-broccoli, Phase 2.
4. **Trace every finding yourself.** A reviewer's verdict is an uncalibrated self-report. For each finding: open the file:line,
   reproduce or trace it end to end, ask whether it is by design, then either fix it failing-test-first or log it as a goal or
   unknown. Keep three numbers and report them: candidates, confirmed, fixed. Say plainly which confirmed ones are still open.
5. **Hot path.** If hooks or PREFLIGHT/CHECK/POSTFLIGHT changed, time the real path on the last tag's copy against the new one, same
   inputs, 15 runs each. A per-call cost regression blocks the cut; a removal that was already short-circuited is neutral, not a
   saving.
   **Parsers.** If the Sentinel's shell reading changed (`decision_record.py`, `sentinel_discipline.py`), run the differential
   fuzzer wide: `EMPIRICA_FUZZ_COUNT=20000 EMPIRICA_FUZZ_SEED=<n> pytest tests/test_shell_classifier_fuzz.py -m integration`
   for three seeds (about 80 s each). `--prepare` runs it at 1,500 commands, a smoke check; its first wide run found a hidden
   `git push` three review passes had missed. Any miss blocks the cut: shrink it to an example test, then fix.
6. **Docs review: the code's own docs, then the old docs the diff made wrong.** A read, not a skim, with one reviewer of its own
   (the docs job in `references/sweep-brief.md`) and every finding traced by you, as in step 4.
   - **Code docs for what changed.** Each changed public function's docstring says what it does now. The generated references are
     regenerated (in empirica, `release.py --docs` rebuilds the CLI reference and the API surface, and the publish gate refuses
     either when it differs from source). Every new verb, flag, table or behaviour is in the reference doc for its area, not only
     the changelog. Removed names are gone from docs, prompts, skills and scripts.
   - **Old docs the diff made wrong.** For each behaviour that changed, search docs, skills and prompts for the old behaviour's
     words, not only the symbol's name (when reads went from session-wide to practice-wide, the stale text said "in the
     session"). Revise what still applies; archive what no longer does rather than leave it to mislead. A minor release gets an
     upgrade guide, linked from the README and the guides index.
   - Report the docs changed and the docs searched and found clean, with the search you ran, so a clean pass can be told from
     a skipped one. The changelog's top entry is this release.
7. **Re-run on the exact commit you will release.** Green CI on a neighbouring commit is not green on this one.
8. **Cut and verify** (`references/empirica-release.md`). Wait for the release run by its id; verify the artifacts, not the job
   status.

## Rules earned, each from an incident

- **A doc that says it is generated is generated only if something regenerates it.** The API reference's "Verified API surface"
  was built from the AST once (2026-08-01) by a script nobody committed, so 1.19.0 shipped `save_goal` without the two parameters
  it had gained, under a header saying the signatures were real. In the same release three reference docs still described
  session-only reads the release had made practice-wide, because no reviewer was asked to read them. A generated doc needs its
  generator in the release's docs step and a gate on drift; until then treat it as hand-written.
- **A green CI is not a green nightly.** The Nightly workflow was red every night for eight days (a test that needed a real systemd
  user manager, an install step without the MCP package) while four releases' CI was green, because `--prepare` trusted CI and skipped
  the suite. The nightly's two jobs now run inside `--prepare`; read the last scheduled run too (`gh run list --workflow nightly.yml`).
- **A second pass that is not clean means the first was wrong.** After any bulk repair or apply, re-run the plan. 342 of 1,727 items
  still disagreeing exposed a bug in the repair itself; the unit tests had never exercised the condition.
- **Grep for an existing guard before writing a new one.** The check the sweep wanted already existed one class over, with a comment
  explaining why it mattered.
- **A new destructive command is swept before it touches real data.** Enumerate what references the thing it deletes from the
  schema (every table with that id as a column, every external store), and treat an unreachable store as unknown, never zero.
- **A test that mocks the boundary pins the defect.** Check payloads against the callee's own published schema.
- **A claim about current code cites HEAD, not a report.** A public forecast item described a gap a peer had reported against older vendored
  copies; the repo had fixed it three weeks earlier. For each claim in README, ROADMAP or a changelog, run the command that shows it today
  (`git log -S<symbol> --since=<report date>`, a count, a grep) and write its evidence kind beside it.
- **Run the oldest Python you claim.** `release.py --prepare` parses the tree under `requires-python`'s floor through `uv`. ruff targets py311 but
  parses with the newest grammar, so a 3.12-only f-string passed lint, format and a 3.14 suite and broke CI on 3.11. If the gate prints
  `NOT VERIFIED`, the floor was not checked: say so in the report instead of reading silence as clean.
- **A falsifier tests the prediction it guards, and someone outside can evaluate it.** Write the claim as the check's own sentence; if you cannot, they
  are two claims.
- **Wait by run id, never by short SHA.** A short SHA matches nothing and the wait never ends.
- **Do not publish on a go you inferred.** Tag and push only on the owner's explicit word for this release.

## Report

Done / Next / Waiting, with the counts from step 4 (step 6's docs findings counted with them, and the docs searched and found
clean listed apart) and the commit the release was cut from. Anything you left open is named, not implied.
