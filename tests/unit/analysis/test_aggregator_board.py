"""
Unit tests for history queries that answer from the board (issue #1024).

``query_project_history`` built a project's tasks and agents only from
conversation logs and the memory store. On a seeded project, the way every
extension creates one, those hold almost nothing, so ``summary`` counted one
task, ``tasks`` with ``status: "done"`` found none of the done cards, and
``agent_history`` refused an agent registered to the project.

The aggregator now takes a board reader and a roster reader. With a board,
the board is the truth for which tasks exist and what state each is in, and
the roster says which agents belong to the project; every other source
(decisions, artifacts, outcomes, messages) is attached to those. Without a
board it works as before, from its own sources.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Sequence

import pytest

from src.analysis.aggregator import ProjectHistoryAggregator
from src.analysis.query_api import ProjectHistoryQuery
from src.core.models import Priority, Task, TaskStatus
from src.core.project_history import Decision

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
PROJECT = "proj-1"


def _card(task_id: str, status: TaskStatus, assigned_to: Optional[str] = None) -> Task:
    return Task(
        id=task_id,
        name=f"Card {task_id}",
        description=f"Do {task_id}.",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=assigned_to,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        estimated_hours=1.0,
        actual_hours=0.5,
        project_id=PROJECT,
    )


BOARD = [
    _card("about", TaskStatus.DONE),
    _card("find", TaskStatus.DONE, "finder"),
    _card("verify", TaskStatus.DONE, "checker"),
    _card("followup", TaskStatus.DONE, "finder"),
    _card("stuck", TaskStatus.BLOCKED, "checker"),
    _card("later", TaskStatus.TODO),
]


def _aggregator(
    tmp_path: Path,
    board: Optional[List[Task]] = BOARD,
    roster: Sequence[str] = ("finder", "checker", "idle"),
) -> ProjectHistoryAggregator:
    async def read_board(project_id: str) -> Optional[List[Task]]:
        return list(board) if board is not None and project_id == PROJECT else None

    def read_roster(project_id: str) -> List[str]:
        return list(roster) if project_id == PROJECT else []

    return ProjectHistoryAggregator(
        marcus_root=tmp_path, board=read_board, roster=read_roster
    )


class TestTasksComeFromTheBoard:
    """With a board, its cards are the project's tasks."""

    @pytest.mark.asyncio
    async def test_every_card_is_a_task_with_its_board_status(
        self, tmp_path: Path
    ) -> None:
        """No outcome or message is needed for a card to count."""
        history = await _aggregator(tmp_path).aggregate_project(PROJECT)

        assert {(t.task_id, t.status) for t in history.tasks} == {
            ("about", "done"),
            ("find", "done"),
            ("verify", "done"),
            ("followup", "done"),
            ("stuck", "blocked"),
            ("later", "todo"),
        }

    @pytest.mark.asyncio
    async def test_a_card_keeps_its_assignee(self, tmp_path: Path) -> None:
        """Who worked a done card is read from the card."""
        history = await _aggregator(tmp_path).aggregate_project(PROJECT)

        assert history.task_by_id["followup"].assigned_to == "finder"

    def test_a_decision_on_a_card_not_on_the_board_adds_no_task(
        self, tmp_path: Path
    ) -> None:
        """The board decides which tasks exist; a stray decision does not."""
        stray = Decision(
            decision_id="d1",
            task_id="not-on-the-board",
            agent_id="finder",
            timestamp=NOW,
            what="w",
            why="y",
            impact="i",
        )

        histories = _aggregator(tmp_path)._build_task_histories(
            [], [stray], [], [], [], {}, board_tasks=BOARD
        )

        assert "not-on-the-board" not in {h.task_id for h in histories}

    @pytest.mark.asyncio
    async def test_no_board_falls_back_to_the_other_sources(
        self, tmp_path: Path
    ) -> None:
        """A project the reader cannot open is built as before: here, empty."""
        history = await _aggregator(tmp_path, board=None).aggregate_project(PROJECT)

        assert history.tasks == []


class TestAgentsComeFromTheRosterAndTheBoard:
    """An agent registered to the project, or assigned a card, has a history."""

    @pytest.mark.asyncio
    async def test_a_registered_agent_with_no_work_has_a_history(
        self, tmp_path: Path
    ) -> None:
        """Registration alone makes an agent part of the project."""
        history = await _aggregator(tmp_path).aggregate_project(PROJECT)

        assert "idle" in {a.agent_id for a in history.agents}

    @pytest.mark.asyncio
    async def test_completed_cards_are_counted_from_the_board(
        self, tmp_path: Path
    ) -> None:
        """finder's two done cards, checker's one done and one blocked."""
        history = await _aggregator(tmp_path).aggregate_project(PROJECT)

        counts = {
            a.agent_id: (a.tasks_completed, a.tasks_blocked) for a in history.agents
        }
        assert (counts["finder"], counts["checker"]) == ((2, 0), (1, 1))

    @pytest.mark.asyncio
    async def test_an_assignee_who_left_the_roster_keeps_a_history(
        self, tmp_path: Path
    ) -> None:
        """An evicted agent still worked its cards."""
        history = await _aggregator(tmp_path, roster=()).aggregate_project(PROJECT)

        assert {"finder", "checker"} <= {a.agent_id for a in history.agents}


class TestQueriesAgreeWithTheBoard:
    """The three queries the contract suite found wrong."""

    @pytest.mark.asyncio
    async def test_summary_counts_every_card_and_the_done_ones(
        self, tmp_path: Path
    ) -> None:
        """Six cards, four done, one blocked."""
        summary = await ProjectHistoryQuery(_aggregator(tmp_path)).get_project_summary(
            PROJECT
        )

        assert (
            summary["total_tasks"],
            summary["completed_tasks"],
            summary["blocked_tasks"],
        ) == (6, 4, 1)

    @pytest.mark.asyncio
    async def test_tasks_by_status_done_lists_the_done_cards(
        self, tmp_path: Path
    ) -> None:
        """The board's own status word finds the board's done cards."""
        tasks = await ProjectHistoryQuery(_aggregator(tmp_path)).find_tasks_by_status(
            PROJECT, "done"
        )

        assert {t.task_id for t in tasks} == {"about", "find", "verify", "followup"}

    @pytest.mark.asyncio
    async def test_blocked_tasks_include_a_blocked_card(self, tmp_path: Path) -> None:
        """A card the board holds as blocked is a blocked task."""
        tasks = await ProjectHistoryQuery(_aggregator(tmp_path)).find_blocked_tasks(
            PROJECT
        )

        assert [t.task_id for t in tasks] == ["stuck"]

    @pytest.mark.asyncio
    async def test_agent_metrics_count_done_cards(self, tmp_path: Path) -> None:
        """agent_metrics counts the board's done cards, not the old word."""
        metrics = await ProjectHistoryQuery(
            _aggregator(tmp_path)
        ).get_agent_performance_metrics(PROJECT, "finder")

        assert (metrics["tasks_assigned"], metrics["tasks_completed"]) == (2, 2)
