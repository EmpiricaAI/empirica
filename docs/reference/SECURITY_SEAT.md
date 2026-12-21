# Security seat

**Status:** shipped in 1.20.0: the install gate and MCP pinning, both opt-in (`empirica security-audit --seat on`).

The security seat is a practice's opt-in security layer: a seat (a practice with specialised skills, preferably a local
model so it can work with secrets) plus hooks in the practice's sessions. It is not the Sentinel, which is a discipline
gate (rulings 2026-11-11 and 2026-12-10). Its scope grows from secrets, packages and package managers, URL sources and MCP
tools.

## Turning it on

```bash
empirica security-audit --seat on       # this practice: .empirica/security.yaml, the hooks in .claude/settings.local.json,
                                        # and every MCP server registered now is pinned (approved)
empirica security-audit --seat status   # what is pinned, changed since pinned, or not pinned
empirica security-audit --mcp-pin NAME  # approve a server's current registration (no NAME: all)
empirica security-audit --seat off      # removes only the seat's hooks; the pins stay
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

## MCP pinning

Empirica has no MCP server of its own; this guards the third-party MCP servers a person has registered in Claude Code
(connectors they added, in `~/.claude.json` or a repo's `.mcp.json`).

An MCP server's registration (the command it runs, its arguments, URL and transport, and the names of its environment
variables and headers) can change without anyone noticing, and a changed server can expose different tools under names the
AI already trusts. With the seat on, a hook on every MCP tool call compares the server's registration with its pin:

- **changed since it was pinned**: the call is **refused**, with what changed (`args: [...] -> [...]`), until you re-approve it
  with `security-audit --mcp-pin NAME`;
- **registered but never pinned**: Claude Code **asks**;
- **unchanged**: silent.

Registrations are read in Claude Code's precedence: this practice's entry in `~/.claude.json` (and, since 1.20.1, the entry
of the subfolder a session was started in), the repo's `.mcp.json`, the user's global servers. A tool is matched to its
server by the server key's prefix in `mcp__<server>__<tool>`; when two registered servers both prefix the tool (look-alike
names such as `my.server` and `my_server`, or nested ones such as `my` and `my__server`) the call is refused, naming both. A pin never stores the values of environment variables or headers (secrets live there), so rotating
a token does not trip it. MCP tools that do not come from these files (plugin servers, claude.ai connectors) are outside the
pin for now. Pinning the tool definitions themselves (each server's tools/list) is the next step.

## Next

Pinning MCP tool definitions (tools/list), not only registrations; secrets handling, URL
verification, the seat's skills and its model (71f180be).
