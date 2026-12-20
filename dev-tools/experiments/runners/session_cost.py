"""Report what a worker session spent to Marcus's cost ledger (issue #1120).

A software-building run's model calls are made by the command-line AI tool
inside each worker session, and nothing told Marcus about them. They reached
the cost ledger only when a dashboard happened to read the tool's private log
files, whose format the vendor says can change in any release.

Claude Code prints a session's totals when it is asked to
(``claude --print --output-format json``): a result object whose
``modelUsage`` has, per model, the token counts for the whole invocation and
the tool's own dollar figure. The session script
(:func:`runners.session_launcher.build_session_script`) keeps each chore's
result in a file and calls this module twice around the chore:

``snapshot``
    Before the chore, ask the board which of the agent's cards are already
    done, and write that down with the chore's number. A snapshot that
    fails leaves "unknown" behind, and the report uses a snapshot only when
    it names the same chore, so one chore's reading never stands in for
    another's.
``report``
    After the chore, show what the agent said, work out which card the chore
    worked from the board, and hand the session's totals to the kernel's
    ``report_cost`` tool (kernel contract 2.5.0, issue #1116). Each record also
    carries the one-hour cache writes and ``aggregate`` (kernel contract 2.6.0,
    issue #1131); a 2.5 kernel refuses such a record and names the field.

The card is read from the board and never guessed. A card assigned to the
agent that was not done before the chore is the card that chore worked.
Exactly one such card is charged; none means the session held no card, which
is the truth for a session that asked for work and got none; more than one
cannot be split, so no card is charged and the output says so.

Nothing here may stop a session. Every failure is a printed line and an exit
status of zero.

This module makes its one call with the launcher's own client. The launcher
moves to ``marcus-software`` at step 75 (issue #1002) and takes
``marcus-toolkit``'s client then.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from runners.marcus_client import MarcusMCPClient

#: The kernel tool the totals are handed to, and the contract that added it.
REPORT_TOOL = "report_cost"

#: How long one call to Marcus may take. Handing out a card holds the server
#: for about 21 seconds with a real model (#1131), so 10 was not enough.
TIMEOUT_SECONDS = 60.0

#: How many times a connect, and a report that got no reply, are tried. A
#: report is safe to send again: the kernel counts a call with the same seq
#: (the session id and the model) once.
CONNECT_ATTEMPTS = 4
REPORT_ATTEMPTS = 3

#: Seconds to wait before each try after the first.
RETRY_PAUSES = (2.0, 5.0, 10.0)

#: The file beside each session's snapshot that keeps every ``[cost]`` line,
#: so the run's record outlives the session's tmux pane (#1131).
LOG_NAME = "cost.log"
SINCE_CONTRACT = "2.5.0"
#: The label on each record's ``api`` field: one row is a whole session.
SESSION_API = "claude-code-session"
#: Whose price table produced the record's ``usd``.
PRICED_BY = "claude-code"
#: The kernel's name for each count and Claude Code's name for it.
_COUNTS: Tuple[Tuple[str, str, bool], ...] = (
    ("input_tokens", "inputTokens", True),
    ("output_tokens", "outputTokens", True),
    ("cache_read_tokens", "cacheReadInputTokens", False),
    ("cache_creation_tokens", "cacheCreationInputTokens", False),
    # Claude Code writes its cache with the one-hour lifetime, which costs
    # twice the input price, so the ledger must know how much (#1131).
    ("cache_creation_1h_tokens", "cacheCreationEphemeral1hInputTokens", False),
)

Say = Callable[[str], None]

#: Waits between tries; the tests replace it so that they never sleep.
_pause: Callable[[float], None] = time.sleep


def _pause_before(attempt: int) -> None:
    """Wait before try number ``attempt`` (the first try waits for nothing)."""
    if attempt > 0:
        _pause(RETRY_PAUSES[min(attempt - 1, len(RETRY_PAUSES) - 1)])


def parse_result(text: str) -> Optional[Dict[str, Any]]:
    """Read the result a Claude Code chore printed.

    Parameters
    ----------
    text : str
        Everything the chore wrote to standard output.

    Returns
    -------
    Optional[Dict[str, Any]]
        The result object, or ``None`` when the output holds none: a chore
        run in text mode, an empty file, or a tool that died first. A line
        of noise before the result is skipped.
    """
    candidates = [text] + [line for line in reversed(text.splitlines()) if line]
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, dict) and parsed.get("type") == "result":
            return parsed
    return None


def _count(usage: Dict[str, Any], name: str, required: bool) -> Optional[int]:
    """Return one token count, or ``None`` when it is missing or invalid.

    Parameters
    ----------
    usage : Dict[str, Any]
        One model's entry of ``modelUsage``.
    name : str
        Claude Code's name for the count.
    required : bool
        Whether the count must be present. A cache count that is absent or
        null is zero; an input or output count is never assumed.

    Returns
    -------
    Optional[int]
        The count, or ``None`` when the entry cannot be trusted.
    """
    value = usage.get(name)
    if value is None:
        return None if required else 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return int(value)


def call_records(
    result: Dict[str, Any], provider: str, at: str
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Turn a session's result into call records for ``report_cost``.

    Parameters
    ----------
    result : Dict[str, Any]
        The result object the chore printed.
    provider : str
        The vendor the harness calls, for example ``anthropic``.
    at : str
        When the session ended, as ISO 8601 text.

    Returns
    -------
    Tuple[List[Dict[str, Any]], List[str]]
        One record per model that used tokens, ordered by model name, and
        one note per model that was left out because a count was missing or
        invalid. A count read as zero would understate what the session
        cost, so such a model is named and not reported.

    Notes
    -----
    Each record's ``seq`` is the session id and the model, so the same
    session reported twice is counted once. A result with no session id
    gets a fingerprint of its own content in its place.
    """
    usage_by_model = result.get("modelUsage")
    if not isinstance(usage_by_model, dict) or not usage_by_model:
        return [], ["the result carries no modelUsage, so there are no totals"]
    session = result.get("session_id")
    if not isinstance(session, str) or not session:
        fingerprint = json.dumps(result, sort_keys=True, default=str).encode()
        session = "result-" + hashlib.sha256(fingerprint).hexdigest()[:16]
    records: List[Dict[str, Any]] = []
    notes: List[str] = []
    for model in sorted(usage_by_model):
        usage = usage_by_model[model]
        counts = (
            {
                kernel: _count(usage, theirs, required)
                for kernel, theirs, required in _COUNTS
            }
            if isinstance(usage, dict)
            else {}
        )
        if not counts or any(value is None for value in counts.values()):
            notes.append(
                f"{model}: a token count is missing or not a whole number, so"
                " this model's usage was not reported"
            )
            continue
        if not any(counts.values()):
            continue
        record: Dict[str, Any] = {
            "seq": f"{session}/{model}",
            "at": at,
            "provider": provider,
            "model": model,
            **counts,
        }
        usd = usage.get("costUSD")
        if isinstance(usd, (int, float)) and not isinstance(usd, bool) and usd >= 0:
            record["usd"] = usd
            record["priced_by"] = PRICED_BY
        record["api"] = SESSION_API
        record["basis"] = "attested"
        record["reported_by"] = "harness"
        # A session's totals sum many model requests, so a price that
        # depends on one request's prompt length cannot be applied (#1131).
        record["aggregate"] = True
        records.append(record)
    return records, notes


