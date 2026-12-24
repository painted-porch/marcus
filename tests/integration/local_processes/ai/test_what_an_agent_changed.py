"""
Integration tests: which files the code review reads (issues #696, #971).

A real git repository with an agent's worktree. The review reads what the
agent's branch changed since it last held ``main``; the kernel used to keep
the commit the claim started from for this.
"""

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from src.ai.validation.work_analyzer import WorkAnalyzer

pytestmark = [pytest.mark.integration, pytest.mark.internal]


def _git(where: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@x", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _commit(where: Path, name: str) -> None:
    (where / name).write_text(f"{name}\n")
    _git(where, "add", name)
    _git(where, "commit", "-q", "-m", name)


@pytest.fixture
def analyzer() -> WorkAnalyzer:
    """An analyzer whose model is never called."""
    with patch("src.ai.validation.work_analyzer.LLMAbstraction"):
        return WorkAnalyzer()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A project with one commit on main and an agent's worktree beside it."""
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _commit(root, "start.py")
    _git(root, "worktree", "add", "-q", "-b", "marcus/a", str(tmp_path / "a"))
    return root


def test_only_the_agents_own_files_are_read(
    analyzer: WorkAnalyzer, repo: Path, tmp_path: Path
) -> None:
    """A file taken in from main mid-card is another agent's, and is left out."""
    agent = tmp_path / "a"
    _commit(agent, "mine.py")
    _commit(repo, "theirs.py")
    _git(agent, "merge", "-q", "--no-edit", "main")
    _commit(agent, "more.py")

    changed = analyzer._get_git_delta_files(str(agent), "a")

    assert sorted(changed or []) == ["mine.py", "more.py"]


def test_an_agent_that_committed_nothing_changed_nothing(
    analyzer: WorkAnalyzer, repo: Path, tmp_path: Path
) -> None:
    """An empty list, which fails the review; not None, which reads everything."""
    assert analyzer._get_git_delta_files(str(tmp_path / "a"), "a") == []


def test_on_main_itself_everything_is_read(analyzer: WorkAnalyzer, repo: Path) -> None:
    """Nothing says where an agent's work on main starts."""
    _commit(repo, "direct.py")

    assert analyzer._get_git_delta_files(str(repo), "a") is None
