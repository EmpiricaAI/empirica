# Edit Guard (`empirica.components.edit_verification`)

Edit Guard scores how likely a string replacement is to succeed before attempting it, then
picks a way to make the edit. It targets the commonest cause of failed AI edits: an `old_str`
recalled from memory whose whitespace, length or uniqueness does not match the file.

It is exposed as the `empirica edit-with-confidence` command and as two Python classes.

## The command

```bash
empirica edit-with-confidence --file-path app.py \
  --old-str $'def total():\n    return 42' \
  --new-str $'def total():\n    return 84' \
  --context-source view_output        # view_output | fresh_read | memory (default)
```

JSON output (the default; `--output human` prints a short summary):

```json
{
  "ok": true,
  "strategy": "atomic_edit",
  "reasoning": "High confidence (0.92) - fresh context, clear pattern, confident whitespace",
  "confidence": 0.925,
  "result": "Successfully replaced 1 occurrence in app.py",
  "changes_made": true,
  "file_path": "app.py",
  "assessment_details": {
    "context_freshness": 1.0,
    "whitespace_uncertainty": 0.1,
    "pattern_signal": 0.9,
    "truncation_clarity": 0.9
  }
}
```

The command writes the file itself when the chosen strategy succeeds. Multi-line strings need
real newlines (bash `$'...'` quoting above); a plain `"...\n..."` passes a backslash and an `n`.

## The four signals

`EditConfidenceAssessor.assess()` returns `context`, `uncertainty`, `signal`, `clarity` and
`overall`, where `overall = (context + (1 - uncertainty) + signal + clarity) / 4`.

| Signal | Measures | Values |
|---|---|---|
| `context` | How fresh the caller's view of the file is | `view_output` 1.0; `fresh_read` 0.95; `memory` 0.3, or by turns since the last read when `last_read_turn` and `current_turn` are passed (0: 1.0, ≤2: 0.9, ≤5: 0.7, ≤10: 0.5, more: 0.3) |
| `uncertainty` | Doubt about exact whitespace (higher is worse) | From memory: 0.7 multi-line and indented, 0.5 indented, 0.4 otherwise. From a view: 0.3 when tabs and runs of spaces mix, else 0.1 |
| `signal` | How many times `old_str` occurs in the file | 1: 0.9; 2-3: 0.7; 4+: 0.4; 0: 0.0; unreadable file: 0.3 |
| `clarity` | Risk that `old_str` was truncated (lower is worse) | Contains `...`: 0.3; longest line over 150 chars: 0.4; over 120: 0.6; else 0.9 |

## Choosing a strategy

`recommend_strategy(assessment)` returns `(strategy, reasoning)`, checking in this order:

1. `overall` below 0.40 → `re_read_first`
2. `context` below 0.60 → `re_read_first`
3. `uncertainty` above 0.50 → `bash_fallback`
4. `signal` below 0.60 → `bash_fallback`
5. `overall` 0.70 or above → `atomic_edit`
6. otherwise → `bash_fallback`

Because `memory` scores `context` 0.3, an edit from memory without turn numbers always gets
`re_read_first`. The two thresholds are attributes, `confidence_threshold_atomic` (0.70) and
`confidence_threshold_fallback` (0.40); the 0.60 and 0.50 cut-offs are fixed in the method.

## The three strategies

| Strategy | What it does |
|---|---|
| `atomic_edit` | Exact replacement. Fails, without writing, when `old_str` is absent or occurs more than once. |
| `bash_fallback` | Exact replacement of the first occurrence if `old_str` is present. Otherwise turns each literal space into `\s+` and replaces matches line by line, so a multi-line `old_str` that is not an exact match will not be found. Despite the name it runs in Python, not a shell. |
| `re_read_first` | Reads the file again; if `old_str` is present, runs `atomic_edit`, otherwise fails. |

In the flexible branch of `bash_fallback`, the CLI replaces every matching line while the
async `EditStrategyExecutor` replaces only the first.

## Python API

```python
import asyncio

from empirica.components.edit_verification import EditConfidenceAssessor, EditStrategyExecutor

assessor = EditConfidenceAssessor()
assessment = assessor.assess("app.py", old_str, context_source="view_output")
strategy, reasoning = assessor.recommend_strategy(assessment)

result = asyncio.run(EditStrategyExecutor().execute_strategy(strategy, "app.py", old_str, new_str))
# {"success": bool, "strategy_used": str, "message": str, "changes_made": bool}
```

`execute_strategy` is a coroutine. The command does not use it: it carries synchronous copies
of the three strategies in `empirica/cli/command_handlers/edit_verification_command.py`.

## What it does not do

- It records nothing durable. No reflex, artifact or calibration row is written for an edit
  (`EditStrategyExecutor.edit_attempts` exists but nothing appends to it), so predicted
  confidence is never compared with the outcome.
- The confidence numbers are heuristics, not measured success rates.

## Files and tests

```
empirica/components/edit_verification/
├── __init__.py               # exports EditConfidenceAssessor, EditStrategyExecutor
├── confidence_assessor.py    # the four signals and the strategy choice
└── strategy_executor.py      # the three strategies (async)

empirica/cli/parsers/edit_verification_parsers.py          # edit-with-confidence arguments
empirica/cli/command_handlers/edit_verification_command.py # the command

tests/components/edit_verification/
├── test_confidence_assessor.py
└── test_strategy_executor.py
```

```bash
pytest tests/components/edit_verification/ -q
```
