"""
Common test fixtures for unit tests using real implementations.
"""

import inspect
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterator, Optional, Union
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.core.context import Context
from src.marcus_mcp.server import MarcusServer


def make_analyze_mock(
    side_effect: Optional[Callable[..., Union[str, Awaitable[str]]]] = None,
    return_value: Optional[str] = None,
) -> AsyncMock:
    """Build an AsyncMock that satisfies :class:`LLMAnalyzeClient`.

    The Protocol defined in ``src.ai.providers.protocols`` exposes the
    ``async def analyze(prompt, context, *, operation)`` signature.
    Production code may add new keyword arguments to ``analyze`` over
    time; tests historically broke whenever this happened because each
    bespoke mock had a pinned signature.

    This helper centralizes the workaround: it returns an AsyncMock
    whose ``side_effect`` absorbs any extra kwargs (``operation`` and
    anything added later) and forwards just ``(prompt, context)`` to
    the caller-provided function. Test authors keep their fakes
    minimal and don't need to chase signature evolution per-mock.

    Parameters
    ----------
    side_effect : callable, optional
        Sync or async function ``(prompt, context) -> str``. When
        provided, the mock invokes it (awaiting if needed) and returns
        the result. Extra kwargs are silently discarded.
    return_value : str, optional
        Constant return value. Mutually exclusive with ``side_effect``
        — pass one or the other.

    Returns
    -------
    AsyncMock
        Configured async mock. Wire onto a fake LLM client with
        ``client.analyze = make_analyze_mock(side_effect=fn)``.

    Examples
    --------
    >>> mock = make_analyze_mock(side_effect=lambda p, c: f"echo:{p}")
    >>> # Internally Marcus calls: await mock(prompt="hi", context=ctx,
    >>> #                                       operation="decompose_prd")
    >>> # The ``operation`` kwarg is dropped before reaching ``side_effect``.
    """
    if side_effect is not None and return_value is not None:
        raise ValueError("Pass either side_effect or return_value, not both")

    if side_effect is not None:

        async def _absorb_kwargs(prompt: Any, context: Any, **_kwargs: Any) -> str:
            result = side_effect(prompt, context)
            if inspect.isawaitable(result):
                return await result
            return result

        return AsyncMock(side_effect=_absorb_kwargs)

    return AsyncMock(return_value=return_value or "")


# Domain-specific fixtures are now imported in the root conftest.py


@pytest.fixture(autouse=True)
def _no_real_telemetry(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Unit tests must never reach PostHog (Codex review of #416/#546).

    Telemetry is opt-out (enabled by default), so a unit test that
    calls any ``fire_*`` helper through the real client singleton
    would make a live HTTP POST — failing with 401 noise and, worse,
    leaking background-thread posts into an unrelated test's
    ``httpx.post`` patch (the 28-vs-1 ``captured_posts`` flake).

    This autouse fixture forces ``MARCUS_TELEMETRY=off`` so
    ``TelemetryClient.capture`` is a hard no-op for the whole unit
    suite, and resets the process-wide client singleton before and
    after every test so no client (or its thread pool) survives
    across tests.

    Tests that exercise telemetry itself opt back in: the telemetry
    package's own ``isolated_home`` fixtures ``delenv`` this var, and
    they patch ``httpx.post`` / mock ``get_telemetry_client`` so they
    still never touch the network.
    """
    from src.telemetry import reset_telemetry_client

    monkeypatch.setenv("MARCUS_TELEMETRY", "off")
    reset_telemetry_client()
    yield
    reset_telemetry_client()


@pytest.fixture
def test_env_vars(monkeypatch):
    """Set up test environment variables with real values."""
    monkeypatch.setenv("KANBAN_PROVIDER", "planka")
    monkeypatch.setenv("GITHUB_OWNER", "test-owner")
    monkeypatch.setenv("GITHUB_REPO", "test-repo")
    monkeypatch.setenv("MARCUS_TEST_MODE", "true")
    monkeypatch.setenv("LOG_LEVEL", "INFO")


@pytest.fixture
def test_marcus_server(test_env_vars):
    """Create a Marcus server instance for testing.

    Uses real implementations but with test configuration.
    For tests requiring external services, use @pytest.mark.integration
    """
    server = MarcusServer()
    # Configure for testing but use real implementations
    server.test_mode = True
    # Don't start background services in unit tests.
    # Suppress assignment_monitor AND events to prevent
    # asyncio.create_task calls that outlive the test's event
    # loop and produce "Task was destroyed but it is pending"
    # warnings at teardown. The events system is only needed for
    # integration tests that verify end-to-end event flow.
    server.assignment_monitor = None
    server.events = None
    return server


@pytest.fixture
def test_context():
    """Create a real test context for Marcus operations."""
    context = Context()
    context.test_mode = True
    context.project_name = "Unit Test Project"
    return context


@pytest.fixture(autouse=True)
def model_off_default_config() -> Iterator[Any]:
    """Run every unit test on a built-in config with the model off.

    The config is installed process-wide, so ``get_config()`` returns it
    from any module and never reads a local ``config_marcus.json`` or the
    environment's AI keys. Before #1017 a unit test that reached
    ``get_config()`` read the developer's file on their machine, and in CI
    silently got an invalid default config that an earlier test had cached.

    It is the built-in defaults with the model turned off. In CI those
    tests used to get the built-in defaults with the model on and no key,
    which worked only because an earlier test's failed ``get_config()``
    had left that invalid config cached. A test that needs other settings
    installs its own with ``tests.utils.base.installed_config`` or patches
    ``_config``.

    Yields
    ------
    MarcusConfig
        The installed config.
    """
    from src.config.marcus_config import AISettings, MarcusConfig
    from tests.utils.base import installed_config

    with installed_config(MarcusConfig(ai=AISettings(enabled=False))) as config:
        yield config


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: Any, items: Any) -> None:
    """Refuse a collection that holds an unmarked test under ``tests/unit/``.

    The pull-request unit job runs ``pytest -m unit``, so an unmarked unit
    test never runs on a pull request. This runs before ``-m`` deselects
    anything, so the job that would have skipped the test fails instead and
    names the file (#1017).

    Parameters
    ----------
    config : pytest.Config
        The pytest config (unused).
    items : list[pytest.Item]
        Every collected item in the session.

    Raises
    ------
    pytest.UsageError
        If any collected test under ``tests/unit/`` lacks the ``unit`` marker.
    """
    from tests.utils.markers import unmarked_unit_test_files

    unmarked = unmarked_unit_test_files(items, Path(__file__).parent)
    if unmarked:
        listing = "\n".join(f"  tests/unit/{f}" for f in unmarked)
        raise pytest.UsageError(
            "Every test under tests/unit/ needs the unit marker, or the "
            "pull-request job (pytest -m unit) never runs it. Add "
            "`pytestmark = pytest.mark.unit` to:\n" + listing
        )
