"""
The tests from ``tests/unit/marcus_mcp/test_commit_range_merge.py`` that
start real processes (``git``, ``bash``, a shell). A unit test may not start
one, so they live here, where the pull-request job ``Internal Integration
Tests`` runs them (#1020).

Tests for per-card commit-range merging (issue #730).

Background
----------
Marcus decides *whether* an agent's work is accepted. Until this change
it did not control *which commits* reach ``main``:
``_merge_agent_branch_to_main`` merged the agent's whole branch.

That is harmless while one throwaway agent works one card, because the
branch holds exactly that card's commits. Under ADR-0012 D1 the worktree
and branch are scoped to the **session**, so one branch spans many cards.
A card whose completion was refused (by the D11 epoch fence, say) leaves
its commits on the branch, and the next accepted completion merges them
into ``main`` anyway. Nobody decided that.

The fix merges only ``baseline..HEAD`` for the card, where the baseline is
the session branch tip captured when the card was claimed. The same
baseline rescues the commit-verification gate, which otherwise passes
every later card in a session once any earlier commit is left unmerged.

These tests drive real git repositories in ``tmp_path`` rather than
mocking ``subprocess``. The defect is about git semantics (ranges,
merge commits, conflict rollback), so asserting against mocked git calls
would assert the mock, not the behaviour. No network or service is
involved. Precedent: ``test_merge_conflict_recovery.py``.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.core.models import Priority, TaskAssignment
from src.marcus_mcp.tools.task import (
    _baseline_commit_for_task,
    _capture_baseline_commit,
    _merge_agent_branch_to_main,
    _merge_card_range,
    _verify_agent_has_commits,
    _worktree_path_for_branch,
)

pytestmark = [pytest.mark.integration, pytest.mark.internal]


def _git(repo: Path, *args: str) -> str:
    """Run a git command in ``repo`` and return its stdout.

    Parameters
    ----------
    repo : Path
        Directory to run the command in.
    *args : str
        Git arguments, e.g. ``"rev-parse", "HEAD"``.

    Returns
    -------
    str
        Stripped stdout of the command.
    """
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _init_repo(path: Path) -> Path:
    """Create a git repo on ``main`` with one commit.

    Parameters
    ----------
    path : Path
        Directory to initialise (created if absent).

    Returns
    -------
    Path
        The repository path.
    """
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "-c", "init.defaultBranch=main", "init"],
        cwd=path,
        check=True,
        capture_output=True,
    )
    _git(path, "config", "user.email", "marcus@example.com")
    _git(path, "config", "user.name", "Marcus Test")
    _git(path, "config", "commit.gpgsign", "false")
    (path / "README.md").write_text("base\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", "initial commit")
    return path


def _commit(repo: Path, filename: str, content: str, message: str) -> str:
    """Write a file and commit it, returning the new commit sha.

    Parameters
    ----------
    repo : Path
        Repository (or worktree) to commit in.
    filename : str
        Path relative to ``repo``.
    content : str
        File contents to write.
    message : str
        Commit message.

    Returns
    -------
    str
        The sha of the new commit.
    """
    (repo / filename).write_text(content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _add_worktree(repo: Path, path: Path, branch: str) -> Path:
    """Add a worktree at ``path`` on a new ``branch`` cut from main.

    Parameters
    ----------
    repo : Path
        The main repository.
    path : Path
        Where the worktree should live.
    branch : str
        Branch name to create.

    Returns
    -------
    Path
        The worktree path.
    """
    _git(repo, "worktree", "add", "-b", branch, str(path), "main")
    _git(path, "config", "user.email", "agent@example.com")
    _git(path, "config", "user.name", "Session Agent")
    _git(path, "config", "commit.gpgsign", "false")
    return path


def _make_state(project_root: Path) -> Mock:
    """Build a Mock state whose workspace points at ``project_root``.

    Parameters
    ----------
    project_root : Path
        The main repository path Marcus merges into.

    Returns
    -------
    Mock
        Minimal state double for the merge helper.
    """
    state = Mock()
    state.kanban_client = Mock()
    state.kanban_client._load_workspace_state = Mock(
        return_value={"project_root": str(project_root)}
    )
    return state


def _assignment(task_id: str, agent_id: str) -> TaskAssignment:
    """Build a minimal TaskAssignment.

    Parameters
    ----------
    task_id : str
        Task id for the assignment.
    agent_id : str
        Agent holding the assignment.

    Returns
    -------
    TaskAssignment
        Assignment with no baseline captured yet.
    """
    return TaskAssignment(
        task_id=task_id,
        task_name="Card",
        description="d",
        instructions="i",
        estimated_hours=1.0,
        priority=Priority.MEDIUM,
        dependencies=[],
        assigned_to=agent_id,
        assigned_at=datetime.now(timezone.utc),
        due_date=None,
    )


class _Session:
    """A main repo plus a session worktree, mirroring issue #730's example."""

    def __init__(self, tmp_path: Path, agent_id: str = "session_1") -> None:
        self.agent_id = agent_id
        self.repo = _init_repo(tmp_path / "implementation")
        self.worktree = _add_worktree(
            self.repo, tmp_path / "worktrees" / agent_id, f"marcus/{agent_id}"
        )
        self.state = _make_state(self.repo)


