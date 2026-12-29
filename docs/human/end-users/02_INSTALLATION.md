# Installation Guide

**Time:** 5-10 minutes
**Prerequisites:** Python 3.11.5+, git

---

## Quick Install

### 1. Install the package
```bash
pip install empirica
```

> **Intel Macs (x86_64):** Empirica requires `cryptography>=50.0.0,<51`, the first
> release clear of CVE-2026-69247, -69248 and -69249, and the floor is deliberately
> not lowered. PyPI publishes macOS wheels for 49.x and 50.x for Apple Silicon only,
> so on an Intel Mac pip builds `cryptography` from its source distribution, which
> needs a Rust toolchain (`rustup`) installed first. If the install fails with a
> missing-wheel or Rust error, install Rust and retry.

### 2. Verify the CLI works
```bash
empirica --help
```

You should see the list of available commands.

### 3. Initialize a project in your repo
```bash
cd your-project           # must be a git repo or an existing directory
empirica project-init     # creates .empirica/ + .empirica/project.yaml (project identity)
```

This step creates the **project-local sessions database** that Empirica writes
to. Without it, every subsequent CLI command will fail with
`Cannot determine sessions.db path`.

### 4. (Claude Code users) Wire up the plugin integration

If you're using the Claude Code CLI (including with non-Anthropic models
via Ollama Cloud, etc.), run this once to install the Empirica plugin and
configure the statusline + hooks:

```bash
empirica setup
```

This is the machine-wide install (`--scope user`, the default): Empirica is
active in every Claude Code session on this machine. It copies the plugin files
into `~/.claude/plugins/local/empirica/`, registers the Sentinel, compact and
session-lifecycle hooks in `~/.claude/settings.json` beside any hooks you
already have, and adds Empirica's `statusLine` there unless you already have
one. The next time you launch `claude` inside an Empirica project, the
statusline shows up and `SessionStart` creates a session for you.

**Only in one repository.** If you already have a Claude Code setup and want
Empirica in some projects only, run setup inside that repository instead:

```bash
cd your-repo
empirica setup --scope project
```

