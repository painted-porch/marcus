"""
Unit tests: the decomposer declares the software types and emits verify cards (#966).

Verification becomes a card (decided 2026-11-13): a builder closes an
``implement`` card on its own evidence, and a dependent ``verify`` card, taken
by a verifier agent, carries the verdict. Behind the ``create_project`` option
``verification_cards``, off by default, the decomposer declares the four
software types and writes a ``verify`` card for every ``implement`` card and a
``verify-product`` card for every ``integration`` card. Every card that waited
on a builder's card also waits on its verify card, so nothing downstream starts
on unverified work. With the option off, nothing changes.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.core.project_registry import validate_task_type_registrations
from src.integrations import verification_cards as vc
from src.integrations.nlp_base import NaturalLanguageTaskCreator
from src.integrations.seeded_tasks import validate_seed_specs

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
OPTION = {"commands": ["pytest -q"], "product_commands": ["python -m app --smoke"]}


def _card(
    card_id: str,
    name: str,
    *,
    labels: Optional[List[str]] = None,
    deps: Optional[List[str]] = None,
    assigned_to: Optional[str] = None,
) -> Task:
    """One card as the decomposer holds it before it reaches the board."""
    return Task(
        id=card_id,
        name=name,
        description="Do the work.",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        labels=labels or [],
        dependencies=deps or [],
        estimated_hours=1.0,
        assigned_to=assigned_to,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
    )


def _board() -> List[Task]:
    """A design card, two builders' cards, an integration card and a README."""
    return [
        _card(
            "design_parser",
            "Design the parser",
            labels=["design"],
            assigned_to="Marcus",
        ),
        _card("a", "Build the lexer", deps=["design_parser"]),
        _card("b", "Build the parser", deps=["a"]),
        _card("i", "Integrate the CLI", labels=["type:integration"], deps=["a", "b"]),
        _card("r", "Write the README", labels=["documentation"], deps=["a", "b", "i"]),
    ]


def _by_id(tasks: List[Task]) -> Dict[str, Task]:
    return {t.id: t for t in tasks}


class _Creator(NaturalLanguageTaskCreator):
    """The shared board write, with the decomposer step left out."""

    async def process_natural_language(
        self, description: str, **kwargs: Any
    ) -> List[Task]:
        return []


def _config() -> vc.VerificationConfig:
    config = vc.parse_option(OPTION)
    assert config is not None
    return config


class TestTheOption:
    """``options.verification_cards`` is read and checked before anything runs."""

    @pytest.mark.parametrize("value", [None, False, {}])
    def test_absent_or_false_is_off(self, value: Any) -> None:
        """Off by default: no value, ``false`` or an empty object turns nothing on."""
        assert vc.parse_option(value) is None

    def test_true_without_commands_is_refused(self) -> None:
        """Having nothing to run must be said, not guessed."""
        with pytest.raises(ValueError, match="commands"):
            vc.parse_option(True)

    def test_an_empty_command_list_turns_it_on_with_nothing_to_run(self) -> None:
        """Contract 2.13.0 (#969): the checks still land the work."""
        config = vc.parse_option({"commands": []})

        assert config is not None and (config.commands, config.product_commands) == (
            (),
            (),
        )

    def test_the_commands_must_be_a_list_of_strings(self) -> None:
        """One bare string is refused, so no command is split or guessed."""
        with pytest.raises(ValueError, match="commands"):
            vc.parse_option({"commands": "pytest"})

    def test_builder_roles_must_be_names(self) -> None:
        """The roles builder cards are offered to are non-empty strings."""
        with pytest.raises(ValueError, match="builder_roles"):
            vc.parse_option({"commands": ["pytest"], "builder_roles": "worker"})

    def test_an_unknown_key_is_refused(self) -> None:
        """A misspelt key would otherwise silently do nothing."""
        with pytest.raises(ValueError, match="comands"):
            vc.parse_option({"comands": ["pytest"]})

    def test_product_commands_default_to_the_commands(self) -> None:
        """Without its own list, a verify-product card runs the project's commands."""
        config = vc.parse_option({"commands": ["pytest"]})

        assert config is not None and config.product_commands == ("pytest",)


