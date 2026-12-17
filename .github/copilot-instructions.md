# Copilot instructions: Empirica core

This repository is **Empirica core**, the measurement and calibration layer for AI work (Python, `empirica/`; tests in
`tests/`; docs in `docs/`).

- **Work tracking:** Empirica goals and tasks, not markdown TODOs. See [AGENTS.md](../AGENTS.md) for the commands.
- **Before committing:** `ruff check empirica/ tests/`, `ruff format --check`, `pyright`, and
  `python -m pytest tests -m "not integration" -n auto` must pass (CI runs the same).
- **Generated docs:** do not hand-edit the CLI reference (`docs/human/developers/CLI_COMMANDS_UNIFIED.md`) or the API
  reference's "Verified API surface" sections; `python scripts/release.py --docs` regenerates them.
- **Using Empirica itself in an AI session** (PREFLIGHT, CHECK, POSTFLIGHT, artifacts) needs its hooks, which Copilot does
  not run: install it with `pip install empirica` and `empirica setup --harness <harness>`; the workflow is described in
  [docs/human/end-users/](../docs/human/end-users/).

The Copilot system prompt this file held until 2026-12-17 described Empirica 1.6.6; it is kept in
`docs/archive/prompts/copilot-instructions-v1.6.6.md`.
