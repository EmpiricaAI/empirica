"""sources-check suggests a URL for a source whose locator is only a title (goal e48f3a0f): research had 17 such
sources after gardening, for pages it had read but whose address it no longer held. The suggestion comes from the pages
the practice read, matched on the site name and distinctive address words; it is a suggestion, never applied."""

from __future__ import annotations

from empirica.core import web_sources as ws


def test_the_page_whose_site_the_title_names_is_suggested(monkeypatch):
    reads = {
        "https://www.langdock.com/pricing": {"conversations": {"c"}, "reads": 2},
        "https://www.hetzner.com/dedicated-rootserver/gex131/": {"conversations": {"c"}, "reads": 1},
        "https://docs.mistral.ai/getting-started/models": {"conversations": {"c"}, "reads": 1},
        "https://mistral.ai/pricing": {"conversations": {"c"}, "reads": 3},
    }
    monkeypatch.setattr(ws, "practice_reads", lambda root, days=90: reads)
    got = ws.suggest_urls(["Langdock pricing (EUR/user/month)", "Hetzner GEX131 GPU server", "Kaseya overview"], "/p")
    assert got["Langdock pricing (EUR/user/month)"][0] == "https://www.langdock.com/pricing"
    assert got["Hetzner GEX131 GPU server"][0] == "https://www.hetzner.com/dedicated-rootserver/gex131/"
    assert got["Kaseya overview"] == []  # never read: nothing to suggest


def test_a_title_naming_a_site_twice_gets_the_best_page_first(monkeypatch):
    reads = {
        "https://docs.mistral.ai/getting-started/models": {"conversations": {"c"}, "reads": 1},
        "https://mistral.ai/pricing": {"conversations": {"c"}, "reads": 3},
    }
    monkeypatch.setattr(ws, "practice_reads", lambda root, days=90: reads)
    got = ws.suggest_urls(["Mistral models pages"], "/p")["Mistral models pages"]
    assert got[0] == "https://docs.mistral.ai/getting-started/models" and len(got) <= 3


def test_naming_the_site_alone_is_not_enough(monkeypatch):
    reads = {
        "https://legal.mistral.ai/terms/commercial-terms-of-service": {"conversations": {"c"}, "reads": 3},
        "https://www.linkedin.com/legal/ads-policy": {"conversations": {"c"}, "reads": 1},
        "https://gen-europa.com/": {"conversations": {"c"}, "reads": 1},
    }
    monkeypatch.setattr(ws, "practice_reads", lambda root, days=90: reads)
    got = ws.suggest_urls(["Mistral Data Processing Addendum", "Servifone listings (LinkedIn company page)",
                           "Gen-Europa home"], "/p")  # fmt: skip
    assert got["Mistral Data Processing Addendum"] == []
    assert got["Servifone listings (LinkedIn company page)"] == []
    assert got["Gen-Europa home"] == []  # 'gen' is too short to name the site; nothing else matches


def test_the_site_name_in_the_address_does_not_count_twice(monkeypatch):
    reads = {"https://docs.mistral.ai/models/mistral-large-4-0": {"conversations": {"c"}, "reads": 1}}
    monkeypatch.setattr(ws, "practice_reads", lambda root, days=90: reads)
    assert ws.suggest_urls(["Mistral zero data retention"], "/p")["Mistral zero data retention"] == []
