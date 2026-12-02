"""
Unit tests for the process guard.

A unit test that starts a real process (``git``, ``bash``, a shell) is an
integration test by this repository's rules, and 81 such tests had collected
under ``tests/unit/`` by 2026-11-30 (#1020). The guard refuses a process start
while it is armed for a unit test and remembers the attempt, so a start that
the code under test catches and logs still fails the test.

These tests drive a fresh guard against fake callables; nothing here starts a
process.
"""

from typing import Any, List

import pytest

from tests.utils.process_guard import ProcessGuard, ProcessStartedInUnitTest

pytestmark = pytest.mark.unit


class _FakeStart:
    """Stand-in for ``Popen.__init__``: records each command it is given."""

    def __init__(self) -> None:
        self.started: List[Any] = []

    def __call__(self, command: Any, *args: Any, **kwargs: Any) -> str:
        self.started.append(command)
        return "started"


class TestProcessGuard:
    """Test suite for ProcessGuard."""

    def test_disarmed_guard_lets_the_process_start(self) -> None:
        """Outside a unit test the wrapped call runs unchanged."""
        # Arrange
        fake = _FakeStart()
        start = ProcessGuard().wrap(fake)

        # Act
        result = start(["git", "status"])

        # Assert
        assert (result, fake.started) == ("started", [["git", "status"]])

    def test_armed_guard_refuses_the_start(self) -> None:
        """Inside a unit test the wrapped call raises and never runs."""
        # Arrange
        fake = _FakeStart()
        guard = ProcessGuard()
        start = guard.wrap(fake)
        guard.arm("tests/unit/test_x.py::test_y")

        # Act
        with pytest.raises(ProcessStartedInUnitTest):
            start(["git", "status"])

        # Assert
        assert fake.started == []

    def test_refusal_names_the_command_and_the_way_out(self) -> None:
        """The message says what was started and where such a test belongs."""
        # Arrange
        guard = ProcessGuard()
        start = guard.wrap(_FakeStart())
        guard.arm("tests/unit/test_x.py::test_y")

        # Act
        with pytest.raises(ProcessStartedInUnitTest) as caught:
            start(["git", "commit", "-m", "x"], cwd="/work")

        # Assert
        message = str(caught.value)
        assert all(
            part in message
            for part in (
                "git commit -m x",
                "tests/integration/local_processes/",
                "allows_subprocess",
            )
        )

    def test_a_swallowed_refusal_is_still_reported(self) -> None:
        """Code that catches the refusal cannot hide the attempt."""
        # Arrange
        guard = ProcessGuard()
        start = guard.wrap(_FakeStart())
        guard.arm("tests/unit/test_x.py::test_y")
        try:
            start("bash -c true")
        except ProcessStartedInUnitTest:
            pass  # what code under test that logs and carries on does

        # Act
        unreported = guard.take_unreported()

        # Assert
        assert unreported == ["bash -c true"]

    def test_each_attempt_is_reported_once(self) -> None:
        """A second look after a report finds nothing new."""
        # Arrange
        guard = ProcessGuard()
        start = guard.wrap(_FakeStart())
        guard.arm("tests/unit/test_x.py::test_y")
        with pytest.raises(ProcessStartedInUnitTest):
            start(["true"])
        guard.take_unreported()

        # Act
        again = guard.take_unreported()

        # Assert
        assert again == []

    def test_disarm_forgets_attempts_and_lets_starts_through(self) -> None:
        """After the test ends, the next (non-unit) test starts with a clean slate."""
        # Arrange
        fake = _FakeStart()
        guard = ProcessGuard()
        start = guard.wrap(fake)
        guard.arm("tests/unit/test_x.py::test_y")
        with pytest.raises(ProcessStartedInUnitTest):
            start(["true"])

        # Act
        guard.disarm()
        start(["true"])

        # Assert
        assert (guard.take_unreported(), fake.started) == ([], [["true"]])

    def test_wrap_method_takes_the_command_after_self(self) -> None:
        """``Popen.__init__(self, args, ...)``: the command is the second argument."""
        # Arrange
        seen: List[Any] = []

        def init(instance: Any, command: Any, **kwargs: Any) -> None:
            seen.append((instance, command))

        guard = ProcessGuard()
        guarded = guard.wrap_method(init)
        guard.arm("tests/unit/test_x.py::test_y")

        # Act
        with pytest.raises(ProcessStartedInUnitTest):
            guarded("popen-self", ["git", "log"], cwd="/work")

        # Assert
        assert (seen, guard.take_unreported()) == ([], ["git log"])

    def test_wrap_method_passes_a_keyword_command_through_when_disarmed(
        self,
    ) -> None:
        """``Popen(args=[...])`` is valid; the disarmed wrapper must accept it."""
        # Arrange
        seen: List[Any] = []

        def init(instance: Any, args: Any, **kwargs: Any) -> None:
            seen.append(args)

        guarded = ProcessGuard().wrap_method(init, keyword="args")

        # Act
        guarded("popen-self", args=["git", "log"], cwd="/work")

        # Assert
        assert seen == [["git", "log"]]

    def test_wrap_method_refuses_and_records_a_keyword_command(self) -> None:
        """An armed guard sees ``Popen(args=[...])`` too, so it cannot slip past."""
        # Arrange
        seen: List[Any] = []

        def init(instance: Any, args: Any, **kwargs: Any) -> None:
            seen.append(args)

        guard = ProcessGuard()
        guarded = guard.wrap_method(init, keyword="args")
        guard.arm("tests/unit/test_x.py::test_y")

        # Act
        with pytest.raises(ProcessStartedInUnitTest):
            guarded("popen-self", args=["git", "log"])

        # Assert
        assert (seen, guard.take_unreported()) == ([], ["git log"])

    def test_wrap_refuses_and_records_a_keyword_command(self) -> None:
        """``os.system(command=...)`` is seen as well as the positional form."""
        # Arrange
        fake = _FakeStart()
        guard = ProcessGuard()
        start = guard.wrap(fake, keyword="command")
        guard.arm("tests/unit/test_x.py::test_y")

        # Act
        with pytest.raises(ProcessStartedInUnitTest):
            start(command="echo hi")

        # Assert
        assert (fake.started, guard.take_unreported()) == ([], ["echo hi"])

    def test_long_commands_are_shortened_in_the_message(self) -> None:
        """A huge command line is cut so the failure stays readable."""
        # Arrange
        guard = ProcessGuard()
        start = guard.wrap(_FakeStart())
        guard.arm("tests/unit/test_x.py::test_y")

        # Act
        with pytest.raises(ProcessStartedInUnitTest):
            start(["echo", "x" * 500])

        # Assert
        assert len(guard.take_unreported()[0]) <= 120
