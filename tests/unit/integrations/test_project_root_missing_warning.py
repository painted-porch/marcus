"""
Unit tests for planning without a ``project_root`` (issue #478).

``contract_first`` writes the contracts between its cards to files, so it needs
a folder. Without one the planner says so in the log, plans ``feature_based``
and goes on.

1. ``_build_decomposer_warning`` tells when that will happen.
2. ``plan`` logs it and still plans.
3. ``create_tasks`` asks for ``feature_based`` itself: it adds to a project
   that is there, and takes no ``project_root``.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.error_framework import BusinessLogicError
from src.integrations.board_project import Plan
from src.integrations.nlp_tools import _build_decomposer_warning

# ---------------------------------------------------------------------------
# Layer 1: pure detection helper
# ---------------------------------------------------------------------------


pytestmark = pytest.mark.unit


class TestBuildDecomposerWarning:
    """Test suite for ``_build_decomposer_warning``."""

    def test_returns_warning_when_contract_first_and_no_project_root(self) -> None:
        """
        When contract_first is the active strategy and project_root is absent,
        a non-empty warning string must be returned.
        """
        options: dict[str, Any] = {"decomposer": "contract_first"}
        warning = _build_decomposer_warning(options=options)
        assert warning is not None
        assert len(warning) > 0
        assert "project_root" in warning
        assert "feature_based" in warning

    def test_returns_warning_for_explicit_contract_first_no_project_root(
        self,
    ) -> None:
        """Explicit ``decomposer=contract_first`` without project_root → warning."""
        options: dict[str, Any] = {"decomposer": "contract_first"}
        warning = _build_decomposer_warning(options=options)
        assert warning is not None
        assert "project_root" in warning

    def test_returns_none_when_project_root_provided(self) -> None:
        """When project_root is supplied, contract_first CAN run — no warning."""
        options: dict[str, Any] = {
            "decomposer": "contract_first",
            "project_root": "/home/agent/projects/myproject",
        }
        warning = _build_decomposer_warning(options=options)
        assert warning is None

    def test_returns_none_when_project_root_provided_and_no_explicit_decomposer(
        self,
    ) -> None:
        """Default strategy with project_root present: happy path, no warning."""
        options: dict[str, Any] = {"project_root": "/home/agent/projects/impl"}
        warning = _build_decomposer_warning(options=options)
        assert warning is None

    def test_returns_none_for_explicit_feature_based(self) -> None:
        """Explicit feature_based — no project_root needed, no warning."""
        options: dict[str, Any] = {"decomposer": "feature_based"}
        warning = _build_decomposer_warning(options=options)
        assert warning is None

    def test_returns_none_for_feature_based_even_without_project_root(self) -> None:
        """Explicit feature_based with no project_root: intentional, no warning."""
        options: dict[str, Any] = {"decomposer": "feature_based"}
        warning = _build_decomposer_warning(options=options)
        assert warning is None

    def test_warning_message_mentions_structural_scaffolding(self) -> None:
        """Warning must state the practical consequence, not just the cause."""
        options: dict[str, Any] = {"decomposer": "contract_first"}
        warning = _build_decomposer_warning(options=options)
        assert warning is not None
        assert "structural" in warning.lower() or "scaffolding" in warning.lower()


# ---------------------------------------------------------------------------
# Layer 2: the planner goes on without a project_root
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.unit
async def test_without_a_project_root_the_planner_says_so_and_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The plan that was asked for falls back, visibly, and the project is made."""
    from src.integrations.nlp_tools import NaturalLanguageProjectCreator

    with (
        patch("src.integrations.nlp_tools.AdvancedPRDParser"),
        patch("src.integrations.nlp_tools.BoardAnalyzer"),
        patch("src.integrations.nlp_tools.ContextDetector"),
    ):
        planner = NaturalLanguageProjectCreator(MagicMock())
    planner.process_natural_language = AsyncMock(return_value=[])  # type: ignore[method-assign]

    with (
        caplog.at_level("WARNING", logger="src.integrations.nlp_tools"),
        pytest.raises(BusinessLogicError, match="Failed to generate any tasks"),
    ):
        await planner.plan("Build a todo app", "Todo", {"decomposer": "contract_first"})

    planner.process_natural_language.assert_awaited_once()
    assert any(
        "project_root" in line.message and "feature_based" in line.message
        for line in caplog.records
    )


