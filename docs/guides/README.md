# Empirica Guides

**Workflow guides for Empirica.**

---

## Available Guides

| Guide | Description |
|-------|-------------|
| [COCKPIT.md](COCKPIT.md) | Bring up all your practices in one tmux layout with `empirica cockpit`: profiles, config, identity, refresh |
| [TMUX_MULTI_PANE_GUIDE.md](TMUX_MULTI_PANE_GUIDE.md) | Running multiple Claude Code instances with instance isolation |
| [PROJECT_SWITCHING_FOR_AIS.md](PROJECT_SWITCHING_FOR_AIS.md) | Authoritative guide to project context resolution and switching |
| [AUTO_ISSUE_CAPTURE_GUIDE.md](AUTO_ISSUE_CAPTURE_GUIDE.md) | Automatic bug/warning/TODO capture from sessions |
| [AGENT_PIPELINE.md](AGENT_PIPELINE.md) | From a review to fixed code with tiered agents (the `agent-pipeline` skill) |
| [AGENT_REVIEW.md](AGENT_REVIEW.md) | Reviewing agent threads after the fact: what an agent learned, rolled up from its transcript |

## Upgrading

Start with the guide for the release you are moving to; each covers the jump from the line before it.

| Guide | Covers |
|-------|--------|
| [UPGRADE_TO_1.20.md](UPGRADE_TO_1.20.md) | 1.19.x → 1.20: the session inbox is a plugin monitor, practice states, the security seat, 41 deprecations |
| [UPGRADE_TO_1.19.md](UPGRADE_TO_1.19.md) | 1.18.x → 1.19: lifecycle reads reach work from earlier sessions, goal status history, two automatic migrations, one removed flag |
| [UPGRADE_TO_1.18.md](UPGRADE_TO_1.18.md) | 1.17.x → 1.18: deprecated aliases, commands, flags and two skills removed, each with its replacement |
| [UPGRADE_TO_1.14.md](../archive/guides/UPGRADE_TO_1.14.md) (archived) | 1.13.x → 1.14: one behaviour change that refuses work in the safe direction |
| [UPGRADE_TO_1.13.md](../archive/guides/UPGRADE_TO_1.13.md) (archived) | 1.12.x → 1.13: two breaking changes, both in the safe direction |
| [UPGRADE_TO_1.11.md](../archive/guides/UPGRADE_TO_1.11.md) (archived) | 1.10.x → 1.11: no breaking changes |
| [UPGRADE_TO_1.10.md](../archive/guides/UPGRADE_TO_1.10.md) (archived) | 1.9.x → 1.10: the CLI rename that dropped `subtask` |

---

## Guide Philosophy

Guides in this directory are **task-oriented** rather than reference-oriented:

- **Guides** = "How to accomplish X" (step-by-step)
- **Reference** = "What does Y do?" (lookup)
- **Architecture** = "How does Z work?" (understanding)

For reference documentation, see [../reference/](../reference/).
For architecture documentation, see [../architecture/](../architecture/).