@pytest.fixture
def session(tmp_path: Path) -> _Session:
    """Provide a main repo with one session worktree."""
    return _Session(tmp_path)


class TestMergeByCommitRange:
    """``_merge_agent_branch_to_main`` must merge one card, not one branch."""

    @pytest.mark.asyncio
    async def test_refused_card_does_not_reach_main(self, session: _Session) -> None:
        """A rejected card's commits stay off main when a later card merges.

        This is issue #730's worked example: card A accepted, card B
        refused by the fence, card C accepted. Main must hold A and C.
        """
        # Arrange — card A, claimed at the branch point and accepted.
        baseline_a = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "a.txt", "A\n", "card A")
        merged_a = await _merge_agent_branch_to_main(
            session.agent_id, "card-a", session.state, baseline_commit=baseline_a
        )
        assert merged_a is not None and merged_a["success"] is True

        # Card B — committed, then refused: Marcus never merges it.
        _commit(session.worktree, "b.txt", "B\n", "card B (refused)")

        # Card C — claimed after B, so its baseline is the branch tip now.
        baseline_c = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "c.txt", "C\n", "card C")

        # Act
        merged_c = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline_c
        )

        # Assert
        assert merged_c is not None and merged_c["success"] is True
        assert (session.repo / "a.txt").exists()
        assert (session.repo / "c.txt").exists()
        assert not (session.repo / "b.txt").exists()

    @pytest.mark.asyncio
    async def test_without_a_baseline_the_whole_branch_merges(
        self, session: _Session
    ) -> None:
        """No baseline falls back to the pre-#730 whole-branch merge.

        A deployment with no persisted baseline (an assignment claimed
        before this change, say) must still merge rather than silently
        drop the work.
        """
        # Arrange
        _commit(session.worktree, "b.txt", "B\n", "card B (refused)")
        _commit(session.worktree, "c.txt", "C\n", "card C")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=None
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "b.txt").exists()
        assert (session.repo / "c.txt").exists()

    @pytest.mark.asyncio
    async def test_empty_range_merges_nothing_and_reports_it(
        self, session: _Session
    ) -> None:
        """A card with no commits of its own leaves main untouched."""
        # Arrange
        _commit(session.worktree, "b.txt", "B\n", "card B (refused)")
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        main_before = _git(session.repo, "rev-parse", "main")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None
        assert result["success"] is True
        assert result["paths_landed"] == 0
        assert _git(session.repo, "rev-parse", "main") == main_before
        assert not (session.repo / "b.txt").exists()

    @pytest.mark.asyncio
    async def test_conflict_leaves_main_exactly_as_it_was(
        self, session: _Session
    ) -> None:
        """A conflicting range aborts cleanly and reports merge_conflict."""
        # Arrange — main and the session edit the same line.
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "README.md", "session edit\n", "card C")
        _commit(session.repo, "README.md", "main edit\n", "main moved on")
        main_before = _git(session.repo, "rev-parse", "main")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None
        assert result["success"] is False
        assert result["error"] == "merge_conflict"
        assert _git(session.repo, "rev-parse", "main") == main_before
        assert (session.repo / "README.md").read_text() == "main edit\n"
        # No half-finished cherry-pick left behind for the next merge.
        state_check = subprocess.run(
            ["git", "rev-parse", "-q", "--verify", "CHERRY_PICK_HEAD"],
            cwd=session.repo,
            capture_output=True,
            text=True,
        )
        assert state_check.returncode != 0
        assert _git(session.repo, "status", "--porcelain") == ""

    @pytest.mark.asyncio
    async def test_range_carries_a_conflict_resolution_merge_commit(
        self, session: _Session
    ) -> None:
        """A merge commit inside the range contributes its resolution.

        Agents resolve a conflict by merging main into their branch. The
        resolution then lives only in that merge commit, so the range
        merge must apply it rather than skip it.
        """
        # Arrange — main moves, the session merges main in and resolves.
        _commit(session.repo, "shared.txt", "main version\n", "main writes shared")
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "shared.txt", "session version\n", "card C")
        merge_attempt = subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            capture_output=True,
            text=True,
        )
        assert merge_attempt.returncode != 0, "expected a conflict to resolve"
        (session.worktree / "shared.txt").write_text("resolved version\n")
        _git(session.worktree, "add", "-A")
        _git(session.worktree, "commit", "--no-edit")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "shared.txt").read_text() == "resolved version\n"

    @pytest.mark.asyncio
    async def test_landing_commit_records_the_cards_provenance(
        self, session: _Session
    ) -> None:
        """One commit lands the card, and it names where the work came from.

        A card lands as a single commit so that intermediate states the
        agent later fixed are never reapplied. The granular commits stay
        on the session branch, so the landing commit has to carry the
        range and the shas that explain it.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        first = _commit(session.worktree, "one.txt", "1\n", "card C part one")
        second = _commit(session.worktree, "two.txt", "2\n", "card C part two")
        main_before = _git(session.repo, "rev-parse", "main")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None
        assert result["success"] is True
        assert result["commits_merged"] == 2
        assert result["paths_landed"] == 2
        assert (session.repo / "one.txt").exists()
        assert (session.repo / "two.txt").exists()
        # Exactly one new commit on main, and it is not a merge commit.
        new_commits = _git(session.repo, "rev-list", f"{main_before}..main").split()
        assert len(new_commits) == 1
        parents = _git(session.repo, "rev-list", "--parents", "-n", "1", "main")
        assert len(parents.split()) == 2
        message = _git(session.repo, "log", "-1", "--format=%B", "main")
        assert "card-c" in message
        assert f"marcus/{session.agent_id}" in message
        assert baseline[:8] in message
        assert first[:8] in message
        assert second[:8] in message
        assert "card C part one" in message
        assert "card C part two" in message

    @pytest.mark.asyncio
    async def test_unknown_baseline_falls_back_to_the_branch(
        self, session: _Session
    ) -> None:
        """A baseline git cannot resolve must not drop the agent's work."""
        # Arrange
        _commit(session.worktree, "c.txt", "C\n", "card C")

        # Act — 40 hex digits that are not a commit in this repo.
        result = await _merge_agent_branch_to_main(
            session.agent_id,
            "card-c",
            session.state,
            baseline_commit="0" * 40,
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "c.txt").exists()

    @pytest.mark.asyncio
    async def test_no_branch_means_no_merge(self, session: _Session) -> None:
        """An agent with no session branch still returns None (no-op)."""
        result = await _merge_agent_branch_to_main(
            "agent_without_branch", "card-c", session.state, baseline_commit=None
        )
        assert result is None


