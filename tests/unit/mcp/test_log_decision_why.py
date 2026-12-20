"""
Unit tests for keeping a decision's reason whole (#1111).

``log_decision`` takes one sentence and the kernel splits it into what and
why. It used to cut the sentence at its first period and look for "because"
only before it, so "Hold the ridge because enemy density is 1.37 per km."
lost everything after "1", and a period before "because" lost the reason
entirely. The sentence is now split at the first " because " anywhere in it,
and an agent may pass its reason directly as ``why``.
"""

from typing import Any, Dict, Optional

import pytest

from src.marcus_mcp.tools.context import parse_decision
from tests.unit.mcp.test_log_decision_subject import _state

pytestmark = pytest.mark.unit


class TestParseDecision:
    """Test suite for splitting a decision sentence into what, why and impact."""

    def test_a_period_inside_the_reason_does_not_cut_it(self) -> None:
        """A decimal number in the reason stays in the reason."""
        what, why, _ = parse_decision(
            "Hold the ridge because enemy density is 1.37 per km."
        )
        assert (what, why) == ("Hold the ridge", "enemy density is 1.37 per km")

    def test_a_period_before_because_does_not_lose_the_reason(self) -> None:
        """A sentence before the decision does not hide the reason."""
        what, why, _ = parse_decision(
            "Status: wood is low. Collect more because the base needs walls."
        )
        assert (what, why) == (
            "Status: wood is low. Collect more",
            "the base needs walls",
        )

    def test_the_documented_form_still_parses_as_before(self) -> None:
        """'I chose X because Y. This affects Z.' parses as it always did."""
        assert parse_decision(
            "I planted saplings because the camp ran out of logs. "
            "This affects the wood supply."
        ) == (
            "I planted saplings",
            "the camp ran out of logs",
            "This affects the wood supply",
        )

    def test_a_reason_of_several_sentences_is_kept_whole(self) -> None:
        """Reasoning that runs over two sentences is all kept."""
        _, why, _ = parse_decision(
            "Retreat because the flank is open. Scouts saw two regiments."
        )
        assert why == "the flank is open. Scouts saw two regiments"

    def test_no_because_stores_no_reason_as_before(self) -> None:
        """A decision with no 'because' keeps the whole text as what."""
        assert parse_decision("Hold the ridge.") == (
            "Hold the ridge.",
            "Not specified",
            "May affect dependent tasks",
        )

    def test_because_inside_a_word_is_not_a_split(self) -> None:
        """Only the word 'because' splits; 'becausewise' does not."""
        what, why, _ = parse_decision("Hold becausewise.")
        assert (what, why) == ("Hold becausewise.", "Not specified")


async def _log(**extra: Any) -> Dict[str, Any]:
    from unittest.mock import AsyncMock, patch

    from src.marcus_mcp.tools import context

    state = _state()
    with patch.object(context, "_persist_decision_to_history", AsyncMock()):
        await context.log_decision(
            agent_id="alpha", task_id="task-1", state=state, **extra
        )
    captured: Dict[str, Any] = state.captured
    return captured


class TestExplicitWhy:
    """Test suite for an agent handing its reason over directly."""

    @pytest.mark.asyncio
    async def test_an_explicit_why_is_stored_as_given(self) -> None:
        """With why, the decision text is the what and the reason is stored whole."""
        captured = await _log(
            decision="Hold the ridge.", why="Enemy density is 1.37 per km."
        )
        assert (captured["what"], captured["why"]) == (
            "Hold the ridge.",
            "Enemy density is 1.37 per km.",
        )

    @pytest.mark.asyncio
    async def test_an_explicit_why_still_splits_out_the_impact(self) -> None:
        """With why, a closing 'This affects ...' sentence is still the impact.

        The 0.4.3 baseline run (#1122) stored 15 of 21 such decisions with
        the impact sentence left at the end of what and the default impact.
        """
        captured = await _log(
            decision="I chose one storage layout. This affects every reader.",
            why="The docs disagreed.",
        )
        assert (captured["what"], captured["impact"]) == (
            "I chose one storage layout.",
            "This affects every reader",
        )

    @pytest.mark.asyncio
    async def test_an_explicit_why_without_impact_keeps_the_default(self) -> None:
        """With why and no impact sentence, what is the text and impact the default."""
        captured = await _log(decision="Hold the ridge.", why="It is high.")
        assert (captured["what"], captured["impact"]) == (
            "Hold the ridge.",
            "May affect dependent tasks",
        )

    @pytest.mark.asyncio
    async def test_a_blank_why_falls_back_to_the_sentence(self) -> None:
        """An empty why is no reason; the sentence is parsed as before."""
        captured = await _log(decision="Hold because the ridge is high.", why="  ")
        assert (captured["what"], captured["why"]) == ("Hold", "the ridge is high")


class TestEntryPoints:
    """Test suite for both transports carrying why."""

    def test_the_stdio_schema_and_dispatcher_carry_why(self) -> None:
        """The stdio schema lists why and the dispatcher forwards it."""
        import inspect

        from src.marcus_mcp import handlers

        source = inspect.getsource(handlers)
        block = source.split('name="log_decision"', 1)[1].split("types.Tool(", 1)[0]
        assert '"why": {' in block
        dispatch = source.split('elif name == "log_decision":', 1)[1].split(
            "elif name ==", 1
        )[0]
        assert 'why=arguments.get("why")' in dispatch

    @pytest.mark.asyncio
    async def test_the_fastmcp_tool_forwards_why(self) -> None:
        """The FastMCP tool passes why through to the implementation."""
        from unittest.mock import AsyncMock, patch

        from mcp.server.fastmcp import FastMCP

        from src.marcus_mcp.server import MarcusServer

        server: Any = MarcusServer.__new__(MarcusServer)
        app = FastMCP("test-marcus-agent")
        server._register_endpoint_tools(app, "agent")
        impl = AsyncMock(return_value={"success": True, "decision_id": "dec_1"})
        with patch("src.marcus_mcp.tools.context.log_decision", impl):
            await app.call_tool(
                "log_decision",
                {"agent_id": "a", "task_id": "t", "decision": "d", "why": "w"},
            )
        assert impl.await_args is not None
        sent: Optional[str] = impl.await_args.kwargs.get("why")
        assert sent == "w"
