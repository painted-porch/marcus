"""
Unit tests for the hot-path gate (issue #1030).

The gate compares a run's measurements with the recorded baseline. Work
counts are the same on every machine, so any change in one fails: a rise is
a regression, and a fall must lower the baseline in the same pull request so
a fixed path cannot creep back (a ratchet). Wall time varies by machine, so
it fails only on a rise past the margin, and only where it is enforced.
"""

from typing import Any, Dict, List

import pytest

from tests.performance.hot_paths.gate import (
    INFORMATIONAL,
    Finding,
    baseline_from,
    check_ratchet,
    combine_runs,
    compare,
    render_report,
    summarize,
)
from tests.performance.hot_paths.probe import COUNTERS
from tests.performance.hot_paths.workload import Measurement

pytestmark = pytest.mark.unit

PULL_KEY = "request_next_task @ 50 cards"


def _counts(**values: int) -> Dict[str, int]:
    counts = {name: 0 for name in COUNTERS}
    counts.update(values)
    return counts


def _pulls(*git: int, seconds: float = 1.0) -> List[Measurement]:
    return [
        Measurement("50 cards", "request_next_task", seconds, _counts(git_launches=n))
        for n in git
    ]


def _baseline(git_total: int, median: float = 1.0, calls: int = 3) -> Dict[str, Any]:
    gated = {k: v for k, v in _counts(git_launches=git_total).items()}
    for name in INFORMATIONAL:
        gated.pop(name)
    return {
        "kernel_commit": "abc",
        "time_margin": 2.0,
        "time_floor_seconds": 0.02,
        "calls": {
            PULL_KEY: {"calls": calls, "counts": gated, "median_seconds": median}
        },
    }


class TestSummarize:
    """Each measured call kind is totalled over its rounds."""

    def test_summarize_totals_counts_over_the_rounds(self) -> None:
        """Three pulls of 2, 2 and 3 git launches total 7."""
        summary = summarize(_pulls(2, 2, 3))

        assert summary[PULL_KEY]["counts"]["git_launches"] == 7

    def test_summarize_takes_the_median_time(self) -> None:
        """The slow first pull does not move the median."""
        measurements = _pulls(2, 2, 2)
        for m, seconds in zip(measurements, (9.0, 1.0, 1.2)):
            m.seconds = seconds

        summary = summarize(measurements)

        assert summary[PULL_KEY]["median_seconds"] == pytest.approx(1.2)


class TestCompareCounts:
    """A count that changes either way fails, naming the call and both numbers."""

    def test_compare_passes_when_every_count_matches(self) -> None:
        """The baseline's own numbers pass."""
        findings = compare(_baseline(6), summarize(_pulls(2, 2, 2)), enforce_time=True)

        assert findings == []

    def test_compare_fails_a_count_that_rose(self) -> None:
        """One more git launch on one pull fails the pull."""
        findings = compare(_baseline(6), summarize(_pulls(2, 3, 2)), enforce_time=False)

        assert findings == [Finding(PULL_KEY, "git_launches", 7, 6, "rose")]

    def test_compare_fails_a_count_that_fell_until_the_baseline_is_lowered(
        self,
    ) -> None:
        """A fixed path lowers its baseline in the same change (the ratchet)."""
        findings = compare(_baseline(6), summarize(_pulls(0, 0, 0)), enforce_time=False)

        assert findings == [Finding(PULL_KEY, "git_launches", 0, 6, "fell")]

    def test_compare_ignores_log_files_opened(self) -> None:
        """Files opened depends on the checkout's old logs, not on the code."""
        measured = summarize(_pulls(2, 2, 2))
        measured[PULL_KEY]["counts"]["conversation_log_files_opened"] = 40

        assert compare(_baseline(6), measured, enforce_time=False) == []

    def test_compare_fails_a_call_with_no_baseline(self) -> None:
        """A newly measured call needs a recorded baseline."""
        measured = summarize(_pulls(2, 2, 2))
        measured["report_task_progress(completed) @ 50 cards"] = measured[PULL_KEY]

        findings = compare(_baseline(6), measured, enforce_time=False)

        assert [f.kind for f in findings] == ["no baseline"]

    def test_compare_fails_a_baseline_call_that_was_not_measured(self) -> None:
        """A call dropped from the workload cannot pass silently."""
        findings = compare(_baseline(6), {}, enforce_time=False)

        assert [f.kind for f in findings] == ["not measured"]

    def test_compare_fails_when_the_number_of_rounds_changed(self) -> None:
        """Totals over a different number of calls are not comparable."""
        findings = compare(
            _baseline(6, calls=4), summarize(_pulls(2, 2, 2)), enforce_time=False
        )

        assert [f.kind for f in findings] == ["rounds changed"]


