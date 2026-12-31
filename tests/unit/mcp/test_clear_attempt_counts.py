"""
Unit tests for what a card's next agent starts afresh with.
"""

import pytest

pytestmark = pytest.mark.unit


class TestClearAttemptCounts:
    """A recovered card's new agent does not inherit the last one's refusals."""

    def test_the_counts_of_one_card_start_again(self) -> None:
        """Both the refusals for missing evidence and the requests for help."""
        from src.marcus_mcp.tools import task as task_module

        task_module._count_evidence_refusal("task-1")
        task_module._count_evidence_refusal("task-2")
        task_module._record_blocker_attempt("task-1")

        task_module.clear_attempt_counts("task-1")

        assert (
            task_module._count_evidence_refusal("task-1"),
            task_module._record_blocker_attempt("task-1"),
            task_module._count_evidence_refusal("task-2"),
        ) == (1, 1, 2)
        for card in ("task-1", "task-2"):
            task_module.clear_attempt_counts(card)
