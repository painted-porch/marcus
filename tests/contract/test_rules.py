"""
Contract tests: the rules of sections 4 to 7 of the kernel contract.

``docs/architecture/kernel-contract.md`` promises extensions more than reply
shapes: a seed spec is validated whole (section 4), a task-type declaration
is validated before anything is written (section 5), the kernel enforces the
evidence gate, the handoff, offer-time eligibility, dependencies, fencing and
the redo budget on cards (sections 3 and 6), and cost reported on a progress
report lands in the ledger with a receipt (section 7). Each test checks one
of those promises against what the scenario's real server did.
"""

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict

from src.marcus_mcp.kernel_contract import KERNEL_CONTRACT_VERSION
from tests.contract.scenario import (
    CONTROLLER_COST,
    FIRST_COST,
    HELD_COST,
    NO_CARD_COST,
    Record,
)


def _no_task(reply: Dict[str, Any]) -> bool:
    """Whether a ``request_next_task`` reply offered nothing."""
    return reply.get("success") is False and not reply.get("task")


class TestTheKernelPlansNothing:
    """Section 3 (5.0.0, #992): cards come from whoever seeds the board."""

    def test_the_server_says_which_contract_it_implements(self, record: Record) -> None:
        """So a program can stop before it spends anything on an older one."""
        assert record.facts["ping"]["contract_version"] == KERNEL_CONTRACT_VERSION

    def test_a_description_without_cards_is_refused(self, record: Record) -> None:
        """Both tools name the program that makes cards of it, for this server."""
        replies = record.facts["described"]

        assert [reply["error_code"] for reply in replies] == ["cards_required"] * 2
        assert all("marcus_software.planner" in reply["command"] for reply in replies)
        assert record.facts["described_changed"] is False


class TestSeedSpec:
    """Section 4: the kernel puts a card on the board exactly as written."""

    def test_a_card_says_when_it_is_done_and_when_it_is_right(
        self, record: Record
    ) -> None:
        """Both lists reach the agent as they were written (3.1.0, #988)."""
        card = record.facts["finder_offer"]["task"]

        assert (card["completion_criteria"], card["acceptance_criteria"]) == (
            ["the source is named"],
            ["a page is given", "the year is given"],
        )

    def test_where_a_card_comes_from_stays_on_it(self, record: Record) -> None:
        """The caller's word and record are kept; without one it is ``seeded``."""
        _, word, context = record.facts["starts_done_cards"]["sd-note"]

        assert (word, context["written_by"]) == ("planner_note", "a planner")
        assert record.facts["starts_done_cards"]["sd-work"][1] == "seeded"

    def test_a_card_can_start_done_and_hold_nobody_up(self, record: Record) -> None:
        """No agent is offered it, and what depends on it can start (3.2.0)."""
        cards = record.facts["starts_done_cards"]

        assert (cards["sd-note"][0], record.facts["starts_done_offers"]) == (
            "done",
            ["sd-work"],
        )

    def test_a_card_that_names_no_type_is_a_plain_card(self, record: Record) -> None:
        """The kernel puts no software word on it (4.0.0, #1057)."""
        assert record.facts["type_of_an_untyped_card"] == "task"

    def test_starting_done_is_no_way_around_the_rules(self, record: Record) -> None:
        """Each is refused with the reason, and nothing is written (3.2.0)."""
        reasons = {
            "declared type": "closes with evidence",
            "approve": "only a person closes",
            "no type": "say which one it is",
            "unfinished work": "which is not done",
            "another status": "must be one of todo, done",
            "the kernel's key": "may not carry evidence",
            "files": "declared_files must be a list",
        }
        replies = record.facts["starts_done_refusals"]

        assert {
            why: (replies[why]["error_code"], words in replies[why]["error"])
            for why, words in reasons.items()
        } == {why: ("tasks_invalid", True) for why in reasons}
        assert "sd-no" not in record.facts["starts_done_cards_after"]

    def test_an_unknown_key_is_refused_by_name(self, record: Record) -> None:
        """Any key the seed spec does not define is refused, and named."""
        reply = record.facts["unknown_key"]

        assert reply["success"] is False and "colour" in reply["error"]

    def test_a_cycle_is_refused_naming_its_path(self, record: Record) -> None:
        """A dependency cycle is refused, naming the path."""
        reply = record.facts["cycle"]

        assert reply["success"] is False and "A -> B -> A" in reply["error"]

    def test_every_seeded_card_is_created_plus_the_about_card(
        self, record: Record
    ) -> None:
        """``tasks_created`` is the number of seed specs plus one."""
        created = record.facts["chain_created"]

        assert created["tasks_created"] == 3 and {"chain-find", "chain-verify"} <= set(
            created["task_ids"]
        )

    def test_a_dependency_on_a_board_card_stays_on_that_card(
        self, record: Record
    ) -> None:
        """A generated id never takes a board card's id and steals its edges.

        ``Upstream`` holds the id ``Foo`` would be generated with; ``Bar``
        depends on ``Upstream`` and must still depend on it, not on ``Foo``.
        """
        assert record.facts["generated_id_edges"] == {"Bar": ["Upstream"]}


