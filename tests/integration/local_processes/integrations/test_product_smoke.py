"""
The tests from ``tests/unit/integrations/test_product_smoke.py`` that start
real processes (``git``, ``bash``, a shell). A unit test may not start one,
so they live here, where the pull-request job ``Internal Integration Tests``
runs them (#1020).

Tests for the deliverable verification runner.

Covers ``verify_deliverable`` and its two execution modes:

- **One-shot**: no readiness_probe → run start_command, wait for exit,
  require exit 0 within the timeout.
- **Server+probe**: with readiness_probe → start command in background,
  poll probe once per second, pass when probe returns exit 0.

Regression tests for the v71 bug class: a declared start_command that
fails (missing file, bad import, etc.) must produce a structured
failure with the real stderr in the blocker message.

The runner is deterministic subprocess orchestration, so tests mock
the subprocess helpers at the boundary and verify the runner's
decisions (what it runs, in what order, how it handles timeouts and
crashes) rather than actually spawning shells.
"""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.internal]


class TestRunOneShotRealShell:
    """
    ``_run_one_shot`` runs the agent's command through ``/bin/sh -c``,
    not through ``shlex.split`` + ``create_subprocess_exec``.

    Regression for the dashboard-v73 vacuous-pass class. Pre-#125 the
    runner used exec, and ``cd /tmp && true`` parsed to
    ``['cd', '/tmp', '&&', 'true']``. On macOS, ``/usr/bin/cd`` is a
    real POSIX-conformance binary that returns exit 0 for any args,
    so the smoke gate silently false-passed. v73's
    ``cd worktrees/agent_unicorn_1 && npm test`` was reported as
    PASSED in 0.0s and we believed it; vitest never ran through
    Marcus.

    These tests use real subprocess invocations against shell
    builtins so they catch any future regression to exec semantics.
    """

    @pytest.mark.asyncio
    async def test_shell_chain_executes_both_commands(self, tmp_path: Path) -> None:
        """Shell chain with && must run BOTH halves and reflect their result."""
        from src.integrations.product_smoke import _run_one_shot

        marker = tmp_path / "marker.txt"
        step = await _run_one_shot(
            command=f"cd {tmp_path} && touch marker.txt",
            cwd=tmp_path,
            timeout_seconds=10,
        )

        assert step.success is True
        assert step.exit_code == 0
        assert marker.exists(), (
            "Shell chain second-half (touch) must have executed. If "
            "this fails, the runner has regressed to exec semantics "
            "and the && was treated as a literal argument."
        )

    @pytest.mark.asyncio
    async def test_shell_chain_short_circuits_on_first_failure(
        self, tmp_path: Path
    ) -> None:
        """Shell && must short-circuit: first failure prevents second from running."""
        from src.integrations.product_smoke import _run_one_shot

        marker = tmp_path / "should_not_exist.txt"
        step = await _run_one_shot(
            command=f"false && touch {marker}",
            cwd=tmp_path,
            timeout_seconds=10,
        )

        assert step.success is False
        assert step.exit_code != 0
        assert not marker.exists(), (
            "Shell && must short-circuit. If the marker exists, the "
            "second command ran despite the first failing — runner "
            "has regressed."
        )

    @pytest.mark.asyncio
    async def test_v73_vacuous_pass_mode_is_dead(self, tmp_path: Path) -> None:
        """
        REGRESSION for dashboard-v73 specifically.

        v73 declared start_command='cd worktrees/agent_unicorn_1 && npm test'.
        Under exec semantics, this ran /usr/bin/cd with literal args
        and returned exit 0 in 0ms — vitest never ran. Under shell
        semantics, this ACTUALLY chdirs and runs npm test, so a
        broken target would actually fail.

        Test it with a chain that SHOULD fail under shell semantics
        but DID pass under exec: cd to a nonexistent path, then run
        a command that would have succeeded. Under shell, cd fails
        and the chain short-circuits → exit non-zero → success=False.
        Under exec, /usr/bin/cd swallows the bad path and exit 0 →
        success=True (the bug). Asserting failure here pins the fix.
        """
        from src.integrations.product_smoke import _run_one_shot

        nonexistent = tmp_path / "definitely_does_not_exist"
        step = await _run_one_shot(
            command=f"cd {nonexistent} && true",
            cwd=tmp_path,
            timeout_seconds=10,
        )

        assert step.success is False, (
            "v73 regression: cd to nonexistent path must FAIL under "
            "shell semantics. If this passes, /usr/bin/cd is "
            "swallowing the bad path and the runner has regressed "
            "to exec semantics."
        )
        assert step.exit_code != 0

    @pytest.mark.asyncio
    async def test_simple_single_binary_still_works(self, tmp_path: Path) -> None:
        """Plain single-binary commands (the common case) must still work."""
        from src.integrations.product_smoke import _run_one_shot

        step = await _run_one_shot(
            command="true",
            cwd=tmp_path,
            timeout_seconds=10,
        )
        assert step.success is True
        assert step.exit_code == 0

    @pytest.mark.asyncio
    async def test_command_with_args_still_works(self, tmp_path: Path) -> None:
        """Single-binary commands with args must still work."""
        from src.integrations.product_smoke import _run_one_shot

        step = await _run_one_shot(
            command="echo hello world",
            cwd=tmp_path,
            timeout_seconds=10,
        )
        assert step.success is True
        assert "hello world" in step.stdout

    @pytest.mark.asyncio
    async def test_failing_binary_reports_nonzero_exit(self, tmp_path: Path) -> None:
        """Single-binary failures must propagate exit code."""
        from src.integrations.product_smoke import _run_one_shot

        step = await _run_one_shot(
            command="false",
            cwd=tmp_path,
            timeout_seconds=10,
        )
        assert step.success is False
        assert step.exit_code != 0

    @pytest.mark.asyncio
    async def test_pipe_works(self, tmp_path: Path) -> None:
        """Shell pipes (|) must work — used in many real-world probes."""
        from src.integrations.product_smoke import _run_one_shot

        step = await _run_one_shot(
            command="echo abc | grep abc",
            cwd=tmp_path,
            timeout_seconds=10,
        )
        assert step.success is True
        assert step.exit_code == 0

    @pytest.mark.asyncio
    async def test_or_operator_works(self, tmp_path: Path) -> None:
        """Shell || must work — common in probe-with-fallback patterns."""
        from src.integrations.product_smoke import _run_one_shot

        step = await _run_one_shot(
            command="false || true",
            cwd=tmp_path,
            timeout_seconds=10,
        )
        assert step.success is True
        assert step.exit_code == 0

    @pytest.mark.asyncio
    async def test_subshell_substitution_works(self, tmp_path: Path) -> None:
        """$(...) command substitution must work."""
        from src.integrations.product_smoke import _run_one_shot

        step = await _run_one_shot(
            command="echo $(echo nested)",
            cwd=tmp_path,
            timeout_seconds=10,
        )
        assert step.success is True
        assert "nested" in step.stdout


