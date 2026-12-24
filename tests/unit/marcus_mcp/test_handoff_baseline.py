"""
Unit tests: no agent can hand on where a card's work starts (issues #962, #971).

From kernel contract 2.8.0 to 2.14.0 the kernel recorded the commit a claim
started from and handed it on as ``baseline_commit.<closing card id>``. It no
longer looks at git, so it writes no such key; the verifier finds the start
itself. A verifier may still read the key, for a kernel that sent it, so the
rule that an agent's evidence may not write it stays.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools import task as task_module

pytestmark = pytest.mark.unit

SHA_DOCS = "2222222222222222222222222222222222222222"


def _card(
    card_id: str,
    dependencies: Optional[List[str]] = None,
    inputs: Optional[Dict[str, Any]] = None,
) -> Task:
    """One card."""
    now = datetime.now(timezone.utc)
    return Task(
        id=card_id,
        name=f"Card {card_id}",
        description="",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        dependencies=dependencies or [],
        task_type="build",
        inputs=inputs or {},
    )


def _state(cards: List[Task]) -> Mock:
    """A board holding these cards."""
    state = Mock()
    state.project_tasks = cards
    state.kanban_client = Mock()
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.get_task_by_id = AsyncMock(
        side_effect=lambda card_id: next((c for c in cards if c.id == card_id), None)
    )
    state.assignment_persistence = None
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("named", ["build-1", "docs-1"])
async def test_evidence_may_not_name_a_cards_start(named: str) -> None:
    """Neither the closing card's own nor another's; the rest is handed on."""
    build, check = _card("build-1"), _card("check-1", ["build-1"])
    state = _state([build, check])

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True, f"baseline_commit.{named}": "f" * 40}, state
    )

    assert check.inputs == {"done": True}


@pytest.mark.asyncio
async def test_a_start_an_earlier_kernel_handed_on_still_travels() -> None:
    """A board from before 2.16.0 keeps what its cards already hold."""
    build = _card("build-1", inputs={"baseline_commit.design-1": SHA_DOCS})
    check = _card("check-1", ["build-1"])
    state = _state([build, check])

    await task_module._handoff_evidence_to_dependents(build, {"done": True}, state)

    assert check.inputs["baseline_commit.design-1"] == SHA_DOCS
