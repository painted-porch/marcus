# Create a project from a description

You describe a product, and the **planner** writes the cards that coding agents will build it from.
The planner is a program in [marcus-software](https://github.com/painted-porch/marcus-software), beside the Marcus server.
This page says what to send, which options change the result, what lands on the board, and what to do when it fails.

It assumes the server is running and that you have a key for an AI model provider; the [quickstart](../getting-started/quickstart.md) covers both.
If you already know the exact cards you want, send them yourself with [`options.tasks`](../build-with-marcus/first-board.md), which makes no model call.

## Run the planner

A launched run does this for you, from its `config.yaml`; the template is `dev-tools/experiments/templates/config.yaml.template`.
By hand:

```bash
pip install git+https://github.com/painted-porch/marcus-software

python -m marcus_software.planner --url http://localhost:4298/mcp \
    --name TeamTasks --project-root ~/projects/teamtasks \
    --options '{"complexity": "standard"}' \
    @description.md
```

`description.md` holds the description:

```text
A task board for a small team, in Python with FastAPI and plain JavaScript.
- Create, edit and delete tasks
- Assign a task to a person
- Filter tasks by person
```

The planner reads which model to ask, and the key, from the `ai` section of Marcus's `config_marcus.json`: the one named with `--config` or the variable `MARCUS_CONFIG`, or the one in the current folder.
It prints Marcus's reply as JSON, and its log on standard error.

To add work to a project later, give its id in place of a name: `--add-to <project id>`.

**The Marcus server refuses a description on its own.**
`create_project` and `create_tasks` take a list of cards; without one they reply with `error_code: "cards_required"` and the command above.

The description does most of the work.
Two habits make it better:

- **List the features.** Three or more list lines, or a phrase such as `features:`, tell the planner you chose the features, and it then drops none of them to fit the project size.
- **Name the technology in the description.** The `tech_stack` option does not reach the model.

## The options that matter

They go in `--options`, or under `project_options` in `config.yaml`.

| Option | Default | What it does |
| --- | --- | --- |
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

The limits on features are soft: a feature that serves something you asked for is kept even past the limit.
Choosing `"enterprise"` does not turn on `deployment`; set both.

`team_size`, `tech_stack`, `deadline` and `tags` are accepted but do not change the cards.

## Choose how the work is divided

| | `feature_based` | `contract_first` |
| --- | --- | --- |
| Each builder's card is | one feature | one side of an agreed interface |
| Written first | the cards | the interface documents, then the cards |
| Fits | features that mostly live in their own files | parts that must fit together closely, such as a game or a dashboard |
| Cost to start | less | more, because the documents are written while you wait |

Set it with the option `decomposer`, or with the environment variable `MARCUS_DECOMPOSER`.
The option wins over the variable, and an unknown name falls back to `feature_based` with a warning in the log.

`contract_first` also falls back to `feature_based` when it cannot produce usable documents, or when two documents give the same field different types.
`strategy`, under `planned` in the reply, says which one really ran, so read it when you asked for `contract_first`.

## What appears on the board

| Card | When it is there |
| --- | --- |
| `About: <project name>` | Always. It is finished from the start, holds your description and the card list, and is counted in `tasks_created`. |
| Design cards | One for each area of the product. The planner does these itself, so no agent is offered one. |
| Shared foundation cards | When the model finds something several cards need first, such as common settings. They run one at a time. |
| `Implement ...` | The builders' cards. Tests are part of each one; there are no separate test cards. |
| `Compose ... entry point` | With `contract_first`, when there are two or more builders' cards from contracts. It wires the parts together. |
| `Integration verification for ...` | Usually. It waits for the builders' cards, then an agent runs the whole product. |
| A README card | Usually. It waits for the rest. |
| `Verify: ...` | Only with `verification_cards`. |

Two words can remove a card you wanted.
The integration card is left out when the description contains `demo`, `poc`, `proof of concept`, or `test` as a word of its own; phrases such as "unit tests" and "test suite" are fine.
The README card is left out when the project **name** contains `test`, `demo`, `experiment` or `poc`, even inside a longer word such as `latest`.

Before it puts the cards on the board, the planner writes design documents under `docs/` in your project folder and adds a small starting layout of files.
It replaces no file that is there, writes nothing outside the folder, and commits only what it wrote.
All of this can take several minutes.

## What it costs in model calls

Planning a project calls a model many times.
The number depends on your description, so this lists what is paid for rather than a figure:

- reading the description, listing what a user must be able to do, and grouping features into areas;
- writing the text of each builder's card, one call per card;
- checking that the cards cover the description, with more calls when something is missing;
- writing design documents, five calls per area, and one call for the starting files.

A larger `complexity` costs more mainly through the number of cards.
Work costs more later: Marcus calls a model to write an agent's instructions when it takes a card.
In a launched run the verifier also asks a model to review builders' cards, through Claude Code, on the subscription of whoever runs it.
The agents' own model use is separate again.

Ask for `get_cost_summary` to see what a project has used so far.

## When it goes wrong

The planner's reply has `"success": false` then, with the reason in `error` and the calls to the model it had made in `cost`.

| What you see | What it means | What to do |
| --- | --- | --- |
| `cards_required` | The description went to the Marcus server and not to the planner. | Run the command in the reply. |
| "could not connect to Marcus" | No server answers at `--url`. | Start it, or correct the address. |
| An error naming the AI provider | A model call failed. | Check the key, the model name and the network, then run it again. |
| "Failed to generate any tasks" | The description gave the model nothing to plan. | Add features. |
| `strategy` is not what you asked for | `contract_first` fell back. | Look for `[decomposer]` in the planner's log. |
| "No design was written for ..." | The design work failed. No card was written. | Look for `[design_autocomplete]` in the log, fix the cause, and run it again. |
| `warnings` in the reply | The cards are on the board, and something about them needs your eye. | Read them; each says what to do. |

No card is on the board after a failure before the cards are sent, so you can run it again.
Documents of the failed attempt stay in `docs/`, and new ones of the same name get a number.

To see how each card is made, read [from a description to cards](from-description-to-cards.md).
To see what happens to the code, read [checking and merging](checking-and-merging.md).
