"""Parsers for `empirica practice ...` (practice-states spec v1.0, goal 512d7727)."""

from __future__ import annotations


def add_practice_parsers(subparsers) -> None:
    root = subparsers.add_parser("practice", help="A practice's declared state: active, standby or dormant")
    subs = root.add_subparsers(dest="practice_action", metavar="action")
    st = subs.add_parser(
        "state",
        help="Read or set a practice's state (active, standby, dormant); with no state, prints it",
        description=(
            "A practice with no declared state is active. dormant pauses its listener (events wait and arrive once when it "
            "is active again); a person opening a session in it makes it active. Declared in ~/.empirica/practice-state.yaml."
        ),
    )
    st.add_argument("name", nargs="?", help="The practice (its ai_id); default: the practice of this folder")
    st.add_argument("state", nargs="?", choices=["active", "standby", "dormant"], help="The state to set")
    st.add_argument("--until", help="YYYY-MM-DD: the state lapses to active after this date")
    st.add_argument("--reason", help="Why, in a few words")
    st.add_argument("--pinned", action="store_true", help="Exempt from demotions autonomy proposes")
    st.add_argument("--output", choices=["human", "json"], default="human")
