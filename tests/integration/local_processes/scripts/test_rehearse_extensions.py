"""
Tests of scripts/rehearse_extensions.py that start real processes (#1071).

A unit test may not start a process, so the tests of ``run_process``, the one
function of the tool that does, live here, where the pull-request job
``Internal Integration Tests`` runs them (#1020). Everything the tool decides
is tested in ``tests/unit/scripts/test_rehearse_extensions.py``.

A rehearsal starts a kernel server. Whatever happens to the rehearsal, that
server must be gone when ``run_process`` returns, or it holds its port and its
checkout while the next rehearsal starts.
"""

import importlib.util
import os
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.internal]

_TOOL_PATH = Path(__file__).resolve().parents[4] / "scripts" / "rehearse_extensions.py"


def _load_tool() -> ModuleType:
    """Import the script by path; ``scripts/`` is not a package."""
    spec = importlib.util.spec_from_file_location("rehearse_extensions", _TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["rehearse_extensions"] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()

#: A child that outlives its parent: its output goes nowhere, and it writes
#: its process id to the file named on its command line.
_CHILD = """
import os, signal, sys, time
{ignore}
open(sys.argv[1], "w").write(str(os.getpid()))
time.sleep(120)
"""

#: A parent that starts the child with its output redirected, waits until the
#: child has written its id, then sleeps or exits.
_PARENT = """
import subprocess, sys, time
subprocess.Popen(
    [sys.executable, "-c", sys.argv[1], sys.argv[2]],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
while not open(sys.argv[2]).read():
    time.sleep(0.05)
print("child started", flush=True)
{then}
"""


def _alive(pid: int) -> bool:
    """Report whether a process still exists."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _gone_within(pid: int, seconds: float) -> bool:
    """Wait for a process to disappear."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


@pytest.fixture
def pid_file(tmp_path: Path) -> Path:
    """Create the empty file a child writes its process id to."""
    path = tmp_path / "child.pid"
    path.write_text("")
    return path


class TestRunProcess:
    """What is left behind when a rehearsal command ends."""

    def test_output_and_exit_status_of_a_command_are_returned(
        self, tmp_path: Path
    ) -> None:
        """The ordinary case: the command's own status and what it printed."""
        done = tool.run_process(
            [sys.executable, "-c", "print('hello'); raise SystemExit(3)"],
            tmp_path,
            dict(os.environ),
            30,
        )
        assert done == tool.Completed(3, "hello\n")

    def test_command_that_cannot_start_is_reported_not_raised(
        self, tmp_path: Path
    ) -> None:
        """A missing program is a failed rehearsal, not a crash of the run."""
        done = tool.run_process(["/no/such/program"], tmp_path, {}, 30)
        assert done.code == 127

    def test_timed_out_command_is_reported_as_status_124(
        self, tmp_path: Path, pid_file: Path
    ) -> None:
        """A command stopped for running too long is told apart from a failure."""
        child = _CHILD.format(ignore="")
        parent = _PARENT.format(then="time.sleep(120)")
        done = tool.run_process(
            [sys.executable, "-c", parent, child, str(pid_file)],
            tmp_path,
            dict(os.environ),
            2,
            grace=1.0,
        )
        assert done.code == 124

    def test_timed_out_command_leaves_no_child_that_ignores_the_stop_signal(
        self, tmp_path: Path, pid_file: Path
    ) -> None:
        """The parent obeys the stop signal; its child ignores it and must go too."""
        child = _CHILD.format(ignore="signal.signal(signal.SIGTERM, signal.SIG_IGN)")
        parent = _PARENT.format(then="time.sleep(120)")
        tool.run_process(
            [sys.executable, "-c", parent, child, str(pid_file)],
            tmp_path,
            dict(os.environ),
            2,
            grace=1.0,
        )
        assert _gone_within(int(pid_file.read_text()), 3.0)

    def test_command_that_exits_leaves_no_child_running(
        self, tmp_path: Path, pid_file: Path
    ) -> None:
        """A script that forgot to stop its server does not hold the next one's port."""
        child = _CHILD.format(ignore="")
        parent = _PARENT.format(then="raise SystemExit(0)")
        tool.run_process(
            [sys.executable, "-c", parent, child, str(pid_file)],
            tmp_path,
            dict(os.environ),
            30,
            grace=1.0,
        )
        assert _gone_within(int(pid_file.read_text()), 3.0)

    def test_command_that_left_a_child_running_keeps_its_own_exit_status(
        self, tmp_path: Path, pid_file: Path
    ) -> None:
        """Stopping what a command left behind does not change how it ended."""
        child = _CHILD.format(ignore="")
        parent = _PARENT.format(then="raise SystemExit(0)")
        done = tool.run_process(
            [sys.executable, "-c", parent, child, str(pid_file)],
            tmp_path,
            dict(os.environ),
            30,
            grace=1.0,
        )
        assert (done.code, done.output.splitlines()[0]) == (0, "child started")
