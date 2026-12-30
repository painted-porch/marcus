"""
Unit tests for the scripted builder and its harness (#1151, step 34.3).

The scripted builder plays one chore of the session contract with no model:
it registers, takes a card, writes the files a plan gives for that card and
attempt, commits, and closes the card with its evidence. It lets the real
launcher run a seeded board end to end for nothing, with a builder that
commits broken work on purpose so that a check must fail.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from runners.harness import HARNESSES
from runners.scripted_builder import Identity, parse_identity, play_chore

pytestmark = pytest.mark.unit

PROMPT = """You are Unicorn 1 (ID: agent_unicorn_1), one persistent worker in a Marcus session run.

   - agent_id: "agent_unicorn_1"
   - name: "Unicorn 1"
   - role: "full-stack"
   - skills: ["python", "testing"]
"""

PLAN = {
    "cards": {
        "Build the counter": [
            {"files": {"counter.py": "def count(s):\n    return 0\n"}},
            {"files": {"counter.py": "def count(s):\n    return len(s)\n"}},
        ],
        "Integrate the app": [{"files": {"app.py": "import counter\n"}}],
    }
}


class FakeClient:
    """Answers the board's tools from a script and records every call."""

    def __init__(
        self, next_task: Dict[str, Any], report: Optional[Dict[str, Any]] = None
    ):
        self.next_task = next_task
        self.report = report or {"success": True}
        self.calls: List[Any] = []

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append((name, arguments))
        if name == "request_next_task":
            return self.next_task
        if name == "report_task_progress":
            return self.report
        return {"success": True}


class FakeGit:
    """Pretends to commit; the head is a fixed commit."""

    def __init__(self) -> None:
        self.commands: List[List[str]] = []

    def __call__(self, workspace: Path, *args: str) -> str:
        self.commands.append(list(args))
        if args[:1] == ("rev-parse",):
            return "marcus/agent_unicorn_1" if "--abbrev-ref" in args else "abc123"
        return ""


def _counter(counts: Dict[str, int]) -> Any:
    """A next_attempt over a dict, as the shared file is over JSON."""

    def next_attempt(card_id: str) -> int:
        played = counts.get(card_id, 0)
        counts[card_id] = played + 1
        return played

    return next_attempt


IDENTITY = Identity("agent_unicorn_1", "Unicorn 1", "full-stack", ["python", "testing"])


def _task(
    name: str, task_type: str = "implement", task_id: str = "b"
) -> Dict[str, Any]:
    return {
        "success": True,
        "task": {"id": task_id, "name": name, "task_type": task_type},
        "lease_epoch": 3,
    }


def _report(client: FakeClient) -> Dict[str, Any]:
    """Return the arguments of the report that closes the card."""
    return next(
        a
        for n, a in client.calls
        if n == "report_task_progress" and a["status"] == "completed"
    )


class TestParseIdentity:
    """Who the builder is, from the prompt the launcher rendered."""

    def test_identity_comes_from_the_rendered_prompt(self) -> None:
        """Id, name, role and skills, as the session template writes them."""
        assert parse_identity(PROMPT) == IDENTITY


