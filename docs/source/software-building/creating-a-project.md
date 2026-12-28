# Create a project from a description

You describe a product, and Marcus writes the cards that coding agents will build it from.
This page says what to send, which options change the result, what lands on the board, and what to do when it fails.

It assumes the server is running and has a key for an AI model provider; the [quickstart](../getting-started/quickstart.md) covers both.
If you already know the exact cards you want, send them yourself with [`options.tasks`](../build-with-marcus/first-board.md), which makes no model call while creating the board.

## What you send

`create_project` is a tool of the Marcus server, so an agent connected to the server makes the call for you.
A launched run makes the same call from its `config.yaml`; the template is `dev-tools/experiments/templates/config.yaml.template`.

```json
{
  "project_name": "TeamTasks",
  "description": "A task board for a small team, in Python with FastAPI and plain JavaScript.\n- Create, edit and delete tasks\n- Assign a task to a person\n- Filter tasks by person",
  "options": {
    "project_root": "/Users/you/projects/teamtasks/implementation",
    "complexity": "standard"
  }
}
```

The description does most of the work.
Two habits make it better:

- **List the features.** Three or more list lines, or a phrase such as `features:`, tell Marcus you chose the features, and it then drops none of them to fit the project size.
- **Name the technology in the description.** The `tech_stack` option does not reach the decomposer's prompts.

## The options that matter

| Option | Default | What it does |
| --- | --- | --- |
| `project_root` | none, required | The absolute path of the folder agents build in. Marcus creates it if it is missing. |
| `complexity` | `"standard"` | How much is planned: `"prototype"`, `"standard"` or `"enterprise"`. |
| `deployment` | `"none"` | Which deployment work is planned: `"none"`, `"internal"` or `"production"`. |
| `decomposer` | `"feature_based"` | How the work is divided. The next section compares the two choices. |
| `provider` | the server's setting, normally `"sqlite"` | The board. SQLite is the only supported one. |
| `objective` | none | One statement of what is being built and why, recorded for every agent to read. |
| `verification_cards` | off | Adds a check after each builder's card. The agent that takes the checks, the verifier, also puts the work on `main`. Turn it on only when one is running; a launched run does both for you. |
| `project_info_path` | none | A file where Marcus writes the project's ids and the suggested number of agents. |

`complexity` changes the plan in these ways:

| | `prototype` | `standard` | `enterprise` |
| --- | --- | --- | --- |
| Most features kept, when you did not list them | 5 | 15 | 30 |
| Quality requirements, such as speed or security, that get a card | none | up to 2 | all |
| Setup and deployment cards | none | if `deployment` is not `"none"` | if `deployment` is not `"none"` |
| Cards split into subtasks | never | when a card looks large | every "Implement" card, and others that look large |

The limits on features are soft: a feature that serves something you asked for is kept even past the limit.
Choosing `"enterprise"` does not turn on `deployment`; set both.

`team_size`, `tech_stack`, `deadline` and `tags` are accepted but do not change the cards.
`team_size` is still checked, so a value outside 1 to 20 is refused.
The tool's own help text lists a `mode` option with a choice that finds existing projects, but the server never reads it, and `create_project` always creates a new one.

## Choose how the work is divided

| | `feature_based` | `contract_first` |
| --- | --- | --- |
| Each builder's card is | one feature | one side of an agreed interface |
| Written before the call returns | the cards | the interface documents, then the cards |
| Fits | features that mostly live in their own files | parts that must fit together closely, such as a game or a dashboard |
| Cost to start | less | more, because the documents are written while you wait |

Set it with `options.decomposer`, or for the whole server with the environment variable `MARCUS_DECOMPOSER`.
The option wins over the variable, and an unknown name falls back to `feature_based` with a warning in the log.

`contract_first` also falls back to `feature_based` when it cannot produce usable documents, or when two documents give the same field different types.
The reply's `actual_decomposer` says which one really ran, so read it when you asked for `contract_first`.

## What appears on the board

| Card | When it is there |
| --- | --- |
| `About: <project name>` | Always. It is finished from the start, holds your description and the card list, and is counted in `tasks_created`. |
| Design cards | One for each area of the product. Marcus does these itself, so no agent is offered one. |
| Shared foundation cards | When the model finds something several cards need first, such as common settings. They run one at a time. |
| `Implement ...` | The builders' cards. Tests are part of each one; there are no separate test cards. |
| `Compose ... entry point` | With `contract_first`, when there are two or more builders' cards from contracts. It wires the parts together. |
| `Integration verification for ...` | Usually. It waits for the builders' cards, then an agent runs the whole product. |
| A README card | Usually. It waits for the rest. |
| `Verify: ...` | Only with `verification_cards`. |

Two words can remove a card you wanted.
The integration card is left out when the description contains `demo`, `poc`, `proof of concept`, or `test` as a word of its own; phrases such as "unit tests" and "test suite" are fine.
The README card is left out when the project **name** contains `test`, `demo`, `experiment` or `poc`, even inside a longer word such as `latest`.

The call returns before the design work is finished.
Marcus then writes design documents under `docs/` in your project folder, marks the design cards done, and adds a small starting layout of files.
Cards that wait on a design card cannot be taken until that happens.

## What it costs in model calls

Creating a project calls a model many times.
The number depends on your description, so this lists what is paid for rather than a figure:

- reading the description, listing what a user must be able to do, and grouping features into areas;
- writing the text of each builder's card, one call per card;
- checking that the cards cover the description, with more calls when something is missing;
- splitting large cards into subtasks, one call per card split, then linking subtasks that need each other;
- writing design documents, five calls per area, and one call for the starting files.

A larger `complexity` costs more mainly through the number of cards and splits.
Work costs more later: Marcus calls a model to write an agent's instructions when it takes a card.
In a launched run the verifier also asks a model to review builders' cards, through Claude Code, on the subscription of whoever runs it.
The agents' own model use is separate again.

Ask for `get_cost_summary` to see what a project has used so far.

## When it goes wrong

| What you see | What it means | What to do |
| --- | --- | --- |
| `error_code: "project_root_required"` | The folder is missing from the options, not absolute, or not a folder. | Send an absolute path. |
| "Please provide a real project description" | The description is empty or a single placeholder word. | Describe the product. |
| "Invalid complexity" or "Invalid deployment" | A value outside the list. | Use one from the tables above. |
| "is still running" | The same name and the same first 50 characters were sent in the last 10 minutes and that call has not finished. | Wait for the first call to finish. |
| The same reply again, at once | A repeat of a call that succeeded in the last 10 minutes returns the first result and creates nothing. | Use that project, or change the name. |
| An error naming the AI provider | A model call failed. | Check the key, the model name and the network, then call again. |
| "Failed to generate any tasks" | The description gave the model nothing to plan. | Add features. |
| `actual_decomposer` is not what you asked for | `contract_first` fell back. | Look for `[decomposer]` in the server log. |
| Design cards never finish and no builder can start | The background design work failed. | Look for `[design_autocomplete]` in the server log, fix the cause, and create the project again. |

Nothing is undone after a failure.
If the call failed late, some cards may already be on the board, in a project of their own.
Create a new project rather than trying to repair that one.

To see how each card is made, read [from a description to cards](from-description-to-cards.md).
To see what happens to the code, read [checking and merging](checking-and-merging.md).
