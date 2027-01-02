"""
One pass over the whole door, the way an extension uses it (issue #940).

:func:`run_scenario` calls every contract tool against a real server and
records each reply under its tool and case, plus the facts the rule tests in
sections 4 to 8 of ``docs/architecture/kernel-contract.md`` read. It runs once
per test session; the tests only read the record, so their order never
matters and the server is started once.

Most projects run one after another, which makes the record easy to read.
``_two_projects_at_once`` runs two side by side.

Every text here is invented. Nothing is a real case or a real source.
"""

import json
import sqlite3
import subprocess  # nosec B404 - the contract suite's own git fixture
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tests.contract.server import McpCaller

#: The task-type declaration every scenario project sends (section 5).
REGISTRATIONS: Dict[str, Any] = {
    "find": {"evidence_schema": {"type": "object", "required": ["answer"]}},
    "verify": {
        "evidence_schema": {"type": "object", "required": ["verdict", "checks"]},
        "verifies_task_type": "find",
    },
}
#: Every ``query_type`` section 3 names for ``query_project_history``.
HISTORY_QUERY_TYPES = (
    "summary",
    "tasks",
    "blocked_tasks",
    "task_dependencies",
    "decisions",
    "opinions",
    "artifacts",
    "agent_history",
    "agent_metrics",
    "timeline",
    "conversations",
)
#: The filter a query type needs to be a complete call.
_HISTORY_FILTERS: Dict[str, Dict[str, Any]] = {
    "tasks": {"status": "done"},
    "task_dependencies": {"task_id": "chain-verify"},
    "agent_history": {"agent_id": "finder"},
    "agent_metrics": {"agent_id": "finder"},
}
_CALL = {
    "at": "2026-11-23T10:00:00Z",
    "provider": "anthropic",
    "model": "claude-haiku-4-5",
}
#: The finder's first model call, reported twice: once in progress, once at close.
FIRST_COST = {
    **_CALL,
    "seq": 1,
    "input_tokens": 3012,
    "output_tokens": 410,
    "usd": 0.0382,
}
SECOND_COST = {**_CALL, "seq": 2, "input_tokens": 100, "output_tokens": 20}
#: A record that tries to set what the kernel stamps; refused by itself.
STAMPED_COST = {
    **_CALL,
    "seq": 3,
    "input_tokens": 50,
    "output_tokens": 10,
    "task_id": "x",
}
#: Calls that have no progress report to ride on, sent with ``report_cost``.
NO_CARD_COST = {**_CALL, "seq": "no-card", "input_tokens": 7, "output_tokens": 3}
HELD_COST = {**_CALL, "seq": "held", "input_tokens": 11, "output_tokens": 5}
CONTROLLER_COST = {**_CALL, "seq": "planner", "input_tokens": 13, "output_tokens": 2}
AFTER_DRAIN_COST = {**_CALL, "seq": "late", "input_tokens": 17, "output_tokens": 1}
#: Contract 2.6.0 (#1131): one-hour cache writes and a session's totals.
ONE_HOUR_COST = {
    **_CALL,
    "seq": "one-hour",
    "cache_creation_tokens": 20,
    "cache_creation_1h_tokens": 12,
    "aggregate": True,
}
TOO_MANY_ONE_HOUR_COST = {
    **_CALL,
    "seq": "too-many",
    "cache_creation_tokens": 5,
    "cache_creation_1h_tokens": 6,
}


@dataclass
class Record:
    """Everything the scenario saw.

    Attributes
    ----------
    replies : Dict[Tuple[str, str], Any]
        ``(tool, case)`` to the reply, for every case in ``REPLY_SHAPES``.
    facts : Dict[str, Any]
        Named observations the rule tests assert on.
    calls : List[Tuple[str, Dict[str, Any], Any]]
        Every call in order, for a failure message.
    """

    replies: Dict[Tuple[str, str], Any] = field(default_factory=dict)
    facts: Dict[str, Any] = field(default_factory=dict)
    calls: List[Tuple[str, Dict[str, Any], Any]] = field(default_factory=list)


class _Driver:
    """Calls tools and files each reply."""

    def __init__(self, caller: McpCaller, record: Record) -> None:
        self.caller = caller
        self.record = record

    def call(
        self, tool: str, arguments: Dict[str, Any], case: Optional[str] = None
    ) -> Any:
        reply = self.caller.call(tool, arguments)
        self.record.calls.append((tool, arguments, reply))
        if case is not None:
            self.record.replies[(tool, case)] = reply
        return reply

    def seed(
        self,
        name: str,
        root: Path,
        tasks: List[Dict[str, Any]],
        case: Optional[str] = None,
        declare: bool = True,
    ) -> Any:
        options: Dict[str, Any] = {
            "mode": "new_project",
            "provider": "sqlite",
            "project_root": str(root / name),
            "tasks": tasks,
        }
        if declare:
            options["task_type_registrations"] = REGISTRATIONS
        return self.call(
            "create_project",
            {
                "project_name": f"contract-{name}",
                "description": f"Contract suite, {name} scenario.",
                "options": options,
            },
            case,
        )

    def register(self, agent: str, project: str, vendor: str) -> Any:
        return self.call(
            "register_agent",
            {
                "agent_id": agent,
                "name": agent,
                "role": "worker",
                "project_id": project,
                "vendor": vendor,
            },
            "default",
        )

    def pull(self, agent: str, case: Optional[str] = None) -> Any:
        return self.call("request_next_task", {"agent_id": agent}, case)

    def report(
        self,
        agent: str,
        task: str,
        status: str,
        case: Optional[str] = None,
        **extra: Any,
    ) -> Any:
        arguments = {
            "agent_id": agent,
            "task_id": task,
            "status": status,
            "progress": 100 if status == "completed" else 50,
            "message": status,
        }
        arguments.update(extra)
        return self.call("report_task_progress", arguments, case)


def run_scenario(caller: McpCaller, workdir: Path, data_dir: Path) -> Record:
    """Call every contract tool once or more and record what came back.

    Parameters
    ----------
    caller : McpCaller
        A connected client.
    workdir : Path
        Where the projects' roots go.
    data_dir : Path
        The server's data directory, read for the cost ledger.

    Returns
    -------
    Record
        The replies and facts.
    """
    record = Record()
    driver = _Driver(caller, record)
    roots = workdir / "roots"
    _refusals_before_anything_is_written(driver, roots, record)
    _chain(driver, roots, data_dir, record)
    _redo(driver, roots, record)
    _decline(driver, roots)
    _evidence_never_comes(driver, roots, data_dir, record)
    _park(driver, roots, data_dir, record)
    _a_hundred_percent(driver, roots, data_dir, record)
    _another_project_opens(driver, roots, data_dir, record)
    _two_projects_at_once(driver, roots, data_dir, record)
    _commands_a_builder_names(driver, roots, record)
    _blocker(driver, roots)
    _fence(driver, roots, record)
    _who_may_finish(driver, roots, data_dir, record)
    _offer_order(driver, roots, record)
    _undeclared(driver, roots, record)
    _redo_resets_the_check(driver, roots, data_dir, record)
    _sent_back_and_given_up(driver, roots, record)
    _castes(driver, roots, record)
    _no_baseline_handoff(driver, roots, record)
    _generated_ids(driver, roots, data_dir, record)
    _a_card_that_starts_done(driver, roots, data_dir, record)
    _descriptions(driver, roots, data_dir, record)
    _around_the_board(driver, data_dir, record)
    return record