class TestTheDeclaration:
    """The four software types, as the scoping document's table declares them."""

    def test_the_four_types_pass_the_kernels_own_validation(self) -> None:
        """What the option declares is a declaration the kernel accepts."""
        validate_task_type_registrations(vc.registrations(_config()))

    def test_each_verify_type_checks_its_builders_type(self) -> None:
        """K12 refuses each verify card to the author of the work it checks."""
        declared = vc.registrations(_config())

        assert (
            declared["verify"]["verifies_task_type"],
            declared["verify-product"]["verifies_task_type"],
        ) == ("implement", "integration")

    def test_verify_cards_are_offered_only_to_verifiers(self) -> None:
        """No builder is ever handed a card that checks work."""
        declared = vc.registrations(_config())

        assert (
            declared["verify"]["offered_to_roles"],
            declared["verify-product"]["offered_to_roles"],
        ) == (["verifier"], ["verifier"])

    def test_builder_cards_are_offered_to_every_role_unless_named(self) -> None:
        """The kernel cannot list a run's builder roles; the option can."""
        open_to_all = vc.registrations(_config())
        named_config = vc.parse_option(
            {"commands": ["pytest"], "builder_roles": ["backend"]}
        )
        assert named_config is not None
        named = vc.registrations(named_config)

        assert (
            "offered_to_roles" in open_to_all["implement"],
            named["implement"]["offered_to_roles"],
            named["integration"]["offered_to_roles"],
        ) == (False, ["backend"], ["backend"])

    def test_design_and_documentation_are_declared_with_their_evidence(
        self,
    ) -> None:
        """Every card the option types is declared and closed with evidence (#967).

        A declared type must close with evidence (contract section 5), and a
        verifier must never be offered a builder's card: in the launcher's
        zero-spend live check it took a documentation card, left it, and
        stopped. So both types say what their close carries.
        """
        declared = vc.registrations(_config())

        assert (
            declared["design"]["evidence_schema"]["required"],
            declared["documentation"]["evidence_schema"]["required"],
        ) == (
            ["files_changed", "branch", "commit"],
            ["files_changed", "branch", "commit"],
        )

    def test_named_builder_roles_also_hold_design_and_documentation_cards(
        self,
    ) -> None:
        """The verifier takes any card it is offered and cannot hand one back."""
        config = vc.parse_option({"commands": ["pytest"], "builder_roles": ["backend"]})
        assert config is not None
        declared = vc.registrations(config)

        assert (
            declared["design"]["offered_to_roles"],
            declared["documentation"]["offered_to_roles"],
        ) == (["backend"], ["backend"])

    def test_a_reconciliation_card_is_declared_for_the_builders(self) -> None:
        """The kernel opens one mid-run; the verifier must not be offered it (#969)."""
        config = vc.parse_option({"commands": ["pytest"], "builder_roles": ["backend"]})
        assert config is not None
        declared = vc.registrations(config)["reconciliation"]

        assert (
            declared["evidence_schema"]["required"],
            declared["offered_to_roles"],
            declared["requires_source_tree"],
        ) == (["decision"], ["backend"], False)

    def test_without_builder_roles_design_and_documentation_go_to_anyone(
        self,
    ) -> None:
        """As builders' cards do, until a run names its roles."""
        declared = vc.registrations(_config())

        assert (
            "offered_to_roles" in declared["design"],
            "offered_to_roles" in declared["documentation"],
        ) == (False, False)

    def test_an_implement_close_must_carry_what_the_verifier_reads(self) -> None:
        """The verifier reads ``commit`` and ``branch`` from the handoff."""
        required = vc.registrations(_config())["implement"]["evidence_schema"][
            "required"
        ]

        assert {"commit", "branch"} <= set(required)


