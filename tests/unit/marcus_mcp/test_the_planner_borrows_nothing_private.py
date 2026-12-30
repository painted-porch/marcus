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


def test_the_planner_imports_nothing_private() -> None:
    """Imports inside functions count: that is where they all were."""
    borrowed = {
        f"{node.module}.{name.name}"
        for node in ast.walk(ast.parse(PLANNER.read_text()))
        if isinstance(node, ast.ImportFrom) and node.module != "__future__"
        for name in node.names
        if name.name.startswith("_")
    }

    assert borrowed == set()
