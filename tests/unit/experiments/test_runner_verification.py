"""
Unit tests for the launcher's verification settings (issue #967, step 34).

A run's ``config.yaml`` may carry a ``verification`` block with the commands
every check card runs. When it does, the launcher turns the kernel's
``verification_cards`` option on (contract 2.10.0, #966) and starts one
verifier agent from marcus-software beside the builder sessions. Where the
commands come from was decided by Larry on 2026-12-22 (option 1: the run's
config carries them).
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import pytest
from runners.verification import (
    VERIFIER_AGENT_ID,
    build_verifier_script,
    builder_roles,
    check_commands,
    commands_to_check,
    no_tests_yet,
    parse_verification,
    verification_cards_option,
    verifier_agent_id,
)

pytestmark = pytest.mark.unit


def _sessions(*roles: str) -> List[Dict[str, Any]]:
    return [
        {"id": f"s{i}", "name": f"S{i}", "role": role, "skills": ["python"]}
        for i, role in enumerate(roles, start=1)
    ]


class TestParseVerification:
    """The ``verification`` block of config.yaml."""

    @pytest.mark.parametrize("raw", [None, {}, {"commands": []}])
    def test_no_command_is_a_verifier_that_only_lands_work(self, raw: Any) -> None:
        """Every run has a verifier, because only it puts work on main (#969)."""
        assert parse_verification(raw) == {
            "commands": [],
            "python": sys.executable,
            "review": True,
        }

    def test_the_interpreter_alone_is_enough(self) -> None:
        """A run may name where marcus-software is and set no check command."""
        assert parse_verification({"python": "/venvs/sw/bin/python"}) == {
            "commands": [],
            "python": "/venvs/sw/bin/python",
            "review": True,
        }

    def test_the_product_check_may_be_told_to_run_nothing(self) -> None:
        """An empty list is an answer: ``commands`` would be the default."""
        parsed = parse_verification({"commands": ["pytest -q"], "product_commands": []})

        assert parsed["product_commands"] == []

    def test_commands_alone_are_enough(self) -> None:
        """The verifier's interpreter defaults to the launcher's own."""
        parsed = parse_verification({"commands": ["pytest -q"]})

        assert parsed == {
            "commands": ["pytest -q"],
            "python": sys.executable,
            "review": True,
        }

    def test_product_commands_and_python_are_kept(self) -> None:
        """Both optional keys pass through as written."""
        parsed = parse_verification(
            {
                "commands": ["pytest -q"],
                "product_commands": ["python -m app --smoke"],
                "python": "/venvs/sw/bin/python",
            }
        )

        assert parsed == {
            "commands": ["pytest -q"],
            "product_commands": ["python -m app --smoke"],
            "python": "/venvs/sw/bin/python",
            "review": True,
        }

    def test_the_review_can_be_turned_off_or_given_a_model(self) -> None:
        """It is on by default, as the kernel's own review is (#975)."""
        assert [
            (block["review"], block.get("review_model"))
            for block in map(
                parse_verification,
                [{}, {"review": False}, {"review_model": " claude-sonnet-5-5 "}],
            )
        ] == [(True, None), (False, None), (True, "claude-sonnet-5-5")]

    @pytest.mark.parametrize(
        "raw",
        [
            {"commands": None},
            {"commands": "pytest -q"},
            {"commands": ["pytest -q", "  "]},
            {"commands": ["pytest -q"], "product_commands": None},
            {"commands": ["pytest -q"], "python": ""},
            {"review": "yes"},
            {"review_model": ""},
            {"commands": ["pytest -q"], "comands": ["typo"]},
            ["pytest -q"],
        ],
    )
    def test_a_malformed_block_is_refused(self, raw: Any) -> None:
        """A list that is not one, a blank command or a misspelt key stops the run."""
        with pytest.raises(ValueError, match="verification"):
            parse_verification(raw)


class TestBuilderRoles:
    """Builder cards are offered only to the roles the sessions register with."""

    def test_roles_are_the_sessions_roles_once_each_in_order(self) -> None:
        """Duplicates collapse; the list is sorted so the option is stable."""
        assert builder_roles(_sessions("full-stack", "backend", "full-stack")) == [
            "backend",
            "full-stack",
        ]

    @pytest.mark.parametrize("role", ["verifier", "Verifier", " verifier "])
    def test_a_builder_session_may_not_take_the_verifier_role(self, role: str) -> None:
        """The kernel compares roles trimmed and ignoring case, so the check does too."""
        with pytest.raises(ValueError, match="verifier"):
            builder_roles(_sessions("full-stack", role))

    def test_roles_are_trimmed_and_counted_once_ignoring_case(self) -> None:
        """``Full-Stack`` and `` full-stack`` are one role to the kernel."""
        assert builder_roles(_sessions("full-stack", " Full-Stack ", "backend")) == [
            "backend",
            "full-stack",
        ]

    def test_a_blank_role_is_refused(self) -> None:
        """A blank role would be refused by the kernel's declaration check."""
        with pytest.raises(ValueError, match="role"):
            builder_roles(_sessions("full-stack", "  "))


class TestVerificationCardsOption:
    """The kernel option the launcher sends to create_project."""

    def test_the_option_carries_commands_and_builder_roles(self) -> None:
        """``python`` is the launcher's business and never reaches the kernel."""
        option = verification_cards_option(
            {"commands": ["pytest -q"], "python": "/x/python"}, ["full-stack"]
        )

        assert option == {"commands": ["pytest -q"], "builder_roles": ["full-stack"]}

    def test_product_commands_are_passed_on(self) -> None:
        """The product check runs its own commands when the config names them."""
        option = verification_cards_option(
            {"commands": ["pytest -q"], "product_commands": ["make smoke"]},
            ["full-stack"],
        )

        assert option["product_commands"] == ["make smoke"]

    def test_no_command_is_sent_as_an_empty_list(self) -> None:
        """The kernel refuses a missing list; an empty one says it on purpose."""
        option = verification_cards_option(
            {"commands": [], "python": "/x/python"}, ["full-stack"]
        )

        assert option == {"commands": [], "builder_roles": ["full-stack"]}


class TestVerifierScript:
    """The shell script the verifier's tmux window runs."""

    def _script(self, tmp_path: Path) -> str:
        return build_verifier_script(
            python="/venvs/sw/bin/python",
            marcus_mcp_url="http://127.0.0.1:4298/mcp",
            project_id="p-123",
            repo=tmp_path / "implementation",
            log_file=tmp_path / "logs" / "verifier.log",
        )

    def test_it_runs_the_verifier_against_the_project(self, tmp_path: Path) -> None:
        """The module, the server, the project, the repository and its own id."""
        script = self._script(tmp_path)

        assert (
            "/venvs/sw/bin/python -m marcus_software.verifier"
            " --url http://127.0.0.1:4298/mcp --project-id p-123"
            f" --repo {tmp_path / 'implementation'} --agent-id {VERIFIER_AGENT_ID}-p-123"
        ) in script

    def test_each_project_gets_a_verifier_id_of_its_own(self) -> None:
        """Agent ids are global on one server; two runs must not share a verifier."""
        assert verifier_agent_id("p-1") != verifier_agent_id("p-2")

    @pytest.mark.parametrize(
        ("settings", "words"),
        [
            ({}, []),
            ({"review": True}, ["--review"]),
            (
                {"review": True, "review_model": "m"},
                ["--review", "--review-model", "m"],
            ),
            ({"review": False, "review_model": "m"}, []),
        ],
    )
    def test_the_review_is_asked_for_on_the_command_line(
        self, tmp_path: Path, settings: Dict[str, Any], words: List[str]
    ) -> None:
        """The verifier reviews only when it is told to."""
        script = build_verifier_script(
            python="py",
            marcus_mcp_url="u",
            project_id="p1",
            repo=tmp_path,
            log_file=tmp_path / "v.log",
            **settings,
        )

        [command] = [x for x in script.splitlines() if "marcus_software" in x]
        assert command.split(" 2>&1")[0].split("verifier-p1")[1].split() == words

    def test_it_looks_for_programs_where_the_launcher_did(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tmux server started long ago can have another PATH."""
        monkeypatch.setenv("PATH", "/with space/bin:/bin")

        script = build_verifier_script(
            python="py",
            marcus_mcp_url="u",
            project_id="p1",
            repo=tmp_path,
            log_file=tmp_path / "v.log",
        )

        assert "export PATH='/with space/bin:/bin'\n" in script

    def test_it_keeps_a_log_and_says_how_it_ended(self, tmp_path: Path) -> None:
        """The verifier's lines go to logs/verifier.log; its exit status is printed."""
        script = self._script(tmp_path)

        assert (
            f"tee -a {tmp_path / 'logs' / 'verifier.log'}" in script,
            "pipefail" in script,
            "verifier ended rc=" in script,
        ) == (True, True, True)

    def test_it_never_passes_a_model_key_to_the_verifier(self, tmp_path: Path) -> None:
        """The verifier makes no model calls; no provider key is in its environment."""
        script = self._script(tmp_path)

        assert "unset ANTHROPIC_API_KEY CLAUDE_API_KEY OPENAI_API_KEY" in script


class FakeRun:
    """Answers git with success and each check command with a fixed result."""

    def __init__(self, results: Dict[str, Any]) -> None:
        self.results = results
        self.calls: List[Any] = []

    def git(self, argv: Any, **kwargs: Any) -> Any:
        self.calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "", "")

    def run_one(
        self, command: str, cwd: Path, env: Dict[str, str], timeout: float
    ) -> Any:
        self.calls.append((command, {"cwd": cwd, "env": env, "timeout": timeout}))
        return self.results[command]


class TestCheckCommands:
    """Step 34.1 (#1149): the check commands are run once on main before builders start."""

    def test_passing_commands_report_no_failure(self, tmp_path: Path) -> None:
        """Every command exits 0: nothing to report."""
        run = FakeRun({"pytest -q": (0, "3 passed")})

        assert (
            check_commands(tmp_path, ["pytest -q"], git=run.git, run_one=run.run_one)
            == []
        )

    def test_a_failing_command_is_named_with_its_exit_and_output(
        self, tmp_path: Path
    ) -> None:
        """pytest's "no tests ran" (exit 5) is reported, never dropped."""
        run = FakeRun({"pytest -q": (5, "no tests ran in 0.12s\n")})

        assert check_commands(
            tmp_path, ["pytest -q"], git=run.git, run_one=run.run_one
        ) == [
            {
                "command": "pytest -q",
                "exit_code": 5,
                "output_tail": "no tests ran in 0.12s",
                "no_tests_yet": False,
            }
        ]

    @pytest.mark.parametrize(
        "code, output, files, expected",
        [
            (5, "no tests ran in 0.1s", ["src/store.py"], True),
            (5, "Ran 0 tests in 0.0s\n\nNO TESTS RAN", ["store.py"], True),
            (1, "No tests found, exiting with code 1", ["src/a.ts"], True),
            (1, "No test files found, exiting with code 1", ["a.js"], True),
            # The step 34 run: Python's pytest on a JavaScript project (#1149).
            (5, "no tests ran in 0.1s", ["package.json", "src/main.js"], False),
            (1, "No tests found, exiting with code 1", ["store.py"], False),
            (5, "no tests ran in 0.1s", [], False),
            # A failure that only mentions the words.
            (1, "1 failed: assert 'no tests ran' in log", ["store.py"], False),
            (127, "pytest: command not found", ["store.py"], False),
            (None, "no tests ran\ntimed out after 1 s", ["store.py"], False),
        ],
    )
    def test_only_a_new_project_in_the_runners_language_has_no_tests_yet(
        self, code: Any, output: str, files: List[str], expected: bool
    ) -> None:
        """No tests in a project of another language is a wrong command (#1168)."""
        assert no_tests_yet(code, output, [Path(name) for name in files]) is expected

    def test_a_command_that_hangs_fails_with_the_time_it_was_given(
        self, tmp_path: Path
    ) -> None:
        """A timeout is a failure, not a pass."""
        run = FakeRun({"sleep 9": (None, "timed out after 1 s")})

        failures = check_commands(
            tmp_path, ["sleep 9"], git=run.git, run_one=run.run_one, timeout=1
        )

        assert (failures[0]["exit_code"], "1 s" in failures[0]["output_tail"]) == (
            None,
            True,
        )

    def test_commands_run_in_a_checkout_of_main_and_it_is_removed(
        self, tmp_path: Path
    ) -> None:
        """The verifier checks a commit in a fresh checkout; so does this, at main."""
        run = FakeRun({"pytest -q": (0, "")})

        check_commands(tmp_path, ["pytest -q"], git=run.git, run_one=run.run_one)

        git = [c[0] for c in run.calls if isinstance(c[0], list)]
        command_cwd = next(k["cwd"] for a, k in run.calls if a == "pytest -q")
        assert (
            git[0][-1],
            git[0][3:6],
            git[-1][3:5],
            str(command_cwd) == git[0][-2],
        ) == ("main", ["worktree", "add", "--detach"], ["worktree", "remove"], True)

    def test_no_provider_key_reaches_a_command(self, tmp_path: Path) -> None:
        """A check command never holds a model key."""
        run = FakeRun({"pytest -q": (0, "")})
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "CLAUDE_API_KEY": "k"}):
            check_commands(tmp_path, ["pytest -q"], git=run.git, run_one=run.run_one)

        env = next(k["env"] for a, k in run.calls if a == "pytest -q")
        assert ("ANTHROPIC_API_KEY" in env, "CLAUDE_API_KEY" in env) == (False, False)


class TestCommandsToCheck:
    """Every command a check card will run, once each."""

    def test_product_commands_are_checked_too_without_repeats(self) -> None:
        """A command in both lists is run once."""
        verification = {
            "commands": ["pytest -q", "ruff check ."],
            "product_commands": ["pytest -q", "python -m app --help"],
        }

        assert commands_to_check(verification) == [
            "pytest -q",
            "ruff check .",
            "python -m app --help",
        ]
