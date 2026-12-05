"""
Compare a run of the hot-path workload with its baseline (issue #1030).

Two kinds of number, held to different rules:

* **Work counts** (git launches, full board reads, cards rebuilt, dependency
  inference, conversation-log scans, thread hand-offs) are the same on every
  machine. Any change fails. A rise is a regression. A fall must lower the
  baseline in the same change, so a path that was made cheaper cannot quietly
  become expensive again (a ratchet).
* **Wall time** varies by machine and by load. The baseline holds the median
  of several CI runs' medians (``combine_runs``). Time fails only when a
  median is more than ``time_margin`` times its baseline and also more than
  ``time_floor_seconds`` above it, and only where enforcement is asked for
  (CI); elsewhere it is printed as a guide.

Counts are totalled over a call kind's rounds; time is the median of them.
"""

import statistics
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from tests.performance.hot_paths.probe import COUNTERS
from tests.performance.hot_paths.workload import Measurement

#: Counters printed but never gated. Log files opened depends on how many old
#: conversation logs the checkout holds (#1028), not on the code under test;
#: the scans of the log directory are gated instead.
INFORMATIONAL = ("conversation_log_files_opened",)

#: Counters a change may not move without moving the baseline.
GATED = tuple(name for name in COUNTERS if name not in INFORMATIONAL)

#: A median more than this many times its baseline fails, when enforced.
DEFAULT_TIME_MARGIN = 2.0

#: ...and only when it is also this many seconds above its baseline, so a
#: 3 ms read does not fail on a millisecond of noise.
DEFAULT_TIME_FLOOR_SECONDS = 0.02

#: Each call kind's summary: rounds, counts totalled, median seconds.
Summary = Dict[str, Dict[str, Any]]


@dataclass(frozen=True)
class Finding:
    """One way a run differs from its baseline.

    Parameters
    ----------
    key : str
        The call kind, e.g. ``"request_next_task @ 241 cards"``.
    counter : str
        The counter, ``"median_seconds"`` for time, or ``""`` when the whole
        call kind is at issue.
    measured : float
        This run's number.
    baseline : float
        The recorded number.
    kind : str
        ``"rose"``, ``"fell"``, ``"slower"``, ``"no baseline"``,
        ``"not measured"`` or ``"rounds changed"``.
    """

    key: str
    counter: str
    measured: float
    baseline: float
    kind: str


def call_key(board: str, call: str) -> str:
    """Return the name a call kind has in the baseline and the report."""
    return f"{call} @ {board}"


def summarize(measurements: Sequence[Measurement]) -> Summary:
    """Total each call kind's counts over its rounds and take its median time.

    Parameters
    ----------
    measurements : Sequence[Measurement]
        Every measured call of one run.

    Returns
    -------
    Summary
        Call kind to ``{"calls", "counts", "median_seconds"}``.
    """
    grouped: Dict[str, List[Measurement]] = {}
    for measurement in measurements:
        grouped.setdefault(call_key(measurement.board, measurement.call), []).append(
            measurement
        )
    summary: Summary = {}
    for key, group in grouped.items():
        totals = {name: 0 for name in COUNTERS}
        for measurement in group:
            for name in COUNTERS:
                totals[name] += int(measurement.counts.get(name, 0))
        summary[key] = {
            "calls": len(group),
            "counts": totals,
            "median_seconds": statistics.median(m.seconds for m in group),
        }
    return summary


