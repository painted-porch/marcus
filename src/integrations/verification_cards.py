"""
Verification as a card, for the software-building decomposer (issue #966).

Verification becomes a card (decided 2026-11-13, ``docs/architecture/
software-extension-extraction.md`` section 2): a builder closes an
``implement`` card on its own evidence, and a dependent ``verify`` card, taken
by a verifier agent and never by the builder (ADR-0013 K12), carries the
verdict. This module is the decomposer's half of that, behind the
``create_project`` option ``verification_cards``, which is off by default:

- it declares the four software card types (``implement``, ``verify``,
  ``integration``, ``verify-product``) with their evidence and
  ``verifies_task_type``, as the scoping document's declaration table does,
  and ``design`` and ``documentation`` with theirs (#967), so every card it
  types is declared, closed once with evidence, and never split into
  subtasks, and with ``builder_roles`` named none of a builder's cards is
  offered to a verifier;
- it writes a check card after every card a builder works on
  (:data:`CHECK_OF`), because the check is also what puts the work on
  ``main`` (the verifier lands it; the kernel stopped in #969), each carrying
  the commands to run (written here, at setup, never chosen by the builder: the
  Multi-Agency Proclamation, v2) and the id of the card it checks;
- every card that waited on a builder's card also waits on its verify card,
  so nothing downstream starts on work that has not been verified;
- each builder's card says what evidence its close must carry.

It is software knowledge in the kernel, like the decomposer it serves, and
leaves the kernel with it (Track C, #932). It is off by default because a
board of verify cards with no verifier running would leave every downstream
card waiting forever; software runs turn it on when they launch a verifier
(step 3.6, #967).
"""

from __future__ import annotations

import asyncio
import copy
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.core.error_framework import ErrorContext, KanbanIntegrationError
from src.core.models import Task, TaskStatus
from src.core.task_claimability import (
    COORDINATOR_ASSIGNEE,
    RECONCILIATION_TYPE,
    VERIFICATION_CHECK_KEY,
    is_integration_task,
)

logger = logging.getLogger(__name__)

#: The ``create_project`` option that turns verification cards on.
OPTION = "verification_cards"
#: The role verify cards are offered to (kernel contract 2.7.0).
VERIFIER_ROLE = "verifier"

IMPLEMENT = "implement"
VERIFY = "verify"
INTEGRATION = "integration"
VERIFY_PRODUCT = "verify-product"
DESIGN = "design"
VERIFY_DESIGN = "verify-design"
DOCUMENTATION = "documentation"
VERIFY_DOCUMENTATION = "verify-documentation"

#: What an implement card's close must carry. The verifier reads ``commit``
#: and ``branch`` through the handoff.
IMPLEMENT_EVIDENCE: Tuple[str, ...] = ("files_changed", "tests_run", "branch", "commit")
#: An integration card carries the same, plus the composition it assembled and
#: the command with which the verifier starts the finished product (#981).
INTEGRATION_EVIDENCE: Tuple[str, ...] = IMPLEMENT_EVIDENCE + (
    "composition",
    "start_command",
)
#: What a design or documentation card's close carries (#967): every card the
#: option types is declared, and a declared type closes with evidence.
OTHER_EVIDENCE: Tuple[str, ...] = ("files_changed", "branch", "commit")
#: Set by ``build_seeded_tasks`` on a seeded card whose spec names its
#: ``task_type``: the option keeps that type rather than typing it (#1150).
SEEDED_TYPE_GIVEN_KEY = "task_type_given"
#: What a verify card's close carries (the verifier's verdict).
VERIFY_EVIDENCE: Tuple[str, ...] = ("verdict", "checks")
#: What a verify-product card's close carries (the product verdict).
VERIFY_PRODUCT_EVIDENCE: Tuple[str, ...] = ("verdict", "probes")
#: What the kernel's own reconciliation card closes with: which work stays.
RECONCILIATION_EVIDENCE: Tuple[str, ...] = ("decision",)

