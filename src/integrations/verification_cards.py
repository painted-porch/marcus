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
- it writes a ``verify`` card after every ``implement`` card and a
  ``verify-product`` card after every ``integration`` card, each carrying the
  commands to run (written here, at setup, never chosen by the builder: the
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
from src.core.models import Task
from src.core.task_claimability import VERIFICATION_CHECK_KEY, is_integration_task

logger = logging.getLogger(__name__)

#: The ``create_project`` option that turns verification cards on.
OPTION = "verification_cards"
#: The role verify cards are offered to (kernel contract 2.7.0).
VERIFIER_ROLE = "verifier"

IMPLEMENT = "implement"
VERIFY = "verify"
INTEGRATION = "integration"
VERIFY_PRODUCT = "verify-product"
#: Types for cards that get no check; undeclared, so they stay ordinary cards.
DESIGN = "design"
DOCUMENTATION = "documentation"

#: What an implement card's close must carry. The verifier reads ``commit``
#: and ``branch`` through the handoff.
IMPLEMENT_EVIDENCE: Tuple[str, ...] = ("files_changed", "tests_run", "branch", "commit")
#: An integration card carries the same, plus the composition it assembled.
INTEGRATION_EVIDENCE: Tuple[str, ...] = IMPLEMENT_EVIDENCE + ("composition",)
#: What a design or documentation card's close carries (#967): every card the
#: option types is declared, and a declared type closes with evidence.
OTHER_EVIDENCE: Tuple[str, ...] = ("files_changed", "branch", "commit")
#: Set by ``build_seeded_tasks`` on a seeded card whose spec names its
#: ``task_type``: the option keeps that type rather than typing it (#1150).
SEEDED_TYPE_GIVEN_KEY = "task_type_given"
#: What a verify card's close carries (the verifier's verdict).
VERIFY_EVIDENCE: Tuple[str, ...] = ("verdict", "checks")
#: What a verify-product card's close carries (the smoke verdict).
VERIFY_PRODUCT_EVIDENCE: Tuple[str, ...] = ("verdict", "probes")

#: The verify card's inputs that name the card it checks.
IMPLEMENT_CARD_KEY = "implement_card"
INTEGRATION_CARD_KEY = "integration_card"
COMMANDS_KEY = "verification_commands"

_OPTION_KEYS = ("commands", "product_commands", "builder_roles")

#: The ``source_context`` key that marks a card under the verification
#: contract: closed once, by the agent that claimed it, with evidence. Such a
#: card is never decomposed into subtasks, whose completion would close it
#: with neither evidence nor verdict (Codex P1 on #1147).
CONTRACT_KEY = "verification_contract"


@dataclass(frozen=True)
class VerificationConfig:
    """
    The ``verification_cards`` option, checked.

    Parameters
    ----------
    commands : Tuple[str, ...]
        What every ``verify`` card runs at the builder's commit.
    product_commands : Tuple[str, ...]
        What every ``verify-product`` card runs; the commands when not given.
    builder_roles : Tuple[str, ...]
        The roles builder cards are offered to; empty offers them to every
        role, since the kernel cannot know a run's builder roles.
    """

    commands: Tuple[str, ...]
    product_commands: Tuple[str, ...]
    builder_roles: Tuple[str, ...]


def _names(value: Any, key: str) -> Tuple[str, ...]:
    """Return a non-empty list of non-empty strings as a tuple, or raise."""
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(item, str) and item.strip() for item in value)
    ):
        raise ValueError(
            f"{OPTION}.{key} must be a non-empty list of non-empty strings, "
            f"got {value!r}"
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
        alone is refused: a verify card with nothing to run could only be
        declined.
    """
    if value is None or value is False or value == {}:
        return None
    if not isinstance(value, dict):
        raise ValueError(
            f"{OPTION} must be an object with a commands list, got {value!r}; "
            "a verify card with nothing to run could only be declined"
        )
    unknown = sorted(set(value) - set(_OPTION_KEYS))
    if unknown:
        raise ValueError(
            f"{OPTION} has unknown keys {unknown}; it takes {list(_OPTION_KEYS)}"
        )
    if "commands" not in value:
        raise ValueError(f"{OPTION}.commands is required")
    commands = _names(value["commands"], "commands")
    product = (
        _names(value["product_commands"], "product_commands")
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
        VERIFY_PRODUCT: {
            "evidence_schema": schema(VERIFY_PRODUCT_EVIDENCE),
            "verifies_task_type": INTEGRATION,
            "offered_to_roles": [VERIFIER_ROLE],
            "requires_source_tree": False,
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


def _kind_of(card: Task) -> Optional[str]:
    """
    Return the type the option gives a card, or None to leave it alone.

    A seeded card whose spec named its type keeps it (#1150): ``implement``
    and ``integration`` get their checks, ``design`` and ``documentation``
    their evidence, and any other type is the caller's own and is left
    alone. Every other card is typed from its labels and name, as the
    decomposer's always were.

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
    tasks: Sequence[Task], config: VerificationConfig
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

    Returns
    -------
    List[Task]
        The cards, typed, followed by one ``verify`` card per ``implement``
        card and one ``verify-product`` card per ``integration`` card. Every
        card that depended on a builder's card also depends on its check.
    """
    cards = [copy.copy(task) for task in tasks]
    for card in cards:
        card.dependencies = list(card.dependencies or [])
        card.labels = list(card.labels or [])
        card.inputs = dict(card.inputs or {})
    checks: List[Task] = []
    check_of: Dict[str, str] = {}
    taken = {card.id for card in cards}
    names = {card.name for card in cards}
    for card in cards:
        kind = _kind_of(card)
        if kind is None:
            continue
        card.task_type = kind
        if kind in (DESIGN, DOCUMENTATION):
            card.description = (card.description or "") + _other_evidence_sentence()
            _mark(card)
            continue
        if kind == INTEGRATION:
            card.description = (card.description or "") + _evidence_sentence(
                INTEGRATION_EVIDENCE
            )
            check = _check_card(
                card,
                VERIFY_PRODUCT,
                INTEGRATION_CARD_KEY,
                config.product_commands,
                taken,
                names,
            )
        else:
            card.description = (card.description or "") + _evidence_sentence(
                IMPLEMENT_EVIDENCE
            )
            check = _check_card(
                card, VERIFY, IMPLEMENT_CARD_KEY, config.commands, taken, names
            )
        _mark(card)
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


async def remap_card_inputs(
    kanban_client: Any,
    originals: Sequence[Task],
    created: Sequence[Task],
    attempts: int = 3,
    pause: float = 1.0,
) -> None:
    """
    Point each check's ``implement_card`` or ``integration_card`` at a board id.

    The decomposer names cards by its own ids; the board gives them new ones,
    and ``create_tasks_on_board`` remaps dependencies, matching cards by name,
    but not inputs. This does the same for the two inputs a check carries.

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
        for key in (IMPLEMENT_CARD_KEY, INTEGRATION_CARD_KEY):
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
    "add_verification_cards",
    "apply_option",
    "option_on",
    "under_verification_contract",
    "parse_option",
    "registrations",
    "remap_card_inputs",
]
