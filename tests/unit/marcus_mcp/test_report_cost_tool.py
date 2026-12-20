"""
Unit tests for the ``report_cost`` MCP tool (issue #1116).

``report_cost`` hands Marcus a list of model calls with the card optional, so
that a launcher, an agent that never pulls a card, or a planner can put its
spend in the cost ledger. The recorder's own rules are tested in
``tests/unit/cost_tracking/test_report_cost_outside_a_report.py``; these tests
pin what the tool adds on top:

* the reply is ``success`` plus the receipt, with ``error`` when nothing was
  recorded;
* a ``task_id`` must be a card on the agent's project board that is assigned
  to that agent, and the board is read through the project's own client;
* a board that cannot be read refuses the call and never raises;
* the tool is a contract tool and is offered on every endpoint a reporter
  uses.
"""

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

import pytest

from src.cost_tracking.cost_store import CostStore, Run
from src.marcus_mcp.tools.cost_tracking import REPORT_COST_TOOL, report_cost

pytestmark = pytest.mark.unit

_PROJECT = "0f3c2a9e1b7d4c55a6e8f90123456789"
_DASHED = "0f3c2a9e-1b7d-4c55-a6e8-f90123456789"


def _call(seq: Any = 1) -> Dict[str, Any]:
    """Return one call record as a launcher would send it."""
    return {
        "seq": seq,
        "at": "2026-12-19T18:04:11Z",
        "provider": "anthropic",
        "model": "claude-haiku-4-5",
        "input_tokens": 3012,
        "output_tokens": 410,
    }


class _Board:
    """A board holding the cards the test gives it."""

    def __init__(self, project_id: str, cards: List[SimpleNamespace]) -> None:
        self.project_id = project_id
        self._cards = {card.id: card for card in cards}

    async def get_task_by_id(self, task_id: str) -> Optional[SimpleNamespace]:
        """Return one card, or None."""
        return self._cards.get(task_id)


def _card(
    task_id: str, assigned_to: Optional[str], project_id: str = _PROJECT
) -> SimpleNamespace:
    """Return a card as the board gives it."""
    return SimpleNamespace(id=task_id, assigned_to=assigned_to, project_id=project_id)


@pytest.fixture
def store(tmp_path: Path) -> CostStore:
    """Return a cost store with one open run for the project."""
    cost_store = CostStore(db_path=tmp_path / "costs.db")
    cost_store.record_run(
        Run(
            run_id="run-1",
            project_id=_PROJECT,
            started_at=datetime(2026, 12, 19, 18, tzinfo=timezone.utc),
        )
    )
    return cost_store


def _state(store: CostStore, board: Any) -> SimpleNamespace:
    """Return server state whose project manager resolves ``board``."""
    manager = SimpleNamespace(
        get_kanban_client_for_project=AsyncMock(return_value=board)
    )
    return SimpleNamespace(
        cost_store=store,
        agent_project_map={"worker-2": _PROJECT, "worker-3": _PROJECT},
        project_manager=manager,
        kanban_client=None,
    )


@pytest.fixture
def state(store: CostStore) -> SimpleNamespace:
    """Return state with one card held by worker-2 and one by worker-3."""
    board = _Board(_PROJECT, [_card("card-1", "worker-2"), _card("card-2", "worker-3")])
    return _state(store, board)


def _rows(store: CostStore) -> List[Dict[str, Any]]:
    """Read the stamps of every token_events row."""
    store.conn.row_factory = None
    cursor = store.conn.execute(
        "SELECT agent_id, task_id, attribution FROM token_events ORDER BY event_id"
    )
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


class TestTheToolDefinition:
    """What a client is told the tool takes."""

    def test_it_is_named_report_cost_and_requires_the_agent_and_the_calls(
        self,
    ) -> None:
        """The card and the controller flag are optional."""
        schema = REPORT_COST_TOOL.inputSchema

        assert REPORT_COST_TOOL.name == "report_cost"
        assert schema["required"] == ["agent_id", "cost"]
        assert set(schema["properties"]) == {
            "agent_id",
            "cost",
            "task_id",
            "controller",
        }


