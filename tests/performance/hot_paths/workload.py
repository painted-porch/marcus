"""
The fixed workload the hot-path check measures (issue #1030).

A real kernel server, started the way the contract suite starts one (own port
and data directory, model off, every model-provider key stripped), with the
probe in ``probe.py`` counting each call's work. Two seeded boards, chosen
for the two slow paths measured in issues #1026 and #1027:

* 100 cards with no declared dependencies: inside the 21 to 200 range where
  every pull compares every pair of cards (#1027);
* 241 cards: the board #1026 profiled, past the inference cap.

On each board one agent pulls a card, closes it, and reads the board's
opinions, a fixed number of times. Every one of those calls is measured.
"""

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tests.contract.server import KernelServer, McpCaller

#: The probe module the server is started through.
PROBE_MODULE = "tests.performance.hot_paths.probe"

#: The seed's single task type: evidence required, no verify card, no git.
# The cards have no source code, as an extension's cards usually do not, and
# the type says so. A pull and a close on such a card start no git program
# (issue #1084), and the gate holds that at zero.
REGISTRATIONS: Dict[str, Any] = {
    "find": {
        "evidence_schema": {"type": "object", "required": ["answer"]},
        "requires_source_tree": False,
    },
}


@dataclass(frozen=True)
class Board:
    """One seeded board and how many rounds are measured on it.

    Parameters
    ----------
    label : str
        The board's name in the report, e.g. ``"100 cards"``.
    cards : int
        How many cards are seeded.
    rounds : int
        How many pull, close and read rounds are measured.
    """

    label: str
    cards: int
    rounds: int


#: The boards, in the order they are measured.
BOARDS: Tuple[Board, ...] = (
    Board("50 cards", 50, 3),
    Board("241 cards", 241, 5),
)

#: The calls measured, by the name the report gives them.
PULL = "request_next_task"
CLOSE = "report_task_progress(completed)"
READ = "query_project_history(opinions)"
MEASURED_CALLS = (PULL, CLOSE, READ)


@dataclass
class Measurement:
    """One measured call: where, what, how long, and how much work.

    Parameters
    ----------
    board : str
        The board's label.
    call : str
        One of ``MEASURED_CALLS``.
    seconds : float
        Server-side time from the tool starting to its reply.
    counts : Dict[str, int]
        The probe's counters for this call.
    """

    board: str
    call: str
    seconds: float
    counts: Dict[str, int]


def _cards(slug: str, count: int) -> List[Dict[str, Any]]:
    # Card ids identify a card across every project on the server.
    return [
        {
            "id": f"{slug}-card-{index:03d}",
            "name": f"Survey plot {index:03d}",
            "description": f"Record what grows on plot {index:03d}.",
            "task_type": "find",
        }
        for index in range(count)
    ]


class _Run:
    """Drive one server and read each measured call's probe record."""

    def __init__(self, caller: McpCaller, records: Path, workdir: Path) -> None:
        self.caller = caller
        self.records = records
        self.workdir = workdir
        self.measurements: List[Measurement] = []

    def _lines(self) -> List[str]:
        if not self.records.is_file():
            return []
        return self.records.read_text(encoding="utf-8").splitlines()

    def measure(
        self, board: str, call: str, tool: str, arguments: Dict[str, Any]
    ) -> Any:
        """Call ``tool`` and keep the probe's record of it.

        Raises
        ------
        RuntimeError
            When the probe wrote no record, or a record for another tool.
        """
        before = len(self._lines())
        reply = self.caller.call(tool, arguments)
        new = self._lines()[before:]
        mine = [json.loads(line) for line in new]
        mine = [entry for entry in mine if entry["tool"] == tool]
        if len(mine) != 1:
            raise RuntimeError(
                f"expected one probe record for {tool}, found {len(mine)}: {new}"
            )
        entry = mine[0]
        self.measurements.append(
            Measurement(board, call, float(entry["seconds"]), dict(entry["counts"]))
        )
        return reply

    def board(self, board: Board) -> None:
        slug = board.label.replace(" ", "-")
        created = self.caller.call(
            "create_project",
            {
                "project_name": f"hot-path-{slug}",
                "description": f"Hot-path check, {board.label}.",
                "options": {
                    "mode": "new_project",
                    "provider": "sqlite",
                    "project_root": str(self.workdir / "roots" / slug),
                    "tasks": _cards(slug, board.cards),
                    "task_type_registrations": REGISTRATIONS,
                },
            },
        )
        if not isinstance(created, dict) or "project_id" not in created:
            raise RuntimeError(f"{board.label}: create_project failed: {created}")
        project = str(created["project_id"])
        agent = f"surveyor-{slug}"
        self.caller.call(
            "register_agent",
            {
                "agent_id": agent,
                "name": agent,
                "role": "worker",
                "project_id": project,
                "vendor": "anthropic",
            },
        )
        for _ in range(board.rounds):
            offer = self.measure(board.label, PULL, PULL, {"agent_id": agent})
            task = (offer or {}).get("task") or {}
            if not task.get("id"):
                raise RuntimeError(f"{board.label}: no card offered: {offer}")
            self.measure(
                board.label,
                CLOSE,
                "report_task_progress",
                {
                    "agent_id": agent,
                    "task_id": task["id"],
                    "status": "completed",
                    "progress": 100,
                    "message": "surveyed",
                    "evidence": {"answer": "clover"},
                },
            )
            self.measure(
                board.label,
                READ,
                "query_project_history",
                {"project_id": project, "query_type": "opinions"},
            )


@dataclass
class WorkloadResult:
    """Everything one run of the workload produced.

    Parameters
    ----------
    measurements : List[Measurement]
        Every measured call, in order.
    model_calls : int
        Server-log lines naming a model-provider host; must be zero.
    log_path : Path
        The server's log.
    """

    measurements: List[Measurement]
    model_calls: int
    log_path: Path


def run_workload(workdir: Optional[Path] = None) -> WorkloadResult:
    """Start a probed server, run every board, stop the server.

    Parameters
    ----------
    workdir : Optional[Path]
        A fresh directory for the server; a temporary one when omitted.

    Returns
    -------
    WorkloadResult
        Every measured call and the server's model-call count.
    """
    workdir = workdir or Path(tempfile.mkdtemp(prefix="hot-paths-"))
    records = workdir / "calls.jsonl"
    server = KernelServer(
        workdir, module=PROBE_MODULE, extra_env={"HOT_PATH_RECORDS": str(records)}
    )
    server.start()
    caller = McpCaller(server.url)
    caller.open()
    try:
        run = _Run(caller, records, workdir)
        for board in BOARDS:
            run.board(board)
    finally:
        caller.close()
        server.stop()
    return WorkloadResult(run.measurements, server.model_calls(), server.log_path)
