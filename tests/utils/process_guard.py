"""
Refuse real process starts inside unit tests.

A unit test in this repository mocks every external dependency (``CLAUDE.md``,
"Test Writing Rules"). A test that starts ``git``, ``bash`` or a shell is an
integration test. The ones that need only local programs live in
``tests/integration/local_processes/``, where the pull-request job
``Internal Integration Tests`` still runs them. By 2026-11-30, 81 such tests
had collected under ``tests/unit/``; 30 of them took 71 of the unit suite's
132 seconds (#1020).

``tests/conftest.py`` installs one :class:`ProcessGuard` over
``subprocess.Popen`` (which ``subprocess.run`` and asyncio's subprocess
functions go through) and ``os.system``, and arms it for each unit test.
"""

from __future__ import annotations

import functools
from typing import Any, Callable, List, Optional

_MAX_COMMAND_CHARS = 120


class ProcessStartedInUnitTest(RuntimeError):
    """Raised when a unit test starts a real process."""


def describe_command(command: Any) -> str:
    """Return a short, readable form of a process command.

    Parameters
    ----------
    command : Any
        What was passed as the command: a list of arguments or a string.

    Returns
    -------
    str
        The command on one line, at most 120 characters.
    """
    if isinstance(command, (list, tuple)):
        text = " ".join(str(part) for part in command)
    else:
        text = str(command)
    if len(text) > _MAX_COMMAND_CHARS:
        text = text[: _MAX_COMMAND_CHARS - 3] + "..."
    return text


def refusal_message(test_id: str, commands: List[str]) -> str:
    """Explain a refused process start and where such a test belongs.

    Parameters
    ----------
    test_id : str
        The pytest node id of the unit test.
    commands : List[str]
        The commands it tried to start.

    Returns
    -------
    str
        The message for the failure.
    """
    listing = "\n".join(f"  {command}" for command in commands)
    return (
        f"Unit test {test_id} started a real process:\n{listing}\n"
        "Unit tests mock process boundaries. Mock the call, or move the test "
        "to tests/integration/local_processes/ at the same relative path, "
        "marked integration and internal (#1020). A third-party library that "
        "starts a process on its own may opt in with "
        "@pytest.mark.allows_subprocess(reason=...)."
    )


class ProcessGuard:
    """Refuse process starts while armed, and remember every attempt.

    Code under test often catches a failed ``git`` call, logs it and carries
    on, so raising alone would let the test pass. The guard records each
    attempt; the test harness asks for unreported attempts after each test
    phase and fails the test if there are any.
    """

    def __init__(self) -> None:
        self._test_id: Optional[str] = None
        self._attempts: List[str] = []
        self._reported = 0

    @property
    def armed_for(self) -> Optional[str]:
        """The node id of the unit test the guard is armed for, if any."""
        return self._test_id

    def arm(self, test_id: str) -> None:
        """Refuse process starts until :meth:`disarm`.

        Parameters
        ----------
        test_id : str
            The pytest node id of the unit test about to run.
        """
        self._test_id = test_id
        self._attempts = []
        self._reported = 0

    def disarm(self) -> None:
        """Allow process starts again and forget recorded attempts."""
        self._test_id = None
        self._attempts = []
        self._reported = 0

    def take_unreported(self) -> List[str]:
        """Return attempts not yet reported, and mark them reported.

        Returns
        -------
        List[str]
            The short forms of the commands.
        """
        new = self._attempts[self._reported :]
        self._reported = len(self._attempts)
        return new

    def check(self, command: Any) -> None:
        """Refuse ``command`` if the guard is armed.

        Parameters
        ----------
        command : Any
            The command about to be started.

        Raises
        ------
        ProcessStartedInUnitTest
            If the guard is armed.
        """
        if self._test_id is None:
            return
        described = describe_command(command)
        self._attempts.append(described)
        raise ProcessStartedInUnitTest(refusal_message(self._test_id, [described]))

    def wrap(
        self, start: Callable[..., Any], keyword: str = "command"
    ) -> Callable[..., Any]:
        """Return ``start`` guarded: checked before it runs.

        Every argument is passed through unchanged. The command is read
        from the first positional argument, or from ``keyword`` when it is
        passed by name, as in ``os.system(command=...)``.

        Parameters
        ----------
        start : Callable[..., Any]
            A function whose first parameter is the command.
        keyword : str
            That parameter's name.

        Returns
        -------
        Callable[..., Any]
            The guarded function.
        """

        @functools.wraps(start)
        def guarded(*args: Any, **kwargs: Any) -> Any:
            self.check(args[0] if args else kwargs.get(keyword))
            return start(*args, **kwargs)

        return guarded

    def wrap_method(
        self, start: Callable[..., Any], keyword: str = "args"
    ) -> Callable[..., Any]:
        """Return the method ``start`` guarded: checked before it runs.

        Every argument is passed through unchanged, so ``Popen(args=[...])``
        works as it does without the guard (Codex P2 on PR #1021). The
        command is read from the first argument after ``self``, or from
        ``keyword`` when it is passed by name.

        Parameters
        ----------
        start : Callable[..., Any]
            A method whose first parameter after ``self`` is the command,
            such as ``subprocess.Popen.__init__``.
        keyword : str
            That parameter's name; ``args`` for ``Popen``.

        Returns
        -------
        Callable[..., Any]
            The guarded method.
        """

        @functools.wraps(start)
        def guarded(*args: Any, **kwargs: Any) -> Any:
            self.check(args[1] if len(args) > 1 else kwargs.get(keyword))
            return start(*args, **kwargs)

        return guarded
