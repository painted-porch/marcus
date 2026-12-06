"""
Unit tests for the allowed-to-fail reason check (issue #892, built in #940).

The nightly end-to-end job runs two test files that need a live AI key or a
live Planka board in a step that may fail (``continue-on-error``). Nothing
used to notice when one of them started failing for a new reason. The check
reads that step's JUnit report and fails when any test failed or errored for
a reason outside a named list. These tests feed it small JUnit reports.
"""

from pathlib import Path

import pytest

from tests.utils.allowed_failures import (
    EXPECTED_REASONS,
    Outcome,
    main,
    read_report,
    unexpected,
)

pytestmark = pytest.mark.unit

_NO_KEY = (
    "ValueError: Configuration validation failed:\n\n1. AI provider is 'anthropic' "
    "but anthropic_api_key is not set. Set it in config_marcus.json or environment "
    "variable CLAUDE_API_KEY"
)


def _report(*cases: str) -> str:
    """Wrap testcase elements in a pytest-style JUnit report."""
    return (
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
        + "".join(cases)
        + "</testsuite></testsuites>"
    )


def _case(name: str, body: str = "") -> str:
    return f'<testcase classname="tests.integration.test_x.TestX" name="{name}">{body}</testcase>'


class TestReadReport:
    """A JUnit report becomes one outcome per test."""

    def test_passed_failed_errored_and_skipped_are_told_apart(self) -> None:
        """Each element kind maps to its outcome, with its text."""
        xml = _report(
            _case("test_pass"),
            _case("test_fail", '<failure message="assert 1 == 2">detail</failure>'),
            _case("test_error", '<error message="failed on setup">trace</error>'),
            _case("test_skip", '<skipped message="needs a board"/>'),
        )

        assert [(o.test_id.split("::")[-1], o.kind) for o in read_report(xml)] == [
            ("test_pass", "passed"),
            ("test_fail", "failed"),
            ("test_error", "error"),
            ("test_skip", "skipped"),
        ]


class TestUnexpected:
    """Only a failure for a reason outside the named list is unexpected."""

    def test_the_missing_ai_key_is_an_expected_reason(self) -> None:
        """#884 group A fails this way in CI today."""
        outcomes = [Outcome("t::a", "error", _NO_KEY)]

        assert unexpected(outcomes, EXPECTED_REASONS) == []

    def test_a_new_reason_is_reported_with_its_first_line(self) -> None:
        """A failure no named reason explains is what #892 asks to catch."""
        outcomes = [Outcome("t::a", "failed", "AssertionError: expected 3 tasks\nmore")]

        assert unexpected(outcomes, EXPECTED_REASONS) == [
            ("t::a", "AssertionError: expected 3 tasks")
        ]

    def test_a_new_cause_beside_the_missing_key_is_reported(self) -> None:
        """Config validation lists every cause; each must be expected (Codex P2)."""
        text = (
            "ValueError: Configuration validation failed:\n\n"
            "1. AI provider is 'anthropic' but anthropic_api_key is not set.\n"
            "2. Invalid HTTP port: 99999\n"
        )

        assert unexpected([Outcome("t::a", "error", text)], EXPECTED_REASONS) == [
            ("t::a", "2. Invalid HTTP port: 99999")
        ]

    def test_the_missing_key_alone_in_a_real_traceback_is_expected(self) -> None:
        """pytest repeats the cause in the message and the ``E`` lines."""
        text = (
            'failed on setup with "ValueError: Configuration validation failed:\n\n'
            "1. AI provider is 'anthropic' but anthropic_api_key is not set.\"\n"
            '            error_message = "Configuration validation failed:\\n\\n"\n'
            "E           ValueError: Configuration validation failed:\n"
            "E           \n"
            "E           1. AI provider is 'anthropic' but anthropic_api_key is not set.\n"
        )

        assert unexpected([Outcome("t::a", "error", text)], EXPECTED_REASONS) == []

    def test_numbered_lines_in_the_printed_source_are_not_causes(self) -> None:
        """``--tb=long`` prints each frame's source; its docstrings are not causes.

        ``get_config``'s docstring lists numbered steps ("1. Checks if config
        is already loaded"). pytest prints that source indented, so only the
        message's own lines and the ``E`` lines report the exception. The
        nightly run of 2026-12-06 read the docstring as a new cause and failed
        the job although the only cause was the missing key.
        """
        text = (
            'failed on setup with "ValueError: Configuration validation failed:\n\n'
            "1. AI provider is 'anthropic' but anthropic_api_key is not set.\"\n"
            "    def get_config() -> MarcusConfig:\n"
            '        """\n'
            "        1. Checks if config is already loaded\n"
            "        2. If not, loads from config_marcus.json\n"
            "E           ValueError: Configuration validation failed:\n"
            "E           \n"
            "E           1. AI provider is 'anthropic' but anthropic_api_key is not set.\n"
        )

        assert unexpected([Outcome("t::a", "error", text)], EXPECTED_REASONS) == []

    def test_passes_and_skips_are_never_unexpected(self) -> None:
        """A test that passes or skips needs no reason."""
        outcomes = [
            Outcome("t::a", "passed", ""),
            Outcome("t::b", "skipped", "no board"),
        ]

        assert unexpected(outcomes, EXPECTED_REASONS) == []


class TestMain:
    """The command the workflow runs after the allowed-to-fail step."""

    def test_expected_failures_only_exit_zero(self, tmp_path: Path) -> None:
        """The job stays green when every failure has a named reason."""
        report = tmp_path / "report.xml"
        report.write_text(
            _report(_case("test_a", f'<error message="x">{_NO_KEY}</error>'))
        )

        assert main([str(report)]) == 0

    def test_an_unexpected_failure_exits_one(self, tmp_path: Path) -> None:
        """A new reason fails the step, so the job fails."""
        report = tmp_path / "report.xml"
        report.write_text(
            _report(_case("test_a", '<failure message="boom">KeyError: x</failure>'))
        )

        assert main([str(report)]) == 1

    def test_a_missing_report_exits_one(self, tmp_path: Path) -> None:
        """No report means the step never ran pytest; that is not expected."""
        assert main([str(tmp_path / "absent.xml")]) == 1

    def test_a_report_with_no_tests_exits_one(self, tmp_path: Path) -> None:
        """Zero tests means the files moved or stopped collecting."""
        report = tmp_path / "report.xml"
        report.write_text(_report())

        assert main([str(report)]) == 1
