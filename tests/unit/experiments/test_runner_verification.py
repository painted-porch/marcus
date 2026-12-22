"""
Unit tests for the launcher's verification settings (issue #967, step 34).

A run's ``config.yaml`` may carry a ``verification`` block with the commands
every check card runs. When it does, the launcher turns the kernel's
``verification_cards`` option on (contract 2.10.0, #966) and starts one
verifier agent from marcus-software beside the builder sessions. Where the
commands come from was decided by Larry on 2026-12-22 (option 1: the run's
config carries them).
"""

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest
from runners.verification import (
    VERIFIER_AGENT_ID,
    build_verifier_script,
    builder_roles,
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

    def test_no_block_means_verification_is_off(self) -> None:
        """A config without the block runs as before."""
        assert parse_verification(None) is None

    def test_commands_alone_are_enough(self) -> None:
        """The verifier's interpreter defaults to the launcher's own."""
        parsed = parse_verification({"commands": ["pytest -q"]})

        assert parsed == {"commands": ["pytest -q"], "python": sys.executable}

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
        }

    @pytest.mark.parametrize(
        "raw",
        [
            {},
            {"commands": []},
            {"commands": "pytest -q"},
            {"commands": ["pytest -q", "  "]},
            {"commands": ["pytest -q"], "product_commands": []},
            {"commands": ["pytest -q"], "python": ""},
            {"commands": ["pytest -q"], "comands": ["typo"]},
            ["pytest -q"],
        ],
    )
    def test_a_malformed_block_is_refused(self, raw: Any) -> None:
        """A block that would run nothing, or a misspelt key, stops the run early."""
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
