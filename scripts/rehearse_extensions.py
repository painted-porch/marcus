#!/usr/bin/env python3
"""
Run extensions' zero-spend rehearsals against one kernel commit (issue #1071).

An extension is a program in its own repository that uses the Marcus kernel
through its MCP tools. Each has a rehearsal: a full run against a real kernel
server with the model switched off and every provider key removed, so it costs
nothing. This tool runs the rehearsals listed on line 3 of
``docs/program/RELEASE-CHECKLIST.md`` and judges each against the pass line
that checklist names.

What it guarantees:

- Only a commit is rehearsed. A checkout with uncommitted changes is refused,
  because those changes would go untested.
- Every rehearsal is served from its own clean copy of that commit (a detached
  git worktree, removed afterwards), so one rehearsal cannot dirty another's.
- The interpreter that serves the kernel holds the kernel's dependencies and
  no kernel code. An interpreter with the kernel installed in editable mode
  loads any module the commit deleted from the folder it was installed from,
  and the rehearsal then passes on code the commit no longer has.
- Every model-provider key and ``PYTHONPATH`` are stripped from every process.
- A rehearsal that cannot start (its repository or data is missing) is
  reported as ``NOT RUN`` and fails the run. Nothing is skipped silently.

Usage
-----
Every rehearsal, as a pre-merge gate on the maintainer's machine::

    python scripts/rehearse_extensions.py --kernel-python <interpreter>

Only those that need nothing but public repositories, as CI runs them::

    python scripts/rehearse_extensions.py --kernel-python <interpreter> \
        --only toolkit,citation,system-of-record \
        --set toolkit.python=<interpreter with marcus-toolkit> \
        --set citation.repo=<clone of painted-porch/citation-verifier> \
        --set citation.python=<interpreter with that clone installed>

``--list`` prints every rehearsal with its settings and their defaults.

Exit status: 0 when every selected rehearsal passed, 1 when any failed or
could not run, 2 when the run was refused before it started.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

# The only XML read is the test report pytest itself just wrote.
import xml.etree.ElementTree as ElementTree  # nosec B405
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

#: Removed from every process, so no rehearsal can make a paid call.
PROVIDER_KEYS = (
    "ANTHROPIC_API_KEY",
    "CLAUDE_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "PERPLEXITY_API_KEY",
)

#: Prints the folder this interpreter would load the kernel's code from, or
#: nothing when it can load none. Run from an empty directory, so the answer
#: is about the interpreter and not about where the tool was started.
KERNEL_CODE_PROBE = (
    "import importlib.util as u\n"
    "try:\n"
    "    s = u.find_spec('src.marcus_mcp')\n"
    "except ModuleNotFoundError:\n"
    "    s = None\n"
    "print(next(iter(s.submodule_search_locations or [s.origin]), '') if s else '')"
)

#: The last line Minecraft's harness prints when every guard passed.
MINECRAFT_MARKER = (
    "=== CONFIG_ONLY: no agent and no planning pass started, nothing spent"
)

_VERDICT_LINE = re.compile(r"^\s*verdict:\s*(PASS|FAIL)\b(.*)$", re.MULTILINE)
_RECORD_LINE = re.compile(r"^record:\s*(\S.*)$", re.MULTILINE)


class UsageError(Exception):
    """The run was refused before any rehearsal started."""


class CannotRun(Exception):
    """One rehearsal cannot start; the message says what is missing."""


@dataclass(frozen=True)
class Completed:
    """How one process ended.

    Parameters
    ----------
    code : int
        Its exit status; 124 when it was stopped for running too long.
    output : str
        Its standard output and standard error, interleaved.
    """

    code: int
    output: str


#: Runs one command: ``(argv, working directory, environment, timeout in
#: seconds)``. Tests pass a stand-in; :func:`run_process` is the real one.
Runner = Callable[[Sequence[str], Path, Mapping[str, str], int], Completed]


@dataclass(frozen=True)
class Verdict:
    """Whether one rehearsal passed, and the line that says so."""

    passed: bool
    detail: str


@dataclass(frozen=True)
class Outcome:
    """One row of the result.

    Parameters
    ----------
    key : str
        The rehearsal's short name.
    title : str
        Its name as the release checklist writes it.
    status : str
        ``PASS``, ``FAIL`` or ``NOT RUN``.
    detail : str
        The pass line, or why it failed or could not run.
    record : str
        The directory holding its output.
    """

    key: str
    title: str
    status: str
    detail: str
    record: str


@dataclass(frozen=True)
class Step:
    """One command of a rehearsal.

    Parameters
    ----------
    argv : Sequence[str]
        The command.
    cwd : Path
        Where it runs.
    env : Mapping[str, str]
        Variables added to the stripped environment.
    timeout : int
        Seconds before it is stopped and counted as failed.
    """

    argv: Sequence[str]
    cwd: Path
    env: Mapping[str, str] = field(default_factory=dict)
    timeout: int = 900


def _absolute(text: str) -> Path:
    """Make a path absolute without following links.

    An interpreter inside a virtual environment is a link to the base
    interpreter; following it would lose the environment.
    """
    return Path(os.path.abspath(Path(text).expanduser()))


@dataclass(frozen=True)
class Context:
    """Everything one rehearsal is given.

    Parameters
    ----------
    checkout : Path
        This rehearsal's own clean copy of the commit under test.
    kernel_python : Path
        The interpreter that serves the kernel.
    out : Path
        This rehearsal's record directory.
    settings : Mapping[str, str]
        Its settings, defaults with any ``--set`` applied.
    runner : Runner
        Runs a command.
    environ : Mapping[str, str]
        The caller's environment, before stripping.
    """

    checkout: Path
    kernel_python: Path
    out: Path
    settings: Mapping[str, str]
    runner: Runner
    environ: Mapping[str, str]

    def folder(self, name: str, what: str) -> Path:
        """Return the directory a setting names.

        Parameters
        ----------
        name : str
            The setting.
        what : str
            What the directory is, for the message.

        Returns
        -------
        Path
            The directory.

        Raises
        ------
        CannotRun
            When it does not exist.
        """
        path = _absolute(self.settings[name])
        if not path.is_dir():
            raise CannotRun(f"{what} not found at {path}")
        return path

    def file(self, name: str, what: str) -> Path:
        """Return the file a setting names.

        Parameters
        ----------
        name : str
            The setting.
        what : str
            What the file is, for the message.

        Returns
        -------
        Path
            The file.

        Raises
        ------
        CannotRun
            When it does not exist.
        """
        path = _absolute(self.settings[name])
        if not path.is_file():
            raise CannotRun(f"{what} not found at {path}")
        return path

    def needs(self, python: Path, module: str, remedy: str) -> None:
        """Check that an interpreter can import what a rehearsal runs with.

        Parameters
        ----------
        python : Path
            The interpreter.
        module : str
            The module the rehearsal imports.
        remedy : str
            How to install it, for the message.

        Raises
        ------
        CannotRun
            When the module cannot be imported.
        """
        with tempfile.TemporaryDirectory(prefix="rehearse-probe-") as empty:
            done = self.runner(
                [str(python), "-c", f"import {module}"],
                Path(empty),
                clean_environment(self.environ, {}),
                60,
            )
        if done.code != 0:
            raise CannotRun(f"{python} has no {module}; {remedy}")

    def extension_python(self, name: str = "python") -> Path:
        """Return an extension's interpreter, proven to hold no kernel code.

        An extension reaches the kernel over MCP only. Run under an
        interpreter that can import the kernel, its rehearsal would not show
        that it stands alone.

        Parameters
        ----------
        name : str
            The setting that names the interpreter.

        Returns
        -------
        Path
            The interpreter.

        Raises
        ------
        CannotRun
            When it is missing or can import kernel code.
        """
        python = self.file(name, "interpreter")
        seen = kernel_code_visible(python, self.runner, self.environ)
        if seen:
            raise CannotRun(
                f"{python} can import kernel code from {seen}; an extension's "
                "interpreter must hold none"
            )
        return python


Planner = Callable[[Context], List[Step]]
Judge = Callable[[Context, str], Verdict]


@dataclass(frozen=True)
class Rehearsal:
    """One row of the release checklist's rehearsal table.

    Parameters
    ----------
    key : str
        Short name, used by ``--only``, ``--skip`` and ``--set``.
    title : str
        The name the checklist uses.
    public : bool
        True when it needs nothing but public repositories, so CI can run it.
    defaults : Mapping[str, str]
        Its settings and their defaults. ``{repo}`` in a default is replaced
        by the ``repo`` setting; ``{kernel_python}`` by ``--kernel-python``.
    plan : Planner
        Builds its commands, or raises :class:`CannotRun`.
    judge : Judge
        Reads the output of a run that exited 0.
    """

    key: str
    title: str
    public: bool
    defaults: Mapping[str, str]
    plan: Planner
    judge: Judge


@dataclass(frozen=True)
class Options:
    """One run's arguments.

    Parameters
    ----------
    checkout : Path
        A kernel checkout holding the commit to rehearse.
    ref : str
        The commit, as anything ``git rev-parse`` accepts.
    kernel_python : Path
        The interpreter that serves the kernel.
    out : Path
        Where the records are written.
    only : Optional[str]
        Comma-separated rehearsals to run; all when None.
    skip : Optional[str]
        Comma-separated rehearsals to leave out.
    overrides : Mapping[str, str]
        ``rehearsal.setting`` to value, from ``--set``.
    """

    checkout: Path
    ref: str
    kernel_python: Path
    out: Path
    only: Optional[str]
    skip: Optional[str]
    overrides: Mapping[str, str]


def judge_verdict_line(output: str) -> Verdict:
    """Read the ``verdict: PASS (...)`` line the rehearsal scripts end with.

    Parameters
    ----------
    output : str
        The rehearsal's output.

    Returns
    -------
    Verdict
        Passed only when the last verdict line says PASS.
    """
    found = _VERDICT_LINE.findall(output)
    if not found:
        return Verdict(False, "no verdict line in the output")
    word, rest = found[-1]
    counted = rest.strip()
    if counted.startswith("(") and counted.endswith(")"):
        counted = counted[1:-1]
    if word == "PASS":
        return Verdict(True, counted or "PASS")
    return Verdict(False, f"FAIL ({counted})" if counted else "FAIL")


def judge_verdict_file(path: Path) -> Verdict:
    """Read a ``VERDICT.json``: ``PASS`` and a map of named checks.

    Parameters
    ----------
    path : Path
        The file the toolkit live check or the war game wrote.

    Returns
    -------
    Verdict
        Passed only when ``PASS`` is true and every check is true.
    """
    if not path.is_file():
        return Verdict(False, f"no verdict file at {path}")
    try:
        verdict = json.loads(path.read_text())
    except ValueError as error:
        return Verdict(False, f"{path} is not JSON: {error}")
    if not isinstance(verdict, dict):
        return Verdict(False, f"{path} is not a verdict")
    checks = verdict.get("checks") or {}
    failed = sorted(name for name, ok in checks.items() if ok is not True)
    if failed:
        return Verdict(False, "failed: " + "; ".join(failed))
    if verdict.get("PASS") is not True or not checks:
        return Verdict(False, f"{path} does not say PASS")
    return Verdict(True, f"{len(checks)} of {len(checks)} checks")


def judge_junit(path: Path) -> Verdict:
    """Read a pytest JUnit file: every test must have run and passed.

    Parameters
    ----------
    path : Path
        The file ``pytest --junitxml`` wrote.

    Returns
    -------
    Verdict
        Passed only with at least one test and no failure, error or skip.
        Termite mound's tests skip when given no kernel checkout, so a skip
        is a rehearsal that did not happen.
    """
    if not path.is_file():
        return Verdict(False, f"no test report at {path}")
    try:
        root = ElementTree.parse(path).getroot()  # nosec B314
    except ElementTree.ParseError as error:
        return Verdict(False, f"{path} is not a test report: {error}")
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    totals = {
        name: sum(int(suite.get(name, "0")) for suite in suites)
        for name in ("tests", "failures", "errors", "skipped")
    }
    bad = totals["failures"] + totals["errors"] + totals["skipped"]
    if totals["tests"] == 0 or bad:
        return Verdict(
            False,
            "{tests} tests: {failures} failed, {errors} errors, "
            "{skipped} skipped".format(**totals),
        )
    return Verdict(True, f"{totals['tests']} of {totals['tests']} tests passed")


def judge_marker(output: str, marker: str) -> Verdict:
    """Pass when the output contains one exact line.

    Parameters
    ----------
    output : str
        The rehearsal's output.
    marker : str
        The line that is printed only when everything before it passed.

    Returns
    -------
    Verdict
        Passed when the line is there.
    """
    if marker in output.splitlines():
        return Verdict(True, "every guard passed, nothing spent")
    return Verdict(False, f"the output never reached: {marker}")


def _newest_verdict(folder: Path) -> Path:
    """Return the newest ``VERDICT.json`` below a folder, or a missing path."""
    found = sorted(folder.glob("*/VERDICT.json"))
    return found[-1] if found else folder / "VERDICT.json"


def _plan_toolkit(ctx: Context) -> List[Step]:
    python = ctx.file("python", "interpreter with marcus-toolkit")
    ctx.needs(python, "marcus_toolkit", "pip install marcus-toolkit")
    return [
        Step(
            [
                str(python),
                "-m",
                "marcus_toolkit.livecheck",
                "--checkout",
                str(ctx.checkout),
                "--out",
                str(ctx.out / "runs"),
                "--python",
                str(ctx.kernel_python),
            ],
            cwd=ctx.out,
            timeout=600,
        )
    ]


def _judge_toolkit(ctx: Context, output: str) -> Verdict:
    return judge_verdict_file(_newest_verdict(ctx.out / "runs"))


def _script_environment(ctx: Context, python: Path) -> Dict[str, str]:
    """Return what an extension's ``scripts/rehearsal.sh`` reads."""
    return {
        "KERNEL_PYTHON": str(ctx.kernel_python),
        "EXT_PYTHON": str(python),
        "REHEARSAL_DIR": str(ctx.out),
    }