class TestLandingTheFootprint:
    """What lands is the files the task changed, not a replay of commits.

    These are the cases the first implementation got wrong (Codex review
    on PR #790): it built a merge base out of the baseline plus whatever
    of main the agent had integrated, and when those two snapshots
    conflicted with each other the merge failed on a resolution the agent
    had already made — and failed the same way on every retry.
    """

    @pytest.mark.asyncio
    async def test_a_resolution_made_after_merging_main_lands(
        self, session: _Session
    ) -> None:
        """The agent resolved it; Marcus must not re-litigate it.

        Task A lands. Another agent then edits the same lines on main.
        The session merges main for task B and resolves that overlap.
        Task B must land, and ``main`` must end up with the resolution.
        """
        # Arrange — task A, landed.
        baseline_a = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "shared.txt", "one\nA edit\nthree\n", "task A")
        landed_a = await _merge_agent_branch_to_main(
            session.agent_id, "card-a", session.state, baseline_commit=baseline_a
        )
        assert landed_a is not None and landed_a["success"] is True

        # Another agent edits the same line on main.
        _commit(session.repo, "shared.txt", "one\nother agent\nthree\n", "elsewhere")

        # Task B: the session merges main, resolves, and does its own work.
        baseline_b = _git(session.worktree, "rev-parse", "HEAD")
        subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            capture_output=True,
        )
        (session.worktree / "shared.txt").write_text("one\nresolved both\nthree\n")
        _git(session.worktree, "add", "-A")
        subprocess.run(
            ["git", "commit", "--no-edit"], cwd=session.worktree, capture_output=True
        )
        _commit(session.worktree, "b.txt", "B\n", "task B work")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-b", session.state, baseline_commit=baseline_b
        )

        # Assert
        assert result is not None, "the landing returned nothing"
        assert result["success"] is True, result
        assert (
            session.repo / "shared.txt"
        ).read_text() == "one\nresolved both\nthree\n"
        assert (session.repo / "b.txt").exists()

    @pytest.mark.asyncio
    async def test_a_binary_file_lands(self, session: _Session) -> None:
        """An image in the footprint transfers.

        A plain text diff emits only "Binary files differ", which cannot
        be applied, so the patch is generated with ``--binary``.
        """
        # Arrange — a binary file, and main moved so the three-way path runs.
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        blob = bytes(range(256)) * 4
        (session.worktree / "logo.png").write_bytes(blob)
        _git(session.worktree, "add", "-A")
        _git(session.worktree, "commit", "-m", "task with a binary asset")
        _commit(session.repo, "elsewhere.txt", "x\n", "main moved elsewhere")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "logo.png").read_bytes() == blob

    @pytest.mark.asyncio
    async def test_a_deletion_lands(self, session: _Session) -> None:
        """A file the task removed is removed on main too."""
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _git(session.worktree, "rm", "-q", "README.md")
        _git(session.worktree, "commit", "-m", "task removes the readme")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert not (session.repo / "README.md").exists()

    @pytest.mark.asyncio
    async def test_refused_work_in_the_same_file_rides_along(
        self, session: _Session
    ) -> None:
        """The one case the footprint cannot separate, pinned deliberately.

        When a refused task and this task changed the **same file**, the
        two are inseparable in that file's content: there is no version of
        the file that has this task's work without the earlier change.
        Marcus lands it rather than guessing, and names the residual in
        ADR-0012 D2. A refused task's changes to *other* files still stay
        out, which is what the surrounding tests cover.
        """
        # Arrange
        _commit(session.worktree, "app.py", "refused change\n", "refused task")
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(
            session.worktree,
            "app.py",
            "refused change\nand this task\n",
            "this task, same file",
        )

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (
            session.repo / "app.py"
        ).read_text() == "refused change\nand this task\n"

    @pytest.mark.asyncio
    async def test_a_concurrent_edit_to_another_line_is_kept(
        self, session: _Session
    ) -> None:
        """A three-way landing must not clobber someone else's work."""
        # Arrange — both sides change different lines of the same file.
        _commit(session.repo, "poem.txt", "one\ntwo\nthree\n", "seed the file")
        subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            check=True,
            capture_output=True,
        )
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "poem.txt", "one\ntwo\nTHREE\n", "task edits line 3")
        _commit(session.repo, "poem.txt", "ONE\ntwo\nthree\n", "main edits line 1")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "poem.txt").read_text() == "ONE\ntwo\nTHREE\n"


