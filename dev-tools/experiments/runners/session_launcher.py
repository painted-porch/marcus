"""The session launcher: start N workers and get out of the way.

Epic #706 Phase 3 Milestone A, launcher design piece 1
(``docs/design/session-launcher-design.md``). The old runner spawned one
agent per task and killed it afterwards, then layered a spawn loop, a stall
watchdog and a thrash detector on top. Several run-killers lived in that
machinery. The launcher deletes it instead of fixing it:

- it creates the project itself over MCP (no project-creator agent, no
  ``start_experiment``; "a run" is the launcher's business, ADR-0012 D10),
- it writes the one worker contract (``prompts/Agent_prompt.md``) into every
  workspace's instruction files and hands each chore a short session header
  that points at it,
- it starts N **sessions**, each a persistent identity in its own worktree
  (``worktrees/<agent_id>``, the path shape Cato's cost ingestion reads),
- each session's shell script loops **one chore per harness invocation**:
  the worker registers (idempotently), takes one task, does it, reports it,
  exits, and the script invokes it again with a fresh context. That loop is
  the per-chore context reset the design calls O5 at minimum.
- the session keeps **one** worktree and branch for its whole life
  (``worktrees/<agent_id>``, ADR-0012 D1), starts each new card on exactly
  what ``main`` holds, and the script's exit trap removes the worktree when the session
  goes home or is killed (#628),
- it never restarts a dead worker and has no watchdog; it waits for every
  session to go home, which a worker does when ``request_next_task``
  returns ``BOARD_DRAINED`` and it writes ``.marcus_session_done``,
- it prints the board's final counts and tears the tmux session down.

Everything tmux, git and harness-command related lives in
:class:`runners.worker_host.WorkerHost`; this module adds the session
contract and the small loop around it.
"""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from runners.harness import HARNESSES
from runners.marcus_client import MarcusMCPClient
from runners.run_report import (
    SUCCESS,
    RunResult,
    judge,
    lines_for,
    read_outcomes,
    went_home,
)
from runners.verification import (
    MARCUS_SOFTWARE_SOURCE,
    PLANNER_MODULE,
    REVIEW_MODULE,
    REVIEW_PROGRAM,
    VERIFIER_LOG_NAME,
    VERIFIER_MODULE,
    build_verifier_script,
    builder_roles,
    check_commands,
    commands_to_check,
    parse_verification,
    untested_work,
    verification_cards_option,
)
from runners.worker_host import WorkerHost, check_mcp_health, marcus_config_file

SESSION_DONE_MARKER = ".marcus_session_done"
# Written by the worker when it no longer holds a task (completion accepted
# or task handed back). The script then starts the next chore on exactly what
# main holds, so a handed-back or rejected task's files are never in the next
# task's work (Codex P1 on PR #779; #969).
CHORE_DONE_MARKER = ".marcus_chore_done"
# Written by the worker when request_next_task returned no task: it holds
# the retry_after_seconds. The script sleeps that long before the next
# chore. The wait lives here because a harness may refuse a bare ``sleep``
# in the model's shell (Claude Code blocks standalone sleeps), which turned
# the retry into a two-second poll in a live run.
RETRY_MARKER = ".marcus_retry_after"
MAX_RETRY_WAIT_SECONDS = 300
DEFAULT_SESSION_ROLE = "full-stack"
DEFAULT_SESSION_SKILLS = [
    "python",
    "javascript",
    "typescript",
    "testing",
    "documentation",
]
DEFAULT_MAX_CHORES = 200
# Seconds a finished chore's leftover children get after SIGTERM before SIGKILL.
REAP_GRACE_SECONDS = 1
# Seconds between one chore ending and the next starting.
CHORE_GAP_SECONDS = 2
# Planning, the design documents and the first files, all of them a model's work.
CREATE_PROJECT_TIMEOUT_SECONDS = 1500.0
#: Where the launcher keeps what the run came to, in the experiment's folder.
RESULT_FILE_NAME = "result.json"
RUNNER_LOG_NAME = "runner.log"
PLANNER_LOG_NAME = "planner.log"
#: What the planner was asked for, beside the description.
PLANNER_OPTIONS_NAME = "planner-options.json"
# The one worker contract. The session header (templates/session_prompt.md)
# adds only what is specific to a chore and points workers at this file,
# which the launcher writes into every workspace as CLAUDE.md / AGENTS.md /
# GEMINI.md (epic #706, "one instruction sheet").
CANONICAL_PROMPT = Path(__file__).resolve().parents[3] / "prompts" / "Agent_prompt.md"
RUN_PATH_LABEL = "marcus"


def plan_sessions(
    config_agents: List[Dict[str, Any]], count: int
) -> List[Dict[str, Any]]:
    """Return the identities for ``count`` sessions.

    The first ``count`` agents from ``config.yaml`` are used as written
    (their ``subagents`` key is dropped: sessions have no phantom
    subagents); when the config lists fewer, generated identities fill the
    rest.

    Parameters
    ----------
    config_agents : List[Dict[str, Any]]
        The ``agents`` list from ``config.yaml``.
    count : int
        How many sessions to start.

    Returns
    -------
    List[Dict[str, Any]]
        One dict per session with ``id``, ``name``, ``role``, ``skills``.
    """
    if count < 1:
        raise ValueError("sessions must be at least 1")
    planned: List[Dict[str, Any]] = []
    for agent in config_agents[:count]:
        planned.append(
            {
                "id": agent["id"],
                "name": agent.get("name", agent["id"]),
                "role": agent.get("role", DEFAULT_SESSION_ROLE),
                "skills": list(agent.get("skills") or DEFAULT_SESSION_SKILLS),
            }
        )
    for index in range(len(planned) + 1, count + 1):
        planned.append(
            {
                "id": f"session_{index}",
                "name": f"Session {index}",
                "role": DEFAULT_SESSION_ROLE,
                "skills": list(DEFAULT_SESSION_SKILLS),
            }
        )
    return planned


