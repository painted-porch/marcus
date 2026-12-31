# Examples

Small programs that connect to Marcus and call its tools.
Each uses `Inspector`, the test client in `src/worker/inspector.py`.

| Example | What it shows | Needs |
| --- | --- | --- |
| `demo_http_connection.py` | Connect to a running server and call tools over HTTP | a server: `./marcus start` |
| `demo_stdio_connection.py` | Start a server of its own and talk to it over stdio | nothing running |
| `inspector_demo.py` | The same, step by step | nothing running |
| `test_mcp_logger_live.py` | Make tool calls fail on purpose and see them in the log ([more](README_test_mcp_logger.md)) | a server |

Run one from this folder, for example `python demo_http_connection.py`.

To write a program of your own on Marcus, start with [your first board](../../docs/source/build-with-marcus/first-board.md).
It uses `marcus-toolkit`, the client for programs outside this repository.
To turn a description into a project, use the planner of [marcus-software](https://github.com/painted-porch/marcus-software).
