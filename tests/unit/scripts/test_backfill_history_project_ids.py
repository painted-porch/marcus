"""
Unit tests for scripts/backfill_history_project_ids.py (issue #1028).

A read of a project's history finds its rows by the project stamped on them.
Rows written before that stamp existed carry none; this script stamps them
once, from the conversation logs that name each task's project.
"""

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, Optional

import pytest

pytestmark = pytest.mark.unit

_SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "backfill_history_project_ids.py"
)


def _load() -> ModuleType:
    """Import the script by path; ``scripts/`` is not a package."""
    spec = importlib.util.spec_from_file_location("backfill_history", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["backfill_history"] = module
    spec.loader.exec_module(module)
    return module


backfill = _load()


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """Create an empty history database with the kernel's table."""
    path = tmp_path / "marcus.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE persistence (collection TEXT NOT NULL, key TEXT NOT NULL, "
            "data TEXT NOT NULL, stored_at TEXT NOT NULL, PRIMARY KEY (collection, key))"
        )
    return path


@pytest.fixture
def logs(tmp_path: Path) -> Path:
    """Create an empty conversation-log folder."""
    path = tmp_path / "logs" / "conversations"
    path.mkdir(parents=True)
    return path


def _row(db: Path, collection: str, key: str, data: Dict[str, Any]) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO persistence VALUES (?, ?, ?, ?)",
            (collection, key, json.dumps(data), "2026-11-01T00:00:00+00:00"),
        )


def _log(logs: Path, name: str, *pairs: Any) -> None:
    lines = [
        json.dumps({"metadata": {"project_id": project, "task_id": task}})
        for project, task in pairs
    ]
    (logs / f"conversations_{name}.jsonl").write_text("\n".join(lines) + "\n")


def _stamp(db: Path, collection: str, key: str) -> Optional[str]:
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT json_extract(data, '$.project_id') FROM persistence "
            "WHERE collection = ? AND key = ?",
            (collection, key),
        ).fetchone()
    return None if row is None else row[0]


class TestTaskProjects:
    """Reading which project each task belongs to out of the logs."""

    def test_task_named_under_one_project_maps_to_it(self, logs: Path) -> None:
        """The common case."""
        _log(logs, "a", ("proj_a", "task_1"))

        assert backfill.read_task_projects([logs]) == {"task_1": {"proj_a"}}

    def test_task_named_under_two_projects_keeps_both(self, logs: Path) -> None:
        """Simple task ids repeat across boards; that is kept, not guessed at."""
        _log(logs, "a", ("proj_a", "task_1"))
        _log(logs, "b", ("proj_b", "task_1"))

        assert backfill.read_task_projects([logs])["task_1"] == {"proj_a", "proj_b"}

    def test_malformed_line_is_skipped(self, logs: Path) -> None:
        """One bad line does not lose the rest of the file."""
        good = json.dumps({"metadata": {"project_id": "proj_a", "task_id": "t"}})
        (logs / "conversations_x.jsonl").write_text("{not json\n" + good + "\n")

        assert backfill.read_task_projects([logs]) == {"t": {"proj_a"}}

    def test_missing_folder_gives_nothing(self, tmp_path: Path) -> None:
        """A data directory with no logs is not an error."""
        assert backfill.read_task_projects([tmp_path / "nowhere"]) == {}


