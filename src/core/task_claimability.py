"""
Dependency-gate claimability rules shared by selection and gridlock detection.

Issue #629: the terminal integration-verification task depends on every implementer
task. The availability filter used to require every dependency to be
strictly DONE, so a single BLOCKED upstream froze the integration task
forever and the project hung at "almost done" with no recovery path.
The gridlock detector duplicated the same strict rule, so it would also
mis-classify that state as gridlock.

This module is the single home for the rule so the selector
(``src/marcus_mcp/tools/task.py``) and the detector
(``src/core/gridlock_detector.py``) cannot drift apart. It lives in
``src/core`` because the detector must not import from the MCP tools
layer.
"""

from typing import Dict, List, Optional, Set, Tuple

from src.core.models import Task, TaskStatus

# Best-effort integration claim floor (issue #629). For the integration
# task ONLY, a dependency set is satisfiable when every upstream is
# SETTLED (DONE, or BLOCKED — a terminal state after #667/#651) and at
# least this fraction of them is DONE. Below the floor the project is
# too broken for integration to be meaningful; the circuit breaker /
# gridlock paths own that case.
BEST_EFFORT_MIN_DONE_FRACTION = 0.8

SETTLED_FOR_BEST_EFFORT = {TaskStatus.DONE, TaskStatus.BLOCKED, TaskStatus.DECLINED}


#: The ``source_context`` key that marks a card as a verification check: a
#: card whose done means "the work it checks passed". Written by the software
#: decomposer's verification cards (``src/integrations/verification_cards.py``,
#: issue #966). Such a dependency is settled only when it is DONE, even for a
#: best-effort integration card: a blocked or declined check is unverified
#: work, not a dead lane (Codex P2 on PR #1147).
VERIFICATION_CHECK_KEY = "verification_check"

#: The type of the card that settles two completions of one task (ADR-0012
#: D11), on a board whose declaration names it (``verification_cards``).
RECONCILIATION_TYPE = "reconciliation"


def _is_verification_check(task: Optional[Task]) -> bool:
    """Say whether a card is marked as a verification check."""
    context = getattr(task, "source_context", None)
    return isinstance(context, dict) and context.get(VERIFICATION_CHECK_KEY) is True


def is_integration_task(task: Task) -> bool:
    """Detect whether a task is an integration verification task.

    Integration verification tasks are produced by
    ``IntegrationTaskGenerator.create_integration_task`` and carry the
    ``"type:integration"`` label as a stable type marker.

    Parameters
    ----------
    task : Task
        Task to inspect.

    Returns
    -------
    bool
        True if the task carries ``type:integration`` in its labels.
        Defensive: returns False if labels is missing or not a sequence.
    """
    labels = getattr(task, "labels", None)
    if not labels:
        return False
    try:
        return "type:integration" in labels
    except TypeError:
        return False


def deps_allow_claim(
    task: Task,
    resolved_deps: List[str],
    tasks_by_id: Dict[str, Task],
) -> Tuple[bool, List[Dict[str, str]]]:
    """Decide claimability of ``task`` given its dependency states (#629).

    Ordinary tasks keep the strict gate: every dependency must be DONE.
    Integration tasks (``is_integration_task``) claim best-effort: every
    dependency must be settled (DONE or BLOCKED) and the DONE fraction
    must be at least ``BEST_EFFORT_MIN_DONE_FRACTION``. TODO and
    IN_PROGRESS upstreams are live work — integration keeps waiting for
    them; an unknown dependency id cannot be proven settled and blocks
    the claim.

    Parameters
    ----------
    task : Task
        The candidate task being filtered for availability.
    resolved_deps : List[str]
        The task's dependency ids after slug resolution.
    tasks_by_id : Dict[str, Task]
        Project tasks indexed by id.

    Returns
    -------
    Tuple[bool, List[Dict[str, str]]]
        ``(claimable, degraded_upstreams)``. ``degraded_upstreams`` is
        non-empty only for a best-effort integration claim: one
        ``{"id", "name", "status"}`` record per non-DONE upstream, so the
        assignment can tell the agent exactly which lanes never finished
        (Invariant #2 — Marcus provides the state, the agent decides).
    """
    if not resolved_deps:
        return True, []

    dep_tasks = [tasks_by_id.get(dep_id) for dep_id in resolved_deps]

    if not is_integration_task(task):
        all_done = all(
            dep is not None and dep.status == TaskStatus.DONE for dep in dep_tasks
        )
        return all_done, []

    if any(
        dep is None or dep.status not in SETTLED_FOR_BEST_EFFORT for dep in dep_tasks
    ):
        return False, []
    if any(
        _is_verification_check(dep)
        and dep is not None
        and dep.status != TaskStatus.DONE
        for dep in dep_tasks
    ):
        return False, []

    done_count = sum(
        1 for dep in dep_tasks if dep is not None and dep.status == TaskStatus.DONE
    )
    if done_count / len(resolved_deps) < BEST_EFFORT_MIN_DONE_FRACTION:
        return False, []

    degraded = [
        {"id": dep.id, "name": dep.name, "status": dep.status.value}
        for dep in dep_tasks
        if dep is not None and dep.status != TaskStatus.DONE
    ]
    return True, degraded


