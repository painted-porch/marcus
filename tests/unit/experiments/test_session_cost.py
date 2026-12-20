"""
Unit tests for reporting what a worker session spent (issue #1120).

A software-building run's model calls are made by Claude Code inside each
worker session, and nothing told Marcus about them: they reached the cost
ledger only when the dashboard happened to read Claude Code's private logs.
The launcher now asks each chore for its result as JSON and hands the
session's totals to the kernel's ``report_cost`` tool.

These tests pin, against a result Claude Code really printed:

* one call record per model, in the kernel's field names, with a ``seq``
  that is the same every time the same session is reported;
* the card a chore worked is read from the board, never guessed: exactly
  one card of the agent's that was not already done before the chore;
* nothing here can stop a session: an unreadable result, a kernel without
  the tool and a refused report each become a printed line.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from runners import session_cost

pytestmark = pytest.mark.unit

#: What ``claude --print --output-format json`` printed for a one-word
#: session on 2026-12-19, trimmed to the keys this module reads plus a few it
#: must ignore. The ids are replaced; the numbers are the real ones.
REAL_RESULT: Dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "session_id": "11111111-2222-3333-4444-555555555555",
    "result": "ok",
    "num_turns": 1,
    "duration_ms": 899,
    "total_cost_usd": 0.0034094100000000007,
    "usage": {
        "input_tokens": 2,
        "cache_creation_input_tokens": 15793,
        "cache_read_input_tokens": 12081,
        "output_tokens": 4,
    },
    "modelUsage": {
        "claude-haiku-5-5": {
            "inputTokens": 1210,
            "outputTokens": 18,
            "cacheReadInputTokens": 12081,
            "cacheCreationInputTokens": 15793,
            "webSearchRequests": 0,
            "costUSD": 0.0034094100000000007,
            "contextWindow": 1000000,
        }
    },
}
AT = "2026-12-19T23:41:07+00:00"
RECEIPT = {
    "success": True,
    "cost": {"recorded": True, "accepted": 1, "already_present": 0, "rejected": []},
}


def _task(task_id: str, status: str, agent: Optional[str]) -> Dict[str, Any]:
    """Return one entry of a ``tasks`` reply."""
    return {"task_id": task_id, "status": status, "assigned_to": agent}


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retries wait between tries; the tests do not."""
    monkeypatch.setattr(session_cost, "_pause", lambda seconds: None)


class FakeBoard:
    """A client that answers the two tools the reporter calls."""

    def __init__(
        self,
        tasks: Any = None,
        cost_replies: Optional[List[Any]] = None,
    ) -> None:
        self.tasks = tasks
        self.cost_replies = list(cost_replies or [RECEIPT])
        self.calls: List[Any] = []

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Record the call and answer from the script."""
        self.calls.append((name, arguments))
        if name == "query_project_history":
            if self.tasks is None:
                return None
            return {"success": True, "data": self.tasks, "count": len(self.tasks)}
        if len(self.cost_replies) > 1:
            return self.cost_replies.pop(0)
        return self.cost_replies[0]

    def cost_calls(self) -> List[Dict[str, Any]]:
        """Return the arguments of every ``report_cost`` call."""
        return [args for name, args in self.calls if name == "report_cost"]


class TestParseResult:
    """Reading what the chore printed."""

    def test_a_real_result_is_read(self) -> None:
        """The whole output is one JSON object."""
        assert session_cost.parse_result(json.dumps(REAL_RESULT)) == REAL_RESULT

    def test_noise_before_the_result_is_skipped(self) -> None:
        """A warning line printed first must not lose the session's cost."""
        text = "warning: something\n" + json.dumps(REAL_RESULT) + "\n"

        assert session_cost.parse_result(text) == REAL_RESULT

    @pytest.mark.parametrize(
        "text", ["", "ok", "{not json", "[1, 2]", '{"type": "other"}', '"ok"']
    )
    def test_anything_that_is_not_a_result_is_none(self, text: str) -> None:
        """A text-mode chore, an empty file or a crash has no totals to report."""
        assert session_cost.parse_result(text) is None


