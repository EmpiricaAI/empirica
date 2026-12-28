---
name: source-show
description: "Use when the person asks to see, open, pull up, send or share a source or an artifact: 'show me that source', 'open the pricing doc', 'put it in the pane', 'send it to my phone', 'I'm heading out, send me X', 'can I read the original'. Maps their words to `empirica source-show` (--query or an id, --to pane|browser|phone|auto) or, on a seat with only the Cortex connector, to cortex_send_to_phone; finds the item by words and asks one predictive question when unsure; covers local items, a missing pane and a seat without Cortex; and the rest of a source's life: cite, register, find, check, re-point, archive, sync."
version: 1.7.0
---

# Showing a source or artifact

Put one source or artifact in front of the person, rendered by type (text, markdown, image, pdf, link, audio, video,
file), when they want the **thing itself**. A summary in chat answers a question about it; showing it answers "let me
see it". One item per request: ten items are a list, and a list belongs in chat.

## Which seat you are on

| You have | Use |
|---|---|
| The `empirica` CLI (Claude Code with the core plugin) | `empirica source-show`, below: pane, browser or phone |
| Only the Cortex connector (claude.ai, Cowork, a phone) | `cortex_send_to_phone(kind, ref, practice?, to?)`: phone only; `kind` is `source` or `artifact`; `to` shares it |

## Find the item

If they name it by words, pass the words: `empirica source-show --query "pricing model"`. The practice ranks what
matches (titles count most).
- **A clear winner** is shown at once; say in one line which item it was.
- **`error: ambiguous`** returns the candidates, most likely first, with `recommended`. Ask **one** question with the
  recommended item as the first option marked *(Recommended)* and the others after it. Never ask a bare "which one?".
- **`error: no_match`**: say so, and ask what else they remember of it.

With an id (a source id, its Cortex id, or an artifact id; a unique prefix of 8+ characters works), pass it directly.
An artifact shows the sources it cites; "open what that finding came from" is `source-show <artifact id> --cited`.
Never guess an id. On a connector-only seat, find the id with the connector's search first, and ask the same predictive
question when several fit.

## Their words → where it goes

| They say | Run |
|---|---|
| "show me", "open it" (no place named) | `--to auto` (the default) |
| "here", "in the terminal", "in the pane", "next to this" | `--to pane`: markdown, code and tables go to the cockpit's docs pane when the window has one (markdown, through `cockpit-doc`) and otherwise open with glow or bat in this tmux window's shell pane (the docs pane is never typed into); images, PDFs and links in the cockpit's artifacts tab |
| "in my browser", "open it properly" | `--to browser` |
| "send it to my phone", "I'm heading out", "for later" | `--to phone` |
| "share it with Bob", "send this to the client's team" | `--share-with <org.tenant.practice>` |

`auto` uses the pane when the person is at the machine (a tmux keypress in the last 10 minutes), the browser when no
pane runs, and the phone when they are away (a local item stays here unless `--upload-once`). The JSON says where it went (`to`); tell them in one line.

## When it does not go through

- **`no_pane`**: neither pane its type needs runs (a docs pane for markdown, or a free shell pane in this window for text, the artifacts tab for
  what a browser renders), and no viewer pane either. **Ask** before opening one, because it changes their tmux layout.
  On yes, rerun with `--create-pane`; otherwise offer `--to browser` (the page opens from `~/Downloads/empirica-show`).
- **A local item to the phone** (`error: local`): it is refused by default, because a local item never leaves the
  machine unasked (David 2026-12-05). Suggest promoting it to shared first (lasting access, and it can then reach the
  phone; a visibility change). Only for what must stay private (client, personal or contact data) offer `--upload-once`:
  a copy for them alone, deleted by Cortex after 24 hours, while the item stays local and out of Cortex's catalogue.
  In a list of several refs, `--upload-once` carries the local ones inside the one list (one notification); never with `--share-with`.
  Ask as one question with sharing as the recommended option; never change its visibility on your own. `--to pane` and `--to browser` never leave the machine, and `--to auto` keeps a local item here.
  `too_large` or `limit_reached`: say so and offer the browser.
