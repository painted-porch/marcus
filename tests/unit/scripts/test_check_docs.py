"""Unit tests for scripts/check_docs.py, the strict-page documentation check."""

import pytest

from scripts.check_docs import SOURCE, strict_warnings

pytestmark = pytest.mark.unit


def test_strict_warnings_warning_on_strict_page_is_returned() -> None:
    """A broken link on a builders' page fails the check."""
    line = f"{SOURCE}/build-on-marcus/rules.md:4: WARNING: target not found"
    assert strict_warnings(line) == [line]


def test_strict_warnings_warning_on_older_page_is_ignored() -> None:
    """Pages not yet held to zero do not fail the check."""
    assert strict_warnings(f"{SOURCE}/systems/README.md:4: WARNING: x") == []


def test_strict_warnings_warning_in_included_contract_is_returned() -> None:
    """The kernel contract is published from outside the source folder."""
    line = "docs/architecture/kernel-contract.md:9: WARNING: target not found"
    assert strict_warnings(line) == [line]


def test_strict_warnings_line_without_warning_is_ignored() -> None:
    """Ordinary build output is not a finding."""
    assert strict_warnings(f"{SOURCE}/index.rst: reading") == []
