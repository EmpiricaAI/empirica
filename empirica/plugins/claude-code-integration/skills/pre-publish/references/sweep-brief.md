# Sweep brief (one per area)

Fill in the angle brackets. Send each reviewer the same brief with its own scope; run them in parallel.

> You are doing a READ-ONLY pattern hunt (standard depth, changed scope) before a release. Do not edit, commit, or run anything that
> mutates state: no `--apply`, no git writes, nothing under the user's home or the repo. Reading, grep, running pytest on specific
> files, and `git diff` / `git show` are fine. Repo: <path>, branch <branch>. Scope = `git diff <last-tag>..HEAD` restricted to:
> <files for this area>.
>
> Read the pattern table in the eat-the-broccoli skill (Phase 2) and apply it to the CHANGED lines and what they touch. Context you
> need: <two or three sentences on what this area now does and the invariant most likely to be wrong>.
>
> For each candidate defect give: file:line, the failing input or state, the observable wrong result, and whether it could be BY
> DESIGN (check comments and tests). Mark each CONFIRMED (you traced or reproduced it end to end) or PLAUSIBLE; a suspicion is not
> CONFIRMED. At most 10 findings, most severe first, compact. If you find nothing real, say so and list what you checked. Under 500
> words.

Add one job per area where it applies: public text that makes claims (README, ROADMAP, changelog Highlights): re-run the command behind each claim
against HEAD, ask whether each falsifier tests the prediction it guards, and try the generators that write it with an input shape they were not written for
(a sentinel after the span must survive); hooks that run on every prompt (anything crashing, dangling, or adding per-call cost),
docs/prompt accuracy (sections or behaviours referred to that no longer exist), and every keyword, substring, prefix or regex matcher
the diff adds or changes: name the text it should NOT fire on (a word containing the keyword, the same flag in another spelling, the
keyword quoted in source or prose) and check a test holds that near miss beside the positive case. A matcher with only positive tests
is a candidate; on one sweep, eight of twelve such matchers fired on their near misses.

**The docs job runs on every release that changes behaviour**, as its own reviewer, with this addition to the brief: "List each
behaviour the diff changes, in a sentence. For each, (1) read the docstrings and the reference doc that covers it and say whether
they describe the new behaviour; (2) search docs/, the skills and the prompts for the OLD behaviour's words, not just the symbol,
and list every passage that still describes it, with file:line; (3) name any reference that claims to be generated and check its
generator runs in the release's docs step. Report the searches you ran and what each returned, including the clean ones."

The reviewers' verdicts are uncalibrated. Their value is the candidates; the confirmation is yours.
