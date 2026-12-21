"""Falsifier ids given by prefix (R5 test review: no ambiguous or short prefix was tested, so dropping the
several-matches refusal would land a verdict on whichever falsifier matched first)."""

from __future__ import annotations

import sqlite3

import pytest

from empirica.core.falsifiers import FalsifierRefused, _one_open


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE falsifiers (id TEXT, state TEXT)")
    c.executemany(
        "INSERT INTO falsifiers VALUES (?, ?)",
        [("abcdef12-0001", "registered"), ("abcdef12-0002", "registered"), ("zz_x%yyy-0003", "registered"), ("done1234-0004", "survived")],
    )  # fmt: skip
    return c


def test_a_prefix_shared_by_two_falsifiers_is_refused(conn):
    with pytest.raises(FalsifierRefused, match="more than one"):
        _one_open(conn, "abcdef12")


def test_a_unique_prefix_and_an_exact_id_resolve(conn):
    assert _one_open(conn, "abcdef12-0001") == "abcdef12-0001"
    assert _one_open(conn, "abcdef12-0002") == "abcdef12-0002"


def test_a_short_prefix_is_refused(conn):
    with pytest.raises(FalsifierRefused, match="too short"):
        _one_open(conn, "abcdef")


def test_like_wildcards_in_a_ref_are_literal(conn):
    with pytest.raises(FalsifierRefused, match="no falsifier"):
        _one_open(conn, "zz%x%yyy")  # a % must not match the _ and % actually stored
    assert _one_open(conn, "zz_x%yyy") == "zz_x%yyy-0003"


def test_an_adjudicated_falsifier_cannot_be_adjudicated_again(conn):
    with pytest.raises(FalsifierRefused, match="already survived"):
        _one_open(conn, "done1234")
