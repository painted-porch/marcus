"""
Unit tests: the kernel has one cost system, not two (issue #959).

Marcus used to carry a second, older cost system beside the cost ledger:
``src/cost_tracking/token_tracker.py`` (``TokenTracker``) and
``src/cost_tracking/ai_usage_middleware.py`` (``AIUsageMiddleware``). It
priced every model at a fixed $0.03 per thousand tokens, projected spend with
a placeholder multiplier, and wrote ``token_usage.json``, which nothing read.
The server wrapped its AI engine's methods with it at startup.

Marcus's own model calls reach the cost ledger (table ``token_events`` in
``costs.db``) through ``CostRecorder``, which never depended on the old pair.
These tests keep the old pair out: the modules are gone, nothing imports or
re-exports them, no kernel source names their file, and starting the server
leaves the AI engine's methods as they were.
"""

import ast
import importlib.util
from pathlib import Path
from typing import Any, List
from unittest.mock import AsyncMock, Mock, patch

import pytest

import src.cost_tracking as cost_tracking
from src.marcus_mcp.server import MarcusServer

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
#: The deleted modules.
DELETED = ("src.cost_tracking.token_tracker", "src.cost_tracking.ai_usage_middleware")
#: Their short names, as a ``from src.cost_tracking import ...`` would use them.
DELETED_SHORT = {"token_tracker", "ai_usage_middleware"}
#: The names ``src/cost_tracking/__init__.py`` used to re-export.
OLD_EXPORTS = (
    "TokenTracker",
    "token_tracker",
    "AIUsageMiddleware",
    "ai_usage_middleware",
    "track_project_tokens",
)
#: Everything in this repository that could import them.
SEARCHED = ("src", "tests", "dev-tools", "scripts")
#: The file the old pair wrote.
OLD_FILE = "token_usage.json"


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


def _imports_a_deleted_module(path: Path) -> bool:
    """Say whether a source file imports either deleted module, anywhere in it."""
    try:
        tree = ast.parse(path.read_text(errors="replace"))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            taken = {alias.name for alias in node.names}
            if node.module in DELETED or (
                node.module == "src.cost_tracking" and taken & DELETED_SHORT
            ):
                return True
        elif isinstance(node, ast.Import):
            if any(alias.name in DELETED for alias in node.names):
                return True
    return False


@pytest.mark.parametrize("module", DELETED)
def test_the_deleted_modules_are_not_in_the_kernel(module: str) -> None:
    """Neither module can be found, so neither can be imported."""
    assert importlib.util.find_spec(module) is None


def test_nothing_in_this_repository_imports_them() -> None:
    """Source, tests, the launcher tooling and the scripts are all searched."""
    importers = sorted(
        str(path.relative_to(REPO_ROOT))
        for path in _python_files(*SEARCHED)
        if _imports_a_deleted_module(path)
    )

    assert importers == []


def test_the_cost_package_no_longer_exports_them() -> None:
    """``from src.cost_tracking import TokenTracker`` and the rest fail."""
    exported = sorted(name for name in OLD_EXPORTS if hasattr(cost_tracking, name))

    assert exported == []


def test_no_kernel_source_names_the_old_file() -> None:
    """A kernel module that names ``token_usage.json`` is writing or reading it."""
    naming = sorted(
        str(path.relative_to(REPO_ROOT))
        for path in _python_files("src")
        if OLD_FILE in path.read_text(errors="replace")
    )

    assert naming == []


class _Engine:
    """An AI engine stand-in with one method the old wrapper used to replace."""

    def __init__(self) -> None:
        self.initialize = AsyncMock()

    async def analyze_blocker(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Answer like a real engine method, with a usage block."""
        return {"usage": {"input_tokens": 10, "output_tokens": 5}, "model": "m"}


def _fake_server(engine: _Engine) -> Mock:
    """A server stand-in with just what ``initialize()`` touches."""
    kanban_client = Mock()
    fake = Mock()
    fake.ai_engine = engine
    fake.project_manager = Mock()
    fake.project_manager.initialize = AsyncMock()
    fake.project_manager.registry.get_active_project = AsyncMock(return_value=None)
    fake.project_manager.get_kanban_client = AsyncMock(return_value=kanban_client)
    fake.project_manager.switch_project = AsyncMock()
    fake.project_registry.get_active_project = AsyncMock(return_value=None)
    fake.provider = "sqlite"
    fake.kanban_client = None

    async def _initialize_kanban() -> None:
        fake.kanban_client = kanban_client

    fake.initialize_kanban = AsyncMock(side_effect=_initialize_kanban)
    fake._migrate_to_multi_project = AsyncMock()
    fake._initialize_monitoring_systems = AsyncMock()
    fake._warn_if_board_mismatch = AsyncMock()
    fake.event_visualizer = None
    return fake


@pytest.mark.asyncio
async def test_starting_the_server_leaves_the_ai_engines_methods_alone() -> None:
    """The old wrapper replaced engine methods at startup; nothing does now."""
    engine = _Engine()
    before = engine.analyze_blocker
    config = Mock(single_project_mode=True, default_project_name=None)
    fake = _fake_server(engine)

    with patch("src.marcus_mcp.server.get_config", return_value=config):
        await MarcusServer.initialize(fake)  # type: ignore[arg-type]

    assert fake.ai_engine.analyze_blocker == before