class TestTheCards:
    """A verify card for every builder's card, and the edges that make it a gate."""

    def test_builders_cards_are_typed(self) -> None:
        """Builders' cards get their types; design and documentation get their own.

        Those two types are not declared, so they stay ordinary cards: no
        evidence gate, offered to anyone, and no verify card.
        """
        cards = _by_id(vc.add_verification_cards(_board(), _config()))

        assert (
            cards["a"].task_type,
            cards["b"].task_type,
            cards["i"].task_type,
            cards["design_parser"].task_type,
            cards["r"].task_type,
        ) == ("implement", "implement", "integration", "design", "documentation")

    def test_a_verify_card_says_what_its_card_asks_for(self) -> None:
        """The verifier reviews against it, and sees nothing else of the card.

        The description is the card's own, without the sentence about evidence
        that is added for its builder (#975).
        """
        card = _card("a", "Build the lexer")
        card.description = "Split it."
        card.labels = ["implement"]
        card.completion_criteria = ["unit test A"]
        card.acceptance_criteria = ["it splits"]

        built, check = vc.add_verification_cards([card], _config())

        assert check.inputs["checked_card"] == {
            "name": "Build the lexer",
            "description": "Split it.",
            "labels": ["implement"],
            "completion_criteria": ["unit test A"],
            "acceptance_criteria": ["it splits"],
        }
        assert "report evidence" in built.description

    def test_only_implement_cards_are_described_to_their_check(self) -> None:
        """The other checks do not review code."""
        cards = vc.add_verification_cards(_board(), _config())

        assert {c.task_type for c in cards if "checked_card" in (c.inputs or {})} == {
            "verify"
        }

    def test_every_implement_card_has_a_verify_card_after_it(self) -> None:
        """Each verify card depends on exactly the card it checks."""
        cards = vc.add_verification_cards(_board(), _config())

        verify = {
            c.inputs["implement_card"]: c for c in cards if c.task_type == "verify"
        }
        assert {k: v.dependencies for k, v in verify.items()} == {
            "a": ["a"],
            "b": ["b"],
        }

    def test_a_verify_card_carries_the_commands_written_at_setup(self) -> None:
        """The verifier runs these, never the builder's choice (Proclamation v2)."""
        cards = vc.add_verification_cards(_board(), _config())

        verify = next(c for c in cards if c.task_type == "verify")
        assert verify.inputs["verification_commands"] == ["pytest -q"]

    def test_an_integration_card_says_how_its_product_is_started(self) -> None:
        """#981: its close must carry the command, and its text explains it.

        No other card is asked, since only that one sees the whole product.
        """
        declared = vc.registrations(_config())
        cards = _by_id(vc.add_verification_cards(_board(), _config()))

        asked = {
            kind
            for kind, rules in declared.items()
            if "start_command" in rules["evidence_schema"]["required"]
        }
        told = {
            card.id
            for card in cards.values()
            if "`start_command` is how" in (card.description or "")
        }
        assert (asked, told, "clean checkout" in cards["i"].description) == (
            {"integration"},
            {"i"},
            True,
        )

    def test_every_integration_card_has_a_verify_product_card(self) -> None:
        """The product check carries the product commands and names its card."""
        cards = vc.add_verification_cards(_board(), _config())

        product = [c for c in cards if c.task_type == "verify-product"]
        assert [(c.dependencies, c.inputs) for c in product] == [
            (
                ["i"],
                {
                    "verification_commands": ["python -m app --smoke"],
                    "integration_card": "i",
                },
            )
        ]

    def test_cards_that_waited_on_a_builder_also_wait_on_its_check(self) -> None:
        """Nothing downstream starts on unverified work."""
        cards = _by_id(vc.add_verification_cards(_board(), _config()))
        verify_of = {
            c.inputs.get("implement_card") or c.inputs.get("integration_card"): c.id
            for c in cards.values()
            if c.task_type in ("verify", "verify-product")
        }

        assert (
            verify_of["a"] in cards["b"].dependencies,
            {verify_of["a"], verify_of["b"]} <= set(cards["i"].dependencies),
            {verify_of["a"], verify_of["b"], verify_of["i"]}
            <= set(cards["r"].dependencies),
        ) == (True, True, True)

    def test_a_readme_gets_a_check_with_nothing_to_run(self) -> None:
        """Its check is what puts it on main once the kernel stops merging (#969)."""
        cards = _by_id(vc.add_verification_cards(_board(), _config()))

        check = cards["r-verify-documentation"]
        assert (
            check.task_type,
            check.dependencies,
            check.inputs["documentation_card"],
            check.inputs["verification_commands"],
        ) == ("verify-documentation", ["r"], "r", [])

    def test_a_design_card_marcus_finishes_itself_gets_no_check(self) -> None:
        """Marcus writes it at creation: no builder, no branch, nothing to land."""
        board = _board()
        assert board[0].assigned_to == "Marcus"

        cards = vc.add_verification_cards(board, _config())

        assert not [c for c in cards if c.task_type == "verify-design"]

    def test_a_design_card_a_builder_does_gets_a_check(self) -> None:
        """A seeded design card is an agent's work like any other."""
        design = _card("d", "Design the parser", labels=["design"])

        cards = _by_id(vc.add_verification_cards([design], _config()))

        assert (
            cards["d-verify-design"].inputs["design_card"],
            cards["d-verify-design"].inputs["verification_commands"],
        ) == ("d", [])

    def test_verify_card_names_are_unique(self) -> None:
        """The board's id remap after creation matches cards by name."""
        cards = vc.add_verification_cards(_board(), _config())

        names = [c.name for c in cards]
        assert len(names) == len(set(names))

    def test_a_builders_card_says_what_its_close_must_carry(self) -> None:
        """The builder learns the evidence its close must carry from its card."""
        cards = _by_id(vc.add_verification_cards(_board(), _config()))

        assert all(key in cards["a"].description for key in ("commit", "branch"))

    def test_the_input_list_is_left_as_it_was(self) -> None:
        """The cards are copies; the caller's list is not edited in place."""
        board = _board()

        vc.add_verification_cards(board, _config())

        assert (board[1].dependencies, len(board)) == (["design_parser"], 5)