class TestCallRecords:
    """One record per model, in the kernel's field names."""

    def test_the_real_result_becomes_one_record(self) -> None:
        """Token totals, Claude Code's own price, and a seq from the session."""
        records, notes = session_cost.call_records(REAL_RESULT, "anthropic", AT)

        assert notes == []
        assert records == [
            {
                "seq": "11111111-2222-3333-4444-555555555555/claude-haiku-5-5",
                "at": AT,
                "provider": "anthropic",
                "model": "claude-haiku-5-5",
                "input_tokens": 1210,
                "output_tokens": 18,
                "cache_read_tokens": 12081,
                "cache_creation_tokens": 15793,
                "cache_creation_1h_tokens": 0,
                "usd": 0.0034094100000000007,
                "priced_by": "claude-code",
                "api": "claude-code-session",
                "basis": "attested",
                "reported_by": "harness",
                "aggregate": True,
            }
        ]

    def test_one_hour_cache_writes_are_passed_on(self) -> None:
        """Claude Code's one-hour write count reaches the record (#1131).

        The numbers are the 0.4.3 baseline's agent_unicorn_1 chore-1, which
        Claude Code put at $15.40 and the ledger, without this, at $13.60.
        """
        result = dict(
            REAL_RESULT,
            modelUsage={
                "claude-fable-5-2": {
                    "inputTokens": 114,
                    "outputTokens": 206589,
                    "cacheReadInputTokens": 11696565,
                    "cacheCreationInputTokens": 299610,
                    "cacheCreationEphemeral5mInputTokens": 0,
                    "cacheCreationEphemeral1hInputTokens": 299610,
                    "costUSD": 15.397544999999997,
                }
            },
        )
        records, _ = session_cost.call_records(result, "anthropic", AT)

        assert (
            records[0]["cache_creation_tokens"],
            records[0]["cache_creation_1h_tokens"],
            records[0]["aggregate"],
        ) == (299610, 299610, True)

    def test_two_models_become_two_records(self) -> None:
        """A session that used a second model for subagents reports both."""
        result = json.loads(json.dumps(REAL_RESULT))
        result["modelUsage"]["claude-fable-5-2"] = {
            "inputTokens": 5,
            "outputTokens": 7,
            "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 0,
            "costUSD": 0.00032,
        }

        records, _ = session_cost.call_records(result, "anthropic", AT)

        assert [r["model"] for r in records] == ["claude-fable-5-2", "claude-haiku-5-5"]
        assert len({r["seq"] for r in records}) == 2

    def test_the_seq_is_the_same_every_time(self) -> None:
        """Marcus counts a call once by run, agent and seq."""
        first, _ = session_cost.call_records(REAL_RESULT, "anthropic", AT)
        second, _ = session_cost.call_records(REAL_RESULT, "anthropic", "later")

        assert first[0]["seq"] == second[0]["seq"]

    def test_a_result_with_no_session_id_still_gets_a_stable_seq(self) -> None:
        """The seq falls back to a fingerprint of the result itself."""
        result = {k: v for k, v in REAL_RESULT.items() if k != "session_id"}

        first, _ = session_cost.call_records(result, "anthropic", AT)
        second, _ = session_cost.call_records(dict(result), "anthropic", AT)

        assert first[0]["seq"] == second[0]["seq"]
        assert first[0]["seq"].endswith("/claude-haiku-5-5")

    @pytest.mark.parametrize(
        "bad",
        [
            {"outputTokens": 18},
            {"inputTokens": 1210, "outputTokens": None},
            {"inputTokens": "1210", "outputTokens": 18},
            {"inputTokens": -1, "outputTokens": 18},
            {"inputTokens": True, "outputTokens": 18},
            {"inputTokens": 1, "outputTokens": 1, "cacheReadInputTokens": "9"},
            "not an object",
        ],
    )
    def test_a_model_with_a_missing_or_invalid_count_is_left_out_and_named(
        self, bad: Any
    ) -> None:
        """A count read as zero would understate what the session cost."""
        result = dict(REAL_RESULT, modelUsage={"claude-haiku-5-5": bad})

        records, notes = session_cost.call_records(result, "anthropic", AT)

        assert records == []
        assert len(notes) == 1 and "claude-haiku-5-5" in notes[0]

    def test_an_absent_cache_count_is_zero_and_a_missing_price_is_left_out(
        self,
    ) -> None:
        """Nothing was cached; and no price is not a price of zero."""
        result = dict(
            REAL_RESULT,
            modelUsage={"claude-haiku-5-5": {"inputTokens": 3, "outputTokens": 4}},
        )

        (record,), _ = session_cost.call_records(result, "anthropic", AT)

        assert (record["cache_read_tokens"], record["cache_creation_tokens"]) == (0, 0)
        assert "usd" not in record and "priced_by" not in record

    def test_a_model_that_used_no_tokens_is_not_reported(self) -> None:
        """An empty row would count as a call that never happened."""
        result = dict(
            REAL_RESULT,
            modelUsage={"claude-haiku-5-5": {"inputTokens": 0, "outputTokens": 0}},
        )

        assert session_cost.call_records(result, "anthropic", AT) == ([], [])

    def test_a_result_with_no_model_usage_reports_nothing(self) -> None:
        """There are no totals to hand over."""
        result = {k: v for k, v in REAL_RESULT.items() if k != "modelUsage"}

        records, notes = session_cost.call_records(result, "anthropic", AT)

        assert records == [] and len(notes) == 1