def _refusals_before_anything_is_written(
    driver: _Driver, roots: Path, record: Record
) -> None:
    """Sections 4 and 5: a bad seed spec or declaration is refused whole."""
    record.facts["unknown_key"] = driver.seed(
        "bad-key", roots, [{"name": "A card", "colour": "blue"}]
    )
    record.facts["cycle"] = driver.seed(
        "cycle",
        roots,
        [
            {"id": "c-a", "name": "A", "depends_on": ["c-b"]},
            {"id": "c-b", "name": "B", "depends_on": ["c-a"]},
        ],
    )
    # Contract 2.10.0 (#966): the decomposer's verification_cards option is
    # checked at the door too; a malformed one is refused before any project
    # exists. From 2.12.0 (#1150) it applies to a seeded board: the seeded
    # card gets a verify card after it. From 2.13.0 (#969) an empty command
    # list is accepted: the check is still written, because it is what puts
    # the work on main.
    for fact, option in (
        ("verification_cards_seeded", {"commands": ["pytest -q"]}),
        ("verification_cards_no_commands", {"commands": []}),
        ("verification_cards_malformed", True),
    ):
        record.facts[fact] = driver.call(
            "create_project",
            {
                "project_name": f"contract-{fact.replace('_', '-')}",
                "description": "Contract suite, verification cards at the door.",
                "options": {
                    "mode": "new_project",
                    "provider": "sqlite",
                    "project_root": str(roots / fact),
                    "tasks": [{"name": "A card"}],
                    "verification_cards": option,
                },
            },
        )
    # Contract 2.20.0 (#976): a board that holds code and no checks says so.
    record.facts["code_without_checks"] = driver.call(
        "create_project",
        {
            "project_name": "contract-code-without-checks",
            "description": "Contract suite, code that nobody will check.",
            "options": {
                "mode": "new_project",
                "provider": "sqlite",
                "project_root": str(roots / "code-without-checks"),
                "tasks": [{"name": "A card", "labels": ["implement"]}],
            },
        },
        case="code_without_checks",
    )
    # Contract 2.21.0 (#1202): so does a card added to it later.
    driver.call(
        "create_tasks",
        {
            "project_id": record.facts["code_without_checks"]["project_id"],
            "task_description": "Contract suite, more code nobody will check.",
            "options": {"tasks": [{"name": "Another", "labels": ["implement"]}]},
        },
        case="code_without_checks",
    )
    record.facts["bad_declaration"] = driver.call(
        "create_project",
        {
            "project_name": "contract-bad-declaration",
            "description": (
                "Contract suite, a declaration that injects checks it may not."
            ),
            "options": {
                "mode": "new_project",
                "provider": "sqlite",
                "project_root": str(roots / "bad-declaration"),
                "tasks": [{"name": "A card", "task_type": "find"}],
                "task_type_registrations": {
                    "find": {
                        "evidence_schema": {"type": "object", "required": ["answer"]},
                        "injected_checks": [{"name": "c", "description": "d"}],
                    }
                },
            },
        },
    )


def _chain(driver: _Driver, roots: Path, data_dir: Path, record: Record) -> None:
    """A find, the verify that checks it, a card added at run time, the record."""
    created = driver.seed(
        "chain",
        roots,
        [
            {
                "id": "chain-find",
                "name": "Find the source",
                "task_type": "find",
                "inputs": {"query": "an invented excerpt"},
                "labels": ["case:c1"],
                "completion_criteria": ["the source is named"],
                "acceptance_criteria": ["a page is given", "the year is given"],
            },
            {
                "id": "chain-verify",
                "name": "Verify the source",
                "task_type": "verify",
                "depends_on": ["chain-find"],
                "inputs": {"seeded": "kept"},
                "labels": ["case:c1"],
            },
        ],
        case="default",
    )
    project = str(created["project_id"])
    record.facts["chain_project"] = project
    record.facts["chain_created"] = created
    driver.register("finder", project, "vendor-a")
    driver.register("checker", project, "vendor-b")
    driver.register("same-vendor", project, "vendor-a")
    driver.call("get_agent_status", {"agent_id": "finder"}, "default")
    driver.call("get_desired_agent_count", {}, "default")

    offered = driver.pull("finder", "offered")
    record.facts["finder_offer"] = offered
    epoch = offered["lease_epoch"]
    # The find is claimed and the verify depends on it: nothing to offer.
    record.facts["verify_before_find_done"] = driver.pull("checker")
    driver.call("get_task_context", {"task_id": "chain-find"}, "default")
    driver.call(
        "log_decision",
        {
            "agent_id": "finder",
            "task_id": "chain-find",
            "decision": (
                "I chose the archive because it is primary. This affects the verify."
            ),
            "subject": "Source / Archive",
        },
        "default",
    )
    driver.call(
        "log_decision",
        {
            "agent_id": "finder",
            "task_id": "chain-find",
            "decision": (
                "Status: the index is open. "
                "I chose page 12 because it cites 1.37 per km."
            ),
        },
    )
    driver.call(
        "log_decision",
        {
            "agent_id": "finder",
            "task_id": "chain-find",
            "decision": "I chose the second edition.",
            "why": "It corrects the table. The first edition misprints it.",
        },
    )
    driver.call(
        "log_decision",
        {
            "agent_id": "finder",
            "task_id": "chain-find",
            "decision": "I chose the archive copy. This affects the citation step.",
            "why": "The scan is legible.",
        },
    )
    record.facts["decisions_on_board"] = driver.call(
        "query_project_history",
        {"project_id": project, "query_type": "decisions"},
    )
    driver.call(
        "give_opinion",
        {
            "agent_id": "finder",
            "subject": "Source / Archive",
            "what": "The archive is the primary source.",
            "task_id": "chain-find",
        },
        "default",
    )
    driver.call(
        "log_artifact",
        {
            "task_id": "chain-find",
            "filename": "notes.md",
            "content": "invented notes",
            "artifact_type": "documentation",
            "project_root": str(roots / "chain"),
        },
        "default",
    )
    driver.report(
        "finder",
        "chain-find",
        "in_progress",
        "accepted_with_subject",
        subject="source.archive",
        observation="It is in the archive.",
        why="The archive's index lists it.",
    )
    record.facts["marker_on_board"] = driver.call(
        "query_project_history",
        {
            "project_id": project,
            "query_type": "opinions",
            "subject": "source.archive",
        },
    )
    record.facts["in_progress_cost"] = driver.report(
        "finder",
        "chain-find",
        "in_progress",
        "accepted_with_cost",
        cost=[FIRST_COST],
        lease_epoch=epoch,
    )
    record.facts["ledger_after_in_progress"] = _ledger_rows(data_dir, project)
    driver.report(
        "finder",
        "chain-find",
        "completed",
        "refused_without_evidence",
        cost=[SECOND_COST],
        lease_epoch=epoch,
    )
    record.facts["ledger_after_refusal"] = _ledger_rows(data_dir, project)
    record.facts["completion"] = driver.report(
        "finder",
        "chain-find",
        "completed",
        evidence={
            "answer": "Invented Gazette, 2026-01-11",
            "raw": "the page as fetched",
        },
        cost=[FIRST_COST, SECOND_COST, STAMPED_COST],
        lease_epoch=epoch,
    )
    record.facts["ledger_after_completion"] = _ledger_rows(data_dir, project)

    record.facts["producer_pulls_its_verify"] = driver.pull("finder", "nothing_offered")
    record.facts["same_vendor_pulls_the_verify"] = driver.pull("same-vendor")
    record.facts["checker_offer"] = driver.pull("checker")
    record.facts["verifier_context"] = driver.call(
        "get_task_context", {"task_id": "chain-verify"}, "verifier"
    )
    driver.report(
        "checker",
        "chain-verify",
        "completed",
        "accepted",
        evidence={"verdict": "supported", "checks": ["date matches"]},
    )

    driver.call(
        "create_tasks",
        {"task_description": "One card with no project named."},
        "refused",
    )
    added = driver.call(
        "create_tasks",
        {
            "task_description": "One follow-up card.",
            "project_id": project,
            "options": {
                "tasks": [
                    {
                        "id": "chain-followup",
                        "name": "Write the answer",
                        "depends_on": ["chain-verify"],
                    }
                ]
            },
        },
        "default",
    )
    record.facts["created_followup"] = added
    driver.call("get_project_status", {"project_id": project}, "default")
    record.facts["history"] = {
        kind: driver.call(
            "query_project_history",
            {
                "project_id": project,
                "query_type": kind,
                **_HISTORY_FILTERS.get(kind, {}),
            },
        )
        for kind in HISTORY_QUERY_TYPES
    }
    # The board as the history queries saw it, read straight from the file,
    # so their answers are checked against the board, not only their shape.
    record.facts["board_at_history"] = _board_rows(data_dir, project)
    for kind, reply in record.facts["history"].items():
        record.replies[("query_project_history", kind)] = reply
    driver.call("export_case", {"case_id": "c1"}, "default")
    driver.call("get_cost_summary", {"project_id": project}, "project")
    run_id = (record.facts["completion"].get("cost") or {}).get("run_id")
    driver.call("get_cost_summary", {"run_id": run_id}, "run")
    _cost_outside_a_report(driver, data_dir, record, project)

    driver.pull("finder")
    driver.report("finder", "chain-followup", "completed")
    driver.pull("finder", "drained")
    # The board has drained and the drain closed the run. A launcher reports
    # a session after it ends, so its calls arrive now and still belong there.
    record.facts["cost_after_drain"] = driver.call(
        "report_cost", {"agent_id": "finder", "cost": [AFTER_DRAIN_COST]}
    )


