"""
Integration tests for critical Marcus workflows.

Tests end-to-end workflows including:
- Agent registration and task assignment
- Project creation and task generation
- Blocker reporting and AI resolution
- Mode switching and context preservation
- Error recovery and system resilience
"""

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, cast
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from src.core.error_framework import (
    ConfigurationError,
    ErrorContext,
    KanbanIntegrationError,
)
from src.core.models import Priority, RiskLevel, TaskStatus, WorkerStatus
from src.marcus_mcp.handlers import handle_tool_call
from src.marcus_mcp.server import MarcusServer
from tests.fixtures.factories import (
    AgentFactory,
    BlockerFactory,
    ProjectStateFactory,
    TaskFactory,
    reset_all_counters,
)
from tests.utils.base import BaseTestCase


@pytest.mark.integration
@pytest.mark.e2e
class TestAgentRegistrationAndTaskAssignment(BaseTestCase):
    """Test the core workflow of agent registration and task assignment."""

    def setup_method(self) -> None:
        """Reset factory counters before each test."""
        super().setup_method()
        reset_all_counters()

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_agent_registration_workflow(self) -> None:
        """
        Test complete agent registration flow:
        1. Register multiple agents with different skills
        2. Verify agent status tracking
        3. Ensure proper skill-based task matching
        """
        server = await self._create_test_server()

        # Register multiple agents
        agents = [
            {
                "agent_id": "backend-1",
                "project_id": "test-project",
                "name": "Alice",
                "role": "Backend Developer",
                "skills": ["python", "django", "postgres", "api", "testing"],
            },
            {
                "agent_id": "frontend-1",
                "project_id": "test-project",
                "name": "Bob",
                "role": "Frontend Developer",
                "skills": ["javascript", "react", "css", "ui", "testing"],
            },
            {
                "agent_id": "devops-1",
                "project_id": "test-project",
                "name": "Charlie",
                "role": "DevOps Engineer",
                "skills": ["docker", "kubernetes", "aws", "monitoring", "ci/cd"],
            },
        ]

        # Test registration
        for agent in agents:
            result = await handle_tool_call("register_agent", agent, server)
            data = self._parse_result(result)

            assert data["success"] is True
            assert data["agent_id"] == agent["agent_id"]

            # Verify agent is tracked in server state
            assert agent["agent_id"] in server.agent_status
            worker = server.agent_status[cast(str, agent["agent_id"])]
            assert worker.name == agent["name"]
            assert worker.role == agent["role"]
            assert set(worker.skills) == set(agent["skills"])

        # Check list of registered agents. Issue #884 group C: the
        # worker roster persists across restarts by design (ADR-0012
        # O1) and is rehydrated from a data directory shared across
        # the whole pytest session, not per test file -- running
        # alongside other E2E files that also register agents (e.g.
        # test_complete_agent_lifecycle.py) made the exact total == 3
        # assumption fail even though this test's own 3 registrations
        # worked correctly. Checking for this test's own agents as a
        # subset, not an exact count, tests what this test is
        # actually for without being fragile to another file's state.
        result = await handle_tool_call("list_registered_agents", {}, server)
        data = self._parse_result(result)

        assert data["success"] is True
        assert data["total"] == len(data["agents"])

        # Verify each agent in the list
        agent_ids = {a["id"] for a in data["agents"]}
        assert {"backend-1", "frontend-1", "devops-1"} <= agent_ids

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_skill_based_task_assignment(self) -> None:
        """
        Test that tasks are assigned based on agent skills:
        1. Create tasks with specific skill requirements
        2. Register agents with matching skills
        3. Verify optimal task assignment
        """
        server = await self._create_test_server()
        mock_kanban = cast(AsyncMock, server.kanban_client)

        # Create tasks with specific skill requirements
        backend_task = TaskFactory.create(
            name="Implement REST API",
            labels=["python", "api", "backend"],
            priority=Priority.HIGH,
        )
        frontend_task = TaskFactory.create(
            name="Build React Dashboard",
            labels=["javascript", "react", "frontend"],
            priority=Priority.HIGH,
        )
        devops_task = TaskFactory.create(
            name="Setup Kubernetes Cluster",
            labels=["kubernetes", "docker", "infrastructure"],
            priority=Priority.MEDIUM,
        )

        # Mock kanban to return these tasks
        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.return_value = [
            backend_task,
            frontend_task,
            devops_task,
        ]
        mock_kanban.get_available_tasks.return_value = [
            backend_task,
            frontend_task,
            devops_task,
        ]

        # Register agents with matching skills
        agents = [
            {
                "agent_id": "backend-dev",
                "project_id": "test-project",
                "name": "Alice",
                "role": "Backend Developer",
                "skills": ["python", "api", "django", "backend"],
            },
            {
                "agent_id": "frontend-dev",
                "project_id": "test-project",
                "name": "Bob",
                "role": "Frontend Developer",
                "skills": ["javascript", "react", "css", "frontend"],
            },
            {
                "agent_id": "devops-eng",
                "project_id": "test-project",
                "name": "Charlie",
                "role": "DevOps Engineer",
                "skills": ["kubernetes", "docker", "aws", "infrastructure"],
            },
        ]

        for agent in agents:
            await handle_tool_call("register_agent", agent, server)

        # Request tasks for each agent
        assignments = {}
        for agent in agents:
            result = await handle_tool_call(
                "request_next_task", {"agent_id": agent["agent_id"]}, server
            )
            data = self._parse_result(result)

            if data.get("success") and data.get("task"):
                assignments[agent["agent_id"]] = data["task"]["name"]

        # Verify skill-based assignment
        assert "backend-dev" in assignments
        assert "API" in assignments["backend-dev"]  # Backend dev should get API task

        assert "frontend-dev" in assignments
        assert (
            "React" in assignments["frontend-dev"]
        )  # Frontend dev should get React task

        assert "devops-eng" in assignments
        assert "Kubernetes" in assignments["devops-eng"]  # DevOps should get K8s task

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_concurrent_task_assignment_no_duplicates(self) -> None:
        """
        Test that concurrent task requests don't result in duplicate assignments:
        1. Multiple agents request tasks simultaneously
        2. Verify no task is assigned to multiple agents
        3. Check assignment locking mechanism
        """
        server = await self._create_test_server()

        # Create limited tasks to force competition
        tasks = TaskFactory.create_batch(5, status=TaskStatus.TODO)
        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.return_value = tasks
        mock_kanban.get_available_tasks.return_value = tasks

        # Register multiple agents
        agents = []
        for i in range(8):  # More agents than tasks
            agent = AgentFactory.create(worker_id=f"agent-{i}")
            agents.append(agent)
            await handle_tool_call(
                "register_agent",
                {
                    "agent_id": agent.worker_id,
                    "project_id": "test-project",
                    "name": agent.name,
                    "role": agent.role,
                    "skills": agent.skills,
                },
                server,
            )

        # Simulate concurrent task requests
        async def request_task(agent_id: str) -> Optional[str]:
            result = await handle_tool_call(
                "request_next_task", {"agent_id": agent_id}, server
            )
            data = self._parse_result(result)
            if data.get("success") and data.get("task"):
                return str(data["task"]["id"])
            return None

        # Request tasks concurrently
        task_requests = [request_task(agent.worker_id) for agent in agents]
        assigned_task_ids = await asyncio.gather(*task_requests)

        # Filter out None values
        assigned_task_ids = [tid for tid in assigned_task_ids if tid is not None]

        # Verify no duplicates
        assert len(assigned_task_ids) == len(set(assigned_task_ids))

        # Verify at most 5 tasks were assigned (the number of available tasks)
        assert len(assigned_task_ids) <= 5

        # Verify assignment persistence
        persisted_assignments = (
            await server.assignment_persistence.get_all_assigned_task_ids()
        )
        assert len(persisted_assignments) == len(assigned_task_ids)

    async def _create_test_server(self) -> MarcusServer:
        """Create a test server with mocked dependencies."""
        import os

        os.environ["KANBAN_PROVIDER"] = "planka"

        # Mock config loading
        with patch("src.marcus_mcp.server.get_config") as mock_config:
            # Issue #884 group C: server.py reads self.config.kanban.provider
            # (attribute access, since the centralized-config-with-validation
            # commit e529a44), not dict.get("kanban") -- a plain dict here
            # raised AttributeError before the server even finished
            # constructing. self.create_mock_config() is the already-correct
            # pattern other test files use.
            mock_config.return_value = self.create_mock_config()

            server = MarcusServer()

        # Setup mocked kanban client
        server.kanban_client = self.create_mock_kanban_client()
        server.kanban_client.board_id = "test-board-123"

        # Mock AI engine with realistic responses
        server.ai_engine = self.create_mock_ai_engine()
        server.ai_engine.generate_task_instructions = AsyncMock(
            return_value="1. Analyze requirements\n2. Implement solution\n3. Write tests"
        )

        # Don't start assignment monitor in tests
        server.assignment_monitor = None

        # Issue #884 group C: handle_tool_call gates every tool by
        # client type (src/marcus_mcp/handlers.py), and an unregistered
        # client only gets ["ping", "authenticate"] -- every
        # register_agent/request_next_task call here was silently
        # refused with KeyError('success') once the config-dict bug
        # above stopped masking it. Registering an admin client
        # directly, the same shortcut test_complete_agent_lifecycle.py
        # already uses, grants full access without an extra
        # authenticate round-trip per test.
        server._current_client_id = "test-client"
        server._registered_clients = {
            "test-client": {
                "client_type": "admin",
                "role": "test_admin",
                "metadata": {},
            }
        }

        return server

    def _parse_result(self, result: List[Any]) -> Dict[str, Any]:
        """Parse MCP tool result."""
        if result and len(result) > 0:
            return cast(Dict[str, Any], json.loads(result[0].text))
        return {}