#: The check cards' inputs that name the card each one checks.
IMPLEMENT_CARD_KEY = "implement_card"
INTEGRATION_CARD_KEY = "integration_card"
DOCUMENTATION_CARD_KEY = "documentation_card"
DESIGN_CARD_KEY = "design_card"
#: Each builder's card type, with the check that follows it and the input in
#: which that check names it. A type verifies one type, and names from
#: upstream checks ride down the board, so each has its own (#969).
CHECK_OF: Dict[str, Tuple[str, str]] = {
    IMPLEMENT: (VERIFY, IMPLEMENT_CARD_KEY),
    INTEGRATION: (VERIFY_PRODUCT, INTEGRATION_CARD_KEY),
    DOCUMENTATION: (VERIFY_DOCUMENTATION, DOCUMENTATION_CARD_KEY),
    DESIGN: (VERIFY_DESIGN, DESIGN_CARD_KEY),
}
COMMANDS_KEY = "verification_commands"
#: The verify card's input that says what the card it checks asks for, so that
#: the verifier can review the code against it (#975).
ASKED_FOR_KEY = "checked_card"

#: Labels with which a seeded card says that its work is code.
CODE_LABELS = frozenset({"implement", "implementation"})

_OPTION_KEYS = ("commands", "product_commands", "builder_roles")

#: The ``source_context`` key that marks a card under the verification
#: contract: closed once, by the agent that claimed it, with evidence. Such a
#: card is never decomposed into subtasks, whose completion would close it
#: with neither evidence nor verdict (Codex P1 on #1147).
CONTRACT_KEY = "verification_contract"
#: The ``source_context`` key of a project's About card under which the option
#: is kept, for the checks of cards added later (#1202).
KEPT_OPTION_KEY = "verification_option"


@dataclass(frozen=True)
class VerificationConfig:
    """
    The ``verification_cards`` option, checked.

    Parameters
    ----------
    commands : Tuple[str, ...]
        What every ``verify`` card runs at the builder's commit; empty when
        there is nothing to run, and the check only lands the work.
    product_commands : Tuple[str, ...]
        What every ``verify-product`` card runs; the commands when not given.
    builder_roles : Tuple[str, ...]
        The roles builder cards are offered to; empty offers them to every
        role, since the kernel cannot know a run's builder roles.
    """

    commands: Tuple[str, ...]
    product_commands: Tuple[str, ...]
    builder_roles: Tuple[str, ...]


def _names(value: Any, key: str, may_be_empty: bool = False) -> Tuple[str, ...]:
    """Return a list of non-empty strings as a tuple, or raise."""
    if (
        not isinstance(value, list)
        or not (value or may_be_empty)
        or not all(isinstance(item, str) and item.strip() for item in value)
    ):
        raise ValueError(
            f"{OPTION}.{key} must be a {'' if may_be_empty else 'non-empty '}list of "
            f"non-empty strings, got {value!r}"
        )
    return tuple(item.strip() for item in value)


def parse_option(value: Any) -> Optional[VerificationConfig]:
    """
    Read the ``verification_cards`` option.

    Parameters
    ----------
    value : Any
        ``options.verification_cards`` as the caller sent it.

    Returns
    -------
    Optional[VerificationConfig]
        None when the option is absent, ``false`` or empty: off, the default.

    Raises
    ------
    ValueError
        When it is on but malformed; the message names the problem. ``true``
        alone is refused: that there is nothing to run is said with an empty
        ``commands`` list (contract 2.13.0, #969), never guessed.
    """
    if value is None or value is False or value == {}:
        return None
    if not isinstance(value, dict):
        raise ValueError(
            f"{OPTION} must be an object with a commands list, got {value!r}; "
            "an empty list says there is nothing to run"
        )
    unknown = sorted(set(value) - set(_OPTION_KEYS))
    if unknown:
        raise ValueError(
            f"{OPTION} has unknown keys {unknown}; it takes {list(_OPTION_KEYS)}"
        )
    if "commands" not in value:
        raise ValueError(f"{OPTION}.commands is required")
    commands = _names(value["commands"], "commands", may_be_empty=True)
    product = (
        _names(value["product_commands"], "product_commands", may_be_empty=True)
        if "product_commands" in value
        else commands
    )
    roles = (
        _names(value["builder_roles"], "builder_roles")
        if "builder_roles" in value
        else ()
    )
    return VerificationConfig(commands, product, roles)


