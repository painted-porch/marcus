"""
MCP tools for the Marcus cost ledger (#409, #1116).

Exposes :func:`get_cost_summary` so agents and external clients (notably
the Cato dashboard) can query the cost store without direct DB access, and
:func:`report_cost` so any agent, launcher or planner can hand Marcus the
model calls it made, with or without a card.

The tool dispatches to :class:`src.cost_tracking.cost_aggregator.CostAggregator`
and returns dicts shaped like the API responses documented in #409.

Terminology
-----------
This module talks about **runs** (one project traversal end-to-end),
not "experiments." The legacy name clashed with MLflow's unrelated
experiment concept (Simon ``7ed3074d`` for the rationale).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from mcp.types import Tool

from src.core.kanban_project_scope import bound_project_id
from src.cost_tracking.cost_aggregator import CostAggregator
from src.cost_tracking.cost_recorder import canonical_project_id
from src.cost_tracking.report_cost import record_standalone_cost
from src.marcus_mcp.coordinator.agent_project import project_for_agent


async def get_cost_summary(
    run_id: Optional[str] = None,
    project_id: Optional[str] = None,
    state: Any = None,
) -> Dict[str, Any]:
    """Return a cost summary keyed by run or project.

    Parameters
    ----------
    run_id : str, optional
        Run identifier. When provided, returns a full per-run
        breakdown (``summary`` + ``by_role`` + ``by_agent`` +
        ``by_task`` + ``by_operation`` + ``by_model``).
    project_id : str, optional
        Marcus project ID. When provided, returns project totals
        plus a list of run summaries belonging to the project. Used
        by Cato when drilling from a project view into its runs.
    state : Any
        Marcus server state. Must expose ``cost_store`` (set up at
        server init, see
        :class:`src.marcus_mcp.server.MarcusServer.__init__`).

    Returns
    -------
    dict
        Either the run-summary shape (when ``run_id`` is passed),
        the project-rollup shape (when ``project_id`` is passed),
        or an error envelope ``{success: False, error: ...}`` if
        the caller didn't provide either or the store is
        unavailable.

    Notes
    -----
    Read-only. Never raises; argument and lookup errors are returned
    as ``{success: False, error: ...}`` dicts so MCP clients get a
    friendly payload rather than a stack trace.
    """
    if run_id is None and project_id is None:
        return {
            "success": False,
            "error": "Provide either run_id or project_id.",
        }

    cost_store = getattr(state, "cost_store", None)
    if cost_store is None:
        return {
            "success": False,
            "error": "Cost store not available on server state.",
        }

    aggregator = CostAggregator(store=cost_store)

    if run_id is not None:
        summary = aggregator.run_summary(run_id)
        if summary is None:
            return {
                "success": False,
                "error": f"Run '{run_id}' not found.",
            }
        return summary

    # project_id was provided
    assert project_id is not None  # for mypy
    return {
        "project_id": project_id,
        "totals": aggregator.project_totals(project_id),
        "runs": aggregator.list_runs(project_id=project_id),
    }


# Tool definition registered in handlers.py.
COST_SUMMARY_TOOL = Tool(
    name="get_cost_summary",
    description=(
        "Return per-run or per-project token + cost breakdown from "
        "the Marcus cost store. Pass run_id for a full drill-in "
        "(summary, by_role, by_agent, by_task, by_operation, "
        "by_model). Pass project_id for project totals plus a list "
        "of run summaries. Read-only."
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "run_id": {
                "type": "string",
                "description": (
                    "Run identifier. Returns a full per-run "
                    "breakdown if matched. Renamed from "
                    "experiment_id; the legacy name clashed with "
                    "MLflow's separate experiment concept."
                ),
            },
            "project_id": {
                "type": "string",
                "description": (
                    "Marcus project ID. Returns project totals plus "
                    "a list of run summaries belonging to the "
                    "project."
                ),
            },
        },
    },
)


def _nothing_recorded(reason: str) -> Dict[str, Any]:
    """Return the reply for a call whose costs were not recorded.

    Parameters
    ----------
    reason : str
        Why nothing was recorded, in words the caller can act on.

    Returns
    -------
    Dict[str, Any]
        ``success: False``, the reason as ``error``, and the receipt a
        recorded call would carry, saying nothing was recorded.
    """
    return {
        "success": False,
        "error": reason,
        "cost": {"recorded": False, "reason": reason},
    }


def _same_project(card_project: Any, project_id: str) -> bool:
    """Say whether a card's project stamp is the given project.

    Parameters
    ----------
    card_project : Any
        The ``project_id`` a card carries; absent on boards that hold one
        project and do not stamp their cards.
    project_id : str
        The agent's project.

    Returns
    -------
    bool
        True when the card is unstamped or stamped with this project, in
        either the dashed or the dashless form of its id.
    """
    if not card_project:
        return True
    return canonical_project_id(str(card_project)) == canonical_project_id(project_id)


async def _card_refusal(
    state: Any, project_id: str, agent_id: str, task_id: str
) -> Optional[str]:
    """Return why ``task_id`` is not a card this agent may charge, or ``None``.

    A worker must not be able to charge its calls to another agent's card,
    so a named card has to be on the agent's own project board and assigned
    to that agent. A finished card keeps its assignee, so a report made
    after the work is done still passes.

    Parameters
    ----------
    state : Any
        Marcus server state; ``project_manager`` resolves the project's own
        board, which need not be the server's active one.
    project_id : str
        The project the agent is registered to.
    agent_id : str
        The agent the calls belong to.
    task_id : str
        The card the caller named.

    Returns
    -------
    Optional[str]
        A reason, or ``None`` when the card is the agent's. Never raises: a
        board that cannot be read is a reason, because an unchecked card
        must not be recorded as held.
    """
    try:
        manager = getattr(state, "project_manager", None)
        resolve = getattr(manager, "get_kanban_client_for_project", None)
        board = await resolve(project_id) if resolve is not None else None
        if board is None:
            active = getattr(state, "kanban_client", None)
            if active is not None and _same_project(
                bound_project_id(active), project_id
            ):
                board = active
        if board is None:
            return (
                f"there is no board for agent {agent_id!r}'s project to check"
                f" card {task_id!r} on"
            )
        card = await board.get_task_by_id(task_id)
    except Exception as error:  # noqa: BLE001 - an unread board is a refusal
        return f"card {task_id!r} could not be read from the board: {error}"
    if card is None or not _same_project(getattr(card, "project_id", None), project_id):
        return f"card {task_id!r} is not on agent {agent_id!r}'s project board"
    if getattr(card, "assigned_to", None) != agent_id:
        return (
            f"card {task_id!r} is not assigned to agent {agent_id!r}; calls can"
            " only be charged to a card the agent holds or has finished"
        )
    return None


async def report_cost(
    agent_id: Any,
    cost: Any,
    task_id: Any = None,
    controller: Any = False,
    state: Any = None,
) -> Dict[str, Any]:
    """Record model calls an agent made, with or without a card (issue #1116).

    ``report_task_progress(cost=[...])`` needs a progress report, and a
    progress report needs a card. This tool takes the calls that have none:
    a worker session that asked for work and got none, an agent that only
    posts opinions, a planner. A launcher uses it too, to report what a
    worker spent when the worker cannot see its own token counts.

    Parameters
    ----------
    agent_id : Any
        The registered agent the calls belong to; a non-empty string.
    cost : Any
        A list with one object per model call, in the record shape of
        ``report_task_progress(cost=[...])``.
    task_id : Any
        The card the calls were spent on, when the caller knows it. It must
        be on the agent's project board and assigned to that agent.
    controller : Any
        True when the caller is a controlling process such as a planner. Its
        calls are never charged to a card.
    state : Any
        Marcus server state.

    Returns
    -------
    Dict[str, Any]
        ``{"success": True, "cost": receipt}`` when the calls were recorded,
        where the receipt is the one the progress report gives
        (``recorded``, ``run_id``, ``batch_id``, ``accepted``,
        ``already_present``, ``rejected``). When nothing was recorded,
        ``success`` is False, ``error`` says why, and the receipt carries
        ``recorded: False`` and the same reason.

    Notes
    -----
    Never raises. The kernel stamps the project (the agent's registration),
    the run and the attribution; see
    :func:`src.cost_tracking.report_cost.record_standalone_cost`.
    """
    if not isinstance(agent_id, str) or not agent_id.strip():
        return _nothing_recorded(
            "agent_id is required: the registered agent the calls belong to"
        )
    if not isinstance(controller, bool):
        return _nothing_recorded(
            f"controller must be true or false, got {type(controller).__name__}"
        )
    if task_id is not None and (not isinstance(task_id, str) or not task_id.strip()):
        return _nothing_recorded(
            "task_id, when given, must be the id of a card; leave it out for"
            " calls that belong to no card"
        )

    if task_id and not controller:
        project_id = project_for_agent(agent_id, state)
        if project_id:
            refusal = await _card_refusal(state, project_id, agent_id, task_id)
            if refusal is not None:
                return _nothing_recorded(refusal)

    receipt = record_standalone_cost(
        state, agent_id, cost, task_id=task_id, controller=controller
    )
    if not receipt.get("recorded"):
        return {
            "success": False,
            "error": receipt.get("reason", "nothing was recorded"),
            "cost": receipt,
        }
    return {"success": True, "cost": receipt}


# Tool definition registered in handlers.py.
REPORT_COST_TOOL = Tool(
    name="report_cost",
    description=(
        "Record model calls an agent made, with or without a card. Use it "
        "for calls that belong to no progress report: a session that asked "
        "for work and got none, an agent that only posts opinions, a "
        "planner, or a launcher reporting what a worker spent. Marcus "
        "stamps the project, the run and the card; resending a call is "
        "safe, because calls are deduplicated on run, agent and seq."
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "agent_id": {
                "type": "string",
                "description": "The registered agent the calls belong to",
            },
            "cost": {
                "type": "array",
                "items": {"type": "object"},
                "description": (
                    "One object per model call: seq, at, provider, model, "
                    "the token counts, and optionally usd, priced_by, api, "
                    "basis and reported_by; the record shape of "
                    "report_task_progress(cost=[...])"
                ),
            },
            "task_id": {
                "type": "string",
                "description": (
                    "The card the calls were spent on, when known. It must "
                    "be assigned to the agent. Leave it out for calls that "
                    "belong to no card."
                ),
            },
            "controller": {
                "type": "boolean",
                "description": (
                    "True when the caller is a controlling process such as "
                    "a planner, not a worker; its calls are never charged "
                    "to a card"
                ),
                "default": False,
            },
        },
        "required": ["agent_id", "cost"],
    },
)
