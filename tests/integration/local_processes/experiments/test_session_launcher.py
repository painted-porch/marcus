"""
The tests from ``tests/unit/experiments/test_session_launcher.py`` that
start real processes (``git``, ``bash``, a shell). A unit test may not start
one, so they live here, where the pull-request job ``Internal Integration
Tests`` runs them (#1020).

Tests for the session launcher (epic #706 Milestone A, launcher design piece 1).

The launcher starts N persistent worker sessions and gets out of the way:
it creates the project itself over MCP, gives each session a worktree at
``worktrees/<agent_id>`` (the path shape Cato reads), runs the harness one
chore at a time until the worker leaves the drained marker, never restarts
a dead worker, waits for all of them to go home, and tears tmux down.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import Mock, patch

import pytest
from runners.session_launcher import (
    RETRY_MARKER,
    SessionLauncher,
    build_session_script,
    plan_sessions,
)

pytestmark = [pytest.mark.integration, pytest.mark.internal]


TEMPLATE = (
    Path(__file__).resolve().parents[3]
    / "dev-tools"
    / "experiments"
    / "templates"
    / "session_prompt.md"
)


def _agents(n: int) -> List[Dict[str, Any]]:
    return [
        {
            "id": f"agent_unicorn_{i}",
            "name": f"Unicorn {i}",
            "role": "full-stack",
            "skills": ["python"],
            "subagents": 2,
        }
        for i in range(1, n + 1)
    ]


def _config(tmp_path: Path, agents: int = 2) -> SimpleNamespace:
    experiment = tmp_path / "exp"
    (experiment / "implementation").mkdir(parents=True)
    (experiment / "prompts").mkdir()
    spec = experiment / "project_spec.md"
    spec.write_text("Build a tiny app that prints 2.")
    return SimpleNamespace(
        project_name="tiny",
        project_spec_file=spec,
        project_options={"provider": "sqlite", "complexity": "prototype"},
        agents=_agents(agents),
        experiment_dir=experiment,
        implementation_dir=experiment / "implementation",
        prompts_dir=experiment / "prompts",
        project_info_file=experiment / "project_info.json",
    )


def _host(tmp_path: Path) -> Mock:
    host = Mock()
    host.harness = "claude"
    host.harness_impl = Mock(
        binary="claude", needs_pretrust_directory=False, workflow_files=("CLAUDE.md",)
    )
    host.harness_impl.install_hint = Mock(return_value=[])
    host.marcus_mcp_url = "http://127.0.0.1:4298/mcp"
    host.tmux_session = "marcus_tiny"
    host.build_mcp_register_snippet = Mock(return_value="register-snippet")
    host.build_agent_command = Mock(return_value="claude --print < prompt")
    counter = {"n": 0}

    def _window(script: Path, title: str) -> str:
        counter["n"] += 1
        return f"%{counter['n']}"

    host.start_window = Mock(side_effect=_window)
    return host


def _git(repo: Path, *args: str) -> str:
    import subprocess as sp

    return sp.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def _repo_with_main(tmp_path: Path) -> Path:
    """A real implementation repo with one commit on main."""
    import subprocess as sp

    repo = tmp_path / "implementation"
    repo.mkdir()
    sp.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    sp.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    sp.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "README.md").write_text("scaffold\n")
    sp.run(["git", "add", "-A"], cwd=repo, check=True)
    sp.run(["git", "commit", "-q", "-m", "scaffold"], cwd=repo, check=True)
    return repo


def _session_script(
    tmp_path: Path,
    repo: Path,
    chore_command: str,
    max_chores: int = 5,
    **overrides: Any,
) -> tuple[Path, Path]:
    """Write a session script around ``chore_command``; return (script, workspace)."""
    import subprocess as sp

    agent = plan_sessions(_agents(1), 1)[0]
    workspace = tmp_path / "worktrees" / "agent_unicorn_1"
    workspace.parent.mkdir(exist_ok=True)
    sp.run(
        ["git", "worktree", "add", str(workspace), "-b", "marcus/agent_unicorn_1"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    info = tmp_path / "project_info.json"
    info.write_text('{"project_id": "p1"}')
    script = build_session_script(
        agent=agent,
        workspace=workspace,
        branch="marcus/agent_unicorn_1",
        repo=repo,
        project_info_file=info,
        marcus_mcp_url="http://127.0.0.1:1/mcp",
        register_snippet="true",
        chore_command=chore_command,
        max_chores=max_chores,
        # The production waits are not what these tests check (#1020).
        reap_grace_seconds=0,
        chore_gap_seconds=0,
        **overrides,
    )
    path = tmp_path / "session.sh"
    path.write_text(script)
    path.chmod(0o755)
    return path, workspace


def _process_is_gone(pid: int) -> bool:
    """True when ``pid`` no longer runs: absent, or a zombie nobody reaped.

    In containers whose PID 1 does not reap orphans, a terminated child
    stays a zombie, so ``os.kill(pid, 0)`` keeps succeeding although
    cleanup stopped it (Codex P2 on PR #784). A zombie counts as gone.
    """
    import psutil

    try:
        proc = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return True
    try:
        return proc.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


class TestGitSetup:
    """Worktrees need a commit to branch from; the launcher guarantees one."""

    def _launcher(self, tmp_path: Path) -> SessionLauncher:
        return SessionLauncher(
            _config(tmp_path),
            TEMPLATE.parent,
            sessions=1,
            host=_host(tmp_path),
            mcp_factory=lambda t: Mock(),
            sleep=lambda s: None,
        )

    def test_init_git_commits_when_init_left_an_unborn_head(
        self, tmp_path: Path
    ) -> None:
        """--init ran git init with no commit; worktree add would fail with 'not a valid object name'."""
        import subprocess as sp

        launcher = self._launcher(tmp_path)
        repo = launcher.config.implementation_dir
        sp.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        assert (
            sp.run(
                ["git", "rev-parse", "--verify", "HEAD"], cwd=repo, capture_output=True
            ).returncode
            != 0
        )

        with patch.dict(
            "os.environ",
            {
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@t",
            },
        ):
            launcher.init_git()

        assert (
            sp.run(
                ["git", "rev-parse", "--verify", "HEAD"], cwd=repo, capture_output=True
            ).returncode
            == 0
        )

    def test_init_git_leaves_an_existing_history_alone(self, tmp_path: Path) -> None:
        """A repo with commits is not touched."""
        import subprocess as sp

        launcher = self._launcher(tmp_path)
        repo = launcher.config.implementation_dir
        sp.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        sp.run(
            [
                "git",
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=t",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "first",
            ],
            cwd=repo,
            check=True,
        )
        before = sp.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True
        ).stdout

        launcher.init_git()

        after = sp.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True
        ).stdout
        assert before == after

    def test_commit_scaffold_puts_created_files_on_main(self, tmp_path: Path) -> None:
        """What create_project wrote is committed so the first worktree starts from it."""
        import subprocess as sp

        launcher = self._launcher(tmp_path)
        repo = launcher.config.implementation_dir
        sp.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        sp.run(
            [
                "git",
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=t",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "first",
            ],
            cwd=repo,
            check=True,
        )
        (repo / "docs").mkdir()
        (repo / "docs" / "design.md").write_text("design")

        with patch.dict(
            "os.environ",
            {
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@t",
            },
        ):
            launcher.commit_scaffold()
            launcher.commit_scaffold()  # nothing new: must not raise

        tracked = sp.run(
            ["git", "ls-files"], cwd=repo, capture_output=True, text=True
        ).stdout.split()
        assert "docs/design.md" in tracked


class TestSessionScriptRunsForReal:
    """The generated bash, run against a real repo with a stub harness."""

    def test_the_session_keeps_its_branch_across_chores_and_pulls_main(
        self, tmp_path: Path
    ) -> None:
        """ADR-0012 D1 end to end, with a real repo and a stub harness.

        Chore 1 commits on the session branch and hands off, and meanwhile
        another session lands work on main. Chore 2 must run on the same
        branch, with chore 1's commit still in its history and its files
        exactly what main holds: chore 1's card has not passed its check yet,
        so its files are not there (#969). Teardown then removes the worktree
        and keeps the branch.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  echo work > chore1.txt && git add -A && git commit -q -m "chore 1"
  git rev-parse --abbrev-ref HEAD > {tmp_path}/branch1
  git log --oneline | wc -l | tr -d ' ' > {tmp_path}/depth1
  # another session lands work on main while this chore runs
  cd {repo} && echo landed > landed.txt && git add -A \
      && git commit -q -m "another session landed"
  cd - >/dev/null
  touch .marcus_chore_done
else
  git rev-parse --abbrev-ref HEAD > {tmp_path}/branch2
  git log --oneline | wc -l | tr -d ' ' > {tmp_path}/depth2
  ls chore1.txt >/dev/null 2>&1 \
      && echo present > {tmp_path}/own || echo gone > {tmp_path}/own
  git log --format=%s > {tmp_path}/log2
  ls landed.txt >/dev/null 2>&1 \
      && echo pulled > {tmp_path}/landed || echo missing > {tmp_path}/landed
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        branch = "marcus/agent_unicorn_1"
        assert (tmp_path / "branch1").read_text().strip() == branch
        assert (tmp_path / "branch2").read_text().strip() == branch
        # The session's own earlier commit is still in the history: one
        # branch, one session, many chores. Its files are not: main lacks them.
        assert "chore 1" in (tmp_path / "log2").read_text().splitlines()
        assert (tmp_path / "own").read_text().strip() == "gone"
        # And the new card starts from what other sessions landed.
        assert (tmp_path / "landed").read_text().strip() == "pulled"
        depth1 = int((tmp_path / "depth1").read_text().strip())
        depth2 = int((tmp_path / "depth2").read_text().strip())
        assert depth1 == 2
        assert depth2 > depth1
        # teardown: the worktree is gone, the branch remains for recovery
        assert not workspace.exists()
        assert "worktrees/agent_unicorn_1" not in _git(repo, "worktree", "list")
        assert branch in _git(repo, "branch", "--list")

    def test_a_new_card_starts_without_the_sessions_rejected_work(
        self, tmp_path: Path
    ) -> None:
        """A rejected attempt stays off the next card's tree, and main wins (#969).

        Chore 1 closes a card whose check rejects it, and another session's
        fix of the same file reaches main. The first session's branch still
        holds the broken attempt, so merging main into it conflicts, for
        every card it takes from then on; and a file only the attempt wrote
        would be tested with the next card's work. In the verification
        rehearsal that session stopped working. The next card must start on
        exactly what main holds, with the attempt kept in the history.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  echo "broken" > shared.txt && echo "extra" > only_in_attempt.txt \
      && git add -A && git commit -q -m "attempt 1"
  cd {repo} && echo "fixed" > shared.txt && git add -A \
      && git commit -q -m "another session's fix"
  cd - >/dev/null
  touch .marcus_chore_done
else
  git diff --stat main > {tmp_path}/diff2
  git status --porcelain -- ':!project_info.json' > {tmp_path}/status2
  cat shared.txt > {tmp_path}/shared2
  ls project_info.json > {tmp_path}/scaffold2
  git log --format=%s > {tmp_path}/log2
  git merge main --no-edit > {tmp_path}/merge2 2>&1
  echo $? > {tmp_path}/merge_rc2
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        assert {
            "differs from main": (tmp_path / "diff2").read_text().strip(),
            "uncommitted": (tmp_path / "status2").read_text().strip(),
            "shared.txt": (tmp_path / "shared2").read_text().strip(),
            "project info": (tmp_path / "scaffold2").read_text().strip(),
            "attempt in history": "attempt 1" in (tmp_path / "log2").read_text(),
            "merging main": (tmp_path / "merge_rc2").read_text().strip(),
        } == {
            "differs from main": "",
            "uncommitted": "",
            "shared.txt": "fixed",
            "project info": "project_info.json",
            "attempt in history": True,
            "merging main": "0",
        }

    def test_a_conflicting_pull_after_a_wait_leaves_the_tree_clean(
        self, tmp_path: Path
    ) -> None:
        """A pull of main that conflicts is aborted, not left half-merged.

        After a wait the script cannot be sure no card is held, so it only
        merges main. The mechanical path never resolves (ADR-0012 D2): the
        next chore must start on a clean tree with no conflict markers, and
        the agent merges main itself as its contract says.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  echo "session version" > shared.txt && git add shared.txt \
      && git commit -q -m "chore 1 writes shared"
  cd {repo} && echo "main version" > shared.txt && git add -A \
      && git commit -q -m "another session wrote shared"
  cd - >/dev/null
  echo 1 > {RETRY_MARKER}
else
  git status --porcelain -uno > {tmp_path}/status2
  cat shared.txt > {tmp_path}/shared2
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        assert "left for the agent" in result.stdout
        # No conflict markers, no unmerged paths: the agent decides.
        assert (tmp_path / "status2").read_text().strip() == ""
        assert (tmp_path / "shared2").read_text().strip() == "session version"

    def test_leftovers_do_not_enter_the_next_cards_commit_range(
        self, tmp_path: Path
    ) -> None:
        """Run the generated bash: junk left by chore 1 is gone in chore 2.

        Codex reproduced the opposite with a stub that leaves an untracked
        file before writing the chore-done marker, so this test drives the
        same shape.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  echo work > committed.txt && git add -A && git commit -q -m "chore 1 commits"
  echo junk > leftover.txt          # untracked
  echo dirty >> committed.txt       # uncommitted edit
  touch .marcus_chore_done
else
  ls leftover.txt >/dev/null 2>&1 \
      && echo present > {tmp_path}/leftover || echo gone > {tmp_path}/leftover
  git status --porcelain -- ':!project_info.json' > {tmp_path}/dirty2
  ls project_info.json >/dev/null 2>&1 \
      && echo present > {tmp_path}/scaffold || echo gone > {tmp_path}/scaffold
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, _ = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        assert (tmp_path / "leftover").read_text().strip() == "gone"
        assert (tmp_path / "dirty2").read_text().strip() == ""
        # The worktree still has the run's project_info.json.
        assert (tmp_path / "scaffold").read_text().strip() == "present"
        assert "uncommitted files kept at refs/marcus/leftover/" in result.stdout

    def test_each_card_starts_on_a_named_commit_of_its_own(
        self, tmp_path: Path
    ) -> None:
        """The verifier measures a card's work from its recorded start (#971).

        Chore 1 starts on main itself. Chore 2 waits for a card, so chore 3
        looks again and is not a new start. Chore 3 closes a card with an
        empty commit, whose files are main's: the start after it must still be
        another commit, or the empty commit would look like no work at all.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
git rev-parse HEAD > {tmp_path}/head$n
case $n in
  1) echo one > one.txt; git add one.txt; git commit -q -m one
     touch .marcus_chore_done;;
  2) echo 1 > {RETRY_MARKER};;
  3) git commit -q --allow-empty -m "nothing to change"
     git rev-parse HEAD > {tmp_path}/empty; touch .marcus_chore_done;;
  *) touch .marcus_session_done;;
