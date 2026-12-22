"""The guard: worker code reaches Marcus through ``kernel.py`` and nothing else."""

import ast
from pathlib import Path

PACKAGE = Path(__file__).parent
#: The rehearsal starts the server under test, so it may use the toolkit too.
MAY_IMPORT_TOOLKIT = {"kernel.py", "rehearsal.py"}


def imported(path: Path) -> set[str]:
    """Return the top-level name of every import in one file."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_only_the_door_reaches_marcus() -> None:
    """No file imports kernel code; only the listed files import the toolkit."""
    for path in PACKAGE.glob("*.py"):
        names = imported(path)
        assert "src" not in names, f"{path.name} imports Marcus's own code"
        if path.name not in MAY_IMPORT_TOOLKIT:
            assert "marcus_toolkit" not in names, f"{path.name} bypasses kernel.py"
