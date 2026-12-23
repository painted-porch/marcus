"""
The order cards are offered in.

One rule, for every board (issue #1163):

1. The most urgent card goes first.
2. A card is as urgent as the most urgent unfinished card that waits for it,
   however far down the chain. Otherwise an urgent card would sit behind every
   medium card while the low one it needs waits its turn.
3. Between equally urgent cards, the one that more cards wait for goes first.
4. Then the oldest.

Only declared dependencies count. Whoever wrote the board said how urgent each
card is, and a guess from the cards' names must not outrank that.
"""

from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence

from src.core.models import Priority, Task, TaskStatus

#: Most urgent first.
_BY_URGENCY = (Priority.URGENT, Priority.HIGH, Priority.MEDIUM, Priority.LOW)
_RANK = {priority: rank for rank, priority in enumerate(_BY_URGENCY)}
#: A card in one of these states is not waiting for anything any more.
_FINISHED = (TaskStatus.DONE, TaskStatus.DECLINED)


def _ranks(waiting: Sequence[Task]) -> Dict[str, int]:
    """
    Rank each card by its own priority or that of what waits for it.

    Parameters
    ----------
    waiting : Sequence[Task]
        The board's unfinished cards.

    Returns
    -------
    Dict[str, int]
        Card id to rank, 0 for the most urgent. A card that is not
        unfinished may appear too, when an unfinished one names it.
    """
    needs = {card.id: card.dependencies or [] for card in waiting}
    at_rank: Dict[int, List[str]] = defaultdict(list)
    for card in waiting:
        at_rank[_RANK[card.priority]].append(card.id)
    ranks: Dict[str, int] = {}
    # Most urgent first, so the first rank to reach a card is its rank. Each
    # card is entered once, which also ends the walk on a circle of cards.
    for rank in range(len(_BY_URGENCY)):
        reach = at_rank[rank]
        while reach:
            card_id = reach.pop()
            if card_id in ranks:
                continue
            ranks[card_id] = rank
            reach.extend(needs.get(card_id, []))
    return ranks


def _created(card: Task) -> datetime:
    """Return when a card was created; a time with no zone is read as UTC."""
    when = card.created_at
    return when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)


def first_to_offer(offerable: Sequence[Task], board: Sequence[Task]) -> Optional[Task]:
    """
    Choose which card to offer an agent.

    Parameters
    ----------
    offerable : Sequence[Task]
        The cards this agent may take now, in the order the board lists them.
    board : Sequence[Task]
        Every card of the agent's project. Read once, whatever the number of
        offerable cards: the search holds a lock every agent waits for.

    Returns
    -------
    Optional[Task]
        The card to offer, or None when there is none.
    """
    if not offerable:
        return None
    waiting = [card for card in board if card.status not in _FINISHED]
    ranks = _ranks(waiting)
    waited_for: Dict[str, int] = defaultdict(int)
    for card in waiting:
        for needed in set(card.dependencies or []):
            waited_for[needed] += 1
    # min() keeps the first of equals, which is the board's own order.
    return min(
        offerable,
        key=lambda card: (
            ranks.get(card.id, _RANK[card.priority]),
            -waited_for[card.id],
            _created(card),
        ),
    )