# ---------------------------------------------------------------------------
# Layer 3: create_tasks must not trip the fail-fast
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.unit
class TestCreateTasksDefaultsToFeatureBased:
    """
    ``create_tasks`` adds tasks to an existing project and has no documented
    ``project_root`` option.  It must not trip the contract_first fail-fast.

    The fix: ``create_tasks`` must inject ``decomposer=feature_based`` into
    options before calling the planner when neither
    ``decomposer`` nor ``project_root`` is already set by the caller.
    """

    async def test_create_tasks_without_project_root_does_not_fail_fast(
        self,
    ) -> None:
        """
        Calling create_tasks with no options must not trigger the
        contract_first fail-fast — it should reach task creation, not return
        a project_root error.
        """
        from unittest.mock import AsyncMock, MagicMock, patch

        mock_state = MagicMock()
        mock_project = MagicMock()
        mock_project.name = "TestProject"
        mock_project.provider_config = {
            "project_id": "proj-1",
            "board_id": "board-1",
            "board_name": "Main Board",
        }
        mock_state.project_registry.get_active_project = AsyncMock(
            return_value=mock_project
        )
        mock_kanban = MagicMock()
        mock_kanban.get_all_tasks = AsyncMock(return_value=[])
        mock_state.project_manager.get_kanban_client = AsyncMock(
            return_value=mock_kanban
        )
        # Issue #1014: create_tasks names its project and opens its own board.
        mock_project.id = "proj-1"
        mock_state.project_registry.get_project = AsyncMock(return_value=mock_project)
        mock_state.project_manager.get_project_board = AsyncMock(
            return_value=(await mock_state.project_manager.get_kanban_client(), "B")
        )
        mock_state.ai_engine = MagicMock()

        with (
            patch(
                "src.integrations.nlp_tools.NaturalLanguageProjectCreator"
            ) as MockCreator,
            patch("src.marcus_mcp.tools.nlp.write_cards", AsyncMock(return_value=[])),
        ):
            mock_creator_inst = MagicMock()
            mock_creator_inst.plan = AsyncMock(return_value=Plan([{"name": "Log in"}]))
            mock_creator_inst.record_design = AsyncMock(return_value=None)
            MockCreator.return_value = mock_creator_inst

            from src.marcus_mcp.tools.nlp import create_tasks

            result = await create_tasks(
                project_id="proj-1",
                task_description="Add user authentication",
                state=mock_state,
            )

        assert (
            result.get("success") is True
        ), f"create_tasks must succeed without project_root. Got: {result}"

        # Verify feature_based was injected into the options passed downstream
        passed_options = mock_creator_inst.plan.call_args.args[2]
        assert passed_options.get("decomposer") == "feature_based", (
            f"create_tasks must inject decomposer=feature_based when no "
            f"project_root is set. Options passed: {passed_options}"
        )

    async def test_create_tasks_respects_explicit_decomposer(self) -> None:
        """
        If the caller explicitly sets options.decomposer, create_tasks must
        not overwrite it — the injection only fires when decomposer is absent.
        """
        from unittest.mock import AsyncMock, MagicMock, patch

        mock_state = MagicMock()
        mock_project = MagicMock()
        mock_project.name = "TestProject"
        mock_project.provider_config = {
            "project_id": "proj-1",
            "board_id": "board-1",
            "board_name": "Main Board",
        }
        mock_state.project_registry.get_active_project = AsyncMock(
            return_value=mock_project
        )
        mock_state.project_manager.get_kanban_client = AsyncMock(
            return_value=MagicMock(get_all_tasks=AsyncMock(return_value=[]))
        )
        # Issue #1014: create_tasks names its project and opens its own board.
        mock_project.id = "proj-1"
        mock_state.project_registry.get_project = AsyncMock(return_value=mock_project)
        mock_state.project_manager.get_project_board = AsyncMock(
            return_value=(await mock_state.project_manager.get_kanban_client(), "B")
        )
        mock_state.ai_engine = MagicMock()

        with (
            patch(
                "src.integrations.nlp_tools.NaturalLanguageProjectCreator"
            ) as MockCreator,
            patch("src.marcus_mcp.tools.nlp.write_cards", AsyncMock(return_value=[])),
        ):
            mock_creator_inst = MagicMock()
            mock_creator_inst.plan = AsyncMock(return_value=Plan([{"name": "Log in"}]))
            mock_creator_inst.record_design = AsyncMock(return_value=None)
            MockCreator.return_value = mock_creator_inst

            from src.marcus_mcp.tools.nlp import create_tasks

            await create_tasks(
                project_id="proj-1",
                task_description="Add payments",
                options={
                    "decomposer": "contract_first",
                    "project_root": "/home/agent/projects/p",
                },
                state=mock_state,
            )

        passed_options = mock_creator_inst.plan.call_args.args[2]
        assert (
            passed_options.get("decomposer") == "contract_first"
        ), "Explicit decomposer must not be overwritten by create_tasks injection."