class TestKillProcessReapsDescendantTree:
    """
    ``_kill_process`` must reap the entire descendant tree of the
    spawned shell, not just the shell PID.

    Codex P1 on PR #352 caught this. Under
    ``create_subprocess_shell`` with shell chains like
    ``"sleep 60 && echo done"``, the shell stays as parent and the
    sleep is a child. Naive ``proc.terminate()`` only signals the
    shell, leaving the sleep alive — port stays bound, server keeps
    running, subsequent verifications fail. The fix is
    ``start_new_session=True`` + ``os.killpg`` to signal the entire
    process group at once.

    Empirically reproduced and verified on macOS during the PR #352
    review cycle.
    """

    @pytest.mark.asyncio
    async def test_chain_descendant_killed_by_runner_timeout(
        self, tmp_path: Path
    ) -> None:
        """
        REGRESSION: a chained command's child process is killed by
        the one-shot timeout path.

        Spawns ``sleep 60 && echo done`` via ``_run_one_shot`` with
        a 1-second timeout. After the timeout fires and
        ``_kill_process`` runs, asserts that the original sleep
        child is gone (not leaked).
        """
        import psutil

        from src.integrations.product_smoke import _run_one_shot

        # We need to capture the descendant PIDs BEFORE the timeout
        # fires. Easiest way: spawn a task that polls psutil for the
        # children, then await the runner.
        captured_pids: list[int] = []

        async def capture_children_after_spawn() -> None:
            # Wait for the process to actually start
            await asyncio.sleep(0.4)
            # Find the sleep process by walking from the test pid
            me = psutil.Process(os.getpid())
            for desc in me.children(recursive=True):
                try:
                    cmd = " ".join(desc.cmdline())
                    if "sleep 60" in cmd:
                        captured_pids.append(desc.pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

        capture_task = asyncio.create_task(capture_children_after_spawn())
        step = await _run_one_shot(
            command="sleep 60 && echo done",
            cwd=tmp_path,
            timeout_seconds=1.0,
        )
        await capture_task

        assert step.success is False
        assert "Timed out" in step.stderr
        assert captured_pids, (
            "Test setup error: did not capture any sleep PID before "
            "timeout fired. Increase the spawn-detect delay."
        )

        # Wait briefly for OS to clean up
        await asyncio.sleep(0.3)

        # Every captured PID must now be dead (or at least not running)
        leaked = []
        for pid in captured_pids:
            try:
                p = psutil.Process(pid)
                if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                    leaked.append(pid)
            except psutil.NoSuchProcess:
                pass

        # Cleanup any leaks before failing so we don't pollute the
        # process table on regression
        for pid in leaked:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        assert not leaked, (
            f"Codex P1 regression: descendant sleep PIDs {leaked} "
            f"survived _kill_process. The runner is leaking children."
        )


class TestRunProbeRealShell:
    """``_run_probe`` uses the same shell execution model as one-shot."""

    @pytest.mark.asyncio
    async def test_probe_supports_shell_pipes(self, tmp_path: Path) -> None:
        """Probe commands must support the same shell features as start_command."""
        from src.integrations.product_smoke import _run_probe

        exit_code, stdout, _ = await _run_probe("echo ready | grep ready", tmp_path)
        assert exit_code == 0
        assert "ready" in stdout

    @pytest.mark.asyncio
    async def test_probe_failure_propagates(self, tmp_path: Path) -> None:
        """Failed probe must return non-zero."""
        from src.integrations.product_smoke import _run_probe

        exit_code, _, _ = await _run_probe("false", tmp_path)
        assert exit_code != 0