def _plan_citation(ctx: Context) -> List[Step]:
    repo = ctx.folder("repo", "the citation verifier's repository")
    python = ctx.extension_python()
    script = repo / "scripts" / "rehearsal.sh"
    return [
        Step(
            [str(script), str(ctx.checkout), str(ctx.out / "RESULTS.md")],
            cwd=repo,
            env=_script_environment(ctx, python),
        )
    ]


def _judge_script(ctx: Context, output: str) -> Verdict:
    return judge_verdict_line(output)


def _plan_clinical(ctx: Context) -> List[Step]:
    repo = ctx.folder("repo", "the clinical review's repository")
    python = ctx.extension_python()
    cases = _absolute(ctx.settings["manifest"])
    # The study's cases exist on one machine only and are never in a
    # repository. Without them the script uses the invented placeholder cases
    # it ships, which is what the extension's own CI rehearses.
    manifest = str(cases) if cases.is_file() else ""
    return [
        Step(
            [
                str(repo / "scripts" / "rehearsal.sh"),
                str(ctx.checkout),
                manifest,
                str(ctx.out / "RESULTS.md"),
            ],
            cwd=repo,
            env=_script_environment(ctx, python),
        )
    ]


def _judge_clinical(ctx: Context, output: str) -> Verdict:
    verdict = judge_verdict_line(output)
    cases = _absolute(ctx.settings["manifest"])
    used = "the study's cases" if cases.is_file() else "the invented cases"
    return Verdict(verdict.passed, f"{verdict.detail}; {used}")


