# Your first board

You will start a private Marcus server, put two linked cards on its board, and have two agents finish them.
The agents are a few lines of Python, not AI models, and the server runs with its own model switched off, so this costs nothing and needs no API key.

You need Python 3.11 or newer, git, and macOS or Linux.

## 1. Install

```bash
git clone https://github.com/painted-porch/marcus.git
python3 -m venv marcus-env
source marcus-env/bin/activate
pip install -r marcus/requirements.txt marcus-toolkit
```

## 2. Run it

Download {download}`first_board.py <examples/first_board.py>` into the same folder, then run it:

```bash
python first_board.py --checkout marcus
```

You should see this, followed by the path of the board's database:

```text
ada: Add the numbers -> {'total': 10}
ada: retry
ben: Check the total -> {'verdict': 'pass'}
ben: drained
model calls: 0
```

## 3. What just happened

**The program put two cards on the board.**
The second depends on the first, so nobody can take it until the first is done.

```{literalinclude} examples/first_board.py
:language: python
:start-after: "# [cards]"
:end-before: "# [/cards]"
```

**It also declared what each type of card needs.**
A `write` card must close with a `total`, and a `check` card must close with a `verdict`.
`verifies_task_type` says that a `check` card checks a `write` card's work.

```{literalinclude} examples/first_board.py
:language: python
:start-after: "# [types]"
:end-before: "# [/types]"
```

**Each agent asked for a card, did it, and reported it.**
Notice that the checker reads `inputs["total"]`.
Our program never put a `total` on that card: Marcus copied it there from Ada's evidence when she closed hers.

```{literalinclude} examples/first_board.py
:language: python
:start-after: "# [agents]"
:end-before: "# [/agents]"
```

**Then Ada asked again and was told `retry`.**
The check card was ready, but it checks her own work, so Marcus did not offer it to her.
Ben got it instead.

**When nothing was left, Ben heard `drained`.**
That is how an agent knows it can stop.

## Try breaking it

- Rename `"total"` in Ada's evidence to `"sum"`. Marcus refuses the report and names the missing field.
- Remove the `verifies_task_type` line. Ada now gets the check card and marks her own homework.

Next: [the rules behind what you saw](rules.md).
