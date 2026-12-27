"""
Unit tests: a card type may declare which roles and skills may take it (issue #1115).

An agent registers with a ``role`` and ``skills``. Until #1115 the kernel
recorded both and enforced neither, so a project could not keep heavy
cards for its strong-model agents. A project's task-type declaration
(``task_type_registrations``) may now name, per card type:

- ``offered_to_roles``: the agent's registered role must be one of these;
- ``required_skills``: the agent's registered skills must include all of these.

Names are compared after trimming and ignoring case. A card type that
names neither key is offered as before. These tests cover the rule in
``is_eligible`` and the declaration check in ``project_registry``.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import Mock

import pytest

from src.core.error_framework import InvalidConfigurationError
from src.core.models import Priority, Task, TaskStatus, WorkerStatus
from src.core.persistence import MemoryPersistence, Persistence
from src.core.project_registry import (
    ProjectConfig,
    ProjectRegistry,
    validate_task_type_registrations,
)
from src.integrations.verification_cards import CONTRACT_KEY
from src.marcus_mcp.coordinator.eligibility import (
    filter_eligible_tasks,
    is_eligible,
    nobody_may_check,
)
from tests.utils.task_types import declaring_registry

pytestmark = pytest.mark.unit

NEST: Dict[str, Dict[str, Any]] = {
    "repair": {"offered_to_roles": ["major"]},
    "forage": {"offered_to_roles": ["media", "major"]},
    "feed": {"offered_to_roles": [" Minor "]},
    "migrate": {"required_skills": ["sql", "postgres"]},
    "plain": {},
}


def _card(card_id: str, task_type: str, project_id: Optional[str] = None) -> Task:
    """One TODO card of a given type."""
    now = datetime.now(timezone.utc)
    return Task(
        id=card_id,
        name=f"Card {card_id}",
        description="",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        task_type=task_type,
        project_id=project_id,
    )


def _agent(
    agent_id: str, role: str = "worker", skills: Optional[List[str]] = None
) -> WorkerStatus:
    """An agent principal registered with a role and skills."""
    return WorkerStatus(
        worker_id=agent_id,
        name=agent_id,
        role=role,
        email=None,
        current_tasks=[],
        completed_tasks_count=0,
        capacity=40,
        skills=skills or [],
        availability={},
    )


def _state(registry: ProjectRegistry) -> Mock:
    """A server state with a real registry and no other cards."""
    state = Mock()
    state.project_tasks = []
    state.agent_status = {}
    state.project_registry = registry
    state.eligibility_refusals = []
    return state


@pytest.fixture
def nest() -> Mock:
    """A state whose project declares the nest's castes."""
    return _state(declaring_registry(NEST))


class TestOfferedToRoles:
    """``offered_to_roles``: the agent's role must be one of the listed roles."""

    def test_an_agent_of_another_role_is_refused(self, nest: Mock) -> None:
        """A minor is never offered a card only majors may take."""
        ok, reason = is_eligible(_agent("m1", role="minor"), _card("r", "repair"), nest)

        assert (ok, "role" in reason) == (False, True)

    def test_an_agent_of_a_listed_role_is_offered_it(self, nest: Mock) -> None:
        """A major is offered the repair card."""
        assert is_eligible(_agent("M1", role="major"), _card("r", "repair"), nest) == (
            True,
            "",
        )

    def test_any_listed_role_will_do(self, nest: Mock) -> None:
        """Forage is open to media and to majors."""
        results = [
            is_eligible(_agent(a, role=a), _card("f", "forage"), nest)[0]
            for a in ("media", "major", "minor")
        ]

        assert results == [True, True, False]

    def test_case_and_surrounding_spaces_are_ignored_on_both_sides(
        self, nest: Mock
    ) -> None:
        """A role registered as "MINOR " matches a declaration of " Minor "."""
        assert is_eligible(_agent("m", role="MINOR "), _card("f", "feed"), nest)[0]

    def test_a_role_is_matched_whole_not_by_prefix(self, nest: Mock) -> None:
        """ "majority" is not "major"."""
        ok, _ = is_eligible(_agent("x", role="majority"), _card("r", "repair"), nest)

        assert ok is False


