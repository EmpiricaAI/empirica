---
name: autonomous-run
description: "Use when the person says to work autonomously or to keep going — 'go autonomously', 'work through the goals', 'keep going', 'continue', 'don't stop', 'plenty to do', 'I'm away' — or when a practice runs with nobody watching. Works through every open goal without stopping to report after each chunk; routes high uncertainty first to investigation, then to the peer practice that owns the question, then to the person as predicted-answer questions, batched; keeps every gate; ends each item with its evidence; stops only when the goals are done, everything left is blocked on a person, or uncertainty is high."
version: 1.0.0
---

# Autonomous run

David, 2026-12-21: *"autonomous means work through all goals unless there is high uncertainty, in which case ask a practice
that could help, or me, with predictive questions and answers."* Practices kept stopping after each chunk to report and wait,
and he had to say "continue" again and again. This skill is the run rule; the pieces it uses live elsewhere and are named below.

## The rule

1. **Work through every open goal.** Order: what is due (the session start's workload list, `empirica goals-ready`), then what
   a person or peer is waiting on, then value. A goal blocked on someone else is skipped, not waited on.
2. **Never end the turn to wait after a chunk.** A one-line status between items is fine. Ending the turn is for the stop
   conditions below, nothing else.
3. **High uncertainty is routed, in this order, and the run carries on with other goals meanwhile:**
   1. investigate: read, run, measure (most "uncertainty" ends here);
   2. ask the practice whose domain owns the question (`cortex_collab`, noetic and ungated; `/cortex-mailbox-send`);
   3. ask the person: predicted-answer questions (`AskUserQuestion`, the predicted answer first and marked Recommended, with
      its one reason), batched into one ask, never one question per turn (`/reporting-discipline`).
   Where the `unasked-gaps` skills are installed they decide whether a gap nobody asked about is fixed, flagged or left.
4. **Every gate stays.** Outward, irreversible, credential, publishing, release, cross-org and other people's stores keep
   their rules. An autonomous run never widens what needs a person's explicit word; it only stops waiting for words that
   were never needed.
5. **Each delivered item gets its evidence before the next starts:** a commit with the full suite green, a test, a live
   check, a peer's acknowledgement. Then close its task or goal and send any acknowledgement owed.
6. **Log as you go** (artifacts, mistakes, decisions). An unattended run is only reviewable through what it logged.

## Stop when

- every open goal is done or blocked on a person, or
- the next step needs a person's explicit word (a publish, a deletion, a ruling), or
- uncertainty is high and no peer can answer it.

Then report once (`/reporting-discipline`): done with evidence, what is blocked on whom, and the questions, each with its
predicted answer.

## Nobody watching

With no person present at all, use `/forecast` in `away` mode for what to take on: low-impact, high-confidence work becomes
planned goals; every high-impact item stays a question with a predicted answer for when someone is back.
