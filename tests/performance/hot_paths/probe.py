"""
Count the work each kernel tool call does, inside a real server (issue #1030).

Run this module in place of ``src.marcus_mcp.server`` with the same
arguments. Before the server starts, it wraps a few things the kernel does
that cost time, then runs the server's own ``__main__`` unchanged:

* ``subprocess.Popen``: child processes, split into ``git`` and others;
* ``SQLiteKanban.get_all_tasks`` and ``SQLiteKanban._read_tasks``: full
  reads of the board, and cards rebuilt from their database rows;
* ``HybridDependencyInferer.infer_dependencies``, its pairwise phase, and
  ``DependencyInferer._check_pattern``: dependency inference asked for, run
  over every pair of cards, and the pattern checks that run did (one per
  ordered pair of cards per pattern, so it grows with the square of the
  board);
* ``pathlib.Path.glob`` over ``conversations_*`` and ``open`` of such a file:
  scans of the conversation logs, and log files opened;
* ``BaseEventLoop.run_in_executor``: work handed to a thread.

A count is attributed to a tool call through a context variable that
FastMCP's ``Tool.run`` sets for the call. Work started by the call, in the
same task, in a thread it hands work to, or in a task it spawns, carries the
variable; background work (the lease monitor, the heartbeat) does not, and
is never counted. Counting stops when the call returns its reply. Each call
appends one JSON line to the file named by ``HOT_PATH_RECORDS``: the tool,
its server-side seconds, and its counts.

The wrapped names are looked up when this module starts. When one is gone,
because a later step moved or renamed it, the server refuses to start and
names it, so the probe moves with the code instead of silently counting
nothing.
"""

import asyncio
import builtins
import contextvars
import fnmatch
import json
import os
import pathlib
import runpy
import subprocess  # nosec B404 - wrapped to count launches, never called here
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional

#: Environment variable naming the JSON-lines file each call is written to.
RECORDS_ENV = "HOT_PATH_RECORDS"

#: Every counter the probe keeps, in the order the report prints them.
COUNTERS = (
    "git_launches",
    "other_processes",
    "full_board_reads",
    "cards_rebuilt",
    "inference_requests",
    "pairwise_inference_runs",
    "inference_pair_checks",
    "conversation_log_scans",
    "conversation_log_files_opened",
    "thread_handoffs",
)

_LOG_PATTERN = "conversations_*.jsonl"


class CallRecord:
    """The work one tool call did, until it returned.

    Parameters
    ----------
    tool : str
        The tool's name.
    """

    def __init__(self, tool: str) -> None:
        self.tool = tool
        self.counts: Dict[str, int] = {name: 0 for name in COUNTERS}
        self.closed = False
        self._lock = threading.Lock()

    def bump(self, counter: str, amount: int = 1) -> None:
        """Add ``amount`` to ``counter`` unless the call has already returned."""
        with self._lock:
            if not self.closed:
                self.counts[counter] += amount

    def close(self) -> None:
        """Stop counting: the reply has been produced."""
        with self._lock:
            self.closed = True


_CURRENT: contextvars.ContextVar[Optional[CallRecord]] = contextvars.ContextVar(
    "hot_path_call", default=None
)


def _bump(counter: str, amount: int = 1) -> None:
    record = _CURRENT.get()
    if record is not None:
        record.bump(counter, amount)


def _program(args: Any) -> str:
    """Return the base name of the program a ``Popen`` call launches."""
    if isinstance(args, (str, bytes, os.PathLike)):
        first = os.fsdecode(args).split()[0] if os.fsdecode(args).split() else ""
    else:
        items = list(args)
        first = os.fsdecode(items[0]) if items else ""
    return os.path.basename(first)


def _resolve(owner: Any, name: str) -> Callable[..., Any]:
    """Return ``owner.name``, or stop the server naming what is missing."""
    target = getattr(owner, name, None)
    if target is None:
        raise SystemExit(
            f"hot-path probe: {getattr(owner, '__qualname__', owner)}.{name} "
            "no longer exists; move the probe in "
            "tests/performance/hot_paths/probe.py with the code (#1030)"
        )
    return target  # type: ignore[no-any-return]


def _count_async(owner: Any, name: str, counter: str) -> None:
    original = _resolve(owner, name)

    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        _bump(counter)
        return await original(*args, **kwargs)

    wrapper.__wrapped__ = original  # type: ignore[attr-defined]
    setattr(owner, name, wrapper)


