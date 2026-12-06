"""
Unit tests that the kernel knows no extension's task-type names (#941).

Marcus is a coordinator where AI agents pull cards from a shared board.
The kernel used to recognise three card types by name, ``find``,
``verify`` and ``synthesize``, which are the citation verifier's words:
a card with one of those names was evidence-gated, protected from
self-checking, given a cut-down context and read for the case answer,
even on a project that never declared it.  A project that declared the
same roles under other names got some of those rules and silently lost
others.

From #941 every one of those rules follows the project's task-type
declaration (``options.task_type_registrations``, ADR-0013 K2) and
nothing else.  An undeclared ``verify`` card is an ordinary card, and a
declared verifier named anything at all gets the verifier's rules.
The approval card stays a kernel rule (only a human principal may close
one), so ``approve`` is the one name the kernel still knows.
"""

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import Mock, patch

import pytest

from src.core.models import Priority, Task, TaskStatus, WorkerStatus
from src.core.persistence import MemoryPersistence, Persistence
from src.core.project_registry import ProjectConfig, ProjectRegistry
from src.marcus_mcp.coordinator.eligibility import is_eligible
from src.marcus_mcp.tools import task as task_module
from src.marcus_mcp.tools.audit_tools import export_case
from src.marcus_mcp.tools.context import get_task_context

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[3] / "src"

#: A declaration that uses none of the old built-in names.
OTHER_NAMES: Dict[str, Dict[str, Any]] = {
    "claim": {"evidence_schema": {"type": "object", "required": ["claim"]}},
    "check": {
        "evidence_schema": {"type": "object", "required": ["verdict"]},
        "verifies_task_type": "claim",
    },
    "summarize": {"evidence_schema": {"type": "object", "required": ["answer"]}},
}


def _task(
    task_id: str,
    task_type: str,
    *,
    dependencies: Optional[List[str]] = None,
    status: TaskStatus = TaskStatus.TODO,
    assigned_to: Optional[str] = None,
    inputs: Optional[Dict[str, Any]] = None,
    evidence: Optional[Dict[str, Any]] = None,
    labels: Optional[List[str]] = None,
) -> Task:
    """Build a minimal card."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name=f"Task {task_id}",
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=assigned_to,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        dependencies=dependencies or [],
        labels=labels or [],
        task_type=task_type,
        inputs=inputs or {},
        source_context={"evidence": evidence} if evidence else None,
    )


def _worker(worker_id: str, vendor: str) -> WorkerStatus:
    """Build a registered agent."""
    return WorkerStatus(
        worker_id=worker_id,
        name=worker_id,
        role="worker",
        email=None,
        current_tasks=[],
        completed_tasks_count=0,
        capacity=40,
        skills=[],
        availability={},
        vendor=vendor,
        principal="agent",
    )


async def _state(
    tasks: List[Task],
    registrations: Optional[Dict[str, Dict[str, Any]]],
    workers: Optional[List[WorkerStatus]] = None,
) -> Mock:
    """Build server state whose active project declares ``registrations``.

    ``None`` means a project with no declaration at all.
    """
    registry = ProjectRegistry(Persistence(MemoryPersistence()))
    now = datetime.now(timezone.utc)
    await registry.add_project(
        ProjectConfig(
            id="proj-1",
            name="a-project",
            provider="sqlite",
            provider_config={},
            created_at=now,
            last_used=now,
            task_type_registrations=registrations or {},
        )
    )
    state = Mock()
    state.subtask_manager = None
    state.context = None
    state.project_tasks = tasks
    state.project_registry = registry
    state.agent_status = {w.worker_id: w for w in workers or []}
    return state


class TestAnUndeclaredTypeIsOrdinary:
    """A card named find, verify or synthesize on a project that declares nothing."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("task_type", ["find", "verify", "synthesize"])
    async def test_it_closes_without_evidence(self, task_type: str) -> None:
        """The evidence gate does not apply to an undeclared type."""
        card = _task("c-1", task_type)
        state = await _state([card], None)

        response = await task_module._apply_typed_evidence_gate(
            card, "agent-1", None, state
        )

        assert response is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("task_type", ["find", "verify", "synthesize"])
    async def test_its_evidence_is_not_recorded(self, task_type: str) -> None:
        """Only a declared type's evidence is written to the record and handed off."""
        state = await _state([], None)

        recorded = task_module._task_type_is_evidence_recorded(task_type, state, None)

        assert recorded is False

    @pytest.mark.asyncio
    async def test_a_verify_card_is_offered_to_the_author_of_its_dependency(
        self,
    ) -> None:
        """No self-check exclusion: nothing declared that verify checks find."""
        find = _task("f-1", "find", status=TaskStatus.DONE, assigned_to="author")
        verify = _task("v-1", "verify", dependencies=["f-1"])
        author = _worker("author", "anthropic")
        state = await _state([find, verify], None, [author])

        eligible, _ = is_eligible(author, verify, state)

        assert eligible is True

    @pytest.mark.asyncio
    async def test_a_verify_card_gets_the_ordinary_context(self) -> None:
        """The verifier's cut-down context is for declared verifiers only.

        With the Context system off, the ordinary path answers that it is
        not enabled; the verifier's path would have answered with inputs.
        """
        verify = _task("v-1", "verify", inputs={"claim": "x"})
        state = await _state([verify], None)

        with patch("src.marcus_mcp.tools.context.log_agent_event"):
            result = await get_task_context("v-1", state)

        assert "inputs" not in (result.get("context") or {})