def registrations(config: VerificationConfig) -> Dict[str, Dict[str, Any]]:
    """
    Return the software card types, as the kernel's declaration.

    ``design`` and ``documentation`` are declared too, with the evidence
    their close carries, and with ``builder_roles`` named every builder type
    is offered to those roles alone, so the verifier is never handed a
    builder's card (#967).

    Parameters
    ----------
    config : VerificationConfig
        The option; its ``builder_roles`` limit who builder cards go to.

    Returns
    -------
    Dict[str, Dict[str, Any]]
        For ``create_project(options.task_type_registrations)``.
    """

    def schema(required: Sequence[str]) -> Dict[str, Any]:
        return {"type": "object", "required": list(required)}

    def _light_check(checked: str) -> Dict[str, Any]:
        """Declare the check of a card with nothing to run: it lands the work."""
        return {
            "evidence_schema": schema(VERIFY_EVIDENCE),
            "verifies_task_type": checked,
            "offered_to_roles": [VERIFIER_ROLE],
            "requires_source_tree": False,
        }

    builders: Dict[str, Any] = (
        {"offered_to_roles": list(config.builder_roles)} if config.builder_roles else {}
    )
    # Issue #967: design and documentation cards are builders' work too. A
    # verifier is offered any card no declaration keeps from it, and no
    # kernel tool lets it hand one back, so these two types are declared,
    # for the builder roles when named. A declared type closes with
    # evidence (contract section 5), so each says what its close carries.
    return {
        DESIGN: {"evidence_schema": schema(OTHER_EVIDENCE), **builders},
        DOCUMENTATION: {"evidence_schema": schema(OTHER_EVIDENCE), **builders},
        IMPLEMENT: {"evidence_schema": schema(IMPLEMENT_EVIDENCE), **builders},
        INTEGRATION: {"evidence_schema": schema(INTEGRATION_EVIDENCE), **builders},
        # A verifier reads the builder's commit and commits nothing itself,
        # so its close skips the commit and merge gates (Codex P1 on #1147).
        VERIFY: {
            "evidence_schema": schema(VERIFY_EVIDENCE),
            "verifies_task_type": IMPLEMENT,
            "offered_to_roles": [VERIFIER_ROLE],
            "requires_source_tree": False,
        },
        VERIFY_DOCUMENTATION: _light_check(DOCUMENTATION),
        VERIFY_DESIGN: _light_check(DESIGN),
        VERIFY_PRODUCT: {
            "evidence_schema": schema(VERIFY_PRODUCT_EVIDENCE),
            "verifies_task_type": INTEGRATION,
            "offered_to_roles": [VERIFIER_ROLE],
            "requires_source_tree": False,
        },
        # The kernel opens this card itself when two sessions finished one
        # task. It is a decision, so it has no commits and no check; without
        # a declaration the verifier could be offered it (#969).
        RECONCILIATION_TYPE: {
            "evidence_schema": schema(RECONCILIATION_EVIDENCE),
            "requires_source_tree": False,
            **builders,
        },
    }


def _mark(card: Task) -> None:
    """Mark a card as under the verification contract."""
    card.source_context = {**dict(card.source_context or {}), CONTRACT_KEY: True}


def under_verification_contract(task: Any) -> bool:
    """
    Say whether a card is under the verification contract.

    Parameters
    ----------
    task : Any
        A card, as the decomposer holds it.

    Returns
    -------
    bool
        True for builders' cards and checks the option typed; such a card is
        closed once, by its claimant, with evidence, and never decomposed.
    """
    context = getattr(task, "source_context", None)
    return isinstance(context, dict) and context.get(CONTRACT_KEY) is True


def _is_design(task: Task) -> bool:
    """Say whether a card is a bundled design card, as the decomposer marks it."""
    return "design" in (task.labels or []) and (task.name or "").lower().startswith(
        "design"
    )


def _is_documentation(task: Task) -> bool:
    """Say whether a card is documentation: labelled so, or a README card."""
    return "documentation" in (task.labels or []) or "README" in (task.name or "")


