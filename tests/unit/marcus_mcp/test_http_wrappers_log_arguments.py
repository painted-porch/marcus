"""
Unit tests: each HTTP tool wrapper logs every argument it was given (#1122).

The HTTP server's agent tools are Python wrappers in
``src/marcus_mcp/server.py``. After calling the implementation, each wrapper
writes the call to the conversation log with ``log_mcp_tool_response``,
listing the arguments by hand. That log is the record of what each agent
sent. The 0.4.3 baseline run found that ``log_decision`` and
``report_task_progress`` took the new ``why`` argument (#1111) but never
logged it, so the record could not show which calls carried a reason.

One test reads every wrapper that logs and checks that it logs exactly its
own parameters, so a new argument cannot be left out again. Two more call
the real wrappers and check that ``why`` reaches the log.
"""

import ast
import inspect
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, Mock, patch

import pytest

pytestmark = pytest.mark.unit


def _wrappers_that_log() -> List[Tuple[str, List[str], List[str]]]:
    """List each server wrapper that logs, with its parameters and logged keys.

    Returns
    -------
    List[Tuple[str, List[str], List[str]]]
        One ``(wrapper name, parameters, logged argument keys)`` per call to
        ``log_mcp_tool_response`` made directly by a wrapper (not by a
        function nested inside it).
    """
    from src.marcus_mcp import server

    tree = ast.parse(inspect.getsource(server))
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        params = [
            a.arg
            for a in function.args.args + function.args.kwonlyargs
            if a.arg != "self"
        ]
        stack = list(ast.iter_child_nodes(function))
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef, ast.Lambda)):
                continue
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", None) == "log_mcp_tool_response"
            ):
                logged = {k.arg: k.value for k in node.keywords}["arguments"]
                keys = (
                    [ast.literal_eval(k) for k in logged.keys if k is not None]
                    if isinstance(logged, ast.Dict)
                    else ["<not a dict literal>"]
                )
                found.append((function.name, params, keys))
            stack.extend(ast.iter_child_nodes(node))
    return found


class TestEveryWrapperLogsItsArguments:
    """Test suite for the log holding everything an agent sent."""

    def test_the_server_has_wrappers_that_log(self) -> None:
        """The guard below reads real wrappers, not an empty list."""
        assert len(_wrappers_that_log()) >= 12

    def test_each_wrapper_logs_exactly_its_parameters(self) -> None:
        """No wrapper leaves an argument out of the log, or logs one it lacks."""
        mismatched = [
            (name, sorted(set(params) ^ set(keys)))
            for name, params, keys in _wrappers_that_log()
            if set(params) != set(keys)
        ]
        assert mismatched == []


async def _logged(tool: str, arguments: Dict[str, Any], target: str) -> Dict[str, Any]:
    """Call one agent-endpoint tool and return the arguments it logged.

    Parameters
    ----------
    tool : str
        The tool to call.
    arguments : Dict[str, Any]
        Its arguments, as a client would send them.
    target : str
        Dotted path of the implementation to patch.

    Returns
    -------
    Dict[str, Any]
        The ``arguments`` passed to ``log_mcp_tool_response``.
    """
    from mcp.server.fastmcp import FastMCP

    from src.marcus_mcp.server import MarcusServer

    server: Any = MarcusServer.__new__(MarcusServer)
    app = FastMCP("test-marcus-agent")
    server._register_endpoint_tools(app, "agent")
    log = Mock()
    with (
        patch(target, AsyncMock(return_value={"success": True})),
        patch("src.logging.mcp_tool_logger.log_mcp_tool_response", log),
    ):
        await app.call_tool(tool, arguments)
    logged: Dict[str, Any] = log.call_args.kwargs["arguments"]
    return logged


class TestWhyReachesTheLog:
    """Test suite for the reason appearing in the conversation log."""

    @pytest.mark.asyncio
    async def test_log_decision_logs_why(self) -> None:
        """A decision's explicit reason is in the logged arguments."""
        logged = await _logged(
            "log_decision",
            {"agent_id": "a", "task_id": "t", "decision": "d", "why": "w"},
            "src.marcus_mcp.tools.context.log_decision",
        )
        assert logged["why"] == "w"

    @pytest.mark.asyncio
    async def test_report_task_progress_logs_why(self) -> None:
        """A progress report's reason is in the logged arguments."""
        logged = await _logged(
            "report_task_progress",
            {
                "agent_id": "a",
                "task_id": "t",
                "status": "in_progress",
                "progress": 50,
                "message": "halfway",
                "why": "the parser is done",
            },
            "src.marcus_mcp.tools.task.report_task_progress",
        )
        assert logged["why"] == "the parser is done"


class TestReportCostReachesTheLog:
    """Test suite for model-call reports appearing in the conversation log."""

    @pytest.mark.asyncio
    async def test_report_cost_logs_its_calls(self) -> None:
        """A cost report is in the log like every other agent write tool.

        The 0.4.3 second candidate's baseline run lost 2 of 292 worker cost
        reports, and neither the launcher nor the kernel kept a record of
        what was sent (#1131).
        """
        calls = [{"seq": "s/claude-haiku-5-5", "model": "claude-haiku-5-5"}]
        logged = await _logged(
            "report_cost",
            {"agent_id": "a", "cost": calls, "task_id": "t", "controller": False},
            "src.marcus_mcp.tools.cost_tracking.report_cost",
        )
        assert (logged["agent_id"], logged["cost"], logged["task_id"]) == (
            "a",
            calls,
            "t",
        )
