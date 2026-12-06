"""
Run the kernel hot-path check (issue #1030).

Usage::

    python -m tests.performance.hot_paths                  # check, time printed only
    python -m tests.performance.hot_paths --enforce-time   # CI: slow time fails
    python -m tests.performance.hot_paths --out run.json   # also save this run
    python -m tests.performance.hot_paths --write-baseline # record this run's counts
    python -m tests.performance.hot_paths --from a.json b.json c.json \
        --write-baseline --record-times
    python -m tests.performance.hot_paths --write-baseline \
        --accept-increase "#NNN adds a verify step that runs git"
    python -m tests.performance.hot_paths --ratchet-base origin/develop   # CI

The check starts a real kernel server with the model off, runs the fixed
workload in ``workload.py``, and compares each call's work counts and median
time with ``baseline.json``. It exits 1 on any difference ``gate.compare``
reports, and on any model-provider call. The report is printed, and appended
to ``$GITHUB_STEP_SUMMARY`` when that is set.

Times in the baseline are CI's. Record them only from runs on CI, saved with
``--out`` and uploaded as the job's artifact (``hot-paths-<attempt>``), then
written with ``--from``: several runs, because one run's medians can be off by
a factor of two, and ``--from`` records the median of their medians.

A baseline only goes down. ``--write-baseline`` refuses a run that raises it
unless ``--accept-increase`` says why, and records the reason in the file.
``--ratchet-base`` compares ``baseline.json`` with the one at a git ref (CI
passes the pull request's base branch), so an edit by hand cannot raise it
either.
"""

import argparse
import json
import os
import platform
import subprocess  # nosec B404 - reads the current commit, fixed argv
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from tests.performance.hot_paths.gate import (
    Finding,
    baseline_from,
    check_ratchet,
    combine_runs,
    compare,
    render_report,
    summarize,
)
from tests.performance.hot_paths.workload import run_workload

#: The recorded baseline, next to this module.
BASELINE_PATH = Path(__file__).with_name("baseline.json")

#: The baseline's path in the repository, for reading it at another commit.
BASELINE_IN_REPO = "tests/performance/hot_paths/baseline.json"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tests.performance.hot_paths",
        description="Check the kernel's hot paths against their baseline (#1030).",
    )
    parser.add_argument(
        "--enforce-time",
        action="store_true",
        help="fail a median more than the margin above its baseline (CI)",
    )
    parser.add_argument("--out", type=Path, help="save this run's summary as JSON")
    parser.add_argument(
        "--from",
        dest="sources",
        type=Path,
        nargs="+",
        help="use saved runs instead of running the workload; several are "
        "combined into the median of their medians",
    )
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="write this run's counts to baseline.json instead of checking",
    )
    parser.add_argument(
        "--record-times",
        action="store_true",
        help="with --write-baseline, also record this run's medians (CI runs only)",
    )
    parser.add_argument(
        "--accept-increase",
        metavar="REASON",
        help="with --write-baseline, allow a raise and record this reason",
    )
    parser.add_argument(
        "--ratchet-base",
        metavar="REF",
        help="fail a baseline raised against the one at this git ref (CI)",
    )
    parser.add_argument("--baseline", type=Path, default=BASELINE_PATH)
    return parser


def _git(*args: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(  # nosec B603 B607 - fixed argv
        ["git", *args], capture_output=True, text=True, check=False
    )


def _baseline_at(ref: str) -> Optional[Dict[str, Any]]:
    """Return the baseline recorded at ``ref``, or ``None`` if it had none.

    Raises
    ------
    SystemExit
        When ``ref`` names no commit, so a mistyped ref cannot skip the check.
    """
    if _git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode:
        raise SystemExit(f"--ratchet-base: {ref} names no commit here")
    shown = _git("show", f"{ref}:{BASELINE_IN_REPO}")
    if shown.returncode:
        print(f"No baseline at {ref}; nothing to ratchet against.")
        return None
    loaded: Dict[str, Any] = json.loads(shown.stdout)
    return loaded


def _head() -> str:
    # On a pull request, CI checks out a temporary merge commit that does not
    # last; the workflow names the pull request's own head instead.
    named = os.environ.get("HOT_PATHS_COMMIT")
    if named:
        return named
    return _git("rev-parse", "HEAD").stdout.strip() or "unknown"


def _where() -> str:
    where = "GitHub Actions" if os.environ.get("GITHUB_ACTIONS") else "local"
    return f"{where}, {platform.system()} {platform.machine()}"


def main(argv: Optional[List[str]] = None) -> int:
    """Run the check; return the process exit status.

    Parameters
    ----------
    argv : Optional[List[str]]
        Command-line arguments; ``sys.argv[1:]`` when omitted.

    Returns
    -------
    int
        0 on pass, 1 on any difference from the baseline or any model call.
    """
    args = _parser().parse_args(argv)
    if args.sources:
        saved = combine_runs(
            [json.loads(path.read_text(encoding="utf-8")) for path in args.sources]
        )
        measured, model_calls = saved["calls"], int(saved["model_calls"])
        commit, where = saved["commit"], saved["measured_on"]
    else:
        result = run_workload()
        measured = summarize(result.measurements)
        model_calls = result.model_calls
        commit, where = _head(), _where()
    if args.out:
        args.out.write_text(
            json.dumps(
                {
                    "commit": commit,
                    "measured_on": where,
                    "model_calls": model_calls,
                    "calls": measured,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    if model_calls:
        print(f"FAIL: {model_calls} server-log line(s) name a model provider.")
        return 1

    previous = (
        json.loads(args.baseline.read_text(encoding="utf-8"))
        if args.baseline.is_file()
        else None
    )
    if args.write_baseline:
        try:
            written = baseline_from(
                measured,
                previous,
                commit,
                args.record_times,
                accept_reason=args.accept_increase,
            )
        except ValueError as refused:
            print(f"REFUSED: {refused}")
            return 1
        if args.record_times:
            written["seconds_measured_on"] = where
        args.baseline.write_text(json.dumps(written, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.baseline}")
        return 0

    baseline = previous or {"calls": {}}
    findings: List[Finding] = compare(
        baseline, measured, enforce_time=args.enforce_time
    )
    if args.ratchet_base:
        findings += check_ratchet(_baseline_at(args.ratchet_base), baseline)
    report = render_report(baseline, measured, findings)
    print(report)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(report)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