def _own_cards(tasks: Any, agent_id: str) -> Optional[List[Dict[str, Any]]]:
    """Return the entries assigned to the agent, or ``None`` when unreadable.

    Parameters
    ----------
    tasks : Any
        The ``data`` of a ``query_project_history`` ``tasks`` reply.
    agent_id : str
        The agent whose cards to keep.

    Returns
    -------
    Optional[List[Dict[str, Any]]]
        The agent's cards. ``None`` when the listing is not a list or an
        entry lacks ``task_id``, ``status`` or ``assigned_to``: the kernel
        contract does not list those keys, so their absence is handled.
    """
    if not isinstance(tasks, list):
        return None
    mine: List[Dict[str, Any]] = []
    for entry in tasks:
        if not isinstance(entry, dict) or not {
            "task_id",
            "status",
            "assigned_to",
        } <= set(entry):
            return None
        if entry["assigned_to"] == agent_id:
            mine.append(entry)
    return mine


def done_cards(tasks: Any, agent_id: str) -> Optional[Set[str]]:
    """Return the ids of the agent's finished cards.

    Parameters
    ----------
    tasks : Any
        The ``data`` of a ``tasks`` reply.
    agent_id : str
        The agent.

    Returns
    -------
    Optional[Set[str]]
        The ids, or ``None`` when the listing could not be read.
    """
    mine = _own_cards(tasks, agent_id)
    if mine is None:
        return None
    return {str(entry["task_id"]) for entry in mine if entry["status"] == "done"}


