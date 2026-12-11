"""
Unit tests for filtering decisions by subject in the store (issue #1028).

An agent reads the marks on one subject on every turn. The read used to load
every mark the project had ever received and pick that subject out in Python,
so it got slower with each mark anyone left anywhere on the board. The subject
now goes into the query, beside the project and the kind, so the store hands
back that subject's rows and nothing else.
"""

from pathlib import Path
from typing import Any

import pytest

from src.core.project_history import ProjectHistoryPersistence

pytestmark = pytest.mark.unit


def _mark(decision_id: str, subject: str, project_id: str = "p1") -> dict[str, Any]:
    """Build a stored mark on one subject."""
    return {
        "decision_id": decision_id,
        "task_id": None,
        "agent_id": "Eir",
        "timestamp": "2026-12-11T13:00:00+00:00",
        "what": "w",
        "why": "y",
        "impact": "i",
        "project_id": project_id,
        "subject": subject,
        "kind": "assessment",
    }


async def _store(
    tmp_path: Path, rows: list[dict[str, Any]]
) -> ProjectHistoryPersistence:
    """Write ``rows`` oldest first, so the last row is the newest."""
    history = ProjectHistoryPersistence(marcus_root=tmp_path)
    for index, row in enumerate(rows):
        await history._backend.store("decisions", f"dec_{index:05d}", row)
    return history


class TestTheSubjectFilterRunsInTheStore:
    """Only the subject asked for comes back, however much else there is."""

    @pytest.mark.asyncio
    async def test_only_the_subject_asked_for_is_returned(self, tmp_path: Path) -> None:
        """Marks on other subjects are not loaded."""
        rows = [_mark("a", "col.1"), _mark("b", "col.2"), _mark("c", "col.1")]
        history = await _store(tmp_path, rows)

        found = await history.load_decisions("p1", kind="assessment", subject="col.1")

        assert sorted(d.decision_id for d in found) == ["a", "c"]

    @pytest.mark.asyncio
    async def test_a_mark_behind_a_full_page_of_other_subjects_is_found(
        self, tmp_path: Path
    ) -> None:
        """The page is cut from the subject's rows, not from the newest rows.

        The mark is written first, so 40 marks on other subjects sit in front
        of it. Filtering a page of ten after the store paged would lose it.
        """
        rows = [_mark("wanted", "col.1")]
        rows += [_mark(f"other-{i}", f"col.{i + 2}") for i in range(40)]
        history = await _store(tmp_path, rows)

        found = await history.load_decisions(
            "p1", limit=10, kind="assessment", subject="col.1"
        )

        assert [d.decision_id for d in found] == ["wanted"]

    @pytest.mark.asyncio
    async def test_the_same_subject_in_another_project_is_not_returned(
        self, tmp_path: Path
    ) -> None:
        """The subject narrows the project's rows; it does not replace the project."""
        rows = [_mark("ours", "col.1"), _mark("theirs", "col.1", project_id="p2")]
        history = await _store(tmp_path, rows)

        found = await history.load_decisions("p1", kind="assessment", subject="col.1")

        assert [d.decision_id for d in found] == ["ours"]

    @pytest.mark.asyncio
    async def test_no_subject_returns_every_subject(self, tmp_path: Path) -> None:
        """Leaving the subject out reads the whole project, as before."""
        rows = [_mark("a", "col.1"), _mark("b", "col.2")]
        history = await _store(tmp_path, rows)

        found = await history.load_decisions("p1", kind="assessment")

        assert sorted(d.decision_id for d in found) == ["a", "b"]
