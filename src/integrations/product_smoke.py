"""
Marcus-side deliverable verification — agent-declared start command.

Deterministic, subprocess-based verification that the assembled
deliverable actually starts and works. Runs AFTER the integration
verification agent marks its task complete — machine checks beat
agent self-reports when they conflict.

Design
------
The previous version of this module auto-detected software stacks
(Node, Python, Go, Rust, Java) and ran canonical build commands per
stack. That baked software-stack assumptions into Marcus and duplicated
the review of a builder's code (both ran pytest against the same
Python code). Dashboard-v71 taught us that "tests pass" is the wrong
check — the right check is "does the thing actually start and serve
its purpose."

This version removes auto-detection entirely. The integration agent
declares how to start their deliverable as part of ``report_task_progress``
when marking the task complete. Marcus enforces that the declared command
exits 0. The agent owns stack knowledge; Marcus owns enforcement.

The contract
------------
Integration verification tasks must declare a ``start_command`` on
completion. Optionally, they may also declare a ``readiness_probe``
for long-running servers.

**Mode 1 — one-shot (no readiness_probe):**
    Marcus runs ``start_command`` with a 60s timeout. Pass requires
    exit code 0. Timeout or non-zero exit is a failure. Examples:

    - ``npm run build``
    - ``python -m mypackage --help``
    - ``tsc --noEmit``
    - ``go build ./...``

**Mode 2 — server+probe (with readiness_probe):**
    Marcus starts ``start_command`` in the background, then polls
    ``readiness_probe`` once per second for up to 15 seconds. Pass
    requires the probe to return exit 0 at least once before the
    timeout. Fail if the probe never passes or the background process
    exits non-zero before the probe succeeds. Marcus always kills the
    background process before returning. Examples:

    - start: ``uvicorn main:app --port 8000``,
      probe: ``curl -f http://localhost:8000/health``
    - start: ``node server.js``,
      probe: ``curl -f http://localhost:3000/``
    - start: ``flask run --port 5000``,
      probe: ``curl -f http://localhost:5000/``

Why two fields instead of one
-----------------------------
A single ``start_command`` that combines start-and-probe forces the
agent to write shell plumbing: background the server, sleep, probe,
capture exit code, kill the background process, propagate the probe's
exit code through the ``timeout`` wrapper. Different agents write
different buggy versions. ``timeout`` returns 124 on timeout (not 0),
so even a healthy server running cleanly for 10s looks like a failure
without extra bash handling.

Splitting into ``start_command`` + ``readiness_probe`` moves the
orchestration into Marcus where it can be tested once and reused. The
agent declares intent; Marcus runs it correctly.

Why no auto-detection
---------------------
Auto-detection sounds helpful but creates three problems:

1. **Silent pass on unknown stacks.** Stacks Marcus doesn't recognize
   return "no stack detected, success=True" which defeats the purpose
   of the gate — every non-software project would pass.

2. **Software bias.** Auto-detection hardcodes package.json,
   pyproject.toml, Cargo.toml, etc. Marcus is supposed to be the
   coordination layer for all agent work (marketing, research, content,
   data pipelines — per docs/marcus-validation.md). A detection layer
   that only knows code stacks tells every non-code deliverable that
   Marcus doesn't understand it.

3. **The agent knows better.** The integration agent just finished
   verifying the deliverable manually. They already know the exact
   command to start it because they ran it. Asking them to declare it
   is a smaller ask than asking Marcus to guess.

References
----------
- Dashboard-v71 Epictetus audit (2026-04-13) — the experiment that
  revealed the need for this layer. Missing ``public/index.html`` would
  have been caught by ``npm run build``, which the agents never ran.
- Simon decision 967555f6 — locked the two-field design after
  considering single-command (shell wizardry), exit-0-or-alive (hung
  server false pass), and single-field approaches.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration constants
# ---------------------------------------------------------------------------

# One-shot command timeout. Covers npm run build, pip install + entry
# point, cargo build, etc. Larger projects may exceed this — revisit if
# we see legitimate one-shot builds timing out.
DEFAULT_ONE_SHOT_TIMEOUT_SECONDS = 60

# Server readiness window. How long we wait for a server to become
# ready AFTER starting it in the background. Polled every
# ``READINESS_POLL_INTERVAL_SECONDS``.
DEFAULT_READINESS_TIMEOUT_SECONDS = 15
READINESS_POLL_INTERVAL_SECONDS = 1.0

# Probe command timeout. Each individual probe invocation (e.g. a
# ``curl`` call) should complete quickly; if a probe takes longer than
# this we treat it as a failed poll and move on to the next attempt.
PROBE_INVOCATION_TIMEOUT_SECONDS = 3.0

# Grace period for killing the background process after readiness
# passes or fails. SIGTERM first, SIGKILL if the process ignores it.
KILL_GRACE_PERIOD_SECONDS = 2.0

# Output truncation — long logs aren't useful in blocker messages.
# Keep the tail so the actual error survives.
MAX_OUTPUT_CHARS = 8192


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class VerificationStep:
    """Result of a single subprocess invocation during verification.

    Attributes
    ----------
    name : str
        Human-readable step name: ``"start_command"``, ``"readiness_probe"``,
        or ``"missing_start_command"``.
    command : str
        The command as it was declared by the agent. Stored as a string
        (not argv) because agents declare it as a shell command string
        and we run it through ``/bin/sh -c`` at execution time via
        ``asyncio.create_subprocess_shell``.
    exit_code : Optional[int]
        Process return code. ``None`` if the process was killed by
        timeout or never executed.
    stdout : str
        Captured stdout, tail-truncated to ``MAX_OUTPUT_CHARS``.
    stderr : str
        Captured stderr, tail-truncated similarly.
    duration_seconds : float
        Wall-clock time from spawn to termination. ``0.0`` for steps
        that didn't execute.
    success : bool
        True iff the step met its contract (exit 0 for one-shots;
        probe returned 0 for server modes).
    """

    name: str
    command: str
    exit_code: Optional[int]
    stdout: str
    stderr: str
    duration_seconds: float
    success: bool


@dataclass
class ProductSmokeResult:
    """Aggregate result of a deliverable verification run.

    Attributes
    ----------
    success : bool
        True iff all steps succeeded. ``False`` if any step failed or
        if the required ``start_command`` was missing.
    steps : List[VerificationStep]
        Every subprocess step in execution order. May contain one step
        (one-shot mode) or two (server+probe mode).
    failure_summary : Optional[str]
        One-line human-readable description of the first failure.
    blocker_message : Optional[str]
        Ready-to-paste blocker description for the integration agent.
        Includes the failing step, the command, and the tail of stderr.
    """

    success: bool
    steps: List[VerificationStep] = field(default_factory=list)
    failure_summary: Optional[str] = None
    blocker_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for logging/persistence.

        Returns
        -------
        Dict[str, Any]
            JSON-ready dictionary with truncated outputs.
        """
        return {
            "success": self.success,
            "steps": [
                {
                    "name": st.name,
                    "command": st.command,
                    "exit_code": st.exit_code,
                    "stdout_tail": st.stdout[-1024:] if st.stdout else "",
                    "stderr_tail": st.stderr[-1024:] if st.stderr else "",
                    "duration_seconds": st.duration_seconds,
                    "success": st.success,
                }
                for st in self.steps
            ],
            "failure_summary": self.failure_summary,
        }


