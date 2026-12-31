"""Write a list of cards on a project's board, whole or not at all.

Every card Marcus puts on a board comes this way: the cards an extension or a
person lists (``options.tasks``), the planner's, and the checks added to either.
The cards arrive complete, from ``seeded_tasks.build_seeded_tasks``, with their
dependencies checked. Nothing is added to them here and nothing is repaired.

This is kernel code. It knows nothing of how the cards were thought of, and
loads nothing of the planner (issue #1058).
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from src.core.error_framework import ErrorContext, KanbanIntegrationError
from src.core.error_monitoring import record_error_for_monitoring
from src.core.models import DEFAULT_TASK_TYPE, Task, is_seeded
from src.core.paths import marcus_db_path
from src.integrations.seeded_tasks import CALLER_ID_KEY
from src.integrations.verification_cards import (
    remap_card_inputs,
    under_verification_contract,
)

logger = logging.getLogger(__name__)


def card_data(card: Task) -> Dict[str, Any]:
    """
    Say a card in the words a board's ``create_task`` takes.

    Parameters
    ----------
    card : Task
        The card.

    Returns
    -------
    Dict[str, Any]
        Its fields. ``original_id`` is the id the card has now; the board gives
        it one of its own, unless the caller chose the id, which is then in
        ``id`` (issue #911).
    """
    context = card.source_context
    data: Dict[str, Any] = {
        "name": card.name,
        "description": card.description,
        "priority": getattr(card.priority, "value", card.priority),
        "labels": card.labels,
        "estimated_hours": card.estimated_hours,
        "dependencies": card.dependencies,
        "original_id": card.id,
        "acceptance_criteria": card.acceptance_criteria,
        "completion_criteria": card.completion_criteria,
        "status": getattr(card.status, "value", card.status),
        "assigned_to": card.assigned_to,
        "created_at": card.created_at.isoformat() if card.created_at else None,
        "metadata": {"ai_generated": True, "source": "natural_language"},
        "task_type": card.task_type or DEFAULT_TASK_TYPE,
        "inputs": dict(card.inputs or {}),
    }
    if card.source_type:
        data["source_type"] = card.source_type
    if context:
        data["source_context"] = context
    if is_seeded(card) and (context or {}).get(CALLER_ID_KEY):
        data["id"] = card.id
    return data


async def write_cards(
    board: Any,
    cards: Sequence[Task],
    project_id: Optional[str],
    *,
    has_checks: bool = False,
) -> List[Task]:
    """
    Write cards on a board.

    Parameters
    ----------
    board : Any
        The project's board.
    cards : Sequence[Task]
        The cards, complete. A dependency is the id of another of these cards,
        or of a card that is on the board already.
    project_id : Optional[str]
        The project's id, for the history's records of the cards.
    has_checks : bool
        Some of the cards check others of them, and name them in ``inputs``.

    Returns
    -------
    List[Task]
        The cards as the board made them, in the same order, their dependencies
        the ids the board gave.

    Raises
    ------
    KanbanIntegrationError
        When a card could not be written. Going on without it would drop every
        dependency on it, and leave the cards that waited for it free to take
        (Codex on PR #919 and PR #1147). The cards that were written stay on
        the board; the error names them.
    """
    made: List[Task] = []
    failed: List[str] = []
    for card in cards:
        try:
            made.append(await board.create_task(card_data(card)))
        except Exception as error:  # noqa: BLE001 - told below, for all at once
            logger.error(
                f"Card '{card.name}' was not written: {error!r}", exc_info=True
            )
            failed.append(card.name)
    logger.info(f"Wrote {len(made)} of {len(cards)} card(s)")
    if failed:
        refusal = _incomplete(board, cards, made, failed)
        record_error_for_monitoring(refusal)
        raise refusal

    ids = {str(card.id): str(new.id) for card, new in zip(cards, made)}
    for card, new in zip(cards, made):
        new.dependencies = [ids.get(dep, dep) for dep in card.dependencies or []]
    await _keep_dependencies(board, made)
    await _keep_records(cards, made, project_id)
    _keep_names(cards, made)
    if has_checks:
        await remap_card_inputs(board, cards, made)
    return made


def _incomplete(
    board: Any, cards: Sequence[Task], made: Sequence[Task], failed: Sequence[str]
) -> KanbanIntegrationError:
    """Say which cards were written and which were not."""
    checked = any(under_verification_contract(card) for card in cards)
    kind = "A board with verification cards" if checked else "A seeded board"
    return KanbanIntegrationError(
        board_name=getattr(board, "board_id", "unknown"),
        operation="verification_batch_creation" if checked else "seeded_batch_creation",
        context=ErrorContext(
            operation="write_cards",
            integration_name="card_writer",
            custom_context={
                "total_tasks": len(cards),
                "failed_tasks": list(failed),
                "created_tasks": [card.name for card in made],
                "details": (
                    f"{kind} is all or nothing: {len(failed)} of {len(cards)} "
                    f"cards failed ({', '.join(failed)}); {len(made)} were already "
                    "created and remain on the board."
                ),
            },
        ),
    )


async def _keep_dependencies(board: Any, made: Sequence[Task]) -> None:
    """Write the dependencies again, by the ids the board gave the cards.

    Only the SQLite board keeps them in a table of their own.
    """
    if not hasattr(board, "_with_connection"):
        return

    def write(connection: sqlite3.Connection) -> None:
        for card in made:
            connection.execute(
                "DELETE FROM task_dependencies WHERE task_id = ?", (card.id,)
            )
            connection.executemany(
                "INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_id) "
                "VALUES (?, ?)",
                [(card.id, dep) for dep in card.dependencies],
            )
        connection.commit()

    try:
        await board._run_in_executor(lambda: board._with_connection(write))
    except Exception as error:  # noqa: BLE001
        logger.warning(f"Failed to persist remapped deps: {error}")


async def _keep_records(
    cards: Sequence[Task], made: Sequence[Task], project_id: Optional[str]
) -> None:
    """Record the cards in the history, where Cato reads them.

    A failure is logged and goes no further: the cards are on the board.
    """
    from src.core.persistence import SQLitePersistence

    try:
        history = SQLitePersistence(db_path=marcus_db_path())
        for card, new in zip(cards, made):
            data = card_data(card)
            await history.store(
                "task_metadata",
                str(new.id),
                {
                    "task_id": str(new.id),
                    "name": card.name,
                    "description": card.description,
                    "priority": data["priority"],
                    "estimated_hours": card.estimated_hours,
                    "labels": card.labels,
                    "dependencies": new.dependencies,
                    "project_id": project_id,
                    "source_type": card.source_type,
                    "task_type": data["task_type"],
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
    except Exception as error:  # noqa: BLE001
        logger.warning(f"Failed to record the cards in the history: {error}")


def _keep_names(cards: Sequence[Task], made: Sequence[Task]) -> None:
    """Record the cards' names beside what they cost (issue #530)."""
    try:
        from src.cost_tracking.cost_recorder import get_recorder

        costs = get_recorder().store
        for card, new in zip(cards, made):
            costs.record_task_name(str(new.id), card.name)
    except Exception as error:  # noqa: BLE001 - costs never stop a project
        logger.debug(f"Failed to record the cards' names: {error}")
