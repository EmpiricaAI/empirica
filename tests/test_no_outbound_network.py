"""The suite-wide guard against unit tests that measure this machine's network (tests/conftest.py, R5 test review)."""

from __future__ import annotations

import socket

import pytest


def test_an_outside_name_is_refused_in_a_unit_test():
    with pytest.raises(OSError, match="network disabled in unit tests"):
        socket.getaddrinfo("cortex.example", 443)


def test_the_loopback_still_resolves():
    assert socket.getaddrinfo("localhost", 80)


@pytest.mark.network
def test_a_network_marked_test_is_not_guarded():
    assert socket.getaddrinfo.__name__ != "guarded"