class TestTheCard:
    """The card a chore worked is read from the board."""

    def test_done_cards_are_the_agents_own_finished_ones(self) -> None:
        """Another agent's cards and unfinished ones are not in the set."""
        tasks = [
            _task("a", "done", "w1"),
            _task("b", "in_progress", "w1"),
            _task("c", "done", "w2"),
            _task("d", "todo", None),
        ]

        assert session_cost.done_cards(tasks, "w1") == {"a"}

    def test_a_card_finished_during_the_chore_is_the_chores_card(self) -> None:
        """Not done before, assigned to the agent after."""
        after = [_task("a", "done", "w1"), _task("b", "done", "w1")]

        assert session_cost.chore_cards(after, "w1", {"a"}) == ["b"]

    def test_a_card_still_held_is_the_chores_card(self) -> None:
        """The chore ended holding its task."""
        after = [_task("a", "done", "w1"), _task("b", "in_progress", "w1")]

        assert session_cost.chore_cards(after, "w1", {"a"}) == ["b"]

    def test_a_chore_that_got_no_card_has_none(self) -> None:
        """The session asked for work and got none."""
        after = [_task("a", "done", "w1"), _task("c", "in_progress", "w2")]

        assert session_cost.chore_cards(after, "w1", {"a"}) == []

    def test_two_cards_in_one_chore_are_both_returned(self) -> None:
        """The caller decides what an ambiguous chore means."""
        after = [_task("b", "done", "w1"), _task("c", "in_progress", "w1")]

        assert session_cost.chore_cards(after, "w1", set()) == ["b", "c"]

    @pytest.mark.parametrize(
        "tasks", [None, "nope", [{"name": "no keys"}], [{"task_id": "a"}]]
    )
    def test_a_listing_without_the_three_keys_is_unknown(self, tasks: Any) -> None:
        """The contract does not list a tasks entry's keys, so absence is handled."""
        assert session_cost.done_cards(tasks, "w1") is None
        assert session_cost.chore_cards(tasks, "w1", set()) is None

    def test_an_empty_board_is_known_to_be_empty(self) -> None:
        """No cards is an answer, not a failure to read."""
        assert session_cost.done_cards([], "w1") == set()
        assert session_cost.chore_cards([], "w1", set()) == []


def _files(tmp_path: Path, result: Any = REAL_RESULT) -> Dict[str, Path]:
    """Write a result file and a project_info file, and name a state file."""
    result_file = tmp_path / "chore-1.json"
    result_file.write_text(result if isinstance(result, str) else json.dumps(result))
    info = tmp_path / "project_info.json"
    info.write_text(json.dumps({"project_id": "p-1"}))
    return {"result": result_file, "info": info, "state": tmp_path / "before.json"}


