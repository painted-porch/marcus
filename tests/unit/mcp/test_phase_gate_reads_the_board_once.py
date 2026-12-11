"""
Unit tests for the phase gate's one-pass record of the board (#1094).

On a project that declares phase order, the gate holds a card until the
earlier phases of its feature are finished, and while a card of an earlier
phase of the same feature is in progress. It used to answer both by scanning
the whole board for every card it judged. These tests cover the record that
replaces the scans, ``_FeaturePhases``, and the decisions the gate makes from
it: which cards it lets through and which in-progress card a hold names.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from src.core.models import Task, TaskStatus
from src.marcus_mcp.tools.task import _FeaturePhases, apply_board_wide_gates
from tests.utils.pull_boards import PROJECT, card, search_state

pytestmark = pytest.mark.unit

SYSTEM = frozenset({"pre-fork"})


def _phase_by_name(task: Task) -> str:
    """Read a card's phase from the first word of its name."""
    return task.name.split()[0].lower()


class TestFeaturePhases:
    """The record answers for a feature what a scan of the board answered."""

    def test_finished_names_the_phases_with_a_card_in_the_given_statuses(
        self,
    ) -> None:
        """Only cards sharing a label, in a counted status, contribute."""
        board = [
            card("a", TaskStatus.DONE, name="Design a", labels=["login"]),
            card("b", TaskStatus.BLOCKED, name="Build b", labels=["login"]),
            card("c", TaskStatus.TODO, name="Test c", labels=["login"]),
            card("d", TaskStatus.DONE, name="Deploy d", labels=["billing"]),
        ]
        record = _FeaturePhases(board, _phase_by_name, SYSTEM)

        assert record.finished({"login"}, {TaskStatus.DONE}) == {"design"}
        assert record.finished({"login"}, {TaskStatus.DONE, TaskStatus.BLOCKED}) == {
            "design",
            "build",
        }

    def test_finished_joins_every_label_the_card_carries(self) -> None:
        """A card in two features counts what either has finished."""
        board = [
            card("a", TaskStatus.DONE, name="Design a", labels=["login"]),
            card("d", TaskStatus.DONE, name="Deploy d", labels=["billing"]),
        ]
        record = _FeaturePhases(board, _phase_by_name, SYSTEM)

        assert record.finished({"login", "billing"}, {TaskStatus.DONE}) == {
            "design",
            "deploy",
        }

    def test_exists_is_true_for_a_phase_in_any_status(self) -> None:
        """A phase exists in a feature once any card of it does."""
        board = [card("c", TaskStatus.TODO, name="Test c", labels=["login"])]
        record = _FeaturePhases(board, _phase_by_name, SYSTEM)

        assert record.exists({"login"}, "test") is True
        assert record.exists({"login"}, "design") is False
        assert record.exists({"billing"}, "test") is False

    def test_a_system_label_groups_nothing(self) -> None:
        """Cards that share only a system label are not one feature."""
        board = [
            card("a", TaskStatus.DONE, name="Design a", labels=["pre-fork"]),
            card("b", TaskStatus.TODO, name="Build b", labels=["pre-fork", "x"]),
        ]
        record = _FeaturePhases(board, _phase_by_name, SYSTEM)

        assert record.finished({"x"}, {TaskStatus.DONE}) == set()
        assert record.exists({"pre-fork"}, "design") is False

    def test_a_card_without_labels_belongs_to_no_feature(self) -> None:
        """An unlabelled card is never counted for any label."""
        board = [card("a", TaskStatus.DONE, name="Design a", labels=[])]
        record = _FeaturePhases(board, _phase_by_name, SYSTEM)

        assert record.finished({"login"}, {TaskStatus.DONE}) == set()

    def test_a_cards_phase_is_worked_out_once_however_often_it_is_asked(
        self,
    ) -> None:
        """Asking about a label again does not read its cards again."""
        calls: List[str] = []

        def phase_of(task: Task) -> str:
            calls.append(task.id)
            return _phase_by_name(task)

        board = [
            card("a", TaskStatus.DONE, name="Design a", labels=["login"]),
            card("b", TaskStatus.TODO, name="Build b", labels=["login"]),
        ]
        record = _FeaturePhases(board, phase_of, SYSTEM)

        for _ in range(5):
            record.finished({"login"}, {TaskStatus.DONE})
            record.exists({"login"}, "build")

        assert sorted(calls) == ["a", "b"]

    def test_a_label_nobody_asks_about_is_never_worked_out(self) -> None:
        """Only the features of the cards being judged cost anything."""
        calls: List[str] = []

        def phase_of(task: Task) -> str:
            calls.append(task.id)
            return _phase_by_name(task)

        board = [
            card("a", TaskStatus.DONE, name="Design a", labels=["login"]),
            card("d", TaskStatus.DONE, name="Deploy d", labels=["billing"]),
        ]
        record = _FeaturePhases(board, phase_of, SYSTEM)

        record.finished({"login"}, {TaskStatus.DONE})

        assert calls == ["a"]


