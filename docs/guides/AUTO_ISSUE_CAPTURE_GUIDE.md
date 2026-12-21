# Auto Issue Capture

> **Deprecated in 1.20.0, removed in 1.21.0:** `issue-export`, `issue-handoff`, `issue-show`, `issue-stats`. What this page says about them stops applying in 1.21.0; see the [1.20 upgrade guide](UPGRADE_TO_1.20.md#deprecated-removed-in-1210).

Empirica records errors it runs into as **issues**, in the session database, so they can be
triaged, handed to another AI, and resolved later instead of being lost in scrollback. Most
issues arrive without anyone asking: when an `empirica` command fails, the failure becomes a
row. The `issue-*` verbs list, hand off and resolve them.

Code: `empirica/core/issue_capture.py` (the service), `empirica/cli/command_handlers/issue_capture_commands.py`
(the verbs).

---

## Where issues come from

| Source | When | Severity |
|---|---|---|
| A failing `empirica` command | The CLI error handler captures the failure, against the command's session or else the most recent open session. | `high`; `low` when the command only rejected bad input (an unknown id, an invalid argument) |
| A logged `ERROR` or `CRITICAL` | Only in a process where the capture hooks are installed (below). | `high` / `blocker` |
| A logged `WARNING` that looks like an error | Same hooks; only warnings whose text contains an error word ("failed", "not found", "timeout", ...) are kept. | `medium` |
| An uncaught exception | Same hooks; they wrap `sys.excepthook`. | `blocker` |
| An explicit call from code | `capture_error`, `capture_warning`, `capture_todo`, ... (below). | as given |

The logging and exception hooks are installed by `session-create` and `project-bootstrap`, and
each `empirica` command is its own short process, so in the CLI they cover only what those two
commands log while they run. Errors in any other command reach the table through the CLI error
handler, the first row. A long-running process that wants the hooks installs them itself
(`install_auto_capture_hooks`, below).

Each issue stores the message, its category and severity, the code location (`file:line`), a
stack trace, and a JSON `context`. When no context is passed, the caller's local variables are
captured (strings, numbers, lists and dicts, truncated to a few hundred characters; names
starting with `_` are skipped), so **an issue can contain values from the code that raised
it**. Read one before exporting it to anyone.

## Where they surface

- `empirica project-bootstrap` includes up to 10 open issues for the project (anything not
  `resolved` or `wontfix`).
- `scripts/release.py --prepare` stops while any issue is `new` with severity `high` (it runs
  `empirica issue-list --status new --severity high`). Fix or resolve them, then continue with
  `--publish`.

---

## The verbs

All of them print JSON by default; pass `--output human` for a readable form.

### issue-list

```bash
empirica issue-list                                  # every issue in this project's database
empirica issue-list --project-id <project>           # one project, all its sessions
empirica issue-list --session-id <SESSION_ID>        # one session
empirica issue-list --status new --severity high     # what the release gate checks
```

Filters: `--status {new,investigating,handoff,resolved,wontfix}`,
`--category {bug,error,warning,deprecation,todo,performance,compatibility,design,other}`,
`--severity {blocker,high,medium,low}`, `--limit N` (default 100).

### issue-show

```bash
empirica issue-show --session-id <SESSION_ID> --issue-id <ISSUE_ID>
```

### issue-handoff and issue-export

```bash
# Mark an issue for another AI (sets status to handoff)
empirica issue-handoff --session-id <SESSION_ID> --issue-id <ISSUE_ID> --assigned-to <AI_ID>

# That session's issues handed to that AI, as one JSON document
empirica issue-export --session-id <SESSION_ID> --assigned-to <AI_ID> > handoff.json
```

The export is a file you pass on yourself; nothing sends it. The receiving AI can also find
the issues with `issue-list --status handoff` if it shares the database.

### issue-resolve

```bash
empirica issue-resolve --session-id <SESSION_ID> --issue-id <ISSUE_ID> --resolution "What fixed it"
```

`--issue-id` accepts the short id that `issue-list` and the release gate print, not only the
full UUID. A resolve that matches no issue reports failure rather than success.

### issue-stats

```bash
empirica issue-stats --session-id <SESSION_ID>
```

Counts of the session's issues by status.

`issue-show`, `issue-handoff`, `issue-export`, `issue-resolve` and `issue-stats` all require
`--session-id`. `issue-show`, `issue-export` and `issue-stats` only see issues captured in that
session; handoff and resolve update the issue by id whichever session captured it.

---

## Capturing from code

The service is a process-wide singleton. `get_auto_capture()` returns it only after
`initialize_auto_capture(session_id)` has run in the same process (the CLI does this inside
`session-create` and `project-bootstrap`); otherwise it returns `None`.

```python
from empirica.core.issue_capture import (
    IssueCategory,
    IssueSeverity,
    get_auto_capture,
    initialize_auto_capture,
)

capture = get_auto_capture() or initialize_auto_capture(session_id)

try:
    result = risky_operation()
except Exception as e:
    capture.capture_error(
        message=f"risky_operation failed: {e}",
        severity=IssueSeverity.MEDIUM,
        category=IssueCategory.ERROR,
        exc_info=e,
    )
    result = fallback()

capture.capture_warning("Slow response (2.3s)", category=IssueCategory.PERFORMANCE)
capture.capture_todo("Add an index on created_at", priority="high")
capture.capture_assertion_failure("cache_warm", "continuing with a cold cache")
capture.capture_performance_issue("load_index", actual_ms=1840.0, expected_ms=500.0)
```

Every `capture_*` call returns the new issue's id. `capture_warning` always records severity
`low`; `capture_todo` maps `priority` (`high`/`medium`/`low`) to severity and uses category
`todo`; `capture_assertion_failure` uses category `bug`; `capture_performance_issue` uses
category `performance`.

To get the automatic capture described above in your own process, pass the service to
`install_auto_capture_hooks(capture)`: it adds the logging handler to the root logger and wraps
`sys.excepthook`.

---

## Vocabulary

**Severity:** `blocker` (prevents work), `high`, `medium`, `low`.

**Category:** `bug`, `error`, `warning`, `deprecation`, `todo`, `performance`,
`compatibility`, `design`, `other`.

**Status:** `new` (captured), `investigating`, `handoff` (assigned to another AI),
`resolved`, `wontfix`. The verbs set `handoff` and `resolved`; nothing in the CLI sets
`investigating` or `wontfix`.

## Storage

Issues live in the `auto_captured_issues` table of the project's session database
(`.empirica/sessions/sessions.db`, or the database `EMPIRICA_SESSION_DB` names). Columns:
`id`, `session_id`, `severity`, `category`, `code_location`, `message`, `stack_trace`,
`context`, `status`, `assigned_to_ai`, `root_cause_id`, `resolution`, `created_at`,
`updated_at`. No verb sets `root_cause_id`.

```bash
sqlite3 .empirica/sessions/sessions.db \
  "SELECT severity, status, COUNT(*) FROM auto_captured_issues GROUP BY 1, 2"
```
