"""
Contract tests: one holder at a time, however many agents ask at once.

Section 6 of ``docs/architecture/kernel-contract.md`` promises that a card is
offered only while the board says it is to do: a card an agent holds is not
offered to another agent, and a card that is done is not offered again. The
rest of the suite makes its calls one after another, which cannot show whether
that holds when calls overlap. Here ten agents, each on its own connection,
ask for cards and close them as fast as they can until the board is empty.

Before the kernel checked the board at the moment of handing a card out, this
run handed 18 to 99 of 337 cards to two, three or four agents (issue #1087).
"""

import collections
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

import pytest

from tests.contract.server import KernelServer, McpCaller

#: Cards on the board and agents asking for them.
CARDS = 120
AGENTS = 10

#: An agent stops after this many replies in a row that offer no card.
EMPTY_REPLIES_TO_STOP = 3

#: Seconds the whole run may take before the test gives up on it.
RUN_TIMEOUT = 240.0


@dataclass
class Stampede:
    """What the agents saw.

    Attributes
    ----------
    handed_out : List[Tuple[str, str]]
        ``(card id, agent id)`` for every reply that offered a card.
    closed : List[Tuple[str, str]]
        ``(card id, agent id)`` for every close the server accepted.
    refused : List[str]
        The server's reply to every close it did not accept.
    errors : List[str]
        Every call that raised, and every agent that did not finish.
    """

    handed_out: List[Tuple[str, str]] = field(default_factory=list)
    closed: List[Tuple[str, str]] = field(default_factory=list)
    refused: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def _work(
    url: str, agent: str, project: str, start: threading.Event, seen: Stampede
) -> None:
    """Ask for cards and close them until the board offers nothing."""
    lock = _LOCK
    try:
        caller = McpCaller(url)
        caller.open()
        caller.call(
            "register_agent",
            {
                "agent_id": agent,
                "name": agent,
                "role": "worker",
                "skills": [],
                "project_id": project,
            },
        )
        start.wait()
        empty = 0
        while empty < EMPTY_REPLIES_TO_STOP:
            offer: Dict[str, Any] = caller.call(
                "request_next_task", {"agent_id": agent}
            )
            card = (offer.get("task") or {}).get("id")
            if not card:
                empty += 1
                continue
            empty = 0
            with lock:
                seen.handed_out.append((card, agent))
            reply: Dict[str, Any] = caller.call(
                "report_task_progress",
                {
                    "agent_id": agent,
                    "task_id": card,
                    "status": "completed",
                    "progress": 100,
                    "message": "done",
                    "evidence": {"columns": [1]},
                    "lease_epoch": offer.get("lease_epoch"),
                },
            )
            with lock:
                if reply.get("success") is False:
                    seen.refused.append(f"{agent} closing {card}: {reply}")
                else:
                    seen.closed.append((card, agent))
        caller.close()
    except Exception as error:  # noqa: BLE001 - reported by the tests
        with lock:
            seen.errors.append(f"{agent}: {type(error).__name__}: {error}")


_LOCK = threading.Lock()


@pytest.fixture(scope="module")
def stampede(kernel_server: KernelServer) -> Stampede:
    """Run the agents once against the session's server and record it."""
    seen = Stampede()
    seeder = McpCaller(kernel_server.url)
    seeder.open()
    made = seeder.call(
        "create_project",
        {
            "project_name": "many agents",
            "description": "seeded",
            "options": {
                "tasks": [
                    {
                        "id": f"load-{i:04d}",
                        "name": f"Load {i:04d}",
                        "task_type": "load",
                        "labels": ["load"],
                    }
                    for i in range(CARDS)
                ],
                "project_root": str(kernel_server.workdir / "roots" / "many-agents"),
                "task_type_registrations": {
                    "load": {
                        "evidence_schema": {"type": "object"},
                        "requires_source_tree": False,
                    }
                },
            },
        },
    )
    seeder.close()
    project = str(made["project_id"])
    start = threading.Event()
    threads = [
        threading.Thread(
            target=_work,
            args=(kernel_server.url, f"stampede-{n:02d}", project, start, seen),
            daemon=True,
        )
        for n in range(AGENTS)
    ]
    for thread in threads:
        thread.start()
    start.set()
    for thread in threads:
        thread.join(timeout=RUN_TIMEOUT)
    seen.errors.extend(
        f"{thread.name} did not finish in {RUN_TIMEOUT:.0f} seconds"
        for thread in threads
        if thread.is_alive()
    )
    return seen


class TestOneHolderAtATime:
    """Section 6: a card is offered only while the board says it is to do."""

    def test_every_agent_ran_to_the_end(self, stampede: Stampede) -> None:
        """No call raised and no agent hung."""
        assert stampede.errors == []

    def test_no_card_is_handed_out_twice(self, stampede: Stampede) -> None:
        """Each card was offered once, to one agent."""
        offers = collections.Counter(card for card, _ in stampede.handed_out)
        twice = {
            card: sorted(agent for c, agent in stampede.handed_out if c == card)
            for card, count in offers.items()
            if count > 1
        }

        assert twice == {}

    def test_every_card_is_handed_out(self, stampede: Stampede) -> None:
        """The agents were offered every seeded card before the board went quiet."""
        assert len({card for card, _ in stampede.handed_out}) == CARDS

    def test_every_close_is_accepted(self, stampede: Stampede) -> None:
        """No agent was refused when it closed the card it was given."""
        assert stampede.refused == []

    def test_every_card_is_closed_once(self, stampede: Stampede) -> None:
        """Each card was closed by the one agent that held it."""
        closes = collections.Counter(card for card, _ in stampede.closed)

        assert (len(closes), max(closes.values(), default=0)) == (CARDS, 1)
