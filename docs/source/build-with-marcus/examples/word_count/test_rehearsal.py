"""The judge must say no when a count is wrong, not only when a card is missing."""

from typing import Any

from word_count.rehearsal import recount_is_right


def case(verdict: str, recounted: int) -> dict[str, Any]:
    """Return a case record holding one recount card."""
    evidence = {"verdict": verdict, "recounted": recounted}
    return {"tasks": [{"task_type": "recount", "evidence": evidence}]}


def test_right_count_that_passed_is_accepted() -> None:
    """The ordinary good case."""
    assert recount_is_right(case("pass", 8), 8)


def test_failed_recount_is_refused() -> None:
    """A finished card can still carry bad news."""
    assert not recount_is_right(case("fail", 8), 8)


def test_two_workers_making_the_same_mistake_are_refused() -> None:
    """Agreement is not correctness, so the known answer decides."""
    assert not recount_is_right(case("pass", 9), 8)


def test_missing_recount_is_refused() -> None:
    """No evidence is not a pass."""
    assert not recount_is_right({"tasks": []}, 8)