def chore_cards(
    tasks: Any, agent_id: str, done_before: Set[str]
) -> Optional[List[str]]:
    """Return the cards a chore worked: the agent's, and not done before it.

    Parameters
    ----------
    tasks : Any
        The ``data`` of a ``tasks`` reply read after the chore.
    agent_id : str
        The agent.
    done_before : Set[str]
        The agent's cards that were already done before the chore.

    Returns
    -------
    Optional[List[str]]
        The card ids in order, or ``None`` when the listing could not be
        read. A card still held and a card finished during the chore both
        count; a card finished earlier does not.
    """
    mine = _own_cards(tasks, agent_id)
    if mine is None:
        return None
    return sorted(
        str(entry["task_id"])
        for entry in mine
        if str(entry["task_id"]) not in done_before
    )


def _tasks(client: Any, project_id: str, agent_id: str) -> Any:
    """Ask the board for the agent's cards; ``None`` when it does not answer."""
    reply = client.call_tool(
        "query_project_history",
        {"project_id": project_id, "query_type": "tasks", "agent_id": agent_id},
    )
    if not isinstance(reply, dict) or reply.get("success") is False:
        return None
    return reply.get("data")


def _write_snapshot(
    state_file: Path, chore: Optional[int], done: Optional[Set[str]]
) -> None:
    """Write a snapshot: the chore it is for, and the done cards or unknown.

    Parameters
    ----------
    state_file : Path
        Where the snapshot is kept until the chore ends.
    chore : Optional[int]
        The chore the snapshot was taken for.
    done : Optional[Set[str]]
        The agent's cards that were done, or ``None`` for unknown.
    """
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps({"chore": chore, "done": sorted(done) if done is not None else None})
    )


def snapshot(
    client: Any,
    project_id: str,
    agent_id: str,
    state_file: Path,
    chore: Optional[int] = None,
) -> None:
    """Write down which of the agent's cards are done, before a chore.

    Parameters
    ----------
    client : Any
        A connected client with ``call_tool``.
    project_id : str
        The project the session works on.
    agent_id : str
        The session's agent.
    state_file : Path
        Where the answer is kept until the chore ends. Unknown is written
        when the board could not be read, so that the report does not guess.
    chore : Optional[int]
        The chore this snapshot is for. The report uses a snapshot only when
        it names the same chore, so one chore's reading can never stand in
        for another's (Codex P2 on PR #1121).
    """
    _write_snapshot(
        state_file, chore, done_cards(_tasks(client, project_id, agent_id), agent_id)
    )


def _done_before(state_file: Path, chore: Optional[int] = None) -> Optional[Set[str]]:
    """Read this chore's snapshot.

    Parameters
    ----------
    state_file : Path
        Where the snapshot is kept.
    chore : Optional[int]
        The chore being reported.

    Returns
    -------
    Optional[Set[str]]
        The cards that were done before the chore, or ``None`` when there is
        no snapshot, it says unknown, or it was taken for another chore.
    """
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("chore") != chore:
        return None
    done = state.get("done")
    return {str(card) for card in done} if isinstance(done, list) else None


def _send(
    client: Any, agent_id: str, records: List[Dict[str, Any]], task_id: Optional[str]
) -> Tuple[Optional[bool], str]:
    """Call ``report_cost`` once and say whether the calls were recorded.

    Parameters
    ----------
    client : Any
        A connected client with ``call_tool``.
    agent_id : str
        The agent the calls belong to.
    records : List[Dict[str, Any]]
        The call records.
    task_id : Optional[str]
        The card to charge, or ``None``.

    Returns
    -------
    Tuple[Optional[bool], str]
        ``True`` when the kernel recorded the calls, ``False`` when it
        answered and refused them, ``None`` when it gave no readable reply
        at all (a transport failure, or a kernel without the tool); and one
        line about it.
    """
    arguments: Dict[str, Any] = {"agent_id": agent_id, "cost": records}
    if task_id:
        arguments["task_id"] = task_id
    reply = client.call_tool(REPORT_TOOL, arguments)
    if not isinstance(reply, dict):
        return None, (
            f"{REPORT_TOOL} gave no readable reply; a Marcus kernel older than"
            f" contract {SINCE_CONTRACT} does not offer the tool"
        )
    cost = reply.get("cost")
    receipt: Dict[str, Any] = cost if isinstance(cost, dict) else {}
    if reply.get("success") is False or not receipt.get("recorded"):
        return False, str(reply.get("error") or receipt.get("reason") or reply)
    rejected = receipt.get("rejected") or []
    return True, (
        f"accepted {receipt.get('accepted')}, already present"
        f" {receipt.get('already_present')}, refused {len(rejected)}"
    )