class TestTheBoardWrite:
    """The cards reach the board, and the verify cards name real card ids."""

    @pytest.mark.asyncio
    async def test_every_implement_card_on_the_board_has_a_verify_dependent(
        self,
    ) -> None:
        """Through ``create_tasks_on_board``, each implement card gains a check."""
        written: List[Dict[str, Any]] = []

        async def create_task(data: Dict[str, Any]) -> Task:
            written.append(data)
            made = _card(f"uuid-{len(written)}", data["name"])
            made.dependencies = list(data.get("dependencies") or [])
            made.inputs = dict(data.get("inputs") or {})
            made.task_type = data.get("task_type", "implement")
            return made

        kanban = Mock()
        kanban.create_task = AsyncMock(side_effect=create_task)
        kanban.update_task = AsyncMock()
        kanban.board_id = "b"
        creator = _Creator(kanban_client=kanban)

        created = await creator.create_tasks_on_board(
            vc.add_verification_cards(_board()[1:3], _config()), skip_validation=True
        )

        types = [c.task_type for c in created]
        assert (types.count("implement"), types.count("verify")) == (2, 2)

    @pytest.mark.asyncio
    async def test_the_card_a_verify_card_checks_is_named_by_its_board_id(
        self,
    ) -> None:
        """``implement_card`` is remapped from the decomposer's id to the board's."""
        originals = vc.add_verification_cards(_board()[1:2], _config())
        created = []
        for n, card in enumerate(originals):
            made = _card(f"uuid-{n}", card.name)
            made.inputs = dict(card.inputs or {})
            made.task_type = card.task_type
            created.append(made)
        kanban = Mock()
        kanban.update_task = AsyncMock()

        await vc.remap_card_inputs(kanban, originals, created)

        kanban.update_task.assert_awaited_once_with(
            "uuid-1",
            {
                "inputs": {
                    "verification_commands": ["pytest -q"],
                    "implement_card": "uuid-0",
                    "checked_card": originals[1].inputs["checked_card"],
                }
            },
        )


class TestOffChangesNothing:
    """With the option off, the decomposer's cards are exactly as before."""

    def test_apply_with_the_option_off_returns_the_same_cards(self) -> None:
        """No types, no new cards, no new edges."""
        board = _board()

        assert vc.apply_option(board, {}) is board

    def test_apply_with_the_option_on_adds_the_cards(self) -> None:
        """One check for each of the four cards a builder works on."""
        assert len(vc.apply_option(_board(), {"verification_cards": OPTION})) == 9


