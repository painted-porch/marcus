"""
Integration tests: a close reads and changes nothing in git (#969, #970).

A real kernel server with the model off, and a real git repository in which
the builder works on ``marcus/<agent id>``, the branch the kernel used to
merge when a card closed. Landing the work is the job of the check that
follows the card (painted-porch/marcus-software's verifier, #968), so a close
must leave ``main`` exactly where it was, checked or not. Whether there is any
work is that check's question too.
"""

import json
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from tests.contract.server import KernelServer, McpCaller

pytestmark = [pytest.mark.integration, pytest.mark.internal]


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[KernelServer]:
    """One private kernel server."""
    kernel = KernelServer(tmp_path_factory.mktemp("kernel"))
    kernel.start()
    try:
        yield kernel
    finally:
        kernel.stop()


@pytest.fixture(scope="module")
def caller(server: KernelServer) -> Iterator[McpCaller]:
    """A client of that server."""
    client = McpCaller(server.url)
    try:
        client.open()
        yield client
    finally:
        client.close()


class Run:
    """One project with a git repository, and its builders."""

    def __init__(self, caller: McpCaller, root: Path, name: str) -> None:
        self.caller, self.repo, self.name = caller, root / "project", name
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.invalid")
        (self.repo / "README.md").write_text("start\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        self.start = self.git("rev-parse", "main")

    def git(self, *args: str) -> str:
        """Run git in the project."""
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def create(self, **options: Any) -> None:
        """Seed the board."""
        made = self.caller.call(
            "create_project",
            {
                "project_name": self.name,
                "description": "Who puts work on main.",
                "options": {
                    "mode": "new_project",
                    "provider": "sqlite",
                    "project_root": str(self.repo),
                    **options,
                },
            },
        )
        assert made["success"] is True, made
        self.project = made["project_id"]

    def agent(self, agent_id: str, role: str = "worker") -> None:
        """Register an agent."""
        self.caller.call(
            "register_agent",
            {
                "agent_id": agent_id,
                "name": agent_id,
                "role": role,
                "skills": [role],
                "project_id": self.project,
            },
        )

    def pull(self, agent_id: str) -> Dict[str, Any]:
        """Take the next card, with the epoch of this claim on it."""
        reply = self.caller.call("request_next_task", {"agent_id": agent_id})
        card = reply.get("task")
        return {**card, "lease_epoch": reply.get("lease_epoch")} if card else {}

    def close(
        self, agent_id: str, card: Dict[str, Any], evidence: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Close a card with evidence, under the claim it was pulled with."""
        reply: Dict[str, Any] = self.caller.call(
            "report_task_progress",
            {
                "agent_id": agent_id,
                "task_id": card["id"],
                "status": "completed",
                "progress": 100,
                "message": "done",
                "evidence": evidence,
                "lease_epoch": card.get("lease_epoch"),
            },
        )
        return reply

    def build_and_close(self, agent_id: str, card: Dict[str, Any]) -> Dict[str, Any]:
        """Commit one file on the agent's branch and close the card."""
        self.git("checkout", "-q", "-B", f"marcus/{agent_id}")
        (self.repo / "parser.py").write_text("one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "parser")
        commit = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        return self.close(
            agent_id,
            card,
            {
                "files_changed": ["parser.py"],
                "tests_run": [],
                "branch": f"marcus/{agent_id}",
                "commit": commit,
            },
        )


def test_closing_a_card_with_no_check_leaves_main_where_it_was(
    caller: McpCaller, tmp_path: Path
) -> None:
    """The card is done, its work stays on the builder's branch."""
    run = Run(caller, tmp_path, "no-check")
    run.create(tasks=[{"id": "nc-x", "name": "Build it", "task_type": "work"}])
    run.agent("nc-builder")
    card = run.pull("nc-builder")

    closed = run.build_and_close("nc-builder", card)

    assert (card["id"], closed["success"], run.git("rev-parse", "main")) == (
        "nc-x",
        True,
        run.start,
    )


def test_a_builder_redoing_rejected_work_is_told_where_the_attempt_is(
    caller: McpCaller, tmp_path: Path
) -> None:
    """The attempt never reached main; its own report says where it is."""
    run = Run(caller, tmp_path, "redo")
    run.create(
        tasks=[{"id": "rd-x", "name": "Build it", "task_type": "implement"}],
        verification_cards={"commands": [], "builder_roles": ["worker"]},
    )
    run.agent("rd-builder")
    run.build_and_close("rd-builder", run.pull("rd-builder"))
    attempt = run.git("rev-parse", "marcus/rd-builder")
    run.agent("rd-verifier", role="verifier")
    run.pull("rd-verifier")
    sent = caller.call(
        "request_task_redo",
        {
            "agent_id": "rd-verifier",
            "task_id": "rd-x",
            "reason": "it does not parse",
            "defect_type": "implementation_gap",
        },
    )
    assert sent["success"] is True, sent

    again = run.pull("rd-builder")

    told = str(again)
    assert (
        again["id"],
        "already on main" in told,
        f'"commit": "{attempt}"' in str(again["instructions"]),
        run.git("rev-parse", "main"),
    ) == ("rd-x", False, True, run.start)


def test_choosing_between_two_completions_waits_for_the_check(
    caller: McpCaller, tmp_path: Path
) -> None:
    """The card that settles them is a builder's, once main can hold the work."""
    run = Run(caller, tmp_path, "two-completions")
    run.create(
        tasks=[{"id": "tc-x", "name": "Build it", "task_type": "implement"}],
        verification_cards={"commands": [], "builder_roles": ["worker"]},
    )
    for builder in ("tc-first", "tc-second"):
        run.agent(builder)
    run.agent("tc-verifier", role="verifier")
    lapsed = run.pull("tc-first")
    caller.call("unassign_task", {"task_id": "tc-x", "agent_id": "tc-first"})
    run.build_and_close("tc-second", run.pull("tc-second"))
    refused = run.build_and_close("tc-first", lapsed)
    late_attempt = run.git("rev-parse", "marcus/tc-first")

    too_early = run.pull("tc-first")
    check = run.pull("tc-verifier")
    run.close("tc-verifier", check, {"verdict": "passed", "checks": []})
    for_the_verifier = run.pull("tc-verifier")
    settle = run.pull("tc-first")
    settled = run.close("tc-first", settle, {"decision": "kept the second"})

    assert {
        "the late completion": refused["success"],
        "offered before the check": too_early,
        "the verifier's card": check["name"],
        "offered to the verifier": for_the_verifier,
        "offered after it": settle["name"],
        "names the late attempt": late_attempt in settle["description"],
        "closed": settled["success"],
    } == {
        "the late completion": False,
        "offered before the check": {},
        "the verifier's card": "Verify: Build it",
        "offered to the verifier": {},
        "offered after it": "Reconcile two completions of: Build it",
        "names the late attempt": True,
        "closed": True,
    }


def test_a_close_with_nothing_committed_is_left_to_the_check(
    caller: McpCaller, tmp_path: Path
) -> None:
    """The kernel does not look at git; the check gets what it needs to (#970)."""
    run = Run(caller, tmp_path, "nothing-committed")
    run.create(
        tasks=[{"id": "nw-x", "name": "Build it", "task_type": "implement"}],
        verification_cards={"commands": [], "builder_roles": ["worker"]},
    )
    run.git("branch", "marcus/nw-builder")
    run.agent("nw-builder")
    run.agent("nw-verifier", role="verifier")

    closed = run.close(
        "nw-builder",
        run.pull("nw-builder"),
        {
            "files_changed": [],
            "tests_run": [],
            "branch": "marcus/nw-builder",
            "commit": run.start,
        },
    )
    check = run.pull("nw-verifier")

    assert (
        closed["success"],
        check["inputs"]["commit"],
        [key for key in check["inputs"] if key.startswith("baseline_commit")],
    ) == (True, run.start, [])


@pytest.mark.parametrize(
    ("name", "others", "told"),
    [("alone", {}, 1), ("attended", {"at-verifier": "verifier"}, 0)],
)
def test_the_operator_hears_that_nobody_may_check_finished_work(
    server: KernelServer,
    caller: McpCaller,
    tmp_path: Path,
    name: str,
    others: Dict[str, str],
    told: int,
) -> None:
    """Builders alone would wait for the check for ever (#976)."""
    run = Run(caller, tmp_path, f"check-{name}")
    run.create(
        tasks=[
            {"id": f"{name}-x", "name": f"Build {name} x", "task_type": "implement"},
            {"id": f"{name}-z", "name": f"Build {name} z", "task_type": "implement"},
        ],
        verification_cards={"commands": [], "builder_roles": ["worker"]},
    )
    run.agent(f"{name}-builder")
    for agent_id, role in others.items():
        run.agent(agent_id, role=role)

    for _ in range(2):
        card = run.pull(f"{name}-builder")
        assert run.build_and_close(f"{name}-builder", card)["success"] is True

    lines = server.log_path.read_text().splitlines()
    warned = [w for w in lines if "NO VERIFIER" in w and f"Build {name}" in w]
    assert len(warned) == told, warned


def _cards(server: KernelServer, project: str) -> Dict[str, Dict[str, Any]]:
    """The project's cards by name, read from the board's file."""
    db = sqlite3.connect(f"file:{server.data_dir / 'kanban.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in db.execute("SELECT * FROM tasks WHERE project_id = ?", (project,))
    ]
    names = {row["id"]: row["name"] for row in rows}
    for row in rows:
        row["inputs"] = json.loads(row["inputs"] or "{}")
        row["waits_for"] = {
            names[d]
            for (d,) in db.execute(
                "SELECT depends_on_id FROM task_dependencies WHERE task_id = ?",
                (row["id"],),
            )
        }
    db.close()
    return {row["name"]: row for row in rows}


def test_cards_added_to_a_checked_project_are_checked_too(
    server: KernelServer, caller: McpCaller, tmp_path: Path
) -> None:
    """Only the verifier puts work on main, so a card without a check is lost (#1202)."""
    run = Run(caller, tmp_path, "added")
    run.create(
        tasks=[
            {
                "id": "ad-x",
                "name": "Build it",
                "task_type": "implement",
                "labels": ["testing"],
            }
        ],
        verification_cards={
            "commands": ["true"],
            "product_commands": ["test -d ."],
            "builder_roles": ["worker"],
        },
    )

    seeded = caller.call(
        "create_tasks",
        {
            "project_id": run.project,
            "task_description": "one more",
            "options": {
                "tasks": [
                    {
                        "name": "Export it",
                        "labels": ["implement"],
                        "depends_on": ["Build it"],
                    },
                    {"name": "Join it", "task_type": "integration"},
                ]
            },
        },
    )
    feature = caller.call(
        "add_feature",
        {"feature_description": "print it", "integration_point": "auto_detect"},
    )

    assert (seeded["success"], feature["success"]) == (True, True), (seeded, feature)
    cards = _cards(server, run.project)
    builders = [c for c in cards.values() if c["task_type"] == "implement"]
    checks = {
        c["inputs"].get("implement_card"): c["inputs"]["verification_commands"]
        for c in cards.values()
        if c["task_type"] == "verify"
    }
    built = [c["id"] for c in builders if not c["name"].startswith("About")]
    assert len(built) > 2 and checks == {card: ["true"] for card in built}
    assert cards["Export it"]["waits_for"] == {"Build it", "Verify: Build it"}
    # No card of the first board was checked as a product.
    joined = cards["Verify: Join it"]
    assert joined["inputs"]["verification_commands"] == ["test -d ."]
    # The feature's cards too: the graph check used to take links to earlier
    # cards for mistakes, and removed them.
    linked = [
        c["name"]
        for c in builders
        if c["name"] not in ("Build it", "Export it")
        and {"Build it", "Verify: Build it"} <= c["waits_for"]
    ]
    assert linked, {c["name"]: c["waits_for"] for c in builders}


@pytest.mark.parametrize("labels", [["implement"], ["case:1"]])
def test_an_added_card_that_holds_code_comes_with_a_warning(
    caller: McpCaller, tmp_path: Path, labels: List[str]
) -> None:
    """In a project without checks, and only when the card says that it is code."""
    run = Run(caller, tmp_path, f"unchecked-{labels[0][:4]}")
    run.create(tasks=[{"name": "First", "task_type": "work"}])

    reply = caller.call(
        "create_tasks",
        {
            "project_id": run.project,
            "task_description": "one more",
            "options": {"tasks": [{"name": "Second", "labels": labels}]},
        },
    )

    assert ("warnings" in reply) == (labels == ["implement"]), reply