class TestTaskTypeDeclaration:
    """Section 5: a declaration is validated before anything is written."""

    def test_injected_checks_without_checks_injectable_are_refused(
        self, record: Record
    ) -> None:
        """``injected_checks`` are allowed only when ``checks_injectable`` is true."""
        reply = record.facts["bad_declaration"]

        assert reply["success"] is False and "checks_injectable" in reply["error"]


class TestVerificationCardsOption:
    """Section 3, ``create_project`` (2.10.0, 2.12.0): the option at the door."""

    def test_the_option_on_a_seeded_board_adds_a_check(self, record: Record) -> None:
        """2.12.0 (#1150): the seeded card, its verify card and the About card."""
        reply = record.facts["verification_cards_seeded"]

        assert (reply.get("success"), reply.get("tasks_created")) == (True, 3)

    def test_no_command_still_gets_a_check(self, record: Record) -> None:
        """2.13.0 (#969): an empty list is an answer, and the check is written."""
        reply = record.facts["verification_cards_no_commands"]

        assert (reply.get("success"), reply.get("tasks_created")) == (True, 3)

    def test_code_without_checks_comes_with_a_warning(self, record: Record) -> None:
        """2.20.0 (#976): whoever creates the project hears it in the reply."""
        warned = record.facts["code_without_checks"]
        checked = record.facts["verification_cards_seeded"]

        assert (len(warned["warnings"]), "warnings" in checked) == (1, False)

    def test_a_malformed_option_is_refused(self, record: Record) -> None:
        """``true`` alone names no commands for the verify cards to run."""
        reply = record.facts["verification_cards_malformed"]

        assert (
            reply.get("error_code"),
            "commands" in reply.get("error", ""),
        ) == ("verification_cards_invalid", True)


class TestEvidenceGate:
    """Section 6: at close, a declared type must carry its required evidence."""

    def test_a_completion_without_evidence_names_the_missing_fields(
        self, record: Record
    ) -> None:
        """The refusal names every missing required field."""
        reply = record.replies[("report_task_progress", "refused_without_evidence")]

        assert reply["missing_fields"] == ["answer"]

    def test_the_card_stays_with_the_agent_and_closes_with_evidence(
        self, record: Record
    ) -> None:
        """A refused close leaves the card claimable by its holder's next report."""
        assert record.facts["completion"]["success"] is True


class TestEvidenceThatNeverComes:
    """Section 6 (2.22.0, #978): the third refusal declines the holder's card."""

    def test_the_third_refusal_ends_the_card_and_not_the_second(
        self, record: Record
    ) -> None:
        """A check ends as a builder's card does; its report must not hang."""
        ended = {
            card: [bool(reply.get("terminal")) for reply in replies]
            for card, replies in record.facts["noproof_replies"].items()
        }

        assert ended == {
            "np-find": [False, False, True],
            "np-verify": [False, False, True],
        }

    def test_the_card_is_declined_and_nobodys(self, record: Record) -> None:
        """The board says so, and the card waiting for the check still waits."""
        assert record.facts["noproof_board"] == {
            "np-find": ("declined", None),
            "np-verify": ("declined", None),
            "np-publish": ("todo", None),
        }

    def test_evidence_after_the_end_does_not_reopen_it(self, record: Record) -> None:
        """The agent was told the card was over, and it is."""
        reply = record.facts["noproof_too_late"]

        assert (reply["success"], reply["status"]) == (False, "task_declined")

    def test_the_agent_holds_nothing_and_may_ask_again(self, record: Record) -> None:
        """The board is out of work, which only a free agent is told."""
        drain = record.facts["noproof_next_pull"]["drain"]

        assert (drain["drained"], drain["tasks_in_flight"]) == (True, 0)

    def test_an_agent_without_the_card_cannot_end_it(self, record: Record) -> None:
        """Three reports from the agent that lost it leave it on offer."""
        ended = [bool(r.get("terminal")) for r in record.facts["lapsed_replies"]]
        offered = (record.facts["lapsed_second_pull"].get("task") or {}).get("id")

        assert (ended, offered) == ([False] * 3, "lp-find")


