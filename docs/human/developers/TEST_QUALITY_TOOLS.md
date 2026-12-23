# Test quality tools — asking what coverage cannot

Coverage answers *"was this line executed?"*. A green, high-coverage suite can
still be pinning a defect, because none of these are the same question:

| Question | Tool |
|---|---|
| Could this test have failed **on any wrong answer**? | `scripts/audit_test_assertions.py` |
| Has this test quietly **stopped meaning what it says**? | `scripts/test_freshness_audit.py` |
| Could this test have failed **on the bug it was written for**? | `scripts/negative_control.py` |
| Would these tests notice **any small change** to this file? | `scripts/mutation_pilot.py` |

They do not overlap, and a test can pass all of the first two and still fail the
third. That is not hypothetical — it is why the third exists. The fourth asks the
question the other three cannot: not "this bug" but "a flipped comparison, a
negated condition, an off-by-one, anywhere in this module".

---

## `mutation_pilot.py` — would the tests notice if this line were wrong?

```bash
python3 scripts/mutation_pilot.py empirica/core/claims.py tests/test_claims_*.py
python3 scripts/mutation_pilot.py empirica/x.py tests/test_x.py --limit 80 --lines 100-180 --k "not test_scans_source"
```

Writes one mutant at a time (a comparison flipped, `+` and `-` swapped, `and`/`or`
swapped, an `if` negated, a number plus one, a bool flipped), runs the named tests,
and lists the mutants that **survived**. A survivor is an equivalent mutant (a log
line, a timeout) or a behaviour nothing pins; reading the list is the work.

It never touches your checkout: a detached worktree of `HEAD` is created in a temp
directory (tests not committed yet are copied in) and removed afterwards. Two
controls must be green first, and the run aborts otherwise: the **baseline**, and
the **null mutation**, which re-prints the target with no change. The second exists
because a test that scans the target's *source text* fails on every re-printed
file and would "kill" every mutant for a reason unrelated to the mutation. The
first run of the CHECK handler read 220 of 220 killed; the real figure, with two
such tests deselected, was 21%. Those tests are a finding in their own right: they
pin how the code is spelled, not what it does.

Measured on this tree (2026-10-26): `core/claims.py` 88% killed before and 98.6%
after 21 new tests; `data/repositories/vectors.py` 36% then 85%; the CHECK
handler's decision functions about 8% then 92%. Fully-killed functions were the
ones recent work had pinned; the unpinned ones were the older decision logic.
The tool mutates operators and constants only (not strings, returns or calls), so
a rate here is an upper bound.

---

## `negative_control.py` — would these tests have caught this bug?

```bash
python3 scripts/negative_control.py --human          # HEAD
python3 scripts/negative_control.py <sha> --human
python3 scripts/negative_control.py <sha> --strict   # exit 1 on a finding
```

Takes the commit's **tests**, puts them against the parent commit's **source**,
and runs them. At least one must fail. The property is already in git — a bugfix
commit contains both halves — so there is nothing to annotate and nothing to keep
up to date.

**Why it is needed at all.** For a *live* defect this check is free: you watched
the test go red before you fixed it. For a **latent** one there is no red phase,
because the broken branch is unreachable from natural data — so the test's
ability to fail is an untested claim sitting inside a green suite. Four
timestamp-ordering tests went green immediately here and only a hand revert of the
fix showed that three of them could fail at all.

| Outcome | Meaning |
|---|---|
| `DISCRIMINATES` | at least one test failed against the pre-fix source — the good result |
| `VACUOUS` | every test passed against the pre-fix source |
| `NOT_APPLICABLE` | no tests changed, or no source changed — **counted separately, never as a pass** |

`VACUOUS` is a finding **only when the commit calls itself a fix**. A refactor
whose tests pass against the parent is expected and says nothing — conflating the
two would make the tool noise, which is how tools like this get disabled.

It never touches your working tree: the parent's source is assembled in a
throwaway git worktree. A source file the commit *added* is removed rather than
reverted, since a test for code that did not yet exist could not have passed
against the parent.

