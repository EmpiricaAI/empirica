"""Skill management command parsers."""


def add_skill_parsers(subparsers):
    """Add skill management command parsers"""
    # Skill suggest command
    skill_suggest_parser = subparsers.add_parser("skill-suggest", help="Suggest skills for a task")
    skill_suggest_parser.add_argument("--task", help="Task description to suggest skills for")
    skill_suggest_parser.add_argument("--project-id", help="Project ID for context-aware suggestions")
    skill_suggest_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    skill_suggest_parser.add_argument("--verbose", action="store_true", help="Show detailed suggestions")

    # Skill fetch command
    skill_fetch_parser = subparsers.add_parser(
        "skill-fetch",
        help="Fetch and normalize a skill; with --cortex, read the skills and prompt layers Cortex serves this seat",
    )
    skill_fetch_parser.add_argument(
        "--name", help="Skill name (required with --url or --file; with --cortex, the skill or prompt layer to print)"
    )
    skill_fetch_parser.add_argument(
        "--cortex",
        action="store_true",
        help=(
            "Read from Cortex with this seat's sign-in, writing nothing: without --name, list the catalogue (skills with "
            "their fetch path, prompt layers with version and sha256); with --name, print that skill's SKILL.md or that "
            "prompt layer's markdown with its version. Exits 1 with a one-line reason when signed out or Cortex cannot "
            "answer, so a caller can fall back to its cache"
        ),
    )
    skill_fetch_parser.add_argument(
        "--harness", help="With --cortex: the harness whose catalogue to read (e.g. ecodex)"
    )
    skill_fetch_parser.add_argument(
        "--install-plugin",
        action="store_true",
        help=(
            "With --cortex: install or update Cortex's Claude Code plugin (its skills and monitors) in "
            "~/.claude/plugins/local/cortex, every file checked against the manifest's sha256; unchanged costs one request"
        ),
    )
    skill_fetch_parser.add_argument(
        "--approve-monitors",
        action="store_true",
        help="With --install-plugin: accept new or changed monitor commands (they run in every Claude Code session)",
    )
    skill_fetch_parser.add_argument(
        "--kind",
        choices=["skill", "prompt"],
        help="With --cortex and --name: which entry to print when the name is both a skill and a prompt layer",
    )
    skill_fetch_parser.add_argument("--url", help="URL to fetch skill from (markdown)")
    skill_fetch_parser.add_argument("--file", help="Local .skill archive file to load")
    skill_fetch_parser.add_argument("--tags", help="Comma-separated tags for the skill")
    skill_fetch_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    skill_fetch_parser.add_argument("--verbose", action="store_true", help="Show detailed output")

    # Skill extract command - extract decision frameworks from skill to YAML
    skill_extract_parser = subparsers.add_parser(
        "skill-extract", help="Extract decision frameworks from skill to meta-agent-config.yaml"
    )
    skill_extract_parser.add_argument("--skill-dir", help="Path to skill directory (with SKILL.md and/or references/)")
    skill_extract_parser.add_argument(
        "--skills-dir", help="Path to directory containing multiple skills (extracts all)"
    )
    skill_extract_parser.add_argument(
        "--output-file",
        default="meta-agent-config.yaml",
        help="Output YAML file path (default: meta-agent-config.yaml)",
    )
    skill_extract_parser.add_argument("--output", choices=["human", "json"], default="json", help="Output format")
    skill_extract_parser.add_argument("--verbose", action="store_true", help="Show detailed extraction progress")
