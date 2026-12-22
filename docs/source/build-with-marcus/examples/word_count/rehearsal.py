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

from marcus_toolkit import measure, server
from word_count.cards import CARD_TYPES, build_cards
from word_count.kernel import MarcusMCPClient, seed_project

TEXTS = {
    "termites": "No termite is in charge of the mound",
    "ants": "Ants carry what no single ant could",
    "bees": "A swarm picks one home without a leader",
}
WORKERS = ["cora", "cal", "chen"]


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
        # Marcus adds one finished "About" card to every project it creates.
        passed = (
            exits == [0, 0, 0] and done == len(cards) + 1 and marcus.model_calls() == 0
        )
        print(f"cards done: {done - 1} of {len(cards)}")
        print("verdict:", "PASS" if passed else "FAIL")
        return 0 if passed else 1
    finally:
        marcus.stop()


if __name__ == "__main__":
    raise SystemExit(main())