def _plan_system_of_record(ctx: Context) -> List[Step]:
    script = (
        ctx.checkout
        / "dev-tools"
        / "experiments"
        / "runners"
        / "check_system_of_record.py"
    )
    if not script.is_file():
        raise CannotRun(f"this commit has no {script.relative_to(ctx.checkout)}")
    return [
        Step(
            [str(ctx.kernel_python), str(script), "--workdir", str(ctx.out)],
            cwd=ctx.checkout,
            timeout=600,
        )
    ]


def _plan_numeric(ctx: Context) -> List[Step]:
    repo = ctx.folder("repo", "the numerical verifier's repository")
    python = ctx.extension_python()
    maker = ctx.file("inputs_maker", "the script that links the recorded reports")
    inputs = ctx.out / "in"
    environment = _script_environment(ctx, python)
    environment["BAD_DECK"] = ctx.settings["bad_deck"]
    return [
        Step([sys.executable, str(maker), str(inputs)], cwd=ctx.out, timeout=300),
        Step(
            [
                str(repo / "scripts" / "rehearsal.sh"),
                str(ctx.checkout),
                str(inputs / "staged"),
                str(inputs / "replay"),
                str(ctx.out / "RESULTS.md"),
            ],
            cwd=repo,
            env=environment,
            timeout=1500,
        ),
    ]


