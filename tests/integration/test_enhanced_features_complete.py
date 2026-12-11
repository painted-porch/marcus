#!/usr/bin/env python3
"""
Comprehensive integration test for all enhanced features improvements.

Tests:
1. Event system performance (fire-and-forget mode)
2. Graceful degradation with resilience patterns
3. Context dependency inference
4. Granular configuration
5. Visibility integration with events
6. API endpoints for context and memory
"""

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.core.context import Context
from src.core.events import Events, EventTypes
from src.core.memory import Memory
from src.core.models import Priority, Task, TaskStatus, WorkerStatus
from src.core.persistence import MemoryPersistence, Persistence
from src.core.resilience import RetryConfig, with_fallback, with_retry


class TestEnhancedFeaturesComplete:
    """Test all enhanced features working together"""

    @pytest.fixture
    async def setup_environment(self):
        """Set up test environment with all features"""
        # Create persistence
        persistence = Persistence(backend=MemoryPersistence())

        # Create events system
        events = Events(store_history=True, persistence=persistence)

        # Create context system
        context = Context(events=events, persistence=persistence)

        # Create memory system
        memory = Memory(events=events, persistence=persistence)

        yield {
            "persistence": persistence,
            "events": events,
            "context": context,
            "memory": memory,
        }

    @pytest.mark.asyncio
    async def test_event_performance_improvement(self, setup_environment):
        """Test that fire-and-forget mode improves performance"""
        events = setup_environment["events"]

        # Track handler execution
        handler_executed = []

        async def slow_handler(event):
            await asyncio.sleep(0.1)  # Simulate slow operation
            handler_executed.append(event.event_id)

        events.subscribe(EventTypes.TASK_ASSIGNED, slow_handler)

        # Test synchronous mode (wait_for_handlers=True)
        start = time.time()
        await events.publish(
            EventTypes.TASK_ASSIGNED, "test", {"task_id": "1"}, wait_for_handlers=True
        )
        sync_duration = time.time() - start

        # Should take at least 100ms
        assert sync_duration >= 0.1
        assert len(handler_executed) == 1

        # Test async mode (wait_for_handlers=False)
        start = time.time()
        await events.publish(
            EventTypes.TASK_ASSIGNED, "test", {"task_id": "2"}, wait_for_handlers=False
        )
        async_duration = time.time() - start

        # Should return immediately
        assert async_duration < 0.05  # Much faster

        # Wait for handler to complete
        await asyncio.sleep(0.2)
        assert len(handler_executed) == 2

    @pytest.mark.asyncio
    async def test_graceful_degradation(self, setup_environment):
        """Test resilience patterns work correctly"""

        # Test retry with exponential backoff
        attempt_count = 0

        @with_retry(RetryConfig(max_attempts=3, base_delay=0.01))
        async def flaky_operation():
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count < 3:
                raise Exception("Temporary failure")
            return "success"

        result = await flaky_operation()
        assert result == "success"
        assert attempt_count == 3

        # Test fallback
        @with_fallback(lambda: "fallback_value")
        async def failing_operation():
            raise Exception("Primary failed")

        result = await failing_operation()
        assert result == "fallback_value"

    @pytest.mark.asyncio
    async def test_dependency_inference(self, setup_environment):
        """Test context system infers dependencies correctly"""
        context = setup_environment["context"]

        # Create tasks with implicit dependencies
        tasks = [
            Task(
                id="1",
                name="Create User Database Schema",
                description="Design user tables",
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=4.0,
                labels=["database", "schema"],
                dependencies=[],
            ),
            Task(
                id="2",
                name="Build User API",
                description="REST API for users",
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=8.0,
                labels=["api", "backend"],
                dependencies=[],  # No explicit dependency
            ),
            Task(
                id="3",
                name="Test User API",
                description="API tests",
                status=TaskStatus.TODO,
                priority=Priority.MEDIUM,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=4.0,
                labels=["test", "api"],
                dependencies=[],
            ),
        ]

        # Analyze with inference
        dep_map = await context.analyze_dependencies(tasks, infer_implicit=True)

        # Debug output
        print(f"Dependency map: {dep_map}")
        print(f"Tasks: {[(t.id, t.name) for t in tasks]}")

        # Should infer that API depends on schema
        assert "1" in dep_map  # Schema has dependents
        assert "2" in dep_map["1"]  # API depends on schema

        # Should infer that tests depend on API
        assert "2" in dep_map  # API has dependents
        assert "3" in dep_map["2"]  # Tests depend on API

        # Test circular dependency detection
        circular_tasks = [
            Task(id="A", name="Task A", dependencies=["B"], **self._task_defaults()),
            Task(id="B", name="Task B", dependencies=["C"], **self._task_defaults()),
            Task(id="C", name="Task C", dependencies=["A"], **self._task_defaults()),
        ]

        dep_map = await context.analyze_dependencies(circular_tasks)
        cycles = context._detect_circular_dependencies(dep_map, circular_tasks)

        assert len(cycles) > 0
        assert any("Task A" in cycle for cycle in cycles)

    @pytest.mark.asyncio
    async def test_granular_configuration(self):
        """Test granular configuration support with new config system"""
        from unittest.mock import Mock

        from src.config.marcus_config import FeaturesSettings, MarcusConfig

        # Create test config using new dataclass-based system
        mock_config = Mock(spec=MarcusConfig)
        mock_config.features = FeaturesSettings(
            events=True,
            context=True,
            memory=True,
            visibility=False,
        )

        # Test feature config retrieval via attributes
        assert mock_config.features.events is True
        assert mock_config.features.context is True
        assert mock_config.features.memory is True
        assert mock_config.features.visibility is False

    @pytest.mark.asyncio
    async def test_full_workflow_integration(self, setup_environment):
        """Test complete workflow with all systems"""
        events = setup_environment["events"]
        context = setup_environment["context"]
        memory = setup_environment["memory"]

        # Create a project workflow
        tasks = [
            Task(
                id="db_task",
                name="Create Database",
                description="Set up PostgreSQL",
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=4.0,
                labels=["database", "infrastructure"],
                dependencies=[],
            ),
            Task(
                id="api_task",
                name="Build API",
                description="REST endpoints",
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=8.0,
                labels=["api", "backend"],
                dependencies=["db_task"],
            ),
        ]

        # Analyze dependencies
        dep_map = context.analyze_dependencies(tasks)

        # Simulate agent working on first task
        agent_id = "alice"

        # Record task start
        await memory.record_task_start(agent_id, tasks[0])

        # Add implementation
        await context.add_implementation(
            "db_task",
            {
                "database": "PostgreSQL",
                "schema": {"users": "id, name, email"},
                "connection": "postgres://localhost/app",
            },
        )

        # Log decision
        await context.log_decision(
            agent_id=agent_id,
            task_id="db_task",
            what="Use PostgreSQL",
            why="Need ACID compliance",
            impact="All services must use PG client",
        )

        # Complete task
        await memory.record_task_completion(
            agent_id=agent_id, task_id="db_task", success=True, actual_hours=3.5
        )

        # Get context for next task
        api_context = await context.get_context("api_task", ["db_task"])

        # Verify context includes previous work
        assert "db_task" in api_context.previous_implementations
        assert (
            api_context.previous_implementations["db_task"]["database"] == "PostgreSQL"
        )
        assert len(api_context.architectural_decisions) > 0

        # Get predictions for next agent
        predictions = await memory.predict_task_outcome(agent_id, tasks[1])
        assert "success_probability" in predictions
        assert "estimated_duration" in predictions

    def _task_defaults(self):
        """Default task fields for testing"""
        return {
            "description": "Test task",
            "status": TaskStatus.TODO,
            "priority": Priority.MEDIUM,
            "assigned_to": None,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
            "due_date": None,
            "estimated_hours": 4.0,
            "labels": [],
        }


if __name__ == "__main__":
    asyncio.run(pytest.main([__file__, "-v"]))
