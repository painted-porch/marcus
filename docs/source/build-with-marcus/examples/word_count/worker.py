"""One worker process: ask for a card, do it, report it, until the board is done."""

import argparse
from typing import Any, Callable

from word_count.kernel import BoardAgent, MarcusMCPClient


def count(inputs: dict[str, Any], me: str) -> dict[str, Any]:
    """Count the words, and say who counted."""
    return {"words": len(inputs["text"].split()), "counted_by": me}


def recount(inputs: dict[str, Any], me: str) -> dict[str, Any]:
    """Recount the text. ``words`` and ``counted_by`` came from the card it checks."""
    if inputs["counted_by"] == me:
        raise RuntimeError(f"{me} was offered its own work to check")
    words = len(inputs["text"].split())
    return {
        "verdict": "pass" if words == inputs["words"] else "fail",
        "recounted": words,
    }


HANDLERS: dict[str, Callable[[dict[str, Any], str], dict[str, Any]]] = {
    "count": count,
    "recount": recount,
}


def main() -> int:
    """Run one worker until Marcus says the board is drained."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()

    client = MarcusMCPClient(args.url, timeout=60)
    if not client.connect():
        raise RuntimeError(f"could not connect: {client.last_error}")
    agent = BoardAgent(client, args.name, args.project)
    while True:
        pulled = agent.pull(absorb=True, max_asks=120, wait_seconds=0.5)
        if pulled["status"] == "drained":
            return 0
        if pulled["status"] != "assigned":
            raise RuntimeError(f"{args.name} could not get a card: {pulled}")
        card = pulled["task"]
        evidence = HANDLERS[card["task_type"]](card["inputs"], args.name)
        reply = agent.report("completed", f"{evidence}", evidence=evidence)
        if reply.get("success") is not True:
            raise RuntimeError(f"Marcus refused the report: {reply}")
        print(f"{args.name}: {card['name']} -> {evidence}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
