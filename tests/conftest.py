"""
Shared pytest fixtures and configuration for Marcus tests.

This module provides common fixtures and configuration for the Marcus test suite,
including MCP session management, test board creation, and custom pytest markers.

Notes
-----
This configuration file is automatically loaded by pytest and provides shared
resources for all tests in the suite.
"""

import atexit
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, Generator, Optional

import pytest

# Marcus data isolation (issue #724) — must happen at IMPORT time, not in a
# fixture: tests/unit/conftest.py imports MarcusServer during collection,
# which constructs module-level singletons (e.g. cost_tracking's
# token_tracker) that resolve their data paths immediately. A session
# fixture runs too late for those; by then the singleton is bound. Codex P1
# on PR #725. The session fixture below still owns per-session bookkeeping.
_MARCUS_TEST_DATA_DIR = tempfile.mkdtemp(prefix="marcus_test_data_")
os.environ["MARCUS_DATA_DIR"] = _MARCUS_TEST_DATA_DIR
atexit.register(shutil.rmtree, _MARCUS_TEST_DATA_DIR, True)

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402
from mcp.types import TextContent  # noqa: E402

from tests.utils.hermetic_fixtures import (  # noqa: E402,F401  (autouse)
    _no_real_telemetry,
)
from tests.utils.process_guard import (  # noqa: E402
    ProcessGuard,
    refusal_message,
)

