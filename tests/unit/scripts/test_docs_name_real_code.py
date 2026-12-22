"""Unit tests that the "Work on Marcus" pages name code that exists."""

import ast
import re
from pathlib import Path
from typing import List, Set, Tuple

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PAGES = ROOT / "docs" / "source" / "work-on-marcus"
#: Where ``life-of-a-card.md`` says a function without a file lives.
DEFAULT_FILE = "src/marcus_mcp/tools/task.py"
PATH = re.compile(r"`((?:src|tests|scripts|docs)/[\w./-]+)`")


def _named_paths() -> List[Tuple[str, str]]:
    """Return every (page, repository path) pair the pages name."""
    return [
        (page.name, path)
        for page in sorted(PAGES.glob("*.md"))
        for path in PATH.findall(page.read_text())
    ]


def _named_functions() -> List[Tuple[str, str]]:
    """Return every (file, function) pair in the life-of-a-card tables."""
    pairs = []
    for line in (PAGES / "life-of-a-card.md").read_text().splitlines():
        cell = line.rsplit("|", 2)[-2] if line.startswith("|") else ""
        names = re.findall(r"`(\w+)`", cell)
        paths = PATH.findall(cell)
        pairs += [(paths[0] if paths else DEFAULT_FILE, name) for name in names]
    return pairs


def _defined(path: str) -> Set[str]:
    """Return the functions and classes defined at the top of a file."""
    tree = ast.parse((ROOT / path).read_text())
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    return {node.name for node in tree.body if isinstance(node, kinds)}


def test_pages_named_paths_exist() -> None:
    """A moved or deleted file must be corrected on the page that names it."""
    named = _named_paths()
    assert len(named) > 20
    assert [pair for pair in named if not (ROOT / pair[1]).exists()] == []


def test_life_of_a_card_named_functions_exist() -> None:
    """A renamed function must be corrected in the card's walk-through."""
    pairs = _named_functions()
    assert len(pairs) > 15
    defined = {path: _defined(path) for path, _ in pairs}
    assert [pair for pair in pairs if pair[1] not in defined[pair[0]]] == []
