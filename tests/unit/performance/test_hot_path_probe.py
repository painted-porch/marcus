"""
Unit tests for the hot-path probe (issue #1030).

The probe counts a tool call's work inside a real server. These tests pin
the parts that decide what a count means: work is attributed to the call
whose context it runs in, including a thread the call hands work to;
background work with no call is never counted; a call stops counting once
it has replied; and a probed name that a later change moved stops the
server instead of counting nothing.
"""

import asyncio
from typing import Any

import pytest

from tests.performance.hot_paths import probe

pytestmark = pytest.mark.unit


class _Board:
    """A stand-in with one async and one sync method to wrap."""

    async def read(self) -> str:
        return "cards"

    def check(self, pair: Any) -> bool:
        return True


class TestCallRecord:
    """A record counts until its call has replied."""

    def test_bump_counts_while_the_call_is_open(self) -> None:
        """Work done before the reply is counted."""
        record = probe.CallRecord("request_next_task")

        record.bump("git_launches")

        assert record.counts["git_launches"] == 1

    def test_bump_ignores_work_after_the_reply(self) -> None:
        """Work a call leaves running after it replies is not its cost."""
        record = probe.CallRecord("request_next_task")
        record.close()

        record.bump("git_launches")

        assert record.counts["git_launches"] == 0


class TestAttribution:
    """Counts go to the call whose context the work runs in."""

    def test_work_outside_any_call_is_not_counted(self) -> None:
        """Background work (the lease monitor) has no call to charge."""
        record = probe.CallRecord("ping")

        probe._bump("git_launches")

        assert record.counts["git_launches"] == 0

    @pytest.mark.asyncio
    async def test_work_handed_to_a_thread_is_charged_to_the_call(self) -> None:
        """asyncio.to_thread carries the call's context into the worker."""
        record = probe.CallRecord("report_task_progress")
        token = probe._CURRENT.set(record)
        try:
            await asyncio.to_thread(probe._bump, "git_launches")
        finally:
            probe._CURRENT.reset(token)

        assert record.counts["git_launches"] == 1


class TestWrappers:
    """Wrapped methods count and still behave as before."""

    @pytest.mark.asyncio
    async def test_async_wrapper_counts_and_returns_the_result(self) -> None:
        """A full board read is counted and its cards still come back."""

        class Board(_Board):
            pass

        probe._count_async(Board, "read", "full_board_reads")
        record = probe.CallRecord("request_next_task")
        token = probe._CURRENT.set(record)
        try:
            result = await Board().read()
        finally:
            probe._CURRENT.reset(token)

        assert (result, record.counts["full_board_reads"]) == ("cards", 1)

    def test_sync_wrapper_counts_and_returns_the_result(self) -> None:
        """A pattern check is counted and its answer still comes back."""

        class Board(_Board):
            pass

        probe._count_sync(Board, "check", "inference_pair_checks")
        record = probe.CallRecord("request_next_task")
        token = probe._CURRENT.set(record)
        try:
            result = Board().check(("a", "b"))
        finally:
            probe._CURRENT.reset(token)

        assert (result, record.counts["inference_pair_checks"]) == (True, 1)

    def test_a_moved_name_stops_the_probe_and_names_it(self) -> None:
        """A refactor that renames a probed method must move the probe too."""
        with pytest.raises(SystemExit, match="_Board.hydrate no longer exists"):
            probe._count_async(_Board, "hydrate", "cards_rebuilt")


class TestProgram:
    """A child process is recognised as git however it is launched."""

    @pytest.mark.parametrize(
        "args",
        [["git", "status"], ["/usr/bin/git", "log"], "git rev-parse HEAD"],
    )
    def test_program_recognises_git(self, args: Any) -> None:
        """An argv list, a full path and a shell string all name git."""
        assert probe._program(args) == "git"

    def test_program_names_another_program(self) -> None:
        """Anything else is an other process."""
        assert probe._program(["python", "-V"]) == "python"
