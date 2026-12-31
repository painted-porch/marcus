"""
Unit test: a description becomes a list of cards, through all of the planner.

Every other test of the planner stops at one of its stages, or starts from a
plan that is there. So nothing noticed that the cards could not be sent once
the model named what a user can do with the product: each carried the whole
analysis, with objects in it that are no plain data (issue #991's change of
2026-12-30).
"""

import json
from pathlib import Path
from typing import Any, Dict, Optional
from unittest.mock import PropertyMock, patch

import pytest

from src.ai.providers.llm_abstraction import LLMAbstraction
from src.integrations.ai_analysis_engine import AIAnalysisEngine
from src.integrations.nlp_tools import NaturalLanguageProjectCreator

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

OUTCOME = {
    "id": "outcome_find",
    "action": "user can find a card by a word in it",
    "success_signal": "the card is listed",
    "scope": "in_scope",
}
#: One answer for each question the planner asks, by what it asks it for.
ANSWERS: Dict[Optional[str], Any] = {
    "synthesize_foundation_tasks": {"foundation_tasks": []},
    "decompose_prd": {
        "functionalRequirements": [
            {
                "id": name,
                "name": name.title(),
                "description": f"A user can {name} a card",
                "affected_components": ["api"],
                "complexity": "coordinated",
            }
            for name in ("search", "write", "print")
        ],
        "confidence": 0.9,
    },
    "extract_outcomes": {"outcomes": [OUTCOME]},
    "filter_outcomes": {"verdicts": {"outcome_find": {"verifiable": True}}},
    "core_feature_mapping": {"core_feature_ids": ["search", "write", "print"]},
    "discover_domains": {
        "domains": [{"name": "Cards", "feature_ids": ["search", "write", "print"]}]
    },
    "generate_task_detail": "What the card asks for, in one sentence.",
    "outcome_coverage_check": {"coverage": {"outcome_find": []}},
    "outcome_gap_fill": {"tasks": []},
    "gotcha_enumeration": {"gotchas": {}},
    "extract_spec_features": [],
    "generate_design_artifact": "# A design\n\nWhat each part offers the others.",
    "generate_design_decisions": [{"what": "one table", "why": "less", "impact": "x"}],
    "generate_project_scaffold": "",
    "generate_contracts": {
        "tasks": [
            {
                "name": "Implement Cards",
                "description": "Build the interface",
                "responsibility": "implements the interface",
                "contract_file": "docs/specifications/cards-interface-contracts.md",
                "acceptance_criteria": ["it answers"],
                "estimated_minutes": 9,
            }
        ]
    },
}


@pytest.mark.parametrize("strategy", ["feature_based", "contract_first"])
async def test_the_cards_of_a_plan_can_be_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strategy: str
) -> None:
    """As ``options.tasks`` goes over the wire: plain data, and not much of it."""
    # On for every user, and off in the other tests (tests/conftest.py).
    monkeypatch.setenv("MARCUS_OUTCOME_COVERAGE", "true")

    async def analyze(
        _: Any, prompt: str, context: Any, *, operation: Optional[str] = None
    ) -> str:
        answer = ANSWERS[operation]
        return answer if isinstance(answer, str) else json.dumps(answer)

    with (
        patch.object(LLMAbstraction, "analyze", analyze),
        patch.object(
            AIAnalysisEngine,
            "ai_enabled",
            PropertyMock(return_value=True),
            create=True,
        ),
    ):
        plan = await NaturalLanguageProjectCreator(None).plan(
            "Plan with cards",
            "Cards",
            {"project_root": str(tmp_path), "decomposer": strategy},
        )

    assert plan.made_by == strategy
    assert any(card["name"].startswith("Implement") for card in plan.specs)
    assert (
        max(len(json.dumps(card.get("source_context"))) for card in plan.specs) < 1000
    )