def build_slug_to_id(tasks: List[Task]) -> Dict[str, str]:
    """Map design-task slugs to board ids for dependency resolution.

    Bundled design tasks are created with slug ids like
    ``design_productivity_tools`` and get replaced with board ids when
    synced. Dependencies still reference the slug, so both the assignment
    filter and the drain verdict resolve slugs before gating.

    Parameters
    ----------
    tasks : List[Task]
        The (project-scoped) tasks to index.

    Returns
    -------
    Dict[str, str]
        ``slug -> task id`` for every design task that carries a domain label.
    """
    slug_to_id: Dict[str, str] = {}
    for task in tasks:
        labels = getattr(task, "labels", None) or []
        if not (task.name and "Design" in task.name and len(labels) >= 3):
            continue
        domain_labels = [
            label for label in labels if label.lower() not in ("design", "architecture")
        ]
        if domain_labels:
            domain = domain_labels[-1]
            slug_to_id[f"design_{domain.lower().replace(' ', '_')}"] = str(task.id)
    return slug_to_id


def resolve_dependency_ids(task: Task, slug_to_id: Dict[str, str]) -> List[str]:
    """Return a task's dependency ids with design slugs resolved.

    Parameters
    ----------
    task : Task
        The task whose dependencies are read.
    slug_to_id : Dict[str, str]
        From :func:`build_slug_to_id`.

    Returns
    -------
    List[str]
        Dependency ids, slugs replaced where a mapping exists.
    """
    return [slug_to_id.get(dep_id, dep_id) for dep_id in (task.dependencies or [])]


# Issue #900: the coordinator's own name as a card's assignee. Design ghosts
# are born DONE with this assignee (``src/integrations/nlp_tools.py``); one
# left TODO is coordinator-owned residue that agents are never offered (the
# eligibility filter's call), but it is still stranded by the rule below,
# so the drain verdict and the status tool count it instead of treating it
# as live work.
COORDINATOR_ASSIGNEE = "Marcus"


def is_stranded_assignment(task: Task, held: Set[str]) -> bool:
    """
    Return True when ``task`` is TODO, names an assignee, and nothing holds it.

    Issue #900. The kernel's own definition of "held" is a live lease, a
    reservation while an assignment is in flight, or a persisted assignment
    row; ``held`` is the set of task ids with any of those. Every kernel
    path that resets a card to TODO also clears its assignee (lease
    recovery, ``unassign_task``, ``request_task_redo``, decline, the
    verification retry), so a TODO card that still names one and is held
    by nothing is residue left by something outside those paths: an
    external board edit, a best-effort adapter that ignored the clear, or
    a design ghost whose completion never landed. A card someone is working
    on is IN_PROGRESS with its assignee, written in one update, so this
    never fires for live work.

    Parameters
    ----------
    task : Task
        The card to test.
    held : Set[str]
        Task ids the kernel holds: leased, reserved or persisted.

    Returns
    -------
    bool
        True for a stranded card. Ownership-blind: whether to OFFER such a
        card (never for ``COORDINATOR_ASSIGNEE``) is the caller's decision.
    """
    return (
        task.status == TaskStatus.TODO
        and bool(task.assigned_to)
        and task.id not in held
    )