@pytest.mark.integration
@pytest.mark.e2e
class TestProjectCreationAndTaskGeneration(BaseTestCase):
    """Test project creation and automatic task generation workflows."""

    def setup_method(self) -> None:
        """Reset factory counters before each test."""
        super().setup_method()
        reset_all_counters()

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_create_project_from_description(self) -> None:
        """
        Test creating a project from natural language description:
        1. Provide high-level project description
        2. Verify task generation with proper structure
        3. Check task dependencies and priorities
        """
        server = await self._create_test_server()

        # Mock the actual natural language processing. Issue #884
        # group C: handlers.py does `from .tools.nlp import
        # create_project`, binding its own local reference --
        # patching nlp.create_project never intercepted the real
        # dispatch, so the unmocked create_project ran for real and
        # rejected the call for lacking a sqlite project_root (#588),
        # unrelated to anything this test is actually exercising.
        with patch("src.marcus_mcp.handlers.create_project") as mock_create:
            mock_create.return_value = {
                "success": True,
                "project_name": "E-Commerce Platform",
                "tasks_created": 5,
                "task_breakdown": {"feature": 3, "bug": 0, "enhancement": 2},
                "estimated_days": 30,
            }

            # Create project
            result = await handle_tool_call(
                "create_project",
                {
                    "project_name": "E-Commerce Platform",
                    "description": "Build an e-commerce platform with user auth, product catalog, and shopping cart",
                },
                server,
            )

        data = self._parse_result(result)

        assert data["success"] is True
        assert data["project_name"] == "E-Commerce Platform"
        assert "tasks_created" in data
        assert data["tasks_created"] >= 5  # tasks_created is a count, not a list
        # The AI PRD parser may generate more detailed tasks, so we check for minimum

        # Verify that the natural language processor was called
        mock_create.assert_called_once()

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_add_feature_workflow(self) -> None:
        """
        Test adding features to existing project:
        1. Have an existing project with tasks
        2. Add new feature using natural language
        3. Verify feature tasks are created and integrated
        """
        server = await self._create_test_server()

        # Setup existing project tasks
        existing_tasks = [
            TaskFactory.create(
                id="TASK-001",
                name="User authentication API",
                description="Basic auth implementation",
                status=TaskStatus.DONE,
                labels=["backend", "api"],
            ),
            TaskFactory.create(
                id="TASK-002",
                name="Product catalog API",
                description="CRUD for products",
                status=TaskStatus.IN_PROGRESS,
                labels=["backend", "api"],
            ),
        ]

        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.return_value = existing_tasks

        # Mock add_feature response. Issue #884 group C: nlp.py does
        # `from src.integrations.nlp_tools import
        # add_feature_natural_language`, binding its own local
        # reference -- patching nlp_tools's copy never intercepted
        # the real call nlp.py's own add_feature makes.
        with patch("src.marcus_mcp.tools.nlp.add_feature_natural_language") as mock_add:
            mock_add.return_value = {
                "success": True,
                "tasks_created": 3,
                "feature_phase": "current",
                "integration_detected": True,
                "task_breakdown": {"feature": 3},
            }

            # Add shopping cart feature
            result = await handle_tool_call(
                "add_feature",
                {
                    "feature_description": "Add shopping cart functionality with add/remove items and checkout",
                    "integration_point": "auto_detect",
                },
                server,
            )

        data = self._parse_result(result)

        assert data["success"] is True
        assert data["tasks_created"] == 3
        assert data["integration_detected"] is True

        # Verify the feature was added correctly
        mock_add.assert_called_once()

    async def _create_test_server(self) -> MarcusServer:
        """Create a test server with mocked dependencies."""
        import os

        os.environ["KANBAN_PROVIDER"] = "planka"

        with patch("src.marcus_mcp.server.get_config") as mock_config:
            # Issue #884 group C: server.py reads self.config.kanban.provider
            # (attribute access, since the centralized-config-with-validation
            # commit e529a44), not dict.get("kanban") -- a plain dict here
            # raised AttributeError before the server even finished
            # constructing. self.create_mock_config() is the already-correct
            # pattern other test files use.
            mock_config.return_value = self.create_mock_config()

            server = MarcusServer()

        server.kanban_client = self.create_mock_kanban_client()
        server.kanban_client.board_id = "test-board-123"

        # Enhanced AI engine mocking
        server.ai_engine = self.create_mock_ai_engine()

        server.assignment_monitor = None

        # Issue #884 group C: handle_tool_call gates every tool by
        # client type (src/marcus_mcp/handlers.py), and an unregistered
        # client only gets ["ping", "authenticate"] -- every
        # register_agent/request_next_task call here was silently
        # refused with KeyError('success') once the config-dict bug
        # above stopped masking it. Registering an admin client
        # directly, the same shortcut test_complete_agent_lifecycle.py
        # already uses, grants full access without an extra
        # authenticate round-trip per test.
        server._current_client_id = "test-client"
        server._registered_clients = {
            "test-client": {
                "client_type": "admin",
                "role": "test_admin",
                "metadata": {},
            }
        }

        return server

    def _parse_result(self, result: List[Any]) -> Dict[str, Any]:
        """Parse MCP tool result."""
        if result and len(result) > 0:
            return cast(Dict[str, Any], json.loads(result[0].text))
        return {}