class TestCompareTime:
    """Time fails only past the margin, and only where it is enforced."""

    def test_compare_passes_a_slower_call_inside_the_margin(self) -> None:
        """Twice as slow is still inside a margin of 2."""
        findings = compare(
            _baseline(6, median=1.0), summarize(_pulls(2, 2, 2, seconds=2.0)), True
        )

        assert findings == []

    def test_compare_fails_a_call_past_the_margin(self) -> None:
        """More than twice the baseline median fails."""
        findings = compare(
            _baseline(6, median=1.0), summarize(_pulls(2, 2, 2, seconds=2.5)), True
        )

        assert [(f.counter, f.kind) for f in findings] == [("median_seconds", "slower")]

    def test_compare_passes_a_fast_call_inside_the_floor(self) -> None:
        """A 3 ms read at 9 ms is three times slower but only 6 ms: noise."""
        findings = compare(
            _baseline(6, median=0.003),
            summarize(_pulls(2, 2, 2, seconds=0.009)),
            True,
        )

        assert findings == []

    def test_compare_fails_a_fast_call_past_the_floor(self) -> None:
        """A 3 ms read at 30 ms is past both the margin and the floor."""
        findings = compare(
            _baseline(6, median=0.003),
            summarize(_pulls(2, 2, 2, seconds=0.030)),
            True,
        )

        assert [f.kind for f in findings] == ["slower"]

    def test_compare_reports_but_passes_time_when_not_enforced(self) -> None:
        """On a developer's machine the CI baseline's times are only a guide."""
        findings = compare(
            _baseline(6, median=1.0), summarize(_pulls(2, 2, 2, seconds=9.0)), False
        )

        assert findings == []


class TestBaselineFrom:
    """Writing a baseline records the counts and keeps or replaces the times."""

    def test_baseline_from_keeps_recorded_times_unless_asked(self) -> None:
        """Counts move with the code; times are recorded on CI's machine."""
        measured = summarize(_pulls(0, 0, 0, seconds=0.5))

        written = baseline_from(measured, _baseline(6, median=1.0), "def", False)

        assert written["calls"][PULL_KEY]["median_seconds"] == 1.0

    def test_baseline_from_records_new_times_when_asked(self) -> None:
        """CI's measured times replace the recorded ones on request."""
        measured = summarize(_pulls(0, 0, 0, seconds=0.5))

        written = baseline_from(measured, _baseline(6, median=1.0), "def", True)

        assert written["calls"][PULL_KEY]["median_seconds"] == 0.5

    def test_baseline_from_drops_informational_counters(self) -> None:
        """Files opened is never recorded, so it can never be gated."""
        written = baseline_from(summarize(_pulls(2, 2, 2)), None, "def", True)

        assert (
            "conversation_log_files_opened" not in written["calls"][PULL_KEY]["counts"]
        )


class TestRenderReport:
    """The report names each failing call with both numbers."""

    def test_report_names_the_call_the_counter_and_both_numbers(self) -> None:
        """The worked example from the issue: launches 7 against 6."""
        finding = Finding(PULL_KEY, "git_launches", 7, 6, "rose")

        report = render_report(_baseline(6), summarize(_pulls(2, 3, 2)), [finding])

        assert "request_next_task @ 50 cards: git launches 7, baseline 6" in report


class TestCombineRuns:
    """Several saved CI runs become one: same counts, median of the medians."""

    def _saved(self, seconds: float, git: int = 2) -> Dict[str, Any]:
        return {
            "commit": "def",
            "measured_on": "GitHub Actions, Linux x86_64",
            "model_calls": 0,
            "calls": summarize(_pulls(git, git, git, seconds=seconds)),
        }

    def test_combine_runs_takes_the_median_of_the_medians(self) -> None:
        """One fast run does not set the baseline's time."""
        saved = [self._saved(s) for s in (0.5, 0.7, 0.9)]

        combined = combine_runs(saved)

        assert combined["calls"][PULL_KEY]["median_seconds"] == pytest.approx(0.7)

    def test_combine_runs_refuses_runs_whose_counts_differ(self) -> None:
        """Counts are exact; runs that disagree are not the same code."""
        with pytest.raises(ValueError, match="git_launches"):
            combine_runs([self._saved(0.5, git=2), self._saved(0.5, git=3)])

    def test_combine_runs_adds_up_model_calls(self) -> None:
        """A model call in any run is still a model call."""
        saved = [self._saved(0.5), self._saved(0.5)]
        saved[1]["model_calls"] = 1

        assert combine_runs(saved)["model_calls"] == 1


