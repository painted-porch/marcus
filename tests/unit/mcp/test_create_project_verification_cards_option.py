"""
Unit tests: ``create_project`` checks ``options.verification_cards`` (issue #966).

The option is off by default. When it is on, the decomposer writes a verify
card after every builder's card, so the project must declare the four
software card types; they are merged into ``options.task_type_registrations``
before the project record is written. A malformed option is refused before
any state is touched; the option on a seeded board was refused too before
contract 2.12.0 (#1150).
"""

from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from unittest.mock import MagicMock, patch

import pytest

from src.marcus_mcp.tools.nlp import _apply_verification_cards_option

pytestmark = pytest.mark.unit

ON = {"commands": ["pytest -q"]}


def _state() -> MagicMock:
    state = MagicMock()
    state.kanban_client = MagicMock()
    state.log_event = MagicMock()
    state.events = None
    return state


def _reached_pipeline(state: MagicMock) -> bool:
    return any(
        call.args and call.args[0] == "create_project_calling"
        for call in state.log_event.call_args_list
    )


async def _call(
    options: Dict[str, Any], name: str, tmp_path: Path
) -> Tuple[Dict[str, Any], MagicMock]:
    from src.marcus_mcp.tools import nlp as nlp_module

    state = _state()
    options = {
        "provider": "sqlite",
        "project_root": str(tmp_path / "impl"),
        "tasks": [{"name": "A card"}],
        **options,
    }
    dedup_key = f"{name}:Build a tiny thing"
    nlp_module._recent_create_project_calls.pop(dedup_key, None)
    fake_config = MagicMock()
    fake_config.kanban.provider = "sqlite"
    try:
        with (
            patch("src.config.marcus_config.get_config", return_value=fake_config),
            patch(
                "src.integrations.kanban_factory.KanbanFactory.create",
                side_effect=RuntimeError("stop before any provider work"),
            ),
        ):
            result = await nlp_module.create_project(
                description="Build a tiny thing",
                project_name=name,
                options=options,
                state=state,
            )
    finally:
        nlp_module._recent_create_project_calls.pop(dedup_key, None)
    return result, state


class TestAtTheDoor:
    """Refusals arrive before any work; a valid option reaches the pipeline."""

    @pytest.mark.asyncio
    async def test_a_malformed_option_is_refused_before_any_work(
        self, tmp_path: Path
    ) -> None:
        """``true`` alone has no commands to run."""
        result, state = await _call({"verification_cards": True}, "vc-bad", tmp_path)

        assert (
            result.get("error_code"),
            "commands" in result.get("error", ""),
            _reached_pipeline(state),
        ) == ("verification_cards_invalid", True, False)

    @pytest.mark.asyncio
    async def test_the_option_on_a_seeded_board_reaches_the_pipeline(
        self, tmp_path: Path
    ) -> None:
        """From contract 2.12.0 (#1150) a seeded board gets its checks too."""
        result, state = await _call(
            {
                "verification_cards": ON,
                "tasks": [{"id": "a", "name": "A card"}],
            },
            "vc-seeded",
            tmp_path,
        )

        assert (result.get("error_code"), _reached_pipeline(state)) == (None, True)

    @pytest.mark.asyncio
    async def test_a_valid_option_reaches_the_pipeline(self, tmp_path: Path) -> None:
        """Nothing is refused; the call goes on to create the project."""
        result, state = await _call({"verification_cards": ON}, "vc-good", tmp_path)

        assert (result.get("error_code"), _reached_pipeline(state)) == (None, True)


def _apply(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    rejection, applied = _apply_verification_cards_option(options, "p")
    assert rejection is None and applied is not None
    return applied


class TestTheDeclaration:
    """The four types join the declaration stamped on the project record."""

    def test_the_software_types_are_declared(self) -> None:
        """The builders' types, a check for each, and the kernel's own card (#969)."""
        declared = _apply({"verification_cards": ON})["task_type_registrations"]

        assert sorted(declared) == [
            "design",
            "documentation",
            "implement",
            "integration",
            "reconciliation",
            "verify",
            "verify-design",
            "verify-documentation",
            "verify-product",
        ]

    def test_a_type_the_caller_declared_wins(self) -> None:
        """The caller's own declaration of a type is kept as it is."""
        mine = {"implement": {"evidence_schema": {"required": ["commit"]}}}

        declared = _apply({"verification_cards": ON, "task_type_registrations": mine})[
            "task_type_registrations"
        ]

        assert declared["implement"] == mine["implement"]

    def test_the_callers_options_are_not_edited(self) -> None:
        """A new options object is returned; the caller's is left alone."""
        options: Dict[str, Any] = {"verification_cards": ON}

        _apply(options)

        assert "task_type_registrations" not in options

    @pytest.mark.parametrize("options", [None, {}, {"verification_cards": False}])
    def test_off_changes_nothing(self, options: Optional[Dict[str, Any]]) -> None:
        """No option, or the option off: the same options come back."""
        rejection, applied = _apply_verification_cards_option(options, "p")

        assert (rejection, applied) == (None, options)