def _evidence_sentence(required: Sequence[str]) -> str:
    """Return the sentence that tells a builder what its close must report."""
    fields = ", ".join(f"`{name}`" for name in required)
    return (
        "\n\nWhen you close this card, report evidence with these fields: "
        f"{fields}. `files_changed` lists the files you changed, `tests_run` the "
        "tests you ran and their results, `branch` your branch and `commit` the "
        "commit that holds your work. A verifier checks that commit before "
        "anything that depends on this card starts."
    )


def _start_sentence() -> str:
    """Return what tells an integration card's builder how its product is checked.

    The verifier reads these fields from the evidence, through the handoff
    (``marcus_software/product.py``). It adds them to the commands written at
    setup, so they decide nothing the project did not ask for.
    """
    return (
        "\n\n`composition` says what you put together. `start_command` is how "
        "the verifier starts the finished product, in a clean checkout of your "
        "commit, before the work is accepted. Write it as it is typed at the top "
        "of the project, never with the path of your own folder, and run it "
        "yourself first:\n"
        "- For a program that ends by itself, give a command that does something "
        "a user would do and exits 0, such as `python3 convert.py sample.csv`.\n"
        "- For a program that keeps running, such as a server, also report "
        "`readiness_probe`, a command that succeeds once it answers, such as "
        "`curl -f http://localhost:3000`. Stop your own copy before you close "
        "this card.\n"
        "- For more than one way to start it, also report `verifications`, a list "
        "of objects with a `command` and, where needed, a `readiness_probe`.\n"
        "- If there is nothing to start, report `start_command` as null and say "
        "why in your message."
    )


def _other_evidence_sentence() -> str:
    """Return the sentence telling a design or documentation card what to report."""
    fields = ", ".join(f"`{name}`" for name in OTHER_EVIDENCE)
    return (
        "\n\nWhen you close this card, report evidence with these fields: "
        f"{fields}. `files_changed` lists the files you wrote or changed, "
        "`branch` your branch and `commit` the commit that holds them."
    )


def _unused_id(wanted: str, taken: Set[str]) -> str:
    """Return ``wanted``, or ``wanted-2``, ``wanted-3`` ..., whichever no card has.

    A seeded board's ids are the caller's, so a builder ``x`` and a card the
    caller named ``x-verify`` can both exist; a check must never take a
    card's id, or the id-keyed edge and input remaps would point one card's
    check at another (Codex P2 on #1153).
    """
    candidate, n = wanted, 1
    while candidate in taken:
        n += 1
        candidate = f"{wanted}-{n}"
    taken.add(candidate)
    return candidate


def _unused_name(wanted: str, taken: Set[str]) -> str:
    """Return ``wanted``, or ``wanted (2)``, ``wanted (3)`` ..., whichever no card has.

    The board write and the input remap match cards by name, so a check
    named like another card would shadow it (Codex P2 on #1153).
    """
    candidate, n = wanted, 1
    while candidate in taken:
        n += 1
        candidate = f"{wanted} ({n})"
    taken.add(candidate)
    return candidate


def _asked_for(card: Task) -> Dict[str, Any]:
    """Return what a card asks for, as setup wrote it.

    A checker sees its own ``inputs`` and nothing the builder logged (#1162),
    and a check has no criteria of its own, so what it checks against has to
    be written here. Setup is the author, as it is of the commands: how work is
    judged is part of the task contract (Multi-Agency Proclamation, v2).

    Parameters
    ----------
    card : Task
        The builder's card, before the sentence about evidence is added.

    Returns
    -------
    Dict[str, Any]
        Its name, description, labels and both lists of criteria.
    """
    return {
        "name": card.name,
        "description": card.description or "",
        "labels": list(card.labels or []),
        "completion_criteria": copy.deepcopy(card.completion_criteria),
        "acceptance_criteria": list(card.acceptance_criteria or []),
    }