class TestRequiredSkills:
    """``required_skills``: the agent's skills must include every listed skill."""

    def test_an_agent_missing_one_skill_is_refused(self, nest: Mock) -> None:
        """Having sql but not postgres is not enough."""
        ok, reason = is_eligible(
            _agent("a", skills=["sql"]), _card("g", "migrate"), nest
        )

        assert (ok, "skill" in reason) == (False, True)

    def test_an_agent_with_every_skill_is_offered_it(self, nest: Mock) -> None:
        """Extra skills are fine, and case and spaces are ignored."""
        agent = _agent("b", skills=[" SQL", "postgres", "python"])

        assert is_eligible(agent, _card("g", "migrate"), nest) == (True, "")


class TestApprovalCardsKeepTheRuleToo:
    """Codex P2 on PR #1143: a declared approval is not offered to every human."""

    def _human(self, agent_id: str, role: str) -> WorkerStatus:
        person = _agent(agent_id, role=role)
        person.principal = "human"
        return person

    def test_a_human_of_another_role_is_refused_the_approval(self) -> None:
        """An observer may not complete an approval kept for maintainers."""
        state = _state(
            declaring_registry({"approve": {"offered_to_roles": ["maintainer"]}})
        )

        ok, reason = is_eligible(
            self._human("o", "observer"), _card("a", "approve"), state
        )

        assert (ok, "role" in reason) == (False, True)

    def test_a_human_of_the_listed_role_is_offered_it(self) -> None:
        """A maintainer is."""
        state = _state(
            declaring_registry({"approve": {"offered_to_roles": ["maintainer"]}})
        )

        assert is_eligible(
            self._human("m", "maintainer"), _card("a", "approve"), state
        )[0]


class TestUndeclaredTypesAreUnchanged:
    """A card type that names neither key is offered to any agent."""

    @pytest.mark.parametrize("task_type", ["plain", "not-declared-at-all"])
    def test_any_role_is_offered_it(self, nest: Mock, task_type: str) -> None:
        """Declared without the keys, or not declared at all."""
        assert is_eligible(_agent("m", role="minor"), _card("p", task_type), nest)[0]


class TestTheCardsOwnProjectDecides:
    """Two projects may give the same card type different castes."""

    @pytest.mark.asyncio
    async def test_each_card_follows_its_own_projects_declaration(self) -> None:
        """In arm A only majors forage; in arm B only media do."""
        registry = ProjectRegistry(Persistence(MemoryPersistence()))
        now = datetime.now(timezone.utc)
        for project_id, roles in (("arm-a", ["major"]), ("arm-b", ["media"])):
            await registry.add_project(
                ProjectConfig(
                    id=project_id,
                    name=project_id,
                    provider="sqlite",
                    provider_config={},
                    created_at=now,
                    last_used=now,
                    task_type_registrations={"forage": {"offered_to_roles": roles}},
                )
            )
        state = _state(registry)
        major = _agent("maj", role="major")

        offered = [
            is_eligible(major, _card(p, "forage", project_id=p), state)[0]
            for p in ("arm-a", "arm-b")
        ]

        assert offered == [True, False]


class TestARefusalIsRecordedLikeTheOthers:
    """The refused agent hears nothing; the server records why."""

    def test_the_filter_drops_the_card_and_records_the_reason(self, nest: Mock) -> None:
        """Only the card the agent may take is left; one refusal is recorded."""
        cards = [_card("r", "repair"), _card("p", "plain")]

        left = filter_eligible_tasks(_agent("m", role="minor"), cards, nest)

        assert ([c.id for c in left], len(nest.eligibility_refusals)) == (["p"], 1)


