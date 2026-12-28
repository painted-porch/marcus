# Build an extension

This tutorial builds a small extension that counts the words in a few texts and has a different worker recount each one.
The task is trivial on purpose, so the structure stands out.
It is the same structure the [citation verifier](https://github.com/painted-porch/citation-verifier) uses for real work.

Do [your first board](first-board.md) before this page; it sets up the environment used here.

## Run it first

The whole extension is in the Marcus repository you cloned:

```bash
cd marcus/docs/source/build-with-marcus/examples
python -m word_count.rehearsal --checkout ../../../..
```

Three workers run at the same time as separate processes.
Who gets which card changes from run to run, and the last three lines do not:

```text
cards done: 6 of 6
counts right: 3 of 3
verdict: PASS
```

## The parts

| File | Its one job |
| --- | --- |
| `kernel.py` | The only file that lets worker code reach Marcus |
| `cards.py` | Says what goes on the board |
| `worker.py` | One agent: ask, do, report, repeat |
| `rehearsal.py` | Runs everything for free and says pass or fail |
| `test_one_door.py` | Fails if other code reaches Marcus around `kernel.py` |
| `test_rehearsal.py` | Fails if the rehearsal would accept a wrong count |

### 1. One door to Marcus

```{literalinclude} examples/word_count/kernel.py
:language: python
```

Keeping this in one file means a new version of Marcus can affect one file.
Never import Marcus's own code (anything under `src`); it can change in any release.

### 2. Say what goes on the board

```{literalinclude} examples/word_count/cards.py
:language: python
```

Declare a type for every card you want a rule applied to.
Give each card an `id` you choose, so you can find it again later.
The label `case:<name>` groups the cards about one text, so `export_case` can return them together with their evidence.
Never put the right answer on a card: the agent doing the work can read it.

### 3. Write a worker

```{literalinclude} examples/word_count/worker.py
:language: python
```

To make this an AI agent, call your model inside `count`.
Nothing else changes, because Marcus cannot tell a model from a script.

Two lines matter more than they look:

- `absorb=True` makes `pull` wait and ask again while other agents are still working.
- The check on `reply` catches a refused report. Without it, a worker can believe it finished a card that is still open.

### 4. Rehearse it for free

```{literalinclude} examples/word_count/rehearsal.py
:language: python
:start-at: "def recount_is_right"
:end-before: "if __name__"
```

A rehearsal uses a real server and real worker processes, and replaces only the paid part with a stand-in.
Run it on every change.

Finished cards are not proof of a right answer: a recount that fails closes its card just as a passing one does.
So the rehearsal reads the evidence back and compares it with answers counted by hand.
Checking that the two workers agree would not be enough, because both could make the same mistake.

It finds mistakes that unit tests miss, such as a card nobody is allowed to take.

## Before you share it

- [ ] Every card type that needs a rule is declared.
- [ ] Workers only ever get cards by asking for them.
- [ ] Every reply is read, and a refusal stops the worker or is handled.
- [ ] Whatever should happen only on a passing check is done by your own agent.
- [ ] The rehearsal passes with zero model calls, and fails when you make a worker give a wrong answer.
- [ ] The README names the Marcus release it was tested against.
- [ ] Marcus and your extension are installed in separate environments, which proves you import none of its code. Pass Marcus's interpreter as `--server-python`.

## Where to go next

- [Four ways to use the board](patterns.md) helps when linked cards are not enough.
- [The toolkit, job by job](toolkit.md) covers spending limits and run records, which you want before the first paid run.
- The [citation verifier](https://github.com/painted-porch/citation-verifier) is the full-size version of this page: four card types, a person who signs, and an audit file for every case.
