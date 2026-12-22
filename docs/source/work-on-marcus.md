# Work on Marcus

This part of the site is for people who want to understand or change Marcus itself.
It is being rebuilt, and these are the pages to use today.

| Your question | Where to look |
| --- | --- |
| How do I set up and send a change? | [Contributing](developer/contributing.md) and [local development](developer/local-development.md) |
| What must a change never break? | [The kernel contract](build-with-marcus/kernel-contract.md) |
| Where is the line between Marcus and an extension? | [The extension contract](build-with-marcus/extension-contract.md) |
| Why is it built this way? | [Philosophy](concepts/philosophy.md), and the [decision records](https://github.com/painted-porch/marcus/tree/main/docs/architecture/adr) on GitHub |
| How do the systems work together? | [Systems](systems/README.md) |

```{note}
Marcus is being split into a small kernel and separate extensions.
Many of the systems pages were written before the split, so where one disagrees with the kernel contract, the contract is right.
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Contribute

developer/contributing
developer/local-development
developer/development-workflow
developer/configuration
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Systems

systems/README
systems/intelligence/index
systems/coordination/index
systems/project-management/index
systems/architecture/index
systems/infrastructure/index
systems/quality/index
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Concepts and roadmap

concepts/README
concepts/philosophy
concepts/core-values
concepts/contract-first-decomposition
roadmap/evolution
roadmap/public-release-roadmap
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Code reference

api/index
api/mcp_tools
api/python_api
api/data_models
api/error_handling
```