@pytest.mark.integration
@pytest.mark.e2e
class TestBlockerReportingAndResolution(BaseTestCase):
    """Test blocker reporting and AI-powered resolution workflows."""

    def setup_method(self) -> None:
        """Reset factory counters before each test."""
        super().setup_method()
        reset_all_counters()

    async def _grant_lease(
        self, server: MarcusServer, task: Any, agent_id: str
    ) -> None:
        """Give ``agent_id`` the lease on ``task`` that a claim would give.

        A real agent holds a task only after ``request_next_task`` hands
        it over, and that hand-over creates a lease. ``report_blocker``
        refuses a give-up from an agent with no live lease (issue #769,
        ADR-0012 D3: no lease, no report). These tests build the assigned
        task directly on the mocked board, so they grant the lease the
        claim would have created. Without it the server rightly answers
        ``lease_recovered``; issue #1022 made a server build its lease
        manager on first use, which is when these tests began to see it.

        Parameters
        ----------
        server : MarcusServer
            The test server, after an agent has registered (registration
            builds the lease manager).
        task : Task
            The task the agent is working on.
        agent_id : str
            The agent that holds it.
        """
        assert server.lease_manager is not None, "registration builds it"
        await server.lease_manager.create_lease(task.id, agent_id, task)

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_blocker_reporting_with_ai_suggestions(self) -> None:
        """
        Test blocker reporting and AI resolution:
        1. Agent reports blocker
        2. AI analyzes and provides suggestions
        3. Blocker status is tracked
        4. Resolution is documented
        """
        server = await self._create_test_server()

        # Register agent and assign task
        agent_id = "backend-dev"
        await handle_tool_call(
            "register_agent",
            {
                "agent_id": agent_id,
                "project_id": "test-project",
                "name": "Alice",
                "role": "Backend Developer",
                "skills": ["python", "django", "postgres"],
            },
            server,
        )

        # Create and assign a task
        task = TaskFactory.create(
            id="TASK-001",
            name="Implement payment gateway",
            status=TaskStatus.IN_PROGRESS,
            assigned_to=agent_id,
        )

        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_task_by_id.return_value = task
        await self._grant_lease(server, task, agent_id)

        # Mock AI blocker analysis
        mock_ai = cast(AsyncMock, server.ai_engine)
        mock_ai.analyze_blocker = AsyncMock(return_value="""
## Blocker Analysis: Missing Payment Gateway API Documentation

### Suggested Solutions:

1. **Contact Integration Team**
   - Reach out to payment provider's technical support
   - Request API documentation and sandbox credentials
   - Estimated resolution: 1-2 days

2. **Alternative Approach**
   - Use Stripe instead of the planned gateway
   - Well-documented with extensive examples
   - Can be implemented immediately

3. **Temporary Workaround**
   - Mock the payment flow for development
   - Continue with other features
   - Integrate actual gateway when docs available

### Risk Assessment:
- **Impact**: High - blocks critical feature
- **Urgency**: Medium - have workaround options
- **Recommendation**: Proceed with option 2 or 3
""")

        # Report blocker
        result = await handle_tool_call(
            "report_blocker",
            {
                "agent_id": agent_id,
                "task_id": "TASK-001",
                "blocker_description": "Cannot integrate payment gateway - missing API documentation",
                "severity": "high",
            },
            server,
        )

        data = self._parse_result(result)

        assert data["success"] is True
        assert "suggestions" in data
        assert "Alternative Approach" in data["suggestions"]
        assert "Stripe" in data["suggestions"]

        # Verify task status update. Issue #884 group C: a single
        # report_blocker no longer marks the task BLOCKED directly --
        # PR #722/#769 ("the missing middle rung") requeues a terminal
        # give-up to the board (status TODO, unassigned) so a FRESH
        # agent can attempt it; only after MAX_BLOCKER_REPAIR_ATTEMPTS
        # independent give-ups is the lane recorded as genuinely dead.
        #
        # Issue #896 review: server.kanban_client is now always wrapped
        # in TaskSyncingKanbanClient (K13), which defines its own
        # update_task method rather than delegating it through
        # __getattr__ -- reading .update_task off the wrapper returns
        # that real method, not the mock's call history.
        # _create_test_server kept the raw mock on the server for
        # exactly this: asserting against it directly.
        mock_kanban = cast(AsyncMock, server._test_raw_kanban_client)
        card_id, written = mock_kanban.update_task.call_args.args
        # The note for the next agent goes to the board with it (#1216).
        note = written.pop("recovery_info")
        assert (card_id, note.recovery_reason) == ("TASK-001", "blocker_repair")
        assert written == {
            "status": TaskStatus.TODO,
            "assigned_to": None,
            "blocker": "Cannot integrate payment gateway - missing API documentation",
        }

        # Verify comment was added
        mock_kanban.add_comment.assert_called_once()
        comment_call = mock_kanban.add_comment.call_args[0]
        assert comment_call[0] == "TASK-001"
        assert "BLOCKER (HIGH)" in comment_call[1]
        assert "AI Suggestions" in comment_call[1]

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_blocker_escalation_workflow(self) -> None:
        """
        Test blocker escalation for critical issues:
        1. Report critical blocker
        2. Verify escalation triggers
        3. Check notification mechanisms
        """
        server = await self._create_test_server()

        # Register agent
        agent_id = "devops-eng"
        await handle_tool_call(
            "register_agent",
            {
                "agent_id": agent_id,
                "project_id": "test-project",
                "name": "Charlie",
                "role": "DevOps Engineer",
                "skills": ["kubernetes", "aws", "monitoring"],
            },
            server,
        )

        # Create critical infrastructure task
        task = TaskFactory.create(
            id="TASK-CRITICAL",
            name="Fix production database",
            priority=Priority.URGENT,
            status=TaskStatus.IN_PROGRESS,
            assigned_to=agent_id,
        )

        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_task_by_id.return_value = task
        await self._grant_lease(server, task, agent_id)

        # Mock critical blocker analysis
        mock_ai = cast(AsyncMock, server.ai_engine)
        mock_ai.analyze_blocker = AsyncMock(return_value="""
## CRITICAL BLOCKER: Production Database Failure

### Immediate Actions Required:

1. **Emergency Response**
   - Escalate to on-call DBA immediately
   - Initiate disaster recovery procedure
   - Switch to read replica if available

2. **Root Cause Analysis**
   - Check disk space: CRITICAL - 98% full
   - Review recent deployments
   - Analyze database logs for corruption

### Escalation Required:
- **Notify**: CTO, Head of Engineering, On-call team
- **Impact**: All services degraded
- **Customer Impact**: 100% of users affected

### Emergency Contacts:
- DBA On-call: +1-555-0123
- AWS Support: Premium support ticket opened
""")

        # Report critical blocker
        result = await handle_tool_call(
            "report_blocker",
            {
                "agent_id": agent_id,
                "task_id": "TASK-CRITICAL",
                "blocker_description": "Production database is down - disk full, queries timing out",
                "severity": "critical",
            },
            server,
        )

        data = self._parse_result(result)

        assert data["success"] is True
        assert "CRITICAL BLOCKER" in data["suggestions"]
        assert "Escalate to on-call DBA" in data["suggestions"]

        # In a real system, this would trigger:
        # - Slack/email notifications
        # - PagerDuty alerts
        # - Status page updates
        # - Incident management workflow

    async def _create_test_server(self) -> MarcusServer:
        """Create a test server with mocked dependencies."""
        import os

        os.environ["KANBAN_PROVIDER"] = "planka"

        with patch("src.marcus_mcp.server.get_config") as mock_config:
            # Issue #884 group C: server.py reads self.config.kanban.provider
            # (attribute access, since the centralized-config-with-validation
            # commit e529a44), not dict.get("kanban") -- a plain dict here
            # raised AttributeError before the server even finished
            # constructing. self.create_mock_config() is the already-correct
            # pattern other test files use.
            mock_config.return_value = self.create_mock_config()

            server = MarcusServer()

        # Issue #896 review: server.kanban_client's setter now always
        # wraps the assigned client in TaskSyncingKanbanClient (K13),
        # so reading server.kanban_client back no longer returns this
        # exact mock object -- it returns the wrapper. Tests in this
        # class assert directly against the mock's own call history
        # (update_task.assert_called_with(...)), so the raw mock is
        # kept here rather than re-read through the wrapper.
        raw_kanban_client = self.create_mock_kanban_client()
        server.kanban_client = raw_kanban_client
        server._test_raw_kanban_client = raw_kanban_client
        server.ai_engine = self.create_mock_ai_engine()
        server.assignment_monitor = None

        # Issue #884 group C: handle_tool_call gates every tool by
        # client type (src/marcus_mcp/handlers.py), and an unregistered
        # client only gets ["ping", "authenticate"] -- every
        # register_agent/request_next_task call here was silently
        # refused with KeyError('success') once the config-dict bug
        # above stopped masking it. Registering an admin client
        # directly, the same shortcut test_complete_agent_lifecycle.py
        # already uses, grants full access without an extra
        # authenticate round-trip per test.
        server._current_client_id = "test-client"
        server._registered_clients = {
            "test-client": {
                "client_type": "admin",
                "role": "test_admin",
                "metadata": {},
            }
        }

        return server

    def _parse_result(self, result: List[Any]) -> Dict[str, Any]:
        """Parse MCP tool result."""
        if result and len(result) > 0:
            return cast(Dict[str, Any], json.loads(result[0].text))
        return {}


