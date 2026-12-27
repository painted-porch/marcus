"""
Integration tests: the code review runs a builder's tests with real programs.

Each case here passed the review, or was wrongly turned down, until the fixes
of painted-porch/marcus-software#14 were carried over.
"""

import asyncio
import subprocess
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from src.ai.validation import work_analyzer
from src.ai.validation.validation_models import (
    SourceFile,
    ValidationResult,
    WorkEvidence,
)
from src.ai.validation.work_analyzer import WorkAnalyzer

pytestmark = [pytest.mark.integration, pytest.mark.internal]

TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"


async def review(root: Path, files: dict[str, str], changed: str) -> ValidationResult:
    """Write the files, and run the tests that go with the changed one."""
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    with patch.object(work_analyzer, "LLMAbstraction"):
        analyzer = WorkAnalyzer()
    source = SourceFile(
        path=str(root / changed),
        relative_path=changed,
        size_bytes=1,
        content=files[changed],
        has_placeholders=False,
        extension=".py",
        modified_time=datetime(2026, 12, 27),
    )
    return await analyzer._validate_runtime(
        Mock(id="card"),
        WorkEvidence(
            source_files=[source],
            design_artifacts=[],
            decisions=[],
            project_root=str(root),
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("body", "passed"), [("a - b", False), ("a + b", True)])
@pytest.mark.parametrize(
    ("test", "changed", "setup"),
    [
        ("tests/test_acceptance.py", "tests/test_acceptance.py", "pyproject.toml"),
        ("calc_test.py", "calc.py", "pyproject.toml"),
        ("the (new) one/test_calc.py", "calc.py", "pyproject.toml"),
        ("test_calc.py", "calc.py", "setup.py"),
        ("test_calc.py", "calc.py", "package.json"),
        ("test_calc.py", "calc.py", "nothing.txt"),
    ],
    ids=[
        "a test named after no file",
        "a test beside the file",
        "a space and brackets",
        "a setup.py",
        "a front end as well",
        "no packaging file",
    ],
)
async def test_the_tests_decide(
    tmp_path: Path, test: str, changed: str, setup: str, body: str, passed: bool
) -> None:
    """A failing test is noticed and a passing one is believed."""
    files = {
        "calc.py": f"def add(a, b):\n    return {body}\n",
        test: TEST,
        "pytest.ini": "[pytest]\npythonpath = .\n",
        setup: "{}" if setup == "package.json" else "",
    }
    if test.startswith("the"):
        # Not in the place that matches calc.py, so the builder changed it.
        changed = test

    result = await review(tmp_path, files, changed)

    assert (result.executed, result.passed) == (True, passed), result.ai_reasoning
    assert passed or "1 failed" in result.ai_reasoning


@pytest.mark.asyncio
async def test_a_noisy_test_that_never_ends_is_stopped_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its output fills the pipe, and nobody may wait for it to empty."""
    monkeypatch.setattr(work_analyzer, "TEST_TIMEOUT", 3.0)
    files = {
        "calc.py": "",
        "pytest.ini": "[pytest]\naddopts = -s\n",
        "test_calc.py": "def test_noise():\n    while True:\n"
        "        print('x' * 10_000)\n",
    }

    result = await asyncio.wait_for(review(tmp_path, files, "calc.py"), timeout=30)

    assert "timed out" in result.issues[0].issue


@pytest.mark.asyncio
async def test_tests_that_never_end_are_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And so is everything they started; it used to run on."""
    monkeypatch.setattr(work_analyzer, "TEST_TIMEOUT", 3.0)
    marker = f"sleep 61{time.time_ns() % 10**6}"
    files = {
        "calc.py": "",
        "test_calc.py": "import subprocess\n\n\ndef test_wait():\n"
        f"    subprocess.run({marker!r}, shell=True)\n",
    }

    result = await review(tmp_path, files, "calc.py")

    left = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
    assert (result.passed, left.stdout) == (False, "")
    assert "timed out" in result.issues[0].issue