class TestSnapshotAndReport:
    """Before a chore and after it."""

    def test_snapshot_writes_the_agents_done_cards(self, tmp_path: Path) -> None:
        """The board is asked for this agent's cards on this project."""
        board = FakeBoard([_task("a", "done", "w1"), _task("b", "todo", None)])
        files = _files(tmp_path)

        session_cost.snapshot(board, "p-1", "w1", files["state"])

        assert json.loads(files["state"].read_text()) == {"chore": None, "done": ["a"]}
        assert board.calls[0] == (
            "query_project_history",
            {"project_id": "p-1", "query_type": "tasks", "agent_id": "w1"},
        )

    def test_snapshot_of_an_unreadable_board_says_unknown(self, tmp_path: Path) -> None:
        """Unknown is written down, so the report does not guess."""
        files = _files(tmp_path)

        session_cost.snapshot(FakeBoard(None), "p-1", "w1", files["state"])

        assert json.loads(files["state"].read_text()) == {"chore": None, "done": None}

    def test_a_chore_that_finished_one_card_is_charged_to_it(
        self, tmp_path: Path
    ) -> None:
        """Exactly one card of the agent's was not done before."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"done": ["a"]}))
        board = FakeBoard([_task("a", "done", "w1"), _task("b", "done", "w1")])
        said: List[str] = []

        outcome = session_cost.report(
            board,
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        (sent,) = board.cost_calls()
        assert sent["agent_id"] == "w1" and sent["task_id"] == "b"
        assert sent["cost"][0]["model"] == "claude-haiku-5-5"
        assert outcome["reported"] == 1 and outcome["task_id"] == "b"
        assert said[0] == "ok"

    def test_a_chore_with_no_card_is_reported_with_none(self, tmp_path: Path) -> None:
        """A session that asked for work and got none still spent tokens."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"done": ["a"]}))
        board = FakeBoard([_task("a", "done", "w1")])

        outcome = session_cost.report(
            board, "w1", "p-1", files["result"], files["state"], "anthropic"
        )

        assert "task_id" not in board.cost_calls()[0]
        assert outcome["task_id"] is None and outcome["reported"] == 1

    def test_two_cards_in_one_chore_are_reported_with_none_and_named(
        self, tmp_path: Path
    ) -> None:
        """The totals cannot be split, so no card is charged."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"done": []}))
        board = FakeBoard([_task("b", "done", "w1"), _task("c", "in_progress", "w1")])
        said: List[str] = []

        session_cost.report(
            board,
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert "task_id" not in board.cost_calls()[0]
        assert any("b" in line and "c" in line for line in said)

    def test_an_unknown_before_or_after_is_reported_with_no_card(
        self, tmp_path: Path
    ) -> None:
        """No snapshot, or a board that cannot be read: no card is guessed."""
        files = _files(tmp_path)
        board = FakeBoard([_task("b", "done", "w1")])

        session_cost.report(
            board, "w1", "p-1", files["result"], files["state"], "anthropic"
        )

        assert "task_id" not in board.cost_calls()[0]

    def test_a_snapshot_names_the_chore_it_was_taken_for(self, tmp_path: Path) -> None:
        """So a later chore can tell it from its own."""
        files = _files(tmp_path)

        session_cost.snapshot(
            FakeBoard([_task("a", "done", "w1")]), "p-1", "w1", files["state"], chore=3
        )

        assert json.loads(files["state"].read_text()) == {"chore": 3, "done": ["a"]}

    def test_another_chores_snapshot_is_never_used(self, tmp_path: Path) -> None:
        """A snapshot that failed must not leave the previous chore's in its place.

        Chore 1 finished card a. Chore 2's snapshot failed, so the file still
        holds chore 1's reading, in which a was not yet done. Chore 2 found no
        work; charging its tokens to a would be wrong.
        """
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"chore": 1, "done": []}))
        board = FakeBoard([_task("a", "done", "w1")])
        said: List[str] = []

        outcome = session_cost.report(
            board,
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
            chore=2,
        )

        assert "task_id" not in board.cost_calls()[0]
        assert outcome["task_id"] is None
        assert any("could not say" in line for line in said)

    def test_the_chores_own_snapshot_is_used(self, tmp_path: Path) -> None:
        """The same chore number before and after."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"chore": 2, "done": ["a"]}))
        board = FakeBoard([_task("a", "done", "w1"), _task("b", "done", "w1")])

        outcome = session_cost.report(
            board, "w1", "p-1", files["result"], files["state"], "anthropic", chore=2
        )

        assert outcome["task_id"] == "b"

    def test_a_refusal_of_the_card_is_retried_without_it(self, tmp_path: Path) -> None:
        """The card was reassigned in between; the spend must not be lost."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"done": []}))
        refused = {
            "success": False,
            "error": "card 'b' is not assigned to agent 'w1'",
            "cost": {"recorded": False, "reason": "card 'b' is not assigned"},
        }
        board = FakeBoard([_task("b", "in_progress", "w1")], [refused, RECEIPT])

        outcome = session_cost.report(
            board, "w1", "p-1", files["result"], files["state"], "anthropic"
        )

        first, second = board.cost_calls()
        assert first["task_id"] == "b" and "task_id" not in second
        assert outcome["reported"] == 1 and outcome["task_id"] is None

    def test_a_kernel_without_the_tool_is_named_and_nothing_raises(
        self, tmp_path: Path
    ) -> None:
        """An older kernel answers with nothing a client can read."""
        files = _files(tmp_path)
        said: List[str] = []

        outcome = session_cost.report(
            FakeBoard([], [None]),
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert outcome["reported"] == 0
        assert any("report_cost" in line and "2.5.0" in line for line in said)

    def test_no_reply_is_retried_with_the_same_card_and_never_called_a_refusal(
        self, tmp_path: Path
    ) -> None:
        """A report that got no reply is sent again, card and all (#1131).

        The kernel counts a call sent twice once (its seq is the session id
        and the model), so sending again is safe. The 0.4.3 baseline run lost
        two chores' totals because a report that got no reply was dropped.
        """
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"done": []}))
        board = FakeBoard([_task("b", "in_progress", "w1")], [None, RECEIPT])
        said: List[str] = []

        outcome = session_cost.report(
            board,
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert (
            [c.get("task_id") for c in board.cost_calls()],
            outcome["reported"] > 0,
            any("was refused" in line for line in said),
        ) == (["b", "b"], True, False)

    def test_no_reply_every_time_is_named_once_after_the_last_try(
        self, tmp_path: Path
    ) -> None:
        """A kernel that never answers is tried a few times, then named once."""
        files = _files(tmp_path)
        board = FakeBoard([], [None])
        said: List[str] = []

        outcome = session_cost.report(
            board,
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert (
            len(board.cost_calls()),
            outcome["reported"],
            sum("2.5.0" in line for line in said),
        ) == (session_cost.REPORT_ATTEMPTS, 0, 1)

    def test_a_result_that_is_not_json_is_shown_and_nothing_is_sent(
        self, tmp_path: Path
    ) -> None:
        """Whatever the chore printed still reaches the pane."""
        files = _files(tmp_path, "the agent's plain words\n")
        board = FakeBoard([])
        said: List[str] = []

        outcome = session_cost.report(
            board,
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert board.cost_calls() == []
        assert outcome["reported"] == 0
        assert said[0] == "the agent's plain words"

    def test_a_missing_result_file_is_named_and_nothing_raises(
        self, tmp_path: Path
    ) -> None:
        """A chore that died before printing anything."""
        files = _files(tmp_path)
        files["result"].unlink()
        said: List[str] = []

        outcome = session_cost.report(
            FakeBoard([]),
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert outcome["reported"] == 0 and said

    def test_a_refused_report_is_named(self, tmp_path: Path) -> None:
        """The reason the kernel gave reaches the pane."""
        files = _files(tmp_path)
        refused = {
            "success": False,
            "error": "agent 'w1' is not registered to a project",
            "cost": {"recorded": False, "reason": "agent 'w1' is not registered"},
        }
        said: List[str] = []

        outcome = session_cost.report(
            FakeBoard([], [refused]),
            "w1",
            "p-1",
            files["result"],
            files["state"],
            "anthropic",
            say=said.append,
        )

        assert outcome["reported"] == 0
        assert any("not registered" in line for line in said)


class _Unreachable:
    """A client whose server is not there."""

    last_error = "URLError: connection refused"

    def __init__(self, url: str) -> None:
        self.url = url

    def connect(self) -> bool:
        """Fail the handshake."""
        return False


class TestTheCommandLine:
    """The session script calls this module as a command; it must never fail."""

    @pytest.fixture(autouse=True)
    def _no_server(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in for a server that cannot be reached; no socket is opened."""
        monkeypatch.setattr(session_cost, "MarcusMCPClient", _Unreachable)

    def test_report_with_no_server_exits_zero(self, tmp_path: Path) -> None:
        """A session goes on to its next chore whatever happened here."""
        files = _files(tmp_path)

        code = session_cost.main(
            [
                "report",
                "--agent",
                "w1",
                "--project-info",
                str(files["info"]),
                "--url",
                "http://127.0.0.1:1/mcp",
                "--state",
                str(files["state"]),
                "--result",
                str(files["result"]),
                "--provider",
                "anthropic",
            ]
        )

        assert code == 0

    def test_snapshot_with_no_project_info_exits_zero(self, tmp_path: Path) -> None:
        """A missing file is a printed line, not a crash."""
        code = session_cost.main(
            [
                "snapshot",
                "--agent",
                "w1",
                "--project-info",
                str(tmp_path / "missing.json"),
                "--url",
                "http://127.0.0.1:1/mcp",
                "--state",
                str(tmp_path / "before.json"),
            ]
        )

        assert code == 0

    def test_a_snapshot_that_cannot_reach_marcus_replaces_the_old_one_with_unknown(
        self, tmp_path: Path
    ) -> None:
        """The previous chore's reading must not survive a failed snapshot."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"chore": 1, "done": []}))

        session_cost.main(
            [
                "snapshot",
                "--agent",
                "w1",
                "--project-info",
                str(files["info"]),
                "--url",
                "http://127.0.0.1:1/mcp",
                "--state",
                str(files["state"]),
                "--chore",
                "2",
            ]
        )

        assert json.loads(files["state"].read_text()) == {"chore": 2, "done": None}

    def test_a_snapshot_that_fails_early_still_replaces_the_old_one(
        self, tmp_path: Path
    ) -> None:
        """Even a missing project_info file leaves unknown, not the old reading."""
        state = tmp_path / "before.json"
        state.write_text(json.dumps({"chore": 1, "done": []}))

        session_cost.main(
            [
                "snapshot",
                "--agent",
                "w1",
                "--project-info",
                str(tmp_path / "missing.json"),
                "--url",
                "http://127.0.0.1:1/mcp",
                "--state",
                str(state),
                "--chore",
                "2",
            ]
        )

        assert json.loads(state.read_text()) == {"chore": 2, "done": None}


class _FlakyBoard(FakeBoard):
    """A board whose first connections fail, as when the server is busy."""

    made: List["_FlakyBoard"] = []
    failures_left = 0

    def __init__(self, url: str, timeout: float = 10.0) -> None:
        super().__init__([_task("b", "in_progress", "w1")])
        self.url = url
        self.timeout = timeout
        self.last_error = "timed out"
        _FlakyBoard.made.append(self)

    def connect(self) -> bool:
        """Fail while failures are left, then succeed."""
        if _FlakyBoard.failures_left > 0:
            _FlakyBoard.failures_left -= 1
            return False
        return True


def _report_argv(files: Dict[str, Path]) -> List[str]:
    """Return the command line the session script runs after a chore."""
    return [
        "report",
        "--agent",
        "w1",
        "--project-info",
        str(files["info"]),
        "--url",
        "http://127.0.0.1:1/mcp",
        "--state",
        str(files["state"]),
        "--result",
        str(files["result"]),
        "--provider",
        "anthropic",
        "--chore",
        "1",
    ]


class TestABusyServer:
    """A server that is slow to answer must not lose a chore's totals (#1131)."""

    @pytest.fixture(autouse=True)
    def _flaky(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in for the server with a board whose connects can fail."""
        _FlakyBoard.made = []
        _FlakyBoard.failures_left = 0
        monkeypatch.setattr(session_cost, "MarcusMCPClient", _FlakyBoard)

    def test_a_connect_that_fails_is_tried_again(self, tmp_path: Path) -> None:
        """Two failed connects, then the report is sent."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"chore": 1, "done": []}))
        _FlakyBoard.failures_left = 2

        session_cost.main(_report_argv(files))

        assert sum(len(b.cost_calls()) for b in _FlakyBoard.made) == 1

    def test_the_client_waits_longer_than_a_card_hand_out(self, tmp_path: Path) -> None:
        """The client allows a minute, more than a hand-out's ~21 seconds."""
        files = _files(tmp_path)

        session_cost.main(_report_argv(files))

        assert _FlakyBoard.made[0].timeout >= 60

    def test_what_happened_is_written_to_a_file_beside_the_snapshot(
        self, tmp_path: Path
    ) -> None:
        """The run keeps each report's outcome after the session's pane closes."""
        files = _files(tmp_path)
        files["state"].write_text(json.dumps({"chore": 1, "done": []}))

        session_cost.main(_report_argv(files))

        log = (files["state"].parent / "cost.log").read_text()
        assert "chore 1" in log and "[cost] reported" in log

    def test_a_server_never_reached_is_written_to_the_file(
        self, tmp_path: Path
    ) -> None:
        """Even giving up leaves a line in the run folder."""
        files = _files(tmp_path)
        _FlakyBoard.failures_left = 99

        session_cost.main(_report_argv(files))

        log = (files["state"].parent / "cost.log").read_text()
        assert "could not reach Marcus" in log
