"""Unit tests for the system-of-record rehearsal's seeding (issue #941).

The rehearsal (``dev-tools/experiments/runners/rehearse_system_of_record.py``)
writes a four-card case straight onto a SQLite board and then drives it
against a live kernel, checking the evidence gate, the handoff and the
self-check exclusion.  From issue #941 the kernel applies those rules only to
the card types a project declares, so ``seed`` registers the board with the
rehearsal's own declaration.
"""

from pathlib import Path

import pytest
from runners.rehearse_system_of_record import TASK_TYPE_REGISTRATIONS, seed

from src.core.persistence import MemoryPersistence, Persistence
from src.core.project_registry import (
    ProjectRegistry,
    validate_task_type_registrations,
)


class TestTheRehearsalDeclaresItsTaskTypes:
    """The board the rehearsal seeds carries the rules it then checks."""

    @pytest.mark.unit
    def test_verify_is_declared_to_check_find(self):
        """The author and same-vendor refusals need this declaration."""
        assert TASK_TYPE_REGISTRATIONS["verify"]["verifies_task_type"] == "find"

    @pytest.mark.unit
    def test_the_declaration_is_one_the_kernel_accepts(self):
        """``create_project`` and ``register_sqlite_board`` apply this validator."""
        validate_task_type_registrations(TASK_TYPE_REGISTRATIONS)

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_seed_registers_the_board_with_the_declaration(self, tmp_path: Path):
        """Every evidence-gated type seeded is declared on the board's record.

        ``approve`` is the kernel's own rule and never gated evidence, so it
        stays undeclared, as it was before #941.
        """
        registry = ProjectRegistry(Persistence(MemoryPersistence()))

        ids = await seed(str(tmp_path / "kanban.db"), "sor-test", registry=registry)

        project = await registry.get_project("sor-test")
        assert (
            set(project.task_type_registrations),
            set(ids) - {"approve"},
        ) == ({"find", "verify", "synthesize"}, {"find", "verify", "synthesize"})
