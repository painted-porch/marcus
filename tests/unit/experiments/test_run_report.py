"""
Unit tests for what a run says it came to (issue #982).

A finished board and a passing check are both needed for a success, and what
cannot be read is never one.
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / "dev-tools" / "experiments")
)

from runners.run_report import (  # noqa: E402
    FAILED,
    SUCCESS,
    UNKNOWN,
    judge,
    lines_for,
    read_outcomes,
    went_home,
)

pytestmark = pytest.mark.unit

ALL_DONE: Dict[str, Any] = {"total_tasks": 5, "completed": 5, "unfinished_tasks": []}
NAMES = {"vc": "Verify: Build the counter", "vp": "Verify: Integrate the app"}
DECLINED = {
    "id": "vc",
    "name": "Verify: Build the counter",
    "status": "declined",
    "reason": "counter was sent back the most times allowed and still fails",
}


def _outcome(status: str, card: Any = None, **detail: Any) -> Dict[str, Any]:
    return {"status": status, "card": card, "detail": detail}


def _product(*builders: str) -> Dict[str, Any]:
    probes: List[Dict[str, Any]] = [{"command": "pytest", "exit_code": 0}]
    probes += [{"command": c, "exit_code": 0, "named_by": "builder"} for c in builders]
    return _outcome("passed", "vp", checks=probes, probes=probes)


def test_all_done_and_checked_is_a_success() -> None:
    """The verdict line says both."""
    result = judge(ALL_DONE, [_outcome("passed", "vc"), _product("npm start")], NAMES)

    assert (result.result, lines_for(result)[-1]) == (
        SUCCESS,
        "RESULT: SUCCESS, all 5/5 tasks complete and every check passed",
    )


def test_a_check_that_was_given_up_fails_the_run() -> None:
    """#982's case: the builder's card is done and its check is declined."""
    project = {"total_tasks": 5, "completed": 4, "unfinished_tasks": [DECLINED]}
    outcomes = [_outcome("rejected", "vc", reasons=["'pytest' exited 1"])] * 3
    outcomes.append(_outcome("declined", "vc"))

    result = judge(project, outcomes, NAMES)

    text = "\n".join(lines_for(result))
    assert (
        result.result,
        "RESULT: FAILED, 4/5 tasks complete" in text,
        "[declined] Verify: Build the counter (vc): counter was sent back" in text,
    ) == (FAILED, True, True)


def test_what_stopped_the_run_comes_before_what_waited_for_it() -> None:
    """The board lists cards in its own order; the cause was third of five."""
    waiting = {"id": "r", "name": "Write the README", "status": "todo"}
    project = {"total_tasks": 5, "unfinished_tasks": [waiting, DECLINED]}

    result = judge(project, [])

    assert [t["id"] for t in result.unfinished] == ["vc", "r"]


def test_work_that_was_sent_back_is_named_with_its_reason() -> None:
    """By the builder's card, not by the check's id; it passed in the end."""
    outcomes = [
        _outcome("rejected", "vc", reasons=["'pytest' exited 1"]),
        _outcome("rejected", "vc", reasons=["'pytest' exited 2"]),
        _outcome("passed", "vc"),
    ]

    result = judge(ALL_DONE, outcomes, NAMES)

    assert "  - Build the counter, 2 time(s): 'pytest' exited 2" in lines_for(result)


def test_a_reason_that_is_a_sentence_is_kept() -> None:
    """The real run of 2026-12-29: the verifier sent work back before any check."""
    rejected = {"status": "rejected", "card": "vc", "detail": "names no commit"}

    result = judge(ALL_DONE, [rejected, _outcome("passed", "vc")], NAMES)

    assert [s.reason for s in result.sent_back] == ["names no commit"]


#: The builder's card of each check.
CHECKED = {"vc": "c", "vp": "a"}


def _note(times: int, by: str, why: str) -> Dict[str, Any]:
    return {"redo_count": times, "requested_by": by, "redo_reason": why}


def test_a_redo_that_a_builder_asked_for_counts_too() -> None:
    """The run of the 0.5.1 candidate: the board had two, the summary said one."""
    names = {**NAMES, "c": "Build the counter", "a": "Integrate the app"}
    outcomes = [
        _outcome("passed", "vc"),
        _outcome("passed", "vc"),
        _outcome("rejected", "vp", reasons=["'npm start' exited 2"]),
        _product("npm start"),
    ]
    notes = {
        "c": _note(1, "builder-1", "long titles spoil the list"),
        "a": _note(1, "verifier", "Verification failed: 'npm start' exited 2"),
    }

    lines = lines_for(judge(ALL_DONE, outcomes, names, notes, CHECKED))

    assert lines[:3] == [
        "[Checks] 2 passed; work was sent back 2 time(s)",
        "  - Integrate the app, 1 time(s), last by verifier: 'npm start' exited 2",
        "  - Build the counter, 1 time(s), last by builder-1: long titles spoil the "
        "list",
    ]