class TestWaitingForAPerson:
    """Section 3 (2.23.0, #979): an agent parks the card it cannot work on."""

    def test_only_the_holder_may_park_a_card(self, record: Record) -> None:
        """Not before it is claimed, and not by somebody else."""
        assert (
            record.facts["park_unclaimed"].get("error"),
            record.facts["park_by_another"].get("error"),
        ) == ("task_not_held", "not_task_holder")

    def test_the_card_stays_with_its_agent(self, record: Record) -> None:
        """Nobody else is offered it, and the board has not run out of work."""
        offer = record.facts["park_bystander_pulls"]

        assert (record.facts["park_board"], _no_task(offer), offer["drain"]) == (
            {"park-verify": ("in_progress", "parker")},
            True,
            {**offer["drain"], "drained": False, "tasks_in_flight": 1},
        )

    def test_the_claim_outlasts_the_wait(self, record: Record) -> None:
        """An agent that asks again on time finds its card still held."""
        reply = record.replies[("request_task_park", "default")]
        held = datetime.fromisoformat(reply["held_until"]) - datetime.now(timezone.utc)

        assert held.total_seconds() > reply["retry_after_seconds"]

    def test_the_card_tells_a_person_once_what_to_do(self, record: Record) -> None:
        """Parked twice for one reason: one comment, with both sentences."""
        comments = record.facts["park_comments"]

        assert (
            len(comments),
            "the test database does not answer" in comments[0],
            "start the test database" in comments[0],
        ) == (1, True, True)

    def test_the_agent_finishes_as_usual_afterwards(self, record: Record) -> None:
        """Parking leaves nothing behind that a completion trips over."""
        assert record.facts["park_then_done"]["success"] is True


class TestAHundredPercent:
    """Section 6 (3.0.1, #1210): only ``completed`` closes a card."""

    def test_the_card_stays_open_and_the_next_one_waits(self, record: Record) -> None:
        """Nobody has shown the work yet."""
        assert (
            record.facts["hundred_board"],
            _no_task(record.facts["hundred_early_pull"]),
        ) == ({"hp-find": "in_progress", "hp-use": "todo"}, True)

    def test_a_word_that_is_no_status_is_refused(self, record: Record) -> None:
        """``done`` closed the card and was never asked for evidence."""
        reply = record.facts["hundred_done"]

        assert (reply["success"], reply["error"], "completed" in reply["message"]) == (
            False,
            "invalid_status",
            True,
        )

    def test_the_report_that_follows_closes_it_with_its_evidence(
        self, record: Record
    ) -> None:
        """It was refused as already complete, and its evidence was lost."""
        offered = record.facts["hundred_late_pull"]["task"]

        assert (record.facts["hundred_close"]["success"], offered["id"]) == (
            True,
            "hp-use",
        )


class TestSentBackWorkChangesHands:
    """Section 3 (3.0.2, #1216): the reason and the count stay with the card."""

    def test_the_limit_of_three_holds(self, record: Record) -> None:
        """It started over each time a builder gave the card up."""
        redos = record.facts["handed_redos"]

        assert (
            [r.get("redo_count") for r in redos],
            redos[-1].get("error"),
        ) == ([1, 2, 3, 3], "max_redo_count_exceeded")

    def test_the_next_builder_is_told_what_is_wrong(self, record: Record) -> None:
        """Not only why the one before gave up."""
        told = [
            (offer["task"]["id"], f"fault {n}" in json.dumps(offer))
            for n, offer in enumerate(record.facts["handed_offers"], start=1)
        ]

        assert told == [("gu-find", True)] * 3


class TestAnotherProjectOpens:
    """Section 6 (3.0.2, #1216): a held card is found in its own project."""

    def test_the_card_still_needs_its_evidence(self, record: Record) -> None:
        """It closed without any while another project was open."""
        reply = record.facts["other_unproven"]

        assert (reply["success"], reply.get("status")) == (False, "evidence_rejected")

    def test_its_agents_can_still_park_decline_and_close(self, record: Record) -> None:
        """Both tools said that the card does not exist."""
        assert (
            record.facts["other_park"].get("status"),
            record.facts["other_decline"].get("status"),
            record.facts["other_proven"].get("success"),
            record.facts["other_board"],
            len(record.facts["other_comments"]),
        ) == (
            "parked",
            "declined",
            True,
            {"ot-find": "done", "ot-park": "in_progress", "ot-end": "declined"},
            1,
        )

    def test_its_agent_can_still_read_what_the_card_says(self, record: Record) -> None:
        """The context tool names no agent; the claim names the project."""
        assert record.facts["other_context"].get("success") is True

    def test_the_evidence_reaches_the_card_behind_it(self, record: Record) -> None:
        """The cards that wait are the held card's neighbors, not the open board's."""
        assert record.facts["other_handed_on"].get("answer") == "found"

    def test_an_artifact_is_filed_under_its_authors_project(
        self, record: Record
    ) -> None:
        """It went to the open project, by nobody (4.3.0, #992)."""
        (filed,) = record.facts["other_papers_filed"]["data"]

        assert (filed["filename"], filed["task_id"]) == ("found.md", "ot-find")
        assert filed["agent_id"] in ("ot-a", "ot-b", "ot-c")

    def test_an_artifact_is_filed_there_after_a_switch_too(
        self, record: Record
    ) -> None:
        """The switch leaves the cards of the project before it in memory."""
        filed = record.facts["other_papers_after_a_switch"]["data"]

        assert record.facts["other_switched"] is True
        assert sorted(paper["filename"] for paper in filed) == ["found.md", "later.md"]

    def test_its_guidance_reaches_the_card_behind(self, record: Record) -> None:
        """In the author's words."""
        papers = record.facts["other_paper_read"]["context"]["artifacts"]

        assert {paper["usage_guidance"] for paper in papers} == {
            "Cite it; do not copy it."
        }

    def test_an_artifact_for_no_card_of_the_agent_is_refused(
        self, record: Record
    ) -> None:
        """An unknown agent, and a card of another project."""
        assert record.facts["other_papers_refused"] == [
            "agent_not_registered",
            "task_not_found",
        ]