def _project_creator() -> Any:
    """The decomposer's creator with its collaborators stubbed out."""
    from unittest.mock import patch

    from src.integrations.nlp_tools import NaturalLanguageProjectCreator

    with (
        patch("src.integrations.nlp_tools.AdvancedPRDParser"),
        patch("src.integrations.nlp_tools.BoardAnalyzer"),
        patch("src.integrations.nlp_tools.ContextDetector"),
    ):
        creator = NaturalLanguageProjectCreator(
            kanban_client=Mock(), ai_engine=Mock(), subtask_manager=None
        )
    creator.kanban_client.update_task = AsyncMock()

    async def write(cards: List[Task]) -> List[Task]:
        written = []
        for n, card in enumerate(cards):
            made = _card(f"uuid-{n}", card.name)
            made.task_type = card.task_type
            made.inputs = dict(card.inputs or {})
            written.append(made)
        return written

    board_write = AsyncMock(side_effect=write)
    creator.create_tasks_on_board = board_write  # type: ignore[method-assign]
    return creator


class TestTheDecomposerPath:
    """``create_project_from_description`` writes its cards through one seam."""

    @pytest.mark.asyncio
    async def test_with_the_option_on_the_verify_cards_are_written(self) -> None:
        """The board write receives the checks, and their inputs are remapped."""
        creator = _project_creator()

        cards, _ = await creator._create_cards_with_checks(
            _board()[1:3], {"verification_cards": OPTION}
        )

        assert (
            [c.task_type for c in creator.create_tasks_on_board.await_args.args[0]],
            creator.kanban_client.update_task.await_count,
        ) == (["implement", "implement", "verify", "verify"], 2)

    @pytest.mark.asyncio
    async def test_with_the_option_off_the_cards_are_written_as_before(self) -> None:
        """The same cards, unchanged, and no input is rewritten."""
        creator = _project_creator()
        board = _board()

        cards, _ = await creator._create_cards_with_checks(board, {})

        assert (
            creator.create_tasks_on_board.await_args.args[0] is board,
            creator.kanban_client.update_task.await_count,
        ) == (True, 0)


class TestCodexP1s:
    """Codex P1s on #1147: checks are never split up, and verifiers commit nothing."""

    def test_the_verify_types_need_no_source_tree(self) -> None:
        """A verifier reads the builder's commit; its own close needs no commits."""
        declared = vc.registrations(_config())

        assert (
            declared["verify"]["requires_source_tree"],
            declared["verify-product"]["requires_source_tree"],
        ) == (False, False)

    def test_every_card_under_the_contract_is_marked(self) -> None:
        """Every card the option types is marked, design and documentation too (#967).

        Each is closed once, by its claimant, with evidence, so none may be
        split into subtasks that would close it with none.
        """
        cards = _by_id(vc.add_verification_cards(_board(), _config()))

        marked = sorted(
            c.id for c in cards.values() if vc.under_verification_contract(c)
        )
        assert marked == [
            "a",
            "a-verify",
            "b",
            "b-verify",
            "design_parser",
            "i",
            "i-verify-product",
            "r",
            "r-verify-documentation",
        ]

    def test_design_and_documentation_cards_say_what_their_close_carries(
        self,
    ) -> None:
        """Their builders read the fields on the card, and no verifier is promised."""
        cards = _by_id(vc.add_verification_cards(_board(), _config()))

        texts = [cards["design_parser"].description, cards["r"].description]
        assert all(
            "`files_changed`" in t and "`commit`" in t and "verifier" not in t
            for t in texts
        )

    @pytest.mark.asyncio
    async def test_a_card_under_the_contract_is_never_decomposed(self) -> None:
        """Splitting it would close it through subtasks, with no evidence or verdict."""
        from unittest.mock import patch

        cards = vc.add_verification_cards(_board()[1:2], _config())
        plain = _card("p", "Build the docs site")
        kanban = Mock()
        kanban.board_id = "b"
        creator = _Creator(kanban_client=kanban)
        creator.ai_engine = Mock()
        decompose = AsyncMock(return_value={"success": False})
        with (
            patch("src.marcus_mcp.coordinator.should_decompose", return_value=True),
            patch("src.marcus_mcp.coordinator.decompose_task", decompose),
        ):
            await creator._decompose_and_add_subtasks(cards + [plain], cards + [plain])

        queued = [c.args[0].name for c in decompose.await_args_list]
        assert queued == ["Build the docs site"]


