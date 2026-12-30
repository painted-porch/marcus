"""
Core data models for Marcus.

This module defines the fundamental data structures used throughout the Marcus system,
including tasks, workers, assignments, and project state tracking.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone  # noqa: F401
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence


class TaskStatus(Enum):
    """
    Enumeration of possible task states.

    Attributes
    ----------
    TODO : str
        Task is created but not started
    IN_PROGRESS : str
        Task is actively being worked on
    DONE : str
        Task is completed
    BLOCKED : str
        Task cannot proceed due to dependencies or issues
    DECLINED : str
        A verification task's holder has concluded the claim it checks
        cannot be verified. Terminal, distinct from DONE (the check did
        not pass), from a worker-reported BLOCKED (no worker is stuck;
        the check concluded), and from the implicit "try again" of a
        requeued blocker (ADR-0013 K5, Accepted 2026-11-05).
    """

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    BLOCKED = "blocked"
    DECLINED = "declined"


class DefectType(Enum):
    """
    Which of three defect kinds a rejected completion actually had.

    Issue #809, drawn from arXiv 2609.12039 ("Reality Is the Final
    Verifier"), which names three distinct repairs a rejected piece of
    work can need and observes that a repair loop covering only the
    first cannot fix the other two no matter how many times it retries.
    Tagging which kind a rejection was is the first step toward routing
    it to the right repair later; this enum and the ``defect_type``
    field it backs on :class:`RecoveryInfo` capture that classification.
    They do not yet change what ``request_task_redo`` does with it —
    the criteria-revision and environment-model-revision repair paths
    are a separate, later decision (ADR-0013).

    Attributes
    ----------
    IMPLEMENTATION_GAP : str
        The code does not do what correct acceptance criteria already
        ask for. The existing (and only) repair: revise the
        implementation, re-run the same check.
    REQUIREMENT_GAP : str
        The acceptance criteria themselves missed something the
        stakeholder actually wanted. No repair path exists yet.
    MODEL_GAP : str
        The check passed, or failed, based on an assumption about the
        deployment environment that does not match reality. No repair
        path exists yet.
    """

    IMPLEMENTATION_GAP = "implementation_gap"
    REQUIREMENT_GAP = "requirement_gap"
    MODEL_GAP = "model_gap"


class RiskLevel(Enum):
    """
    Enumeration of risk severity levels.

    Attributes
    ----------
    LOW : str
        Minimal impact on project timeline or quality
    MEDIUM : str
        Moderate impact requiring attention
    HIGH : str
        Significant impact requiring immediate action
    CRITICAL : str
        Severe impact threatening project success
    """

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Priority(Enum):
    """
    Enumeration of task priority levels.

    Attributes
    ----------
    LOW : str
        Can be deferred without impact
    MEDIUM : str
        Should be completed in normal course
    HIGH : str
        Should be prioritized over medium/low tasks
    URGENT : str
        Requires immediate attention
    """

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


@dataclass
class RecoveryInfo:
    """
    Information about task recovery from a previous agent.

    This is operational data that the next agent needs to avoid
    duplicating work or taking conflicting approaches.

    Parameters
    ----------
    recovered_at : datetime
        When the recovery occurred
    recovered_from_agent : str
        Agent ID that previously worked on this task
    previous_progress : int
        Progress percentage (0-100) at time of recovery
    time_spent_minutes : float
        Total time spent by previous agent in minutes
    recovery_reason : str
        Why recovery happened (e.g., "lease_expired", "agent_crashed")
    instructions : str
        Multi-line guidance for next agent about what to check
    previous_evidence : Optional[Dict[str, Any]]
        What the previous attempt's completion reported, shortened. Where
        its work is belongs there: Marcus itself does not know (#972). None
        when nothing was reported.
    recovery_expires_at : Optional[datetime]
        When this recovery info becomes stale (default 24 hours)
    redo_reason : Optional[str]
        Why a downstream agent sent this completed task back to the board
        (issue #627, ``request_task_redo``). None for lease-expiry recovery.
    requested_by : Optional[str]
        Agent ID that requested the redo (typically the integration
        verification agent). None for lease-expiry recovery.
    redo_count : int
        How many times this task has been sent back via
        ``request_task_redo``. Capped by the tool (3); 0 for
        lease-expiry recovery.
    defect_type : Optional[str]
        Which of the three defect kinds (issue #809,
        :class:`DefectType`) this recovery was for, as a plain string
        value for serialization. None for lease-expiry recovery, which
        is not a defect classification at all; set explicitly by
        ``request_task_redo`` otherwise, defaulting to
        ``DefectType.IMPLEMENTATION_GAP`` when the caller does not
        specify one.

    Notes
    -----
    Recovery info expires after 24 hours by default. After expiration,
    the info is considered stale and should be moved to audit trail only.
    """

    recovered_at: datetime
    recovered_from_agent: str
    previous_progress: int
    time_spent_minutes: float
    recovery_reason: str
    instructions: str
    previous_evidence: Optional[Dict[str, Any]] = None
    recovery_expires_at: Optional[datetime] = None
    redo_reason: Optional[str] = None
    requested_by: Optional[str] = None
    redo_count: int = 0
    defect_type: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """
        Convert to dictionary for JSON serialization.

        Returns
        -------
        Dict[str, Any]
            Dictionary representation with ISO format timestamps
        """
        return {
            "recovered_at": self.recovered_at.isoformat(),
            "recovered_from_agent": self.recovered_from_agent,
            "previous_progress": self.previous_progress,
            "time_spent_minutes": round(self.time_spent_minutes, 1),
            "recovery_reason": self.recovery_reason,
            "instructions": self.instructions,
            "previous_evidence": self.previous_evidence,
            "recovery_expires_at": (
                self.recovery_expires_at.isoformat()
                if self.recovery_expires_at
                else None
            ),
            "redo_reason": self.redo_reason,
            "requested_by": self.requested_by,
            "redo_count": self.redo_count,
            "defect_type": self.defect_type,
        }

    def keep_the_redo_of(self, earlier: Any) -> None:
        """
        Carry a redo over from the note this one replaces (issue #1216).

        A card that was sent back can change hands before the redo is done:
        its builder gives it up, or falls silent. The next builder still has
        to put right what the checker found, and the card has still been sent
        back that many times; the limit of three counts them.

        Parameters
        ----------
        earlier : Any
            The card's note until now, or None. Without a redo in it, nothing
            changes.
        """
        if not isinstance(earlier, RecoveryInfo) or not earlier.redo_count:
            return
        self.redo_count = earlier.redo_count
        self.redo_reason = earlier.redo_reason
        self.requested_by = earlier.requested_by
        if self.previous_evidence is None:
            self.previous_evidence = earlier.previous_evidence
        self.instructions += (
            f"\n\n**This card was sent back before that** (redo {self.redo_count}), "
            f"by {self.requested_by}, and this still has to be put right:\n"
            f"{self.redo_reason}\n"
        )

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RecoveryInfo":
        """
        Create from dictionary (for deserialization).

        Parameters
        ----------
        data : Dict[str, Any]
            Dictionary with recovery info fields

        Returns
        -------
        RecoveryInfo
            Reconstructed RecoveryInfo instance
        """
        from dateutil.parser import parse

        return cls(
            recovered_at=parse(data["recovered_at"]),
            recovered_from_agent=data["recovered_from_agent"],
            previous_progress=data["previous_progress"],
            time_spent_minutes=data["time_spent_minutes"],
            recovery_reason=data["recovery_reason"],
            instructions=data["instructions"],
            previous_evidence=data.get("previous_evidence"),
            recovery_expires_at=(
                parse(data["recovery_expires_at"])
                if data.get("recovery_expires_at")
                else None
            ),
            redo_reason=data.get("redo_reason"),
            requested_by=data.get("requested_by"),
            redo_count=data.get("redo_count", 0),
            defect_type=data.get("defect_type"),
        )


@dataclass
class Task:
    """
    Represents a work item in the project management system.

    Parameters
    ----------
    id : str
        Unique identifier for the task
    name : str
        Short descriptive name of the task
    description : str
        Detailed description of what needs to be done
    status : TaskStatus
        Current state of the task
    priority : Priority
        Urgency level of the task
    assigned_to : Optional[str]
        ID of the worker assigned to this task
    created_at : datetime
        Timestamp when task was created
    updated_at : datetime
        Timestamp of last modification
    due_date : Optional[datetime]
        Target completion date
    estimated_hours : float
        Estimated time to complete in hours
    actual_hours : float, default=0.0
        Actual time spent on task
    dependencies : List[str], optional
        List of task IDs that must be completed first
    labels : List[str], optional
        Tags for categorizing the task
    project_id : Optional[str]
        ID of the project this task belongs to
    project_name : Optional[str]
        Name of the project this task belongs to
    is_subtask : bool, default=False
        Whether this task is a subtask of a parent task
    parent_task_id : Optional[str]
        ID of the parent task if this is a subtask
    subtask_index : Optional[int]
        Position within parent task's subtasks (for ordering)
    provides : Optional[str]
        What interface/functionality this task provides for dependent tasks
    requires : Optional[str]
        What this task needs from its dependencies
    responsibility : Optional[str]
        Contract interface or module this task is responsible for implementing
        when the project is decomposed by contract-first decomposition
        (GH-320 PR 2). Names a specific interface from the shared contract
        artifact — e.g. ``"implements GameEngine interface from src/types.ts"``.
        When set, the agent prompt frames the task as ownership of this
        contract interface rather than a generic implementation task, and
        the agent is directed to read the contract artifact before writing
        code. None for tasks produced by the legacy feature-based decomposer.
    task_type : str, default="implement"
        What the task is (issue #737): ``"find"`` (produce a claim with
        sources), ``"verify"`` (check a claim the agent did not make),
        ``"approve"`` (a person accepts or rejects), ``"synthesize"``
        (assemble the deliverable), or ``"implement"`` (the software-shaped
        type Marcus has today). Defaults to ``"implement"`` so every
        existing board and caller keeps working unchanged.
    inputs : Dict[str, Any], optional
        The typed payload the board hands the task — e.g. the claim a
        verify task checks. Written by the board (never by another agent
        directly); for a verify task it is the find task's schema-validated
        evidence minus the ``raw`` field.
    output_schema : Optional[Dict[str, Any]]
        The contract the task's evidence must match before the board
        accepts a completion. None leaves it to the declaration of the
        card's type.

    Notes
    -----
    Dependencies and labels are initialized as empty lists if not provided.
    Project context fields are optional for backwards compatibility.
    The unified dependency graph fields (is_subtask, parent_task_id, subtask_index)
    enable subtasks to be first-class citizens in the dependency graph while
    preserving organizational hierarchy.
    The provides/requires fields enable automatic cross-parent dependency wiring
    by matching semantic contracts between subtasks.
    The responsibility field is orthogonal to provides/requires: provides/requires
    describe the contract this task SATISFIES at the dependency-wiring layer;
    responsibility names the contract interface this task OWNS from an
    authoritative shared contract file the agent must read.
    """

    id: str
    name: str
    description: str
    status: TaskStatus
    priority: Priority
    assigned_to: Optional[str]
    created_at: datetime
    updated_at: datetime
    due_date: Optional[datetime]
    estimated_hours: float
    actual_hours: float = 0.0
    dependencies: List[str] = field(default_factory=list)
    dependency_types: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    project_id: Optional[str] = None
    project_name: Optional[str] = None

    # Fields for generalization support
    source_type: Optional[str] = None  # "nlp_project", "predefined", "github_issue"
    source_context: Optional[Dict[str, Any]] = None  # Original context data
    completion_criteria: Optional[List[str]] = (
        None  # Success conditions (#607 step 3+4: flat behavior strings)
    )
    acceptance_criteria: List[str] = field(default_factory=list)  # Checklist items
    validation_spec: Optional[str] = None  # How to validate completion

    # Fields for unified dependency graph
    is_subtask: bool = False  # True if this is a subtask of a parent task
    parent_task_id: Optional[str] = None  # ID of parent task if is_subtask=True
    subtask_index: Optional[int] = None  # Position within parent (for ordering)

    # Fields for cross-parent dependency wiring
    provides: Optional[str] = None  # What interface/functionality this task provides
    requires: Optional[str] = None  # What this task needs from dependencies

    # Field for contract-first decomposition (GH-320 PR 2)
    # Names the contract interface this task owns from a shared contract
    # artifact. Set by decompose_by_contract, surfaced in agent prompts.
    responsibility: Optional[str] = None

    # Exact file paths this task is expected to create or modify.
    # Set by the decomposer from the LLM response; used by agents and
    # completion checks to verify deliverables exist.
    output_paths: List[str] = field(default_factory=list)

    # Recovery information (if task was recovered from another agent)
    recovery_info: Optional["RecoveryInfo"] = None

    # System-of-record fields (issue #737). task_type says what the task
    # IS, in the project's own words (the citation verifier's are find,
    # verify, approve and synthesize); inputs is the
    # payload the board writes for the task (e.g. the claim a verify task
    # checks, never the upstream agent's raw output); output_schema is the
    # contract evidence must match before the task may close.
    task_type: str = "implement"
    inputs: Dict[str, Any] = field(default_factory=dict)
    output_schema: Optional[Dict[str, Any]] = None


@dataclass
class ProjectState:
    """
    Represents the current state of the entire project.

    Parameters
    ----------
    board_id : str
        Unique identifier of the project board
    project_name : str
        Name of the project
    total_tasks : int
        Total number of tasks in the project
    completed_tasks : int
        Number of tasks marked as done
    in_progress_tasks : int
        Number of tasks currently being worked on
    blocked_tasks : int
        Number of tasks that are blocked
    progress_percent : float
        Overall project completion percentage (0-100)
    overdue_tasks : List[Task]
        Tasks that have passed their due date
    team_velocity : float
        Average tasks completed per time period
    risk_level : RiskLevel
        Overall project risk assessment
    last_updated : datetime
        Timestamp of last state update
    """

    board_id: str
    project_name: str
    total_tasks: int
    completed_tasks: int
    in_progress_tasks: int
    blocked_tasks: int
    progress_percent: float
    overdue_tasks: List[Task]
    team_velocity: float
    risk_level: RiskLevel
    last_updated: datetime


@dataclass
class WorkerStatus:
    """
    Represents the current state and capabilities of a worker agent.

    Parameters
    ----------
    worker_id : str
        Unique identifier for the worker
    name : str
        Display name of the worker
    role : str
        Job role or specialization (e.g., "Frontend Developer")
    email : Optional[str]
        Contact email for the worker
    current_tasks : List[Task]
        Tasks currently assigned to this worker
    completed_tasks_count : int
        Total number of tasks completed by this worker
    capacity : int
        Maximum hours per week the worker can work
    skills : List[str]
        Technical skills and competencies
    availability : Dict[str, bool]
        Days of week when worker is available
    performance_score : float, default=1.0
        Performance rating (0.0-2.0, where 1.0 is baseline)
    vendor : str, default=""
        Which vendor's model the worker runs on (e.g. "perplexity",
        "google", "openai", "xai", "anthropic"). Issue #737: eligibility
        refuses to offer a verify task to the claim author's vendor.
        Empty for workers that never take find or verify tasks and for
        human principals. Self-declared at registration; the report for
        the Tow pilot states that limit.
    principal : str, default="agent"
        Who the worker is: "agent" or "human". Issue #737: an approve
        task is offered only to a human principal, and every other task
        type only to an agent principal.

    Examples
    --------
    >>> worker = WorkerStatus(
    ...     worker_id="dev-001",
    ...     name="Alice Smith",
    ...     role="Backend Developer",
    ...     email="alice@example.com",
    ...     current_tasks=[],
    ...     completed_tasks_count=15,
    ...     capacity=40,
    ...     skills=["Python", "Django", "PostgreSQL"],
    ...     availability={"monday": True, "tuesday": True, ...}
    ... )
    """

    worker_id: str
    name: str
    role: str
    email: Optional[str]
    current_tasks: List[Task]
    completed_tasks_count: int
    capacity: int
    skills: List[str]
    availability: Dict[str, bool]
    performance_score: float = 1.0

    # System-of-record identity (issue #737): which vendor the worker
    # runs on and whether it is an agent or a person. Both are read by
    # the eligibility rule before a task is offered.
    vendor: str = ""
    principal: str = "agent"


@dataclass
class TaskAssignment:
    """
    Represents a task assignment to a specific worker.

    Parameters
    ----------
    task_id : str
        Unique identifier of the task
    task_name : str
        Name of the task being assigned
    description : str
        What needs to be done
    instructions : str
        Detailed instructions for completing the task
    estimated_hours : float
        Expected time to complete
    priority : Priority
        Task urgency level
    dependencies : List[str]
        Other tasks that must be completed first
    assigned_to : str
        Worker ID receiving the assignment
    assigned_at : datetime
        Timestamp of assignment
    due_date : Optional[datetime]
        Target completion date
    workspace_path : Optional[str], default=None
        Path to the workspace directory for this task
    forbidden_paths : List[str], optional
        Paths the worker should not access

    Notes
    -----
    The workspace_path and forbidden_paths are used for security isolation
    to prevent workers from accessing unauthorized directories.
    """

    task_id: str
    task_name: str
    description: str
    instructions: str
    estimated_hours: float
    priority: Priority
    dependencies: List[str]
    assigned_to: str
    assigned_at: datetime
    due_date: Optional[datetime]
    workspace_path: Optional[str] = None
    forbidden_paths: List[str] = field(default_factory=list)


@dataclass
class BlockerReport:
    """
    Represents a blocker or impediment reported by a worker.

    Parameters
    ----------
    task_id : str
        ID of the blocked task
    reporter_id : str
        ID of the worker reporting the blocker
    description : str
        Detailed description of the blocker
    severity : RiskLevel
        How severely this impacts the task
    reported_at : datetime
        When the blocker was reported
    resolved : bool, default=False
        Whether the blocker has been resolved
    resolution : Optional[str], default=None
        Description of how the blocker was resolved
    resolved_at : Optional[datetime], default=None
        When the blocker was resolved

    Examples
    --------
    >>> blocker = BlockerReport(
    ...     task_id="TASK-123",
    ...     reporter_id="dev-001",
    ...     description="Cannot access production database",
    ...     severity=RiskLevel.HIGH,
    ...     reported_at=datetime.now(timezone.utc)
    ... )
    """

    task_id: str
    reporter_id: str
    description: str
    severity: RiskLevel
    reported_at: datetime
    resolved: bool = False
    resolution: Optional[str] = None
    resolved_at: Optional[datetime] = None


@dataclass
class ProjectRisk:
    """
    Represents an identified risk to the project.

    Parameters
    ----------
    risk_type : str
        Category of risk (e.g., "technical", "resource", "timeline")
    description : str
        Detailed description of the risk
    severity : RiskLevel
        Potential impact severity
    probability : float
        Likelihood of occurrence (0.0-1.0)
    impact : str
        Description of potential impact if risk materializes
    mitigation_strategy : str
        Plan to reduce or eliminate the risk
    identified_at : datetime
        When the risk was identified

    Examples
    --------
    >>> risk = ProjectRisk(
    ...     risk_type="technical",
    ...     description="Legacy API may be deprecated",
    ...     severity=RiskLevel.MEDIUM,
    ...     probability=0.3,
    ...     impact="Would require rewriting integration layer",
    ...     mitigation_strategy="Begin migration to new API",
    ...     identified_at=datetime.now(timezone.utc)
    ... )
    """

    risk_type: str
    description: str
    severity: RiskLevel
    probability: float
    impact: str
    mitigation_strategy: str
    identified_at: datetime


#: ``Task.source_type`` of a card put on the board exactly as written, through
#: ``create_project(options.tasks)`` or ``create_tasks(options.tasks)``, when
#: its spec names no ``source_type`` of its own (issue #989).
SEEDED_SOURCE_TYPE = "seeded"

#: The ``Task.source_context`` key that marks every such card, whatever its
#: ``source_type`` says. The kernel's rules for seeded cards rest on it.
SEEDED_KEY = "seeded"

#: ``Task.source_type`` of the one card the kernel adds to every created
#: project, ``About: <project name>``. It is finished when it is made and no
#: agent ever works it.
ABOUT_SOURCE_TYPE = "project_about"


def is_seeded(task: Any) -> bool:
    """Report whether a card was put on the board exactly as written.

    Such a card is taken as given: it is not split, nothing is guessed about
    what it depends on, and its batch is written whole or not at all.

    Parameters
    ----------
    task : Any
        A card.

    Returns
    -------
    bool
        True when the card carries the mark :data:`SEEDED_KEY`, or the word
        :data:`SEEDED_SOURCE_TYPE` that alone said so before a caller could
        name a source of its own (issue #989).
    """
    context = getattr(task, "source_context", None)
    return getattr(task, "source_type", None) == SEEDED_SOURCE_TYPE or (
        isinstance(context, dict) and context.get(SEEDED_KEY) is True
    )


def board_is_seeded(tasks: Sequence["Task"]) -> bool:
    """Report whether every card on a board came from a seed spec.

    A seed spec states each card's dependencies (``depends_on``), so on a
    seeded board the declared dependencies are all there are and nothing
    should be guessed from the cards' names (issue #1027).

    Parameters
    ----------
    tasks : Sequence[Task]
        The cards of one board.

    Returns
    -------
    bool
        True when there is at least one seeded card and every card is seeded.
        A board with one card from anywhere else is not a seeded board, and
        neither is an empty one. The kernel's own About card is not counted
        either way: every created project carries one, so counting it would
        make every real seeded board look unseeded.
    """
    work = [
        task
        for task in tasks
        # A caller's card may use the About card's word (Codex P2 on #1229).
        if is_seeded(task) or getattr(task, "source_type", None) != ABOUT_SOURCE_TYPE
    ]
    return bool(work) and all(is_seeded(task) for task in work)