def _plan_minecraft(ctx: Context) -> List[Step]:
    harness = ctx.folder("harness", "the Minecraft harness's run directory")
    environment = {
        "MARCUS_CHECKOUT": str(ctx.checkout),
        "MARCUS_PYTHON": str(ctx.kernel_python),
        "MARCUS_AI_ENABLED": "false",
        "CONFIG_ONLY": "1",
    }
    if ctx.settings["python"]:
        # The harness calls ``python3`` by name and refuses any toolkit but
        # the one it pins, so its interpreter goes first on the path.
        python = ctx.extension_python()
        path = ctx.environ.get("PATH", "")
        environment["PATH"] = f"{python.parent}{os.pathsep}{path}"
    return [
        Step(
            ["zsh", "run.sh", "1", "2", "drain", "0"],
            cwd=harness,
            env=environment,
            timeout=1500,
        )
    ]


def _judge_minecraft(ctx: Context, output: str) -> Verdict:
    return judge_marker(output, MINECRAFT_MARKER)


def _plan_wargame(ctx: Context) -> List[Step]:
    repo = ctx.folder("repo", "the war game's repository")
    # The war game starts the kernel under the interpreter it runs in, so it
    # runs under the kernel's, which must also carry the toolkit it pins.
    ctx.needs(
        ctx.kernel_python,
        "marcus_toolkit",
        "the war game starts the kernel under the interpreter it runs in, so "
        f"install its requirements there: pip install -r {repo}/requirements.txt",
    )
    return [
        Step(
            [
                str(ctx.kernel_python),
                "plumbing/rehearsal.py",
                "--checkout",
                str(ctx.checkout),
            ],
            cwd=repo,
        )
    ]


def _judge_wargame(ctx: Context, output: str) -> Verdict:
    records = _RECORD_LINE.findall(output)
    if not records:
        return Verdict(False, "the output names no record directory")
    return judge_verdict_file(Path(records[-1].strip()) / "VERDICT.json")


def _plan_termite(ctx: Context) -> List[Step]:
    repo = ctx.folder("repo", "termite mound's repository")
    # Its rehearsal is its integration tests, which start the kernel under
    # the interpreter that runs them.
    for module in ("pytest", "marcus_toolkit"):
        ctx.needs(
            ctx.kernel_python,
            module,
            "termite mound's tests start the kernel under the interpreter that "
            "runs them, so install it there: pip install pytest marcus-toolkit",
        )
    return [
        Step(
            [
                str(ctx.kernel_python),
                "-m",
                "pytest",
                "-m",
                "integration",
                "tests/integration",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--junitxml={ctx.out / 'junit.xml'}",
            ],
            cwd=repo,
            env={
                "PYTHONPATH": str(repo),
                "TERMITE_KERNEL_CHECKOUT": str(ctx.checkout),
            },
            timeout=1500,
        )
    ]