@pytest.mark.asyncio
async def test_a_batch_whose_check_fails_to_be_created_is_refused() -> None:
    """Codex P2 on #1147: a lost check would drop the edges that make it a gate.

    The board refuses ``Verify: Build the lexer``; the write is refused as a
    whole, as a seeded batch is, rather than leaving B claimable as soon as A
    is done.
    """
    from src.core.error_framework import KanbanIntegrationError

    async def create_task(data: Dict[str, Any]) -> Task:
        if data["name"] == "Verify: Build the lexer":
            raise ValueError("the board refused this card")
        return _card(f"uuid-{data['name']}", data["name"])

    kanban = Mock()
    kanban.board_id = "b"
    kanban.create_task = AsyncMock(side_effect=create_task)
    kanban.update_task = AsyncMock()
    creator = _Creator(kanban_client=kanban)

    with pytest.raises(KanbanIntegrationError):
        await creator.create_tasks_on_board(
            vc.add_verification_cards(_board()[1:3], _config()), skip_validation=True
        )


class TestCodexThirdPass:
    """Codex P2s on #1147: a check gates integration strictly; a lost remap fails."""

    def test_only_checks_carry_the_check_flag(self) -> None:
        """The claim gate tells a check from a builder's card by this flag."""
        from src.core.task_claimability import VERIFICATION_CHECK_KEY

        cards = vc.add_verification_cards(_board(), _config())

        flagged = sorted(
            c.id
            for c in cards
            if (c.source_context or {}).get(VERIFICATION_CHECK_KEY) is True
        )
        assert flagged == [
            "a-verify",
            "b-verify",
            "i-verify-product",
            "r-verify-documentation",
        ]

    def test_a_declined_check_keeps_the_integration_card_waiting(self) -> None:
        """Best effort lets settled work through, but never an unpassed check."""
        from src.core.task_claimability import deps_allow_claim

        cards = _by_id(vc.add_verification_cards(_board(), _config()))
        for card in cards.values():
            card.status = TaskStatus.DONE
        cards["b-verify"].status = TaskStatus.DECLINED
        # Enough finished work that best effort alone would let it through.
        extra = [f"w{n}" for n in range(5)]
        for card_id in extra:
            cards[card_id] = _card(card_id, f"Work {card_id}")
            cards[card_id].status = TaskStatus.DONE
        integration = cards["i"]

        claimable, _ = deps_allow_claim(
            integration, integration.dependencies + extra, cards
        )

        assert claimable is False

    def test_a_declined_ordinary_card_still_lets_integration_through(self) -> None:
        """The best-effort rule for ordinary upstream work is unchanged."""
        from src.core.task_claimability import deps_allow_claim

        cards = _by_id(vc.add_verification_cards(_board(), _config()))
        for card in cards.values():
            card.status = TaskStatus.DONE
        extra = [f"w{n}" for n in range(5)]
        for card_id in extra:
            cards[card_id] = _card(card_id, f"Work {card_id}")
            cards[card_id].status = TaskStatus.DONE
        cards["w0"].status = TaskStatus.DECLINED
        integration = cards["i"]

        claimable, _ = deps_allow_claim(
            integration, integration.dependencies + extra, cards
        )

        assert claimable is True

    @pytest.mark.asyncio
    async def test_a_remap_the_board_refuses_fails_the_write(self) -> None:
        """A check left naming a card that does not exist would strand the board."""
        from src.core.error_framework import KanbanIntegrationError

        originals = vc.add_verification_cards(_board()[1:2], _config())
        created = []
        for n, card in enumerate(originals):
            made = _card(f"uuid-{n}", card.name)
            made.inputs = dict(card.inputs or {})
            created.append(made)
        kanban = Mock()
        kanban.update_task = AsyncMock(side_effect=ConnectionError("board down"))

        with pytest.raises(KanbanIntegrationError):
            await vc.remap_card_inputs(kanban, originals, created, pause=0.0)


def _seeded(
    card_id: str, name: str, task_type: Optional[str] = None, **kw: Any
) -> Task:
    """A seeded card: ``task_type`` given by the caller, or the default."""
    card = _card(card_id, name, **kw)
    card.source_type = "seeded"
    card.source_context = {"seeded": True}
    if task_type is not None:
        card.task_type = task_type
        card.source_context[vc.SEEDED_TYPE_GIVEN_KEY] = True
    return card


