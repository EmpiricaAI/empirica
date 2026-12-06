"""auth login --remote key hints (goal 686188a2, David 2026-12-06 via mesh-support prop_6nfymewa).

In a terminal: c copies the link (OSC 52, reaches the person's own clipboard over ssh and tmux), Enter prompts for the
code, q cancels. A paste arrives as a burst and is taken as the code, so a code that starts with 'c' is never mistaken
for the copy key. Without a terminal the plain prompt stays.
"""

from __future__ import annotations

import base64

import pytest

from empirica.core.auth import cortex_oauth as co

URL = "https://cortex.example/authorize?x=1"


def _drive(bursts, typed_rest=""):
    """Run the key loop on scripted bursts; returns (result, what went to the terminal)."""
    out = []
    feed = iter(bursts)
    result = co._read_code_with_keys(URL, read_burst=lambda: next(feed), write=out.append, read_line=lambda: typed_rest)
    return result, "".join(out)


def test_c_copies_the_link_with_osc52_then_a_paste_is_the_code():
    result, shown = _drive([b"c", b"abc123#state\n"])
    assert "\x1b]52;c;" + base64.b64encode(URL.encode()).decode() in shown
    assert result == "abc123#state"


def test_a_paste_starting_with_c_is_the_code_not_the_copy_key():
    result, shown = _drive([b"code9#st\n"])
    assert result == "code9#st" and "\x1b]52" not in shown


def test_enter_prompts_for_the_code():
    result, shown = _drive([b"\r"], typed_rest="xyz#s")
    assert result == "xyz#s" and "paste the code" in shown.lower()


def test_q_cancels():
    with pytest.raises(RuntimeError, match="cancelled"):
        _drive([b"q"])


def test_the_hint_names_the_keys():
    _result, shown = _drive([b"\r"], typed_rest="a#b")
    assert "c" in shown and "copy" in shown and "Enter" in shown and "q" in shown


def test_a_slow_paste_in_two_bursts_is_read_to_its_end():
    """1.17.23 sweep: 'CODE123#ab' then, 200 ms later, 'c-state' was cut at the first burst."""
    result, _shown = _drive([b"CODE123#ab"], typed_rest="c-state")
    assert result == "CODE123#abc-state"
