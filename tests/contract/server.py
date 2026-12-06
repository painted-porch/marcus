"""
A real kernel server for the contract suite, with the model off (issue #940).

The suite tests the door the way an extension meets it: a server started with
``python -m src.marcus_mcp.server --http --all-tools`` from this checkout,
reached over MCP with the official ``mcp`` client. The server gets its own
port, its own data directory and a config with the model switched off and an
empty key; every model-provider key is stripped from its environment, and
telemetry is off. ``marcus-toolkit`` does the same for extensions; the kernel
does not depend on the toolkit, so the few lines are repeated here.
"""

import asyncio
import json
import os
import socket
import subprocess  # nosec B404 - starting our own server, fixed argv
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Coroutine, Dict, Optional, TypeVar

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from tests.contract.contract_doc import REPO_ROOT

#: Keys stripped from the server's environment, so it can make no paid call.
STRIPPED_KEYS = (
    "ANTHROPIC_API_KEY",
    "CLAUDE_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "PERPLEXITY_API_KEY",
)
#: Hosts whose appearance in the server log means a model-provider call.
MODEL_HOSTS = (
    "api.anthropic.com",
    "api.openai.com",
    "generativelanguage.googleapis.com",
    "api.perplexity.ai",
)

T = TypeVar("T")


def free_port() -> int:
    """Return a TCP port nothing is listening on right now."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def write_config(path: Path, port: int) -> None:
    """Write a server config: SQLite, model off with an empty key, own port.

    Parameters
    ----------
    path : Path
        Where to write the JSON.
    port : int
        The HTTP port.
    """
    config = {
        "kanban": {"provider": "sqlite"},
        "default_project_name": "contract-suite - Main Board",
        "project_name": "contract-suite",
        "single_project_mode": False,
        "auto_find_board": False,
        # An empty key, not a placeholder: a placeholder key still fires one
        # real call on startup (#905).
        "ai": {"provider": "anthropic", "enabled": False, "anthropic_api_key": ""},
        # Opinions, decisions and task context ride on the context feature.
        "features": {
            "events": True,
            "context": True,
            "memory": False,
            "visibility": False,
        },
        "transport": {
            "type": "http",
            "http_host": "127.0.0.1",
            "http_port": port,
            "http_path": "/mcp",
            "http_enabled": True,
            "dual_mode": False,
        },
    }
    path.write_text(json.dumps(config, indent=2) + "\n")


class KernelServer:
    """Start, probe and stop one private kernel server.

    Parameters
    ----------
    workdir : Path
        A fresh directory for the config, the data directory and the log.
    module : str
        The module run with ``python -m``. The hot-path check (#1030) runs a
        probe that counts each call's work and then runs the server itself.
    extra_env : Optional[Dict[str, str]]
        More environment for the server process. Model-provider keys are
        stripped after it is applied, so it cannot bring one back.
    """

    def __init__(
        self,
        workdir: Path,
        module: str = "src.marcus_mcp.server",
        extra_env: Optional[Dict[str, str]] = None,
    ) -> None:
        self.workdir = workdir
        self.module = module
        self.extra_env = dict(extra_env or {})
        self.port = free_port()
        self.data_dir = workdir / "data"
        self.config_path = workdir / "config.json"
        self.log_path = workdir / "server.log"
        self.process: Optional["subprocess.Popen[bytes]"] = None

    @property
    def url(self) -> str:
        """The MCP endpoint."""
        return f"http://127.0.0.1:{self.port}/mcp/"

    def start(self, wait_seconds: float = 90.0) -> None:
        """Start the server and wait until it answers.

        Parameters
        ----------
        wait_seconds : float
            How long to wait for it to answer.

        Raises
        ------
        RuntimeError
            When the server exits or never answers; the message names the log.
        """
        self.data_dir.mkdir(parents=True, exist_ok=True)
        write_config(self.config_path, self.port)
        env = {**os.environ, **self.extra_env}
        env = {k: v for k, v in env.items() if k not in STRIPPED_KEYS}
        env.update(
            MARCUS_DATA_DIR=str(self.data_dir),
            MARCUS_CONFIG=str(self.config_path),
            MARCUS_TELEMETRY="off",
            PYTHONPATH=str(REPO_ROOT),
        )
        with self.log_path.open("ab") as log:
            self.process = subprocess.Popen(  # nosec B603 - fixed argv
                [
                    sys.executable,
                    "-m",
                    self.module,
                    "--http",
                    "--all-tools",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"the server exited with {self.process.returncode}; "
                    f"see {self.log_path}"
                )
            if self._answers():
                return
            time.sleep(0.25)
        self.stop()
        raise RuntimeError(
            f"the server never answered within {wait_seconds}s; see {self.log_path}"
        )

    def _answers(self) -> bool:
        try:
            urllib.request.urlopen(self.url, timeout=2)  # nosec B310 - our own server
        except urllib.error.HTTPError:
            return True
        except (urllib.error.URLError, OSError):
            return False
        return True

    def stop(self) -> None:
        """Stop the server and wait for it to exit."""
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        self.process = None

    def model_calls(self) -> int:
        """Count server-log lines that name a model-provider host."""
        if not self.log_path.is_file():
            return 0
        lines = self.log_path.read_text(errors="replace").splitlines()
        return sum(any(host in line for host in MODEL_HOSTS) for line in lines)


class McpCaller:
    """A synchronous face on one MCP client session.

    The session lives in one long-lived task on an event loop in a background
    thread: the ``mcp`` client's cancel scopes must be closed by the task that
    opened them. Each call is scheduled onto that loop, so the suite's tests
    and fixtures stay synchronous.

    Parameters
    ----------
    url : str
        The server's MCP endpoint.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._session: Optional[ClientSession] = None
        self._closing: Optional[asyncio.Event] = None
        self._main: Optional["Future[None]"] = None

    def _run(self, coro: Coroutine[Any, Any, T], timeout: float = 120.0) -> T:
        future: "Future[T]" = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def open(self, timeout: float = 60.0) -> None:
        """Connect and complete the MCP handshake.

        Parameters
        ----------
        timeout : float
            How long to wait for the handshake.
        """
        self._thread.start()
        ready: "Future[None]" = Future()

        async def _hold() -> None:
            self._closing = asyncio.Event()
            try:
                async with streamablehttp_client(self.url) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        self._session = session
                        ready.set_result(None)
                        await self._closing.wait()
            except BaseException as exc:
                if not ready.done():
                    ready.set_exception(exc)
                raise

        self._main = asyncio.run_coroutine_threadsafe(_hold(), self._loop)
        ready.result(timeout=timeout)

    def close(self) -> None:
        """Close the session in its own task, then stop the loop."""
        try:
            if self._closing is not None:
                self._loop.call_soon_threadsafe(self._closing.set)
            if self._main is not None:
                self._main.result(timeout=30)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=10)

    def list_tools(self) -> Dict[str, Dict[str, Any]]:
        """Return every tool the server lists, name to input schema."""
        assert self._session is not None
        result = self._run(self._session.list_tools())
        return {tool.name: tool.inputSchema for tool in result.tools}

    def call(self, tool: str, arguments: Dict[str, Any]) -> Any:
        """Call one tool and return its reply as JSON.

        Parameters
        ----------
        tool : str
            The tool name.
        arguments : Dict[str, Any]
            Its arguments.

        Returns
        -------
        Any
            The tool's return value: the result's ``structuredContent``, with
            the ``{"result": ...}`` wrapper of a list reply removed (section 2
            of the contract).

        Raises
        ------
        RuntimeError
            When the call fails at the MCP level, with the server's text.
        """
        assert self._session is not None
        result = self._run(self._session.call_tool(tool, arguments))
        text = "".join(getattr(c, "text", "") for c in result.content)
        if result.isError:
            raise RuntimeError(f"{tool} failed at the transport: {text}")
        body: Any = result.structuredContent
        if isinstance(body, dict) and set(body) == {"result"}:
            body = body["result"]
        if body is None:
            body = json.loads(text)
        return body