class TestPlan:
    """Which rows would be stamped, and which are left alone and why."""

    def test_unstamped_row_of_a_known_task_is_planned(self, db: Path) -> None:
        """No stamp, and its task belongs to one project: stamp it."""
        _row(db, "decisions", "d1", {"task_id": "task_1", "what": "x"})

        plan = backfill.plan(db, {"task_1": {"proj_a"}})

        assert plan.stamp == [("decisions", "d1", "proj_a")]

    def test_null_stamp_counts_as_unstamped(self, db: Path) -> None:
        """A stored ``project_id: null`` is the same as none."""
        _row(db, "artifacts", "a1", {"task_id": "task_1", "project_id": None})

        assert backfill.plan(db, {"task_1": {"proj_a"}}).stamp == [
            ("artifacts", "a1", "proj_a")
        ]

    def test_row_whose_task_is_in_two_projects_is_left_as_ambiguous(
        self, db: Path
    ) -> None:
        """A guess would put a row in the wrong project for good."""
        _row(db, "decisions", "d1", {"task_id": "task_1"})

        plan = backfill.plan(db, {"task_1": {"proj_a", "proj_b"}})

        assert (plan.stamp, plan.ambiguous) == ([], 1)

    def test_row_stamped_with_another_project_is_left_alone(self, db: Path) -> None:
        """An existing stamp is never rewritten."""
        _row(db, "decisions", "d1", {"task_id": "task_1", "project_id": "proj_q"})

        plan = backfill.plan(db, {"task_1": {"proj_a"}})

        assert (plan.stamp, plan.stamped_otherwise) == ([], 1)

    def test_row_whose_task_no_log_names_is_left_as_unknown(self, db: Path) -> None:
        """No evidence, no stamp."""
        _row(db, "decisions", "d1", {"task_id": "task_9"})
        _row(db, "decisions", "d2", {"what": "names no task"})

        assert backfill.plan(db, {"task_1": {"proj_a"}}).unknown == 2

    def test_other_collections_are_not_touched(self, db: Path) -> None:
        """Only decisions and artifacts are project history."""
        _row(db, "events", "e1", {"task_id": "task_1"})

        assert backfill.plan(db, {"task_1": {"proj_a"}}).stamp == []


class TestApply:
    """Writing the stamps."""

    def test_apply_stamps_the_planned_rows(self, db: Path) -> None:
        """The row carries the project afterwards."""
        _row(db, "decisions", "d1", {"task_id": "task_1", "what": "x"})
        plan = backfill.plan(db, {"task_1": {"proj_a"}})

        backfill.apply(db, plan)

        assert _stamp(db, "decisions", "d1") == "proj_a"

    def test_apply_keeps_the_rest_of_the_row(self, db: Path) -> None:
        """Only the stamp is added."""
        _row(db, "decisions", "d1", {"task_id": "task_1", "what": "chose postgres"})

        backfill.apply(db, backfill.plan(db, {"task_1": {"proj_a"}}))

        with sqlite3.connect(db) as conn:
            data = json.loads(
                conn.execute("SELECT data FROM persistence").fetchone()[0]
            )
        assert data == {
            "task_id": "task_1",
            "what": "chose postgres",
            "project_id": "proj_a",
        }

    def test_apply_copies_the_database_first(self, db: Path) -> None:
        """The copy holds the rows as they were."""
        _row(db, "decisions", "d1", {"task_id": "task_1"})

        backup = backfill.apply(db, backfill.plan(db, {"task_1": {"proj_a"}}))

        assert _stamp(backup, "decisions", "d1") is None

    def test_second_run_plans_nothing(self, db: Path) -> None:
        """Running it again is harmless."""
        _row(db, "decisions", "d1", {"task_id": "task_1"})
        backfill.apply(db, backfill.plan(db, {"task_1": {"proj_a"}}))

        assert backfill.plan(db, {"task_1": {"proj_a"}}).stamp == []


class TestMain:
    """The command line."""

    def test_without_apply_nothing_is_written(self, db: Path, logs: Path) -> None:
        """The default is a dry run."""
        _row(db, "decisions", "d1", {"task_id": "task_1"})
        _log(logs, "a", ("proj_a", "task_1"))

        backfill.main(["--db", str(db), "--logs", str(logs)])

        assert _stamp(db, "decisions", "d1") is None

    def test_with_apply_the_rows_are_stamped(self, db: Path, logs: Path) -> None:
        """``--apply`` writes."""
        _row(db, "decisions", "d1", {"task_id": "task_1"})
        _log(logs, "a", ("proj_a", "task_1"))

        backfill.main(["--db", str(db), "--logs", str(logs), "--apply"])

        assert _stamp(db, "decisions", "d1") == "proj_a"

    def test_missing_database_is_refused(self, tmp_path: Path, logs: Path) -> None:
        """A wrong path must not create an empty database."""
        code = backfill.main(["--db", str(tmp_path / "none.db"), "--logs", str(logs)])

        assert (code, (tmp_path / "none.db").exists()) == (2, False)
