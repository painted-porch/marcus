"""
Unit tests for skipping git on cards that need no source tree (issue #1084).

Every pull and every close started two ``git`` programs, about 42 ms each,
even for a card whose declared type says it has no source code. A project
declares its card types when it is created, and a type may say
``requires_source_tree: false`` (ADR-0013 K3). The pull and the close now ask
that declaration before they touch a source tree.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, Mock, patch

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


class TestCloseOfACardWithNoSourceTree:
    """Closing a card whose type declares no source tree starts no git.

    Every test also checks the close succeeded: a close refused before it
    reaches the git steps would start no git either, and prove nothing.
    """

    @pytest.mark.asyncio
    async def test_commit_check_is_not_run(self) -> None:
        """There is no branch to look for commits on."""
        card = _card("load")
        state = _state(card, await _registry(NO_TREE))
        with (
            patch("src.marcus_mcp.tools.task._verify_agent_has_commits") as check,
            patch(
                "src.marcus_mcp.tools.task._merge_agent_branch_to_main",
                new=AsyncMock(return_value=None),
            ),
        ):
            check.return_value = False
            result = await _close(card, state)

        assert (result.get("success"), check.call_count) == (True, 0)

    @pytest.mark.asyncio
    async def test_merge_is_not_run(self) -> None:
        """There is no branch to merge."""
        card = _card("load")
        state = _state(card, await _registry(NO_TREE))
        merge = AsyncMock(return_value=None)
        with (
            patch(
                "src.marcus_mcp.tools.task._verify_agent_has_commits", return_value=True
            ),
            patch("src.marcus_mcp.tools.task._merge_agent_branch_to_main", new=merge),
        ):
            result = await _close(card, state)

        assert (result.get("success"), merge.await_count) == (True, 0)

    @pytest.mark.asyncio
    async def test_card_that_needs_a_source_tree_still_gets_both(self) -> None:
        """A card whose project declares nothing about its type keeps the gate."""
        card = _card(None)
        state = _state(card, await _registry({}))
        merge = AsyncMock(return_value=None)
        with (
            patch("src.marcus_mcp.tools.task._verify_agent_has_commits") as check,
            patch("src.marcus_mcp.tools.task._merge_agent_branch_to_main", new=merge),
        ):
            check.return_value = True
            result = await _close(card, state)

        assert (result.get("success"), check.call_count, merge.await_count) == (
            True,
            1,
            1,
        )
