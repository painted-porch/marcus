"""
Unit tests: the kernel has no reader of a vendor's session logs (issue #958).

The kernel used to carry ``src/cost_tracking/worker_ingester.py`` and
``worker_intent.py``, which read the log files the Claude Code command-line
tool writes and put each model call into the cost ledger. That is knowledge of
one vendor's tool inside the part of Marcus every project uses. The two
modules moved to the software-building extension
(``painted-porch/marcus-software``), where the reader returns what it reads
and writes nothing.

Model calls now reach the ledger through the kernel's own tools,
``report_task_progress(cost=[...])`` and ``report_cost``
(``docs/architecture/kernel-contract.md``, section 7). These tests keep the
reader out: the modules are gone, nothing imports them, no kernel source
names where Claude Code keeps its logs, and the ledger method only the
reader called is gone with it.
"""

import ast
import importlib.util
from pathlib import Path
from typing import List

import pytest

from src.cost_tracking.cost_store import CostStore

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
#: The modules that moved.
MOVED = ("src.cost_tracking.worker_ingester", "src.cost_tracking.worker_intent")
#: Everything in this repository that could import them.
SEARCHED = ("src", "tests", "dev-tools", "scripts")
#: Where Claude Code keeps its session logs.
VENDOR_LOG_DIRECTORY = ".claude/projects"


def _python_files(*directories: str) -> List[Path]:
    """List every Python source file under the named top-level directories."""
    files: List[Path] = []
    for directory in directories:
        root = REPO_ROOT / directory
        if root.is_dir():
            files.extend(
                path for path in root.rglob("*.py") if "__pycache__" not in path.parts
            )
    return files


def _imports_a_moved_module(path: Path) -> bool:
    """Say whether a source file imports either moved module, anywhere in it."""
    try:
        tree = ast.parse(path.read_text(errors="replace"))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            taken = {alias.name for alias in node.names}
            if node.module in MOVED or (
                node.module == "src.cost_tracking"
                and taken & {"worker_ingester", "worker_intent"}
            ):
                return True
        elif isinstance(node, ast.Import):
            if any(alias.name in MOVED for alias in node.names):
                return True
    return False


@pytest.mark.parametrize("module", MOVED)
def test_the_moved_modules_are_not_in_the_kernel(module: str) -> None:
    """Neither module can be found, so neither can be imported."""
    assert importlib.util.find_spec(module) is None


def test_nothing_in_this_repository_imports_them() -> None:
    """Source, tests, the launcher tooling and the scripts are all searched."""
    importers = sorted(
        str(path.relative_to(REPO_ROOT))
        for path in _python_files(*SEARCHED)
        if _imports_a_moved_module(path)
    )

    assert importers == []


def test_no_kernel_source_names_where_a_vendor_keeps_its_logs() -> None:
    """A kernel module that knows that path is reading one vendor's files."""
    naming = sorted(
        str(path.relative_to(REPO_ROOT))
        for path in _python_files("src")
        if VENDOR_LOG_DIRECTORY in path.read_text(errors="replace")
    )

    assert naming == []


def test_the_ledger_method_only_the_reader_called_is_gone() -> None:
    """``update_attribution`` filled in rows the reader had already written."""
    assert not hasattr(CostStore, "update_attribution")
