"""
Unit tests for ``distinct_values`` on the persistence backends (issue #1028).

Listing the projects that have history used to mean scanning every
conversation log. The store can answer it from the stamps on its own rows.
"""

from pathlib import Path

import pytest

from src.core.persistence import MemoryPersistence, SQLitePersistence

pytestmark = pytest.mark.unit


class TestSQLiteDistinctValues:
    """The SQLite backend answers in storage."""

    @pytest.mark.asyncio
    async def test_distinct_values_returns_each_value_once_sorted(
        self, tmp_path: Path
    ) -> None:
        """Three rows over two projects give two values."""
        backend = SQLitePersistence(db_path=tmp_path / "p.db")
        await backend.store("decisions", "k1", {"project_id": "b"})
        await backend.store("decisions", "k2", {"project_id": "a"})
        await backend.store("decisions", "k3", {"project_id": "b"})

        assert await backend.distinct_values("decisions", "project_id") == ["a", "b"]

    @pytest.mark.asyncio
    async def test_distinct_values_leaves_out_null_and_absent_fields(
        self, tmp_path: Path
    ) -> None:
        """A row without the field contributes nothing."""
        backend = SQLitePersistence(db_path=tmp_path / "p.db")
        await backend.store("decisions", "k1", {"project_id": None})
        await backend.store("decisions", "k2", {"what": "no stamp"})

        assert await backend.distinct_values("decisions", "project_id") == []

    @pytest.mark.asyncio
    async def test_distinct_values_reads_one_collection_only(
        self, tmp_path: Path
    ) -> None:
        """Another collection's rows are not counted."""
        backend = SQLitePersistence(db_path=tmp_path / "p.db")
        await backend.store("artifacts", "k1", {"project_id": "elsewhere"})

        assert await backend.distinct_values("decisions", "project_id") == []

    @pytest.mark.asyncio
    async def test_distinct_values_refuses_a_field_name_that_is_not_an_identifier(
        self, tmp_path: Path
    ) -> None:
        """The field name goes into SQL, so it is checked like ``where`` keys."""
        backend = SQLitePersistence(db_path=tmp_path / "p.db")

        with pytest.raises(ValueError, match="invalid field name"):
            await backend.distinct_values("decisions", "project_id') --")


class TestDefaultDistinctValues:
    """A backend with no storage-side answer scans its rows."""

    @pytest.mark.asyncio
    async def test_memory_backend_returns_each_value_once_sorted(self) -> None:
        """The in-memory backend gives the same answer as SQLite."""
        backend = MemoryPersistence()
        await backend.store("decisions", "k1", {"project_id": "b"})
        await backend.store("decisions", "k2", {"project_id": "a"})
        await backend.store("decisions", "k3", {"project_id": None})

        assert await backend.distinct_values("decisions", "project_id") == ["a", "b"]
