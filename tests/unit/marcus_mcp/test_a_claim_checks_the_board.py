"""
Unit tests for the check a pull makes before it hands a card out (#1087).

A pull (``request_next_task``) reads the board, then chooses a card from that
reading. Other agents' calls run in between, so by the time a card is chosen
the reading can be out of date: a card another agent was given and finished in
the meantime still looks free. With ten agents calling at once, the same card
was handed to two, three and four agents.

Before a card is handed out, the pull now asks the board for that one card
again and hands it out only if the board still says it is to do. A card the
board refuses is corrected in the server's reading and the search runs again.
These tests give the search an out-of-date reading and check what the pull
does with it.
"""

from pathlib import Path
from typing import Dict, List, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.config.settings import Settings
from src.core.models import Task, TaskStatus
from src.marcus_mcp.tools.task import (
    _CLAIM_ATTEMPTS,
    _confirm_card_is_still_free,
    find_optimal_task_for_agent,
)
from tests.utils.pull_boards import AGENT, card, search_state

pytestmark = pytest.mark.unit


def _state(reading: List[Task], board: Dict[str, Task], tmp_path: Path) -> Mock:
    """Build a server whose reading of the board may differ from the board.

    Parameters
    ----------
    reading : List[Task]
        What the server holds in memory: the cards as it last read them.
    board : Dict[str, Task]
        The board itself, by card id: what a fresh read returns.
    tmp_path : Path
        A directory for the subtask manager's state file.

    Returns
    -------
    Mock
        The state. Asking the board for one card answers from ``board``; a
        refresh replaces the reading with the board's cards.
    """
    state = search_state(reading, tmp_path)
    state.kanban_client = Mock()
    state.kanban_client.get_task_by_id = AsyncMock(
        side_effect=lambda task_id: board.get(task_id)
    )

    async def _refresh() -> None:
        state.project_tasks = list(board.values())

    state.refresh_project_state = AsyncMock(side_effect=_refresh)
    return state


async def _pull(state: Mock) -> Optional[Task]:
    """Choose a card and confirm it with the board, as a pull does."""
    with patch.object(Settings, "is_subtasks_enabled", return_value=False):
        chosen = await find_optimal_task_for_agent(AGENT, state)
        return await _confirm_card_is_still_free(AGENT, state, chosen)


class TestACardTheBoardSaysIsTaken:
    """An out-of-date reading must not hand a finished card out again."""

    @pytest.mark.asyncio
    async def test_a_card_finished_since_the_reading_is_not_handed_out(
        self, tmp_path: Path
    ) -> None:
        """The reading says to do, the board says done: nothing is handed out."""
        state = _state(
            reading=[card("x")],
            board={"x": card("x", TaskStatus.DONE)},
            tmp_path=tmp_path,
        )

        assert await _pull(state) is None

    @pytest.mark.asyncio
    async def test_a_card_another_agent_now_holds_is_not_handed_out(
        self, tmp_path: Path
    ) -> None:
        """The reading says to do, the board says in progress: not handed out."""
        state = _state(
            reading=[card("x")],
            board={"x": card("x", TaskStatus.IN_PROGRESS)},
            tmp_path=tmp_path,
        )

        assert await _pull(state) is None

    @pytest.mark.asyncio
    async def test_a_card_no_longer_on_the_board_is_not_handed_out(
        self, tmp_path: Path
    ) -> None:
        """A card the board no longer holds is not handed out."""
        state = _state(reading=[card("x")], board={}, tmp_path=tmp_path)

        assert await _pull(state) is None

    @pytest.mark.asyncio
    async def test_the_refused_card_is_no_longer_reserved(self, tmp_path: Path) -> None:
        """A card the pull gave up is not left marked as being handed out."""
        state = _state(
            reading=[card("x")],
            board={"x": card("x", TaskStatus.DONE)},
            tmp_path=tmp_path,
        )

        await _pull(state)

        assert state.tasks_being_assigned == set()