def test_a_card_sent_back_by_both_is_counted_once_for_each() -> None:
    """The card's note has the whole count and the last reason."""
    names = {**NAMES, "c": "Build the counter"}
    outcomes = [
        _outcome("rejected", "vc", reasons=["'pytest' exited 1"]),
        _outcome("passed", "vc"),
        _outcome("passed", "vc"),
    ]

    notes = {"c": _note(2, "builder-1", "no help")}
    result = judge(ALL_DONE, outcomes, names, notes, CHECKED)

    assert [(s.card, s.times, s.reason, s.by) for s in result.sent_back] == [
        ("Build the counter", 2, "no help", "builder-1")
    ]


def test_two_cards_of_one_name_are_not_mixed() -> None:
    """Codex P2 on #1219: the second one's check has a number behind its name."""
    names = {
        "c": "Build the lexer",
        "vc": "Verify: Build the lexer",
        "a": "Build the lexer",
        "vp": "Verify: Build the lexer (2)",
    }
    outcomes = [
        _outcome("rejected", "vp", reasons=["'pytest' exited 1"]),
        _outcome("passed", "vc"),
        _outcome("passed", "vp"),
    ]
    notes = {
        "c": _note(1, "builder-1", "too slow"),
        "a": _note(1, "verifier", "Verification failed: 'pytest' exited 1"),
    }

    result = judge(ALL_DONE, outcomes, names, notes, CHECKED)

    assert [(s.card, s.times, s.by, s.reason) for s in result.sent_back] == [
        ("Build the lexer", 1, "verifier", "'pytest' exited 1"),
        ("Build the lexer", 1, "builder-1", "too slow"),
    ]


@pytest.mark.parametrize(
    "note",
    [None, "unreadable", {}, {"redo_count": 0}, {"redo_count": "x"}],
)
def test_without_a_note_the_verifiers_log_still_counts(note: Any) -> None:
    """A card recovered from a silent agent has a note, and no redo in it."""
    names = {**NAMES, "c": "Build the counter", "d": "Write the parser"}
    outcomes = [
        _outcome("rejected", "vc", reasons=["'pytest' exited 1"]),
        _outcome("passed", "vc"),
    ]

    result = judge(ALL_DONE, outcomes, names, {"c": note, "d": note}, CHECKED)

    assert [(s.card, s.times, s.by) for s in result.sent_back] == [
        ("Build the counter", 1, "")
    ]


@pytest.mark.parametrize(
    ("outcomes", "said"),
    [
        ([_product("npm start")], "the verifier started it with: npm start"),
        ([_product()], "nobody except its builder has started it"),
        ([_outcome("passed", "vc")], "no check of the finished product passed"),
    ],
)
def test_it_says_who_started_the_product(
    outcomes: List[Dict[str, Any]], said: str
) -> None:
    """A finished board does not show that the product runs."""
    assert said in "\n".join(lines_for(judge(ALL_DONE, outcomes, NAMES)))


def test_it_counts_the_reviews_that_were_made_and_names_those_that_were_not() -> None:
    """A review that failed is not a review that found nothing."""
    outcomes = [
        _outcome("passed", "a", review={"result": "clear", "faults": []}),
        _outcome("passed", "b", review={"result": "objected", "faults": [1, 2]}),
        _outcome("passed", "c", review={"result": "not_done", "why": "no login"}),
    ]

    result = judge(ALL_DONE, outcomes)

    assert (result.reviewed, result.faults_kept, result.not_reviewed) == (
        2,
        2,
        ["no login"],
    )


@pytest.mark.parametrize(
    "project",
    [None, {"total_tasks": 5, "completed": 5}, {**ALL_DONE, "total_tasks": 0}],
)
def test_a_board_that_cannot_be_read_is_not_a_success(project: Any) -> None:
    """No list, or a board of no cards, says nothing about the work."""
    result = judge(project, [_outcome("passed", "vc")])

    assert (result.result, "could not verify" in lines_for(result)[-1]) == (
        UNKNOWN,
        True,
    )


def test_a_finished_board_without_a_verdict_is_not_a_success() -> None:
    """The verifier's log is missing or empty."""
    assert judge(ALL_DONE, []).result == UNKNOWN


def test_the_log_is_read_past_what_is_not_an_outcome() -> None:
    """Warnings, the reviewer's answers and a half-written line are in it too."""
    log = "\n".join(
        [
            "The model's answer, with its faults: '...'",
            json.dumps(_outcome("passed", "vc")),
            '{"status": "pas',
            '{"other": 1}',
            json.dumps(_outcome("drained")),
        ]
    )

    assert ([o["status"] for o in read_outcomes(log)], went_home(log)) == (
        ["passed", "drained"],
        True,
    )


def test_a_verifier_that_stopped_for_another_reason_did_not_go_home() -> None:
    """Its last outcome is an error, or it wrote none."""
    assert (went_home(json.dumps(_outcome("error"))), went_home("")) == (False, False)


def test_the_result_can_be_kept_as_json() -> None:
    """``result.json`` holds what the lines are made of."""
    result = judge(ALL_DONE, [_outcome("rejected", "vc"), _product("x")], NAMES)

    kept = json.loads(json.dumps(result.to_json()))
    assert (kept["result"], kept["sent_back"][0]["card"], kept["product_started"]) == (
        SUCCESS,
        "Build the counter",
        ["x"],
    )
