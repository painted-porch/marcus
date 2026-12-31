"""A stand-in for making a project, for tests of what ``create_project`` adds."""

from contextlib import contextmanager
from typing import Any, Iterator
from unittest.mock import AsyncMock, Mock, patch


@contextmanager
def writing_a_project(**answer: Any) -> Iterator[AsyncMock]:
    """
    Stand in for the planner and for the write to the board.

    Parameters
    ----------
    **answer : Any
        ``return_value`` or ``side_effect`` of ``write_project``. It can also
        be set later, on what this yields.

    Yields
    ------
    AsyncMock
        ``write_project``.
    """
    planner = Mock(record_design=AsyncMock(return_value=None))
    with (
        patch("src.marcus_mcp.tools.nlp._planner", return_value=planner),
        patch("src.marcus_mcp.tools.nlp.write_project", AsyncMock(**answer)) as write,
    ):
        yield write
