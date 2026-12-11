"""
Unit tests for how much a pull's card search writes to the log (#1093).

The search wrote one INFO line for every card that was waiting on another
card, on every pull: 1,001 lines on a 1,000-card board, repeated each time an
idle agent asked again. These tests hold the search to a number of INFO lines
that does not depend on the board, with the per-card detail still written at
DEBUG for whoever asks for it.
"""

import logging
from pathlib import Path
from typing import List
from unittest.mock import Mock, patch

import pytest

from src.config.settings import Settings
from src.core.models import Task, TaskStatus
from src.core.task_claimability import COORDINATOR_ASSIGNEE
from src.marcus_mcp.tools.task import _SearchTally, find_optimal_task_for_agent
from tests.utils.pull_boards import (
    AGENT,
    card,
    chain_board,
    flat_board,
    hand_out,
    search_state,
    waiting_board,
)

pytestmark = pytest.mark.unit

#: The logger of the module that holds the card search.
SEARCH = "src.marcus_mcp.tools.task"


def _lines(caplog: pytest.LogCaptureFixture, level: int) -> List[str]:
    """Return the search's own log messages at exactly ``level``."""
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == SEARCH and r.levelno == level
    ]


async def _info_lines(
    tasks: List[Task], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> List[str]:
    """Run one search with the log at INFO and return what it wrote there."""
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=SEARCH):
        await hand_out(tasks, tmp_path, subtasks_enabled=False)
    return _lines(caplog, logging.INFO)


class TestInfoLinesDoNotGrowWithTheBoard:
    """A pull writes the same few INFO lines whatever the board holds."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("board", [waiting_board, chain_board, flat_board])
    async def test_a_board_eight_times_larger_writes_no_more_lines(
        self, board, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """50 cards and 400 cards write the same number of INFO lines."""
        small = await _info_lines(board(50), tmp_path, caplog)
        large = await _info_lines(board(400), tmp_path, caplog)

        assert len(large) == len(small)

    @pytest.mark.asyncio
    async def test_no_info_line_is_about_one_waiting_card(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The per-card sentence is not written at INFO."""
        lines = await _info_lines(waiting_board(50), tmp_path, caplog)

        assert not [line for line in lines if "has incomplete dependencies" in line]