def _judge_termite(ctx: Context, output: str) -> Verdict:
    return judge_junit(ctx.out / "junit.xml")


#: The rehearsals, in the order of the release checklist's table. A new
#: extension is added here and to that table in the same pull request.
REHEARSALS: Tuple[Rehearsal, ...] = (
    Rehearsal(
        key="toolkit",
        title="Toolkit live check",
        public=True,
        defaults={"python": "{kernel_python}"},
        plan=_plan_toolkit,
        judge=_judge_toolkit,
    ),
    Rehearsal(
        key="citation",
        title="Citation verifier",
        public=True,
        defaults={
            "repo": "~/dev/citation-verifier",
            "python": "{repo}/.venv/bin/python",
        },
        plan=_plan_citation,
        judge=_judge_script,
    ),
    Rehearsal(
        key="clinical",
        title="Clinical review",
        public=False,
        defaults={
            "repo": "~/dev/hospital",
            "python": "{repo}/.venv/bin/python",
            "manifest": "~/marcus-experiments/hospital/cases/manifest.json",
        },
        plan=_plan_clinical,
        judge=_judge_clinical,
    ),
    Rehearsal(
        key="system-of-record",
        title="System of record",
        public=True,
        defaults={},
        plan=_plan_system_of_record,
        judge=_judge_script,
    ),
    Rehearsal(
        key="numeric",
        title="Numerical verifier",
        public=False,
        defaults={
            "repo": "~/dev/numeric-verifier",
            "python": "{repo}/.venv/bin/python",
            "inputs_maker": (
                "~/marcus-experiments/numeric-verifier/b3.6-rehearsal/make_inputs.py"
            ),
            "bad_deck": "a-case-029-bad-deck",
        },
        plan=_plan_numeric,
        judge=_judge_script,
    ),
    Rehearsal(
        key="minecraft",
        title="Minecraft (configuration only)",
        public=False,
        defaults={"harness": "~/marcus-experiments/minecraft-plumbing", "python": ""},
        plan=_plan_minecraft,
        judge=_judge_minecraft,
    ),
    Rehearsal(
        key="wargame",
        title="War game",
        public=False,
        defaults={"repo": "~/dev/no-hand-on-the-table"},
        plan=_plan_wargame,
        judge=_judge_wargame,
    ),
    Rehearsal(
        key="termite",
        title="Termite mound",
        public=False,
        defaults={"repo": "~/dev/termite-mound"},
        plan=_plan_termite,
        judge=_judge_termite,
    ),
)


def _names(text: Optional[str]) -> List[str]:
    """Split a comma-separated list, checking every name is a rehearsal."""
    names = [name.strip() for name in (text or "").split(",") if name.strip()]
    known = [rehearsal.key for rehearsal in REHEARSALS]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise UsageError(
            f"no rehearsal named {', '.join(unknown)}; there are: {', '.join(known)}"
        )
    return names


def select(only: Optional[str], skip: Optional[str]) -> List[Rehearsal]:
    """Choose the rehearsals of one run, in the checklist's order.

    Parameters
    ----------
    only : Optional[str]
        Comma-separated names to run; all when None or empty.
    skip : Optional[str]
        Comma-separated names to leave out.

    Returns
    -------
    List[Rehearsal]
        The chosen rehearsals.

    Raises
    ------
    UsageError
        When a name is not a rehearsal.
    """
    wanted, unwanted = _names(only), _names(skip)
    return [
        rehearsal
        for rehearsal in REHEARSALS
        if (not wanted or rehearsal.key in wanted) and rehearsal.key not in unwanted
    ]


def clean_environment(
    base: Mapping[str, str], additions: Mapping[str, str]
) -> Dict[str, str]:
    """Build the environment a rehearsal process is given.

    Parameters
    ----------
    base : Mapping[str, str]
        The caller's environment.
    additions : Mapping[str, str]
        The step's own variables, applied after the stripping.

    Returns
    -------
    Dict[str, str]
        ``base`` without any provider key or ``PYTHONPATH``, plus
        ``additions``.
    """
    stripped = set(PROVIDER_KEYS) | {"PYTHONPATH"}
    environment = {k: v for k, v in base.items() if k not in stripped}
    environment.update(additions)
    return environment


def parse_overrides(pairs: Sequence[str]) -> Dict[str, str]:
    """Read ``--set rehearsal.setting=value`` arguments.

    Parameters
    ----------
    pairs : Sequence[str]
        The arguments as typed.

    Returns
    -------
    Dict[str, str]
        ``rehearsal.setting`` to value.

    Raises
    ------
    UsageError
        When one is not ``NAME=VALUE`` or names no setting.
    """
    known = {f"{r.key}.{name}" for r in REHEARSALS for name in r.defaults}
    overrides: Dict[str, str] = {}
    for pair in pairs:
        name, separator, value = pair.partition("=")
        if not separator:
            raise UsageError(f"--set takes NAME=VALUE, got: {pair}")
        if name not in known:
            raise UsageError(
                f"no setting named {name}; there are: {', '.join(sorted(known))}"
            )
        overrides[name] = value
    return overrides


