"""Unit tests for the numeric-verifier seeding runner.

The seeding runner writes the five-task chain per case directly onto
a SQLite board and keeps ground truth off it. These tests pin the
task chain's shape, its dependency wiring with and without an
approval sample, and that nothing a worker could read back gives away
the answer.
"""

import json

import pytest
from runners.numeric_runner import (
    TASK_TYPE_REGISTRATIONS,
    build_case_spec,
    discover_cases,
    register_board,
    sample_approvals,
)

from src.core.error_framework import StateConflictError
from src.core.persistence import MemoryPersistence, Persistence
from src.core.project_registry import (
    ProjectConfig,
    ProjectRegistry,
    validate_task_type_registrations,
)


@pytest.fixture
def staged_case(tmp_path):
    """Lay out one staged case directory as numeric_stage.py would.

    Returns
    -------
    pathlib.Path
        The case's evaluation directory.
    """
    case_dir = tmp_path / "case-000"
    eval_dir = case_dir / "eval_20261103_120000"
    eval_dir.mkdir(parents=True)
    (eval_dir / "metrics.json").write_text(json.dumps({"n_records": 10}))
    return eval_dir


class TestCaseDiscovery:
    """Cases are found by walking the staged root."""

    @pytest.mark.unit
    def test_finds_every_case_directory(self, tmp_path):
        """One entry per case subdirectory."""
        for name in ("case-000", "case-001"):
            (tmp_path / name / "eval_1").mkdir(parents=True)
        found = discover_cases(tmp_path)
        assert [c for c, _ in found] == ["case-000", "case-001"]

    @pytest.mark.unit
    def test_picks_the_newest_evaluation(self, tmp_path):
        """A stale sibling evaluation is not what gets seeded."""
        case_dir = tmp_path / "case-000"
        (case_dir / "eval_20261101_000000").mkdir(parents=True)
        (case_dir / "eval_20261103_000000").mkdir(parents=True)
        found = discover_cases(tmp_path)
        assert found[0][1].name == "eval_20261103_000000"

    @pytest.mark.unit
    def test_a_case_with_no_evaluation_is_skipped(self, tmp_path):
        """An empty case directory contributes nothing."""
        (tmp_path / "case-999").mkdir()
        assert discover_cases(tmp_path) == []


class TestApprovalSampling:
    """The human-review sample is deterministic."""

    @pytest.mark.unit
    def test_same_seed_gives_the_same_sample(self):
        """A rerun samples identically."""
        ids = [f"case-{i:03d}" for i in range(20)]
        a = sample_approvals(ids, 0.2, seed=737)
        b = sample_approvals(ids, 0.2, seed=737)
        assert a == b

    @pytest.mark.unit
    def test_rate_zero_samples_nothing(self):
        """No approval tasks when the rate is zero."""
        ids = [f"case-{i:03d}" for i in range(10)]
        assert sample_approvals(ids, 0.0, seed=1) == set()

    @pytest.mark.unit
    def test_sample_size_matches_the_rate(self):
        """Roughly rate times the case count is sampled."""
        ids = [f"case-{i:03d}" for i in range(50)]
        sampled = sample_approvals(ids, 0.2, seed=1)
        assert sampled <= set(ids)
        assert len(sampled) == 10


class TestCaseSpec:
    """The five-task chain and its dependency wiring."""

    @pytest.mark.unit
    def test_unsampled_case_has_four_tasks(self, staged_case):
        """No approve task when the case was not sampled."""
        spec = build_case_spec("case-000", staged_case, False, "proj")
        roles = [role for role, _, _ in spec]
        assert roles == ["find", "verify_report", "synthesize", "verify_slides"]

    @pytest.mark.unit
    def test_sampled_case_has_five_tasks(self, staged_case):
        """An approve task is inserted for a sampled case."""
        spec = build_case_spec("case-000", staged_case, True, "proj")
        roles = [role for role, _, _ in spec]
        assert roles == [
            "find",
            "verify_report",
            "approve",
            "synthesize",
            "verify_slides",
        ]

    @pytest.mark.unit
    def test_synthesize_depends_on_approve_when_sampled(self, staged_case):
        """Synthesize waits on the human, not the raw verify, when sampled."""
        spec = build_case_spec("case-000", staged_case, True, "proj")
        by_role = {role: deps for role, _, deps in spec}
        assert by_role["synthesize"] == ["approve"]

    @pytest.mark.unit
    def test_synthesize_depends_on_verify_when_not_sampled(self, staged_case):
        """Synthesize waits directly on verify when there is no approval."""
        spec = build_case_spec("case-000", staged_case, False, "proj")
        by_role = {role: deps for role, _, deps in spec}
        assert by_role["synthesize"] == ["verify_report"]

    @pytest.mark.unit
    def test_verify_slides_depends_only_on_synthesize(self, staged_case):
        """The slide check runs after the deck exists, not after approval."""
        spec = build_case_spec("case-000", staged_case, True, "proj")
        by_role = {role: deps for role, _, deps in spec}
        assert by_role["verify_slides"] == ["synthesize"]

    @pytest.mark.unit
    def test_find_task_carries_the_staged_directory(self, staged_case):
        """The writer is told where to read, and nothing more."""
        spec = build_case_spec("case-000", staged_case, False, "proj")
        find_data = next(data for role, data, _ in spec if role == "find")
        assert find_data["inputs"]["staged_dir"] == str(staged_case)

    @pytest.mark.unit
    def test_no_ground_truth_reaches_any_task(self, tmp_path_factory):
        """Nothing a worker can read back gives away the answer."""
        eval_dir = tmp_path_factory.mktemp("staged") / "case-000" / "eval_1"
        eval_dir.mkdir(parents=True)
        spec = build_case_spec("case-000", eval_dir, True, "proj")
        serialized = json.dumps([data for _, data, _ in spec])
        for forbidden in ("trap_name", "ground_truth", "largest_to_smallest"):
            assert forbidden not in serialized

    @pytest.mark.unit
    def test_every_task_carries_the_project_id(self, staged_case):
        """Tasks are scoped to the seeding project."""
        spec = build_case_spec("case-000", staged_case, False, "my-proj")
        for _, data, _ in spec:
            assert data["project_id"] == "my-proj"

    @pytest.mark.unit
    def test_verify_tasks_require_a_verdict(self, staged_case):
        """The report-check task's schema demands a verdict and failures."""
        spec = build_case_spec("case-000", staged_case, False, "proj")
        verify_data = next(data for role, data, _ in spec if role == "verify_report")
        required = verify_data["output_schema"]["required"]
        assert "verdict" in required and "failed_claims" in required


