---
description: "Toggle Empirica tracking on/off, check sentinel status, fix OFF-RECORD statusline. Use when: 'sentinel paused', 'sentinel off', 'turn off empirica', 'pause tracking', 'go off record', 'why is statusline showing off-record', 'empirica status', '/empirica on', '/empirica off'. Controls sentinel_paused file (NOT sentinel_enabled)."
allowed-tools: ["Bash(empirica *)"]
---

# /empirica: turn tracking off, on, or show where it stands

**Arguments:** `off` | `on` | `status`. No argument means `status`.

Run the `empirica` commands below and relay what they answer. Do not write or delete pause files yourself: the command finds the
instance exactly as the Sentinel does, and a file under another name is one the Sentinel never reads.

The Sentinel always lets these commands run, also when it is holding everything else.

## `/empirica off`

```bash
empirica off --reason "User requested /empirica off"
```

This pauses the Sentinel for this instance only. Add `--global` only when the person asked for everywhere: it pauses every instance,
also ones started later. `--instance <practice>` pauses another practice's running instance.

Tell the person: **Empirica is off the record** for this instance (or for all of them), and `/empirica on` resumes it.

## `/empirica on`

```bash
empirica on
```

Add `--global` to clear a global pause. The answer says whether anything was paused, and whether a global pause still holds after this
instance was resumed. Relay that.

Tell the person: **Empirica is on the record again.** Open a new PREFLIGHT before the next real work.

## `/empirica status`

```bash
empirica sentinel status
empirica sentinel mode
```

The first says whether tracking is paused, in which scope (`instance`, `global` or `none`), since when and why. The second says how strict
the Sentinel is when it is not paused, and which file decides that.

## Paused, or only less strict?

Pausing stops the gate and takes the work off the record. Someone who finds the Sentinel too strict usually wants another mode, which keeps
the record. Show `empirica sentinel mode --help` and ask before setting one:

- `strict`: every change needs an open transaction;
- `discipline`: small edits are allowed outside one, up to a budget for each prompt;
- `off`: nothing is refused outside a transaction; inside one the checks stay.

A mode applies to this practice, or with `--seat` to every practice on the machine.