def resolve_settings(
    rehearsal: Rehearsal,
    overrides: Mapping[str, str],
    kernel_python: Optional[Path] = None,
) -> Dict[str, str]:
    """Apply ``--set`` to one rehearsal's defaults.

    Parameters
    ----------
    rehearsal : Rehearsal
        The rehearsal.
    overrides : Mapping[str, str]
        ``rehearsal.setting`` to value.
    kernel_python : Optional[Path]
        Replaces ``{kernel_python}`` in a default.

    Returns
    -------
    Dict[str, str]
        Setting to value. A default naming ``{repo}`` follows an overridden
        repository.
    """
    settings = {
        name: overrides.get(f"{rehearsal.key}.{name}", default)
        for name, default in rehearsal.defaults.items()
    }
    repo = settings.get("repo", "")
    return {
        name: value.replace("{repo}", repo).replace(
            "{kernel_python}", str(kernel_python or "")
        )
        for name, value in settings.items()
    }


def kernel_code_visible(
    python: Path, runner: Runner, environ: Mapping[str, str]
) -> str:
    """Report where an interpreter would load the kernel's code from.

    Parameters
    ----------
    python : Path
        The interpreter.
    runner : Runner
        Runs a command.
    environ : Mapping[str, str]
        The caller's environment.

    Returns
    -------
    str
        The folder, or an empty string when it can load no kernel code.

    Raises
    ------
    CannotRun
        When the interpreter cannot be run at all.
    """
    with tempfile.TemporaryDirectory(prefix="rehearse-probe-") as empty:
        done = runner(
            [str(python), "-c", KERNEL_CODE_PROBE],
            Path(empty),
            clean_environment(environ, {}),
            60,
        )
    if done.code != 0:
        raise CannotRun(f"{python} could not be run: {done.output.strip()[-300:]}")
    return done.output.strip()


def _git(runner: Runner, checkout: Path, environ: Mapping[str, str], *args: str) -> str:
    """Run one git command in the checkout and return its output."""
    done = runner(
        ["git", "-C", str(checkout), *args],
        checkout,
        clean_environment(environ, {}),
        120,
    )
    if done.code != 0:
        raise UsageError(f"git {' '.join(args)} failed: {done.output.strip()[-300:]}")
    return done.output


def _run_one(
    rehearsal: Rehearsal,
    options: Options,
    sha: str,
    runner: Runner,
    environ: Mapping[str, str],
) -> Outcome:
    """Run one rehearsal from its own clean checkout of the commit."""
    record = options.out / rehearsal.key
    record.mkdir(parents=True, exist_ok=True)
    checkout = options.out / "checkouts" / rehearsal.key
    _git(
        runner,
        options.checkout,
        environ,
        "worktree",
        "add",
        "--detach",
        str(checkout),
        sha,
    )
    try:
        context = Context(
            checkout=checkout,
            kernel_python=options.kernel_python,
            out=record,
            settings=resolve_settings(
                rehearsal, options.overrides, options.kernel_python
            ),
            runner=runner,
            environ=environ,
        )
        try:
            steps = rehearsal.plan(context)
        except CannotRun as reason:
            return Outcome(
                rehearsal.key, rehearsal.title, "NOT RUN", str(reason), str(record)
            )
        output = ""
        for step in steps:
            done = runner(
                step.argv,
                step.cwd,
                clean_environment(environ, step.env),
                step.timeout,
            )
            output += done.output
            (record / "output.txt").write_text(output)
            if done.code != 0:
                why = (
                    f"stopped after {step.timeout}s"
                    if done.code == 124
                    else f"exit {done.code}"
                )
                said = _VERDICT_LINE.findall(output)
                detail = why + (f"; {''.join(said[-1]).strip()}" if said else "")
                return Outcome(
                    rehearsal.key, rehearsal.title, "FAIL", detail, str(record)
                )
        verdict = rehearsal.judge(context, output)
        status = "PASS" if verdict.passed else "FAIL"
        return Outcome(
            rehearsal.key, rehearsal.title, status, verdict.detail, str(record)
        )
    finally:
        logs = checkout / "logs"
        if logs.is_dir() and not (record / "checkout-logs").exists():
            logs.rename(record / "checkout-logs")
        runner(
            [
                "git",
                "-C",
                str(options.checkout),
                "worktree",
                "remove",
                "--force",
                str(checkout),
            ],
            options.checkout,
            clean_environment(environ, {}),
            120,
        )


