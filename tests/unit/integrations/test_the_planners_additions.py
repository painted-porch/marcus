"""Unit tests for what the planner adds to the cards it has planned."""

from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.integrations import documentation_tasks, integration_verification, nlp_tools
from src.integrations.seeded_tasks import build_seeded_tasks


@pytest.mark.unit
@pytest.mark.asyncio
async def test_order_then_the_integration_card_then_the_readme() -> None:
    """The README card waits for the integration card, so it comes after it."""
    with (
        patch.object(nlp_tools, "AdvancedPRDParser"),
        patch.object(nlp_tools, "BoardAnalyzer"),
        patch.object(nlp_tools, "ContextDetector"),
    ):
        planner = nlp_tools.NaturalLanguageProjectCreator(MagicMock())
    cards = build_seeded_tasks([{"name": "Build it"}], "demo")
    in_order = AsyncMock(return_value=list(cards))

    def add(card: str) -> Any:
        def added(tasks: List[Any], *_: Any, **__: Any) -> List[Any]:
            return [*tasks, card]

        return added

    with (
        patch.object(planner, "apply_safety_checks", in_order),
        patch.object(
            integration_verification,
            "enhance_project_with_integration",
            add("integration"),
        ),
        patch.object(
            documentation_tasks, "enhance_project_with_documentation", add("readme")
        ),
    ):
        out = await planner._augment_tasks(cards, "desc", "demo")

    in_order.assert_awaited_once_with(cards)
    assert out == [*cards, "integration", "readme"]