class TestTwoProjectsAtOnce:
    """Section 6 (5.1.0, #1227): an agent works in its own project, open or not."""

    def test_each_agent_is_offered_its_own_projects_cards(self, record: Record) -> None:
        """Only the open project's agents were offered any."""
        assert record.facts["side_finds"] == {
            "left": "left-find",
            "right": "right-find",
        }

    def test_each_check_gets_the_evidence_of_its_own_project(
        self, record: Record
    ) -> None:
        """Two projects with the same plan do not mix."""
        assert record.facts["side_checks"] == {
            "left": ("left-verify", "found by left"),
            "right": ("right-verify", "found by right"),
        }

    def test_a_project_that_is_over_sends_only_its_own_agents_home(
        self, record: Record
    ) -> None:
        """Left is done; right still has a check in progress."""
        assert (record.facts["side_waits"], record.facts["side_end"]) == (
            {"left": None, "right": None},
            {"left": "BOARD_DRAINED", "right": None},
        )

    def test_every_card_of_both_projects_is_done(self, record: Record) -> None:
        """And the calls of the agents opened no project."""
        assert set(record.facts["side_board"].values()) == {"done"}
        assert len(record.facts["side_board"]) == 4
        assert record.facts["side_open"] == record.facts["side_projects"]["right"]

    def test_a_document_without_an_author_goes_to_its_cards_project(
        self, record: Record
    ) -> None:
        """It went to the open project, by nobody (5.2.0, #1169)."""
        assert record.facts["side_papers"] == {
            "left": [("left.md", "left-finder")],
            "right": [],
        }

    def test_an_agent_nobody_knows_decides_nothing(self, record: Record) -> None:
        """The reply said that it was kept (5.2.0, #1169)."""
        reply = record.facts["side_stranger"]

        assert (reply["success"], reply["error_code"]) == (
            False,
            "agent_not_registered",
        )

    def test_an_agents_id_stays_with_its_project_while_it_is_used(
        self, record: Record
    ) -> None:
        """The second took it away without a word (5.3.0, #1227)."""
        assert (record.facts["side_taken"], record.facts["side_freed"]) == (
            "agent_id_in_use",
            True,
        )

    def test_a_count_says_which_project_it_is_of(self, record: Record) -> None:
        """The named one, and without a name the open one (5.2.0, #1227)."""
        projects = record.facts["side_projects"]

        assert record.facts["side_counts"] == {**projects, "open": projects["right"]}

    def test_an_agent_cannot_send_back_another_projects_work(
        self, record: Record
    ) -> None:
        """It holds a card, which was all that was asked of it."""
        assert record.facts["side_foreign_redo"]["success"] is False
        assert record.facts["side_board"]["left-find"] == "done"

    def test_a_card_nobody_holds_is_found_in_its_project(self, record: Record) -> None:
        """``get_task_context`` names no agent, and a done card has no claim."""
        assert record.facts["side_context"] is True


class TestTheKernelRunsNothing:
    """Section 3 (3.0.0, #981): a builder's command is a verifier's to run."""

    def test_a_command_in_a_report_is_dropped_and_not_run(self, record: Record) -> None:
        """An older caller is not refused, and the server starts no process."""
        assert (
            record.facts["named_reply"]["success"],
            record.facts["named_was_run"],
        ) == (True, False)


class TestHandoff:
    """Section 6: closing evidence reaches every dependent card's inputs."""

    def test_the_dependent_receives_evidence_and_upstream_inputs_without_raw(
        self, record: Record
    ) -> None:
        """Evidence and the upstream card's inputs arrive; ``raw`` never does."""
        inputs = record.facts["checker_offer"]["task"]["inputs"]

        assert inputs == {
            "query": "an invented excerpt",
            "answer": "Invented Gazette, 2026-01-11",
            "seeded": "kept",
        }


class TestUndeclaredTypes:
    """Section 5: a type the project does not declare is an ordinary card (#941)."""

    def test_an_undeclared_find_closes_without_its_evidence_being_checked(
        self, record: Record
    ) -> None:
        """No evidence gate: the kernel knows no ``find`` of its own."""
        assert record.facts["undeclared_close_without_evidence"]["success"] is True

    def test_the_author_is_offered_the_undeclared_verify_of_its_own_work(
        self, record: Record
    ) -> None:
        """No self-check exclusion: nothing declares that verify checks find."""
        offer = record.facts["undeclared_author_pulls_the_verify"]

        assert offer["task"]["id"] == "plain-verify"

    def test_an_undeclared_cards_evidence_is_not_handed_off(
        self, record: Record
    ) -> None:
        """Only a declared type's evidence reaches its dependents' inputs."""
        offer = record.facts["undeclared_author_pulls_the_verify"]

        assert "answer" not in (offer["task"].get("inputs") or {})

    def test_an_undeclared_verify_closes_with_no_evidence(self, record: Record) -> None:
        """No evidence gate on the verify either."""
        reply = record.facts["undeclared_verify_close_without_evidence"]

        assert reply["success"] is True


