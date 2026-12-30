"""
Tool group definitions for multi-endpoint Marcus server.

This module defines which tools are available on each endpoint
to provide role-based access without dynamic tool switching.
"""

from typing import Dict, Set

# Define tool groups for each endpoint
TOOL_GROUPS: Dict[str, Set[str]] = {
    "human": {
        # Essential tools for human developers using Claude Code
        "ping",
        "authenticate",
        "get_project_status",
        "list_projects",
        "select_project",
        "discover_planka_projects",  # Auto-discover projects from Planka
        "sync_projects",  # Sync projects from Planka into Marcus
        "switch_project",
        "get_current_project",
        "create_project",  # NLP project creation
        "create_tasks",  # Create tasks on existing project/board
        "add_feature",  # NLP feature addition
        "get_usage_report",
        "get_cost_summary",  # Per-run / per-project cost (#409, #742)
        "report_cost",  # Model calls with or without a card (#1116)
        "export_case",  # #737 audit bundle; carries raw evidence, human-only
        "unassign_task",  # Manually unassign stuck tasks
        # Scheduling
        "get_optimal_agent_count",  # Calculate optimal agent count using CPM
        "get_desired_agent_count",  # Live layered-spawning signal (#595 Fix 3)
        # Diagnostics
        "diagnose_project",  # Diagnose project issues
        "capture_stall_snapshot",  # Capture snapshot when development stalls
        "replay_snapshot_conversations",  # Replay conversations from snapshot
        # Project history queries
        "query_project_history",
        "list_project_history_files",
    },
    "agent": {
        # Core workflow tools for autonomous agents
        "ping",
        "register_agent",
        "request_next_task",
        "report_task_progress",
        "report_cost",  # Model calls with or without a card (#1116)
        "report_blocker",
        "request_task_redo",  # Send failed completed work back (issue #627)
        "request_task_decline",  # Terminal declined outcome (ADR-0013 K5)
        "request_task_park",  # Keep the card while a person acts (issue #979)
        "get_task_context",
        "log_decision",
        "log_artifact",
        # Deliberation layer: an opinion about the project, posted as a
        # board marker so other agents' opinions on the same subject can
        # be counted together.
        "give_opinion",
        # Read-only board status: named in the worker contract (redo
        # guidance polls it) and read by the session launcher's report.
        "get_project_status",
        "get_agent_status",  # Read-only: a worker's own registration and task
        # Project creation
        "create_project",  # NLP project creation for autonomous agents
        # Scheduling
        "get_optimal_agent_count",  # Calculate optimal agent count using CPM
        "get_desired_agent_count",  # Live layered-spawning signal (#595 Fix 3)
        # Project history queries
        "query_project_history",
        "list_project_history_files",
    },
    "analytics": {
        # All tools for comprehensive analytics (Cato)
        # This includes all tools from all groups plus analytics-specific ones
        "ping",
        "authenticate",
        "get_usage_report",
        "get_cost_summary",  # Per-run / per-project cost (#409, #742)
        "report_cost",  # Model calls with or without a card (#1116)
        "export_case",  # #737 audit bundle; carries raw evidence
        # Project management
        "get_project_status",
        "list_projects",
        "select_project",
        "discover_planka_projects",
        "sync_projects",
        "switch_project",
        "get_current_project",
        "add_project",
        "remove_project",
        "update_project",
        # Agent management
        "register_agent",
        "get_agent_status",
        "list_registered_agents",
        # Task management
        "request_next_task",
        "report_task_progress",
        "report_blocker",
        "unassign_task",
        "get_task_context",
        "get_all_board_tasks",
        "check_task_dependencies",
        # Context and artifacts
        "log_decision",
        "log_artifact",
        "give_opinion",
        # NLP tools
        "create_project",
        "create_tasks",
        "add_feature",
        # Scheduling
        "get_optimal_agent_count",  # Calculate optimal agent count using CPM
        "get_desired_agent_count",  # Live layered-spawning signal (#595 Fix 3)
        # System health
        "check_assignment_health",
        "check_board_health",
        # Diagnostics
        "diagnose_project",
        "capture_stall_snapshot",
        "replay_snapshot_conversations",
        # Project history queries
        "query_project_history",
        "list_project_history_files",
    },
}


ALL_TOOLS_ENDPOINT = "all"
"""The pseudo-endpoint ``--all-tools`` serves: the union of every group.

It is resolved here rather than listed in ``TOOL_GROUPS`` so that a tool
added to any group is on the all-tools surface without a second edit
(issue #795: a hand-copied list drifted and lost ``log_decision`` and
``log_artifact``).
"""


def get_tools_for_endpoint(endpoint_type: str) -> Set[str]:
    """
    Get the set of tool names available for a specific endpoint type.

    Parameters
    ----------
    endpoint_type : str
        The type of endpoint ('human', 'agent', 'analytics'), or
        ``ALL_TOOLS_ENDPOINT`` for the union of every group.

    Returns
    -------
    Set[str]
        Set of tool names available for this endpoint
    """
    if endpoint_type == ALL_TOOLS_ENDPOINT:
        return set().union(*TOOL_GROUPS.values())
    return TOOL_GROUPS.get(endpoint_type, set())


def is_tool_allowed(endpoint_type: str, tool_name: str) -> bool:
    """
    Check if a tool is allowed for a specific endpoint type.

    Parameters
    ----------
    endpoint_type : str
        The type of endpoint ('human', 'agent', or 'analytics')
    tool_name : str
        The name of the tool to check

    Returns
    -------
    bool
        True if the tool is allowed for this endpoint
    """
    allowed_tools = get_tools_for_endpoint(endpoint_type)
    return tool_name in allowed_tools
