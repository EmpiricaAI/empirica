# End-User Documentation

**Getting-started guides and conceptual explanations for Empirica users.**

---

## Recommended Reading Order

1. **[01_START_HERE.md](01_START_HERE.md)** — Entry point + 3-step quick start
2. **[02_INSTALLATION.md](02_INSTALLATION.md)** — All install options + verification
3. **[FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md)** — Modern setup flow (`project-init` + `setup-claude-code`)
4. **[WORKING_TOGETHER.md](WORKING_TOGETHER.md)** — How to talk with the AI: pair programming, not directed assistance
5. **[04_QUICKSTART_CLI.md](04_QUICKSTART_CLI.md)** — Day-to-day CLI patterns
6. **[05_EPISTEMIC_VECTORS_EXPLAINED.md](05_EPISTEMIC_VECTORS_EXPLAINED.md)** — The 13 vectors

---

## All Guides

### Getting Started
| File | Purpose |
|------|---------|
| `01_START_HERE.md` | 3-step entry + foundation five vectors |
| `02_INSTALLATION.md` | PyPI / Homebrew / Docker / source installs |
| `03_TROUBLESHOOTING.md` | Common errors + fixes |
| `04_QUICKSTART_CLI.md` | CLI patterns for everyday use |
| `FIRST_TIME_SETUP.md` | Modern setup walkthrough |

### Conceptual
| File | Purpose |
|------|---------|
| `05_EPISTEMIC_VECTORS_EXPLAINED.md` | The 13 vectors — Foundation / Meta / Phase-dependent |
| `WORKING_TOGETHER.md` | Collaboration principles: open a problem not an order, investigate first, predicted answers, pushback both ways |
| `EMPIRICA_NATURAL_LANGUAGE_GUIDE.md` | How to guide an AI in natural language through the investigate → act cycle |
| `ECOSYSTEM_OVERVIEW.md` | Where data lives (per-project / user-tenant / workspace) |

### Workflows
| File | Purpose |
|------|---------|
| `SESSION_GOAL_WORKFLOW.md` | Sessions, transactions, goals, tasks |
| `PROJECT_MANAGEMENT_FOR_USERS.md` | Project model + auto-detection + workspace |
| `PRACTICE_INSTRUCTIONS.md` | A practice's own instructions: the generated facts file and its `CLAUDE.md` |

### Mesh & Coordination
| File | Purpose |
|------|---------|
| `MESH_CONCEPTS.md` | Why the mesh is different — persistent agents and practices, and epistemic actionable knowledge as the payload |
| `MESH_SETUP.md` | How to set up the optional cortex / extension / ntfy layers on top of core |

### Integrations
| File | Purpose |
|------|---------|
| `BEADS_QUICKSTART.md` | Optional BEADS issue tracker integration + `goals-ready` (BEADS-unblocked + epistemically fit work) |

---

## Quick Commands

After install + `empirica project-init`:

```bash
# Sanity check
empirica diagnose

# Bootstrap project context
empirica project-bootstrap

# Open a measurement window
empirica preflight-submit -

# Log artifacts as you work
empirica finding-log --finding "..." --impact 0.7
empirica goals-create --objective "..." --description "..."

# Close the window
empirica postflight-submit -

# Search across what you've learned
empirica project-search --task "..."           # this project
empirica project-search --task "..." --global  # cross-project
```

---

**Need help?** Start with [03_TROUBLESHOOTING.md](03_TROUBLESHOOTING.md)
or run `empirica diagnose`.
