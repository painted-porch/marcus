"""
Unit tests: the handoff carries the closing card's baseline commit (issue #962).

A verifier checking a builder's work needs the commit that work started from.
The kernel records it when a card is claimed (``_capture_baseline_commit``)
and the handoff is how a closing card's facts reach the cards that depend on
it (contract section 6). From kernel contract 2.8.0 the handoff writes the
closing card's baseline into each dependent's ``inputs`` under the key
``baseline_commit.<closing card id>``.

The key names the card, so two upstream cards closing into one dependent
never collide, and the kernel writes it after the agent's evidence, so an
agent cannot hand a verifier a baseline of its own choosing.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools import task as task_module

pytestmark = pytest.mark.unit

SHA_BUILD = "1111111111111111111111111111111111111111"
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


def _state(cards: List[Task], baselines: Dict[str, str]) -> Mock:
    """A board whose agents' claims carry the given baselines, by card id."""
    state = Mock()
    state.project_tasks = cards
    state.kanban_client = Mock()
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.get_task_by_id = AsyncMock(
        side_effect=lambda card_id: next((c for c in cards if c.id == card_id), None)
    )
    state.agent_tasks = {
        f"agent-{card_id}": Mock(task_id=card_id, baseline_commit=sha)
        for card_id, sha in baselines.items()
    }
    state.assignment_persistence = None
    return state


@pytest.mark.asyncio
async def test_the_dependent_receives_the_closing_cards_baseline() -> None:
    """Card X closes with a recorded baseline; dependent Y finds it in its inputs."""
    build, check = _card("build-1"), _card("check-1", ["build-1"])
    state = _state([build, check], {"build-1": SHA_BUILD})

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True}, state, agent_id="agent-build-1"
    )

    assert check.inputs["baseline_commit.build-1"] == SHA_BUILD


@pytest.mark.asyncio
async def test_the_baseline_is_written_to_the_board() -> None:
    """Not only the in-memory copy."""
    build, check = _card("build-1"), _card("check-1", ["build-1"])
    state = _state([build, check], {"build-1": SHA_BUILD})

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True}, state, agent_id="agent-build-1"
    )

    written = state.kanban_client.update_task.await_args.args[1]["inputs"]
    assert written["baseline_commit.build-1"] == SHA_BUILD


@pytest.mark.asyncio
async def test_no_baseline_means_no_key() -> None:
    """A card claimed outside a git project has no baseline to hand on."""
    build, check = _card("build-1"), _card("check-1", ["build-1"])
    state = _state([build, check], {})

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True}, state, agent_id="agent-build-1"
    )

    assert [k for k in check.inputs if k.startswith("baseline_commit")] == []


@pytest.mark.asyncio
async def test_an_agent_cannot_hand_on_a_baseline_of_its_own() -> None:
    """Evidence naming the key loses to the baseline the kernel recorded."""
    build, check = _card("build-1"), _card("check-1", ["build-1"])
    state = _state([build, check], {"build-1": SHA_BUILD})

    await task_module._handoff_evidence_to_dependents(
        build,
        {"done": True, "baseline_commit.build-1": "f" * 40},
        state,
        agent_id="agent-build-1",
    )

    assert check.inputs["baseline_commit.build-1"] == SHA_BUILD


@pytest.mark.asyncio
async def test_two_upstream_cards_each_hand_on_their_own() -> None:
    """A dependent of two cards receives both baselines, by card."""
    build, docs = _card("build-1"), _card("docs-1")
    check = _card("check-1", ["build-1", "docs-1"])
    state = _state([build, docs, check], {"build-1": SHA_BUILD, "docs-1": SHA_DOCS})

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True}, state, agent_id="agent-build-1"
    )
    await task_module._handoff_evidence_to_dependents(
        docs, {"done": True}, state, agent_id="agent-docs-1"
    )

    assert (
        check.inputs["baseline_commit.build-1"],
        check.inputs["baseline_commit.docs-1"],
    ) == (SHA_BUILD, SHA_DOCS)


@pytest.mark.asyncio
async def test_another_cards_baseline_is_not_taken_for_this_one() -> None:
    """The closing agent's claim must be for this card, or no key is written."""
    build, check = _card("build-1"), _card("check-1", ["build-1"])
    state = _state([build, check], {"other-card": SHA_DOCS})
    state.agent_tasks["agent-build-1"] = state.agent_tasks.pop("agent-other-card")

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True}, state, agent_id="agent-build-1"
    )

    assert "baseline_commit.build-1" not in check.inputs


def test_the_key_is_named_by_the_closing_card() -> None:
    """The contract's name for the key."""
    assert task_module.baseline_input_key("build-1") == "baseline_commit.build-1"


@pytest.mark.asyncio
async def test_an_agent_cannot_preempt_another_cards_baseline() -> None:
    """Codex P2 on PR #1144: evidence may not write any baseline key.

    Card A closes first with evidence naming ``baseline_commit.docs-1``; if
    that reached the dependent, the handoff would keep it when docs-1
    closes and the verifier would read an agent-chosen commit.
    """
    build, docs = _card("build-1"), _card("docs-1")
    check = _card("check-1", ["build-1", "docs-1"])
    state = _state([build, docs, check], {"build-1": SHA_BUILD, "docs-1": SHA_DOCS})

    await task_module._handoff_evidence_to_dependents(
        build,
        {"done": True, "baseline_commit.docs-1": "f" * 40},
        state,
        agent_id="agent-build-1",
    )
    await task_module._handoff_evidence_to_dependents(
        docs, {"done": True}, state, agent_id="agent-docs-1"
    )

    assert check.inputs["baseline_commit.docs-1"] == SHA_DOCS


@pytest.mark.asyncio
async def test_a_baseline_the_kernel_handed_on_earlier_still_travels() -> None:
    """A key in the closing card's own inputs came from the kernel, and rides on."""
    build = _card("build-1", inputs={"baseline_commit.design-1": SHA_DOCS})
    check = _card("check-1", ["build-1"])
    state = _state([build, check], {"build-1": SHA_BUILD})

    await task_module._handoff_evidence_to_dependents(
        build, {"done": True}, state, agent_id="agent-build-1"
    )

    assert (
        check.inputs["baseline_commit.design-1"],
        check.inputs["baseline_commit.build-1"],
    ) == (SHA_DOCS, SHA_BUILD)