class TestEligibilityAndDependencies:
    """Section 6: who may be offered a card, and when."""

    def test_a_card_waits_for_its_dependencies(self, record: Record) -> None:
        """The verify is not offered while the find it depends on is open."""
        assert _no_task(record.facts["verify_before_find_done"])

    def test_the_producer_is_never_offered_the_check_of_its_own_work(
        self, record: Record
    ) -> None:
        """K12: the agent that closed the find never gets its verify."""
        assert _no_task(record.facts["producer_pulls_its_verify"])

    def test_no_agent_of_the_producers_vendor_is_offered_the_check(
        self, record: Record
    ) -> None:
        """K12: nor does any agent registered with the producer's vendor."""
        assert _no_task(record.facts["same_vendor_pulls_the_verify"])

    def test_an_agent_of_another_vendor_is_offered_the_check(
        self, record: Record
    ) -> None:
        """The verify goes to the agent the rule allows."""
        assert record.facts["checker_offer"]["task"]["id"] == "chain-verify"


class TestRolesAndSkills:
    """Sections 5 and 6, 2.7.0: a card type may declare who may take it."""

    def test_a_minor_is_offered_only_the_undeclared_card(self, record: Record) -> None:
        """Neither the majors' card nor the card needing a skill it lacks."""
        assert record.facts["minor_first_offer"]["task"]["id"] == "caste-open"

    def test_with_only_declared_cards_left_the_minor_hears_no_task(
        self, record: Record
    ) -> None:
        """The refusal looks like an empty board."""
        assert _no_task(record.facts["minor_with_only_declared_cards_left"])

    def test_a_major_with_every_skill_is_offered_both(self, record: Record) -> None:
        """Case and surrounding spaces are ignored on role and skills."""
        assert sorted(record.facts["major_offers"]) == ["caste-heavy", "caste-migrate"]

    def test_a_role_given_as_a_string_is_refused(self, record: Record) -> None:
        """The declaration must name roles as a list."""
        reply = record.facts["role_as_a_string"]

        assert reply["success"] is False and "offered_to_roles" in json.dumps(reply)


class TestNoBaselineHandoff:
    """Section 6, 2.16.0: where work starts is the extension's to find (#971)."""

    def test_the_checker_receives_the_evidence_and_no_baseline(
        self, record: Record
    ) -> None:
        """Neither one of the kernel's nor one the builder wrote for itself."""
        inputs = record.facts["baseline_checker_offer"]["task"]["inputs"]

        assert (
            inputs.get("done"),
            [key for key in inputs if key.startswith("baseline_commit.")],
        ) == ("built", [])


class TestTheVerifiersView:
    """Sections 3 and 6: a verifier sees what the handoff wrote, and no more."""

    def test_a_declared_verifiers_context_is_its_inputs_alone(
        self, record: Record
    ) -> None:
        """``get_task_context`` on a verify card carries only its own inputs."""
        context = record.facts["verifier_context"]["context"]

        assert context == {
            "is_subtask": False,
            "task_type": "verify",
            "inputs": record.facts["checker_offer"]["task"]["inputs"],
        }

    def test_the_offer_shows_nothing_the_checked_agent_said(
        self, record: Record
    ) -> None:
        """2.18.0 (#1162): the reply that hands out the card keeps the rule too.

        The finder logged three decisions, an opinion and ``notes.md`` on the
        card this verify card checks.
        """
        offer = json.dumps(record.facts["checker_offer"])
        said = ("page 12", "second edition", "archive copy", "primary source")

        assert [text for text in (*said, "notes.md") if text in offer] == []

    def test_the_case_answer_is_the_answer_a_card_reported(
        self, record: Record
    ) -> None:
        """``export_case`` reads ``answer`` from the evidence, whatever the type."""
        bundle = record.replies[("export_case", "default")]

        assert bundle["summary"]["answer"] == "Invented Gazette, 2026-01-11"


class TestFencing:
    """Section 6: a report from a superseded claim is refused (ADR-0012 D11)."""

    def test_each_claim_carries_a_real_and_rising_epoch(self, record: Record) -> None:
        """Epoch 0 means "no epoch" and is never fenced; a claim needs a real one."""
        first, second = record.facts["fence_epochs"]

        assert (first >= 1, second > first) == (True, True), (
            f"claims carried epochs {first} and {second}: the server holds no "
            "leases, so no report can be fenced and no card is recovered"
        )

    def test_a_completion_from_the_superseded_claim_is_refused(
        self, record: Record
    ) -> None:
        """The older claim's completion does not close the card."""
        assert record.facts["fence_stale"]["success"] is False

    def test_the_current_claims_completion_is_accepted(self, record: Record) -> None:
        """The newer claim closes the card."""
        assert record.facts["fence_current"]["success"] is True


