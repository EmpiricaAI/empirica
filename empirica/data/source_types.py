"""The closed list of source types (David 2026-12-21; Cortex stores source_type as a free string and has no objection).

The list is what is in use across this machine's practices (26 spellings; document 716, subagent_transcript 127, pointer 115,
design 18, reference 17, doc 15, article 12, tool 9 ...), with aliases for the drift. Only what ``source-add`` writes from now on is
normalised; old rows are never rewritten. An unknown value is refused with the list rather than becoming a new spelling."""

from __future__ import annotations

SOURCE_TYPES: tuple[str, ...] = (
    "document",
    "pointer",
    "reference",
    "subagent_transcript",
    "design",
    "article",
    "tool",
    "paper",
    "web",
    "code",
    "email",
    "meeting",
    "calendar",
    "api",
    "media",
    "contact",
    "organization",
    "profile",
    "publication",
    "github_issue",
    "internal_report",
    "data",
    "log",
    "peer_report",
    "blog",
    "engagement_brief",
)

#: Spellings that mean a listed type. An alias is never also a listed type.
ALIASES: dict[str, str] = {
    "doc": "document",
    "docs": "document",
    "pdf": "document",
    "url": "web",
    "official_doc": "reference",
    "peer-report": "peer_report",
}

DEFAULT_SOURCE_TYPE = "document"


def normalize_source_type(value: str | None) -> str:
    """The listed type for what was given: case and surrounding space ignored, an alias mapped, nothing given is a document.
    Raises ValueError, naming the list, for anything else."""
    text = (value or "").strip().lower()
    if not text:
        return DEFAULT_SOURCE_TYPE
    text = ALIASES.get(text, text)
    if text in SOURCE_TYPES:
        return text
    shown = (value or "").strip()[:40]
    raise ValueError(f"unknown source type {shown!r}: use one of {', '.join(SOURCE_TYPES)}")