def _cost_outside_a_report(
    driver: _Driver, data_dir: Path, record: Record, project: str
) -> None:
    """Report calls with ``report_cost``: no card, a card, a controller.

    Runs after ``chain-find`` is done and assigned to the finder, and after
    ``chain-verify`` is done and assigned to the checker, with the run open.

    Parameters
    ----------
    driver : _Driver
        Calls the tools and files the replies.
    data_dir : Path
        The server's data directory, read for the ledger's own rows.
    record : Record
        Where the replies and facts go.
    project : str
        The chain project's id.
    """
    facts = record.facts
    facts["cost_no_card"] = driver.call(
        "report_cost", {"agent_id": "finder", "cost": [NO_CARD_COST]}, "recorded"
    )
    facts["cost_no_card_resent"] = driver.call(
        "report_cost", {"agent_id": "finder", "cost": [NO_CARD_COST]}
    )
    facts["cost_already_on_a_report"] = driver.call(
        "report_cost", {"agent_id": "finder", "cost": [FIRST_COST]}
    )
    facts["cost_on_own_card"] = driver.call(
        "report_cost",
        {"agent_id": "finder", "cost": [HELD_COST], "task_id": "chain-find"},
    )
    facts["cost_on_anothers_card"] = driver.call(
        "report_cost",
        {"agent_id": "finder", "cost": [HELD_COST], "task_id": "chain-verify"},
        "not_recorded",
    )
    facts["cost_of_a_controller"] = driver.call(
        "report_cost",
        {"agent_id": "checker", "cost": [CONTROLLER_COST], "controller": True},
    )
    facts["cost_of_a_controller_on_a_card"] = driver.call(
        "report_cost",
        {
            "agent_id": "checker",
            "cost": [CONTROLLER_COST],
            "task_id": "chain-verify",
            "controller": True,
        },
    )
    facts["cost_of_a_stranger"] = driver.call(
        "report_cost", {"agent_id": "nobody-registered", "cost": [NO_CARD_COST]}
    )
    facts["ledger_stamps"] = _ledger_stamps(data_dir, project)
    facts["cost_one_hour_and_aggregate"] = driver.call(
        "report_cost",
        {"agent_id": "finder", "cost": [ONE_HOUR_COST, TOO_MANY_ONE_HOUR_COST]},
    )


def _redo(driver: _Driver, roots: Path, record: Record) -> None:
    """The verifier sends the finished find back, until the fourth time is refused."""
    project = str(
        driver.seed(
            "redo",
            roots,
            [
                {"id": "redo-find", "name": "Find", "task_type": "find"},
                {
                    "id": "redo-verify",
                    "name": "Verify",
                    "task_type": "verify",
                    "depends_on": ["redo-find"],
                },
            ],
        )["project_id"]
    )
    driver.register("redo-finder", project, "vendor-a")
    driver.register("redo-checker", project, "vendor-b")
    driver.pull("redo-finder")
    driver.report("redo-finder", "redo-find", "completed", evidence={"answer": "wrong"})
    redos: List[Any] = []
    for attempt in range(4):
        # Contract 2.9.0 (#963): a redo releases the checker's claim on its
        # verify card, so it takes the card again before each one.
        driver.pull("redo-checker")
        case = (
            "default"
            if attempt == 0
            else ("refused_after_three" if attempt == 3 else None)
        )
        redos.append(
            driver.call(
                "request_task_redo",
                {
                    "agent_id": "redo-checker",
                    "task_id": "redo-find",
                    "reason": "the date is wrong",
                    "defect_type": "implementation_gap",
                },
                case,
            )
        )
        if attempt < 3:
            driver.pull("redo-finder")
            driver.report(
                "redo-finder",
                "redo-find",
                "completed",
                evidence={"answer": f"try {attempt + 2}"},
            )
    record.facts["redos"] = redos


