"""Unit tests for several ``create_project`` calls at once (issue #461).

Calls that came in together used to replace each other's board, and the first
ones went on with a board that was no longer connected; one run stalled for 807
seconds. Since #610 one project is made at a time, and
``tests/unit/marcus_mcp/test_create_project_serialization.py`` holds that.
Since #856 every call has a board of its own. These tests hold that it stays so
when the calls come in together.

A second lock, around the opening of the board, was here until #984. With it
taken out, every test in this file still passed.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytestmark = pytest.mark.unit


def _make_state_no_client() -> MagicMock:
    """Build a state mock for a server that serves no board yet."""
    state = MagicMock()
    state.kanban_client = None
    state.ai_engine = MagicMock()
    state.log_event = MagicMock()
    state.events = None
    state.project_registry.add_project = AsyncMock(side_effect=lambda c: c.name)
    state.project_manager.switch_project = AsyncMock(return_value=True)
    state.project_manager.get_kanban_client = AsyncMock(return_value=None)
    return state


def _stub_creator_result(project_id: str) -> dict[str, Any]:
    """Build a minimal create_project return for the NLPC mock."""
    return {
        "success": True,
        "project_id": project_id,
        "tasks_created": 1,
        "recommended_agents": 1,
    }


class TestCallsAtOnce:
    """Every call has a board of its own, and all of them finish."""

    @pytest.mark.asyncio
    async def test_kanban_factory_create_called_once_per_concurrent_call(
        self, tmp_path: Path
    ) -> None:
        """Three concurrent
        ``create_project`` calls -> ``KanbanFactory.create`` runs
        exactly three times, once per call.

        Issue #856, Codex P1: ``create_project`` used to skip
        ``KanbanFactory.create`` whenever ``state.kanban_client``
        already matched the requested provider, reusing (and
        mutating) that same object. That object is frequently the one
        ``ProjectContextManager`` has cached for the active project,
        so mutating it in place to point at a brand-new project
        corrupted the cache entry and leaked one project's tasks into
        another's view. The fix always builds a fresh, unshared
        client, so under N concurrent calls the factory now runs N
        times, not once.

        Why keep this test: pins the invariant that future refactors
        must preserve -- `create_project` must never again special-case
        a "the client I already have will do" path, because that path
        is exactly what caused #856.
        """
        from src.marcus_mcp.tools import nlp as nlp_module

        state = _make_state_no_client()

        # How many times KanbanFactory.create runs: once for each caller.
        factory_create_calls = 0

        def _counted_factory_create(provider: str) -> Any:
            nonlocal factory_create_calls
            factory_create_calls += 1
            client = MagicMock()
            client.provider = provider
            client.connect = AsyncMock()
            client.board_id = "board-test"
            return client

        # Stub NaturalLanguageProjectCreator so create_project completes
        # quickly without running real decomposition / LLM / persistence.
        mock_creator_class = MagicMock()
        mock_creator_instance = MagicMock()
        mock_creator_instance.record_design = AsyncMock(return_value=None)
        mock_creator_instance.create_project_from_description = AsyncMock(
            side_effect=lambda **kwargs: _stub_creator_result(
                f"proj-{kwargs['project_name']}"
            )
        )
        mock_creator_class.return_value = mock_creator_instance

        # Stub get_config to bypass marcus_config.json validation
        # (kanban.provider is the only field create_project reads).
        cfg = MagicMock()
        cfg.kanban = MagicMock()
        cfg.kanban.provider = "sqlite"

        with (
            patch(
                "src.config.marcus_config.get_config",
                return_value=cfg,
            ),
            patch(
                "src.integrations.kanban_factory.KanbanFactory.create",
                side_effect=_counted_factory_create,
            ),
            patch(
                "src.integrations.nlp_tools.NaturalLanguageProjectCreator",
                mock_creator_class,
            ),
        ):
            results = await asyncio.gather(
                *[
                    nlp_module.create_project(
                        description=f"description {i}",
                        project_name=f"proj_{i}",
                        options={
                            "provider": "sqlite",
                            "project_root": str(tmp_path / f"impl_{i}"),
                        },
                        state=state,
                    )
                    for i in range(3)
                ]
            )

        # All 3 calls completed
        assert len(results) == 3
        for r in results:
            assert r.get("success") is True

        # KanbanFactory.create ran once per call — every create_project
        # call gets its own, unshared client (issue #856).
        assert factory_create_calls == 3, (
            f"KanbanFactory.create must run once per concurrent "
            f"create_project call; ran {factory_create_calls} times"
        )

    @pytest.mark.asyncio
    async def test_concurrent_calls_complete_within_wall_clock_budget(
        self, tmp_path: Path
    ) -> None:
        """Three calls at once finish in seconds.

        A bound on the time and nothing more: the stall of #461 took 807.
        """
        from src.marcus_mcp.tools import nlp as nlp_module

        state = _make_state_no_client()

        def _factory_create(provider: str) -> Any:
            client = MagicMock()
            client.provider = provider
            client.connect = AsyncMock()
            client.board_id = "board-test"
            return client

        mock_creator_class = MagicMock()
        mock_creator_instance = MagicMock()
        mock_creator_instance.record_design = AsyncMock(return_value=None)
        mock_creator_instance.create_project_from_description = AsyncMock(
            side_effect=lambda **kwargs: _stub_creator_result(
                f"proj-{kwargs['project_name']}"
            )
        )
        mock_creator_class.return_value = mock_creator_instance

        start = time.monotonic()
        # Stub get_config to bypass marcus_config.json validation
        # (kanban.provider is the only field create_project reads).
        cfg = MagicMock()
        cfg.kanban = MagicMock()
        cfg.kanban.provider = "sqlite"

        with (
            patch(
                "src.config.marcus_config.get_config",
                return_value=cfg,
            ),
            patch(
                "src.integrations.kanban_factory.KanbanFactory.create",
                side_effect=_factory_create,
            ),
            patch(
                "src.integrations.nlp_tools.NaturalLanguageProjectCreator",
                mock_creator_class,
            ),
        ):
            await asyncio.gather(
                *[
                    nlp_module.create_project(
                        description=f"description {i}",
                        project_name=f"budget_test_{i}",
                        options={
                            "provider": "sqlite",
                            "project_root": str(tmp_path / f"impl_{i}"),
                        },
                        state=state,
                    )
                    for i in range(3)
                ]
            )
        elapsed = time.monotonic() - start

        # 5s is generous — the actual happy path is ~10ms with mocks.
        # Catches order-of-magnitude regression (807s stall would be
        # multiple orders over budget).
        assert elapsed < 5.0, (
            f"Concurrent create_project should complete in seconds, "
            f"not stall.  Elapsed: {elapsed:.1f}s"
        )

    @pytest.mark.asyncio
    async def test_existing_matching_client_is_never_reused(
        self, tmp_path: Path
    ) -> None:
        """Issue #856, Codex P1: even when ``state.kanban_client``
        already matches the requested provider, every concurrent
        caller still builds a fresh client via ``KanbanFactory.create``
        rather than reusing the existing one.

        This used to assert the opposite -- that a matching existing
        client made ``KanbanFactory.create`` a no-op. That was the bug:
        reusing (and mutating) a client that may be the SAME object
        ``ProjectContextManager`` has cached for the currently-active
        project corrupted that cache entry when this call's new
        project/board got stamped onto it, leaking one project's tasks
        into another project's view. A fresh instance per call, even
        on a provider match, is what the fix requires.
        """
        from src.integrations.kanban_interface import KanbanProvider
        from src.marcus_mcp.tools import nlp as nlp_module

        state = MagicMock()
        # Pre-populate with a sqlite client so need_new_client is False
        existing_client = MagicMock()
        existing_client.provider = KanbanProvider.SQLITE
        existing_client.board_id = "board-existing"
        state.kanban_client = existing_client
        state.ai_engine = MagicMock()
        state.log_event = MagicMock()
        state.events = None

        factory_create_calls = 0

        def _counted_factory_create(provider: str) -> Any:
            nonlocal factory_create_calls
            factory_create_calls += 1
            client = MagicMock()
            client.provider = provider
            client.connect = AsyncMock()
            client.board_id = "board-test"
            return client

        mock_creator_class = MagicMock()
        mock_creator_instance = MagicMock()
        mock_creator_instance.record_design = AsyncMock(return_value=None)
        mock_creator_instance.create_project_from_description = AsyncMock(
            side_effect=lambda **kwargs: _stub_creator_result(
                f"proj-{kwargs['project_name']}"
            )
        )
        mock_creator_class.return_value = mock_creator_instance

        # Stub get_config to bypass marcus_config.json validation
        # (kanban.provider is the only field create_project reads).
        cfg = MagicMock()
        cfg.kanban = MagicMock()
        cfg.kanban.provider = "sqlite"

        with (
            patch(
                "src.config.marcus_config.get_config",
                return_value=cfg,
            ),
            patch(
                "src.integrations.kanban_factory.KanbanFactory.create",
                side_effect=_counted_factory_create,
            ),
            patch(
                "src.integrations.nlp_tools.NaturalLanguageProjectCreator",
                mock_creator_class,
            ),
        ):
            await asyncio.gather(
                *[
                    nlp_module.create_project(
                        description=f"description {i}",
                        project_name=f"existing_client_{i}",
                        options={
                            "provider": "sqlite",
                            "project_root": str(tmp_path / f"impl_{i}"),
                        },
                        state=state,
                    )
                    for i in range(3)
                ]
            )

        assert factory_create_calls == 3, (
            f"KanbanFactory.create must run for every call, even when "
            f"state already has a matching client (issue #856); ran "
            f"{factory_create_calls} times"
        )
