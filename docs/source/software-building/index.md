# Software building

Software building is one of the extensions that run on Marcus.
You describe what you want built, it is broken into cards on a shared board, and coding agents such as Claude Code or Codex take the cards and write the code.

- **[Quickstart](../getting-started/quickstart.md)** installs it and runs a first project. It uses AI models, so it needs a key and costs money.
- **[Create a project from a description](creating-a-project.md)** covers what to send and the options that change the result.
- **[Run a model on your own machine](../getting-started/setup-local-llm.md)** avoids the cost.

Two more pages are for people changing this code: [from a description to cards](from-description-to-cards.md) and [checking and merging](checking-and-merging.md).

```{note}
Most of this extension lives in [marcus-software](https://github.com/painted-porch/marcus-software): the planner, the verifier and the review of the code.
What is left in the Marcus repository moves there one step at a time.
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Use it

../getting-started/quickstart
creating-a-project
../getting-started/setup-local-llm
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Change it

from-description-to-cards
checking-and-merging
```