class TestSeededBoards:
    """Contract 2.12.0 (#1150): the option works on a seeded board too."""

    def test_a_seeded_card_with_no_type_gets_a_check_as_the_decomposers_do(
        self,
    ) -> None:
        """A builder's card, typed implement, with a verify card after it."""
        cards = _by_id(vc.add_verification_cards([_seeded("a", "Build it")], _config()))

        assert (cards["a"].task_type, cards["a-verify"].dependencies) == (
            "implement",
            ["a"],
        )

    def test_a_seeded_integration_card_keeps_its_type_and_gets_a_product_check(
        self,
    ) -> None:
        """The caller named it integration; the check is a verify-product card."""
        cards = _by_id(
            vc.add_verification_cards(
                [_seeded("i", "Join it", task_type="integration")], _config()
            )
        )

        assert (
            cards["i"].task_type,
            cards["i-verify-product"].inputs[vc.INTEGRATION_CARD_KEY],
        ) == ("integration", "i")

    def test_a_seeded_card_of_the_callers_own_type_is_left_alone(self) -> None:
        """A type the option does not know gets no check and is not marked."""
        cards = _by_id(
            vc.add_verification_cards(
                [_seeded("s", "Ship it", task_type="ship")], _config()
            )
        )

        assert (
            sorted(cards),
            cards["s"].task_type,
            vc.under_verification_contract(cards["s"]),
        ) == (["s"], "ship", False)

    def test_a_seeded_card_named_implement_with_a_documentation_label_stays_implement(
        self,
    ) -> None:
        """A type the caller gave wins over the labels."""
        cards = _by_id(
            vc.add_verification_cards(
                [_seeded("d", "Docs", task_type="implement", labels=["documentation"])],
                _config(),
            )
        )

        assert (cards["d"].task_type, "d-verify" in cards) == ("implement", True)

    def test_a_seeded_documentation_card_gets_its_evidence_and_a_check(
        self,
    ) -> None:
        """The README card named by the caller is a documentation card."""
        cards = _by_id(
            vc.add_verification_cards(
                [_seeded("r", "README", task_type="documentation")], _config()
            )
        )

        assert (
            sorted(cards),
            "`files_changed`" in (cards["r"].description or ""),
            vc.under_verification_contract(cards["r"]),
        ) == (["r", "r-verify-documentation"], True, True)

    def test_a_check_never_takes_the_id_of_a_seeded_card(self) -> None:
        """Seeded ``x`` and ``x-verify``: each check gets its own id (Codex P2)."""
        cards = vc.add_verification_cards(
            [_seeded("x", "Build x"), _seeded("x-verify", "Build the verifier")],
            _config(),
        )

        ids = [c.id for c in cards]
        checks = {
            c.inputs[vc.IMPLEMENT_CARD_KEY]: c for c in cards if c.task_type == "verify"
        }
        assert (
            len(ids) == len(set(ids)),
            checks["x"].dependencies,
            checks["x-verify"].dependencies,
        ) == (True, ["x"], ["x-verify"])

    def test_a_check_never_takes_the_name_of_a_seeded_card(self) -> None:
        """``Build parser`` and ``Verify: Build parser``: names stay unique (Codex P2).

        The board write and the input remap match cards by name, so a
        generated check named like a seeded card would shadow it.
        """
        cards = vc.add_verification_cards(
            [_seeded("a", "Build parser"), _seeded("b", "Verify: Build parser")],
            _config(),
        )

        names = [c.name for c in cards]
        checks = {
            c.inputs[vc.IMPLEMENT_CARD_KEY]: c.name
            for c in cards
            if c.task_type == "verify"
        }
        assert (len(names) == len(set(names)), checks["b"]) == (
            True,
            "Verify: Verify: Build parser",
        )


