"""
Unit tests for the unit-marker guard.

The pull-request unit job runs ``pytest -m unit``, so a test under
``tests/unit/`` without the ``unit`` marker never runs on a pull request.
2,173 such tests had accumulated by 2026-11-29 (#1017). The guard makes a
collection that includes an unmarked test under ``tests/unit/`` fail and name
the file.
"""

from pathlib import Path
from typing import Optional

import pytest

from tests.utils.markers import unmarked_unit_test_files

pytestmark = pytest.mark.unit

UNIT_ROOT = Path("/repo/tests/unit")


class _FakeItem:
    """Stand-in for a collected pytest item: a path and its marker names."""

    def __init__(self, path: str, markers: tuple[str, ...] = ()) -> None:
        self.path = Path(path)
        self._markers = markers

    def get_closest_marker(self, name: str) -> Optional[str]:
        """Return the marker name when the item carries it, else None."""
        return name if name in self._markers else None


class TestUnmarkedUnitTestFiles:
    """Test suite for unmarked_unit_test_files."""

    def test_marked_unit_tests_pass(self) -> None:
        """Items under tests/unit that carry the unit marker are not reported."""
        # Arrange
        items = [_FakeItem("/repo/tests/unit/a/test_a.py", ("unit",))]

        # Act
        found = unmarked_unit_test_files(items, UNIT_ROOT)

        # Assert
        assert found == []

    def test_unmarked_unit_test_reported_by_file(self) -> None:
        """An unmarked item under tests/unit is reported, relative to the root."""
        # Arrange
        items = [
            _FakeItem("/repo/tests/unit/a/test_a.py", ("unit",)),
            _FakeItem("/repo/tests/unit/b/test_b.py", ("asyncio",)),
        ]

        # Act
        found = unmarked_unit_test_files(items, UNIT_ROOT)

        # Assert
        assert found == ["b/test_b.py"]

    def test_each_file_reported_once_and_sorted(self) -> None:
        """Several unmarked tests in one file give one entry; files are sorted."""
        # Arrange
        items = [
            _FakeItem("/repo/tests/unit/z/test_z.py"),
            _FakeItem("/repo/tests/unit/z/test_z.py"),
            _FakeItem("/repo/tests/unit/c/test_c.py"),
        ]

        # Act
        found = unmarked_unit_test_files(items, UNIT_ROOT)

        # Assert
        assert found == ["c/test_c.py", "z/test_z.py"]

    def test_tests_outside_unit_root_ignored(self) -> None:
        """An unmarked integration test is not the guard's business."""
        # Arrange
        items = [_FakeItem("/repo/tests/integration/test_i.py", ("integration",))]

        # Act
        found = unmarked_unit_test_files(items, UNIT_ROOT)

        # Assert
        assert found == []
