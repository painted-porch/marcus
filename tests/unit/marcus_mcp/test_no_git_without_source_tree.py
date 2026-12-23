"""
Unit tests for skipping git on cards that need no source tree (issue #1084).

Every pull and every close started two ``git`` programs, about 42 ms each,
even for a card whose declared type says it has no source code. A project
declares its card types when it is created, and a type may say
``requires_source_tree: false`` (ADR-0013 K3). The pull asks that declaration
before it touches a source tree; the close touches none at all (issue #970).
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskAssignment, TaskStatus
from src.core.persistence import MemoryPersistence, Persistence
from src.core.project_registry import ProjectConfig, ProjectRegistry
from src.marcus_mcp.tools.task import _task_needs_source_tree, report_task_progress
from tests.utils.board_mocks import cards_by_id

pytestmark = pytest.mark.unit

PROJECT = "proj-1"


def _card(task_type: Optional[str], task_id: str = "card-1") -> Task:
    """Build a card of one declared type in the project."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name="Load 1",
        description="",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.MEDIUM,
        assigned_to="agent-1",
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        labels=[],
        dependencies=[],
        task_type=task_type,
        project_id=PROJECT,
    )


async def _registry(registrations: Dict[str, Dict[str, Any]]) -> ProjectRegistry:
    """Build a real registry holding one project with these card types."""
    registry = ProjectRegistry(Persistence(MemoryPersistence()))
    now = datetime.now(timezone.utc)
    await registry.add_project(
        ProjectConfig(
            id=PROJECT,
            name="an extension",
            provider="sqlite",
            provider_config={},
            created_at=now,
            last_used=now,
            task_type_registrations=registrations,
        )
    )
    return registry


class TestTaskNeedsSourceTree:
    """Asking a card's declared type whether it has source code."""

    @pytest.mark.asyncio
    async def test_type_declared_without_a_source_tree_does_not_need_one(self) -> None:
        """``requires_source_tree: false`` is the one way to say so."""
        state = Mock()
        state.project_registry = await _registry(
            {"load": {"requires_source_tree": False}}
        )

        assert _task_needs_source_tree(_card("load"), state) is False

    @pytest.mark.asyncio
    async def test_type_declared_with_a_source_tree_needs_one(self) -> None:
        """An explicit true is honoured."""
        state = Mock()
        state.project_registry = await _registry(
            {"build": {"requires_source_tree": True}}
        )

        assert _task_needs_source_tree(_card("build"), state) is True

    @pytest.mark.asyncio
    async def test_type_that_does_not_say_needs_one(self) -> None:
        """Silence keeps today's behaviour: the git plumbing runs."""
        state = Mock()
        state.project_registry = await _registry({"find": {"evidence_schema": {}}})

        assert _task_needs_source_tree(_card("find"), state) is True

    @pytest.mark.asyncio
    async def test_card_of_an_undeclared_type_needs_one(self) -> None:
        """A type the project never declared is not assumed to be code-free."""
        state = Mock()
        state.project_registry = await _registry({})

        assert _task_needs_source_tree(_card("mystery"), state) is True

    def test_card_on_a_server_with_no_registry_needs_one(self) -> None:
        """No declaration to ask means no exemption."""
        assert _task_needs_source_tree(_card("load"), Mock()) is True


NO_TREE = {
    "load": {"evidence_schema": {"type": "object"}, "requires_source_tree": False}
}


def _state(card: Task, registry: ProjectRegistry) -> Mock:
    """Build a server state in which ``agent-1`` holds ``card``."""
    state = Mock()
    state.initialize_kanban = AsyncMock()
    state.kanban_client = Mock()
    state.kanban_client.get_all_tasks = AsyncMock(return_value=[card])
    cards_by_id(state.kanban_client)
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.update_task_progress = AsyncMock()
    state.kanban_client._load_workspace_state = Mock(
        return_value={"project_root": "/project/root"}
    )
    state.agent_tasks = {
        "agent-1": TaskAssignment(
            task_id=card.id,
            task_name=card.name,
            description="",
            instructions="",
            estimated_hours=1.0,
            priority=Priority.MEDIUM,
            dependencies=[],
            assigned_to="agent-1",
            assigned_at=datetime.now(timezone.utc),
            due_date=None,
        )
    }
    state.agent_project_map = {"agent-1": PROJECT}
    state.project_tasks = [card]
    state.lease_manager = None
    state.agent_status = {
        "agent-1": Mock(skills=[], current_tasks=[], completed_tasks_count=0)
    }
    state.assignment_persistence = Mock()
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.memory = None
    state.provider = "sqlite"
    state.code_analyzer = None
    state.subtask_manager = None
    state.project_registry = registry
    return state


async def _close(card: Task, state: Mock) -> Dict[str, Any]:
    """Report the card complete as its agent, with evidence."""
    result: Dict[str, Any] = await report_task_progress(
        agent_id="agent-1",
        task_id=card.id,
        status="completed",
        progress=100,
        message="done",
        state=state,
        evidence={"columns": [1]},
    )
    return result


class TestCloseStartsNoGit:
    """A close starts no git, whatever the card's type says (#970).

    The suite's guard fails any unit test that starts a process, so a close
    that reached for git would fail here.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize("task_type", ["load", None])
    async def test_a_close_goes_through_without_git(
        self, task_type: Optional[str]
    ) -> None:
        """Declared without a source tree, or not declared at all."""
        card = _card(task_type)
        state = _state(card, await _registry(NO_TREE))

        assert (await _close(card, state)).get("success") is True
