"""Unit tests for the system-of-record rehearsal's one-command check (#1071).

``dev-tools/experiments/runners/check_system_of_record.py`` seeds the
rehearsal's board, starts a real kernel with the model off, drives the case
and ends with one verdict line. These tests cover how that line is decided;
the run itself is exercised by the ``Extension Rehearsals`` CI job.
"""

import pytest
from runners.check_system_of_record import count_checks, verdict

DRIVE_OUTPUT = """== Evidence gate ==
  PASS  find without evidence is refused
  PASS  find with evidence is accepted
== Approval ==
  FAIL  agent is NOT offered the approve task  got: {}
"""


@pytest.mark.unit
class TestCountChecks:
    """Reading the drive's PASS and FAIL lines."""

    def test_count_checks_counts_passes_and_failures(self) -> None:
        """Section headings and blank lines are not checks."""
        assert count_checks(DRIVE_OUTPUT) == (2, 1)


@pytest.mark.unit
class TestVerdict:
    """The single line the rehearsal ends with."""

    def test_verdict_is_pass_when_everything_held(self) -> None:
        """Registered, drive exit 0, every check passed, no model call."""
        assert verdict(True, 0, 0, 18, 0) == (
            True,
            "verdict: PASS (18 of 18 checks, 0 model calls)",
        )

    def test_verdict_is_fail_when_a_check_failed(self) -> None:
        """One failed check fails the rehearsal."""
        assert verdict(True, 1, 0, 17, 1)[0] is False

    def test_verdict_is_fail_when_the_server_called_a_model(self) -> None:
        """A rehearsal that spends is not a rehearsal."""
        assert "1 model calls" in verdict(True, 0, 1, 18, 0)[1]

    def test_verdict_is_fail_when_the_board_did_not_register(self) -> None:
        """``add_project`` is the door's way in for an existing board."""
        assert "not registered" in verdict(False, 0, 0, 18, 0)[1]

    def test_verdict_is_fail_when_no_check_ran(self) -> None:
        """A drive that printed no check proved nothing."""
        assert verdict(True, 0, 0, 0, 0)[0] is False
