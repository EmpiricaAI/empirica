"""Utility command parsers."""


def add_utility_parsers(subparsers):
    """Add utility command parsers"""
    # Goal analysis command
    goal_parser = subparsers.add_parser("goal-analysis", help="Analyze goal feasibility")
    goal_parser.add_argument("goal", help="Goal to analyze")
    goal_parser.add_argument("--context", help="JSON context data")
    goal_parser.add_argument("--verbose", action="store_true", help="Show detailed analysis")

    efficiency_report_parser = subparsers.add_parser(
        "efficiency-report",
        help="What Empirica gets used for: commands run, skills loaded and artifacts logged over a window, and what was never "
        "used (the census behind /capability-review). With --session-id, a session's token-savings report instead",
    )
    efficiency_report_parser.add_argument(
        "--session-id", help="Show this session's token-savings report instead of the usage census"
    )
    efficiency_report_parser.add_argument("--days", type=int, default=30, help="Census window in days (default 30)")
    efficiency_report_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    # Qdrant maintenance commands
    qdrant_cleanup_parser = subparsers.add_parser(
        "qdrant-cleanup", help="Remove empty Qdrant collections to reduce resource usage"
    )
    qdrant_cleanup_parser.add_argument(
        "--execute", action="store_true", default=False, help="Actually delete empty collections (default: dry-run)"
    )
    qdrant_cleanup_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")

    qdrant_status_parser = subparsers.add_parser("qdrant-status", help="Show Qdrant collection inventory and stats")
    qdrant_status_parser.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
