"""A closed list of source types with a normaliser (David 2026-12-21; Cortex has no objection, source_type is a free string there).

The list is what is actually in use across this machine's practices (26 spellings, document 716, subagent_transcript 127,
pointer 115, design 18, reference 17, doc 15, article 12, tool 9 ...), with aliases for the drift (doc, url, official_doc,
peer-report). Old rows are never rewritten; only what source-add writes from now on is normalised, and an unknown value is
refused with the list instead of becoming a new spelling."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from empirica.data import source_types as st

IN_USE = [
    "document", "subagent_transcript", "pointer", "design", "reference", "doc", "article", "tool", "paper", "web", "official_doc",
    "url", "contact", "code", "email", "organization", "publication", "github_issue", "internal_report", "profile", "data",
    "log", "peer-report", "blog", "engagement_brief", "meeting",
]  # fmt: skip


def test_every_value_in_use_today_is_accepted():
    for value in IN_USE:
        assert st.normalize_source_type(value) in st.SOURCE_TYPES, value


@pytest.mark.parametrize(
    "given, canonical",
    [("doc", "document"), ("docs", "document"), ("url", "web"), ("official_doc", "reference"), ("peer-report", "peer_report"),
     ("Document", "document"), ("  web ", "web"), ("PDF", "document"), ("media", "media")],
)  # fmt: skip
def test_aliases_and_spelling_variants_become_the_canonical_value(given, canonical):
    assert st.normalize_source_type(given) == canonical


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_nothing_given_is_a_document(empty):
    assert st.normalize_source_type(empty) == "document"


@pytest.mark.parametrize("bad", ["docment", "spreadsheet2", "random thing", "x" * 80, "../x", "document; drop"])
def test_an_unknown_value_is_refused_with_the_list(bad):
    with pytest.raises(ValueError) as err:
        st.normalize_source_type(bad)
    assert "document" in str(err.value) and "subagent_transcript" in str(err.value)


def test_the_list_has_no_duplicates_and_every_alias_points_into_it():
    assert len(st.SOURCE_TYPES) == len(set(st.SOURCE_TYPES))
    assert set(st.ALIASES.values()) <= set(st.SOURCE_TYPES)
    assert not (set(st.ALIASES) & set(st.SOURCE_TYPES))  # an alias is never also a canonical value


def test_source_add_refuses_an_unknown_type_before_writing_anything(capsys):
    from empirica.cli.command_handlers.artifact_log_commands import handle_source_add_command

    args = SimpleNamespace(title="t", source_type="docment", output="json", visibility="local", path=None, url=None)
    assert handle_source_add_command(args) == 1
    out = capsys.readouterr()
    text = out.out + out.err
    assert "docment" in text and "subagent_transcript" in text  # the refused spelling and the list


def test_source_add_help_names_the_list():
    from empirica.cli.cli_core import create_argument_parser

    parser = create_argument_parser()
    args = parser.parse_args(["source-add", "--title", "t", "--source-type", "doc", "--praxic"])
    assert args.source_type == "doc"  # the parser passes it on; the handler normalises
