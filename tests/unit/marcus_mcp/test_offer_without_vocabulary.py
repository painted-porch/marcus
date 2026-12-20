"""
Unit tests: the kernel's task offer uses no software-building vocabulary (issue #961).

When an agent asked for work, the kernel used to apply three more rules after
the dependency filter (``apply_board_wide_gates`` in
``src/marcus_mcp/tools/task.py``): it held back cards named "README", and,
on a project that set ``enforce_phase_order``, it held cards behind earlier
software phases (design, implementation, testing). Those rules imported the
software-building extension's vocabulary into the kernel. Step 27 (#960)
found the phase rules switched on for no project, and Larry decided on
2026-12-20 that README cards get their order from the decomposer's edges.

These tests keep the vocabulary out of the offer and pin what an agent is
offered now: whatever the board's own edges allow.
"""

import ast
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

import src.core.task_claimability as task_claimability
import src.marcus_mcp.coordinator.task_type_registration as registration
import src.marcus_mcp.tools.task as task_tools
from src.core.models import Priority, Task, TaskStatus
from src.core.project_registry import ProjectConfig
from src.marcus_mcp.coordinator.drain import compute_board_drain

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
#: The software-building vocabulary modules the offer must not import.
VOCABULARY = {
    "src.integrations.nlp_task_utils",
    "src.integrations.enhanced_task_classifier",
    "src.core.phase_dependency_enforcer",
}
#: The kernel files on the offer path.
OFFER_PATH = (
    "src/marcus_mcp/tools/task.py",
    "src/marcus_mcp/coordinator/drain.py",
)
PROJECT = "p-961"
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _imported_modules(path: Path) -> List[str]:
    """Every module a source file imports, at any depth in it."""
    tree = ast.parse(path.read_text())
    found: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
            found.extend(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
    return found


@pytest.mark.parametrize("relative", OFFER_PATH)
def test_the_offer_path_imports_no_software_vocabulary(relative: str) -> None:
    """Neither file imports the phase enforcer, the classifier or their types."""
    imported = set(_imported_modules(REPO_ROOT / relative))

    assert sorted(imported & VOCABULARY) == []


def test_the_rules_and_their_helpers_are_gone() -> None:
    """The gate, its classification cache, its phase bookkeeping and its switch."""
    left = sorted(
        name
        for module, name in (
            (task_tools, "apply_board_wide_gates"),
            (task_tools, "_classify_task_cached"),
            (task_tools, "_FeaturePhases"),
            (registration, "project_declares_phase_order"),
            (task_claimability, "phase_satisfied_by"),
        )
        if hasattr(module, name)
    )

    assert left == []


def test_a_saved_project_that_names_the_old_switch_still_loads() -> None:
    """A ``projects.json`` written before this change carries the field; it drops."""
    saved = {
        "id": "p1",
        "name": "old",
        "provider": "sqlite",
        "provider_config": {},
        "created_at": "2026-11-06T00:00:00+00:00",
        "last_used": "2026-11-06T00:00:00+00:00",
        "tags": [],
        "enforce_phase_order": True,
    }

    project = ProjectConfig.from_dict(saved)

    assert (project.name, hasattr(project, "enforce_phase_order")) == ("old", False)


def _card(
    card_id: str,
    status: TaskStatus = TaskStatus.TODO,
    *,
    name: Optional[str] = None,
    labels: Optional[List[str]] = None,
    deps: Optional[List[str]] = None,
) -> Task:
    """One card on the board."""
    return Task(
        id=card_id,
        name=name or f"Task {card_id}",
        description="",
        status=status,
        priority=Priority.MEDIUM,
        labels=labels or [],
        dependencies=deps or [],
        estimated_hours=1.0,
        assigned_to=None,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        project_id=PROJECT,
    )


def _state(cards: List[Task]) -> Mock:
    """Server state with just what the drain verdict reads."""
    state = Mock()
    state.project_tasks = cards
    state.tasks_being_assigned = set()
    state.assignment_persistence = Mock()
    state.assignment_persistence.get_all_assigned_task_ids = AsyncMock(
        return_value=set()
    )
    state.lease_manager = Mock()
    state.lease_manager.active_leases = {}
    state.subtask_manager = None
    return state


@pytest.mark.asyncio
async def test_a_readme_card_is_claimable_like_any_other_card() -> None:
    """With nothing done and no edges, both cards can be offered."""
    state = _state([_card("a"), _card("r", name="Write the README")])

    verdict = await compute_board_drain(state, PROJECT)

    assert verdict.tasks_claimable == 2


@pytest.mark.asyncio
async def test_a_later_phase_card_is_claimable_behind_a_blocked_design() -> None:
    """Only the board's edges hold a card back; a shared label holds nothing."""
    state = _state(
        [
            _card(
                "d", TaskStatus.BLOCKED, name="Design payments API", labels=["payments"]
            ),
            _card("i", name="Implement payments endpoint", labels=["payments"]),
        ]
    )

    verdict = await compute_board_drain(state, PROJECT)

    assert (verdict.drained, verdict.tasks_claimable) == (False, 1)