class TestTheBoardDeclaresItsTaskTypes:
    """Issue #941: the kernel gates only the card types a project declares.

    The kernel used to recognise ``find``, ``verify`` and ``synthesize``
    by name, and this runner, which writes the board directly and never
    calls ``create_project``, relied on that.  It now registers the board
    with its own declaration, under the ``project_id`` its cards carry so
    the kernel can find it.
    """

    @pytest.mark.unit
    def test_every_evidence_gated_type_on_the_board_is_declared(self, staged_case):
        """find, verify and synthesize are declared; approve is not.

        ``approve`` is the kernel's own rule (only a human may close one)
        and was never evidence-gated; declaring it would start gating the
        person's approval, which this change must not do.
        """
        spec = build_case_spec("case-000", staged_case, True, "p")
        on_board = {data["task_type"] for _, data, _ in spec}

        assert set(TASK_TYPE_REGISTRATIONS) == on_board - {"approve"}

    @pytest.mark.unit
    def test_verify_is_declared_to_check_find(self):
        """The self-check rule keeps a report's writer off its own check."""
        assert TASK_TYPE_REGISTRATIONS["verify"]["verifies_task_type"] == "find"

    @pytest.mark.unit
    def test_the_declaration_is_one_the_kernel_accepts(self):
        """``create_project`` and ``add_project`` apply the same validator."""
        validate_task_type_registrations(TASK_TYPE_REGISTRATIONS)

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_the_board_is_registered_under_its_cards_project_id(self, tmp_path):
        """The kernel looks a card's declaration up by ``task.project_id``."""
        registry = ProjectRegistry(Persistence(MemoryPersistence()))

        registry_id = await register_board(
            "numeric-b", str(tmp_path / "kanban.db"), registry
        )

        project = await registry.get_project(registry_id)
        assert (registry_id, project.task_type_registrations) == (
            "numeric-b",
            TASK_TYPE_REGISTRATIONS,
        )

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_registering_again_changes_nothing(self, tmp_path):
        """Re-seeding the same board never duplicates its registry entry."""
        registry = ProjectRegistry(Persistence(MemoryPersistence()))
        db = str(tmp_path / "kanban.db")

        await register_board("numeric-b", db, registry)
        await register_board("numeric-b", db, registry)

        assert [p.id for p in await registry.list_projects()] == ["numeric-b"]

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_an_entry_registered_before_941_gains_the_declaration(self, tmp_path):
        """A board registered with no declaration is given one, not re-added."""
        registry = ProjectRegistry(Persistence(MemoryPersistence()))
        db = str((tmp_path / "kanban.db").resolve())
        await registry.add_project(
            ProjectConfig(
                id="numeric-b",
                name="numeric-b - Main Board",
                provider="sqlite",
                provider_config={"db_path": db, "project_name": "numeric-b"},
            )
        )

        await register_board("numeric-b", db, registry)

        project = await registry.get_project("numeric-b")
        assert project.task_type_registrations == TASK_TYPE_REGISTRATIONS

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_an_id_registered_to_another_board_file_is_refused(self, tmp_path):
        """Two board files never share one project id, as ``add_project`` rules."""
        registry = ProjectRegistry(Persistence(MemoryPersistence()))
        await register_board("numeric-b", str(tmp_path / "one.db"), registry)

        with pytest.raises(StateConflictError, match="already registered"):
            await register_board("numeric-b", str(tmp_path / "two.db"), registry)

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_a_board_the_old_runner_registered_is_migrated_not_duplicated(
        self, tmp_path
    ):
        """The old runner registered a board under a generated UUID.

        Re-registering it must leave one entry, under the cards' project id,
        carrying the declaration, and still the active project (Codex, #1037).
        """
        registry = ProjectRegistry(Persistence(MemoryPersistence()))
        db = str((tmp_path / "kanban.db").resolve())
        legacy_id = await registry.add_project(
            ProjectConfig(
                id="",
                name="numeric-b - Main Board",
                provider="sqlite",
                provider_config={"db_path": db, "project_name": "numeric-b"},
            )
        )

        await register_board("numeric-b", db, registry)

        projects = await registry.list_projects()
        active = await registry.get_active_project()
        assert (
            legacy_id != "numeric-b",
            [p.id for p in projects],
            projects[0].task_type_registrations,
            active.id,
        ) == (True, ["numeric-b"], TASK_TYPE_REGISTRATIONS, "numeric-b")
