"""The planner's cards as the list an extension sends (issue #991).

The planner is to run outside the kernel, where the one way to put cards on a
board is ``options.tasks`` of ``create_project`` and ``create_tasks``, a list of
seed specs. :func:`seed_specs_of` turns the cards it has planned into that
list. What the list cannot say, the planner cannot ask for: a card has no
assignee, and it is never changed once it is on the board. So the planner
writes its designs and the project's first files before its cards.
"""

from __future__ import annotations

import json
from typing import Any, Collection, Dict, List, Sequence

from src.core.models import DEFAULT_TASK_TYPE, Task, TaskStatus
from src.integrations.verification_cards import IMPLEMENT

#: The type of a card whose work the planner has done itself: a design it wrote
#: before it wrote the cards. No project declares it, so the card may start
#: done, and gets no check: there is nothing left to do on it or to look at.
DESIGN_RECORD = "design-record"


def names_apart(names: Sequence[str], used: Collection[str] = ()) -> List[str]:
    """
    Return the names, the second of one name with a number.

    The planner may give two cards one name, or one that the project has
    already. A seeded card is named by its dependents, so a name has to say
    which card is meant; and a design's document is named after its card, in
    small letters, so it would be written over the other's.

    Parameters
    ----------
    names : Sequence[str]
        The names wanted.
    used : Collection[str]
        Names that are taken.

    Returns
    -------
    List[str]
        As many names, no two of them alike, whatever their case.
    """
    wanted = {name.strip().casefold() for name in names}
    taken = {name.strip().casefold() for name in used}
    apart: List[str] = []
    for asked in names:
        name = plain = asked.strip()
        number = 1
        while name.casefold() in taken or (number > 1 and name.casefold() in wanted):
            number += 1
            name = f"{plain} ({number})"
        taken.add(name.casefold())
        apart.append(name)
    return apart


def name_apart(cards: Sequence[Task], used: Collection[str] = ()) -> None:
    """
    Give every planned card a name of its own.

    To be done before the designs and first files are written: both are found
    by the name of their card (Codex P2 on PR #1232).

    Parameters
    ----------
    cards : Sequence[Task]
        The planner's cards, edited in place.
    used : Collection[str]
        The names of the cards of the project they join.
    """
    for card, name in zip(cards, names_apart([card.name for card in cards], used)):
        card.name = name


def _waits_for(card: Task, cards: Dict[str, Task]) -> List[str]:
    """Return what a card has to wait for, looking through finished cards.

    A finished card holds nobody up, and what it waited for itself is no longer
    asked of it. A card behind it still has to wait for that, so it is taken
    over here.
    """
    waits: List[str] = []
    seen: set[str] = set()

    def follow(dependencies: Sequence[str]) -> None:
        for dep in dependencies:
            if dep in seen:
                continue
            seen.add(dep)
            waits.append(dep)
            other = cards.get(dep)
            if other is not None and other.status == TaskStatus.DONE:
                follow(other.dependencies or [])

    follow(card.dependencies or [])
    return [dep for dep in waits if dep != card.id]


def seed_specs_of(cards: Sequence[Task], *, option_types: bool) -> List[Dict[str, Any]]:
    """
    Turn planned cards into seed specs.

    Parameters
    ----------
    cards : Sequence[Task]
        The planner's cards, complete, with its own ids. They are not edited.
    option_types : bool
        True when the project's cards are checked (``verification_cards``).
        The option then types every card that names no type, by what it is;
        otherwise the planner says ``implement`` itself.

    Returns
    -------
    List[Dict[str, Any]]
        One spec per card, in order, as it goes over the wire. A dependency
        on another of these cards is its name, and one on a card that is on the
        board already is that card's id.

    Raises
    ------
    TypeError
        When a card holds something that JSON cannot carry.
    """
    by_id = {str(card.id): card for card in cards}
    name_of = dict(zip(by_id, names_apart([card.name for card in cards])))
    specs: List[Dict[str, Any]] = []
    for card in cards:
        done = card.status == TaskStatus.DONE
        spec: Dict[str, Any] = {
            "name": name_of[str(card.id)],
            "description": card.description,
            "labels": [label for label in card.labels or [] if label.strip()],
            "priority": card.priority.value,
            "completion_criteria": list(card.completion_criteria or []),
            "acceptance_criteria": list(card.acceptance_criteria or []),
            "source_type": card.source_type,
            "source_context": dict(card.source_context or {}),
            "inputs": dict(card.inputs or {}),
        }
        if done:
            spec["status"] = TaskStatus.DONE.value
            spec["task_type"] = DESIGN_RECORD
        else:
            spec["depends_on"] = [
                name_of.get(dep, dep) for dep in _waits_for(card, by_id)
            ]
            if card.task_type != DEFAULT_TASK_TYPE:
                spec["task_type"] = card.task_type
            elif not option_types:
                spec["task_type"] = IMPLEMENT
        if done or card.estimated_hours > 0:
            spec["estimated_hours"] = card.estimated_hours
        specs.append({key: value for key, value in spec.items() if value or value == 0})
    result: List[Dict[str, Any]] = json.loads(json.dumps(specs))
    return result
