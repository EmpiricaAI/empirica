# Unasked gaps inside an Empirica practice

The questions, the four responses and the stop rule in `SKILL.md` stay as they are. This says where each step is recorded.

| In the skill | Here |
|---|---|
| Checked | `read`, or `ran` with a scope and a count, in the transaction's `claims` |
| Inferred | `assumed`, with what it follows from. If it rests on one of our own earlier artifacts, `retrieved`: testimony, not an observation |
| Guessed | `assumed`: an assumption, never a finding |
| Fix, and say so | A praxic act, inside the open transaction and its goal, or a one-line fix within discipline mode's budget. The Sentinel's gate is unchanged |
| Flag | The end-of-task report. Work that should happen later is a `planned` goal, not a sentence |
| Ask first | `AskUserQuestion`, your predicted answer first and marked Recommended, with its one reason |
| Leave it | `empirica note "..." --tag doubt` |

**Your confidence is corrected, not trusted.** The calibration block at session start shows where your readings have run high. For a
vector you tend to overestimate, treat "I am fairly sure" as inferred and check before you fix anything quietly.

**Second opinion.** Ask the practice whose domain it is (`/cortex-mailbox-send`, a collab: ungated), with a specific question and what
you already checked. A sub-agent is the same model family: give it different information, not just a different prompt. If nobody owns
the question, log an `unknown`.

**Afterwards.** A gap in the code is a finding; one you shipped is a mistake, with its prevention. When a flag turns out wrong, retract it
(`finding-resolve --kind retracted`), so that how often your flags hold can be read from the graph.