class TestWhoMayFinish:
    """Section 6, 2.12.1: only an agent that was given a card may finish it."""

    def test_an_agent_never_given_the_card_is_refused(self, record: Record) -> None:
        """Naming an unheld card by its id does not finish it."""
        assert record.facts["finish_never_given"]["status"] == "never_claimed"

    def test_an_author_cannot_finish_the_check_of_its_own_work(
        self, record: Record
    ) -> None:
        """The offer refused it the check; the close refuses it too."""
        assert record.facts["finish_own_check"]["success"] is False

    def test_an_agent_whose_claim_ended_may_still_finish(self, record: Record) -> None:
        """Work and check are both accepted late from the agents given them."""
        assert (
            record.facts["finish_late_work"]["success"],
            record.facts["finish_late_check"]["success"],
        ) == (True, True)

    def test_an_author_that_finished_late_is_not_offered_the_check(
        self, record: Record
    ) -> None:
        """The board still knows whose work it was; the checker is offered it."""
        assert (
            _no_task(record.facts["finish_late_author_pulls"]),
            record.facts["finish_checker_pulls"]["task"]["id"],
        ) == (True, "fin-verify")

    def test_the_board_names_who_closed_each_card(self, record: Record) -> None:
        """A late completion puts the closer's name back on the card."""
        assert record.facts["finish_closers"] == {
            "fin-find": ("done", "fin-author"),
            "fin-verify": ("done", "fin-checker"),
        }


class TestWhichCardIsOfferedFirst:
    """Section 6, 2.15.0: priority decides, and what waits for a card counts."""

    def test_the_board_is_worked_most_urgent_first(self, record: Record) -> None:
        """``needed`` counts as urgent, and goes first because a card waits for it."""
        assert record.facts["offer_order"] == [
            "needed",
            "urgent",
            "emergency",
            "ordinary",
            "routine",
            "afterwards",
        ]


class TestRedoBudget:
    """Section 3: a card can be sent back at most three times."""

    def test_three_redos_are_accepted_and_counted(self, record: Record) -> None:
        """Each accepted redo counts up from one."""
        counts = [reply.get("redo_count") for reply in record.facts["redos"][:3]]

        assert counts == [1, 2, 3]

    def test_a_redo_quotes_the_attempt_and_names_no_place(self, record: Record) -> None:
        """2.17.0 (#972): what the agent reported, and nothing about git."""
        infos = [reply["recovery_info"] for reply in record.facts["redos"][:3]]

        assert [info["previous_evidence"] for info in infos] == [
            {"answer": "wrong"},
            {"answer": "try 2"},
            {"answer": "try 3"},
        ]
        assert not any(
            word in json.dumps(info) for info in infos for word in ("git ", "marcus/")
        )

    def test_the_fourth_redo_is_refused(self, record: Record) -> None:
        """The fourth request names the exceeded budget."""
        assert record.facts["redos"][3]["error"] == "max_redo_count_exceeded"


class TestRedoResetsTheCheck:
    """Sections 3 and 6, 2.9.0: sending work back resets the card that checks it."""

    def test_the_redone_card_and_its_check_are_back_on_the_board(
        self, record: Record
    ) -> None:
        """X and Y are both to do; the reply names Y."""
        assert (
            record.facts["recheck_after_redo"],
            record.facts["recheck_redo"]["verifiers_reset"],
        ) == ({"rc-x": "todo", "rc-y": "todo"}, ["rc-y"])

    def test_the_checker_cannot_close_its_check_on_the_old_work(
        self, record: Record
    ) -> None:
        """Its claim was released, so a close is refused, and Y stays to do."""
        assert record.facts["recheck_stale_verdict"]["success"] is False

    def test_the_card_waiting_on_the_check_cannot_be_claimed(
        self, record: Record
    ) -> None:
        """With X taken back to be redone, Z waits: Y is no longer done."""
        assert (
            record.facts["recheck_finder_retakes"]["task"]["id"],
            _no_task(record.facts["recheck_publisher_while_redone"]),
        ) == ("rc-x", True)

    def test_the_checker_takes_its_card_again(self, record: Record) -> None:
        """The redo released the checker's claim; it is offered Y again."""
        assert record.facts["recheck_checker_second_offer"]["task"]["id"] == "rc-y"

    def test_once_the_check_passes_the_waiting_card_is_offered(
        self, record: Record
    ) -> None:
        """Z is claimable after Y passes on its second attempt."""
        assert record.facts["recheck_publisher_after_pass"]["task"]["id"] == "rc-z"


class TestSubjects:
    """Section 3: subjects are normalised the same way everywhere."""

    def test_an_opinion_subject_is_a_lowercase_dotted_slug(
        self, record: Record
    ) -> None:
        """Only a-z, 0-9 and the dot survive, and it is at most 80 characters."""
        subject = record.replies[("give_opinion", "default")]["subject"]

        assert re.fullmatch(r"[a-z0-9.]{1,80}", subject) and subject == "source.archive"

    def test_every_write_is_filed_under_the_writers_project(
        self, record: Record
    ) -> None:
        """K6: the opinion's project is the agent's registration."""
        reply = record.replies[("give_opinion", "default")]

        assert reply["project_id"] == record.facts["chain_project"]


