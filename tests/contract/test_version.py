"""
Contract tests: the written contract cannot change without a version bump.

The written contract is ``docs/architecture/kernel-contract.md`` plus
``tests/contract/reply_shapes.py``. ``tests/contract/fingerprints.json``
records, for each contract version since 2.0.0, a fingerprint of both (the
document's version line left out). If either changes while the version stays
the same, the fingerprint no longer matches the one recorded for that version
and the suite fails, printing what to do.

The record is append-only. In CI, ``CONTRACT_BASE_REF`` names the commit the
change is measured against (a pull request's base branch, or the commit
before a push), and a fingerprint recorded there may not be rewritten here:
that is how "edit the contract and paste the new fingerprint over the old
version" is caught.
"""

import json
import os
import re
import subprocess  # nosec B404 - reading our own git history, fixed argv
from typing import Dict, Tuple

import pytest

from src.marcus_mcp.kernel_contract import KERNEL_CONTRACT_VERSION
from tests.contract.contract_doc import (
    CONTRACT_DOC,
    REPO_ROOT,
    fingerprint,
    stated_version,
)
from tests.contract.reply_shapes import REPLY_SHAPES

FINGERPRINTS_PATH = REPO_ROOT / "tests" / "contract" / "fingerprints.json"
_RELATIVE = "tests/contract/fingerprints.json"


def _recorded() -> Dict[str, str]:
    return dict(json.loads(FINGERPRINTS_PATH.read_text()))


def _semver(version: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def test_the_document_and_the_code_state_the_same_version() -> None:
    """``kernel-contract.md`` and ``KERNEL_CONTRACT_VERSION`` agree."""
    assert stated_version(CONTRACT_DOC.read_text()) == KERNEL_CONTRACT_VERSION


def test_the_written_contract_is_the_one_recorded_for_its_version() -> None:
    """A change to the document or the reply shapes needs a new version."""
    current = fingerprint(CONTRACT_DOC.read_text(), REPLY_SHAPES)
    recorded = _recorded().get(KERNEL_CONTRACT_VERSION)

    assert recorded == current, (
        f"The written contract (kernel-contract.md and reply_shapes.py) "
        f"changed but its version, {KERNEL_CONTRACT_VERSION}, did not. Bump the "
        "version in kernel-contract.md and in src/marcus_mcp/kernel_contract.py "
        "(section 1 says which part), add a row to the version history, and "
        f'record the new version in {_RELATIVE}: "<new version>": '
        f'"{current}". Never rewrite an existing entry.'
        if recorded is not None
        else f"Contract version {KERNEL_CONTRACT_VERSION} has no recorded "
        f'fingerprint. Add it to {_RELATIVE}: "{KERNEL_CONTRACT_VERSION}": "{current}".'
    )


def test_the_current_version_is_the_newest_recorded() -> None:
    """A version is only ever bumped up."""
    assert max(_recorded(), key=_semver) == KERNEL_CONTRACT_VERSION


def test_every_recorded_version_is_in_the_version_history() -> None:
    """Each recorded version has a row saying what changed."""
    text = CONTRACT_DOC.read_text()
    rows = set(re.findall(r"^\| (\d+\.\d+\.\d+) \|", text, re.MULTILINE))

    assert sorted(set(_recorded()) - rows) == []


def test_no_recorded_fingerprint_is_rewritten() -> None:
    """Every fingerprint at the base commit is unchanged here."""
    base_ref = os.environ.get("CONTRACT_BASE_REF", "")
    if not base_ref:
        pytest.skip("CONTRACT_BASE_REF is not set; CI sets it to the base commit")
    shown = subprocess.run(  # nosec B603 B607 - fixed argv, our own repository
        ["git", "show", f"{base_ref}:{_RELATIVE}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if shown.returncode != 0 and re.search(
        r"does not exist in|exists on disk, but not in", shown.stderr
    ):
        pytest.skip(f"{_RELATIVE} does not exist at {base_ref} yet")
    assert shown.returncode == 0, shown.stderr
    before: Dict[str, str] = json.loads(shown.stdout)
    after = _recorded()

    rewritten = {
        version: {"base": print_, "here": after.get(version)}
        for version, print_ in before.items()
        if after.get(version) != print_
    }

    assert rewritten == {}, (
        f"{_RELATIVE} rewrote or removed the fingerprint of {sorted(rewritten)}. "
        "A released contract version never changes; bump the version instead."
    )
