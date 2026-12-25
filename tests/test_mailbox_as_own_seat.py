"""``--as-org``: a mailbox command as the person's own seat in another organisation (Cortex, prop_ecrqqcppl5g5tbpz226ypqu4su).

Run through the command line's own parser against a small HTTP server that answers like Cortex and records what each request says
about who is asking."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from empirica.cli.cli_core import create_argument_parser
from empirica.cli.command_handlers import mailbox_commands as mc
from empirica.core import mesh_endpoint
from empirica.core.loop_scheduler import content_poll

SEATS = [
    {"org_id": "org-nle", "user_id": "u-nle", "mesh_id_prefix": "nle.david"},
    {"org_id": "org-easy", "user_id": "u-easy", "mesh_id_prefix": "easyai.david"},
]


@pytest.fixture
def cortex(tmp_path, monkeypatch):
    """(requests seen: [method, path, seat, body], the state the server answers from)"""
    seen: list[tuple] = []
    state: dict[str, Any] = {"seats": SEATS, "refuse": False, "practice": "lab"}

    class Server(BaseHTTPRequestHandler):
        def _answer(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _handle(self):
            sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seat, path = self.headers.get("X-Cortex-Act-As"), self.path.split("?")[0]
            seen.append((self.command, path, seat, json.loads(sent) if sent else None))
            assert self.headers["Authorization"] == "Bearer tok"
            org = {"u-nle": "nle", "u-easy": "easyai", None: "empirica"}[seat]
            if seat and state["refuse"]:
                return self._answer(401, {"error": "seat_not_granted"})
            if path == "/v1/users/me":
                return self._answer(
                    200,
                    {
                        "user_id": "u-home",
                        "tenant_slug": "david",
                        "assumable_seats": state["seats"],
                        "assumable_seats_further": state.get("further"),
                    },
                )
            if path == "/v1/users/me/roster":
                row = {
                    "slug": state["practice"],
                    "ai_id_short": state["practice"],
                    "ai_id_mesh": f"{org}.david.{state['practice']}",
                }
                tenants = [{"tenant_slug": "david", "projects": [row]}]
                return self._answer(200, {"self": {"tenant_slug": "david"}, "org": {"slug": org, "tenants": tenants}})
            if path.endswith("/inbox"):
                return self._answer(
                    200, {"proposals": [{"id": f"prop_{org}", "title": "t"}], **state.get("page", {"matched": 1})}
                )
            if path.endswith("/propose"):
                return self._answer(200, {"ok": True, "proposal_id": "prop_new"})
            if self.command == "GET":
                return self._answer(
                    200, {"id": "prop_x", "title": "t", "source_claude": f"{org}.ana.desk", "status": "accepted"}
                )
            return self._answer(200, {"ok": True, "is_archived": True, "status": "completed"})

        do_GET = do_POST = _handle

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(mesh_endpoint, "mesh_bearer", lambda *a, **k: {"url": url, "bearer": "tok"})
    monkeypatch.setenv("no_proxy", "*")
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("ai_id: lab\n")
    monkeypatch.chdir(tmp_path)
    content_poll.reset_canonical_cache()
    yield seen, state
    server.shutdown()
    server.server_close()


HANDLERS = {
    "poll": mc.handle_mailbox_poll_command,
    "show": mc.handle_mailbox_show_command,
    "reply": mc.handle_mailbox_reply_command,
    "archive": mc.handle_mailbox_archive_command,
}
COMMANDS = {
    "poll": ["poll"],
    "show": ["show", "prop_x"],
    "reply": ["reply", "--parent-id", "prop_x", "--summary", "done"],
    "archive": ["archive", "prop_x"],
}


def _run(verb, *extra):
    return HANDLERS[verb](create_argument_parser().parse_args(["mailbox", *COMMANDS[verb], *extra]))


@pytest.mark.parametrize("verb", COMMANDS)
@pytest.mark.parametrize("org", ["nle", "org-nle", "NLE"])
def test_every_request_after_the_lookup_says_the_seat_and_the_person_is_told(cortex, capsys, verb, org):
    seen, _state = cortex
    assert _run(verb, "--as-org", org) == 0
    assert seen[0][1:3] == ("/v1/users/me", None)  # asked as the person, whose seats they are
    assert len(seen) > 1 and {seat for _m, _p, seat, _b in seen[1:]} == {"u-nle"}
    assert "acting as nle.david (org-nle)" in capsys.readouterr().err
    assert mesh_endpoint.acting_as_seat() is None  # over with the command


@pytest.mark.parametrize("verb", COMMANDS)
def test_without_the_option_no_seat_is_ever_named(cortex, monkeypatch, capsys, verb):
    seen, _state = cortex
    for name in ("EMPIRICA_AS_ORG", "CORTEX_ACT_AS", "X_CORTEX_ACT_AS"):
        monkeypatch.setenv(name, "nle")
    assert _run(verb) == 0
    assert seen and {seat for _m, _p, seat, _b in seen} == {None} and "acting as" not in capsys.readouterr().err


def test_a_reply_is_from_the_practice_of_that_seat(cortex):
    seen, _state = cortex
    assert _run("reply", "--as-org", "easyai") == 0
    sent = next(body for _m, path, _s, body in seen if path.endswith("/propose"))
    assert sent["source_claude"] == "easyai.david.lab" and sent["target_claudes"] == ["easyai.ana.desk"]


def test_one_seats_address_is_not_remembered_for_another(cortex, capsys):
    for org, expected in (
        (None, "prop_empirica"),
        ("nle", "prop_nle"),
        ("easyai", "prop_easyai"),
        (None, "prop_empirica"),
    ):
        assert _run("poll", *(["--as-org", org] if org else [])) == 0
        assert expected in capsys.readouterr().out
    asked = [key[1] for key in content_poll._CANONICAL_AI_ID_CACHE]
    assert len(set(asked)) == 3


@pytest.mark.parametrize("verb", COMMANDS)
@pytest.mark.parametrize("org", ["acme", "", "david", "empirica"])
def test_an_organisation_without_a_seat_sends_nothing_and_names_those_there_are(cortex, capsys, verb, org):
    seen, _state = cortex
    assert _run(verb, "--as-org", org) == 1
    err = capsys.readouterr().err
    assert [path for _m, path, _s, _b in seen] == ["/v1/users/me"]
    assert "easyai.david, nle.david" in err and "Nothing was asked or sent" in err


def test_two_seats_that_match_are_not_guessed_between(cortex, capsys):
    seen, state = cortex
    state["seats"] = [*SEATS, {"org_id": "org-nle-2", "user_id": "u-easy", "mesh_id_prefix": "nle.david"}]
    for org in ("nle", "nle.david"):  # two organisations whose addresses begin alike
        assert _run("poll", "--as-org", org) == 1
        assert "more than one seat" in capsys.readouterr().err
    assert {path for _m, path, _s, _b in seen} == {"/v1/users/me"}
    assert _run("poll", "--as-org", "org-nle-2") == 0 and seen[-1][2] == "u-easy"  # the id tells them apart


@pytest.mark.parametrize("verb", COMMANDS)
def test_a_seat_cortex_refuses_is_a_failure_not_an_empty_inbox(cortex, capsys, verb):
    _seen, state = cortex
    state["refuse"] = True
    assert _run(verb, "--as-org", "nle") != 0
    assert "prop_new" not in capsys.readouterr().out


def test_a_reply_is_not_sent_under_this_folders_name_when_that_seat_has_no_such_practice(cortex, capsys):
    seen, state = cortex
    state["practice"] = "other"
    assert _run("reply", "--as-org", "nle") == 1
    assert "--source-claude" in capsys.readouterr().err and not any(p.endswith("/propose") for _m, p, _s, _b in seen)
    assert _run("reply", "--as-org", "nle", "--source-claude", "nle.david.other") == 0


@pytest.mark.parametrize("verb", COMMANDS)
def test_another_persons_granted_seat_has_to_be_named_whole(cortex, capsys, verb):
    """Cortex lists seats an admin granted beside the person's own, unmarked, and shows a granted one first."""
    seen, state = cortex
    state["seats"] = [{"org_id": "org-nle", "user_id": "u-nle", "mesh_id_prefix": "nle.frederike"}]
    for org in ("nle", "org-nle"):
        assert _run(verb, "--as-org", org) == 1
        assert "--as-org nle.frederike" in capsys.readouterr().err
    assert {path for _m, path, _s, _b in seen} == {"/v1/users/me"}
    assert _run(verb, "--as-org", "nle.frederike") == 0
    assert "acting as nle.frederike" in capsys.readouterr().err


