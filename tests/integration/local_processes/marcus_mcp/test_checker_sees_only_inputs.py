"""
Integration tests: an agent that checks a card is not shown its author's
reasoning (#1162).

A real kernel server with the model off. Ada takes a card, logs a decision and
a document, and finishes. Two cards depend on it: one whose declared type
checks Ada's, and an ordinary one.
"""

import json
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest

from tests.contract.server import KernelServer, McpCaller

pytestmark = [pytest.mark.integration, pytest.mark.internal]

DECISION, DOCUMENT = "I chose the short way", "n.md"


@pytest.fixture(scope="module")
def offers(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Dict[str, Any]]:
    """What the checker and the ordinary worker are handed, by card id."""
    root: Path = tmp_path_factory.mktemp("kernel")
    server = KernelServer(root)
    server.start()
    client = McpCaller(server.url)
    try:
        client.open()
        project = client.call(
            "create_project",
            {
                "project_name": "adding",
                "description": "Add, then check.",
                "options": {
                    "mode": "new_project",
                    "provider": "sqlite",
                    "project_root": str(root / "project"),
                    "tasks": [
                        {"id": "add", "name": "Add", "task_type": "add"},
                        {
                            "id": "look",
                            "name": "Look",
                            "task_type": "look",
                            "depends_on": ["add"],
                        },
                        {
                            "id": "use",
                            "name": "Use",
                            "task_type": "add",
                            "depends_on": ["add"],
                        },
                    ],
                    "task_type_registrations": {
                        "add": {
                            "evidence_schema": {"answer": "str"},
                            "offered_to_roles": ["worker"],
                        },
                        "look": {
                            "evidence_schema": {"verdict": "str"},
                            "verifies_task_type": "add",
                            "offered_to_roles": ["checker"],
                        },
                    },
                },
            },
        )
        assert project["success"] is True, project
        for agent, role in (("ada", "worker"), ("ben", "checker"), ("cy", "worker")):
            client.call(
                "register_agent",
                {
                    "agent_id": agent,
                    "name": agent,
                    "role": role,
                    "skills": [],
                    "project_id": project["project_id"],
                },
            )
        first = client.call("request_next_task", {"agent_id": "ada"})
        client.call(
            "log_decision",
            {
                "agent_id": "ada",
                "task_id": "add",
                "decision": f"{DECISION} because it is easy",
            },
        )
        client.call(
            "log_artifact",
            {
                "task_id": "add",
                "filename": DOCUMENT,
                "content": "notes",
                "artifact_type": "design",
                "project_root": str(root / "project"),
            },
        )
        done = client.call(
            "report_task_progress",
            {
                "agent_id": "ada",
                "task_id": "add",
                "status": "completed",
                "progress": 100,
                "message": "done",
                "evidence": {"answer": "3"},
                "lease_epoch": first["lease_epoch"],
            },
        )
        assert done["success"] is True, done
        given = [
            client.call("request_next_task", {"agent_id": agent})["task"]
            for agent in ("ben", "cy")
        ]
        yield {card["id"]: card for card in given}
    finally:
        client.close()
        server.stop()


def test_the_checker_gets_the_work_and_not_the_reasoning(
    offers: Dict[str, Any],
) -> None:
    """Its inputs hold the answer; nothing Ada said about it is there."""
    card = offers["look"]
    text = json.dumps(card)

    assert (card["inputs"]["answer"], DECISION in text, DOCUMENT in text) == (
        "3",
        False,
        False,
    )


def test_the_context_fields_are_there_and_empty(offers: Dict[str, Any]) -> None:
    """A worker that reads them finds nothing, not an error."""
    card, nothing = offers["look"], {"artifacts": [], "decisions": []}

    assert (
        card["project_contract"],
        card["dependency_artifacts"],
        card["transitive_context"],
        card.get("full_context"),
    ) == (nothing, [], nothing, None)


def test_an_ordinary_card_still_gets_them(offers: Dict[str, Any]) -> None:
    """Only a check is judged without the author's explanation."""
    text = json.dumps(offers["use"])

    assert (DECISION in text, DOCUMENT in text) == (True, True)