class TestPlayChore:
    """One chore of the session contract."""

    def test_the_first_attempt_is_written_committed_and_closed_with_evidence(
        self, tmp_path: Path
    ) -> None:
        """The card closes with the fields a builder's card must carry."""
        client, git, state = FakeClient(_task("Build the counter")), FakeGit(), {}

        outcome = play_chore(
            client, tmp_path, IDENTITY, "p1", PLAN, _counter(state), git
        )

        report = _report(client)
        assert (
            outcome,
            (tmp_path / "counter.py").read_text(),
            report["evidence"],
            report["lease_epoch"],
            (tmp_path / ".marcus_chore_done").exists(),
        ) == (
            "closed",
            "def count(s):\n    return 0\n",
            {
                "files_changed": ["counter.py"],
                "tests_run": [],
                "branch": "marcus/agent_unicorn_1",
                "commit": "abc123",
            },
            3,
            True,
        )

    def test_the_second_time_a_card_is_taken_its_second_attempt_is_played(
        self, tmp_path: Path
    ) -> None:
        """A card sent back by its check comes back with the fixed work."""
        state: Dict[str, int] = {"b": 1}

        play_chore(
            FakeClient(_task("Build the counter")),
            tmp_path,
            IDENTITY,
            "p1",
            PLAN,
            _counter(state),
            FakeGit(),
        )

        assert (
            (tmp_path / "counter.py").read_text(),
            state["b"],
        ) == ("def count(s):\n    return len(s)\n", 2)

    def test_main_is_merged_before_the_work_is_committed(self, tmp_path: Path) -> None:
        """The worker contract: ``git merge main --no-edit`` before each task."""
        git = FakeGit()

        play_chore(
            FakeClient(_task("Build the counter")),
            tmp_path,
            IDENTITY,
            "p1",
            PLAN,
            _counter({}),
            git,
        )

        verbs = [c[0] for c in git.commands]
        assert (git.commands[0], verbs.index("merge") < verbs.index("commit")) == (
            ["merge", "main", "--no-edit"],
            True,
        )

    def test_it_says_a_hundred_percent_before_it_says_completed(
        self, tmp_path: Path
    ) -> None:
        """As a real builder did, whose card was closed by the first (#1210)."""
        client = FakeClient(_task("Integrate the app", "integration", "i"))

        play_chore(client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), FakeGit())

        said = [
            (a["status"], a["progress"], "evidence" in a)
            for n, a in client.calls
            if n == "report_task_progress"
        ]
        assert said == [("in_progress", 100, False), ("completed", 100, True)]

    def test_an_integration_card_names_its_composition(self, tmp_path: Path) -> None:
        """Its close carries the files it assembled, and how they are started.

        The plan names no command here: the field is there all the same, as
        null, because the card's type requires it (#981).
        """
        client = FakeClient(_task("Integrate the app", "integration", "i"))

        play_chore(client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), FakeGit())

        evidence = _report(client)["evidence"]
        assert (evidence["composition"], evidence["start_command"]) == (
            ["app.py"],
            None,
        )

    def test_a_card_the_plan_does_not_name_gets_an_empty_commit(
        self, tmp_path: Path
    ) -> None:
        """A README card with no plan entry still closes with evidence."""
        client, git = (
            FakeClient(_task("Write the README", "documentation", "r")),
            FakeGit(),
        )

        play_chore(client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), git)

        assert (
            _report(client)["evidence"]["files_changed"],
            ["commit", "-q", "--allow-empty", "-m", "Write the README, attempt 1"]
            in git.commands,
        ) == ([], True)

    def test_an_attempt_may_leave_its_files_uncommitted(self, tmp_path: Path) -> None:
        """A builder that forgets to commit writes its files and closes all the same."""
        plan = {"cards": {"Docs": [{"files": {"a.md": "x"}, "commit": False}]}}
        client, git = FakeClient(_task("Docs")), FakeGit()

        play_chore(client, tmp_path, IDENTITY, "p1", plan, _counter({}), git)

        assert (
            (tmp_path / "a.md").read_text(),
            [c for c in git.commands if c[0] in ("add", "commit")],
            _report(client)["evidence"]["commit"],
        ) == ("x", [], "abc123")

    def test_a_drained_board_sends_the_session_home(self, tmp_path: Path) -> None:
        """BOARD_DRAINED: the session marker, and nothing reported."""
        client = FakeClient({"status": "BOARD_DRAINED", "should_exit": True})

        outcome = play_chore(
            client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), FakeGit()
        )

        assert (outcome, (tmp_path / ".marcus_session_done").exists()) == (
            "drained",
            True,
        )

    def test_no_task_writes_the_retry_wait(self, tmp_path: Path) -> None:
        """The harness waits outside the chore, as the contract says."""
        client = FakeClient({"success": False, "retry_after_seconds": 17})

        outcome = play_chore(
            client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), FakeGit()
        )

        assert (outcome, (tmp_path / ".marcus_retry_after").read_text().strip()) == (
            "waiting",
            "17",
        )

    def test_a_refused_close_keeps_the_card(self, tmp_path: Path) -> None:
        """No chore marker: the next chore resumes the card it still holds."""
        client = FakeClient(_task("Build the counter"), report={"success": False})

        outcome = play_chore(
            client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), FakeGit()
        )

        assert (outcome, (tmp_path / ".marcus_chore_done").exists()) == (
            "refused",
            False,
        )

    def test_it_registers_with_its_identity_and_project_first(
        self, tmp_path: Path
    ) -> None:
        """The first call is register_agent, as the session contract says."""
        client = FakeClient({"status": "BOARD_DRAINED"})

        play_chore(client, tmp_path, IDENTITY, "p1", PLAN, _counter({}), FakeGit())

        assert client.calls[0] == (
            "register_agent",
            {
                "agent_id": "agent_unicorn_1",
                "name": "Unicorn 1",
                "role": "full-stack",
                "skills": ["python", "testing"],
                "project_id": "p1",
            },
        )


class TestScriptedHarness:
    """The launcher can run the scripted builder in place of an agent CLI."""

    def test_it_is_a_registered_harness_that_reports_no_usage(self) -> None:
        """No model, so nothing for the cost ledger."""
        harness = HARNESSES["scripted"]

        assert (harness.reports_usage, harness.needs_pretrust_directory) == (
            False,
            False,
        )

    def test_each_chore_runs_the_builder_with_its_plan_and_state(
        self, tmp_path: Path
    ) -> None:
        """The plan and the shared attempt counts sit in the experiment folder."""
        workdir = tmp_path / "exp" / "worktrees" / "agent_unicorn_1"
        prompt = tmp_path / "exp" / "prompts" / "agent_unicorn_1.txt"

        command = HARNESSES["scripted"].build_agent_command(
            workdir, prompt, model_flag=""
        )

        assert (
            "-m runners.scripted_builder" in command,
            f"--workspace {workdir}" in command,
            f"--plan {tmp_path / 'exp' / 'scripted_plan.json'}" in command,
            f"--state {tmp_path / 'exp' / 'scripted_state.json'}" in command,
        ) == (True, True, True, True)

    def test_its_registration_line_hands_the_server_address_to_the_chore(self) -> None:
        """The session script sets MARCUS_MCP_URL; the chore needs it exported."""
        assert (
            HARNESSES["scripted"].build_mcp_register_snippet()
            == "export MARCUS_MCP_URL"
        )


class TestSharedCounter:
    """The attempt counts every session shares."""

    def test_counts_persist_in_the_file_across_sessions(self, tmp_path: Path) -> None:
        """Two counters on one file see each other's plays."""
        from runners.scripted_builder import shared_counter

        path = tmp_path / "scripted_state.json"
        first, second = shared_counter(path), shared_counter(path)

        assert (first("b"), second("b"), first("a"), second("b")) == (0, 1, 0, 2)