def test_the_same_words_from_two_seats_are_two_replies(cortex):
    """Cortex gives back the first proposal for a key it has seen, so a shared key lost the second reply."""
    seen, _state = cortex
    for org in ("nle", "easyai", "nle"):
        assert _run("reply", "--as-org", org, "--target-claudes", "x.y.z") == 0
    keys = [body["payload"]["idempotency_key"] for _m, path, _s, body in seen if path.endswith("/propose")]
    assert keys[0] != keys[1] and keys[0] == keys[2]


def test_a_re_run_has_the_same_key_when_the_roster_no_longer_answers(cortex):
    """The message after an unanswered post says that running it again is safe."""
    seen, state = cortex
    for practice in ("lab", "gone"):  # the second time the address cannot be made whole
        state["practice"] = practice
        assert _run("reply", "--target-claudes", "x.y.z") == 0
    sent = [body for _m, path, _s, body in seen if path.endswith("/propose")]
    assert sent[0]["source_claude"] != sent[1]["source_claude"]
    assert sent[0]["payload"]["idempotency_key"] == sent[1]["payload"]["idempotency_key"]


@pytest.mark.parametrize("further", ["assumable_seats", "assumable_seats_further"])
def test_cortexs_mark_decides_what_is_ones_own(cortex, capsys, further):
    """Cortex 9d13c54f marks each seat, the person's own first. The mark and not the name: names can differ between organisations, and
    another person can have the same one."""
    seen, state = cortex
    own = {"org_id": "org-nle", "user_id": "u-nle", "mesh_id_prefix": "nle.dave", "own": True}
    granted = {"org_id": "org-nle", "user_id": "u-easy", "mesh_id_prefix": "nle.david", "own": False}
    state["seats"] = [own, granted] if further == "assumable_seats" else [own]
    state["further"] = [granted] if further == "assumable_seats_further" else []
    assert _run("poll", "--as-org", "nle") == 0 and seen[-1][2] == "u-nle"
    assert _run("poll", "--as-org", "nle.david") == 0 and seen[-1][2] == "u-easy"
    state["seats"], state["further"] = [granted], []
    capsys.readouterr()
    assert _run("poll", "--as-org", "nle") == 1 and "not your own" in capsys.readouterr().err


