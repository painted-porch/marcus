"""Agent Management Tools for Marcus MCP.

This module contains tools for managing AI agents in the Marcus system:
- register_agent: Register a new agent with skills and role
- get_agent_status: Get current status and tasks for an agent
- list_registered_agents: List all registered agents
"""

import inspect
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from src.core.event_loop_utils import EventLoopLockManager
from src.core.lease_invariants import DEFAULT_SILENCE_TIMEOUT_MINUTES
from src.core.models import WorkerStatus
from src.core.registration_persistence import record_from_worker
from src.logging.agent_events import log_agent_event
from src.logging.conversation_logger import conversation_logger, log_thinking
from src.marcus_mcp.coordinator.agent_project import project_for_agent
from src.marcus_mcp.coordinator.drain import compute_board_drain
from src.marcus_mcp.project_desk import ProjectView, desk_of

VALID_PRINCIPALS = ("agent", "human")

logger = logging.getLogger(__name__)


async def _persist_registration(
    state: Any, worker: WorkerStatus, project_id: str
) -> None:
    """Write a registration to the roster file, best-effort (ADR-0012 O1).

    A disk hiccup must not stop a worker from starting: the in-memory
    registration already succeeded, so a failure here is logged and the
    worker simply will not survive the next restart.

    Parameters
    ----------
    state : Any
        Marcus server state; nothing happens without
        ``registration_persistence``.
    worker : WorkerStatus
        The registration as stored in ``agent_status``.
    project_id : str
        The project the worker registered for.
    """
    store = getattr(state, "registration_persistence", None)
    if store is None:
        return
    now = datetime.now(timezone.utc)
    try:
        pending = store.save(
            record_from_worker(
                worker, project_id=project_id, registered_at=now, last_seen=now
            )
        )
        if inspect.isawaitable(pending):
            await pending
    except Exception as error:  # noqa: BLE001 - best effort by design
        logger.warning(
            f"Could not persist registration for {worker.worker_id}: {error}. "
            "The worker is registered for this process only."
        )


