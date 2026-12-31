"""Unit tests that the documentation names code that exists."""

import ast
import re
from functools import lru_cache
from pathlib import Path
from typing import FrozenSet, List, Tuple

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "docs" / "source"
#: The folders whose pages describe code in this repository.
FOLDERS = ("work-on-marcus", "software-building", "developer", "getting-started")
#: Where ``life-of-a-card.md`` says a function without a file lives.
DEFAULT_FILE = "src/marcus_mcp/tools/task.py"
PATH = re.compile(r"`((?:src|tests|scripts|docs|dev-tools|prompts)/[\w./-]+)`")
#: The pages' one way to place a name: `name` in `src/file.py`.
PLACED = re.compile(r"`([A-Za-z_][\w.]*)`,? in `((?:src|dev-tools)/[\w./-]+\.py)`")
#: A name in marcus-software, which this repository does not have at hand.
ELSEWHERE = re.compile(r"`([A-Za-z_][\w.]*)`,? in `marcus_software/[\w./-]+\.py`")


def _pages() -> List[Path]:
    """Return every hand-written page that describes code."""
    return [page for name in FOLDERS for page in sorted((SOURCE / name).rglob("*.md"))]


@lru_cache(maxsize=None)
def _defined(path: str) -> FrozenSet[str]:
    """Return each function, argument, class, method and constant in a file.

    A method is listed by its own name and as ``Class.method``.
    """
    names = set()
    tree = ast.parse((ROOT / path).read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
            names |= {
                f"{node.name}.{item.name}"
                for item in node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
    return frozenset(names)


def _walkthrough_functions() -> List[Tuple[str, str]]:
    """Return each function the life-of-a-card tables name without a file."""
    pairs = []
    page = SOURCE / "work-on-marcus" / "life-of-a-card.md"
    for line in page.read_text().splitlines():
        cell = line.rsplit("|", 2)[-2] if line.startswith("|") else ""
        if not PATH.search(cell):
            pairs += [(DEFAULT_FILE, name) for name in re.findall(r"`(\w+)`", cell)]
    return pairs


def test_pages_named_paths_exist() -> None:
    """A moved or deleted file must be corrected on the page that names it."""
    named = [
        (page.name, path)
        for page in _pages()
        for path in PATH.findall(page.read_text())
    ]
    assert len(named) > 200
    assert [pair for pair in named if not (ROOT / pair[1]).exists()] == []


def test_pages_named_functions_exist() -> None:
    """A renamed function must be corrected on the page that names it."""
    named = [
        (page.name, name, path)
        for page in _pages()
        for name, path in PLACED.findall(page.read_text())
    ]
    assert len(named) > 150
    missing = [
        item
        for item in named
        if not (ROOT / item[2]).exists() or item[1] not in _defined(item[2])
    ]
    assert missing == []


def test_pages_private_names_exist_somewhere() -> None:
    """A name such as ``_fence_stale_epoch`` given without a file still exists.

    Names a page places in marcus-software are that repository's to keep.
    """
    code = "\n".join(
        path.read_text()
        for folder in ("src", "dev-tools")
        for path in (ROOT / folder).rglob("*.py")
    )
    named = {
        (page.name, name)
        for page in _pages()
        for name in re.findall(r"`(_[a-z]\w+)`", page.read_text())
        if name not in ELSEWHERE.findall(page.read_text())
    }
    assert len(named) > 20
    assert sorted(item for item in named if item[1] not in code) == []


def test_life_of_a_card_named_functions_exist() -> None:
    """The walk-through's functions without a file are in the default file."""
    pairs = _walkthrough_functions()
    assert len(pairs) > 8
    assert [pair for pair in pairs if pair[1] not in _defined(pair[0])] == []
