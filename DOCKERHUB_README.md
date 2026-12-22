# Empirica

**Epistemic self-assessment for AI agents.** Empirica measures what an AI working on a task knows and doesn't, before and
after each piece of work. It also keeps what the AI learned (findings, unknowns, dead ends, decisions) so the next
session can build on it.

[![GitHub](https://img.shields.io/badge/GitHub-EmpiricaAI%2Fempirica-blue)](https://github.com/EmpiricaAI/empirica)
[![PyPI](https://img.shields.io/pypi/v/empirica)](https://pypi.org/project/empirica/)
[![License](https://img.shields.io/badge/license-MIT-green)](https://github.com/EmpiricaAI/empirica/blob/main/LICENSE)

This image packages the `empirica` command-line tool. For what Empirica is and how to use it with Claude Code, read the
[project README](https://github.com/EmpiricaAI/empirica#readme); this page covers the image only.

## Tags

Each release publishes:

| Tag | Base |
|---|---|
| `latest`, `<version>` | Debian slim (`python:3.11-slim-bookworm`) |
| `<version>-alpine` | Alpine, a smaller image |

`<version>` is the PyPI version, for example `nubaeon/empirica:1.19.2` or `nubaeon/empirica:1.19.2-alpine`. The
[release list](https://github.com/EmpiricaAI/empirica/releases) shows them all.

From 1.20.4 the same images are also on GitHub's registry, under the same tags: `ghcr.io/empiricaai/empirica`.

## Run

The image runs as a non-root user (`empirica`) and keeps its data under `/data/.empirica` (`EMPIRICA_HOME`). Mount a
folder there so sessions and artifacts outlive the container. The default command prints the help. To run a command,
name it after the image, `empirica` included:

```bash
# Help
docker run --rm nubaeon/empirica:latest

# Start a session, keeping data in ./.empirica
docker run --rm -v "$(pwd)/.empirica:/data/.empirica" nubaeon/empirica:latest \
  empirica session-create --ai-id docker-agent --output json

# List sessions
docker run --rm -v "$(pwd)/.empirica:/data/.empirica" nubaeon/empirica:latest empirica sessions-list

# A shell in the Alpine image
docker run -it --rm -v "$(pwd)/.empirica:/data/.empirica" nubaeon/empirica:1.19.2-alpine /bin/sh
```

## Notes

- The Claude Code integration (hooks, the Sentinel, the statusline) runs where Claude Code runs. For that, install with
  `pip install empirica` and run `empirica setup-claude-code`. The image is for the CLI on its own: scripts, CI, a server.
- Licence: MIT. Source and issues: [github.com/EmpiricaAI/empirica](https://github.com/EmpiricaAI/empirica).