def _record_identity_change(
    state: Any, agent_id: str, vendor: str, principal: str
) -> None:
    """Record a re-registration that changes vendor or principal.

    Eligibility (#737) reads the worker's self-declared identity at
    offer time, so swapping vendor or principal between registrations
    is the one way to dodge the verify and approve rules. Each such
    change is logged and appended to ``state.identity_changes`` for
    the audit bundle; an identical re-registration records nothing.

    Parameters
    ----------
    state : Any
        Marcus server state instance.
    agent_id : str
        The re-registering worker's id.
    vendor : str
        The newly declared vendor.
    principal : str
        The newly declared principal.
    """
    from datetime import datetime, timezone

    previous = state.agent_status.get(agent_id)
    if previous is None:
        return
    old_vendor = getattr(previous, "vendor", "")
    old_principal = getattr(previous, "principal", "agent")
    if old_vendor == vendor and old_principal == principal:
        return

    log_thinking(
        "marcus",
        f"Identity change at re-registration for {agent_id}: "
        f"vendor {old_vendor!r} -> {vendor!r}, "
        f"principal {old_principal!r} -> {principal!r}",
        {
            "agent_id": agent_id,
            "old_vendor": old_vendor,
            "new_vendor": vendor,
            "old_principal": old_principal,
            "new_principal": principal,
        },
    )
    changes = getattr(state, "identity_changes", None)
    if not isinstance(changes, list):
        changes = []
        try:
            state.identity_changes = changes
        except AttributeError:
            return
    changes.append(
        {
            "agent_id": agent_id,
            "old_vendor": old_vendor,
            "new_vendor": vendor,
            "old_principal": old_principal,
            "new_principal": principal,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )


async def _project_that_uses(
    state: Any, agent_id: str, project_id: str
) -> Optional[str]:
    """
    Name the other project an agent's id is used in, if there is one.

    An id is one agent's on the whole server: a claim, a heartbeat and a record
    name nothing else. Registering it for a second project used to take it away
    from the first without a word, and the agent there got the second project's
    cards from then on (issue #1227).

    Parameters
    ----------
    state : Any
        Marcus server state.
    agent_id : str
        The id that is to be registered.
    project_id : str
        The project it is to be registered for.

    Returns
    -------
    Optional[str]
        The name of the project that uses the id. None when the id is free: it
        is new or this project's own, its project is over or was removed, or
        its agent holds no card and has been silent for as long as would have
        cost it one.
    """
    current = project_for_agent(agent_id, state)
    if current is None or current == project_id:
        return None
    registry = getattr(state, "project_registry", None)
    project = await registry.get_project(current) if registry is not None else None
    if project is None:
        return None
    leases = getattr(state, "lease_manager", None)
    active = getattr(leases, "active_leases", None) or {}
    if any(lease.agent_id == agent_id for lease in active.values()):
        return str(project.name)
    store = getattr(state, "registration_persistence", None)
    seen = store.last_seen(agent_id) if store is not None else None
    silence = getattr(leases, "silence_window", None) or timedelta(
        minutes=DEFAULT_SILENCE_TIMEOUT_MINUTES
    )
    if seen is None or datetime.now(timezone.utc) - seen > silence:
        return None
    desk = await desk_of(state, current)
    if desk is not None:
        try:
            await desk.read(state)
            view = ProjectView(state, desk)
            if (await compute_board_drain(view, current)).drained:
                return None
        except Exception as error:  # noqa: BLE001 - not known to be over
            logger.warning(
                f"Could not read project {current} to see whether it is over: {error}"
            )
    return str(project.name)


#: One registration at a time: whether an id is free and who has it from now on
#: is one step, and the check reads a board.
_REGISTRATIONS = EventLoopLockManager()


async def register_agent(
    agent_id: str,
    name: str,
    role: str,
    skills: List[str],
    state: Any,
    project_id: str = "",
    vendor: str = "",
    principal: str = "agent",
) -> Dict[str, Any]:
    """
    Register a new agent with the Marcus system.

    Parameters
    ----------
    agent_id : str
        Unique identifier for the agent
    name : str
        Display name for the agent
    role : str
        Agent's role (e.g., 'Backend Developer')
    skills : List[str]
        List of agent's technical skills
    state : Any
        Marcus server state instance
    project_id : str
        ID of the project this agent is working on.  Used to scope
        request_next_task results so agents from concurrent experiments
        cannot steal tasks across project boundaries (GH-388).
    vendor : str, default=""
        Which vendor's model the worker runs on (e.g. "perplexity",
        "google", "openai").  Issue #737: eligibility refuses to offer
        a verify task to the claim author's vendor.  Self-declared;
        the identity layer beneath the record asserts it in production.
    principal : str, default="agent"
        Who the worker is: "agent" or "human".  Issue #737: an approve
        task is offered only to a human principal.  Any other value is
        rejected before any state mutation.

    Returns
    -------
    Dict[str, Any]
        Dict with success status, registration details, and project_id.
    """
    async with _REGISTRATIONS.get_lock():
        return await _register(
            agent_id, name, role, skills, state, project_id, vendor, principal
        )


async def _register(
    agent_id: str,
    name: str,
    role: str,
    skills: List[str],
    state: Any,
    project_id: str,
    vendor: str,
    principal: str,
) -> Dict[str, Any]:
    """Register an agent; see :func:`register_agent`, which holds the lock."""
    # Log incoming registration request
    conversation_logger.log_worker_message(
        agent_id,
        "to_pm",
        f"Registering as {role} with skills: {skills}",
        {"name": name, "role": role, "skills": skills, "project_id": project_id},
    )

    try:
        # Log Marcus thinking
        log_thinking(
            "marcus",
            f"New agent registration request from {name}",
            {"agent_id": agent_id, "role": role, "skills": skills},
        )

        # Create worker status with correct field names
        # Validate project_id before any state mutation (P2: keeps
        # registration atomic — no ghost entries on rejected calls).
        # Agents are ephemeral — one project, then terminated (GH-389).
        if not project_id:
            return {
                "success": False,
                "error": (
                    "project_id is required. Agents are ephemeral and must "
                    "register with the project they are working on."
                ),
            }

        owner = await _project_that_uses(state, agent_id, project_id)
        if owner is not None:
            return {
                "success": False,
                "error": (
                    f"register_agent: {agent_id!r} is at work in project "
                    f"{owner!r}. An agent_id is one agent's on the whole server; "
                    "register with another agent_id."
                ),
                "error_code": "agent_id_in_use",
            }

        # Validate principal before any state mutation, same atomicity
        # rule as project_id above (issue #737).
        if principal not in VALID_PRINCIPALS:
            return {
                "success": False,
                "error": (
                    f"Unknown principal '{principal}'. Valid values: "
                    f"{', '.join(VALID_PRINCIPALS)}."
                ),
            }

        # Identity is self-declared, so a re-registration that changes
        # vendor or principal is the one move that dodges eligibility
        # (#737). The pilot accepts that limit, but the change must
        # land on the record so the audit bundle can show it.
        _record_identity_change(state, agent_id, vendor, principal)

        # Idempotent re-registration (ADR-0012 O1): a harness that
        # registers again mid-chore, or after a Marcus restart rehydrated
        # it, keeps the task it holds and its completion count.
        previous_registration = state.agent_status.get(agent_id)

        status = WorkerStatus(
            worker_id=agent_id,
            name=name,
            role=role,
            email=None,
            current_tasks=[],
            completed_tasks_count=0,
            capacity=40,  # Default 40 hours/week
            skills=skills or [],
            availability={
                "monday": True,
                "tuesday": True,
                "wednesday": True,
                "thursday": True,
                "friday": True,
                "saturday": False,
                "sunday": False,
            },
            performance_score=1.0,
            vendor=vendor,
            principal=principal,
        )

        if previous_registration is not None:
            status.current_tasks = list(
                getattr(previous_registration, "current_tasks", []) or []
            )
            status.completed_tasks_count = int(
                getattr(previous_registration, "completed_tasks_count", 0) or 0
            )

        state.agent_status[agent_id] = status

        # Store project scope (GH-388: prevents cross-project task theft).
        if not hasattr(state, "agent_project_map"):
            state.agent_project_map = {}
        state.agent_project_map[agent_id] = project_id

        await _persist_registration(state, status, project_id)

        # Log registration event immediately
        state.log_event(
            "worker_registration",
            {
                "worker_id": agent_id,
                "name": name,
                "role": role,
                "skills": skills,
                "vendor": vendor,
                "principal": principal,
                "source": "mcp_client",
                "target": "marcus",
            },
        )

        # Log conversation event for visualization
        log_agent_event(
            "worker_registration",
            {"worker_id": agent_id, "name": name, "role": role, "skills": skills},
        )

        # Log decision
        conversation_logger.log_pm_decision(
            decision=f"Register agent {name}",
            rationale="Agent skills match project requirements",
            confidence_score=0.95,
            decision_factors={
                "skills_match": True,
                "capacity_available": True,
                "role_needed": True,
            },
        )

        # Log response
        conversation_logger.log_worker_message(
            agent_id,
            "from_pm",
            f"Registration successful. Welcome {name}!",
            {"status": "registered"},
        )

        # Emit agent_registered telemetry (Marcus #416, Stage 5A of
        # #9).  Ships role + skills (user-controlled labels per
        # docs/telemetry.md disclosure note) and agent_model.  Does
        # NOT ship agent name or agent_id (those can identify a
        # human).  Helper swallows its own errors.
        try:
            from src.telemetry.events import fire_agent_registered

            fire_agent_registered(role=role, skills=skills or [])
        except Exception:  # noqa: BLE001
            pass

        return {
            "success": True,
            "message": f"Agent {name} registered successfully",
            "agent_id": agent_id,
            "project_id": project_id,
        }

    except Exception as e:
        conversation_logger.log_worker_message(
            agent_id, "from_pm", f"Registration failed: {str(e)}", {"error": str(e)}
        )
        return {"success": False, "error": str(e)}


async def get_agent_status(agent_id: str, state: Any) -> Dict[str, Any]:
    """
    Get status and current assignment for an agent.

    Parameters
    ----------
    agent_id : str
        The agent's unique identifier
    state : Any
        Marcus server state instance

    Returns
    -------
    Dict[str, Any]
        Dict with agent status, current tasks, and assignment details
    """
    try:
        agent = state.agent_status.get(agent_id)
        if agent:
            result = {
                "success": True,
                "agent": {
                    "id": agent.worker_id,
                    "project_id": project_for_agent(agent.worker_id, state),
                    "name": agent.name,
                    "role": agent.role,
                    "skills": agent.skills,
                    "status": (
                        "working" if len(agent.current_tasks) > 0 else "available"
                    ),
                    "current_tasks": [t.id for t in agent.current_tasks],
                    "total_completed": agent.completed_tasks_count,
                    "performance_score": agent.performance_score,
                },
            }

            # Add current assignment details if any
            if len(agent.current_tasks) > 0 and agent.worker_id in state.agent_tasks:
                assignment = state.agent_tasks[agent.worker_id]
                result["current_assignment"] = {
                    "task_id": assignment.task_id,
                    "task_name": assignment.task_name,
                    "assigned_at": assignment.assigned_at.isoformat(),
                    "instructions": assignment.instructions,
                }

            return result
        else:
            return {"success": False, "message": f"Agent {agent_id} not found"}

    except Exception as e:
        return {"success": False, "error": str(e)}


async def list_registered_agents(state: Any) -> Dict[str, Any]:
    """
    List all registered agents and their current status.

    Parameters
    ----------
    state : Any
        Marcus server state instance

    Returns
    -------
    Dict[str, Any]
        Dict with list of all agents and their details
    """
    try:
        agents = []
        for agent in list(state.agent_status.values()):
            agents.append(
                {
                    "id": agent.worker_id,
                    "project_id": project_for_agent(agent.worker_id, state),
                    "name": agent.name,
                    "role": agent.role,
                    "status": (
                        "working" if len(agent.current_tasks) > 0 else "available"
                    ),
                    "skills": agent.skills,
                    "current_tasks": [t.id for t in agent.current_tasks],
                    "total_completed": agent.completed_tasks_count,
                }
            )

        return {"success": True, "agents": agents, "total": len(agents)}

    except Exception as e:
        return {"success": False, "error": str(e)}
