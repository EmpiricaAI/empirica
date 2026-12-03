---
name: source-show
description: "Use when the person asks to see, open, pull up or be sent a source or an artifact: 'show me that source', 'open it here', 'put it in the pane', 'send it to my phone', 'I'm heading out, send me X', 'can I read the original'. Maps their words to `empirica source-show <id> --to pane|browser|phone|auto`, says when to show the item rather than summarise it, and how local items, a missing pane and a person without Cortex are handled."
version: 1.0.0
---

# Showing a source or artifact

`empirica source-show <id>` puts one source or artifact in front of the person, by type (text, markdown, image, pdf,
link, audio, video, file). Use it when they want the **thing itself**. A summary in chat answers a question about it;
showing it answers "let me see it".

## Their words → the flag

| They say | Run |
|---|---|
| "show me", "open it", "let me see it" (no place named) | `--to auto` (the default) |
| "here", "in the terminal", "in the pane", "next to this" | `--to pane` |
| "in my browser", "open it properly" | `--to browser` |
| "send it to my phone", "I'm heading out", "for later" | `--to phone` |

`auto` uses the pane when the person is at the machine (a keypress in tmux within 10 minutes), the browser when no pane
runs, and the phone when they are away. The JSON result says where it went (`to`); tell them in one line.

## The id

A source id, its Cortex id, or an artifact id; a unique prefix of 8+ characters works. If you only have a title, find
the id first (`sources-map`, `project-search`); never guess one.

## When it does not go through

- **`no_pane`**: no artifacts pane is running. **Ask** before opening one; it changes their tmux layout. On yes, rerun
  with `--create-pane` (a split beside their pane, or a window in their tmux session). Otherwise offer `--to browser`.
- **`local` with `--to phone`**: a local item is not on Cortex. Show it here (`--to pane` or `--to browser`, which never
  leave the machine), or ask whether they want it shared first. Do not change its visibility on your own.
- **`no_cortex`**: no Cortex on this machine, so no phone; the pane and the browser still work.
- **`unreachable`**: they look away and the item cannot reach the phone; say so, do not retry.
- **"not available to you"** from Cortex: their access does not cover it. Say exactly that, never "not found".

## Rules

- One item per request; showing ten at once is a list, which belongs in chat.
- The phone link is read-only and valid 24 hours, and the notification carries no title (it could name a client).
- Do not render secrets: a CRM asset's `secret_ref` is not shown unless they ask for it by name.
