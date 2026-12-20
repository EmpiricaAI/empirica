"""display_class: how a source is shown, one function core owns and Cortex imports (goal 30306836, David 2026-12-03)."""

from __future__ import annotations

import pytest

from empirica.core.source_display import DISPLAY_CLASSES, display_class


@pytest.mark.parametrize(
    "mime, source_type, url, expected",
    [
        ("text/markdown", None, None, "markdown"),
        (None, "document", "docs/README.md", "markdown"),
        (None, None, "notes.markdown", "markdown"),
        ("text/plain", None, None, "text"),
        ("application/json", None, None, "text"),
        (None, None, "config.yaml", "text"),
        (None, "code", "src/app.py", "text"),
        ("image/png", None, None, "image"),
        (None, None, "https://example.com/diagram.svg", "image"),
        ("application/pdf", None, None, "pdf"),
        (None, None, "papers/paper.PDF", "pdf"),
        ("audio/mpeg", None, None, "audio"),
        (None, None, "talk.mp4", "video"),
        (None, "web", "https://example.com/post", "url"),
        (None, None, "http://example.com", "url"),
        ("application/zip", None, "bundle.zip", "file"),
        (None, None, None, "file"),
        (None, "meeting", None, "file"),
    ],
)
def test_display_class(mime, source_type, url, expected):
    assert display_class(mime, source_type, url) == expected


def test_the_mime_type_wins_over_the_extension():
    assert display_class("application/pdf", None, "https://example.com/view?id=1") == "pdf"
    assert display_class("text/plain", None, "report.pdf") == "text"


def test_mime_parameters_and_case_are_ignored():
    assert display_class("Text/Markdown; charset=utf-8", None, None) == "markdown"


def test_every_answer_is_in_the_closed_set():
    assert set(DISPLAY_CLASSES) == {"text", "markdown", "image", "pdf", "url", "audio", "video", "file"}


@pytest.mark.parametrize(
    "url, expected",
    [
        ("notes.md.bak", "file"),  # the extension is not the last one
        ("page.mdx", "file"),  # a longer extension sharing the prefix
        ("README", "file"),  # no extension at all
        ("happy", "file"),  # ends in a code extension's letters, without the dot
        ("notes.cmd", "file"),  # ends in "md" without the markdown dot (caught by the mutation check, goal bcfa8412)
        ("module.pyc", "file"),  # compiled, not text
        ("https://example.com/docs/guide.md?plain=1", "markdown"),  # a query after the path does not hide it
    ],
)
def test_extension_matching_does_not_fire_on_near_misses(url, expected):
    """The extension lists match the path's last extension only (registered in tests/test_matcher_inventory.py)."""
    assert display_class(None, None, url) == expected
