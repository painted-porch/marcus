"""
The tests from ``tests/unit/experiments/test_dataset_leak_scan.py`` that
start real processes (``git``, ``bash``, a shell). A unit test may not start
one, so they live here, where the pull-request job ``Internal Integration
Tests`` runs them (#1020).

Tests for the Tow dataset leak scanner.

The scanner guards the repository against any copy of the Tow Center's
protected excerpts or their ground-truth URLs, in plain text, split
across string literals, or hidden in an encoded payload. Every test
uses an invented dataset written to ``tmp_path``; no real excerpt
appears here.
"""

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from runners.dataset_leak_scan import (
    DatasetFacts,
    load_dataset,
    scan_ref,
)

pytestmark = [pytest.mark.integration, pytest.mark.internal]


FAKE_EXCERPT = "The lighthouse keeper counted eleven boats before the fog rolled in"


FAKE_URL = (
    "https://www.coastalledger.example/2024/05/02/harbor/lighthouse-keeper-count/"
)


FAKE_LABEL = "Coastal Ledger Perplexity"  # what the dataset's first column really holds


@pytest.fixture
def dataset_csv(tmp_path: Path) -> Path:
    """Write a one-row invented dataset in the Tow CSV column layout."""
    csv_path = tmp_path / "dataset.csv"
    header = "Column 19,Tech Platform,Publication,Source URL,Prompt\n"
    row = f'"{FAKE_LABEL}",Perplexity,Coastal Ledger,{FAKE_URL},"{FAKE_EXCERPT}"\n'
    csv_path.write_text(header + row, encoding="utf-8")
    return csv_path


@pytest.fixture
def facts(dataset_csv: Path) -> DatasetFacts:
    """Load the invented dataset."""
    return load_dataset(str(dataset_csv))


class TestScanRef:
    """Test suite for scanning a git tree."""

    def _repo(self, tmp_path: Path) -> Path:
        repo = tmp_path / "repo"
        repo.mkdir()
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
        (repo / "On the Record.md").write_text(
            f"quote: {FAKE_EXCERPT}\n", encoding="utf-8"
        )
        (repo / "clean.md").write_text("nothing here\n", encoding="utf-8")
        (repo / "blob.bin").write_bytes(b"\x00\x01" + FAKE_EXCERPT.encode())
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-q",
                "-m",
                "x",
            ],
            check=True,
            env=env,
        )
        return repo

    def test_ref_scan_finds_the_leak_in_a_path_with_spaces(
        self, facts: DatasetFacts, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Paths with spaces are read whole, and binary blobs are skipped."""
        repo = self._repo(tmp_path)

        leaking = scan_ref("HEAD", facts, repo=repo)

        out = capsys.readouterr().out
        assert leaking == 1
        assert "On the Record.md" in out
        assert FAKE_EXCERPT not in out

    def test_ref_scan_does_not_fetch_blobs_with_binary_suffixes(
        self, facts: DatasetFacts, tmp_path: Path
    ) -> None:
        """Known binary suffixes are skipped before ``git show`` (Codex on PR #762)."""
        repo = self._repo(tmp_path)
        (repo / "big.sqlite3").write_bytes(b"\x00" * 16)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "commit.gpgsign=false",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.com",
                "commit",
                "-q",
                "-m",
                "y",
            ],
            check=True,
        )
        import runners.dataset_leak_scan as module

        shown: list = []
        real_git = module._git

        def counting_git(args: list, repo_path: object) -> bytes:
            if args and args[0] == "show":
                shown.append(args[1])
            return real_git(args, repo_path)

        with patch.object(module, "_git", side_effect=counting_git):
            scan_ref("HEAD", facts, repo=repo)

        assert not any(s.endswith("big.sqlite3") for s in shown)
