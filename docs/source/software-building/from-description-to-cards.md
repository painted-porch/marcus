# From a description to cards

This page follows a description through the code that turns it into cards, in the order the stages run.

This code is the **decomposer**.
It still runs inside the Marcus server, and is leaving for marcus-software in [#932](https://github.com/painted-porch/marcus/issues/932), with the main move in [#992](https://github.com/painted-porch/marcus/issues/992).
A seeded board, one whose caller sends the exact cards, skips stages 3 to 7 and stage 9 below.

## The whole path

| Stage | Where |
| --- | --- |
| 1. Check the call and open a new board | `create_project` in `src/marcus_mcp/tools/nlp.py` |
| 2. Choose a strategy and run it | `process_natural_language` in `src/integrations/nlp_tools.py` |
| 3. Read the description | `_analyze_prd_deeply` in `src/ai/advanced/prd/advanced_parser.py` |
| 4. Turn it into cards, by feature or by contract | `parse_prd_to_tasks` in `src/ai/advanced/prd/advanced_parser.py`, or `decompose_by_contract` in `src/ai/advanced/prd/advanced_parser.py` |
| 5. Fill gaps in coverage | `run_augmenter_chain` in `src/marcus_mcp/coordinator/graph_augmentation.py` |
| 6. Add ordering rules, then the integration and README cards | `_augment_tasks` in `src/integrations/nlp_tools.py` |
| 7. Repair the graph | `validate_and_fix` in `src/core/task_graph_validator.py` |
| 8. Write the cards | `create_tasks_on_board` in `src/integrations/nlp_base.py` |
| 9. Split large cards | `_decompose_and_add_subtasks` in `src/integrations/nlp_base.py` |
| 10. Design documents and starting files, in the background | `_run_design_phase` in `src/integrations/nlp_tools.py` |

`create_project_from_description` in `src/integrations/nlp_tools.py` calls stages 2 to 10, and a server runs only one `create_project` at a time.

## 2. Choose a strategy

`resolve_decomposer` in `src/config/decomposer_config.py` reads the option, then `MARCUS_DECOMPOSER`, then uses `feature_based`.

Both strategies ask the model once whether several cards need something shared before they start.
`_synthesize_shared_foundation` in `src/integrations/nlp_tools.py` returns those cards chained one after another, because they tend to write the same files.
Every other builder's card then waits for all of them.

## 3. Read the description

`_analyze_prd_deeply` asks for features, quality requirements and technical constraints as structured data.
Features with the same id, or nearly the same name, are reduced to one by `_deduplicate_functional_requirements` in `src/ai/advanced/prd/advanced_parser.py`.

A second call lists **user outcomes**, the things a user must be able to do.
`extract_user_outcomes` in `src/ai/advanced/prd/outcome_extractor.py` makes it, and stage 5 depends on it.
Outcomes are on by default; `MARCUS_OUTCOME_COVERAGE=false` turns them off.

## 4a. By feature

| Step | Where |
| --- | --- |
| Drop features past the project size's limit | `_filter_requirements_by_size` in `src/ai/advanced/prd/advanced_parser.py` |
| Group features into areas, called domains | `_discover_domains` in `src/ai/advanced/prd/advanced_parser.py` |
| Make one design card per domain | `_create_bundled_design_tasks` in `src/ai/advanced/prd/advanced_parser.py` |
| Decide the cards for a feature | `_select_task_pattern` in `src/ai/advanced/prd/advanced_parser.py` |
| Add quality and setup cards | `_create_nfr_tasks` in `src/ai/advanced/prd/advanced_parser.py`, and `_create_infrastructure_tasks` in `src/ai/advanced/prd/advanced_parser.py` |
| Leave out cards the deployment setting rules out | `_should_skip_task` in `src/ai/advanced/prd/advanced_parser.py` |
| Write each card's text, all at once | `_create_detailed_tasks` in `src/ai/advanced/prd/advanced_parser.py` |

The filter drops nothing when `_detect_prompt_specificity` in `src/ai/advanced/prd/advanced_parser.py` finds that the author listed the features.
Otherwise it keeps every feature a user outcome needs and fills the remaining places in order.

A feature becomes one "Implement" card.
The behaviours to test are written on that card as `completion_criteria`, so there is no separate test card.
If one card's text cannot be written, that card is dropped with an error in the log and the project goes on without it.

**Dependencies between these cards come from two rules, not from a model.**
`HybridDependencyInferer` in `src/intelligence/dependency_inferer_hybrid.py` can ask a model about unclear pairs, but the decomposer builds it with no model attached, so only its name patterns run.
It is also skipped above 200 cards or after 20 seconds.
Then `_add_prd_specific_dependencies` in `src/ai/advanced/prd/advanced_parser.py` makes each feature's card wait for its own domain's design card.

## 4b. By contract

`_try_contract_first_decomposition` in `src/integrations/nlp_tools.py` runs these in order.

1. Group the features into domains, as above.
2. Write the interface documents for each domain with `_generate_contracts_by_domain` in `src/integrations/nlp_tools.py`.
3. Compare field types across the documents with `check_contract_cross_file_consistency` in `src/integrations/contract_validation.py`.
4. Ask for one card per contract with `decompose_by_contract`, which drops extra cards for a domain that already has one.
5. Add a finished design card per domain, so the board shows where the documents came from.
6. Add a card that wires the parts together with `build_composition_task` in `src/integrations/composition_synthesis.py`, when there are two or more contract cards.

Any failure sends stage 2 back to the feature path, from the start.
This path does not run the dependency inferer; its cards wait on foundation cards and on what stage 6 adds.

## 5. Fill gaps in coverage

Two checks run in a fixed order, and each sees what the one before it added.

| Check | What it does with a gap | Where |
| --- | --- | --- |
| Outcomes | Adds the missing behaviour to an existing card as a criterion. It makes a new card only when the best match is not a builder's card. | `OutcomeCoverageAugmenter` in `src/marcus_mcp/coordinator/outcome_coverage_augmenter.py` |
| Description | Adds one "Implement" card for each feature in the text that no card covers. | `SpecCoverageAugmenter` in `src/marcus_mcp/coordinator/spec_coverage_augmenter.py` |

The first check also writes the visible sign of success, and known ways the behaviour tends to break, into each card's `acceptance_criteria`.
A model error makes them do less, or nothing, with only a log line, because they must never stop a project from being created.
To add a check of your own, write a class with an `augment` method and register it in `_build_augmenter_chain` in `src/ai/advanced/prd/advanced_parser.py`.

## 6. Add ordering rules and closing cards

Each card's kind is guessed from words in its name, description and labels by `EnhancedTaskClassifier` in `src/integrations/enhanced_task_classifier.py`.
No model is involved, so renaming a card can change what it waits for.

| Step | Where |
| --- | --- |
| Order the kinds inside one feature: design, setup, build, test, integration, documentation, deployment | `PhaseDependencyEnforcer` in `src/core/phase_dependency_enforcer.py` |
| Make building wait for design, testing for building, and deployment for both | `SafetyChecker` in `src/integrations/nlp_task_utils.py` |
| Add the integration card, which waits for all the others so far | `enhance_project_with_integration` in `src/integrations/integration_verification.py` |
| Add the README card and make every README card wait for the rest | `enhance_project_with_documentation` in `src/integrations/documentation_tasks.py` |

`should_add_integration_task` in `src/integrations/integration_verification.py` looks for skip words in the description.
`should_add_documentation` in `src/integrations/adaptive_documentation.py` looks for them in the project name.

If `verification_cards` is on, `add_verification_cards` in `src/integrations/verification_cards.py` runs next.
It gives each card a type, adds a check after every card a builder works on, and makes everything that waited on a builder's card wait on its check too.
The check commands come from the caller of `create_project`; no model writes them.
This one step also applies to a seeded board that asks for it.

## 7 and 8. Repair and write

`TaskGraphValidator` in `src/core/task_graph_validator.py` fixes rather than refuses.
It removes a dependency on a card that does not exist, breaks a cycle by removing an edge, and gives a closing card with no dependencies some to wait for.
Each repair is only a log line, so a dependency you expected and cannot find may have been removed here.
`create_tasks_on_board` then writes the cards and replaces the planner's ids with the board's.
If the board refuses one card, the others are still written, except on a seeded board or one with verification cards, where the whole call fails.
The "About" card is added last, already finished.

## 9. Split large cards

`should_decompose` in `src/marcus_mcp/coordinator/decomposer.py` decides from the project's `complexity`, the estimated time and the wording of the card.
`decompose_task` in `src/marcus_mcp/coordinator/decomposer.py` asks a model for the pieces, for all chosen cards at once.
A failed split leaves the card whole.
The pieces, called subtasks, are kept by `SubtaskManager` in `src/marcus_mcp/coordinator/subtask_manager.py`, not as cards on the board.
Links between subtasks of different cards are added later, when the server refreshes the project, by `wire_cross_parent_dependencies` in `src/marcus_mcp/coordinator/dependency_wiring.py`.
Design, documentation, deployment and typed verification cards are never split.
Splitting leaves the kernel with [#990](https://github.com/painted-porch/marcus/issues/990) and [#992](https://github.com/painted-porch/marcus/issues/992); the store of subtasks stays.

## 10. Finish the design cards

`_run_design_phase` starts as the call returns.
It writes four documents and a list of decisions per domain, records them so agents find them in their context, and only then marks the design cards done.
The contract path wrote its documents in stage 4b, so it goes straight to recording them.
If writing fails, or no document could be recorded, a design card that was still open stays open, and so everything waiting on it stays blocked on purpose.
Last, `_generate_project_scaffold` in `src/integrations/nlp_tools.py` writes shared settings files and a one-line placeholder per builder's card, and commits everything in the project folder.

## What to change where

| You want to change | Start in |
| --- | --- |
| How many cards a feature becomes | `_select_task_pattern` in `src/ai/advanced/prd/advanced_parser.py` |
| When a card is split | `should_decompose` in `src/marcus_mcp/coordinator/decomposer.py` |
| What the integration card asks for | `IntegrationTaskGenerator` in `src/integrations/integration_verification.py` |

Some code in these files has no caller, including `_enhance_task_with_ai` in `src/ai/advanced/prd/advanced_parser.py` and `TaskCompletenessValidator` in `src/ai/validation/task_completeness_validator.py`.
Search for a caller before you change a function to alter behaviour.
