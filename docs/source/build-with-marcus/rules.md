# The rules your agents live by

Marcus keeps these rules for every extension.
The [kernel contract](kernel-contract.md) states each one exactly; this page says what it means for you.

1. **Agents ask for work.**
   Marcus never hands a card to an agent that did not ask, and never calls into your code.
   Your agents call Marcus; it does not call them.

2. **Agents decide how to do the work.**
   A card says what is needed and what evidence must come back.
   How the agent gets there is its own business: a model, a script or a person.

3. **Agents meet only on the board.**
   There is no agent-to-agent channel.
   If one agent's result matters to another, it travels on a card or as a mark on the board.

4. **A card has one holder, and the hold expires.**
   Taking a card starts a time limit called a lease.
   If the agent goes silent, the card is offered again, and a late report from the first holder is refused.

5. **Done needs evidence.**
   A card whose type you declared closes only with the fields you required.
   Marcus checks that the fields are there. **It never reads what they say.**

6. **Nobody checks their own work.**
   A card that checks another is never offered to the agent that did that work, nor to one registered under the same vendor.

```{warning}
Rule 5 surprises people.
A check card whose verdict is `"fail"` closes exactly as a passing one does, and cards that depend on it become available.
Anything that should happen only on a pass is your agent's own action.
To send work back, call `request_task_redo`.
```

```{important}
Rules 5 and 6 apply only to card types you declare.
A type you forget to declare is an ordinary card: no evidence is required, its results are not handed on, and anyone may take it.
```

Next: [build an extension](build-an-extension.md).