class TestNobodyWillCheck:
    """Whoever creates a project hears that no verifier will look at it (#976)."""

    def test_a_described_project_without_checks_is_warned_about(self) -> None:
        """Two builders' cards and the integration card hold code."""
        warning = vc.no_checks_warning(_board(), {})

        assert "3 cards" in warning and "options.verification_cards" in warning

    @pytest.mark.parametrize(
        ("labels", "given", "warned"),
        [
            (["implement"], None, True),
            (["Implementation"], None, True),
            ([], "implement", True),
            ([], None, False),
            (["case:tow-1"], "find", False),
        ],
    )
    def test_a_seeded_card_counts_when_it_says_that_it_is_code(
        self, labels: List[str], given: Optional[str], warned: bool
    ) -> None:
        """An extension's own cards are none of the software builder's business."""
        card = _seeded("x", "A card", labels=labels, task_type=given)

        assert bool(vc.no_checks_warning([card], {"tasks": [{}]})) is warned

    def test_a_card_that_started_done_is_not_counted(self) -> None:
        """Nobody will work on it, so there is nothing to check (#989)."""
        card = _seeded("x", "A card", labels=["implement"], task_type=None)
        card.status = TaskStatus.DONE

        assert vc.no_checks_warning([card], {"tasks": [{}]}) == ""

    @pytest.mark.parametrize(
        "options",
        [
            {vc.OPTION: OPTION},
            {"task_type_registrations": {"look": {"verifies_task_type": "implement"}}},
        ],
    )
    def test_a_project_with_checks_is_not_warned_about(
        self, options: Dict[str, Any]
    ) -> None:
        """The option's checks, or the project's own."""
        assert vc.no_checks_warning(_board(), options) == ""


def _about() -> Task:
    """The card every project has, of a project made with the option."""
    card = _card("about", "About: it")
    card.source_context = {vc.KEPT_OPTION_KEY: OPTION}
    return card


class TestCardsAddedLater:
    """A card added to a board whose cards are checked is checked too (#1202)."""

    def _board_with_checks(self) -> List[Task]:
        """A board made with the option, as it reads back."""
        return [_about(), *vc.add_verification_cards(_board(), _config())]

    def test_the_boards_own_commands_are_used(self) -> None:
        """The About card keeps them."""
        assert vc.option_of_board(self._board_with_checks()) == {
            "commands": ["pytest -q"],
            "product_commands": ["python -m app --smoke"],
        }

    def test_commands_no_card_has_used_yet_are_not_lost(self) -> None:
        """The first integration card of a project gets the product's commands."""
        first = _seeded("a", "Look at it", task_type="work")

        cards = _by_id(
            vc.add_checks_to_added(
                [_seeded("i", "Join", task_type="integration")], [_about(), first]
            )
        )

        assert cards["i-verify-product"].inputs[vc.COMMANDS_KEY] == [
            "python -m app --smoke"
        ]

    def test_an_added_card_gets_its_check(self) -> None:
        """With the commands every other card is checked with."""
        added = vc.add_checks_to_added(
            [_seeded("n", "Export")], self._board_with_checks()
        )

        cards = _by_id(added)
        assert (cards["n"].task_type, cards["n-verify"].inputs[vc.COMMANDS_KEY]) == (
            "implement",
            ["pytest -q"],
        )

    def test_it_waits_for_the_check_of_the_card_it_builds_on(self) -> None:
        """``a`` can be done and its work not on main yet."""
        new = _seeded("n", "Export", deps=["a"])

        cards = _by_id(vc.add_checks_to_added([new], self._board_with_checks()))

        assert cards["n"].dependencies == ["a", "a-verify"]

    def test_names_already_on_the_board_are_not_taken_again(self) -> None:
        """A second card of one name is legal; its check needs a name of its own."""
        added = vc.add_checks_to_added(
            [_seeded("n", "Build the lexer")], self._board_with_checks()
        )

        assert [c.name for c in added][-1] == "Verify: Build the lexer (2)"

    def test_a_board_without_checks_is_left_alone(self) -> None:
        """Its creator turned them off, or it is not software."""
        cards = [_seeded("n", "Export")]

        assert vc.add_checks_to_added(cards, _board()) is cards
        assert vc.option_of_board(_board()) is None

    def test_nothing_starts_done_behind_a_check_that_is_open(self) -> None:
        """``a`` is done and its check is not, so its work is not settled (#989).

        A note that started done behind it would let the cards after the note
        start before the check.
        """
        board = self._board_with_checks()
        cards = _by_id(board)
        note = {
            "name": "Note",
            "task_type": "note",
            "status": "done",
            "depends_on": ["a"],
        }

        cards["a"].status = TaskStatus.DONE
        assert validate_seed_specs([note], board) == [
            "tasks[0] cannot start done: it depends on 'a', whose check is not done"
        ]

        cards["a-verify"].status = TaskStatus.DONE
        assert validate_seed_specs([note], board) == []
