"""
Unit tests for scripts/rehearse_extensions.py (issue #1071).

The tool runs every extension's zero-spend rehearsal against one kernel
commit. These tests never start a process: every command the tool would run
goes to a scripted stand-in, so they check what the tool decides, not what an
extension does.
"""

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import pytest

_TOOL_PATH = Path(__file__).resolve().parents[3] / "scripts" / "rehearse_extensions.py"


def _load_tool() -> ModuleType:
    """Import the script by path; ``scripts/`` is not a package."""
    spec = importlib.util.spec_from_file_location("rehearse_extensions", _TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["rehearse_extensions"] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()

SHA = "a" * 40
PASS_LINE = "    verdict: PASS (done 13 of 13 chain cards, bundles 4, paid hosts 0)"


class FakeRunner:
    """Stand in for every process the tool starts.

    Parameters
    ----------
    replies : Mapping[str, Tuple[int, str]]
        Substring of a command line mapped to its exit code and output.
    kernel_code_at : Mapping[str, str]
        Interpreter path mapped to what the kernel-code probe prints for it:
        the folder it would load kernel code from. An interpreter not named
        holds none.
    dirty : str
        What ``git status --porcelain`` prints.
    broken : Sequence[str]
        Interpreters whose probe cannot run at all.
    """

    def __init__(
        self,
        replies: Optional[Mapping[str, Tuple[int, str]]] = None,
        kernel_code_at: Optional[Mapping[str, str]] = None,
        dirty: str = "",
        broken: Sequence[str] = (),
    ) -> None:
        self.replies = dict(replies or {})
        self.kernel_code_at = dict(kernel_code_at or {})
        self.dirty = dirty
        self.broken = list(broken)
        self.calls: List[List[str]] = []
        self.environments: List[Dict[str, str]] = []

    def __call__(
        self, argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: int
    ) -> "tool.Completed":
        argv = [str(part) for part in argv]
        self.calls.append(argv)
        self.environments.append(dict(env))
        line = " ".join(argv)
        if "rev-parse" in argv:
            return tool.Completed(0, SHA + "\n")
        if "status" in argv and "--porcelain" in argv:
            return tool.Completed(0, self.dirty)
        if "worktree" in argv and "add" in argv:
            Path(argv[argv.index("--detach") + 1]).mkdir(parents=True)
            return tool.Completed(0, "")
        if "worktree" in argv:
            return tool.Completed(0, "")
        if tool.KERNEL_CODE_PROBE in argv and argv[0] in self.broken:
            return tool.Completed(127, "could not start\n")
        if tool.KERNEL_CODE_PROBE in argv:
            return tool.Completed(0, self.kernel_code_at.get(argv[0], "") + "\n")
        for needle, (code, output) in self.replies.items():
            if needle in line:
                return tool.Completed(code, output)
        return tool.Completed(0, "")

    def lines(self) -> List[str]:
        """Every command line the tool ran, joined with spaces."""
        return [" ".join(call) for call in self.calls]


@pytest.fixture
def interpreter(tmp_path: Path) -> Path:
    """Create a file standing in for a Python interpreter."""
    path = tmp_path / "kernel-env" / "bin" / "python"
    path.parent.mkdir(parents=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def citation_repo(tmp_path: Path) -> Path:
    """Create a folder shaped like the citation verifier's repository."""
    repo = tmp_path / "citation-verifier"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "rehearsal.sh").write_text("#!/bin/sh\n")
    python = repo / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    return repo


@pytest.fixture
def options(
    tmp_path: Path, interpreter: Path, citation_repo: Path
) -> Callable[..., "tool.Options"]:
    """Build the tool's options for one citation-verifier rehearsal."""

    def build(**changes: object) -> "tool.Options":
        values: Dict[str, object] = {
            "checkout": tmp_path / "kernel",
            "ref": "HEAD",
            "kernel_python": interpreter,
            "out": tmp_path / "out",
            "only": "citation",
            "skip": None,
            "overrides": {"citation.repo": str(citation_repo)},
        }
        values.update(changes)
        (tmp_path / "kernel").mkdir(exist_ok=True)
        return tool.Options(**values)

    return build


@pytest.mark.unit
class TestSelection:
    """Which rehearsals a run covers."""

    def test_select_with_no_filter_returns_all_eight(self) -> None:
        """The release checklist names eight rehearsals; all run by default."""
        assert [r.key for r in tool.select(None, None)] == [
            "toolkit",
            "citation",
            "clinical",
            "system-of-record",
            "numeric",
            "minecraft",
            "wargame",
            "termite",
        ]

    def test_select_only_keeps_the_named_in_checklist_order(self) -> None:
        """``--only`` keeps the table's order, whatever order was typed."""
        chosen = tool.select("termite,toolkit", None)
        assert [r.key for r in chosen] == ["toolkit", "termite"]

    def test_select_skip_removes_the_named(self) -> None:
        """``--skip`` leaves the other seven."""
        assert "minecraft" not in [r.key for r in tool.select(None, "minecraft")]

    def test_select_unknown_name_is_a_usage_error(self) -> None:
        """A misspelt name must not silently run nothing."""
        with pytest.raises(tool.UsageError, match="citaton"):
            tool.select("citaton", None)

    def test_select_public_is_what_ci_can_run(self) -> None:
        """Only rehearsals needing nothing but public repositories are public."""
        assert [r.key for r in tool.REHEARSALS if r.public] == [
            "toolkit",
            "citation",
            "system-of-record",
        ]


@pytest.mark.unit
class TestCleanEnvironment:
    """The environment every rehearsal process is given."""

    @pytest.mark.parametrize("key", ["ANTHROPIC_API_KEY", "CLAUDE_API_KEY"])
    def test_clean_environment_drops_provider_keys(self, key: str) -> None:
        """No rehearsal may be able to make a paid call."""
        assert key not in tool.clean_environment({key: "sk-test", "HOME": "/h"}, {})

    def test_clean_environment_drops_pythonpath(self) -> None:
        """An inherited PYTHONPATH could put another checkout's code in reach."""
        assert "PYTHONPATH" not in tool.clean_environment({"PYTHONPATH": "/x"}, {})

    def test_clean_environment_applies_the_step_additions(self) -> None:
        """A step's own variables are added after the stripping."""
        env = tool.clean_environment({"HOME": "/h"}, {"KERNEL_PYTHON": "/k"})
        assert env == {"HOME": "/h", "KERNEL_PYTHON": "/k"}


@pytest.mark.unit
class TestSettings:
    """Where each rehearsal finds its repository, interpreter and data."""

    def test_default_python_follows_an_overridden_repository(self) -> None:
        """Moving the repository moves its ``.venv`` default with it."""
        citation = next(r for r in tool.REHEARSALS if r.key == "citation")
        settings = tool.resolve_settings(citation, {"citation.repo": "/ci/cv"})
        assert settings["python"] == "/ci/cv/.venv/bin/python"

    def test_override_of_an_unknown_setting_is_a_usage_error(self) -> None:
        """A misspelt setting must not be ignored."""
        with pytest.raises(tool.UsageError, match="citation.repoo"):
            tool.parse_overrides(["citation.repoo=/x"])

    def test_override_without_equals_is_a_usage_error(self) -> None:
        """``--set`` takes NAME=VALUE."""
        with pytest.raises(tool.UsageError, match="NAME=VALUE"):
            tool.parse_overrides(["citation.repo"])


@pytest.mark.unit
class TestJudges:
    """How one rehearsal's output becomes PASS or FAIL."""

    def test_verdict_line_pass_is_a_pass(self) -> None:
        """The scripts end with ``verdict: PASS (...)``."""
        assert tool.judge_verdict_line("noise\n" + PASS_LINE + "\n").passed

    def test_verdict_line_detail_is_what_the_script_counted(self) -> None:
        """The row repeats the script's own counts, without the word PASS."""
        detail = tool.judge_verdict_line(PASS_LINE + "\n").detail
        assert detail == "done 13 of 13 chain cards, bundles 4, paid hosts 0"

    def test_verdict_line_fail_is_a_fail(self) -> None:
        """A FAIL verdict is never read as a pass."""
        assert not tool.judge_verdict_line("    verdict: FAIL (2 problems)\n").passed

    def test_missing_verdict_line_is_a_fail(self) -> None:
        """Output that never reached its verdict did not pass."""
        assert not tool.judge_verdict_line("server started\n").passed

    def test_verdict_file_with_every_check_true_is_a_pass(self, tmp_path: Path) -> None:
        """The toolkit and the war game write VERDICT.json."""
        path = tmp_path / "VERDICT.json"
        path.write_text(json.dumps({"PASS": True, "checks": {"a": True, "b": True}}))
        assert tool.judge_verdict_file(path) == tool.Verdict(True, "2 of 2 checks")

    def test_verdict_file_names_the_failed_check(self, tmp_path: Path) -> None:
        """One false check fails the rehearsal and is named."""
        path = tmp_path / "VERDICT.json"
        path.write_text(json.dumps({"PASS": True, "checks": {"a": True, "b": False}}))
        assert "b" in tool.judge_verdict_file(path).detail

    def test_missing_verdict_file_is_a_fail(self, tmp_path: Path) -> None:
        """No record means no pass."""
        assert not tool.judge_verdict_file(tmp_path / "VERDICT.json").passed

    def test_junit_with_every_test_passed_is_a_pass(self, tmp_path: Path) -> None:
        """Termite mound's rehearsal is its integration tests."""
        path = tmp_path / "junit.xml"
        path.write_text(
            '<testsuites><testsuite tests="4" failures="0" errors="0" '
            'skipped="0"/></testsuites>'
        )
        assert tool.judge_junit(path) == tool.Verdict(True, "4 of 4 tests passed")

    def test_junit_with_a_skipped_test_is_a_fail(self, tmp_path: Path) -> None:
        """Those tests skip when given no kernel checkout: a skip proves nothing."""
        path = tmp_path / "junit.xml"
        path.write_text(
            '<testsuites><testsuite tests="4" failures="0" errors="0" '
            'skipped="4"/></testsuites>'
        )
        assert not tool.judge_junit(path).passed

    def test_junit_with_no_tests_is_a_fail(self, tmp_path: Path) -> None:
        """An empty run is not a pass."""
        path = tmp_path / "junit.xml"
        path.write_text('<testsuites><testsuite tests="0"/></testsuites>')
        assert not tool.judge_junit(path).passed

    def test_marker_absent_is_a_fail(self) -> None:
        """Minecraft passes only when its last guard line was printed."""
        assert not tool.judge_marker("=== image ok\n", tool.MINECRAFT_MARKER).passed


@pytest.mark.unit
class TestRehearse:
    """A whole run, with every process replaced by a stand-in."""

    def test_passing_rehearsal_is_reported_as_pass(
        self, options: Callable[..., "tool.Options"]
    ) -> None:
        """Exit 0 with a PASS verdict line is a pass."""
        shell = FakeRunner({"rehearsal.sh": (0, PASS_LINE + "\n")})
        outcomes = tool.rehearse(options(), shell, {})
        assert [(o.key, o.status) for o in outcomes] == [("citation", "PASS")]

    def test_nonzero_exit_is_a_fail_even_with_a_pass_line(
        self, options: Callable[..., "tool.Options"]
    ) -> None:
        """A script that printed PASS and then crashed did not pass."""
        shell = FakeRunner({"rehearsal.sh": (3, PASS_LINE + "\n")})
        assert tool.rehearse(options(), shell, {})[0].status == "FAIL"

    def test_missing_repository_is_not_run(
        self, options: Callable[..., "tool.Options"], tmp_path: Path
    ) -> None:
        """A rehearsal that cannot start is reported, never dropped."""
        missing = {"citation.repo": str(tmp_path / "nowhere")}
        outcome = tool.rehearse(options(overrides=missing), FakeRunner(), {})[0]
        assert (outcome.status, "nowhere" in outcome.detail) == ("NOT RUN", True)

    def test_kernel_python_holding_kernel_code_is_refused(
        self, options: Callable[..., "tool.Options"], interpreter: Path
    ) -> None:
        """An interpreter that can load kernel code from elsewhere hides deletions."""
        shell = FakeRunner(
            kernel_code_at={str(interpreter): "/Users/dev/marcus/src/marcus_mcp"}
        )
        with pytest.raises(tool.UsageError, match="/Users/dev/marcus/src"):
            tool.rehearse(options(), shell, {})

    def test_uncommitted_changes_are_refused(
        self, options: Callable[..., "tool.Options"]
    ) -> None:
        """Only a commit is rehearsed, so unsaved edits would go untested."""
        shell = FakeRunner(dirty=" M src/core/models.py\n")
        with pytest.raises(tool.UsageError, match="uncommitted"):
            tool.rehearse(options(), shell, {})

    def test_rehearsal_is_served_from_its_own_checkout_of_the_commit(
        self, options: Callable[..., "tool.Options"], tmp_path: Path
    ) -> None:
        """Each rehearsal gets a clean copy, so one cannot dirty another's."""
        shell = FakeRunner({"rehearsal.sh": (0, PASS_LINE + "\n")})
        tool.rehearse(options(), shell, {})
        expected = (
            f"worktree add --detach {tmp_path / 'out' / 'checkouts' / 'citation'} {SHA}"
        )
        assert any(expected in line for line in shell.lines())

    def test_checkout_is_removed_after_a_failure(
        self, options: Callable[..., "tool.Options"]
    ) -> None:
        """A failed rehearsal must not leave a worktree registered."""
        shell = FakeRunner({"rehearsal.sh": (1, "boom\n")})
        tool.rehearse(options(), shell, {})
        assert any("worktree remove --force" in line for line in shell.lines())

    def test_rehearsal_process_gets_no_provider_key(
        self, options: Callable[..., "tool.Options"]
    ) -> None:
        """The key in the caller's environment never reaches the rehearsal."""
        shell = FakeRunner({"rehearsal.sh": (0, PASS_LINE + "\n")})
        tool.rehearse(options(), shell, {"ANTHROPIC_API_KEY": "sk-test"})
        assert not any("ANTHROPIC_API_KEY" in env for env in shell.environments)

    def test_extension_python_holding_kernel_code_is_not_run(
        self, options: Callable[..., "tool.Options"], citation_repo: Path
    ) -> None:
        """An extension must reach the kernel over MCP only."""
        ext_python = str(citation_repo / ".venv" / "bin" / "python")
        shell = FakeRunner(kernel_code_at={ext_python: "/site-packages/src/marcus_mcp"})
        outcome = tool.rehearse(options(), shell, {})[0]
        assert (outcome.status, "kernel code" in outcome.detail) == ("NOT RUN", True)

    def test_extension_python_that_cannot_run_is_not_run(
        self, options: Callable[..., "tool.Options"], citation_repo: Path
    ) -> None:
        """One broken interpreter stops its own rehearsal, not the whole run."""
        ext_python = str(citation_repo / ".venv" / "bin" / "python")
        outcome = tool.rehearse(options(), FakeRunner(broken=[ext_python]), {})[0]
        assert outcome.status == "NOT RUN"

    def test_kernel_python_that_cannot_run_is_refused(
        self, options: Callable[..., "tool.Options"], interpreter: Path
    ) -> None:
        """Nothing can be rehearsed without an interpreter to serve the kernel."""
        with pytest.raises(tool.UsageError, match="could not be run"):
            tool.rehearse(options(), FakeRunner(broken=[str(interpreter)]), {})

    def test_records_folder_holding_old_checkouts_is_refused(
        self, options: Callable[..., "tool.Options"], tmp_path: Path
    ) -> None:
        """A second run into the same folder would collide with the first's copies."""
        (tmp_path / "out" / "checkouts" / "citation").mkdir(parents=True)
        with pytest.raises(tool.UsageError, match="--out"):
            tool.rehearse(options(), FakeRunner(), {})

    def test_relative_repository_is_made_absolute(
        self, options: Callable[..., "tool.Options"], citation_repo: Path
    ) -> None:
        """Each command runs in its own directory, so a relative path would break."""
        runner = FakeRunner({"rehearsal.sh": (0, PASS_LINE + "\n")})
        relative = {"citation.repo": os.path.relpath(citation_repo)}
        tool.rehearse(options(overrides=relative), runner, {})
        script = str(citation_repo / "scripts" / "rehearsal.sh")
        assert any(line.startswith(script) for line in runner.lines())

    def test_termite_without_pytest_in_the_kernel_python_is_not_run(
        self, options: Callable[..., "tool.Options"], tmp_path: Path
    ) -> None:
        """Termite's rehearsal is its tests, run under the kernel's interpreter."""
        (tmp_path / "termite-mound").mkdir()
        runner = FakeRunner({"import pytest": (1, "No module named 'pytest'\n")})
        chosen = options(
            only="termite", overrides={"termite.repo": str(tmp_path / "termite-mound")}
        )
        outcome = tool.rehearse(chosen, runner, {})[0]
        assert (outcome.status, "pytest" in outcome.detail) == ("NOT RUN", True)

    def test_wargame_without_the_toolkit_in_the_kernel_python_is_not_run(
        self, options: Callable[..., "tool.Options"], tmp_path: Path
    ) -> None:
        """The war game starts the kernel under the interpreter it runs in."""
        (tmp_path / "wargame").mkdir()
        runner = FakeRunner(
            {"import marcus_toolkit": (1, "No module named 'marcus_toolkit'\n")}
        )
        chosen = options(
            only="wargame", overrides={"wargame.repo": str(tmp_path / "wargame")}
        )
        outcome = tool.rehearse(chosen, runner, {})[0]
        assert (outcome.status, "requirements.txt" in outcome.detail) == (
            "NOT RUN",
            True,
        )

    def test_relative_clinical_manifest_is_made_absolute(
        self, options: Callable[..., "tool.Options"], tmp_path: Path
    ) -> None:
        """The script runs in the extension's repository, not where you typed."""
        repo = tmp_path / "hospital"
        (repo / "scripts").mkdir(parents=True)
        (repo / ".venv" / "bin").mkdir(parents=True)
        (repo / ".venv" / "bin" / "python").write_text("#!/bin/sh\n")
        manifest = tmp_path / "cases" / "manifest.json"
        manifest.parent.mkdir()
        manifest.write_text("{}")
        runner = FakeRunner({"rehearsal.sh": (0, "verdict: PASS (checks 13 of 13)\n")})
        chosen = options(
            only="clinical",
            overrides={
                "clinical.repo": str(repo),
                "clinical.manifest": os.path.relpath(manifest),
            },
        )
        tool.rehearse(chosen, runner, {})
        script = next(call for call in runner.calls if "rehearsal.sh" in call[0])
        assert script[2] == str(manifest)

    def test_failed_script_reports_its_own_verdict(
        self, options: Callable[..., "tool.Options"]
    ) -> None:
        """The row says why the script failed, not only its exit status."""
        shell = FakeRunner({"rehearsal.sh": (1, "    verdict: FAIL (2 problems)\n")})
        detail = tool.rehearse(options(), shell, {})[0].detail
        assert detail == "exit 1; FAIL (2 problems)"


@pytest.mark.unit
class TestReport:
    """What a run leaves behind and how it exits."""

    def test_exit_code_is_zero_when_every_rehearsal_passed(self) -> None:
        """Zero means every selected rehearsal passed."""
        outcomes = [tool.Outcome("citation", "Citation verifier", "PASS", "", "")]
        assert tool.exit_code(outcomes) == 0

    @pytest.mark.parametrize("status", ["FAIL", "NOT RUN"])
    def test_exit_code_is_one_when_any_did_not_pass(self, status: str) -> None:
        """A rehearsal that failed or could not run fails the gate."""
        outcomes = [
            tool.Outcome("toolkit", "Toolkit live check", "PASS", "", ""),
            tool.Outcome("citation", "Citation verifier", status, "why", ""),
        ]
        assert tool.exit_code(outcomes) == 1

    def test_exit_code_is_one_when_nothing_ran(self) -> None:
        """An empty run proves nothing."""
        assert tool.exit_code([]) == 1

    def test_results_keep_a_pipe_in_a_detail_inside_its_cell(self) -> None:
        """A ``|`` in a detail must not split the table row."""
        outcomes = [tool.Outcome("citation", "Citation verifier", "FAIL", "a|b", "")]
        text = tool.render_results(SHA, Path("/k/python"), outcomes)
        assert "| Citation verifier | FAIL | a\\|b |" in text

    def test_failure_tail_shows_the_end_of_the_output(self, tmp_path: Path) -> None:
        """A failed row's last lines are printed, so CI's log explains it."""
        (tmp_path / "output.txt").write_text("\n".join(f"line {n}" for n in range(100)))
        outcome = tool.Outcome(
            "citation", "Citation verifier", "FAIL", "", str(tmp_path)
        )
        assert tool.failure_tail(outcome, lines=3).splitlines()[-3:] == [
            "line 97",
            "line 98",
            "line 99",
        ]

    def test_failure_tail_is_empty_for_a_pass(self, tmp_path: Path) -> None:
        """Only rows that did not pass are explained."""
        outcome = tool.Outcome(
            "citation", "Citation verifier", "PASS", "", str(tmp_path)
        )
        assert tool.failure_tail(outcome) == ""

    def test_results_name_every_rehearsal_and_the_commit(self) -> None:
        """The record says what was tested and how each rehearsal ended."""
        outcomes = [tool.Outcome("citation", "Citation verifier", "PASS", "13", "r")]
        text = tool.render_results(SHA, Path("/k/python"), outcomes)
        assert (SHA in text, "| Citation verifier | PASS | 13 |" in text) == (
            True,
            True,
        )