def _gate(
    board: List[Task], tmp_path: Path
) -> "tuple[List[str], Optional[Dict[str, Any]]]":
    """Run the gate over a board's TODO cards on a project with phase order."""
    state = search_state(board, tmp_path, phase_order=True)
    state._last_phase_hold_by_project = {}
    state._task_type_cache = {}
    available = [c for c in board if c.status == TaskStatus.TODO]
    let_through = apply_board_wide_gates(
        available, board, {c.id: c for c in board}, state, project_id=PROJECT
    )
    return [c.id for c in let_through], state._last_phase_hold_by_project.get(PROJECT)


class TestTheGateDecidesAsBefore:
    """The decisions the record feeds are the ones the scans gave."""

    def test_a_test_card_waits_for_its_features_implementation(
        self, tmp_path: Path
    ) -> None:
        """With implementation still to do, the feature's test card is held."""
        board = [
            card("d", TaskStatus.DONE, name="Design login", labels=["login"]),
            card("i", name="Implement login", labels=["login"]),
            card("t", name="Test login", labels=["login"]),
        ]

        let_through, hold = _gate(board, tmp_path)

        assert let_through == ["i"]
        assert hold is not None
        assert hold["task_name"] == "Test login"
        assert "waiting for IMPLEMENTATION phase" in hold["reason"]

    def test_another_features_unfinished_work_holds_nothing(
        self, tmp_path: Path
    ) -> None:
        """A card is judged against its own feature only."""
        board = [
            card("i", name="Implement billing", labels=["billing"]),
            card("t", name="Test login", labels=["login"]),
        ]

        let_through, hold = _gate(board, tmp_path)

        assert let_through == ["i", "t"]
        assert hold is None

    def test_a_hold_names_the_in_progress_card_of_the_earlier_phase(
        self, tmp_path: Path
    ) -> None:
        """The card named is one this card must wait for, not any in progress."""
        board = [
            card("d", TaskStatus.DONE, name="Design login", labels=["login"]),
            card(
                "doc",
                TaskStatus.IN_PROGRESS,
                name="Document login",
                labels=["login"],
            ),
            card(
                "i",
                TaskStatus.IN_PROGRESS,
                name="Implement login",
                labels=["login"],
            ),
            card("t", name="Test login", labels=["login"]),
        ]

        let_through, hold = _gate(board, tmp_path)

        assert let_through == []
        assert hold is not None
        assert "blocked by in-progress task 'Implement login'" in hold["reason"]

    def test_an_in_progress_card_of_another_feature_holds_nothing(
        self, tmp_path: Path
    ) -> None:
        """Work in progress elsewhere does not hold this feature's cards."""
        board = [
            card(
                "i",
                TaskStatus.IN_PROGRESS,
                name="Implement billing",
                labels=["billing"],
            ),
            card("t", name="Test login", labels=["login"]),
        ]

        let_through, hold = _gate(board, tmp_path)

        assert let_through == ["t"]
        assert hold is None

    def test_a_blocked_earlier_phase_settles_it_for_the_integration_card_only(
        self, tmp_path: Path
    ) -> None:
        """Issue #629: blocked counts as settled for integration, not for docs."""
        board = [
            card("d", TaskStatus.DONE, name="Design login", labels=["login"]),
            card("i", TaskStatus.BLOCKED, name="Implement login", labels=["login"]),
            card("t", TaskStatus.DONE, name="Test login", labels=["login"]),
            card("doc", name="Document login", labels=["login"]),
            card(
                "v",
                name="Integration verification of login",
                labels=["login", "type:integration"],
            ),
        ]

        let_through, hold = _gate(board, tmp_path)

        assert let_through == ["v"]
        assert hold is not None
        assert hold["task_name"] == "Document login"
        assert "waiting for IMPLEMENTATION phase" in hold["reason"]