# ── a page of the inbox says that it is one ─────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("output", ["json", "human"])
def test_a_page_says_that_more_is_waiting(cortex, capsys, output):
    """One of 14 read as "one message": whether everything was answered could not be told."""
    _seen, state = cortex
    state["page"] = {"matched": 14, "has_more": True}
    assert _run("poll", "--limit", "1", "--output", output) == 0
    out = capsys.readouterr().out
    if output == "json":
        said = json.loads(out)
        assert (said["count"], said["matched"], said["has_more"], said["queried_as"]) == (
            1,
            14,
            True,
            "empirica.david.lab",
        )
        assert "--limit" in said["truncated_hint"]
    else:
        assert "14 match" in out and "PAGE" in out


def test_a_whole_inbox_and_an_older_cortex_claim_nothing_more(cortex, capsys):
    _seen, state = cortex
    state["page"] = {"matched": 1, "has_more": False}
    assert _run("poll") == 0
    assert "truncated_hint" not in json.loads(capsys.readouterr().out)
    state["page"] = {}  # says nothing about how many there are
    assert _run("poll") == 0
    assert not {"matched", "has_more", "truncated_hint"} & set(json.loads(capsys.readouterr().out))


def test_an_inbox_that_could_not_be_asked_for_is_not_an_empty_one(cortex, capsys):
    """Cortex answers a name it cannot place with no messages, which looks like no mail."""
    seen, state = cortex
    state["practice"] = "another"
    assert _run("poll") == 1
    said = json.loads(capsys.readouterr().out)
    assert said["ok"] is False and "NOT checked" in said["error"] and "proposals" not in said
    assert not [path for _m, path, _s, _b in seen if path.endswith("/inbox")]