def _check_card(
    builder: Task,
    check_type: str,
    key: str,
    commands: Sequence[str],
    taken: Set[str],
    names: Set[str],
) -> Task:
    """Return the card that checks ``builder``, depending on it alone."""
    check = copy.copy(builder)
    check.id = _unused_id(f"{builder.id}-{check_type}", taken)
    check.name = _unused_name(f"Verify: {builder.name}", names)
    check.description = (
        f"Check the work of '{builder.name}': run the verification commands at "
        "the builder's commit and report the verdict. Never taken by the "
        "builder of that card."
    )
    check.task_type = check_type
    check.dependencies = [builder.id]
    check.inputs = {COMMANDS_KEY: list(commands), key: builder.id}
    check.labels = ["verification"]
    check.assigned_to = None
    check.acceptance_criteria = []
    check.source_context = {VERIFICATION_CHECK_KEY: True}
    _mark(check)
    return check


#: What each type's description gains: what its close must carry.
_SENTENCES: Dict[str, str] = {
    IMPLEMENT: _evidence_sentence(IMPLEMENT_EVIDENCE),
    INTEGRATION: _evidence_sentence(INTEGRATION_EVIDENCE) + _start_sentence(),
    DOCUMENTATION: _other_evidence_sentence(),
    DESIGN: _other_evidence_sentence(),
}


def _kind_of(card: Task) -> Optional[str]:
    """
    Return the type the option gives a card, or None to leave it alone.

    A seeded card whose spec named its type keeps it (#1150), and any type
    but the four builders' types is the caller's own and is left alone: it
    gets no check, so nothing lands its work. Every other card is typed from
    its labels and name, as the decomposer's always were.

    Parameters
    ----------
    card : Task
        A card before the board write.

    Returns
    -------
    Optional[str]
        One of the four builder-side types, or None.
    """
    if (card.source_context or {}).get(SEEDED_TYPE_GIVEN_KEY):
        given = card.task_type
        return (
            given if given in (IMPLEMENT, INTEGRATION, DESIGN, DOCUMENTATION) else None
        )
    if _is_design(card):
        return DESIGN
    if _is_documentation(card):
        return DOCUMENTATION
    if is_integration_task(card):
        return INTEGRATION
    return IMPLEMENT


def add_verification_cards(
    tasks: Sequence[Task], config: VerificationConfig, board: Sequence[Task] = ()
) -> List[Task]:
    """
    Type the decomposer's cards and add a check after every builder's card.

    Parameters
    ----------
    tasks : Sequence[Task]
        The decomposer's cards, with its own ids, before the board write. The
        list and its cards are not edited; copies are returned.
    config : VerificationConfig
        The option.
    board : Sequence[Task]
        The cards already on the board, whose ids and names are taken.

    Returns
    -------
    List[Task]
        The cards, typed, followed by one check per card a builder works on
        (:data:`CHECK_OF`). Every card that depended on a builder's card also
        depends on its check.
    """
    cards = [copy.copy(task) for task in tasks]
    for card in cards:
        card.dependencies = list(card.dependencies or [])
        card.labels = list(card.labels or [])
        card.inputs = dict(card.inputs or {})
    checks: List[Task] = []
    check_of: Dict[str, str] = {}
    taken = {card.id for card in (*cards, *board)}
    names = {card.name for card in (*cards, *board)}
    commands = {IMPLEMENT: config.commands, INTEGRATION: config.product_commands}
    for card in cards:
        kind = _kind_of(card)
        if kind is None:
            continue
        card.task_type = kind
        asked_for = _asked_for(card)
        card.description = (card.description or "") + _SENTENCES[kind]
        _mark(card)
        if kind == DESIGN and card.assigned_to == COORDINATOR_ASSIGNEE:
            # Marcus writes this one itself when the project is created. No
            # builder claims it and no branch holds it, so there is nothing
            # to check or land.
            continue
        check_type, key = CHECK_OF[kind]
        check = _check_card(card, check_type, key, commands.get(kind, ()), taken, names)
        if kind == IMPLEMENT:
            # The only kind whose code is reviewed.
            check.inputs[ASKED_FOR_KEY] = asked_for
        checks.append(check)
        check_of[card.id] = check.id
    for card in cards:
        extra = [check_of[dep] for dep in card.dependencies if dep in check_of]
        card.dependencies.extend(c for c in extra if c not in card.dependencies)
    logger.info(
        "Verification cards: %d checks added for %d cards", len(checks), len(cards)
    )
    return cards + checks