def _count_results(owner: Any, name: str, counter: str) -> None:
    """Count how many items an async method returns, once it has returned.

    The cards of a read are rebuilt in a worker thread (issue #1086), where
    the record of the current call cannot be seen, so they are counted here,
    on the event loop, from what the read hands back.
    """
    original = _resolve(owner, name)

    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        result = await original(*args, **kwargs)
        _bump(counter, len(result))
        return result

    wrapper.__wrapped__ = original  # type: ignore[attr-defined]
    setattr(owner, name, wrapper)


def _count_sync(owner: Any, name: str, counter: str) -> None:
    original = _resolve(owner, name)

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        _bump(counter)
        return original(*args, **kwargs)

    wrapper.__wrapped__ = original  # type: ignore[attr-defined]
    setattr(owner, name, wrapper)


def _install_process_counter() -> None:
    original = subprocess.Popen.__init__

    def init(self: Any, args: Any, *rest: Any, **kwargs: Any) -> None:
        _bump("git_launches" if _program(args) == "git" else "other_processes")
        original(self, args, *rest, **kwargs)

    subprocess.Popen.__init__ = init  # type: ignore[method-assign]


def _install_log_counters() -> None:
    original_glob = pathlib.Path.glob

    def glob(
        self: pathlib.Path, pattern: str, *rest: Any, **kwargs: Any
    ) -> Iterator[pathlib.Path]:
        if str(pattern).startswith("conversations_"):
            _bump("conversation_log_scans")
        return original_glob(self, pattern, *rest, **kwargs)

    pathlib.Path.glob = glob  # type: ignore[method-assign,assignment]

    original_open = builtins.open

    def counting_open(file: Any, mode: str = "r", *rest: Any, **kwargs: Any) -> Any:
        if (
            isinstance(file, (str, os.PathLike))
            and "r" in mode
            and fnmatch.fnmatch(os.path.basename(os.fspath(file)), _LOG_PATTERN)
        ):
            _bump("conversation_log_files_opened")
        return original_open(file, mode, *rest, **kwargs)

    builtins.open = counting_open


def _install_handoff_counter() -> None:
    loop_class = asyncio.base_events.BaseEventLoop
    original = loop_class.run_in_executor

    def run_in_executor(self: Any, executor: Any, func: Any, *args: Any) -> Any:
        _bump("thread_handoffs")
        return original(self, executor, func, *args)

    setattr(loop_class, "run_in_executor", run_in_executor)


def _install_call_recorder(records_path: pathlib.Path) -> None:
    from mcp.server.fastmcp.tools.base import Tool

    original = _resolve(Tool, "run")
    write_lock = threading.Lock()

    async def run(
        self: Any, arguments: Dict[str, Any], *rest: Any, **kwargs: Any
    ) -> Any:
        record = CallRecord(self.name)
        token = _CURRENT.set(record)
        started = time.perf_counter()
        try:
            return await original(self, arguments, *rest, **kwargs)
        finally:
            seconds = time.perf_counter() - started
            record.close()
            _CURRENT.reset(token)
            line = json.dumps(
                {"tool": record.tool, "seconds": seconds, "counts": record.counts}
            )
            with write_lock, records_path.open("a", encoding="utf-8") as out:
                out.write(line + "\n")

    Tool.run = run  # type: ignore[method-assign]


def install(records_path: pathlib.Path) -> None:
    """Wrap every counted operation and the tool runner.

    Parameters
    ----------
    records_path : pathlib.Path
        The JSON-lines file each finished call is appended to.
    """
    from src.integrations.providers.sqlite_kanban import SQLiteKanban
    from src.intelligence.dependency_inferer import DependencyInferer
    from src.intelligence.dependency_inferer_hybrid import HybridDependencyInferer

    _install_process_counter()
    _count_async(SQLiteKanban, "get_all_tasks", "full_board_reads")
    _count_results(SQLiteKanban, "_read_tasks", "cards_rebuilt")
    _count_async(HybridDependencyInferer, "infer_dependencies", "inference_requests")
    _count_sync(
        HybridDependencyInferer, "_pattern_dependencies_sync", "pairwise_inference_runs"
    )
    _count_sync(DependencyInferer, "_check_pattern", "inference_pair_checks")
    _install_log_counters()
    _install_handoff_counter()
    _install_call_recorder(records_path)


def main(argv: Optional[List[str]] = None) -> None:
    """Install the probe, then run the kernel server's ``__main__``."""
    records = os.environ.get(RECORDS_ENV)
    if not records:
        raise SystemExit(f"hot-path probe: set {RECORDS_ENV} to a file path")
    install(pathlib.Path(records))
    runpy.run_module("src.marcus_mcp.server", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
