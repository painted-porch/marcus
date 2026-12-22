# Why it is built this way

Most of Marcus's rules exist because something went wrong without them.
This page gives the reasons, so you can tell a rule you may change from one you may not.

## Three rules that never change

1. **Agents choose their own work.** An agent asks for a card. Marcus never pushes one.
2. **Agents decide how to do it.** Marcus says what is needed and how the result will be checked, never which library or design to use.
3. **Agents communicate only through the board.** They never message each other.

These are what make Marcus a system of independent agents and not a scheduler with workers.
They also have practical value: work survives an agent that crashes, and everything one agent learned from another is on record.

**Test a new feature with one question.**
Given the same board, could an agent still choose to do something different from what Marcus suggests?
If yes, the feature is coordination, and it fits.
If no, it is control, and it does not.

## The kernel holds mechanisms, extensions hold policy

The kernel can refuse a card that arrives without evidence.
It does not know what good evidence is, so it checks that the declared fields are there and never what they say.
The extension decides which fields matter and what to do with a bad verdict.

Two habits follow.

- **No kernel change for one extension alone.** If only one needs it, it belongs in that extension.
- **Never read meaning from words.** A label such as "build" must not switch a rule on. Projects declare what they want.

The line is drawn in [decision record 13](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/adr/0013-kernel-and-extensions.md), with the evidence for each choice.

## What went wrong, and the rule it left behind

| What went wrong | The rule now |
| --- | --- |
| An agent wrote its own checks and reported a game finished that nobody could play ([#636](https://github.com/painted-porch/marcus/issues/636)) | How work is checked is part of the card, not the agent's choice |
| Every task labelled as implementation was refused on a project that had no code ([#798](https://github.com/painted-porch/marcus/issues/798)) | A project declares its evidence, and nothing is guessed from labels |
| Work was redone, but the card checking it still saw the old answer and passed it ([#803](https://github.com/painted-porch/marcus/issues/803)) | Redoing a card replaces what it handed on |
| A decision was filed under the wrong project, or lost ([#805](https://github.com/painted-porch/marcus/issues/805)) | Every write takes its project from the agent's registration |
| The number of cards ready to take was only reported when the board was in trouble ([#804](https://github.com/painted-porch/marcus/issues/804)) | Replies that hand out work carry it too |
| A card was marked as assigned but nobody held it, and the board never finished ([#900](https://github.com/painted-porch/marcus/issues/900)) | Such cards are counted as stranded, not as work in progress |
| A new server had no leases at all, so an agent that died kept its card for ever ([#1022](https://github.com/painted-porch/marcus/issues/1022)) | The lease system starts with the first board, however it was created |

## Decision records

Longer decisions have their own records, with the alternatives that were turned down.

| Record | Read it when you are changing |
| --- | --- |
| [4: async-first design](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/adr/0004-async-first-design.md) | anything that waits |
| [8: SQLite for storage](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/adr/0008-sqlite-primary-persistence.md) | what is stored and where |
| [10: the error framework](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/adr/0010-comprehensive-error-framework.md) | what an agent sees when something fails |
| [12: long-lived sessions](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/adr/0012-session-model-migration.md) | leases, recovery or late reports |
| [13: the kernel and its extensions](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/adr/0013-kernel-and-extensions.md) | anything that might belong in an extension |

## When you make a decision

Put the reason in the repository in the same pull request as the change.
A small one goes in a comment beside the code, and one that others must follow goes in a decision record.
A reason that lives only in a conversation is lost to the next person.
