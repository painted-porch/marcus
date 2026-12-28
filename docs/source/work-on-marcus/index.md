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
| Understand or change one part of the kernel | [The kernel, part by part](kernel/index.md) |
| Set up your machine and send a pull request | [Contributing](../developer/contributing.md) and [local development](../developer/local-development.md) |
| See what the kernel promises | [The kernel contract](../build-with-marcus/kernel-contract.md) |
| See where Marcus ends and an extension begins | [The extension contract](../build-with-marcus/extension-contract.md) |
| Look up a class or function | [Code reference](../api/index.rst) |

The software-building code has [its own pages](../software-building/index.md).

```{toctree}
:hidden:
:maxdepth: 1
:caption: Start here

map
life-of-a-card
why
change-safely
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: The kernel

kernel/index
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Contribute

../developer/contributing
../developer/local-development
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Background

../concepts/philosophy
../concepts/core-values
../api/index
```