# ---------------------------------------------------------------------------
# Slice B (#523): per-outcome verification specs
# ---------------------------------------------------------------------------


@dataclass
class VerificationSpec:
    """Agent-declared verification command pinned to a ``UserOutcome``.

    Issue #523 Slice B: integration agents declare one
    :class:`VerificationSpec` per in-scope user outcome when reporting
    task completion.  Each spec is a shell command Marcus runs as a
    subprocess; exit 0 means the outcome's ``success_signal`` was
    observed in the running deliverable.

    Single-primitive design: Marcus does NOT enumerate verification
    families (curl, Playwright, pytest, etc.).  The agent picks tooling
    appropriate to the deliverable shape; Marcus only knows how to run a
    shell command and check its exit code.  This keeps Marcus a
    coordination system rather than a tooling registry.

    Attributes
    ----------
    signal_id : str
        The ``UserOutcome.id`` this command verifies (e.g.
        ``"outcome_play_snake"``).  Used by the smoke gate's coverage
        check (every in-scope outcome must have at least one spec with
        a matching ``signal_id``).  Reading the gate's rejection
        message: when a spec fails, the message names this id so the
        agent knows which user-observable outcome the failure
        attributes to.
    command : str
        Shell-style command Marcus runs via
        :func:`verify_deliverable` (same one-shot / server semantics as
        the legacy ``start_command``).  Examples:

        - ``"curl -fs http://localhost:8765/api/snake | jq -e '.data.snake'"``
        - ``"npx playwright test verify_snake_render.spec.ts"``
        - ``"python -m pytest tests/test_visible_output.py -q"``
    description : str
        Short human label for audit log, error messages, and downstream
        telemetry consumers (Cato dashboards).  Empty string is
        acceptable when the agent omits it; the rejection message
        falls back to ``signal_id`` in that case.
    readiness_probe : Optional[str]
        Optional ``readiness_probe`` for server-mode verifications.
        Same semantics as the legacy ``readiness_probe`` argument on
        :func:`verify_deliverable`: when present, the ``command`` is
        backgrounded and ``readiness_probe`` is polled for up to
        ``DEFAULT_READINESS_TIMEOUT_SECONDS``.
    """

    signal_id: str
    command: str
    description: str = ""
    readiness_probe: Optional[str] = None


