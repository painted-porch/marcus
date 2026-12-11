"""
Helpers for tests that stand a ``Mock`` in for the kanban board.

A close asks the board for the one card it is closing, by id (issue #1085).
Tests written before that describe their board by what ``get_all_tasks``
returns. ``cards_by_id`` lets such a board answer the by-id read from the same
cards, so a test still says once what its board holds.
"""

from typing import Any, Optional
from unittest.mock import AsyncMock


def cards_by_id(kanban_client: Any) -> None:
    """Make a mocked board answer ``get_task_by_id`` from its own cards.

    Parameters
    ----------
    kanban_client : Any
        A ``Mock`` board whose ``get_all_tasks`` is an ``AsyncMock`` with a
        ``return_value``. The cards are read from that mock each time a card
        is asked for, so a test that replaces ``get_all_tasks`` afterwards is
        answered from the replacement. ``get_all_tasks`` itself is not
        called, so its call count still counts only whole-board reads.
    """

    async def _by_id(task_id: str) -> Optional[Any]:
        cards = kanban_client.get_all_tasks.return_value or []
        return next(
            (card for card in cards if str(getattr(card, "id", "")) == str(task_id)),
            None,
        )

    kanban_client.get_task_by_id = AsyncMock(side_effect=_by_id)
