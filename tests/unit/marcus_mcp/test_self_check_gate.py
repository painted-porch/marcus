"""
Unit tests for refusing a self-check at completion (#1156).

ADR-0013 K12: a card that checks another card is never offered to the
agent that did the work, nor to an agent of the same vendor. The offer
applied that rule and the completion did not, so an author could close
the check of its own work by naming the card's id. The same test now
runs at both ends.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus, WorkerStatus
from src.marcus_mcp.tools import task as task_module
from src.marcus_mcp.tools.task import report_task_progress
from tests.utils.board_mocks import cards_by_id
from tests.utils.task_types import FIND_VERIFY_SYNTHESIZE, declaring_registry

pytestmark = pytest.mark.unit

PROJECT_ID = "tow-pilot"


def _card(
    card_id: str,
    task_type: str,
    status: TaskStatus = TaskStatus.TODO,
    assigned_to: Optional[str] = None,
    dependencies: Optional[List[str]] = None,
) -> Task:
    """Build a minimal card."""
    now = datetime.now(timezone.utc)
    return Task(
        id=card_id,
        name=card_id,
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=assigned_to,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        dependencies=dependencies or [],
        labels=[],
        project_id=PROJECT_ID,
        task_type=task_type,
    )


def _worker(worker_id: str, vendor: str = "") -> WorkerStatus:
    """Build a registered worker."""
    return WorkerStatus(
        worker_id=worker_id,
        name=worker_id,
        role="worker",
        email=None,
        current_tasks=[],
        completed_tasks_count=0,
        capacity=40,
        skills=[],
        availability={},
        principal="agent",
        vendor=vendor,
    )


def _state(cards: List[Task], vendors: Dict[str, str], cached: List[Task]) -> Mock:
    """Build a server state whose board holds ``cards``.

    Parameters
    ----------
    cards : List[Task]
        What the board answers.
    vendors : Dict[str, str]
        Registered agents and their vendors.
    cached : List[Task]
        The server's own copy of the board, which may be out of date.
    """
    state = Mock()
    state.initialize_kanban = AsyncMock()
    state.kanban_client = Mock(project_id=PROJECT_ID, registry_project_id=None)
    state.kanban_client.get_all_tasks = AsyncMock(return_value=cards)
    cards_by_id(state.kanban_client)
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.update_task_progress = AsyncMock()
    state.kanban_client._load_workspace_state = Mock(return_value=None)
    state.project_registry = declaring_registry(FIND_VERIFY_SYNTHESIZE, PROJECT_ID)
    state.project_tasks = cached
    state.agent_status = {n: _worker(n, v) for n, v in vendors.items()}
    state.agent_tasks = {}
    state.tasks_being_assigned = set()
    state.lease_manager = Mock(active_leases={})
    state.lease_manager.extend_for_validation = AsyncMock(return_value=None)
    state.assignment_persistence = Mock()
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.assignment_persistence.completion_refused_after_void = AsyncMock(
        return_value=False
    )
    state.assignment_persistence.has_claimed = AsyncMock(return_value=True)
    state.memory = None
    state.provider = "sqlite"
    state.subtask_manager = None
    return state


@pytest.fixture
def cards() -> List[Task]:
    """Finished work by ``author``, and the card that checks it."""
    return [
        _card("find-1", "find", TaskStatus.DONE, "author"),
        _card("verify-1", "verify", dependencies=["find-1"]),
    ]


class TestSelfCheckGate:
    """Test suite for _apply_self_check_gate."""

    @pytest.mark.asyncio
    async def test_the_author_is_refused(self, cards: List[Task]) -> None:
        """The agent that did the work may not close its check."""
        state = _state(cards, {"author": "", "other": ""}, cards)

        reply = await task_module._apply_self_check_gate(cards[1], "author", state)

        assert reply is not None and reply["status"] == "self_check_refused"

    @pytest.mark.asyncio
    async def test_an_unregistered_author_is_refused(self, cards: List[Task]) -> None:
        """Losing the registration does not lose the authorship."""
        state = _state(cards, {}, cards)

        reply = await task_module._apply_self_check_gate(cards[1], "author", state)

        assert reply is not None

    @pytest.mark.asyncio
    async def test_another_agent_may_close_it(self, cards: List[Task]) -> None:
        """A checker that did not do the work passes."""
        state = _state(cards, {"author": "", "other": ""}, cards)

        reply = await task_module._apply_self_check_gate(cards[1], "other", state)

        assert reply is None

    @pytest.mark.asyncio
    async def test_the_authors_vendor_is_refused(self, cards: List[Task]) -> None:
        """The rule at the close is the rule at the offer, vendor included."""
        state = _state(cards, {"author": "v1", "other": "v1"}, cards)

        reply = await task_module._apply_self_check_gate(cards[1], "other", state)

        assert reply is not None

    @pytest.mark.asyncio
    async def test_the_board_is_believed_over_a_stale_copy(
        self, cards: List[Task]
    ) -> None:
        """The author comes from the board, not the server's older copy."""
        stale = [_card("find-1", "find"), cards[1]]
        state = _state(cards, {"author": "", "other": ""}, stale)

        reply = await task_module._apply_self_check_gate(cards[1], "author", state)

        assert reply is not None

    @pytest.mark.asyncio
    async def test_the_author_is_found_while_another_project_is_bound(
        self, cards: List[Task]
    ) -> None:
        """Codex P2 on #1157: the check's own project decides, not the bound one."""
        state = _state(cards, {"author": ""}, cached=[])
        state.kanban_client.project_id = "another-project"

        reply = await task_module._apply_self_check_gate(cards[1], "author", state)

        assert reply is not None

    @pytest.mark.asyncio
    async def test_a_board_that_cannot_be_read_is_not_taken_as_permission(
        self, cards: List[Task]
    ) -> None:
        """Not knowing who did the work is no reason to accept the check."""
        state = _state(cards, {"author": ""}, cached=[])
        state.kanban_client.get_task_by_id = AsyncMock(side_effect=OSError("down"))

        with pytest.raises(OSError):
            await task_module._apply_self_check_gate(cards[1], "author", state)

    @pytest.mark.asyncio
    async def test_a_card_that_checks_nothing_is_not_gated(
        self, cards: List[Task]
    ) -> None:
        """An agent may go on to the next card after its own."""
        after = _card("synth-1", "synthesize", dependencies=["find-1"])
        state = _state([*cards, after], {"author": ""}, [*cards, after])

        reply = await task_module._apply_self_check_gate(after, "author", state)

        assert reply is None

    @pytest.mark.asyncio
    async def test_a_report_from_the_author_leaves_the_check_open(
        self, cards: List[Task]
    ) -> None:
        """Through the tool itself: refused, and nothing is written.

        The claim record says the author was given the card, so this is the
        gate's own work and not the claim test's.
        """
        state = _state(cards, {"author": "", "other": ""}, cards)

        result = await report_task_progress(
            agent_id="author",
            task_id="verify-1",
            status="completed",
            progress=100,
            message="looks fine to me",
            state=state,
            evidence={"verdict": "supported", "checks": []},
        )

        assert (result["success"], result["status"]) == (False, "self_check_refused")
        state.kanban_client.update_task.assert_not_called()