- **`no_cortex`**: no Cortex on this machine, so no phone; the pane and the browser still work, and `--to auto`
  uses them even when the person is away.
- **"not available to you"**: Cortex cannot show it to them: their access does not cover it, or a shared item has not
  reached Cortex yet (a sync-push sends it). Say exactly that, never "not found"; offer the pane or the browser here.

## Keeping sources alive

Showing is one moment in a source's life. The rest, each one command:

| Moment | Run |
|---|---|
| An artifact came from something read | `--cite-url "<path or url>"` on the log (`--cite "<title>"` optional: a public web page gives its title and a snapshot of what it said, registered shared); or `source-add` then `--source <id>`. POSTFLIGHT lists the web pages the transaction fetched that look like sources, each with a one-call link. A practice with `sources: {citations: held}` refuses POSTFLIGHT until search-tagged artifacts link one |
| A document was produced (doc, PDF, `.md`, Claude artifact) | `source-add --path\|--url ... --praxic [--importance core\|supporting\|peripheral]`; the hook prints it, POSTFLIGHT checks it (and lists documents that arrived by shell) |
| Find what exists | `sources-map` (`--global` across practices; `--global --query` by words); `sources-map --bibliography --goal-id <id>\|--document <path>` for a numbered bibliography |
| Check, fix, judge | `sources-check`: missing, moved and changed files, the most-cited unreviewed sources, web pages read again and again, importance groups to ask, archive candidates, sources owned by another practice. `--apply` fixes what is safe (certain moves, changed content, inferred goal links) |
| A file moved | `source-update --source-id <id> --url <new path or url>`; a file in another practice's repository: `--url practice://<owner>/<its source id>` |
| You read it and judged it | `source-update --source-id <id> --review valid\|stale\|superseded\|irrelevant` |
| A client asks that a copy not be kept | `source-update --source-id <id> --delete-snapshot --reason "<who, why>"` (the citation stays) |
| The same thing registered twice | Registering again is safe: the same web page, or the same file, returns the source that is there (`already_registered`). `sources-check --merge` lists copies from before, `--apply` moves their citations to the oldest and archives the rest; copies shared differently wait for the person. Look at the list first |
| Gone, replaced or wrong | `source-archive --source-id <id> --reason user_deleted\|file_missing\|url_unreachable\|superseded` (`superseded` needs `--target-id`) |
| Shared sources not on Cortex yet | Since 1.20.2 a source's text goes up by itself when it is shared (source-add or a visibility change), and since 1.20.3 a body that falls behind its file is replaced, a share-time upload that failed is retried and a text Cortex is asked for is sent: `empirica sources-reconcile --sync-bodies`, started at session start. The old default-shared backlog does not go by itself: `sources-reconcile --register-shared`, then review the dry run of `--apply --push-bodies` before running it, and set what should not be readable to local first. Audio is sent within Cortex's 50 MB cap; only video stays a link. |
| Old findings cite by text, not by link | `sources-reconcile --backfill-citations` turns them into `sourced_from` edges |

## Rules

- The phone link is read-only, valid 24 hours, and opens without a sign-in: say plainly that anyone they forward it to
  can see the item. The notification carries no title, because a title can name a client.
- A web address opens directly on the phone; a file Cortex does not hold shows an honest page with the original link.
- Sharing with a person sends them the same one-item 24 h link, resting on your access (it opens nothing if you lose
  it). Find their seat with `empirica practice-context --ai-id <name>` (`ai_id_mesh`); never guess it. A local item is
  not shared: offer to share it with the organisation first. Lasting access is a visibility change, never a share.
- Do not render secrets: a CRM asset's `secret_ref` stays hidden unless they ask for it by name.
