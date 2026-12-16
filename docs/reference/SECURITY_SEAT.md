# Security seat

**Status:** in development for 1.20 (goals 71f180be, 60433401, d928f87c). What exists today is the install gate.

The security seat is a practice's opt-in security layer: a seat (a practice with specialised skills, preferably a local
model so it can work with secrets) plus hooks in the practice's sessions. It is not the Sentinel, which is a discipline
gate (rulings 2026-11-11 and 2026-12-10). Its scope grows from secrets, packages and package managers, URL sources and MCP
tools.

## Turning it on

```bash
empirica security-audit --seat on       # this practice: .empirica/security.yaml, and the hook in .claude/settings.local.json
empirica security-audit --seat status
empirica security-audit --seat off      # removes only the seat's hook
```

The hook names this machine's Python, so it goes in `.claude/settings.local.json` (personal, not committed); the command
warns when that file is not git-ignored. While the seat is off, nothing runs.

## Install gate

On every Bash command in a practice with the seat on, the gate looks for package installs (`pip`, `python -m pip`,
`uv pip`/`uv add`/`uv tool install`, `poetry add`, `pipenv install`, `pipx install`, `npm`/`pnpm`/`yarn`/`bun`
`install|i|add`, `cargo add|install`, `go get|install`). For each name it fetches from a registry (not a local path, a
requirements file, a VCS URL or a bare `npm install`), it checks the repo root's lockfiles and manifests
(`requirements*.txt`, `pyproject.toml`, `uv.lock`, `poetry.lock`, `pdm.lock`, `Pipfile.lock`, `package.json`,
`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `Cargo.toml`, `Cargo.lock`, `go.mod`).

A name the repo does not already depend on makes Claude Code **ask** before running the command, with what the public
registry says about it: that it does not exist, that it was first published fewer than 90 days ago, or that it had fewer
than 1,000 downloads in the last week (PyPI, npm, crates.io; 3-second timeout). AI assistants suggest package names that
do not exist, and attackers register the wrong ones; the question is the moment to check the name is the one you meant.

The gate asks; it never blocks. An error of its own never stops the command and is written to
`~/.empirica/logs/security-gate.log`.

## Next

MCP pinning (d928f87c): pin each approved MCP server's registration and refuse a silent change; secrets handling, URL
verification, the seat's skills and its model (71f180be).
