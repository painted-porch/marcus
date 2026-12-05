"""
Contract tests: section 8, what a reader may read from a data directory, and
the suite's own zero-spend guarantee.

A reader such as the Cato dashboard does not call the kernel; it opens the
files one kernel instance writes under its data directory. Section 8 of
``docs/architecture/kernel-contract.md`` names those files and the tables,
views and keys in them that are part of the door. Each test opens one file
the scenario's server wrote, read-only, and checks the names are there.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest

from tests.contract.contract_doc import REPO_ROOT
from tests.contract.scenario import Record
from tests.contract.server import KernelServer


def _schema_names(db: Path, kind: str) -> Set[str]:
    """Return the names of a SQLite file's tables or views, opened read-only."""
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))
        return {row[0] for row in rows}


@pytest.mark.parametrize(
    ("filename", "kind", "names"),
    [
        (
            "kanban.db",
            "table",
            {"tasks", "task_dependencies", "task_labels", "comments", "projects"},
        ),
        ("marcus.db", "table", {"persistence"}),
        (
            "costs.db",
            "table",
            {
                "token_events",
                "runs",
                "model_prices",
                "project_names",
                "task_names",
                "project_budgets",
            },
        ),
        ("costs.db", "view", {"v_event_cost", "v_event_cost_inclusive"}),
    ],
)
def test_each_database_holds_its_documented_tables_and_views(
    data_dir: Path, filename: str, kind: str, names: Set[str]
) -> None:
    """Every table and view section 8 names exists in its file."""
    assert sorted(names - _schema_names(data_dir / filename, kind)) == []


def test_marcus_db_persistence_has_its_documented_columns(data_dir: Path) -> None:
    """One table, ``persistence(collection, key, data, stored_at)``."""
    with sqlite3.connect(f"file:{data_dir / 'marcus.db'}?mode=ro", uri=True) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(persistence)")}

    assert {"collection", "key", "data", "stored_at"} <= columns


def test_the_registry_is_keyed_by_registry_id_with_the_active_project(
    data_dir: Path, record: Record
) -> None:
    """``marcus_state/projects.json``: registry id to project, and the active one.

    The active project is the file's ``active_project`` key.
    """
    registry = json.loads((data_dir / "marcus_state" / "projects.json").read_text())

    assert {record.facts["chain_project"], "active_project"} <= set(registry)


def test_each_project_keeps_its_decisions_and_artifacts(
    data_dir: Path, record: Record
) -> None:
    """``project_history/<project_id>/decisions.json`` and ``artifacts.json``."""
    history = data_dir / "project_history" / record.facts["chain_project"]

    assert {"decisions.json", "artifacts.json"} <= {p.name for p in history.iterdir()}


def _log_lines(directory: Path, pattern: str) -> List[Dict[str, Any]]:
    lines: List[Dict[str, Any]] = []
    for path in sorted(directory.glob(pattern)):
        for line in path.read_text(errors="replace").splitlines():
            try:
                lines.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return lines


def test_the_conversation_log_is_in_the_data_dir_with_its_keys(
    data_dir: Path, record: Record
) -> None:
    """``logs/conversations/conversations_*.jsonl`` carries the run's messages.

    Section 8: each line carries ``timestamp``, ``conversation_type``,
    ``worker_id``, ``message`` and ``metadata``, whose ``project_id`` names
    the project (issue #1024).
    """
    lines = _log_lines(data_dir / "logs" / "conversations", "conversations_*.jsonl")
    mine = [
        line
        for line in lines
        if (line.get("metadata") or {}).get("project_id")
        == record.facts["chain_project"]
    ]

    assert mine and all(
        {"timestamp", "conversation_type", "worker_id", "message", "metadata"}
        <= set(line)
        for line in mine
    )


def test_the_agent_event_log_is_in_the_data_dir_with_its_keys(
    data_dir: Path, record: Record
) -> None:
    """``logs/agent_events/agent_events_*.jsonl`` lines carry their three keys.

    Section 8: ``timestamp``, ``event_type`` and ``data`` (issue #1024).
    """
    lines = _log_lines(data_dir / "logs" / "agent_events", "agent_events_*.jsonl")

    assert lines and all(
        {"timestamp", "event_type", "data"} <= set(line) for line in lines
    )


def test_the_run_wrote_no_log_into_the_code_checkout(
    record: Record,
) -> None:
    """Before 2.1.0 the logs went to ``<checkout>/logs``; none of this run's do."""
    checkout_logs = REPO_ROOT / "logs" / "conversations"
    project = record.facts["chain_project"]

    assert not any(
        project in path.read_text(errors="replace")
        for path in checkout_logs.glob("*.jsonl")
    )


def test_the_suite_made_no_model_provider_call(
    kernel_server: KernelServer, record: Record
) -> None:
    """The whole scenario runs with the model off: zero provider hosts in the log."""
    assert kernel_server.model_calls() == 0