That writes the hooks and status line into the repository's
`.claude/settings.local.json` (Claude Code's per-user settings, not committed),
runs them from the installed package, renders the prompt into
`.empirica/empirica-system-prompt.md`, and imports it from the repository's
`CLAUDE.md` with one line (a new `CLAUDE.md` also imports `AGENTS.md` when the
repository has one). `.gitignore` gains `.empirica/` (except `project.yaml`) and
`.claude/settings.local.json`. Nothing
under `~/.claude` changes, so Claude Code sessions in other directories run
without Empirica.

`CLAUDE.md` is usually committed while the prompt it imports is not: commit the
import line only if everyone working in the repository runs Empirica, or keep it
out of your commits. The line is added with the file's own line endings.

Re-running setup is safe in both scopes: Empirica's hooks are registered once,
and your own hooks and status line are left in place. `--force` clears
Empirica's own hook entries and registers them fresh, which is useful after an
upgrade changed them.

### 5. (Standalone users) Create your first session manually
```bash
# ai_id defaults to the project basename (set by project-init in step 3)
empirica session-create --ai-id $(basename $PWD)

# Output shows session_id and auto-detected project
```

Skip this if you're using Claude Code — the session-init hook from step 4
creates one automatically on `SessionStart`.

### 6. Verify it's working
```bash
empirica diagnose   # walks the full integration health — PASS/FAIL per check
```

If any check FAILs, the command prints an actionable hint pointing at the
next step. Especially useful if the statusline isn't showing up in Claude Code.

---

## Several practices on one machine (no Cortex)

Practices can hand work to each other on your own machine with nothing to
configure. Install with the API extra, then create practices with
`provision-practice` (or run the `/ewm-interview` skill, which offers a default
set: a coordinator, a support practice that looks after your machine, and
research, plus one practice per codebase you work on):

```bash
pip install "empirica[api]"
empirica provision-practice my-coordinator
empirica provision-practice my-research
```

With no Cortex configured, the first `provision-practice` installs and starts
the local server as a user service (`empirica serve-service install`: systemd-user
on Linux and WSL2, launchd on macOS; it binds 127.0.0.1 only). Elsewhere, or with
`--no-local-server`, start it yourself with `empirica serve`. Each practice
registers with it as `local.<you>.<practice>`, where `<you>` is
`EMPIRICA_LOCAL_USER` or your login name, and `<practice>` is the practice's
name lowercased, each run of characters other than `a-z`, `0-9` and `-` turned
into one hyphen, and hyphens trimmed from both ends (`My_Research` is
`my-research`). If the `[api]` extra is
missing, provisioning says so and installs nothing (when it can read which
Python the service will run; otherwise the error names the extra once the
server fails to start); if a serve service is already
installed but does not answer (an older version still running, or another
program on the port), it reports that rather than rewriting it. Running
`empirica serve-service install` yourself makes the same check: without the
`[api]` extra it refuses and prints the install command, instead of writing a
service that could never start.

A practice that provisioning has just created registers with `--reconcile`, so
if the server keeps a different id than the one posted, the new practice adopts
the server's id. A practice that was already registered is never re-keyed
automatically; the divergence is reported for you to decide on.

The server listens on port 8000, or on `EMPIRICA_SERVE_PORT` if it was set
when the service was installed; the port is fixed then, so to change it,
uninstall the service (`empirica serve-service uninstall`) and provision again
with the variable set, and set it wherever sessions start too. Leave
`EMPIRICA_LOCAL_USER` unset with the local server: the service's unit does not
set it, so the service may run without it and the addresses sessions use would
not be the server's. From inside a practice:

```bash
empirica mailbox send --to local.<you>.my-research --title "Question" --summary "..."
empirica mailbox poll                 # in my-research: the message is there
empirica mailbox reply --parent-id <id> --summary "..." --result shipped
```

The plugin's `/practice-mail` skill tells an AI when to send, how to answer and what a request without a
review gate means.

In a Claude Code CLI session the plugin follows `~/.empirica/loop_fires.log`
itself (`empirica mesh tail --here`), so a running session is woken when a message
for its practice arrives. In VS Code, the SDK and `-p` runs the SessionStart hook
asks the session to arm a Monitor instead, which lasts 30 minutes and is re-armed. Other
harnesses (codex, ecodex) are not woken this way: they see new messages with
`empirica mailbox poll`. Proposals pass automatically: the local server has no
review gate. A gate, people beyond you and organisations come with Cortex; once
`cortex.url` is set in `~/.empirica/credentials.yaml` (or `empirica auth login`),
the same commands use it instead. A message to an address outside `local.<you>.` answers "not
available on this server".

Goals are shared between practices on one machine with
`empirica goals-list --all-projects`, and knowledge with
`empirica project-search --global`.

Semantic search (`project-search`, and the related artifacts surfaced as you
work) needs a vector store and an embedding model. With no Cortex, the local
server provides both: it holds the vectors in `~/.empirica/vectors` and a
multilingual embedding model, downloaded once (about 135 MB), so a note
written in one language is found by a question in another. A Qdrant server,
Ollama or Cortex, when configured, is used instead. `empirica doctor` has a
semantic-search check, and `project-search` says when search is off and why.
After moving to Cortex, Cortex embeds what it receives with its own model;
`empirica project-embed` is for filling a Qdrant server you run yourself.
Upgrading from an earlier release: the model comes with the `api` extra, so
upgrade with `pip install --upgrade "empirica[api]"`.
Which embedding model suits which hardware, and how to change it:
[Embedding models](../../reference/EMBEDDING_MODELS.md).

## Installation Options

### Option 1: PyPI (Recommended)
```bash
# Latest stable release
pip install empirica

# Specific version
pip install empirica==1.20.10

# Upgrade to latest
pip install --upgrade empirica
```

### Option 2: Homebrew (macOS)
```bash
brew tap empiricaai/tap
brew install empirica
```

### Option 3: Docker
```bash
# Standard image
docker pull nubaeon/empirica:1.20.10

# Security-hardened Alpine (recommended)
docker pull nubaeon/empirica:1.20.10-alpine

# Run
docker run -it -v $(pwd)/.empirica:/data/.empirica nubaeon/empirica:1.20.10 /bin/bash
```

### Option 4: From Source
```bash
# Clone repository
git clone https://github.com/EmpiricaAI/empirica.git
cd empirica

# Install in development mode
pip install -e .

# Or install normally
pip install .
```

### Option 5: With extras
```bash
# Install with TUI support (empirica tui + empirica chat)
pip install "empirica[tui]"

# Install with vision support
pip install "empirica[vision]"

# Install with all extras
pip install "empirica[all]"
```

**Headless installs:** the base `pip install empirica` works in CI/CD,
containers, and other environments without a terminal. `empirica
status --json --all`, scanner verbs, and all CLI primitives function
without `textual`. Only `empirica tui` and `empirica chat` need the
`[tui]` extra.

---

## Configuration

### Optional: API Keys

If you plan to use external integrations (future features), create a credentials file:

```bash
mkdir -p ~/.empirica
cat > ~/.empirica/credentials.yaml << EOF
# Optional: For future integrations
openai_api_key: "your-key-here"
EOF
```

**Note:** This is optional. Empirica works without any API keys for core functionality.

### Optional: Git Configuration

For checkpoint and handoff features:

```bash
# Ensure git is configured
git config --global user.name "Your Name"
git config --global user.email "your@email.com"
```

---

## Directory Structure

After installation, Empirica creates directories on first use:

```
~/.empirica/                    # User-tenant data (shared across projects)
├── credentials.yaml            # Cortex + ntfy creds (optional)
├── workspace/workspace.db      # Cross-project registry + rollups
├── registry.yaml               # Daemon's served-project set
└── tty_sessions/               # TTY → claude_session_id mapping (transient)

<your-repo>/.empirica/          # Per-project data
├── project.yaml                # ✅ Committed — project identity
├── sessions/sessions.db        # ❌ Gitignored — sessions, transactions, artifacts
├── breadcrumbs.yaml            # ❌ Gitignored — per-AI calibration
└── config.yaml                 # ❌ Gitignored — path/runtime config

<your-repo>/.git/refs/notes/empirica/*  # Per-artifact git notes, grouped by type
```

**Note:** `.empirica/` is gitignored except for `.empirica/project.yaml`.

---

## Verification

### Test Basic Workflow
```bash
# 1. Create session
SESSION_ID=$(empirica session-create --ai-id test --output json | jq -r .session_id)

# 2. List sessions
empirica sessions-list

# 3. Show session
empirica sessions-show --session-id $SESSION_ID

# 4. Clean up (optional)
# Sessions are stored in SQLite, safe to leave them
```

### Check Command Groups
```bash
# Session commands
empirica sessions-list
empirica sessions-resume --ai-id test

# Project commands
empirica project-list

# Goal commands
empirica goals-list

# All working? You're good to go! ✓
```

---

## Troubleshooting

### Import Error
```bash
# Error: ModuleNotFoundError: No module named 'empirica'
# Solution: Ensure pip installed to correct Python environment

python --version      # Check Python version (3.11.5+ required)
which python          # Check Python path
pip show empirica     # Verify installation
```

### Database Error
```bash
# Error: sqlite3.OperationalError: unable to open database
# Solution: Check directory permissions

ls -la ~/.empirica/
chmod 755 ~/.empirica/
```

### Git Notes Error
```bash
# Error: fatal: ref refs/notes/empirica/findings does not exist
# Solution: Empirica creates one ref per artifact under its type on first log.
#          Just log any artifact to initialize:

empirica finding-log --finding "Init" --impact 0.1
git for-each-ref refs/notes/empirica/     # inspect what exists
```

### Command Not Found
```bash
# Error: empirica: command not found
# Solution: Add pip bin directory to PATH

# Find where pip installs binaries
pip show empirica | grep Location

# Add to PATH (bash)
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc

# Add to PATH (zsh)
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

---

## Platform-Specific Notes

### Linux
```bash
# Install system dependencies
sudo apt-get update
sudo apt-get install python3-pip python3-dev git

# Install Empirica
pip install empirica
```

### macOS
```bash
# Install via Homebrew (if needed)
brew install python git

# Install Empirica
pip3 install empirica
```

### Windows
```powershell
# Install Python from python.org (3.11.5+)
# Install git from git-scm.com

# Install Empirica
pip install empirica

# Note: Use PowerShell or Git Bash for best experience
```

---

## Development Installation

For contributors or advanced users:

```bash
# Clone repository
git clone https://github.com/EmpiricaAI/empirica.git
cd empirica

# Create virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or
venv\Scripts\activate     # Windows

# Install in development mode (with the test extras)
pip install -e ".[test]"

# Run tests
pytest tests/
```

---

## Optional Components

### Vision System (for slide assessment)
```bash
# Install vision extras
pip install empirica[vision]

# System dependencies
sudo apt-get install tesseract-ocr  # Linux
brew install tesseract              # macOS

# Test
python -m empirica.vision.slide_processor --help
```

---

## Uninstallation

```bash
# Undo what `empirica setup` wrote (plugin, hooks, config keys in ~/.claude).
# Prints the plan only; add --apply to actually remove.
# Only hooks and a status line that run from Empirica's plugin directory are
# removed; your own entries stay, and your CLAUDE.md is reported, not edited.
empirica setup --uninstall
empirica setup --uninstall --apply

# A project-scoped install is removed from inside that repository the same way.
# It removes .empirica/empirica-system-prompt.md and Empirica's hooks and status line in
# .claude/settings.local.json; the import line in CLAUDE.md is yours to remove.
# In both scopes the plan also reports the mcp__cortex__* permission setup granted:
# you may have added it yourself, so remove it only if you did not.
empirica setup --scope project --uninstall
empirica setup --scope project --uninstall --apply

# Uninstall package
pip uninstall empirica

# Remove user data (optional)
rm -rf ~/.empirica/

# Remove project data (optional)
# From each project directory:
rm -rf .empirica/
```

---

## Next Steps

- **Get started:** [01_START_HERE.md](01_START_HERE.md)
- **Learn the concepts:** [01_START_HERE.md](01_START_HERE.md)
- **See all commands:** [CLI Commands Unified](../developers/CLI_COMMANDS_UNIFIED.md)

---

## Getting Help

- **Issues:** Check [03_TROUBLESHOOTING.md](03_TROUBLESHOOTING.md)
- **Documentation:** Browse `docs/` directory
- **Source code:** [github.com/EmpiricaAI/empirica](https://github.com/EmpiricaAI/empirica)

---

**Installation complete!** Start with `empirica session-create --ai-id myai` and check [01_START_HERE.md](01_START_HERE.md) for next steps.
