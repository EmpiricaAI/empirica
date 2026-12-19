"""Session management command parsers.

Aliases:
- sessions-list → session-list
"""


def add_session_parsers(subparsers):
    """Add session management command parsers"""
    # Sessions list command (with aliases for singular/short forms)
    sessions_list_parser = subparsers.add_parser("sessions-list", aliases=["session-list"], help="List all sessions")
    sessions_list_parser.add_argument("--ai-id", help="Filter by AI identifier")
    sessions_list_parser.add_argument("--limit", type=int, default=50, help="Maximum sessions to show")
    sessions_list_parser.add_argument("--verbose", action="store_true", help="Show detailed info")
    sessions_list_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Sessions show command
    sessions_show_parser = subparsers.add_parser("sessions-show", help="Show detailed session info")
    sessions_show_parser.add_argument(
        "session_id",
        nargs="?",
        help="Session ID or alias (latest, latest:active, latest:<ai_id>, latest:active:<ai_id>)",
    )
    sessions_show_parser.add_argument(
        "--session-id", dest="session_id_named", help="Session ID (alternative to positional argument)"
    )
    sessions_show_parser.add_argument(
        "--host-session",
        metavar="HOST_ID",
        help="Every session that ran in this host conversation or thread (a Claude Code session id, a codex thread id), "
        "oldest first, with lifecycle timestamps; state found, none (since recorded_since) or unrecorded",
    )
    sessions_show_parser.add_argument(
        "--current",
        action="store_true",
        help="This process's host conversation (Claude Code or codex), its id and where that came from, the Empirica session "
        "it is bound to and by which file, and whether that session is in this practice's store and open",
    )
    sessions_show_parser.add_argument(
        "--project-id",
        help="With --host-session: the practice whose store to read, by name (default: this practice)",
    )
    sessions_show_parser.add_argument("--verbose", action="store_true", help="Show all vectors and cascades")
    sessions_show_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # session-snapshot command
    session_snapshot_parser = subparsers.add_parser(
        "session-snapshot", help="Show session snapshot (where you left off)"
    )
    session_snapshot_parser.add_argument("session_id", help="Session ID or alias")
    session_snapshot_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Sessions export command
    sessions_export_parser = subparsers.add_parser("sessions-export", help="Export session to JSON")
    sessions_export_parser.add_argument(
        "session_id", nargs="?", help="Session ID or alias (latest, latest:active, latest:<ai_id>)"
    )
    sessions_export_parser.add_argument(
        "--session-id", dest="session_id_named", help="Session ID (alternative to positional argument)"
    )
    sessions_export_parser.add_argument("--output", "-o", help="Output file path (default: session_<id>.json)")

    # Memory compact command (AI-first JSON stdin)
    memory_compact_parser = subparsers.add_parser(
        "memory-compact", help="Create epistemic continuity across memory compaction boundaries"
    )
    memory_compact_parser.add_argument(
        "config", nargs="?", help='JSON config file path or "-" for stdin (AI-first mode, default: stdin)'
    )
    memory_compact_parser.add_argument(
        "--output", choices=["human", "json"], default="json", help="Output format (default: json)"
    )
    memory_compact_parser.add_argument("--verbose", action="store_true", help="Show detailed operation info")

    # Session end command
    # session-end removed - use handoff-create instead (better parameter names, already in MCP)

    # Transaction adopt command - recover orphaned transactions after tmux restart
    tx_adopt_parser = subparsers.add_parser(
        "transaction-adopt",
        help="Adopt an orphaned transaction from a different instance (e.g., after tmux restart)",
    )
    tx_adopt_parser.add_argument(
        "--from",
        dest="from_instance",
        required=True,
        help="Source instance ID (e.g., tmux_4) - the orphaned transaction's instance",
    )
    tx_adopt_parser.add_argument(
        "--to",
        dest="to_instance",
        help="Target instance ID (e.g., tmux_7) - your current instance (auto-detected if not specified)",
    )
    tx_adopt_parser.add_argument(
        "--project",
        dest="project_path",
        help="Project path containing the transaction (auto-detected if not specified)",
    )
    tx_adopt_parser.add_argument(
        "--dry-run", action="store_true", help="Show what would be done without making changes"
    )
    tx_adopt_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
