"""
Unit tests for the verification rehearsal's own handling of paths and failures (#1151).

The rehearsal itself runs real programs and is run by hand; these cover what
it does before and after them.
"""

import importlib.util
import os
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

RUN = (
    Path(__file__).resolve().parents[3]
    / "dev-tools"
    / "experiments"
    / "rehearsals"
    / "verification"
    / "run.py"
)


@pytest.fixture
def rehearsal() -> Any:
    """The rehearsal script, loaded as a module without running it."""
    spec = importlib.util.spec_from_file_location("verification_rehearsal", RUN)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestArguments:
    """The launcher and the check run from other folders, so paths are absolute."""

    def test_relative_paths_are_made_absolute(
        self, rehearsal: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A relative ``--out`` or interpreter works from any folder (Codex P2)."""
        monkeypatch.chdir(tmp_path)
        here = os.getcwd()

        args = rehearsal.parse_args(
            [
                "--out",
                "results",
                "--verifier-python",
                "sw/bin/python",
                "--check-python",
                "python3",
            ]
        )

        assert (str(args.out), args.verifier_python, args.check_python) == (
            f"{here}/results",
            f"{here}/sw/bin/python",
            "python3",
        )

    def test_an_interpreter_link_is_not_followed(
        self, rehearsal: Any, tmp_path: Path
    ) -> None:
        """A venv's python is a link; following it would lose the venv's packages."""
        link = tmp_path / "python"
        link.symlink_to("/usr/bin/true")

        args = rehearsal.parse_args(
            ["--out", "o", "--verifier-python", str(link), "--check-python", "p"]
        )

        assert args.verifier_python == str(link)


class TestJudge:
    """A run that never made a project is a failed run, not a crash."""

    def test_no_project_is_one_failed_check(
        self, rehearsal: Any, tmp_path: Path
    ) -> None:
        """The launcher stopped early: say so and score it as failed."""
        checks = rehearsal._judge(tmp_path, tmp_path, tmp_path / "server.log", 1.0)

        assert [c["ok"] for c in checks] == [False]