def rehearse(
    options: Options, runner: Runner, environ: Mapping[str, str]
) -> List[Outcome]:
    """Run the selected rehearsals against one commit.

    Parameters
    ----------
    options : Options
        The run's arguments.
    runner : Runner
        Runs a command.
    environ : Mapping[str, str]
        The caller's environment; provider keys in it reach no process.

    Returns
    -------
    List[Outcome]
        One row per selected rehearsal, in the checklist's order.

    Raises
    ------
    UsageError
        When the checkout has uncommitted changes, when the kernel's
        interpreter cannot be run or can load kernel code from outside the
        checkout, when the records folder holds an earlier run's checkouts,
        or when a rehearsal name is unknown.
    """
    chosen = select(options.only, options.skip)
    sha = _git(
        runner, options.checkout, environ, "rev-parse", f"{options.ref}^{{commit}}"
    ).strip()
    dirty = _git(
        runner,
        options.checkout,
        environ,
        "status",
        "--porcelain",
        "--untracked-files=no",
    ).strip()
    if dirty and options.ref == "HEAD":
        raise UsageError(
            "the checkout has uncommitted changes, which a rehearsal of the "
            f"commit would not test:\n{dirty}"
        )
    try:
        seen = kernel_code_visible(options.kernel_python, runner, environ)
    except CannotRun as reason:
        raise UsageError(str(reason)) from reason
    if seen:
        raise UsageError(
            f"{options.kernel_python} can load kernel code from {seen}. A module "
            "this commit deleted would be loaded from there and the rehearsal "
            "would pass without it. Use an interpreter that holds the kernel's "
            "dependencies and no kernel code (pip install -r requirements.txt "
            "in a fresh virtual environment)."
        )
    checkouts = options.out / "checkouts"
    if checkouts.is_dir() and any(checkouts.iterdir()):
        raise UsageError(
            f"{checkouts} still holds checkouts from an earlier run; "
            "pass a new folder to --out"
        )
    options.out.mkdir(parents=True, exist_ok=True)
    return [_run_one(rehearsal, options, sha, runner, environ) for rehearsal in chosen]


def exit_code(outcomes: Sequence[Outcome]) -> int:
    """Turn a run's rows into an exit status.

    Parameters
    ----------
    outcomes : Sequence[Outcome]
        The rows.

    Returns
    -------
    int
        0 only when there is at least one row and every row passed.
    """
    if outcomes and all(outcome.status == "PASS" for outcome in outcomes):
        return 0
    return 1


def render_results(sha: str, kernel_python: Path, outcomes: Sequence[Outcome]) -> str:
    """Write a run's record as Markdown.

    Parameters
    ----------
    sha : str
        The commit that was rehearsed.
    kernel_python : Path
        The interpreter that served the kernel.
    outcomes : Sequence[Outcome]
        The rows.

    Returns
    -------
    str
        The record.
    """
    lines = [
        "# Extension rehearsals",
        "",
        f"Kernel commit: `{sha}`.",
        f"Kernel served by: `{kernel_python}` (holds no kernel code).",
        "Every model-provider key was removed from every process.",
        "",
        "| Rehearsal | Result | Detail |",
        "| --- | --- | --- |",
    ]
    lines += [
        "| {} | {} | {} |".format(
            outcome.title, outcome.status, outcome.detail.replace("|", "\\|")
        )
        for outcome in outcomes
    ]
    passed = sum(outcome.status == "PASS" for outcome in outcomes)
    lines += ["", f"{passed} of {len(outcomes)} passed.", ""]
    return "\n".join(lines)


def failure_tail(outcome: Outcome, lines: int = 40) -> str:
    """Return the end of a rehearsal's output when it did not pass.

    Parameters
    ----------
    outcome : Outcome
        One row of the result.
    lines : int
        How many of its last lines to return.

    Returns
    -------
    str
        The last lines of its recorded output, or an empty string when it
        passed or recorded none.
    """
    recorded = Path(outcome.record) / "output.txt"
    if outcome.status == "PASS" or not recorded.is_file():
        return ""
    return "\n".join(recorded.read_text(errors="replace").splitlines()[-lines:])


def _signal_group(group: int, how: int) -> None:
    """Send a signal to every process in a group, if any is left."""
    try:
        os.killpg(group, how)
    except ProcessLookupError:
        pass