class TestRatchet:
    """A baseline may go down freely; going up needs a recorded reason."""

    def test_write_refuses_to_raise_a_count(self) -> None:
        """Doubling git launches and refreshing the baseline is refused."""
        with pytest.raises(ValueError, match="git launches"):
            baseline_from(summarize(_pulls(4, 4, 4)), _baseline(6), "def", False)

    def test_write_records_an_accepted_increase_with_its_reason(self) -> None:
        """An increase someone means is written down for the reviewer."""
        written = baseline_from(
            summarize(_pulls(4, 4, 4)),
            _baseline(6),
            "def",
            False,
            accept_reason="#999 adds a verify step that runs git",
        )

        assert written["accepted_increases"] == [
            {
                "call": PULL_KEY,
                "counter": "git_launches",
                "from": 6,
                "to": 12,
                "reason": "#999 adds a verify step that runs git",
            }
        ]

    def test_write_lowers_a_count_without_a_reason(self) -> None:
        """A fix lowers the baseline with no ceremony."""
        written = baseline_from(summarize(_pulls(0, 0, 0)), _baseline(6), "def", False)

        assert written["calls"][PULL_KEY]["counts"]["git_launches"] == 0

    def test_ratchet_fails_a_hand_raised_count(self) -> None:
        """Editing the JSON upward is caught against the base branch."""
        findings = check_ratchet(_baseline(6), _baseline(12))

        assert findings == [Finding(PULL_KEY, "git_launches", 12, 6, "raised")]

    def test_ratchet_passes_a_raise_accepted_in_this_change(self) -> None:
        """A raise with a new accepted entry passes."""
        new = _baseline(12)
        new["accepted_increases"] = [
            {
                "call": PULL_KEY,
                "counter": "git_launches",
                "from": 6,
                "to": 12,
                "reason": "x",
            }
        ]

        assert check_ratchet(_baseline(6), new) == []

    def test_ratchet_does_not_reuse_an_entry_from_the_base(self) -> None:
        """An old acceptance cannot cover a new rise to the same number."""
        entry = {
            "call": PULL_KEY,
            "counter": "git_launches",
            "from": 6,
            "to": 12,
            "reason": "x",
        }
        base, new = _baseline(6), _baseline(12)
        base["accepted_increases"] = [entry]
        new["accepted_increases"] = [entry]

        assert [f.kind for f in check_ratchet(base, new)] == ["raised"]

    def test_ratchet_compares_per_call_when_rounds_change(self) -> None:
        """Six launches over three calls to eight over four is no rise."""
        assert check_ratchet(_baseline(6, calls=3), _baseline(8, calls=4)) == []

    def test_ratchet_fails_a_call_dropped_from_the_baseline(self) -> None:
        """Removing a measured call removes its guard."""
        new = _baseline(6)
        new["calls"] = {}

        assert [f.kind for f in check_ratchet(_baseline(6), new)] == ["dropped"]

    def test_ratchet_fails_a_time_raised_past_the_margin(self) -> None:
        """Recording a median three times the old one hides a slowdown."""
        findings = check_ratchet(_baseline(6, median=1.0), _baseline(6, median=3.0))

        assert [(f.counter, f.kind) for f in findings] == [("median_seconds", "raised")]

    def test_ratchet_allows_time_to_move_inside_the_margin(self) -> None:
        """CI's medians move by run; re-recording them is normal."""
        assert check_ratchet(_baseline(6, median=1.0), _baseline(6, median=1.5)) == []

    def test_ratchet_fails_a_time_removed_from_the_baseline(self) -> None:
        """A null median would switch time enforcement off for that call."""
        new = _baseline(6, median=1.0)
        new["calls"][PULL_KEY]["median_seconds"] = None

        findings = check_ratchet(_baseline(6, median=1.0), new)

        assert [(f.counter, f.kind) for f in findings] == [("median_seconds", "raised")]

    def test_report_says_a_removed_time_switches_its_check_off(self) -> None:
        """The message names what removing a time does."""
        finding = Finding(PULL_KEY, "median_seconds", 0.0, 1.0, "raised")

        report = render_report(_baseline(6), summarize(_pulls(2, 2, 2)), [finding])

        assert "baseline time removed, which switches its time check off" in report

    def test_ratchet_allows_a_fast_call_to_move_inside_the_floor(self) -> None:
        """A 3 ms read re-recorded at 7 ms is noise, as the gate itself says."""
        assert (
            check_ratchet(_baseline(6, median=0.003), _baseline(6, median=0.007)) == []
        )

    def test_ratchet_passes_with_no_base_baseline(self) -> None:
        """The change that adds the check has nothing to ratchet against."""
        assert check_ratchet(None, _baseline(6)) == []
