# Build software with coding agents: quickstart

This page installs Marcus and runs a first project in which coding agents build a small app.
It uses AI models, so it needs a model key and costs money, unless you [run a model on your own machine](setup-local-llm.md).
To see the board work for free first, do [your first board](../build-with-marcus/first-board.md).

## You need

- macOS or Linux. On Windows, use [WSL2](https://learn.microsoft.com/en-us/windows/wsl/install) and follow the Linux steps.
- Python 3.11 or newer, and git.
- `tmux`, to run several agents at once (`brew install tmux`, or `sudo apt install tmux`).
- A coding agent, such as Claude Code, Codex or Gemini CLI, already signed in.
- A key for the model Marcus uses to plan the work, from Anthropic or OpenAI. Your coding agents use their own accounts.

## 1. Install

```bash
git clone https://github.com/painted-porch/marcus.git
cd marcus
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## 2. Add your key

```bash
cp config_marcus.example.json config_marcus.json
echo 'CLAUDE_API_KEY=your-key-here' > .env
```

The variable is `CLAUDE_API_KEY`, not `ANTHROPIC_API_KEY`, because the second one would also change how Claude Code bills you.
For OpenAI, set `OPENAI_API_KEY` and change `ai.provider` to `"openai"` in `config_marcus.json`.

Then change `transport.http_host` in `config_marcus.json` from `"0.0.0.0"` to `"127.0.0.1"`.
Marcus has no passwords, and the example value lets other machines on your network use it.

## 3. Start Marcus

```bash
./marcus start
./marcus status
```

Marcus runs in the background at `http://localhost:4298/mcp`.
The board is a file, `data/kanban.db`, so there is nothing else to install.

| Command | What it does |
| --- | --- |
| `./marcus board` | Shows the board in the terminal |
| `./marcus logs --tail 50` | Shows what the server has been doing |
| `./marcus stop` | Stops it |

## 4. Run a project

### With Claude Code: one command

Install the skill, marcus-software and the test runner used below once, from the `marcus` folder:

```bash
mkdir -p ~/.claude/skills
cp -r skills/marcus ~/.claude/skills/marcus
pip install git+https://github.com/painted-porch/marcus-software
pip install pytest
claude mcp add --scope user --transport http marcus http://localhost:4298/mcp
```

marcus-software holds the planner, which turns your description into cards, and the verifier, the agent that checks each finished card and puts the work on the app's `main` branch.
A run does not start without it.

Then make an empty folder for the app and start Claude Code there:

```bash
mkdir -p ~/projects/todo-app
cd ~/projects/todo-app
claude
```

```text
/marcus Build a to-do list for the command line in Python, with 2 agents --verify "python -m pytest -q"
```

`--verify` names a command that must pass on every finished card before its work reaches `main`.
A card with no tests is sent back too.
**Leave it out and work reaches `main` without being tested.**

Choose a command that fits the app's language.
It is also run once before any agent starts, and the run stops if it fails, for example because it is not installed.
A new app has no tests yet, and that is accepted.

The skill writes the settings for the run and starts each agent in its own `tmux` window.
**The agents run without asking for permission,** so use a folder and a machine where that is acceptable.
Watch them with `tmux attach`, using the session name the skill prints, and watch the cards with `./marcus board`.

The same command can start other agents: add `--harness codex` or `--harness gemini`.

### With any other agent

Any agent that speaks MCP (the Model Context Protocol) can work the board.

1. Connect it to `http://localhost:4298/mcp`.
2. Give it the instructions in `prompts/Agent_prompt.md`, which explain how to take and finish cards.
3. Run the planner of marcus-software, which puts the project's cards on the board. [Create a project from a description](../software-building/creating-a-project.md) shows the command.
4. Start as many agents as you want. Give each its own name and the project's id, and they will take different cards.

If they edit the same repository, give each its own git worktree, or they will overwrite each other's files.
Marcus never merges code, so bringing their branches together is up to you, unless you run a verifier.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| `Connection refused` | Run `./marcus status`. If it is not running, read `./marcus logs --tail 50`. |
| The server stops at once with a message about a missing key | Check that `.env` is in the `marcus` folder and that the name is `CLAUDE_API_KEY`. |
| The port is in use | Change `transport.http_port` in `config_marcus.json`. The `--port` option has no effect. |
| An agent is told there is no work | It must register with the project's id. If it did, see [when a board is stuck](../work-on-marcus/kernel/health.md). |
| The project is not created, or its cards look wrong | See the end of [create a project from a description](../software-building/creating-a-project.md). |

## Next

- [Create a project from a description](../software-building/creating-a-project.md): the options that change what gets built.
- [Checking and merging](../software-building/checking-and-merging.md): what Marcus does and does not check before code lands.
- [Cato](https://github.com/painted-porch/cato), a separate dashboard that shows the board in a browser.
- [Configuration](../work-on-marcus/kernel/configuration.md): the settings worth knowing.