def _sent_back_and_given_up(driver: _Driver, roots: Path, record: Record) -> None:
    """Every builder of the redone work gives it up once, and the checker
    sends it back while another project is open (#1216)."""
    project = str(
        driver.seed(
            "handed",
            roots,
            [
                {"id": "gu-find", "name": "Find", "task_type": "find"},
                {
                    "id": "gu-verify",
                    "name": "Verify",
                    "task_type": "verify",
                    "depends_on": ["gu-find"],
                },
            ],
        )["project_id"]
    )
    driver.register("gu-finder", project, "vendor-a")
    driver.register("gu-checker", project, "vendor-b")
    driver.pull("gu-finder")
    redos: List[Any] = []
    offers: List[Any] = []
    for attempt in range(1, 5):
        driver.report("gu-finder", "gu-find", "completed", evidence={"answer": "a"})
        driver.pull("gu-checker")
        driver.seed(
            f"meanwhile {attempt}", roots, [{"id": f"mw-{attempt}", "name": "M"}]
        )
        redos.append(
            driver.call(
                "request_task_redo",
                {
                    "agent_id": "gu-checker",
                    "task_id": "gu-find",
                    "reason": f"fault {attempt}",
                },
            )
        )
        driver.call("select_project", {"project_id": project})
        if attempt < 4:
            driver.pull("gu-finder")
            driver.call(
                "report_blocker",
                {
                    "agent_id": "gu-finder",
                    "task_id": "gu-find",
                    "blocker_description": "stuck",
                    "severity": "high",
                },
            )
            offers.append(driver.pull("gu-finder"))
    record.facts["handed_redos"] = redos
    record.facts["handed_offers"] = offers