class TestTheSummaryLine:
    """One INFO line says how the search sorted the board."""

    @staticmethod
    def _summary(lines: List[str]) -> str:
        found = [line for line in lines if line.startswith("Card search for ")]
        assert len(found) == 1, lines
        return found[0]

    @pytest.mark.asyncio
    async def test_it_counts_the_waiting_cards(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """49 cards wait on the one card in progress, and the line says so."""
        lines = await _info_lines(waiting_board(50), tmp_path, caplog)

        summary = self._summary(lines)
        assert "50 cards" in summary
        assert "0 can be offered" in summary
        assert "49 waiting on unfinished dependencies" in summary
        assert "1 not TODO" in summary

    @pytest.mark.asyncio
    async def test_it_names_the_first_waiting_cards_only(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The first three waiting cards are named, and no more."""
        lines = await _info_lines(waiting_board(50), tmp_path, caplog)

        summary = self._summary(lines)
        assert "'Card c1', 'Card c2', 'Card c3'" in summary
        assert "'Card c4'" not in summary

    @pytest.mark.asyncio
    async def test_it_says_how_many_cards_can_be_offered(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A board of free cards reports all of them offerable, none held back."""
        lines = await _info_lines(flat_board(12), tmp_path, caplog)

        summary = self._summary(lines)
        assert "12 cards" in summary
        assert "12 can be offered" in summary
        assert "waiting" not in summary

    @pytest.mark.asyncio
    async def test_it_counts_a_card_with_subtasks(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A parent is not offered, and the line counts it as a parent."""
        tasks = [
            card("p"),
            card("p-s0", TaskStatus.DONE, is_subtask=True, parent_task_id="p"),
        ]

        summary = self._summary(await _info_lines(tasks, tmp_path, caplog))

        assert "1 with subtasks" in summary

    @pytest.mark.asyncio
    async def test_it_counts_a_subtask_whose_parent_is_waiting(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A subtask held by its parent's dependencies counts as waiting."""
        tasks = [
            card("up", TaskStatus.IN_PROGRESS),
            card("p", deps=["up"]),
            card("p-s0", is_subtask=True, parent_task_id="p"),
        ]

        summary = self._summary(await _info_lines(tasks, tmp_path, caplog))

        assert "1 waiting on unfinished dependencies" in summary
        assert "'Card p-s0'" in summary


class TestTheDetailIsStillThereAtDebug:
    """Each waiting card is named, with what it waits on, when DEBUG is on."""

    @pytest.mark.asyncio
    async def test_debug_names_every_waiting_card(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """One DEBUG line per waiting card, naming the card it waits on."""
        with caplog.at_level(logging.DEBUG, logger=SEARCH):
            await hand_out(waiting_board(20), tmp_path, subtasks_enabled=False)

        waiting = [
            line
            for line in _lines(caplog, logging.DEBUG)
            if "has incomplete dependencies" in line
        ]
        assert len(waiting) == 19
        assert all("['gate']" in line for line in waiting)

    @pytest.mark.asyncio
    async def test_debug_names_a_subtask_held_by_its_parent(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The subtask's own line says its parent is the one waiting."""
        tasks = [
            card("up", TaskStatus.IN_PROGRESS),
            card("p", deps=["up"]),
            card("p-s0", is_subtask=True, parent_task_id="p"),
        ]

        with caplog.at_level(logging.DEBUG, logger=SEARCH):
            await hand_out(tasks, tmp_path, subtasks_enabled=False)

        held = [
            line
            for line in _lines(caplog, logging.DEBUG)
            if line.startswith("Subtask 'Card p-s0' blocked")
        ]
        assert len(held) == 1
        assert "['up']" in held[0]


class TestTheTallysOwnSentence:
    """The summary lists only what happened, in the search's own order."""

    def test_a_board_with_nothing_held_back_has_no_second_sentence(self) -> None:
        """With every card offerable the line stops after the counts."""
        line = _SearchTally().summary("agent-1", 12, 12)

        assert line == "Card search for agent-1: 12 cards, 12 can be offered."

    def test_every_reason_is_listed_in_the_order_the_search_applies_it(self) -> None:
        """Each count that is not zero appears once, in filter order."""
        tally = _SearchTally(
            not_todo=1,
            held=2,
            coordinator_owned=3,
            with_subtasks=4,
            file_locked=6,
            board_gated=7,
            release_deferred=8,
            not_eligible=9,
        )
        for name in ("A", "B"):
            tally.wait(name)

        line = tally.summary("agent-1", 50, 8)

        assert line == (
            "Card search for agent-1: 50 cards, 8 can be offered. Not offered: "
            "1 not TODO, 2 held by an agent, 3 the coordinator's, "
            "4 with subtasks, 2 waiting on unfinished dependencies "
            "(first 2: 'A', 'B'), 6 file-locked, 7 held by a board gate, "
            "8 deployment cards set aside, 9 not for this agent."
        )

    def test_only_the_first_three_waiting_cards_are_named(self) -> None:
        """The count goes on past the names kept."""
        tally = _SearchTally()
        for name in ("A", "B", "C", "D", "E"):
            tally.wait(name)

        assert tally.waiting == 5
        assert tally.waiting_names == ["A", "B", "C"]

    def test_a_reclaimed_card_is_reported_as_reclaimed_not_as_passed_over(
        self,
    ) -> None:
        """A stale assignee's card is offered, so it is not in the refusals."""
        line = _SearchTally(stranded_reclaimed=1).summary("agent-1", 3, 3)

        assert line == (
            "Card search for agent-1: 3 cards, 3 can be offered. "
            "Reclaimed from a stale assignee: 1."
        )


class TestTheLaterFiltersAreCounted:
    """Cards removed after the per-card checks appear in the summary too."""

    @staticmethod
    def _summary(lines: List[str]) -> str:
        found = [line for line in lines if line.startswith("Card search for ")]
        assert len(found) == 1, lines
        return found[0]

    @pytest.mark.asyncio
    async def test_a_deployment_card_set_aside_is_counted(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """With ordinary work available a deployment card is set aside."""
        tasks = [card("a"), card("d", name="Deploy the service")]

        summary = self._summary(await _info_lines(tasks, tmp_path, caplog))

        assert "1 can be offered" in summary
        assert "1 deployment cards set aside" in summary

    @pytest.mark.asyncio
    async def test_a_readme_card_held_by_the_board_gate_is_counted(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The README waits until the project is nearly done."""
        tasks = [card("a"), card("r", name="Write the README")]

        summary = self._summary(await _info_lines(tasks, tmp_path, caplog))

        assert "1 can be offered" in summary
        assert "1 held by a board gate" in summary

    @pytest.mark.asyncio
    async def test_a_card_an_agent_holds_is_counted(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A TODO card being handed to another agent is held, not offered."""
        tasks = [card("a"), card("b")]
        state = search_state(tasks, tmp_path)
        state.tasks_being_assigned = {"b"}

        caplog.clear()
        with (
            caplog.at_level(logging.INFO, logger=SEARCH),
            patch.object(Settings, "is_subtasks_enabled", return_value=False),
        ):
            await find_optimal_task_for_agent(AGENT, state)

        summary = self._summary(_lines(caplog, logging.INFO))
        assert "1 can be offered" in summary
        assert "1 held by an agent" in summary

    async def _search(
        self,
        state: Mock,
        caplog: pytest.LogCaptureFixture,
    ) -> str:
        """Run one search on a prepared state and return its summary line."""
        caplog.clear()
        with (
            caplog.at_level(logging.INFO, logger=SEARCH),
            patch.object(Settings, "is_subtasks_enabled", return_value=False),
        ):
            await find_optimal_task_for_agent(AGENT, state)
        return self._summary(_lines(caplog, logging.INFO))

    @pytest.mark.asyncio
    async def test_a_card_the_coordinator_owns_is_counted(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A card assigned to the coordinator itself is never offered."""
        owned = card("b")
        owned.assigned_to = COORDINATOR_ASSIGNEE
        state = search_state([card("a"), owned], tmp_path)

        summary = await self._search(state, caplog)

        assert "1 can be offered" in summary
        assert "1 the coordinator's" in summary

    @pytest.mark.asyncio
    async def test_a_card_whose_file_is_locked_is_counted(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A card that declares a file another card holds is passed over."""
        locked = card("b")
        locked.source_context = {"declared_files": ["src/app.py"]}
        state = search_state([card("a"), locked], tmp_path)
        state.file_lock_registry = Mock()
        state.file_lock_registry.any_held = Mock(return_value=True)
        state.file_lock_registry.held_by = Mock(
            return_value=Mock(task_id="other", agent_id="agent-2")
        )

        summary = await self._search(state, caplog)

        assert "1 can be offered" in summary
        assert "1 file-locked" in summary

    @pytest.mark.asyncio
    async def test_a_card_this_agent_may_not_be_offered_is_counted(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A card the eligibility filter refuses this agent is counted as such."""
        state = search_state([card("a"), card("b")], tmp_path)

        with patch(
            "src.marcus_mcp.coordinator.eligibility.filter_eligible_tasks",
            side_effect=lambda agent, tasks, state: [t for t in tasks if t.id != "b"],
        ):
            summary = await self._search(state, caplog)

        assert "1 can be offered" in summary
        assert "1 not for this agent" in summary
