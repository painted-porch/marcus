# Work on Marcus

This part of the site is for people who want to understand or change Marcus itself.
If you want to use Marcus for your own agents, read [Build with Marcus](../build-with-marcus/index.md) instead.

## Start here

1. **[The map](map.md).** What is in the repository, and which half of it you are looking at.
2. **[The life of one card](life-of-a-card.md).** How the parts work together, one function at a time.
3. **[Why it is built this way](why.md).** The rules that never change, and the failures behind the rest.
4. **[Change Marcus safely](change-safely.md).** What to run, and how not to break the programs that depend on it.

## Look up

| You want to | Read |
| --- | --- |
| Set up your machine and send a pull request | [Contributing](../developer/contributing.md) and [local development](../developer/local-development.md) |
| See what the kernel promises | [The kernel contract](../build-with-marcus/kernel-contract.md) |
| See where Marcus ends and an extension begins | [The extension contract](../build-with-marcus/extension-contract.md) |

```{note}
The older pages below, under Systems and Concepts, were written before Marcus was split into a kernel and extensions.
Some describe parts that have since been removed.
Where one disagrees with the four pages above or with the kernel contract, trust those.
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Start here

map
life-of-a-card
why
change-safely
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Contribute

../developer/contributing
../developer/local-development
../developer/development-workflow
../developer/configuration
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Systems (older pages)

../systems/README
../systems/intelligence/index
../systems/coordination/index
../systems/project-management/index
../systems/architecture/index
../systems/infrastructure/index
../systems/quality/index
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Concepts (older pages)

../concepts/README
../concepts/philosophy
../concepts/core-values
../concepts/contract-first-decomposition
../roadmap/evolution
../roadmap/public-release-roadmap
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Code reference

../api/index
../api/mcp_tools
../api/python_api
../api/data_models
../api/error_handling
```