@dataclass
class VerificationsResult:
    """Aggregate result of running a list of :class:`VerificationSpec`.

    Attributes
    ----------
    success : bool
        ``True`` iff every spec's underlying :class:`ProductSmokeResult`
        succeeded.
    spec_results : list of (VerificationSpec, ProductSmokeResult)
        Per-spec results in input order.  All specs are always run —
        a failure mid-list does not short-circuit, so operators see the
        full diagnostic in one run.
    failure_summary : Optional[str]
        One-line description of the first failing spec.  ``None`` on
        full success.
    blocker_message : Optional[str]
        Multi-line, agent-facing actionable description naming the
        first failing spec.  Renders ``signal_id``, ``description``,
        ``command``, ``exit_code``, and the tail of the failing
        step's stderr — the fields the acceptance criteria on #523
        require.
    """

    success: bool
    spec_results: List[Any] = field(default_factory=list)
    failure_summary: Optional[str] = None
    blocker_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for logging / telemetry."""
        return {
            "success": self.success,
            "specs": [
                {
                    "signal_id": spec.signal_id,
                    "command": spec.command,
                    "description": spec.description,
                    "readiness_probe": spec.readiness_probe,
                    "result": result.to_dict(),
                }
                for spec, result in self.spec_results
            ],
            "failure_summary": self.failure_summary,
        }


async def verify_verification_specs(
    specs: List[VerificationSpec],
    cwd: Path,
    one_shot_timeout_seconds: float = DEFAULT_ONE_SHOT_TIMEOUT_SECONDS,
    readiness_timeout_seconds: float = DEFAULT_READINESS_TIMEOUT_SECONDS,
) -> VerificationsResult:
    """Run each :class:`VerificationSpec` via :func:`verify_deliverable`.

    Issue #523 Slice B foundation.  Loops over agent-declared specs
    using the same subprocess primitive the legacy
    ``start_command``/``readiness_probe`` pipeline already uses.  All
    specs are always run (no short-circuit on first failure) so a
    single integration-task completion produces a complete diagnostic
    instead of a cascading-rejection retry loop.

    Parameters
    ----------
    specs
        Agent-declared specs.  Empty list is treated as a verification
        failure with a "no specs declared" blocker — the caller (smoke
        gate) decides whether the integration task was supposed to
        carry specs at all and rejects upstream when ``verifications``
        is required.
    cwd
        Working directory for every subprocess.  Typically the kanban-
        resolved project root.
    one_shot_timeout_seconds, readiness_timeout_seconds
        Forwarded verbatim to :func:`verify_deliverable` for each spec.
        Centralised defaults make per-spec tuning unnecessary at the
        call site.

    Returns
    -------
    VerificationsResult
        Per-spec breakdown plus aggregate success/failure framing.
        Never raises on subprocess failure — failures are returned as
        ``success=False`` with the agent-facing blocker populated.
    """
    if not specs:
        return VerificationsResult(
            success=False,
            spec_results=[],
            failure_summary="no verification specs declared",
            blocker_message=_render_no_specs_blocker(),
        )

    spec_results: List[Any] = []
    for spec in specs:
        result = await verify_deliverable(
            start_command=spec.command,
            readiness_probe=spec.readiness_probe,
            cwd=cwd,
            one_shot_timeout_seconds=one_shot_timeout_seconds,
            readiness_timeout_seconds=readiness_timeout_seconds,
        )
        spec_results.append((spec, result))

    success = all(result.success for _, result in spec_results)
    if success:
        total_duration = sum(
            sum(step.duration_seconds for step in result.steps)
            for _, result in spec_results
        )
        logger.info(
            "verify_verification_specs: all %d spec(s) PASSED in %.1fs",
            len(specs),
            total_duration,
        )
        return VerificationsResult(success=True, spec_results=spec_results)

    first_failing_spec, first_failing_result = next(
        (spec, result) for spec, result in spec_results if not result.success
    )
    label = first_failing_spec.description or first_failing_spec.signal_id
    failure_summary = (
        f"verification {first_failing_spec.signal_id!r} ({label}) failed: "
        f"{first_failing_result.failure_summary or 'unknown reason'}"
    )
    blocker_message = _render_verifications_failure_blocker(
        failing_spec=first_failing_spec,
        failing_result=first_failing_result,
        all_spec_results=spec_results,
    )
    logger.warning(f"verify_verification_specs FAILED: {failure_summary}")
    return VerificationsResult(
        success=False,
        spec_results=spec_results,
        failure_summary=failure_summary,
        blocker_message=blocker_message,
    )


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------


def _truncate_output(text: str) -> str:
    """Tail-truncate captured output to MAX_OUTPUT_CHARS."""
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    dropped = len(text) - MAX_OUTPUT_CHARS
    return f"...[truncated {dropped} chars]...\n" + text[-MAX_OUTPUT_CHARS:]


def _build_subprocess_env() -> Dict[str, str]:
    """Environment for subprocess invocations.

    Inherits the parent env so PATH, HOME, and framework-specific
    variables propagate, then forces ``CI=true`` to disable interactive
    prompts (react-scripts, Vite, etc.). Order matters: parent env
    first, override second, so our override wins regardless of any
    existing ``CI`` value in the parent. See Codex P2 review on PR #346.
    """
    return {**os.environ, "CI": "true"}


async def _run_one_shot(
    command: str, cwd: Path, timeout_seconds: float
) -> VerificationStep:
    """Run a command and wait for it to exit.

    Mode 1 of the verification contract. The command must exit 0
    within ``timeout_seconds`` to succeed.

    Execution model: the command string is passed verbatim to
    ``asyncio.create_subprocess_shell``, which runs it through
    ``/bin/sh -c``. This means shell operators (``&&``, ``||``,
    ``|``, ``$(...)``, ``cd``, env variable expansion) are
    interpreted normally — agents can declare commands the same
    way they typed them in their terminal.

    Why shell, not exec
    -------------------
    Marcus previously used ``shlex.split`` + ``create_subprocess_exec``,
    which silently broke shell semantics. ``cd /tmp && npm test``
    parsed to ``['cd', '/tmp', '&&', 'npm', 'test']`` and ran the
    real ``/usr/bin/cd`` POSIX-conformance binary on macOS, which
    exits 0 for any args. Result: a vacuous PASS at the smoke gate
    even though the second half of the chain never ran. dashboard-v73
    was a v71-class false pass through this exact path. See task
    #125 for the full post-mortem.

    Parameters
    ----------
    command : str
        Shell command string declared by the agent (e.g.
        ``"npm run build"`` or ``"npm run build && npm test"``).
    cwd : Path
        Working directory for the subprocess.
    timeout_seconds : float
        Maximum wall-clock time. Process is killed on timeout and the
        step is marked ``success=False``.

    Returns
    -------
    VerificationStep
        Structured result. Never raises on command failure — returns
        the step with ``success=False``.
    """
    start_time = time.monotonic()

    if not command or not command.strip():
        return VerificationStep(
            name="start_command",
            command=command,
            exit_code=None,
            stdout="",
            stderr="start_command was empty or whitespace-only",
            duration_seconds=0.0,
            success=False,
        )

    proc = await asyncio.create_subprocess_shell(
        command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd),
        env=_build_subprocess_env(),
        # New session/process group so _kill_process can reap the
        # entire descendant tree, not just the shell PID. See
        # _kill_process docstring for the rationale (Codex P1 on
        # PR #352).
        start_new_session=True,
    )

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=timeout_seconds
        )
    except asyncio.TimeoutError:
        await _kill_process(proc)
        return VerificationStep(
            name="start_command",
            command=command,
            exit_code=None,
            stdout="",
            stderr=(
                f"Timed out after {timeout_seconds:.0f}s — process killed. "
                f"Declare a readiness_probe if this is a long-running "
                f"server, or shorten the start_command if this is a "
                f"one-shot that ran long."
            ),
            duration_seconds=time.monotonic() - start_time,
            success=False,
        )

    stdout = _truncate_output(stdout_bytes.decode("utf-8", errors="replace"))
    stderr = _truncate_output(stderr_bytes.decode("utf-8", errors="replace"))
    exit_code = proc.returncode
    return VerificationStep(
        name="start_command",
        command=command,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=time.monotonic() - start_time,
        success=exit_code == 0,
    )


async def _kill_process(proc: asyncio.subprocess.Process) -> None:
    """Kill a subprocess and its entire descendant tree.

    Marcus runs commands via ``create_subprocess_shell`` with
    ``start_new_session=True``, which makes the spawned ``/bin/sh``
    the leader of its own process group. All descendants (the actual
    server, any helper processes the shell spawned, etc.) inherit
    that PGID. Sending the kill signal to the entire process group
    instead of just ``proc.pid`` ensures children are reaped too.

    Why this matters
    ----------------
    Codex P1 on PR #352: with ``create_subprocess_shell``, a chain
    like ``"sleep 60 && echo done"`` keeps the shell as parent and
    the sleep as a child. Sending ``proc.terminate()`` only signals
    the shell, so the child sleep leaks. Empirically reproduced on
    macOS — spawning ``sh -c "sleep 30 && echo done"`` then calling
    ``proc.terminate()`` left the sleep process running, holding
    its PID. For server modes (``uvicorn``, ``npm run dev``) this
    means the port stays bound and the next verification attempt
    can't bind it — flaky and violates the "always killed before
    return" contract.

    The fix is the canonical "kill the whole process group" pattern:
    use ``os.killpg(os.getpgid(proc.pid), signal)`` which signals
    every process in the group at once.

    Parameters
    ----------
    proc : asyncio.subprocess.Process
        Shell process spawned with ``start_new_session=True``. The
        function signals the entire process group, not just this
        single PID. No-op if the group is already gone.
    """
    pid = proc.pid
    try:
        pgid = os.getpgid(pid)
    except ProcessLookupError:
        # Process already gone; nothing to do.
        return

    # SIGTERM the entire group, then wait for the leader to exit.
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return

    try:
        await asyncio.wait_for(proc.wait(), timeout=KILL_GRACE_PERIOD_SECONDS)
        return
    except asyncio.TimeoutError:
        pass

    # Grace expired; SIGKILL the entire group.
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return
    try:
        await proc.wait()
    except ProcessLookupError:
        pass


async def _run_probe(probe_command: str, cwd: Path) -> tuple[int, str, str]:
    """Run a single readiness probe invocation.

    Like ``_run_one_shot``, this uses ``create_subprocess_shell`` so
    probe commands can use shell features (``curl ... | grep``,
    ``test -f marker && curl ...``, etc.). See ``_run_one_shot`` for
    the rationale.

    Parameters
    ----------
    probe_command : str
        Shell command string for the readiness probe (e.g.
        ``"curl -f http://localhost:8000/health"``).
    cwd : Path
        Working directory for the probe.

    Returns
    -------
    tuple[int, str, str]
        ``(exit_code, stdout_tail, stderr_tail)``. Exit code -1 on
        empty/whitespace probe, -2 on probe timeout.
    """
    if not probe_command or not probe_command.strip():
        return -1, "", "empty probe command"

    proc = await asyncio.create_subprocess_shell(
        probe_command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd),
        env=_build_subprocess_env(),
        # See _kill_process for rationale (Codex P1 on PR #352).
        start_new_session=True,
    )

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=PROBE_INVOCATION_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        await _kill_process(proc)
        return -2, "", f"probe timed out after {PROBE_INVOCATION_TIMEOUT_SECONDS}s"

    return (
        proc.returncode if proc.returncode is not None else -1,
        stdout_bytes.decode("utf-8", errors="replace"),
        stderr_bytes.decode("utf-8", errors="replace"),
    )


async def _run_server_with_probe(
    start_command: str,
    readiness_probe: str,
    cwd: Path,
    readiness_timeout_seconds: float,
) -> List[VerificationStep]:
    """Start a background server and poll the readiness probe.

    Mode 2 of the verification contract. The server is started as a
    background subprocess and the probe is polled once per second for
    up to ``readiness_timeout_seconds``. Pass requires the probe to
    return exit 0 at least once within the window.

    The background server is always killed before this function returns
    — pass, fail, or exception.

    Parameters
    ----------
    start_command : str
        Shell command string that starts the long-running process
        (e.g. ``"uvicorn main:app --port 8000"``). Executed via
        ``/bin/sh -c`` so shell features (operators, env expansion,
        cd) work normally.
    readiness_probe : str
        Shell command string polled for readiness (e.g.
        ``"curl -f http://localhost:8000/health"``). Same shell
        execution as ``start_command``.
    cwd : Path
        Working directory for both the server and the probe.
    readiness_timeout_seconds : float
        Maximum wait for readiness before declaring failure.

    Returns
    -------
    List[VerificationStep]
        Two steps: one for the background start (always present,
        reports whether the server even launched) and one for the
        readiness probe (reports whether the probe eventually passed).
    """
    server_start_time = time.monotonic()

    if not start_command or not start_command.strip():
        return [
            VerificationStep(
                name="start_command",
                command=start_command,
                exit_code=None,
                stdout="",
                stderr="start_command was empty or whitespace-only",
                duration_seconds=0.0,
                success=False,
            )
        ]

    proc = await asyncio.create_subprocess_shell(
        start_command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd),
        env=_build_subprocess_env(),
        # CRITICAL for server mode: the shell is the leader of a new
        # process group so _kill_process can SIGTERM/SIGKILL the
        # entire descendant tree (uvicorn workers, npm-run-dev's
        # node child, etc.) at teardown. Without this, killing the
        # shell leaks the actual server, the port stays bound, and
        # subsequent verifications fail to bind it. Codex P1 on
        # PR #352, empirically reproduced on macOS.
        start_new_session=True,
    )

    # Poll the readiness probe. The server runs in the background;
    # we poll once per second until either:
    # - the probe succeeds (pass)
    # - the server process exits before readiness (fail — server crashed)
    # - the readiness timeout fires (fail — server never became ready)
    probe_success = False
    last_probe_stdout = ""
    last_probe_stderr = ""
    last_probe_exit = -1
    probe_attempts = 0
    probe_start_time = time.monotonic()
    deadline = probe_start_time + readiness_timeout_seconds

    while time.monotonic() < deadline:
        # If the server process exited before readiness, that's a
        # fatal fail — no point continuing to probe a dead server.
        if proc.returncode is not None:
            break

        probe_attempts += 1
        last_probe_exit, last_probe_stdout, last_probe_stderr = await _run_probe(
            readiness_probe, cwd
        )
        if last_probe_exit == 0:
            probe_success = True
            break

        await asyncio.sleep(READINESS_POLL_INTERVAL_SECONDS)

    # Capture the server's output before killing it. This gives us
    # early-crash stack traces in the blocker message.
    server_stdout = ""
    server_stderr = ""
    server_exit_code: Optional[int] = proc.returncode

    # If the process has already exited, grab its output. Otherwise
    # kill it and then grab what came out before the kill.
    if server_exit_code is None:
        await _kill_process(proc)

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=2.0
        )
        server_stdout = _truncate_output(stdout_bytes.decode("utf-8", errors="replace"))
        server_stderr = _truncate_output(stderr_bytes.decode("utf-8", errors="replace"))
    except (asyncio.TimeoutError, ValueError):
        # ValueError raised by communicate() if already consumed.
        pass

    server_exit_code = proc.returncode

    # The start_command step is successful if the server stayed alive
    # long enough to be probed. It's unsuccessful if it exited before
    # the probe could run.
    server_step = VerificationStep(
        name="start_command",
        command=start_command,
        exit_code=server_exit_code,
        stdout=server_stdout,
        stderr=server_stderr,
        duration_seconds=time.monotonic() - server_start_time,
        success=(
            # Success = server was still running when we started
            # probing OR readiness probe eventually passed.
            probe_success
            or (server_exit_code is None or server_exit_code < 0)
        ),
    )

    probe_duration = time.monotonic() - probe_start_time
    probe_step = VerificationStep(
        name="readiness_probe",
        command=readiness_probe,
        exit_code=last_probe_exit if probe_attempts else None,
        stdout=last_probe_stdout,
        stderr=(
            last_probe_stderr
            if probe_success
            else (
                f"Readiness probe failed after {probe_attempts} attempt(s) "
                f"over {probe_duration:.1f}s. "
                f"Last exit={last_probe_exit}. "
                + (
                    "Server process exited before readiness "
                    f"(exit code {server_exit_code})."
                    if server_exit_code is not None and not probe_success
                    else "Probe never returned exit 0 within the window."
                )
                + (f" Last stderr: {last_probe_stderr}" if last_probe_stderr else "")
            )
        ),
        duration_seconds=probe_duration,
        success=probe_success,
    )

    return [server_step, probe_step]


# ---------------------------------------------------------------------------
# Public runner
# ---------------------------------------------------------------------------


async def verify_deliverable(
    start_command: Optional[str],
    readiness_probe: Optional[str],
    cwd: Path,
    one_shot_timeout_seconds: float = DEFAULT_ONE_SHOT_TIMEOUT_SECONDS,
    readiness_timeout_seconds: float = DEFAULT_READINESS_TIMEOUT_SECONDS,
) -> ProductSmokeResult:
    """Verify a deliverable via its declared start command.

    This is Marcus-side enforcement that an integration task's declared
    deliverable actually runs. Runs in one of two modes based on whether
    ``readiness_probe`` was declared:

    **Mode 1 — one-shot** (no readiness_probe):
        Runs ``start_command`` as a subprocess and waits for it to exit.
        Success requires exit code 0 within ``one_shot_timeout_seconds``.

    **Mode 2 — server+probe** (with readiness_probe):
        Starts ``start_command`` as a background subprocess, then polls
        ``readiness_probe`` once per second for up to
        ``readiness_timeout_seconds``. Success requires the probe to
        return exit 0 at least once. The background process is always
        killed before this function returns.

    Parameters
    ----------
    start_command : Optional[str]
        Shell-style command to start the deliverable. When ``None`` or
        empty, the verification is rejected as missing a required field.
    readiness_probe : Optional[str]
        Shell-style command that probes whether the deliverable is
        ready. When provided, switches the runner into server+probe
        mode. When absent, uses one-shot mode.
    cwd : Path
        Working directory for both commands. Typically the project
        root as resolved from the kanban workspace state.
    one_shot_timeout_seconds : float
        Maximum wait for one-shot commands. Default 60s.
    readiness_timeout_seconds : float
        Maximum wait for a server to become ready. Default 15s.

    Returns
    -------
    ProductSmokeResult
        Structured result with steps, pass/fail status, and a
        ready-to-paste blocker message on failure.

    Notes
    -----
    Never raises on command failure — returns a ``ProductSmokeResult``
    with ``success=False`` and populated blocker fields. Programmer
    errors (e.g. invalid ``cwd``) propagate as exceptions so the caller
    can distinguish infrastructure problems from deliverable failures.
    """
    if not start_command or not start_command.strip():
        missing_step = VerificationStep(
            name="missing_start_command",
            command="",
            exit_code=None,
            stdout="",
            stderr=(
                "No start_command declared. Integration tasks must "
                "declare start_command when marking the task complete "
                "via report_task_progress."
            ),
            duration_seconds=0.0,
            success=False,
        )
        return ProductSmokeResult(
            success=False,
            steps=[missing_step],
            failure_summary="integration task missing required start_command",
            blocker_message=_render_missing_blocker(),
        )

    if not cwd.is_dir():
        raise ValueError(f"cwd is not a directory: {cwd}")

    logger.info(
        f"verify_deliverable: cwd={cwd} start_command={start_command!r} "
        f"readiness_probe={readiness_probe!r}"
    )

    if readiness_probe and readiness_probe.strip():
        steps = await _run_server_with_probe(
            start_command=start_command,
            readiness_probe=readiness_probe.strip(),
            cwd=cwd,
            readiness_timeout_seconds=readiness_timeout_seconds,
        )
    else:
        steps = [
            await _run_one_shot(
                command=start_command,
                cwd=cwd,
                timeout_seconds=one_shot_timeout_seconds,
            )
        ]

    # Overall success = every step succeeded.
    success = all(step.success for step in steps)
    if success:
        total_duration = sum(s.duration_seconds for s in steps)
        logger.info(f"verify_deliverable PASSED in {total_duration:.1f}s")
        return ProductSmokeResult(success=True, steps=steps)

    first_failure = next(step for step in steps if not step.success)
    failure_summary = (
        f"{first_failure.name} failed " f"(exit={first_failure.exit_code}) in {cwd}"
    )
    blocker_message = _render_failure_blocker(first_failure, steps)
    logger.warning(f"verify_deliverable FAILED: {failure_summary}")

    return ProductSmokeResult(
        success=False,
        steps=steps,
        failure_summary=failure_summary,
        blocker_message=blocker_message,
    )


def _render_missing_blocker() -> str:
    """Blocker message for integration tasks that omit start_command."""
    return (
        "## Integration task rejected: missing start_command\n\n"
        "Marcus requires integration verification tasks to declare a "
        "`start_command` when marking the task complete. This is how "
        "Marcus independently verifies that the assembled deliverable "
        "actually runs — agent self-reports alone are not sufficient, "
        "as dashboard-v71 demonstrated when a React app shipped missing "
        "`public/index.html` but passed every agent-level check.\n\n"
        "**What to do:**\n\n"
        "1. Decide how to start your deliverable. Examples:\n"
        "   - Node build: `npm run build`\n"
        "   - Python CLI: `python -m mypackage --help`\n"
        "   - Type check: `tsc --noEmit`\n"
        "   - Python web server: `uvicorn main:app --port 8000`\n"
        "     (also declare a readiness_probe for servers — see below)\n"
        "   - Flask: `flask run --port 5000`\n\n"
        "2. If the command is a long-running server, also declare a "
        "`readiness_probe`. Examples:\n"
        "   - `curl -f http://localhost:8000/health`\n"
        "   - `curl -f http://localhost:3000/`\n\n"
        "3. Call `report_task_progress` with both fields:\n\n"
        "   ```python\n"
        "   report_task_progress(\n"
        "       task_id=task_id,\n"
        "       status='completed',\n"
        "       progress=100,\n"
        "       message='...',\n"
        "       start_command='uvicorn main:app --port 8000',\n"
        "       readiness_probe='curl -f http://localhost:8000/health',\n"
        "   )\n"
        "   ```\n\n"
        "Marcus will run the command (with a bounded timeout) and "
        "accept the completion only if it exits 0 (one-shot) or the "
        "readiness_probe returns exit 0 within 15s (server mode)."
    )


def _render_no_specs_blocker() -> str:
    """Blocker for an integration task that declared zero verification specs.

    Issue #523 Slice B: when an integration task has at least one
    in-scope user outcome, completion must include at least one
    :class:`VerificationSpec` per outcome.  This blocker fires when
    the agent declared ``verifications=[]`` explicitly or omitted the
    field while the task carries outcome metadata.
    """
    return (
        "## Integration task rejected: no verification specs declared\n\n"
        "Marcus requires integration verification tasks with declared "
        "user outcomes to include at least one `VerificationSpec` per "
        "in-scope outcome when marking the task complete.  Each spec is "
        "a shell command Marcus runs as a subprocess; exit 0 means the "
        "outcome's `success_signal` was observed in the running "
        "deliverable.\n\n"
        "**What to do:**\n\n"
        "1. Look at the integration task description.  Each listed "
        "user outcome has an `id` and a `success_signal`.\n"
        "2. For each outcome, write a shell command whose exit code "
        "reflects whether the signal is observable.  Pick the tool "
        "that fits the deliverable shape — `curl` for HTTP, "
        "`npx playwright test` for browser UI, `pytest` for CLI, etc.\n"
        "3. Call `report_task_progress` with the `verifications` list:\n\n"
        "   ```python\n"
        "   report_task_progress(\n"
        "       task_id=task_id,\n"
        "       status='completed',\n"
        "       progress=100,\n"
        "       message='...',\n"
        "       verifications=[\n"
        "           {\n"
        "               'signal_id': 'outcome_play_snake',\n"
        "               'command': 'npx playwright test verify_snake.spec.ts',\n"
        "               'description': 'snake visibly moves on a board',\n"
        "           },\n"
        "       ],\n"
        "   )\n"
        "   ```\n\n"
        "Marcus runs every declared command (one-shot or server+probe) "
        "and rejects the completion if any exits non-zero or if any "
        "in-scope outcome has no matching spec."
    )


def _render_verifications_failure_blocker(
    failing_spec: "VerificationSpec",
    failing_result: ProductSmokeResult,
    all_spec_results: List[Any],
) -> str:
    """Blocker for the first failing :class:`VerificationSpec`.

    Issue #523 Slice B acceptance criterion: rejection error must
    name the ``signal_id``, ``description``, ``command``, exit code,
    and tail of stderr — so the agent knows exactly which
    user-observable outcome was not produced by the deliverable and
    what command Marcus ran.

    The list of all-spec outcomes is included so the agent can see
    which other verifications passed (useful context for diagnosing
    why one specifically failed).
    """
    first_failed_step = next(
        (step for step in failing_result.steps if not step.success),
        None,
    )
    if first_failed_step is None:
        exit_code = None
        cmd = failing_spec.command
        tail = failing_result.failure_summary or "(no output captured)"
    else:
        exit_code = first_failed_step.exit_code
        cmd = first_failed_step.command or failing_spec.command
        tail = first_failed_step.stderr or first_failed_step.stdout or "(no output)"

    label = failing_spec.description or "(no description provided)"

    summary_lines = []
    for spec, result in all_spec_results:
        marker = "PASS" if result.success else "FAIL"
        summary_lines.append(
            f"- [{marker}] `{spec.signal_id}`"
            + (f" — {spec.description}" if spec.description else "")
        )
    summary_block = "\n".join(summary_lines)

    return (
        "## Verification FAILED\n\n"
        "Marcus ran each declared verification command.  At least one "
        "did not observe its claimed user outcome.\n\n"
        f"**Failing verification**: `{failing_spec.signal_id}` — {label}\n"
        f"**Command**: `{cmd}`\n"
        f"**Exit code**: {exit_code}\n\n"
        f"**Output (tail)**:\n```\n{tail}\n```\n\n"
        "**All verifications this run:**\n\n"
        f"{summary_block}\n\n"
        "**What to do**: Run the failing command locally.  If it "
        "fails for you, the deliverable does not in fact produce the "
        "`success_signal` this verification claims to check — fix the "
        "deliverable (wire missing code, add the rendering layer, "
        "etc.), re-run, and only mark the integration task complete "
        "after every declared verification passes.  If it passes for "
        "you but not for Marcus, check `cwd`, environment variables, "
        "and any background-process orchestration.  Marcus runs each "
        "command via `verify_deliverable` (60s one-shot or 15s "
        "server+probe with `CI=true`)."
    )


def _render_failure_blocker(
    failed_step: VerificationStep, all_steps: List[VerificationStep]
) -> str:
    """Blocker message for a start_command/readiness_probe failure.

    Parameters
    ----------
    failed_step : VerificationStep
        The first step that failed.
    all_steps : List[VerificationStep]
        All steps in the run (for context in the blocker).

    Returns
    -------
    str
        Multi-line actionable blocker description.
    """
    tail = failed_step.stderr or failed_step.stdout or "(no output)"
    mode_description = (
        "readiness probe never returned exit 0"
        if failed_step.name == "readiness_probe"
        else "start_command did not exit 0"
    )
    return (
        "## Deliverable verification FAILED\n\n"
        "Marcus ran the declared start_command/readiness_probe and "
        "the deliverable did not meet the pass contract.\n\n"
        f"**Failing step**: `{failed_step.name}` — {mode_description}\n"
        f"**Exit code**: {failed_step.exit_code}\n"
        f"**Command**: `{failed_step.command}`\n\n"
        f"**Output (tail)**:\n```\n{tail}\n```\n\n"
        "**What to do**: Run the same command locally. If it fails for "
        "you too, fix the underlying issue (missing file, broken "
        "import, bad config, etc.), commit, and re-mark the integration "
        "task complete. If it passes for you but not for Marcus, check "
        "the working directory, environment variables, and any "
        "side-effects that differ between your environment and a clean "
        "subprocess run. Marcus runs commands with `CI=true` set; if "
        "your command relies on interactive prompts it will fail here."
    )