def report(
    client: Any,
    agent_id: str,
    project_id: str,
    result_file: Path,
    state_file: Path,
    provider: str,
    say: Say = print,
    chore: Optional[int] = None,
) -> Dict[str, Any]:
    """Show what a chore said and hand its totals to the cost ledger.

    Parameters
    ----------
    client : Any
        A connected client with ``call_tool``.
    agent_id : str
        The session's agent.
    project_id : str
        The project the session works on.
    result_file : Path
        What the chore wrote to standard output.
    state_file : Path
        The snapshot taken before the chore.
    provider : str
        The vendor the harness calls.
    say : Callable[[str], None]
        Receives each line for the session's pane.
    chore : Optional[int]
        The chore being reported; only a snapshot taken for the same chore
        is used to work out the card.

    Returns
    -------
    Dict[str, Any]
        ``reported`` (how many records the kernel recorded) and ``task_id``
        (the card charged, or ``None``). Never raises for a result that
        cannot be read or a report the kernel refuses.
    """
    outcome: Dict[str, Any] = {"reported": 0, "task_id": None}
    try:
        text = result_file.read_text(errors="replace")
        ended = datetime.fromtimestamp(result_file.stat().st_mtime, tz=timezone.utc)
    except OSError as error:
        say(f"[cost] no result to report: {error}")
        return outcome
    result = parse_result(text)
    if result is None:
        if text.strip():
            say(text.strip())
        say("[cost] the chore printed no result object; nothing was reported")
        return outcome
    said = result.get("result")
    if isinstance(said, str) and said.strip():
        say(said.strip())
    records, notes = call_records(result, provider, ended.isoformat())
    for note in notes:
        say(f"[cost] {note}")
    if not records:
        return outcome

    before = _done_before(state_file, chore)
    cards = (
        chore_cards(_tasks(client, project_id, agent_id), agent_id, before)
        if before is not None
        else None
    )
    task_id: Optional[str] = None
    if cards is None:
        say("[cost] the board could not say which card this chore worked")
    elif len(cards) == 1:
        task_id = cards[0]
    elif len(cards) > 1:
        say(
            "[cost] this chore worked more than one card ("
            + ", ".join(cards)
            + "); its totals cannot be split, so no card is charged"
        )

    recorded, line = _send_until_answered(client, agent_id, records, task_id)
    # A kernel that answered and refused the card is asked again without it:
    # the card may have been reassigned since the board was read, and the
    # spend must not be lost with it. No reply at all is not about the card;
    # it is sent again as it was, above.
    if recorded is False and task_id:
        say(f"[cost] charging {task_id} was refused ({line}); sending with no card")
        task_id = None
        recorded, line = _send_until_answered(client, agent_id, records, None)
    if recorded:
        outcome["reported"] = len(records)
        outcome["task_id"] = task_id
        say(
            f"[cost] reported {len(records)} model total(s) for {agent_id}"
            f" on {task_id or 'no card'}: {line}"
        )
    else:
        say(f"[cost] nothing was recorded: {line}")
    return outcome