def compare(
    baseline: Dict[str, Any], measured: Summary, enforce_time: bool
) -> List[Finding]:
    """Return every way ``measured`` breaks ``baseline``; empty means pass.

    Parameters
    ----------
    baseline : Dict[str, Any]
        The recorded baseline (``baseline.json``).
    measured : Summary
        This run, from ``summarize``.
    enforce_time : bool
        Whether a median past the margin fails (CI) or is only printed.

    Returns
    -------
    List[Finding]
        In the baseline's call order, then counter order.
    """
    recorded: Dict[str, Any] = baseline.get("calls", {})
    margin = float(baseline.get("time_margin", DEFAULT_TIME_MARGIN))
    floor = float(baseline.get("time_floor_seconds", DEFAULT_TIME_FLOOR_SECONDS))
    findings: List[Finding] = []
    for key, base in recorded.items():
        run = measured.get(key)
        if run is None:
            findings.append(Finding(key, "", 0, base["calls"], "not measured"))
            continue
        if run["calls"] != base["calls"]:
            findings.append(
                Finding(key, "", run["calls"], base["calls"], "rounds changed")
            )
            continue
        for name in GATED:
            now = int(run["counts"].get(name, 0))
            then = int(base["counts"].get(name, 0))
            if now > then:
                findings.append(Finding(key, name, now, then, "rose"))
            elif now < then:
                findings.append(Finding(key, name, now, then, "fell"))
        then_seconds = base.get("median_seconds")
        if (
            enforce_time
            and then_seconds
            and run["median_seconds"]
            > max(margin * float(then_seconds), float(then_seconds) + floor)
        ):
            findings.append(
                Finding(
                    key,
                    "median_seconds",
                    run["median_seconds"],
                    float(then_seconds),
                    "slower",
                )
            )
    for key in measured:
        if key not in recorded:
            findings.append(Finding(key, "", measured[key]["calls"], 0, "no baseline"))
    return findings


