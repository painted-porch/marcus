"""
Unit tests for Phase Dependency Enforcer

Tests the phase-based dependency enforcement system that ensures tasks
follow the correct development lifecycle order.
"""

from datetime import datetime, timezone
from typing import Any, List
from unittest.mock import Mock, patch

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.core.phase_dependency_enforcer import (
    DependencyType,
    FeatureGroup,
    PhaseDependencyEnforcer,
    TaskPhase,
)
from src.integrations.nlp_task_utils import TaskType

pytestmark = pytest.mark.unit


def create_test_task(
    id: str, name: str, labels: List[str] | None = None, **kwargs: Any
) -> Task:
    """Helper to create tasks with default values for testing"""
    from typing import cast

    defaults = {
        "description": f"Description for {name}",
        "status": TaskStatus.TODO,
        "priority": Priority.MEDIUM,
        "assigned_to": None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
        "due_date": None,
        "estimated_hours": 4.0,
        "actual_hours": 0.0,
        "dependencies": [],
        "labels": labels or [],
    }
    defaults.update(kwargs)
    return Task(
        id=id,
        name=name,
        description=cast(str, defaults["description"]),
        status=cast(TaskStatus, defaults["status"]),
        priority=cast(Priority, defaults["priority"]),
        assigned_to=cast(str | None, defaults["assigned_to"]),
        created_at=cast(datetime, defaults["created_at"]),
        updated_at=cast(datetime, defaults["updated_at"]),
        due_date=cast(datetime | None, defaults["due_date"]),
        estimated_hours=cast(float, defaults["estimated_hours"]),
        actual_hours=cast(float, defaults["actual_hours"]),
        dependencies=cast(List[str], defaults["dependencies"]),
        labels=cast(List[str], defaults["labels"]),
    )


