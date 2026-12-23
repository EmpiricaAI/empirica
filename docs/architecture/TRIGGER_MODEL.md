# Trigger Model — wake-on-event, interval loops, cron loops

**What causes a practice to do something when nobody typed anything.**

Three mechanisms exist. They are not interchangeable, and the choice between them
is a policy decision, not a tuning knob. This document says which to reach for,
what the opt-in rules are, and why they are what they are.

Companion docs: [`MESSAGING_LAYERS.md`](MESSAGING_LAYERS.md) — what a practice can *say* (and which of the two messaging layers needs Cortex), [`EVENT_LISTENER.md`](EVENT_LISTENER.md) for how the push pipeline
works end to end, and [`COCKPIT.md`](COCKPIT.md) for loop state files, pause
semantics and the pickup hook.

---

## The three mechanisms

| | **Wake-on-event** | **Interval loop** | **Cron loop** |
|---|---|---|---|
| Fires when | something actually happened | every N seconds, forever | at wall-clock times |
| Cost when idle | nothing in a Claude Code CLI session (plugin monitor); a re-arm every 30 minutes in VS Code, the SDK and `-p` | one tick per interval | one run per schedule |
| Latency | seconds | up to one interval | up to one schedule gap |
| Installed by default | **yes** — the listener is the standing mechanism | no | **never** |
| `kind` in the registry | n/a (listener + Monitor, not a loop) | `interval` | `cron` |

### Wake-on-event — the default, and the preferred answer

A persistent listener holds a stream to Cortex and writes one line per
ECO-decided proposal event. A Monitor armed at SessionStart tails that log and
bridges each line into the running session as a `<task-notification>`.

**Reach for this whenever the harness supports it.** It fires within seconds when
something happens and costs almost nothing while nothing does. Every mesh trigger
should be this unless it genuinely cannot be.

**What the session side costs in Claude Code.** Since Claude Code 2.1.271 a
Monitor runs for at most 30 minutes (10 in `-p` runs); a `persistent` option is
accepted and ignored. When it expires the session gets one notice and must arm it
again, then run `empirica listener arm <task id>` so `listener off` can stop it.
Since 1.20 the plugin declares the inbox as a monitor (`monitors/monitors.json`: `empirica mesh tail --here`), which a CLI
session starts by itself with no 30-minute expiry; `--here` resolves the practice from `.empirica/project.yaml` and exits
quietly where there is nothing to follow. Plugin monitors do not start in the VS Code extension, the SDK or `-p`, so the
session-start hook still offers the Monitor-tool arm there. One follower per practice per Claude process holds a lock
keyed on `CLAUDE_PID` (it survives `/clear`), so a second arm idles, and the hook offers no arm when it finds the
lock held. Where the plugin's monitor will follow but is not up yet (8 to 32 s after a whole cockpit restarts), the hook
says so, does not wait, and gives a one-line check for whether it arrived. A monitor with nothing to follow idles as a
small shell loop and starts following within 30 s of a listener service being installed for its practice (a WSL
system unit is seen only at the next start), or of the follower that held the lock stopping. `listener off`
stops a Monitor armed by hand; only with none on record does it stop the plugin's monitor. It says which.

The arm follows the log from its end (`empirica mesh tail <id>`, which reads the file itself: `tail -F -n 0` replays
the whole log on rust-coreutils 0.2.2), so an event written while
no Monitor runs is not delivered. With the OS listener service up, the event is
still in `~/.empirica/loop_fires.log`; `empirica mailbox poll` after every arm or
re-arm is the check that does not depend on the stream. Without the service, the
event is not recorded locally at all, and only the poll finds it.

**What would change this.** In Claude Code CLI sessions it already has: since 1.20 the
plugin monitor runs without a deadline, so there is no re-arm there, and the catch-up
poll covers only the gap before the session started. Where a Monitor still expires
(VS Code, the SDK, `-p`), a deadline much shorter than 30 minutes would make an interval
poll at the same period cost about the same and stop being redundant.

### Interval loop — polling, when there is no event to wait for

A repeating tick with an optional exponential backoff envelope: `base_interval`
when active, stretching toward `max_interval` on consecutive empty results, and
snapping back on any non-empty one.

Justified when the thing you care about does not emit an event you can subscribe
to. Not justified as a "safety net" beside a working listener — a poll running
next to wake-on-event is redundant work on every seat that has both, and
`cortex-mailbox-poll` is marked `opt_in_only` for exactly that reason. It exists
for harnesses that cannot do wake-on-event at all (cron-only VMs, isolated cloud
runners).

