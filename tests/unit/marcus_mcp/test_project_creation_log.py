"""
Unit tests for the event log of a project being made (issue #986).

The log is part of the kernel contract (section 8), so the names and the fields
are written out here in full.
"""

import ast
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.marcus_mcp.project_creation_log import CreationLog
from src.marcus_mcp.project_registration import open_new_project
from src.marcus_mcp.tools import nlp

pytestmark = pytest.mark.unit

MADE = {"success": True, "tasks_created": 3, "project_id": "p-1"}
SELECT = "src.marcus_mcp.tools.project_management.select_project"


@pytest.fixture
def state() -> Mock:
    """A server that keeps an event log."""
    return Mock()


def _written(state: Mock) -> List[Tuple[str, Dict[str, Any]]]:
    """Every event, in order, without the project's name, which all have."""
    events = []
    for call in state.log_event.call_args_list:
        name, facts = call.args
        assert next(iter(facts.items())) == ("project_name", "Tool")
        events.append((name, {k: v for k, v in facts.items() if k != "project_name"}))
    return events


def test_a_planning_that_works(state: Mock) -> None:
    """The first line is there while the planner is still at it."""
    log = CreationLog(state, "Tool")

    log.planning_starts()
    before = _written(state)
    log.planning_returned(MADE)
    log.registration_done(MADE)

    assert before == [("create_project_calling", {})]
    assert _written(state)[1:] == [
        ("create_project_returned", {"success": True, "task_count": 3}),
        (
            "create_project_returning_to_mcp",
            {
                "result_keys": ["success", "tasks_created", "project_id"],
                "success": True,
            },
        ),
        ("create_project_final_return", {"returning": True, "result_type": "dict"}),
    ]


def test_a_planning_that_raises(state: Mock) -> None:
    """What was raised, and its kind."""
    CreationLog(state, "Tool").planning_failed(ValueError("no model"))

    assert _written(state) == [
        ("create_project_exception", {"error": "no model", "error_type": "ValueError"})
    ]


@pytest.mark.parametrize("result", [None, "nonsense"])
def test_a_planner_that_returns_no_dictionary(state: Mock, result: Any) -> None:
    """The log says so and does not fail."""
    CreationLog(state, "Tool").planning_returned(result)

    assert _written(state) == [
        ("create_project_returned", {"success": False, "task_count": 0}),
        (
            "create_project_returning_to_mcp",
            {"result_keys": "not_dict", "success": False},
        ),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("result", "selected", "events"),
    [
        (
            MADE,
            {"success": True},
            [
                ("create_project_auto_select_starting", {"project_id": "p-1"}),
                ("create_project_auto_select_succeeded", {"project_id": "p-1"}),
            ],
        ),
        (
            MADE,
            {"success": False, "error": "no board"},
            [
                ("create_project_auto_select_starting", {"project_id": "p-1"}),
                (
                    "create_project_auto_select_failed",
                    {"project_id": "p-1", "error": "no board"},
                ),
            ],
        ),
        (
            {"success": False, "error": "no cards"},
            None,
            [
                (
                    "create_project_auto_select_skipped",
                    {
                        "has_success": False,
                        "has_project_id": False,
                        "result_type": "dict",
                    },
                )
            ],
        ),
    ],
    ids=["opened", "not opened", "nothing to open"],
)
async def test_opening_the_new_project(
    state: Mock, result: Dict[str, Any], selected: Any, events: Any
) -> None:
    """A project that cannot be opened stays made; nothing is raised."""
    select = AsyncMock(return_value=selected)

    with patch(SELECT, select):
        await open_new_project(state, "Tool", result, CreationLog(state, "Tool"))

    assert (_written(state), select.await_count) == (events, 1 if selected else 0)


def test_the_planner_writes_no_event() -> None:
    """Issue #986: the log is the kernel's."""
    called = [
        node.lineno
        for node in ast.walk(ast.parse(Path(nlp.__file__).read_text()))
        if isinstance(node, ast.Attribute) and node.attr == "log_event"
    ]

    assert called == []