class TestFoundInReviewOfPR790:
    """Four defects the second Codex pass on PR #790 reproduced."""

    @pytest.mark.asyncio
    async def test_a_conflict_does_not_delete_unrelated_untracked_files(
        self, session: _Session
    ) -> None:
        """Rollback must not reach past the task's own files.

        The rollback ran a repository-wide ``git clean -fd``, so a
        conflicting landing deleted untracked files that had nothing to do
        with the task, while the refusal said main was left unchanged.
        """
        # Arrange — an untracked file someone keeps in the repo, and a
        # task whose change conflicts with main.
        keepsake = session.repo / "notes.txt"
        keepsake.write_text("an operator's untracked notes\n")
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "README.md", "session edit\n", "card C")
        _commit(session.repo, "README.md", "main edit\n", "main moved on")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["error"] == "merge_conflict"
        assert keepsake.exists(), "rollback deleted an unrelated untracked file"
        assert keepsake.read_text() == "an operator's untracked notes\n"

    @pytest.mark.asyncio
    async def test_a_rename_lands_as_a_rename(self, session: _Session) -> None:
        """Both ends of a rename are in the footprint.

        Git's rename detection names only the destination, so the source
        stayed on main and the task landed as two files.
        """
        # Arrange
        _commit(session.worktree, "old.py", "print('x')\n", "seed the module")
        landed = await _merge_agent_branch_to_main(
            session.agent_id,
            "card-a",
            session.state,
            baseline_commit=_git(session.worktree, "rev-parse", "HEAD~1"),
        )
        assert landed is not None and landed["success"] is True
        assert (session.repo / "old.py").exists()

        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _git(session.worktree, "mv", "old.py", "new.py")
        _git(session.worktree, "commit", "-m", "rename the module")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-b", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "new.py").exists()
        assert not (session.repo / "old.py").exists(), "the rename source survived"

    @pytest.mark.asyncio
    async def test_a_deliberate_revert_to_baseline_content_lands(
        self, session: _Session
    ) -> None:
        """A task can decide a file should go back to how it was.

        The agent integrates main, then reverts a file main had changed.
        ``baseline..tip`` is empty for that file, so an endpoint diff saw
        nothing to do and main kept the content the task had rejected.
        """
        # Arrange — main changes a file after the task's baseline.
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.repo, "README.md", "main's new wording\n", "main rewords")
        subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            check=True,
            capture_output=True,
        )
        # The agent decides the old wording was right.
        _commit(session.worktree, "README.md", "base\n", "revert to the old wording")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "README.md").read_text() == "base\n"

    def test_merging_main_alone_does_not_satisfy_the_commit_gate(
        self, session: _Session
    ) -> None:
        """An agent must write something of its own.

        The gate counted every commit between the baseline and the branch
        tip, so an agent that merged main as its contract asks and then
        committed nothing passed it on another session's work.
        """
        # Arrange — main moves, the agent merges it and does nothing else.
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.repo, "elsewhere.txt", "x\n", "another session landed work")
        subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            check=True,
            capture_output=True,
        )

        # Act / Assert
        assert (
            _verify_agent_has_commits(
                session.agent_id, str(session.repo), baseline_commit=baseline
            )
            is False
        )

    def test_the_gate_still_passes_on_the_agents_own_commit(
        self, session: _Session
    ) -> None:
        """The exclusion must not swallow genuine work done after a merge."""
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.repo, "elsewhere.txt", "x\n", "another session landed work")
        subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            check=True,
            capture_output=True,
        )
        _commit(session.worktree, "mine.txt", "mine\n", "the task's own work")

        # Act / Assert
        assert (
            _verify_agent_has_commits(
                session.agent_id, str(session.repo), baseline_commit=baseline
            )
            is True
        )