def combine_runs(saved: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Combine several saved runs into one, for recording CI's times.

    One CI run's medians can be fast or slow by a factor of two; the median of
    several runs' medians is what the margin is measured against.

    Parameters
    ----------
    saved : Sequence[Dict[str, Any]]
        Runs saved with ``--out``: ``commit``, ``measured_on``,
        ``model_calls`` and ``calls``.

    Returns
    -------
    Dict[str, Any]
        One saved run: the first run's commit and place, every run's model
        calls added up, each call kind's counts, and the median of its medians.

    Raises
    ------
    ValueError
        When no runs are given, or two runs disagree on a call kind's rounds
        or counts: counts are exact, so such runs did not measure the same
        code.
    """
    if not saved:
        raise ValueError("no runs to combine")
    first = saved[0]
    calls: Summary = {}
    for key, run in first["calls"].items():
        for other in saved[1:]:
            theirs = other["calls"].get(key)
            if theirs is None or theirs["calls"] != run["calls"]:
                raise ValueError(f"{key}: runs measured different rounds")
            for name in COUNTERS:
                if name in INFORMATIONAL:
                    continue
                if theirs["counts"].get(name) != run["counts"].get(name):
                    raise ValueError(
                        f"{key}: {name} {run['counts'].get(name)} in one run, "
                        f"{theirs['counts'].get(name)} in another"
                    )
        calls[key] = {
            "calls": run["calls"],
            "counts": dict(run["counts"]),
            "median_seconds": statistics.median(
                other["calls"][key]["median_seconds"] for other in saved
            ),
        }
    return {
        "commit": first["commit"],
        "measured_on": first["measured_on"],
        "model_calls": sum(int(run["model_calls"]) for run in saved),
        "calls": calls,
    }


def baseline_from(
    measured: Summary,
    previous: Optional[Dict[str, Any]],
    kernel_commit: str,
    record_times: bool,
) -> Dict[str, Any]:
    """Build a baseline from a run.

    Parameters
    ----------
    measured : Summary
        The run to record.
    previous : Optional[Dict[str, Any]]
        The baseline being replaced, whose times are kept unless
        ``record_times``.
    kernel_commit : str
        The commit whose kernel code was measured.
    record_times : bool
        Whether this run's medians replace the recorded ones. Only a run on
        CI's machine should record them.

    Returns
    -------
    Dict[str, Any]
        The new baseline, ready to write as JSON.
    """
    previous = previous or {}
    old_calls: Dict[str, Any] = previous.get("calls", {})
    calls: Dict[str, Any] = {}
    for key, run in measured.items():
        if record_times or key not in old_calls:
            seconds = round(float(run["median_seconds"]), 4)
        else:
            seconds = old_calls[key].get("median_seconds")
        calls[key] = {
            "calls": run["calls"],
            "counts": {name: int(run["counts"].get(name, 0)) for name in GATED},
            "median_seconds": seconds,
        }
    return {
        "kernel_commit": kernel_commit,
        "seconds_measured_on": (
            previous.get("seconds_measured_on", "") if not record_times else ""
        ),
        "time_margin": float(previous.get("time_margin", DEFAULT_TIME_MARGIN)),
        "time_floor_seconds": float(
            previous.get("time_floor_seconds", DEFAULT_TIME_FLOOR_SECONDS)
        ),
        "calls": calls,
    }


def _label(counter: str) -> str:
    return counter.replace("_", " ")


def _describe(finding: Finding) -> str:
    key, name = finding.key, _label(finding.counter)
    if finding.kind == "rose":
        return f"{key}: {name} {finding.measured:g}, baseline {finding.baseline:g}"
    if finding.kind == "fell":
        return (
            f"{key}: {name} {finding.measured:g}, baseline {finding.baseline:g}; "
            "lower the baseline in this change (python -m "
            "tests.performance.hot_paths --write-baseline)"
        )
    if finding.kind == "slower":
        return (
            f"{key}: median {finding.measured * 1000:.0f} ms, baseline "
            f"{finding.baseline * 1000:.0f} ms, more than the margin allows"
        )
    if finding.kind == "rounds changed":
        return (
            f"{key}: measured over {finding.measured:g} calls, baseline over "
            f"{finding.baseline:g}; the workload changed, rewrite the baseline"
        )
    if finding.kind == "not measured":
        return f"{key}: in the baseline but not measured"
    return f"{key}: measured but has no baseline; add it (--write-baseline)"


def render_report(
    baseline: Dict[str, Any], measured: Summary, findings: Sequence[Finding]
) -> str:
    """Render the run beside its baseline as Markdown, failures first.

    Parameters
    ----------
    baseline : Dict[str, Any]
        The recorded baseline.
    measured : Summary
        This run.
    findings : Sequence[Finding]
        From ``compare``.

    Returns
    -------
    str
        A Markdown report for the terminal and the CI job summary.
    """
    recorded: Dict[str, Any] = baseline.get("calls", {})
    lines = ["## Kernel hot paths (#1030)", ""]
    if findings:
        lines.append(f"**FAIL**: {len(findings)} difference(s) from the baseline.")
        lines.append("")
        lines.extend(f"- {_describe(f)}" for f in findings)
    else:
        lines.append("**PASS**: every work count matches its baseline.")
    floor_ms = (
        float(baseline.get("time_floor_seconds", DEFAULT_TIME_FLOOR_SECONDS)) * 1000
    )
    lines += [
        "",
        f"Baseline kernel commit `{baseline.get('kernel_commit', '?')}`. "
        "Counts are totals over the call's rounds. "
        f"Time is the server-side median; it fails above "
        f"{float(baseline.get('time_margin', DEFAULT_TIME_MARGIN)):g}x its "
        f"baseline and {floor_ms:g} ms over it, on CI only.",
        "",
        "| Call | Calls | Median ms (baseline) | Work counts, measured (baseline) |",
        "| --- | --- | --- | --- |",
    ]
    for key, run in measured.items():
        base = recorded.get(key, {})
        base_counts = base.get("counts", {})
        then = base.get("median_seconds")
        then_text = f"{then * 1000:.0f}" if then else "none"
        parts = []
        for name in COUNTERS:
            now = int(run["counts"].get(name, 0))
            if name in INFORMATIONAL:
                if now:
                    parts.append(f"{_label(name)} {now} (not gated)")
                continue
            was = int(base_counts.get(name, 0))
            if now or was:
                parts.append(f"{_label(name)} {now} ({was})")
        lines.append(
            f"| {key} | {run['calls']} | {run['median_seconds'] * 1000:.0f} "
            f"({then_text}) | {'; '.join(parts) or 'none'} |"
        )
    return "\n".join(lines) + "\n"