class TestTheDeclarationIsChecked:
    """A malformed declaration is refused before anything is written."""

    @pytest.mark.parametrize(
        "registration",
        [
            {"offered_to_roles": "major"},
            {"offered_to_roles": []},
            {"offered_to_roles": ["major", ""]},
            {"offered_to_roles": ["major", 3]},
            {"required_skills": "sql"},
            {"required_skills": []},
            {"required_skills": ["  "]},
        ],
    )
    def test_a_value_that_is_not_a_list_of_names_is_refused(
        self, registration: Dict[str, Any]
    ) -> None:
        """A single string, an empty list, a blank or a non-string name."""
        with pytest.raises(InvalidConfigurationError):
            validate_task_type_registrations({"repair": registration})

    def test_the_in_process_path_refuses_it_too(self) -> None:
        """``ProjectConfig`` built by hand goes through the same rule."""
        with pytest.raises(InvalidConfigurationError):
            declaring_registry({"repair": {"offered_to_roles": "major"}})

    def test_a_well_formed_declaration_is_accepted(self) -> None:
        """The nest's own declaration passes."""
        validate_task_type_registrations(NEST)


CHECKED: Dict[str, Dict[str, Any]] = {
    "implement": {},
    "verify": {"verifies_task_type": "implement", "offered_to_roles": ["verifier"]},
}


class TestNobodyMayCheck:
    """Finished work whose check no registered agent may take (issue #976)."""

    @pytest.mark.parametrize(
        ("others", "where", "nobody"),
        [
            ([], {}, True),
            ([("w2", "developer")], {}, True),
            ([("v", "verifier")], {}, False),
            ([("v", "verifier")], {"v": "another-project"}, True),
        ],
        ids=["the author alone", "another builder", "a verifier", "another's verifier"],
    )
    def test_a_check_needs_an_agent_that_may_take_it(
        self, others: List[Any], where: Dict[str, str], nobody: bool
    ) -> None:
        """Neither the author, nor another role, nor another project's agent."""
        state = _state(declaring_registry(CHECKED))
        state.agent_project_map = where
        state.agent_status = {
            name: _agent(name, role=role)
            for name, role in [("w1", "developer"), *others]
        }
        work = _card("x", "implement", "proj-1")
        check = _card("y", "verify", "proj-1")
        check.dependencies = ["x"]

        assert nobody_may_check(work, "w1", check, state) is nobody

    def test_the_author_may_not_check_even_in_the_right_role(self) -> None:
        """One agent registered as verifier did the work itself."""
        state = _state(declaring_registry(CHECKED))
        state.agent_project_map = {}
        state.agent_status = {"w1": _agent("w1", role="verifier")}
        check = _card("y", "verify", "proj-1")
        check.dependencies = ["x"]

        assert nobody_may_check(_card("x", "implement", "proj-1"), "w1", check, state)

    def test_the_authors_of_the_other_checked_cards_may_not_either(self) -> None:
        """A check of two cards is closed to both of their authors."""
        state = _state(declaring_registry(CHECKED))
        state.agent_project_map = {}
        state.agent_status = {a: _agent(a, role="verifier") for a in ("w1", "w2")}
        work, other = (_card(c, "implement", "proj-1") for c in ("x", "x2"))
        other.status, other.assigned_to = TaskStatus.DONE, "w2"
        check = _card("y", "verify", "proj-1")
        check.dependencies = ["x", "x2"]
        state.project_tasks = [work, other, check]

        assert nobody_may_check(work, "w1", check, state)

    @pytest.mark.parametrize("software", [True, False])
    def test_the_operator_is_told_once_and_only_of_software(
        self, software: bool
    ) -> None:
        """Another extension's checker may well sign in after the first close."""
        from src.marcus_mcp.tools import task as task_module

        state = _state(declaring_registry(CHECKED))
        state.agent_project_map = {}
        state.agent_status = {"w1": _agent("w1", role="developer")}
        work, check = _card("x", "implement", "proj-1"), _card("y", "verify", "proj-1")
        check.dependencies = ["x"]
        check.source_context = {CONTRACT_KEY: True} if software else {}
        state.project_tasks = [work, check]
        task_module._told_nobody_may_check.discard("proj-1")

        for _ in range(2):
            task_module._warn_if_nobody_may_check(work, "w1", state)
        task_module._told_nobody_may_check.discard("proj-1")

        told = [call.args for call in state.log_event.call_args_list]
        assert [(name, said["source"], said["task_id"]) for name, said in told] == (
            [("operator_needed", "no_verifier", "y")] if software else []
        )