class TestADeclaredTypeWithAnotherNameGetsEveryRule:
    """A project that declares claim -> check -> summarize."""

    @pytest.mark.asyncio
    async def test_the_declared_verifier_sees_only_its_inputs(self) -> None:
        """K12 independence: a declared verifier's context is its inputs alone."""
        check = _task("k-1", "check", dependencies=["c-1"], inputs={"claim": "x"})
        state = await _state([check], OTHER_NAMES)

        with patch("src.marcus_mcp.tools.context.log_agent_event"):
            result = await get_task_context("k-1", state)

        assert result["context"] == {
            "is_subtask": False,
            "task_type": "check",
            "inputs": {"claim": "x"},
        }

    @pytest.mark.asyncio
    async def test_the_case_answer_comes_from_whichever_card_reported_one(
        self,
    ) -> None:
        """export_case reads ``answer`` from the evidence, whatever the card's type."""
        labels = ["case:c1"]
        claim = _task(
            "c-1",
            "claim",
            status=TaskStatus.DONE,
            evidence={"claim": "x"},
            labels=labels,
        )
        summary = _task(
            "s-1",
            "summarize",
            dependencies=["c-1"],
            status=TaskStatus.DONE,
            evidence={"answer": {"status": "verified"}},
            labels=labels,
        )
        state = await _state([claim, summary], OTHER_NAMES)
        state.cost_store = None
        state.eligibility_refusals = []
        state.identity_changes = []

        bundle = await export_case("c1", state)

        assert bundle["summary"]["answer"] == {"status": "verified"}


class TestTheKernelNamesNoExtensionType:
    """A source guard: no kernel module compares a card to an extension's word."""

    def test_no_kernel_module_names_find_verify_or_synthesize(self) -> None:
        """No literal find/verify/synthesize used as a task type under ``src/``."""
        pattern = re.compile(
            r"""(task_type\s*(==|!=)\s*["'](find|verify|synthesize)["'])"""
            r"""|(["'](find|verify|synthesize)["']\s*(==|!=)\s*\w*task_type)"""
            r"""|(_TYPE\s*=\s*["'](find|verify|synthesize)["'])"""
            r"""|(\{\s*["']find["']\s*,\s*["']verify["'])"""
        )

        offenders = sorted(
            f"{path.relative_to(SRC)}:{number}"
            for path in SRC.rglob("*.py")
            for number, line in enumerate(path.read_text().splitlines(), 1)
            if pattern.search(line)
        )

        assert not offenders, f"these name an extension's task type: {offenders}"
