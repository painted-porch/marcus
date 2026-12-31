"""
Context System for Marcus.

Provides rich context for task assignments including previous implementations,
dependency awareness, and relevant patterns. Enhances agent effectiveness by
reducing time spent understanding existing code and architectural decisions.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.core.events import Events, EventTypes
from src.core.models import Task
from src.core.resilience import with_fallback

logger = logging.getLogger(__name__)


@dataclass
class TaskContext:
    """Complete context for a task assignment."""

    task_id: str
    previous_implementations: Dict[str, Any] = field(default_factory=dict)
    dependent_tasks: List[Dict[str, Any]] = field(default_factory=list)
    related_patterns: List[Dict[str, Any]] = field(default_factory=list)
    architectural_decisions: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "task_id": self.task_id,
            "previous_implementations": self.previous_implementations,
            "dependent_tasks": self.dependent_tasks,
            "related_patterns": self.related_patterns,
            "architectural_decisions": self.architectural_decisions,
        }


@dataclass
class DependentTask:
    """Information about a task that depends on another."""

    task_id: str
    task_name: str
    expected_interface: str
    dependency_type: str = "functional"  # functional, data, temporal


@dataclass
class Decision:
    """An architectural decision, or an opinion, recorded on the board.

    ``kind="decision"`` is a choice made while doing ``task_id``.
    ``kind="assessment"`` is an opinion an agent posts about the project
    (deliberation layer); it may have no task, and its ``subject`` slug is
    what lets several agents' opinions on the same thing be counted
    together.
    """

    decision_id: str
    task_id: Optional[str]
    agent_id: str
    timestamp: datetime
    what: str  # What was decided
    why: str  # Why it was decided
    impact: str  # Impact on other components
    project_id: Optional[str] = None  # Project this decision belongs to
    subject: Optional[str] = None  # Normalised slug: farm.flooded, schema.users
    kind: str = "decision"  # "decision" or "assessment"

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return {
            "decision_id": self.decision_id,
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "timestamp": self.timestamp.isoformat(),
            "what": self.what,
            "why": self.why,
            "impact": self.impact,
            "project_id": self.project_id,
            "subject": self.subject,
            "kind": self.kind,
        }


class Context:
    """
    Manages context for task assignments.

    Features:
    - Tracks implementations from completed tasks
    - Identifies dependent tasks
    - Stores architectural decisions
    - Provides rich context for new assignments
    - Optional persistence for long-term storage
    """

    def __init__(
        self,
        events: Optional[Events] = None,
        persistence: Optional[Any] = None,
        project_id: Optional[str] = None,
    ):
        """Initialize the Context system.

        Parameters
        ----------
        events : Optional[Events]
            Optional Events system for integration.
        persistence : Optional[Any]
            Optional Persistence instance for storing context.
        project_id : Optional[str]
            Project identifier for tracking decisions and artifacts.
        """
        self.events = events
        self.persistence = persistence
        self.project_id = project_id
        self.implementations: Dict[str, Dict[str, Any]] = (
            {}
        )  # task_id -> implementation details
        self.dependencies: Dict[str, List[DependentTask]] = (
            {}
        )  # task_id -> dependent tasks
        self.decisions: List[Decision] = []
        self.patterns: Dict[str, List[Dict[str, Any]]] = {}  # pattern_type -> examples
        self._decision_counter = 0
        # Mark that persisted data needs loading (lazy loading)
        self._persisted_data_loaded = False

    async def _ensure_persisted_data_loaded(self) -> None:
        """Ensure persisted data is loaded, loading if necessary."""
        if not self._persisted_data_loaded and self.persistence:
            await self._load_persisted_data()
            self._persisted_data_loaded = True

    async def _load_persisted_data(self) -> None:
        """Load persisted decisions from storage."""
        try:
            # Load recent decisions
            if self.persistence:
                persisted_decisions = await self.persistence.get_decisions(limit=100)
                for decision in persisted_decisions:
                    if decision not in self.decisions:
                        self.decisions.append(decision)

            # Update decision counter
            if self.decisions:
                max_id = max(int(d.decision_id.split("_")[1]) for d in self.decisions)
                self._decision_counter = max_id

            logger.info(f"Loaded {len(persisted_decisions)} decisions from persistence")
        except Exception as e:
            logger.error(f"Failed to load persisted data: {e}")

    async def add_implementation(
        self, task_id: str, implementation: Dict[str, Any]
    ) -> None:
        """Add implementation details from a completed task.

        Parameters
        ----------
        task_id : str
            ID of the completed task.
        implementation : Dict[str, Any]
            Details about the implementation (APIs, models, patterns).
        """
        self.implementations[task_id] = {
            "task_id": task_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **implementation,
        }

        # Persist implementation if available (with graceful
        # degradation)
        if self.persistence:
            await self._persist_implementation_safe(task_id)

        # Extract patterns for future use
        if "patterns" in implementation:
            for pattern in implementation["patterns"]:
                pattern_type = pattern.get("type", "general")
                if pattern_type not in self.patterns:
                    self.patterns[pattern_type] = []
                self.patterns[pattern_type].append(
                    {"task_id": task_id, "pattern": pattern}
                )

        # Emit event if events system is available
        if self.events:
            await self.events.publish(
                EventTypes.IMPLEMENTATION_FOUND,
                "context",
                {"task_id": task_id, "implementation": implementation},
            )

        logger.debug(f"Added implementation context for task {task_id}")

    def add_dependency(self, task_id: str, dependent_task: DependentTask) -> None:
        """Record that one task depends on another.

        Recorded again, the later word counts: a card that is handed out twice
        has no more dependents than before.

        Parameters
        ----------
        task_id : str
            The task being depended upon.
        dependent_task : DependentTask
            Information about the dependent task.
        """
        self.dependencies[task_id] = [
            known
            for known in self.dependencies.get(task_id, [])
            if known.task_id != dependent_task.task_id
        ] + [dependent_task]

        logger.debug(
            f"Added dependency: {dependent_task.task_name} depends on {task_id}"
        )

    async def log_decision(
        self,
        agent_id: str,
        task_id: Optional[str],
        what: str,
        why: str,
        impact: str,
        subject: Optional[str] = None,
        kind: str = "decision",
        project_id: Optional[str] = None,
    ) -> Decision:
        """Log an architectural decision, or an opinion, made by an agent.

        Parameters
        ----------
        agent_id : str
            ID of the agent making the decision.
        task_id : Optional[str]
            Current task ID, or None for a project-level opinion that is
            not about any one task.
        what : str
            What was decided.
        why : str
            Reasoning behind the decision.
        impact : str
            Expected impact on other components.
        subject : Optional[str]
            Normalised slug naming what the entry is about; opinions on
            the same subject are counted together.
        kind : str
            ``"decision"`` (default) or ``"assessment"`` for an opinion.
        project_id : Optional[str]
            The project to stamp. Defaults to this Context's project,
            which is the server's ACTIVE project at call time; a caller
            that knows the agent's own project should pass it, because a
            task-less opinion is only readable through this stamp.

        Returns
        -------
        Decision
            The logged Decision object.
        """
        self._decision_counter += 1
        now = datetime.now(timezone.utc)
        decision = Decision(
            decision_id=f"dec_{self._decision_counter}_{now.timestamp()}",
            task_id=task_id,
            agent_id=agent_id,
            timestamp=now,
            what=what,
            why=why,
            impact=impact,
            project_id=project_id or self.project_id,
            subject=subject,
            kind=kind,
        )

        self.decisions.append(decision)

        # Persist decision if persistence is available (with graceful
        # degradation)
        if self.persistence:
            await self._persist_decision_safe(decision)

        # Cross-reference to dependent tasks
        if task_id is not None and task_id in self.dependencies:
            for dep_task in self.dependencies[task_id]:
                logger.info(f"Decision affects dependent task: {dep_task.task_name}")

        # Emit event
        if self.events:
            await self.events.publish(
                EventTypes.DECISION_LOGGED, agent_id, decision.to_dict()
            )

        return decision

    async def get_context(
        self, task_id: str, task_dependencies: List[str]
    ) -> TaskContext:
        """Get complete context for a task assignment.

        Parameters
        ----------
        task_id : str
            The task being assigned.
        task_dependencies : List[str]
            IDs of tasks this task depends on.

        Returns
        -------
        TaskContext
            Complete context for the task.
        """
        context = TaskContext(task_id=task_id)

        # Get implementations from dependencies
        for dep_id in task_dependencies:
            if dep_id in self.implementations:
                context.previous_implementations[dep_id] = self.implementations[dep_id]

        # Get tasks that depend on this one
        if task_id in self.dependencies:
            context.dependent_tasks = [
                {
                    "task_id": dep.task_id,
                    "task_name": dep.task_name,
                    "expected_interface": dep.expected_interface,
                    "dependency_type": dep.dependency_type,
                }
                for dep in self.dependencies[task_id]
            ]

        # Get relevant patterns
        # For now, include all patterns - could be smarter about filtering
        for pattern_type, examples in self.patterns.items():
            context.related_patterns.extend(examples[:3])  # Limit to 3 most recent

        # Get relevant architectural decisions
        relevant_decisions = []
        # Include decisions from dependencies
        for dep_id in task_dependencies:
            relevant_decisions.extend(
                [d.to_dict() for d in self.decisions if d.task_id == dep_id]
            )
        # Include decisions that might affect this task
        for decision in self.decisions:
            if task_id in decision.impact:
                relevant_decisions.append(decision.to_dict())

        context.architectural_decisions = relevant_decisions[-5:]  # Last 5 relevant

        # Emit event
        if self.events:
            await self.events.publish(
                EventTypes.CONTEXT_UPDATED,
                "context",
                {
                    "task_id": task_id,
                    "context_size": {
                        "implementations": len(context.previous_implementations),
                        "dependents": len(context.dependent_tasks),
                        "patterns": len(context.related_patterns),
                        "decisions": len(context.architectural_decisions),
                    },
                },
            )

        return context

    def infer_needed_interface(
        self, dependent_task: Task, dependency_task_id: str
    ) -> str:
        """
        Infer what interface a dependent task needs from its dependency.

        Parameters
        ----------
            dependent_task
                The task that depends on another.
            dependency_task_id
                The ID of the task it depends on.

        Returns
        -------
            String describing the expected interface/functionality
        """
        # Extract task information for dependent task
        dep_name = dependent_task.name.lower()
        dep_labels = [label.lower() for label in (dependent_task.labels or [])]

        # Try to find the dependency task to get its information
        # Look in implementations first
        if dependency_task_id in self.implementations:
            # Get task info from implementation if available
            impl = self.implementations[dependency_task_id]
            dep_task_name = impl.get("task_name", "").lower()
            dep_task_labels = [label.lower() for label in impl.get("labels", [])]
        else:
            # For now, infer from the task ID and name patterns
            dep_task_name = dependency_task_id.lower()
            dep_task_labels = []
            # Infer labels from common patterns in task names/IDs
            if "api" in dep_task_name:
                dep_task_labels.append("api")
            if "backend" in dep_task_name:
                dep_task_labels.append("backend")
            if "frontend" in dep_task_name:
                dep_task_labels.append("frontend")

        # Common interface patterns based on task types
        interface_patterns = {
            # Frontend needs from backend
            ("frontend", "api"): "REST API endpoints with JSON responses",
            ("frontend", "backend"): "REST API endpoints with JSON responses",
            ("frontend", "auth"): (
                "Authentication endpoints (/login, /logout, /verify) and JWT "
                "token validation"
            ),
            (
                "ui",
                "api",
            ): "Well-documented API endpoints with consistent response formats",
            (
                "client",
                "backend",
            ): "API endpoints, authentication middleware, and CORS configuration",
            # Mobile app needs
            (
                "mobile",
                "api",
            ): "RESTful API with mobile-optimized responses and token-based auth",
            ("ios", "backend"): "API endpoints with Swift-compatible JSON structures",
            (
                "android",
                "backend",
            ): "API endpoints with Kotlin/Java-compatible responses",
            # Testing needs
            (
                "test",
                "api",
            ): "Documented endpoints with example requests/responses for testing",
            (
                "test",
                "frontend",
            ): "UI components with stable interfaces and test IDs",
            (
                "integration-test",
                "service",
            ): "Service interfaces and test data endpoints",
            (
                "e2e",
                "frontend",
            ): "Stable UI elements with test IDs and predictable states",
            # ML patterns (must come before general deployment patterns)
            (
                "deployment",
                "training",
            ): "Trained model artifacts with performance metrics and configuration",
            (
                "deployment",
                "model",
            ): "Model file with metadata and deployment configuration",
            (
                "production",
                "model",
            ): "Model file with metadata and deployment configuration",
            # General deployment needs
            ("deploy", "build"): "Build artifacts, Docker images, or compiled bundles",
            (
                "deployment",
                "config",
            ): "Environment configuration files and deployment scripts",
            ("release", "package"): "Versioned packages with dependency specifications",
            # Documentation needs
            (
                "docs",
                "api",
            ): "OpenAPI/Swagger specs, endpoint descriptions, and examples",
            (
                "documentation",
                "implementation",
            ): "Code comments, architectural decisions, and usage examples",
            # Database/data needs
            ("api", "database"): "Database schema, models, and migration scripts",
            (
                "service",
                "schema",
            ): "Data models with validation rules and relationships",
            ("migration", "model"): "Entity definitions and database change scripts",
            # Data processing patterns
            (
                "transformation",
                "extraction",
            ): "Extracted data in standardized format with clear schema",
            (
                "data",
                "data",
            ): "Processed data format with documented structure",
            # Integration needs
            (
                "integration",
                "service",
            ): "Service interfaces, data contracts, and connection configs",
            ("connector", "api"): "API client libraries or SDK implementations",
        }

        # Check for pattern matches - match both dependent and dependency types
        for (dep_type, prereq_type), interface in interface_patterns.items():
            # Check if dependent task matches the pattern (support variations)
            dep_match = (
                dep_type in dep_labels
                or dep_type in dep_name
                or (
                    dep_type == "test"
                    and ("testing" in dep_labels or "integration" in dep_labels)
                )
            )
            # Check if dependency task matches the prerequisite pattern
            # (support variations)
            prereq_match = (
                prereq_type in dep_task_labels
                or prereq_type in dep_task_name
                or (
                    prereq_type == "training"
                    and ("training" in dep_task_labels or "model" in dep_task_labels)
                )
            )

            if dep_match and prereq_match:
                return interface

        # Fallback: check just dependent task type for common patterns
        for (dep_type, prereq_type), interface in interface_patterns.items():
            dep_match = (
                dep_type in dep_labels
                or dep_type in dep_name
                or (
                    dep_type == "test"
                    and ("testing" in dep_labels or "integration" in dep_labels)
                )
            )
            if dep_match:
                return interface

        # Specific keyword-based interfaces
        if "admin" in dep_name or "admin" in dep_labels:
            return (
                "User authentication with role-based access control "
                "(admin role required)"
            )

        if "payment" in dep_name or "payment" in dep_labels:
            return "Payment processing API with secure transaction handling"

        if "notification" in dep_name or "notification" in dep_labels:
            return "Message queue or notification service interface"

        if "search" in dep_name or "search" in dep_labels:
            return "Search API with filtering, pagination, and relevance scoring"

        if "report" in dep_name or "analytics" in dep_name:
            return "Data aggregation endpoints and analytics APIs"

        # Default based on common patterns
        if any(frontend in dep_labels for frontend in ["frontend", "ui", "client"]):
            return "Backend API endpoints with authentication and data operations"

        if any(test in dep_labels for test in ["test", "spec", "qa"]):
            return "Testable interfaces with clear contracts and error handling"

        # Generic default
        return "Implementation that can be integrated by dependent components"

    async def get_decisions_for_task(self, task_id: str) -> List[Decision]:
        """
        Get all decisions related to a specific task.

        Parameters
        ----------
            task_id
                The task ID.

        Returns
        -------
            List of related decisions
        """
        await self._ensure_persisted_data_loaded()
        return [d for d in self.decisions if d.task_id == task_id]

    @with_fallback(
        lambda self, task_id: logger.warning(
            f"Failed to persist implementation for {task_id}"
        )
    )
    async def _persist_implementation_safe(self, task_id: str) -> None:
        """Persist implementation with graceful degradation."""
        if self.persistence:
            await self.persistence.store(
                "implementations", task_id, self.implementations[task_id]
            )

    @with_fallback(
        lambda self, decision: logger.warning(
            f"Failed to persist decision {decision.decision_id}"
        )
    )
    async def _persist_decision_safe(self, decision: Decision) -> None:
        """Persist decision with graceful degradation."""
        if self.persistence:
            await self.persistence.store(
                "decisions", decision.decision_id, decision.__dict__
            )

    async def get_implementation_summary(self) -> Dict[str, Any]:
        """
        Get a summary of all tracked implementations.

        Returns
        -------
            Summary statistics and recent implementations
        """
        await self._ensure_persisted_data_loaded()
        return {
            "total_implementations": len(self.implementations),
            "total_decisions": len(self.decisions),
            "pattern_types": list(self.patterns.keys()),
            "recent_implementations": list(self.implementations.values())[-5:],
            "tasks_with_dependents": len(self.dependencies),
        }

    async def clear_old_data(self, days: int = 30) -> None:
        """
        Clear context data older than specified days.

        Parameters
        ----------
            days
                Number of days to retain.
        """
        await self._ensure_persisted_data_loaded()
        cutoff = datetime.now(timezone.utc).timestamp() - (days * 24 * 60 * 60)

        # Clear old implementations
        self.implementations = {
            k: v
            for k, v in self.implementations.items()
            if datetime.fromisoformat(v["timestamp"]).timestamp() > cutoff
        }

        # Clear old decisions
        self.decisions = [d for d in self.decisions if d.timestamp.timestamp() > cutoff]

        logger.info(f"Cleared context data older than {days} days")