def _send_until_answered(
    client: Any, agent_id: str, records: List[Dict[str, Any]], task_id: Optional[str]
) -> Tuple[Optional[bool], str]:
    """Send a report, and send it again while the kernel gives no reply.

    Parameters
    ----------
    client : Any
        A connected client with ``call_tool``.
    agent_id : str
        The agent the calls belong to.
    records : List[Dict[str, Any]]
        The call records.
    task_id : Optional[str]
        The card to charge, or ``None``.

    Returns
    -------
    Tuple[Optional[bool], str]
        As :func:`_send`, from the last try. Up to :data:`REPORT_ATTEMPTS`
        tries are made while the reply is ``None``; an answer, recorded or
        refused, ends them. Sending again is safe because the kernel counts a
        call with the same seq once (#1131).
    """
    recorded: Optional[bool] = None
    line = ""
    for attempt in range(REPORT_ATTEMPTS):
        _pause_before(attempt)
        recorded, line = _send(client, agent_id, records, task_id)
        if recorded is not None:
            break
    return recorded, line


def _connect(url: str) -> Tuple[Optional[Any], str]:
    """Connect to Marcus, trying again while the server does not answer.

    Parameters
    ----------
    url : str
        The server's MCP address.

    Returns
    -------
    Tuple[Optional[Any], str]
        A connected client, or ``None`` after :data:`CONNECT_ATTEMPTS`
        failed tries; and the last error. A server handing out a card can
        hold a new connection for many seconds, so one failed connect is not
        a server that is gone (#1131).
    """
    error = ""
    for attempt in range(CONNECT_ATTEMPTS):
        _pause_before(attempt)
        client = MarcusMCPClient(url, timeout=TIMEOUT_SECONDS)
        if client.connect():
            return client, ""
        error = str(getattr(client, "last_error", "") or "")
    return None, error


def _log_to(path: Path, command: str, chore: Optional[int]) -> Say:
    """Return a ``say`` that prints a line and also appends it to ``path``.

    Parameters
    ----------
    path : Path
        The run's cost log, beside the session's snapshot.
    command : str
        ``snapshot`` or ``report``, written on every line.
    chore : Optional[int]
        The chore, written on every line.

    Returns
    -------
    Say
        Prints for the session's pane and appends a stamped copy to the
        file. A file that cannot be written never stops the session.
    """

    def say(line: str) -> None:
        print(line)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as log:
                log.write(f"{stamp} chore {chore} {command}: {line}\n")
        except OSError:
            pass

    return say


def _project_id(project_info: Path) -> str:
    """Read the run's project id from its ``project_info.json``."""
    info = json.loads(project_info.read_text())
    project_id = info.get("project_id") if isinstance(info, dict) else None
    if not project_id:
        raise ValueError(f"{project_info} names no project_id")
    return str(project_id)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run ``snapshot`` or ``report`` for the session script.

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        The command line; ``sys.argv[1:]`` when omitted.

    Returns
    -------
    int
        Always 0. A session goes on to its next chore whatever happened
        here, so every failure is a printed line.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("snapshot", "report"))
    parser.add_argument("--agent", required=True)
    parser.add_argument("--project-info", required=True, type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--provider", default="anthropic")
    parser.add_argument("--chore", type=int)
    args = parser.parse_args(argv)
    say = _log_to(args.state.parent / LOG_NAME, args.command, args.chore)
    try:
        if args.command == "snapshot":
            # Before anything that can fail: the file still holds the
            # previous chore's reading, and a snapshot that fails must leave
            # unknown in its place, never that (Codex P2 on PR #1121).
            _write_snapshot(args.state, args.chore, None)
        project_id = _project_id(args.project_info)
        client, error = _connect(args.url)
        if client is None:
            if args.command == "report" and args.result is not None:
                _show(args.result)
            say(
                f"[cost] could not reach Marcus at {args.url} after"
                f" {CONNECT_ATTEMPTS} tries ({error}); nothing was reported"
            )
            return 0
        if args.command == "snapshot":
            snapshot(client, project_id, args.agent, args.state, args.chore)
        elif args.result is None:
            say("[cost] report needs --result")
        else:
            report(
                client,
                args.agent,
                project_id,
                args.result,
                args.state,
                args.provider,
                say=say,
                chore=args.chore,
            )
    except Exception as error:  # noqa: BLE001 - a session never stops for cost
        say(f"[cost] {args.command} failed and was skipped: {error}")
    return 0


def _show(result_file: Path) -> None:
    """Print what the chore said when its totals cannot be reported."""
    try:
        text = result_file.read_text(errors="replace")
    except OSError:
        return
    result = parse_result(text)
    said = result.get("result") if result is not None else text
    if isinstance(said, str) and said.strip():
        print(said.strip())


if __name__ == "__main__":
    sys.exit(main())
