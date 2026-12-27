"""
Unit tests for closing a builder's card without a review by the kernel (#976).

The kernel used to run the card's tests and ask a model about its code before
it accepted a completion. That is an agent's work now: a ``verify`` card
follows the builder's, and marcus-software's verifier claims it. The kernel
calls no code of an extension (ADR-0013), so it only takes the report.
"""

import ast
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Set
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskAssignment, TaskStatus
from src.integrations.verification_cards import CONTRACT_KEY
from src.marcus_mcp.tools import task as task_module
from src.marcus_mcp.tools.task import report_task_progress
from tests.utils.board_mocks import cards_by_id
from tests.utils.task_types import declaring_registry

pytestmark = pytest.mark.unit

AGENT_ID = "agent_unicorn_3"
TASK_ID = "b27a116b"


def _make_task() -> Task:
    """Build an implementation task as a builder holds it."""
    now = datetime.now(timezone.utc)
    return Task(
        id=TASK_ID,
        name="Implement Animated Digital Clock",
        description="Build the animated flip clock component",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.HIGH,
        assigned_to=AGENT_ID,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=2.0,
        labels=["build"],
    )


def _make_assignment() -> TaskAssignment:
    """Build the assignment record for the task under test."""
    return TaskAssignment(
        task_id=TASK_ID,
        task_name="Implement Animated Digital Clock",
        description="Build the animated flip clock component",
        instructions="Implement the AnimatedClock component",
        estimated_hours=2.0,
        priority=Priority.HIGH,
        dependencies=[],
        assigned_to=AGENT_ID,
        assigned_at=datetime.now(timezone.utc),
        due_date=None,
    )


def _make_state(board_tasks: List[Task]) -> Mock:
    """Build a Mock state whose board holds ``board_tasks``."""
    state = Mock()
    state.initialize_kanban = AsyncMock()
    state.kanban_client = Mock()
    state.kanban_client.project_id = "proj-1"
    state.kanban_client.get_all_tasks = AsyncMock(return_value=board_tasks)
    cards_by_id(state.kanban_client)
    state.kanban_client.update_task = AsyncMock(return_value=None)
    state.kanban_client.update_task_progress = AsyncMock()
    state.kanban_client._load_workspace_state = Mock(
        return_value={"project_root": "/tmp/test-repo"}  # nosec B108
    )
    state.agent_tasks = {AGENT_ID: _make_assignment()}
    state.project_tasks = list(board_tasks)
    state.lease_manager = None
    state.agent_status = {
        AGENT_ID: Mock(skills=[], current_tasks=[], completed_tasks_count=0)
    }
    state.assignment_persistence = Mock()
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.memory = None
    state.provider = "sqlite"
    state.code_analyzer = None
    state.subtask_manager = None
    state.log_event = Mock()
    return state


SRC = Path(__file__).parents[3] / "src"
REVIEWER = "src.ai.validation"


def _imported_by(module: Path) -> Set[str]:
    """Return every module a file imports, inside functions too."""
    names: Set[str] = set()
    for node in ast.walk(ast.parse(module.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


class TestACloseReviewsNoCode:
    """A completion is taken as it is reported."""

    @pytest.mark.asyncio
    async def test_an_implementation_card_closes_with_the_plain_reply(self) -> None:
        """There is no code to be found here, and that is not the kernel's concern."""
        state = _make_state([_make_task()])

        result = await report_task_progress(
            agent_id=AGENT_ID,
            task_id=TASK_ID,
            status="completed",
            progress=100,
            message="AnimatedClock implemented",
            state=state,
        )

        assert result == {
            "success": True,
            "message": "Progress updated successfully",
        }

    @pytest.mark.asyncio
    async def test_a_missing_verifier_is_reported_with_stub_warnings_too(
        self, tmp_path: Path
    ) -> None:
        """Marcus replies early when placeholder code is left; the alert is first."""
        (tmp_path / "clock.js").write_text("// REPLACE this stub\n")
        work, check = _make_task(), _make_task()
        work.output_paths, work.project_id = ["clock.js"], "proj-1"
        check.id, check.task_type, check.project_id = "check", "verify", "proj-1"
        check.status, check.assigned_to = TaskStatus.TODO, None
        check.dependencies = [TASK_ID]
        check.source_context = {CONTRACT_KEY: True}
        state = _make_state([work, check])
        state.project_registry = declaring_registry(
            {
                "verify": {
                    "verifies_task_type": "implement",
                    "offered_to_roles": ["verifier"],
                }
            }
        )
        state.agent_project_map = {AGENT_ID: "proj-1"}
        state.agent_status[AGENT_ID].principal = "agent"
        state.agent_status[AGENT_ID].role = "developer"
        state.kanban_client._load_workspace_state.return_value = {
            "project_root": str(tmp_path)
        }
        task_module._told_nobody_may_check.discard("proj-1")

        result = await report_task_progress(
            agent_id=AGENT_ID,
            task_id=TASK_ID,
            status="completed",
            progress=100,
            message="AnimatedClock implemented",
            state=state,
        )
        task_module._told_nobody_may_check.discard("proj-1")

        told = [call.args[0] for call in state.log_event.call_args_list if call.args]
        assert ("stub_warnings" in result, told.count("operator_needed")) == (True, 1)

    def test_nothing_in_the_kernel_imports_the_reviewer(self) -> None:
        """Its own folder, which step 44 deletes, is the only place left."""
        importers = [
            str(module.relative_to(SRC))
            for module in sorted(SRC.rglob("*.py"))
            if SRC / "ai" / "validation" not in module.parents
            and any(name.startswith(REVIEWER) for name in _imported_by(module))
        ]

        assert importers == []
