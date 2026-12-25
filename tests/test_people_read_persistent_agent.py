"""People read "persistent agent" where the text said "practitioner" (goal 6dc816dc). Technical names stay: the ``practitioner`` command,
columns, routes and files, which other programs use."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from empirica.cli.cli_core import create_argument_parser

ROOT = Path(__file__).resolve().parents[1]
TECHNICAL = re.compile(r"`[^`]*`|/v1/practitioners\S*|\w*_practitioner\w*|\bpractitioner_\w+|PRACTITIONER_\w+")
DEFINITION = (
    "is the expert that works in a practice. The practice keeps its role, memory and track record, so the agent carries on "
    "from one session to the next, whichever AI model runs it."
)


def _texts(parser: argparse.ArgumentParser, path: str = "empirica"):
    """(where, text) for every description, epilog and help a person can read under ``parser``."""
    yield path, f"{parser.description or ''} {parser.epilog or ''}"
    for action in parser._actions:
        if isinstance(action.help, str):
            yield f"{path} {'/'.join(action.option_strings) or action.dest}", action.help
        if isinstance(action, argparse._SubParsersAction):
            for choice in action._choices_actions:
                yield f"{path} {choice.dest}", choice.help or ""
            for name, sub in action.choices.items():
                yield from _texts(sub, f"{path} {name}")


def test_no_help_text_says_practitioner():
    texts = list(_texts(create_argument_parser()))
    assert len(texts) > 1000, "the walk no longer reaches the commands"
    assert [where for where, text in texts if re.search("practitioner", TECHNICAL.sub("", text), re.I)] == []


def test_no_user_guide_says_practitioner():
    """The CLI reference is generated from the help texts above."""
    guides = [ROOT / "README.md", *(ROOT / "docs" / "human").rglob("*.md"), *(ROOT / "docs" / "guides").glob("*.md")]
    guides = [g for g in guides if g.name != "CLI_COMMANDS_UNIFIED.md"]
    assert len(guides) > 20
    assert [g.name for g in guides if re.search("practitioner", TECHNICAL.sub("", g.read_text()), re.I)] == []


#: Where the technical word is the subject, with a note that says so.
KEEPS_THE_WORD = {"PRACTITIONER_IDENTITY.md", "PRACTITIONER_DELIBERATION_MODEL.md"}


def test_no_reference_page_or_skill_says_practitioner():
    skills = ROOT / "empirica" / "plugins" / "claude-code-integration" / "skills"
    pages = [
        p
        for folder in (
            ROOT / "docs" / "architecture",
            ROOT / "docs" / "reference",
            ROOT / "docs" / "foundation",
            ROOT / "empirica" / "core" / "cockpit" / "guide",
            skills,
            skills.parent / "templates",
        )
        for p in folder.rglob("*.md")
    ]
    assert len(pages) > 80
    allowed = re.compile(r"practitioner-uuid\S*|02-talking-with-a-practitioner\.md")
    said = [
        p.relative_to(ROOT).as_posix()
        for p in pages
        if p.name not in KEEPS_THE_WORD
        if re.search("practitioner", allowed.sub("", TECHNICAL.sub("", p.read_text())), re.I)
    ]
    assert said == []
    for name in KEEPS_THE_WORD:
        assert "> **Naming.**" in next(p for p in pages if p.name == name).read_text()


def test_the_definition_is_the_agreed_one_word_for_word():
    for name in ("README.md", "docs/human/end-users/MESH_CONCEPTS.md"):
        assert DEFINITION in (ROOT / name).read_text(), name
