# Empirica Documentation

**Version:** 1.20.11 | **Status:** Production Ready

---

## Navigation

This folder contains technical documentation. For getting started:

| You Are | Go To |
|---------|-------|
| **New user** | [human/end-users/](human/end-users/) → Start with `01_START_HERE.md` |
| **Developer integrating AI** | [human/developers/](human/developers/) → Start with `CLAUDE_CODE_SETUP.md` |
| **AI loading context** | [architecture/](architecture/) → Start with `README.md` |

---

## Documentation Structure

```
docs/
├── human/                    # For human readers
│   ├── end-users/            # Installation, concepts, troubleshooting
│   └── developers/           # Integration, AI self-management, API
│       └── skills/           # Skill pipeline documentation
│
├── architecture/             # For AI context loading
│   ├── README.md             # Architecture index
│   ├── STORAGE_*             # Four-layer storage system
│   ├── SENTINEL_*            # Gate controller
│   └── NOETIC_PRAXIC_*       # Thinking phases
│
├── reference/                # API and configuration reference
│   ├── api/                  # Python API by module
│   └── epistemic/            # Epistemic vector reference
│
├── guides/                   # Workflow and upgrade guides
└── examples/                 # Configuration examples (YAML, JSON)
```

---

## Quick Links

### For Humans

| Guide | Purpose |
|-------|---------|
| [Getting Started](human/end-users/01_START_HERE.md) | First-time setup + plain-English overview |
| [Working Together](human/end-users/WORKING_TOGETHER.md) | How to talk with the AI: think problems through together, as pair programmers |
| [Epistemic Vectors](human/end-users/05_EPISTEMIC_VECTORS_EXPLAINED.md) | Understanding the 13 vectors |
| [Claude Code Setup](human/developers/CLAUDE_CODE_SETUP.md) | Developer integration |
| [Upgrading to 1.19](guides/UPGRADE_TO_1.19.md) | What 1.19 changes: work from earlier sessions stays in view, goal status history, one removed flag (older upgrade guides: [guides](guides/README.md#upgrading)) |

### For AI Systems

| Doc | Purpose |
|-----|---------|
| [Architecture Index](architecture/README.md) | All architecture docs |
| [Separation of Concerns](architecture/separation-of-concerns.md) | What goes where |
| [Storage Architecture](architecture/STORAGE_ARCHITECTURE_COMPLETE.md) | Four-layer data flow |
| [CLI Reference](human/developers/CLI_COMMANDS_UNIFIED.md) | All commands |
| [Test Quality Tools](human/developers/TEST_QUALITY_TOOLS.md) | What coverage cannot ask — could this test have failed? |

---

## Using docs-explain

Query documentation semantically:

```bash
# Topic lookup
empirica docs-explain --topic "epistemic vectors"
empirica docs-explain --topic "noetic and praxic phases"

# Question answering
empirica docs-explain --question "How do I create a session?"

# Check coverage
empirica docs-assess --summary-only
```

---

## Documentation Health

Run audits to check documentation health:

```bash
# Full health audit
python scripts/doc_health_audit.py

# Quick coverage check
empirica docs-assess --summary-only
```

**Current Status:** 90+ active docs across architecture, reference, guides, and human docs

---

**Website:** [getempirica.com](https://getempirica.com)