class TestCost:
    """Section 7: cost on task completion."""

    def test_an_in_progress_report_records_its_cost_at_once(
        self, record: Record
    ) -> None:
        """The ledger holds the row while the card is still open."""
        receipt = record.facts["in_progress_cost"]["cost"]

        assert (receipt["accepted"], record.facts["ledger_after_in_progress"]) == (1, 1)

    def test_a_refused_report_records_no_cost(self, record: Record) -> None:
        """A refused report's records do not reach the ledger."""
        assert record.facts["ledger_after_refusal"] == 1

    def test_a_resend_is_not_counted_twice_and_a_stamping_record_is_refused(
        self, record: Record
    ) -> None:
        """Dedup on ``seq``; a record that sets a stamped field is refused alone."""
        receipt = record.facts["completion"]["cost"]

        assert (
            receipt["accepted"],
            receipt["already_present"],
            [r["index"] for r in receipt["rejected"]],
            record.facts["ledger_after_completion"],
        ) == (1, 1, [2], 2)

    def test_marcus_prices_the_rows_itself(self, record: Record) -> None:
        """The worker's ``usd`` never overrides Marcus's own price."""
        totals = record.replies[("get_cost_summary", "project")]["totals"]

        assert (totals["events"], totals["total_tokens"], totals["total_cost_usd"]) == (
            2,
            3542,
            0.005262,
        )

    def test_reported_rows_carry_their_testimony_into_the_case(
        self, record: Record
    ) -> None:
        """``basis``, ``reported_by`` and ``reported_usd`` travel to ``export_case``."""
        costs = record.replies[("export_case", "default")]["costs"]
        first = next(
            c for c in costs if c["input_tokens"] == FIRST_COST["input_tokens"]
        )

        assert (first["basis"], first["reported_by"], first["reported_usd"]) == (
            "attested",
            "agent",
            FIRST_COST["usd"],
        )


class TestCostOutsideAProgressReport:
    """Section 7: ``report_cost`` takes calls that have no progress report."""

    def test_one_hour_writes_and_a_sessions_totals_are_accepted(
        self, record: Record
    ) -> None:
        """2.6.0: both fields are taken; more one-hour writes than writes is not."""
        receipt = record.facts["cost_one_hour_and_aggregate"]["cost"]

        assert (
            receipt["accepted"],
            [r["index"] for r in receipt["rejected"]],
            "cache_creation_1h_tokens" in receipt["rejected"][0]["reason"],
        ) == (1, [1], True)

    def test_a_call_with_no_card_is_recorded_between_tasks(
        self, record: Record
    ) -> None:
        """The kernel stamps the agent, no card and ``between_tasks``."""
        receipt = record.facts["cost_no_card"]["cost"]
        row = record.facts["ledger_stamps"][str(NO_CARD_COST["input_tokens"])]

        assert (receipt["accepted"], row["agent_id"], row["task_id"]) == (
            1,
            "finder",
            None,
        )
        assert row["attribution"] == "between_tasks"

    def test_a_resent_call_is_counted_once(self, record: Record) -> None:
        """Dedup on run, agent and ``seq``."""
        receipt = record.facts["cost_no_card_resent"]["cost"]

        assert (receipt["accepted"], receipt["already_present"]) == (0, 1)

    def test_a_call_already_sent_on_a_progress_report_is_counted_once(
        self, record: Record
    ) -> None:
        """Both ways in share one duplicate rule."""
        receipt = record.facts["cost_already_on_a_report"]["cost"]

        assert (receipt["accepted"], receipt["already_present"]) == (0, 1)

    def test_a_call_on_the_agents_own_finished_card_is_held(
        self, record: Record
    ) -> None:
        """A finished card keeps its assignee, so a late report is accepted."""
        row = record.facts["ledger_stamps"][str(HELD_COST["input_tokens"])]

        assert record.facts["cost_on_own_card"]["success"] is True
        assert (row["task_id"], row["attribution"]) == ("chain-find", "held")

    def test_another_agents_card_records_nothing(self, record: Record) -> None:
        """A worker cannot charge its calls to someone else's card."""
        reply = record.facts["cost_on_anothers_card"]

        assert (reply["success"], reply["cost"]["recorded"]) == (False, False)
        assert "chain-verify" in reply["error"]

    def test_a_controllers_call_is_a_planners_and_never_a_cards(
        self, record: Record
    ) -> None:
        """``controller`` rows carry the planner role and no card."""
        row = record.facts["ledger_stamps"][str(CONTROLLER_COST["input_tokens"])]

        assert (
            row["attribution"],
            row["agent_role"],
            row["task_id"],
            row["reported_by"],
        ) == ("controller", "planner", None, "controller")

    def test_a_controller_naming_a_card_records_nothing(self, record: Record) -> None:
        """A planner's spend is never a card's."""
        reply = record.facts["cost_of_a_controller_on_a_card"]

        assert (reply["success"], reply["cost"]["recorded"]) == (False, False)

    def test_an_unregistered_agent_records_nothing(self, record: Record) -> None:
        """There is no project to attribute the spend to."""
        reply = record.facts["cost_of_a_stranger"]

        assert (reply["success"], reply["cost"]["recorded"]) == (False, False)

    def test_a_report_after_the_board_drains_lands_in_the_run_that_closed(
        self, record: Record
    ) -> None:
        """The most recent run, not ``unassigned``."""
        receipt = record.facts["cost_after_drain"]["cost"]

        assert receipt["recorded"] is True
        assert receipt["run_id"] == record.facts["completion"]["cost"]["run_id"]


