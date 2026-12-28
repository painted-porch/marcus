"""
Integration tests for the launcher's check of its check commands (#1149, step 34.1).

Real git and real shell commands: the launcher runs each check command once
in a fresh checkout of ``main`` before any builder starts. The paid step 34
run (2026-12-22) shows why: a pytest command on a Node project found no tests
on every card and was counted as a pass for two hours.
"""

import subprocess  # nosec B404 - the test's own git fixture
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest
from runners.verification import check_commands

pytestmark = [pytest.mark.integration, pytest.mark.internal]

PYTEST = f"{sys.executable} -m pytest -q -p no:cacheprovider"


def _repo(tmp_path: Path, files: Dict[str, str]) -> Path:
    """A repository whose main holds ``files``."""
    repo = tmp_path / "implementation"
    repo.mkdir()
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.invalid"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)  # nosec
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)  # nosec
    subprocess.run(  # nosec
        ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "scaffold"],
        check=True,
    )
    return repo


def _codes(failures: List[Dict[str, Any]]) -> List[Any]:
    return [f["exit_code"] for f in failures]


def test_a_python_project_with_a_passing_test_passes(tmp_path: Path) -> None:
    """The command runs at main and its test passes: nothing to report."""
    repo = _repo(tmp_path, {"test_ok.py": "def test_ok():\n    assert True\n"})

    assert check_commands(repo, [PYTEST]) == []


def test_pytest_on_a_node_project_fails_with_no_tests(tmp_path: Path) -> None:
    """The step 34 run's mistake: pytest finds no tests (exit 5), which fails."""
    repo = _repo(
        tmp_path,
        {
            "package.json": '{"name": "todo", "scripts": {"test": "node --test"}}\n',
            "src/main.js": "export {}\n",
        },
    )

    failures = check_commands(repo, [PYTEST])

    assert (
        _codes(failures),
        "no tests ran" in failures[0]["output_tail"],
        failures[0]["no_tests_yet"],
    ) == ([5], True, False)


def test_pytest_on_a_new_python_project_is_marked_as_having_no_tests_yet(
    tmp_path: Path,
) -> None:
    """A brand new app: Marcus's starting files hold Python but no test (#1168)."""
    repo = _repo(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "todo"\nversion = "0"\n',
            "src/store.py": "# placeholder: the to-do store\n",
            "tests/test_store.py": "# placeholder: tests for the store\n",
        },
    )

    failures = check_commands(repo, [PYTEST])

    assert (_codes(failures), failures[0]["no_tests_yet"]) == ([5], True)


def test_a_python_project_whose_tests_cannot_load_is_not_a_new_project(
    tmp_path: Path,
) -> None:
    """A broken test is a real failure, though pytest runs none of it."""
    repo = _repo(tmp_path, {"test_broken.py": "import nothing_called_this_1168\n"})

    failures = check_commands(repo, [PYTEST])

    assert failures[0]["no_tests_yet"] is False


def test_a_command_that_is_not_installed_fails(tmp_path: Path) -> None:
    """Exit 127, named with its output."""
    repo = _repo(tmp_path, {})

    assert _codes(check_commands(repo, ["no-such-command-1149 --run"])) == [127]


def test_the_checkout_is_removed_and_main_is_untouched(tmp_path: Path) -> None:
    """Nothing is left behind: no worktree, no file in the repository."""
    repo = _repo(tmp_path, {"test_ok.py": "def test_ok():\n    assert True\n"})

    check_commands(repo, [PYTEST, "touch made-by-the-check"])

    worktrees = subprocess.run(  # nosec
        ["git", "-C", str(repo), "worktree", "list"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert (len(worktrees), (repo / "made-by-the-check").exists()) == (1, False)


def test_a_timed_out_command_leaves_no_process_behind(tmp_path: Path) -> None:
    """The whole process tree is stopped on a timeout, not only the shell (Codex P2)."""
    repo = _repo(tmp_path, {})
    marker = tmp_path / "written-after-the-timeout"
    command = f"(sleep 2; touch {marker}) & sleep 30"

    failures = check_commands(repo, [command], timeout=1)
    time.sleep(3)

    assert (_codes(failures), marker.exists()) == ([None], False)


def test_a_child_left_running_by_a_passing_command_is_stopped(tmp_path: Path) -> None:
    """A command that exits 0 but leaves a server running does not leave it behind."""
    repo = _repo(tmp_path, {})
    marker = tmp_path / "written-by-a-leftover-child"
    command = f"(sleep 2; touch {marker}) & exit 0"

    failures = check_commands(repo, [command])
    time.sleep(3)

    assert (failures, marker.exists()) == ([], False)


def test_output_that_is_not_valid_text_does_not_crash_the_check(
    tmp_path: Path,
) -> None:
    """Invalid bytes are decoded with replacement, passing or failing (Codex P2)."""
    repo = _repo(tmp_path, {})

    passing = check_commands(repo, ["printf '\\377'; exit 0"])
    failing = check_commands(repo, ["printf 'bad \\377'; exit 3"])

    assert (passing, _codes(failing), "bad" in failing[0]["output_tail"]) == (
        [],
        [3],
        True,
    )