class TestThePullChoosesAgain:
    """A refused card is not the end of the pull: the next free card is."""

    @pytest.mark.asyncio
    async def test_the_next_free_card_is_handed_out_instead(
        self, tmp_path: Path
    ) -> None:
        """With one card finished since the reading, the other is handed out."""
        state = _state(
            reading=[card("x"), card("y")],
            board={"x": card("x", TaskStatus.DONE), "y": card("y")},
            tmp_path=tmp_path,
        )

        chosen = await _pull(state)

        assert chosen is not None and chosen.id == "y"
        assert state.tasks_being_assigned == {"y"}

    @pytest.mark.asyncio
    async def test_the_reading_is_corrected_for_the_refused_card(
        self, tmp_path: Path
    ) -> None:
        """The server's copy of a refused card takes the board's status."""
        state = _state(
            reading=[card("x"), card("y")],
            board={"x": card("x", TaskStatus.DONE), "y": card("y")},
            tmp_path=tmp_path,
        )

        await _pull(state)

        assert {t.id: t.status for t in state.project_tasks} == {
            "x": TaskStatus.DONE,
            "y": TaskStatus.TODO,
        }

    @pytest.mark.asyncio
    async def test_a_card_the_board_no_longer_holds_leaves_the_reading(
        self, tmp_path: Path
    ) -> None:
        """A card gone from the board is dropped, so it is not chosen again."""
        state = _state(
            reading=[card("x"), card("y")], board={"y": card("y")}, tmp_path=tmp_path
        )

        chosen = await _pull(state)

        assert chosen is not None and chosen.id == "y"
        assert [t.id for t in state.project_tasks] == ["y"]

    @pytest.mark.asyncio
    async def test_the_whole_board_is_not_read_again(self, tmp_path: Path) -> None:
        """A refusal costs one card's read, not a read of every card."""
        state = _state(
            reading=[card("x"), card("y")],
            board={"x": card("x", TaskStatus.DONE), "y": card("y")},
            tmp_path=tmp_path,
        )

        await _pull(state)

        assert state.refresh_project_state.await_count == 0
        assert state.kanban_client.get_task_by_id.await_count == 2

    @pytest.mark.asyncio
    async def test_several_out_of_date_cards_are_passed_over_in_one_pull(
        self, tmp_path: Path
    ) -> None:
        """Five finished cards ahead of a free one: the free one is handed out."""
        stale = [card(f"c{i}") for i in range(5)]
        board = {c.id: card(c.id, TaskStatus.DONE) for c in stale}
        board["free"] = card("free")
        state = _state(reading=[*stale, card("free")], board=board, tmp_path=tmp_path)

        chosen = await _pull(state)

        assert chosen is not None and chosen.id == "free"
        assert state.tasks_being_assigned == {"free"}

    @pytest.mark.asyncio
    async def test_a_pull_gives_up_after_a_bounded_run_of_refusals(
        self, tmp_path: Path
    ) -> None:
        """A reading that is wrong about every card ends the pull with nothing."""
        cards = [card(f"c{i:02d}") for i in range(_CLAIM_ATTEMPTS + 5)]
        board = {c.id: card(c.id, TaskStatus.DONE) for c in cards}
        state = _state(reading=cards, board=board, tmp_path=tmp_path)

        chosen = await _pull(state)

        assert chosen is None
        assert state.kanban_client.get_task_by_id.await_count == _CLAIM_ATTEMPTS
        assert state.tasks_being_assigned == set()


class TestACardThatIsStillFree:
    """The check costs one read of one card and changes nothing else."""

    @pytest.mark.asyncio
    async def test_a_card_the_board_agrees_is_to_do_is_handed_out(
        self, tmp_path: Path
    ) -> None:
        """Reading and board agree: the chosen card is handed out, reserved."""
        state = _state(reading=[card("x")], board={"x": card("x")}, tmp_path=tmp_path)

        chosen = await _pull(state)

        assert chosen is not None and chosen.id == "x"
        assert state.tasks_being_assigned == {"x"}
        assert state.kanban_client.get_task_by_id.await_count == 1
        assert state.refresh_project_state.await_count == 0

    @pytest.mark.asyncio
    async def test_nothing_chosen_asks_the_board_nothing(self, tmp_path: Path) -> None:
        """A pull that chose no card has nothing to confirm."""
        state = _state(reading=[], board={}, tmp_path=tmp_path)

        assert await _confirm_card_is_still_free(AGENT, state, None) is None
        assert state.kanban_client.get_task_by_id.await_count == 0

    @pytest.mark.asyncio
    async def test_a_subtask_is_not_looked_up_on_the_board(
        self, tmp_path: Path
    ) -> None:
        """Subtasks live in the server's memory, not on the board."""
        subtask = card("p-s0", is_subtask=True, parent_task_id="p")
        state = _state(reading=[card("p"), subtask], board={}, tmp_path=tmp_path)

        chosen = await _confirm_card_is_still_free(AGENT, state, subtask)

        assert chosen is subtask
        assert state.kanban_client.get_task_by_id.await_count == 0

    @pytest.mark.asyncio
    async def test_a_board_that_cannot_be_read_releases_the_card_and_raises(
        self, tmp_path: Path
    ) -> None:
        """A failed read is not a yes: the reservation goes and the error rises."""
        state = _state(reading=[card("x")], board={"x": card("x")}, tmp_path=tmp_path)
        state.kanban_client.get_task_by_id = AsyncMock(
            side_effect=RuntimeError("board unreachable")
        )

        with pytest.raises(RuntimeError, match="board unreachable"):
            await _pull(state)

        assert state.tasks_being_assigned == set()
