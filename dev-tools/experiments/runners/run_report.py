"""What a run came to: a verdict a person or a program can rely on.

Issue #982 (modularization step 49). A run used to end by counting finished
cards. Since checking is done by cards of its own, a count says little: work
can be sent back until it is given up, and a finished board does not say
whether anybody but its builder ever started the product. So the end of a run
is read from two places. The board says which cards are done and how often
each was sent back, and the verifier's log says what each check found.

A run is a **success** only when every card is done and the verifier's log
holds a passing verdict. It has **failed** when any card is not done, which
every declined check leaves behind. When either place cannot be read the
result is **unknown**, which is never reported as a success.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Optional

SUCCESS = "success"
FAILED = "failed"
UNKNOWN = "unknown"
#: The log's word for a verifier that left because no work was left.
DRAINED = "drained"
#: How the kernel names a check card.
CHECK_PREFIX = "Verify: "


@dataclass(frozen=True)
class SentBack:
    """
    A builder's card whose work was sent back.

    Parameters
    ----------
    card : str
        The builder's card, by name when the board gave one.
    times : int
        How often.
    reason : str
        Why, the last time.
    by : str
        Who sent it back the last time; empty when only the verifier's log
        could be read.
    """

    card: str
    times: int
    reason: str
    by: str = ""


@dataclass(frozen=True)
class RunResult:
    """
    What a run came to.

    Parameters
    ----------
    result : str
        ``success``, ``failed`` or ``unknown``.
    why : str
        For ``unknown``, what could not be read; empty otherwise.
    tasks_total, tasks_done : int
        The cards on the board, and those that are done.
    unfinished : List[Dict[str, Any]]
        ``id``, ``name``, ``status`` and ``reason`` of each card that is not,
        those that nobody has started last.
    checks_passed : int
        Checks whose last verdict was a pass.
    sent_back : List[SentBack]
        Work that was sent back, by a check or by another builder, whatever
        became of it.
    product_checked : bool
        A check of the finished product passed.
    product_started : List[str]
        The commands with which the verifier started it, empty when nobody
        but its builder did.
    reviewed : int
        Cards whose code was reviewed.
    not_reviewed : List[str]
        Why a review that was due was not made, once for each card.
    faults_kept : int
        Faults a review found that did not decide.
    """

    result: str
    why: str = ""
    tasks_total: int = 0
    tasks_done: int = 0
    unfinished: List[Dict[str, Any]] = field(default_factory=list)
    checks_passed: int = 0
    sent_back: List[SentBack] = field(default_factory=list)
    product_checked: bool = False
    product_started: List[str] = field(default_factory=list)
    reviewed: int = 0
    not_reviewed: List[str] = field(default_factory=list)
    faults_kept: int = 0

    def to_json(self) -> Dict[str, Any]:
        """Return it as one JSON-ready object."""
        return asdict(self)


def read_outcomes(log: str) -> List[Dict[str, Any]]:
    """
    Read the verifier's outcomes from its log.

    Parameters
    ----------
    log : str
        The log's text: one JSON object per outcome, among other lines.

    Returns
    -------
    List[Dict[str, Any]]
        The objects with a ``status``, in order.
    """
    found: List[Dict[str, Any]] = []
    for line in log.splitlines():
        if not line.startswith("{"):
            continue
        try:
            outcome = json.loads(line)
        except ValueError:
            continue
        if isinstance(outcome, dict) and outcome.get("status"):
            found.append(outcome)
    return found


def went_home(log: str) -> bool:
    """Say whether the verifier ended because the board had no work left."""
    outcomes = read_outcomes(log)
    return bool(outcomes) and outcomes[-1]["status"] == DRAINED


def judge(
    project: Optional[Mapping[str, Any]],
    outcomes: List[Dict[str, Any]],
    names: Optional[Mapping[str, str]] = None,
    notes: Optional[Mapping[str, Any]] = None,
    checked: Optional[Mapping[str, str]] = None,
) -> RunResult:
    """
    Decide what a run came to.

    Parameters
    ----------
    project : Optional[Mapping[str, Any]]
        ``get_project_status``'s ``project``, or None when it gave none.
    outcomes : List[Dict[str, Any]]
        What :func:`read_outcomes` found.
    names : Optional[Mapping[str, str]]
        The cards' names by id, for the report; an id stands in for one that
        is missing.
    notes : Optional[Mapping[str, Any]]
        The builders' cards' ``recovery_info`` by id, as ``get_task_context``
        gives it. A redo that a builder asks for is in no other place.
    checked : Optional[Mapping[str, str]]
        The builder's card that each check is about, both by id. Names cannot
        stand in for it: two cards may share one, and a check whose name is
        taken gets a number behind it (Codex P2 on #1219).

    Returns
    -------
    RunResult
        The verdict and what it rests on.
    """
    names = names or {}
    last: Dict[str, Dict[str, Any]] = {}
    returned: Dict[str, List[str]] = {}
    for outcome in outcomes:
        card = outcome.get("card")
        if not card:
            continue
        last[card] = outcome
        if outcome["status"] == "rejected":
            # Work sent back before any check could be made has a sentence
            # where the evidence would be.
            said = outcome.get("detail")
            reasons = _detail(outcome).get("reasons") or [
                said if isinstance(said, str) and said else "no reason was logged"
            ]
            returned.setdefault(card, []).append("; ".join(map(str, reasons)))
    passed = [o for o in last.values() if o["status"] == "passed"]
    products = [_detail(o) for o in passed if "probes" in _detail(o)]
    reviews = [_detail(o)["review"] for o in passed if _detail(o).get("review")]
    done_reviews = [r for r in reviews if r.get("result") != "not_done"]
    facts: Dict[str, Any] = {
        "checks_passed": len(passed),
        "sent_back": _all_sent_back(returned, names, notes or {}, checked or {}),
        "product_checked": bool(products),
        "product_started": [
            str(check.get("command"))
            for product in products
            for check in product["probes"]
            if check.get("named_by") == "builder"
        ],
        "reviewed": len(done_reviews),
        "not_reviewed": [
            str(r.get("why") or "no reason was logged")
            for r in reviews
            if r.get("result") == "not_done"
        ],
        "faults_kept": sum(len(r.get("faults") or []) for r in done_reviews),
    }
    project = project or {}
    total = int(project.get("total_tasks") or 0)
    unfinished = project.get("unfinished_tasks")
    if unfinished is None:
        why = "Marcus returned no trustworthy task list (board unreachable?)"
        return RunResult(UNKNOWN, why, total, **facts)
    if total <= 0:
        return RunResult(UNKNOWN, "no tasks reported for this project", **facts)
    done = total - len(unfinished)
    if unfinished:
        # What stopped the run comes first, then the cards that only waited.
        causes_first = sorted(unfinished, key=lambda t: t.get("status") == "todo")
        return RunResult(FAILED, "", total, done, causes_first, **facts)
    if not passed:
        why = "every card is done, but the verifier's log holds no passing check"
        return RunResult(UNKNOWN, why, total, done, **facts)
    return RunResult(SUCCESS, "", total, done, **facts)


def _all_sent_back(
    returned: Mapping[str, List[str]],
    names: Mapping[str, str],
    notes: Mapping[str, Any],
    checked: Mapping[str, str],
) -> List[SentBack]:
    """
    Name every card whose work was sent back, whoever asked for it.

    The verifier's log has only what the verifier sent back. A builder may do
    it too, when it finds a fault in work that had passed its check: in the
    run on the 0.5.1 candidate, 2026-12-29, one of two redos was such a one,
    and the report said that there was one.

    Parameters
    ----------
    returned : Mapping[str, List[str]]
        The reasons in the verifier's log, by the check's id.
    names : Mapping[str, str]
        The cards' names by id.
    notes : Mapping[str, Any]
        The builders' cards' notes by id. A note has every redo of its card,
        and the last reason; a card without one has what the log says.
    checked : Mapping[str, str]
        The builder's card of each check, both by id.

    Returns
    -------
    List[SentBack]
        One for each card, those in the log first.
    """
    found = {
        checked.get(check, check): SentBack(
            names.get(checked.get(check, "")) or _builders_card(check, names),
            len(reasons),
            reasons[-1],
        )
        for check, reasons in returned.items()
    }
    for card_id, note in notes.items():
        times = note.get("redo_count") if isinstance(note, dict) else None
        if not isinstance(times, int) or times < 1:
            continue
        logged = found.get(card_id)
        # The verifier's own words when nobody else sent it back.
        reason = (
            logged.reason
            if logged and logged.times >= times
            else str(note.get("redo_reason") or "no reason was logged")
        )
        times = max(times, logged.times if logged else 0)
        found[card_id] = SentBack(
            names.get(card_id) or card_id,
            times,
            reason,
            str(note.get("requested_by") or ""),
        )
    return list(found.values())


def _detail(outcome: Mapping[str, Any]) -> Dict[str, Any]:
    """Return an outcome's evidence, or an empty dict when it has none."""
    detail = outcome.get("detail")
    return detail if isinstance(detail, dict) else {}


def _builders_card(check: str, names: Mapping[str, str]) -> str:
    """Return the name of the card a check is about, or the check's id."""
    name = names.get(check, "")
    return name[len(CHECK_PREFIX) :] if name.startswith(CHECK_PREFIX) else name or check


def lines_for(result: RunResult) -> List[str]:
    """
    Say what a run came to, for a person; the last block is the verdict.

    Parameters
    ----------
    result : RunResult
        The verdict.

    Returns
    -------
    List[str]
        Lines to print.
    """
    lines = [
        f"[Checks] {result.checks_passed} passed; work was sent back "
        f"{sum(s.times for s in result.sent_back)} time(s)"
    ]
    for card in result.sent_back:
        last = f", last by {card.by}" if card.by else ""
        lines.append(
            f"  - {card.card}, {card.times} time(s){last}: {card.reason[:300]}"
        )
    if result.product_started:
        lines.append(
            "[Product] the verifier started it with: "
            + "; ".join(result.product_started)
        )
    elif result.product_checked:
        lines.append(
            "[Product] its check passed, but nobody except its builder has started "
            "it: the builder named no start_command"
        )
    else:
        lines.append("[Product] no check of the finished product passed")
    review = f"[Review] the code of {result.reviewed} card(s) was reviewed"
    if result.faults_kept:
        review += (
            f"; {result.faults_kept} fault(s) are kept in the evidence and decided "
            "nothing"
        )
    lines.append(review)
    for why in result.not_reviewed:
        lines.append(f"  - one card's code was not: {why}")
    if result.result == UNKNOWN:
        return lines + [
            f"RESULT: UNKNOWN, could not verify completion; {result.why}. Check the "
            "board before treating this run as successful."
        ]
    counted = f"{result.tasks_done}/{result.tasks_total} tasks complete"
    if result.result == SUCCESS:
        return lines + [f"RESULT: SUCCESS, all {counted} and every check passed"]
    lines.append(
        f"RESULT: FAILED, {counted}; {len(result.unfinished)} task(s) did NOT "
        "complete:"
    )
    for task in result.unfinished:
        lines.append(
            f"  - [{task.get('status', '?')}] {task.get('name', '?')} "
            f"({str(task.get('id', ''))[:8]}): {task.get('reason', 'unknown')}"
        )
    lines.append(
        "  Whatever these tasks were meant to produce may be missing from the "
        "deliverable; check the board and the product before using it."
    )
    return lines
