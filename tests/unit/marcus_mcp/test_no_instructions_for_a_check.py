"""
Unit tests: no model writes instructions for software's own check cards (#1198).

The verifier that takes them is a program (painted-porch/marcus-software). It
reads the card's inputs, so the instructions were paid for and thrown away:
8 of the 16 calls in the real run of 2026-12-27.
"""

from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from src.integrations.verification_cards import CONTRACT_KEY
from src.marcus_mcp.tools.task import _write_base_instructions

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("ours", "is_check", "written"),
    [(True, True, 0), (True, False, 1), (False, True, 1)],
    ids=["software's check", "a builder's card", "another extension's check"],
)
@pytest.mark.asyncio
async def test_only_a_program_is_spared_the_instructions(
    ours: bool, is_check: bool, written: int
) -> None:
    """Builders are told how to work, and so are other extensions' checkers."""
    card: Any = Mock(description="Run the commands.")
    card.source_context = {CONTRACT_KEY: True} if ours else {}
    state = Mock(agent_status={}, cost_store=None)
    state.ai_engine.generate_task_instructions = AsyncMock(return_value="Do it well.")

    text = await _write_base_instructions(state, card, "a", is_check)

    assert (state.ai_engine.generate_task_instructions.await_count, text) == (
        written,
        "Do it well." if written else "Run the commands.",
    )
