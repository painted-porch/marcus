"""
Unit tests for what a card's next agent starts afresh with, and for wiring tasks.
"""

import pytest

pytestmark = pytest.mark.unit


class TestClearAttemptCounts:
    """A recovered card's new agent does not inherit the last one's refusals."""

    def test_the_counts_of_one_card_start_again(self) -> None:
        """Both the smoke gate's refusals and the requests for help."""
        from src.marcus_mcp.tools import task as task_module

        task_module._record_behavior_evidence_attempt("task-1")
        task_module._record_behavior_evidence_attempt("task-2")
        task_module._record_blocker_attempt("task-1")

        task_module.clear_attempt_counts("task-1")

        assert (
            task_module._record_behavior_evidence_attempt("task-1"),
            task_module._record_blocker_attempt("task-1"),
            task_module._record_behavior_evidence_attempt("task-2"),
        ) == (1, 1, 2)
        for card in ("task-1", "task-2"):
            task_module.clear_attempt_counts(card)


class TestNoneStringFiltering:
    """_generate_wiring_tasks must not treat literal string 'None' as a provider."""

    def _call(self, subtasks: list[dict], parent_task_id: str = "pt-1") -> list[dict]:
        from src.marcus_mcp.coordinator.decomposer import _generate_wiring_tasks

        return _generate_wiring_tasks(subtasks, parent_task_id)

    def test_string_none_provides_does_not_create_wiring_task(self) -> None:
        """LLMs sometimes emit 'None' (string) for optional fields — ignore it."""
        subtasks = [
            {
                "name": "Task A",
                "description": "desc",
                "estimated_hours": 1.0,
                "dependencies": [],
                "dependency_types": [],
                "file_artifacts": [],
                "output_paths": [],
                "provides": "None",  # LLM literal string
                "requires": None,
                "_idx": 0,
            },
            {
                "name": "Task B",
                "description": "desc",
                "estimated_hours": 1.0,
                "dependencies": [],
                "dependency_types": [],
                "file_artifacts": [],
                "output_paths": [],
                "provides": None,
                "requires": "None",  # LLM literal string
                "_idx": 1,
            },
        ]
        result = self._call(subtasks)
        assert result == [], "Should not generate wiring tasks for 'None' string values"

    def test_empty_string_provides_does_not_create_wiring_task(self) -> None:
        """Empty string provides/requires should also be ignored."""
        subtasks = [
            {
                "name": "Task A",
                "description": "desc",
                "estimated_hours": 1.0,
                "dependencies": [],
                "dependency_types": [],
                "file_artifacts": [],
                "output_paths": [],
                "provides": "",
                "requires": None,
                "_idx": 0,
            },
            {
                "name": "Task B",
                "description": "desc",
                "estimated_hours": 1.0,
                "dependencies": [],
                "dependency_types": [],
                "file_artifacts": [],
                "output_paths": [],
                "provides": None,
                "requires": "",
                "_idx": 1,
            },
        ]
        result = self._call(subtasks)
        assert result == []

    def test_real_provides_still_generates_wiring_task(self) -> None:
        """Non-None, non-empty provides/requires still produce wiring tasks."""
        subtasks = [
            {
                "name": "Build WeatherService",
                "description": "desc",
                "estimated_hours": 1.0,
                "dependencies": [],
                "dependency_types": [],
                "file_artifacts": [],
                "output_paths": [],
                "provides": "WeatherService API",
                "requires": None,
                "_idx": 0,
            },
            {
                "name": "Build Dashboard",
                "description": "desc",
                "estimated_hours": 1.0,
                "dependencies": [],
                "dependency_types": [],
                "file_artifacts": [],
                "output_paths": [],
                "provides": None,
                "requires": "WeatherService API",
                "_idx": 1,
            },
        ]
        result = self._call(subtasks)
        assert len(result) == 1
        assert "WeatherService" in result[0]["name"]
