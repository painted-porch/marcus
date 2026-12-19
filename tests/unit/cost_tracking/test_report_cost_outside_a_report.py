"""
Unit tests for cost reported outside a progress report (issue #1116).

``report_task_progress(cost=[...])`` needs a progress report, and a progress
report needs a card. A worker session that asked the board for work and got
none still made model calls; so did an agent that only posts opinions, and so
did a planner that holds no card at all. ``report_cost`` is the tool that
takes those calls, and ``record_standalone_cost`` is what it records them
with.

These tests drive ``record_standalone_cost`` against a real ``CostStore`` in
a temporary directory and pin the rules the contract states:

* a call with no card is recorded with no card and ``between_tasks``;
* a call on a card is recorded against the card and ``held``;
* a controller's call is ``controller``, a planner's row, and never a card's;
* the run is the project's open run, else its most recent run, else
  ``unassigned``;
* a call already sent on a progress report is counted once;
* nothing is recorded for an agent with no project, and nothing ever raises.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from src.cost_tracking.cost_store import CostStore, Run
from src.cost_tracking.report_cost import record_report_cost, record_standalone_cost

pytestmark = pytest.mark.unit

_PROJECT = "0f3c2a9e1b7d4c55a6e8f90123456789"
_START = datetime(2026, 12, 19, 18, 0, tzinfo=timezone.utc)


def _call(seq: Any = 1, **overrides: Any) -> Dict[str, Any]:
    """Return one call record as a launcher would send it."""
    record: Dict[str, Any] = {
        "seq": seq,
        "at": "2026-12-19T18:04:11Z",
        "provider": "anthropic",
        "model": "claude-haiku-4-5",
        "input_tokens": 3012,
        "output_tokens": 410,
        "basis": "vendor_usage_block",
        "reported_by": "harness",
    }
    record.update(overrides)
    return record


@pytest.fixture
def store(tmp_path: Path) -> CostStore:
    """Return a cost store with one open run for the project."""
    cost_store = CostStore(db_path=tmp_path / "costs.db")
    cost_store.record_run(Run(run_id="run-1", project_id=_PROJECT, started_at=_START))
    return cost_store


@pytest.fixture
def state(store: CostStore) -> SimpleNamespace:
    """Return server state with one agent registered to the project."""
    return SimpleNamespace(cost_store=store, agent_project_map={"worker-2": _PROJECT})


def _rows(store: CostStore) -> List[Dict[str, Any]]:
    """Read every token_events row back as a dict."""
    store.conn.row_factory = None
    cursor = store.conn.execute(
        "SELECT run_id, project_id, agent_id, agent_role, task_id, attribution,"
        " basis, reported_by, input_tokens, output_tokens FROM token_events"
        " ORDER BY event_id"
    )
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


class TestACallWithNoCard:
    """A session that held no card still spent tokens."""

    def test_the_row_has_no_card_and_says_between_tasks(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The kernel stamps agent, project, run and attribution."""
        record_standalone_cost(state, "worker-2", [_call()])

        (row,) = _rows(store)
        assert row == {
            "run_id": "run-1",
            "project_id": _PROJECT,
            "agent_id": "worker-2",
            "agent_role": "worker",
            "task_id": None,
            "attribution": "between_tasks",
            "basis": "vendor_usage_block",
            "reported_by": "harness",
            "input_tokens": 3012,
            "output_tokens": 410,
        }

    def test_the_reply_is_the_receipt_the_progress_report_gives(
        self, state: SimpleNamespace
    ) -> None:
        """One receipt shape for both ways in."""
        reply = record_standalone_cost(state, "worker-2", [_call(1), _call(2)])

        assert reply["recorded"] is True
        assert reply["run_id"] == "run-1"
        assert reply["accepted"] == 2
        assert reply["already_present"] == 0
        assert reply["rejected"] == []
        assert isinstance(reply["batch_id"], str) and reply["batch_id"]

    def test_a_resent_call_is_counted_once(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """A launcher that is unsure a call arrived may send it again."""
        record_standalone_cost(state, "worker-2", [_call()])

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert (reply["accepted"], reply["already_present"]) == (0, 1)
        assert len(_rows(store)) == 1

    def test_a_call_already_sent_on_a_progress_report_is_counted_once(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """Both ways in share one duplicate rule: run, agent and seq."""
        record_report_cost(state, "worker-2", "task-7", [_call()], accepted=True)

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert (reply["accepted"], reply["already_present"]) == (0, 1)
        assert len(_rows(store)) == 1


class TestACallOnACard:
    """A caller that knows the card says so."""

    def test_the_row_names_the_card_and_says_held(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The tool has already checked the card is the agent's."""
        record_standalone_cost(state, "worker-2", [_call()], task_id="task-7")

        (row,) = _rows(store)
        assert (row["task_id"], row["attribution"]) == ("task-7", "held")


class TestAControllersCall:
    """A planner's calls are never a worker's and never a card's."""

    def test_the_row_says_controller_and_is_a_planners(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The intake files a controller's row under the planner role."""
        record_standalone_cost(state, "worker-2", [_call()], controller=True)

        (row,) = _rows(store)
        assert (row["attribution"], row["agent_role"], row["task_id"]) == (
            "controller",
            "planner",
            None,
        )

    def test_a_controller_record_that_does_not_say_is_reported_by_controller(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """A planner's own report is not a worker's self-report."""
        call = _call()
        del call["reported_by"]

        record_standalone_cost(state, "worker-2", [call], controller=True)

        assert _rows(store)[0]["reported_by"] == "controller"

    def test_a_workers_record_that_does_not_say_is_reported_by_agent(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The progress report's default, unchanged."""
        call = _call()
        del call["reported_by"]

        record_standalone_cost(state, "worker-2", [call])

        assert _rows(store)[0]["reported_by"] == "agent"

    def test_a_controller_naming_a_card_records_nothing(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """A planner's spend must never be charged to a card."""
        reply = record_standalone_cost(
            state, "worker-2", [_call()], task_id="task-7", controller=True
        )

        assert reply["recorded"] is False
        assert "controller" in reply["reason"]
        assert _rows(store) == []


class TestTheRun:
    """A launcher reports after the session, when the run may have closed."""

    def test_with_no_open_run_the_most_recent_run_is_used(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The last card's completion closes the run seconds before the report."""
        store.close_run("run-1", ended_at=_START + timedelta(minutes=30))

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert reply["run_id"] == "run-1"

    def test_an_open_run_wins_over_a_later_closed_one(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """Open first: that is the run the project's other calls are in."""
        store.record_run(
            Run(
                run_id="run-2",
                project_id=_PROJECT,
                started_at=_START + timedelta(hours=1),
                ended_at=_START + timedelta(hours=2),
            )
        )

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert reply["run_id"] == "run-1"

    def test_the_latest_of_two_closed_runs_is_used(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """Most recent means most recently started."""
        store.close_run("run-1", ended_at=_START + timedelta(minutes=30))
        store.record_run(
            Run(
                run_id="run-2",
                project_id=_PROJECT,
                started_at=_START + timedelta(hours=1),
                ended_at=_START + timedelta(hours=2),
            )
        )

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert reply["run_id"] == "run-2"

    def test_a_project_that_never_had_a_run_records_under_unassigned(
        self, tmp_path: Path
    ) -> None:
        """The same last resort the progress report uses."""
        store = CostStore(db_path=tmp_path / "costs.db")
        state = SimpleNamespace(
            cost_store=store, agent_project_map={"worker-2": _PROJECT}
        )

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert reply["run_id"] == "unassigned"


class TestARefusedRecord:
    """One bad record never costs the caller the good ones."""

    def test_a_bad_record_is_refused_by_index_and_the_rest_land(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The record rules are the progress report's, unchanged."""
        reply = record_standalone_cost(
            state, "worker-2", [_call(1), _call(2, model=""), _call(3)]
        )

        assert reply["accepted"] == 2
        assert [item["index"] for item in reply["rejected"]] == [1]
        assert "model" in reply["rejected"][0]["reason"]
        assert len(_rows(store)) == 2

    def test_a_record_that_names_its_own_card_is_refused(
        self, state: SimpleNamespace
    ) -> None:
        """The card comes from the call's task_id, never from a record."""
        reply = record_standalone_cost(state, "worker-2", [_call(task_id="task-9")])

        assert reply["accepted"] == 0
        assert "task_id" in reply["rejected"][0]["reason"]


class TestNothingIsRecorded:
    """The receipt says why, and nothing raises."""

    def test_a_cost_that_is_not_a_list_is_refused_whole(
        self, state: SimpleNamespace
    ) -> None:
        """A single object is not a list of one."""
        reply = record_standalone_cost(state, "worker-2", _call())

        assert reply["recorded"] is False
        assert "list" in reply["reason"]

    def test_an_agent_with_no_project_records_nothing(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """There is no project to attribute the spend to."""
        reply = record_standalone_cost(state, "stranger", [_call()])

        assert reply["recorded"] is False
        assert "stranger" in reply["reason"]
        assert _rows(store) == []

    def test_a_server_with_no_cost_store_records_nothing(self) -> None:
        """A server started without a ledger says so."""
        state = SimpleNamespace(agent_project_map={"worker-2": _PROJECT})

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert reply == {"recorded": False, "reason": "this server has no cost store"}

    def test_a_failing_cost_store_is_reported_never_raised(self) -> None:
        """The caller gets a reason, not a stack trace."""

        class _Broken:
            def get_latest_open_run_for_project(self, project_id: str) -> str:
                raise RuntimeError("disk full")

        state = SimpleNamespace(
            cost_store=_Broken(), agent_project_map={"worker-2": _PROJECT}
        )

        reply = record_standalone_cost(state, "worker-2", [_call()])

        assert reply["recorded"] is False
        assert "disk full" in reply["reason"]
