"""
Unit tests: a model call does not stop the server answering anyone else (#1131).

``AIAnalysisEngine._call_claude`` is how Marcus asks the model for a card's
instructions and for dependency checks while handing out a card. It used the
synchronous Anthropic client inside ``async`` code, so for the length of the
call (5 to 16 seconds with a real model) the server's event loop stopped: a
client opening a new connection in that time waited for the whole call. The
release 0.4.3 baseline run lost 2 of 292 worker cost reports this way, because
the launcher opens a new connection per report and gives up after 10 seconds.

These tests check that the engine builds the SDK's asynchronous client and
that other work on the same event loop keeps running while a call is out.
"""

import asyncio
from typing import Any, List
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.integrations.ai_analysis_engine import AIAnalysisEngine

pytestmark = pytest.mark.unit


def _engine_with_key() -> AIAnalysisEngine:
    """Build an engine whose configuration enables the model with a key.

    Returns
    -------
    AIAnalysisEngine
        The engine, built with the Anthropic client classes patched so that
        nothing is constructed for real.
    """
    settings = Mock(enabled=True, anthropic_api_key="test-key", model="m")
    config = Mock(ai=settings, source_path=None)
    with patch("src.config.marcus_config.get_config", return_value=config):
        return AIAnalysisEngine()


class TestTheEngineUsesTheAsyncClient:
    """Test suite for which Anthropic client the engine builds."""

    def test_an_enabled_engine_builds_the_async_client(self) -> None:
        """With the model on and a key, the client is ``AsyncAnthropic``."""
        with (
            patch("anthropic.AsyncAnthropic") as async_client,
            patch("anthropic.Anthropic") as sync_client,
        ):
            engine = _engine_with_key()

        assert (engine.client is async_client.return_value, sync_client.called) == (
            True,
            False,
        )


class TestOtherWorkRunsDuringACall:
    """Test suite for the event loop staying free while the model answers."""

    @pytest.mark.asyncio
    async def test_the_loop_runs_other_tasks_while_a_call_is_out(self) -> None:
        """A ticker on the same loop keeps ticking during a slow model call."""
        engine = AIAnalysisEngine.__new__(AIAnalysisEngine)
        engine.model = "m"

        async def slow_create(**_: Any) -> Any:
            await asyncio.sleep(0.2)
            return Mock(content=[Mock(text="ok")])

        engine.client = Mock()
        engine.client.messages.create = AsyncMock(side_effect=slow_create)
        ticks: List[int] = []

        async def ticker() -> None:
            for n in range(100):
                ticks.append(n)
                await asyncio.sleep(0.01)

        tick_task = asyncio.create_task(ticker())
        await engine._call_claude("prompt")
        tick_task.cancel()

        assert len(ticks) >= 5