esac
""")
        stub.chmod(0o755)
        script, _ = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        root = "refs/marcus/start/marcus/agent_unicorn_1/"
        starts = dict(
            line.split(" ")
            for line in _git(
                repo, "for-each-ref", "--format=%(refname) %(objectname)", root
            ).splitlines()
        )
        heads = {n: (tmp_path / f"head{n}").read_text().strip() for n in (1, 2, 4)}
        assert starts == {f"{root}{n}": sha for n, sha in heads.items()}
        assert heads[1] == _git(repo, "rev-parse", "main")
        assert heads[4] != (tmp_path / "empty").read_text().strip()

    def test_files_left_uncommitted_are_kept_before_they_are_cleared(
        self, tmp_path: Path
    ) -> None:
        """A builder that forgot to commit has not lost its work (#970).

        The kernel used to refuse such a close while the builder still had
        its files. It is accepted now, so the script keeps them, edits and new
        files alike, where whoever redoes the card can bring them back.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  echo edited > README.md
  mkdir -p src && echo new > src/new.txt
  touch .marcus_chore_done
elif [ "$n" = "2" ]; then
  touch .marcus_chore_done          # leaves nothing of its own
else
  git cherry-pick refs/marcus/leftover/agent_unicorn_1/1 > {tmp_path}/picked 2>&1
  cat README.md src/new.txt > {tmp_path}/back
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, _ = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        kept = _git(repo, "for-each-ref", "--format=%(refname)", "refs/marcus/leftover")
        names = _git(
            repo,
            "show",
            "--name-only",
            "--format=",
            "refs/marcus/leftover/agent_unicorn_1/1",
        )
        assert (
            kept.split(),
            sorted(names.split()),
            (tmp_path / "back").read_text().split(),
        ) == (
            ["refs/marcus/leftover/agent_unicorn_1/1"],
            ["README.md", "src/new.txt"],
            ["edited", "new"],
        )

    @pytest.mark.parametrize(
        ("leaves", "expected"),
        [
            pytest.param(
                "echo staged > README.md; git add README.md;"
                " git show HEAD:README.md > README.md",
                {"1-staged": {"README.md": "staged"}},
                id="staged, then the file put back",
            ),
            pytest.param(
                "echo staged > README.md; git add README.md; echo later > README.md",
                {
                    "1": {"README.md": "later"},
                    "1-staged": {"README.md": "staged"},
                },
                id="staged, then changed again",
            ),
            pytest.param(
                "echo '*.out' > \"$(git rev-parse --git-common-dir)/info/exclude\";"
                " echo built > app.out; git add -f app.out",
                {"1": {"app.out": "built"}},
                id="an ignored file staged by force",
            ),
            pytest.param(
                "git add -A; echo more > new.txt",
                {"1": {"new.txt": "more"}},
                id="the launcher's own files staged",
            ),
            pytest.param("git add -A", {}, id="only the launcher's own files staged"),
        ],
    )
    def test_staged_work_is_kept_too(
        self, tmp_path: Path, leaves: str, expected: Dict[str, Dict[str, str]]
    ) -> None:
        """What was staged can differ from the files on disk (Codex P2s on #1161)."""
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  {leaves}
  touch .marcus_chore_done
else
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, _ = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        root = "refs/marcus/leftover/agent_unicorn_1/"
        kept = {
            ref[len(root) :]: {
                name: _git(repo, "show", f"{ref}:{name}")
                for name in _git(
                    repo, "diff", "--name-only", f"{ref}^", ref
                ).splitlines()
            }
            for ref in _git(
                repo, "for-each-ref", "--format=%(refname)", root
            ).splitlines()
        }
        assert kept == expected

    def test_a_merge_left_in_conflict_is_kept_as_its_files_stand(
        self, tmp_path: Path
    ) -> None:
        """A conflict stages no single version; the half-settled file is saved."""
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        counter = tmp_path / "count"
        counter.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
if [ "$n" = "1" ]; then
  echo mine > README.md && git commit -qam mine
  echo theirs > {repo}/README.md && git -C {repo} commit -qam theirs
  git merge main >/dev/null 2>&1
  echo "half settled" >> README.md
  touch .marcus_chore_done
else
  cat README.md > {tmp_path}/next
  touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, _ = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        root = "refs/marcus/leftover/agent_unicorn_1/"
        assert (
            result.returncode,
            _git(repo, "for-each-ref", "--format=%(refname)", root).split(),
            "half settled" in _git(repo, "show", f"{root}1:README.md"),
            (tmp_path / "next").read_text(),
        ) == (0, [f"{root}1"], True, "theirs\n")

    def test_files_that_cannot_be_kept_are_not_cleared(self, tmp_path: Path) -> None:
        """The session stops with its worktree in place (Codex P2 on #1161).

        A git filter that must succeed and does not is enough to make git
        refuse the file, and clearing it then would delete the only copy.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        _git(repo, "config", "filter.broken.clean", "false")
        _git(repo, "config", "filter.broken.required", "true")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
echo started >> {tmp_path}/chores
echo "*.dat filter=broken" > .gitattributes
echo precious > work.dat
touch .marcus_chore_done
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert (
            (workspace / "work.dat").read_text(),
            (tmp_path / "chores").read_text().split(),
            result.returncode,
            "could not be kept" in result.stdout,
        ) == ("precious\n", ["started"], 1, True)

    def test_a_killed_session_leaves_no_worktree_behind(self, tmp_path: Path) -> None:
        """Kill the session mid-chore: the trap stops the chore's whole process
        tree, removes the worktree, and keeps the branch (Codex P2 on PR #784:
        signalling only the harness PID left its children running in a
        directory that was then deleted from under them)."""
        import os
        import signal
        import subprocess as sp
        import time

        repo = _repo_with_main(tmp_path)
        grandchild_pid = tmp_path / "grandchild.pid"
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
sleep 60 &
echo $! > {grandchild_pid}
wait
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        proc = sp.Popen(
            ["bash", str(script)], stdout=sp.PIPE, stderr=sp.PIPE, text=True
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not grandchild_pid.exists():
            time.sleep(0.1)
        time.sleep(0.2)
        sleeper = int(grandchild_pid.read_text().strip())
        os.kill(proc.pid, signal.SIGTERM)
        out, _ = proc.communicate(timeout=20)

        assert "worktree removed" in out
        assert not workspace.exists()
        assert "marcus/agent_unicorn_1" in _git(repo, "branch", "--list")
        # the harness's own child (a test runner, a dev server) is gone too
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not _process_is_gone(sleeper):
            time.sleep(0.1)
        assert _process_is_gone(sleeper)

    def test_children_a_harness_left_behind_die_when_the_chore_ends(
        self, tmp_path: Path
    ) -> None:
        """A harness that exits normally but leaves a dev server running must not
        outlive its chore: the chore's process group is reaped before the next
        chore or the teardown (second Codex P2 on PR #784)."""
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        pidfile = tmp_path / "orphan.pid"
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
sleep 60 &
echo $! > {pidfile}
touch .marcus_session_done
exit 0
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        orphan = int(pidfile.read_text().strip())
        assert _process_is_gone(orphan)
        assert not workspace.exists()


class TestTheCostStepRunsForReal:
    """The loop's cost step, run in real bash around a stub harness (#1120)."""

    def test_each_chore_is_snapshotted_reported_and_never_stopped_by_cost(
        self, tmp_path: Path
    ) -> None:
        """Two chores, a cost command that fails every time, and a clean exit.

        The stub harness prints a result to ``$CHORE_RESULT`` the way a real
        chore does. The stub cost command records how it was called and then
        fails, which must not stop the session. The results are kept in the
        run's folder, outside the worktree, and survive its teardown.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        cost_dir = tmp_path / "session-costs" / "agent_unicorn_1"
        calls = tmp_path / "cost-calls"
        cost_stub = tmp_path / "cost.sh"
        cost_stub.write_text(f"""#!/bin/bash
echo "$@" >> {calls}
exit 3
""")
        cost_stub.chmod(0o755)
        counter = tmp_path / "count"
        counter.write_text("0")
        chore_stub = tmp_path / "stub.sh"
        chore_stub.write_text(f"""#!/bin/bash
n=$(cat {counter}); n=$((n+1)); echo $n > {counter}
echo "{{\\"type\\": \\"result\\", \\"chore\\": $n}}"
if [ "$n" = "1" ]; then touch .marcus_chore_done; else touch .marcus_session_done; fi
""")
        chore_stub.chmod(0o755)
        script, workspace = _session_script(
            tmp_path,
            repo,
            f'bash {chore_stub} > "$CHORE_RESULT"',
            cost_command=f"bash {cost_stub}",
            cost_dir=cost_dir,
            cost_provider="anthropic",
        )

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        assert counter.read_text().strip() == "2"
        kinds = [line.split()[0] for line in calls.read_text().splitlines()]
        assert kinds == ["snapshot", "report", "snapshot", "report"]
        reports = [
            line for line in calls.read_text().splitlines() if line.startswith("report")
        ]
        assert f"--result {cost_dir}/chore-1.json" in reports[0]
        assert f"--result {cost_dir}/chore-2.json" in reports[1]
        assert "--agent agent_unicorn_1" in reports[0]
        assert "--url http://127.0.0.1:1/mcp" in reports[0]
        assert "--provider anthropic" in reports[0]
        # Each chore's result is kept, outside the worktree, after teardown.
        assert not workspace.exists()
        assert '"chore": 1' in (cost_dir / "chore-1.json").read_text()
        assert '"chore": 2' in (cost_dir / "chore-2.json").read_text()


class TestRetryWaitLivesInTheScript:
    """The retry wait is the harness's job: a model's shell may refuse ``sleep``."""

    def test_script_waits_the_marker_seconds_between_chores(
        self, tmp_path: Path
    ) -> None:
        """Run the real script: chore 1 leaves a 2-second marker, chore 2 ends the session.

        The gap between the two chores must be at least the marker's value,
        and the marker must be consumed.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        count = tmp_path / "count"
        count.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {count}); n=$((n+1)); echo $n > {count}
date +%s.%N >> {tmp_path}/times
if [ "$n" = "1" ]; then echo 2 > {RETRY_MARKER}; else touch .marcus_session_done; fi
""")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 0, result.stderr
        t1, t2 = [float(x) for x in (tmp_path / "times").read_text().split()[:2]]
        assert t2 - t1 >= 2.0
        assert "waiting 2s before the next chore" in result.stdout
        assert not (workspace / RETRY_MARKER).exists() or not workspace.exists()

    def test_a_chore_after_a_wait_starts_on_what_landed_meanwhile(
        self, tmp_path: Path
    ) -> None:
        """A session that waited for a card pulls main before its next chore (#1151).

        A waiting chore holds no card, but the script said "resuming the held
        task" and skipped the pull, so the next card began on a stale tree. In
        the verification rehearsal a card redone that way could never land.
        Uncommitted files are kept, since a worker might still hold a card.
        """
        import subprocess as sp

        repo = _repo_with_main(tmp_path)
        count = tmp_path / "count"
        count.write_text("0")
        stub = tmp_path / "stub.sh"
        stub.write_text(f"""#!/bin/bash
n=$(cat {count}); n=$((n+1)); echo $n > {count}
if [ "$n" = "1" ]; then
    echo draft > uncommitted.txt
    echo landed > {repo}/landed.txt
    git -C {repo} add landed.txt
    git -C {repo} -c user.name=t -c user.email=t@x commit -q -m "another session's card"
    echo 1 > {RETRY_MARKER}
else
    ls > {tmp_path}/seen
    touch .marcus_session_done
fi
""")
        stub.chmod(0o755)
        script, _ = _session_script(tmp_path, repo, f"bash {stub}")

        result = sp.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60
        )

        seen = (tmp_path / "seen").read_text().split()
        assert (
            "landed.txt" in seen,
            "uncommitted.txt" in seen,
            "resuming the held task" in result.stdout,
        ) == (True, True, False)

    def test_a_kill_during_the_retry_wait_is_handled_at_once(
        self, tmp_path: Path
    ) -> None:
        """SIGTERM mid-wait ends the session promptly (Codex P2 on PR #784).

        The stub leaves a 60-second retry marker; the session is killed while
        it waits. A foreground sleep would defer the trap for the full minute.
        """
        import os
        import signal
        import subprocess as sp
        import time

        repo = _repo_with_main(tmp_path)
        stub = tmp_path / "stub.sh"
        stub.write_text(f"#!/bin/bash\necho 60 > {RETRY_MARKER}\n")
        stub.chmod(0o755)
        script, workspace = _session_script(tmp_path, repo, f"bash {stub}")

        proc = sp.Popen(
            ["bash", str(script)], stdout=sp.PIPE, stderr=sp.PIPE, text=True
        )
        # read until the waiting line appears (bounded)
        deadline = time.monotonic() + 15
        seen = ""
        assert proc.stdout is not None
        while time.monotonic() < deadline and "waiting 60s" not in seen:
            seen += proc.stdout.readline()
        assert "waiting 60s" in seen
        started = time.monotonic()
        os.kill(proc.pid, signal.SIGTERM)
        proc.communicate(timeout=20)
        assert time.monotonic() - started < 10
        assert not workspace.exists()


class TestADescriptionIsPlanned:
    """Marcus takes cards; marcus-software's planner makes them (issue #992)."""

    @pytest.fixture
    def launcher(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
        """A launcher whose config lists no cards, and the planner's stand-in.

        ``answer`` says what the stand-in prints, and it notes how it was
        called.
        """
        config = _config(tmp_path)
        config.project_options = {"complexity": "prototype"}
        settings = tmp_path / "marcus.json"
        settings.write_text("{}")
        monkeypatch.setenv("MARCUS_CONFIG", str(settings))
        made = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=1,
            host=_host(tmp_path),
            mcp_factory=lambda timeout: pytest.fail("Marcus was asked itself"),
        )

        def answer(text: str, wait: float = 0) -> None:
            stand_in = tmp_path / "python"
            stand_in.write_text(
                f"#!{sys.executable}\nimport json, sys, time\n"
                f"json.dump(sys.argv[1:], open({str(tmp_path / 'argv')!r}, 'w'))\n"
                f"print('thinking', file=sys.stderr)\ntime.sleep({wait})\n"
                f"print({text!r})\n"
            )
            stand_in.chmod(0o755)
            made.verification = dict(made.verification, python=str(stand_in))

        made.answer = answer  # type: ignore[attr-defined]
        made.argv = lambda: json.loads((tmp_path / "argv").read_text())  # type: ignore[attr-defined]
        return made

    def test_the_planner_gets_what_marcus_used_to(self, launcher: Any) -> None:
        """The options, the description, the server and the model's settings."""
        launcher.answer('{"success": true, "project_id": "p1", "tasks_created": 4}')

        assert launcher.create_project() is True

        argv = launcher.argv()
        given = dict(zip(argv[2:-1:2], argv[3:-1:2]))
        options = json.loads(Path(given["--options"][1:]).read_text())
        assert argv[:2] == ["-m", "marcus_software.planner"]
        assert (given["--url"], given["--name"]) == (
            "http://127.0.0.1:4298/mcp",
            "tiny",
        )
        assert given["--project-root"] == str(launcher.config.implementation_dir)
        assert given["--config"].endswith("marcus.json")
        assert "prints 2" in Path(argv[-1][1:]).read_text()
        assert options["complexity"] == "prototype" and options["verification_cards"]
        assert launcher.project_info["tasks_created"] == 4

    def test_its_log_is_kept_and_its_warnings_are_said(self, launcher: Any) -> None:
        """Planning takes minutes, and an operator wants to see it go on."""
        launcher.answer(
            '{"success": true, "project_id": "p1", "warnings": ["No design"]}'
        )

        launcher.create_project()

        logs = launcher.config.experiment_dir / "logs"
        assert "thinking" in (logs / "planner.log").read_text()
        assert "No design" in (logs / "runner.log").read_text()

    @pytest.mark.parametrize(
        ("answer", "said"),
        [
            ('{"success": false, "error": "too vague"}', "too vague"),
            (
                '{"success": false, "error": "x", "cost": [{"input_tokens": 7}]}',
                "1 times by then, 7 tokens",
            ),
            ("Traceback", "gave no answer"),
        ],
    )
    def test_a_failure_says_why(self, launcher: Any, answer: str, said: str) -> None:
        """And what it cost, since there is no project to charge it to."""
        launcher.answer(answer)

        assert launcher.create_project() is False
        assert said in launcher.runner_log.read_text()

    def test_it_is_stopped_after_the_configs_timeout(self, launcher: Any) -> None:
        """``timeouts.project_creation``, as before."""
        launcher.answer("{}", wait=5)
        launcher.config.get_timeout = lambda key, default: 1

        assert launcher.create_project() is False
        assert "stopped after 1 seconds" in launcher.runner_log.read_text()