class TestACallWithNoCard:
    """The case the progress report cannot carry."""

    @pytest.mark.asyncio
    async def test_the_reply_is_success_and_the_receipt(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """Nothing about the board is read when no card is named."""
        reply = await report_cost(agent_id="worker-2", cost=[_call()], state=state)

        assert reply["success"] is True
        assert reply["cost"]["recorded"] is True
        assert reply["cost"]["accepted"] == 1
        assert "error" not in reply
        assert _rows(store) == [
            {"agent_id": "worker-2", "task_id": None, "attribution": "between_tasks"}
        ]
        state.project_manager.get_kanban_client_for_project.assert_not_awaited()


class TestACallOnACard:
    """A named card has to be the caller's."""

    @pytest.mark.asyncio
    async def test_a_card_assigned_to_the_agent_is_recorded_as_held(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The board is read through the agent's own project's client."""
        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-1", state=state
        )

        assert reply["success"] is True
        assert _rows(store) == [
            {"agent_id": "worker-2", "task_id": "card-1", "attribution": "held"}
        ]
        state.project_manager.get_kanban_client_for_project.assert_awaited_once_with(
            _PROJECT
        )

    @pytest.mark.asyncio
    async def test_a_card_that_is_not_on_the_board_records_nothing(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """The reason names the card."""
        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-9", state=state
        )

        assert reply["success"] is False
        assert reply["cost"]["recorded"] is False
        assert "card-9" in reply["error"]
        assert reply["cost"]["reason"] == reply["error"]
        assert _rows(store) == []

    @pytest.mark.asyncio
    async def test_another_agents_card_records_nothing(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """A worker cannot charge its calls to someone else's card."""
        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-2", state=state
        )

        assert reply["success"] is False
        assert "card-2" in reply["error"] and "worker-2" in reply["error"]
        assert _rows(store) == []

    @pytest.mark.asyncio
    async def test_a_card_from_another_project_records_nothing(
        self, store: CostStore
    ) -> None:
        """One board file can hold more than one project's cards."""
        board = _Board(_PROJECT, [_card("card-1", "worker-2", project_id="other")])
        state = _state(store, board)

        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-1", state=state
        )

        assert reply["success"] is False
        assert _rows(store) == []

    @pytest.mark.asyncio
    async def test_a_card_stamped_with_the_dashed_project_id_is_the_agents(
        self, store: CostStore
    ) -> None:
        """The registry's dashed id and the board's dashless id are one project."""
        board = _Board(_PROJECT, [_card("card-1", "worker-2", project_id=_DASHED)])
        state = _state(store, board)

        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-1", state=state
        )

        assert reply["success"] is True

    @pytest.mark.asyncio
    async def test_a_board_that_cannot_be_read_refuses_and_never_raises(
        self, store: CostStore
    ) -> None:
        """An unchecked card is not recorded as held."""
        board = SimpleNamespace(
            project_id=_PROJECT,
            get_task_by_id=AsyncMock(side_effect=RuntimeError("board is locked")),
        )
        state = _state(store, board)

        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-1", state=state
        )

        assert reply["success"] is False
        assert "board is locked" in reply["error"]
        assert _rows(store) == []

    @pytest.mark.asyncio
    async def test_a_server_with_no_board_for_the_project_refuses(
        self, store: CostStore
    ) -> None:
        """No board means the card cannot be checked."""
        state = _state(store, None)

        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="card-1", state=state
        )

        assert reply["success"] is False
        assert "board" in reply["error"]
        assert _rows(store) == []


