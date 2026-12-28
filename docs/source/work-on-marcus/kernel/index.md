# The kernel, part by part

Each page explains one part of the kernel as it works today, for someone about to change it.
Read [the life of one card](../life-of-a-card.md) first, because these pages assume you know the path a card takes.

| Your question | Page |
| --- | --- |
| Which card does an agent get, and why did it get none? | [Choosing a card](choosing-a-card.md) |
| How long may an agent hold a card, and what happens when it goes silent? | [Leases](leases.md) |
| What is an agent told, and how does one agent's work reach the next? | [What an agent is given](context.md) |
| Why has the board stopped? | [When a board is stuck](health.md) |
| How does a call reach the code, and how do I add a tool? | [The server](server.md) |
| What does it mean for a project to be active? | [Projects and boards](projects-and-boards.md) |
| Which setting changes this, and is it really read? | [Configuration](configuration.md) |
| Where is this recorded? | [What the kernel remembers](records.md) |
| Which error do I raise, and what does the agent see? | [When something fails](errors.md) |

```{toctree}
:hidden:
:maxdepth: 1

choosing-a-card
leases
context
health
server
projects-and-boards
configuration
records
errors
```
