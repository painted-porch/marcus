"""
Unit test for what the planner takes from the kernel (issue #983).

``tools/nlp.py`` turns a description into cards and is to leave the kernel. A
private function it borrows would have to go with it, or be left behind and
break it, so every new one is a step back.
"""

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PLANNER = (
    Path(__file__).resolve().parents[3] / "src" / "marcus_mcp" / "tools" / "nlp.py"
)

#: Still borrowed. The first belongs to the choice of the board, which #984 takes
#: out; the second to what the planner records about a run, which #987 does.
LEFT = {
    "src.integrations.providers.sqlite_kanban._resolve_board_path",
    "src.marcus_mcp.server._LOCAL_LLM_PROVIDERS",
}


def test_the_planner_imports_nothing_more_that_is_private() -> None:
    """Imports inside functions count: both that #983 removed were there."""
    borrowed = {
        f"{node.module}.{name.name}"
        for node in ast.walk(ast.parse(PLANNER.read_text()))
        if isinstance(node, ast.ImportFrom) and node.module != "__future__"
        for name in node.names
        if name.name.startswith("_")
    }

    assert borrowed == LEFT
