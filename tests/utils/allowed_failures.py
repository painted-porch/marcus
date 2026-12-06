"""
Notice when an allowed-to-fail test fails for a new reason (issue #892).

The nightly end-to-end job in ``.github/workflows/tests.yml`` runs two test
files that need a live AI provider key or a live Planka board (#884 groups A
and F) in a step marked ``continue-on-error``, so their expected failure never
fails the job. That also hid any failure for a different, new reason.

This check reads that step's JUnit report and fails when a test failed or
errored for a reason none of :data:`EXPECTED_REASONS` explains. When it
fails, read the reason it prints: either the test broke (fix it), or the
environment fails it in a new, legitimate way (add a named pattern here).

Usage::

    python -m tests.utils.allowed_failures allowed-to-fail.xml
"""

import os
import re
import sys
import xml.etree.ElementTree as ElementTree  # nosec B405 - our own pytest's report
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Pattern, Sequence, Tuple

#: Every reason an allowed-to-fail test is expected to fail for, by name.
EXPECTED_REASONS: Dict[str, Pattern[str]] = {
    # #884 group A, and group F's setup: the job has no usable AI key.
    "no AI provider key": re.compile(r"AI provider is '[^']+' but \w+ is not set"),
}


#: The header of a configuration failure, which lists every cause it found.
_AGGREGATED = "Configuration validation failed"
#: One numbered cause of an aggregated failure, as pytest prints it: on an
#: ``E`` line of the traceback, or at the start of a line of the report's
#: message. ``--tb=long`` also prints each frame's source, always indented,
#: and a docstring there can hold numbered lines ("1. Checks if config is
#: already loaded"); an indented line with no ``E`` is never a cause.
_NUMBERED_CAUSE = re.compile(r"^(?:E\s+)?(\d+\.\s+\S.*?)\"?$", re.MULTILINE)


class Outcome(NamedTuple):
    """One test's result in a JUnit report.

    Attributes
    ----------
    test_id : str
        ``classname::name``.
    kind : str
        ``passed``, ``failed``, ``error`` or ``skipped``.
    text : str
        The failure's message and body; empty for a pass.
    """

    test_id: str
    kind: str
    text: str


def read_report(xml_text: str) -> List[Outcome]:
    """Read every test's outcome from a pytest JUnit report.

    Parameters
    ----------
    xml_text : str
        The report.

    Returns
    -------
    List[Outcome]
        One outcome per ``testcase``, in report order.
    """
    root = ElementTree.fromstring(xml_text)  # nosec B314 - our own pytest's report
    outcomes: List[Outcome] = []
    for case in root.iter("testcase"):
        test_id = f"{case.get('classname', '')}::{case.get('name', '')}"
        kind, text = "passed", ""
        for element, name in (
            ("failure", "failed"),
            ("error", "error"),
            ("skipped", "skipped"),
        ):
            found = case.find(element)
            if found is not None:
                kind = name
                text = "\n".join(
                    filter(None, [found.get("message", ""), found.text or ""])
                )
                break
        outcomes.append(Outcome(test_id, kind, text))
    return outcomes


def unexpected(
    outcomes: Sequence[Outcome], reasons: Dict[str, Pattern[str]]
) -> List[Tuple[str, str]]:
    """Return every failure no named reason explains.

    Parameters
    ----------
    outcomes : Sequence[Outcome]
        The report's outcomes.
    reasons : Dict[str, Pattern[str]]
        The expected reasons.

    Returns
    -------
    List[Tuple[str, str]]
        ``(test_id, first line of its failure)`` for each unexplained one.
    """
    found: List[Tuple[str, str]] = []
    for outcome in outcomes:
        if outcome.kind not in ("failed", "error"):
            continue
        for cause in causes(outcome.text):
            if not any(pattern.search(cause) for pattern in reasons.values()):
                first = next((line for line in cause.splitlines() if line.strip()), "")
                found.append((outcome.test_id, first.strip()))
                break
    return found


def causes(text: str) -> List[str]:
    """Split a failure into the causes it reports.

    Parameters
    ----------
    text : str
        A failure's message and body.

    Returns
    -------
    List[str]
        For a configuration failure, each numbered cause it lists, once:
        ``MarcusConfig.validate`` reports every problem it finds in one
        exception, so an expected cause can sit beside a new one, and each
        must be judged alone. For any other failure, the whole text.
    """
    if _AGGREGATED in text:
        listed = list(dict.fromkeys(m.strip() for m in _NUMBERED_CAUSE.findall(text)))
        if listed:
            return listed
    return [text]


def _summary(outcomes: Sequence[Outcome], problems: Sequence[Tuple[str, str]]) -> str:
    """Render the check's result as Markdown for the job summary."""
    counts: Dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome.kind] = counts.get(outcome.kind, 0) + 1
    lines = [
        "### Allowed-to-fail reasons (#892)",
        "",
        "Outcomes: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())),
        "Expected reasons: " + ", ".join(sorted(EXPECTED_REASONS)),
        "",
    ]
    if problems:
        lines.append("**Failed for a reason no named pattern explains:**")
        lines.extend(f"- `{test_id}`: {first}" for test_id, first in problems)
    else:
        lines.append("Every failure has a named, expected reason.")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Check one JUnit report; return the exit status.

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        ``[report_path]``; ``sys.argv[1:]`` by default.

    Returns
    -------
    int
        0 when every failure is expected, 1 otherwise: an unexplained
        failure, a missing report, or a report with no tests.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    report = Path(args[0]) if args else Path("allowed-to-fail.xml")
    if not report.is_file():
        print(f"{report}: no report; the allowed-to-fail step did not run pytest")
        return 1
    outcomes = read_report(report.read_text())
    if not outcomes:
        print(f"{report}: no tests; the allowed-to-fail files collected nothing")
        return 1
    problems = unexpected(outcomes, EXPECTED_REASONS)
    summary = _summary(outcomes, problems)
    print(summary)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as handle:
            handle.write(summary)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
