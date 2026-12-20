"""Cost carried on a progress report (issue #742; kernel contract #939).

A worker that calls a model with its own key is the only party that knows
what its task cost. ADR-0013 K8 decided that per-task cost reaches the kernel
through an ingestion API rather than by parsing one vendor's transcripts, and
PR #867 built that API,
:func:`~src.cost_tracking.usage_ingestion.ingest_usage_records`.
Nothing called it from a live path, so the cost dashboard read $0.00 for an
entire run and the money appeared only after a batch import at the end.

This module is the live caller. A worker puts the calls it made on the report
it already sends, ``report_task_progress(cost=[...])``, and the kernel records
them in ``token_events`` at once.

The division of labour is fixed by the contract
(``docs/architecture/kernel-contract.md``):

* **The kernel stamps** the agent (the caller), the task (the report's), the
  project (the agent's registration, ADR-0013 K6), the run (the project's open
  run, the same one the planner's calls use) and ``attribution="held"``.
* **The worker supplies** what only it knows about each call: a ``seq`` that is
  stable across a resend, the time, provider, model, token counts and,
  optionally, its own price.
* **Nothing is recorded for a refused report**, the same rule the opinion
  marker follows. Records are deduplicated on ``(run, agent, seq)``, so a
  worker resends refused records with its next report at no risk.

A progress report needs a card, and not every model call has one: a worker
session that asked for work and got none, an agent that only posts opinions,
a planner that holds no card. ``report_cost`` (issue #1116) takes those calls
with the card optional, and :func:`record_standalone_cost` records them. The
record shape, the refusals and the duplicate rule are the ones above; only the
stamps differ, and they are stated on that function.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.cost_tracking.usage_ingestion import UsageRecord, ingest_usage_records
from src.marcus_mcp.coordinator.agent_project import project_for_agent

#: Keys a cost record may carry. Everything the kernel stamps is absent.
COST_RECORD_FIELDS = frozenset(
    {
        "seq",
        "at",
        "provider",
        "model",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_creation_tokens",
        "cache_creation_1h_tokens",
        "aggregate",
        "reasoning_tokens",
        "usd",
        "priced_by",
        "api",
        "basis",
        "reported_by",
    }
)

#: ``metered`` is absent: only Marcus observing a call itself is metered.
COST_RECORD_BASES = frozenset({"attested", "vendor_usage_block"})

#: ``controller`` is absent: a controller's calls are never a task's spend.
COST_RECORD_REPORTERS = frozenset({"agent", "harness"})

_UNASSIGNED_RUN = "unassigned"


def _shape_error(record: Any) -> Optional[str]:
    """Return why a record cannot become a usage record, or ``None``.

    Parameters
    ----------
    record : Any
        One entry of the report's ``cost`` list.

    Returns
    -------
    Optional[str]
        A reason naming the offending field, or ``None`` when the shape is
        acceptable. Counts, prices and timestamps are checked afterwards by
        :func:`ingest_usage_records`, which owns those rules.
    """
    if not isinstance(record, dict):
        return f"a cost record must be an object, got {type(record).__name__}"
    unknown = sorted(set(record) - COST_RECORD_FIELDS)
    if unknown:
        return (
            f"unknown field {unknown[0]!r}; allowed: {sorted(COST_RECORD_FIELDS)}"
            " (the kernel stamps agent, task, project, run and attribution)"
        )
    seq = record.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, (str, int)) or seq == "":
        return f"seq must be a non-empty string or an integer, got {seq!r}"
    for name in ("at", "provider", "model"):
        value = record.get(name)
        if not isinstance(value, str) or not value.strip():
            return f"{name} must be a non-empty string, got {value!r}"
    # Optional strings are type-checked before anything uses them: an
    # unhashable value would raise inside a set-membership test, and a list
    # would fail the SQLite insert, either of which once dropped the whole
    # batch instead of this one record (Codex P2 on PR #1013).
    for name in ("basis", "reported_by", "api", "priced_by"):
        value = record.get(name)
        if value is not None and not isinstance(value, str):
            return f"{name} must be a string, got {type(value).__name__}"
    aggregate = record.get("aggregate")
    if aggregate is not None and not isinstance(aggregate, bool):
        return f"aggregate must be true or false, got {aggregate!r}"
    basis = record.get("basis", "attested")
    if basis not in COST_RECORD_BASES:
        return f"basis must be one of {sorted(COST_RECORD_BASES)}, got {basis!r}"
    reported_by = record.get("reported_by", "agent")
    if reported_by not in COST_RECORD_REPORTERS:
        return (
            f"reported_by must be one of {sorted(COST_RECORD_REPORTERS)},"
            f" got {reported_by!r}"
        )
    return None


def _usage_record(
    record: Dict[str, Any],
    run_id: str,
    agent_id: str,
    task_id: Optional[str],
    attribution: str = "held",
    default_reporter: str = "agent",
) -> UsageRecord:
    """Build the ingestion record, with the kernel's stamps.

    Parameters
    ----------
    record : Dict[str, Any]
        A cost record that passed :func:`_shape_error`.
    run_id, agent_id : str
        The kernel's stamps.
    task_id : Optional[str]
        The card the call was spent on, or ``None`` for a call with no card.
    attribution : str
        ``"held"``, ``"between_tasks"`` or ``"controller"``.
    default_reporter : str
        The ``reported_by`` a record gets when it does not say.

    Returns
    -------
    UsageRecord
        The record :func:`ingest_usage_records` takes.
    """
    return UsageRecord(
        run_id=run_id,
        agent_id=agent_id,
        seq=str(record["seq"]),
        at=record["at"],
        provider=record["provider"],
        model=record["model"],
        input_tokens=record.get("input_tokens", 0),
        output_tokens=record.get("output_tokens", 0),
        cache_read_tokens=record.get("cache_read_tokens", 0),
        cache_creation_tokens=record.get("cache_creation_tokens", 0),
        cache_creation_1h_tokens=record.get("cache_creation_1h_tokens", 0),
        aggregate=bool(record.get("aggregate", False)),
        reasoning_tokens=record.get("reasoning_tokens"),
        task_id=task_id,
        attribution=attribution,
        api=record.get("api"),
        usd=record.get("usd"),
        basis=record.get("basis", "attested"),
        priced_by=record.get("priced_by"),
        reported_by=record.get("reported_by", default_reporter),
    )


def resolve_report_run(state: Any, agent_id: str) -> Optional[str]:
    """Return the open run a report's cost belongs to, captured up front.

    The report that closes a project's last card can drain the board, and a
    drain closes the run. Read after the report, the run would already be
    gone, so the calls would land under ``"unassigned"`` and stop
    deduplicating against calls already recorded under the real run (Codex
    P2 on PR #1013). ``report_task_progress`` therefore calls this before
    the report can publish anything, and hands the answer to
    :func:`record_report_cost`.

    Parameters
    ----------
    state : Any
        Marcus server state; ``cost_store`` and ``agent_project_map`` are read.
    agent_id : str
        The reporting agent.

    Returns
    -------
    Optional[str]
        The project's open run id, or ``None`` when the agent has no project,
        the server has no cost store, the project has no open run, or the
        lookup fails. Never raises.
    """
    project_id = project_for_agent(agent_id, state)
    store = getattr(state, "cost_store", None)
    if not project_id or store is None:
        return None
    try:
        run_id = store.get_latest_open_run_for_project(project_id)
    except Exception:  # noqa: BLE001 - the capture never fails the report
        return None
    return str(run_id) if run_id else None


def _not_recorded(reason: str) -> Dict[str, Any]:
    """Return the reply for a cost list the kernel did not record."""
    return {"recorded": False, "reason": reason}


def record_report_cost(
    state: Any,
    agent_id: str,
    task_id: str,
    cost: Any,
    accepted: bool,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Record the model calls a worker reported with its progress.

    Parameters
    ----------
    state : Any
        Marcus server state; ``cost_store`` and ``agent_project_map`` are read.
    agent_id : str
        The reporting agent, which is the agent the calls are stamped with.
    task_id : str
        The reported task, which the calls are attributed to.
    cost : Any
        The report's ``cost`` argument, as it arrived: it should be a list
        with one object per model call, and anything else is refused.
    accepted : bool
        Whether the board accepted the report. A refused report records
        nothing.
    run_id : Optional[str]
        The run captured by :func:`resolve_report_run` before the report
        ran. When omitted, the project's open run is looked up now, and
        ``"unassigned"`` is used when there is none.

    Returns
    -------
    Dict[str, Any]
        ``{"recorded": False, "reason": ...}`` when nothing was recorded, or
        ``{"recorded": True, "run_id", "batch_id", "accepted",
        "already_present", "rejected": [{"index", "reason"}]}``, where
        ``index`` is the record's position in ``cost``. Never raises: the
        report's own outcome does not depend on its cost.
    """
    if not isinstance(cost, list):
        return _not_recorded(
            f"cost must be a list of call records, got {type(cost).__name__}"
        )
    if not accepted:
        return _not_recorded(
            "the report was refused, so its cost was not recorded; send these"
            " records again with your next report (records are deduplicated"
            " by seq, so a resend is never counted twice)"
        )
    project_id = project_for_agent(agent_id, state)
    if not project_id:
        return _not_recorded(
            f"agent {agent_id!r} is not registered to a project, so there is"
            " no project to attribute the spend to"
        )
    store = getattr(state, "cost_store", None)
    if store is None:
        return _not_recorded("this server has no cost store")

    try:
        if not run_id:
            run_id = (
                store.get_latest_open_run_for_project(project_id) or _UNASSIGNED_RUN
            )
        return _write_batch(store, project_id, run_id, agent_id, cost, task_id)
    except Exception as error:  # noqa: BLE001 - cost never fails the report
        return _not_recorded(f"the cost store refused the batch: {error}")


def _write_batch(
    store: Any,
    project_id: str,
    run_id: str,
    agent_id: str,
    cost: List[Any],
    task_id: Optional[str],
    attribution: str = "held",
    default_reporter: str = "agent",
) -> Dict[str, Any]:
    """Check each record, write the good ones, and return the receipt.

    Parameters
    ----------
    store : Any
        The cost store.
    project_id, run_id, agent_id : str
        The kernel's stamps for every record of the batch.
    cost : List[Any]
        The caller's records, as they arrived.
    task_id : Optional[str]
        The card the calls were spent on, or ``None``.
    attribution : str
        ``"held"``, ``"between_tasks"`` or ``"controller"``.
    default_reporter : str
        The ``reported_by`` a record gets when it does not say.

    Returns
    -------
    Dict[str, Any]
        The receipt: ``recorded``, ``run_id``, ``batch_id``, ``accepted``,
        ``already_present`` and ``rejected`` (each with ``index``, the
        record's position in ``cost``, and ``reason``).

    Raises
    ------
    Exception
        Whatever the store raises; both callers turn it into a receipt that
        says nothing was recorded.
    """
    rejected: List[Dict[str, Any]] = []
    positions: List[int] = []
    records: List[UsageRecord] = []
    for index, record in enumerate(cost):
        error = _shape_error(record)
        if error is not None:
            rejected.append({"index": index, "reason": error})
            continue
        positions.append(index)
        records.append(
            _usage_record(
                record, run_id, agent_id, task_id, attribution, default_reporter
            )
        )
    ack = ingest_usage_records(store, project_id, records)
    rejected.extend(
        {"index": positions[item.index], "reason": item.reason} for item in ack.rejected
    )
    rejected.sort(key=lambda item: item["index"])
    return {
        "recorded": True,
        "run_id": run_id,
        "batch_id": ack.batch_id,
        "accepted": ack.accepted,
        "already_present": ack.already_present,
        "rejected": rejected,
    }


def record_standalone_cost(
    state: Any,
    agent_id: str,
    cost: Any,
    task_id: Optional[str] = None,
    controller: bool = False,
) -> Dict[str, Any]:
    """Record model calls that arrived outside a progress report (issue #1116).

    The stamps differ from :func:`record_report_cost` in two ways. The card is
    optional, and the attribution follows from it: ``"held"`` with a card,
    ``"between_tasks"`` without, ``"controller"`` for a controlling process
    such as a planner. And the run falls back to the project's most recent
    run when none is open, because a launcher reports a session after it
    ends, when the last completion may already have closed the run.

    Parameters
    ----------
    state : Any
        Marcus server state; ``cost_store`` and ``agent_project_map`` are read.
    agent_id : str
        The registered agent the calls belong to.
    cost : Any
        The ``cost`` argument as it arrived: a list with one object per model
        call, in the record shape of the progress report.
    task_id : Optional[str]
        The card the calls were spent on. The caller, the ``report_cost``
        tool, has already checked that the card is the agent's.
    controller : bool
        True when the caller is a controlling process, not a worker. Its
        calls are recorded under the planner role and never against a card.

    Returns
    -------
    Dict[str, Any]
        The receipt :func:`record_report_cost` returns, or
        ``{"recorded": False, "reason": ...}``. Never raises.
    """
    if not isinstance(cost, list):
        return _not_recorded(
            f"cost must be a list of call records, got {type(cost).__name__}"
        )
    if controller and task_id:
        return _not_recorded(
            "a controller's calls are never charged to a card; send them"
            " without task_id, or send the card's calls without controller"
        )
    project_id = project_for_agent(agent_id, state)
    if not project_id:
        return _not_recorded(
            f"agent {agent_id!r} is not registered to a project, so there is"
            " no project to attribute the spend to"
        )
    store = getattr(state, "cost_store", None)
    if store is None:
        return _not_recorded("this server has no cost store")

    if controller:
        attribution, default_reporter = "controller", "controller"
    elif task_id:
        attribution, default_reporter = "held", "agent"
    else:
        attribution, default_reporter = "between_tasks", "agent"
    try:
        run_id = (
            store.get_latest_open_run_for_project(project_id)
            or store.get_latest_run_for_project(project_id)
            or _UNASSIGNED_RUN
        )
        return _write_batch(
            store,
            project_id,
            str(run_id),
            agent_id,
            cost,
            task_id or None,
            attribution,
            default_reporter,
        )
    except Exception as error:  # noqa: BLE001 - the caller gets a reason
        return _not_recorded(f"the cost store refused the batch: {error}")
