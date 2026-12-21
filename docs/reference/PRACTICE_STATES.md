# Practice states (core's part)

**Since:** 1.20. **Spec:** practice states v1.0, ratified 2026-12-20 (mesh-support's `docs/reference/practice-states-spec.md`).

Every practice has one state: `active`, `standby` or `dormant`. A practice with no declared state is `active`.

## Declaring it

```bash
empirica practice state                          # this folder's practice
empirica practice state lab                      # read
empirica practice state lab dormant --until 2027-01-31 --reason "parked over the holidays"
empirica practice state lab active
```

On a single-person machine the state lives in `~/.empirica/practice-state.yaml`, one entry per practice
(`state`, `until`, `reason`, `pinned`). After the `until` date the practice is `active` again. On a team, Cortex's team
spec carries the same fields (Cortex's part of the spec).

## What core does with it

| State | Listener | Session start |
|---|---|---|
| `active` | delivers every wake | normal |
| `standby` | delivers what Cortex publishes (Cortex filters standby wakes at publish) | normal |
| `dormant` | paused: events are not polled and wait; the first poll after the practice is `active` again delivers each once | a person opening a session makes the practice `active` (reason recorded); a headless run (`claude -p`, the SDK, a scheduled run) gets no bootstrap context |

The listener reads the declaration itself; nothing is copied into the pause files, so the two cannot disagree. Core
cannot tell a guardian practice from another locally; the rule that a guardian is never dormant is enforced where the
team spec is applied.