def apply_option(tasks: List[Task], options: Optional[Mapping[str, Any]]) -> List[Task]:
    """
    Add verification cards when ``options`` turns them on; else change nothing.

    Parameters
    ----------
    tasks : List[Task]
        The decomposer's cards.
    options : Optional[Mapping[str, Any]]
        ``create_project``'s options, already validated.

    Returns
    -------
    List[Task]
        ``tasks`` itself when the option is off.
    """
    config = parse_option((options or {}).get(OPTION))
    if config is None:
        return tasks
    return add_verification_cards(tasks, config)


def option_of_board(board: Sequence[Task]) -> Optional[Dict[str, Any]]:
    """
    Return the option a project was made with, as its About card keeps it.

    Parameters
    ----------
    board : Sequence[Task]
        One project's cards.

    Returns
    -------
    Optional[Dict[str, Any]]
        ``create_project``'s ``options.verification_cards``; None when the
        project was made without it.
    """
    for card in board:
        option = (card.source_context or {}).get(KEPT_OPTION_KEY)
        if isinstance(option, dict):
            return dict(option)
    return None


def checks_on_board(board: Sequence[Task]) -> Dict[str, str]:
    """
    Say which card checks which, on a board whose cards are checked.

    Parameters
    ----------
    board : Sequence[Task]
        One project's cards.

    Returns
    -------
    Dict[str, str]
        The id of each checked card, with the id of its check. Empty when the
        project was made without :data:`OPTION`.
    """
    if parse_option(option_of_board(board)) is None:
        return {}
    checks: Dict[str, str] = {}
    for check in board:
        for check_type, key in CHECK_OF.values():
            if check.task_type == check_type:
                # The handoff carries the other checks' keys down as well.
                checks[str((check.inputs or {}).get(key))] = check.id
    return checks


def add_checks_to_added(tasks: List[Task], board: Sequence[Task]) -> List[Task]:
    """
    Add checks for cards that join a board whose cards are checked (#1202).

    Without one, a card's work would never reach ``main``: only the verifier
    puts it there, and it works from check cards.

    Parameters
    ----------
    tasks : List[Task]
        The new cards, before the board write.
    board : Sequence[Task]
        The project's cards so far.

    Returns
    -------
    List[Task]
        ``tasks`` itself when the project has no checks; else the cards with
        their checks. A new card that depends on an earlier builder's card
        also depends on that card's check.
    """
    config = parse_option(option_of_board(board))
    if config is None:
        return tasks
    cards = add_verification_cards(tasks, config, board)
    earlier = checks_on_board(board)
    for card in cards:
        extra = [earlier[dep] for dep in card.dependencies if dep in earlier]
        card.dependencies.extend(c for c in extra if c not in card.dependencies)
    return cards


def option_on(options: Optional[Mapping[str, Any]]) -> bool:
    """
    Say whether ``options`` turns verification cards on.

    Parameters
    ----------
    options : Optional[Mapping[str, Any]]
        ``create_project``'s options, already validated.

    Returns
    -------
    bool
        True when the option is present and not off.
    """
    return parse_option((options or {}).get(OPTION)) is not None


def _holds_code(card: Task, seeded: bool) -> bool:
    """
    Say whether a card's work is code, on a board without check cards.

    Every implementation and integration card of the decomposer holds code. A
    seeded board can be any kind of project, so a card of it counts only when
    it says so, by its type or a label.
    """
    if not seeded:
        return _kind_of(card) in (IMPLEMENT, INTEGRATION)
    if (card.source_context or {}).get(SEEDED_TYPE_GIVEN_KEY):
        return card.task_type in (IMPLEMENT, INTEGRATION)
    labels = {str(label).strip().lower() for label in card.labels or []}
    return bool(labels & CODE_LABELS) or is_integration_task(card)