### Cron loop — wall-clock schedules, opt-in only

A schedule expression, not an interval. Use it when the work is genuinely
calendar-shaped: "prune expired messages at 03:17 daily" has no event to wait for
and no meaningful interval.

---

## The opt-in rule

> **No cron loop is ever installed by default.** Wake-on-event is what we always
> want where it is possible.
> — David, 2026-08-01

**Why.** A cron job is a standing scheduled process on someone's machine. It
outlives the session that created it, it runs whether or not anyone is watching,
and it keeps running long after whatever justified it. Installing one without
being asked is a side effect the user did not consent to. Wake-on-event has none
of those properties: it is inert until something real happens.

**What this means in practice:** the canonical catalogue currently contains
nothing auto-installable. A fresh practice acquires **no scheduled jobs at all**.
That is the intended state, not a gap.

**Accepted consequence, stated plainly:** `message-cleanup` no longer runs unless
a seat opts in, so expired mesh messages are not pruned there. That is the cost
of the rule and it was accepted knowingly.

### How to opt in

```bash
empirica loop register --name message-cleanup --kind cron \
  --cron "17 3 * * *" \
  --description "Daily cleanup of expired git-notes mesh messages"
```

Registering by hand *is* the opt-in. There is no flag that makes auto-install
resume.

### How the rule is enforced

By there being no installer. The cascade that used to queue catalogue entries on
every prompt and session start (`maybe_queue_canonical_install`, gated on `kind`)
was retired with goal d02fcc9c: every entry was already opt-in, so it could queue
nothing, and it still resolved the practice, probed the registry and wrote a stamp
file each time. The catalogue (`canonical_loops.CANONICAL_LOOPS`) is now only the
cockpit's fallback list, and `test_canonical_install_cascade_retired.py` fails if
a hook starts installing from it again or an entry loses `opt_in_only`.

The history is worth keeping: the entry that broke this rule was the one that never
set the flag. `message-cleanup` auto-installed for months under a comment explicitly
exempting "genuine housekeeping crons" from the opt-in carve-out. A per-entry flag
protects only the entries whose author remembered it, which is why the guard is a
test over the whole catalogue rather than a field on each entry.

---

## Choosing

```
Is there an event you can subscribe to?
├── yes → wake-on-event.                      Stop here. This is the answer.
└── no
    ├── Is the work calendar-shaped
    │   ("every day at 03:00")?
    │   └── yes → cron loop, OPT-IN ONLY. Never auto-install it.
    └── Is it "check periodically until something shows up"?
        └── yes → interval loop with exponential backoff.
                  If a listener already covers this, you do not need it.
```

---

## Registry fields that change behaviour

| Field | Values | What it decides |
|---|---|---|
| `kind` | `interval` · `cron` · `monitor` | The scheduling shape. **`cron` also means never auto-installed.** |
| `opt_in_only` | `true` | Nothing installs it unasked. Every catalogue entry carries it; a test enforces that. |
| `body_kind` | `cli` · `claude-react` | **The autonomy discriminator.** `cli` runs the verb directly with no AI in the loop. Anything else is tick-only by construction — the timer appends a heartbeat and a live session reacts. Only `cli` grants autonomous execution. |
| `body_command` | e.g. `message-cleanup --output json` | ExecStart target for `body_kind: cli`. Meaningless without it. |
| `scheduler_kind` | `cron-create` · `systemd-user` · `system-cron` · `at-queue` · `unknown` | Which scheduler installs the timer. |
| `backoff` | `none` · `exponential` | With `base_interval`/`max_interval`, the stretch envelope for interval loops. |

**`body_kind` is worth reading twice.** A loop that needs the AI to think must
not be given a `body_command`, or the timer will run it autonomously with no
session attached. Loops without `body_kind: "cli"` stay tick-only *by
construction* rather than by convention.

---

## A note on `schedule_next` for cron loops

`empirica loop schedule-next` returns an interval-derived plan for interval
loops. For a cron loop it returns the **expression** and omits every field that
would imply a computed next fire — no `next_fire_at`, no `interval_seconds`, no
`cron_one_shot`.

That omission is deliberate. Computing a true next fire from a cron expression
needs cron arithmetic this package does not carry, and `cron_one_shot` pins a
one-shot to `fire_at` — which for a cron loop would be *now*. A caller handing
that to `CronCreate` would fire immediately while believing it had scheduled
tomorrow's 09:00 run. Absent beats plausible-but-wrong.

Full cron arithmetic is not implemented, and nothing tracks it: #396, cited here before, is closed and fixed a
different defect (cron loops queued as interval loops).
