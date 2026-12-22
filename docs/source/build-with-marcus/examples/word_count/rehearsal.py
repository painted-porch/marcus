"""
The free rehearsal: a real Marcus server, real worker processes, no model.

Usage::

    python -m word_count.rehearsal --checkout path/to/marcus
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from marcus_toolkit import measure, server
from word_count.cards import CARD_TYPES, build_cards
from word_count.kernel import MarcusMCPClient, seed_project

TEXTS = {
    "termites": "No termite is in charge of the mound",
    "ants": "Ants carry what no single ant could",
    "bees": "A swarm picks one home without a leader",
}
#: Counted by hand. They stay here, where no worker can read them.
ANSWERS = {"termites": 8, "ants": 7, "bees": 8}
WORKERS = ["cora", "cal", "chen"]


def recount_is_right(case: dict[str, Any], answer: int) -> bool:
    """Return whether the case's recount passed and found the known answer."""
    found = [
        card["evidence"] for card in case["tasks"] if card["task_type"] == "recount"
    ]
    return [(e["verdict"], e["recounted"]) for e in found] == [("pass", answer)]


def main() -> int:
    """Seed the board, run three workers at once, and judge the result."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--server-python", default=sys.executable)
    args = parser.parse_args()

    folder = Path(tempfile.mkdtemp(prefix="word-count-"))
    port = server.free_port()
    config, board = folder / "config.json", folder / "data" / "kanban.db"
    server.write_config(
        config, port=port, project_name="word-count", sqlite_db_path=board
    )
    marcus = server.ServerUnderTest(
        args.checkout.resolve(),
        folder / "data",
        config,
        port,
        folder / "server.log",
        python=os.path.abspath(args.server_python),
    )
    try:
        marcus.start(wait_seconds=120)
        client = MarcusMCPClient(marcus.url, timeout=60)
        if not client.connect():
            raise RuntimeError(f"could not connect: {client.last_error}")
        cards = build_cards(TEXTS)
        project = seed_project(
            client,
            name="word-count",
            description="Count words, then recount",
            tasks=cards,
            task_type_registrations=CARD_TYPES,
            project_root=folder / "project",
        )
        workers = [
            subprocess.Popen(
                [sys.executable, "-m", "word_count.worker", "--url", marcus.url]
                + ["--project", project.project_id, "--name", name]
            )
            for name in WORKERS
        ]
        exits = [worker.wait(timeout=120) for worker in workers]
        done = measure.board_from_db(board, project.project_id)["completed"]
        # The record of a case is every card labelled with it, and its evidence.
        right = [
            recount_is_right(client.call("export_case", {"case_id": key}), answer)
            for key, answer in ANSWERS.items()
        ]
        # Marcus adds one finished "About" card to every project it creates.
        passed = (
            exits == [0, 0, 0]
            and done == len(cards) + 1
            and all(right)
            and marcus.model_calls() == 0
        )
        print(f"cards done: {done - 1} of {len(cards)}")
        print(f"counts right: {sum(right)} of {len(right)}")
        print("verdict:", "PASS" if passed else "FAIL")
        return 0 if passed else 1
    finally:
        marcus.stop()


if __name__ == "__main__":
    raise SystemExit(main())
