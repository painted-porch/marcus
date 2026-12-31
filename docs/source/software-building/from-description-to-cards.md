# From a description to cards

This page follows a description through the code that turns it into cards, in the order the stages run.

This code is the **planner**; older texts call it the decomposer.
It is a program of its own in [marcus-software](https://github.com/painted-porch/marcus-software), and every path below that starts with `marcus_software/` is in that repository.
The Marcus server knows nothing of it: it gets a list of cards, as from any program (stage 9).

## The whole path

| Stage | Where |
| --- | --- |
| 1. Read the command and the settings | `marcus_software/planner/__main__.py` and `marcus_software/planner/settings.py` |
| 2. Choose a strategy and run it | `process_natural_language` in `marcus_software/planner/nlp_tools.py` |
| 3. Read the description | `_analyze_prd_deeply` in `marcus_software/planner/advanced_parser.py` |
| 4. Turn it into cards, by feature or by contract | `parse_prd_to_tasks` in `marcus_software/planner/advanced_parser.py`, or `decompose_by_contract` in `marcus_software/planner/advanced_parser.py` |
| 5. Fill gaps in coverage | `run_augmenter_chain` in `marcus_software/planner/graph_augmentation.py` |
| 6. Add ordering rules, then the integration and README cards | `_augment_tasks` in `marcus_software/planner/nlp_tools.py` |
| 7. Repair the graph | `validate_and_fix` in `marcus_software/planner/task_graph_validator.py` |
| 8. Write the design documents and the starting files | `_finish_designs` in `marcus_software/planner/nlp_tools.py` |
| 9. Send the cards, then file the designs and the cost | `seed_specs_of` in `marcus_software/planner/planned_cards.py`, then `make_project` in `marcus_software/planner/on_the_board.py` |

`plan` in `marcus_software/planner/nlp_tools.py` calls stages 2 to 8 and answers with a list of cards.
Only `on_the_board.py` talks to Marcus.

## 2. Choose a strategy

`resolve_decomposer` in `marcus_software/planner/decomposer_config.py` reads the option, then `MARCUS_DECOMPOSER`, then uses `feature_based`.

Both strategies ask the model once whether several cards need something shared before they start.
`_synthesize_shared_foundation` in `marcus_software/planner/nlp_tools.py` returns those cards chained one after another, because they tend to write the same files.
Every other builder's card then waits for all of them.

## 3. Read the description

`_analyze_prd_deeply` asks for features, quality requirements and technical constraints as structured data.
Features with the same id, or nearly the same name, are reduced to one by `_deduplicate_functional_requirements` in `marcus_software/planner/advanced_parser.py`.

A second call lists **user outcomes**, the things a user must be able to do.
`extract_user_outcomes` in `marcus_software/planner/outcome_extractor.py` makes it, and stage 5 depends on it.
Outcomes are on by default; `MARCUS_OUTCOME_COVERAGE=false` turns them off.

## 4a. By feature

| Step | Where |
| --- | --- |
| Drop features past the project size's limit | `_filter_requirements_by_size` in `marcus_software/planner/advanced_parser.py` |
| Group features into areas, called domains | `_discover_domains` in `marcus_software/planner/advanced_parser.py` |
| Make one design card per domain | `_create_bundled_design_tasks` in `marcus_software/planner/advanced_parser.py` |
| Decide the cards for a feature | `_select_task_pattern` in `marcus_software/planner/advanced_parser.py` |
| Add quality and setup cards | `_create_nfr_tasks` in `marcus_software/planner/advanced_parser.py`, and `_create_infrastructure_tasks` in `marcus_software/planner/advanced_parser.py` |
| Leave out cards the deployment setting rules out | `_should_skip_task` in `marcus_software/planner/advanced_parser.py` |
| Write each card's text, all at once | `_create_detailed_tasks` in `marcus_software/planner/advanced_parser.py` |

The filter drops nothing when `_detect_prompt_specificity` in `marcus_software/planner/advanced_parser.py` finds that the author listed the features.
Otherwise it keeps every feature a user outcome needs and fills the remaining places in order.

A feature becomes one "Implement" card.
The behaviours to test are written on that card as `completion_criteria`, so there is no separate test card.
If one card's text cannot be written, that card is dropped with an error in the log and the project goes on without it.

**Dependencies between these cards come from two rules, not from a model.**
`HybridDependencyInferer` in `marcus_software/planner/dependency_inferer_hybrid.py` goes by patterns in the cards' names.
It is skipped above 200 cards or after 20 seconds.
Then `_add_prd_specific_dependencies` in `marcus_software/planner/advanced_parser.py` makes each feature's card wait for its own domain's design card.

## 4b. By contract

`_try_contract_first_decomposition` in `marcus_software/planner/nlp_tools.py` runs these in order.

1. Group the features into domains, as above.
2. Write the interface documents for each domain with `_generate_contracts_by_domain` in `marcus_software/planner/nlp_tools.py`.
3. Compare field types across the documents with `check_contract_cross_file_consistency` in `marcus_software/planner/contract_validation.py`.
4. Ask for one card per contract with `decompose_by_contract`, which drops extra cards for a domain that already has one.
5. Add a finished design card per domain, so the board shows where the documents came from.
6. Add a card that wires the parts together with `build_composition_task` in `marcus_software/planner/composition_synthesis.py`, when there are two or more contract cards.

Any failure sends stage 2 back to the feature path, from the start.
This path does not run the dependency inferer; its cards wait on foundation cards and on what stage 6 adds.

## 5. Fill gaps in coverage

Two checks run in a fixed order, and each sees what the one before it added.

| Check | What it does with a gap | Where |
| --- | --- | --- |
| Outcomes | Adds the missing behaviour to an existing card as a criterion. It makes a new card only when the best match is not a builder's card. | `OutcomeCoverageAugmenter` in `marcus_software/planner/outcome_coverage_augmenter.py` |
| Description | Adds one "Implement" card for each feature in the text that no card covers. | `SpecCoverageAugmenter` in `marcus_software/planner/spec_coverage_augmenter.py` |

The first check also writes the visible sign of success, and known ways the behaviour tends to break, into each card's `acceptance_criteria`.
A model error makes them do less, or nothing, with only a log line, because they must never stop a project from being created.
To add a check of your own, write a class with an `augment` method and register it in `_build_augmenter_chain` in `marcus_software/planner/advanced_parser.py`.

## 6. Add ordering rules and closing cards

Each card's kind is guessed from words in its name, description and labels by `EnhancedTaskClassifier` in `marcus_software/planner/enhanced_task_classifier.py`.
No model is involved, so renaming a card can change what it waits for.

| Step | Where |
| --- | --- |
| Order the kinds inside one feature: design, setup, build, test, integration, documentation, deployment | `PhaseDependencyEnforcer` in `marcus_software/planner/phase_dependency_enforcer.py` |
| Make building wait for design, testing for building, and deployment for both | `SafetyChecker` in `marcus_software/planner/nlp_task_utils.py` |
| Add the integration card, which waits for all the others so far | `enhance_project_with_integration` in `marcus_software/planner/integration_verification.py` |
| Add the README card and make every README card wait for the rest | `enhance_project_with_documentation` in `marcus_software/planner/documentation_tasks.py` |

`should_add_integration_task` in `marcus_software/planner/integration_verification.py` looks for skip words in the description.
`should_add_documentation` in `marcus_software/planner/adaptive_documentation.py` looks for them in the project name.

## 7. Repair the graph

`TaskGraphValidator` in `marcus_software/planner/task_graph_validator.py` fixes rather than refuses.
It removes a dependency on a card that does not exist, breaks a cycle by removing an edge, and gives a closing card with no dependencies some to wait for.
Each repair is only a log line, so a dependency you expected and cannot find may have been removed here.

## 8. Finish the design cards

**A card is complete when it appears on the board, and the planner never edits one.**
So its own work comes first.

`_finish_designs` in `marcus_software/planner/nlp_tools.py` writes four documents and a list of decisions per domain; the contract path wrote them in stage 4b.
If a design cannot be written, the command fails and no card is written.
Then `_generate_project_scaffold` in `marcus_software/planner/nlp_tools.py` writes shared settings files and a one-line placeholder per builder's card, and commits what the planner wrote.
It goes through `marcus_software/planner/folder.py`, which writes nothing outside the project folder and replaces no file that is there.
Each builder's card names its file.
If this part fails, the project goes on without the files.

## 9. Send the cards

`seed_specs_of` in `marcus_software/planner/planned_cards.py` turns the cards into a list of seed specs, the list every program sends as `options.tasks`.
`make_project` in `marcus_software/planner/on_the_board.py` sends it with `create_project`.
A finished design has the type `design-record`, which no project declares, so it starts done and gets no check.

The kernel does the rest, as for anybody's cards.
If `verification_cards` is on, `add_verification_cards` in `src/integrations/verification_cards.py` gives each card a type, adds a check after every card a builder works on, and makes everything that waited on a builder's card wait on its check too.
The check commands come from the caller; no model writes them.
`write_cards` in `src/integrations/card_writer.py` then writes the cards, all of them or none: if the board refuses one, the whole call fails.
The "About" card is added last, already finished.

The planner then registers as the agent `planner-<project id>`.
It files each document with `log_artifact` and each decision with `log_decision`, so that agents find them in their context, and reports what the model cost with `report_cost`.

## Adding work by describing it

`--add-to` with a project's id runs stages 2 to 8 as well, and `add_to_project` in `marcus_software/planner/on_the_board.py` sends the cards with `create_tasks`.
They join that project's board, get its checks if its other cards have them, and there is no second "About" card.
The designs go in the project's own folder.
No starting files are written.

## What to change where

| You want to change | Start in |
| --- | --- |
| How many cards a feature becomes | `_select_task_pattern` in `marcus_software/planner/advanced_parser.py` |
| What the integration card asks for | `IntegrationTaskGenerator` in `marcus_software/planner/integration_verification.py` |
