"""
Unit tests for the lease system on a server seeded after startup (issue #1022).

A server that starts with no project has no kanban client at startup, so
``MarcusServer.initialize()`` never builds the lease manager. Every
extension runs that way: it starts a fresh server and seeds it with
``create_project``, which installs a kanban client through the setter and
never builds the lease system. So no claim carried a lease, a superseded
agent's report was never fenced, and a dead agent's card never came back.

``ensure_lease_monitor_running`` runs on every claim (``request_next_task``
calls it first) and on every other tool call through the roster hook, on
the live event loop. These tests pin that it builds the lease system when
a board exists without one, and that it never builds or starts it twice.
"""

import asyncio
from typing import Any, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.core import assignment_lease
from src.marcus_mcp.server import MarcusServer

pytestmark = pytest.mark.unit


def _fake_server(kanban_client: Optional[object], lease_manager: Any = None) -> Mock:
    """A server stand-in with only what the lease-system path touches.

    ``_initialize_monitoring_systems`` is replaced by a stand-in that builds
    a lease manager and a stopped monitor, the way the real one does.
    """
    fake = Mock()
    fake.kanban_client = kanban_client
    fake.lease_manager = lease_manager
    fake.lease_monitor = None
    if lease_manager is not None:
        fake.lease_monitor = Mock(_running=True, start=AsyncMock())

    async def _build(board: Any = None) -> None:
        fake.lease_manager = Mock()
        fake.lease_monitor = Mock(_running=False, start=AsyncMock())

    fake._initialize_monitoring_systems = AsyncMock(side_effect=_build)
    return fake


class TestLeaseSystemAfterSeeding:
    """The lease system comes up once a board exists, however it arrived."""

    @pytest.mark.asyncio
    async def test_ensure_builds_the_lease_system_when_a_board_arrived_after_startup(
        self,
    ) -> None:
        """A board installed by create_project gets a lease manager before a claim."""
        fake = _fake_server(kanban_client=Mock())

        await MarcusServer.ensure_lease_monitor_running(fake)

        fake._initialize_monitoring_systems.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_starts_the_monitor_it_just_built(self) -> None:
        """A lease nobody expires recovers nothing; the new monitor must run."""
        fake = _fake_server(kanban_client=Mock())

        await MarcusServer.ensure_lease_monitor_running(fake)

        fake.lease_monitor.start.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_builds_nothing_before_a_board_exists(self) -> None:
        """With no project yet there is nothing to lease."""
        fake = _fake_server(kanban_client=None)

        await MarcusServer.ensure_lease_monitor_running(fake)

        fake._initialize_monitoring_systems.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_ensure_never_rebuilds_an_existing_lease_system(self) -> None:
        """A second call keeps the manager whose epochs are already handed out."""
        existing = Mock()
        fake = _fake_server(kanban_client=Mock(), lease_manager=existing)

        await MarcusServer.ensure_lease_monitor_running(fake)

        fake._initialize_monitoring_systems.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_ensure_never_restarts_a_running_monitor(self) -> None:
        """A running monitor is left alone."""
        fake = _fake_server(kanban_client=Mock(), lease_manager=Mock())

        await MarcusServer.ensure_lease_monitor_running(fake)

        fake.lease_monitor.start.assert_not_awaited()


class TestConcurrentFirstCalls:
    """Agents polling together right after a seed build one lease system."""

    @pytest.mark.asyncio
    async def test_two_concurrent_first_calls_build_one_lease_manager(self) -> None:
        """A second manager would replace the first after it handed out leases."""

        async def _yielding_lookup() -> None:
            await asyncio.sleep(0)
            return None

        fake = Mock()
        fake.kanban_client = Mock()
        fake.assignment_monitor = Mock()
        fake.lease_manager = None
        fake.lease_monitor = None
        fake.desks = {}
        fake.project_registry.get_active_project = AsyncMock(
            side_effect=_yielding_lookup
        )
        # The real settings lookup and build, bound to the stand-in.
        fake._lease_settings = lambda: MarcusServer._lease_settings(fake)
        fake._build_lease_system = lambda config, board: (
            MarcusServer._build_lease_system(fake, config, board)
        )
        built = Mock(side_effect=lambda *a, **k: Mock())

        with (
            patch.object(
                assignment_lease.AssignmentLeaseManager, "from_settings", built
            ),
            patch.object(assignment_lease, "LeaseMonitor", Mock()),
        ):
            await asyncio.gather(
                MarcusServer._initialize_monitoring_systems(fake),
                MarcusServer._initialize_monitoring_systems(fake),
            )

        assert built.call_count == 1
