"""
Unit tests for the session launcher (epic #706 Milestone A, launcher design piece 1).

The launcher starts N persistent worker sessions and gets out of the way:
it creates the project itself over MCP, gives each session a worktree at
``worktrees/<agent_id>`` (the path shape Cato reads), runs the harness one
chore at a time until the worker leaves the drained marker, never restarts
a dead worker, waits for all of them to go home, and tears tmux down.

The tests in this module that start real processes live in
``tests/integration/local_processes/experiments/test_session_launcher.py``
(#1020).
"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import Mock, patch

import pytest
from runners.session_launcher import (
    CHORE_DONE_MARKER,
    DEFAULT_SESSION_ROLE,
    RETRY_MARKER,
    SESSION_DONE_MARKER,
    SessionLauncher,
    build_create_project_options,
    build_session_script,
    names_in_project,
    plan_sessions,
    render_session_prompt,
)

pytestmark = pytest.mark.unit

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


class TestPlanSessions:
    """Identities come from config first, then are generated."""

    def test_uses_config_agents_in_order_without_subagents(self) -> None:
        """The first N config agents are used as written; subagents are dropped."""
        planned = plan_sessions(_agents(3), 2)
        assert [p["id"] for p in planned] == ["agent_unicorn_1", "agent_unicorn_2"]
        assert all("subagents" not in p for p in planned)

    def test_pads_with_generated_sessions(self) -> None:
        """Fewer config agents than sessions: the rest are session_<i>."""
        planned = plan_sessions(_agents(1), 3)
        assert [p["id"] for p in planned] == [
            "agent_unicorn_1",
            "session_2",
            "session_3",
        ]
        assert planned[2]["role"] == DEFAULT_SESSION_ROLE
        assert planned[2]["skills"]

    def test_empty_config_still_plans(self) -> None:
        """No agents in config at all is fine."""
        assert [p["id"] for p in plan_sessions([], 2)] == ["session_1", "session_2"]

    def test_two_runs_on_one_server_share_no_agent(self) -> None:
        """Every config calls its first agent the same (#1227)."""
        runs = [
            names_in_project(plan_sessions(_agents(2), 2), project)
            for project in ("3f2a9c1b77aa", "81d0e4aa12bb")
        ]

        assert [[agent["id"] for agent in run] for run in runs] == [
            ["agent_unicorn_1-3f2a9c1b", "agent_unicorn_2-3f2a9c1b"],
            ["agent_unicorn_1-81d0e4aa", "agent_unicorn_2-81d0e4aa"],
        ]
        assert runs[0][0]["name"] == runs[1][0]["name"]

    def test_zero_sessions_is_an_error(self) -> None:
        """A run needs at least one worker."""
        with pytest.raises(ValueError):
            plan_sessions(_agents(1), 0)


class TestCreateProjectOptions:
    """The launcher owns project_root and the info-file path."""

    def test_sets_root_and_info_path_and_keeps_provider(self, tmp_path: Path) -> None:
        """project_root is the implementation dir; config options pass through."""
        options = build_create_project_options(
            {"provider": "sqlite", "complexity": "prototype"},
            tmp_path / "implementation",
            tmp_path / "project_info.json",
        )
        assert options["project_root"] == str(tmp_path / "implementation")
        assert options["project_info_path"] == str(tmp_path / "project_info.json")
        assert options["complexity"] == "prototype"
        assert options["provider"] == "sqlite"

    def test_defaults_provider_to_sqlite(self, tmp_path: Path) -> None:
        """No provider in config means sqlite."""
        assert (
            build_create_project_options({}, tmp_path, tmp_path / "i.json")["provider"]
            == "sqlite"
        )

    def test_labels_the_run_path_as_marcus(self, tmp_path: Path) -> None:
        """The cost store's runs.path says this run came from the launcher."""
        options = build_create_project_options({}, tmp_path, tmp_path / "i.json")
        assert options["path"] == "marcus"

    def test_keeps_an_explicit_run_path(self, tmp_path: Path) -> None:
        """A config that names its own entry point (posidonius) is not overridden."""
        options = build_create_project_options(
            {"path": "posidonius"}, tmp_path, tmp_path / "i.json"
        )
        assert options["path"] == "posidonius"


class TestSessionPrompt:
    """The contract a worker is handed on every chore."""

    def test_prompt_carries_identity_and_the_session_rules(
        self, tmp_path: Path
    ) -> None:
        """Identity, one chore per invocation, drained marker, idempotent register."""
        agent = plan_sessions(_agents(1), 1)[0]
        prompt = render_session_prompt(
            agent, tmp_path / "wt", "marcus/agent_unicorn_1", TEMPLATE.read_text()
        )

        assert "agent_unicorn_1" in prompt and "Unicorn 1" in prompt
        assert str(tmp_path / "wt") in prompt
        assert "ONE CHORE" in prompt
        assert "register_agent" in prompt
        assert "BOARD_DRAINED" in prompt
        assert SESSION_DONE_MARKER in prompt
        assert "retry_after_seconds" in prompt
        assert CHORE_DONE_MARKER in prompt
        assert "ALREADY have a task" in prompt
        # The header points at the contract instead of restating it.
        assert "CLAUDE.md" in prompt
        assert "ADVISORY" not in prompt

    def test_prompt_never_asks_the_worker_to_loop_or_self_declare_completion(
        self, tmp_path: Path
    ) -> None:
        """The loop is outside the worker; only BOARD_DRAINED ends the session."""
        agent = plan_sessions([], 1)[0]
        text = " ".join(
            render_session_prompt(
                agent, tmp_path, "marcus/session_1", TEMPLATE.read_text()
            )
            .lower()
            .split()
        )
        assert "do not loop inside this invocation" in text
        assert "only board_drained ends your session" in text
        assert "total_tasks == completed" not in text


class TestSessionScript:
    """The shell loop around single-shot harness invocations."""

    def _script(self, tmp_path: Path, **overrides: Any) -> str:
        agent = plan_sessions(_agents(1), 1)[0]
        kwargs: Dict[str, Any] = dict(
            agent=agent,
            workspace=tmp_path / "worktrees" / "agent_unicorn_1",
            branch="marcus/agent_unicorn_1",
            repo=tmp_path / "implementation",
            project_info_file=tmp_path / "project_info.json",
            marcus_mcp_url="http://127.0.0.1:4298/mcp",
            register_snippet="claude mcp add --transport http marcus $MARCUS_MCP_URL || true",
            chore_command="claude --add-dir /x --dangerously-skip-permissions --print < /p.txt",
            max_chores=7,
        )
        kwargs.update(overrides)
        return build_session_script(**kwargs)

    def test_script_keeps_the_worktree_path_shape(self, tmp_path: Path) -> None:
        """Cato reads worktrees/<agent_id>; the script works in exactly that directory."""
        script = self._script(tmp_path)
        assert f'WORKSPACE="{tmp_path / "worktrees" / "agent_unicorn_1"}"' in script
        assert 'cd "$WORKSPACE" || exit 1' in script

    def test_script_loops_one_chore_at_a_time_until_the_marker(
        self, tmp_path: Path
    ) -> None:
        """Each iteration syncs main, runs the harness once, then checks the marker."""
        script = self._script(tmp_path)
        assert "while true; do" in script
        assert "git merge main --no-edit" in script
        assert "--print" in script
        assert (
            f"if [ -f {tmp_path / 'worktrees' / 'agent_unicorn_1' / SESSION_DONE_MARKER} ]"
            in script
        )
        assert "board drained, going home" in script

    def test_script_has_a_chore_cap_and_no_restart_logic(self, tmp_path: Path) -> None:
        """A misbehaving prompt stops at the cap; nothing resurrects a dead worker."""
        script = self._script(tmp_path, max_chores=7)
        assert "-ge 7" in script
        assert "relaunch" not in script.lower()

    def test_the_workspace_belongs_to_the_session_not_the_chore(
        self, tmp_path: Path
    ) -> None:
        """ADR-0012 D1: one worktree and branch for the session's whole life.

        Nothing in the loop removes or re-creates the workspace, so the
        worktree count equals the session count. This is only safe because
        Marcus merges one card's commit range rather than the whole branch
        (#730).
        """
        script = self._script(tmp_path)
        loop = script[script.index("chore=0") :]
        assert "fresh_workspace" not in script
        assert "git worktree add" not in loop
        assert 'git branch -D "$BRANCH"' not in script

    def test_script_starts_from_main_before_a_new_card_only(
        self, tmp_path: Path
    ) -> None:
        """A new card starts from landed work; a held task resumes untouched.

        Taking main under a half-finished card is the agent's decision, so
        the script does it only when the previous chore ended holding no
        task (the chore-done marker) or on the session's first chore.
        """
        script = self._script(tmp_path)
        wt = tmp_path / "worktrees" / "agent_unicorn_1"
        gate = f"if [ -f {wt / CHORE_DONE_MARKER} ] || [ $chore -eq 1 ]; then"
        assert gate in script
        assert "start_from_main() {" in script
        # The marker is consumed, or every later chore would read as new.
        gate_at = script.index(gate)
        chore_at = script.index("claude --add-dir /x")
        body = script[gate_at:chore_at]
        assert f"rm -f {wt / CHORE_DONE_MARKER}" in body
        assert body.count("start_from_main") == 1
        assert "resuming the held task" in body
        assert f"rm -f {wt / SESSION_DONE_MARKER} {wt / CHORE_DONE_MARKER}" in script

    def test_a_new_card_starts_from_a_clean_tree(self, tmp_path: Path) -> None:
        """Leftovers from a previous chore must not enter the next card.

        The workspace outlives the chore now, and a worker that hands a
        task back with a blocker is not asked to commit or clean up. Those
        leftovers would be committed into the next card's range and land
        on main with it (Codex P1 on PR #791).
        """
        script = self._script(tmp_path)
        wt = tmp_path / "worktrees" / "agent_unicorn_1"
        gate = f"if [ -f {wt / CHORE_DONE_MARKER} ] || [ $chore -eq 1 ]; then"
        assert "clean_tree() {" in script
        clean = script[
            script.index("clean_tree() {") : script.index("start_from_main() {")
        ]
        start = script[
            script.index("start_from_main() {") : script.index("pull_main() {")
        ]
        assert "git reset -q --hard" in clean
        assert "git clean -qfd" in clean
        assert "project_info.json" in start, "the scaffold copy is restored"
        body = script[script.index(gate) : script.index("claude --add-dir /x")]
        assert body.index("clean_tree") < body.index("start_from_main")

    def test_a_conflicting_pull_of_main_is_aborted_for_the_agent(
        self, tmp_path: Path
    ) -> None:
        """The mechanical path never resolves (ADR-0012 D2).

        After a wait a card might still be held, so pulling main can conflict.
        The script aborts and says so; the agent merges main itself and
        resolves deliberately, as its contract says.
        """
        script = self._script(tmp_path)
        pull = script[
            script.index("pull_main() {") : script.index(
                'cd "$WORKSPACE" || exit 1\nrm -f'
            )
        ]
        assert "git merge main --no-edit" in pull
        assert "git merge --abort" in pull
        assert "left for the agent" in pull

    def test_script_tears_its_worktree_down_on_exit_and_signals(
        self, tmp_path: Path
    ) -> None:
        """#628: the harness owns teardown; the branch is kept for recovery."""
        script = self._script(tmp_path)
        assert "trap cleanup EXIT" in script
        assert "trap on_signal HUP TERM INT" in script
        cleanup = script[script.index("cleanup() {") : script.index("on_signal() {")]
        assert 'git worktree remove --force "$WORKSPACE"' in cleanup
        assert "git branch -D" not in cleanup
        # every chore's process group is reaped, not only on a kill
        assert "reap_chore() {" in script
        assert script.count("    reap_chore\n") >= 2

    def test_script_waits_default_to_one_second_reap_and_two_second_gap(
        self, tmp_path: Path
    ) -> None:
        """A real session keeps its waits: 1 s grace before SIGKILL, 2 s between chores."""
        # Arrange / Act
        script = self._script(tmp_path)

        # Assert
        reap = script[script.index("reap_chore() {") : script.index("cleanup() {")]
        assert "    sleep 1\n" in reap and "    pause 2\n" in script

    def test_script_waits_are_rendered_from_parameters(self, tmp_path: Path) -> None:
        """Both waits come from the builder's parameters (#1020), so a test can pass 0."""
        # Arrange / Act
        script = self._script(tmp_path, reap_grace_seconds=0, chore_gap_seconds=0)

        # Assert
        reap = script[script.index("reap_chore() {") : script.index("cleanup() {")]
        assert "    sleep 0\n" in reap and "    pause 0\n" in script

    @pytest.mark.parametrize("name", ["reap_grace_seconds", "chore_gap_seconds"])
    def test_script_refuses_a_negative_wait(self, tmp_path: Path, name: str) -> None:
        """A negative wait is a programming error, not a shorter wait."""
        with pytest.raises(ValueError, match=name):
            self._script(tmp_path, **{name: -1})

    def test_script_sets_git_identity_and_clears_a_stale_marker(
        self, tmp_path: Path
    ) -> None:
        """Commits are attributed to the session; a marker from a previous run is removed first."""
        script = self._script(tmp_path)
        assert 'GIT_AUTHOR_EMAIL="agent_unicorn_1@marcus.ai"' in script
        assert (
            f"rm -f {tmp_path / 'worktrees' / 'agent_unicorn_1' / SESSION_DONE_MARKER}"
            in script
        )


class TestSessionScriptReportsCost:
    """The loop hands each chore's totals to the cost ledger (issue #1120)."""

    COST = (
        "PYTHONPATH=/x/dev-tools/experiments /usr/bin/python3 -m runners.session_cost"
    )

    def _script(self, tmp_path: Path, **overrides: Any) -> str:
        agent = plan_sessions(_agents(1), 1)[0]
        kwargs: Dict[str, Any] = dict(
            agent=agent,
            workspace=tmp_path / "worktrees" / "agent_unicorn_1",
            branch="marcus/agent_unicorn_1",
            repo=tmp_path / "implementation",
            project_info_file=tmp_path / "project_info.json",
            marcus_mcp_url="http://127.0.0.1:4298/mcp",
            register_snippet="true",
            chore_command='claude --print --output-format json < /p.txt > "$CHORE_RESULT"',
            max_chores=7,
            cost_command=self.COST,
            cost_dir=tmp_path / "session-costs" / "agent_unicorn_1",
            cost_provider="anthropic",
        )
        kwargs.update(overrides)
        return build_session_script(**kwargs)

    def test_each_chore_gets_its_own_result_file_outside_the_worktree(
        self, tmp_path: Path
    ) -> None:
        """A result inside the worktree could be committed into the project."""
        script = self._script(tmp_path)
        cost_dir = tmp_path / "session-costs" / "agent_unicorn_1"

        assert f'mkdir -p "{cost_dir}"' in script
        assert f'CHORE_RESULT="{cost_dir}/chore-$chore.json"' in script
        assert "worktrees" not in str(cost_dir)

    def test_the_board_is_read_before_the_chore_and_the_totals_sent_after(
        self, tmp_path: Path
    ) -> None:
        """snapshot, then the harness, then report."""
        script = self._script(tmp_path)

        snapshot = script.index(f"{self.COST} snapshot")
        chore = script.index(
            'claude --print --output-format json < /p.txt > "$CHORE_RESULT" &'
        )
        report = script.index(f"{self.COST} report")
        assert snapshot < chore < script.index("reap_chore\n    echo") < report

    def test_both_calls_name_the_agent_the_project_and_the_server(
        self, tmp_path: Path
    ) -> None:
        """The reporter reads the project id from the run's project_info file."""
        script = self._script(tmp_path)
        state = tmp_path / "session-costs" / "agent_unicorn_1" / "before.json"
        shared = (
            f"--agent agent_unicorn_1 --project-info {tmp_path / 'project_info.json'}"
            f' --url "$MARCUS_MCP_URL" --state "{state}" --chore "$chore"'
        )

        assert f"{self.COST} snapshot {shared}" in script
        assert (
            f'{self.COST} report {shared} --result "$CHORE_RESULT" --provider anthropic'
            in script
        )

    def test_a_failing_cost_command_never_stops_the_session(
        self, tmp_path: Path
    ) -> None:
        """Both calls are followed by || true."""
        script = self._script(tmp_path)
        lines = [line for line in script.splitlines() if self.COST in line]

        assert len(lines) == 2
        assert all(line.rstrip().endswith("|| true") for line in lines)

    def test_without_a_cost_command_the_script_has_no_cost_step(
        self, tmp_path: Path
    ) -> None:
        """A harness that does not report usage runs the loop as before."""
        script = self._script(
            tmp_path,
            cost_command="",
            cost_dir=None,
            chore_command="codex exec < /p.txt",
        )

        assert "session_cost" not in script and "CHORE_RESULT" not in script
        assert "does not report" in script
        assert "codex exec < /p.txt &" in script

    def test_a_cost_command_without_a_folder_is_an_error(self, tmp_path: Path) -> None:
        """The result has to go somewhere outside the worktree."""
        with pytest.raises(ValueError, match="cost_dir"):
            self._script(tmp_path, cost_dir=None)


def _config(tmp_path: Path, agents: int = 2) -> SimpleNamespace:
    experiment = tmp_path / "exp"
    (experiment / "implementation").mkdir(parents=True)
    (experiment / "prompts").mkdir()
    spec = experiment / "project_spec.md"
    spec.write_text("Build a tiny app that prints 2.")
    return SimpleNamespace(
        project_name="tiny",
        project_spec_file=spec,
        project_options={"provider": "sqlite", "tasks": [{"name": "Print 2"}]},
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


def _mcp(create_result: Any) -> Mock:
    mcp = Mock()
    mcp.connect = Mock(return_value=True)

    def _call(name: str, arguments: Any = None) -> Any:
        if name == "create_project":
            return create_result
        if name == "get_project_status":
            return {"project": {"total_tasks": 3, "completed": 3}}
        return {}

    mcp.call_tool = Mock(side_effect=_call)
    return mcp


class TestLauncherRun:
    """The run: preflight, git, contract files, project, sessions, wait, teardown."""

    def _launcher(
        self, tmp_path: Path, create_result: Any, **kwargs: Any
    ) -> tuple[SessionLauncher, Mock, Mock]:
        config = _config(tmp_path)
        host = _host(tmp_path)
        mcp = _mcp(create_result)
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=kwargs.pop("sessions", 2),
            host=host,
            mcp_factory=lambda timeout: mcp,
            sleep=lambda s: None,
            **kwargs,
        )
        return launcher, host, mcp

    def test_creates_the_project_itself_with_project_root(self, tmp_path: Path) -> None:
        """No creator agent: create_project is called over MCP with the implementation dir as root."""
        launcher, host, mcp = self._launcher(
            tmp_path, {"success": True, "project_id": "p1", "tasks_created": 3}
        )
        host.count_live_panes = Mock(return_value=0)

        with (
            patch(
                "runners.session_launcher.shutil.which", return_value="/usr/bin/claude"
            ),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()

        create_call = next(
            c for c in mcp.call_tool.call_args_list if c.args[0] == "create_project"
        )
        options = create_call.args[1]["options"]
        assert options["project_root"] == str(launcher.config.implementation_dir)
        assert options["project_info_path"] == str(launcher.config.project_info_file)
        assert create_call.args[1]["project_name"] == "tiny"
        assert "prints 2" in create_call.args[1]["description"]
        assert not any(
            c.args[0] == "start_experiment" for c in mcp.call_tool.call_args_list
        )

    def test_writes_project_info_when_marcus_did_not(self, tmp_path: Path) -> None:
        """Workers wait on project_info.json; the launcher guarantees it exists."""
        launcher, host, _ = self._launcher(
            tmp_path,
            {"success": True, "project_id": "p1", "tasks_created": 3},
            wait=False,
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()

        assert launcher.config.project_info_file.exists()
        assert '"project_id": "p1"' in launcher.config.project_info_file.read_text()

    def test_starts_n_sessions_in_their_worktrees(self, tmp_path: Path) -> None:
        """N sessions, each with a worktree at worktrees/<agent_id>, a prompt and a script."""
        launcher, host, _ = self._launcher(
            tmp_path,
            {"success": True, "project_id": "p1", "tasks_created": 3},
            sessions=3,
            wait=False,
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()

        worktrees = [c.args[2] for c in host.create_worktree.call_args_list]
        assert [w.name for w in worktrees] == [
            "agent_unicorn_1-p1",
            "agent_unicorn_2-p1",
            "session_3-p1",
        ]
        assert all(
            w.parent == launcher.config.experiment_dir / "worktrees" for w in worktrees
        )
        assert host.start_window.call_count == 4  # the sessions and the verifier
        assert (launcher.config.prompts_dir / "session_3-p1.sh").exists()
        assert (
            "ONE CHORE"
            in (launcher.config.prompts_dir / "session_3-p1.txt").read_text()
        )
        # chore command is the single-shot form
        assert host.build_agent_command.call_args.kwargs["print_mode"] is True

    def test_instruction_files_carry_the_canonical_contract(
        self, tmp_path: Path
    ) -> None:
        """CLAUDE.md, AGENTS.md and GEMINI.md are the one worker contract.

        The per-chore prompt is only a header that points at these files, so
        what a worker reads in its cwd is exactly ``prompts/Agent_prompt.md``.
        """
        contract = tmp_path / "Agent_prompt.md"
        contract.write_text("WORKER_SYSTEM_PROMPT: |\n  the one contract\n")
        launcher, host, mcp = self._launcher(
            tmp_path,
            {"success": True, "project_id": "p1", "tasks_created": 3},
            contract_path=contract,
        )
        host.count_live_panes = Mock(return_value=0)
        host.harness_impl.workflow_files = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")

        written = launcher.write_instruction_files()

        names = sorted(p.name for p in written)
        assert names == ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]
        for path in written:
            assert path.read_text() == contract.read_text()

    def test_default_contract_is_the_repo_prompt(self, tmp_path: Path) -> None:
        """Without an override the launcher writes prompts/Agent_prompt.md."""
        from runners.session_launcher import CANONICAL_PROMPT

        launcher, _, _ = self._launcher(tmp_path, {"success": True})
        assert launcher.contract_path == CANONICAL_PROMPT
        assert CANONICAL_PROMPT.name == "Agent_prompt.md"
        assert CANONICAL_PROMPT.is_file()

    def test_waits_for_all_sessions_then_tears_down(self, tmp_path: Path) -> None:
        """No restarts: the launcher polls liveness until zero, then kills tmux."""
        launcher, host, _ = self._launcher(
            tmp_path, {"success": True, "project_id": "p1", "tasks_created": 3}
        )
        # Per poll while anyone works: every pane, then the verifier's alone.
        host.count_live_panes = Mock(side_effect=[3, 1, 2, 1, 0])

        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()

        assert host.count_live_panes.call_count == 5
        assert host.start_window.call_count == 3  # N sessions and the verifier
        host.kill_session.assert_called_once()

    def test_epictetus_keeps_tmux_alive(self, tmp_path: Path) -> None:
        """Inspection mode leaves the session for the operator."""
        launcher, host, _ = self._launcher(
            tmp_path,
            {"success": True, "project_id": "p1", "tasks_created": 3},
            epictetus=True,
        )
        host.count_live_panes = Mock(return_value=0)
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()
        host.kill_session.assert_not_called()

    def test_failed_project_creation_starts_no_sessions(self, tmp_path: Path) -> None:
        """A rejected create_project (for example project_root_required) ends the run."""
        launcher, host, _ = self._launcher(
            tmp_path,
            {"success": False, "error": "nope", "error_code": "project_root_required"},
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            assert launcher.run() is False
        host.start_window.assert_not_called()

    def test_preflight_failures_stop_before_any_side_effect(
        self, tmp_path: Path
    ) -> None:
        """No harness binary or no Marcus: nothing is created."""
        launcher, host, mcp = self._launcher(
            tmp_path, {"success": True, "project_id": "p1", "tasks_created": 3}
        )
        with patch("runners.session_launcher.shutil.which", return_value=None):
            assert launcher.run() is False
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=False),
        ):
            assert launcher.run() is False
        mcp.call_tool.assert_not_called()
        host.create_tmux_session.assert_not_called()


class TestRunnerLog:
    """The launcher mirrors its progress lines to ``logs/runner.log``."""

    def test_say_prints_and_appends_to_runner_log(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A progress line reaches both stdout and the log file."""
        launcher = SessionLauncher(
            _config(tmp_path),
            TEMPLATE.parent,
            sessions=1,
            host=_host(tmp_path),
            mcp_factory=lambda t: Mock(),
        )

        launcher.say("hello operator")

        assert "hello operator" in capsys.readouterr().out
        log = Path(launcher.config.experiment_dir) / "logs" / "runner.log"
        assert "hello operator" in log.read_text()

    def test_run_writes_the_log_and_names_it(self, tmp_path: Path) -> None:
        """A full run leaves a runner.log that says how to follow it."""
        config = _config(tmp_path)
        host = _host(tmp_path)
        host.count_live_panes = Mock(return_value=0)
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=1,
            host=host,
            mcp_factory=lambda t: _mcp(
                {"success": True, "project_id": "p1", "tasks_created": 1}
            ),
            sleep=lambda s: None,
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()
        text = (Path(config.experiment_dir) / "logs" / "runner.log").read_text()
        assert "started" in text
        assert "tail -f" in text
        assert "gone home" in text


class TestThePlannerIsNeededForADescription:
    """Not for a config that lists its cards (issue #992)."""

    @pytest.mark.parametrize("cards", [None, [{"name": "a"}]])
    def test_the_planner_has_to_be_there_only_when_it_is_needed(
        self, tmp_path: Path, cards: Any
    ) -> None:
        """Said before anything is made, with how to install it."""
        config = _config(tmp_path)
        config.project_options = {"tasks": cards} if cards else {}
        launcher = SessionLauncher(
            config, TEMPLATE.parent, sessions=1, host=_host(tmp_path)
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0),
            ) as run,
        ):
            assert launcher.preflight() is True

        assert ("marcus_software.planner" in run.call_args.args[0][2]) is (not cards)


class TestCreateProjectTimeout:
    """The MCP timeout for create_project honours the config's timeouts block."""

    def test_uses_config_timeout_when_present(self, tmp_path: Path) -> None:
        """``timeouts.project_creation`` is the client timeout."""
        config = _config(tmp_path)
        config.get_timeout = lambda key, default: (
            1234 if key == "project_creation" else default
        )
        seen: List[float] = []

        def factory(timeout: float) -> Mock:
            seen.append(timeout)
            return _mcp({"success": True, "project_id": "p1", "tasks_created": 1})

        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=1,
            host=_host(tmp_path),
            mcp_factory=factory,
        )
        assert launcher.create_project() is True
        assert seen[0] == 1234.0

    def test_falls_back_to_default_without_get_timeout(self, tmp_path: Path) -> None:
        """A config stand-in without timeouts gets the built-in default."""
        from runners.session_launcher import CREATE_PROJECT_TIMEOUT_SECONDS

        seen: List[float] = []

        def factory(timeout: float) -> Mock:
            seen.append(timeout)
            return _mcp({"success": True, "project_id": "p1", "tasks_created": 1})

        launcher = SessionLauncher(
            _config(tmp_path),
            TEMPLATE.parent,
            sessions=1,
            host=_host(tmp_path),
            mcp_factory=factory,
        )
        assert launcher.create_project() is True
        assert seen[0] == CREATE_PROJECT_TIMEOUT_SECONDS


class TestFinalReport:
    """The launcher judges its own run and passes the verdict on (#982)."""

    PASSED = '{"status": "passed", "card": "vc", "detail": {"verdict": "passed"}}'

    def _run(
        self,
        tmp_path: Path,
        project: Dict[str, Any],
        verifier: str = PASSED,
        earlier: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> tuple[bool, Path, Mock]:
        config = _config(tmp_path)
        host = _host(tmp_path)
        host.count_live_panes = Mock(return_value=0)
        mcp = _mcp({"success": True, "project_id": "p1", "tasks_created": 3})
        replies = {
            "create_project": {
                "success": True,
                "project_id": "p1",
                "tasks_created": 3,
            },
            "get_project_status": {"success": True, "project": project},
            "query_project_history": {
                "success": True,
                "data": [
                    {"task_id": "c", "name": "Build the counter"},
                    {
                        "task_id": "vc",
                        "name": "Verify: Build the counter",
                        "dependencies": ["c"],
                    },
                ],
            },
            "get_task_context": {"success": True, "context": context or {}},
        }
        mcp.call_tool = Mock(side_effect=lambda name, args=None: replies.get(name, {}))
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=1,
            host=host,
            mcp_factory=lambda t: mcp,
            sleep=lambda s: None,
        )
        folder = Path(config.experiment_dir)
        log = folder / "logs" / "verifier.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(earlier)

        def window(script: Path, title: str) -> str:
            """The verifier writes its log once its window is open."""
            if title == "Verifier":
                log.write_text((log.read_text() if log.exists() else "") + verifier)
            return "%1"

        host.start_window = Mock(side_effect=window)
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            return launcher.run(), folder, mcp

    @pytest.mark.parametrize(
        ("project", "verifier", "result"),
        [
            ({"total_tasks": 3, "unfinished_tasks": []}, PASSED, "success"),
            (
                {
                    "total_tasks": 3,
                    "unfinished_tasks": [{"id": "vc", "status": "declined"}],
                },
                PASSED,
                "failed",
            ),
            ({"total_tasks": 3}, PASSED, "unknown"),
            ({"total_tasks": 3, "unfinished_tasks": []}, "", "unknown"),
        ],
        ids=["success", "a check was declined", "no list", "no verdict"],
    )
    def test_only_a_success_is_reported_as_one(
        self, tmp_path: Path, project: Dict[str, Any], verifier: str, result: str
    ) -> None:
        """The run's own answer, its log and ``result.json`` agree."""
        ok, folder, _ = self._run(tmp_path, project, verifier)

        log = (folder / "logs" / "runner.log").read_text()
        kept = json.loads((folder / "result.json").read_text())
        assert (ok, f"RESULT: {result.upper()}" in log, kept["result"]) == (
            result == "success",
            True,
            result,
        )

    def test_an_earlier_runs_verdicts_are_not_its_own(self, tmp_path: Path) -> None:
        """The same folder is used again; its old log is kept under another name."""
        ok, folder, _ = self._run(
            tmp_path,
            {"total_tasks": 3, "unfinished_tasks": []},
            verifier="",
            earlier=self.PASSED,
        )

        kept = list((folder / "logs").glob("verifier-until-*.log"))
        assert (ok, [k.read_text() for k in kept]) == (False, [self.PASSED])

    def test_a_launch_that_fails_leaves_no_result_to_read(self, tmp_path: Path) -> None:
        """Codex P2 on #1209: the last run's success would have been reported."""
        config = _config(tmp_path)
        result = Path(config.experiment_dir) / "result.json"
        result.write_text('{"result": "success"}')
        launcher = SessionLauncher(
            config, TEMPLATE.parent, sessions=1, host=_host(tmp_path)
        )

        with patch.object(launcher, "preflight", return_value=False):
            ok = launcher.run()

        kept = [p.read_text() for p in result.parent.glob("result-until-*.json")]
        assert (ok, result.exists(), kept) == (False, False, ['{"result": "success"}'])

    def test_it_asks_about_its_own_project(self, tmp_path: Path) -> None:
        """Without the id Marcus describes the project another run made active."""
        _, _, mcp = self._run(tmp_path, {"total_tasks": 3, "unfinished_tasks": []})

        asked = {
            c.args[0]: c.args[1].get("project_id")
            for c in mcp.call_tool.call_args_list
            if c.args[0] in ("get_project_status", "query_project_history")
        }
        assert asked == {"get_project_status": "p1", "query_project_history": "p1"}

    def test_the_builders_cards_are_asked_who_sent_them_back(
        self, tmp_path: Path
    ) -> None:
        """A builder's redo is only in the card's note; a check card has none."""
        note = {"redo_count": 2, "requested_by": "b-2", "redo_reason": "too long"}
        rejected = (
            '{"status": "rejected", "card": "vc", '
            '"detail": {"reasons": ["pytest exited 1"]}}\n'
        )
        _, folder, mcp = self._run(
            tmp_path,
            {"total_tasks": 3, "unfinished_tasks": []},
            rejected + self.PASSED,
            context={"recovery_info": note},
        )

        asked = [
            c.args[1]["task_id"]
            for c in mcp.call_tool.call_args_list
            if c.args[0] == "get_task_context"
        ]
        kept = json.loads((folder / "result.json").read_text())["sent_back"]
        assert (asked, kept) == (
            ["c"],
            [
                {
                    "card": "Build the counter",
                    "times": 2,
                    "reason": "too long",
                    "by": "b-2",
                }
            ],
        )

    def test_work_that_was_sent_back_is_named(self, tmp_path: Path) -> None:
        """The board gives the card's name, the verifier's log the reason."""
        rejected = (
            '{"status": "rejected", "card": "vc", '
            '"detail": {"reasons": ["pytest exited 1"]}}'
        )
        _, folder, _ = self._run(
            tmp_path,
            {"total_tasks": 3, "unfinished_tasks": []},
            f"{rejected}\n{self.PASSED}",
        )

        log = (folder / "logs" / "runner.log").read_text()
        assert "Build the counter, 1 time(s): pytest exited 1" in log


class TestRetryWaitLivesInTheScript:
    """The retry wait is the harness's job: a model's shell may refuse ``sleep``."""

    def test_header_tells_the_worker_to_write_the_retry_marker(self) -> None:
        """The worker writes retry_after_seconds to the marker and exits."""
        text = TEMPLATE.read_text()
        assert RETRY_MARKER in text
        assert "Do NOT sleep or poll inside this" in text
        assert "run `sleep" not in text

    def test_script_caps_an_absurd_wait(self, tmp_path: Path) -> None:
        """A marker asking for an hour is capped at the script's maximum."""
        script = self._script_text(tmp_path)
        assert "-gt 300" in script
        assert "wait_s=300" in script

    def _script_text(self, tmp_path: Path) -> str:
        agent = plan_sessions(_agents(1), 1)[0]
        return build_session_script(
            agent=agent,
            workspace=tmp_path / "worktrees" / "agent_unicorn_1",
            branch="marcus/agent_unicorn_1",
            repo=tmp_path / "implementation",
            project_info_file=tmp_path / "project_info.json",
            marcus_mcp_url="u",
            register_snippet="true",
            chore_command="true",
        )


class TestCollisionLine:
    """The run's end-of-run report names collisions, and only when they happened."""

    def _log(self, tmp_path: Path, project: Dict[str, Any]) -> str:
        config = _config(tmp_path)
        host = _host(tmp_path)
        host.count_live_panes = Mock(return_value=0)
        mcp = _mcp({"success": True, "project_id": "p1", "tasks_created": 1})

        def _call(name: str, arguments: Any = None) -> Any:
            if name == "create_project":
                return {"success": True, "project_id": "p1", "tasks_created": 1}
            if name == "get_project_status":
                return {"success": True, "project": project}
            return {}

        mcp.call_tool = Mock(side_effect=_call)
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=1,
            host=host,
            mcp_factory=lambda t: mcp,
            sleep=lambda s: None,
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            launcher.run()
        return (Path(config.experiment_dir) / "logs" / "runner.log").read_text()

    def test_collisions_are_named_when_they_happened(self, tmp_path: Path) -> None:
        """A run with collisions says so, with the count and the D11 reference."""
        log = self._log(
            tmp_path,
            {
                "total_tasks": 1,
                "completed": 1,
                "unfinished_tasks": [],
                "epoch_collisions": 2,
            },
        )
        assert "[Collisions] 2 completion(s)" in log
        assert "superseded lease epoch" in log

    def test_a_clean_run_stays_quiet(self, tmp_path: Path) -> None:
        """Zero collisions prints nothing, so the line means something."""
        log = self._log(
            tmp_path,
            {
                "total_tasks": 1,
                "completed": 1,
                "unfinished_tasks": [],
                "epoch_collisions": 0,
            },
        )
        assert "[Collisions]" not in log

    def test_an_older_server_without_the_field_stays_quiet(
        self, tmp_path: Path
    ) -> None:
        """A status payload without the field must not print a false zero."""
        log = self._log(
            tmp_path, {"total_tasks": 1, "completed": 1, "unfinished_tasks": []}
        )
        assert "[Collisions]" not in log


class TestLauncherWiresCost:
    """The launcher asks a reporting harness for results and passes them on."""

    def _launch(self, tmp_path: Path, reports_usage: bool) -> Any:
        launcher = SessionLauncher(
            _config(tmp_path),
            TEMPLATE.parent,
            sessions=1,
            host=_host(tmp_path),
            mcp_factory=lambda timeout: _mcp({"success": True, "project_id": "p1"}),
            sleep=lambda s: None,
        )
        launcher.host.harness_impl.reports_usage = reports_usage
        launcher.host.harness_impl.provider = "anthropic"
        launcher.launch_session(plan_sessions(_agents(1), 1)[0])
        return launcher

    def test_a_reporting_harness_gets_a_result_file_and_a_cost_step(
        self, tmp_path: Path
    ) -> None:
        """The script's cost step runs the launcher's own interpreter."""
        launcher = self._launch(tmp_path, reports_usage=True)

        kwargs = launcher.host.build_agent_command.call_args.kwargs
        assert kwargs["result_file"] == '"$CHORE_RESULT"'
        script = (launcher.config.prompts_dir / "agent_unicorn_1.sh").read_text()
        cost_dir = launcher.config.experiment_dir / "session-costs" / "agent_unicorn_1"
        assert f'CHORE_RESULT="{cost_dir}/chore-$chore.json"' in script
        assert "-m runners.session_cost report" in script
        assert "--provider anthropic" in script

    def test_a_harness_that_does_not_report_gets_neither(self, tmp_path: Path) -> None:
        """Codex and Gemini sessions run exactly as before."""
        launcher = self._launch(tmp_path, reports_usage=False)

        kwargs = launcher.host.build_agent_command.call_args.kwargs
        assert kwargs.get("result_file") is None
        script = (launcher.config.prompts_dir / "agent_unicorn_1.sh").read_text()
        assert "session_cost" not in script


class TestCreateProjectOptionsWithVerification:
    """The kernel's verification_cards option, from the run's verification block."""

    def test_the_option_is_sent_when_given(self, tmp_path: Path) -> None:
        """The launcher passes the option it built through unchanged."""
        option = {"commands": ["pytest -q"], "builder_roles": ["full-stack"]}

        options = build_create_project_options(
            {}, tmp_path, tmp_path / "i.json", verification_cards=option
        )

        assert options["verification_cards"] == option

    def test_the_option_twice_is_refused(self, tmp_path: Path) -> None:
        """project_options naming it too would leave two sources of the commands."""
        with pytest.raises(ValueError, match="verification_cards"):
            build_create_project_options(
                {"verification_cards": {"commands": ["x"]}},
                tmp_path,
                tmp_path / "i.json",
                verification_cards={"commands": ["pytest -q"]},
            )

    def test_a_seeded_board_takes_the_option_too(self, tmp_path: Path) -> None:
        """From kernel contract 2.12.0 (#1150) a seeded board gets its checks."""
        options = build_create_project_options(
            {"tasks": [{"name": "a"}]},
            tmp_path,
            tmp_path / "i.json",
            verification_cards={"commands": ["pytest -q"]},
        )

        assert (options["tasks"], options["verification_cards"]) == (
            [{"name": "a"}],
            {"commands": ["pytest -q"]},
        )


VERIFICATION = {
    "commands": ["pytest -q"],
    "python": "/venvs/sw/bin/python",
    "review": True,
}


class TestLauncherStartsTheVerifier:
    """Every run: the option on, and one verifier beside the sessions (#967, #969)."""

    def _run(
        self,
        tmp_path: Path,
        verification: Any = VERIFICATION,
        live: Any = None,
        import_rc: int = 0,
        programs: Any = lambda name: "/x",
    ) -> tuple[SessionLauncher, Mock, Mock, bool]:
        config = _config(tmp_path)
        config.verification = verification
        host = _host(tmp_path)
        host.count_live_panes = Mock(side_effect=live) if live else Mock(return_value=0)
        mcp = _mcp({"success": True, "project_id": "p1", "tasks_created": 3})
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=2,
            host=host,
            mcp_factory=lambda timeout: mcp,
            sleep=lambda s: None,
        )

        def _run_cmd(argv: Any, **kwargs: Any) -> Mock:
            if argv and argv[0] == "/venvs/sw/bin/python":
                return Mock(returncode=import_rc, stdout="", stderr="no module")
            return Mock(returncode=0, stdout="")

        with (
            patch("runners.session_launcher.shutil.which", side_effect=programs),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch("runners.session_launcher.subprocess.run", side_effect=_run_cmd),
            patch("runners.session_launcher.check_commands", return_value=[]),
        ):
            ok = launcher.run()
        return launcher, host, mcp, ok

    def test_create_project_turns_the_option_on_with_the_sessions_roles(
        self, tmp_path: Path
    ) -> None:
        """Commands from the config; builder cards offered to the sessions' role."""
        _, _, mcp, _ = self._run(tmp_path)

        create = next(
            c for c in mcp.call_tool.call_args_list if c.args[0] == "create_project"
        )
        assert create.args[1]["options"]["verification_cards"] == {
            "commands": ["pytest -q"],
            "builder_roles": ["full-stack"],
        }

    def test_one_verifier_window_runs_against_the_new_project(
        self, tmp_path: Path
    ) -> None:
        """The verifier's script names the project create_project returned."""
        launcher, host, _, _ = self._run(tmp_path)

        titles = [c.args[1] for c in host.start_window.call_args_list]
        script = (
            launcher.config.experiment_dir / "verifier" / "verifier.sh"
        ).read_text()
        assert (
            titles.count("Verifier"),
            len(titles),
            "--project-id p1" in script,
            "/venvs/sw/bin/python -m marcus_software.verifier" in script,
        ) == (1, 3, True, True)

    def test_a_builder_named_verifier_does_not_overwrite_the_verifiers_script(
        self, tmp_path: Path
    ) -> None:
        """Sessions write prompts/<id>.sh; the verifier's script lives elsewhere (Codex P2)."""
        config = _config(tmp_path)
        config.agents[0]["id"] = "verifier"
        config.verification = VERIFICATION
        host = _host(tmp_path)
        host.count_live_panes = Mock(return_value=0)
        mcp = _mcp({"success": True, "project_id": "p1", "tasks_created": 3})
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=2,
            host=host,
            mcp_factory=lambda timeout: mcp,
            sleep=lambda s: None,
        )
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
            patch("runners.session_launcher.check_commands", return_value=[]),
        ):
            launcher.run()

        scripts = {c.args[1]: c.args[0] for c in host.start_window.call_args_list}
        assert (
            scripts["Verifier"] != config.prompts_dir / "verifier.sh",
            "marcus_software.verifier" in scripts["Verifier"].read_text(),
        ) == (True, True)

    def test_the_launcher_waits_for_the_verifier_too(self, tmp_path: Path) -> None:
        """The verifier's pane is among the panes waited on."""
        _, host, _, _ = self._run(tmp_path)

        waited = host.count_live_panes.call_args_list[0].args[0]
        assert len(waited) == 3

    def test_a_verifier_that_stops_early_is_reported_once(self, tmp_path: Path) -> None:
        """Builders still working while the verifier is gone: say so, once."""
        # Per poll: every pane, then the verifier's alone.
        launcher, _, _, _ = self._run(tmp_path, live=[3, 1, 2, 0, 2, 0, 0])

        log = launcher.runner_log.read_text()
        assert log.count("[Verifier] the verifier has stopped") == 1

    def test_a_verifier_that_went_home_is_no_alarm(self, tmp_path: Path) -> None:
        """#982: every good run ended by saying that it had stopped."""
        with patch("runners.session_launcher.went_home", return_value=True):
            launcher, _, _, _ = self._run(tmp_path, live=[3, 1, 2, 0, 2, 0, 0])

        assert "the verifier has stopped" not in launcher.runner_log.read_text()

    @pytest.mark.parametrize(
        ("wanted", "installed", "reviewed", "said"),
        [
            (True, True, True, False),
            (True, False, False, True),
            (False, False, False, False),
        ],
        ids=["claude is there", "claude is missing", "turned off"],
    )
    def test_the_verifier_reviews_when_it_can(
        self,
        tmp_path: Path,
        wanted: bool,
        installed: bool,
        reviewed: bool,
        said: bool,
    ) -> None:
        """Without the program the run goes on, and says what is missing (#975)."""
        looked_for: List[str] = []

        def programs(name: str) -> Any:
            """Find the sessions' own program, which is ``claude`` here too."""
            looked_for.append(name)
            return "/x" if installed or len(looked_for) == 1 else None

        launcher, host, _, _ = self._run(
            tmp_path,
            verification=dict(VERIFICATION, review=wanted),
            programs=programs,
        )

        script = (
            launcher.config.experiment_dir / "verifier" / "verifier.sh"
        ).read_text()
        log = launcher.runner_log.read_text()
        assert (
            host.start_window.called,
            " --review 2>&1" in script,
            "will not be reviewed" in log,
        ) == (True, reviewed, said)

    def test_no_marcus_software_stops_the_run_before_anything_is_made(
        self, tmp_path: Path
    ) -> None:
        """An interpreter without marcus-software fails preflight; no project is made."""
        _, host, mcp, ok = self._run(tmp_path, import_rc=1)

        assert (ok, mcp.call_tool.call_count, host.create_tmux_session.call_count) == (
            False,
            0,
            0,
        )

    def test_with_no_check_command_the_verifier_still_starts(
        self, tmp_path: Path
    ) -> None:
        """The kernel puts nothing on main, so every run needs its verifier (#969)."""
        _, host, mcp, _ = self._run(
            tmp_path, verification=dict(VERIFICATION, commands=[])
        )

        create = next(
            c for c in mcp.call_tool.call_args_list if c.args[0] == "create_project"
        )
        assert (
            create.args[1]["options"]["verification_cards"],
            host.start_window.call_count,
        ) == ({"commands": [], "builder_roles": ["full-stack"]}, 3)