def no_checks_warning(
    tasks: Sequence[Task], options: Optional[Mapping[str, Any]]
) -> str:
    """
    Say that nobody will check a new project's code, when that is so.

    The kernel reviews no code and puts none on ``main`` (#969, #976): a check
    card's verifier does. A project created without check cards has neither,
    and whoever creates it should hear so then.

    Parameters
    ----------
    tasks : Sequence[Task]
        The project's cards, as written on the board.
    options : Optional[Mapping[str, Any]]
        ``create_project``'s options, already validated.

    Returns
    -------
    str
        The warning; empty when the option is on, when the project declares a
        check of its own for ``implement`` cards, or when no card holds code.
    """
    options = options or {}
    if option_on(options):
        return ""
    declared = options.get("task_type_registrations") or {}
    if any(
        isinstance(entry, dict) and entry.get("verifies_task_type") == IMPLEMENT
        for entry in declared.values()
    ):
        return ""
    seeded = bool(options.get("tasks"))
    count = sum(
        1
        for card in tasks
        # Nobody works on a card that started done (#989).
        if card.status != TaskStatus.DONE and _holds_code(card, seeded)
    )
    if not count:
        return ""
    cards = "1 card holds" if count == 1 else f"{count} cards hold"
    return (
        f"NO VERIFIER: {cards} code, and nobody will test it, review it or put it "
        "on main. Each closes on its agent's word, and the work stays on that "
        "agent's branch. To have it checked, create the project with "
        "options.verification_cards and start marcus-software's verifier beside "
        "your agents; see 'Without the launcher' in "
        "docs/source/software-building/checking-and-merging.md."
    )


async def remap_card_inputs(
    kanban_client: Any,
    originals: Sequence[Task],
    created: Sequence[Task],
    attempts: int = 3,
    pause: float = 1.0,
) -> None:
    """
    Point the card each check names at its board id.

    The decomposer names cards by its own ids; the board gives them new ones,
    and ``create_tasks_on_board`` remaps dependencies, matching cards by name,
    but not inputs. This does the same for the input that names a check's card.

    Parameters
    ----------
    kanban_client : Any
        The board, for ``update_task``.
    originals : Sequence[Task]
        The cards as written, with the decomposer's ids.
    created : Sequence[Task]
        The cards as the board returned them.
    attempts : int
        Tries for each write before giving up.
    pause : float
        Seconds between tries.

    Raises
    ------
    KanbanIntegrationError
        When a check's input cannot be written: a check naming a card that
        does not exist would leave its verifier nothing to inspect, so the
        write fails rather than report a board that is ready (Codex P2 on
        PR #1147).
    """
    by_name = {task.name: task for task in originals}
    board_id: Dict[str, str] = {}
    for card in created:
        original = by_name.get(card.name)
        if original is not None and original.id and card.id:
            board_id[str(original.id)] = str(card.id)
    for card in created:
        inputs = dict(getattr(card, "inputs", None) or {})
        changed = False
        for _, key in CHECK_OF.values():
            value = inputs.get(key)
            if isinstance(value, str) and value in board_id:
                inputs[key] = board_id[value]
                changed = True
        if not changed:
            continue
        last_error: Optional[Exception] = None
        for attempt in range(attempts):
            if attempt and pause:
                await asyncio.sleep(pause)
            try:
                await kanban_client.update_task(card.id, {"inputs": inputs})
                card.inputs = inputs
                last_error = None
                break
            except Exception as error:  # noqa: BLE001 - retried, then raised
                last_error = error
                logger.warning(
                    "Could not point check %s at its card's board id: %s",
                    card.id,
                    error,
                )
        if last_error is not None:
            raise KanbanIntegrationError(
                board_name=getattr(kanban_client, "board_id", "unknown"),
                operation="verification_input_remap",
                context=ErrorContext(
                    operation="remap_card_inputs",
                    task_id=str(card.id),
                    custom_context={"inputs": inputs},
                ),
            ) from last_error


__all__ = [
    "OPTION",
    "VerificationConfig",
    "add_checks_to_added",
    "add_verification_cards",
    "apply_option",
    "option_of_board",
    "option_on",
    "under_verification_contract",
    "parse_option",
    "registrations",
    "remap_card_inputs",
]