class TestFoundInReviewOfPR1041:
    """Untracked files at the task's own paths survive a refused landing."""

    @pytest.mark.asyncio
    async def test_a_refused_landing_keeps_an_untracked_file_at_the_tasks_path(
        self, session: _Session
    ) -> None:
        """Codex P1, second pass on PR #1041: the task's own paths too.

        Main moved on, so the landing is three-way. The main checkout holds
        an untracked ``output.json`` and the task adds one. The apply
        refuses the collision and the reply says main was left unchanged,
        but the rollback's ``git clean`` over the task's paths deleted the
        file that was there before the landing began.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.repo, "other.txt", "main moved on\n", "main moved on")
        keepsake = session.repo / "output.json"
        keepsake.write_text('{"operator": "kept"}\n')
        _commit(session.worktree, "output.json", '{"agent": "task"}\n', "card C")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is False
        assert keepsake.read_text() == '{"operator": "kept"}\n'

    @pytest.mark.asyncio
    async def test_a_failed_commit_restores_an_untracked_file_it_overwrote(
        self, session: _Session
    ) -> None:
        """A landing that wrote over an untracked file puts it back on failure.

        The agent has integrated main, so its files are copied over as they
        stand, replacing the untracked ``output.json`` in the main checkout.
        The landing commit then fails (a hook refuses it) and the rollback's
        hard reset removes the staged file. The untracked original, bytes
        and mode, must be back where it was.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "output.json", '{"agent": "task"}\n', "card C")
        keepsake = session.repo / "output.json"
        keepsake.write_text('{"operator": "kept"}\n')
        keepsake.chmod(0o640)
        hook = session.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is False
        assert (keepsake.read_text(), keepsake.stat().st_mode & 0o777) == (
            '{"operator": "kept"}\n',
            0o640,
        )

    @pytest.mark.asyncio
    async def test_a_refused_landing_keeps_an_untracked_symlink(
        self, session: _Session
    ) -> None:
        """An untracked symbolic link at the task's path comes back as a link."""
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.repo, "other.txt", "main moved on\n", "main moved on")
        link = session.repo / "output.json"
        link.symlink_to("README.md")
        _commit(session.worktree, "output.json", '{"agent": "task"}\n', "card C")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is False
        assert link.is_symlink() and os.readlink(link) == "README.md"

    @pytest.mark.asyncio
    async def test_unreadable_untracked_files_refuse_before_writing(
        self, session: _Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """If git cannot list them, nothing lands rather than risk one."""
        # Arrange
        import src.marcus_mcp.tools.task as task_module

        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "output.json", '{"agent": "task"}\n', "card C")
        main_before = _git(session.repo, "rev-parse", "main")
        monkeypatch.setattr(task_module, "_snapshot_untracked", lambda *_: None)

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None
        assert (
            result["success"],
            result["detail"],
            _git(session.repo, "rev-parse", "main"),
        ) == (
            False,
            "untracked files unreadable",
            main_before,
        )

    @pytest.mark.asyncio
    async def test_an_unreadable_untracked_file_refuses_the_landing(
        self, session: _Session
    ) -> None:
        """Codex P1 on PR #1043: a file Marcus cannot read fails closed.

        ``git ls-files`` lists a mode-000 untracked file, but reading it
        raises. That exception used to escape to a handler that treats a
        failed merge as no merge at all, so the card closed with nothing
        landed. It must be an explicit refusal with main untouched.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "output.json", '{"agent": "task"}\n', "card C")
        keepsake = session.repo / "output.json"
        keepsake.write_text('{"operator": "kept"}\n')
        keepsake.chmod(0o000)
        main_before = _git(session.repo, "rev-parse", "main")

        # Act
        try:
            result = await _merge_agent_branch_to_main(
                session.agent_id, "card-c", session.state, baseline_commit=baseline
            )
        finally:
            keepsake.chmod(0o644)

        # Assert
        assert result is not None
        assert (
            result["success"],
            result["detail"],
            _git(session.repo, "rev-parse", "main"),
            keepsake.read_text(),
        ) == (
            False,
            "untracked files unreadable",
            main_before,
            '{"operator": "kept"}\n',
        )

    def test_a_restore_that_fails_on_one_file_still_restores_the_rest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A rollback never raises out of the restore; the rest come back.

        An exception here would also reach the fail-open handler and close
        the card with nothing landed, so a file that cannot be written is
        logged and the other files are still put back.
        """
        # Arrange
        import src.marcus_mcp.tools.task as task_module

        real_open = open

        def refuse_one(path, *args, **kwargs):  # type: ignore[no-untyped-def]
            if str(path).endswith("a.txt"):
                raise PermissionError("denied")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", refuse_one)
        snapshot = {
            "a.txt": ("file", (b"a\n", 0o644)),
            "b.txt": ("file", (b"b\n", 0o644)),
        }

        # Act
        task_module._restore_untracked(tmp_path, snapshot)

        # Assert
        assert (tmp_path / "b.txt").read_bytes() == b"b\n"

    @pytest.mark.asyncio
    async def test_an_untracked_file_in_the_way_of_a_tasks_path_comes_back(
        self, session: _Session
    ) -> None:
        """Codex P1, third pass on PR #1041: a file where a directory must go.

        The main checkout holds an untracked file ``output``; the task adds
        ``output/report.json``. Copying the task's files replaces the file
        with a directory, the landing commit then fails, and the rollback
        must put the file ``output`` back, since only the footprint's own
        paths were recorded before.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        (session.worktree / "output").mkdir()
        _commit(session.worktree, "output/report.json", "{}\n", "card C")
        blocker = session.repo / "output"
        blocker.write_text("an operator's file\n")
        hook = session.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is False
        assert blocker.is_file() and blocker.read_text() == "an operator's file\n"

    @pytest.mark.asyncio
    async def test_an_untracked_file_in_the_way_survives_a_three_way_refusal(
        self, session: _Session
    ) -> None:
        """The same collision when main moved on and the apply is three-way."""
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.repo, "other.txt", "main moved on\n", "main moved on")
        (session.worktree / "output").mkdir()
        _commit(session.worktree, "output/report.json", "{}\n", "card C")
        blocker = session.repo / "output"
        blocker.write_text("an operator's file\n")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is False
        assert blocker.is_file() and blocker.read_text() == "an operator's file\n"


class TestTheDeletionSweepIsNarrow:
    """Absence from the tip is not by itself a deletion (Codex P1, #790)."""

    @pytest.mark.asyncio
    async def test_a_concurrent_addition_is_not_deleted(
        self, session: _Session
    ) -> None:
        """A path the task created and removed is not the task deleting it.

        The agent adds a scratch file and removes it inside its own
        range, so the path is in the footprint and absent from the tip.
        Another session independently adds that same path to main. The
        sweep must leave their file alone.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "scratch.txt", "mine\n", "add a scratch file")
        _git(session.worktree, "rm", "-q", "scratch.txt")
        _git(session.worktree, "commit", "-m", "and remove it again")
        _commit(session.worktree, "real.txt", "work\n", "the actual work")
        # Another session's file at the same path, on main.
        _commit(session.repo, "scratch.txt", "theirs\n", "another session added it")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert (session.repo / "real.txt").exists()
        assert (session.repo / "scratch.txt").exists(), "deleted a concurrent add"
        assert (session.repo / "scratch.txt").read_text() == "theirs\n"

    @pytest.mark.asyncio
    async def test_a_deletion_the_target_has_since_changed_is_left_alone(
        self, session: _Session
    ) -> None:
        """A delete-versus-edit is a judgement call, not a sweep.

        The task deletes a file it started with, and main edits that same
        file meanwhile. Removing it would discard the edit silently.
        """
        # Arrange — a file both sides start from.
        _commit(session.worktree, "doc.md", "original\n", "seed the doc")
        landed = await _merge_agent_branch_to_main(
            session.agent_id,
            "card-a",
            session.state,
            baseline_commit=_git(session.worktree, "rev-parse", "HEAD~1"),
        )
        assert landed is not None and landed["success"] is True

        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _git(session.worktree, "rm", "-q", "doc.md")
        _git(session.worktree, "commit", "-m", "the task removes the doc")
        _commit(session.repo, "doc.md", "main's edit\n", "main edits the doc")

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-b", session.state, baseline_commit=baseline
        )

        # Assert — main's edit survives.
        assert result is not None and result["success"] is True
        assert (session.repo / "doc.md").exists()
        assert (session.repo / "doc.md").read_text() == "main's edit\n"


class TestRangeMergeFailureModes:
    """The replay has to fail safely, not loudly or silently."""

    def test_identical_content_is_not_an_error(self, session: _Session) -> None:
        """A card whose change is already on main lands as a no-op.

        Two sessions can arrive at byte-identical content. The merge
        leaves main alone and still reports the card as merged, because
        the card's work is present.
        """
        # Arrange — main and the session write the same file content.
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "same.txt", "same\n", "card C")
        _commit(session.repo, "same.txt", "same\n", "another session landed it")
        main_before = _git(session.repo, "rev-parse", "main")
        card_commits = _git(
            session.repo,
            "rev-list",
            "--reverse",
            f"marcus/{session.agent_id}",
            "--not",
            baseline,
            "main",
        ).split()

        # Act
        result = _merge_card_range(
            repo=session.repo,
            branch=f"marcus/{session.agent_id}",
            agent_id=session.agent_id,
            task_id="card-c",
            baseline_commit=baseline,
            card_commits=card_commits,
            pre_merge_sha=main_before,
        )

        # Assert
        assert result["success"] is True
        assert result["net_change"] is False
        assert _git(session.repo, "rev-parse", "main") == main_before
        assert _git(session.repo, "status", "--porcelain") == ""

    def test_a_git_level_failure_never_widens_the_merge(
        self, session: _Session
    ) -> None:
        """When git cannot do the range merge, nothing is merged at all.

        Falling back to a whole-branch merge here would reintroduce the
        defect issue #730 exists to close, so the card fails instead and
        says it needs an operator.
        """
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "c.txt", "C\n", "card C")
        main_before = _git(session.repo, "rev-parse", "main")
        card_commits = _git(
            session.repo,
            "rev-list",
            "--reverse",
            f"marcus/{session.agent_id}",
            "--not",
            baseline,
            "main",
        ).split()

        # Act — a base sha that is not an object in this repository.
        result = _merge_card_range(
            repo=session.repo,
            branch=f"marcus/{session.agent_id}",
            agent_id=session.agent_id,
            task_id="card-c",
            baseline_commit="0" * 40,
            card_commits=card_commits,
            pre_merge_sha=main_before,
        )

        # Assert
        assert result["success"] is False
        assert result["error"] == "range_merge_failed"
        assert "operator" in result["message"]
        assert _git(session.repo, "rev-parse", "main") == main_before
        assert not (session.repo / "c.txt").exists()


class TestBaselineCapture:
    """The baseline must come from the session worktree, not from main."""

    def test_baseline_is_the_session_branch_tip(self, session: _Session) -> None:
        """Capture reads HEAD in the worktree holding the agent's branch.

        Main's HEAD moves whenever another session merges, so reading it
        would hand the merge a baseline that is not on the agent's branch.
        """
        # Arrange
        _commit(session.worktree, "earlier.txt", "x\n", "earlier card")
        _commit(session.repo, "unrelated.txt", "y\n", "another session merged")
        branch_tip = _git(session.worktree, "rev-parse", "HEAD")
        assignment = _assignment("card-c", session.agent_id)

        # Act
        _capture_baseline_commit(
            assignment, str(session.repo), agent_id=session.agent_id
        )

        # Assert
        assert assignment.baseline_commit == branch_tip
        assert assignment.baseline_commit != _git(session.repo, "rev-parse", "main")

    def test_baseline_falls_back_to_the_repo_head(self, session: _Session) -> None:
        """With no worktree for the agent, the repo HEAD is the baseline."""
        # Arrange
        assignment = _assignment("card-c", "agent_without_worktree")

        # Act
        _capture_baseline_commit(
            assignment, str(session.repo), agent_id="agent_without_worktree"
        )

        # Assert
        assert assignment.baseline_commit == _git(session.repo, "rev-parse", "HEAD")

    def test_worktree_lookup_finds_the_branch(self, session: _Session) -> None:
        """``_worktree_path_for_branch`` resolves a checked-out branch."""
        found = _worktree_path_for_branch(
            str(session.repo), f"marcus/{session.agent_id}"
        )
        assert found is not None
        assert Path(found).resolve() == session.worktree.resolve()

    def test_worktree_lookup_misses_unknown_branch(self, session: _Session) -> None:
        """An unknown branch resolves to None rather than raising."""
        assert _worktree_path_for_branch(str(session.repo), "marcus/nobody") is None


class TestCheckpointProfile:
    """ADR-0012 D8: the checkpoint duty is measured, never gated."""

    @pytest.mark.asyncio
    async def test_landing_reports_the_longest_gap_between_checkpoints(
        self, session: _Session
    ) -> None:
        """The merge result carries how well the duty was kept.

        D4's pattern: a gate on self-reported virtue invites compliance
        theatre, so the figure is stamped rather than enforced.
        """
        # Arrange — three commits, 10 then 35 minutes apart.
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        base_time = 1762000000
        for index, (name, offset) in enumerate(
            [("a.txt", 0), ("b.txt", 10 * 60), ("c.txt", 45 * 60)]
        ):
            (session.worktree / name).write_text(f"{index}\n")
            _git(session.worktree, "add", "-A")
            stamp = f"{base_time + offset} +0000"
            subprocess.run(
                ["git", "commit", "-m", f"checkpoint {index}"],
                cwd=session.worktree,
                check=True,
                capture_output=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_DATE": stamp,
                    "GIT_COMMITTER_DATE": stamp,
                },
            )

        # Act
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        # Assert
        assert result is not None and result["success"] is True
        assert result["checkpoint_commits"] == 3
        assert result["max_checkpoint_gap_minutes"] == 35.0

    @pytest.mark.asyncio
    async def test_a_single_commit_has_no_gap_to_report(
        self, session: _Session
    ) -> None:
        """One checkpoint means no interval exists, which is not zero."""
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "c.txt", "C\n", "the only checkpoint")

        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", session.state, baseline_commit=baseline
        )

        assert result is not None and result["success"] is True
        assert result["checkpoint_commits"] == 1
        assert result["max_checkpoint_gap_minutes"] is None


class TestBaselineSurvivesTheAssignmentRelease:
    """The retry after a conflict must not widen the merge (Codex P1, #790)."""

    @pytest.mark.asyncio
    async def test_conflict_retry_still_merges_only_the_card(
        self, session: _Session, tmp_path: Path
    ) -> None:
        """A resolved conflict re-reported later lands the card, not the branch.

        A completion releases the assignment **before** it merges, so by the
        time the agent fixes the conflict and reports again, the in-memory
        assignment and its persisted row are both gone. If the baseline went
        with them, the retry would merge the whole branch and carry a
        refused card into main — the exact defect #730 closes.
        """
        # Arrange — a real persistence store, and a refused card already on
        # the session branch.
        from src.core.assignment_persistence import AssignmentPersistence

        persistence = AssignmentPersistence(storage_dir=tmp_path / "assignments")
        _commit(session.worktree, "refused.txt", "refused\n", "card B (refused)")
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        await persistence.save_assignment(
            session.agent_id,
            "card-c",
            {"name": "card c", "baseline_commit": baseline},
        )
        await persistence.record_task_baseline("card-c", session.agent_id, baseline)

        # The card's work, which conflicts with main.
        _commit(session.worktree, "README.md", "session edit\n", "card C")
        _commit(session.repo, "README.md", "main edit\n", "main moved on")
        state = _make_state(session.repo)
        state.agent_tasks = {}
        state.assignment_persistence = persistence

        found = await _baseline_commit_for_task(state, session.agent_id, "card-c")
        assert found == baseline
        first = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", state, baseline_commit=found
        )
        assert first is not None and first["error"] == "merge_conflict"

        # The completion released the assignment before merging.
        await persistence.remove_assignment(session.agent_id)

        # The agent resolves the conflict the way the failure message says.
        subprocess.run(
            ["git", "merge", "main", "--no-edit"],
            cwd=session.worktree,
            capture_output=True,
        )
        (session.worktree / "README.md").write_text("resolved\n")
        _git(session.worktree, "add", "-A")
        _git(session.worktree, "commit", "--no-edit")

        # Act — the retry, with no assignment row left anywhere.
        assert await persistence.get_assignment(session.agent_id) is None
        retry_baseline = await _baseline_commit_for_task(
            state, session.agent_id, "card-c"
        )
        result = await _merge_agent_branch_to_main(
            session.agent_id, "card-c", state, baseline_commit=retry_baseline
        )

        # Assert
        assert retry_baseline == baseline, "the baseline did not survive release"
        assert result is not None and result["success"] is True
        assert (session.repo / "README.md").read_text() == "resolved\n"
        assert not (
            session.repo / "refused.txt"
        ).exists(), "a refused card rode into main on the conflict retry"


class TestCommitGateScoping:
    """The commit gate must ask about the card, not about the branch."""

    def test_gate_fires_when_the_card_added_no_commits(self, session: _Session) -> None:
        """A session that wrote nothing for this card fails the gate.

        Without the baseline the branch is ahead of main from an earlier
        card, so the gate passed every later card for free — the vacuity
        the PRE-3 gate-1 inventory found.
        """
        # Arrange — an earlier card's commit is on the branch, unmerged.
        _commit(session.worktree, "earlier.txt", "x\n", "earlier card")
        baseline = _git(session.worktree, "rev-parse", "HEAD")

        # Act
        scoped = _verify_agent_has_commits(
            session.agent_id, str(session.repo), baseline_commit=baseline
        )
        unscoped = _verify_agent_has_commits(session.agent_id, str(session.repo))

        # Assert
        assert scoped is False
        assert unscoped is True, "documents the pre-#730 vacuity"

    def test_gate_passes_when_the_card_has_commits(self, session: _Session) -> None:
        """Commits after the baseline satisfy the gate."""
        # Arrange
        baseline = _git(session.worktree, "rev-parse", "HEAD")
        _commit(session.worktree, "c.txt", "C\n", "card C")

        # Act / Assert
        assert (
            _verify_agent_has_commits(
                session.agent_id, str(session.repo), baseline_commit=baseline
            )
            is True
        )

    def test_gate_falls_back_when_the_baseline_is_unknown(
        self, session: _Session
    ) -> None:
        """An unresolvable baseline reverts to the branch-level check."""
        # Arrange
        _commit(session.worktree, "c.txt", "C\n", "card C")

        # Act / Assert
        assert (
            _verify_agent_has_commits(
                session.agent_id, str(session.repo), baseline_commit="0" * 40
            )
            is True
        )

    def test_gate_skips_when_there_is_no_branch(self, session: _Session) -> None:
        """No session branch means the check cannot apply."""
        assert (
            _verify_agent_has_commits("agent_without_branch", str(session.repo)) is None
        )