class TestVerificationRefusedBeforeAnythingIsMade:
    """A verification block this run cannot use stops it before git, the board or tmux."""

    def _launcher(
        self, tmp_path: Path, **config_changes: Any
    ) -> tuple[Any, Mock, Mock]:
        config = _config(tmp_path)
        config.verification = VERIFICATION
        for key, value in config_changes.items():
            setattr(config, key, value)
        host = _host(tmp_path)
        mcp = _mcp({"success": True, "project_id": "p1"})
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=2,
            host=host,
            mcp_factory=lambda timeout: mcp,
            sleep=lambda s: None,
        )
        return launcher, host, mcp

    def _run(self, launcher: SessionLauncher) -> bool:
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
        ):
            return launcher.run()

    def test_a_builder_with_the_verifier_role_stops_the_run(
        self, tmp_path: Path
    ) -> None:
        """No project is created and no window starts."""
        agents = _agents(2)
        agents[1]["role"] = "verifier"
        launcher, host, mcp = self._launcher(tmp_path, agents=agents)

        assert (
            self._run(launcher),
            mcp.call_tool.call_count,
            host.start_window.call_count,
        ) == (
            False,
            0,
            0,
        )

    def test_a_seeded_board_with_the_block_creates_the_project(
        self, tmp_path: Path
    ) -> None:
        """--seed with a verification block is a free run of verification (#1150)."""
        launcher, host, mcp = self._launcher(
            tmp_path, project_options={"provider": "sqlite", "tasks": [{"name": "a"}]}
        )
        host.count_live_panes = Mock(return_value=0)  # the sessions go home
        with patch("runners.session_launcher.check_commands", return_value=[]):
            self._run(launcher)

        create = next(
            c for c in mcp.call_tool.call_args_list if c.args[0] == "create_project"
        )
        assert "verification_cards" in create.args[1]["options"]