class TestPhaseDependencyEnforcer:
    """Test suite for PhaseDependencyEnforcer"""

    @pytest.fixture
    def enforcer(self) -> PhaseDependencyEnforcer:
        """Create a PhaseDependencyEnforcer instance"""
        return PhaseDependencyEnforcer()

    @pytest.fixture
    def sample_tasks(self) -> List[Task]:
        """Create sample tasks for testing"""
        from datetime import datetime

        return [
            Task(
                id="design-001",
                name="Design authentication system",
                description="Create authentication flow diagrams",
                labels=["auth", "design"],
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                dependencies=[],
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=4.0,
            ),
            Task(
                id="impl-001",
                name="Implement login API",
                description="Build REST endpoints for user login",
                labels=["auth", "backend"],
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                dependencies=[],
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=8.0,
            ),
            Task(
                id="test-001",
                name="Test authentication endpoints",
                description="Write unit tests for auth API",
                labels=["auth", "testing"],
                status=TaskStatus.TODO,
                priority=Priority.MEDIUM,
                dependencies=[],
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=4.0,
            ),
            Task(
                id="doc-001",
                name="Document authentication API",
                description="Write API documentation for auth endpoints",
                labels=["auth", "documentation"],
                status=TaskStatus.TODO,
                priority=Priority.LOW,
                dependencies=[],
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=2.0,
            ),
        ]

    def test_single_feature_phase_ordering(
        self, enforcer: PhaseDependencyEnforcer, sample_tasks: List[Task]
    ) -> None:
        """Test that tasks within a single feature follow phase ordering"""
        # Apply phase dependencies
        result_tasks = enforcer.enforce_phase_dependencies(sample_tasks)

        # Convert to dict for easier lookup
        task_dict = {task.id: task for task in result_tasks}

        # Check design has no dependencies (it's first)
        assert task_dict["design-001"].dependencies == []

        # Check implementation depends on design
        assert "design-001" in task_dict["impl-001"].dependencies

        # Check test depends on both design and implementation
        assert "design-001" in task_dict["test-001"].dependencies
        assert "impl-001" in task_dict["test-001"].dependencies

        # Check documentation depends on all previous phases
        assert "design-001" in task_dict["doc-001"].dependencies
        assert "impl-001" in task_dict["doc-001"].dependencies
        assert "test-001" in task_dict["doc-001"].dependencies

    def test_multiple_features_isolation(
        self, enforcer: PhaseDependencyEnforcer
    ) -> None:
        """Test that dependencies are isolated within features"""
        tasks = [
            # Auth feature
            create_test_task("auth-design", "Design auth system", labels=["auth"]),
            create_test_task("auth-impl", "Implement auth", labels=["auth"]),
            create_test_task("auth-test", "Test auth", labels=["auth"]),
            # Payment feature
            create_test_task("pay-design", "Design payment system", labels=["payment"]),
            create_test_task("pay-impl", "Implement payment", labels=["payment"]),
            create_test_task("pay-test", "Test payment", labels=["payment"]),
        ]

        result_tasks = enforcer.enforce_phase_dependencies(tasks)
        task_dict = {task.id: task for task in result_tasks}

        # Auth implementation should only depend on auth design, not payment design
        assert "auth-design" in task_dict["auth-impl"].dependencies
        assert "pay-design" not in task_dict["auth-impl"].dependencies

        # Payment test should only depend on payment tasks
        assert "pay-impl" in task_dict["pay-test"].dependencies
        assert "auth-impl" not in task_dict["pay-test"].dependencies

    def test_feature_identification_from_name(
        self, enforcer: PhaseDependencyEnforcer
    ) -> None:
        """Test fine-grained feature identification from task names"""
        task1 = create_test_task("1", "Design authentication flow", labels=[])
        task2 = create_test_task("2", "Build payment processing", labels=[])
        task3 = create_test_task("3", "Create user dashboard", labels=[])

        # Fine-grained: uses full name after phase prefix
        assert enforcer._identify_task_feature(task1) == "authentication-flow"
        assert enforcer._identify_task_feature(task2) == "payment-processing"
        assert enforcer._identify_task_feature(task3) == "user-dashboard"

    def test_feature_identification_from_labels(
        self, enforcer: PhaseDependencyEnforcer
    ) -> None:
        """Test feature identification prioritizes explicit labels"""
        task1 = create_test_task("1", "Generic task", labels=["feature:checkout"])
        task2 = create_test_task("2", "Another task", labels=["authentication"])

        assert enforcer._identify_task_feature(task1) == "checkout"
        assert enforcer._identify_task_feature(task2) == "authentication"

    def test_phase_classification(self, enforcer: PhaseDependencyEnforcer) -> None:
        """Test task phase classification"""
        tasks = [
            create_test_task("1", "Design API architecture", labels=[]),
            create_test_task("2", "Implement user service", labels=[]),
            create_test_task("3", "Write unit tests for API", labels=[]),
            create_test_task("4", "Document API endpoints", labels=[]),
        ]

        phase_tasks = enforcer._classify_tasks_by_phase(tasks)

        assert len(phase_tasks[TaskPhase.DESIGN]) == 1
        assert len(phase_tasks[TaskPhase.IMPLEMENTATION]) == 1
        assert len(phase_tasks[TaskPhase.TESTING]) == 1
        assert len(phase_tasks[TaskPhase.DOCUMENTATION]) == 1

    def test_enhanced_task_support(self, enforcer: PhaseDependencyEnforcer) -> None:
        """Test that task dependency enforcement works properly"""
        # Test with tasks that have feature labels
        tasks = [
            create_test_task("design-001", "Design system", labels=["feature:auth"]),
            create_test_task("impl-001", "Implement system", labels=["feature:auth"]),
        ]

        result_tasks = enforcer.enforce_phase_dependencies(tasks)

        # Basic dependency check - the enforcer should add dependencies between phases
        task_dict = {task.id: task for task in result_tasks}
        assert "design-001" in task_dict["impl-001"].dependencies

    def test_preserve_existing_dependencies(
        self, enforcer: PhaseDependencyEnforcer
    ) -> None:
        """Test that existing manual dependencies are preserved"""
        tasks = [
            create_test_task("design-001", "Design API", dependencies=[]),
            create_test_task(
                "impl-001", "Implement API", dependencies=["external-001"]
            ),
            create_test_task("test-001", "Test API", dependencies=["manual-001"]),
        ]

        result_tasks = enforcer.enforce_phase_dependencies(tasks)
        task_dict = {task.id: task for task in result_tasks}

        # Check that manual dependencies are preserved
        assert "external-001" in task_dict["impl-001"].dependencies
        assert "manual-001" in task_dict["test-001"].dependencies

        # And phase dependencies are added
        assert "design-001" in task_dict["impl-001"].dependencies
        assert "impl-001" in task_dict["test-001"].dependencies

    def test_validate_phase_ordering(self, enforcer: PhaseDependencyEnforcer) -> None:
        """Test phase ordering validation"""
        # Valid ordering
        valid_tasks = [
            create_test_task("1", "Design", dependencies=[]),
            create_test_task("2", "Implement", dependencies=["1"]),
            create_test_task("3", "Test", dependencies=["2"]),
        ]

        is_valid, errors = enforcer.validate_phase_ordering(valid_tasks)
        assert is_valid
        assert len(errors) == 0

        # Invalid ordering - test depends on documentation
        invalid_tasks = [
            create_test_task("1", "Test something", dependencies=["2"]),
            create_test_task("2", "Document something", dependencies=[]),
        ]

        is_valid, errors = enforcer.validate_phase_ordering(invalid_tasks)
        assert not is_valid
        assert len(errors) > 0
        assert "Phase order violation" in errors[0]

    def test_empty_project(self, enforcer: PhaseDependencyEnforcer) -> None:
        """Test handling of empty project"""
        result = enforcer.enforce_phase_dependencies([])
        assert result == []

    def test_single_task_project(self, enforcer: PhaseDependencyEnforcer) -> None:
        """Test project with single task"""
        tasks = [create_test_task("1", "Implement feature", dependencies=[])]
        result = enforcer.enforce_phase_dependencies(tasks)

        assert len(result) == 1
        assert result[0].dependencies == []

    def test_all_same_phase_tasks(self, enforcer: PhaseDependencyEnforcer) -> None:
        """Test project where all tasks are in same phase"""
        tasks = [
            create_test_task("1", "Implement feature A", labels=["feature-a"]),
            create_test_task("2", "Implement feature B", labels=["feature-b"]),
            create_test_task("3", "Implement feature C", labels=["feature-c"]),
        ]

        result = enforcer.enforce_phase_dependencies(tasks)

        # No dependencies should be added between tasks in same phase
        for task in result:
            assert task.dependencies == []

    def test_infrastructure_phase_ordering(
        self, enforcer: PhaseDependencyEnforcer
    ) -> None:
        """Test that infrastructure phase is ordered correctly"""
        tasks = [
            create_test_task(
                "design-001", "Design system architecture", labels=["infra"]
            ),
            create_test_task("infra-001", "Setup database", labels=["infra"]),
            create_test_task("impl-001", "Implement API", labels=["infra"]),
        ]

        result_tasks = enforcer.enforce_phase_dependencies(tasks)
        task_dict = {task.id: task for task in result_tasks}

        # Infrastructure should depend on design
        assert "design-001" in task_dict["infra-001"].dependencies

        # Implementation should depend on both design and infrastructure
        assert "design-001" in task_dict["impl-001"].dependencies
        assert "infra-001" in task_dict["impl-001"].dependencies

    def test_get_phase_statistics(
        self, enforcer: PhaseDependencyEnforcer, sample_tasks: List[Task]
    ) -> None:
        """Test phase statistics generation"""
        # Apply dependencies first
        result_tasks = enforcer.enforce_phase_dependencies(sample_tasks)

        stats = enforcer.get_phase_statistics(result_tasks)

        assert stats["total_tasks"] == 4
        assert stats["feature_count"] == 1
        assert "auth" in stats["features_identified"]
        assert stats["dependency_count"] > 0
        assert stats["phase_distribution"]["DESIGN"] == 1
        assert stats["phase_distribution"]["IMPLEMENTATION"] == 1
        assert stats["phase_distribution"]["TESTING"] == 1
        assert stats["phase_distribution"]["DOCUMENTATION"] == 1

    def test_complex_feature_extraction(
        self, enforcer: PhaseDependencyEnforcer
    ) -> None:
        """Test fine-grained feature name extraction from complex task names"""
        test_cases = [
            # Fine-grained: uses full name after phase prefix
            ("Design user authentication system", "user-authentication-system"),
            ("Build payment processing service", "payment-processing-service"),
            ("Create dashboard analytics module", "dashboard-analytics-module"),
            ("Implement notification service", "notification-service"),
            ("Test user registration flow", "user-registration-flow"),
            ("Document API gateway", "api-gateway"),
        ]

        for task_name, expected_feature in test_cases:
            task = create_test_task("1", task_name, labels=[])
            assert enforcer._identify_task_feature(task) == expected_feature

    @pytest.mark.parametrize(
        "task_name,expected_phase",
        [
            ("Design user interface", TaskPhase.DESIGN),
            ("Plan system architecture", TaskPhase.DESIGN),
            (
                "Design wireframes",
                TaskPhase.DESIGN,
            ),  # "wireframes" with design verb is classified as design
            ("Setup database", TaskPhase.INFRASTRUCTURE),
            ("Configure servers", TaskPhase.INFRASTRUCTURE),
            ("Implement login feature", TaskPhase.IMPLEMENTATION),
            ("Build API endpoints", TaskPhase.IMPLEMENTATION),
            ("Write unit tests", TaskPhase.TESTING),
            ("Create test scenarios", TaskPhase.TESTING),
            ("Document API", TaskPhase.DOCUMENTATION),
            ("Write user guide", TaskPhase.DOCUMENTATION),
            ("Deploy to production", TaskPhase.DEPLOYMENT),
            ("Release version 1.0", TaskPhase.DEPLOYMENT),
        ],
    )
    def test_phase_classification_variations(
        self,
        enforcer: PhaseDependencyEnforcer,
        task_name: str,
        expected_phase: TaskPhase,
    ) -> None:
        """Test phase classification with various task names"""
        task = create_test_task("1", task_name, labels=[])
        phase_tasks = enforcer._classify_tasks_by_phase([task])

        assert task in phase_tasks[expected_phase]
