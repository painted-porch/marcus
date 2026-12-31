"""
Unit tests for the seeded-board task builder (``src/integrations/seeded_tasks.py``).

A seed spec is the exact task list a live check wants on the board. The
builder must turn it into Task objects the board creator accepts (synthetic
ids, name-resolved dependencies, ``source_type == "seeded"``) and refuse
anything malformed with every problem named at once.
"""

from datetime import datetime, timezone

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.integrations.seeded_tasks import (
    KERNEL_CONTEXT_KEYS,
    SEEDED_SOURCE_TYPE,
    SeedTaskError,
    build_seeded_tasks,
    validate_seed_specs,
)

pytestmark = pytest.mark.unit


def _spec(**overrides):
    spec = {"name": "Implement add_one_plus_one", "labels": ["implement"]}
    spec.update(overrides)
    return spec


def _board_task(task_id: str, name: str, status: TaskStatus = TaskStatus.TODO) -> Task:
    """A minimal existing board task for #841's resolver tests."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name=name,
        description=name,
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
    )


class TestBuildSeededTasks:
    """Valid specs become board-ready tasks."""

    def test_one_task_with_defaults(self) -> None:
        """Only a name is required; the rest take sensible defaults."""
        (task,) = build_seeded_tasks([{"name": "Write the README"}], "demo")

        assert task.id == "seed-1-write-the-readme"
        assert task.name == "Write the README"
        assert task.description == "Write the README"
        assert task.status == TaskStatus.TODO
        assert task.priority == Priority.MEDIUM
        assert task.estimated_hours == 1.0
        assert task.labels == []
        assert task.dependencies == []
        assert task.completion_criteria is None
        assert task.acceptance_criteria == []
        assert task.source_type == SEEDED_SOURCE_TYPE
        assert task.project_name == "demo"

    def test_a_named_task_type_is_recorded_as_given(self) -> None:
        """The verification option keeps a type the caller gave (#1150)."""
        named, unnamed = build_seeded_tasks(
            [{"name": "Join it", "task_type": "integration"}, {"name": "Build it"}],
            "demo",
        )

        assert (
            named.source_context.get("task_type_given"),
            "task_type_given" in unnamed.source_context,
        ) == (True, False)

    def test_dependencies_resolve_by_name_to_synthetic_ids(self) -> None:
        """depends_on names map to the synthetic ids the board remaps later."""
        tasks = build_seeded_tasks(
            [
                _spec(name="Design the API"),
                _spec(name="Implement the API", depends_on=["Design the API"]),
                _spec(
                    name="Test the API",
                    depends_on=["Design the API", "Implement the API"],
                ),
            ],
            "demo",
        )
        by_name = {t.name: t for t in tasks}
        assert by_name["Implement the API"].dependencies == [
            by_name["Design the API"].id
        ]
        assert by_name["Test the API"].dependencies == [
            by_name["Design the API"].id,
            by_name["Implement the API"].id,
        ]

    def test_all_fields_are_carried(self) -> None:
        """Labels, criteria, hours, priority and description are kept as given."""
        (task,) = build_seeded_tasks(
            [
                _spec(
                    description="Return 1 + 1.",
                    labels=["implement", "python"],
                    completion_criteria=["add_one_plus_one() returns 2"],
                    acceptance_criteria=["1 + 1 is never 3"],
                    estimated_hours=0.5,
                    priority="high",
                )
            ],
            "demo",
        )
        assert task.description == "Return 1 + 1."
        assert task.labels == ["implement", "python"]
        assert task.completion_criteria == ["add_one_plus_one() returns 2"]
        assert task.acceptance_criteria == ["1 + 1 is never 3"]
        assert task.estimated_hours == 0.5
        assert task.priority == Priority.HIGH


class TestValidateSeedSpecs:
    """Malformed specs are refused with every problem named."""

    def test_empty_or_non_list_is_refused(self) -> None:
        """The option must be a non-empty list."""
        assert validate_seed_specs([]) == [
            "tasks must be a non-empty list of task mappings"
        ]
        assert validate_seed_specs("nope")[0].startswith("tasks must be")

    def test_every_problem_is_reported_at_once(self) -> None:
        """Duplicate names, unknown dependencies, bad hours and priority all appear."""
        errors = validate_seed_specs(
            [
                {"name": "A", "estimated_hours": 0, "priority": "urgent-ish"},
                {"name": "A", "depends_on": ["Z"], "labels": ["ok", ""]},
                {"name": "B", "depends_on": ["B"], "extra": 1},
            ]
        )
        joined = "\n".join(errors)
        assert "repeats the name 'A'" in joined
        assert "unknown task 'Z'" in joined
        assert "estimated_hours must be a positive number" in joined
        assert "priority must be one of" in joined
        assert "labels must be a list of non-empty strings" in joined
        assert "depends on itself" in joined
        assert "unknown keys: extra" in joined

    def test_builder_raises_with_the_problems(self) -> None:
        """build_seeded_tasks surfaces validation as SeedTaskError."""
        with pytest.raises(SeedTaskError, match="needs a non-empty name"):
            build_seeded_tasks([{"name": "  "}], "demo")


class TestValidatorEdges:
    """Codex P2s on PR #787: malformed types and cycles are reported, never raised."""

    def test_non_list_depends_on_is_one_error_not_a_type_error(self) -> None:
        """``depends_on: 7`` yields the list-type problem and nothing crashes."""
        errors = validate_seed_specs([{"name": "A", "depends_on": 7}])
        assert errors == ["tasks[0].depends_on must be a list of non-empty strings"]

    @pytest.mark.parametrize("given", ["one sentence", [""], [1], {"a": 1}, None])
    def test_acceptance_criteria_are_a_list_of_sentences(self, given: object) -> None:
        """Anything else is named, as for the completion criteria (#988)."""
        assert validate_seed_specs([_spec(acceptance_criteria=given)]) == [
            "tasks[0].acceptance_criteria must be a list of non-empty strings"
        ]

    def test_dependency_cycle_is_rejected(self) -> None:
        """A -> B -> A is named as a cycle (the board's auto-fixer no longer runs)."""
        errors = validate_seed_specs(
            [
                {"name": "A", "depends_on": ["B"]},
                {"name": "B", "depends_on": ["A"]},
            ]
        )
        assert any(e.startswith("tasks form a dependency cycle") for e in errors)

    def test_a_chain_is_not_a_cycle(self) -> None:
        """A -> B -> C validates."""
        assert (
            validate_seed_specs(
                [
                    {"name": "A"},
                    {"name": "B", "depends_on": ["A"]},
                    {"name": "C", "depends_on": ["B", "A"]},
                ]
            )
            == []
        )

    def test_unhashable_priority_is_one_error_not_a_type_error(self) -> None:
        """``priority: []`` is reported like any other bad priority."""
        errors = validate_seed_specs([{"name": "A", "priority": []}])
        assert len(errors) == 1 and errors[0].startswith(
            "tasks[0].priority must be one of"
        )
        errors = validate_seed_specs([{"name": "A", "priority": {"x": 1}}])
        assert len(errors) == 1 and "priority must be one of" in errors[0]


class TestDependsOnAnExistingBoardTask:
    """Issue #841, ADR-0013 K10 accepted narrowly 2026-11-06: a runtime

    task may depend on a task already on the board, by name or by
    id, scoped to the caller's own project (the caller is responsible
    for passing only that project's tasks as ``existing_tasks``).
    In-batch names are always tried first; the board is only
    consulted for a name the batch does not have.
    """

    def test_an_in_batch_name_still_wins_over_a_same_named_board_task(self) -> None:
        """In-batch resolution is unchanged and takes priority."""
        existing = [_board_task("board-1", "Wall")]

        wall, torches = build_seeded_tasks(
            [{"name": "Wall"}, {"name": "Torches", "depends_on": ["Wall"]}],
            "camp",
            existing_tasks=existing,
        )

        assert torches.dependencies == [wall.id]
        assert wall.id != "board-1"

    def test_a_board_task_is_found_by_exact_name(self) -> None:
        existing = [_board_task("board-1", "Raise the north wall")]

        (torches,) = build_seeded_tasks(
            [{"name": "Torches", "depends_on": ["Raise the north wall"]}],
            "camp",
            existing_tasks=existing,
        )

        assert torches.dependencies == ["board-1"]

    def test_a_board_task_is_found_by_id(self) -> None:
        existing = [_board_task("board-1", "Raise the north wall")]

        (torches,) = build_seeded_tasks(
            [{"name": "Torches", "depends_on": ["board-1"]}],
            "camp",
            existing_tasks=existing,
        )

        assert torches.dependencies == ["board-1"]

    def test_unknown_name_is_rejected_naming_both_places_checked(self) -> None:
        errors = validate_seed_specs(
            [{"name": "Torches", "depends_on": ["No such task"]}],
            existing_tasks=[_board_task("board-1", "Wall")],
        )

        assert len(errors) == 1
        assert "not in this list and not on the board" in errors[0]
        assert "No such task" in errors[0]

    def test_an_ambiguous_board_name_is_refused_not_guessed(self) -> None:
        """Two board tasks sharing a name: refuse, naming both ids,

        never picking one (the Minecraft planner's own ask: it would
        rather drop a dependency than attach it to the wrong wall)."""
        existing = [
            _board_task("board-1", "Wall"),
            _board_task("board-2", "Wall"),
        ]

        errors = validate_seed_specs(
            [{"name": "Torches", "depends_on": ["Wall"]}],
            existing_tasks=existing,
        )

        assert len(errors) == 1
        assert "matches" in errors[0]
        assert "board-1" in errors[0]
        assert "board-2" in errors[0]

    def test_an_ambiguous_name_resolves_cleanly_by_id_instead(self) -> None:
        """The same ambiguous name, named by id, is unambiguous."""
        existing = [
            _board_task("board-1", "Wall"),
            _board_task("board-2", "Wall"),
        ]

        (torches,) = build_seeded_tasks(
            [{"name": "Torches", "depends_on": ["board-2"]}],
            "camp",
            existing_tasks=existing,
        )

        assert torches.dependencies == ["board-2"]

    def test_no_existing_tasks_behaves_exactly_as_before_841(self) -> None:
        """Omitting existing_tasks keeps the pre-#841 in-batch-only rule."""
        errors = validate_seed_specs([{"name": "Torches", "depends_on": ["Wall"]}])

        assert len(errors) == 1
        assert "not in this list and not on the board" in errors[0]

    def test_depending_on_a_leased_board_task_is_allowed(self) -> None:
        """K10's rule is never REWIRE a leased task; depending ON one

        declares a new edge INTO it and touches nothing about the
        leased task itself, so it is within the rule as written."""
        existing = [_board_task("board-1", "Wall", status=TaskStatus.IN_PROGRESS)]

        (torches,) = build_seeded_tasks(
            [{"name": "Torches", "depends_on": ["Wall"]}],
            "camp",
            existing_tasks=existing,
        )

        assert torches.dependencies == ["board-1"]

    @pytest.mark.parametrize(
        "status",
        [
            TaskStatus.TODO,
            TaskStatus.IN_PROGRESS,
            TaskStatus.DONE,
            TaskStatus.BLOCKED,
            TaskStatus.DECLINED,
        ],
    )
    def test_the_targets_status_never_matters(self, status) -> None:
        """Confirmed with the Minecraft planner session: a dependency

        on a DONE task is already satisfied; on BLOCKED/DECLINED the
        new task is simply unclaimable until that changes, which is
        K10's own "add and mark unclaimable" rule working as
        intended -- not a reason to refuse the dependency itself."""
        existing = [_board_task("board-1", "Wall", status=status)]

        (torches,) = build_seeded_tasks(
            [{"name": "Torches", "depends_on": ["Wall"]}],
            "camp",
            existing_tasks=existing,
        )

        assert torches.dependencies == ["board-1"]


class TestTypedSeedSpecs:
    """Issue #911: a seed spec may carry ``task_type``, ``inputs`` and ``id``.

    These are the three fields an extension seeding a typed chain over
    MCP needs and could not send before: every seeded card was an
    ``implement`` card with no inputs and a board-minted id.
    """

    def test_task_type_and_inputs_are_carried(self) -> None:
        """The builder stamps the type and the inputs on the Task as given."""
        (task,) = build_seeded_tasks(
            [
                _spec(
                    name="Find the source of tow-0001",
                    task_type="find",
                    inputs={"case_id": "tow-0001", "query": "who said it"},
                )
            ],
            "demo",
        )
        assert task.task_type == "find"
        assert task.inputs == {"case_id": "tow-0001", "query": "who said it"}

    def test_defaults_are_unchanged_when_the_fields_are_absent(self) -> None:
        """A spec that names no type is a plain card, and nothing is guessed."""
        (task,) = build_seeded_tasks([_spec()], "demo")
        assert task.task_type == "task"
        assert task.inputs == {}
        assert task.id.startswith("seed-1-")
        assert task.source_context == {"seeded": True}

    def test_a_caller_supplied_id_is_the_tasks_id(self) -> None:
        """The id the caller chose is the Task's id and is flagged as caller-supplied."""
        (task,) = build_seeded_tasks([_spec(id="tow-0001-find")], "demo")
        assert task.id == "tow-0001-find"
        assert task.source_context == {"seeded": True, "caller_id": True}

    def test_dependencies_resolve_to_caller_supplied_ids(self) -> None:
        """A depends_on by name resolves to the dependency's caller-chosen id."""
        find, verify = build_seeded_tasks(
            [
                _spec(name="Find", id="c1-find", task_type="find"),
                _spec(
                    name="Verify",
                    id="c1-verify",
                    task_type="verify",
                    depends_on=["Find"],
                ),
            ],
            "demo",
        )
        assert find.id == "c1-find"
        assert verify.dependencies == ["c1-find"]

    def test_depends_on_may_name_an_in_batch_task_by_its_id(self) -> None:
        """A caller that chose ids may wire dependencies by those ids too."""
        _, verify = build_seeded_tasks(
            [
                _spec(name="Find", id="c1-find"),
                _spec(name="Verify", id="c1-verify", depends_on=["c1-find"]),
            ],
            "demo",
        )
        assert verify.dependencies == ["c1-find"]

    def test_malformed_typed_fields_are_each_one_named_problem(self) -> None:
        """Bad type, bad inputs, bad id charset and a repeated id all appear."""
        errors = validate_seed_specs(
            [
                {"name": "A", "task_type": "", "inputs": ["not", "a", "mapping"]},
                {"name": "B", "id": "has spaces"},
                {"name": "C", "id": "dup"},
                {"name": "D", "id": "dup"},
            ]
        )
        joined = "\n".join(errors)
        assert "tasks[0].task_type must be a non-empty string" in joined
        assert "tasks[0].inputs must be a mapping" in joined
        assert "tasks[1].id must match [A-Za-z0-9_-]" in joined
        assert "tasks[3] repeats the id 'dup'" in joined

    def test_an_id_already_on_the_board_is_refused(self) -> None:
        """The board would refuse the duplicate at creation; name it up front instead."""
        errors = validate_seed_specs(
            [{"name": "A", "id": "taken"}],
            existing_tasks=[_board_task("taken", "Older task")],
        )
        assert errors == ["tasks[0].id 'taken' already identifies a board task"]

    def test_a_generated_id_never_collides_with_a_caller_supplied_one(self) -> None:
        """Codex P2 on PR #919: a mixed batch keeps every id distinct.

        A caller id spelled like another card's would-be synthetic id
        used to give both cards the same id; after the board minted the
        second card's real id the dependency remap collapsed the edge
        into a self-dependency, blocking the card forever.
        """
        a, b = build_seeded_tasks(
            [{"name": "a", "id": "seed-2-b"}, {"name": "b", "depends_on": ["a"]}],
            "demo",
        )
        assert a.id == "seed-2-b"
        assert b.id != a.id
        assert b.id.startswith("seed-2-")
        assert b.dependencies == ["seed-2-b"]

    def test_a_dependency_on_a_name_equal_to_my_own_id_is_not_a_self_edge(self) -> None:
        """Codex P2 on PR #919: names resolve first, so this is a valid edge to ``x``."""
        a, b = build_seeded_tasks(
            [{"name": "a", "id": "x"}, {"name": "b", "id": "a", "depends_on": ["a"]}],
            "demo",
        )
        assert a.id == "x"
        assert b.dependencies == ["x"]

    def test_a_dependency_on_my_own_id_is_still_a_self_edge(self) -> None:
        """When no task is named that way, depending on your own id is refused."""
        errors = validate_seed_specs([{"name": "b", "id": "me", "depends_on": ["me"]}])
        assert errors == ["tasks[0] depends on itself"]

    def test_a_generated_id_never_collides_with_an_existing_board_id(self) -> None:
        """Codex P2 (second pass) on PR #1041: board ids are taken too.

        ``Upstream`` already sits on the board as ``seed-1-foo``. A new
        batch whose first card is ``Foo`` would generate that same id.
        The post-creation remap rewrites every edge naming a generated
        id to the new card's real id, so ``Bar``'s edge into
        ``Upstream`` was silently redirected onto ``Foo``, and ``Bar``
        could start before the work it actually waits for.
        """
        foo, _bar = build_seeded_tasks(
            [{"name": "Foo"}, {"name": "Bar", "depends_on": ["Upstream"]}],
            "demo",
            existing_tasks=[_board_task("seed-1-foo", "Upstream")],
        )
        assert foo.id != "seed-1-foo"

    def test_an_edge_into_the_board_keeps_the_board_id(self) -> None:
        """The dependency on the existing card still names that card's id."""
        _foo, bar = build_seeded_tasks(
            [{"name": "Foo"}, {"name": "Bar", "depends_on": ["Upstream"]}],
            "demo",
            existing_tasks=[_board_task("seed-1-foo", "Upstream")],
        )
        assert bar.dependencies == ["seed-1-foo"]


class TestWhereACardComesFrom:
    """Issue #989: ``source_type`` and ``source_context`` are the caller's own."""

    def test_both_are_carried_beside_the_kernels_marks(self) -> None:
        """The caller's words arrive, and the card is still known as seeded."""
        (task,) = build_seeded_tasks(
            [
                _spec(
                    id="c1",
                    source_type="project_about",
                    source_context={"project_name": "demo"},
                )
            ],
            "demo",
        )

        assert (task.source_type, task.source_context) == (
            "project_about",
            {"project_name": "demo", "seeded": True, "caller_id": True},
        )

    @pytest.mark.parametrize("given", ["", "  ", 7, None])
    def test_a_source_type_that_is_no_word_is_refused(self, given: object) -> None:
        """It is a non-empty string, as ``task_type`` is."""
        assert validate_seed_specs([_spec(source_type=given)]) == [
            "tasks[0].source_type must be a non-empty string"
        ]

    def test_a_source_context_that_is_no_mapping_is_refused(self) -> None:
        """It is an object, as ``inputs`` is."""
        assert validate_seed_specs([_spec(source_context=["a"])]) == [
            "tasks[0].source_context must be a mapping"
        ]

    @pytest.mark.parametrize("key", sorted(KERNEL_CONTEXT_KEYS))
    def test_a_key_the_kernel_writes_is_refused(self, key: str) -> None:
        """A caller cannot write the kernel's record of what happened."""
        assert validate_seed_specs([_spec(source_context={key: {"answer": "x"}})]) == [
            f"tasks[0].source_context may not carry {key}: the kernel writes it"
        ]

    @pytest.mark.parametrize("given", [5, "a.py", [5], [""]])
    def test_declared_files_must_be_a_list_of_names(self, given: object) -> None:
        """The kernel reads it for every agent that asks for work.

        Anything else would make that call fail, for all of them.
        """
        assert validate_seed_specs(
            [_spec(source_context={"declared_files": given})]
        ) == [
            "tasks[0].source_context.declared_files must be a list of "
            "non-empty strings"
        ]


class TestACardThatStartsDone:
    """Issue #989: ``status`` may be ``done``, where nothing had to be shown."""

    def test_it_is_done_and_the_default_is_todo(self) -> None:
        """Only the card that says so starts done."""
        note, work = build_seeded_tasks(
            [{"name": "Note", "status": "done"}, {"name": "Work"}], "demo"
        )

        assert (note.status, work.status) == (TaskStatus.DONE, TaskStatus.TODO)

    @pytest.mark.parametrize("given", ["in_progress", "blocked", "DONE", 1, None, []])
    def test_any_other_status_is_refused(self, given: object) -> None:
        """The rest are for the kernel to set, as agents work."""
        assert validate_seed_specs([_spec(status=given)]) == [
            "tasks[0].status must be one of todo, done"
        ]

    @pytest.mark.parametrize("spec", [{"task_type": "find"}, {"task_type": "approve"}])
    def test_a_type_that_closes_on_proof_cannot_start_done(self, spec: dict) -> None:
        """A declared type closes with evidence, and ``approve`` by a person."""
        (error,) = validate_seed_specs(
            [_spec(status="done", **spec)], declared_types={"find": {}}
        )

        assert error.startswith("tasks[0] cannot start done: ")

    def test_where_types_are_declared_it_must_name_its_own(self) -> None:
        """Or nobody can tell whether something had to be shown for it."""
        (error,) = validate_seed_specs(
            [_spec(status="done")], declared_types={"find": {}}
        )

        assert error == (
            "tasks[0] cannot start done without a task_type: this project "
            "declares types, so say which one it is"
        )
        assert validate_seed_specs([_spec(status="done")]) == []

    def test_a_type_nobody_declared_can_start_done(self) -> None:
        """Nothing is asked of such a card at its close either."""
        assert (
            validate_seed_specs(
                [_spec(status="done", task_type="note")], declared_types={"find": {}}
            )
            == []
        )

    @pytest.mark.parametrize("dep", ["First", "first-id"])
    def test_it_cannot_wait_for_a_card_that_is_not_done(self, dep: str) -> None:
        """Done before what it waits for would let the next cards go early."""
        first = {"name": "First", "id": "first-id"}
        second = {"name": "Second", "status": "done", "depends_on": [dep]}

        assert validate_seed_specs([first, second]) == [
            f"tasks[1] cannot start done: it depends on {dep!r}, which is not done"
        ]
        assert validate_seed_specs([{**first, "status": "done"}, second]) == []

    def test_a_card_on_the_board_counts_too(self) -> None:
        """The same for a card that is there already."""
        spec = [{"name": "B", "status": "done", "depends_on": ["A"]}]

        assert validate_seed_specs(spec, [_board_task("a", "A")])
        assert validate_seed_specs(spec, [_board_task("a", "A", TaskStatus.DONE)]) == []

    @pytest.mark.parametrize(
        ("status", "hours", "refused"),
        [
            ("done", 0, False),
            ("todo", 0, True),
            ("done", -1, True),
            ("done", False, True),
        ],
    )
    def test_only_a_card_that_starts_done_may_take_no_time(
        self, status: str, hours: object, refused: bool
    ) -> None:
        """There is nothing left to do on it (issue #991)."""
        errors = validate_seed_specs([_spec(status=status, estimated_hours=hours)])

        assert bool(errors) is refused
