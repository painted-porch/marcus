"""
Unit tests for what the planner may ask of the server (issue #987).

``tests/unit/integrations/test_design_autocomplete.py`` holds what recording a
design does. Here is what the planner is given, and that it is nothing more.
"""

import ast
import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Set
from unittest.mock import AsyncMock, patch

import pytest

from src.integrations import nlp_tools
from src.integrations.plan_recorder import PlanRecorder
from src.marcus_mcp.card_project import ProjectView
from src.marcus_mcp.plan_recorder import ServerPlanRecorder

pytestmark = pytest.mark.unit

#: A tool of its own, which adds to a project and does not plan one. It leaves
#: with the software extension (kernel contract, section 3.3).
ANOTHER_TOOL = "add_feature_natural_language"


def _names_of_the_server(tree: ast.AST) -> Set[str]:
    """Every name ``state`` in a piece of code, as a variable or an attribute."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "state":
            found.add(f"state, line {node.lineno}")
        if isinstance(node, ast.arg) and node.arg == "state":
            found.add(f"argument state, line {node.lineno}")
        if isinstance(node, ast.Attribute) and node.attr in ("state", "_state"):
            found.add(f".{node.attr}, line {node.lineno}")
    return found


def test_the_planner_neither_takes_nor_reaches_for_server_state() -> None:
    """The recorder's own ``_state`` counts as reaching for it."""
    module = ast.parse(Path(nlp_tools.__file__).read_text())
    planner: List[ast.stmt] = [
        node for node in module.body if getattr(node, "name", None) != ANOTHER_TOOL
    ]

    assert _names_of_the_server(ast.Module(planner, [])) == set()


def test_the_check_sees_each_way_of_reaching_for_it() -> None:
    """Otherwise the test above would pass on anything."""
    code = "def f(state): pass\ng(state.x)\nself.recorder._state\nself.state = 1\n"

    assert len(_names_of_the_server(ast.parse(code))) == 4


def test_the_kernels_recorder_has_the_methods_the_planner_knows() -> None:
    """With the same arguments, so that another one can take its place."""
    promised = {
        name: list(inspect.signature(method).parameters)
        for name, method in vars(PlanRecorder).items()
        if inspect.iscoroutinefunction(method)
    }

    assert promised == {
        name: list(inspect.signature(getattr(ServerPlanRecorder, name)).parameters)
        for name in ("publish", "record_design")
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("server", [None, SimpleNamespace(), SimpleNamespace(events=0)])
async def test_without_an_event_system_nothing_is_published(server: Any) -> None:
    """And the planner is told, for it then counts the planning nowhere."""
    assert await ServerPlanRecorder(server).publish("e", "planner", {}) is False


@pytest.mark.asyncio
async def test_an_event_is_published_as_it_is() -> None:
    """The kind, who says it, and the facts."""
    events = SimpleNamespace(publish_nowait=AsyncMock())

    published = await ServerPlanRecorder(SimpleNamespace(events=events)).publish(
        "e", "planner", {"a": 1}
    )

    events.publish_nowait.assert_awaited_once_with("e", "planner", {"a": 1})
    assert published is True


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh_fails", [False, True])
async def test_the_board_is_read_before_the_design_is_recorded(
    refresh_fails: bool,
) -> None:
    """A read that fails does not stop it: the cards may be in memory already."""
    done: List[str] = []

    async def refresh() -> None:
        done.append("read")
        if refresh_fails:
            raise OSError("busy")

    async def record(**given: Any) -> Any:
        done.append("recorded")
        return {"artifacts_registered": len(given["design_content"])}

    with patch("src.marcus_mcp.plan_recorder.register_design", record):
        counts = await ServerPlanRecorder(
            SimpleNamespace(refresh_project_state=refresh)
        ).record_design({"Design it": {}}, "/work")

    assert (done, counts) == (["read", "recorded"], {"artifacts_registered": 1})


@pytest.mark.asyncio
async def test_designs_of_added_cards_are_filed_under_their_own_project(
    tmp_path: Path,
) -> None:
    """Not under the active one, nor on a card there of the same name.

    ``create_tasks`` adds to any project the caller names (issue #1164).
    """
    there, added = (SimpleNamespace(id=i, name="Design it") for i in ("old", "new"))
    state = SimpleNamespace(
        project_tasks=[there],
        current_project_id="active",
        current_project_name="Active",
        kanban_client=AsyncMock(),
        task_artifacts={},
        refresh_project_state=AsyncMock(),
        project_history_persistence=AsyncMock(),
    )
    board = AsyncMock()
    recorder = ServerPlanRecorder(state)
    recorder.adds_to(ProjectView(state, "named", "Named", board, [added]))  # type: ignore[list-item]
    document = {"filename": "it.md", "content": "How", "artifact_type": "design"}
    document["description"] = "How it works"

    counts = await recorder.record_design(
        {"Design it": {"artifacts": [document]}}, str(tmp_path)
    )

    filed = state.project_history_persistence.append_artifact.await_args.args
    assert counts["artifacts_registered"] == 1
    assert (filed[0], filed[2].task_id) == ("named", "new")
    assert (board.add_comment.await_count, state.kanban_client.mock_calls) == (1, [])
    state.refresh_project_state.assert_not_awaited()
