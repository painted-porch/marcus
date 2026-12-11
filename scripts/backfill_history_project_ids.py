#!/usr/bin/env python3
"""
Stamp old history rows with their project, once (issue #1028).

A read of a project's decisions, marks or artifacts finds its rows by the
``project_id`` stamped on each one. Every row a current kernel writes carries
that stamp. Rows written before the stamp existed carry none, and until issue
#1028 every read made up for that by re-reading every conversation log to
learn which tasks belong to the project, which made each read slower with
every line a run logged.

This script does that work one time instead. It reads the conversation logs,
learns which project each task belongs to, and stamps the unstamped rows of
those tasks. After it has run, old projects' history loads by stamp like
everyone else's.

It is careful in three ways:

- it changes nothing unless ``--apply`` is given, and prints what it would do;
- it never rewrites a stamp that is already there;
- it leaves a row alone when the logs name its task under more than one
  project, because simple task ids repeat across boards and a guess would put
  the row in the wrong project for good.

With ``--apply`` it first copies the database beside itself and prints where.

Usage
-----
Look, without changing anything::

    python scripts/backfill_history_project_ids.py \
        --db <data dir>/marcus.db --logs <data dir>/logs/conversations

Then write::

    python scripts/backfill_history_project_ids.py \
        --db <data dir>/marcus.db --logs <data dir>/logs/conversations --apply

``--logs`` may be given more than once. A run made by a kernel older than
contract 2.1.0 kept its conversation logs in the code checkout, under
``<checkout>/logs/conversations``; name that folder too.

Exit status: 0 when it finished, 2 when the database was not found.
"""

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple

#: The collections that hold project history.
COLLECTIONS = ("decisions", "artifacts")


@dataclass
class Plan:
    """What one run would do.

    Parameters
    ----------
    stamp : List[Tuple[str, str, str]]
        ``(collection, key, project_id)`` for each row to stamp.
    ambiguous : int
        Unstamped rows whose task the logs name under more than one project.
    stamped_otherwise : int
        Rows already stamped with a project other than the one the logs
        name for their task. Never changed; counted so they can be looked at.
    unknown : int
        Unstamped rows that name no task, or a task no log names.
    already : int
        Rows that already carry a stamp.
    """

    stamp: List[Tuple[str, str, str]] = field(default_factory=list)
    ambiguous: int = 0
    stamped_otherwise: int = 0
    unknown: int = 0
    already: int = 0


def read_task_projects(log_dirs: Sequence[Path]) -> Dict[str, Set[str]]:
    """Learn which projects each task is named under in the logs.

    Parameters
    ----------
    log_dirs : Sequence[Path]
        Folders holding ``conversations_*.jsonl`` files. A folder that does
        not exist is skipped.

    Returns
    -------
    Dict[str, Set[str]]
        Task id to every project id a log line names it under. A line that
        is not JSON, or names no project or no task, is skipped.
    """
    found: Dict[str, Set[str]] = {}
    for folder in log_dirs:
        if not folder.is_dir():
            continue
        for log_file in sorted(folder.glob("conversations_*.jsonl")):
            with log_file.open("r", encoding="utf-8", errors="replace") as lines:
                for line in lines:
                    if not line.strip():
                        continue
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(entry, dict):
                        continue
                    metadata = entry.get("metadata")
                    if not isinstance(metadata, dict):
                        continue
                    project, task = metadata.get("project_id"), metadata.get("task_id")
                    if project is None or task is None:
                        continue
                    found.setdefault(str(task), set()).add(str(project))
    return found


def plan(db_path: Path, task_projects: Mapping[str, Set[str]]) -> Plan:
    """Decide which history rows to stamp.

    Parameters
    ----------
    db_path : Path
        The history database, ``<data dir>/marcus.db``.
    task_projects : Mapping[str, Set[str]]
        Task id to the projects the logs name it under.

    Returns
    -------
    Plan
        The rows to stamp, and counts of the rows left alone by reason.
    """
    result = Plan()
    marks = ", ".join("?" * len(COLLECTIONS))
    # Opened read-only so that planning can never change the database.
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT collection, key, json_extract(data, '$.project_id'), "
            "json_extract(data, '$.task_id') FROM persistence "
            f"WHERE collection IN ({marks}) ORDER BY collection, key",  # nosec B608
            COLLECTIONS,
        )
        for collection, key, stamped, task in rows:
            projects = (
                task_projects.get(str(task), set()) if task is not None else set()
            )
            if stamped is not None:
                result.already += 1
                if len(projects) == 1 and str(stamped) not in projects:
                    result.stamped_otherwise += 1
            elif len(projects) == 1:
                result.stamp.append((collection, key, next(iter(projects))))
            elif len(projects) > 1:
                result.ambiguous += 1
            else:
                result.unknown += 1
    return result


def apply(db_path: Path, planned: Plan) -> Path:
    """Copy the database, then stamp the planned rows.

    Parameters
    ----------
    db_path : Path
        The history database.
    planned : Plan
        What :func:`plan` returned for it.

    Returns
    -------
    Path
        The copy made before anything was written.

    Notes
    -----
    Every update names its row by collection and key and applies only while
    the row is still unstamped, so a row stamped by a running kernel between
    planning and applying is left as the kernel wrote it. All updates are one
    transaction: either every planned row is stamped or none is.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = db_path.with_name(f"{db_path.name}.before-project-stamp-{stamp}")
    with sqlite3.connect(db_path) as source, sqlite3.connect(backup) as copy:
        source.backup(copy)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "UPDATE persistence SET data = json_set(data, '$.project_id', ?) "
            "WHERE collection = ? AND key = ? "
            "AND json_extract(data, '$.project_id') IS NULL",
            [(project, collection, key) for collection, key, project in planned.stamp],
        )
    return backup


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse the command line and run the backfill.

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        The arguments; ``sys.argv`` when None.

    Returns
    -------
    int
        0 when it finished, 2 when the database was not found.
    """
    parser = argparse.ArgumentParser(
        prog="backfill_history_project_ids",
        description="Stamp old history rows with their project, once.",
    )
    parser.add_argument("--db", required=True, type=Path, help="<data dir>/marcus.db")
    parser.add_argument(
        "--logs",
        action="append",
        type=Path,
        default=[],
        help="a folder of conversations_*.jsonl files; may be repeated "
        "(default: logs/conversations beside the database)",
    )
    parser.add_argument(
        "--apply", action="store_true", help="write the stamps (default: only report)"
    )
    args = parser.parse_args(argv)

    db_path: Path = args.db
    if not db_path.is_file():
        print(f"no database at {db_path}", file=sys.stderr)
        return 2
    log_dirs: List[Path] = args.logs or [db_path.parent / "logs" / "conversations"]

    task_projects = read_task_projects(log_dirs)
    planned = plan(db_path, task_projects)
    print(f"database: {db_path}")
    print(f"logs read: {', '.join(str(folder) for folder in log_dirs)}")
    print(f"tasks the logs name: {len(task_projects)}")
    print(f"rows already stamped: {planned.already}")
    print(f"rows to stamp: {len(planned.stamp)}")
    print(f"left alone, task named under more than one project: {planned.ambiguous}")
    print(f"left alone, no task or no log names the task: {planned.unknown}")
    print(
        "already stamped with a different project than the logs name "
        f"(never changed): {planned.stamped_otherwise}"
    )
    if not args.apply:
        print("dry run: nothing was written; add --apply to stamp the rows")
        return 0
    if not planned.stamp:
        print("nothing to stamp")
        return 0
    backup = apply(db_path, planned)
    print(f"copy made first: {backup}")
    print(f"stamped {len(planned.stamp)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
