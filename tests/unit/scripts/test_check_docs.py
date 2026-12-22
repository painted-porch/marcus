"""Unit tests for scripts/check_docs.py, the strict-page documentation check."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.check_docs import SOURCE, main, strict_warnings

pytestmark = pytest.mark.unit


def test_strict_warnings_warning_on_strict_page_is_returned() -> None:
    """A broken link on a builders' page fails the check."""
    line = f"{SOURCE}/build-with-marcus/rules.md:4: WARNING: target not found"
    assert strict_warnings(line) == [line]


def test_strict_warnings_warning_on_older_page_is_ignored() -> None:
    """Pages not yet held to zero do not fail the check."""
    assert strict_warnings(f"{SOURCE}/api/auto/src.core.rst:4: WARNING: x") == []


@pytest.mark.parametrize(
    "kind",
    [
        "myst.xref_missing",
        "toc.not_readable",
        "ref.doc",
        "ref.ref",
        "download.not_readable",
        "image.not_readable",
    ],
)
def test_strict_warnings_broken_link_on_older_page_is_returned(kind: str) -> None:
    """A dead link or menu entry fails the check wherever it is."""
    line = f"{SOURCE}/api/auto/src.core.rst:4: WARNING: target not found [{kind}]"
    assert strict_warnings(line) == [line]


def test_strict_warnings_warning_in_included_contract_is_returned() -> None:
    """The kernel contract is published from outside the source folder."""
    line = "docs/architecture/kernel-contract.md:9: WARNING: target not found"
    assert strict_warnings(line) == [line]


def test_strict_warnings_line_without_warning_is_ignored() -> None:
    """Ordinary build output is not a finding."""
    assert strict_warnings(f"{SOURCE}/index.rst: reading") == []


def test_main_rerun_same_folder_reads_every_page_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A cached build prints no warning for an unchanged page, hiding it."""
    run = Mock(return_value=Mock(returncode=0, stderr=""))
    monkeypatch.setattr("scripts.check_docs.subprocess.run", run)
    monkeypatch.setattr("sys.argv", ["check_docs.py", "--out", str(tmp_path)])

    assert main() == 0

    assert "--fresh-env" in run.call_args.args[0]
