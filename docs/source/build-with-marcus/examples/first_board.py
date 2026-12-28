"""
Your first Marcus board: two agents, two linked cards, no model calls.

A writer closes the first card with evidence. Marcus hands that evidence to
the second card, which a different agent must check. The server runs with its
model off and every provider key removed, so the run costs nothing.

Usage::

    python first_board.py --checkout path/to/marcus --server-python path/to/python
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from marcus_toolkit import seed, server
from marcus_toolkit.agent import BoardAgent
from marcus_toolkit.client import MarcusMCPClient

# [cards]
CARDS = [
    {
        "id": "write-sum",
        "name": "Add the numbers",
        "description": "Add the numbers in the inputs and report the total.",
        "task_type": "write",
        "inputs": {"numbers": [2, 3, 5]},
    },
    {
        "id": "check-sum",
        "name": "Check the total",
        "description": "Add the numbers again and compare with the reported total.",
        "task_type": "check",
        "inputs": {"numbers": [2, 3, 5]},
        "depends_on": ["write-sum"],
    },
]
# [/cards]

# [types]
CARD_TYPES = {
    "write": {"evidence_schema": {"type": "object", "required": ["total"]}},
    "check": {
        "evidence_schema": {"type": "object", "required": ["verdict"]},
        "verifies_task_type": "write",
    },
}
# [/types]


# [agents]
def work(agent: BoardAgent) -> str:
    """Ask for one card, do it, report it. Returns what happened."""
    pulled = agent.pull()
    if pulled["status"] != "assigned":
        return pulled["status"]
    card = pulled["task"]
    inputs = card["inputs"]
    total = sum(inputs["numbers"])
    if card["task_type"] == "write":
        evidence = {"total": total}
    else:
        evidence = {"verdict": "pass" if inputs["total"] == total else "fail"}
    reply = agent.report("completed", f"{card['name']}: {evidence}", evidence=evidence)
    if reply.get("success") is not True:
        raise RuntimeError(f"Marcus refused the report: {reply}")
    return f"{card['name']} -> {evidence}"


# [/agents]


def main() -> int:
    """Start a private server, seed the board, run both agents."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--server-python", default=sys.executable)
    args = parser.parse_args()

    # [server]
    folder = Path(tempfile.mkdtemp(prefix="first-board-"))
    port = server.free_port()
    config = folder / "config.json"
    board = folder / "data" / "kanban.db"
    server.write_config(
        config, port=port, project_name="first-board", sqlite_db_path=board
    )
    marcus = server.ServerUnderTest(
        args.checkout.resolve(),
        folder / "data",
        config,
        port,
        folder / "server.log",
        python=os.path.abspath(args.server_python),
    )
    # [/server]
    try:
        marcus.start(wait_seconds=120)
        # [run]
        client = MarcusMCPClient(marcus.url, timeout=60)
        if not client.connect():
            raise RuntimeError(f"could not connect: {client.last_error}")
        project = seed.seed_project(
            client,
            name="first-board",
            description="Two linked cards",
            tasks=CARDS,
            task_type_registrations=CARD_TYPES,
            project_root=folder / "project",
        )
        ada = BoardAgent(client, "ada", project.project_id)
        ben = BoardAgent(client, "ben", project.project_id)
        print("ada:", work(ada))
        print("ada:", work(ada))
        print("ben:", work(ben))
        print("ben:", work(ben))
        # [/run]
        print("model calls:", marcus.model_calls())
        print("board:", board)
    finally:
        marcus.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