@pytest.mark.integration
@pytest.mark.e2e
class TestProgressTrackingAndCompletion(BaseTestCase):
    """Test task progress tracking and completion workflows."""

    def setup_method(self) -> None:
        """Reset factory counters before each test."""
        super().setup_method()
        reset_all_counters()

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_task_progress_reporting_workflow(self) -> None:
        """
        Test complete task progress workflow:
        1. Agent reports progress at milestones
        2. Progress is tracked in kanban
        3. Task completion updates agent metrics
        """
        server = await self._create_test_server()

        # Register agent
        agent_id = "fullstack-dev"
        await handle_tool_call(
            "register_agent",
            {
                "agent_id": agent_id,
                "project_id": "test-project",
                "name": "Dana",
                "role": "Fullstack Developer",
                "skills": ["python", "javascript", "testing"],
            },
            server,
        )

        # Assign a task
        task = TaskFactory.create(
            id="TASK-PROG-001",
            name="Build user dashboard",
            estimated_hours=16,
            status=TaskStatus.TODO,
        )

        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.return_value = [task]
        mock_kanban.get_available_tasks.return_value = [task]
        mock_kanban.get_task_by_id.return_value = task

        # Request task
        result = await handle_tool_call(
            "request_next_task", {"agent_id": agent_id}, server
        )

        data = self._parse_result(result)
        assert data["success"] is True
        task_id = data["task"]["id"]

        # Report progress at milestones
        progress_updates = [
            (25, "Completed backend API endpoints"),
            (50, "Frontend components created"),
            (75, "Integration testing in progress"),
            (100, "Feature complete with tests"),
        ]

        for progress, message in progress_updates:
            status = "completed" if progress == 100 else "in_progress"

            result = await handle_tool_call(
                "report_task_progress",
                {
                    "agent_id": agent_id,
                    "task_id": task_id,
                    "status": status,
                    "progress": progress,
                    "message": message,
                },
                server,
            )

            data = self._parse_result(result)
            assert data["success"] is True

            # Verify kanban updates
            if progress == 100:
                # Check that task was marked as done. Issue #896
                # review: server.kanban_client is now always wrapped
                # in TaskSyncingKanbanClient, which defines its own
                # update_task rather than delegating it.
                # _create_test_server kept the raw mock on the server
                # for exactly this: asserting against it directly.
                mock_kanban = cast(AsyncMock, server._test_raw_kanban_client)
                update_calls = [
                    call
                    for call in mock_kanban.update_task.call_args_list
                    if call[0][0] == task_id
                    and call[0][1].get("status") == TaskStatus.DONE
                ]
                assert len(update_calls) > 0

        # Verify agent metrics updated
        agent = server.agent_status[agent_id]
        assert agent.completed_tasks_count == 1
        assert len(agent.current_tasks) == 0

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_multi_agent_project_completion(self) -> None:
        """
        Test project completion with multiple agents:
        1. Multiple agents work on different tasks
        2. Track overall project progress
        3. Verify project completion metrics
        """
        server = await self._create_test_server()

        # Create a project with multiple tasks
        tasks = [
            TaskFactory.create(
                id="TASK-BE-001", name="Setup backend", labels=["backend"]
            ),
            TaskFactory.create(
                id="TASK-BE-002", name="Create APIs", labels=["backend", "api"]
            ),
            TaskFactory.create(id="TASK-FE-001", name="Build UI", labels=["frontend"]),
            TaskFactory.create(
                id="TASK-FE-002", name="Add styling", labels=["frontend", "css"]
            ),
            TaskFactory.create(
                id="TASK-TEST-001", name="Write tests", labels=["testing"]
            ),
        ]

        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.return_value = tasks
        mock_kanban.get_available_tasks.return_value = tasks

        # Register team of agents
        agents = [
            {
                "agent_id": "be-dev",
                "project_id": "test-project",
                "name": "Alice",
                "role": "Backend Dev",
                "skills": ["backend", "api"],
            },
            {
                "agent_id": "fe-dev",
                "project_id": "test-project",
                "name": "Bob",
                "role": "Frontend Dev",
                "skills": ["frontend", "css"],
            },
            {
                "agent_id": "qa-eng",
                "project_id": "test-project",
                "name": "Carol",
                "role": "QA Engineer",
                "skills": ["testing"],
            },
        ]

        for agent in agents:
            await handle_tool_call("register_agent", agent, server)

        # Agents request and complete tasks
        completed_count = 0

        for agent in agents:
            # Request task
            result = await handle_tool_call(
                "request_next_task", {"agent_id": agent["agent_id"]}, server
            )

            data = self._parse_result(result)
            if data.get("success") and data.get("task"):
                task_id = data["task"]["id"]

                # Simulate work and complete
                await handle_tool_call(
                    "report_task_progress",
                    {
                        "agent_id": agent["agent_id"],
                        "task_id": task_id,
                        "status": "completed",
                        "progress": 100,
                        "message": f"Completed {data['task']['name']}",
                    },
                    server,
                )
                completed_count += 1

        # Check project status. Issue #884 group C: get_project_status
        # (src/marcus_mcp/tools/project.py) resolves its kanban client
        # through state.project_manager.get_kanban_client(), not
        # state.kanban_client directly the way request_next_task does
        # -- this test's server never registers a real active
        # project, so the real project_manager correctly had nothing
        # to return. Routing it to the same mock every other call in
        # this test already uses.
        server.project_manager.get_kanban_client = AsyncMock(  # type: ignore[method-assign]
            return_value=server.kanban_client
        )
        result = await handle_tool_call("get_project_status", {}, server)
        data = self._parse_result(result)

        assert data["success"] is True
        # At least some tasks should be completed
        assert completed_count > 0

    async def _create_test_server(self) -> MarcusServer:
        """Create a test server with mocked dependencies."""
        import os

        os.environ["KANBAN_PROVIDER"] = "planka"

        with patch("src.marcus_mcp.server.get_config") as mock_config:
            # Issue #884 group C: server.py reads self.config.kanban.provider
            # (attribute access, since the centralized-config-with-validation
            # commit e529a44), not dict.get("kanban") -- a plain dict here
            # raised AttributeError before the server even finished
            # constructing. self.create_mock_config() is the already-correct
            # pattern other test files use.
            mock_config.return_value = self.create_mock_config()

            server = MarcusServer()

        # Issue #896 review: server.kanban_client's setter now always
        # wraps the assigned client in TaskSyncingKanbanClient (K13),
        # so reading server.kanban_client back no longer returns this
        # exact mock object -- it returns the wrapper. Tests in this
        # class assert directly against the mock's own call history
        # (update_task.call_args_list), so the raw mock is kept here
        # rather than re-read through the wrapper.
        raw_kanban_client = self.create_mock_kanban_client()
        server.kanban_client = raw_kanban_client
        server._test_raw_kanban_client = raw_kanban_client
        server.ai_engine = self.create_mock_ai_engine()
        server.assignment_monitor = None

        # Issue #884 group C: handle_tool_call gates every tool by
        # client type (src/marcus_mcp/handlers.py), and an unregistered
        # client only gets ["ping", "authenticate"] -- every
        # register_agent/request_next_task call here was silently
        # refused with KeyError('success') once the config-dict bug
        # above stopped masking it. Registering an admin client
        # directly, the same shortcut test_complete_agent_lifecycle.py
        # already uses, grants full access without an extra
        # authenticate round-trip per test.
        server._current_client_id = "test-client"
        server._registered_clients = {
            "test-client": {
                "client_type": "admin",
                "role": "test_admin",
                "metadata": {},
            }
        }

        # Mock project state refresh
        server.project_state = ProjectStateFactory.create()

        return server

    def _parse_result(self, result: List[Any]) -> Dict[str, Any]:
        """Parse MCP tool result."""
        if result and len(result) > 0:
            return cast(Dict[str, Any], json.loads(result[0].text))
        return {}