---

## `audit_test_assertions.py` — could this test fail at all?

Finds tests with no reachable assertion. Resolves one level of same-module helper
calls first, because a naive AST scan counts `_expect(401, None)` as dead and
reports a number nobody can act on. Separates a deliberate *must not raise*
contract (weak but honest) from genuinely dead tests.

## `test_freshness_audit.py` — does this test still mean what it says?

Four checks: stale fixture schemas (a hand-built `CREATE TABLE` missing columns
the real schema has — the dominant vector), unfalsifiable tests, tautological
asserts, and tests frozen over churning code. `--baseline` prints counts only:
**a rising count is the signal, not the absolute number.**

---

## None of them run in CI, on purpose

All three report; none gate. A sweep that blocks CI on a heuristic is one people
disable, and a disabled check is worse than no check because it reads as covered.
Run them at a release, after a refactor, or when a green suite feels too easy —
`/eat-the-broccoli` is the fuller version of that instinct.

`--strict` exists for when you want one wired into a pipeline deliberately.

---

## The gate that does run: the pre-push hook

The tools above report. The pre-push hook gates: it runs on every `git push` from a
checkout where it is installed, and a failure stops the push. Install it once per
clone with `make install-hooks` (an existing beads pre-push hook is kept and still
runs after this one).

In order, it:

1. Runs ruff as CI does: `ruff format --check` and `ruff check` over `empirica/`
   and `tests/` (`make format-check lint`). Fix with `make check-fix`. The secret scan described below follows it.
2. Runs pyright on the Python files the pushed commits change, when pyright is
   installed. A new branch is compared with `origin/develop`.
3. Refuses the push when the suite could not see what is being pushed:
   - an untracked `.py` file under `empirica/` or `tests/`;
   - uncommitted changes to tracked files;
   - a pushed branch that is not the checked-out commit (`HEAD`).
4. Runs the full non-integration test suite and gates on pytest's own exit status.

Steps 3 and 4 run only when the push includes a branch; pushing only tags skips
them. `EMPIRICA_PREPUSH_SUITE=0` skips them as well. The release's publish step sets
it, because `release.py --prepare` has just run the suite on that commit. `git push
--no-verify` skips the whole hook; use it only on purpose.

`make install-hooks` also installs a pre-commit hook, which runs on what is staged
before a commit exists, so a command chain that loses a check's exit status (`;`
between check and commit, a pipe through `tail`) cannot carry the failure into it:

1. `ruff check` and `ruff format --check` on each staged `.py`, read from the index
   (the staged copy, not the working tree).
2. pyright on the staged files; `EMPIRICA_PRECOMMIT_PYRIGHT=0` skips it.
3. `scripts/gen_skill_readmes.py --check` when a skill is staged, and
   `scripts/gen_schema_doc.py --check` when a migration is.

4. A secret scan of the added lines (`empirica/core/security/secret_scan.py`): private keys and tokens with a
   specific prefix (GitHub, npm, AWS, Slack, Anthropic, OpenAI, Stripe live, Google, Resend, Tailscale, and
   Empirica's own Cortex and ntfy formats), and a practice database under `.empirica/sessions/`. The pre-push hook
   runs it on every commit a branch push adds, so a key added and removed again is still seen. It names the
   detector, file and line, never the value.

The secret scan only warns. `EMPIRICA_SECRET_SCAN=block` refuses the commit or push instead, and
`EMPIRICA_SECRET_SCAN=0` skips it. A line that has to hold such a text says why:
`secret-scan: ignore <reason>`. A test builds its token at run time instead.

An existing beads pre-commit is kept and runs after it. `git commit --no-verify`
skips it.

A stale installed hook is easy to miss, since nothing reinstalls hooks after an
update. `scripts/release.py --prepare` therefore refuses to continue when the
installed hook is missing or differs from the tracked `scripts/git-hooks/pre-push`;
run `make install-hooks` and prepare again.
