"""
Fixtures for the kernel contract suite (issue #940, Track A2).

One real server per session, started from this checkout with the model off;
one MCP client; and one pass of the scenario, whose record every test reads.
Every test in ``tests/contract/`` is marked ``contract``.
"""

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from tests.contract.scenario import Record, run_scenario
from tests.contract.server import KernelServer, McpCaller


def pytest_collection_modifyitems(items: List[pytest.Item]) -> None:
    """Mark every test under ``tests/contract/`` with ``contract``."""
    for item in items:
        if "/tests/contract/" in str(item.fspath):
            item.add_marker(pytest.mark.contract)


@pytest.fixture(scope="session")
def kernel_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[KernelServer]:
    """A private kernel server for the whole session, stopped at the end."""
    server = KernelServer(tmp_path_factory.mktemp("kernel"))
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(scope="session")
def caller(kernel_server: KernelServer) -> Iterator[McpCaller]:
    """One MCP client session against the server."""
    client = McpCaller(kernel_server.url)
    client.open()
    try:
        yield client
    finally:
        client.close()


@pytest.fixture(scope="session")
def advertised(caller: McpCaller) -> Dict[str, Dict[str, Any]]:
    """Every tool the server lists, name to input schema."""
    return caller.list_tools()


@pytest.fixture(scope="session")
def record(caller: McpCaller, kernel_server: KernelServer) -> Record:
    """The scenario's record: every reply by tool and case, and the facts."""
    return run_scenario(caller, kernel_server.workdir, kernel_server.data_dir)


@pytest.fixture(scope="session")
def data_dir(kernel_server: KernelServer, record: Record) -> Path:
    """The server's data directory, after the scenario has written it."""
    return kernel_server.data_dir