# ---------------------------------------------------------------------------
# Marcus data-directory isolation (issue #724).
#
# On 2026-08-09, pytest runs destroyed six live project boards: tests
# construct real Marcus components (six files build a real MarcusServer),
# and their data paths default to the cwd-relative ./data — the PRODUCTION
# data directory when pytest runs from the repo root. Fixture junk was
# written into the live kanban.db and, in one run, every project created
# after 2026-05-14 was deleted, unrecoverably (no backup existed).
#
# This autouse, session-scoped fixture points MARCUS_DATA_DIR at a pytest
# temp directory before any test runs, so every default-path component
# (SQLiteKanban, AuditLogger, TokenTracker, SubtaskManager, assignment
# dirs) writes there. src/core/paths.py additionally REFUSES to resolve
# the production default under pytest, so bypassing this fixture fails
# loudly instead of touching real data.
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _block_external_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail unit tests that reach the network instead of mocking it.

    ``tests/unit/integrations/test_spec_coverage.py`` shipped five "unit"
    tests that called the live OpenAI API: they mocked one LLM boundary
    (``extract_spec_features``) but not the second
    (``_llm_confirm_uncovered``). The suite was therefore nondeterministic
    (the model's coverage verdict varies run to run — ~2 failures in 6),
    spent real money on every run, and violated the project's own rule
    that unit tests mock ALL external dependencies.

    Scope is determined by PATH as well as marker (Codex P1 on PR #726):
    136 of 293 files under ``tests/unit`` carry no ``@pytest.mark.unit``,
    and the full-suite workflow runs plain ``pytest`` (defaulting to
    ``testpaths = tests/unit``) with live ``OPENAI_API_KEY`` /
    ``CLAUDE_API_KEY`` / Planka credentials in the environment — so a
    marker-only guard left the majority of unit tests able to reach a
    paid service in CI.

    Issue #857: ``connect_ex`` (the non-raising variant some clients
    use to probe a socket, e.g. a readiness check) is guarded the same
    way as ``connect`` -- found while auditing the suite for exactly
    this fixture's own blind spots after #856 round 4 exposed a test
    file that reached a real, reachable local Planka instance with
    nothing in the test declaring that dependency.

    Loopback is now blocked by default too, closing the case #857 was
    actually filed on: the #856 incident was a real Planka reachable
    on loopback (``127.0.0.1``), not a non-loopback host, so the prior
    "loopback stays open" design would have let that exact incident
    through this guard unchanged. Auditing it: one full
    ``pytest -m unit`` run with loopback also blocked (4401 of 4402
    tests, the lone expected failure being this fixture's own
    loopback-stays-open test, since replaced) found zero other tests
    that bind or connect to a real loopback socket -- re-confirmed
    with the real ``marcus-planka``/``marcus-postgres`` Docker
    containers stopped, so the clean result is not itself an artifact
    of a service happening to be up. The opt-in list is therefore
    empty today; a future unit test that legitimately needs a real
    loopback socket (binding its own in-process listener, say) opts
    back in explicitly with ``@pytest.mark.allows_loopback_network``
    and a reason, rather than the guard silently exempting the
    address class a reachable-by-accident service already lives on.
    """
    node_path = Path(str(request.node.fspath)).as_posix()
    is_unit = (
        request.node.get_closest_marker("unit") is not None
        or "/tests/unit/" in node_path
    )
    if not is_unit:
        return

    import socket

    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    allows_loopback = request.node.get_closest_marker("allows_loopback_network")
    loopback_hosts = {"127.0.0.1", "::1", "localhost"} if allows_loopback else set()

    def _is_blocked(host: Any) -> bool:
        return isinstance(host, str) and host not in loopback_hosts

    def _blocked_error(host: Any) -> RuntimeError:
        return RuntimeError(
            f"Unit test attempted a network connection to {host!r}. "
            "Unit tests must mock ALL external dependencies — patch the "
            "client/helper that makes this call (see the spec_coverage "
            "LLM boundaries for a worked example)."
        )

    def _guarded_connect(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if _is_blocked(host):
            raise _blocked_error(host)
        return real_connect(self, address)

    def _guarded_connect_ex(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if _is_blocked(host):
            raise _blocked_error(host)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guarded_connect_ex)


# One guard for the whole run, installed once over every way the suite starts
# a process: ``subprocess.Popen`` (``subprocess.run`` and asyncio's
# subprocess functions go through it) and ``os.system``. It is armed only
# while a unit test runs, so integration tests start processes freely (#1020).
_PROCESS_GUARD = ProcessGuard()
subprocess.Popen.__init__ = _PROCESS_GUARD.wrap_method(  # type: ignore[method-assign]
    subprocess.Popen.__init__, keyword="args"
)
os.system = _PROCESS_GUARD.wrap(os.system, keyword="command")


def _is_unit_test(item: pytest.Item) -> bool:
    """Return True for a unit test: marked ``unit`` or under ``tests/unit/``.

    The same scope rule as ``_block_external_network``.

    Parameters
    ----------
    item : pytest.Item
        The collected test.

    Returns
    -------
    bool
        Whether the process guard applies.
    """
    return (
        item.get_closest_marker("unit") is not None
        or "/tests/unit/" in Path(str(item.fspath)).as_posix()
    )


def _fail_on_process_starts(item: pytest.Item) -> Generator[None, Any, Any]:
    """Run one test phase, then fail it if it started a process.

    Shared body of the setup, call and teardown wrappers. An attempt the
    phase raised on is already in its traceback; one that the code under
    test caught and logged is reported here.

    Parameters
    ----------
    item : pytest.Item
        The test whose phase runs.

    Yields
    ------
    None
        Control to the phase.

    Returns
    -------
    Any
        The phase's own result.
    """
    try:
        result = yield
    except BaseException:
        _PROCESS_GUARD.take_unreported()
        raise
    started = _PROCESS_GUARD.take_unreported()
    if started:
        pytest.fail(refusal_message(item.nodeid, started), pytrace=False)
    return result


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, Any, Any]:
    """Arm the process guard for a unit test, from its setup onwards.

    Arming at setup covers class- and module-scoped fixtures that the
    test's setup builds. A test marked ``allows_subprocess`` is not armed.
    """
    if _is_unit_test(item) and item.get_closest_marker("allows_subprocess") is None:
        _PROCESS_GUARD.arm(item.nodeid)
    return (yield from _fail_on_process_starts(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, Any, Any]:
    """Fail a unit test whose body started a process."""
    return (yield from _fail_on_process_starts(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(
    item: pytest.Item, nextitem: Any
) -> Generator[None, Any, Any]:
    """Fail a unit test whose teardown started a process, then disarm."""
    try:
        return (yield from _fail_on_process_starts(item))
    finally:
        _PROCESS_GUARD.disarm()


@pytest.fixture(autouse=True, scope="session")
def _isolate_marcus_data() -> Generator[None, None, None]:
    """Keep MARCUS_DATA_DIR pinned to the import-time temp directory.

    The real isolation happens at module import above (it must — see the
    comment there). This fixture guards against a test deleting or
    rewriting the variable and leaving the rest of the session exposed.
    """
    os.environ["MARCUS_DATA_DIR"] = _MARCUS_TEST_DATA_DIR
    yield
    os.environ["MARCUS_DATA_DIR"] = _MARCUS_TEST_DATA_DIR


# Import domain-specific fixtures
pytest_plugins = [
    "tests.fixtures.fixtures_core",
    "tests.fixtures.fixtures_ai",
    "tests.fixtures.fixtures_integration",
]


# Session event-loop fixture removed as of this commit.
#
# A previous version of this conftest defined a session-scoped
# ``event_loop`` fixture that called ``asyncio.new_event_loop()``
# without ``asyncio.set_event_loop(loop)``. Combined with
# ``pytest.ini``'s ``asyncio_mode = auto`` and
# ``asyncio_default_fixture_loop_scope = function``, the two
# loop-management systems conflicted: pytest-asyncio would create
# function-scoped loops, close them after each async test, and any
# later synchronous test calling ``asyncio.get_event_loop()`` would
# hit ``RuntimeError: There is no current event loop in thread
# 'MainThread'``.
#
# This was the root cause of ~680 full-sweep test failures that were
# invisible to ``pytest -m unit`` (the PR-blocking CI job) because
# the contaminated tests don't carry the ``unit`` marker. The nightly
# full-suite CI job was red for 100+ consecutive days before this
# fix was merged.
#
# pytest-asyncio 0.21+ manages event loops automatically via
# ``asyncio_mode = auto`` and ``asyncio_default_fixture_loop_scope``.
# Custom ``event_loop`` fixtures are deprecated and should not be
# defined — they produce undefined behavior, which is exactly what
# happened here. The fix: let pytest-asyncio handle it.


@pytest.fixture(autouse=True)
def _disable_outcome_coverage_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Force MARCUS_OUTCOME_COVERAGE off in tests.

    Production defaults the flag to OFF for v0.4.x (issue #449) — but
    a developer's environment might have ``MARCUS_OUTCOME_COVERAGE``
    set to a truthy value (e.g. for manual experimentation).  Test
    code overwhelmingly mocks the LLM with a single canned response
    that only satisfies the PRD-analysis call shape; firing a second
    LLM call for outcome extraction (and a third for the filter pass)
    breaks those tests with KeyErrors when they inspect the most
    recent ``analyze`` call.

    This autouse fixture pins the flag OFF regardless of the
    surrounding shell environment, so the test suite is reproducible.
    Tests that DO want the coverage pipeline active set
    ``MARCUS_OUTCOME_COVERAGE`` to a truthy value explicitly via
    ``monkeypatch.setenv`` — that overrides this default and the
    pipeline runs.
    """
    monkeypatch.setenv("MARCUS_OUTCOME_COVERAGE", "false")


@pytest.fixture
async def mcp_session() -> AsyncGenerator[ClientSession, None]:
    """
    Provide an MCP session connected to the Kanban MCP server.

    This fixture handles the complete lifecycle of an MCP client session,
    including connection setup, initialization, and cleanup.

    Yields
    ------
    ClientSession
        An initialized MCP client session ready for tool calls.

    Notes
    -----
    The session connects to a local Kanban MCP server running on Node.js.
    Requires the Kanban MCP server to be installed and accessible.

    Examples
    --------
    >>> async def test_kanban_operation(mcp_session):
    ...     result = await mcp_session.call_tool("some_tool", {"param": "value"})
    ...     assert result is not None
    """
    server_params = StdioServerParameters(
        command="/opt/homebrew/bin/node",
        args=["/Users/lwgray/dev/kanban-mcp/dist/index.js"],
        env={
            "PLANKA_BASE_URL": "http://localhost:3333",
            "PLANKA_AGENT_EMAIL": "demo@demo.demo",
            "PLANKA_AGENT_PASSWORD": "demo",
        },
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


@pytest.fixture
def test_project_id() -> str:
    """
    Provide the test project ID.

    Returns
    -------
    str
        The ID of the "Task Master Test" project used for testing.

    Notes
    -----
    This project should exist in the Kanban system before running tests.
    """
    return "1533678301472621705"  # Task Master Test


@pytest.fixture
def test_board_name() -> str:
    """
    Generate a unique test board name.

    Creates a timestamped board name to ensure uniqueness across test runs
    and prevent naming conflicts.

    Returns
    -------
    str
        A unique board name with timestamp.

    Examples
    --------
    >>> test_board_name()
    'Test Board - 2024-01-15 14:30:45'
    """
    return f"Test Board - {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}"


@pytest.fixture
async def test_board(
    mcp_session: ClientSession, test_project_id: str, test_board_name: str
) -> AsyncGenerator[Optional[Dict[str, Any]], None]:
    """
    Create a test board and clean it up after the test.

    This fixture creates a temporary board for testing purposes and ensures
    it is deleted after the test completes, preventing test pollution.

    Parameters
    ----------
    mcp_session : ClientSession
        The MCP session for making API calls.
    test_project_id : str
        The ID of the test project.
    test_board_name : str
        The name for the test board.

    Yields
    ------
    Dict[str, Any]
        The created board data including ID and other properties.

    Notes
    -----
    The board is automatically deleted in the cleanup phase, even if the test fails.

    Examples
    --------
    >>> async def test_board_operations(test_board):
    ...     assert test_board["id"] is not None
    ...     assert test_board["name"] == test_board_name
    """
    # Create board
    result = await mcp_session.call_tool(
        "mcp_kanban_project_board_manager",
        {
            "action": "create_board",
            "projectId": test_project_id,
            "name": test_board_name,
            "position": 1,
        },
    )

    board_data: Optional[Dict[str, Any]] = None
    if (
        hasattr(result, "content")
        and result.content
        and isinstance(result.content[0], TextContent)
    ):
        import json

        board_data = json.loads(result.content[0].text)

    yield board_data

    # Cleanup
    if board_data and board_data.get("id"):
        try:
            await mcp_session.call_tool(
                "mcp_kanban_project_board_manager",
                {"action": "delete_board", "boardId": board_data["id"]},
            )
        except Exception:
            pass  # Board might already be deleted


@pytest.fixture
def mock_task_data() -> Dict[str, Any]:
    """
    Provide sample task data for testing.

    Returns
    -------
    Dict[str, Any]
        A dictionary containing standard task fields for testing.

    Notes
    -----
    This fixture provides a consistent task structure for tests that need
    to create or manipulate tasks.

    Examples
    --------
    >>> def test_task_creation(mock_task_data):
    ...     assert mock_task_data["name"] == "Test Task"
    ...     assert "test" in mock_task_data["labels"]
    """
    return {
        "name": "Test Task",
        "description": "This is a test task",
        "labels": ["test", "automated"],
    }


# Markers for test organization
def pytest_configure(config: pytest.Config) -> None:
    """
    Register custom markers for test organization.

    This function is called by pytest during initialization to register
    custom markers that can be used to categorize and filter tests.

    Parameters
    ----------
    config : pytest.Config
        The pytest configuration object.

    Notes
    -----
    Markers can be used with pytest's -m flag to run specific test categories:
    - `pytest -m integration` runs only integration tests
    - `pytest -m "not slow"` runs all tests except slow ones

    Examples
    --------
    >>> @pytest.mark.integration
    ... async def test_full_workflow():
    ...     pass

    >>> @pytest.mark.unit
    ... def test_single_function():
    ...     pass
    """
    config.addinivalue_line("markers", "integration: mark test as an integration test")
    config.addinivalue_line("markers", "unit: mark test as a unit test")
    config.addinivalue_line("markers", "slow: mark test as slow running")
    config.addinivalue_line(
        "markers", "kanban: mark test as requiring Kanban MCP server"
    )
