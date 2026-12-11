#!/usr/bin/env python3
"""
Run the system-of-record rehearsal end to end against this checkout (#1071).

``rehearse_system_of_record.py`` has two halves: ``seed`` writes a four-card
case straight onto a SQLite board, and ``drive`` works those cards through a
running kernel. This script joins them the way the release checklist does
(``docs/program/RELEASE-CHECKLIST.md``, line 3). It seeds a fresh data
directory, starts a real kernel server from this checkout with the model off,
registers the seeded board over MCP with ``add_project``, runs ``drive`` and
ends with one verdict line. Nothing is spent.

Usage::

    python dev-tools/experiments/runners/check_system_of_record.py [--workdir DIR]

Run it under an interpreter that holds the kernel's dependencies; the kernel
code comes from the checkout this file is in. Exit status 0 and
``verdict: PASS`` only when the board registered, every check passed and the
server's log names no model provider.
"""

import argparse
import asyncio
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[3]
for _entry in (str(REPO_ROOT), str(Path(__file__).resolve().parents[1])):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

PROJECT_ID = "sor-rehearsal"


def count_checks(output: str) -> Tuple[int, int]:
    """Count the PASS and FAIL lines ``drive`` printed.

    Parameters
    ----------
    output : str
        Everything ``drive`` wrote to standard output.

    Returns
    -------
    Tuple[int, int]
        How many checks passed and how many failed.
    """
    words = [line.split(None, 1)[0] for line in output.splitlines() if line.strip()]
    return words.count("PASS"), words.count("FAIL")


def verdict(
    registered: bool, drive_exit: int, model_calls: int, passed: int, failed: int
) -> Tuple[bool, str]:
    """Decide the rehearsal's single verdict line.

    Parameters
    ----------
    registered : bool
        Whether ``add_project`` accepted the seeded board.
    drive_exit : int
        What ``drive`` returned; 0 when every check passed.
    model_calls : int
        Lines of the server's log that name a model provider.
    passed : int
        Checks that passed.
    failed : int
        Checks that failed.

    Returns
    -------
    Tuple[bool, str]
        Whether the rehearsal passed, and the line to print.
    """
    problems = []
    if not registered:
        problems.append("the board was not registered")
    if failed or drive_exit != 0:
        problems.append(f"{failed} checks failed (drive exit {drive_exit})")
    if passed == 0:
        problems.append("no check ran")
    if model_calls:
        problems.append(f"{model_calls} model calls")
    if problems:
        return False, f"verdict: FAIL ({'; '.join(problems)})"
    total = passed + failed
    return True, f"verdict: PASS ({passed} of {total} checks, 0 model calls)"


def run(workdir: Path) -> int:
    """Seed, serve, register, drive and print the verdict.

    Parameters
    ----------
    workdir : Path
        A directory for the server's config, data and log. A new
        subdirectory is made in it, so repeated runs never share state.

    Returns
    -------
    int
        0 when the rehearsal passed, 1 otherwise.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="sor-", dir=str(workdir)))
    data_dir = run_dir / "data"
    data_dir.mkdir()
    # ``seed`` registers the board in the registry under MARCUS_DATA_DIR, and
    # the server started below must read the same one.
    os.environ["MARCUS_DATA_DIR"] = str(data_dir)

    from runners import rehearse_system_of_record as sor

    from tests.contract.server import KernelServer, McpCaller

    db_path = data_dir / "sor" / "kanban.db"
    db_path.parent.mkdir()
    asyncio.run(sor.seed(str(db_path), PROJECT_ID))

    server = KernelServer(run_dir)
    server.start()
    captured = io.StringIO()
    try:
        caller = McpCaller(server.url)
        caller.open()
        try:
            reply = caller.call(
                "add_project",
                {
                    "name": "SOR Rehearsal",
                    "provider": "sqlite",
                    "config": {"project_id": PROJECT_ID, "db_path": str(db_path)},
                },
            )
        finally:
            caller.close()
        registered = isinstance(reply, dict) and reply.get("success") is True
        with contextlib.redirect_stdout(captured):
            drive_exit = asyncio.run(sor.drive(server.url, str(db_path), PROJECT_ID))
    finally:
        server.stop()

    output = captured.getvalue()
    print(output, end="")
    passed, failed = count_checks(output)
    ok, line = verdict(registered, drive_exit, server.model_calls(), passed, failed)
    print(f"server log: {server.log_path}")
    print(line)
    return 0 if ok else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse the command line and run the rehearsal.

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        The arguments; ``sys.argv`` when None.

    Returns
    -------
    int
        The process's exit status.
    """
    parser = argparse.ArgumentParser(prog="check_system_of_record")
    parser.add_argument(
        "--workdir",
        default=None,
        help="where the run's folder is made (default: the system temp folder)",
    )
    args = parser.parse_args(argv)
    workdir = Path(args.workdir) if args.workdir else Path(tempfile.gettempdir())
    return run(workdir.resolve())


if __name__ == "__main__":
    sys.exit(main())
