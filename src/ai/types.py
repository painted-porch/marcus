"""
Shared types for Marcus AI.

Classes
-------
AssignmentContext
    Full context for assignment decisions
"""

from dataclasses import dataclass
from typing import Any, Dict, List

from src.core.models import Task


@dataclass
class AssignmentContext:
    """

    Context for assignment decision.

    Complete context needed to make informed assignment decisions.

    Attributes
    ----------
    task : Task
        Task being considered for assignment
    agent_id : str
        ID of agent to potentially assign to
    agent_status : dict
        Current status and workload of the agent
    available_tasks : list of Task
        All unassigned tasks in the project
    project_context : dict
        Project metadata and configuration
    team_status : dict
        Status of all team members and assignments

    Notes
    -----
    This context is passed through the entire decision pipeline
    to ensure all components have necessary information.
    """

    task: Task
    agent_id: str
    agent_status: Dict[str, Any]
    available_tasks: List[Task]
    project_context: Dict[str, Any]
    team_status: Dict[str, Any]