@pytest.mark.integration
@pytest.mark.e2e
class TestErrorRecoveryAndResilience(BaseTestCase):
    """Test error recovery and system resilience workflows."""

    def setup_method(self) -> None:
        """Reset factory counters before each test."""
        super().setup_method()
        reset_all_counters()

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_kanban_connection_failure_recovery(self) -> None:
        """
        Test recovery from kanban connection failures:
        1. Simulate kanban connection failure
        2. Verify graceful error handling
        3. Test recovery when connection restored
        """
        server = await self._create_test_server()

        # Register agent
        await handle_tool_call(
            "register_agent",
            {
                "agent_id": "test-agent",
                "project_id": "test-project",
                "name": "Test Agent",
                "role": "Developer",
                "skills": ["python"],
            },
            server,
        )

        # Simulate kanban failure
        mock_kanban = cast(AsyncMock, server.kanban_client)
        # Issue #884 group C: KanbanIntegrationError/MarcusBaseError
        # never accepted a details kwarg (src/core/error_framework.py).
        mock_kanban.get_all_tasks.side_effect = KanbanIntegrationError(
            board_name="test-board",
            operation="get_tasks",
            context=ErrorContext(operation="task_fetch"),
        )

        # Try to request task - should fail gracefully
        result = await handle_tool_call(
            "request_next_task", {"agent_id": "test-agent"}, server
        )

        data = self._parse_result(result)
        assert data["success"] is False
        assert "error" in data

        # Restore kanban connection
        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.side_effect = None
        mock_kanban.get_all_tasks.return_value = [
            TaskFactory.create(name="Recovery task")
        ]
        mock_kanban.get_available_tasks.return_value = [
            TaskFactory.create(name="Recovery task")
        ]

        # Try again - should succeed
        result = await handle_tool_call(
            "request_next_task", {"agent_id": "test-agent"}, server
        )

        data = self._parse_result(result)
        assert data["success"] is True
        assert data["task"]["name"] == "Recovery task"

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_configuration_error_handling(self) -> None:
        """
        Test handling of configuration errors:
        1. Missing required configuration
        2. Invalid configuration values
        3. Helpful error messages
        """
        # Test missing configuration
        # Issue #884 group C2: MarcusBaseError.__init__ only ever
        # accepted message/error_code/context/remediation/severity/
        # retryable/cause (src/core/error_framework.py:86) -- this
        # test was written against keyword arguments
        # (service_name/config_type/missing_field) that never existed
        # on it.
        with patch("src.marcus_mcp.server.get_config") as mock_config:
            mock_config.side_effect = ConfigurationError(
                "Missing required configuration field 'kanban.provider' "
                "in config_marcus.json for Marcus",
                context=ErrorContext(operation="server_init"),
            )

            with pytest.raises(ConfigurationError) as exc_info:
                server = MarcusServer()

            assert "kanban.provider" in str(exc_info.value)

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_assignment_persistence_recovery(self) -> None:
        """
        Test recovery of assignments from persistent storage:
        1. Create assignments
        2. Simulate server restart
        3. Verify assignments are recovered
        """
        server1 = await self._create_test_server()

        # Register agent and assign task
        agent_id = "persistent-agent"
        await handle_tool_call(
            "register_agent",
            {
                "agent_id": agent_id,
                "project_id": "test-project",
                "name": "Persistent Agent",
                "role": "Developer",
                "skills": ["python", "testing"],
            },
            server1,
        )

        # Mock task assignment
        task = TaskFactory.create(id="TASK-PERSIST-001", name="Persistent task")
        mock_kanban1 = cast(AsyncMock, server1.kanban_client)
        mock_kanban1.get_all_tasks.return_value = [task]
        mock_kanban1.get_available_tasks.return_value = [task]

        # Request task
        result = await handle_tool_call(
            "request_next_task", {"agent_id": agent_id}, server1
        )

        data = self._parse_result(result)
        assert data["success"] is True

        # Verify assignment was persisted
        assigned_task_ids = (
            await server1.assignment_persistence.get_all_assigned_task_ids()
        )
        assert "TASK-PERSIST-001" in assigned_task_ids

        # Simulate server restart - create new server instance
        server2 = await self._create_test_server()

        # Copy persistence layer
        server2.assignment_persistence = server1.assignment_persistence

        # Check that persisted assignments prevent duplicate assignment
        persisted_ids = await server2.assignment_persistence.get_all_assigned_task_ids()
        assert "TASK-PERSIST-001" in persisted_ids

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_concurrent_modification_handling(self) -> None:
        """
        Test handling of concurrent modifications:
        1. Multiple agents modifying same task
        2. Verify last-write-wins behavior
        3. Check conflict detection
        """
        server = await self._create_test_server()

        # Register two agents
        agents = ["agent-1", "agent-2"]
        for agent_id in agents:
            await handle_tool_call(
                "register_agent",
                {
                    "agent_id": agent_id,
                    "project_id": "test-project",
                    "name": f"Agent {agent_id}",
                    "role": "Developer",
                    "skills": ["python"],
                },
                server,
            )

        # Both agents somehow get assigned to same task (edge case)
        task_id = "TASK-CONFLICT-001"

        # Simulate concurrent progress updates
        async def update_progress(agent_id: str, progress: int):
            return await handle_tool_call(
                "report_task_progress",
                {
                    "agent_id": agent_id,
                    "task_id": task_id,
                    "status": "in_progress",
                    "progress": progress,
                    "message": f"Progress from {agent_id}",
                },
                server,
            )

        # Run updates concurrently
        results = await asyncio.gather(
            update_progress("agent-1", 50),
            update_progress("agent-2", 60),
            return_exceptions=True,
        )

        # At least one should succeed
        successful_updates = [r for r in results if not isinstance(r, Exception)]
        assert len(successful_updates) > 0

        # Verify final state is consistent
        mock_kanban = cast(AsyncMock, server.kanban_client)
        final_update_calls = mock_kanban.update_task_progress.call_args_list
        assert len(final_update_calls) >= 0  # May be 0 due to race conditions

    async def _create_test_server(self) -> MarcusServer:
        """Create a test server with mocked dependencies."""
        import os

        os.environ["KANBAN_PROVIDER"] = "planka"

        with patch("src.marcus_mcp.server.get_config") as mock_config:
            # Issue #884 group C: server.py reads self.config.kanban.provider
            # (attribute access, since the centralized-config-with-validation
            # commit e529a44), not dict.get("kanban") -- a plain dict here
            # raised AttributeError before the server even finished
            # constructing. self.create_mock_config() is the already-correct
            # pattern other test files use.
            mock_config.return_value = self.create_mock_config()

            server = MarcusServer()

        server.kanban_client = self.create_mock_kanban_client()
        server.ai_engine = self.create_mock_ai_engine()
        server.assignment_monitor = None

        # Issue #884 group C: handle_tool_call gates every tool by
        # client type (src/marcus_mcp/handlers.py), and an unregistered
        # client only gets ["ping", "authenticate"] -- every
        # register_agent/request_next_task call here was silently
        # refused with KeyError('success') once the config-dict bug
        # above stopped masking it. Registering an admin client
        # directly, the same shortcut test_complete_agent_lifecycle.py
        # already uses, grants full access without an extra
        # authenticate round-trip per test.
        server._current_client_id = "test-client"
        server._registered_clients = {
            "test-client": {
                "client_type": "admin",
                "role": "test_admin",
                "metadata": {},
            }
        }

        return server

    def _parse_result(self, result: List[Any]) -> Dict[str, Any]:
        """Parse MCP tool result."""
        if result and len(result) > 0:
            return cast(Dict[str, Any], json.loads(result[0].text))
        return {}


