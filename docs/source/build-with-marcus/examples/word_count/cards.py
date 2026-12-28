"""What goes on the board: the card types and one pair of cards per text."""

from typing import Any

CARD_TYPES: dict[str, dict[str, Any]] = {
    "count": {
        "evidence_schema": {"type": "object", "required": ["words", "counted_by"]},
    },
    "recount": {
        "evidence_schema": {"type": "object", "required": ["verdict", "recounted"]},
        "verifies_task_type": "count",
    },
}


def build_cards(texts: dict[str, str]) -> list[dict[str, Any]]:
    """Return a count card and a recount card for every text."""
    cards: list[dict[str, Any]] = []
    for key, text in texts.items():
        cards.append(
            {
                "id": f"{key}-count",
                "name": f"Count the words in {key}",
                "task_type": "count",
                "inputs": {"text": text},
                "labels": [f"case:{key}"],
            }
        )
        cards.append(
            {
                "id": f"{key}-recount",
                "name": f"Recount the words in {key}",
                "task_type": "recount",
                "inputs": {"text": text},
                "labels": [f"case:{key}"],
                "depends_on": [f"{key}-count"],
            }
        )
    return cards