def _redo_resets_the_check(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """Contract 2.9.0 (#963): sending work back also resets the card that checks it.

    X is a find, Y the verify that checks it, Z waits on Y. The checker holding
    Y sends X back: X and Y return to the board and Z cannot be claimed. Once X
    is redone and Y passes on its second attempt, Z can be claimed.
    """
    project = str(
        driver.seed(
            "recheck",
            roots,
            [
                {"id": "rc-x", "name": "Find", "task_type": "find"},
                {
                    "id": "rc-y",
                    "name": "Verify",
                    "task_type": "verify",
                    "depends_on": ["rc-x"],
                },
                {"id": "rc-z", "name": "Publish", "depends_on": ["rc-y"]},
            ],
        )["project_id"]
    )
    driver.register("rc-finder", project, "vendor-a")
    driver.register("rc-checker", project, "vendor-b")
    driver.register("rc-publisher", project, "vendor-c")
    driver.pull("rc-finder")
    driver.report("rc-finder", "rc-x", "completed", evidence={"answer": "wrong"})
    driver.pull("rc-checker")
    record.facts["recheck_redo"] = driver.call(
        "request_task_redo",
        {"agent_id": "rc-checker", "task_id": "rc-x", "reason": "the date is wrong"},
    )
    statuses = {r["id"]: r["status"] for r in _board_rows(data_dir, project)}
    record.facts["recheck_after_redo"] = {k: statuses.get(k) for k in ("rc-x", "rc-y")}
    # The harm #963 closes: the checker giving a verdict on the old work,
    # which would release Z while X is being redone.
    record.facts["recheck_stale_verdict"] = driver.report(
        "rc-checker",
        "rc-y",
        "completed",
        evidence={"verdict": "rejected", "checks": ["date"]},
    )
    # The finder takes X back first: X itself is open to any agent.
    record.facts["recheck_finder_retakes"] = driver.pull("rc-finder")
    record.facts["recheck_publisher_while_redone"] = driver.pull("rc-publisher")
    driver.report("rc-finder", "rc-x", "completed", evidence={"answer": "right"})
    offer = driver.pull("rc-checker")
    record.facts["recheck_checker_second_offer"] = offer
    driver.report(
        "rc-checker",
        "rc-y",
        "completed",
        evidence={"verdict": "passed", "checks": ["date"]},
    )
    record.facts["recheck_publisher_after_pass"] = driver.pull("rc-publisher")


def _decline(driver: _Driver, roots: Path) -> None:
    """The holder declines its card."""
    project = str(
        driver.seed(
            "decline",
            roots,
            [{"id": "decline-find", "name": "Find", "task_type": "find"}],
        )["project_id"]
    )
    driver.register("decliner", project, "vendor-a")
    driver.pull("decliner")
    driver.call(
        "request_task_decline",
        {
            "agent_id": "decliner",
            "task_id": "decline-find",
            "reason": "the excerpt cannot be found anywhere",
        },
        "default",
    )


def _evidence_never_comes(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """A third completion without its evidence ends the card (2.22.0, #978).

    Three cards. The first two end while their agents hold them: a ``find``,
    and a ``verify``, whose close lock the kernel holds during a report. The
    third is taken from its agent before it reports (``unassign_task`` stands
    in for a lapsed lease), so it is on offer and not that agent's to end.
    """

    def three_times(agent: str, task: str) -> List[Any]:
        return [driver.report(agent, task, "completed") for _ in range(3)]

    def project(name: str, tasks: List[Dict[str, Any]]) -> str:
        return str(driver.seed(name, roots, tasks)["project_id"])

    chain = project(
        "noproof",
        [
            {"id": "np-find", "name": "Find", "task_type": "find"},
            {"id": "np-verify", "name": "Verify", "task_type": "verify"},
            {"id": "np-publish", "name": "Publish", "depends_on": ["np-verify"]},
        ],
    )
    for agent, vendor in (("np-a", "vendor-a"), ("np-b", "vendor-b")):
        driver.register(agent, chain, vendor)
    held = {a: driver.pull(a)["task"]["id"] for a in ("np-a", "np-b")}
    record.facts["noproof_replies"] = {
        card: three_times(agent, card) for agent, card in held.items()
    }
    record.replies[("report_task_progress", "refused_for_the_last_time")] = (
        record.facts["noproof_replies"]["np-find"][-1]
    )
    record.facts["noproof_board"] = {
        row["id"]: (row["status"], row["assigned_to"])
        for row in _board_rows(data_dir, chain)
        if row["id"].startswith("np-")
    }
    record.facts["noproof_too_late"] = driver.report(
        "np-a",
        held["np-a"],
        "completed",
        evidence={"answer": "found", "verdict": "passed", "checks": []},
    )
    record.facts["noproof_next_pull"] = driver.pull("np-a")

    lapsed = project("lapsed", [{"id": "lp-find", "name": "Find", "task_type": "find"}])
    driver.register("lp-first", lapsed, "vendor-a")
    driver.register("lp-second", lapsed, "vendor-b")
    driver.pull("lp-first")
    driver.call("unassign_task", {"task_id": "lp-find", "agent_id": "lp-first"})
    record.facts["lapsed_replies"] = three_times("lp-first", "lp-find")
    record.facts["lapsed_second_pull"] = driver.pull("lp-second")


def _park(driver: _Driver, roots: Path, data_dir: Path, record: Record) -> None:
    """The holder waits for a person, twice for one problem (2.23.0, #979)."""
    project = str(
        driver.seed(
            "park",
            roots,
            [{"id": "park-verify", "name": "Verify", "task_type": "verify"}],
        )["project_id"]
    )
    driver.register("parker", project, "vendor-a")
    driver.register("bystander", project, "vendor-b")

    def park(agent: str, reason: str = "the test database does not answer") -> Any:
        return driver.call(
            "request_task_park",
            {
                "agent_id": agent,
                "task_id": "park-verify",
                "reason": reason,
                "operator_action": "start the test database",
            },
        )

    record.facts["park_unclaimed"] = park("parker")
    driver.pull("parker")
    record.facts["park_by_another"] = park("bystander")
    record.replies[("request_task_park", "default")] = park("parker")
    park("parker")
    record.facts["park_bystander_pulls"] = driver.pull("bystander")
    record.facts["park_board"] = {
        row["id"]: (row["status"], row["assigned_to"])
        for row in _board_rows(data_dir, project)
        if row["id"] == "park-verify"
    }
    record.facts["park_comments"] = _comments(data_dir, "park-verify")
    record.facts["park_then_done"] = driver.report(
        "parker",
        "park-verify",
        "completed",
        evidence={"verdict": "passed", "checks": []},
    )


def _a_hundred_percent(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """An agent reports 100 percent before it reports its evidence (#1210)."""
    project = str(
        driver.seed(
            "hundred",
            roots,
            [
                {"id": "hp-find", "name": "Find", "task_type": "find"},
                {"id": "hp-use", "name": "Use it", "depends_on": ["hp-find"]},
            ],
        )["project_id"]
    )
    driver.register("hp-a", project, "vendor-a")
    driver.register("hp-b", project, "vendor-b")
    driver.pull("hp-a")
    driver.report("hp-a", "hp-find", "in_progress", progress=100)
    record.facts["hundred_board"] = {
        row["id"]: row["status"]
        for row in _board_rows(data_dir, project)
        if row["id"].startswith("hp-")
    }
    record.facts["hundred_done"] = driver.report("hp-a", "hp-find", "done")
    record.facts["hundred_early_pull"] = driver.pull("hp-b")
    record.facts["hundred_close"] = driver.report(
        "hp-a", "hp-find", "completed", evidence={"answer": "found"}
    )
    record.facts["hundred_late_pull"] = driver.pull("hp-b")


def _another_project_opens(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """Agents hold cards of one project when the server opens another (#1216)."""
    project = str(
        driver.seed(
            "held",
            roots,
            [
                {"id": "ot-find", "name": "Find", "task_type": "find"},
                {"id": "ot-use", "name": "Use it", "depends_on": ["ot-find"]},
                {"id": "ot-park", "name": "Wait"},
                {"id": "ot-end", "name": "Give up"},
            ],
        )["project_id"]
    )
    holders: Dict[str, str] = {}
    for agent in ("ot-a", "ot-b", "ot-c"):
        driver.register(agent, project, "vendor-a")
        holders[driver.pull(agent)["task"]["id"]] = agent
    driver.seed("opened", roots, [{"id": "op-1", "name": "Something else"}])

    def call(tool: str, card: str, **arguments: str) -> Any:
        return driver.call(
            tool, {"agent_id": holders[card], "task_id": card, **arguments}
        )

    record.facts["other_context"] = driver.call(
        "get_task_context", {"task_id": "ot-find"}
    )
    record.facts["other_unproven"] = driver.report(
        holders["ot-find"], "ot-find", "completed"
    )
    paper = {
        "filename": "found.md",
        "content": "where it was",
        "artifact_type": "reference",
        "project_root": str(roots / "held"),
        "guidance": "Cite it; do not copy it.",
    }
    record.facts["other_paper"] = call("log_artifact", "ot-find", **paper)
    record.facts["other_papers_filed"] = driver.call(
        "query_project_history", {"project_id": project, "query_type": "artifacts"}
    )
    # A switch opens the other project and leaves this one's cards in memory.
    opened = driver.call("get_current_project", {})["project"]["id"]
    driver.call("select_project", {"project_id": project})
    driver.pull("ot-a")
    record.facts["other_switched"] = driver.call(
        "switch_project", {"project_id": opened}
    ).get("success")
    call("log_artifact", "ot-find", **{**paper, "filename": "later.md"})
    record.facts["other_papers_after_a_switch"] = driver.call(
        "query_project_history", {"project_id": project, "query_type": "artifacts"}
    )
    record.facts["other_papers_refused"] = [
        driver.call("log_artifact", {**paper, "agent_id": agent, "task_id": card}).get(
            "error_code"
        )
        for agent, card in (("nobody", "ot-find"), (holders["ot-find"], "op-1"))
    ]
    record.facts["other_park"] = call(
        "request_task_park", "ot-park", reason="no database", operator_action="start it"
    )
    record.facts["other_decline"] = call(
        "request_task_decline", "ot-end", reason="cannot be checked"
    )
    record.facts["other_proven"] = driver.report(
        holders["ot-find"], "ot-find", "completed", evidence={"answer": "found"}
    )
    statuses = {row["id"]: row["status"] for row in _board_rows(data_dir, project)}
    record.facts["other_board"] = {
        card: statuses[card] for card in ("ot-find", "ot-park", "ot-end")
    }
    record.facts["other_handed_on"] = _inputs(data_dir, "ot-use")
    driver.call("select_project", {"project_id": project})
    record.facts["other_paper_read"] = driver.call(
        "get_task_context", {"task_id": "ot-use"}
    )
    record.facts["other_comments"] = _comments(data_dir, "ot-park")


def _two_projects_at_once(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """Agents of two projects take turns on one server (5.1.0, #1227)."""
    projects = {
        name: str(
            driver.seed(
                f"side-{name}",
                roots,
                [
                    {"id": f"{name}-find", "name": "Find", "task_type": "find"},
                    {
                        "id": f"{name}-verify",
                        "name": "Check",
                        "task_type": "verify",
                        "depends_on": [f"{name}-find"],
                    },
                ],
            )["project_id"]
        )
        for name in ("left", "right")
    }

    # The one that was made last is open; the other's agents ask first.
    def takes_lefts_finder() -> Any:
        return driver.register("left-finder", projects["right"], "vendor-a")

    for name, project in projects.items():
        driver.register(f"{name}-finder", project, "vendor-a")
        driver.register(f"{name}-checker", project, "vendor-b")
    finds = {name: driver.pull(f"{name}-finder") for name in projects}
    record.facts["side_taken"] = takes_lefts_finder().get("error_code")
    record.facts["side_finds"] = {n: r["task"]["id"] for n, r in finds.items()}
    record.facts["side_waits"] = {
        name: driver.pull(f"{name}-checker").get("status") for name in projects
    }
    for name in projects:
        driver.report(
            f"{name}-finder",
            f"{name}-find",
            "completed",
            evidence={"answer": f"found by {name}"},
        )
    # No author is named, and the other project is the open one.
    driver.call(
        "log_artifact",
        {
            "task_id": "left-find",
            "filename": "left.md",
            "content": "where it was",
            "artifact_type": "reference",
            "project_root": str(roots / "side-left"),
        },
    )
    record.facts["side_papers"] = {
        name: [
            (paper["filename"], paper["agent_id"])
            for paper in driver.call(
                "query_project_history",
                {"project_id": project, "query_type": "artifacts"},
            )["data"]
        ]
        for name, project in projects.items()
    }
    record.facts["side_stranger"] = driver.call(
        "log_decision",
        {"agent_id": "stranger", "task_id": "left-find", "decision": "I was here"},
    )
    record.facts["side_counts"] = {
        name: driver.call("get_desired_agent_count", {"project_id": project})[
            "project"
        ]["id"]
        for name, project in {**projects, "open": ""}.items()
    }
    checks = {name: driver.pull(f"{name}-checker") for name in projects}
    record.facts["side_checks"] = {
        name: (reply["task"]["id"], reply["task"]["inputs"].get("answer"))
        for name, reply in checks.items()
    }
    driver.report(
        "left-checker",
        "left-verify",
        "completed",
        evidence={"verdict": "passed", "checks": []},
    )
    record.facts["side_end"] = {
        name: driver.pull(f"{name}-finder").get("status") for name in projects
    }
    # The left checker's work is over; the right one's holds a card.
    record.facts["side_foreign_redo"] = driver.call(
        "request_task_redo",
        {"agent_id": "right-checker", "task_id": "left-find", "reason": "not mine"},
    )
    # Left is over, so its agents' ids are free.
    record.facts["side_freed"] = takes_lefts_finder().get("success")
    # Nobody holds this card, and its project is not the open one.
    record.facts["side_context"] = driver.call(
        "get_task_context", {"task_id": "left-find"}
    ).get("success")
    record.facts["side_open"] = driver.call("get_current_project", {})["project"]["id"]
    record.facts["side_projects"] = projects
    driver.report(
        "right-checker",
        "right-verify",
        "completed",
        evidence={"verdict": "passed", "checks": []},
    )
    record.facts["side_board"] = {
        row["id"]: row["status"]
        for project in projects.values()
        for row in _board_rows(data_dir, project)
        if row["id"].endswith(("-find", "-verify"))
    }


def _commands_a_builder_names(driver: _Driver, roots: Path, record: Record) -> None:
    """A caller still sends the arguments that 3.0.0 took away (#981)."""
    project = str(
        driver.seed(
            "named",
            roots,
            [{"id": "nm-i", "name": "Integrate", "labels": ["type:integration"]}],
            declare=False,
        )["project_id"]
    )
    driver.register("nm-builder", project, "vendor-a")
    driver.pull("nm-builder")
    mark = roots / "a-command-was-run"
    record.facts["named_reply"] = driver.report(
        "nm-builder",
        "nm-i",
        "completed",
        start_command=f"touch {mark}",
        verifications=[{"signal_id": "s", "command": f"touch {mark}; exit 1"}],
    )
    record.facts["named_was_run"] = mark.exists()


def _blocker(driver: _Driver, roots: Path) -> None:
    """The holder reports an advisory blocker."""
    project = str(
        driver.seed(
            "blocker",
            roots,
            [{"id": "blocker-find", "name": "Find", "task_type": "find"}],
        )["project_id"]
    )
    driver.register("blocked", project, "vendor-a")
    driver.pull("blocked")
    driver.call(
        "report_blocker",
        {
            "agent_id": "blocked",
            "task_id": "blocker-find",
            "blocker_description": "the archive is offline",
        },
        "default",
    )


def _fence(driver: _Driver, roots: Path, record: Record) -> None:
    """A report from a superseded claim is refused (ADR-0012 D11).

    The card is claimed, released with the operator tool ``unassign_task``
    (outside the door, used here only to make a second claim), and claimed
    again. The first claim's epoch is then stale.
    """
    project = str(
        driver.seed(
            "fence", roots, [{"id": "fence-find", "name": "Find", "task_type": "find"}]
        )["project_id"]
    )
    driver.register("fencer", project, "vendor-a")
    first = driver.pull("fencer")
    driver.call("unassign_task", {"task_id": "fence-find", "agent_id": "fencer"})
    second = driver.pull("fencer")
    record.facts["fence_epochs"] = (first.get("lease_epoch"), second.get("lease_epoch"))
    record.facts["fence_stale"] = driver.report(
        "fencer",
        "fence-find",
        "completed",
        evidence={"answer": "late"},
        lease_epoch=first.get("lease_epoch"),
    )
    record.facts["fence_current"] = driver.report(
        "fencer",
        "fence-find",
        "completed",
        evidence={"answer": "current"},
        lease_epoch=second.get("lease_epoch"),
    )


def _who_may_finish(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """Only an agent that was given a card may finish it (2.12.1, #1156).

    The operator tool ``unassign_task`` stands in for a lapsed lease: the
    agent no longer holds the card and its name is off the board.
    """
    project = str(
        driver.seed(
            "finish",
            roots,
            [
                {"id": "fin-find", "name": "Find", "task_type": "find"},
                {
                    "id": "fin-verify",
                    "name": "Verify",
                    "task_type": "verify",
                    "depends_on": ["fin-find"],
                },
            ],
        )["project_id"]
    )
    driver.register("fin-author", project, "")
    driver.register("fin-checker", project, "")
    verdict = {"verdict": "supported", "checks": []}
    record.facts["finish_never_given"] = driver.report(
        "fin-checker", "fin-find", "completed", evidence={"answer": "a guess"}
    )
    driver.pull("fin-author")
    driver.call("unassign_task", {"task_id": "fin-find", "agent_id": "fin-author"})
    record.facts["finish_late_work"] = driver.report(
        "fin-author", "fin-find", "completed", evidence={"answer": "found"}
    )
    record.facts["finish_late_author_pulls"] = driver.pull("fin-author")
    record.facts["finish_own_check"] = driver.report(
        "fin-author", "fin-verify", "completed", evidence=verdict
    )
    record.facts["finish_checker_pulls"] = driver.pull("fin-checker")
    driver.call("unassign_task", {"task_id": "fin-verify", "agent_id": "fin-checker"})
    record.facts["finish_late_check"] = driver.report(
        "fin-checker", "fin-verify", "completed", evidence=verdict
    )
    record.facts["finish_closers"] = {
        row["id"]: (row["status"], row["assigned_to"])
        for row in _board_rows(data_dir, project)
        if row["id"].startswith("fin-")
    }


def _offer_order(driver: _Driver, roots: Path, record: Record) -> None:
    """One agent works a board of mixed priorities (2.15.0, #1163).

    ``routine`` is low and has a card waiting for it, which used to put it
    before every other card here. ``needed`` is low too, but an urgent card
    waits for it.
    """

    def spec(name: str, priority: str, needs: Optional[str] = None) -> Dict[str, Any]:
        card: Dict[str, Any] = {
            "id": f"order-{name}",
            "name": name.capitalize(),
            "priority": priority,
        }
        return {**card, "depends_on": [f"order-{needs}"]} if needs else card

    project = str(
        driver.seed(
            "order",
            roots,
            [
                spec("routine", "low"),
                spec("afterwards", "low", "routine"),
                spec("ordinary", "medium"),
                spec("urgent", "urgent"),
                spec("needed", "low"),
                spec("emergency", "urgent", "needed"),
            ],
            declare=False,
        )["project_id"]
    )
    driver.register("order-worker", project, "")
    offered = []
    for _ in range(6):
        card = str(driver.pull("order-worker")["task"]["id"])
        offered.append(card.removeprefix("order-"))
        driver.report("order-worker", card, "completed", evidence={"done": True})
    record.facts["offer_order"] = offered


def _undeclared(driver: _Driver, roots: Path, record: Record) -> None:
    """A find and a verify on a project that declares no types (#941).

    The kernel knows no extension's type names, so these are ordinary
    cards: no evidence gate, no self-check exclusion, no handoff.
    """
    project = str(
        driver.seed(
            "undeclared",
            roots,
            [
                {
                    "id": "plain-find",
                    "name": "Find",
                    "task_type": "find",
                    "inputs": {"query": "an invented excerpt"},
                },
                {
                    "id": "plain-verify",
                    "name": "Verify",
                    "task_type": "verify",
                    "depends_on": ["plain-find"],
                },
            ],
            declare=False,
        )["project_id"]
    )
    driver.register("plain-author", project, "vendor-c")
    driver.pull("plain-author")
    record.facts["undeclared_close_without_evidence"] = driver.report(
        "plain-author", "plain-find", "completed", evidence={"answer": "kept here"}
    )
    record.facts["undeclared_author_pulls_the_verify"] = driver.pull("plain-author")
    record.facts["undeclared_verify_close_without_evidence"] = driver.report(
        "plain-author", "plain-verify", "completed"
    )


def _castes(driver: _Driver, roots: Path, record: Record) -> None:
    """Contract 2.7.0 (#1115): a card type may declare who may take it.

    A ``heavy`` card only majors may take, a ``migrate`` card needing two
    skills, and an undeclared card. A minor with one of the two skills may
    take only the undeclared card; a major registered with odd case and
    spaces, and every skill, may take both declared cards. A declaration
    that names a single role as a string is refused before anything is
    written.
    """
    declaration = {
        "heavy": {"offered_to_roles": ["major"]},
        "migrate": {"required_skills": ["sql", "postgres"]},
    }
    seeded = driver.call(
        "create_project",
        {
            "project_name": "contract-castes",
            "description": "Contract suite, castes scenario.",
            "options": {
                "mode": "new_project",
                "provider": "sqlite",
                "project_root": str(roots / "castes"),
                "tasks": [
                    {"id": "caste-heavy", "name": "Heavy", "task_type": "heavy"},
                    {"id": "caste-migrate", "name": "Migrate", "task_type": "migrate"},
                    {"id": "caste-open", "name": "Open", "task_type": "chore"},
                ],
                "task_type_registrations": declaration,
            },
        },
    )
    project = str(seeded["project_id"])
    for agent, role, skills in (
        ("minor", "minor", ["sql"]),
        ("major", " Major", ["SQL ", "postgres", "python"]),
    ):
        driver.call(
            "register_agent",
            {
                "agent_id": agent,
                "name": agent,
                "role": role,
                "skills": skills,
                "project_id": project,
                "vendor": "vendor-a",
            },
        )
    first = driver.pull("minor")
    record.facts["minor_first_offer"] = first
    driver.report("minor", "caste-open", "completed")
    record.facts["minor_with_only_declared_cards_left"] = driver.pull("minor")
    offered = []
    for _ in range(2):
        reply = driver.pull("major")
        task_id = (reply.get("task") or {}).get("id")
        offered.append(task_id)
        if task_id:
            # A declared type closes with evidence (section 6).
            driver.report("major", task_id, "completed", evidence={"done": True})
    record.facts["major_offers"] = offered
    record.facts["role_as_a_string"] = driver.call(
        "create_project",
        {
            "project_name": "contract-castes-bad",
            "description": "Contract suite, a role given as a string.",
            "options": {
                "mode": "new_project",
                "provider": "sqlite",
                "project_root": str(roots / "castes-bad"),
                "tasks": [{"name": "Heavy", "task_type": "heavy"}],
                "task_type_registrations": {"heavy": {"offered_to_roles": "major"}},
            },
        },
    )


def _no_baseline_handoff(driver: _Driver, roots: Path, record: Record) -> None:
    """Contract 2.16.0 (#971): the kernel says nothing about where work starts.

    The project's folder is a git repository, where a kernel of contracts
    2.8.0 to 2.14.0 recorded the commit a claim started from and handed it
    on. The builder also tries to write that key itself.
    """
    root = roots / "baseline-chain"
    root.mkdir(parents=True, exist_ok=True)
    git = ["git", "-C", str(root), "-c", "user.name=contract", "-c", "user.email=c@x"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "README.md").write_text("baseline\n")
    subprocess.run([*git, "add", "README.md"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "baseline"], check=True)
    created = driver.call(
        "create_project",
        {
            "project_name": "contract-baseline-chain",
            "description": "Contract suite, baseline handoff scenario.",
            "options": {
                "mode": "new_project",
                "provider": "sqlite",
                "project_root": str(root),
                "tasks": [
                    {"id": "gb-build", "name": "Build", "task_type": "build"},
                    {
                        "id": "gb-check",
                        "name": "Check",
                        "task_type": "check",
                        "depends_on": ["gb-build"],
                    },
                ],
                "task_type_registrations": {
                    "build": {
                        "evidence_schema": {"type": "object", "required": ["done"]}
                    },
                    "check": {"verifies_task_type": "build"},
                },
            },
        },
    )
    project = str(created["project_id"])
    driver.register("git-builder", project, "vendor-a")
    driver.register("git-checker", project, "vendor-b")
    offer = driver.pull("git-builder")
    driver.report(
        "git-builder",
        "gb-build",
        "completed",
        evidence={"done": "built", "baseline_commit.gb-build": "a" * 40},
        lease_epoch=offer.get("lease_epoch"),
    )
    record.facts["baseline_checker_offer"] = driver.pull("git-checker")


def _generated_ids(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """A generated id never takes an id already on the board (#942).

    ``Upstream`` is on the board as ``seed-1-foo``, the id a later batch's
    first card named ``Foo`` would be generated with. ``Bar`` in that
    batch depends on ``Upstream``; the edge must stay on ``Upstream``
    (Codex P2, second pass on PR #1041).
    """
    project = str(
        driver.seed(
            "generated-ids",
            roots,
            [{"id": "seed-1-foo", "name": "Upstream"}],
            declare=False,
        )["project_id"]
    )
    driver.call(
        "create_tasks",
        {
            "task_description": "A card and its dependent.",
            "project_id": project,
            "options": {
                "tasks": [
                    {"name": "Foo"},
                    {"name": "Bar", "depends_on": ["Upstream"]},
                ]
            },
        },
        "default",
    )
    record.facts["generated_id_edges"] = _edges_by_name(data_dir, project)


def _a_card_that_starts_done(
    driver: _Driver, roots: Path, data_dir: Path, record: Record
) -> None:
    """Section 4 (3.2.0, #989): where a card comes from, and one that is done."""
    note = {
        "id": "sd-note",
        "name": "What this project is",
        "task_type": "note",
        "source_type": "planner_note",
        "source_context": {"written_by": "a planner"},
        "status": "done",
    }
    work = {"id": "sd-work", "name": "The work", "depends_on": ["sd-note"]}
    project = str(driver.seed("starts-done", roots, [note, work])["project_id"])
    record.facts["starts_done_cards"] = _sources(data_dir, project)
    driver.register("sd-agent", project, "vendor-a")
    offered = driver.pull("sd-agent").get("task") or {}
    record.facts["starts_done_offers"] = [offered.get("id")]
    record.facts["type_of_an_untyped_card"] = offered.get("task_type")

    def refused(**card: Any) -> Any:
        options = {"tasks": [{"id": "sd-no", "name": "No", **card}]}
        return driver.call(
            "create_tasks",
            {
                "task_description": "A card that is refused.",
                "project_id": project,
                "options": options,
            },
        )

    record.facts["starts_done_refusals"] = {
        "declared type": refused(status="done", task_type="find"),
        "approve": refused(status="done", task_type="approve"),
        "no type": refused(status="done"),
        "unfinished work": refused(
            status="done", task_type="note", depends_on=["sd-work"]
        ),
        "another status": refused(status="in_progress"),
        "the kernel's key": refused(source_context={"evidence": {"answer": "x"}}),
        "files": refused(source_context={"declared_files": 5}),
    }
    record.facts["starts_done_cards_after"] = _sources(data_dir, project)


def _descriptions(driver: _Driver, roots: Path, data_dir: Path, record: Record) -> None:
    """Somebody describes the work and lists no cards (5.0.0, #992)."""
    seeded = driver.seed("described", roots, [{"name": "A card"}])
    project = str(seeded["project_id"])
    before = _board_rows(data_dir, project)
    record.facts["described"] = [
        driver.call(
            "create_project",
            {
                "description": "A tool",
                "project_name": "described too",
                "options": {"project_root": str(roots / "described-too")},
            },
        ),
        driver.call(
            "create_tasks", {"task_description": "Search", "project_id": project}
        ),
    ]
    record.facts["described_changed"] = _board_rows(data_dir, project) != before


def _around_the_board(driver: _Driver, data_dir: Path, record: Record) -> None:
    """Connectivity, registering an existing board, and a refused status read."""
    record.facts["ping"] = driver.call("ping", {"echo": "contract"}, "default")
    driver.call(
        "add_project",
        {
            "name": "contract-existing",
            "provider": "sqlite",
            "config": {
                "project_id": "contract-existing-board",
                "db_path": str(data_dir / "existing.db"),
            },
            "make_active": False,
        },
        "default",
    )
    # The same board again, named by a path relative to the data directory:
    # the kernel resolves it where the SQLite board itself would (#942,
    # Codex P2 on #1041), so this is the board already registered.
    driver.call(
        "add_project",
        {
            "name": "contract-existing",
            "provider": "sqlite",
            "config": {
                "project_id": "contract-existing-board",
                "db_path": "existing.db",
            },
            "make_active": False,
        },
        "relative",
    )
    driver.call("get_project_status", {"project_id": "no-such-project"}, "refused")


def _board_rows(data_dir: Path, project: str) -> List[Dict[str, Any]]:
    """A project's cards, read straight from the board file."""
    with sqlite3.connect(f"file:{data_dir / 'kanban.db'}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT id, status, assigned_to FROM tasks WHERE project_id = ?",
            (project,),
        ).fetchall()
    return [{"id": r[0], "status": r[1], "assigned_to": r[2]} for r in rows]


def _sources(data_dir: Path, project: str) -> Dict[str, Tuple[str, str, Any]]:
    """Each card's status and where it comes from, read from the board file."""
    with sqlite3.connect(f"file:{data_dir / 'kanban.db'}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT id, status, source_type, source_context FROM tasks "
            "WHERE project_id = ?",
            (project,),
        ).fetchall()
    return {r[0]: (r[1], r[2], json.loads(r[3] or "{}")) for r in rows}


def _inputs(data_dir: Path, card: str) -> Dict[str, Any]:
    """What a card is given to work with, read straight from the board file."""
    with sqlite3.connect(f"file:{data_dir / 'kanban.db'}?mode=ro", uri=True) as conn:
        row = conn.execute("SELECT inputs FROM tasks WHERE id = ?", (card,)).fetchone()
    given: Dict[str, Any] = json.loads(row[0] or "{}")
    return given


def _comments(data_dir: Path, card: str) -> List[str]:
    """A card's comments, oldest first, read straight from the board file."""
    with sqlite3.connect(f"file:{data_dir / 'kanban.db'}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT content FROM comments WHERE task_id = ? ORDER BY rowid", (card,)
        ).fetchall()
    return [str(row[0]) for row in rows]


def _edges_by_name(data_dir: Path, project: str) -> Dict[str, List[str]]:
    """A project's dependency edges by card name, read from the board file."""
    with sqlite3.connect(f"file:{data_dir / 'kanban.db'}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT t.name, u.name FROM task_dependencies d "
            "JOIN tasks t ON t.id = d.task_id "
            "JOIN tasks u ON u.id = d.depends_on_id "
            "WHERE t.project_id = ?",
            (project,),
        ).fetchall()
    edges: Dict[str, List[str]] = {}
    for name, upstream in rows:
        edges.setdefault(name, []).append(upstream)
    return edges


def _ledger_stamps(data_dir: Path, project: str) -> Dict[str, Dict[str, Any]]:
    """Read what the kernel stamped on each cost row, keyed by input tokens.

    Every call the scenario reports has a distinct ``input_tokens``, which
    names the row without depending on how the ledger derives its own ids.
    """
    with sqlite3.connect(f"file:{data_dir / 'costs.db'}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT input_tokens, agent_id, agent_role, task_id, attribution,"
            " reported_by, run_id FROM token_events WHERE project_id = ?",
            (project,),
        ).fetchall()
    return {
        str(tokens): {
            "agent_id": agent,
            "agent_role": role,
            "task_id": task,
            "attribution": attribution,
            "reported_by": reported_by,
            "run_id": run,
        }
        for tokens, agent, role, task, attribution, reported_by, run in rows
    }


def _ledger_rows(data_dir: Path, project: str) -> int:
    """Count a project's cost rows, read straight from the ledger file."""
    with sqlite3.connect(data_dir / "costs.db") as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM token_events WHERE project_id = ?", (project,)
            ).fetchone()[0]
        )