def _group_alive(group: int) -> bool:
    """Report whether any process of a group still exists."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _end_group(process: "subprocess.Popen[str]", grace: float) -> str:
    """Stop a command and every process it started, and collect its output.

    The command is asked to stop and given ``grace`` seconds. Whatever is
    still alive in its process group then is killed. That the command itself
    exited proves nothing about what it started: a server whose output goes
    to a log file can ignore the request and outlive it, holding its port.

    Parameters
    ----------
    process : subprocess.Popen[str]
        The command, started in its own session.
    grace : float
        Seconds between asking and killing.

    Returns
    -------
    str
        The output not yet read.
    """
    group = process.pid
    _signal_group(group, signal.SIGTERM)
    deadline = time.monotonic() + grace
    output: Optional[str] = None
    try:
        output, _ = process.communicate(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    while _group_alive(group) and time.monotonic() < deadline:
        time.sleep(0.1)
    if _group_alive(group):
        _signal_group(group, signal.SIGKILL)
    if output is None:
        output, _ = process.communicate()
    return output


def run_process(
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    timeout: int,
    grace: float = 20.0,
) -> Completed:
    """Run one command to its end, leaving nothing it started behind.

    Parameters
    ----------
    argv : Sequence[str]
        The command.
    cwd : Path
        Where it runs.
    env : Mapping[str, str]
        Its whole environment.
    timeout : int
        Seconds before it is stopped.
    grace : float
        Seconds a stopped command, and anything it left running, is given
        to exit before it is killed.

    Returns
    -------
    Completed
        Its exit status and output; status 124 when it was stopped, 127 when
        the command could not be started. When it returns, no process the
        command started is still running.
    """
    try:
        process = subprocess.Popen(
            list(argv),
            cwd=str(cwd),
            env=dict(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        return Completed(127, f"could not start {argv[0]}: {error}\n")
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        return Completed(124, _end_group(process, grace))
    except KeyboardInterrupt:
        # The command runs in its own session, so the terminal's interrupt
        # does not reach it; stop it before leaving.
        _end_group(process, grace)
        raise
    if _group_alive(process.pid):
        # The command ended and left something running, such as a server it
        # forgot to stop, which would hold its port and its checkout.
        _end_group(process, grace)
        output += "rehearse_extensions: stopped processes this command left running\n"
    return Completed(process.returncode, output)


def _list_rehearsals() -> str:
    """Describe every rehearsal and its settings, for ``--list``."""
    lines: List[str] = []
    for rehearsal in REHEARSALS:
        where = "public repositories only" if rehearsal.public else "local"
        lines.append(f"{rehearsal.key}: {rehearsal.title} ({where})")
        for name, default in rehearsal.defaults.items():
            lines.append(f"    {rehearsal.key}.{name} = {default or '(not set)'}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse the command line, run the rehearsals and print the result.

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        The arguments; ``sys.argv`` when None.

    Returns
    -------
    int
        The exit status described in the module docstring.
    """
    parser = argparse.ArgumentParser(
        prog="rehearse_extensions",
        description="Run extensions' zero-spend rehearsals against a kernel commit.",
    )
    parser.add_argument(
        "--kernel-python",
        help="interpreter that serves the kernel: its dependencies, no kernel code",
    )
    parser.add_argument("--checkout", default=".", help="a kernel checkout (default .)")
    parser.add_argument(
        "--ref", default="HEAD", help="the commit to rehearse (default HEAD)"
    )
    parser.add_argument(
        "--out", help="where the records go (default: a new temp folder)"
    )
    parser.add_argument("--only", help="comma-separated rehearsals to run")
    parser.add_argument("--skip", help="comma-separated rehearsals to leave out")
    parser.add_argument(
        "--set",
        dest="settings",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="override one setting, for example citation.repo=/path (see --list)",
    )
    parser.add_argument(
        "--list", action="store_true", help="print every rehearsal and its settings"
    )
    args = parser.parse_args(argv)
    if args.list:
        print(_list_rehearsals())
        return 0
    if not args.kernel_python:
        parser.error("--kernel-python is required")
    environ = dict(os.environ)
    try:
        checkout = Path(
            _git(
                run_process,
                Path(args.checkout).resolve(),
                environ,
                "rev-parse",
                "--show-toplevel",
            ).strip()
        )
        out = Path(args.out or tempfile.mkdtemp(prefix="marcus-rehearsals-")).resolve()
        options = Options(
            checkout=checkout,
            ref=args.ref,
            kernel_python=_absolute(args.kernel_python),
            out=out,
            only=args.only,
            skip=args.skip,
            overrides=parse_overrides(args.settings),
        )
        sha = _git(
            run_process, checkout, environ, "rev-parse", f"{args.ref}^{{commit}}"
        ).strip()
        print(f"kernel commit {sha}; records in {out}", flush=True)
        outcomes = rehearse(options, _announcing(run_process), environ)
    except UsageError as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    results = render_results(sha, options.kernel_python, outcomes)
    (out / "RESULTS.md").write_text(results)
    (out / "verdict.json").write_text(
        json.dumps(
            {
                "commit": sha,
                "PASS": exit_code(outcomes) == 0,
                "rehearsals": {
                    outcome.key: {"status": outcome.status, "detail": outcome.detail}
                    for outcome in outcomes
                },
            },
            indent=1,
        )
    )
    print(results)
    for outcome in outcomes:
        tail = failure_tail(outcome)
        if tail:
            print(f"--- {outcome.title}: the end of {outcome.record}/output.txt")
            print(tail)
    return exit_code(outcomes)


def _announcing(runner: Runner) -> Runner:
    """Wrap a runner so each rehearsal command is printed as it starts."""

    def run(
        argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: int
    ) -> Completed:
        quiet = argv[0] == "git" or KERNEL_CODE_PROBE in argv
        if not quiet:
            print(f"== {' '.join(str(part) for part in argv)[:200]}", flush=True)
        return runner(argv, cwd, env, timeout)

    return run


if __name__ == "__main__":
    sys.exit(main())
