# Build software with coding agents

Software building is one of the extensions that run on Marcus.
You describe what you want built, it is broken into cards on a shared board, and coding agents such as Claude Code or Codex take the cards and write the code.

- **[Quickstart](getting-started/quickstart.md)** installs it and runs a first project. This one uses AI models, so it needs an API key and costs money.
- **[Core concepts](getting-started/core-concepts.md)** explains agents, tasks and projects.
- **[Guides](guides/index.rst)** cover running and watching a project.

```{note}
This extension still lives inside the Marcus repository.
It is moving to its own, [marcus-software](https://github.com/painted-porch/marcus-software), one step at a time.
Use the quickstart here until that move is finished.
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Getting started

getting-started/introduction
getting-started/quickstart
getting-started/core-concepts
getting-started/setup-local-llm
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Guides

guides/index
guides/agent-workflows/agent-workflow
guides/agent-workflows/registration
guides/agent-workflows/requesting-tasks
guides/agent-workflows/reporting-progress
guides/agent-workflows/checking-dependencies
guides/agent-workflows/getting-context
guides/agent-workflows/handling-blockers
guides/project-management/creating-projects
guides/project-management/monitoring-status
guides/project-management/analyzing-health
guides/project-management/hierarchical-task-decomposition
guides/project-management/sqlite-kanban-provider
guides/collaboration/logging-decisions
guides/collaboration/tracking-artifacts
guides/advanced/memory-system
guides/advanced/agent-status
guides/advanced/agent-support-tools
guides/advanced/ping-system
```
