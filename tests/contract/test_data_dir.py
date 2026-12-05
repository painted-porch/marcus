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
from typing import Set

import pytest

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


def test_the_suite_made_no_model_provider_call(
    kernel_server: KernelServer, record: Record
) -> None:
    """The whole scenario runs with the model off: zero provider hosts in the log."""
    assert kernel_server.model_calls() == 0