class TestAControllersCall:
    """A planner holds no card."""

    @pytest.mark.asyncio
    async def test_it_is_recorded_as_controller_without_reading_the_board(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """There is no card to check."""
        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], controller=True, state=state
        )

        assert reply["success"] is True
        assert _rows(store)[0]["attribution"] == "controller"
        state.project_manager.get_kanban_client_for_project.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_controller_naming_a_card_is_refused(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """A planner's spend is never a card's."""
        reply = await report_cost(
            agent_id="worker-2",
            cost=[_call()],
            task_id="card-1",
            controller=True,
            state=state,
        )

        assert reply["success"] is False
        assert "controller" in reply["error"]
        assert _rows(store) == []


class TestBadArguments:
    """A call the tool cannot act on says why."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("agent_id", ["", "   ", None, 7])
    async def test_a_missing_agent_is_refused(
        self, state: SimpleNamespace, agent_id: Any
    ) -> None:
        """The calls must belong to someone."""
        reply = await report_cost(agent_id=agent_id, cost=[_call()], state=state)

        assert reply["success"] is False
        assert "agent_id" in reply["error"]

    @pytest.mark.asyncio
    async def test_an_unregistered_agent_is_refused(
        self, state: SimpleNamespace
    ) -> None:
        """There is no project to attribute the spend to."""
        reply = await report_cost(agent_id="stranger", cost=[_call()], state=state)

        assert reply["success"] is False
        assert "stranger" in reply["error"]

    @pytest.mark.asyncio
    async def test_a_task_id_that_is_not_a_string_is_refused(
        self, state: SimpleNamespace
    ) -> None:
        """An empty or non-string card id is not 'no card'."""
        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], task_id="  ", state=state
        )

        assert reply["success"] is False
        assert "task_id" in reply["error"]

    @pytest.mark.asyncio
    async def test_a_controller_flag_that_is_not_a_boolean_is_refused(
        self, state: SimpleNamespace
    ) -> None:
        """The string "false" must not be read as true."""
        reply = await report_cost(
            agent_id="worker-2", cost=[_call()], controller="false", state=state
        )

        assert reply["success"] is False
        assert "controller" in reply["error"]


class TestWhereTheToolIsOffered:
    """A reporter can reach it, and an extension may rely on it."""

    def test_it_is_a_contract_tool(self) -> None:
        """Rely on it; a change bumps the contract version."""
        from src.marcus_mcp.kernel_contract import CONTRACT_TOOLS

        assert "report_cost" in CONTRACT_TOOLS

    @pytest.mark.parametrize("endpoint", ["agent", "human", "analytics"])
    def test_every_endpoint_a_reporter_uses_offers_it(self, endpoint: str) -> None:
        """An agent, a launcher and a dashboard's server all reach it."""
        from src.marcus_mcp.tool_groups import TOOL_GROUPS

        assert "report_cost" in TOOL_GROUPS[endpoint]

    def test_the_agent_role_may_call_it(self) -> None:
        """The role list the stdio server filters by."""
        from src.marcus_mcp.tools.auth import ROLE_TOOLS

        assert "report_cost" in ROLE_TOOLS["agent"]

    def test_the_stdio_server_lists_it(self) -> None:
        """Both transports offer the same tool."""
        from src.marcus_mcp.handlers import get_all_tool_definitions

        assert get_all_tool_definitions()["report_cost"] is REPORT_COST_TOOL

    @pytest.mark.asyncio
    async def test_the_stdio_server_routes_it(self, state: SimpleNamespace) -> None:
        """Every argument reaches the implementation."""
        from src.marcus_mcp import handlers

        state._current_client_id = "worker-2"
        state._registered_clients = {"worker-2": {"client_type": "agent"}}
        impl = AsyncMock(return_value={"success": True, "cost": {"recorded": True}})
        arguments = {
            "agent_id": "worker-2",
            "cost": [_call()],
            "task_id": "card-1",
            "controller": False,
        }
        with (
            patch.object(handlers, "report_cost", new=impl),
            patch.object(handlers, "rehydrate_on_tool_call", new=AsyncMock()),
            patch.object(handlers, "get_audit_logger", return_value=AsyncMock()),
            patch.object(handlers, "touch_on_tool_call", new=AsyncMock()),
        ):
            await handlers.handle_tool_call("report_cost", arguments, state)

        assert impl.await_args.kwargs == {**arguments, "state": state}


class TestCacheLifetimeAndSessionTotals:
    """A record can say how much of its cache was one-hour, and that it sums calls.

    Kernel contract 2.6.0 (#1131): ``cache_creation_1h_tokens`` is the part of
    ``cache_creation_tokens`` written to the one-hour cache, priced at twice
    the input price; ``aggregate`` marks a record that sums several model
    requests, such as a launcher's per-session totals.
    """

    def _stored(self, store: CostStore) -> Dict[str, Any]:
        """Read the one stored row's new fields."""
        row = store.conn.execute(
            "SELECT cache_creation_tokens, cache_creation_1h_tokens, aggregate"
            " FROM token_events"
        ).fetchone()
        return {"writes": row[0], "one_hour": row[1], "aggregate": row[2]}

    @pytest.mark.asyncio
    async def test_the_one_hour_writes_and_the_total_flag_are_stored(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """Both new fields reach the ledger as sent."""
        record = dict(
            _call(),
            cache_creation_tokens=500,
            cache_creation_1h_tokens=300,
            aggregate=True,
        )
        await report_cost("worker-2", [record], state=state)

        assert self._stored(store) == {"writes": 500, "one_hour": 300, "aggregate": 1}

    @pytest.mark.asyncio
    async def test_a_record_without_them_is_one_call_with_no_one_hour_writes(
        self, state: SimpleNamespace, store: CostStore
    ) -> None:
        """Both fields are optional; leaving them out changes nothing."""
        await report_cost(
            "worker-2", [dict(_call(), cache_creation_tokens=500)], state=state
        )

        assert self._stored(store) == {"writes": 500, "one_hour": 0, "aggregate": 0}

    @pytest.mark.parametrize(
        "fields,named",
        [
            (
                {"cache_creation_tokens": 100, "cache_creation_1h_tokens": 101},
                "cache_creation_1h_tokens",
            ),
            ({"cache_creation_1h_tokens": -1}, "cache_creation_1h_tokens"),
            ({"aggregate": "yes"}, "aggregate"),
        ],
    )
    @pytest.mark.asyncio
    async def test_an_impossible_value_is_refused_and_named(
        self,
        state: SimpleNamespace,
        store: CostStore,
        fields: Dict[str, Any],
        named: str,
    ) -> None:
        """More one-hour writes than writes, a negative count, or a non-boolean flag."""
        reply = await report_cost("worker-2", [dict(_call(), **fields)], state=state)

        assert (
            store.conn.execute("SELECT COUNT(*) FROM token_events").fetchone()[0],
            named in str(reply),
        ) == (0, True)