class TestTheChecksAreCheckedFirst:
    """Step 34.1 (#1149): the check commands run on main before any builder starts."""

    def _run(
        self, tmp_path: Path, failures: Any, verification: Any = None
    ) -> tuple[SessionLauncher, Mock, Mock, bool]:
        config = _config(tmp_path)
        config.verification = verification or dict(
            VERIFICATION, product_commands=["make smoke"]
        )
        host = _host(tmp_path)
        host.count_live_panes = Mock(return_value=0)
        mcp = _mcp({"success": True, "project_id": "p1", "tasks_created": 3})
        launcher = SessionLauncher(
            config,
            TEMPLATE.parent,
            sessions=2,
            host=host,
            mcp_factory=lambda timeout: mcp,
            sleep=lambda s: None,
        )
        checked = Mock(return_value=failures)
        with (
            patch("runners.session_launcher.shutil.which", return_value="/x"),
            patch("runners.session_launcher.check_mcp_health", return_value=True),
            patch(
                "runners.session_launcher.subprocess.run",
                return_value=Mock(returncode=0, stdout=""),
            ),
            patch("runners.session_launcher.check_commands", checked),
        ):
            ok = launcher.run()
        host.checked = checked
        return launcher, host, mcp, ok

    def test_every_check_command_is_run_on_main_after_the_scaffold(
        self, tmp_path: Path
    ) -> None:
        """Both lists, once each, in the implementation repository."""
        launcher, host, _, _ = self._run(tmp_path, [])

        args = host.checked.call_args.args
        assert (args[0], list(args[1])) == (
            launcher.config.implementation_dir,
            ["pytest -q", "make smoke"],
        )

    def test_a_failing_check_command_stops_the_run_before_any_window(
        self, tmp_path: Path
    ) -> None:
        """No verifier, no session, no tmux session: nothing has been spent on builders."""
        failure = {
            "command": "pytest -q",
            "exit_code": 5,
            "output_tail": "no tests ran",
        }
        launcher, host, _, ok = self._run(tmp_path, [failure])

        log = launcher.runner_log.read_text()
        assert (
            ok,
            host.create_tmux_session.call_count,
            host.start_window.call_count,
            "pytest -q" in log and "exit 5" in log and "no tests ran" in log,
        ) == (False, 0, 0, True)

    def test_a_new_project_without_tests_starts_and_the_run_says_so(
        self, tmp_path: Path
    ) -> None:
        """Only now is it accepted; the operator is told what happens later (#1168)."""
        new = {
            "command": "pytest -q",
            "exit_code": 5,
            "output_tail": "no tests ran",
            "no_tests_yet": True,
        }
        launcher, host, _, _ = self._run(tmp_path, [new])

        log = launcher.runner_log.read_text()
        assert (
            host.start_window.call_count,
            "'pytest -q' found no tests" in log and "is sent back" in log,
            "every check command passed" in log,
        ) == (3, True, False)

    def test_a_broken_command_stops_a_new_project_too(self, tmp_path: Path) -> None:
        """One command with no tests yet does not excuse another that fails."""
        new = {
            "command": "pytest -q",
            "exit_code": 5,
            "output_tail": "no tests ran",
            "no_tests_yet": True,
        }
        broken = {"command": "make smoke", "exit_code": 2, "output_tail": "no rule"}
        launcher, host, _, ok = self._run(tmp_path, [new, broken])

        assert (
            ok,
            host.start_window.call_count,
            "'make smoke' failed with exit 2" in launcher.runner_log.read_text(),
        ) == (False, 0, True)

    def test_passing_check_commands_let_the_run_go_on(self, tmp_path: Path) -> None:
        """The verifier and both sessions start."""
        _, host, _, _ = self._run(tmp_path, [])

        assert host.start_window.call_count == 3

    def test_with_no_check_command_the_run_says_nothing_tests_the_work(
        self, tmp_path: Path
    ) -> None:
        """No command to try on main; the operator is told what that means (#969)."""
        launcher, host, _, _ = self._run(
            tmp_path, [], verification=dict(VERIFICATION, commands=[], review=False)
        )

        log = launcher.runner_log.read_text()
        assert (
            host.start_window.called,
            host.checked.call_count,
            "no check command is set" in log and "without testing it" in log,
        ) == (
            True,
            0,
            True,
        )

    def test_a_missing_product_command_is_said_too(self, tmp_path: Path) -> None:
        """Commands for the builders' cards do not hide an untested product."""
        launcher, _, _, _ = self._run(
            tmp_path, [], verification=dict(VERIFICATION, product_commands=[])
        )

        assert "nothing tests the whole product" in launcher.runner_log.read_text()


@pytest.mark.parametrize(
    ("model", "said"),
    [
        ("claude-haiku-5-5", "Builders' model: claude-haiku-5-5"),
        (None, "Builders' model: not set, so claude's own default"),
    ],
)
def test_the_run_says_which_model_the_builders_use(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], model: Optional[str], said: str
) -> None:
    """Three real runs were on the wrong one, and nothing showed it (#1194)."""
    host = _host(tmp_path)
    host.agent_model, host.harness = model, "claude"
    launcher = SessionLauncher(
        _config(tmp_path), TEMPLATE.parent, sessions=1, host=host
    )

    with patch.object(launcher, "preflight", return_value=False):
        launcher.run()

    assert said in capsys.readouterr().out