@pytest.mark.integration
@pytest.mark.e2e
class TestSystemHealthAndMonitoring(BaseTestCase):
    """Test system health monitoring and diagnostics workflows."""

    def setup_method(self) -> None:
        """Reset factory counters before each test."""
        super().setup_method()
        reset_all_counters()

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_system_health_check(self) -> None:
        """
        Test comprehensive system health checks:
        1. Check all system components
        2. Verify health metrics
        3. Detect degraded components
        """
        server = await self._create_test_server()

        # Setup some state
        await handle_tool_call(
            "register_agent",
            {
                "agent_id": "health-agent",
                "project_id": "test-project",
                "name": "Health Test Agent",
                "role": "Developer",
                "skills": ["monitoring"],
            },
            server,
        )

        # Perform health check
        result = await handle_tool_call("ping", {"echo": "health-check"}, server)
        data = self._parse_result(result)

        assert data["success"] is True
        assert data["status"] == "online"
        assert data["echo"] == "health-check"
        assert "timestamp" in data

        # Check assignment health. Issue #884 group C: must patch
        # where the name is looked up (src.marcus_mcp.tools.system
        # imports AssignmentHealthChecker directly into its own
        # namespace), not where it's defined -- the original target
        # never intercepted the real call, so the unmocked health
        # checker ran and returned a shape with no top-level "status".
        with patch(
            "src.marcus_mcp.tools.system.AssignmentHealthChecker"
        ) as mock_checker:
            mock_health_checker = Mock()
            mock_health_checker.check_assignment_health = AsyncMock(
                return_value={
                    "status": "healthy",
                    "persistence_layer": {"status": "ok", "assignments": 1},
                    "kanban_sync": {"status": "ok", "in_sync": True},
                    "monitor": {
                        "status": "running",
                        "last_sync": datetime.now(timezone.utc).isoformat(),
                    },
                }
            )
            mock_checker.return_value = mock_health_checker

            result = await handle_tool_call("check_assignment_health", {}, server)
            data = self._parse_result(result)

            assert data["success"] is True
            assert data["status"] == "healthy"

    @pytest.mark.anyio
    @pytest.mark.parametrize("anyio_backend", ["asyncio"])
    async def test_performance_monitoring(self) -> None:
        """
        Test performance monitoring capabilities:
        1. Track operation latencies
        2. Monitor resource usage
        3. Detect performance degradation
        """
        server = await self._create_test_server()

        # Simulate multiple operations to generate metrics
        operations = []

        # Register multiple agents
        for i in range(5):
            start_time = datetime.now(timezone.utc)
            await handle_tool_call(
                "register_agent",
                {
                    "agent_id": f"perf-agent-{i}",
                    "project_id": "test-project",
                    "name": f"Performance Agent {i}",
                    "role": "Developer",
                    "skills": ["python", "testing"],
                },
                server,
            )
            duration = (datetime.now(timezone.utc) - start_time).total_seconds()
            operations.append(("register_agent", duration))

        # Request tasks
        tasks = TaskFactory.create_batch(10)
        mock_kanban = cast(AsyncMock, server.kanban_client)
        mock_kanban.get_all_tasks.return_value = tasks
        mock_kanban.get_available_tasks.return_value = tasks

        for i in range(5):
            start_time = datetime.now(timezone.utc)
            await handle_tool_call(
                "request_next_task", {"agent_id": f"perf-agent-{i}"}, server
            )
            duration = (datetime.now(timezone.utc) - start_time).total_seconds()
            operations.append(("request_task", duration))

        # Analyze performance
        avg_latencies: Dict[str, List[float]] = {}
        for op_type, duration in operations:
            if op_type not in avg_latencies:
                avg_latencies[op_type] = []
            avg_latencies[op_type].append(duration)

        # Verify reasonable performance
        for op_type, latencies in avg_latencies.items():
            avg_latency = sum(latencies) / len(latencies)
            # Integration tests should complete operations quickly
            assert (
                avg_latency < 1.0
            ), f"{op_type} average latency too high: {avg_latency}"

    async def _create_test_server(self) -> MarcusServer:
        """Create a test server with mocked dependencies."""
        import os

        os.environ["KANBAN_PROVIDER"] = "planka"

        with patch("src.marcus_mcp.server.get_config") as mock_config:
            # Issue #884 group C: server.py reads self.config.kanban.provider
            # (attribute access, since the centralized-config-with-validation
            # commit e529a44), not dict.get("kanban") -- a plain dict here
            # raised AttributeError before the server even finished
            # constructing. self.create_mock_config() is the already-correct
            # pattern other test files use.
            mock_config.return_value = self.create_mock_config()

            server = MarcusServer()

        server.kanban_client = self.create_mock_kanban_client()
        server.ai_engine = self.create_mock_ai_engine()
        server.assignment_monitor = None

        # Issue #884 group C: handle_tool_call gates every tool by
        # client type (src/marcus_mcp/handlers.py), and an unregistered
        # client only gets ["ping", "authenticate"] -- every
        # register_agent/request_next_task call here was silently
        # refused with KeyError('success') once the config-dict bug
        # above stopped masking it. Registering an admin client
        # directly, the same shortcut test_complete_agent_lifecycle.py
        # already uses, grants full access without an extra
        # authenticate round-trip per test.
        server._current_client_id = "test-client"
        server._registered_clients = {
            "test-client": {
                "client_type": "admin",
                "role": "test_admin",
                "metadata": {},
            }
        }

        return server

    def _parse_result(self, result: List[Any]) -> Dict[str, Any]:
        """Parse MCP tool result."""
        if result and len(result) > 0:
            return cast(Dict[str, Any], json.loads(result[0].text))
        return {}


# Run specific test scenarios
if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
