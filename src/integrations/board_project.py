"""Make a new project on a board, out of a list of cards.

``write_project`` gives the project a place on the board, writes its cards and
its About card, and records how long the planning took. The list it writes is
the same whoever made it: the caller (``options.tasks``), or the planner, for a
project that was described. A :class:`Plan` is that list, with what its maker
says about the project.

This is kernel code. It loads nothing of the planner; the caller hands it a
function that makes the plan (issue #1058).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

from src.core.error_framework import (
    BusinessLogicError,
    ErrorContext,
    MarcusBaseError,
    error_context,
)
from src.core.error_responses import handle_mcp_tool_error
from src.core.models import ABOUT_SOURCE_TYPE, Priority, Task, TaskStatus
from src.core.paths import marcus_db_path
from src.core.perf_instrumentation import PhaseTimer
from src.integrations.card_writer import card_data, write_cards
from src.integrations.seeded_tasks import build_seeded_tasks
from src.integrations.verification_cards import (
    KEPT_OPTION_KEY,
    OPTION,
    apply_option,
    no_checks_warning,
    option_on,
)
from src.logging.agent_events import log_agent_event

logger = logging.getLogger(__name__)

#: The labels a project's ``phases`` are read from.
PHASE_LABELS = frozenset(
    {"infrastructure", "backend", "frontend", "testing", "deployment"}
)


@dataclass
class Plan:
    """
    The cards of a project, and what their maker says about it.

    Attributes
    ----------
    specs : List[Dict[str, Any]]
        The cards, as ``options.tasks`` lists them (``seeded_tasks``).
    made_by : str, optional
        ``"explicit"`` for a caller's own list; else how it was planned.
    warning : str, optional
        What to tell whoever asked. None lets the kernel look at the cards.
    domain, structural_category, detected_tech_stack
        The kind of project, for statistics.
    intent_fidelity_score, coverage_before_fill, coverage_after_fill
        How well the cards cover what was asked, when that was measured.
    """

    specs: List[Dict[str, Any]]
    made_by: Optional[str] = "explicit"
    warning: Optional[str] = None
    domain: str = "unknown"
    structural_category: str = "unknown"
    detected_tech_stack: List[str] = field(default_factory=list)
    intent_fidelity_score: Optional[float] = None
    coverage_before_fill: Optional[float] = None
    coverage_after_fill: Optional[float] = None


#: Makes the plan, given the project's id on the board.
PlanMaker = Callable[[Optional[str]], Awaitable[Plan]]


def seeded_plan(options: Dict[str, Any]) -> Plan:
    """
    Return the plan of a caller who listed the cards.

    Parameters
    ----------
    options : Dict[str, Any]
        ``create_project``'s options, with ``tasks``.

    Returns
    -------
    Plan
        The caller's list, as it is.
    """
    return Plan(specs=options["tasks"])


async def write_project(
    board: Any,
    *,
    description: str,
    project_name: str,
    options: Dict[str, Any],
    make_plan: PlanMaker,
) -> Dict[str, Any]:
    """
    Make a project on a board.

    Parameters
    ----------
    board : Any
        A board of its own for the project, connected.
    description : str
        What was asked for; the About card says it.
    project_name : str
        The project's name.
    options : Dict[str, Any]
        ``create_project``'s options, already checked.
    make_plan : PlanMaker
        Makes the plan, once the project has its place on the board.

    Returns
    -------
    Dict[str, Any]
        ``create_project``'s reply, or a refusal that says what went wrong.
    """
    timer = PhaseTimer()
    project_id: Optional[str] = None
    started = datetime.now(timezone.utc)
    ended: Optional[datetime] = None
    log_agent_event(
        "planning_start",
        {"project_name": project_name, "description_length": len(description)},
    )
    try:
        project_id = await _make_room(board, project_name, options)
        timer.mark("kanban_setup")
        plan = await make_plan(project_id)
        listed = build_seeded_tasks(
            plan.specs,
            project_name,
            declared_types=options.get("task_type_registrations"),
        )
        cards = apply_option(listed, options)
        timer.mark("planning")

        with error_context(
            "kanban_task_creation",
            custom_context={"project_name": project_name, "task_count": len(cards)},
        ):
            made = await write_cards(
                board, cards, project_id, has_checks=option_on(options)
            )
            ended = datetime.now(timezone.utc)
            log_agent_event(
                "planning_end", {"project_name": project_name, "task_count": len(made)}
            )
            about = about_card(description, project_name, cards, options)
            about_made = await board.create_task(card_data(about))
        await _record_what_is_done(cards, made, about, about_made, project_id)
        timer.mark("kanban_persist")

        reply = _reply(project_name, plan, cards, [*made, about_made])
        warning = (
            no_checks_warning(listed, options) if plan.warning is None else plan.warning
        )
        if warning:
            logger.warning("Project '%s': %s", project_name, warning)
            reply["warnings"] = [warning]
    except Exception as error:  # noqa: BLE001 - every failure is told
        if ended is not None:
            await _record_planning(project_name, project_id, started, ended, error)
        return _refusal(error, description, project_name, options)

    await _record_planning(project_name, project_id, started, ended)
    timer.mark("total")
    logger.info(
        f"write_project timing: project_name={project_name!r} "
        f"task_count={len(cards)} total_ms={timer.total_ms()} "
        f"phases={timer.to_phase_durations()}"
    )
    return reply


async def _make_room(
    board: Any, project_name: str, options: Dict[str, Any]
) -> Optional[str]:
    """
    Give the new project a place of its own on the board.

    Returns
    -------
    Optional[str]
        The project's id on a SQLite board; the other boards' ids are not the
        ones Marcus's records use.
    """
    from src.config.marcus_config import get_config

    provider = options.get("provider", get_config().kanban.provider or "sqlite")
    if provider == "sqlite":
        await board.auto_setup_project(
            project_name=project_name,
            board_name="Main Board",
            project_root=options.get("project_root"),
        )
        return getattr(board, "project_id", None)

    from src.integrations.project_auto_setup import ProjectAutoSetup

    client = getattr(board, "client", board)
    client.project_id = client.board_id = None
    config = await ProjectAutoSetup().setup_new_project(
        kanban_client=client,
        provider=provider,
        project_name=project_name,
        options=options,
    )
    logger.info(f"Created new {provider} project: {config.provider_config}")
    return None


def about_card(
    description: str, project_name: str, cards: Sequence[Task], options: Dict[str, Any]
) -> Task:
    """
    Return the card that says what the project is.

    Parameters
    ----------
    description : str
        What was asked for.
    project_name : str
        The project's name.
    cards : Sequence[Task]
        The project's cards; each is listed.
    options : Dict[str, Any]
        ``create_project``'s options. How the cards are checked is kept on this
        card, where cards added later learn it (issue #1202).

    Returns
    -------
    Task
        The card, done, so that no agent takes it.
    """
    listed = "".join(
        f"### {number}. {card.name}\n"
        f"**Description:** {card.description}\n"
        f"**Estimated Hours:** {card.estimated_hours}\n"
        f"**Labels:** {', '.join(card.labels)}\n\n"
        for number, card in enumerate(cards, 1)
    )
    context: Dict[str, Any] = {"project_name": project_name}
    if option_on(options):
        context[KEPT_OPTION_KEY] = options[OPTION]
    now = datetime.now(timezone.utc)
    return Task(
        id="about_project",
        name=f"About: {project_name}",
        description=(
            f"# {project_name} - Project Overview\n\n"
            f"## Original Description\n\n{description}\n\n"
            f"## Generated Tasks\n\n{listed}\n\n---\n"
            "*This card provides an overview of the project and is not "
            "assignable to agents.*\n"
        ),
        status=TaskStatus.DONE,
        priority=Priority.LOW,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=0,
        labels=["documentation"],
        source_type=ABOUT_SOURCE_TYPE,
        source_context=context,
    )


async def _store(collection: str, key: str, row: Dict[str, Any]) -> None:
    """Keep a row in the history."""
    from src.core.persistence import SQLitePersistence

    await SQLitePersistence(db_path=marcus_db_path()).store(collection, key, row)


async def _record_what_is_done(
    cards: Sequence[Task],
    made: Sequence[Task],
    about: Task,
    about_made: Task,
    project_id: Optional[str],
) -> None:
    """Record the cards that start done as done, or Cato would not show them.

    A failure is logged and goes no further: the cards are on the board.
    """
    now = datetime.now(timezone.utc).isoformat()

    async def done(card: Task, card_id: str, by: str) -> None:
        await _store(
            "task_outcomes",
            f"{card_id}_{by}_{now}",
            {
                "task_id": card_id,
                "agent_id": by,
                "task_name": card.name,
                "estimated_hours": card.estimated_hours,
                "actual_hours": 0.0,
                "success": True,
                "blockers": [],
                "started_at": now,
                "completed_at": now,
            },
        )

    try:
        about_id = str(about_made.id)
        await _store(
            "task_metadata",
            about_id,
            {
                "task_id": about_id,
                "name": about.name,
                "description": about.description,
                "priority": about.priority.value,
                "estimated_hours": about.estimated_hours,
                "labels": about.labels,
                "dependencies": [],
                "project_id": project_id,
                "created_at": now,
            },
        )
        await done(about, about_id, "system")
        for card, new in zip(cards, made):
            if card.status == TaskStatus.DONE:
                await done(card, str(new.id), "Marcus")
    except Exception as error:  # noqa: BLE001
        logger.warning(f"Failed to record the cards that start done: {error}")


async def _record_planning(
    project_name: str,
    project_id: Optional[str],
    started: datetime,
    ended: datetime,
    error: Optional[Exception] = None,
) -> None:
    """Record the planning, which Cato draws as a bar of Marcus's own.

    Written when the project is there or has failed, so the bar tells which.
    """
    planning = f"planning_{uuid.uuid4().hex[:12]}"
    name = f"Marcus Planning: {project_name}"
    begin, end = started.isoformat(), ended.isoformat()
    try:
        await _store(
            "task_metadata",
            planning,
            {
                "task_id": planning,
                "name": name,
                "description": (
                    "LLM synthesis, task decomposition, and board "
                    "setup before agents begin parallel work."
                ),
                "priority": "high",
                "estimated_hours": 0.0,
                "labels": ["planning", "coordination"],
                "dependencies": [],
                "project_id": project_id,
                "created_at": begin,
            },
        )
        await _store(
            "task_outcomes",
            f"{planning}_Marcus_{end}",
            {
                "task_id": planning,
                "agent_id": "Marcus",
                "task_name": name,
                "estimated_hours": 0.0,
                "actual_hours": (ended - started).total_seconds() / 3600,
                "started_at": begin,
                "completed_at": end,
                "success": error is None,
                "blockers": [str(error)] if error else [],
            },
        )
    except Exception as failure:  # noqa: BLE001
        logger.warning(f"Failed to record the planning: {failure}")


def _reply(
    project_name: str, plan: Plan, cards: Sequence[Task], made: Sequence[Task]
) -> Dict[str, Any]:
    """
    Put together ``create_project``'s reply.

    Parameters
    ----------
    project_name : str
        The project's name.
    plan : Plan
        What the cards came from.
    cards : Sequence[Task]
        The cards as they were written, without the About card.
    made : Sequence[Task]
        Every card on the board, the About card too.

    Returns
    -------
    Dict[str, Any]
        The reply. The kernel contract names the fields a caller may rely on.
    """
    from src.marcus_mcp.coordinator.scheduler import calculate_optimal_agents

    try:
        recommended_agents = calculate_optimal_agents(list(cards)).optimal_agents
    except Exception as error:  # noqa: BLE001 - it is only advice
        logger.warning(f"[scheduling] CPM failed, recommending no number: {error}")
        recommended_agents = 0
    hours = sum(card.estimated_hours or 0 for card in cards)
    risk = "high" if len(made) > 50 else "medium" if len(made) > 20 else "low"
    return {
        "success": True,
        "project_name": project_name,
        "tasks_created": len(made),
        "task_ids": [str(card.id) for card in made],
        "task_breakdown": {"total": len(made), **_kinds(cards)},
        "phases": sorted({x for card in cards for x in card.labels} & PHASE_LABELS),
        # Two at work, eight hours a day.
        "estimated_days": int(hours / (8 * 2)),
        "dependencies_mapped": sum(len(card.dependencies) for card in cards),
        "risk_level": risk,
        "recommended_agents": recommended_agents,
        "confidence": 0.85,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "actual_decomposer": plan.made_by,
        "domain": plan.domain,
        "structural_category": plan.structural_category,
        "detected_tech_stack": plan.detected_tech_stack,
        "intent_fidelity_score": plan.intent_fidelity_score,
        "coverage_before_fill": plan.coverage_before_fill,
        "coverage_after_fill": plan.coverage_after_fill,
    }


def _kinds(cards: Sequence[Task]) -> Dict[str, int]:
    """
    Count the cards by the kind of software work they look like.

    The classifier belongs to software building and leaves with the planner in
    step 63 (issue #992); this count, which the contract does not promise,
    leaves with it.
    """
    from src.integrations.enhanced_task_classifier import EnhancedTaskClassifier

    classifier = EnhancedTaskClassifier()
    kinds: Dict[str, int] = {}
    for card in cards:
        kind = classifier.classify(card).value
        kinds[kind] = kinds.get(kind, 0) + 1
    return kinds


def _refusal(
    error: Exception, description: str, project_name: str, options: Dict[str, Any]
) -> Dict[str, Any]:
    """Turn what went wrong into the tool's reply."""
    if not isinstance(error, MarcusBaseError):
        error = BusinessLogicError(
            f"Unexpected error during project creation: {error}",
            context=ErrorContext(
                operation="create_project",
                integration_name="board_project",
                custom_context={"project_name": project_name},
            ),
        )
    logger.error(f"Project '{project_name}' was not created: {error}")
    return handle_mcp_tool_error(
        error,
        "create_project",
        {"description": description, "project_name": project_name, "options": options},
    )