def build_create_project_options(
    project_options: Dict[str, Any],
    implementation_dir: Path,
    project_info_file: Path,
    verification_cards: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return the ``create_project`` options for a session run.

    ``project_root`` is the implementation directory (where
    checked work reaches ``main``), ``project_info_path`` makes
    Marcus write ``project_info.json`` itself, and ``path`` labels the run's
    entry point in the cost store (``runs.path``) unless the config already
    says otherwise.

    Parameters
    ----------
    project_options : Dict[str, Any]
        ``project_options`` from ``config.yaml``.
    implementation_dir : Path
        The experiment's implementation directory.
    project_info_file : Path
        Where ``project_info.json`` must land.
    verification_cards : Optional[Dict[str, Any]]
        The kernel's ``verification_cards`` option, built from the run's
        ``verification`` settings (#967). The launcher always sends one,
        because the verifier it brings is what puts work on ``main`` (#969).

    Returns
    -------
    Dict[str, Any]
        The options dict to send.

    Raises
    ------
    ValueError
        When ``project_options`` names ``verification_cards`` as well, which
        would leave two sources of the check commands.
    """
    options = dict(project_options or {})
    if verification_cards is not None:
        if "verification_cards" in options:
            raise ValueError(
                "config.yaml sets verification_cards under project_options; put "
                "its commands in the verification block instead"
            )
        options["verification_cards"] = dict(verification_cards)
    options.setdefault("provider", "sqlite")
    options.setdefault("path", RUN_PATH_LABEL)
    options["project_root"] = str(implementation_dir)
    options["project_info_path"] = str(project_info_file)
    return options


def render_session_prompt(
    agent: Dict[str, Any], workspace: Path, branch: str, template_text: str
) -> str:
    """Fill the session contract for one worker.

    Parameters
    ----------
    agent : Dict[str, Any]
        A planned session identity.
    workspace : Path
        The session's worktree.
    branch : str
        The session's git branch.
    template_text : str
        The contents of ``templates/session_prompt.md``.

    Returns
    -------
    str
        The prompt piped to the harness on every chore.
    """
    return template_text.format(
        agent_id=agent["id"],
        agent_name=agent["name"],
        agent_role=agent["role"],
        agent_skills=json.dumps(agent["skills"]),
        workspace=str(workspace),
        branch=branch,
    )


def session_cost_command() -> str:
    """Return the shell command that runs :mod:`runners.session_cost`.

    The session script runs in a worker's pane, where neither this
    interpreter nor the ``runners`` package is on any path. The command
    names both: the interpreter running the launcher, and the directory
    that holds ``runners``.

    Returns
    -------
    str
        A shell command to which ``snapshot`` or ``report`` and their
        arguments are appended.
    """
    runners_parent = Path(__file__).resolve().parent.parent
    return (
        f"PYTHONPATH={shlex.quote(str(runners_parent))} "
        f"{shlex.quote(sys.executable)} -m runners.session_cost"
    )


def build_session_script(
    *,
    agent: Dict[str, Any],
    workspace: Path,
    branch: str,
    repo: Path,
    project_info_file: Path,
    marcus_mcp_url: str,
    register_snippet: str,
    chore_command: str,
    max_chores: int = DEFAULT_MAX_CHORES,
    reap_grace_seconds: int = REAP_GRACE_SECONDS,
    chore_gap_seconds: int = CHORE_GAP_SECONDS,
    cost_command: str = "",
    cost_dir: Optional[Path] = None,
    cost_provider: str = "anthropic",
) -> str:
    """Return the bash script that runs one session until it goes home.

    Each loop iteration is one chore. The **workspace belongs to the
    session, not the chore** (ADR-0012 D1): one worktree and one branch at
    ``worktrees/<agent_id>`` for the session's whole life, which is also the
    path cost attribution reads. Worktree count equals session count, with
    no churn.

    Before each new card the script clears anything left uncommitted, after
    keeping it under ``refs/marcus/leftover`` (#970), and makes the files
    exactly what ``main`` holds, so the session builds on work that has passed
    its check and on nothing else (#969). Its own earlier commits stay in the
    branch's history, where the recovery path reads them, but not in its
    files: a card of its own that was rejected and fixed by another session
    would otherwise conflict with ``main`` on every later card. "A new card"
    means the previous chore ended holding no task (it wrote
    ``CHORE_DONE_MARKER``), or this is the first chore. A chore that ended
    **still holding** its task resumes on the tree as it stands, because both
    decisions — what to keep and whether to pull — belong to the agent while a
    card is in flight.

    The discard matters because the workspace now outlives the chore: a
    worker that hands a task back with a blocker is not asked to commit or
    clean up, and leftovers would otherwise be committed into the next
    card's range and land on ``main`` with it.

    A branch spans many cards, which is safe because the verifier puts one
    card's changes on ``main`` rather than the whole branch (#730).

    The script owns teardown (#628): an exit trap removes the worktree when
    the session goes home, hits the chore cap, or is killed, so no run leaves
    orphaned worktrees behind, except one holding files it could not save. The
    branch is kept: Marcus's recovery path reads a dead worker's branch so the
    next agent can inherit its commits. There is no restart of a crashed
    harness beyond the next iteration and no watchdog.

    Parameters
    ----------
    agent : Dict[str, Any]
        The session identity.
    workspace : Path
        The session's worktree (``worktrees/<agent_id>``).
    branch : str
        The session's branch.
    repo : Path
        The implementation repository the worktree hangs off.
    project_info_file : Path
        The experiment's ``project_info.json``, copied into the workspace.
    marcus_mcp_url : str
        The Marcus MCP endpoint, exported for the harness.
    register_snippet : str
        The harness's MCP registration one-liner.
    chore_command : str
        The single-shot harness command for one chore.
    max_chores : int
        Upper bound on iterations.
    reap_grace_seconds : int
        Seconds a chore's leftover processes get after SIGTERM before
        SIGKILL. Tests that run the real script pass 0 (#1020).
    chore_gap_seconds : int
        Seconds between one chore ending and the next starting.
    cost_command : str
        The shell command that runs :mod:`runners.session_cost`, for a
        harness whose chore prints a result with the session's token
        totals (issue #1120). The script calls it with ``snapshot`` before
        each chore and ``report`` after it, and never lets either stop the
        session. Empty for a harness that does not report usage; the script
        then says so once and runs the loop as before.
    cost_dir : Optional[Path]
        Where each chore's result and the snapshot are kept. It must be
        outside the worktree, so a result can never be committed into the
        project being built. Required with ``cost_command``.
    cost_provider : str
        The vendor the harness calls, stamped on each reported call.

    Returns
    -------
    str
        The script text.

    Raises
    ------
    ValueError
        If either wait is negative, or ``cost_command`` is given without
        ``cost_dir``.

    Notes
    -----
    With a cost step, ``chore_command`` must write the chore's result to
    ``"$CHORE_RESULT"``, which the script sets before each chore.
    """
    if cost_command and cost_dir is None:
        raise ValueError("cost_dir is required with cost_command")
    for name, value in (
        ("reap_grace_seconds", reap_grace_seconds),
        ("chore_gap_seconds", chore_gap_seconds),
    ):
        if value < 0:
            raise ValueError(f"{name} must be 0 or more, got {value}")
    marker = workspace / SESSION_DONE_MARKER
    chore_marker = workspace / CHORE_DONE_MARKER
    retry_marker = workspace / RETRY_MARKER
    sid = agent["id"]
    if cost_command:
        cost_args = (
            f"--agent {sid} --project-info {project_info_file}"
            f' --url "$MARCUS_MCP_URL" --state "{cost_dir}/before.json"'
            ' --chore "$chore"'
        )
        cost_setup = f'mkdir -p "{cost_dir}"'
        # Before the chore: which of this agent's cards are already done, so
        # the card this chore works can be told from the ones before it.
        cost_before = (
            f'    CHORE_RESULT="{cost_dir}/chore-$chore.json"\n'
            f"    {cost_command} snapshot {cost_args} || true\n"
        )
        # After it: show what the agent said and hand the session's totals
        # to Marcus's cost ledger. A failure here never stops the session.
        cost_after = (
            f"    {cost_command} report {cost_args}"
            f' --result "$CHORE_RESULT" --provider {cost_provider} || true\n'
        )
    else:
        cost_setup = (
            f'echo "[session {sid}] this harness does not report usage;'
            ' nothing is sent to the cost ledger"'
        )
        cost_before = ""
        cost_after = ""
    return f"""#!/bin/bash
[ -f ~/.zshrc ] && source ~/.zshrc
[ -f ~/.bashrc ] && source ~/.bashrc
unset CLAUDECODE CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_SESSION
if [ "$TERM" = "dumb" ] || [ -z "$TERM" ]; then
    export TERM=xterm-256color
fi
export GIT_AUTHOR_NAME="{agent["name"]}"
export GIT_AUTHOR_EMAIL="{sid}@marcus.ai"
export GIT_COMMITTER_NAME="{agent["name"]}"
export GIT_COMMITTER_EMAIL="{sid}@marcus.ai"
REPO="{repo}"
WORKSPACE="{workspace}"
BRANCH="{branch}"

# Teardown is the harness's job, not Marcus's (#628): remove this session's
# worktree when the session goes home, hits the chore cap, or is killed.
# The branch stays so a dead worker's commits remain reachable for the next
# agent (Marcus's recovery path reads it).
# Job control gives each chore its own process group, so a kill of this
# session can stop the harness AND everything it started (test runners,
# dev servers) before the workspace is removed from under them.
set -m
CHORE_PID=""
WAIT_PID=""
# A sleep the signal handler can interrupt: bash defers traps while a
# foreground command runs, so a bare ``sleep`` would hold a killed session
# (and its worktree) for the whole wait (Codex P2 on PR #784).
pause() {{
    sleep "$1" &
    WAIT_PID=$!
    wait "$WAIT_PID" 2>/dev/null
    WAIT_PID=""
}}
# Stop everything left in the chore's process group: the harness itself on
# a kill, or children it started and did not stop (a dev server, a test
# watcher) after it exited normally. Waiting on the harness PID never waits
# for its descendants (Codex P2 x2 on PR #784).
reap_chore() {{
    [ -n "$CHORE_PID" ] || return 0
    kill -TERM -- "-$CHORE_PID" >/dev/null 2>&1 \
        || kill -TERM "$CHORE_PID" >/dev/null 2>&1 || true
    sleep {reap_grace_seconds}
    kill -KILL -- "-$CHORE_PID" >/dev/null 2>&1 || true
    wait "$CHORE_PID" 2>/dev/null
    CHORE_PID=""
}}
# Keep what is uncommitted in the workspace, edits and new files alike, as a
# commit under refs/marcus/leftover/<session>/<chore> (#970). A close with
# nothing committed is accepted by Marcus and rejected by its check, and by
# then this script has cleared the files; whoever redoes the card can bring
# them back with git cherry-pick. What was staged and is no longer what the
# files hold is kept beside it, as <chore>-staged. The launcher's own files are
# left out, and the workspace and its index are not touched.
# Fails when anything could not be saved; the caller must then not clear it.
save_leftover() {{
    # $1: a tree; $2: the ref's last part. Nothing to keep when it is HEAD's.
    [ -n "$1" ] || return 1
    [ "$1" = "$(git rev-parse 'HEAD^{{tree}}')" ] && return 0
    local kept
    kept=$(git commit-tree "$1" -p HEAD \
        -m "Left uncommitted by {sid} at the end of chore $2") \
        && git update-ref "refs/marcus/leftover/{sid}/$2" "$kept" \
        && echo "[session {sid}] uncommitted files kept at" \
            "refs/marcus/leftover/{sid}/$2"
}}
leftover_trees() {{
    # Prints the tree of what is staged, then of what the files hold. A merge
    # left in conflict stages no one version, so its files stand for both.
    export GIT_INDEX_FILE="$1"
    local staged=""
    # It names files in conflict on its standard output, whatever -q says.
    git reset -q HEAD -- project_info.json ':(glob).marcus_*' >/dev/null \
        || return 1
    if [ -z "$(git ls-files -u)" ]; then
        staged=$(git write-tree) || return 1
    fi
    git add -A -- . ':(exclude)project_info.json' ':(exclude).marcus_*' \
        >/dev/null || return 1
    local held
    held=$(git write-tree) || return 1
    echo "${{staged:-$held}} $held"
}}
keep_leftovers() {{
    cd "$WORKSPACE" 2>/dev/null || return 0
    local index trees staged held
    index="$(git rev-parse --absolute-git-dir)/marcus-leftover-index" \
        && cp "$(git rev-parse --git-path index)" "$index" \
        && trees=$(leftover_trees "$index" 2>/dev/null)
    rm -f "$index"
    read -r staged held <<< "$trees"
    if save_leftover "$held" "$1" \
            && {{ [ "$staged" = "$held" ] \
                || save_leftover "$staged" "$1-staged"; }}; then
        return 0
    fi
    echo "[session {sid}] uncommitted files could not be kept;" \
        "they stay in $WORKSPACE"
    return 1
}}
cleanup() {{
    trap - EXIT HUP TERM INT
    # Every direct child first (a pause's sleep whose pid was not yet
    # recorded when the signal landed, or the harness itself), then the
    # chore's whole process group.
    pkill -TERM -P $$ >/dev/null 2>&1
    [ -n "$WAIT_PID" ] && kill "$WAIT_PID" >/dev/null 2>&1
    reap_chore
    keep_leftovers "${{chore:-0}}" || return
    cd "$REPO" 2>/dev/null || exit 0
    git worktree remove --force "$WORKSPACE" >/dev/null 2>&1 || true
    git worktree prune >/dev/null 2>&1 || true
    echo "[session {sid}] worktree removed: $WORKSPACE"
}}
on_signal() {{
    echo "[session {sid}] killed, tearing down"
    cleanup
    exit 143
}}
trap cleanup EXIT
trap on_signal HUP TERM INT

# Start a new card from a clean tree. The workspace now outlives the chore
# (ADR-0012 D1), so anything a previous chore left uncommitted would
# otherwise still be there — and a worker that hands a task back with a
# blocker is not asked to commit or clean up. Those leftovers would be
# committed into the NEXT card's range and land on main with it, which is
# exactly what per-card landing exists to prevent (Codex P1 on PR #791).
# Only at a card boundary: a chore that still holds its task keeps its tree.
clean_tree() {{
    cd "$WORKSPACE" || exit 1
    if [ -n "$(git status --porcelain)" ]; then
        # The files are the only copy: stop here rather than clear them. No
        # card is held, so the other sessions go on.
        keep_leftovers "$((chore - 1))" || exit 1
        git reset -q --hard >/dev/null 2>&1 || true
        git clean -qfd >/dev/null 2>&1 || true
    fi
}}

# Start a new card on exactly what main holds (#969). No card is held here,
# so nothing on this branch that is not on main is this session's current
# work: it was handed back, was rejected, or still waits for its check. The
# commit made here keeps those commits in the branch's history (the recovery
# path reads them) and takes none of their files, so main never conflicts
# with an attempt another session has since redone.
# The commit the card starts on is then named, refs/marcus/start/<branch>/
# <chore>, and the verifier measures the card's work from it (#971). It is
# main's own commit or one made here, never one a card reported: otherwise a
# card closed with an empty commit would look like one with no commit.
start_from_main() {{
    cd "$WORKSPACE" || exit 1
    local main_at fresh
    # Read once: main can move while this runs.
    main_at=$(git rev-parse main)
    if git merge-base --is-ancestor HEAD "$main_at"; then
        git merge -q --ff-only "$main_at" >/dev/null 2>&1 || true
    else
        fresh=$(git commit-tree "$main_at^{{tree}}" -p HEAD -p "$main_at" \
            -m "Start the next card from main") \
            && git reset -q --hard "$fresh"
    fi
    if ! git diff --quiet "$main_at" HEAD; then
        echo "[session {sid}] could not start from main; left for the agent"
    fi
    git update-ref "refs/marcus/start/$BRANCH/$chore" HEAD \
        || echo "[session {sid}] could not record where this card starts"
    cp {project_info_file} ./project_info.json
}}

# Pull main after a wait (ADR-0012 D1, #1151), when a card might still be
# held. Nothing mechanical ever resolves a conflict (D2): a merge that
# conflicts is aborted and left for the agent, which merges main itself as
# its contract says and resolves deliberately.
pull_main() {{
    cd "$WORKSPACE" || exit 1
    if ! git merge main --no-edit >/dev/null 2>&1; then
        git merge --abort >/dev/null 2>&1 || true
        echo "[session {sid}] main conflicts with this branch; left for the agent"
    fi
}}

cd "$WORKSPACE" || exit 1
rm -f {marker} {chore_marker} {retry_marker}
echo "=========================================="
echo "SESSION {agent["name"].upper()}"
echo "ID: {sid}"
echo "Branch: {branch} (isolated worktree)"
echo "Working Directory: $(pwd)"
echo "=========================================="
cp {project_info_file} ./project_info.json
MARCUS_MCP_URL="{marcus_mcp_url}"
{register_snippet}
{cost_setup}
chore=0
waited=0
while true; do
    chore=$((chore + 1))
    echo ""
    echo "[session {sid}] chore $chore"
    if [ -f {chore_marker} ] || [ $chore -eq 1 ]; then
        # A new card is starting: the previous chore ended holding no task
        # (accepted, or handed back), or this is the session's first chore.
        rm -f {chore_marker}
        clean_tree
        start_from_main
        echo "[session {sid}] starting a new card on {branch}"
    elif [ $waited -eq 1 ]; then
        # The last chore found no card, so none is held and the next one must
        # start on what has landed since (#1151). Uncommitted files are left
        # alone, in case a worker asked to wait while still holding a card.
        pull_main
        echo "[session {sid}] no card held; looking again on {branch}"
    else
        # The chore ended while still holding its task (Marcus asked for
        # fixes, or the chore died). Resume on the tree as it stands: pulling
        # main under a half-finished card is the agent's call, not ours.
        echo "[session {sid}] resuming the held task on {branch}"
    fi
    waited=0
{cost_before}    # The harness runs as a background job we wait on: a kill of this
    # session is handled at once (bash defers traps while a foreground
    # command runs), and with job control on the job is its own process
    # group, so the trap can stop the harness and its children before
    # removing the worktree.
    {chore_command} &
    CHORE_PID=$!
    wait "$CHORE_PID"
    rc=$?
    reap_chore
    echo "[session {sid}] chore $chore ended rc=$rc"
{cost_after}    if [ -f {marker} ]; then
        echo "[session {sid}] board drained, going home"
        break
    fi
    if [ $chore -ge {max_chores} ]; then
        echo "[session {sid}] chore cap {max_chores} reached, stopping"
        break
    fi
    # No task this chore: the worker left the server's retry_after_seconds
    # in the retry marker and exited; wait here, outside the model.
    if [ -f {retry_marker} ]; then
        wait_s=$(tr -dc '0-9' < {retry_marker} | head -c 6)
        rm -f {retry_marker}
        [ -z "$wait_s" ] && wait_s=30
        [ "$wait_s" -gt {MAX_RETRY_WAIT_SECONDS} ] && wait_s={MAX_RETRY_WAIT_SECONDS}
        echo "[session {sid}] no task; waiting ${{wait_s}}s before the next chore"
        pause "$wait_s"
        waited=1
        continue
    fi
    pause {chore_gap_seconds}
done
echo "=========================================="
echo "{agent["name"]} - session over"
echo "=========================================="
"""


class SessionLauncher:
    """Start N sessions for one experiment and wait for them to go home.

    Parameters
    ----------
    config : Any
        An ``ExperimentConfig`` (or a stand-in with the same attributes:
        ``project_name``, ``project_spec_file``, ``project_options``,
        ``agents``, ``experiment_dir``, ``implementation_dir``,
        ``prompts_dir``, ``project_info_file``).
    templates_dir : Path
        The experiments ``templates`` directory.
    sessions : int
        How many sessions to start.
    epictetus : bool
        Keep the tmux session alive after the run.
    agent_model : Optional[str]
        Model override passed to the harness.
    harness : Optional[str]
        Harness name override.
    max_chores : int
        Per-session chore cap.
    wait : bool
        Wait for every session to exit before returning.
    poll_seconds : int
        How often to check on the sessions while waiting.
    host : Optional[WorkerHost]
        Injected for tests; built from ``config`` otherwise.
    mcp_factory : Optional[Callable[[float], Any]]
        Returns an MCP client for a timeout; injected for tests.
    sleep : Callable[[float], None]
        Injected for tests.
    contract_path : Optional[Path]
        The worker contract written into the instruction files; defaults to
        ``prompts/Agent_prompt.md`` in the Marcus checkout.

    Notes
    -----
    Every run turns the kernel's ``verification_cards`` option on and starts
    one verifier from marcus-software beside the sessions: it checks each
    builder's card and puts the work on ``main``, which the kernel does not
    (#967, #969). ``config.verification`` holds its settings
    (:func:`runners.verification.parse_verification`).
    """

    def __init__(
        self,
        config: Any,
        templates_dir: Path,
        sessions: int,
        *,
        epictetus: bool = False,
        agent_model: Optional[str] = None,
        harness: Optional[str] = None,
        max_chores: int = DEFAULT_MAX_CHORES,
        wait: bool = True,
        poll_seconds: int = 15,
        host: Optional[Any] = None,
        mcp_factory: Optional[Callable[[float], Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
        contract_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.templates_dir = Path(templates_dir)
        self.sessions = sessions
        self.epictetus = epictetus
        self.max_chores = max_chores
        self.wait = wait
        self.poll_seconds = poll_seconds
        self.sleep = sleep
        self.host = host or WorkerHost(config, agent_model=agent_model, harness=harness)
        self.session_template = self.templates_dir / "session_prompt.md"
        self.contract_path = Path(contract_path) if contract_path else CANONICAL_PROMPT
        self._mcp_factory = mcp_factory or (
            lambda timeout: MarcusMCPClient(self.host.marcus_mcp_url, timeout=timeout)
        )
        self.project_info: Dict[str, Any] = {}
        self.verification: Dict[str, Any] = getattr(
            config, "verification", None
        ) or parse_verification(None)
        self.planned: List[Dict[str, Any]] = []
        self.runner_log = Path(self.config.experiment_dir) / "logs" / RUNNER_LOG_NAME

    def say(self, message: str) -> None:
        """Print a progress line and mirror it to ``logs/runner.log``.

        The launcher is usually run in the background, so its stdout is not
        in front of the operator; the log file is what ``tail -f`` follows.

        Parameters
        ----------
        message : str
            The line to emit.
        """
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        print(line)
        try:
            self.runner_log.parent.mkdir(parents=True, exist_ok=True)
            with open(self.runner_log, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError as exc:  # the log is an aid, never the run
            print(f"  (runner.log unavailable: {exc})")

    # ---------------------------------------------------------------- setup

    def preflight(self) -> bool:
        """Check the harness, the endpoint and the verifier before anything starts."""
        binary = getattr(self.host.harness_impl, "binary", self.host.harness)
        if shutil.which(binary) is None:
            print(f"Error: harness CLI {binary!r} is not on PATH")
            for line in self.host.harness_impl.install_hint(self.host.marcus_mcp_url):
                print(line)
            return False
        if not check_mcp_health(self.host.marcus_mcp_url):
            print(f"Error: Marcus MCP is not reachable at {self.host.marcus_mcp_url}")
            return False
        python = self.verification["python"]
        # The review came with a later version, and an older verifier would
        # stop at an option it does not know.
        needed = REVIEW_MODULE if self.verification["review"] else VERIFIER_MODULE
        if not self.has_cards():
            needed += f", {PLANNER_MODULE}"
        try:
            found = subprocess.run(
                [python, "-c", f"import {needed}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            ok = found.returncode == 0
            lines = [] if ok else str(found.stderr or "").strip().splitlines()
            why = lines[-1] if lines else f"exit {found.returncode}"
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok, why = False, str(exc)
        if not ok:
            print(
                "Error: a run needs marcus-software, which plans the project and "
                f"puts the finished work on main, and {python} cannot import "
                f"{needed} ({why}). Install its newest version with:\n"
                f"  {python} -m pip install --upgrade {MARCUS_SOFTWARE_SOURCE}\n"
                "or set verification.python in config.yaml to an interpreter "
                "that has it."
            )
            return False
        if self.verification["review"] and shutil.which(REVIEW_PROGRAM) is None:
            self.say(
                f"The code will not be reviewed: the review asks a model through "
                f"Claude Code, and there is no {REVIEW_PROGRAM!r} program on PATH. "
                "The check commands still run. Set verification.review to false "
                "in config.yaml to say so on purpose."
            )
            self.verification["review"] = False
        return True

    def init_git(self) -> None:
        """Initialise the implementation repository on ``main`` with a commit.

        ``--init`` runs ``git init`` but commits nothing, and ``git worktree
        add -b`` needs a commit to branch from. The old flow got one from
        the project-creator agent; the launcher makes it itself.
        """
        repo = self.config.implementation_dir
        if not (repo / ".git").exists():
            print("[Setup] Initializing git repository...")
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(
                ["git", "checkout", "-b", "main"],
                cwd=repo,
                check=True,
                capture_output=True,
            )
        head = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if head.returncode != 0:
            subprocess.run(
                ["git", "commit", "--allow-empty", "-m", "Initial commit"],
                cwd=repo,
                check=True,
                capture_output=True,
            )
            print("  Git repository initialized on main with an initial commit")
        else:
            print("[Setup] Git repository already initialized")

    def commit_scaffold(self) -> None:
        """Commit whatever ``create_project`` wrote (design docs, scaffold, contract).

        Sessions branch from ``main`` and merge it before every chore, so the
        project's starting files must be on ``main`` before the first
        worktree is cut. The creator agent used to make this commit.
        """
        repo = self.config.implementation_dir
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        committed = subprocess.run(
            ["git", "commit", "-q", "-m", "Initial commit: Marcus project created"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if committed.returncode == 0:
            print("  Project scaffold committed on main")
        else:
            print("  Nothing new to commit on main")

    def write_instruction_files(self) -> List[Path]:
        """Write the worker contract into every harness's instruction file.

        The launcher keeps this one job of the old runner: Codex and Gemini
        workers read ``AGENTS.md`` / ``GEMINI.md`` from the directory they
        run in (Claude reads ``CLAUDE.md``), and a worker that finds no
        instructions silently does nothing. The file is the canonical
        ``prompts/Agent_prompt.md``, exactly what the README tells operators
        to copy; the per-chore prompt is only a header that points at it.
        The files are committed with the scaffold, so every worktree has
        them.
        """
        contract = self.contract_path.read_text()
        filenames: set[str] = set()
        for impl in HARNESSES.values():
            filenames.update(impl.workflow_files)
        written: List[Path] = []
        for filename in sorted(filenames):
            target = self.config.implementation_dir / filename
            target.write_text(contract)
            written.append(target)
            print(f"  Session contract written to {target}")
        return written

    # -------------------------------------------------------------- project

    def create_project_options(self) -> Dict[str, Any]:
        """Return the ``create_project`` options, with the run's verification.

        Returns
        -------
        Dict[str, Any]
            The options :func:`build_create_project_options` builds, with the
            kernel's ``verification_cards`` option; builder cards are offered
            to the planned sessions' roles.

        Raises
        ------
        ValueError
            When the verification settings cannot be used with this run.
        """
        option = verification_cards_option(
            self.verification, builder_roles(self.planned)
        )
        return build_create_project_options(
            self.config.project_options,
            self.config.implementation_dir,
            self.config.project_info_file,
            verification_cards=option,
        )

    def has_cards(self) -> bool:
        """Say whether the config lists the cards, so that nothing is planned."""
        return (self.config.project_options or {}).get("tasks") is not None

    def plan_project(
        self, options: Dict[str, Any], timeout: float
    ) -> Optional[Dict[str, Any]]:
        """Have marcus-software's planner make the project from the description.

        Marcus itself takes a list of cards only (issue #992). The planner asks
        the language model that Marcus's configuration file names.

        Parameters
        ----------
        options : Dict[str, Any]
            The ``create_project`` options.
        timeout : float
            Seconds it may take.

        Returns
        -------
        Optional[Dict[str, Any]]
            Marcus's reply to the planner, or what went wrong.
        """
        folder = Path(self.config.experiment_dir)
        options_file = folder / PLANNER_OPTIONS_NAME
        options_file.write_text(json.dumps(options, indent=2))
        log_file = folder / "logs" / PLANNER_LOG_NAME
        log_file.parent.mkdir(parents=True, exist_ok=True)
        command = [
            str(self.verification["python"]),
            "-m",
            PLANNER_MODULE,
            "--url",
            self.host.marcus_mcp_url,
            "--name",
            self.config.project_name,
            "--project-root",
            str(self.config.implementation_dir),
            "--options",
            f"@{options_file}",
        ]
        settings = marcus_config_file()
        if settings.exists():
            command += ["--config", str(settings.resolve())]
        command.append(f"@{Path(self.config.project_spec_file).resolve()}")
        self.say(
            f"[Project] planning '{self.config.project_name}' (this takes a few "
            f"minutes); follow it with: tail -f {log_file}"
        )
        try:
            with open(log_file, "w", encoding="utf-8") as log:
                planned = subprocess.run(
                    command,
                    cwd=folder,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    text=True,
                    check=False,
                    timeout=timeout,
                )
            reply = json.loads(planned.stdout)
        except subprocess.TimeoutExpired:
            return {
                "error": f"the planner was stopped after {timeout:.0f} seconds; "
                "raise timeouts.project_creation in config.yaml for a large project"
            }
        except (OSError, ValueError) as error:
            return {"error": f"the planner gave no answer ({error}); see {log_file}"}
        return dict(reply) if isinstance(reply, dict) else {"error": str(reply)}

    def create_project(self) -> bool:
        """Create the project and make sure ``project_info.json`` exists.

        The config's own cards go to Marcus as they are; a description goes to
        the planner first.

        Returns
        -------
        bool
            True when the project exists and its info file is on disk.
        """
        get_timeout = getattr(self.config, "get_timeout", None)
        timeout = float(
            get_timeout("project_creation", int(CREATE_PROJECT_TIMEOUT_SECONDS))
            if callable(get_timeout)
            else CREATE_PROJECT_TIMEOUT_SECONDS
        )
        options = self.create_project_options()
        if self.has_cards():
            mcp = self._mcp_factory(timeout)
            if not mcp.connect():
                print("Error: could not open an MCP session with Marcus")
                return False
            print(f"[Project] create_project '{self.config.project_name}'...")
            result = mcp.call_tool(
                "create_project",
                {
                    "description": Path(self.config.project_spec_file).read_text(),
                    "project_name": self.config.project_name,
                    "options": options,
                },
            )
        else:
            result = self.plan_project(options, timeout)
        if not result or not result.get("success"):
            why = (result or {}).get("error") or result
            self.say(f"Error: the project was not created: {why}")
            if paid := (result or {}).get("cost"):
                tokens = sum(
                    call.get("input_tokens", 0) + call.get("output_tokens", 0)
                    for call in paid
                )
                self.say(
                    f"  The planner asked the model {len(paid)} times by then, "
                    f"{tokens} tokens."
                )
            return False
        for warning in result.get("warnings") or []:
            self.say(f"  Warning: {warning}")
        self.project_info = {
            "project_id": result.get("project_id", ""),
            "board_id": (result.get("board") or {}).get(
                "board_id", result.get("board_id", "")
            ),
            "tasks_created": result.get("tasks_created", 0),
            "recommended_agents": result.get("recommended_agents", 0),
        }
        info_file = Path(self.config.project_info_file)
        if not info_file.exists():
            info_file.parent.mkdir(parents=True, exist_ok=True)
            info_file.write_text(json.dumps(self.project_info, indent=2))
        print(
            f"  Project {self.project_info['project_id']} created: "
            f"{self.project_info['tasks_created']} tasks"
        )
        return True

    # ------------------------------------------------------------- sessions

    def launch_session(self, agent: Dict[str, Any]) -> str:
        """Create the session's worktree, prompt and script, and start it.

        Parameters
        ----------
        agent : Dict[str, Any]
            A planned session identity.

        Returns
        -------
        str
            The tmux pane id running the session.
        """
        branch = f"marcus/{agent['id']}"
        workspace = Path(self.config.experiment_dir) / "worktrees" / agent["id"]
        self.host.create_worktree(agent["id"], branch, workspace)
        if self.host.harness_impl.needs_pretrust_directory:
            self.host.pretrust_directory(workspace)
        prompt = render_session_prompt(
            agent, workspace, branch, self.session_template.read_text()
        )
        prompt_file = Path(self.config.prompts_dir) / f"{agent['id']}.txt"
        prompt_file.write_text(prompt)
        # A harness whose chore prints the session's totals gets a result
        # file and a cost step (issue #1120). The files live in the run's
        # folder, not the worktree, so they can never be committed.
        reports_usage = self.host.harness_impl.reports_usage is True
        cost_dir = Path(self.config.experiment_dir) / "session-costs" / agent["id"]
        script = build_session_script(
            agent=agent,
            workspace=workspace,
            branch=branch,
            repo=Path(self.config.implementation_dir),
            project_info_file=Path(self.config.project_info_file),
            marcus_mcp_url=self.host.marcus_mcp_url,
            register_snippet=self.host.build_mcp_register_snippet(),
            chore_command=self.host.build_agent_command(
                workspace,
                prompt_file,
                print_mode=True,
                result_file='"$CHORE_RESULT"' if reports_usage else None,
            ),
            max_chores=self.max_chores,
            cost_command=session_cost_command() if reports_usage else "",
            cost_dir=cost_dir if reports_usage else None,
            cost_provider=str(self.host.harness_impl.provider),
        )
        script_file = Path(self.config.prompts_dir) / f"{agent['id']}.sh"
        script_file.write_text(script)
        script_file.chmod(0o755)
        pane_id = self.host.start_window(script_file, agent["name"])
        self.say(f"Session {agent['id']} started in pane {pane_id}")
        return pane_id

    def check_the_checks(self) -> bool:
        """Run the check commands once on ``main`` before any builder starts (#1149).

        A command that fails on the starting project (not installed, the
        wrong language) would decide every check for the wrong reason, so
        the run stops here, before a session or the
        verifier is started and before builders spend anything. The project
        and its board are left as they are. What no command tests is said
        first, so a run that checks nothing never looks like one that does.

        A new app has no tests yet, so a test command that finds none is
        accepted here, and only here: the verifier sends back a finished
        card on which it finds none (#1168).

        Returns
        -------
        bool
            True when every command exits 0 or finds no tests in a new
            project, or there is no command.
        """
        for gap in untested_work(self.verification):
            self.say(f"[Verification] {gap}")
        commands = commands_to_check(self.verification)
        if not commands:
            return True
        self.say(f"[Verification] checking {len(commands)} check command(s) on main")
        failures = check_commands(Path(self.config.implementation_dir), commands)
        if not failures:
            self.say("[Verification] every check command passed on main")
            return True
        broken = [f for f in failures if not f.get("no_tests_yet")]
        for failure in failures:
            if failure.get("no_tests_yet"):
                self.say(
                    f"[Verification] {failure['command']!r} found no tests on main. "
                    "The project is new, so the run goes on; from now on, a "
                    "finished card on which it finds no tests is sent back"
                )
        if not broken:
            return True
        for failure in broken:
            code = failure["exit_code"]
            self.say(
                f"[Verification] {failure['command']!r} "
                f"{'timed out' if code is None else f'failed with exit {code}'} "
                "on main:"
            )
            for line in str(failure["output_tail"]).splitlines()[-15:]:
                self.say(f"    {line}")
        self.say(
            "[Verification] stopping before any builder starts: a check command "
            "must pass on the starting project, or every check would be decided "
            "for the wrong reason. Fix the commands in config.yaml and start a "
            "new run. Never make a command pass when it finds no tests."
        )
        return False

    def launch_verifier(self) -> str:
        """Start the verifier in its own window, against the new project.

        Returns
        -------
        str
            The tmux pane id running the verifier.
        """
        script = build_verifier_script(
            python=self.verification["python"],
            marcus_mcp_url=self.host.marcus_mcp_url,
            project_id=str(self.project_info.get("project_id", "")),
            repo=Path(self.config.implementation_dir),
            log_file=Path(self.config.experiment_dir) / "logs" / VERIFIER_LOG_NAME,
            review=self.verification["review"],
            review_model=self.verification.get("review_model"),
        )
        # Its own folder: sessions write prompts/<agent id>.sh, so a builder
        # with the id "verifier" would overwrite a script kept there (Codex P2
        # on #1148).
        script_file = Path(self.config.experiment_dir) / "verifier" / "verifier.sh"
        script_file.parent.mkdir(parents=True, exist_ok=True)
        script_file.write_text(script)
        script_file.chmod(0o755)
        pane_id = self.host.start_window(script_file, "Verifier")
        self.say(
            f"Verifier started in pane {pane_id}; its log is "
            f"logs/{VERIFIER_LOG_NAME}"
        )
        return pane_id

    def _ask(self, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call one of Marcus's tools for the report; an empty dict when it fails."""
        try:
            mcp = self._mcp_factory(30.0)
            if not mcp.connect():
                return {}
            reply = mcp.call_tool(tool, arguments)
        except Exception:  # noqa: BLE001 - a report must never fail the run
            return {}
        return reply if isinstance(reply, dict) else {}

    def _notes_on(self, cards: List[str]) -> Dict[str, Any]:
        """Return the note each card carries for its next agent.

        It says how often the card was sent back, by whom and why.

        Parameters
        ----------
        cards : List[str]
            The ids of the builders' cards. A check has no redo of its own:
            it only goes back with the work it checks.

        Returns
        -------
        Dict[str, Any]
            ``recovery_info`` by card id, for the cards that have one.
        """
        notes: Dict[str, Any] = {}
        for card in cards:
            context = self._ask("get_task_context", {"task_id": card}).get("context")
            note = context.get("recovery_info") if isinstance(context, dict) else None
            if note:
                notes[card] = note
        return notes

    def set_aside_earlier_run(self) -> None:
        """Rename what an earlier run in this folder left of its verdict.

        Done before anything can stop the run: a launch that fails has no
        result, and must not be read as the last one that had (Codex P2 on
        #1209). The names end in when the files were last written.
        """
        folder = Path(self.config.experiment_dir)
        for left in (folder / RESULT_FILE_NAME, folder / "logs" / VERIFIER_LOG_NAME):
            if left.exists():
                written = time.localtime(left.stat().st_mtime)
                stamp = time.strftime("%Y%m%d-%H%M%S", written)
                left.replace(left.with_name(f"{left.stem}-until-{stamp}{left.suffix}"))

    def _verifier_log(self) -> str:
        """Return the verifier's log, or an empty string when it wrote none."""
        log = Path(self.config.experiment_dir) / "logs" / VERIFIER_LOG_NAME
        try:
            return log.read_text(errors="replace")
        except OSError:
            return ""

    def final_report(self) -> RunResult:
        """Say what the run came to, and keep it in ``result.json``.

        The board is asked for this run's own project: without its id Marcus
        describes the server's active one, which another run may have made.

        Returns
        -------
        RunResult
            The verdict (:mod:`runners.run_report`).
        """
        project_id = str(self.project_info.get("project_id") or "")
        named = {"project_id": project_id} if project_id else {}
        project = self._ask("get_project_status", named).get("project")
        history = self._ask("query_project_history", {**named, "query_type": "tasks"})
        rows = history.get("data")
        cards = {
            str(row.get("task_id")): row
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, dict)
        }
        outcomes = read_outcomes(self._verifier_log())
        checks = {str(o["card"]) for o in outcomes if o.get("card")}
        if isinstance(project, dict):
            keys = ("total_tasks", "completed", "in_progress", "blocked")
            counts = {k: project.get(k) for k in keys}
            self.say(f"[Board] {json.dumps(counts, default=str)}")
            # Record-only collision counting (ADR-0012 D11): two workers held
            # the same chore at once this often. Printed only when it happened,
            # so a clean run stays quiet and a dirty one cannot be missed.
            collisions = project.get("epoch_collisions") or 0
            if collisions:
                self.say(
                    f"[Collisions] {collisions} completion(s) arrived under a "
                    "superseded lease epoch (observed, not fenced; ADR-0012 D11)"
                )
        result = judge(
            project if isinstance(project, dict) else None,
            outcomes,
            {card: str(row.get("name")) for card, row in cards.items()},
            self._notes_on([card for card in cards if card not in checks]),
            # A check waits for the one card that it is about.
            {
                check: str(cards[check]["dependencies"][0])
                for check in checks & cards.keys()
                if len(cards[check].get("dependencies") or []) == 1
            },
        )
        for line in lines_for(result):
            self.say(line)
        kept = {"project_id": project_id, **result.to_json()}
        (Path(self.config.experiment_dir) / RESULT_FILE_NAME).write_text(
            json.dumps(kept, indent=2) + "\n"
        )
        return result

    def wait_for_sessions(
        self, pane_ids: List[str], verifier_pane: Optional[str] = None
    ) -> None:
        """Block until every pane has exited, reporting now and then.

        Parameters
        ----------
        pane_ids : List[str]
            The sessions' panes.
        verifier_pane : Optional[str]
            The verifier's pane, when the run has one. It is waited on like a
            session, and is never restarted; if it exits while sessions are
            still working, the launcher says so once, because every check it
            has not closed holds the cards after it.
        """
        panes = pane_ids + ([verifier_pane] if verifier_pane else [])
        warned = False
        while True:
            alive = self.host.count_live_panes(panes)
            if alive == 0:
                return
            if verifier_pane and not warned:
                if self.host.count_live_panes([verifier_pane]) == 0:
                    warned = True
                    # One that drained the board went home; the last sessions
                    # are about to hear the same.
                    if not went_home(self._verifier_log()):
                        self.say(
                            "[Verifier] the verifier has stopped while sessions are "
                            f"still working; see logs/{VERIFIER_LOG_NAME}. Check "
                            "cards it has not closed will hold the cards after them."
                        )
            self.say(f"[Sessions] {alive} of {len(panes)} still working")
            self.sleep(self.poll_seconds)

    def teardown(self) -> None:
        """Kill the tmux session unless the run is kept for inspection."""
        if self.epictetus:
            self.say(
                "Epictetus mode: tmux session kept alive: "
                f"tmux attach -t {self.host.tmux_session}"
            )
            return
        self.host.kill_session()
        self.say(f"Tmux session '{self.host.tmux_session}' terminated.")

    # ------------------------------------------------------------------ run

    def run(self) -> bool:
        """Create the project, start the sessions, wait for them, judge the run.

        Returns
        -------
        bool
            True when the run is a success: every card done and checked. A run
            that is not waited for has no verdict, and True says that its
            sessions were started.
        """
        print("=" * 60)
        print("Marcus session run")
        print("=" * 60)
        print(f"Experiment: {self.config.experiment_dir}")
        print(f"Project: {self.config.project_name}")
        print(f"Sessions: {self.sessions}  Harness: {self.host.harness}")
        # Said every time: without a model named in config.yaml, on the command
        # line or in Marcus's config, the harness takes its own default, and
        # three real runs were on the wrong model unnoticed (#1194).
        model = (
            self.host.agent_model or f"not set, so {self.host.harness}'s own default"
        )
        print(f"Builders' model: {model}")
        self.set_aside_earlier_run()
        if not self.preflight():
            return False
        self.planned = plan_sessions(self.config.agents, self.sessions)
        try:
            # The options are checked before anything is made: a builder
            # holding the verifier's role stops the run here (#967).
            self.create_project_options()
        except ValueError as exc:
            print(f"Error: {exc}")
            return False
        self.init_git()
        self.write_instruction_files()
        if Path(self.config.project_info_file).exists():
            Path(self.config.project_info_file).unlink()
        if not self.create_project():
            return False
        self.commit_scaffold()
        if not self.check_the_checks():
            return False
        self.host.create_tmux_session()
        if self.host.harness_impl.needs_pretrust_directory:
            self.host.pretrust_directory(Path(self.config.implementation_dir))
        verifier_pane = self.launch_verifier()
        pane_ids = [self.launch_session(agent) for agent in self.planned]
        self.say(
            f"[Sessions] {len(pane_ids)} started; attach with: "
            f"tmux attach -t {self.host.tmux_session}"
        )
        self.say(f"[Sessions] follow this log with: tail -f {self.runner_log}")
        if not self.wait:
            return True
        self.wait_for_sessions(pane_ids, verifier_pane)
        result = self.final_report()
        self.say("[Sessions] all sessions have gone home")
        self.teardown()
        return result.result == SUCCESS