class TestRegisteringAnExistingBoard:
    """Section 3: ``add_project`` registers a board under the caller's name."""

    def test_the_name_and_tags_given_are_the_ones_registered(
        self, record: Record
    ) -> None:
        """The project comes back with the name and tags the call gave."""
        project = record.replies[("add_project", "default")]["project"]

        assert (project["name"], project["tags"]) == ("contract-existing", [])

    def test_a_relative_db_path_names_the_file_in_the_data_directory(
        self, record: Record
    ) -> None:
        """``db_path`` relative to the data directory names the same board.

        The board was registered by its absolute path; registering it again
        as ``existing.db`` is the same file, so nothing changes and the reply
        is that project. Resolved against the server's working directory
        instead, it was a different file, refused as a different board.
        """
        reply = record.replies[("add_project", "relative")]

        assert (reply["success"], reply["project"]["id"]) == (
            True,
            "contract-existing-board",
        )


class TestHistoryAgreesWithTheBoard:
    """Section 3: ``summary``, ``tasks`` and ``agent_history`` answer from the board.

    Each is checked against the chain project's cards as the board file held
    them when the queries ran (issue #1024).
    """

    def test_summary_counts_every_card_and_the_done_ones(self, record: Record) -> None:
        """``total_tasks`` and ``completed_tasks`` are the board's."""
        board = record.facts["board_at_history"]
        summary = record.facts["history"]["summary"]["data"]

        assert (summary["total_tasks"], summary["completed_tasks"]) == (
            len(board),
            sum(card["status"] == "done" for card in board),
        )

    def test_tasks_with_status_done_lists_the_done_cards(self, record: Record) -> None:
        """``status`` takes the board's own status words."""
        board = record.facts["board_at_history"]
        listed = record.facts["history"]["tasks"]["data"]

        assert sorted(task["task_id"] for task in listed) == sorted(
            card["id"] for card in board if card["status"] == "done"
        )

    def test_agent_history_finds_an_agent_registered_to_the_project(
        self, record: Record
    ) -> None:
        """``finder`` is found, with the done cards assigned to it."""
        board = record.facts["board_at_history"]
        reply = record.facts["history"]["agent_history"]

        assert (reply["success"], reply["data"]["tasks_completed"]) == (
            True,
            sum(
                card["status"] == "done" and card["assigned_to"] == "finder"
                for card in board
            ),
        )


class TestProgressMarkerReason:
    """Section 3: a progress report's reason is kept with its marker (#1109)."""

    def test_the_reason_sent_with_a_report_is_the_markers_why(
        self, record: Record
    ) -> None:
        """The why sent on report_task_progress is the why the board stores."""
        reply = record.facts["marker_on_board"]
        rows = [
            row
            for entry in reply.get("data") or []
            for row in entry.get("opinions") or []
        ]

        marker = [row for row in rows if row.get("what") == "It is in the archive."]

        assert [row.get("why") for row in marker] == ["The archive's index lists it."]


class TestDecisionReason:
    """Section 3: a decision's reason is kept whole (#1111)."""

    def _decisions(self, record: Record) -> Dict[str, str]:
        reply = record.facts["decisions_on_board"]
        rows = reply.get("data") or []
        return {str(row.get("what")): str(row.get("why")) for row in rows}

    def test_a_period_in_or_before_the_reason_does_not_cut_it(
        self, record: Record
    ) -> None:
        """The sentence is split at because, not at a period."""
        decisions = self._decisions(record)

        assert (
            decisions.get("Status: the index is open. I chose page 12")
            == "it cites 1.37 per km"
        )

    def test_an_explicit_why_is_stored_whole(self, record: Record) -> None:
        """A why sent with the decision is stored as given."""
        decisions = self._decisions(record)

        assert decisions.get("I chose the second edition.") == (
            "It corrects the table. The first edition misprints it."
        )

    def test_an_explicit_why_still_stores_the_impact_sentence_as_impact(
        self, record: Record
    ) -> None:
        """With why, a closing 'This affects ...' sentence is the impact (2.5.1)."""
        rows = record.facts["decisions_on_board"].get("data") or []
        impacts = {str(row.get("what")): str(row.get("impact")) for row in rows}

        assert impacts.get("I chose the archive copy.") == (
            "This affects the citation step"
        )
